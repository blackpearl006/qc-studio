"""Pydantic v2 data models for the Adaptive Sentinel Calibration Engine.

Terminology invariant:
    Calibration catch-trials are strictly named ``sentinel`` across all models,
    telemetry, and UI controls so they never collide with QC Studio's existing
    ``checkpoints/`` progress-snapshot feature.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from gamification.arsenal import WeaponClass
from models.gamification_models import CalibrationFSMState, GamificationPolicy

SentinelDifficulty = Literal["obvious", "moderate", "subtle"]
SentinelOutcome = Literal[
    "EXACT_PASS",
    "CAUTIOUS_MATCH",
    "LOCALIZATION_PARTIAL",
    "OVERKILL_PARTIAL_MISS",
    "WRONG_REGION_PARTIAL",
    "SOFT_FALSE_ALARM",
    "FALSE_ALARM",
    "SEVERE_FALSE_ALARM",
    "MISS",
]
SentinelVoicePolicy = Literal["segregate_telemetry", "discard_after_eval"]
StealthMode = Literal["semi_blind", "strict_blind"]
PassRevealMode = Literal["toast", "silent"]
PistolMapping = Literal["UNCERTAIN", "FAIL"]
RegionMatchMode = Literal["any_expected", "all_expected", "exact_set", "spatial_3tier"]
SubmittedConfidence = Literal["low", "high", "explicit_pass"]
TargetScope = Literal["single_task", "region_or_facet", "pinpoint_facet", "whole_brain_bulk"]
RuleSeverity = Literal["pass_criterion", "minor", "major", "catastrophic"]


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _default_min_dwell_by_task() -> dict[str, float]:
    """Return default minimum inspection dwell thresholds (seconds) by workflow."""
    return {
        "FS_preproc_workflow": 1.5,
        "FS_volume_workflow": 2.0,
        "FS_surface_workflow": 3.0,
    }


class ReferenceDocument(BaseModel):
    """Metadata describing a reference QC guideline PDF or manual."""

    doc_id: str = Field(description="Unique identifier for the reference document.")
    title: str = Field(description="Human-readable title of the guideline document.")
    pdf_path: Optional[str] = Field(default=None, description="Path to the reference PDF file, if bundled.")
    version: str = Field(default="1.0", description="Document version identifier.")
    description: str = Field(default="", description="Short summary of the guideline scope.")
    url: Optional[str] = Field(default=None, description="Optional upstream reference URL.")

    @field_validator("doc_id", mode="before")
    @classmethod
    def _validate_doc_id(cls, value: object) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("doc_id must be a non-empty string.")
        return text


class ReferenceAnchor(BaseModel):
    """Pinpointed citation linking a QC rule or Sentinel debrief to a reference document."""

    doc_id: str = Field(description="Identifier of the referenced ``ReferenceDocument``.")
    page: int = Field(default=1, ge=1, description="1-based page number in the reference PDF.")
    section: str = Field(default="", description="Section title or heading reference.")
    quote: str = Field(default="", description="Verbatim excerpt from the guideline.")
    snippet_image_path: Optional[str] = Field(
        default=None,
        description="Optional path to a Tier-1 pre-rendered visual snippet PNG/JPG.",
    )


class QCRule(BaseModel):
    """Structured neuroimaging QC rule displayed in the reference drawer and debrief dialog."""

    rule_id: str = Field(description="Stable machine-readable rule identifier (e.g., 'FS_SURF_PIAL_EXT').")
    title: str = Field(description="Short rule title.")
    summary: str = Field(default="", description="Actionable visual inspection guidance for raters.")
    qc_tasks: list[str] = Field(default_factory=list, description="QC tasks where this rule applies.")
    pipeline: Optional[str] = Field(default=None, description="Optional pipeline name scope.")
    severity: RuleSeverity = Field(default="major", description="Clinical/scientific severity tier.")
    expected_verdict: Optional[str] = Field(default=None, description="Expected verdict when this rule triggers.")
    affected_facets: list[str] = Field(default_factory=list, description="Canonical facet names associated with this rule.")
    affected_regions: list[str] = Field(default_factory=list, description="Anatomical region identifiers associated with this rule.")
    anchors: list[ReferenceAnchor] = Field(default_factory=list, description="Supporting reference document citations.")
    tags: list[str] = Field(default_factory=list, description="Search keywords for the reference drawer.")

    @field_validator("rule_id", mode="before")
    @classmethod
    def _validate_rule_id(cls, value: object) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("rule_id must be a non-empty string.")
        return text


class RegionTaxonomyEntry(BaseModel):
    """Anatomical region metadata linking lobes, clusters, facets, and spatial neighbors."""

    region_id: str = Field(description="Canonical region identifier.")
    label: str = Field(description="Human-readable anatomical region label.")
    hemisphere: Optional[Literal["L", "R", "M"]] = Field(default=None, description="Hemisphere ('L', 'R', or 'M').")
    lobe: Optional[str] = Field(default=None, description="Anatomical lobe classification.")
    cluster: Optional[str] = Field(default=None, description="Volumetric adjacency cluster identifier.")
    facets: list[str] = Field(default_factory=list, description="QC Studio facet names belonging to this region.")
    adjacent_regions: list[str] = Field(default_factory=list, description="Contiguous same-hemisphere neighbor region IDs.")


class SentinelAssets(BaseModel):
    """Source media assets for a pre-QC'd Sentinel reference scan."""

    base_mri_image_path: Optional[str] = Field(default=None, description="Path to base NIfTI volume, if applicable.")
    overlay_mri_image_path: Optional[str] = Field(default=None, description="Path to overlay NIfTI mask, if applicable.")
    montage_paths: list[str] = Field(default_factory=list, description="Paths to 2D SVG/PNG/JPEG montage assets.")
    iqm_override: dict[str, Any] = Field(default_factory=dict, description="Optional IQM metric overrides injected in memory.")
    iqm_path: Optional[str] = Field(default=None, description="Optional path to a Sentinel-specific IQM JSON file.")
    annotated_evidence_image_path: Optional[str] = Field(
        default=None,
        description="Optional annotated image shown ONLY in post-miss Teaching debriefs.",
    )
    mirror_relabels_hemisphere: bool = Field(
        default=False,
        description=(
            "Explicit opt-in allowing horizontal flip transforms on lateralized FreeSurfer "
            "2D montages with automatic L<->R ground-truth relabeling. Never permits NIfTI flips."
        ),
    )
    allowed_transforms: list[str] = Field(
        default_factory=list,
        description="Optional whitelist of neuroimaging-safe visual reuse transforms.",
    )


