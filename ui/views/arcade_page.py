"""Standalone Arcade Mode ("Artifact Outbreak") for QC Studio.

Provides an opt-in, full-width 5-wave interactive FPS arcade experience that
strictly gates playable weapons to ``profile.arcade.active_arcade_tier``
(``max(0, max_unlocked_tier - demotion_steps)``) earned through accurate real
QC work and Sentinel calibration checks.

Isolation invariants:
    - Never touches ``qc_records`` or ``*_qc_status.tsv``.
    - Never adds QC coins from arcade play (coins are earned solely via real QC).
    - Preserves ``current_page`` when returning to QC mode.
"""

from __future__ import annotations

from collections.abc import Callable
import importlib
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from gamification.arsenal import (
    ARSENAL_BY_ID,
    ARSENAL_TIERS,
    MAX_ARSENAL_TIER,
    ResolvedWeapon,
    WeaponSpec,
    get_arcade_weapons,
    get_rank_title_for_tier,
)
from gamification.brain_atlas_map import (
    ATLAS_GLB_ORIENTATION,
    CORTICAL_ROI_NAMES,
    DK68_TO_ROIS_MAP,
    STATIC_ASSET_URLS,
    SUBCORTICAL_ROI_NAMES,
    VOL21_TO_ROIS_MAP,
)
from gamification.profile_store import RaterProfileStore
from managers.session_manager import SessionManager
from models.gamification_models import CalibrationFSMState, GamificationPolicy, RaterProfile
from views.arcade_assets import (
    ARCADE_CSS,
    ARCADE_HTML,
    ARCADE_JS,
    STANDALONE_ARCADE_CSS,
    STANDALONE_ARCADE_HTML,
    STANDALONE_ARCADE_JS,
    build_arcade_js,
)

STANDALONE_ARCADE_COMPONENT_NAME = "qc_studio.standalone_arcade"
_SEEN_ROUND_IDS_STATE_KEY = "_arcade_seen_round_ids"
_SEEN_ACTION_IDS_STATE_KEY = "_arcade_seen_action_ids"
_MAX_SEEN_ROUND_IDS = 128

ARCADE_DOCK_SHORT_LABELS: dict[str, dict[str, str]] = {
    "standard": {
        "pistol": "Small Pistol",
        "rifle": "M4A1-S / AK-47",
        "sniper": "AWP Sniper",
        "bazooka": "RPG-7 Bazooka",
        "tank": "Tank Cannon",
        "torpedo": "Torpedo Strike",
        "f35": "F-35 Airstrike",
    },
    "non_violent": {
        "pistol": "Caution Probe",
        "rifle": "Crimson Beam",
        "sniper": "Laser Loupe",
        "bazooka": "Mag. Pod",
        "tank": "Cryo Chamber",
        "torpedo": "Wash Wave",
        "f35": "Orbital Beam",
    },
}


def _collect_cortical_rois(facets: tuple[str, ...]) -> list[str]:
    """Return sorted unique cortical ``roi_###`` mesh names covering ``facets``."""
    rois: set[str] = set()
    for facet in facets:
        for roi in DK68_TO_ROIS_MAP.get(facet, ()):
            if roi in CORTICAL_ROI_NAMES:
                rois.add(roi)
    return sorted(rois)


def _collect_subcortical_rois(facets: tuple[str, ...]) -> list[str]:
    """Return sorted unique subcortical ``roi_###`` mesh names covering ``facets``."""
    rois: set[str] = set()
    for facet in facets:
        for roi in VOL21_TO_ROIS_MAP.get(facet, ()):
            if roi in SUBCORTICAL_ROI_NAMES:
                rois.add(roi)
    return sorted(rois)


