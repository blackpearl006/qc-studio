"""Interstitial ReviewStreamController keeping ``qc_cohort`` and ``current_page`` strictly real-only.

Manages blind Sentinel injection, isolated draft storage, forced-navigation
abandonment re-queuing, probe submission grading, and ``SentinelEvaluatedEvent``
/ ``RemediationStateChangedEvent`` emission without ever mutating ``qc_cohort``,
``current_page``, or ``qc_records``.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from gamification.events import (
    RemediationStateChangedEvent,
    SentinelEvaluatedEvent,
    make_opaque_item_token,
)
from gamification.host import GamificationHost
from models.gamification_models import RaterProfile
from models.sentinel_models import (
    ActiveSentinelProbe,
    SentinelAttemptRecord,
    SentinelManifest,
    SentinelSubmission,
)
from sentinel.engine import SentinelEngine
from sentinel.sanitizer import generate_presentation_alias, prepare_sanitized_probe_assets
from sentinel.telemetry import SentinelTelemetryWriter


@dataclass
class ProbeEvaluationBundle:
    """Result returned when an active Sentinel probe is evaluated and cleared."""

    probe: ActiveSentinelProbe
    attempts: list[SentinelAttemptRecord] = field(default_factory=list)
    events: list[SentinelEvaluatedEvent | RemediationStateChangedEvent] = field(default_factory=list)
    teaching_payload: Optional[dict[str, Any]] = None
    toast_message: Optional[str] = None
    requires_widget_reset: bool = True
    preserved_real_page: int = 1


class ReviewStreamController:
    """Interstitial controller mediating real QC pages and blind Sentinel probes.

    Hard invariants:
        - NEVER inserts Sentinel entries into ``qc_cohort``.
        - NEVER advances or alters ``current_page`` while presenting or clearing a probe.
        - NEVER flushes probe draft ratings or notes into ``qc_records`` or ``checkpoints/``.
        - Re-queues abandoned probes if the rater triggers forced sidebar navigation.
    """

    def __init__(
        self,
        engine: SentinelEngine,
        manifest: SentinelManifest,
        *,
        qc_cohort: Sequence[Mapping[str, Any]],
        out_dir: Optional[Path | str] = None,
        asset_root: Optional[Path | str] = None,
        gamification_host: Optional[GamificationHost] = None,
        telemetry_writer: Optional[SentinelTelemetryWriter] = None,
        auto_crop: bool = False,
        cohort_iqm_df: Optional[pd.DataFrame] = None,
    ) -> None:
        """Initialize the interstitial review stream controller.

        Args:
            engine: Configured :class:`SentinelEngine`.
            manifest: Active :class:`SentinelManifest`.
            qc_cohort: Real cohort sequence (copied defensively, never mutated).
            out_dir: Optional QC Studio output directory used to construct a default
                :class:`SentinelTelemetryWriter` when none is provided.
            asset_root: Optional base directory for resolving relative Sentinel assets.
            gamification_host: Optional :class:`GamificationHost` for event dispatch.
            telemetry_writer: Optional :class:`SentinelTelemetryWriter`.
            auto_crop: Whether to apply visualization-only auto-cropping to Sentinel montages.
            cohort_iqm_df: Optional cohort IQM table for in-memory violin injection.
        """
        self.engine = engine
        self.manifest = manifest
        self._qc_cohort: tuple[dict[str, Any], ...] = tuple(dict(row) for row in qc_cohort)
        self._out_dir = Path(out_dir).expanduser().resolve() if out_dir is not None else None
        self._asset_root = Path(asset_root).expanduser().resolve() if asset_root is not None else None
        self._gamification_host = gamification_host
        self._telemetry_writer = telemetry_writer
        self._auto_crop = auto_crop
        self._cohort_iqm_df = cohort_iqm_df

        self._salt = secrets.token_hex(16)
        self._slot_seq: int = 0
        self._case_counter: int = 0
        self._used_aliases: list[str] = []

        self.active_probe: Optional[ActiveSentinelProbe] = None
        self.draft: dict[str, dict[str, Any]] = {}
        self.requeued_ids: list[str] = []
        self.abandoned_probes: list[str] = []
        self.pending_teaching_payload: Optional[dict[str, Any]] = None
        self.pending_toast: Optional[str] = None
        self.issued_aliases: list[str] = []

    @property
    def has_active_probe(self) -> bool:
        """Return ``True`` when an interstitial blind Sentinel probe is currently displayed."""
        return self.active_probe is not None

    @property
    def qc_cohort(self) -> tuple[dict[str, Any], ...]:
        """Read-only snapshot of the real QC cohort (guaranteed Sentinel-free)."""
        return self._qc_cohort

    def get_active_probe(self) -> Optional[ActiveSentinelProbe]:
        """Return the currently active :class:`ActiveSentinelProbe`, or ``None``."""
        return self.active_probe

    def get_active_slot_token(self) -> Optional[str]:
        """Return the opaque ``slot_token`` of the active probe, or ``None`` on a real scan."""
        return self.active_probe.slot_token if self.active_probe is not None else None

    def should_allow_real_flush(self) -> bool:
        """Return ``False`` while a probe is active so Seams 2 & 5 never flush probe drafts."""
        return self.active_probe is None

    def resolve_display_identity(
        self,
        real_participant_id: Optional[str],
        real_session_id: Optional[str],
    ) -> tuple[Optional[str], Optional[str], bool]:
        """Resolve ``(effective_pid, effective_sid, is_probe)`` for Seams 1 & 2.

        Masks real participant/session headers with the active probe's blind
        presentation alias without exposing internal ``sentinel_id``.
        """
        if self.active_probe is not None:
            return (
                self.active_probe.presentation_alias,
                self.active_probe.presentation_session_id,
                True,
            )
        return (real_participant_id, real_session_id, False)

    def record_probe_draft(
        self,
        qc_task: str,
        *,
        final_qc: Optional[str] = None,
        ratings: Optional[Mapping[str, Optional[str]]] = None,
        notes: Optional[str] = None,
        weapon_class: Optional[str] = None,
        confidence: Optional[str] = None,
        target_scope: Optional[str] = None,
        flagged_regions: Optional[Sequence[str]] = None,
        increment_shots: int = 0,
        voice_note_attached: Optional[bool] = None,
        voice_note_relpath: Optional[str] = None,
        voice_note_transcript: Optional[str] = None,
    ) -> dict[str, Any]:
        """Store in-flight probe edits strictly inside ``self.draft`` (Seam 3).

        Never writes to ``qc_records`` or ``SessionManager``.
        """
        if self.active_probe is None:
            raise RuntimeError("Cannot record probe draft when no Sentinel probe is active.")

        entry = self.draft.setdefault(
            qc_task,
            {
                "final_qc": None,
                "ratings": {},
                "notes": "",
                "weapon_classes_used": [],
                "submitted_confidence": "high",
                "target_scope": "single_task",
                "flagged_regions": [],
                "shot_count": 0,
                "voice_note_attached": False,
                "voice_note_relpath": None,
                "voice_note_transcript": None,
            },
        )
        if final_qc is not None:
            entry["final_qc"] = final_qc
        if ratings is not None:
            entry["ratings"] = dict(ratings)
        if notes is not None:
            entry["notes"] = str(notes)
        if weapon_class is not None and weapon_class not in entry["weapon_classes_used"]:
            entry["weapon_classes_used"].append(weapon_class)
        if confidence is not None:
            entry["submitted_confidence"] = confidence
        if target_scope is not None:
            entry["target_scope"] = target_scope
        if flagged_regions is not None:
            entry["flagged_regions"] = list(flagged_regions)
        if increment_shots > 0:
            entry["shot_count"] = int(entry.get("shot_count", 0)) + int(increment_shots)
        if voice_note_attached is not None:
            entry["voice_note_attached"] = bool(voice_note_attached)
        if voice_note_relpath is not None:
            entry["voice_note_relpath"] = voice_note_relpath
            entry["voice_note_attached"] = True
        if voice_note_transcript is not None:
            entry["voice_note_transcript"] = voice_note_transcript
            entry["voice_note_attached"] = True
        return entry

    def _next_slot_token(self) -> str:
        """Issue a fresh opaque HMAC item token for the next Sentinel probe."""
        token = make_opaque_item_token(self.engine.qc_session_id, self._salt, self._slot_seq)
        self._slot_seq += 1
        return token

    def maybe_inject_probe(
        self,
        qc_tasks: Sequence[str],
        current_page: int,
        *,
        force: bool = False,
        now_monotonic: Optional[float] = None,
    ) -> Optional[ActiveSentinelProbe]:
        """Inject an interstitial blind Sentinel probe if cadence or requeue triggers.

        Leaves ``qc_cohort`` and ``current_page`` untouched.
        """
        if self.active_probe is not None:
            return self.active_probe

        requeued_id = self.requeued_ids[0] if self.requeued_ids else None
        decision = self.engine.maybe_select_next_sentinel(
            qc_tasks,
            cohort_size=len(self._qc_cohort),
            force=force,
            requeued_id=requeued_id,
        )
        if not decision.should_inject:
            return None

        if requeued_id is not None:
            selected_id = decision.sentinel_bundle.bundle_id if decision.sentinel_bundle else decision.sentinel_item.sentinel_id  # type: ignore[union-attr]
            if selected_id == requeued_id:
                self.requeued_ids.pop(0)

        self._case_counter += 1
        slot_token = self._next_slot_token()
        alias, mimic_sid = generate_presentation_alias(
            self._qc_cohort,
            stealth_mode=self.manifest.stealth_mode,
            case_index=self._case_counter,
            used_aliases=self._used_aliases,
            seed_key=f"{self.engine.rater_id}:{self.engine.qc_session_id}:{self._case_counter}",
        )
        self._used_aliases.append(alias)
        self.issued_aliases.append(alias)

        sanitized_by_task: dict[str, Any] = {}
        task_sentinel_ids: dict[str, str] = {}
        probe_tasks: list[str] = []
        applied_transforms: list[str] = list(decision.applied_transforms)
        hemisphere_mirrored = decision.hemisphere_mirrored

        if decision.sentinel_bundle is not None:
            bundle = decision.sentinel_bundle
            sentinel_id = bundle.bundle_id
            bundle_id: Optional[str] = bundle.bundle_id
            for task_key in qc_tasks:
                item = bundle.items_by_task.get(task_key)
                if item is None:
                    continue
                probe_tasks.append(task_key)
                task_sentinel_ids[task_key] = item.sentinel_id
                sanitized_by_task[task_key] = prepare_sanitized_probe_assets(
                    item,
                    alias,
                    stealth_mode=self.manifest.stealth_mode,
                    applied_transforms=(),
                    auto_crop=self._auto_crop,
                    asset_root=self._asset_root,
                    cohort_iqm_df=self._cohort_iqm_df,
                )
        else:
            item = decision.sentinel_item
            assert item is not None
            sentinel_id = item.sentinel_id
            bundle_id = None
            probe_tasks = [item.qc_task]
            task_sentinel_ids = {item.qc_task: item.sentinel_id}
            sanitized_by_task[item.qc_task] = prepare_sanitized_probe_assets(
                item,
                alias,
                stealth_mode=self.manifest.stealth_mode,
                applied_transforms=applied_transforms,
                auto_crop=self._auto_crop,
                asset_root=self._asset_root,
                cohort_iqm_df=self._cohort_iqm_df,
            )

        probe = ActiveSentinelProbe(
            slot_token=slot_token,
            presentation_alias=alias,
            presentation_session_id=mimic_sid,
            sentinel_id=sentinel_id,
            bundle_id=bundle_id,
            qc_tasks=probe_tasks,
            task_sentinel_ids=task_sentinel_ids,
            sanitized_assets=sanitized_by_task,
            applied_transforms=applied_transforms,
            hemisphere_mirrored=hemisphere_mirrored,
            started_at_monotonic=time.monotonic() if now_monotonic is None else float(now_monotonic),
            insertion_reason=decision.insertion_reason,
            real_page_anchor=max(1, int(current_page)),
            reuse_index=decision.reuse_index,
        )
        self.active_probe = probe
        self.draft = {}
        return probe

    def on_real_scan_committed(
        self,
        *,
        qc_task: str,
        qc_tasks: Sequence[str],
        final_qc: Optional[str],
        dwell_time_sec: float,
        current_page: int,
        participant_id: Optional[str] = None,
        session_id: Optional[str] = None,
        profile: Optional[RaterProfile] = None,
        now_monotonic: Optional[float] = None,
    ) -> tuple[Optional[ActiveSentinelProbe], int]:
        """Process a committed real scan: award verdict-neutral coins & maybe inject a probe."""
        coins_awarded = 0
        if profile is not None and participant_id:
            coins_awarded = self.engine.award_real_scan_coins(
                profile=profile,
                pipeline=self.engine.pipeline,
                qc_task=qc_task,
                participant_id=participant_id,
                session_id=session_id,
                dwell_time_sec=dwell_time_sec,
            )

        self.engine.observe_real_scan(final_qc, dwell_time_sec, qc_task)
        probe = self.maybe_inject_probe(
            qc_tasks=qc_tasks,
            current_page=current_page,
            now_monotonic=now_monotonic,
        )
        return (probe, coins_awarded)

    def abandon_active_probe(self, reason: str = "forced_navigation") -> Optional[ActiveSentinelProbe]:
        """Abort an active probe on forced sidebar navigation and re-queue it cleanly.

        Clears ``active_probe`` and ``draft`` without writing anything to
        ``qc_records`` or grading incomplete drafts, and prevents raters from
        skipping Sentinels by jumping via the subject list.
        """
        if self.active_probe is None:
            return None

        abandoned = self.active_probe
        queue_key = abandoned.bundle_id or abandoned.sentinel_id
        if queue_key not in self.requeued_ids:
            self.requeued_ids.append(queue_key)
        # Reimburse the unused reuse count so the re-queued probe stays eligible
        prev_uses = self.engine.use_counts.get(queue_key, 0)
        if prev_uses > 0:
            self.engine.use_counts[queue_key] = prev_uses - 1
        self.abandoned_probes.append(f"{queue_key}:{reason}")

        self.active_probe = None
        self.draft = {}
        self._slot_seq += 1
        return abandoned

    def build_submissions_from_draft(
        self,
        *,
        dwell_time_sec: Optional[float] = None,
        weapon_skin_policy: Optional[str] = None,
        now_monotonic: Optional[float] = None,
    ) -> dict[str, SentinelSubmission]:
        """Convert current isolated ``self.draft`` into per-task :class:`SentinelSubmission` objects."""
        if self.active_probe is None:
            return {}

        elapsed = (
            float(dwell_time_sec)
            if dwell_time_sec is not None
            else max(0.0, (time.monotonic() if now_monotonic is None else float(now_monotonic)) - self.active_probe.started_at_monotonic)
        )
        submissions: dict[str, SentinelSubmission] = {}
        for task in self.active_probe.qc_tasks:
            raw = self.draft.get(task, {})
            submissions[task] = SentinelSubmission(
                qc_task=task,
                final_qc=raw.get("final_qc"),
                ratings=dict(raw.get("ratings", {})),
                flagged_regions=list(raw.get("flagged_regions", [])),
                weapon_classes_used=list(raw.get("weapon_classes_used", [])),
                weapon_skin_policy=weapon_skin_policy or "standard",  # type: ignore[arg-type]
                submitted_confidence=raw.get("submitted_confidence", "high"),
                target_scope=raw.get("target_scope", "single_task"),
                shot_count=int(raw.get("shot_count", 0)),
                dwell_time_sec=elapsed,
                notes=str(raw.get("notes", "")),
                voice_note_attached=bool(raw.get("voice_note_attached", False)),
                voice_note_relpath=raw.get("voice_note_relpath"),
                voice_note_transcript=raw.get("voice_note_transcript"),
            )
        return submissions

    def submit_active_probe(
        self,
        submissions: Optional[Mapping[str, SentinelSubmission] | SentinelSubmission] = None,
        *,
        profile: Optional[RaterProfile] = None,
        telemetry_writer: Optional[SentinelTelemetryWriter] = None,
        now_monotonic: Optional[float] = None,
    ) -> ProbeEvaluationBundle:
        """Evaluate the active probe, log segregated telemetry, emit events, and clear probe state.

        Leaves ``current_page`` strictly unchanged and flags ``requires_widget_reset=True``
        so callers invoke ``SessionManager.reset_for_new_participant()`` cleanly.
        """
        if self.active_probe is None:
            raise RuntimeError("No active Sentinel probe to evaluate.")

        probe = self.active_probe
        elapsed_default = max(0.0, (time.monotonic() if now_monotonic is None else float(now_monotonic)) - probe.started_at_monotonic)

        if submissions is None:
            sub_map = self.build_submissions_from_draft(dwell_time_sec=elapsed_default)
        elif isinstance(submissions, SentinelSubmission):
            sub_map = {submissions.qc_task: submissions}
        else:
            sub_map = dict(submissions)

        writer = telemetry_writer or self._telemetry_writer
        if writer is None and self._out_dir is not None:
            task_slug = "all" if len(probe.qc_tasks) > 1 else (probe.qc_tasks[0] if probe.qc_tasks else "qc")
            writer = SentinelTelemetryWriter(
                self._out_dir,
                rater_id=self.engine.rater_id,
                pipeline=self.engine.pipeline,
                qc_task=task_slug,
                qc_session_id=self.engine.qc_session_id,
            )

        attempts: list[SentinelAttemptRecord] = []
        events: list[SentinelEvaluatedEvent | RemediationStateChangedEvent] = []
        missed_items: list[tuple[SentinelAttemptRecord, Any]] = []

        for task in probe.qc_tasks:
            sid = probe.task_sentinel_ids[task]
            item = self.manifest.get_sentinel(sid)
            if item is None:
                continue

            sub = sub_map.get(task)
            if sub is None:
                sub = SentinelSubmission(qc_task=task, dwell_time_sec=elapsed_default)
            elif sub.dwell_time_sec <= 0.0 and elapsed_default > 0.0:
                sub = sub.model_copy(update={"dwell_time_sec": elapsed_default})

            attempt = self.engine.evaluate_submission(
                item,
                sub,
                slot_token=probe.slot_token,
                presentation_alias=probe.presentation_alias,
                bundle_id=probe.bundle_id,
                applied_transforms=probe.applied_transforms,
                hemisphere_mirrored=probe.hemisphere_mirrored,
                profile=profile,
            )
            attempts.append(attempt)

            if writer is not None:
                writer.append_attempt(attempt)

            eval_event = SentinelEvaluatedEvent(
                session_id=self.engine.qc_session_id,
                item_token=probe.slot_token,
                qc_task=attempt.qc_task,
                outcome=attempt.outcome,
                difficulty=attempt.difficulty,
                score_delta=attempt.points_delta,
                debt_delta=attempt.debt_delta,
                coins_delta=attempt.coins_delta,
                new_calibration_score=attempt.score_after,
                new_remediation_debt=attempt.debt_after,
                fsm_state=attempt.fsm_state_after,
                rule_id=attempt.expected_rule_ids[0] if attempt.expected_rule_ids else None,
                sniper_pinpoint_bonus=attempt.sniper_pinpoint_bonus,
                demotion_steps_delta=attempt.demotion_steps_delta,
            )
            events.append(eval_event)
            if self._gamification_host is not None:
                self._gamification_host.dispatch_event(eval_event)

            if attempt.fsm_state_before != attempt.fsm_state_after:
                fsm_event = RemediationStateChangedEvent(
                    session_id=self.engine.qc_session_id,
                    previous_state=attempt.fsm_state_before,
                    new_state=attempt.fsm_state_after,
                    calibration_score=attempt.score_after,
                    remediation_debt=attempt.debt_after,
                    demotion_steps=attempt.demotion_steps_after,
                    active_arcade_tier=attempt.active_arcade_tier_after,
                    reason=f"Sentinel {attempt.outcome} ({attempt.difficulty})",
                )
                events.append(fsm_event)
                if self._gamification_host is not None:
                    self._gamification_host.dispatch_event(fsm_event)

            if attempt.outcome != "EXACT_PASS" or attempt.speed_flag:
                missed_items.append((attempt, item))

        teaching_payload: Optional[dict[str, Any]] = None
        toast_message: Optional[str] = None

        if missed_items:
            primary_attempt, primary_item = missed_items[0]
            teaching_payload = {
                "attempt": primary_attempt,
                "sentinel": primary_item,
                "all_attempts": list(attempts),
            }
            self.pending_teaching_payload = teaching_payload
        elif attempts and self.manifest.pass_reveal_mode == "toast":
            total_pts = sum(a.points_delta for a in attempts)
            total_coins = sum(a.coins_delta for a in attempts)
            bonus = sum(a.sniper_pinpoint_bonus for a in attempts)
            bonus_text = f" (+{bonus} Sniper Pinpoint!)" if bonus > 0 else ""
            toast_message = f"Calibration Check Passed! +{total_pts} pts · +{total_coins} coins{bonus_text}"
            self.pending_toast = toast_message

        # Clear probe and rotate slot token; real_page_anchor stays intact.
        self.active_probe = None
        self.draft = {}
        self._slot_seq += 1

        return ProbeEvaluationBundle(
            probe=probe,
            attempts=attempts,
            events=events,
            teaching_payload=teaching_payload,
            toast_message=toast_message,
            requires_widget_reset=True,
            preserved_real_page=probe.real_page_anchor,
        )