class SentinelGroundTruth(BaseModel):
    """Gold-standard target specification used to grade a rater's Sentinel submission."""

    expected_final_qc: Literal["PASS", "FAIL", "UNCERTAIN"] = Field(description="Gold task-level QC verdict.")
    expected_facets: dict[str, str] = Field(
        default_factory=dict,
        description="Optional explicit mapping of facet name to gold rating ('PASS', 'FAIL', 'UNCERTAIN').",
    )
    core_facets: list[str] = Field(
        default_factory=list,
        description="Primary defect facets that must be detected for an EXACT_PASS.",
    )
    adjacent_tolerance_facets: list[str] = Field(
        default_factory=list,
        description="Contiguous same-hemisphere neighbor facets exempt from distant false-positive penalties.",
    )
    other_facets_expected: Literal["PASS", "ANY", "FAIL"] = Field(
        default="PASS",
        description="Expected rating on non-core, non-adjacent facets.",
    )
    max_false_positive_facets: int = Field(
        default=0,
        ge=0,
        description="Maximum tolerated false-positive facets for non-spatial/preproc workflows.",
    )
    max_distant_false_positives: Optional[int] = Field(
        default=None,
        ge=0,
        description="Maximum tolerated distant false positives (defaults to 2 on surface, 1 on volume).",
    )
    expected_regions: list[str] = Field(
        default_factory=list,
        description="Optional expected anatomical region IDs for single-rating tasks with region flagging.",
    )
    region_match_mode: RegionMatchMode = Field(
        default="spatial_3tier",
        description="Matching mode applied when grading multi-facet or region targets.",
    )
    expected_rule_ids: list[str] = Field(
        default_factory=list,
        description="Reference QCRule IDs explaining why this scan carries its gold verdict.",
    )
    allow_whole_brain_bulk: bool = Field(
        default=False,
        description="True ONLY for catastrophic unusable scans where Heavy Bulk All-Fail is appropriate.",
    )