def build_arcade_roi_waves() -> dict[str, list[dict[str, Any]]]:
    """Return deterministic Brainnetome-246 ``roi_###`` wave definitions for Waves 1-3."""
    return {
        "wave_1": [
            {
                "label": "L Frontal",
                "rois": _collect_cortical_rois(("L supr frnt", "L rostr MFG", "L caudl MFG")),
                "corrupted": True,
                "hp": 44,
                "deep": False,
            },
            {
                "label": "L Parietal",
                "rois": _collect_cortical_rois(("L supr pari", "L infr pari")),
                "corrupted": False,
                "hp": 40,
                "deep": False,
            },
            {
                "label": "R Frontal",
                "rois": _collect_cortical_rois(("R supr frnt", "R rostr MFG", "R caudl MFG")),
                "corrupted": False,
                "hp": 40,
                "deep": False,
            },
            {
                "label": "R Temporal",
                "rois": _collect_cortical_rois(("R supr temp", "R midl temp", "R infr temp")),
                "corrupted": True,
                "hp": 44,
                "deep": False,
            },
            {
                "label": "R Occipital",
                "rois": _collect_cortical_rois(("R lat occip", "R cuneus cx")),
                "corrupted": True,
                "hp": 44,
                "deep": False,
            },
            {
                "label": "L Temporal",
                "rois": _collect_cortical_rois(("L supr temp", "L midl temp", "L infr temp")),
                "corrupted": True,
                "hp": 44,
                "deep": False,
            },
        ],
        "wave_2": [
            {
                "label": "L Precentral",
                "rois": _collect_cortical_rois(("L precentrl",)),
                "corrupted": True,
                "hp": 62,
                "deep": False,
            },
            {
                "label": "L Precuneus",
                "rois": _collect_cortical_rois(("L precuneus",)),
                "corrupted": True,
                "hp": 62,
                "deep": False,
            },
            {
                "label": "R Parietal",
                "rois": _collect_cortical_rois(("R supr pari", "R infr pari")),
                "corrupted": False,
                "hp": 50,
                "deep": False,
            },
            {
                "label": "R Precentral",
                "rois": _collect_cortical_rois(("R precentrl",)),
                "corrupted": True,
                "hp": 62,
                "deep": False,
            },
            {
                "label": "R Fusiform",
                "rois": _collect_cortical_rois(("R fusif gyr",)),
                "corrupted": False,
                "hp": 50,
                "deep": False,
            },
            {
                "label": "R Occipital",
                "rois": _collect_cortical_rois(("R lat occip", "R lingu gyr")),
                "corrupted": True,
                "hp": 62,
                "deep": False,
            },
            {
                "label": "L Lingual",
                "rois": _collect_cortical_rois(("L lingu gyr", "L cuneus cx")),
                "corrupted": True,
                "hp": 62,
                "deep": False,
            },
            {
                "label": "L Entorhinal",
                "rois": _collect_cortical_rois(("L entorhinl", "L parahippo")),
                "corrupted": True,
                "hp": 62,
                "deep": False,
            },
        ],
        "wave_3": [
            {
                "label": "L Hippocampus",
                "rois": _collect_subcortical_rois(("L hippocamp",)),
                "corrupted": True,
                "hp": 90,
                "deep": True,
            },
            {
                "label": "L Putamen",
                "rois": _collect_subcortical_rois(("L putamen n",)),
                "corrupted": True,
                "hp": 90,
                "deep": True,
            },
            {
                "label": "R Hippocampus",
                "rois": _collect_subcortical_rois(("R hippocamp",)),
                "corrupted": True,
                "hp": 90,
                "deep": True,
            },
            {
                "label": "R Thalamus",
                "rois": _collect_subcortical_rois(("R whol thal",)),
                "corrupted": False,
                "hp": 60,
                "deep": True,
            },
            {
                "label": "R Caudate",
                "rois": _collect_subcortical_rois(("R caudate n",)),
                "corrupted": True,
                "hp": 85,
                "deep": True,
            },
            {
                "label": "L Thalamus",
                "rois": _collect_subcortical_rois(("L whol thal",)),
                "corrupted": True,
                "hp": 95,
                "deep": True,
            },
            {
                "label": "R Putamen",
                "rois": _collect_subcortical_rois(("R putamen n",)),
                "corrupted": False,
                "hp": 60,
                "deep": True,
            },
            {
                "label": "L Amygdala",
                "rois": _collect_subcortical_rois(("L whol amyg",)),
                "corrupted": True,
                "hp": 85,
                "deep": True,
            },
        ],
    }


_CACHED_FACTORY: Any = None
_CACHED_COMPONENT: Any = None


def get_arcade_dock_label(weapon_id: str, policy: GamificationPolicy = "standard", fallback: str = "") -> str:
    """Return a concise non-truncating dock label aligned with ``arsenal.py`` policies."""
    effective_policy = "non_violent" if policy == "non_violent" else "standard"
    label = ARCADE_DOCK_SHORT_LABELS[effective_policy].get(weapon_id)
    if label:
        return label
    spec = ARSENAL_BY_ID.get(weapon_id)
    if spec is not None:
        return spec.display_name_for_policy(effective_policy)
    return fallback or weapon_id


