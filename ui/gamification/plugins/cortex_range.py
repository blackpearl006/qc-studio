"""Flagship Cortex Range FPS gamification plugin for QC Studio.

Implements :class:`CortexRangePlugin` conforming to the
:class:`gamification.protocol.GamificationPlugin` protocol with:
- 100% pure-Python state transitions via :meth:`CortexRangePlugin.handle_event`
  (directly unit-testable without Streamlit).
- Canonical weapon-to-``PluginAction`` mapping across all 7 arsenal tiers in
  both ``standard`` and ``non_violent`` policy skins (all 7 unlocked from
  Scan #1 in Real QC).
- Workflow-adaptive Inspection Dwell Gate (``1.5s`` 2D/preproc, ``2.5s``
  3D/volumetric, ``3.0s`` 68-facet surface, ``0.0s`` on revisit).
- Persistent WebGL2 PBR + Canvas 2D fallback viewport in ``SIDE_PANEL_RIGHT``
  plus clean ``HUD_TOP``, ``LANDING_CONFIG``, ``SIDEBAR_COMPACT``, and
  ``SUMMARY_RECAP`` slot renderers.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from gamification.actions import (
    CommitAndNavigateAction,
    FlagRegionAction,
    PluginAction,
    SetBulkFacetsAction,
    SetRatingAction,
    UpdatePluginPrefAction,
    parse_plugin_action,
)
from gamification.arsenal import (
    ARSENAL_BY_ID,
    get_qc_weapons,
    get_rank_title_for_tier,
    get_weapon_spec,
)
from gamification.events import (
    AnyGamificationEvent,
    ItemLoadedEvent,
    NavigationEvent,
    NoteEditedEvent,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    RemediationStateChangedEvent,
    RuleReferenceRequestedEvent,
    SentinelEvaluatedEvent,
    SessionCompletedEvent,
    SessionStartedEvent,
)
from gamification.plugins.cortex_range_renderer import (
    CORTEX_RANGE_COMPONENT_KEY,
    HEAVY_WEAPON_IDS,
    SPLIT_RATIO_PRESETS,
    RifleVariant,
    TargetMode,
    build_renderer_payload,
    detect_target_mode,
    mount_cortex_range_viewport,
)
from gamification.protocol import (
    BaseGamificationPlugin,
    PluginEffect,
    PluginMetadata,
    RenderContext,
    SlotId,
    TargetDescriptor,
)
from models.gamification_models import CalibrationFSMState, GamificationPolicy

logger = logging.getLogger(__name__)

POSITIVE_SENTINEL_OUTCOMES: frozenset[str] = frozenset({"EXACT_PASS", "CAUTIOUS_MATCH"})

DWELL_SEC_PREPROC_2D = 1.5
DWELL_SEC_VOLUME_3D = 2.5
DWELL_SEC_SURFACE_68 = 3.0

_MAX_DEDUP_IDS = 512


class ShotHistoryEntry(BaseModel):
    """Immutable record of one shot fired on the active scan for ``Z`` Undo."""

    model_config = ConfigDict(frozen=True)

    item_token: str
    qc_task: str
    target_id: str
    target_mode: TargetMode
    weapon_id: str
    weapon_class: str
    rating: str
    previous_rating: Optional[str] = None
    is_bulk: bool = False


class SentinelFeedbackOverlay(BaseModel):
    """Post-commit Sentinel calibration feedback shown briefly on the FPS HUD.

    Populated strictly from post-commit :class:`SentinelEvaluatedEvent` — never
    exposes pre-commit ``is_sentinel`` status.
    """

    model_config = ConfigDict(frozen=True)

    seq: int = Field(ge=1)
    outcome: str
    difficulty: Literal["obvious", "moderate", "subtle"] = "moderate"
    score_delta: int = 0
    coins_delta: int = 0
    sniper_pinpoint_bonus: int = 0
    fsm_state: CalibrationFSMState = "CALIBRATED"
    rule_id: Optional[str] = None
    is_positive: bool = True
    ttl_items: int = Field(default=1, ge=0)

    def to_client_dict(self) -> dict[str, Any]:
        """Serialize into the privacy-safe client overlay dictionary."""
        return {
            "seq": self.seq,
            "outcome": self.outcome,
            "difficulty": self.difficulty,
            "score_delta": self.score_delta,
            "coins_delta": self.coins_delta,
            "sniper_pinpoint_bonus": self.sniper_pinpoint_bonus,
            "fsm_state": self.fsm_state,
            "rule_id": self.rule_id,
            "is_positive": self.is_positive,
        }


class CortexRangeState(BaseModel):
    """Pure-Python runtime state managed by :class:`CortexRangePlugin`."""

    session_id: str = ""
    pipeline: str = ""
    policy: GamificationPolicy = "standard"
    equipped_weapon_id: str = "rifle"
    rifle_variant: RifleVariant = "m15"
    heavy_weapon_id: str = "bazooka"
    pistol_maps_to: Literal["UNCERTAIN", "FAIL"] = "UNCERTAIN"
    muted: bool = False
    reduced_motion: bool = False
    dwell_override_sec: Optional[float] = None

    score: int = 0
    coins: int = 0
    streak: int = 0
    best_streak: int = 0
    fsm_state: CalibrationFSMState = "CALIBRATED"
    active_arcade_tier: int = 0
    demotion_steps: int = 0
    rank_title: str = "Trainee"

    scans_rated: int = 0
    rated_item_tokens: list[str] = Field(default_factory=list)
    committed_item_tokens: list[str] = Field(default_factory=list)
    sentinels_seen: int = 0
    sentinels_passed: int = 0
    sniper_pinpoint_bonuses: int = 0
    voice_notes_recorded: int = 0
    reference_views: int = 0
    shots_by_weapon: dict[str, int] = Field(default_factory=dict)

    active_item_token: str = ""
    active_qc_task: str = ""
    active_target_mode: TargetMode = "single_core"
    active_has_existing_rating: bool = False
    active_dwell_required_sec: float = DWELL_SEC_PREPROC_2D
    active_page_entered_ts: float = 0.0

    shot_history: list[ShotHistoryEntry] = Field(default_factory=list)
    last_sentinel_feedback: Optional[SentinelFeedbackOverlay] = None
    feedback_seq: int = 0


def compute_required_dwell_sec(
    qc_task: str,
    targets: Sequence[TargetDescriptor] = (),
    *,
    target_count: Optional[int] = None,
    has_existing_rating: bool = False,
    override_sec: Optional[float] = None,
) -> float:
    """Compute the Inspection Dwell Gate duration (seconds) for an item.

    Rules:
        - Revisit (``has_existing_rating=True``): ``0.0s`` (no friction on edits).
        - Explicit ``override_sec``: clamped to ``>= 0.0``.
        - 68-facet surface workflow (``surface_68`` or ``count >= 50``): ``3.0s``.
        - 21-facet volumetric / 3D workflow (``volume_21`` or ``10 <= count < 50``
          or 3D task hint): ``2.5s``.
        - 2D / ``FS_preproc_workflow`` / single-rating / small custom tasks: ``1.5s``.
    """
    if has_existing_rating:
        return 0.0
    if override_sec is not None:
        return max(0.0, float(override_sec))

    count = len(targets) if targets else max(0, int(target_count or 0))
    task_lower = str(qc_task or "").strip().lower()

    if targets:
        mode = detect_target_mode(qc_task, targets)
        if mode == "surface_68":
            return DWELL_SEC_SURFACE_68
        if mode == "volume_21":
            return DWELL_SEC_VOLUME_3D
        if mode == "preproc_drones":
            return DWELL_SEC_PREPROC_2D

    if count >= 50 or "surface" in task_lower:
        return DWELL_SEC_SURFACE_68
    if count >= 10 or "volume" in task_lower or "parcellation" in task_lower or "3d" in task_lower:
        return DWELL_SEC_VOLUME_3D
    return DWELL_SEC_PREPROC_2D


def _resolve_scale_rating(preferred: str, scale: Sequence[str]) -> str:
    """Return ``preferred`` if present in ``scale``, else a safe fallback from ``scale``."""
    options = [str(s).strip() for s in scale if str(s).strip()] or ["PASS", "FAIL", "UNCERTAIN"]
    if preferred in options:
        return preferred
    upper_map = {opt.upper(): opt for opt in options}
    if preferred.upper() in upper_map:
        return upper_map[preferred.upper()]
    if "FAIL" in upper_map:
        return upper_map["FAIL"]
    return options[-1]


def build_weapon_action(
    weapon_id: str,
    *,
    qc_task: str,
    target_mode: TargetMode,
    target_id: Optional[str] = None,
    page_token: str = "",
    action_id: Optional[str] = None,
    scale: Sequence[str] = ("PASS", "FAIL", "UNCERTAIN"),
    pistol_maps_to: Literal["UNCERTAIN", "FAIL"] = "UNCERTAIN",
    scoped: bool = False,
    client_ts_ms: int = 0,
    page_dwell_ms: int = 0,
    source: str = "cortex_range",
) -> PluginAction:
    """Map firing any of the 7 canonical weapons into a validated Tier-2 ``PluginAction``.

    Args:
        weapon_id: Canonical arsenal weapon ID (``pistol``, ``rifle``, ``sniper``,
            ``bazooka``, ``tank``, ``torpedo``, ``f35``).
        qc_task: Active QC task identifier.
        target_mode: Detected staging mode for the active workflow.
        target_id: Specific facet/nucleus/drone ID struck (required for non-heavy
            multi-facet shots).
        page_token: Opaque item token of the active scan.
        action_id: Optional idempotency token (auto-generated UUID if omitted).
        scale: Allowed rating values on this task.
        pistol_maps_to: Verdict assigned to ``pistol`` (``'UNCERTAIN'`` default,
            or ``'FAIL'`` when configured by coordinator).
        scoped: ``True`` if Optical Sniper Scope was engaged on the shot.
        client_ts_ms: Optional client UTC timestamp in milliseconds.
        page_dwell_ms: Optional elapsed dwell time in milliseconds.
        source: Originating plugin source identifier.

    Returns:
        Validated frozen :class:`PluginAction` (``SetBulkFacetsAction``,
        ``SetRatingAction``, or ``FlagRegionAction``).
    """
    spec = get_weapon_spec(weapon_id)
    resolved_action_id = action_id or f"cr_{uuid.uuid4().hex[:12]}"
    preferred_verdict = pistol_maps_to if spec.weapon_id == "pistol" else spec.default_verdict
    verdict = _resolve_scale_rating(preferred_verdict, scale)

    is_heavy = spec.weapon_class == "heavy_bulk"
    is_pinpoint = spec.weapon_class == "sniper" or bool(scoped)
    precision: Literal["standard", "pinpoint"] = "pinpoint" if is_pinpoint else "standard"

    if is_heavy:
        if target_mode == "single_core":
            return SetRatingAction(
                action_id=resolved_action_id,
                source=source,
                page_token=page_token,
                qc_task=qc_task,
                rating=verdict,
                weapon_class="heavy_bulk",
                confidence="high",
                precision="standard",
                target_scope="whole_brain_bulk",
                client_ts_ms=max(0, int(client_ts_ms)),
                page_dwell_ms=max(0, int(page_dwell_ms)),
            )
        return SetBulkFacetsAction(
            action_id=resolved_action_id,
            source=source,
            page_token=page_token,
            qc_task=qc_task,
            rating=verdict,
            facet_ids=(),
            weapon_class="heavy_bulk",
            confidence="high",
            precision="standard",
            target_scope="whole_brain_bulk",
            client_ts_ms=max(0, int(client_ts_ms)),
            page_dwell_ms=max(0, int(page_dwell_ms)),
        )

    if target_mode == "single_core":
        return SetRatingAction(
            action_id=resolved_action_id,
            source=source,
            page_token=page_token,
            qc_task=qc_task,
            rating=verdict,
            weapon_class=spec.weapon_class,
            confidence=spec.default_confidence,
            precision=precision,
            target_scope="single_task",
            client_ts_ms=max(0, int(client_ts_ms)),
            page_dwell_ms=max(0, int(page_dwell_ms)),
        )

    resolved_target = str(target_id or "").strip()
    if not resolved_target:
        raise ValueError(f"target_id is required when firing {weapon_id!r} in {target_mode!r} mode.")

    return FlagRegionAction(
        action_id=resolved_action_id,
        source=source,
        page_token=page_token,
        qc_task=qc_task,
        target_id=resolved_target,
        rating=verdict,
        undo=False,
        weapon_class=spec.weapon_class,
        confidence=spec.default_confidence,
        precision=precision,
        target_scope="pinpoint_facet" if is_pinpoint else "region_or_facet",
        client_ts_ms=max(0, int(client_ts_ms)),
        page_dwell_ms=max(0, int(page_dwell_ms)),
    )


def build_undo_action(
    shot: ShotHistoryEntry,
    *,
    page_token: Optional[str] = None,
    action_id: Optional[str] = None,
    scale: Sequence[str] = ("PASS", "FAIL", "UNCERTAIN"),
    client_ts_ms: int = 0,
    page_dwell_ms: int = 0,
    source: str = "cortex_range",
) -> PluginAction:
    """Build the canonical Tier-2 undo action reverting ``shot`` (``Z`` Undo)."""
    resolved_action_id = action_id or f"cr_undo_{uuid.uuid4().hex[:12]}"
    resolved_token = page_token if page_token is not None else shot.item_token

    if shot.is_bulk and shot.target_mode != "single_core":
        pass_rating = _resolve_scale_rating("PASS", scale)
        return SetBulkFacetsAction(
            action_id=resolved_action_id,
            source=source,
            page_token=resolved_token,
            qc_task=shot.qc_task,
            rating=pass_rating,
            facet_ids=(),
            confidence="explicit_pass",
            precision="standard",
            target_scope="whole_brain_bulk",
            client_ts_ms=max(0, int(client_ts_ms)),
            page_dwell_ms=max(0, int(page_dwell_ms)),
        )

    return FlagRegionAction(
        action_id=resolved_action_id,
        source=source,
        page_token=resolved_token,
        qc_task=shot.qc_task,
        target_id=shot.target_id,
        rating=shot.previous_rating,
        undo=shot.previous_rating is None,
        confidence="high",
        precision="standard",
        target_scope="single_task" if shot.target_mode == "single_core" else "region_or_facet",
        client_ts_ms=max(0, int(client_ts_ms)),
        page_dwell_ms=max(0, int(page_dwell_ms)),
    )


def build_confirm_action(
    *,
    has_flagged: bool,
    direction: Literal["next", "previous"] = "next",
    page_token: str = "",
    action_id: Optional[str] = None,
    client_ts_ms: int = 0,
    page_dwell_ms: int = 0,
    source: str = "cortex_range",
) -> CommitAndNavigateAction:
    """Build the canonical commit-and-navigate action for Default-PASS / Flagged scans."""
    return CommitAndNavigateAction(
        action_id=action_id or f"cr_commit_{uuid.uuid4().hex[:12]}",
        source=source,
        page_token=page_token,
        direction=direction,
        explicit_all_clear=not has_flagged,
        confidence="explicit_pass" if not has_flagged else "high",
        target_scope="single_task",
        client_ts_ms=max(0, int(client_ts_ms)),
        page_dwell_ms=max(0, int(page_dwell_ms)),
    )


def _import_streamlit(st_module: Any | None = None) -> Any | None:
    """Safely return an explicit or imported ``streamlit`` module."""
    if st_module is not None:
        return st_module
    try:
        import streamlit as st
    except Exception:
        return None
    return st


def _route_voice_note_blob_best_effort(payload: dict[str, Any], ctx: RenderContext) -> tuple[bool, Optional[str]]:
    """Route a Walkie-Talkie ``voice_note_blob`` payload through any registered handler.

    Checks ``ctx.extra.get("on_voice_note_blob")`` and ``ctx.extra.get("voice_note_handler")``
    first, then lazily probes ``components.qc_viewer.handle_voice_note_blob`` when available.
    Never raises.
    """
    extra_cb = ctx.extra.get("on_voice_note_blob") or ctx.extra.get("voice_note_handler")
    if callable(extra_cb):
        try:
            extra_cb(payload)
            return True, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Walkie-Talkie callback failed: %s", exc)
            return False, str(exc)

    try:
        from components import qc_viewer  # type: ignore[import-not-found]

        viewer_handler = getattr(qc_viewer, "handle_voice_note_blob", None)
        if callable(viewer_handler):
            viewer_handler(payload)
            return True, None
    except Exception as exc:  # noqa: BLE001
        logger.debug("qc_viewer.handle_voice_note_blob unavailable or failed: %s", exc)

    return False, None


class CortexRangePlugin(BaseGamificationPlugin):
    """Flagship first-person anatomical 3D neuro-QC range plugin."""

    embeds_panel_controls: bool = True

    _metadata: PluginMetadata = PluginMetadata(
        plugin_id="cortex_range",
        display_name="Cortex Range FPS",
        version="1.0.0",
        description=(
            "First-person 3D anatomical neuro-QC range with 7-tier semantic arsenal, "
            "optical Sniper X-Ray scope, Default-PASS dwell gate, and Walkie-Talkie voice notes."
        ),
        author="Nipoppy QC-Studio",
        supported_slots=(
            SlotId.LANDING_CONFIG,
            SlotId.SIDEBAR_COMPACT,
            SlotId.HUD_TOP,
            SlotId.SIDE_PANEL_RIGHT,
            SlotId.SUMMARY_RECAP,
        ),
        supports_standalone_arcade=True,
        supports_non_violent_policy=True,
        default_panel_ratio=0.42,
        requires_webgl=False,
    )

    def __init__(self) -> None:
        super().__init__()
        self._state = CortexRangeState()
        self._seen_action_order: deque[str] = deque()
        self._seen_action_ids: set[str] = set()
        self._seen_voice_order: deque[str] = deque()
        self._seen_voice_keys: set[str] = set()
        self._last_region_flag_sig: Optional[tuple[str, str, str]] = None

    @property
    def state(self) -> CortexRangeState:
        """Return the current pure-Python runtime state model."""
        return self._state

    def configure(self, config: dict[str, Any]) -> None:
        """Apply optional plugin configuration prior to or during a session."""
        super().configure(config)
        cfg = dict(config or {})

        policy = str(cfg.get("policy", "")).strip().lower()
        if policy in ("standard", "non_violent"):
            self._state.policy = policy  # type: ignore[assignment]

        pistol_map = str(cfg.get("pistol_maps_to", "")).strip().upper()
        if pistol_map in ("UNCERTAIN", "FAIL"):
            self._state.pistol_maps_to = pistol_map  # type: ignore[assignment]

        rifle_var = str(cfg.get("rifle_variant", "")).strip().lower()
        if rifle_var in ("m15", "ak47"):
            self._state.rifle_variant = rifle_var  # type: ignore[assignment]

        default_weapon = str(cfg.get("default_weapon", "")).strip().lower()
        if default_weapon in ARSENAL_BY_ID:
            self._state.equipped_weapon_id = default_weapon
            if default_weapon in HEAVY_WEAPON_IDS:
                self._state.heavy_weapon_id = default_weapon

        if "muted" in cfg:
            self._state.muted = bool(cfg["muted"])
        if "reduced_motion" in cfg:
            self._state.reduced_motion = bool(cfg["reduced_motion"])
        if "dwell_override_sec" in cfg and cfg["dwell_override_sec"] is not None:
            self._state.dwell_override_sec = max(0.0, float(cfg["dwell_override_sec"]))

    # ---------- Pure-Python Event State Machine ----------

    def handle_event(self, event: AnyGamificationEvent) -> PluginEffect:
        """Process any canonical lifecycle event in pure Python without Streamlit.

        Updates score, coins, streak, Sentinel feedback overlay, loadout counters,
        shot history, and Inspection Dwell Gate metadata.
        """
        if isinstance(event, SessionStartedEvent):
            self._state.session_id = event.session_id
            self._state.pipeline = event.pipeline
            self._state.policy = event.policy
            self._state.scans_rated = 0
            self._state.rated_item_tokens = []
            self._state.committed_item_tokens = []
            self._state.sentinels_seen = 0
            self._state.sentinels_passed = 0
            self._state.sniper_pinpoint_bonuses = 0
            self._state.voice_notes_recorded = 0
            self._state.streak = 0
            self._state.best_streak = 0
            self._state.shots_by_weapon = {}
            self._state.shot_history = []
            self._state.last_sentinel_feedback = None
            self._last_region_flag_sig = None
            return PluginEffect(telemetry_patch={"plugin_id": "cortex_range", "policy": event.policy})

        if isinstance(event, ItemLoadedEvent):
            self._state.active_item_token = event.item_token
            self._state.active_qc_task = event.qc_task
            self._state.active_has_existing_rating = bool(event.has_existing_rating)
            self._state.active_dwell_required_sec = compute_required_dwell_sec(
                event.qc_task,
                target_count=event.target_count,
                has_existing_rating=event.has_existing_rating,
                override_sec=self._state.dwell_override_sec,
            )
            self._state.active_page_entered_ts = time.time()
            self._state.shot_history = []
            self._last_region_flag_sig = None

            # Keep a post-commit Sentinel feedback banner visible for one loaded scan, then expire.
            fb = self._state.last_sentinel_feedback
            if fb is not None:
                if fb.ttl_items > 0:
                    self._state.last_sentinel_feedback = fb.model_copy(update={"ttl_items": fb.ttl_items - 1})
                else:
                    self._state.last_sentinel_feedback = None
            return PluginEffect()

        if isinstance(event, RegionFlaggedEvent):
            if event.rating is None:
                self._last_region_flag_sig = None
                self._clear_shots_for_target(event.target_id, item_token=event.item_token, qc_task=event.qc_task)
                self._rollback_uncommitted_item_token(event.item_token)
                return PluginEffect(sound_cue="undo")

            w_cls = str(event.weapon_class or "rifle")
            self._state.shots_by_weapon[w_cls] = self._state.shots_by_weapon.get(w_cls, 0) + 1
            self._last_region_flag_sig = (str(event.item_token or ""), str(event.qc_task or ""), w_cls)
            self._state.shot_history.append(
                ShotHistoryEntry(
                    item_token=event.item_token,
                    qc_task=event.qc_task,
                    target_id=event.target_id,
                    target_mode=self._state.active_target_mode,
                    weapon_id=self._weapon_id_for_class(w_cls),
                    weapon_class=w_cls,
                    rating=event.rating,
                    previous_rating=None,
                    is_bulk=False,
                )
            )
            return PluginEffect(sound_cue=w_cls)

        if isinstance(event, RatingSubmittedEvent):
            has_final = event.final_qc is not None and str(event.final_qc).strip() != ""
            has_facet_vals = any(v is not None and str(v).strip() != "" for v in (event.ratings or {}).values())
            if not has_final and not has_facet_vals:
                self._last_region_flag_sig = None
                self._state.shot_history = [
                    s
                    for s in self._state.shot_history
                    if not ((not event.item_token or s.item_token == event.item_token) and (not event.qc_task or s.qc_task == event.qc_task))
                ]
                self._rollback_uncommitted_item_token(event.item_token)
                return PluginEffect()

            self._record_rated_item_token(
                event.item_token or f"__anon_{event.qc_task}",
                committed=event.confidence == "explicit_pass",
            )
            if event.weapon_class:
                w_cls = str(event.weapon_class)
                sig = (str(event.item_token or ""), str(event.qc_task or ""), w_cls)
                is_paired_region_rollup = self._last_region_flag_sig == sig and event.target_scope in (
                    "region_or_facet",
                    "pinpoint_facet",
                )
                self._last_region_flag_sig = None
                if not is_paired_region_rollup:
                    self._state.shots_by_weapon[w_cls] = self._state.shots_by_weapon.get(w_cls, 0) + 1
                    if event.target_scope == "whole_brain_bulk":
                        self._state.shot_history.append(
                            ShotHistoryEntry(
                                item_token=event.item_token,
                                qc_task=event.qc_task,
                                target_id=event.qc_task,
                                target_mode=self._state.active_target_mode,
                                weapon_id=self._state.heavy_weapon_id,
                                weapon_class="heavy_bulk",
                                rating=str(event.final_qc or "FAIL"),
                                is_bulk=True,
                            )
                        )
                    elif event.target_scope == "single_task" and event.confidence != "explicit_pass":
                        self._state.shot_history.append(
                            ShotHistoryEntry(
                                item_token=event.item_token,
                                qc_task=event.qc_task,
                                target_id=event.qc_task,
                                target_mode="single_core",
                                weapon_id=self._weapon_id_for_class(w_cls),
                                weapon_class=w_cls,
                                rating=str(event.final_qc or "FAIL"),
                                is_bulk=False,
                            )
                        )
            else:
                self._last_region_flag_sig = None
            if event.confidence == "explicit_pass":
                return PluginEffect(sound_cue="all_clear")
            return PluginEffect()

        if isinstance(event, SentinelEvaluatedEvent):
            self._state.sentinels_seen += 1
            self._state.score = int(event.new_calibration_score)
            self._state.coins = max(0, self._state.coins + int(event.coins_delta))
            self._state.fsm_state = event.fsm_state
            self._state.sniper_pinpoint_bonuses += int(event.sniper_pinpoint_bonus)
            self._state.demotion_steps = max(0, self._state.demotion_steps + int(event.demotion_steps_delta))

            is_positive = event.outcome in POSITIVE_SENTINEL_OUTCOMES
            if is_positive:
                self._state.sentinels_passed += 1
                self._state.streak += 1
                self._state.best_streak = max(self._state.best_streak, self._state.streak)
                bonus_txt = f" (+{event.sniper_pinpoint_bonus} Sniper Pinpoint!)" if event.sniper_pinpoint_bonus > 0 else ""
                toast = f"🎯 Calibration Verified ({event.outcome}): {event.score_delta:+d} pts, {event.coins_delta:+d} coins{bonus_txt}"
                sound_cue = "sentinel_verified"
            else:
                self._state.streak = 0
                toast = f"⚠️ Calibration Review ({event.outcome}): {event.score_delta:+d} pts — inspect Reference Guide."
                sound_cue = "sentinel_missed"

            self._state.feedback_seq += 1
            self._state.last_sentinel_feedback = SentinelFeedbackOverlay(
                seq=self._state.feedback_seq,
                outcome=event.outcome,
                difficulty=event.difficulty,
                score_delta=event.score_delta,
                coins_delta=event.coins_delta,
                sniper_pinpoint_bonus=event.sniper_pinpoint_bonus,
                fsm_state=event.fsm_state,
                rule_id=event.rule_id,
                is_positive=is_positive,
                ttl_items=1,
            )
            return PluginEffect(
                toast=toast,
                sound_cue=sound_cue,
                telemetry_patch={
                    "last_sentinel_outcome": event.outcome,
                    "calibration_score": self._state.score,
                    "fsm_state": self._state.fsm_state,
                },
            )

        if isinstance(event, RemediationStateChangedEvent):
            self._state.fsm_state = event.new_state
            self._state.score = int(event.calibration_score)
            self._state.demotion_steps = max(0, int(event.demotion_steps))
            self._state.active_arcade_tier = max(0, min(6, int(event.active_arcade_tier)))
            self._state.rank_title = get_rank_title_for_tier(self._state.active_arcade_tier)
            if event.new_state == "CALIBRATED" and event.previous_state != "CALIBRATED":
                return PluginEffect(toast="✅ Calibration Restored — Full Standalone Arcade Arsenal Ready!")
            if event.new_state in ("REMEDIATION", "ESCALATED_ALERT"):
                return PluginEffect(toast=f"🛡️ Calibration Standing: {event.new_state.replace('_', ' ')} (All 7 Real QC weapons remain unlocked)")
            return PluginEffect()

        if isinstance(event, RuleReferenceRequestedEvent):
            self._state.reference_views += 1
            return PluginEffect()

        if isinstance(event, NoteEditedEvent):
            if event.via_voice:
                self._state.voice_notes_recorded += 1
            return PluginEffect()

        if isinstance(event, NavigationEvent):
            self._last_region_flag_sig = None
            self._state.shot_history = []
            if event.committed and event.from_item_token:
                self._record_rated_item_token(event.from_item_token, committed=True)
            return PluginEffect()

        if isinstance(event, SessionCompletedEvent):
            self._state.scans_rated = max(self._state.scans_rated, int(event.total_real_scans_rated))
            self._state.sentinels_seen = max(self._state.sentinels_seen, int(event.total_sentinels_seen))
            self._state.sentinels_passed = max(self._state.sentinels_passed, int(event.total_sentinels_passed))
            self._state.score = int(event.final_calibration_score)
            self._state.fsm_state = event.final_fsm_state
            return PluginEffect(telemetry_patch=self.get_telemetry_snapshot())

        return PluginEffect()

    def on_session_start(self, event: SessionStartedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_item_loaded(self, event: ItemLoadedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_rating_submitted(self, event: RatingSubmittedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_region_flagged(self, event: RegionFlaggedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_remediation_state_changed(self, event: RemediationStateChangedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_rule_reference_requested(self, event: RuleReferenceRequestedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_note_edited(self, event: NoteEditedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_navigation(self, event: NavigationEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    def on_session_complete(self, event: SessionCompletedEvent) -> Optional[PluginEffect]:
        return self.handle_event(event)

    # ---------- Internal State & Dedup Helpers ----------

    def _record_rated_item_token(self, item_token: str, *, committed: bool = False) -> None:
        """Track unique committed/rated item tokens so repeated shots never inflate ``scans_rated``."""
        tok = str(item_token or "").strip()
        if not tok:
            return
        if committed and tok not in self._state.committed_item_tokens:
            self._state.committed_item_tokens.append(tok)
        if tok not in self._state.rated_item_tokens:
            self._state.rated_item_tokens.append(tok)
        self._state.scans_rated = max(self._state.scans_rated, len(self._state.rated_item_tokens))

    def _rollback_uncommitted_item_token(
        self,
        item_token: str,
        *,
        state: Optional[CortexRangeState] = None,
    ) -> None:
        """Roll back an uncommitted item token once all active flags/shots on it are undone."""
        target_state = state if isinstance(state, CortexRangeState) else self._state
        tok = str(item_token or "").strip()
        if not tok or tok in target_state.committed_item_tokens:
            return
        if any(s.item_token == tok for s in target_state.shot_history):
            return
        if tok in target_state.rated_item_tokens:
            target_state.rated_item_tokens.remove(tok)
            target_state.scans_rated = len(target_state.rated_item_tokens)

    def _weapon_id_for_class(self, weapon_class: str) -> str:
        if weapon_class == "heavy_bulk":
            return self._state.heavy_weapon_id
        if weapon_class in ARSENAL_BY_ID:
            return weapon_class
        return self._state.equipped_weapon_id

    def _clear_shots_for_target(
        self,
        target_id: str,
        *,
        item_token: Optional[str] = None,
        qc_task: Optional[str] = None,
    ) -> None:
        """Remove shot history entries for a target that has been reverted to unflagged."""
        self._state.shot_history = [
            s
            for s in self._state.shot_history
            if not (s.target_id == target_id and (not item_token or s.item_token == item_token) and (not qc_task or s.qc_task == qc_task))
        ]

    def _mark_action_seen(self, action_id: str) -> bool:
        """Return ``True`` if ``action_id`` is new, else ``False`` (duplicate)."""
        if action_id in self._seen_action_ids:
            return False
        if len(self._seen_action_order) >= _MAX_DEDUP_IDS:
            evicted = self._seen_action_order.popleft()
            self._seen_action_ids.discard(evicted)
        self._seen_action_order.append(action_id)
        self._seen_action_ids.add(action_id)
        return True

    def _mark_voice_seen(self, voice_key: str) -> bool:
        """Return ``True`` if ``voice_key`` is new, else ``False`` (duplicate)."""
        if voice_key in self._seen_voice_keys:
            return False
        if len(self._seen_voice_order) >= _MAX_DEDUP_IDS:
            evicted = self._seen_voice_order.popleft()
            self._seen_voice_keys.discard(evicted)
        self._seen_voice_order.append(voice_key)
        self._seen_voice_keys.add(voice_key)
        return True

    def _sync_from_context(self, ctx: RenderContext) -> None:
        """Synchronize non-sensitive runtime fields from ``RenderContext``."""
        self._state.policy = ctx.policy
        if ctx.qc_task:
            self._state.active_qc_task = ctx.qc_task
        if ctx.targets:
            self._state.active_target_mode = detect_target_mode(ctx.qc_task, ctx.targets)
        if ctx.item_token and ctx.item_token != self._state.active_item_token:
            self._state.active_item_token = ctx.item_token
            self._state.active_page_entered_ts = time.time()
            self._state.shot_history = []
            has_existing = any(t.current_rating is not None for t in ctx.targets)
            self._state.active_has_existing_rating = has_existing
            self._state.active_dwell_required_sec = compute_required_dwell_sec(
                ctx.qc_task,
                ctx.targets,
                has_existing_rating=has_existing,
                override_sec=self._state.dwell_override_sec,
            )

        if ctx.profile is not None:
            self._state.coins = max(0, int(ctx.profile.arcade.coins))
            self._state.rank_title = ctx.profile.arcade.rank_title
            self._state.active_arcade_tier = int(ctx.profile.arcade.active_arcade_tier)
            self._state.demotion_steps = max(0, int(ctx.profile.arcade.demotion_steps))
            self._state.fsm_state = ctx.profile.calibration.fsm_state
            self._state.score = int(ctx.profile.calibration.calibration_score)
            self._state.muted = bool(ctx.profile.preferences.muted)
            self._state.reduced_motion = bool(ctx.profile.preferences.reduced_motion)

        sentinel_summary = ctx.extra.get("sentinel_state")
        if isinstance(sentinel_summary, dict):
            fsm = sentinel_summary.get("fsm_state")
            if fsm in ("CALIBRATED", "WATCH", "REMEDIATION", "ESCALATED_ALERT"):
                self._state.fsm_state = fsm
            cal_score = sentinel_summary.get("calibration_score")
            if isinstance(cal_score, (int, float)) and not isinstance(cal_score, bool):
                self._state.score = int(cal_score)
            demotion = sentinel_summary.get("demotion_steps")
            if isinstance(demotion, (int, float)) and not isinstance(demotion, bool):
                self._state.demotion_steps = max(0, int(demotion))

        if isinstance(ctx.extra.get("muted"), bool):
            self._state.muted = ctx.extra["muted"]

    def _apply_local_pref_update(self, action: UpdatePluginPrefAction) -> None:
        """Mirror preference updates into local plugin state immediately."""
        key = str(action.key or "").strip()
        if key == "muted":
            self._state.muted = bool(action.value)
        elif key == "reduced_motion":
            self._state.reduced_motion = bool(action.value)
        elif key == "rifle_variant" and str(action.value) in ("m15", "ak47"):
            self._state.rifle_variant = str(action.value)  # type: ignore[assignment]
        elif key == "policy" and str(action.value) in ("standard", "non_violent"):
            self._state.policy = str(action.value)  # type: ignore[assignment]
        elif key == "equipped_weapon_id" and str(action.value) in ARSENAL_BY_ID:
            wid = str(action.value)
            self._state.equipped_weapon_id = wid
            if wid in HEAVY_WEAPON_IDS:
                self._state.heavy_weapon_id = wid
        elif key == "heavy_weapon_id" and str(action.value) in HEAVY_WEAPON_IDS:
            self._state.heavy_weapon_id = str(action.value)

    def build_viewport_payload(self, ctx: RenderContext) -> dict[str, Any]:
        """Build the privacy-safe payload passed to ``qc_studio.cortex_range_fps``."""
        self._sync_from_context(ctx)
        has_existing = self._state.active_has_existing_rating or any(t.current_rating is not None for t in ctx.targets)
        dwell_required = compute_required_dwell_sec(
            ctx.qc_task,
            ctx.targets,
            has_existing_rating=has_existing,
            override_sec=self._state.dwell_override_sec,
        )
        self._state.active_dwell_required_sec = dwell_required

        dwell_elapsed = 0.0
        if self._state.active_page_entered_ts > 0:
            dwell_elapsed = max(0.0, time.time() - self._state.active_page_entered_ts)

        slot_token = str(ctx.extra.get("slot_token") or ctx.item_token or "")
        fb = self._state.last_sentinel_feedback

        return build_renderer_payload(
            page_token=str(ctx.item_token or ""),
            slot_token=slot_token,
            qc_task=ctx.qc_task,
            pipeline=ctx.pipeline,
            targets=ctx.targets,
            policy=ctx.policy,
            mode=ctx.mode,
            active_arcade_tier=self._state.active_arcade_tier,
            equipped_weapon_id=self._state.equipped_weapon_id,
            rifle_variant=self._state.rifle_variant,
            heavy_weapon_id=self._state.heavy_weapon_id,
            pistol_maps_to=self._state.pistol_maps_to,
            dwell_required_sec=dwell_required,
            dwell_elapsed_sec=dwell_elapsed,
            page_confirmed=bool(ctx.extra.get("page_confirmed", False)),
            is_revisit=has_existing,
            muted=self._state.muted,
            reduced_motion=self._state.reduced_motion,
            gamification_keys_enabled=bool(ctx.extra.get("gamification_keys_enabled", True)),
            panel_ratio=ctx.panel_ratio,
            undo_depth=len(self._state.shot_history),
            hud_stats={
                "coins": self._state.coins,
                "score": self._state.score,
                "streak": self._state.streak,
                "fsm_state": self._state.fsm_state,
                "rank_title": self._state.rank_title,
                "active_arcade_tier": self._state.active_arcade_tier,
                "demotion_steps": self._state.demotion_steps,
            },
            sentinel_feedback=fb.to_client_dict() if fb is not None else None,
            voice_enabled=bool(ctx.extra.get("voice_enabled", True)),
        )

    def build_undo_last_shot_action(
        self,
        state: Optional[CortexRangeState] = None,
        *,
        qc_task: Optional[str] = None,
        page_token: Optional[str] = None,
        scale: Sequence[str] = ("PASS", "FAIL", "UNCERTAIN"),
        current_ratings: Optional[Mapping[str, Any]] = None,
    ) -> Optional[PluginAction]:
        """Pop the most recent shot for the active task and return its undo ``PluginAction``.

        Supports both zero-argument calls and ``qc_viewer`` keyboard-``Z`` invocations
        passing ``state``, ``qc_task``, ``page_token``, and optional ``current_ratings``
        fallback clearing the most recently flagged target when shot history is empty.
        """
        target_state = state if isinstance(state, CortexRangeState) else self._state
        resolved_task = str(qc_task or target_state.active_qc_task or "").strip()
        resolved_token = page_token if page_token is not None else target_state.active_item_token
        options = [str(s).strip() for s in scale if str(s).strip()] or ["PASS", "FAIL", "UNCERTAIN"]
        pass_val = "PASS" if "PASS" in options else options[0]

        if target_state.shot_history:
            for idx in range(len(target_state.shot_history) - 1, -1, -1):
                entry = target_state.shot_history[idx]
                if qc_task and entry.qc_task != resolved_task:
                    continue
                if page_token and entry.item_token and entry.item_token != page_token:
                    continue
                if (
                    isinstance(current_ratings, Mapping)
                    and not entry.is_bulk
                    and entry.target_id in current_ratings
                    and (current_ratings[entry.target_id] is None or str(current_ratings[entry.target_id]).strip() in ("", pass_val))
                ):
                    target_state.shot_history.pop(idx)
                    continue
                last_shot = target_state.shot_history.pop(idx)
                reverts_to_unrated = (not last_shot.is_bulk or last_shot.target_mode == "single_core") and last_shot.previous_rating is None
                if reverts_to_unrated:
                    target_state.shot_history = [
                        s
                        for s in target_state.shot_history
                        if not (s.item_token == last_shot.item_token and s.qc_task == last_shot.qc_task and s.target_id == last_shot.target_id)
                    ]
                    self._rollback_uncommitted_item_token(last_shot.item_token or str(resolved_token or ""), state=target_state)
                return build_undo_action(last_shot, page_token=page_token, scale=scale)

        if isinstance(current_ratings, Mapping):
            flagged_targets = [
                (str(tid).strip(), str(val).strip())
                for tid, val in current_ratings.items()
                if str(tid).strip() and val is not None and str(val).strip() and str(val).strip() != pass_val
            ]
            if flagged_targets:
                if len(flagged_targets) == 1:
                    self._rollback_uncommitted_item_token(str(resolved_token or ""), state=target_state)
                last_tid, _ = flagged_targets[-1]
                is_single = (target_state.active_target_mode == "single_core") or (
                    len(current_ratings) == 1 and bool(resolved_task) and last_tid == resolved_task
                )
                return FlagRegionAction(
                    action_id=f"cr_undo_{uuid.uuid4().hex[:12]}",
                    source="cortex_range",
                    page_token=str(resolved_token or ""),
                    qc_task=resolved_task or last_tid,
                    target_id=last_tid,
                    rating=None,
                    undo=True,
                    confidence="high",
                    precision="standard",
                    target_scope="single_task" if is_single else "region_or_facet",
                )

        return None

    # ---------- Slot Renderers ----------

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """Render the requested UI slot cleanly with graceful mock/headless fallback."""
        self._sync_from_context(ctx)
        ui = container if container is not None else _import_streamlit()
        if ui is None:
            return PluginEffect()

        if ctx.slot == SlotId.SIDE_PANEL_RIGHT:
            return self._render_side_panel_right(ctx, ui)
        if ctx.slot == SlotId.HUD_TOP:
            return self._render_hud_top(ctx, ui)
        if ctx.slot == SlotId.LANDING_CONFIG:
            return self._render_landing_config(ctx, ui)
        if ctx.slot == SlotId.SIDEBAR_COMPACT:
            return self._render_sidebar_compact(ctx, ui)
        if ctx.slot == SlotId.SUMMARY_RECAP:
            return self._render_summary_recap(ctx, ui)
        return PluginEffect()

    def _render_side_panel_right(self, ctx: RenderContext, ui: Any) -> PluginEffect:
        """Mount the persistent 3D Cortex Range FPS viewport and process triggers."""
        payload = self.build_viewport_payload(ctx)
        st_mod = _import_streamlit()
        triggers = mount_cortex_range_viewport(
            payload,
            key=CORTEX_RANGE_COMPONENT_KEY,
            st_module=st_mod,
        )

        actions_out: list[PluginAction] = []
        toast_msg: Optional[str] = None
        request_rerun = False

        if triggers is None:
            # Graceful fallback when st.components.v2 is unavailable (e.g., minimal test stub).
            actions_out.extend(self._render_fallback_side_panel(ctx, ui, payload))
        else:
            if triggers.plugin_action is not None:
                try:
                    parsed = parse_plugin_action(triggers.plugin_action)
                    if self._mark_action_seen(parsed.action_id):
                        if isinstance(parsed, UpdatePluginPrefAction):
                            self._apply_local_pref_update(parsed)
                        elif isinstance(parsed, (FlagRegionAction, SetBulkFacetsAction, SetRatingAction)) and parsed.weapon_class:
                            self._state.equipped_weapon_id = self._weapon_id_for_class(parsed.weapon_class)
                        actions_out.append(parsed)
                        request_rerun = True
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Ignoring invalid Cortex Range plugin_action payload: %s", exc)

            if triggers.voice_note_blob is not None:
                blob = triggers.voice_note_blob
                voice_key = f"{blob.get('slot_token', '')}:{blob.get('recorded_at_ms', '')}:{blob.get('size_bytes', '')}"
                if self._mark_voice_seen(voice_key):
                    prev_voice_count = self._state.voice_notes_recorded
                    routed, err = _route_voice_note_blob_best_effort(blob, ctx)
                    if self._state.voice_notes_recorded == prev_voice_count:
                        self._state.voice_notes_recorded += 1
                    if err:
                        toast_msg = f"⚠️ Walkie-Talkie note warning: {err}"
                    elif routed:
                        toast_msg = "📻 Walkie-Talkie voice note captured (16 kHz WAV)"
                    else:
                        toast_msg = "📻 Walkie-Talkie voice note received"

        return PluginEffect(
            actions=tuple(actions_out),
            toast=toast_msg,
            request_rerun=request_rerun or bool(actions_out),
        )

    def _render_fallback_side_panel(self, ctx: RenderContext, ui: Any, payload: dict[str, Any]) -> list[PluginAction]:
        """Minimal native Streamlit controls when ``st.components.v2`` is unavailable."""
        actions: list[PluginAction] = []
        mode_label = payload["target_mode"].replace("_", " ").title()
        ui.markdown(f"### 🎯 Cortex Range FPS · `{mode_label}`")
        weapons = get_qc_weapons(ctx.policy)
        equipped = next((w for w in weapons if w.weapon_id == self._state.equipped_weapon_id), weapons[0])
        ui.caption(f"Equipped: **{equipped.display_name}** · Policy: `{ctx.policy}` · Dwell: `{payload['dwell_required_sec']:.1f}s`")

        flagged = [t for t in ctx.targets if t.current_rating in ("FAIL", "UNCERTAIN")]
        if flagged:
            chip_text = " ".join(f"`{t.target_id} ({t.current_rating})`" for t in flagged[:12])
            ui.markdown(f"**Flagged ({len(flagged)}):** {chip_text}")
        else:
            ui.info("🟢 STATUS: ALL CLEAR (PASS) — Pending Confirm")

        cols = ui.columns(len(SPLIT_RATIO_PRESETS))
        for col, ratio in zip(cols, SPLIT_RATIO_PRESETS):
            pct = int(round(ratio * 100))
            with col:
                if ui.button(f"{pct}%", key=f"cr_fb_ratio_{pct}"):
                    actions.append(
                        UpdatePluginPrefAction(
                            action_id=f"cr_ratio_{pct}_{uuid.uuid4().hex[:8]}",
                            source="cortex_range",
                            page_token=str(ctx.item_token or ""),
                            key="panel_ratio",
                            value=ratio,
                        )
                    )
        return actions

    def _render_hud_top(self, ctx: RenderContext, ui: Any) -> PluginEffect:
        """Render the compact top tactical telemetry strip."""
        flagged = [t for t in ctx.targets if t.current_rating in ("FAIL", "UNCERTAIN")]
        has_fail = any(t.current_rating == "FAIL" for t in flagged)
        has_unc = any(t.current_rating == "UNCERTAIN" for t in flagged)
        if has_fail:
            status_badge = f"🔴 FAIL ({len(flagged)})"
        elif has_unc:
            status_badge = f"🟠 UNCERTAIN ({len(flagged)})"
        else:
            status_badge = "🟢 ALL CLEAR (PASS)"

        keys_pill = "🔫 FPS KEYS (Alt+G)" if ctx.extra.get("gamification_keys_enabled", True) else "⌨️ CORE KEYS (Alt+G)"
        weapons = get_qc_weapons(ctx.policy)
        equipped = next((w for w in weapons if w.weapon_id == self._state.equipped_weapon_id), weapons[0])
        equipped_label = equipped.display_name
        if equipped.weapon_id == "rifle" and ctx.policy == "standard":
            equipped_label = "AK-47 Tactical Rifle" if self._state.rifle_variant == "ak47" else "M15 Tactical Rifle"
        ui.markdown(
            f"**Cortex Range FPS** · {status_badge} · `{equipped_label}` · "
            f"🪙 **{self._state.coins}** · 🔥 **{self._state.streak}** · "
            f"Calib: `{self._state.fsm_state}` · `{keys_pill}`"
        )
        return PluginEffect()

    def _render_landing_config(self, ctx: RenderContext, ui: Any) -> PluginEffect:
        """Render pre-session loadout & visual policy preferences on the Landing Page."""
        ui.markdown("#### 🎯 Cortex Range FPS — Loadout & Policy")
        rifle_choice = ui.selectbox(
            "Rifle Silhouette (Slot 2)",
            options=["m15", "ak47"],
            index=0 if self._state.rifle_variant == "m15" else 1,
            key="cr_landing_rifle_variant",
        )
        if rifle_choice in ("m15", "ak47"):
            self._state.rifle_variant = rifle_choice

        pistol_choice = ui.selectbox(
            "Small Pistol Rating Mapping (Slot 1)",
            options=["UNCERTAIN", "FAIL"],
            index=0 if self._state.pistol_maps_to == "UNCERTAIN" else 1,
            key="cr_landing_pistol_maps_to",
        )
        if pistol_choice in ("UNCERTAIN", "FAIL"):
            self._state.pistol_maps_to = pistol_choice

        self._state.muted = bool(ui.checkbox("Mute procedural audio foley (M)", value=self._state.muted, key="cr_landing_muted"))
        self._state.reduced_motion = bool(
            ui.checkbox("Reduced motion (disable recoil shake & drone orbit)", value=self._state.reduced_motion, key="cr_landing_reduced_motion")
        )
        return PluginEffect()

    def _render_sidebar_compact(self, ctx: RenderContext, ui: Any) -> PluginEffect:
        """Render compact tactical calibration & progression stats in the sidebar."""
        ui.markdown("#### 🎯 Cortex Range")
        ui.caption(f"**{self._state.rank_title}** · 🪙 {self._state.coins} · " f"Score: {self._state.score} · 🔥 {self._state.streak}")
        tier_note = f"Arcade Tier: {self._state.active_arcade_tier}/6"
        if self._state.demotion_steps > 0:
            tier_note += f" (-{self._state.demotion_steps} calib hold)"
        ui.caption(f"Calib: `{self._state.fsm_state}` · {tier_note} · Rated: {self._state.scans_rated}")
        return PluginEffect()

    def _render_summary_recap(self, ctx: RenderContext, ui: Any) -> PluginEffect:
        """Render the end-of-session mission debrief on the Congratulations page."""
        ui.markdown("### 🎯 Cortex Range FPS — Mission Debrief")
        accuracy = (
            f"{(100.0 * self._state.sentinels_passed / self._state.sentinels_seen):.0f}% "
            f"({self._state.sentinels_passed}/{self._state.sentinels_seen})"
            if self._state.sentinels_seen > 0
            else "N/A"
        )
        ui.markdown(
            f"- **Scans Rated:** {self._state.scans_rated}\n"
            f"- **Calibration Score / Standing:** {self._state.score} (`{self._state.fsm_state}`)\n"
            f"- **Calibration Checks Passed:** {accuracy}\n"
            f"- **Best Clean Streak:** {self._state.best_streak}\n"
            f"- **Sniper Pinpoint Bonuses:** +{self._state.sniper_pinpoint_bonuses}\n"
            f"- **Walkie-Talkie Voice Notes:** {self._state.voice_notes_recorded}"
        )
        if self._state.shots_by_weapon:
            breakdown = ", ".join(f"{k}: {v}" for k, v in sorted(self._state.shots_by_weapon.items()))
            ui.caption(f"Shots by weapon class: {breakdown}")
        return PluginEffect()

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Return privacy-safe JSON-serializable sidecar telemetry for export."""
        return {
            "plugin_id": self._metadata.plugin_id,
            "policy": self._state.policy,
            "rifle_variant": self._state.rifle_variant,
            "pistol_maps_to": self._state.pistol_maps_to,
            "scans_rated": self._state.scans_rated,
            "sentinels_seen": self._state.sentinels_seen,
            "sentinels_passed": self._state.sentinels_passed,
            "sniper_pinpoint_bonuses": self._state.sniper_pinpoint_bonuses,
            "voice_notes_recorded": self._state.voice_notes_recorded,
            "reference_views": self._state.reference_views,
            "score": self._state.score,
            "coins": self._state.coins,
            "streak": self._state.streak,
            "best_streak": self._state.best_streak,
            "fsm_state": self._state.fsm_state,
            "shots_by_weapon": dict(self._state.shots_by_weapon),
        }