class SentinelTeachingFeedback(BaseModel):
    """Post-miss instructional feedback rendered in the Teaching debrief dialog."""

    headline: str = Field(default="", description="Short summary headline for the debrief dialog.")
    explanation: str = Field(default="", description="Detailed explanation of the artifact or pass rationale.")
    key_visual_cues: list[str] = Field(default_factory=list, description="Bullet points of visual cues to look for.")
    annotated_image_path: Optional[str] = Field(
        default=None,
        description="Optional annotated evidence image path (overrides assets.annotated_evidence_image_path).",
    )
    rule_ids: list[str] = Field(default_factory=list, description="Additional QCRule IDs to surface in the debrief.")
    anchors: list[ReferenceAnchor] = Field(default_factory=list, description="Direct reference PDF anchors for this item.")
    remediation_tip: str = Field(default="", description="Actionable tip for future scans.")


class SentinelItem(BaseModel):
    """One pre-QC'd blind Sentinel reference case for a single QC task."""

    sentinel_id: str = Field(description="Unique internal Sentinel identifier (never exposed during blind review).")
    pipeline: str = Field(description="Target pipeline identifier (e.g., 'fsqc', 'freesurfer', 'fmriprep').")
    qc_task: str = Field(description="Target QC task identifier (e.g., 'FS_surface_workflow').")
    difficulty: SentinelDifficulty = Field(default="moderate", description="Calibration difficulty level.")
    assets: SentinelAssets = Field(default_factory=SentinelAssets, description="Source visual/IQM assets.")
    ground_truth: SentinelGroundTruth = Field(description="Gold-standard grading target.")
    teaching: SentinelTeachingFeedback = Field(
        default_factory=SentinelTeachingFeedback,
        description="Post-miss teaching overlay content.",
    )
    min_dwell_sec: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Optional item-specific minimum dwell time in seconds before rewards apply.",
    )
    tags: list[str] = Field(default_factory=list, description="Optional curation metadata tags.")
    enabled: bool = Field(default=True, description="Whether this item is eligible for injection.")

    @field_validator("sentinel_id", mode="before")
    @classmethod
    def _validate_sentinel_id(cls, value: object) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("sentinel_id must be a non-empty string.")
        return text


class SentinelBundle(BaseModel):
    """Coordinated multi-task Sentinel probe for ``--qc_task all`` sessions."""

    bundle_id: str = Field(description="Unique internal Sentinel bundle identifier.")
    pipeline: str = Field(description="Target pipeline identifier.")
    items_by_task: dict[str, SentinelItem] = Field(
        description="Mapping from concrete ``qc_task`` key to its corresponding ``SentinelItem``.",
    )
    difficulty: SentinelDifficulty = Field(default="moderate", description="Overall bundle difficulty.")
    tags: list[str] = Field(default_factory=list, description="Optional curation metadata tags.")
    enabled: bool = Field(default=True, description="Whether this bundle is eligible for injection.")

    @field_validator("bundle_id", mode="before")
    @classmethod
    def _validate_bundle_id(cls, value: object) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("bundle_id must be a non-empty string.")
        return text

    @model_validator(mode="after")
    def _validate_items_by_task(self) -> SentinelBundle:
        if not self.items_by_task:
            raise ValueError("SentinelBundle.items_by_task must contain at least one task item.")
        for task_key, item in self.items_by_task.items():
            if item.qc_task != task_key:
                raise ValueError(f"SentinelBundle task key {task_key!r} does not match item.qc_task={item.qc_task!r}.")
        return self