class ArcadeRoundCompletePayload(BaseModel):
    """Validated payload emitted by the client when an arcade round concludes."""

    model_config = ConfigDict(frozen=True)

    round_id: str = Field(min_length=1, description="Unique client-generated round identifier for deduplication.")
    score: int = Field(default=0, ge=0, description="Final arcade score achieved in this round.")
    wave_reached: int = Field(default=1, ge=1, le=5, description="Highest wave reached (1..5).")
    accuracy_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Shot accuracy percentage (0..100).")
    weapon_used: str = Field(default="pistol", description="Primary weapon ID used during the round.")


class ArcadeProgressionSnapshot(BaseModel):
    """Derived progression, locker, and demotion state rendered by the Arcade HUD."""

    model_config = ConfigDict(frozen=True)

    rater_id: str
    rater_id_display: str
    policy: GamificationPolicy
    rank_title: str
    earned_rank_title: str
    coins: int
    lifetime_coins_earned: int
    sentinels_passed: int
    fsm_state: CalibrationFSMState
    max_unlocked_tier: int
    demotion_steps: int
    grounded_tiers: int
    active_arcade_tier: int
    playable_weapons: tuple[ResolvedWeapon, ...]
    locker_weapons: tuple[ResolvedWeapon, ...]
    next_tier_spec: Optional[WeaponSpec] = None
    coins_progress: float = Field(default=1.0, ge=0.0, le=1.0)
    sentinels_progress: float = Field(default=1.0, ge=0.0, le=1.0)
    overall_progress: float = Field(default=1.0, ge=0.0, le=1.0)
    demotion_notice: Optional[str] = None
    high_score: int = 0
    arcade_rounds_played: int = 0


def build_demotion_notice(profile: RaterProfile) -> Optional[str]:
    """Build a motivating calibration demotion notice when ``demotion_steps > 0``.

    Returns ``None`` when the rater has no active calibration demotion.
    """
    steps = max(0, int(profile.arcade.demotion_steps))
    if steps <= 0:
        return None
    max_tier = max(0, min(MAX_ARSENAL_TIER, int(profile.arcade.max_unlocked_tier)))
    grounded = min(steps, max_tier) if max_tier > 0 else steps
    return (
        f"{grounded} tier(s) temporarily grounded due to QC Calibration — "
        "pass 2 consecutive clean Calibration Checks in QC to restore +1 tier, "
        "or return to Calibrated to restore your full arsenal!"
    )


def build_arcade_progression_snapshot(
    profile: RaterProfile,
    policy: GamificationPolicy = "standard",
) -> ArcadeProgressionSnapshot:
    """Compute strict earned-arsenal gating, next-tier progress, and demotion status."""
    effective_policy: GamificationPolicy = "non_violent" if policy == "non_violent" else "standard"
    max_unlocked = max(0, min(MAX_ARSENAL_TIER, int(profile.arcade.max_unlocked_tier)))
    demotion_steps = max(0, int(profile.arcade.demotion_steps))
    active_tier = profile.arcade.active_arcade_tier
    grounded_tiers = max(0, max_unlocked - active_tier)

    playable = tuple(get_arcade_weapons(active_tier, effective_policy))
    all_resolved: list[ResolvedWeapon] = []
    for spec in ARSENAL_TIERS:
        all_resolved.append(
            ResolvedWeapon(
                tier=spec.tier,
                weapon_id=spec.weapon_id,
                weapon_class=spec.weapon_class,
                display_name=spec.display_name_for_policy(effective_policy),
                standard_name=spec.standard_name,
                non_violent_name=spec.non_violent_name,
                policy=effective_policy,
                rank_title=spec.rank_title,
                coins_req=spec.coins_req,
                min_sentinels=spec.min_sentinels,
                default_confidence=spec.default_confidence,
                default_precision=spec.default_precision,
                default_target_scope=spec.default_target_scope,
                default_verdict=spec.default_verdict,
                hotkey_slot=spec.hotkey_slot,
                unlocked=spec.tier <= active_tier,
            )
        )

    next_spec = ARSENAL_TIERS[max_unlocked + 1] if max_unlocked < MAX_ARSENAL_TIER else None
    coins = max(0, int(profile.arcade.coins))
    sentinels = max(0, int(profile.calibration.total_sentinels_passed))

    if next_spec is None:
        coins_prog = 1.0
        sentinels_prog = 1.0
        overall_prog = 1.0
    else:
        coins_prog = 1.0 if next_spec.coins_req <= 0 else min(1.0, coins / float(next_spec.coins_req))
        sentinels_prog = 1.0 if next_spec.min_sentinels <= 0 else min(1.0, sentinels / float(next_spec.min_sentinels))
        overall_prog = min(1.0, max(0.0, 0.5 * (coins_prog + sentinels_prog)))

    return ArcadeProgressionSnapshot(
        rater_id=profile.rater_id,
        rater_id_display=profile.rater_id_display or profile.rater_id,
        policy=effective_policy,
        rank_title=get_rank_title_for_tier(active_tier),
        earned_rank_title=get_rank_title_for_tier(max_unlocked),
        coins=coins,
        lifetime_coins_earned=max(0, int(profile.arcade.lifetime_coins_earned)),
        sentinels_passed=sentinels,
        fsm_state=profile.calibration.fsm_state,
        max_unlocked_tier=max_unlocked,
        demotion_steps=demotion_steps,
        grounded_tiers=grounded_tiers,
        active_arcade_tier=active_tier,
        playable_weapons=playable,
        locker_weapons=tuple(all_resolved),
        next_tier_spec=next_spec,
        coins_progress=round(coins_prog, 4),
        sentinels_progress=round(sentinels_prog, 4),
        overall_progress=round(overall_prog, 4),
        demotion_notice=build_demotion_notice(profile),
        high_score=max(0, int(profile.arcade.high_score)),
        arcade_rounds_played=max(0, int(profile.arcade.arcade_rounds_played)),
    )


