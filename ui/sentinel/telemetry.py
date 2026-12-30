"""Zero-contamination Sentinel telemetry storage, resume hydration, and firewall helpers.

All Sentinel audit artifacts write strictly inside ``<out_dir>/sentinel_telemetry/``:
    - ``*_sentinel_log.tsv`` — row-per-attempt calibration telemetry
    - ``*_sentinel_summary.json`` — aggregated per-session standing summary
    - ``*_structured_flags.tsv`` — optional single-rating anatomical region flags

Real QC exports (``*_qc_status.tsv`` and ``checkpoints/*.tsv``) remain 100%
untouched and are further protected by :func:`filter_out_sentinels`.
"""

from __future__ import annotations

import csv
import json
import os
import re
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from models.gamification_models import CalibrationFSMState, RaterProfile, sanitize_rater_id
from models.sentinel_models import SentinelAttemptRecord, StructuredRegionFlagRecord
from utils.cohort import bare_bids_id

_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")

SENTINEL_LOG_COLUMNS: tuple[str, ...] = (
    "attempt_id",
    "slot_token",
    "sentinel_id",
    "bundle_id",
    "presentation_alias",
    "timestamp",
    "rater_id",
    "qc_session_id",
    "pipeline",
    "qc_task",
    "difficulty",
    "expected_final_qc",
    "submitted_final_qc",
    "expected_facets_json",
    "submitted_facets_json",
    "weapon_classes_used_json",
    "weapon_skin_policy",
    "submitted_confidence",
    "target_scope",
    "shot_count",
    "core_recall",
    "adjacent_hits",
    "distant_fp_count",
    "sniper_pinpoint_bonus",
    "voice_note_attached",
    "voice_note_relpath",
    "voice_note_transcript",
    "notes",
    "dwell_time_sec",
    "min_dwell_sec",
    "speed_flag",
    "applied_transforms_json",
    "expected_rule_ids_json",
    "points_delta",
    "debt_delta",
    "coins_delta",
    "score_after",
    "debt_after",
    "effective_debt_after",
    "outcome",
    "fsm_state_before",
    "fsm_state_after",
    "demotion_steps_delta",
    "demotion_steps_after",
    "active_arcade_tier_after",
)

STRUCTURED_FLAG_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "rater_id",
    "qc_session_id",
    "pipeline",
    "qc_task",
    "participant_id",
    "session_id",
    "target_id",
    "hemisphere",
    "lobe",
    "rating",
    "weapon_class",
    "confidence",
)


def _sanitize_slug(value: str, fallback: str) -> str:
    """Sanitize a filename segment for safe storage under ``sentinel_telemetry/``."""
    raw = str(value or "").strip()
    if not raw or "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw or raw == ".":
        return fallback
    cleaned = _SAFE_SLUG_RE.sub("_", raw)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned).lstrip("._").rstrip("_")
    return cleaned[:64] if cleaned else fallback


