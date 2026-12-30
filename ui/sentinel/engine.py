"""Adaptive Sentinel Calibration Engine and Dual-Mode Coin/Demotion Economy.

Sole authority for:
    - 3-priority-workflow spatial and confidence-weighted grading
      (``FS_preproc_workflow``, ``FS_surface_workflow``, ``FS_volume_workflow``,
      plus single-rating tasks)
    - Proper-scoring Table 3B score/debt matrix with consecutive-miss scaling,
      dwell-time anti-gaming, and 4-state calibration FSM
    - Deterministic PRNG hazard injection, small-cohort auto-scaling,
      gold-FAIL counter-bias, Rapid All-Clear Detector, and neuroimaging-safe
      reuse transforms
    - Verdict-neutral real-scan coin rewards (SHA-256 deduplicated) and
      Standalone Arcade demotion/recovery (never touching Real QC weapons)
"""

from __future__ import annotations

import hashlib
import random
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

from gamification.arsenal import (
    compute_eligible_tier,
    get_rank_title_for_tier,
    get_weapon_by_tier,
    get_weapon_spec,
)
from gamification.targets import (
    FS_PREPROC_ARTIFACTS,
    FS_SURFACE_FACET_MAP,
    FS_VOLUME_FACET_MAP,
)
from models.gamification_models import CalibrationFSMState, RaterProfile, sanitize_rater_id
from models.sentinel_models import (
    AdaptivePolicy,
    SentinelAttemptRecord,
    SentinelBundle,
    SentinelDifficulty,
    SentinelGroundTruth,
    SentinelItem,
    SentinelManifest,
    SentinelOutcome,
    SentinelSubmission,
)
from sentinel.sanitizer import LATERALIZED_FREESURFER_TASKS, is_lr_flip_allowed_for_sentinel
from sentinel.telemetry import HydratedSentinelState, hydrate_state_from_log

# Canonical Table 3B proper-scoring matrix: (outcome, difficulty) -> (delta_score, delta_debt)
# Note: EXACT_PASS depends on gold ground truth ('FAIL'/'UNCERTAIN' vs 'PASS').
EXACT_PASS_FAIL_GOLD_TABLE: dict[SentinelDifficulty, tuple[int, float]] = {
    "obvious": (45, -1.0),
    "moderate": (65, -1.0),
    "subtle": (85, -1.25),
}

EXACT_PASS_PASS_GOLD_TABLE: dict[SentinelDifficulty, tuple[int, float]] = {
    "obvious": (25, -1.0),
    "moderate": (40, -1.0),
    "subtle": (55, -1.0),
}

SCORING_MATRIX: dict[SentinelOutcome, dict[SentinelDifficulty, tuple[int, float]]] = {
    "EXACT_PASS": EXACT_PASS_FAIL_GOLD_TABLE,
    "CAUTIOUS_MATCH": {
        "obvious": (-15, 0.5),
        "moderate": (20, -0.5),
        "subtle": (45, -0.75),
    },
    "LOCALIZATION_PARTIAL": {
        "obvious": (-15, 0.5),
        "moderate": (-10, 0.5),
        "subtle": (-5, 0.25),
    },
    "OVERKILL_PARTIAL_MISS": {
        "obvious": (-35, 1.5),
        "moderate": (-25, 1.0),
        "subtle": (-15, 0.75),
    },
    "WRONG_REGION_PARTIAL": {
        "obvious": (-35, 1.5),
        "moderate": (-25, 1.25),
        "subtle": (-15, 1.0),
    },
    "SOFT_FALSE_ALARM": {
        "obvious": (-15, 0.5),
        "moderate": (-10, 0.5),
        "subtle": (-5, 0.25),
    },
    "FALSE_ALARM": {
        "obvious": (-40, 1.5),
        "moderate": (-25, 1.0),
        "subtle": (-15, 0.5),
    },
    "SEVERE_FALSE_ALARM": {
        "obvious": (-65, 2.5),
        "moderate": (-45, 2.0),
        "subtle": (-30, 1.5),
    },
    "MISS": {
        "obvious": (-85, 3.0),
        "moderate": (-55, 2.0),
        "subtle": (-30, 1.0),
    },
}

# Sentinel coin deltas (+30/+50/+75 on EXACT_PASS; -10 to -70 on misses; wallet floored at 0)
SENTINEL_COIN_DELTAS: dict[SentinelOutcome, dict[SentinelDifficulty, int]] = {
    "EXACT_PASS": {"obvious": 30, "moderate": 50, "subtle": 75},
    "CAUTIOUS_MATCH": {"obvious": -10, "moderate": 15, "subtle": 30},
    "LOCALIZATION_PARTIAL": {"obvious": -15, "moderate": -10, "subtle": -10},
    "OVERKILL_PARTIAL_MISS": {"obvious": -35, "moderate": -25, "subtle": -15},
    "WRONG_REGION_PARTIAL": {"obvious": -35, "moderate": -25, "subtle": -15},
    "SOFT_FALSE_ALARM": {"obvious": -15, "moderate": -10, "subtle": -10},
    "FALSE_ALARM": {"obvious": -40, "moderate": -25, "subtle": -15},
    "SEVERE_FALSE_ALARM": {"obvious": -60, "moderate": -45, "subtle": -30},
    "MISS": {"obvious": -70, "moderate": -50, "subtle": -30},
}

SNIPER_PINPOINT_BONUS = 10

SEVERE_MISS_OUTCOMES: frozenset[SentinelOutcome] = frozenset(
    {
        "MISS",
        "SEVERE_FALSE_ALARM",
        "FALSE_ALARM",
        "OVERKILL_PARTIAL_MISS",
        "WRONG_REGION_PARTIAL",
    }
)

# Canonical same-hemisphere volumetric adjacency clusters
FS_VOLUME_ADJACENCY_CLUSTERS: dict[str, frozenset[str]] = {
    "medial_temporal": frozenset({"hippocamp", "whol amyg"}),
    "striatum": frozenset({"caudate n", "putamen n", "gl pallid", "accumbens"}),
    "diencephalon": frozenset({"whol thal", "ventrl DC"}),
    "cerebellum": frozenset({"cerebl WM", "cerebl cx"}),
    "midline": frozenset({"M brainstem"}),
}

REAL_SCAN_BASE_COINS_BY_TASK: dict[str, int] = {
    "FS_surface_workflow": 25,
    "FS_volume_workflow": 15,
    "FS_preproc_workflow": 10,
}

STANDING_COIN_MULTIPLIERS: dict[CalibrationFSMState, float] = {
    "CALIBRATED": 1.0,
    "WATCH": 0.75,
    "REMEDIATION": 0.25,
    "ESCALATED_ALERT": 0.0,
}


@dataclass(frozen=True)
class SelectionDecision:
    """Result of an injection cadence & candidate selection check."""

    should_inject: bool
    sentinel_item: Optional[SentinelItem] = None
    sentinel_bundle: Optional[SentinelBundle] = None
    insertion_reason: str = ""
    hazard_probability: float = 0.0
    applied_transforms: tuple[str, ...] = ()
    hemisphere_mirrored: bool = False
    reuse_index: int = 0
    pool_exhausted: bool = False