class AdaptivePolicy(BaseModel):
    """Parameters governing adaptive Sentinel hazard rate, FSM transitions, reuse, and economy."""

    p_base: float = Field(default=0.09, ge=0.0, le=1.0, description="Baseline Sentinel hazard probability.")
    p_max: float = Field(default=0.50, ge=0.0, le=1.0, description="Hard ceiling on per-scan Sentinel probability.")
    k_debt: float = Field(default=0.08, ge=0.0, description="Hazard slope with respect to effective debt D_eff.")
    beta_wait: float = Field(default=0.025, ge=0.0, description="Hazard slope for scans elapsed beyond min_gap.")
    min_gap: int = Field(default=4, ge=0, description="Minimum real scans between Sentinels in CALIBRATED/WATCH.")
    max_gap: int = Field(default=15, ge=1, description="Maximum real scans before forcing a Sentinel check.")
    remediation_min_gap: int = Field(default=1, ge=0, description="Minimum real scans between Sentinels in REMEDIATION.")
    remediation_max_gap: int = Field(default=2, ge=1, description="Maximum real scans between Sentinels in REMEDIATION.")
    watch_debt_threshold: float = Field(default=1.5, ge=0.0, description="D_eff threshold entering WATCH.")
    remediation_debt_threshold: float = Field(default=3.5, ge=0.0, description="D_eff threshold entering REMEDIATION.")
    escalated_debt_threshold: float = Field(default=6.5, ge=0.0, description="D_eff threshold entering ESCALATED_ALERT.")
    remediation_score_threshold: int = Field(default=-100, description="Calibration score S <= threshold entering REMEDIATION.")
    escalated_score_threshold: int = Field(default=-250, description="Calibration score S <= threshold entering ESCALATED_ALERT.")
    remediation_consecutive_misses: int = Field(default=2, ge=1, description="Consecutive misses triggering REMEDIATION.")
    escalated_consecutive_misses: int = Field(default=4, ge=1, description="Consecutive misses triggering ESCALATED_ALERT.")
    score_floor: int = Field(default=-500, description="Lower bound floor on cumulative calibration score S.")
    max_debt: float = Field(default=10.0, gt=0.0, description="Upper ceiling on debt D and effective debt D_eff.")
    gold_fail_target_ratio: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="Minimum target proportion of gold-FAIL Sentinels countering Default-PASS bias.",
    )
    max_consecutive_gold_fail: int = Field(
        default=3,
        ge=1,
        description="Maximum consecutive gold-FAIL Sentinels before mixing in a gold-PASS probe.",
    )
    rapid_all_clear_threshold: int = Field(
        default=5,
        ge=1,
        description="Consecutive rapid real All-Pass scans that override min_gap to inject an obvious gold-FAIL probe.",
    )
    rapid_all_clear_margin_sec: float = Field(
        default=0.5,
        ge=0.0,
        description="Seconds above min_dwell_sec still considered a rapid All-Clear submission.",
    )
    default_min_dwell_sec: float = Field(default=2.0, ge=0.0, description="Default minimum inspection dwell time (sec).")
    min_dwell_by_task: dict[str, float] = Field(
        default_factory=_default_min_dwell_by_task,
        description="Task-specific minimum dwell thresholds in seconds.",
    )
    reuse_cooldown_trials: int = Field(
        default=8,
        ge=0,
        description="Minimum total trials before the same Sentinel item may be reused.",
    )
    max_reuses_per_sentinel: int = Field(
        default=3,
        ge=1,
        description="Maximum number of times a single Sentinel item may be presented in one session.",
    )
    bootcamp_multiplier: float = Field(
        default=1.0,
        gt=0.0,
        description="Arcade unlock threshold multiplier (e.g., 0.4 for short workshops).",
    )
    small_cohort_threshold: int = Field(
        default=10,
        ge=1,
        description="Cohort size below which Sentinel cadence auto-scales cleanly.",
    )