def _atomic_write_text(target_path: Path, text: str) -> Path:
    """Write ``text`` atomically via ``tmp -> fsync -> os.replace``."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_path.parent,
            prefix=f".{target_path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
        tmp_path = None
        return target_path
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _attempt_to_row(record: SentinelAttemptRecord) -> dict[str, Any]:
    """Serialize a ``SentinelAttemptRecord`` to a flat TSV row dictionary."""
    return {
        "attempt_id": record.attempt_id,
        "slot_token": record.slot_token,
        "sentinel_id": record.sentinel_id,
        "bundle_id": record.bundle_id or "",
        "presentation_alias": record.presentation_alias,
        "timestamp": record.timestamp,
        "rater_id": record.rater_id,
        "qc_session_id": record.qc_session_id,
        "pipeline": record.pipeline,
        "qc_task": record.qc_task,
        "difficulty": record.difficulty,
        "expected_final_qc": record.expected_final_qc,
        "submitted_final_qc": record.submitted_final_qc or "",
        "expected_facets_json": json.dumps(record.expected_facets, sort_keys=True),
        "submitted_facets_json": json.dumps(record.submitted_facets, sort_keys=True),
        "weapon_classes_used_json": json.dumps(record.weapon_classes_used),
        "weapon_skin_policy": record.weapon_skin_policy,
        "submitted_confidence": record.submitted_confidence,
        "target_scope": record.target_scope,
        "shot_count": record.shot_count,
        "core_recall": f"{record.core_recall:.4f}",
        "adjacent_hits": record.adjacent_hits,
        "distant_fp_count": record.distant_fp_count,
        "sniper_pinpoint_bonus": record.sniper_pinpoint_bonus,
        "voice_note_attached": str(bool(record.voice_note_attached)).lower(),
        "voice_note_relpath": record.voice_note_relpath or "",
        "voice_note_transcript": record.voice_note_transcript or "",
        "notes": record.notes,
        "dwell_time_sec": f"{record.dwell_time_sec:.3f}",
        "min_dwell_sec": f"{record.min_dwell_sec:.3f}",
        "speed_flag": str(bool(record.speed_flag)).lower(),
        "applied_transforms_json": json.dumps(record.applied_transforms),
        "expected_rule_ids_json": json.dumps(record.expected_rule_ids),
        "points_delta": record.points_delta,
        "debt_delta": f"{record.debt_delta:.4f}",
        "coins_delta": record.coins_delta,
        "score_after": record.score_after,
        "debt_after": f"{record.debt_after:.4f}",
        "effective_debt_after": f"{record.effective_debt_after:.4f}",
        "outcome": record.outcome,
        "fsm_state_before": record.fsm_state_before,
        "fsm_state_after": record.fsm_state_after,
        "demotion_steps_delta": record.demotion_steps_delta,
        "demotion_steps_after": record.demotion_steps_after,
        "active_arcade_tier_after": record.active_arcade_tier_after,
    }


def _parse_bool(raw: Any) -> bool:
    """Parse a serialized TSV boolean value safely."""
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in {"1", "true", "yes"}


def _parse_json_field(raw: Any, default: Any) -> Any:
    """Parse a JSON-encoded TSV column safely, falling back to ``default``."""
    text = str(raw or "").strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return default


def _row_to_attempt(row: Mapping[str, Any]) -> SentinelAttemptRecord:
    """Reconstruct a ``SentinelAttemptRecord`` from a TSV row mapping."""
    return SentinelAttemptRecord(
        attempt_id=str(row.get("attempt_id", "")),
        slot_token=str(row.get("slot_token", "")),
        sentinel_id=str(row.get("sentinel_id", "")),
        bundle_id=str(row.get("bundle_id", "")).strip() or None,
        presentation_alias=str(row.get("presentation_alias", "")),
        timestamp=str(row.get("timestamp", "")),
        rater_id=str(row.get("rater_id", "")),
        qc_session_id=str(row.get("qc_session_id", "")),
        pipeline=str(row.get("pipeline", "")),
        qc_task=str(row.get("qc_task", "")),
        difficulty=str(row.get("difficulty", "moderate")),  # type: ignore[arg-type]
        expected_final_qc=str(row.get("expected_final_qc", "")),
        submitted_final_qc=str(row.get("submitted_final_qc", "")).strip() or None,
        expected_facets=_parse_json_field(row.get("expected_facets_json"), {}),
        submitted_facets=_parse_json_field(row.get("submitted_facets_json"), {}),
        weapon_classes_used=_parse_json_field(row.get("weapon_classes_used_json"), []),
        weapon_skin_policy=str(row.get("weapon_skin_policy", "standard")),  # type: ignore[arg-type]
        submitted_confidence=str(row.get("submitted_confidence", "high")),  # type: ignore[arg-type]
        target_scope=str(row.get("target_scope", "single_task")),  # type: ignore[arg-type]
        shot_count=int(float(row.get("shot_count", 0) or 0)),
        core_recall=float(row.get("core_recall", 0.0) or 0.0),
        adjacent_hits=int(float(row.get("adjacent_hits", 0) or 0)),
        distant_fp_count=int(float(row.get("distant_fp_count", 0) or 0)),
        sniper_pinpoint_bonus=int(float(row.get("sniper_pinpoint_bonus", 0) or 0)),
        voice_note_attached=_parse_bool(row.get("voice_note_attached")),
        voice_note_relpath=str(row.get("voice_note_relpath", "")).strip() or None,
        voice_note_transcript=str(row.get("voice_note_transcript", "")).strip() or None,
        notes=str(row.get("notes", "")),
        dwell_time_sec=float(row.get("dwell_time_sec", 0.0) or 0.0),
        min_dwell_sec=float(row.get("min_dwell_sec", 0.0) or 0.0),
        speed_flag=_parse_bool(row.get("speed_flag")),
        applied_transforms=_parse_json_field(row.get("applied_transforms_json"), []),
        expected_rule_ids=_parse_json_field(row.get("expected_rule_ids_json"), []),
        points_delta=int(float(row.get("points_delta", 0) or 0)),
        debt_delta=float(row.get("debt_delta", 0.0) or 0.0),
        coins_delta=int(float(row.get("coins_delta", 0) or 0)),
        score_after=int(float(row.get("score_after", 0) or 0)),
        debt_after=float(row.get("debt_after", 0.0) or 0.0),
        effective_debt_after=float(row.get("effective_debt_after", 0.0) or 0.0),
        outcome=str(row.get("outcome", "MISS")),  # type: ignore[arg-type]
        fsm_state_before=str(row.get("fsm_state_before", "CALIBRATED")),  # type: ignore[arg-type]
        fsm_state_after=str(row.get("fsm_state_after", "CALIBRATED")),  # type: ignore[arg-type]
        demotion_steps_delta=int(float(row.get("demotion_steps_delta", 0) or 0)),
        demotion_steps_after=int(float(row.get("demotion_steps_after", 0) or 0)),
        active_arcade_tier_after=int(float(row.get("active_arcade_tier_after", 0) or 0)),
    )


@dataclass
class HydratedSentinelState:
    """Calibration state reconstructed from a persisted ``*_sentinel_log.tsv``."""

    attempts: list[SentinelAttemptRecord] = field(default_factory=list)
    calibration_score: int = 0
    remediation_debt: float = 0.0
    effective_debt: float = 0.0
    fsm_state: CalibrationFSMState = "CALIBRATED"
    consecutive_exact_passes: int = 0
    consecutive_misses: int = 0
    total_sentinels_seen: int = 0
    total_sentinels_passed: int = 0
    weak_rule_ids: list[str] = field(default_factory=list)
    demotion_steps: int = 0
    active_arcade_tier: int = 0
    use_counts: dict[str, int] = field(default_factory=dict)
    last_used_trial_index: dict[str, int] = field(default_factory=dict)
    total_injected_gold_fail: int = 0
    total_injected_total: int = 0
    consecutive_gold_fail: int = 0
    used_aliases: list[str] = field(default_factory=list)


def hydrate_state_from_log(log_path: Path | str) -> HydratedSentinelState:
    """Reconstruct durable Sentinel calibration state from a ``*_sentinel_log.tsv``.

    Prevents browser reloads or session restarts from wiping calibration debt,
    FSM remediation status, Standalone Arcade demotions, or reuse cooldowns.

    Args:
        log_path: Path to a persisted ``*_sentinel_log.tsv`` file.

    Returns:
        :class:`HydratedSentinelState` populated in chronological row order.
    """
    path = Path(log_path)
    state = HydratedSentinelState()
    if not path.is_file():
        return state

    with open(path, encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for trial_idx, row in enumerate(reader):
            if not row or not str(row.get("attempt_id", "")).strip():
                continue
            attempt = _row_to_attempt(row)
            state.attempts.append(attempt)
            state.calibration_score = attempt.score_after
            state.remediation_debt = attempt.debt_after
            state.effective_debt = attempt.effective_debt_after
            state.fsm_state = attempt.fsm_state_after
            state.demotion_steps = attempt.demotion_steps_after
            state.active_arcade_tier = attempt.active_arcade_tier_after
            state.total_sentinels_seen += 1

            key_id = attempt.bundle_id or attempt.sentinel_id
            state.use_counts[attempt.sentinel_id] = state.use_counts.get(attempt.sentinel_id, 0) + 1
            state.last_used_trial_index[attempt.sentinel_id] = trial_idx
            if attempt.bundle_id:
                state.use_counts[key_id] = state.use_counts.get(key_id, 0) + 1
                state.last_used_trial_index[key_id] = trial_idx

            if attempt.presentation_alias and attempt.presentation_alias not in state.used_aliases:
                state.used_aliases.append(attempt.presentation_alias)

            state.total_injected_total += 1
            if str(attempt.expected_final_qc).upper() == "FAIL":
                state.total_injected_gold_fail += 1
                state.consecutive_gold_fail += 1
            else:
                state.consecutive_gold_fail = 0

            if attempt.outcome == "EXACT_PASS" and not attempt.speed_flag:
                state.total_sentinels_passed += 1
                state.consecutive_exact_passes += 1
                state.consecutive_misses = 0
                for rid in attempt.expected_rule_ids:
                    if rid in state.weak_rule_ids:
                        state.weak_rule_ids.remove(rid)
            elif attempt.points_delta < 0:
                state.consecutive_exact_passes = 0
                state.consecutive_misses += 1
                for rid in attempt.expected_rule_ids:
                    if rid and rid not in state.weak_rule_ids:
                        state.weak_rule_ids.append(rid)
            elif attempt.speed_flag:
                state.consecutive_exact_passes = 0

    return state


def reconcile_profile_with_log(profile: RaterProfile, log_path: Path | str) -> RaterProfile:
    """Reconcile a loaded ``RaterProfile`` against a persisted Sentinel log.

    Ensures reload/resume never clears calibration debt or Standalone Arcade
    demotion steps recorded in ``*_sentinel_log.tsv``.
    """
    hydrated = hydrate_state_from_log(log_path)
    if not hydrated.attempts:
        return profile

    cal = profile.calibration
    cal.calibration_score = hydrated.calibration_score
    cal.remediation_debt = hydrated.remediation_debt
    cal.fsm_state = hydrated.fsm_state
    cal.consecutive_exact_passes = hydrated.consecutive_exact_passes
    cal.consecutive_misses = hydrated.consecutive_misses
    cal.total_sentinels_seen = max(cal.total_sentinels_seen, hydrated.total_sentinels_seen)
    cal.total_sentinels_passed = max(cal.total_sentinels_passed, hydrated.total_sentinels_passed)
    cal.weak_rule_ids = list(hydrated.weak_rule_ids)
    profile.arcade.demotion_steps = max(profile.arcade.demotion_steps, hydrated.demotion_steps)
    return profile


def _record_is_sentinel(record: Any) -> bool:
    """Return ``True`` if ``record`` is a Sentinel record or tagged ``is_sentinel=True``."""
    if isinstance(record, SentinelAttemptRecord):
        return True
    if isinstance(record, Mapping):
        return bool(record.get("is_sentinel", False))
    return bool(getattr(record, "is_sentinel", False))


def _record_identity_key(record: Any) -> tuple[str, Optional[str]]:
    """Extract normalized ``(bare_pid, bare_sid)`` key from a record or dict."""
    if isinstance(record, Mapping):
        pid = str(record.get("participant_id", "") or "").strip()
        sid_raw = record.get("session_id")
    else:
        pid = str(getattr(record, "participant_id", "") or "").strip()
        sid_raw = getattr(record, "session_id", None)

    bare_pid = bare_bids_id(pid, "sub-") if pid else ""
    if sid_raw is not None and str(sid_raw).strip() and str(sid_raw).strip().lower() not in {"none", "nan"}:
        bare_sid: Optional[str] = bare_bids_id(str(sid_raw).strip(), "ses-")
    else:
        bare_sid = None
    return (bare_pid, bare_sid)


def _record_raw_pid(record: Any) -> str:
    """Extract raw ``participant_id`` string from a record or dict."""
    if isinstance(record, Mapping):
        return str(record.get("participant_id", "") or "").strip()
    return str(getattr(record, "participant_id", "") or "").strip()


def filter_out_sentinels(
    records: Sequence[Any],
    *,
    valid_cohort_keys: Optional[set[tuple[str, Optional[str]]]] = None,
    sentinel_aliases: Optional[Iterable[str]] = None,
) -> list[Any]:
    """Defense-in-depth Layer-4 firewall rejecting Sentinel records before export.

    Filters out:
        1. Any :class:`SentinelAttemptRecord` instance.
        2. Any object or dict carrying ``is_sentinel=True``.
        3. Any record whose ``participant_id`` matches a known blind
           ``presentation_alias`` in ``sentinel_aliases``.
        4. When ``valid_cohort_keys`` is supplied, any record whose normalized
           ``(bare_pid, bare_sid)`` is absent from the real cohort.

    Args:
        records: Candidate records headed for ``qc_records``, checkpoints, or
            15-column ``*_qc_status.tsv`` export.
        valid_cohort_keys: Optional set of ``(bare_pid, bare_sid)`` keys from
            ``utils.cohort.cohort_page_keys(qc_cohort)``.
        sentinel_aliases: Optional collection of blind presentation aliases used
            during this session.

    Returns:
        Clean list containing strictly legitimate real-cohort records.
    """
    alias_set = {str(a).strip().lower() for a in (sentinel_aliases or []) if str(a).strip()}
    clean: list[Any] = []
    for rec in records:
        if _record_is_sentinel(rec):
            continue
        raw_pid = _record_raw_pid(rec)
        if alias_set and raw_pid.lower() in alias_set:
            continue
        if valid_cohort_keys is not None:
            ident = _record_identity_key(rec)
            # Also match bare_pid-only when cohort has no sessions (sid=None).
            if ident not in valid_cohort_keys and (ident[0], None) not in valid_cohort_keys:
                continue
        clean.append(rec)
    return clean


class SentinelTelemetryWriter:
    """Segregated writer for ``<out_dir>/sentinel_telemetry/`` audit artifacts."""

    def __init__(
        self,
        out_dir: Path | str,
        *,
        rater_id: str,
        pipeline: str,
        qc_task: str,
        qc_session_id: str,
    ) -> None:
        """Initialize segregated telemetry paths under ``<out_dir>/sentinel_telemetry/``.

        Args:
            out_dir: Root QC Studio output directory.
            rater_id: Rater identifier (sanitized via ``sanitize_rater_id``).
            pipeline: Active QC pipeline name.
            qc_task: Active QC task name (or ``'all'``).
            qc_session_id: Active QC session identifier.
        """
        self._out_dir = Path(out_dir).expanduser().resolve()
        self._telemetry_dir = self._out_dir / "sentinel_telemetry"
        self._rater_id = sanitize_rater_id(rater_id)
        self._pipeline = _sanitize_slug(pipeline, "pipeline")
        self._qc_task = _sanitize_slug(qc_task, "task")
        self._qc_session_id = _sanitize_slug(qc_session_id, "session")

        prefix = f"{self._rater_id}_{self._pipeline}_{self._qc_task}_{self._qc_session_id}"
        self._log_path = self._telemetry_dir / f"{prefix}_sentinel_log.tsv"
        self._summary_path = self._telemetry_dir / f"{prefix}_sentinel_summary.json"
        self._structured_flags_path = self._telemetry_dir / f"{prefix}_structured_flags.tsv"

    @property
    def telemetry_dir(self) -> Path:
        """Resolved ``<out_dir>/sentinel_telemetry`` directory."""
        return self._telemetry_dir

    @property
    def log_path(self) -> Path:
        """Path to ``*_sentinel_log.tsv``."""
        return self._log_path

    @property
    def summary_path(self) -> Path:
        """Path to ``*_sentinel_summary.json``."""
        return self._summary_path

    @property
    def structured_flags_path(self) -> Path:
        """Path to ``*_structured_flags.tsv``."""
        return self._structured_flags_path

    def append_attempt(self, record: SentinelAttemptRecord) -> Path:
        """Persist ``record`` to ``*_sentinel_log.tsv`` and refresh ``*_sentinel_summary.json``."""
        existing = hydrate_state_from_log(self._log_path).attempts
        existing.append(record)
        self._write_attempts_tsv(existing)
        self.write_summary(existing)
        return self._log_path

    def write_attempts(self, records: Sequence[SentinelAttemptRecord]) -> Path:
        """Atomically overwrite ``*_sentinel_log.tsv`` and refresh ``*_sentinel_summary.json``."""
        self._write_attempts_tsv(records)
        self.write_summary(records)
        return self._log_path

    def _write_attempts_tsv(self, records: Sequence[SentinelAttemptRecord]) -> None:
        """Atomically serialize all ``SentinelAttemptRecord`` rows as strict TSV."""
        lines: list[str] = ["\t".join(SENTINEL_LOG_COLUMNS)]
        for record in records:
            row = _attempt_to_row(record)
            cells = [str(row.get(col, "")).replace("\t", " ").replace("\r\n", " ").replace("\n", " ") for col in SENTINEL_LOG_COLUMNS]
            lines.append("\t".join(cells))
        _atomic_write_text(self._log_path, "\n".join(lines) + "\n")

    def update_attempt_transcript(self, slot_token: str, transcript: str, *, voice_note_relpath: Optional[str] = None) -> bool:
        """Patch a late async voice transcript onto a historical Sentinel log row."""
        existing = hydrate_state_from_log(self._log_path).attempts
        updated = False
        patched: list[SentinelAttemptRecord] = []
        for rec in existing:
            if rec.slot_token == slot_token:
                updates: dict[str, Any] = {
                    "voice_note_attached": True,
                    "voice_note_transcript": transcript,
                }
                if voice_note_relpath is not None:
                    updates["voice_note_relpath"] = voice_note_relpath
                patched.append(rec.model_copy(update=updates))
                updated = True
            else:
                patched.append(rec)
        if updated:
            self.write_attempts(patched)
        return updated

    def write_summary(self, records: Sequence[SentinelAttemptRecord]) -> Path:
        """Compute and atomically persist ``*_sentinel_summary.json``."""
        total = len(records)
        exact_passes = sum(1 for r in records if r.outcome == "EXACT_PASS" and not r.speed_flag)
        speed_flagged = sum(1 for r in records if r.speed_flag)
        voice_attached = sum(1 for r in records if r.voice_note_attached)

        outcomes: dict[str, int] = {}
        by_difficulty: dict[str, dict[str, int]] = {}
        weak_rules: list[str] = []

        for rec in records:
            outcomes[rec.outcome] = outcomes.get(rec.outcome, 0) + 1
            diff_bucket = by_difficulty.setdefault(rec.difficulty, {"total": 0, "exact_pass": 0})
            diff_bucket["total"] += 1
            if rec.outcome == "EXACT_PASS" and not rec.speed_flag:
                diff_bucket["exact_pass"] += 1
                for rid in rec.expected_rule_ids:
                    if rid in weak_rules:
                        weak_rules.remove(rid)
            elif rec.points_delta < 0:
                for rid in rec.expected_rule_ids:
                    if rid and rid not in weak_rules:
                        weak_rules.append(rid)

        latest = records[-1] if records else None
        payload = {
            "schema_version": "1.0",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "rater_id": self._rater_id,
            "pipeline": self._pipeline,
            "qc_task": self._qc_task,
            "qc_session_id": self._qc_session_id,
            "total_sentinels_seen": total,
            "total_sentinels_passed": exact_passes,
            "exact_pass_rate": round(exact_passes / total, 4) if total > 0 else 0.0,
            "mean_core_recall": round(sum(r.core_recall for r in records) / total, 4) if total > 0 else 0.0,
            "speed_flagged_count": speed_flagged,
            "voice_notes_attached_count": voice_attached,
            "calibration_score": latest.score_after if latest else 0,
            "remediation_debt": latest.debt_after if latest else 0.0,
            "effective_debt": latest.effective_debt_after if latest else 0.0,
            "fsm_state": latest.fsm_state_after if latest else "CALIBRATED",
            "demotion_steps": latest.demotion_steps_after if latest else 0,
            "active_arcade_tier": latest.active_arcade_tier_after if latest else 0,
            "outcome_counts": outcomes,
            "accuracy_by_difficulty": {
                diff: {
                    "total": bucket["total"],
                    "exact_pass": bucket["exact_pass"],
                    "rate": round(bucket["exact_pass"] / bucket["total"], 4) if bucket["total"] > 0 else 0.0,
                }
                for diff, bucket in sorted(by_difficulty.items())
            },
            "weak_rule_ids": weak_rules,
        }
        return _atomic_write_text(self._summary_path, json.dumps(payload, indent=2) + "\n")

    def append_structured_flags(self, flags: Sequence[StructuredRegionFlagRecord]) -> Path:
        """Append optional single-rating anatomical region flags to ``*_structured_flags.tsv``."""
        existing_rows: list[dict[str, str]] = []
        if self._structured_flags_path.is_file():
            with open(self._structured_flags_path, encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle, delimiter="\t")
                existing_rows.extend(reader)

        for flag in flags:
            existing_rows.append(
                {
                    "timestamp": flag.timestamp,
                    "rater_id": flag.rater_id,
                    "qc_session_id": flag.qc_session_id,
                    "pipeline": flag.pipeline,
                    "qc_task": flag.qc_task,
                    "participant_id": flag.participant_id,
                    "session_id": flag.session_id,
                    "target_id": flag.target_id,
                    "hemisphere": flag.hemisphere or "",
                    "lobe": flag.lobe or "",
                    "rating": flag.rating,
                    "weapon_class": flag.weapon_class or "",
                    "confidence": flag.confidence or "",
                }
            )

        lines = ["\t".join(STRUCTURED_FLAG_COLUMNS)]
        for row in existing_rows:
            cells = [str(row.get(col, "")).replace("\t", " ").replace("\r\n", " ").replace("\n", " ") for col in STRUCTURED_FLAG_COLUMNS]
            lines.append("\t".join(cells))
        return _atomic_write_text(self._structured_flags_path, "\n".join(lines) + "\n")


def _compute_cohen_kappa(labels_a: Sequence[str], labels_b: Sequence[str]) -> Optional[float]:
    """Compute unweighted Cohen's kappa for two aligned label sequences."""
    n = len(labels_a)
    if n == 0 or n != len(labels_b):
        return None
    observed = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    categories = sorted(set(labels_a) | set(labels_b))
    expected = 0.0
    for cat in categories:
        pa = sum(1 for a in labels_a if a == cat) / n
        pb = sum(1 for b in labels_b if b == cat) / n
        expected += pa * pb
    if abs(1.0 - expected) < 1e-12:
        return 1.0 if abs(observed - 1.0) < 1e-12 else 0.0
    return round((observed - expected) / (1.0 - expected), 4)