@dataclass(frozen=True)
class SpatialGradeResult:
    """Pure grading breakdown prior to score/debt/FSM state mutation."""

    outcome: SentinelOutcome
    submitted_final_qc: Optional[str]
    core_recall: float
    adjacent_hits: int
    distant_fp_count: int
    sniper_pinpoint_bonus: int
    workflow_kind: Literal["preproc", "surface", "volume", "single", "generic_multi"]


def swap_hemisphere_facet(facet: str) -> str:
    """Swap leading ``'L '`` and ``'R '`` hemisphere prefixes; keep midline ``'M '`` intact."""
    text = str(facet)
    if text.startswith("L "):
        return f"R {text[2:]}"
    if text.startswith("R "):
        return f"L {text[2:]}"
    return text


def mirror_ground_truth_hemispheres(ground_truth: SentinelGroundTruth) -> SentinelGroundTruth:
    """Return a copy of ``ground_truth`` with all ``L``/``R`` facet labels swapped."""
    return ground_truth.model_copy(
        update={
            "expected_facets": {swap_hemisphere_facet(k): v for k, v in ground_truth.expected_facets.items()},
            "core_facets": [swap_hemisphere_facet(f) for f in ground_truth.core_facets],
            "adjacent_tolerance_facets": [swap_hemisphere_facet(f) for f in ground_truth.adjacent_tolerance_facets],
            "expected_regions": [swap_hemisphere_facet(r) for r in ground_truth.expected_regions],
        }
    )


def get_volume_cluster_neighbors(facet: str) -> set[str]:
    """Return canonical same-hemisphere volumetric adjacency cluster neighbors for ``facet``."""
    info = FS_VOLUME_FACET_MAP.get(facet)
    if info is None:
        return set()
    hemi, cluster = info
    if hemi == "M":
        return set()
    return {
        other
        for other, (other_hemi, other_cluster) in FS_VOLUME_FACET_MAP.items()
        if other != facet and other_hemi == hemi and other_cluster == cluster
    }


def get_surface_lobe_neighbors(facet: str) -> set[str]:
    """Return same-hemisphere same-lobe cortical facets for ``facet``."""
    info = FS_SURFACE_FACET_MAP.get(facet)
    if info is None:
        return set()
    hemi, lobe = info
    return {other for other, (other_hemi, other_lobe) in FS_SURFACE_FACET_MAP.items() if other != facet and other_hemi == hemi and other_lobe == lobe}


def _infer_workflow_kind(
    qc_task: str,
    core_facets: Iterable[str],
    submitted_facets: Mapping[str, Optional[str]],
) -> Literal["preproc", "surface", "volume", "single", "generic_multi"]:
    """Identify the grading workflow family from task name and facet vocabulary."""
    if qc_task == "FS_surface_workflow":
        return "surface"
    if qc_task == "FS_volume_workflow":
        return "volume"
    if qc_task == "FS_preproc_workflow":
        return "preproc"

    all_facets = set(core_facets) | set(submitted_facets.keys())
    if all_facets & set(FS_SURFACE_FACET_MAP.keys()):
        return "surface"
    if all_facets & set(FS_VOLUME_FACET_MAP.keys()):
        return "volume"
    if all_facets & set(FS_PREPROC_ARTIFACTS):
        return "preproc"
    if all_facets:
        return "generic_multi"
    return "single"


def _derive_submitted_final_qc(submission: SentinelSubmission) -> Optional[str]:
    """Determine effective task-level verdict matching QC Studio's multi-facet semantics."""
    if submission.final_qc is not None and str(submission.final_qc).strip():
        return str(submission.final_qc).strip().upper()

    values = [str(v).strip().upper() for v in submission.ratings.values() if v is not None and str(v).strip()]
    if not values:
        return None
    if "FAIL" in values:
        return "FAIL"
    if "UNCERTAIN" in values:
        return "UNCERTAIN"
    if all(v == "PASS" for v in values):
        return "PASS"
    return values[0]


def _shares_same_hemisphere_group(
    flagged: Iterable[str],
    core_set: set[str],
    workflow_kind: Literal["preproc", "surface", "volume", "single", "generic_multi"],
) -> bool:
    """Return True if any flagged facet shares the exact hemisphere & lobe/cluster of a core facet."""
    if workflow_kind == "surface":
        core_groups = {FS_SURFACE_FACET_MAP[f] for f in core_set if f in FS_SURFACE_FACET_MAP}
        for facet in flagged:
            if facet in FS_SURFACE_FACET_MAP and FS_SURFACE_FACET_MAP[facet] in core_groups:
                return True
        return False

    if workflow_kind == "volume":
        core_groups = {FS_VOLUME_FACET_MAP[f] for f in core_set if f in FS_VOLUME_FACET_MAP}
        for facet in flagged:
            if facet in FS_VOLUME_FACET_MAP and FS_VOLUME_FACET_MAP[facet] in core_groups:
                return True
        return False

    return False


