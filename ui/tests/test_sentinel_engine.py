"""Comprehensive unit tests for Adaptive Sentinel Calibration Engine & Dual-Mode Economy."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from gamification.arsenal import compute_eligible_tier, get_arcade_weapons, get_qc_weapons
from models.gamification_models import RaterProfile
from models.qc_models import QCRecord
from models.sentinel_models import (
    AdaptivePolicy,
    QCRule,
    ReferenceAnchor,
    ReferenceDocument,
    RegionTaxonomyEntry,
    SentinelAssets,
    SentinelAttemptRecord,
    SentinelBundle,
    SentinelGroundTruth,
    SentinelItem,
    SentinelManifest,
    SentinelSubmission,
    SentinelTeachingFeedback,
)
from sentinel.engine import (
    EXACT_PASS_FAIL_GOLD_TABLE,
    EXACT_PASS_PASS_GOLD_TABLE,
    SCORING_MATRIX,
    SENTINEL_COIN_DELTAS,
    SNIPER_PINPOINT_BONUS,
    SentinelEngine,
    compute_effective_debt,
    compute_real_scan_hash,
    get_volume_cluster_neighbors,
    grade_sentinel_submission,
    mirror_ground_truth_hemispheres,
    swap_hemisphere_facet,
)


def _make_item(
    sentinel_id: str,
    *,
    pipeline: str = "fsqc",
    qc_task: str = "FS_preproc_workflow",
    difficulty: str = "moderate",
    expected_final_qc: str = "FAIL",
    core_facets: list[str] | None = None,
    adjacent_tolerance_facets: list[str] | None = None,
    expected_facets: dict[str, str] | None = None,
    expected_regions: list[str] | None = None,
    expected_rule_ids: list[str] | None = None,
    allow_whole_brain_bulk: bool = False,
    max_distant_false_positives: int | None = None,
    max_false_positive_facets: int = 0,
    mirror_relabels_hemisphere: bool = False,
    allowed_transforms: list[str] | None = None,
    base_mri_image_path: str | None = None,
    min_dwell_sec: float | None = None,
) -> SentinelItem:
    return SentinelItem(
        sentinel_id=sentinel_id,
        pipeline=pipeline,
        qc_task=qc_task,
        difficulty=difficulty,  # type: ignore[arg-type]
        assets=SentinelAssets(
            base_mri_image_path=base_mri_image_path,
            mirror_relabels_hemisphere=mirror_relabels_hemisphere,
            allowed_transforms=list(allowed_transforms or []),
        ),
        ground_truth=SentinelGroundTruth(
            expected_final_qc=expected_final_qc,  # type: ignore[arg-type]
            core_facets=list(core_facets or []),
            adjacent_tolerance_facets=list(adjacent_tolerance_facets or []),
            expected_facets=dict(expected_facets or {}),
            expected_regions=list(expected_regions or []),
            expected_rule_ids=list(expected_rule_ids or ["RULE_DEFAULT"]),
            allow_whole_brain_bulk=allow_whole_brain_bulk,
            max_distant_false_positives=max_distant_false_positives,
            max_false_positive_facets=max_false_positive_facets,
        ),
        teaching=SentinelTeachingFeedback(headline=f"Debrief {sentinel_id}"),
        min_dwell_sec=min_dwell_sec,
    )


def _make_manifest(sentinels: list[SentinelItem], **kwargs) -> SentinelManifest:
    return SentinelManifest(
        manifest_id="test_manifest",
        pipeline="fsqc",
        documents=[ReferenceDocument(doc_id="fs_guide", title="FreeSurfer QC Guide")],
        rules=[
            QCRule(
                rule_id="RULE_DEFAULT",
                title="Default QC Rule",
                summary="Inspect cortical and subcortical boundaries.",
                qc_tasks=["FS_preproc_workflow", "FS_surface_workflow", "FS_volume_workflow"],
                anchors=[ReferenceAnchor(doc_id="fs_guide", page=3, section="2.1", quote="Check motion rings.")],
            )
        ],
        region_taxonomy=[
            RegionTaxonomyEntry(
                region_id="L_temporal",
                label="Left Temporal Lobe",
                hemisphere="L",
                lobe="temporal",
                facets=["L temp pole", "L supr temp"],
            )
        ],
        sentinels=sentinels,
        **kwargs,
    )


class TestSentinelModels:
    """Validate Pydantic v2 schemas, defaults, and QCRecord type isolation."""

    def test_manifest_defaults(self):
        manifest = SentinelManifest()
        assert manifest.sentinel_voice_policy == "segregate_telemetry"
        assert manifest.stealth_mode == "semi_blind"
        assert manifest.pass_reveal_mode == "toast"
        assert manifest.pistol_maps_to == "UNCERTAIN"

    def test_sentinel_attempt_record_is_distinct_from_qc_record(self):
        attempt = SentinelAttemptRecord(
            attempt_id="att_1",
            slot_token="itm_abc",
            sentinel_id="sent_01",
            rater_id="rater1",
            qc_session_id="sess1",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            expected_final_qc="FAIL",
            submitted_final_qc="FAIL",
            outcome="EXACT_PASS",
        )
        assert attempt.is_sentinel is True
        assert not isinstance(attempt, QCRecord)

    def test_sentinel_bundle_validates_task_keys(self):
        item_a = _make_item("s_preproc", qc_task="FS_preproc_workflow")
        item_b = _make_item("s_vol", qc_task="FS_volume_workflow")
        bundle = SentinelBundle(
            bundle_id="bundle_01",
            pipeline="fsqc",
            items_by_task={"FS_preproc_workflow": item_a, "FS_volume_workflow": item_b},
        )
        assert set(bundle.items_by_task.keys()) == {"FS_preproc_workflow", "FS_volume_workflow"}

        with pytest.raises(ValidationError):
            SentinelBundle(
                bundle_id="bad_bundle",
                pipeline="fsqc",
                items_by_task={"FS_surface_workflow": item_a},
            )


_PREPROC_FACETS = ("Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity")


def _preproc_ratings(**overrides: str) -> dict[str, str]:
    ratings = {facet: "PASS" for facet in _PREPROC_FACETS}
    ratings.update(overrides)
    return ratings


class TestPriorityWorkflowGrading:
    """Verify spatial & confidence-weighted grading across all 3 priority workflows."""

    def test_preproc_focal_defect_grades_rifle_pistol_and_overkill_heavy_bulk(self):
        focal = _make_item(
            "pre_motion",
            qc_task="FS_preproc_workflow",
            core_facets=["Motion"],
            allow_whole_brain_bulk=False,
        )

        # Rifle hits focal Motion -> EXACT_PASS
        res_rifle = grade_sentinel_submission(
            focal,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                ratings=_preproc_ratings(Motion="FAIL"),
                weapon_classes_used=["rifle"],
                submitted_confidence="high",
                target_scope="region_or_facet",
            ),
        )
        assert res_rifle.outcome == "EXACT_PASS"
        assert res_rifle.core_recall == 1.0

        # Pistol (UNCERTAIN) hits focal Motion -> CAUTIOUS_MATCH
        res_pistol = grade_sentinel_submission(
            focal,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                ratings={"Motion": "UNCERTAIN", "Ringing": "PASS"},
                weapon_classes_used=["pistol"],
                submitted_confidence="low",
                target_scope="region_or_facet",
            ),
        )
        assert res_pistol.outcome == "CAUTIOUS_MATCH"

        # Heavy bulk (All-Fail) on focal defect -> OVERKILL_PARTIAL_MISS
        res_overkill = grade_sentinel_submission(
            focal,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                final_qc="FAIL",
                ratings={k: "FAIL" for k in _PREPROC_FACETS},
                weapon_classes_used=["heavy_bulk"],
                target_scope="whole_brain_bulk",
            ),
        )
        assert res_overkill.outcome == "OVERKILL_PARTIAL_MISS"

        # All-Pass on gold-FAIL -> MISS
        res_miss = grade_sentinel_submission(
            focal,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                final_qc="PASS",
                ratings=_preproc_ratings(),
                submitted_confidence="explicit_pass",
            ),
        )
        assert res_miss.outcome == "MISS"

        # Wrong artifact (Ringing instead of Motion) -> WRONG_REGION_PARTIAL
        res_wrong = grade_sentinel_submission(
            focal,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                ratings={"Ringing": "FAIL", "Motion": "PASS"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_wrong.outcome == "WRONG_REGION_PARTIAL"

    def test_preproc_catastrophic_defect_accepts_heavy_bulk_all_fail(self):
        catastrophic = _make_item(
            "pre_catastrophic",
            qc_task="FS_preproc_workflow",
            core_facets=["Motion", "Ringing", "Aliasing"],
            allow_whole_brain_bulk=True,
        )
        res_bulk_ok = grade_sentinel_submission(
            catastrophic,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                final_qc="FAIL",
                ratings={k: "FAIL" for k in _PREPROC_FACETS},
                weapon_classes_used=["heavy_bulk"],
                target_scope="whole_brain_bulk",
            ),
        )
        assert res_bulk_ok.outcome == "EXACT_PASS"
        assert res_bulk_ok.core_recall == 1.0

    def test_preproc_clean_scan_grades_all_clear_and_false_alarms(self):
        clean = _make_item("pre_clean", qc_task="FS_preproc_workflow", expected_final_qc="PASS")

        res_clear = grade_sentinel_submission(
            clean,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                final_qc="PASS",
                ratings=_preproc_ratings(),
                submitted_confidence="explicit_pass",
            ),
        )
        assert res_clear.outcome == "EXACT_PASS"

        res_soft = grade_sentinel_submission(
            clean,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                ratings=_preproc_ratings(Motion="UNCERTAIN"),
                weapon_classes_used=["pistol"],
                submitted_confidence="low",
                target_scope="region_or_facet",
            ),
        )
        assert res_soft.outcome == "SOFT_FALSE_ALARM"

        res_false = grade_sentinel_submission(
            clean,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                ratings=_preproc_ratings(Motion="FAIL"),
                weapon_classes_used=["rifle"],
                submitted_confidence="high",
                target_scope="region_or_facet",
            ),
        )
        assert res_false.outcome == "FALSE_ALARM"

        res_severe = grade_sentinel_submission(
            clean,
            SentinelSubmission(
                qc_task="FS_preproc_workflow",
                final_qc="FAIL",
                ratings={k: "FAIL" for k in _PREPROC_FACETS},
                weapon_classes_used=["heavy_bulk"],
                target_scope="whole_brain_bulk",
            ),
        )
        assert res_severe.outcome == "SEVERE_FALSE_ALARM"

    def test_gold_pass_false_alarm_tiers(self):
        clean = _make_item("clean_scan", qc_task="FS_preproc_workflow", expected_final_qc="PASS")

        assert (
            grade_sentinel_submission(
                clean,
                SentinelSubmission(qc_task="FS_preproc_workflow", final_qc="PASS", submitted_confidence="explicit_pass"),
            ).outcome
            == "EXACT_PASS"
        )
        assert (
            grade_sentinel_submission(
                clean,
                SentinelSubmission(
                    qc_task="FS_preproc_workflow", ratings={"Motion": "UNCERTAIN"}, weapon_classes_used=["pistol"], submitted_confidence="low"
                ),
            ).outcome
            == "SOFT_FALSE_ALARM"
        )
        assert (
            grade_sentinel_submission(
                clean,
                SentinelSubmission(
                    qc_task="FS_preproc_workflow", ratings={"Motion": "FAIL"}, weapon_classes_used=["rifle"], submitted_confidence="high"
                ),
            ).outcome
            == "FALSE_ALARM"
        )
        assert (
            grade_sentinel_submission(
                clean,
                SentinelSubmission(
                    qc_task="FS_preproc_workflow",
                    final_qc="FAIL",
                    weapon_classes_used=["heavy_bulk"],
                    target_scope="whole_brain_bulk",
                ),
            ).outcome
            == "SEVERE_FALSE_ALARM"
        )

    def test_surface_68_dk_3tier_spatial_and_sniper_bonus(self):
        surface_item = _make_item(
            "surf_temp_pole",
            qc_task="FS_surface_workflow",
            core_facets=["L temp pole"],
            adjacent_tolerance_facets=["L supr temp", "L midl temp", "L entorhinl"],
            allow_whole_brain_bulk=False,
        )

        # Sniper exact hit with 0 distant FPs -> EXACT_PASS + +10 Sniper Pinpoint Bonus
        res_sniper = grade_sentinel_submission(
            surface_item,
            SentinelSubmission(
                qc_task="FS_surface_workflow",
                ratings={"L temp pole": "FAIL", "L supr temp": "FAIL"},
                weapon_classes_used=["sniper"],
                target_scope="pinpoint_facet",
            ),
        )
        assert res_sniper.outcome == "EXACT_PASS"
        assert res_sniper.adjacent_hits == 1
        assert res_sniper.distant_fp_count == 0
        assert res_sniper.sniper_pinpoint_bonus == SNIPER_PINPOINT_BONUS

        # Core hit + 2 distant FPs (within max_distant_false_positives=2) -> EXACT_PASS (no Sniper bonus)
        res_two_fp = grade_sentinel_submission(
            surface_item,
            SentinelSubmission(
                qc_task="FS_surface_workflow",
                ratings={"L temp pole": "FAIL", "R frnt pole": "FAIL", "R cuneus cx": "FAIL"},
                weapon_classes_used=["sniper"],
                target_scope="pinpoint_facet",
            ),
        )
        assert res_two_fp.outcome == "EXACT_PASS"
        assert res_two_fp.distant_fp_count == 2
        assert res_two_fp.sniper_pinpoint_bonus == 0

        # Core hit + 3 distant FPs (exceeds limit=2) -> LOCALIZATION_PARTIAL
        res_three_fp = grade_sentinel_submission(
            surface_item,
            SentinelSubmission(
                qc_task="FS_surface_workflow",
                ratings={"L temp pole": "FAIL", "R frnt pole": "FAIL", "R cuneus cx": "FAIL", "R precentrl": "FAIL"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_three_fp.outcome == "LOCALIZATION_PARTIAL"
        assert res_three_fp.distant_fp_count == 3

        # Adjacent-only hit (missed core) -> LOCALIZATION_PARTIAL
        res_adj = grade_sentinel_submission(
            surface_item,
            SentinelSubmission(
                qc_task="FS_surface_workflow",
                ratings={"L supr temp": "FAIL"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_adj.outcome == "LOCALIZATION_PARTIAL"
        assert res_adj.core_recall == 0.0
        assert res_adj.adjacent_hits == 1

        # Wrong hemisphere (R temp pole instead of L temp pole) -> WRONG_REGION_PARTIAL
        res_wrong_hemi = grade_sentinel_submission(
            surface_item,
            SentinelSubmission(
                qc_task="FS_surface_workflow",
                ratings={"R temp pole": "FAIL"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_wrong_hemi.outcome == "WRONG_REGION_PARTIAL"

        # Heavy bulk on focal cortical defect -> OVERKILL_PARTIAL_MISS
        res_bulk = grade_sentinel_submission(
            surface_item,
            SentinelSubmission(
                qc_task="FS_surface_workflow",
                final_qc="FAIL",
                weapon_classes_used=["heavy_bulk"],
                target_scope="whole_brain_bulk",
            ),
        )
        assert res_bulk.outcome == "OVERKILL_PARTIAL_MISS"

    def test_volume_21_canonical_clusters_and_fp_limit(self):
        # Verify canonical same-hemisphere adjacency clusters
        assert get_volume_cluster_neighbors("L hippocamp") == {"L whol amyg"}
        assert get_volume_cluster_neighbors("L caudate n") == {"L putamen n", "L gl pallid", "L accumbens"}
        assert get_volume_cluster_neighbors("R whol thal") == {"R ventrl DC"}
        assert get_volume_cluster_neighbors("L cerebl WM") == {"L cerebl cx"}
        assert get_volume_cluster_neighbors("M brainstem") == set()

        vol_item = _make_item(
            "vol_hippo",
            qc_task="FS_volume_workflow",
            core_facets=["L hippocamp"],
        )

        # Sniper pinpoint on L hippocamp -> EXACT_PASS + +10 bonus
        res_sniper = grade_sentinel_submission(
            vol_item,
            SentinelSubmission(
                qc_task="FS_volume_workflow",
                ratings={"L hippocamp": "FAIL"},
                weapon_classes_used=["sniper"],
                target_scope="pinpoint_facet",
            ),
        )
        assert res_sniper.outcome == "EXACT_PASS"
        assert res_sniper.sniper_pinpoint_bonus == SNIPER_PINPOINT_BONUS

        # Auto-derived cluster neighbor L whol amyg -> LOCALIZATION_PARTIAL
        res_cluster = grade_sentinel_submission(
            vol_item,
            SentinelSubmission(
                qc_task="FS_volume_workflow",
                ratings={"L whol amyg": "FAIL"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_cluster.outcome == "LOCALIZATION_PARTIAL"
        assert res_cluster.adjacent_hits == 1

        # Contralateral R hippocamp -> WRONG_REGION_PARTIAL
        res_contra = grade_sentinel_submission(
            vol_item,
            SentinelSubmission(
                qc_task="FS_volume_workflow",
                ratings={"R hippocamp": "FAIL"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_contra.outcome == "WRONG_REGION_PARTIAL"

        # 1 distant FP allowed (max_distant_false_positives=1), 2 distant FPs -> LOCALIZATION_PARTIAL
        res_1fp = grade_sentinel_submission(
            vol_item,
            SentinelSubmission(
                qc_task="FS_volume_workflow",
                ratings={"L hippocamp": "FAIL", "M brainstem": "FAIL"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_1fp.outcome == "EXACT_PASS"
        assert res_1fp.distant_fp_count == 1

        res_2fp = grade_sentinel_submission(
            vol_item,
            SentinelSubmission(
                qc_task="FS_volume_workflow",
                ratings={"L hippocamp": "FAIL", "M brainstem": "FAIL", "R cerebl cx": "FAIL"},
                weapon_classes_used=["rifle"],
            ),
        )
        assert res_2fp.outcome == "LOCALIZATION_PARTIAL"
        assert res_2fp.distant_fp_count == 2

    def test_single_rating_task_and_pistol_maps_to_fail(self):
        single_fail = _make_item(
            "anat_fail",
            pipeline="fmriprep",
            qc_task="anat_wf_qc",
            expected_final_qc="FAIL",
            expected_regions=["L temp pole"],
        )
        single_pass = _make_item(
            "anat_pass",
            pipeline="fmriprep",
            qc_task="anat_wf_qc",
            expected_final_qc="PASS",
        )
        # Standard single-rating FAIL with rifle -> EXACT_PASS
        assert (
            grade_sentinel_submission(
                single_fail,
                SentinelSubmission(qc_task="anat_wf_qc", final_qc="FAIL", weapon_classes_used=["rifle"]),
            ).outcome
            == "EXACT_PASS"
        )
        # Pistol with pistol_maps_to="FAIL" & low confidence -> CAUTIOUS_MATCH on gold FAIL, SOFT_FALSE_ALARM on gold PASS
        assert (
            grade_sentinel_submission(
                single_fail,
                SentinelSubmission(qc_task="anat_wf_qc", final_qc="FAIL", weapon_classes_used=["pistol"], submitted_confidence="low"),
                pistol_maps_to="FAIL",
            ).outcome
            == "CAUTIOUS_MATCH"
        )
        assert (
            grade_sentinel_submission(
                single_pass,
                SentinelSubmission(qc_task="anat_wf_qc", final_qc="FAIL", weapon_classes_used=["pistol"], submitted_confidence="low"),
                pistol_maps_to="FAIL",
            ).outcome
            == "SOFT_FALSE_ALARM"
        )
        # Wrong region flagged on single-rating task -> WRONG_REGION_PARTIAL
        assert (
            grade_sentinel_submission(
                single_fail,
                SentinelSubmission(qc_task="anat_wf_qc", final_qc="FAIL", flagged_regions=["R cuneus cx"], weapon_classes_used=["rifle"]),
            ).outcome
            == "WRONG_REGION_PARTIAL"
        )


class TestTable3BScoringAndFSM:
    """Verify exact Table 3B deltas, consecutive-miss scaling, score floor, D_eff, and 4-state FSM."""

    @pytest.mark.parametrize(
        "difficulty,expected_pts,expected_debt",
        [
            ("obvious", 45, -1.0),
            ("moderate", 65, -1.0),
            ("subtle", 85, -1.25),
        ],
    )
    def test_exact_pass_gold_fail_table3b(self, difficulty, expected_pts, expected_debt):
        assert EXACT_PASS_FAIL_GOLD_TABLE[difficulty] == (expected_pts, expected_debt)
        item = _make_item("s1", difficulty=difficulty, core_facets=["Motion"])
        engine = SentinelEngine(_make_manifest([item]), rater_id="r1", qc_session_id="sess1")
        engine.remediation_debt = 2.0
        attempt = engine.evaluate_submission(
            item,
            SentinelSubmission(qc_task="FS_preproc_workflow", ratings={"Motion": "FAIL"}, weapon_classes_used=["rifle"], dwell_time_sec=4.0),
            slot_token="itm_1",
        )
        assert attempt.outcome == "EXACT_PASS"
        assert attempt.points_delta == expected_pts
        assert attempt.debt_delta == expected_debt
        assert attempt.coins_delta == SENTINEL_COIN_DELTAS["EXACT_PASS"][difficulty]

    @pytest.mark.parametrize(
        "difficulty,expected_pts,expected_debt",
        [
            ("obvious", 25, -1.0),
            ("moderate", 40, -1.0),
            ("subtle", 55, -1.0),
        ],
    )
    def test_exact_pass_gold_pass_table3b(self, difficulty, expected_pts, expected_debt):
        assert EXACT_PASS_PASS_GOLD_TABLE[difficulty] == (expected_pts, expected_debt)
        item = _make_item("s_pass", difficulty=difficulty, expected_final_qc="PASS")
        engine = SentinelEngine(_make_manifest([item]), rater_id="r1", qc_session_id="sess1")
        attempt = engine.evaluate_submission(
            item,
            SentinelSubmission(qc_task="FS_preproc_workflow", final_qc="PASS", submitted_confidence="explicit_pass", dwell_time_sec=4.0),
            slot_token="itm_1",
        )
        assert attempt.outcome == "EXACT_PASS"
        assert attempt.points_delta == expected_pts
        assert attempt.debt_delta == expected_debt

    @pytest.mark.parametrize(
        "outcome,obvious_pair,moderate_pair,subtle_pair",
        [
            ("CAUTIOUS_MATCH", (-15, 0.5), (20, -0.5), (45, -0.75)),
            ("LOCALIZATION_PARTIAL", (-15, 0.5), (-10, 0.5), (-5, 0.25)),
            ("OVERKILL_PARTIAL_MISS", (-35, 1.5), (-25, 1.0), (-15, 0.75)),
            ("WRONG_REGION_PARTIAL", (-35, 1.5), (-25, 1.25), (-15, 1.0)),
            ("SOFT_FALSE_ALARM", (-15, 0.5), (-10, 0.5), (-5, 0.25)),
            ("FALSE_ALARM", (-40, 1.5), (-25, 1.0), (-15, 0.5)),
            ("SEVERE_FALSE_ALARM", (-65, 2.5), (-45, 2.0), (-30, 1.5)),
            ("MISS", (-85, 3.0), (-55, 2.0), (-30, 1.0)),
        ],
    )
    def test_all_table3b_cells_exact(self, outcome, obvious_pair, moderate_pair, subtle_pair):
        assert SCORING_MATRIX[outcome]["obvious"] == obvious_pair
        assert SCORING_MATRIX[outcome]["moderate"] == moderate_pair
        assert SCORING_MATRIX[outcome]["subtle"] == subtle_pair

    def test_consecutive_miss_multiplier_score_floor_and_fsm_states(self):
        item = _make_item("s_obvious_fail", difficulty="obvious", core_facets=["Motion"])
        engine = SentinelEngine(_make_manifest([item]), rater_id="rater_fsm", qc_session_id="sess_fsm")
        miss_sub = SentinelSubmission(qc_task="FS_preproc_workflow", final_qc="PASS", dwell_time_sec=3.0)

        # 1st miss: 1.0x -> -85, D=3.0, D_eff=3.85 -> REMEDIATION
        a1 = engine.evaluate_submission(item, miss_sub, slot_token="t1")
        assert a1.points_delta == -85
        assert a1.score_after == -85
        assert a1.debt_after == pytest.approx(3.0)
        assert a1.effective_debt_after == pytest.approx(3.85)
        assert a1.fsm_state_after == "REMEDIATION"

        # 2nd consecutive miss: 1.25x -> round(-85 * 1.25) = -106
        a2 = engine.evaluate_submission(item, miss_sub, slot_token="t2")
        assert a2.points_delta == int(round(-85 * 1.25))
        assert a2.fsm_state_after == "ESCALATED_ALERT"

        # 3rd consecutive miss: 1.50x -> round(-85 * 1.50) = -128
        a3 = engine.evaluate_submission(item, miss_sub, slot_token="t3")
        assert a3.points_delta == int(round(-85 * 1.50))

        # 4th & 5th consecutive miss: capped at 1.75x and score floored at -500
        a4 = engine.evaluate_submission(item, miss_sub, slot_token="t4")
        assert a4.points_delta == int(round(-85 * 1.75))
        a5 = engine.evaluate_submission(item, miss_sub, slot_token="t5")
        assert a5.points_delta == int(round(-85 * 1.75))
        assert a5.score_after == -500
        assert a5.effective_debt_after == pytest.approx(10.0)
        assert compute_effective_debt(2.0, -350) == pytest.approx(5.5)

    def test_dwell_time_anti_gaming_speed_flag(self):
        item = _make_item("s_surf", qc_task="FS_surface_workflow", core_facets=["L temp pole"], difficulty="subtle")
        engine = SentinelEngine(_make_manifest([item]), rater_id="speeder", qc_session_id="sess_speed")
        profile = RaterProfile(rater_id="speeder")

        # Faster than 3.0s surface min_dwell -> speed_flag=True, 0 pts, 0 coins, 0 sniper bonus
        fast_attempt = engine.evaluate_submission(
            item,
            SentinelSubmission(
                qc_task="FS_surface_workflow",
                ratings={"L temp pole": "FAIL"},
                weapon_classes_used=["sniper"],
                target_scope="pinpoint_facet",
                dwell_time_sec=0.8,
            ),
            slot_token="t_fast",
            profile=profile,
        )
        assert fast_attempt.outcome == "EXACT_PASS"
        assert fast_attempt.speed_flag is True
        assert fast_attempt.points_delta == 0
        assert fast_attempt.coins_delta == 0
        assert fast_attempt.sniper_pinpoint_bonus == 0
        assert profile.arcade.coins == 0
        assert engine.consecutive_exact_passes == 0

        # Speed-clicking a MISS still applies full penalty!
        fast_miss = engine.evaluate_submission(
            item,
            SentinelSubmission(qc_task="FS_surface_workflow", final_qc="PASS", dwell_time_sec=0.5),
            slot_token="t_fast_miss",
            profile=profile,
        )
        assert fast_miss.speed_flag is True
        assert fast_miss.points_delta < 0


class TestHazardDeterminismReuseAndFlipGuard:
    """Verify hazard math, deterministic PRNG, small cohorts, counter-bias, rapid detector, and reuse guards."""

    def test_hazard_formula_and_determinism(self):
        items = [_make_item(f"fail_{i}", expected_final_qc="FAIL", difficulty="obvious") for i in range(4)] + [
            _make_item(f"pass_{i}", expected_final_qc="PASS", difficulty="moderate") for i in range(2)
        ]
        manifest = _make_manifest(items)

        e1 = SentinelEngine(manifest, rater_id="alice", qc_session_id="20261230T100000Z")
        e2 = SentinelEngine(manifest, rater_id="alice", qc_session_id="20261230T100000Z")
        e3 = SentinelEngine(manifest, rater_id="bob", qc_session_id="20261230T100000Z")

        # Verify exact hazard formula
        e1.remediation_debt = 2.0
        e1.calibration_score = -50  # D_eff = 2.5
        e1.real_scans_since_last_sentinel = 8  # wait_excess = 8 - 4 = 4
        expected_p = min(0.50, 0.09 + 0.08 * 2.5 + 0.025 * 4)
        assert e1.compute_hazard_probability(cohort_size=50) == pytest.approx(expected_p)

        # Deterministic selection sequence for identical (rater_id, qc_session_id)
        e1.remediation_debt = 0.0
        e1.calibration_score = 0
        e1.real_scans_since_last_sentinel = 0

        seq1, seq2, seq3 = [], [], []
        for _ in range(25):
            e1.observe_real_scan("FAIL", 4.0, "FS_preproc_workflow")
            e2.observe_real_scan("FAIL", 4.0, "FS_preproc_workflow")
            e3.observe_real_scan("FAIL", 4.0, "FS_preproc_workflow")
            d1 = e1.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50)
            d2 = e2.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50)
            d3 = e3.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50)
            seq1.append((d1.should_inject, d1.sentinel_item.sentinel_id if d1.sentinel_item else None))
            seq2.append((d2.should_inject, d2.sentinel_item.sentinel_id if d2.sentinel_item else None))
            seq3.append((d3.should_inject, d3.sentinel_item.sentinel_id if d3.sentinel_item else None))

        assert seq1 == seq2
        assert seq1 != seq3

    def test_small_cohort_auto_scaling(self):
        items = [_make_item("s1", expected_final_qc="FAIL"), _make_item("s2", expected_final_qc="PASS")]
        manifest = _make_manifest(items)

        # N=0 never injects
        e0 = SentinelEngine(manifest, rater_id="r0", qc_session_id="s0")
        assert e0.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=0).should_inject is False

        # N=2 caps normal CALIBRATED session to 1 sentinel, injecting within 2 scans
        e2 = SentinelEngine(manifest, rater_id="r2", qc_session_id="s2")
        injected = 0
        for _ in range(2):
            e2.observe_real_scan("FAIL", 4.0, "FS_preproc_workflow")
            dec = e2.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=2)
            if dec.should_inject:
                injected += 1
        assert injected == 1

    def test_counter_bias_and_max_3_consecutive_gold_fail(self):
        items = [_make_item(f"fail_{i}", expected_final_qc="FAIL") for i in range(10)] + [
            _make_item(f"pass_{i}", expected_final_qc="PASS") for i in range(4)
        ]
        manifest = _make_manifest(items, policy=AdaptivePolicy(reuse_cooldown_trials=0, max_reuses_per_sentinel=10))
        engine = SentinelEngine(manifest, rater_id="bias_check", qc_session_id="sess_bias")

        verdicts: list[str] = []
        max_fail_streak = 0
        streak = 0
        for _ in range(16):
            dec = engine.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=100, force=True)
            assert dec.should_inject and dec.sentinel_item is not None
            v = dec.sentinel_item.ground_truth.expected_final_qc
            verdicts.append(v)
            if v == "FAIL":
                streak += 1
                max_fail_streak = max(max_fail_streak, streak)
            else:
                streak = 0

        assert max_fail_streak <= 3
        fail_ratio = verdicts.count("FAIL") / len(verdicts)
        assert fail_ratio >= 0.75

    def test_rapid_all_clear_detector_overrides_min_gap(self):
        items = [
            _make_item("subtle_fail", difficulty="subtle", expected_final_qc="FAIL"),
            _make_item("obvious_fail", difficulty="obvious", expected_final_qc="FAIL"),
            _make_item("clean_pass", difficulty="obvious", expected_final_qc="PASS"),
        ]
        manifest = _make_manifest(items, policy=AdaptivePolicy(min_gap=10, max_gap=20, rapid_all_clear_threshold=5))
        engine = SentinelEngine(manifest, rater_id="rubber_stamp", qc_session_id="sess_rs")

        # 4 rapid real All-Pass scans -> still below threshold (5) and below min_gap (10)
        for _ in range(4):
            triggered = engine.observe_real_scan("PASS", 1.8, "FS_preproc_workflow")
            assert triggered is False
            assert engine.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50).should_inject is False

        # 5th rapid All-Pass -> overrides min_gap=10 and injects obvious gold-FAIL!
        triggered_5th = engine.observe_real_scan("PASS", 1.9, "FS_preproc_workflow")
        assert triggered_5th is True
        dec = engine.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50)
        assert dec.should_inject is True
        assert dec.insertion_reason == "rapid_all_clear"
        assert dec.sentinel_item is not None
        assert dec.sentinel_item.sentinel_id == "obvious_fail"

    def test_reuse_cooldown_max_reuses_and_pool_exhausted(self):
        solo = _make_item("only_one", expected_final_qc="FAIL")
        manifest = _make_manifest([solo], policy=AdaptivePolicy(reuse_cooldown_trials=8, max_reuses_per_sentinel=2))
        engine = SentinelEngine(manifest, rater_id="r_pool", qc_session_id="s_pool")

        # 1st injection succeeds
        d1 = engine.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50, force=True)
        assert d1.should_inject is True
        assert d1.reuse_index == 0

        # Blocked during 8-trial cooldown
        for _ in range(6):
            engine.observe_real_scan("FAIL", 4.0, "FS_preproc_workflow")
        d_cool = engine.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50, force=True)
        assert d_cool.should_inject is False
        assert engine.pool_exhausted is False

        # After cooldown >= 8 trials, 2nd reuse succeeds
        for _ in range(2):
            engine.observe_real_scan("FAIL", 4.0, "FS_preproc_workflow")
        d2 = engine.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50, force=True)
        assert d2.should_inject is True
        assert d2.reuse_index == 1

        # After reaching max_reuses_per_sentinel=2, gracefully stops with pool_exhausted=True
        for _ in range(10):
            engine.observe_real_scan("FAIL", 4.0, "FS_preproc_workflow")
        d3 = engine.maybe_select_next_sentinel(["FS_preproc_workflow"], cohort_size=50, force=True)
        assert d3.should_inject is False
        assert d3.pool_exhausted is True
        assert engine.pool_exhausted is True

    def test_lr_flip_guard_on_lateralized_and_nifti_tasks(self):
        # Lateralized surface WITHOUT mirror_relabels_hemisphere -> FORBIDDEN
        surf_no_mirror = _make_item(
            "surf_nomirror",
            qc_task="FS_surface_workflow",
            core_facets=["L temp pole"],
            mirror_relabels_hemisphere=False,
            allowed_transforms=["lr_flip_montage"],
        )
        # Lateralized surface WITH mirror_relabels_hemisphere -> ALLOWED & swaps L<->R in ground truth!
        surf_mirror = _make_item(
            "surf_mirror",
            qc_task="FS_surface_workflow",
            core_facets=["L temp pole"],
            adjacent_tolerance_facets=["L supr temp"],
            mirror_relabels_hemisphere=True,
            allowed_transforms=["lr_flip_montage"],
        )
        # NIfTI volume -> NEVER allowed even if mirror_relabels_hemisphere=True
        nifti_item = _make_item(
            "nifti_t1",
            qc_task="FS_preproc_workflow",
            base_mri_image_path="/tmp/fake.nii.gz",
            mirror_relabels_hemisphere=True,
            allowed_transforms=["lr_flip_montage"],
        )

        engine = SentinelEngine(_make_manifest([surf_no_mirror, surf_mirror, nifti_item]), rater_id="flip", qc_session_id="s_flip")

        t_no, m_no = engine.select_safe_transforms(surf_no_mirror, reuse_index=1)
        assert "lr_flip_montage" not in t_no
        assert m_no is False

        t_nifti, m_nifti = engine.select_safe_transforms(nifti_item, reuse_index=1)
        assert "lr_flip_montage" not in t_nifti
        assert m_nifti is False

        t_yes, m_yes = engine.select_safe_transforms(surf_mirror, reuse_index=1)
        assert "lr_flip_montage" in t_yes
        assert m_yes is True

        # Verify L<->R ground-truth relabeling grades R temp pole as EXACT_PASS when mirrored
        assert swap_hemisphere_facet("L temp pole") == "R temp pole"
        assert swap_hemisphere_facet("R hippocamp") == "L hippocamp"
        assert swap_hemisphere_facet("M brainstem") == "M brainstem"
        mirrored_gt = mirror_ground_truth_hemispheres(surf_mirror.ground_truth)
        assert mirrored_gt.core_facets == ["R temp pole"]
        assert mirrored_gt.adjacent_tolerance_facets == ["R supr temp"]

        grade_mirrored = grade_sentinel_submission(
            surf_mirror,
            SentinelSubmission(qc_task="FS_surface_workflow", ratings={"R temp pole": "FAIL"}, weapon_classes_used=["sniper"]),
            hemisphere_mirrored=True,
        )
        assert grade_mirrored.outcome == "EXACT_PASS"
        assert grade_mirrored.sniper_pinpoint_bonus == SNIPER_PINPOINT_BONUS


class TestDualModeCoinAndDemotionEconomy:
    """Verify verdict-neutral real coins, SHA-256 dedup, and non-interfering Arcade demotions."""

    def test_real_scan_coins_verdict_neutral_and_sha256_dedup(self):
        engine = SentinelEngine(_make_manifest([]), rater_id="eco", qc_session_id="s_eco")
        profile = RaterProfile(rater_id="eco")

        # Complexity base coins: 10 (preproc), 15 (volume), 25 (surface)
        c_pre = engine.award_real_scan_coins(profile, "fsqc", "FS_preproc_workflow", "sub-01", "ses-01", dwell_time_sec=3.0)
        c_vol = engine.award_real_scan_coins(profile, "fsqc", "FS_volume_workflow", "sub-01", "ses-01", dwell_time_sec=3.0)
        c_surf = engine.award_real_scan_coins(profile, "fsqc", "FS_surface_workflow", "sub-01", "ses-01", dwell_time_sec=4.0)
        assert (c_pre, c_vol, c_surf) == (10, 15, 25)
        assert profile.arcade.coins == 50

        # Anti-double-dip: revisiting exact same scan returns 0 coins
        dup_hash = compute_real_scan_hash("fsqc", "FS_surface_workflow", "sub-01", "ses-01")
        assert dup_hash in profile.arcade.paid_real_scan_hashes
        assert engine.award_real_scan_coins(profile, "fsqc", "FS_surface_workflow", "sub-01", "ses-01", dwell_time_sec=10.0) == 0

        # Speed gate: dwell < min_dwell earns 0 and does NOT consume the hash
        assert engine.award_real_scan_coins(profile, "fsqc", "FS_surface_workflow", "sub-02", "ses-01", dwell_time_sec=0.5) == 0
        assert engine.award_real_scan_coins(profile, "fsqc", "FS_surface_workflow", "sub-02", "ses-01", dwell_time_sec=4.0) == 25

        # Standing multipliers: CALIBRATED streak>=3 (1.25x), WATCH (0.75x), REMEDIATION (0.25x), ESCALATED_ALERT (0.0x)
        profile.calibration.fsm_state = "CALIBRATED"
        profile.calibration.consecutive_exact_passes = 3
        assert engine.award_real_scan_coins(profile, "fsqc", "FS_surface_workflow", "sub-03", "ses-01", dwell_time_sec=4.0) == 31  # round(25*1.25)

        profile.calibration.fsm_state = "WATCH"
        profile.calibration.consecutive_exact_passes = 0
        assert engine.award_real_scan_coins(profile, "fsqc", "FS_preproc_workflow", "sub-04", "ses-01", dwell_time_sec=4.0) == 8  # round(10*0.75)

        profile.calibration.fsm_state = "REMEDIATION"
        assert engine.award_real_scan_coins(profile, "fsqc", "FS_surface_workflow", "sub-05", "ses-01", dwell_time_sec=4.0) == 6  # round(25*0.25)

        profile.calibration.fsm_state = "ESCALATED_ALERT"
        assert engine.award_real_scan_coins(profile, "fsqc", "FS_surface_workflow", "sub-06", "ses-01", dwell_time_sec=4.0) == 0

    def test_standalone_arcade_demotion_recovery_and_real_qc_isolation(self):
        rule_a = _make_item("s_rule_a", qc_task="FS_surface_workflow", core_facets=["L temp pole"], difficulty="obvious", expected_rule_ids=["R_A"])
        rule_b = _make_item("s_rule_b", qc_task="FS_surface_workflow", core_facets=["L frnt pole"], difficulty="moderate", expected_rule_ids=["R_B"])
        manifest = _make_manifest([rule_a, rule_b])
        engine = SentinelEngine(manifest, rater_id="arcade_user", qc_session_id="s_arc")

        # Start with Tier 3 (Bazooka) unlocked
        profile = RaterProfile(rater_id="arcade_user")
        profile.arcade.coins = 900
        profile.arcade.lifetime_coins_earned = 900
        profile.arcade.max_unlocked_tier = compute_eligible_tier(900, 6, "CALIBRATED")
        profile.calibration.total_sentinels_passed = 6
        profile.calibration.calibration_score = 40
        assert profile.arcade.max_unlocked_tier == 3
        assert profile.arcade.active_arcade_tier == 3

        # 1st miss (moderate, D=2.0, S=40-55=-15, D_eff=2.15) -> WATCH: demotion unchanged!
        a1 = engine.evaluate_submission(
            rule_b,
            SentinelSubmission(qc_task="FS_surface_workflow", final_qc="PASS", dwell_time_sec=4.0),
            slot_token="t1",
            profile=profile,
        )
        assert a1.fsm_state_after == "WATCH"
        assert profile.arcade.demotion_steps == 0
        assert profile.arcade.active_arcade_tier == 3

        # 2nd miss (obvious, enters REMEDIATION) -> demotion_steps += 1 (3 -> 2)
        a2 = engine.evaluate_submission(
            rule_a,
            SentinelSubmission(qc_task="FS_surface_workflow", final_qc="PASS", dwell_time_sec=4.0),
            slot_token="t2",
            profile=profile,
        )
        assert a2.fsm_state_after == "REMEDIATION"
        assert profile.arcade.demotion_steps == 1
        assert profile.arcade.active_arcade_tier == 2
        assert len(get_arcade_weapons(profile.arcade.active_arcade_tier)) == 3  # Tiers 0..2
        # Hard isolation invariant: Real QC weapons STILL 100% unlocked (all 7 tiers)!
        assert len(get_qc_weapons("standard")) == 7
        assert len(get_qc_weapons("non_violent")) == 7

        # Escalate to ESCALATED_ALERT -> demotion_steps = max_unlocked_tier (Small Pistol)
        a3 = engine.evaluate_submission(
            rule_a,
            SentinelSubmission(qc_task="FS_surface_workflow", final_qc="PASS", dwell_time_sec=4.0),
            slot_token="t3",
            profile=profile,
        )
        assert a3.fsm_state_after == "ESCALATED_ALERT"
        assert profile.arcade.demotion_steps == profile.arcade.max_unlocked_tier
        assert profile.arcade.active_arcade_tier == 0
        assert len(get_arcade_weapons(profile.arcade.active_arcade_tier)) == 1
        assert len(get_qc_weapons("standard")) == 7

        # Now test weak-rule & full CALIBRATED recovery without re-grinding coins
        profile.calibration.calibration_score = -20
        profile.calibration.remediation_debt = 4.0
        profile.calibration.fsm_state = "REMEDIATION"
        profile.calibration.consecutive_misses = 0
        profile.calibration.consecutive_exact_passes = 0
        profile.calibration.weak_rule_ids = ["R_A"]
        profile.arcade.demotion_steps = 2

        # Pass weak rule R_A -> restores 1 tier (2 -> 1)
        r1 = engine.evaluate_submission(
            rule_a,
            SentinelSubmission(qc_task="FS_surface_workflow", ratings={"L temp pole": "FAIL"}, weapon_classes_used=["sniper"], dwell_time_sec=5.0),
            slot_token="r1",
            profile=profile,
        )
        assert r1.outcome == "EXACT_PASS"
        assert r1.sniper_pinpoint_bonus == SNIPER_PINPOINT_BONUS
        assert profile.arcade.demotion_steps == 1

        # Continue passing until back in CALIBRATED with S >= 0 -> full arsenal restored (demotion_steps == 0)
        for idx in range(4):
            engine.evaluate_submission(
                rule_b,
                SentinelSubmission(qc_task="FS_surface_workflow", ratings={"L frnt pole": "FAIL"}, weapon_classes_used=["rifle"], dwell_time_sec=5.0),
                slot_token=f"rec_{idx}",
                profile=profile,
            )
        assert profile.calibration.fsm_state == "CALIBRATED"
        assert profile.calibration.calibration_score >= 0
        assert profile.arcade.demotion_steps == 0
        assert profile.arcade.active_arcade_tier == profile.arcade.max_unlocked_tier

    def test_wallet_never_drops_below_zero(self):
        item = _make_item("s_miss", difficulty="obvious", core_facets=["Motion"])
        engine = SentinelEngine(_make_manifest([item]), rater_id="broke", qc_session_id="s_broke")
        profile = RaterProfile(rater_id="broke")
        profile.arcade.coins = 10
        engine.evaluate_submission(
            item,
            SentinelSubmission(qc_task="FS_preproc_workflow", final_qc="PASS", dwell_time_sec=3.0),
            slot_token="t_broke",
            profile=profile,
        )
        assert profile.arcade.coins == 0