def record_arcade_round_complete(
    payload: ArcadeRoundCompletePayload | dict[str, Any] | None,
    *,
    profile_store: Optional[RaterProfileStore],
    rater_id: str,
    seen_round_ids: Optional[list[str]] = None,
    fallback_profile: Optional[RaterProfile] = None,
    rater_id_display: Optional[str] = None,
) -> tuple[RaterProfile, bool]:
    """Atomically record a completed Standalone Arcade round without modifying QC coins.

    Deduplicates repeated Streamlit reruns via ``round_id``. Updates only
    ``arcade.high_score``, ``arcade.arcade_rounds_played``, and (when unlocked)
    ``arcade.equipped_arcade_weapon``. Never modifies ``arcade.coins``,
    ``arcade.lifetime_coins_earned``, or calibration fields.

    Returns:
        Tuple ``(profile, recorded)`` where ``recorded`` is ``True`` only when
        a new, unseen ``round_id`` was applied.
    """
    current = (
        profile_store.load(rater_id, rater_id_display=rater_id_display)
        if profile_store is not None
        else (fallback_profile if fallback_profile is not None else RaterProfile(rater_id=rater_id))
    )
    if payload is None:
        return current, False

    try:
        parsed = payload if isinstance(payload, ArcadeRoundCompletePayload) else ArcadeRoundCompletePayload.model_validate(payload)
    except ValidationError:
        return current, False

    if seen_round_ids is not None and parsed.round_id in seen_round_ids:
        return current, False

    def _mutate(prof: RaterProfile) -> RaterProfile:
        new_high = max(int(prof.arcade.high_score), int(parsed.score))
        new_rounds = int(prof.arcade.arcade_rounds_played) + 1
        equipped = prof.arcade.equipped_arcade_weapon
        weapon_spec = ARSENAL_BY_ID.get(parsed.weapon_used)
        if weapon_spec is not None and weapon_spec.tier <= prof.arcade.active_arcade_tier:
            equipped = weapon_spec.weapon_id
        updated_arcade = prof.arcade.model_copy(
            update={
                "high_score": new_high,
                "arcade_rounds_played": new_rounds,
                "equipped_arcade_weapon": equipped,
            }
        )
        return prof.model_copy(update={"arcade": updated_arcade})

    if profile_store is not None:
        updated = profile_store.update(rater_id, _mutate, rater_id_display=rater_id_display)
    else:
        updated = _mutate(current)

    if seen_round_ids is not None:
        seen_round_ids.append(parsed.round_id)
        if len(seen_round_ids) > _MAX_SEEN_ROUND_IDS:
            del seen_round_ids[: len(seen_round_ids) - _MAX_SEEN_ROUND_IDS]

    return updated, True


def return_to_qc(
    on_return_to_qc: Optional[Callable[[], None]] = None,
    *,
    rerun: bool = True,
    st_module: Any = None,
) -> None:
    """Switch cleanly back to QC mode without touching ``current_page`` or ``qc_records``."""
    SessionManager.set_gamification_view_mode("qc")
    if callable(on_return_to_qc):
        on_return_to_qc()
    if rerun:
        st_mod = _import_streamlit(st_module)
        rerun_fn = getattr(st_mod, "rerun", None)
        if callable(rerun_fn):
            try:
                rerun_fn()
            except Exception:  # noqa: BLE001
                pass