def aggregate_cross_rater_reliability(telemetry_dir: Path | str) -> dict[str, Any]:
    """Aggregate cross-rater calibration accuracy and inter-rater agreement.

    Reads every ``*_sentinel_log.tsv`` inside ``telemetry_dir`` and summarizes
    per-rater accuracy, sensitivity/specificity, per-sentinel item difficulty,
    and pairwise Cohen's kappa across raters who rated overlapping Sentinels.

    Args:
        telemetry_dir: Path to ``<out_dir>/sentinel_telemetry``.

    Returns:
        JSON-serializable summary dictionary.
    """
    base = Path(telemetry_dir)
    if not base.exists() or not base.is_dir():
        return {
            "total_attempts": 0,
            "overall_exact_pass_rate": 0.0,
            "raters": {},
            "per_sentinel": {},
            "pairwise_cohen_kappa": {},
            "mean_pairwise_kappa": None,
        }

    all_attempts: list[SentinelAttemptRecord] = []
    for log_file in sorted(base.glob("*_sentinel_log.tsv")):
        if log_file.is_file():
            all_attempts.extend(hydrate_state_from_log(log_file).attempts)

    if not all_attempts:
        return {
            "total_attempts": 0,
            "overall_exact_pass_rate": 0.0,
            "raters": {},
            "per_sentinel": {},
            "pairwise_cohen_kappa": {},
            "mean_pairwise_kappa": None,
        }

    by_rater: dict[str, list[SentinelAttemptRecord]] = {}
    by_sentinel: dict[str, list[SentinelAttemptRecord]] = {}
    # Latest submitted verdict per (rater_id, sentinel_id) for pairwise kappa.
    rater_sentinel_verdict: dict[str, dict[str, str]] = {}

    for attempt in all_attempts:
        by_rater.setdefault(attempt.rater_id, []).append(attempt)
        by_sentinel.setdefault(attempt.sentinel_id, []).append(attempt)
        verdict = str(attempt.submitted_final_qc or "UNRATED").upper()
        rater_sentinel_verdict.setdefault(attempt.rater_id, {})[attempt.sentinel_id] = verdict

    raters_summary: dict[str, dict[str, Any]] = {}
    for rater_id, attempts in sorted(by_rater.items()):
        n = len(attempts)
        exact = sum(1 for a in attempts if a.outcome == "EXACT_PASS" and not a.speed_flag)
        gold_fails = [a for a in attempts if str(a.expected_final_qc).upper() == "FAIL"]
        gold_passes = [a for a in attempts if str(a.expected_final_qc).upper() == "PASS"]
        detected_fails = sum(1 for a in gold_fails if str(a.submitted_final_qc or "").upper() in {"FAIL", "UNCERTAIN"})
        cleared_passes = sum(1 for a in gold_passes if str(a.submitted_final_qc or "").upper() == "PASS")
        speed_flags = sum(1 for a in attempts if a.speed_flag)
        latest = attempts[-1]
        raters_summary[rater_id] = {
            "total_attempts": n,
            "exact_pass_rate": round(exact / n, 4),
            "sensitivity_gold_fail": round(detected_fails / len(gold_fails), 4) if gold_fails else None,
            "specificity_gold_pass": round(cleared_passes / len(gold_passes), 4) if gold_passes else None,
            "mean_core_recall": round(sum(a.core_recall for a in attempts) / n, 4),
            "speed_flag_rate": round(speed_flags / n, 4),
            "final_score": latest.score_after,
            "final_debt": latest.debt_after,
            "final_fsm_state": latest.fsm_state_after,
        }

    per_sentinel_summary: dict[str, dict[str, Any]] = {}
    for sentinel_id, attempts in sorted(by_sentinel.items()):
        n = len(attempts)
        exact = sum(1 for a in attempts if a.outcome == "EXACT_PASS" and not a.speed_flag)
        verdict_dist: dict[str, int] = {}
        for a in attempts:
            v = str(a.submitted_final_qc or "UNRATED").upper()
            verdict_dist[v] = verdict_dist.get(v, 0) + 1
        per_sentinel_summary[sentinel_id] = {
            "total_attempts": n,
            "unique_raters": len({a.rater_id for a in attempts}),
            "expected_final_qc": attempts[0].expected_final_qc,
            "difficulty": attempts[0].difficulty,
            "exact_pass_rate": round(exact / n, 4),
            "verdict_distribution": verdict_dist,
        }

    rater_ids = sorted(rater_sentinel_verdict.keys())
    pairwise_kappa: dict[str, dict[str, Any]] = {}
    kappa_values: list[float] = []
    for i, rater_a in enumerate(rater_ids):
        for rater_b in rater_ids[i + 1 :]:
            shared_ids = sorted(set(rater_sentinel_verdict[rater_a]) & set(rater_sentinel_verdict[rater_b]))
            if not shared_ids:
                continue
            labels_a = [rater_sentinel_verdict[rater_a][sid] for sid in shared_ids]
            labels_b = [rater_sentinel_verdict[rater_b][sid] for sid in shared_ids]
            kappa = _compute_cohen_kappa(labels_a, labels_b)
            pair_key = f"{rater_a}__vs__{rater_b}"
            pairwise_kappa[pair_key] = {
                "shared_sentinels": len(shared_ids),
                "cohen_kappa": kappa,
            }
            if kappa is not None:
                kappa_values.append(kappa)

    total_attempts = len(all_attempts)
    total_exact = sum(1 for a in all_attempts if a.outcome == "EXACT_PASS" and not a.speed_flag)
    mean_kappa = round(sum(kappa_values) / len(kappa_values), 4) if kappa_values else None

    return {
        "total_attempts": total_attempts,
        "overall_exact_pass_rate": round(total_exact / total_attempts, 4),
        "raters": raters_summary,
        "per_sentinel": per_sentinel_summary,
        "pairwise_cohen_kappa": pairwise_kappa,
        "mean_pairwise_kappa": mean_kappa,
    }


def load_sentinel_log_dataframe(log_path: Path | str) -> pd.DataFrame:
    """Load a ``*_sentinel_log.tsv`` into a pandas DataFrame preserving column schema."""
    path = Path(log_path)
    if not path.is_file():
        return pd.DataFrame(columns=list(SENTINEL_LOG_COLUMNS))
    return pd.read_csv(path, sep="\t", dtype=str).fillna("")