def grade_sentinel_submission(
    sentinel: SentinelItem,
    submission: SentinelSubmission,
    *,
    hemisphere_mirrored: bool = False,
    pistol_maps_to: Literal["UNCERTAIN", "FAIL"] = "UNCERTAIN",
) -> SpatialGradeResult:
    """Grade ``submission`` against ``sentinel`` across all 3 priority workflows.

    Args:
        sentinel: Target :class:`SentinelItem` with gold ground truth.
        submission: Rater's structured submission payload.
        hemisphere_mirrored: True when an authorized horizontal flip mirrored
            the 2D montage and ground truth must swap ``L``/``R`` labels.
        pistol_maps_to: Configured Pistol verdict mapping (``'UNCERTAIN'`` or ``'FAIL'``).

    Returns:
        :class:`SpatialGradeResult` containing the canonical outcome, recall,
        adjacent hits, distant false-positive count, and Sniper bonus eligibility.
    """
    gt = mirror_ground_truth_hemispheres(sentinel.ground_truth) if hemisphere_mirrored else sentinel.ground_truth
    gold_verdict = str(gt.expected_final_qc).strip().upper()
    submitted_verdict = _derive_submitted_final_qc(submission)

    core_set: set[str] = set(gt.core_facets)
    if not core_set and gt.expected_facets:
        core_set = {f for f, v in gt.expected_facets.items() if str(v).strip().upper() in {"FAIL", "UNCERTAIN"}}

    workflow_kind = _infer_workflow_kind(sentinel.qc_task, core_set, submission.ratings)

    flagged_facets: set[str] = {
        facet for facet, rating in submission.ratings.items() if rating is not None and str(rating).strip().upper() in {"FAIL", "UNCERTAIN"}
    }

    weapons = set(submission.weapon_classes_used)
    is_heavy_bulk = (submission.target_scope == "whole_brain_bulk") or ("heavy_bulk" in weapons)
    is_sniper = ("sniper" in weapons) or (submission.target_scope == "pinpoint_facet")
    is_low_conf_pistol = (
        (weapons == {"pistol"})
        or (submission.submitted_confidence == "low" and submitted_verdict == "UNCERTAIN")
        or (pistol_maps_to == "FAIL" and weapons == {"pistol"} and submission.submitted_confidence == "low")
    )

    # Branch 1: Gold PASS (Clean scan)
    if gold_verdict == "PASS":
        if submitted_verdict == "PASS" and not flagged_facets:
            return SpatialGradeResult(
                outcome="EXACT_PASS",
                submitted_final_qc=submitted_verdict,
                core_recall=1.0,
                adjacent_hits=0,
                distant_fp_count=0,
                sniper_pinpoint_bonus=0,
                workflow_kind=workflow_kind,
            )
        fp_count = len(flagged_facets) if flagged_facets else (1 if submitted_verdict in {"FAIL", "UNCERTAIN"} else 0)
        if is_heavy_bulk:
            outcome: SentinelOutcome = "SEVERE_FALSE_ALARM"
        elif submitted_verdict == "UNCERTAIN" or is_low_conf_pistol:
            outcome = "SOFT_FALSE_ALARM"
        else:
            outcome = "FALSE_ALARM"
        return SpatialGradeResult(
            outcome=outcome,
            submitted_final_qc=submitted_verdict,
            core_recall=0.0,
            adjacent_hits=0,
            distant_fp_count=fp_count,
            sniper_pinpoint_bonus=0,
            workflow_kind=workflow_kind,
        )

    # Branch 2: Gold UNCERTAIN (borderline reference case)
    if gold_verdict == "UNCERTAIN":
        if submitted_verdict == "UNCERTAIN":
            return SpatialGradeResult("EXACT_PASS", submitted_verdict, 1.0, 0, 0, 0, workflow_kind)
        if submitted_verdict == "FAIL":
            return SpatialGradeResult("CAUTIOUS_MATCH", submitted_verdict, 1.0, 0, 0, 0, workflow_kind)
        return SpatialGradeResult("MISS", submitted_verdict, 0.0, 0, 0, 0, workflow_kind)

    # Branch 3: Gold FAIL (Artifact / defect scan)
    if submitted_verdict is None or submitted_verdict == "PASS":
        return SpatialGradeResult(
            outcome="MISS",
            submitted_final_qc=submitted_verdict,
            core_recall=0.0,
            adjacent_hits=0,
            distant_fp_count=0,
            sniper_pinpoint_bonus=0,
            workflow_kind=workflow_kind,
        )

    # Heavy whole-brain bulk check (focal vs catastrophic)
    if is_heavy_bulk:
        if gt.allow_whole_brain_bulk:
            return SpatialGradeResult(
                outcome="EXACT_PASS",
                submitted_final_qc=submitted_verdict,
                core_recall=1.0,
                adjacent_hits=0,
                distant_fp_count=0,
                sniper_pinpoint_bonus=0,
                workflow_kind=workflow_kind,
            )
        return SpatialGradeResult(
            outcome="OVERKILL_PARTIAL_MISS",
            submitted_final_qc=submitted_verdict,
            core_recall=1.0 if (not core_set or core_set.issubset(flagged_facets)) else len(flagged_facets & core_set) / len(core_set),
            adjacent_hits=0,
            distant_fp_count=max(0, len(flagged_facets - core_set)),
            sniper_pinpoint_bonus=0,
            workflow_kind=workflow_kind,
        )

    # Single-rating task without multi-facet ground truth
    if not core_set:
        expected_regions = set(gt.expected_regions)
        flagged_regions = set(submission.flagged_regions)
        if expected_regions and flagged_regions:
            if gt.region_match_mode == "all_expected":
                matched_regions = expected_regions.issubset(flagged_regions)
            elif gt.region_match_mode == "exact_set":
                matched_regions = flagged_regions == expected_regions
            else:
                matched_regions = bool(expected_regions & flagged_regions)
            if not matched_regions:
                if _shares_same_hemisphere_group(flagged_regions, expected_regions, workflow_kind):
                    return SpatialGradeResult("LOCALIZATION_PARTIAL", submitted_verdict, 0.0, 1, len(flagged_regions), 0, workflow_kind)
                return SpatialGradeResult("WRONG_REGION_PARTIAL", submitted_verdict, 0.0, 0, len(flagged_regions), 0, workflow_kind)

        if submitted_verdict == "UNCERTAIN" or is_low_conf_pistol:
            return SpatialGradeResult("CAUTIOUS_MATCH", submitted_verdict, 1.0, 0, 0, 0, workflow_kind)
        return SpatialGradeResult("EXACT_PASS", submitted_verdict, 1.0, 0, 0, 0, workflow_kind)

    # Multi-facet 3-tier spatial grading (FS_preproc, FS_surface, FS_volume, generic_multi)
    adjacent_set: set[str] = set(gt.adjacent_tolerance_facets) - core_set
    if not adjacent_set and workflow_kind == "volume":
        for core_facet in core_set:
            adjacent_set.update(get_volume_cluster_neighbors(core_facet))
        adjacent_set -= core_set

    core_hits = flagged_facets & core_set
    adjacent_hit_set = flagged_facets & adjacent_set
    distant_fp_set = flagged_facets - core_set - adjacent_set

    core_recall = len(core_hits) / len(core_set) if core_set else 1.0
    adjacent_hits = len(adjacent_hit_set)
    distant_fp_count = len(distant_fp_set)

    if gt.max_distant_false_positives is not None:
        max_distant_fp = gt.max_distant_false_positives
    elif workflow_kind == "surface":
        max_distant_fp = 2
    elif workflow_kind == "volume":
        max_distant_fp = 1
    else:
        max_distant_fp = gt.max_false_positive_facets

    core_satisfied = bool(core_hits) if gt.region_match_mode == "any_expected" else (core_set.issubset(flagged_facets))

    # Catastrophic scan where rater hit all core facets without bulk ordnance
    if gt.allow_whole_brain_bulk and core_satisfied:
        if submitted_verdict == "UNCERTAIN" or is_low_conf_pistol:
            return SpatialGradeResult("CAUTIOUS_MATCH", submitted_verdict, core_recall, adjacent_hits, 0, 0, workflow_kind)
        return SpatialGradeResult("EXACT_PASS", submitted_verdict, core_recall, adjacent_hits, 0, 0, workflow_kind)

    if core_satisfied:
        if distant_fp_count > max_distant_fp:
            # Distinguish sweeping whole-brain overkill from moderate spatial bleed
            workflow_facet_counts = {"surface": 68, "volume": 21, "preproc": 6}
            expected_total = workflow_facet_counts.get(workflow_kind, max(len(submission.ratings), 6))
            overkill_threshold = expected_total if workflow_kind == "preproc" else max(6, expected_total // 2)
            if len(flagged_facets) >= overkill_threshold:
                return SpatialGradeResult(
                    "OVERKILL_PARTIAL_MISS",
                    submitted_verdict,
                    core_recall,
                    adjacent_hits,
                    distant_fp_count,
                    0,
                    workflow_kind,
                )
            return SpatialGradeResult(
                "LOCALIZATION_PARTIAL",
                submitted_verdict,
                core_recall,
                adjacent_hits,
                distant_fp_count,
                0,
                workflow_kind,
            )

        all_core_uncertain = bool(core_hits) and all(str(submission.ratings.get(f, "")).strip().upper() == "UNCERTAIN" for f in core_hits)
        if submitted_verdict == "UNCERTAIN" or is_low_conf_pistol or all_core_uncertain:
            return SpatialGradeResult(
                "CAUTIOUS_MATCH",
                submitted_verdict,
                core_recall,
                adjacent_hits,
                distant_fp_count,
                0,
                workflow_kind,
            )

        bonus = SNIPER_PINPOINT_BONUS if (workflow_kind in ("surface", "volume") and is_sniper and distant_fp_count == 0) else 0
        return SpatialGradeResult(
            "EXACT_PASS",
            submitted_verdict,
            core_recall,
            adjacent_hits,
            distant_fp_count,
            bonus,
            workflow_kind,
        )

    # Missed at least one core facet
    if core_hits or adjacent_hits > 0:
        return SpatialGradeResult(
            "LOCALIZATION_PARTIAL",
            submitted_verdict,
            core_recall,
            adjacent_hits,
            distant_fp_count,
            0,
            workflow_kind,
        )

    if _shares_same_hemisphere_group(flagged_facets, core_set, workflow_kind):
        return SpatialGradeResult(
            "LOCALIZATION_PARTIAL",
            submitted_verdict,
            core_recall,
            adjacent_hits,
            distant_fp_count,
            0,
            workflow_kind,
        )

    return SpatialGradeResult(
        "WRONG_REGION_PARTIAL",
        submitted_verdict,
        core_recall,
        adjacent_hits,
        distant_fp_count,
        0,
        workflow_kind,
    )


def compute_effective_debt(debt: float, score: int, *, max_debt: float = 10.0) -> float:
    """Compute effective remediation debt ``D_eff = min(max_debt, D + max(0, -S / 100))``."""
    return min(max_debt, max(0.0, debt) + max(0.0, -float(score) / 100.0))


def compute_fsm_state(
    *,
    effective_debt: float,
    score: int,
    consecutive_misses: int,
    policy: AdaptivePolicy,
    previous_state: CalibrationFSMState = "CALIBRATED",
    consecutive_exact_passes: int = 0,
) -> CalibrationFSMState:
    """Evaluate the 4-state calibration FSM from score, effective debt, and streak."""
    if (
        effective_debt >= policy.escalated_debt_threshold
        or score <= policy.escalated_score_threshold
        or consecutive_misses >= policy.escalated_consecutive_misses
    ):
        return "ESCALATED_ALERT"

    if (
        effective_debt >= policy.remediation_debt_threshold
        or score <= policy.remediation_score_threshold
        or consecutive_misses >= policy.remediation_consecutive_misses
    ):
        return "REMEDIATION"

    # Hysteresis: require at least 2 consecutive exact passes or clean score/debt to step out of ESCALATED_ALERT
    if previous_state == "ESCALATED_ALERT" and consecutive_exact_passes < 2 and (effective_debt >= policy.watch_debt_threshold or score < 0):
        return "REMEDIATION"

    if effective_debt >= policy.watch_debt_threshold or score < 0:
        return "WATCH"

    return "CALIBRATED"


def compute_real_scan_hash(pipeline: str, qc_task: str, participant_id: str, session_id: Optional[str]) -> str:
    """Compute deterministic SHA-256 deduplication hash for a real scan reward."""
    normalized = "|".join(
        [
            str(pipeline or "").strip().lower(),
            str(qc_task or "").strip(),
            str(participant_id or "").strip(),
            str(session_id or "").strip(),
        ]
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class SentinelEngine:
    """Adaptive Sentinel calibration state machine, grader, selector, and coin authority."""

    def __init__(
        self,
        manifest: SentinelManifest,
        *,
        rater_id: str,
        qc_session_id: str,
        pipeline: Optional[str] = None,
    ) -> None:
        """Initialize the Sentinel engine with deterministic PRNG per ``(rater_id, qc_session_id)``.

        Args:
            manifest: Validated :class:`SentinelManifest`.
            rater_id: Rater identifier (sanitized internally).
            qc_session_id: Unique QC session identifier.
            pipeline: Active QC pipeline identifier; defaults to ``manifest.pipeline``.
        """
        self.manifest = manifest
        self.policy = manifest.policy
        self.rater_id = sanitize_rater_id(rater_id)
        self.qc_session_id = str(qc_session_id or "session").strip() or "session"
        self.pipeline = str(pipeline or manifest.pipeline or "").strip()

        seed_bytes = hashlib.sha256(f"{self.rater_id}:{self.qc_session_id}".encode("utf-8")).digest()
        self._seed = int.from_bytes(seed_bytes[:8], "big")
        self._rng = random.Random(self._seed)

        # Calibration standing
        self.calibration_score: int = 0
        self.remediation_debt: float = 0.0
        self.fsm_state: CalibrationFSMState = "CALIBRATED"
        self.consecutive_exact_passes: int = 0
        self.consecutive_misses: int = 0
        self.total_sentinels_seen: int = 0
        self.total_sentinels_passed: int = 0
        self.weak_rule_ids: list[str] = []

        # Standalone Arcade tracking mirrors (authoritative copy lives on RaterProfile.arcade)
        self.demotion_steps: int = 0
        self.max_unlocked_tier: int = 0

        # Injection cadence & anti-gaming telemetry
        self.real_scans_seen: int = 0
        self.real_scans_since_last_sentinel: int = 0
        self.total_trials_elapsed: int = 0
        self.consecutive_rapid_all_clear: int = 0

        # Counter-bias & reuse tracking
        self.total_injected_gold_fail: int = 0
        self.total_injected_total: int = 0
        self.consecutive_gold_fail: int = 0
        self.use_counts: dict[str, int] = {}
        self.last_used_trial_index: dict[str, int] = {}
        self.pool_exhausted: bool = False

    @property
    def effective_debt(self) -> float:
        """Current effective remediation debt ``D_eff``."""
        return compute_effective_debt(self.remediation_debt, self.calibration_score, max_debt=self.policy.max_debt)

    def min_dwell_for_task(self, qc_task: str, sentinel: Optional[SentinelItem] = None) -> float:
        """Return minimum inspection dwell threshold in seconds for ``qc_task``."""
        if sentinel is not None and sentinel.min_dwell_sec is not None:
            return float(sentinel.min_dwell_sec)
        if qc_task in self.policy.min_dwell_by_task:
            return float(self.policy.min_dwell_by_task[qc_task])
        return float(self.policy.default_min_dwell_sec)

    def hydrate_from_state(self, hydrated: HydratedSentinelState) -> None:
        """Restore calibration score, debt, FSM state, and reuse history from a log hydration."""
        if not hydrated.attempts:
            return
        self.calibration_score = hydrated.calibration_score
        self.remediation_debt = hydrated.remediation_debt
        self.fsm_state = hydrated.fsm_state
        self.consecutive_exact_passes = hydrated.consecutive_exact_passes
        self.consecutive_misses = hydrated.consecutive_misses
        self.total_sentinels_seen = hydrated.total_sentinels_seen
        self.total_sentinels_passed = hydrated.total_sentinels_passed
        self.weak_rule_ids = list(hydrated.weak_rule_ids)
        self.demotion_steps = hydrated.demotion_steps
        self.use_counts = dict(hydrated.use_counts)
        self.last_used_trial_index = dict(hydrated.last_used_trial_index)
        self.total_injected_gold_fail = hydrated.total_injected_gold_fail
        self.total_injected_total = hydrated.total_injected_total
        self.consecutive_gold_fail = hydrated.consecutive_gold_fail
        self.total_trials_elapsed = max(self.total_trials_elapsed, len(hydrated.attempts))

    def hydrate_from_log(self, log_path: Path | str) -> HydratedSentinelState:
        """Load ``*_sentinel_log.tsv`` and restore durable calibration state in place."""
        hydrated = hydrate_state_from_log(log_path)
        self.hydrate_from_state(hydrated)
        return hydrated

    def sync_from_profile(self, profile: RaterProfile) -> None:
        """Initialize engine standing from a persisted :class:`RaterProfile`."""
        cal = profile.calibration
        self.calibration_score = cal.calibration_score
        self.remediation_debt = cal.remediation_debt
        self.fsm_state = cal.fsm_state
        self.consecutive_exact_passes = cal.consecutive_exact_passes
        self.consecutive_misses = cal.consecutive_misses
        self.total_sentinels_seen = cal.total_sentinels_seen
        self.total_sentinels_passed = cal.total_sentinels_passed
        self.weak_rule_ids = list(cal.weak_rule_ids)
        self.demotion_steps = profile.arcade.demotion_steps
        self.max_unlocked_tier = profile.arcade.max_unlocked_tier

    def observe_real_scan(self, final_qc: Optional[str], dwell_time_sec: float, qc_task: str) -> bool:
        """Record a committed real scan and evaluate the Rapid All-Clear Detector.

        Args:
            final_qc: Committed verdict on the real scan.
            dwell_time_sec: Elapsed dwell time in seconds on the real scan.
            qc_task: QC task identifier.

        Returns:
            ``True`` when the Rapid All-Clear Detector threshold is reached.
        """
        self.real_scans_seen += 1
        self.real_scans_since_last_sentinel += 1
        self.total_trials_elapsed += 1

        min_dwell = self.min_dwell_for_task(qc_task)
        rapid_ceiling = min_dwell + self.policy.rapid_all_clear_margin_sec
        if str(final_qc or "").strip().upper() == "PASS" and dwell_time_sec <= rapid_ceiling:
            self.consecutive_rapid_all_clear += 1
        else:
            self.consecutive_rapid_all_clear = 0

        return self.consecutive_rapid_all_clear >= self.policy.rapid_all_clear_threshold

    def _effective_cadence_bounds(self, cohort_size: int) -> tuple[int, int, Optional[int]]:
        """Compute ``(min_gap, max_gap, session_cap)`` accounting for FSM and small cohorts."""
        if cohort_size <= 0:
            return (0, 0, 0)

        if self.fsm_state in ("REMEDIATION", "ESCALATED_ALERT"):
            min_gap = self.policy.remediation_min_gap
            max_gap = self.policy.remediation_max_gap
            session_cap: Optional[int] = None
        else:
            min_gap = self.policy.min_gap
            max_gap = self.policy.max_gap
            session_cap = None

        if cohort_size < self.policy.small_cohort_threshold:
            if cohort_size <= 3:
                min_gap = 0 if cohort_size == 1 else 1
                max_gap = max(1, cohort_size)
                session_cap = 1 if self.fsm_state not in ("REMEDIATION", "ESCALATED_ALERT") else 2
            else:
                scaled_min = max(1, min(min_gap, cohort_size // 3))
                scaled_max = max(scaled_min + 1, min(max_gap, max(2, cohort_size // 2)))
                min_gap, max_gap = scaled_min, scaled_max

        return (min_gap, max_gap, session_cap)

    def compute_hazard_probability(self, cohort_size: int = 50) -> float:
        """Compute ``p_inject = min(p_max, p_base + k_debt * D_eff + beta_wait * max(0, r_since - min_gap))``."""
        min_gap, _, _ = self._effective_cadence_bounds(cohort_size)
        wait_excess = max(0, self.real_scans_since_last_sentinel - min_gap)
        raw = self.policy.p_base + (self.policy.k_debt * self.effective_debt) + (self.policy.beta_wait * wait_excess)
        return min(self.policy.p_max, max(0.0, raw))

    def _is_candidate_reusable(self, candidate_id: str) -> bool:
        """Return True if ``candidate_id`` respects ``max_reuses_per_sentinel`` and cooldown."""
        uses = self.use_counts.get(candidate_id, 0)
        if uses >= self.policy.max_reuses_per_sentinel:
            return False
        if uses == 0:
            return True
        last_idx = self.last_used_trial_index.get(candidate_id, -10_000)
        return (self.total_trials_elapsed - last_idx) >= self.policy.reuse_cooldown_trials

    def _matching_single_candidates(self, qc_task: str) -> tuple[list[SentinelItem], bool]:
        """Return ``(eligible_items, all_maxed_out)`` for a single ``qc_task``."""
        enabled_for_task = [item for item in self.manifest.sentinels if item.enabled and item.qc_task == qc_task]
        if not enabled_for_task:
            return ([], True)
        eligible = [item for item in enabled_for_task if self._is_candidate_reusable(item.sentinel_id)]
        all_maxed = all(self.use_counts.get(item.sentinel_id, 0) >= self.policy.max_reuses_per_sentinel for item in enabled_for_task)
        return (eligible, all_maxed)

    def _matching_bundle_candidates(self, qc_tasks: Sequence[str]) -> tuple[list[SentinelBundle], bool]:
        """Return ``(eligible_bundles, all_maxed_out)`` covering ``qc_tasks``."""
        task_set = set(qc_tasks)
        enabled_bundles = [b for b in self.manifest.bundles if b.enabled and task_set.issubset(set(b.items_by_task.keys()))]
        if not enabled_bundles:
            return ([], True)
        eligible = [b for b in enabled_bundles if self._is_candidate_reusable(b.bundle_id)]
        all_maxed = all(self.use_counts.get(b.bundle_id, 0) >= self.policy.max_reuses_per_sentinel for b in enabled_bundles)
        return (eligible, all_maxed)

    def select_safe_transforms(self, sentinel: SentinelItem, reuse_index: int) -> tuple[tuple[str, ...], bool]:
        """Select neuroimaging-safe reuse transforms for ``sentinel``.

        Never applies ``lr_flip_montage`` on NIfTI volumes and strictly forbids
        ``lr_flip_montage`` on lateralized FreeSurfer tasks unless
        ``mirror_relabels_hemisphere=True``.
        """
        if reuse_index <= 0 or not sentinel.assets.allowed_transforms:
            return ((), False)

        safe_transforms: list[str] = []
        hemisphere_mirrored = False
        for transform in sentinel.assets.allowed_transforms:
            if transform == "lr_flip_montage":
                if is_lr_flip_allowed_for_sentinel(sentinel):
                    # Apply mirror on odd reuse iterations so repeated probes differ cleanly
                    if reuse_index % 2 == 1:
                        safe_transforms.append(transform)
                        if sentinel.qc_task in LATERALIZED_FREESURFER_TASKS and sentinel.assets.mirror_relabels_hemisphere:
                            hemisphere_mirrored = True
                continue
            safe_transforms.append(transform)

        return (tuple(safe_transforms), hemisphere_mirrored)

    def _choose_single_item(
        self,
        eligible: Sequence[SentinelItem],
        *,
        rapid_all_clear_triggered: bool,
    ) -> SentinelItem:
        """Apply counter-bias (>=75% gold-FAIL, max 3 consecutive), weak-rule focus, and rapid detector."""
        fail_pool = [item for item in eligible if item.ground_truth.expected_final_qc == "FAIL"]
        pass_pool = [item for item in eligible if item.ground_truth.expected_final_qc == "PASS"]

        if rapid_all_clear_triggered and fail_pool:
            obvious_fails = [item for item in fail_pool if item.difficulty == "obvious"]
            pool = obvious_fails if obvious_fails else fail_pool
            return self._pick_weighted_candidate(pool)

        # Enforce max consecutive gold-FAIL cap when gold-PASS candidates are available
        if self.consecutive_gold_fail >= self.policy.max_consecutive_gold_fail and pass_pool:
            return self._pick_weighted_candidate(pass_pool)

        # Enforce >= gold_fail_target_ratio (75%) counter-bias against Default-PASS
        want_fail = False
        if fail_pool and not pass_pool:
            want_fail = True
        elif fail_pool and pass_pool:
            current_ratio = self.total_injected_gold_fail / max(1, self.total_injected_total)
            if self.total_injected_total == 0 or current_ratio < self.policy.gold_fail_target_ratio:
                want_fail = True
            else:
                want_fail = self._rng.random() < self.policy.gold_fail_target_ratio

        chosen_pool = fail_pool if (want_fail and fail_pool) else (pass_pool if pass_pool else list(eligible))
        return self._pick_weighted_candidate(chosen_pool)

    def _pick_weighted_candidate(self, candidates: Sequence[SentinelItem]) -> SentinelItem:
        """Prefer unused items and items covering active ``weak_rule_ids``."""
        weak_set = set(self.weak_rule_ids)
        weights: list[float] = []
        for item in candidates:
            uses = self.use_counts.get(item.sentinel_id, 0)
            freshness = 2.0 if uses == 0 else (1.0 / (1.0 + uses))
            rule_overlap = bool(weak_set & set(item.ground_truth.expected_rule_ids))
            rule_boost = 3.0 if rule_overlap else 1.0
            weights.append(freshness * rule_boost)
        return self._rng.choices(list(candidates), weights=weights, k=1)[0]

    def _record_selection_accounting(self, candidate_id: str, gold_verdict: str) -> int:
        """Update reuse counters, cooldown trial index, and gold-FAIL streak on injection."""
        prev_uses = self.use_counts.get(candidate_id, 0)
        self.use_counts[candidate_id] = prev_uses + 1
        self.last_used_trial_index[candidate_id] = self.total_trials_elapsed
        self.real_scans_since_last_sentinel = 0
        self.total_trials_elapsed += 1
        self.total_injected_total += 1
        if str(gold_verdict).upper() == "FAIL":
            self.total_injected_gold_fail += 1
            self.consecutive_gold_fail += 1
        else:
            self.consecutive_gold_fail = 0
        return prev_uses

    def maybe_select_next_sentinel(
        self,
        qc_tasks: Sequence[str],
        *,
        cohort_size: int = 50,
        force: bool = False,
        requeued_id: Optional[str] = None,
    ) -> SelectionDecision:
        """Decide whether to inject a Sentinel probe and choose the next candidate.

        Args:
            qc_tasks: Active QC tasks on the page (1 task for standard runs,
                multiple tasks for ``--qc_task all``).
            cohort_size: Total real scans in the cohort (enables small-cohort scaling).
            force: Override hazard draw and inject immediately if a candidate exists.
            requeued_id: Optional previously abandoned ``sentinel_id`` / ``bundle_id``
                given priority re-injection.

        Returns:
            :class:`SelectionDecision`.
        """
        tasks = [str(t).strip() for t in qc_tasks if str(t).strip()]
        if not tasks or cohort_size <= 0:
            return SelectionDecision(should_inject=False, pool_exhausted=self.pool_exhausted)

        min_gap, max_gap, session_cap = self._effective_cadence_bounds(cohort_size)
        rapid_triggered = self.consecutive_rapid_all_clear >= self.policy.rapid_all_clear_threshold
        hazard = self.compute_hazard_probability(cohort_size=cohort_size)

        # Check small-cohort session cap unless forced or triggered by Rapid All-Clear
        if session_cap is not None and self.total_injected_total >= session_cap and not force and not rapid_triggered:
            return SelectionDecision(should_inject=False, hazard_probability=hazard, pool_exhausted=self.pool_exhausted)

        reason = ""
        if force:
            reason = "forced"
        elif requeued_id:
            reason = "requeue"
        elif rapid_triggered:
            reason = "rapid_all_clear"
        elif self.real_scans_since_last_sentinel < min_gap:
            return SelectionDecision(should_inject=False, hazard_probability=hazard, pool_exhausted=self.pool_exhausted)
        elif self.real_scans_since_last_sentinel >= max_gap:
            reason = "max_gap"
        else:
            if self._rng.random() >= hazard:
                return SelectionDecision(should_inject=False, hazard_probability=hazard, pool_exhausted=self.pool_exhausted)
            reason = "hazard"

        # Multi-task bundle path (--qc_task all)
        if len(tasks) > 1:
            eligible_bundles, all_maxed = self._matching_bundle_candidates(tasks)
            selected_bundle: Optional[SentinelBundle] = None
            if requeued_id:
                requeued_bundle = self.manifest.get_bundle(requeued_id)
                if (
                    requeued_bundle is not None
                    and requeued_bundle.enabled
                    and set(tasks).issubset(set(requeued_bundle.items_by_task.keys()))
                    and self.use_counts.get(requeued_bundle.bundle_id, 0) < self.policy.max_reuses_per_sentinel
                ):
                    selected_bundle = requeued_bundle
            if selected_bundle is None:
                if not eligible_bundles:
                    if all_maxed:
                        self.pool_exhausted = True
                    return SelectionDecision(should_inject=False, hazard_probability=hazard, pool_exhausted=self.pool_exhausted)
                selected_bundle = self._rng.choice(eligible_bundles)

            any_fail = any(item.ground_truth.expected_final_qc == "FAIL" for item in selected_bundle.items_by_task.values())
            reuse_idx = self._record_selection_accounting(selected_bundle.bundle_id, "FAIL" if any_fail else "PASS")
            if rapid_triggered:
                self.consecutive_rapid_all_clear = 0
            return SelectionDecision(
                should_inject=True,
                sentinel_bundle=selected_bundle,
                insertion_reason=reason,
                hazard_probability=hazard,
                reuse_index=reuse_idx,
                pool_exhausted=False,
            )

        # Single-task path
        task = tasks[0]
        eligible_items, all_maxed = self._matching_single_candidates(task)
        selected_item: Optional[SentinelItem] = None
        if requeued_id:
            requeued_item = self.manifest.get_sentinel(requeued_id)
            if (
                requeued_item is not None
                and requeued_item.enabled
                and requeued_item.qc_task == task
                and self.use_counts.get(requeued_item.sentinel_id, 0) < self.policy.max_reuses_per_sentinel
            ):
                selected_item = requeued_item
        if selected_item is None:
            if not eligible_items:
                if all_maxed:
                    self.pool_exhausted = True
                return SelectionDecision(should_inject=False, hazard_probability=hazard, pool_exhausted=self.pool_exhausted)
            selected_item = self._choose_single_item(eligible_items, rapid_all_clear_triggered=rapid_triggered)

        reuse_idx = self._record_selection_accounting(selected_item.sentinel_id, selected_item.ground_truth.expected_final_qc)
        transforms, mirrored = self.select_safe_transforms(selected_item, reuse_idx)
        if rapid_triggered:
            self.consecutive_rapid_all_clear = 0
        return SelectionDecision(
            should_inject=True,
            sentinel_item=selected_item,
            insertion_reason=reason,
            hazard_probability=hazard,
            applied_transforms=transforms,
            hemisphere_mirrored=mirrored,
            reuse_index=reuse_idx,
            pool_exhausted=False,
        )

    def evaluate_submission(
        self,
        sentinel: SentinelItem,
        submission: SentinelSubmission,
        *,
        slot_token: str,
        presentation_alias: str = "",
        bundle_id: Optional[str] = None,
        applied_transforms: Sequence[str] = (),
        hemisphere_mirrored: bool = False,
        profile: Optional[RaterProfile] = None,
    ) -> SentinelAttemptRecord:
        """Grade a Sentinel submission, update calibration FSM, and apply Dual-Mode economy.

        Updates ``profile.calibration`` and ``profile.arcade`` (coins, tier unlocks,
        Standalone Arcade demotion steps) when ``profile`` is supplied, without
        ever touching Real QC weapon availability.
        """
        if profile is not None:
            self.sync_from_profile(profile)

        prev_state = self.fsm_state
        prev_weak_rules = set(self.weak_rule_ids)
        prev_demotion = profile.arcade.demotion_steps if profile is not None else self.demotion_steps
        max_tier = profile.arcade.max_unlocked_tier if profile is not None else self.max_unlocked_tier

        grade = grade_sentinel_submission(
            sentinel,
            submission,
            hemisphere_mirrored=hemisphere_mirrored,
            pistol_maps_to=self.manifest.pistol_maps_to,
        )
        outcome = grade.outcome
        difficulty = sentinel.difficulty
        gold_verdict = str(sentinel.ground_truth.expected_final_qc).strip().upper()

        # Table 3B base deltas
        if outcome == "EXACT_PASS":
            base_points, base_debt = EXACT_PASS_PASS_GOLD_TABLE[difficulty] if gold_verdict == "PASS" else EXACT_PASS_FAIL_GOLD_TABLE[difficulty]
        else:
            base_points, base_debt = SCORING_MATRIX[outcome][difficulty]

        base_coins = SENTINEL_COIN_DELTAS[outcome][difficulty]
        sniper_bonus = grade.sniper_pinpoint_bonus

        min_dwell = self.min_dwell_for_task(sentinel.qc_task, sentinel=sentinel)
        speed_flag = submission.dwell_time_sec < min_dwell

        # Update miss/pass streaks prior to multiplier calculation
        is_miss = base_points < 0
        if outcome == "EXACT_PASS" and not speed_flag:
            new_consecutive_exact = self.consecutive_exact_passes + 1
            new_consecutive_misses = 0
        elif is_miss:
            new_consecutive_exact = 0
            new_consecutive_misses = self.consecutive_misses + 1
        else:
            # Cautious match on moderate/subtle or speed-flagged exact pass
            new_consecutive_exact = 0 if speed_flag else self.consecutive_exact_passes
            new_consecutive_misses = 0 if not speed_flag else self.consecutive_misses

        # Consecutive-miss scaling up to 1.75x on negative score deltas
        points_delta = base_points
        if points_delta < 0 and new_consecutive_misses >= 2:
            miss_multiplier = min(1.75, 1.0 + 0.25 * (new_consecutive_misses - 1))
            points_delta = int(round(points_delta * miss_multiplier))

        debt_delta = base_debt
        coins_delta = base_coins

        # Add Sniper Pinpoint Bonus when earned
        if sniper_bonus > 0 and not speed_flag:
            points_delta += sniper_bonus
            coins_delta += sniper_bonus
        elif speed_flag:
            sniper_bonus = 0

        # Dwell-time anti-gaming: speed-flagged passes earn 0 points, 0 coins, 0 debt reduction
        if speed_flag:
            if points_delta > 0:
                points_delta = 0
            if coins_delta > 0:
                coins_delta = 0
            if debt_delta < 0:
                debt_delta = 0.0

        # Score floor S >= -500 and Debt clamping [0, 10]
        new_score = max(self.policy.score_floor, self.calibration_score + points_delta)
        new_debt = max(0.0, min(self.policy.max_debt, round(self.remediation_debt + debt_delta, 4)))
        new_d_eff = compute_effective_debt(new_debt, new_score, max_debt=self.policy.max_debt)

        new_state = compute_fsm_state(
            effective_debt=new_d_eff,
            score=new_score,
            consecutive_misses=new_consecutive_misses,
            policy=self.policy,
            previous_state=prev_state,
            consecutive_exact_passes=new_consecutive_exact,
        )

        # Update weak rule tracking
        new_weak_rules = list(self.weak_rule_ids)
        rule_ids = list(sentinel.ground_truth.expected_rule_ids)
        hit_weak_rule = bool(set(rule_ids) & prev_weak_rules)
        if outcome == "EXACT_PASS" and not speed_flag:
            for rid in rule_ids:
                if rid in new_weak_rules:
                    new_weak_rules.remove(rid)
        elif is_miss:
            for rid in rule_ids:
                if rid and rid not in new_weak_rules:
                    new_weak_rules.append(rid)

        # Update engine standing
        self.calibration_score = new_score
        self.remediation_debt = new_debt
        self.fsm_state = new_state
        self.consecutive_exact_passes = new_consecutive_exact
        self.consecutive_misses = new_consecutive_misses
        self.total_sentinels_seen += 1
        if outcome == "EXACT_PASS" and not speed_flag:
            self.total_sentinels_passed += 1
        self.weak_rule_ids = new_weak_rules

        # Dual-Mode Coin Economy & Standalone Arcade Demotion
        if profile is not None:
            profile.arcade.coins = max(0, profile.arcade.coins + coins_delta)
            if coins_delta > 0:
                profile.arcade.lifetime_coins_earned += coins_delta
            eligible_tier = compute_eligible_tier(
                profile.arcade.coins,
                self.total_sentinels_passed,
                new_state,
                bootcamp_multiplier=self.policy.bootcamp_multiplier,
            )
            profile.arcade.max_unlocked_tier = max(profile.arcade.max_unlocked_tier, eligible_tier)
            profile.arcade.rank_title = get_rank_title_for_tier(profile.arcade.max_unlocked_tier)
            max_tier = profile.arcade.max_unlocked_tier

        new_demotion = prev_demotion
        if new_state == "ESCALATED_ALERT":
            new_demotion = max_tier
        elif new_state == "REMEDIATION":
            if prev_state in ("CALIBRATED", "WATCH"):
                new_demotion = min(max_tier, prev_demotion + 1)
            elif prev_state == "REMEDIATION" and outcome in SEVERE_MISS_OUTCOMES:
                new_demotion = min(max_tier, prev_demotion + 1)
            elif outcome == "EXACT_PASS" and not speed_flag and prev_demotion > 0:
                if (hit_weak_rule and debt_delta < 0) or (new_consecutive_exact > 0 and new_consecutive_exact % 2 == 0):
                    new_demotion = max(0, prev_demotion - 1)
        elif new_state == "CALIBRATED" and new_score >= 0:
            new_demotion = 0
        elif outcome == "EXACT_PASS" and not speed_flag and prev_demotion > 0:
            # WATCH recovery while stepping down demotions
            if (hit_weak_rule and debt_delta < 0) or (new_consecutive_exact > 0 and new_consecutive_exact % 2 == 0):
                new_demotion = max(0, prev_demotion - 1)

        demotion_delta = new_demotion - prev_demotion
        self.demotion_steps = new_demotion
        self.max_unlocked_tier = max_tier
        active_arcade_tier = max(0, min(6, max_tier) - max(0, new_demotion))

        if profile is not None:
            cal = profile.calibration
            cal.calibration_score = self.calibration_score
            cal.remediation_debt = self.remediation_debt
            cal.fsm_state = self.fsm_state
            cal.consecutive_exact_passes = self.consecutive_exact_passes
            cal.consecutive_misses = self.consecutive_misses
            cal.total_sentinels_seen = self.total_sentinels_seen
            cal.total_sentinels_passed = self.total_sentinels_passed
            cal.weak_rule_ids = list(self.weak_rule_ids)

            profile.arcade.demotion_steps = new_demotion
            # Keep equipped Standalone Arcade weapon within active_arcade_tier
            try:
                equipped_spec = get_weapon_spec(profile.arcade.equipped_arcade_weapon)
                if equipped_spec.tier > profile.arcade.active_arcade_tier:
                    profile.arcade.equipped_arcade_weapon = get_weapon_by_tier(profile.arcade.active_arcade_tier).weapon_id
            except KeyError:
                profile.arcade.equipped_arcade_weapon = get_weapon_by_tier(profile.arcade.active_arcade_tier).weapon_id
            active_arcade_tier = profile.arcade.active_arcade_tier

        gt_effective = mirror_ground_truth_hemispheres(sentinel.ground_truth) if hemisphere_mirrored else sentinel.ground_truth
        expected_facets_snapshot = dict(gt_effective.expected_facets)
        if not expected_facets_snapshot and gt_effective.core_facets:
            expected_facets_snapshot = {f: gt_effective.expected_final_qc for f in gt_effective.core_facets}

        return SentinelAttemptRecord(
            attempt_id=f"att_{uuid.uuid4().hex[:12]}",
            slot_token=slot_token,
            sentinel_id=sentinel.sentinel_id,
            bundle_id=bundle_id,
            presentation_alias=presentation_alias,
            rater_id=self.rater_id,
            qc_session_id=self.qc_session_id,
            pipeline=self.pipeline or sentinel.pipeline,
            qc_task=sentinel.qc_task,
            difficulty=difficulty,
            expected_final_qc=gt_effective.expected_final_qc,
            submitted_final_qc=grade.submitted_final_qc,
            expected_facets=expected_facets_snapshot,
            submitted_facets=dict(submission.ratings),
            weapon_classes_used=list(submission.weapon_classes_used),
            weapon_skin_policy=submission.weapon_skin_policy,
            submitted_confidence=submission.submitted_confidence,
            target_scope=submission.target_scope,
            shot_count=submission.shot_count,
            core_recall=round(grade.core_recall, 4),
            adjacent_hits=grade.adjacent_hits,
            distant_fp_count=grade.distant_fp_count,
            sniper_pinpoint_bonus=sniper_bonus,
            voice_note_attached=submission.voice_note_attached,
            voice_note_relpath=submission.voice_note_relpath,
            voice_note_transcript=submission.voice_note_transcript,
            notes=submission.notes,
            dwell_time_sec=round(submission.dwell_time_sec, 3),
            min_dwell_sec=round(min_dwell, 3),
            speed_flag=speed_flag,
            applied_transforms=list(applied_transforms),
            expected_rule_ids=rule_ids,
            points_delta=points_delta,
            debt_delta=round(debt_delta, 4),
            coins_delta=coins_delta,
            score_after=new_score,
            debt_after=new_debt,
            effective_debt_after=round(new_d_eff, 4),
            outcome=outcome,
            fsm_state_before=prev_state,
            fsm_state_after=new_state,
            demotion_steps_delta=demotion_delta,
            demotion_steps_after=new_demotion,
            active_arcade_tier_after=active_arcade_tier,
        )

    def award_real_scan_coins(
        self,
        profile: RaterProfile,
        pipeline: str,
        qc_task: str,
        participant_id: str,
        session_id: Optional[str],
        dwell_time_sec: float,
        min_dwell_sec: Optional[float] = None,
    ) -> int:
        """Award strictly verdict-neutral coins for a completed real QC scan.

        Rewards depend ONLY on task complexity (10 / 15 / 25) and calibration
        standing multiplier (1.0 / 1.25 / 0.75 / 0.25 / 0.0), gated by minimum
        dwell time and deduplicated via SHA-256 ``paid_real_scan_hashes`` on
        ``profile.arcade``.

        Args:
            profile: Persistent :class:`RaterProfile` to credit.
            pipeline: Pipeline name.
            qc_task: QC task identifier.
            participant_id: Real participant identifier.
            session_id: Optional session identifier.
            dwell_time_sec: Observed dwell time in seconds.
            min_dwell_sec: Optional override for minimum dwell threshold.

        Returns:
            Number of coins credited (``0`` if already paid, speed-gated, or
            in ``ESCALATED_ALERT``).
        """
        effective_min_dwell = self.min_dwell_for_task(qc_task) if min_dwell_sec is None else float(min_dwell_sec)
        if dwell_time_sec < effective_min_dwell:
            return 0

        scan_hash = compute_real_scan_hash(pipeline, qc_task, participant_id, session_id)
        if scan_hash in profile.arcade.paid_real_scan_hashes:
            return 0

        base_coins = REAL_SCAN_BASE_COINS_BY_TASK.get(qc_task, 10)
        fsm_state = profile.calibration.fsm_state
        if fsm_state == "CALIBRATED" and profile.calibration.consecutive_exact_passes >= 3:
            multiplier = 1.25
        else:
            multiplier = STANDING_COIN_MULTIPLIERS.get(fsm_state, 1.0)

        awarded = int(round(base_coins * multiplier))
        profile.arcade.paid_real_scan_hashes.append(scan_hash)
        profile.total_real_scans_rated += 1
        if awarded > 0:
            profile.arcade.coins += awarded
            profile.arcade.lifetime_coins_earned += awarded

        eligible_tier = compute_eligible_tier(
            profile.arcade.coins,
            profile.calibration.total_sentinels_passed,
            fsm_state,
            bootcamp_multiplier=self.policy.bootcamp_multiplier,
        )
        profile.arcade.max_unlocked_tier = max(profile.arcade.max_unlocked_tier, eligible_tier)
        profile.arcade.rank_title = get_rank_title_for_tier(profile.arcade.max_unlocked_tier)
        self.max_unlocked_tier = profile.arcade.max_unlocked_tier
        return awarded