def _import_streamlit(st_module: Any | None = None) -> Any | None:
    """Return ``st_module`` or lazily import ``streamlit`` without failing in headless tests."""
    if st_module is not None:
        return st_module
    try:
        return importlib.import_module("streamlit")
    except Exception:  # noqa: BLE001
        return None


def _resolve_v2_component_factory(st_mod: Any | None) -> Any | None:
    """Safely locate ``st.components.v2.component`` when present and callable."""
    if st_mod is None:
        return None
    components = getattr(st_mod, "components", None)
    if components is None:
        return None
    v2 = getattr(components, "v2", None)
    if v2 is None:
        return None
    factory = getattr(v2, "component", None)
    return factory if callable(factory) else None


def reset_standalone_arcade_component_cache() -> None:
    """Reset the cached Streamlit v2 component handle (for unit test isolation)."""
    global _CACHED_FACTORY, _CACHED_COMPONENT
    _CACHED_FACTORY = None
    _CACHED_COMPONENT = None


def get_standalone_arcade_component(st_module: Any | None = None) -> Any | None:
    """Lazily register and return ``st.components.v2.component("qc_studio.standalone_arcade")``.

    Deferred until first call and guarded so mocked Streamlit modules never fail
    on import or invocation.
    """
    global _CACHED_FACTORY, _CACHED_COMPONENT
    st_mod = _import_streamlit(st_module)
    factory = _resolve_v2_component_factory(st_mod)
    if factory is None:
        return None

    if _CACHED_COMPONENT is not None and _CACHED_FACTORY is factory:
        return _CACHED_COMPONENT

    try:
        registered = factory(
            STANDALONE_ARCADE_COMPONENT_NAME,
            html=STANDALONE_ARCADE_HTML,
            css=STANDALONE_ARCADE_CSS,
            js=STANDALONE_ARCADE_JS,
            isolate_styles=True,
        )
    except Exception:  # noqa: BLE001
        return None

    if not callable(registered):
        return None

    _CACHED_FACTORY = factory
    _CACHED_COMPONENT = registered
    return registered


def _extract_trigger_dict(result: Any, field_name: str) -> dict[str, Any] | None:
    """Safely extract one trigger dictionary field from a Streamlit v2 result."""
    if result is None:
        return None

    raw: Any = None
    if isinstance(result, dict):
        raw = result.get(field_name)
    else:
        getter = getattr(result, "get", None)
        if callable(getter):
            try:
                raw = getter(field_name)
            except Exception:  # noqa: BLE001
                raw = None
        if raw is None and hasattr(result, field_name):
            raw = getattr(result, field_name, None)

    return dict(raw) if isinstance(raw, dict) else None


def extract_arcade_round_payload(result: Any) -> dict[str, Any] | None:
    """Safely extract ``arcade_round_complete`` trigger dictionary from a v2 result."""
    return _extract_trigger_dict(result, "arcade_round_complete")


def extract_arcade_action_payload(result: Any) -> dict[str, Any] | None:
    """Safely extract ``arcade_action`` trigger dictionary (e.g. Return to QC) from a v2 result."""
    return _extract_trigger_dict(result, "arcade_action")


def _noop_callback() -> None:
    """Default no-op trigger callback required by Streamlit v2 to expose trigger state."""


def _build_standalone_arcade_data(
    snapshot: ArcadeProgressionSnapshot,
    *,
    muted: bool = False,
    reduced_motion: bool = False,
    arcade_only: bool = False,
) -> dict[str, Any]:
    """Serialize progression, weapon gating, and offline 3D brain atlas metadata for the Arcade client."""

    def _serialize_weapon(w: ResolvedWeapon) -> dict[str, Any]:
        entry = w.model_dump(mode="json")
        entry["short_label"] = get_arcade_dock_label(w.weapon_id, snapshot.policy, w.display_name)
        return entry

    next_tier_payload: dict[str, Any] | None = None
    if snapshot.next_tier_spec is not None:
        next_tier_payload = {
            "tier": snapshot.next_tier_spec.tier,
            "weapon_id": snapshot.next_tier_spec.weapon_id,
            "display_name": snapshot.next_tier_spec.display_name_for_policy(snapshot.policy),
            "rank_title": snapshot.next_tier_spec.rank_title,
            "coins_req": snapshot.next_tier_spec.coins_req,
            "min_sentinels": snapshot.next_tier_spec.min_sentinels,
        }

    return {
        "policy": snapshot.policy,
        "rank_title": snapshot.rank_title,
        "active_arcade_tier": snapshot.active_arcade_tier,
        "max_unlocked_tier": snapshot.max_unlocked_tier,
        "demotion_steps": snapshot.demotion_steps,
        "demotion_notice": snapshot.demotion_notice,
        "coins": snapshot.coins,
        "sentinels_passed": snapshot.sentinels_passed,
        "high_score": snapshot.high_score,
        "muted": bool(muted),
        "reduced_motion": bool(reduced_motion),
        "arcade_only": bool(arcade_only),
        "next_tier": next_tier_payload,
        "weapons": [_serialize_weapon(w) for w in snapshot.playable_weapons],
        "locker_weapons": [_serialize_weapon(w) for w in snapshot.locker_weapons],
        "asset_urls": dict(STATIC_ASSET_URLS),
        "atlas_orientation": {
            "center": list(ATLAS_GLB_ORIENTATION["center"]),
            "bounding_radius": float(ATLAS_GLB_ORIENTATION["bounding_radius"]),
            "rotation_euler_xyz_rad": list(ATLAS_GLB_ORIENTATION["threejs_y_up_transform"]["rotation_euler_xyz_rad"]),
        },
        "subcortical_rois": sorted(SUBCORTICAL_ROI_NAMES),
        "arcade_roi_waves": build_arcade_roi_waves(),
    }