class SentinelManifest(BaseModel):
    """Top-level manifest loaded from ``--sentinel_config``."""

    schema_version: str = Field(default="1.0", description="Manifest schema version.")
    manifest_id: str = Field(default="default", description="Human- or machine-readable manifest identifier.")
    pipeline: str = Field(default="", description="Primary pipeline covered by this manifest.")
    documents: list[ReferenceDocument] = Field(default_factory=list, description="Bundled reference PDF documents.")
    rules: list[QCRule] = Field(default_factory=list, description="QC rules referenced by drawer and Sentinel debriefs.")
    region_taxonomy: list[RegionTaxonomyEntry] = Field(default_factory=list, description="Optional anatomical region taxonomy.")
    sentinels: list[SentinelItem] = Field(default_factory=list, description="Single-task Sentinel pool.")
    bundles: list[SentinelBundle] = Field(default_factory=list, description="Multi-task Sentinel bundles for --qc_task all.")
    policy: AdaptivePolicy = Field(default_factory=AdaptivePolicy, description="Adaptive injection and grading policy.")
    sentinel_voice_policy: SentinelVoicePolicy = Field(
        default="segregate_telemetry",
        description="Routing policy for Walkie-Talkie voice notes captured during Sentinel probes.",
    )
    stealth_mode: StealthMode = Field(
        default="semi_blind",
        description="Blind presentation mode ('semi_blind' cohort-mimic alias vs 'strict_blind' Case #N).",
    )
    pass_reveal_mode: PassRevealMode = Field(
        default="toast",
        description="Feedback mode after an EXACT_PASS Sentinel ('toast' celebration or 'silent').",
    )
    pistol_maps_to: PistolMapping = Field(
        default="UNCERTAIN",
        description="Canonical QC rating produced by Tier-0 Small Pistol ('UNCERTAIN' default or 'FAIL').",
    )

    def get_document(self, doc_id: str) -> Optional[ReferenceDocument]:
        """Look up a ``ReferenceDocument`` by ``doc_id``."""
        for doc in self.documents:
            if doc.doc_id == doc_id:
                return doc
        return None

    def get_rule(self, rule_id: str) -> Optional[QCRule]:
        """Look up a ``QCRule`` by ``rule_id``."""
        for rule in self.rules:
            if rule.rule_id == rule_id:
                return rule
        return None

    def get_sentinel(self, sentinel_id: str) -> Optional[SentinelItem]:
        """Look up a ``SentinelItem`` by ``sentinel_id`` (including items inside bundles)."""
        for item in self.sentinels:
            if item.sentinel_id == sentinel_id:
                return item
        for bundle in self.bundles:
            for item in bundle.items_by_task.values():
                if item.sentinel_id == sentinel_id:
                    return item
        return None

    def get_bundle(self, bundle_id: str) -> Optional[SentinelBundle]:
        """Look up a ``SentinelBundle`` by ``bundle_id``."""
        for bundle in self.bundles:
            if bundle.bundle_id == bundle_id:
                return bundle
        return None

    def rules_for_task(self, qc_task: Optional[str] = None) -> list[QCRule]:
        """Return rules applicable to ``qc_task`` (or all rules if ``qc_task`` is omitted)."""
        if not qc_task:
            return list(self.rules)
        task_clean = str(qc_task).strip()
        return [rule for rule in self.rules if not rule.qc_tasks or task_clean in rule.qc_tasks]


class ActiveSentinelProbe(BaseModel):
    """In-flight interstitial Sentinel probe kept completely outside ``qc_cohort``."""

    slot_token: str = Field(description="Opaque per-probe token shared with plugins and VoiceNoteRouter.")
    presentation_alias: str = Field(description="Blind subject label displayed to the rater (e.g., 'sub-CMH8942').")
    presentation_session_id: Optional[str] = Field(default=None, description="Blind session label matching cohort style.")
    sentinel_id: str = Field(description="Internal Sentinel identifier (or bundle_id for multi-task bundles).")
    bundle_id: Optional[str] = Field(default=None, description="Bundle identifier when presenting a multi-task probe.")
    qc_tasks: list[str] = Field(default_factory=list, description="Active QC tasks rendered for this probe.")
    task_sentinel_ids: dict[str, str] = Field(
        default_factory=dict,
        description="Mapping from ``qc_task`` to its concrete ``sentinel_id``.",
    )
    sanitized_assets: dict[str, Any] = Field(
        default_factory=dict,
        description="In-memory sanitized MRI bytes, montage objects, and IQM overrides keyed by task.",
    )
    applied_transforms: list[str] = Field(default_factory=list, description="Visual reuse transforms applied to this probe.")
    hemisphere_mirrored: bool = Field(
        default=False,
        description="True when an explicitly allowed horizontal flip swapped L<->R hemispheres.",
    )
    started_at_monotonic: float = Field(
        default_factory=time.monotonic,
        description="Monotonic clock timestamp when the probe was presented.",
    )
    started_at_utc: str = Field(default_factory=_utc_now_iso, description="UTC ISO-8601 probe start timestamp.")
    insertion_reason: str = Field(default="hazard", description="Trigger reason ('hazard', 'max_gap', 'rapid_all_clear', 'requeue', 'forced').")
    real_page_anchor: int = Field(default=1, ge=1, description="Unchanged 1-based real cohort page held behind this probe.")
    reuse_index: int = Field(default=0, ge=0, description="0-based reuse counter for this Sentinel in the session.")