def _mount_standalone_arcade_triggers(
    snapshot: ArcadeProgressionSnapshot,
    *,
    muted: bool = False,
    reduced_motion: bool = False,
    arcade_only: bool = False,
    key: str = "qc_studio_standalone_arcade",
    on_arcade_round_complete_change: Optional[Callable[[], None]] = None,
    on_arcade_action_change: Optional[Callable[[], None]] = None,
    st_module: Any | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Mount the Standalone Arcade v2 component and return ``(round_payload, action_payload)``."""
    component = get_standalone_arcade_component(st_module=st_module)
    if component is None:
        return None, None

    data = _build_standalone_arcade_data(
        snapshot,
        muted=muted,
        reduced_motion=reduced_motion,
        arcade_only=arcade_only,
    )

    try:
        result = component(
            data=data,
            key=key,
            on_arcade_round_complete_change=on_arcade_round_complete_change or _noop_callback,
            on_arcade_action_change=on_arcade_action_change or _noop_callback,
        )
    except TypeError:
        try:
            result = component(
                data=data,
                key=key,
                on_arcade_round_complete_change=on_arcade_round_complete_change or _noop_callback,
            )
        except Exception:  # noqa: BLE001
            return None, None
    except Exception:  # noqa: BLE001
        return None, None

    return extract_arcade_round_payload(result), extract_arcade_action_payload(result)


def mount_standalone_arcade(
    snapshot: ArcadeProgressionSnapshot,
    *,
    muted: bool = False,
    reduced_motion: bool = False,
    arcade_only: bool = False,
    key: str = "qc_studio_standalone_arcade",
    on_arcade_round_complete_change: Optional[Callable[[], None]] = None,
    on_arcade_action_change: Optional[Callable[[], None]] = None,
    st_module: Any | None = None,
) -> dict[str, Any] | None:
    """Mount the Standalone Arcade v2 component and return any round-complete payload."""
    round_payload, _ = _mount_standalone_arcade_triggers(
        snapshot,
        muted=muted,
        reduced_motion=reduced_motion,
        arcade_only=arcade_only,
        key=key,
        on_arcade_round_complete_change=on_arcade_round_complete_change,
        on_arcade_action_change=on_arcade_action_change,
        st_module=st_module,
    )
    return round_payload


def _resolve_store_and_profile(
    *,
    profile_store: Optional[RaterProfileStore],
    rater_id: Optional[str],
    out_dir: Optional[str | Path],
) -> tuple[Optional[RaterProfileStore], str, str, RaterProfile]:
    """Resolve the active ``RaterProfileStore``, rater ID, display name, and profile."""
    store = profile_store
    if store is None:
        profile_dir = SessionManager.get_gamification_profile_dir()
        if profile_dir:
            store = RaterProfileStore(profile_dir)
        elif out_dir:
            store = RaterProfileStore.for_output_dir(out_dir)

    session_profile = SessionManager.get_gamification_profile()
    resolved_rater = (
        (str(rater_id).strip() if rater_id else "")
        or SessionManager.get_rater_id()
        or (session_profile.rater_id if session_profile is not None else "")
        or "rater"
    )
    display_name = SessionManager.get_rater_id_display() or resolved_rater

    if store is not None:
        profile = store.load(resolved_rater, rater_id_display=display_name)
    elif session_profile is not None and session_profile.rater_id == resolved_rater:
        profile = session_profile
    else:
        profile = RaterProfile(rater_id=resolved_rater, rater_id_display=display_name)

    return store, profile.rater_id, profile.rater_id_display, profile


def _render_progression_hud(st_mod: Any, snapshot: ArcadeProgressionSnapshot) -> None:
    """Render the sleek minimal KPI HUD, next-tier progress bar, and demotion banner."""
    if snapshot.demotion_notice:
        st_mod.warning(f"⚠️ {snapshot.demotion_notice}")

    kpi_cols = st_mod.columns(5)
    kpi_cols[0].metric("Rank", snapshot.rank_title)
    kpi_cols[1].metric("QC Coins", f"{snapshot.coins:,}")
    kpi_cols[2].metric("Calibration Checks", str(snapshot.sentinels_passed))
    kpi_cols[3].metric("Active Arsenal Tier", f"Tier {snapshot.active_arcade_tier} / {MAX_ARSENAL_TIER}")
    kpi_cols[4].metric("Arcade High Score", f"{snapshot.high_score:,}")

    if snapshot.next_tier_spec is not None:
        next_name = snapshot.next_tier_spec.display_name_for_policy(snapshot.policy)
        progress_text = (
            f"Next Unlock — **Tier {snapshot.next_tier_spec.tier}: {next_name}** "
            f"({snapshot.next_tier_spec.rank_title}) · "
            f"Coins: {snapshot.coins:,} / {snapshot.next_tier_spec.coins_req:,} · "
            f"Calibration Checks: {snapshot.sentinels_passed} / {snapshot.next_tier_spec.min_sentinels}"
        )
        st_mod.progress(snapshot.overall_progress, text=progress_text)
    else:
        st_mod.progress(1.0, text="🏆 Full 7-Tier Arsenal Unlocked (Ace Auditor)!")


def show_arcade_page(
    profile_store: Optional[RaterProfileStore] = None,
    rater_id: Optional[str] = None,
    policy: GamificationPolicy = "standard",
    on_return_to_qc: Optional[Callable[[], None]] = None,
    arcade_only: bool = False,
    *,
    out_dir: Optional[str | Path] = None,
    qc_pipeline: Optional[str] = None,
    qc_task: Optional[str] = None,
    st_module: Any = None,
) -> RaterProfile:
    """Render Standalone Arcade Mode ("Artifact Outbreak") with earned-arsenal gating.

    Compatible with both direct invocation
    ``show_arcade_page(profile_store=..., rater_id=..., policy=..., on_return_to_qc=..., arcade_only=...)``
    and ``ui/app.py``'s dynamic hook
    ``show_arcade_page(out_dir=out_dir, qc_pipeline=qc_pipeline, qc_task=qc_task)``.

    Args:
        profile_store: Optional :class:`RaterProfileStore` override.
        rater_id: Optional rater identifier override.
        policy: Theme policy (``'standard'`` or ``'non_violent'``).
        on_return_to_qc: Optional callback invoked when returning to QC mode.
        arcade_only: When ``True``, hides the ``Return to QC`` button.
        out_dir: Optional QC output directory passed by ``ui/app.py``.
        qc_pipeline: Optional pipeline context passed by ``ui/app.py``.
        qc_task: Optional QC task context passed by ``ui/app.py``.
        st_module: Optional Streamlit module override for unit testing.

    Returns:
        Latest :class:`RaterProfile` snapshot after processing any completed round.
    """
    del qc_pipeline, qc_task  # Standalone Arcade intentionally isolates itself from active QC tasks.
    st_mod = _import_streamlit(st_module)
    if st_mod is None:
        raise RuntimeError("Streamlit is required to render the Standalone Arcade page.")

    effective_policy: GamificationPolicy = policy
    if out_dir is not None and profile_store is None and policy == "standard":
        session_policy = SessionManager.get_gamification_policy()
        if session_policy in ("standard", "non_violent"):
            effective_policy = session_policy  # type: ignore[assignment]

    session_state = getattr(st_mod, "session_state", None)
    effective_arcade_only = bool(arcade_only or (isinstance(session_state, dict) and session_state.get("_arcade_only_mode", False)))

    store, resolved_rater_id, display_name, profile = _resolve_store_and_profile(
        profile_store=profile_store,
        rater_id=rater_id,
        out_dir=out_dir,
    )

    # Top header bar + Return-to-QC control (hidden when --arcade_only)
    header_left, header_right = st_mod.columns([0.80, 0.20])
    header_left.title("🎮 Artifact Outbreak")
    header_left.caption(
        f"Standalone Arcade · Rater: **{display_name}** · Earn QC Coins & pass Calibration Checks in real QC to unlock stronger arcade weapons."
    )
    if not effective_arcade_only:
        if header_right.button("⬅️ Return to QC", key="arcade_return_to_qc_btn", width="stretch"):
            return_to_qc(on_return_to_qc=on_return_to_qc, rerun=True, st_module=st_mod)

    snapshot = build_arcade_progression_snapshot(profile, policy=effective_policy)
    _render_progression_hud(st_mod, snapshot)

    round_payload, action_payload = _mount_standalone_arcade_triggers(
        snapshot,
        muted=profile.preferences.muted or SessionManager.is_gamification_muted(),
        reduced_motion=profile.preferences.reduced_motion,
        arcade_only=effective_arcade_only,
        st_module=st_mod,
    )
    if round_payload is None and action_payload is None and get_standalone_arcade_component(st_module=st_mod) is None:
        st_mod.info("Interactive Arcade canvas requires Streamlit v2 components.")

    if action_payload is not None and not effective_arcade_only:
        act_name = str(action_payload.get("action") or "").strip().lower()
        act_id = str(action_payload.get("action_id") or "").strip()
        seen_actions: Optional[list[str]] = None
        if session_state is not None:
            raw_seen_act = session_state.get(_SEEN_ACTION_IDS_STATE_KEY) if hasattr(session_state, "get") else None
            if isinstance(raw_seen_act, list):
                seen_actions = raw_seen_act
            else:
                seen_actions = []
                try:
                    session_state[_SEEN_ACTION_IDS_STATE_KEY] = seen_actions
                except Exception:  # noqa: BLE001
                    pass
        already_seen = bool(act_id and seen_actions is not None and act_id in seen_actions)
        if act_name == "return_to_qc" and not already_seen:
            if act_id and seen_actions is not None:
                seen_actions.append(act_id)
                if len(seen_actions) > _MAX_SEEN_ROUND_IDS:
                    del seen_actions[: len(seen_actions) - _MAX_SEEN_ROUND_IDS]
            return_to_qc(on_return_to_qc=on_return_to_qc, rerun=True, st_module=st_mod)
            return profile

    seen_ids: Optional[list[str]] = None
    if session_state is not None:
        raw_seen = session_state.get(_SEEN_ROUND_IDS_STATE_KEY) if hasattr(session_state, "get") else None
        if isinstance(raw_seen, list):
            seen_ids = raw_seen
        else:
            seen_ids = []
            try:
                session_state[_SEEN_ROUND_IDS_STATE_KEY] = seen_ids
            except Exception:  # noqa: BLE001
                pass

    if round_payload is not None:
        prev_high = profile.arcade.high_score
        updated_profile, recorded = record_arcade_round_complete(
            round_payload,
            profile_store=store,
            rater_id=resolved_rater_id,
            seen_round_ids=seen_ids,
            fallback_profile=profile,
            rater_id_display=display_name,
        )
        if recorded:
            profile = updated_profile
            SessionManager.set_gamification_profile(profile)
            if profile.arcade.high_score > prev_high:
                st_mod.success(f"🏆 New Arcade High Score: {profile.arcade.high_score:,} (Rounds played: {profile.arcade.arcade_rounds_played})!")
            else:
                st_mod.info(
                    f"Arcade round recorded! Best score: {profile.arcade.high_score:,} (Rounds played: {profile.arcade.arcade_rounds_played})."
                )
    else:
        SessionManager.set_gamification_profile(profile)

    st_mod.caption("ℹ️ Standalone Arcade tracks your High Score and Rounds Played only — QC Coins must be earned through accurate QC.")
    return profile


__all__ = [
    "ARCADE_CSS",
    "ARCADE_DOCK_SHORT_LABELS",
    "ARCADE_HTML",
    "ARCADE_JS",
    "ArcadeProgressionSnapshot",
    "ArcadeRoundCompletePayload",
    "STANDALONE_ARCADE_COMPONENT_NAME",
    "STANDALONE_ARCADE_CSS",
    "STANDALONE_ARCADE_HTML",
    "STANDALONE_ARCADE_JS",
    "build_arcade_js",
    "build_arcade_progression_snapshot",
    "build_arcade_roi_waves",
    "build_demotion_notice",
    "extract_arcade_action_payload",
    "extract_arcade_round_payload",
    "get_arcade_dock_label",
    "get_standalone_arcade_component",
    "mount_standalone_arcade",
    "record_arcade_round_complete",
    "reset_standalone_arcade_component_cache",
    "return_to_qc",
    "show_arcade_page",
]