class SentinelSubmission(BaseModel):
    """Structured rater submission payload evaluated against a Sentinel's gold ground truth."""

    qc_task: str = Field(description="QC task identifier being graded.")
    final_qc: Optional[str] = Field(default=None, description="Submitted task-level verdict ('PASS', 'FAIL', 'UNCERTAIN').")
    ratings: dict[str, Optional[str]] = Field(default_factory=dict, description="Submitted per-facet ratings map.")
    flagged_regions: list[str] = Field(default_factory=list, description="Optional flagged anatomical region IDs.")
    weapon_classes_used: list[WeaponClass] = Field(default_factory=list, description="Weapon classes fired during inspection.")
    weapon_skin_policy: GamificationPolicy = Field(default="standard", description="Active weapon naming/visual policy.")
    submitted_confidence: SubmittedConfidence = Field(default="high", description="Effective confidence level of submission.")
    target_scope: TargetScope = Field(default="single_task", description="Effective targeting scope of submission.")
    shot_count: int = Field(default=0, ge=0, description="Number of weapon shots fired on this probe.")
    dwell_time_sec: float = Field(default=0.0, ge=0.0, description="Observed inspection dwell time in seconds.")
    notes: str = Field(default="", description="Draft text notes typed on this probe.")
    voice_note_attached: bool = Field(default=False, description="Whether a Walkie-Talkie voice note was recorded.")
    voice_note_relpath: Optional[str] = Field(default=None, description="Segregated relative path to Sentinel voice note WAV.")
    voice_note_transcript: Optional[str] = Field(default=None, description="Optional transcript of Sentinel voice note.")


class SentinelAttemptRecord(BaseModel):
    """Segregated Sentinel telemetry record.

    Intentionally distinct from :class:`models.qc_models.QCRecord` with an
    enforced ``is_sentinel: Literal[True] = True`` discriminator so Layer-4
    export firewalls can unconditionally reject it from real QC TSVs.
    """

    model_config = ConfigDict(extra="forbid")

    is_sentinel: Literal[True] = Field(default=True, description="Hard discriminator marking this record as Sentinel telemetry.")
    attempt_id: str = Field(description="Unique attempt identifier.")
    slot_token: str = Field(description="Opaque slot token associated with the evaluated probe.")
    sentinel_id: str = Field(description="Internal Sentinel identifier.")
    bundle_id: Optional[str] = Field(default=None, description="Optional multi-task bundle identifier.")
    presentation_alias: str = Field(default="", description="Blind alias displayed during presentation.")
    timestamp: str = Field(default_factory=_utc_now_iso, description="UTC ISO-8601 evaluation timestamp.")
    rater_id: str = Field(description="Sanitized rater identifier.")
    qc_session_id: str = Field(description="Active QC session identifier.")
    pipeline: str = Field(description="Active QC pipeline identifier.")
    qc_task: str = Field(description="Evaluated QC task identifier.")
    difficulty: SentinelDifficulty = Field(default="moderate", description="Sentinel difficulty level.")
    expected_final_qc: str = Field(description="Gold task-level QC verdict.")
    submitted_final_qc: Optional[str] = Field(default=None, description="Rater-submitted task-level QC verdict.")
    expected_facets: dict[str, str] = Field(default_factory=dict, description="Gold expected facet ratings.")
    submitted_facets: dict[str, Optional[str]] = Field(default_factory=dict, description="Rater-submitted facet ratings.")
    weapon_classes_used: list[str] = Field(default_factory=list, description="Weapon classes fired during the attempt.")
    weapon_skin_policy: GamificationPolicy = Field(default="standard", description="Active weapon skin policy.")
    submitted_confidence: SubmittedConfidence = Field(default="high", description="Effective confidence level.")
    target_scope: TargetScope = Field(default="single_task", description="Effective spatial/task targeting scope.")
    shot_count: int = Field(default=0, ge=0, description="Total weapon shots fired during the attempt.")
    core_recall: float = Field(default=0.0, ge=0.0, le=1.0, description="Fraction of gold core facets detected.")
    adjacent_hits: int = Field(default=0, ge=0, description="Count of flagged facets in the adjacent tolerance tier.")
    distant_fp_count: int = Field(default=0, ge=0, description="Count of false-positive facets outside core and adjacent tiers.")
    sniper_pinpoint_bonus: int = Field(default=0, ge=0, description="Bonus points awarded for zero-FP Sniper accuracy.")
    voice_note_attached: bool = Field(default=False, description="Whether a Walkie-Talkie voice note was attached.")
    voice_note_relpath: Optional[str] = Field(default=None, description="Relative path inside sentinel_telemetry/voice_notes/.")
    voice_note_transcript: Optional[str] = Field(default=None, description="Optional transcript for debrief display.")
    notes: str = Field(default="", description="Text notes entered by the rater on this probe.")
    dwell_time_sec: float = Field(default=0.0, ge=0.0, description="Elapsed inspection dwell time in seconds.")
    min_dwell_sec: float = Field(default=0.0, ge=0.0, description="Required minimum dwell threshold in seconds.")
    speed_flag: bool = Field(default=False, description="True if submitted faster than min_dwell_sec (0 reward points).")
    applied_transforms: list[str] = Field(default_factory=list, description="Visual transforms applied during presentation.")
    expected_rule_ids: list[str] = Field(default_factory=list, description="Gold reference QCRule IDs for this Sentinel.")
    points_delta: int = Field(default=0, description="Net calibration score delta applied.")
    debt_delta: float = Field(default=0.0, description="Net remediation debt delta applied.")
    coins_delta: int = Field(default=0, description="Net coin delta applied.")
    score_after: int = Field(default=0, description="Cumulative calibration score after this attempt.")
    debt_after: float = Field(default=0.0, ge=0.0, description="Remediation debt D after this attempt.")
    effective_debt_after: float = Field(default=0.0, ge=0.0, description="Effective debt D_eff after this attempt.")
    outcome: SentinelOutcome = Field(description="Canonical grading outcome.")
    fsm_state_before: CalibrationFSMState = Field(default="CALIBRATED", description="Calibration FSM state before evaluation.")
    fsm_state_after: CalibrationFSMState = Field(default="CALIBRATED", description="Calibration FSM state after evaluation.")
    demotion_steps_delta: int = Field(default=0, description="Change in Standalone Arcade demotion steps.")
    demotion_steps_after: int = Field(default=0, ge=0, description="Standalone Arcade demotion steps after evaluation.")
    active_arcade_tier_after: int = Field(default=0, ge=0, le=6, description="Effective Standalone Arcade tier after evaluation.")


class StructuredRegionFlagRecord(BaseModel):
    """Sidecar record for optional anatomical region flags on single-rating tasks."""

    timestamp: str = Field(default_factory=_utc_now_iso, description="UTC ISO-8601 timestamp.")
    rater_id: str = Field(description="Sanitized rater identifier.")
    qc_session_id: str = Field(description="Active QC session identifier.")
    pipeline: str = Field(description="Active QC pipeline identifier.")
    qc_task: str = Field(description="QC task identifier.")
    participant_id: str = Field(description="Real participant ID (never a Sentinel).")
    session_id: str = Field(default="", description="Session ID, if present.")
    target_id: str = Field(description="Flagged anatomical region or lobe identifier.")
    hemisphere: Optional[str] = Field(default=None, description="Hemisphere ('L', 'R', 'M'), if applicable.")
    lobe: Optional[str] = Field(default=None, description="Anatomical lobe, if applicable.")
    rating: str = Field(default="FAIL", description="Applied flag rating.")
    weapon_class: Optional[str] = Field(default=None, description="Weapon class used to place the flag.")
    confidence: Optional[str] = Field(default=None, description="Confidence tier associated with the flag.")
