"""Comprehensive tests for Sentinel stealth sanitizer, 4-layer zero-contamination firewall, telemetry, and reference viewer."""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import nibabel as nib
import numpy as np
import pandas as pd
import pytest
from PIL import Image

from gamification.events import RemediationStateChangedEvent, SentinelEvaluatedEvent
from gamification.host import GamificationHost
from gamification.protocol import BaseGamificationPlugin, PluginMetadata, SlotId
from models.gamification_models import RaterProfile
from models.qc_models import QCRecord
from models.sentinel_models import (
    AdaptivePolicy,
    QCRule,
    ReferenceAnchor,
    ReferenceDocument,
    SentinelAssets,
    SentinelAttemptRecord,
    SentinelBundle,
    SentinelGroundTruth,
    SentinelItem,
    SentinelManifest,
    SentinelSubmission,
    SentinelTeachingFeedback,
    StructuredRegionFlagRecord,
)
from sentinel.engine import SentinelEngine
from sentinel.reference_viewer import (
    build_rating_region_diff,
    filter_rules,
    render_reference_rule_drawer,
    render_teaching_dialog,
)
from sentinel.sanitizer import (
    build_sanitized_iqm_payload,
    build_sanitized_montage_data,
    generate_presentation_alias,
    prepare_sanitized_probe_assets,
    sanitize_nifti_bytes,
    sanitize_svg_content,
)
from sentinel.stream_controller import ReviewStreamController
from sentinel.telemetry import (
    SentinelTelemetryWriter,
    aggregate_cross_rater_reliability,
    filter_out_sentinels,
    hydrate_state_from_log,
    reconcile_profile_with_log,
)
from utils.cohort import cohort_page_keys
from utils.export import build_qc_results_dataframe, save_qc_results_to_csv


class _RecordingPlugin(BaseGamificationPlugin):
    _metadata = PluginMetadata(
        plugin_id="recording_test",
        display_name="Recording Test Plugin",
        supported_slots=(SlotId.HUD_TOP,),
    )

    def __init__(self) -> None:
        super().__init__()
        self.sentinel_events: list[SentinelEvaluatedEvent] = []
        self.remediation_events: list[RemediationStateChangedEvent] = []

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent):
        self.sentinel_events.append(event)
        return None

    def on_remediation_state_changed(self, event: RemediationStateChangedEvent):
        self.remediation_events.append(event)
        return None


def _build_real_cohort() -> list[dict]:
    return [
        {"participant_id": "sub-CMH0001", "session_id": "ses-01"},
        {"participant_id": "sub-CMH0002", "session_id": "ses-01"},
        {"participant_id": "sub-CMH0003", "session_id": "ses-01"},
        {"participant_id": "sub-CMH0004", "session_id": "ses-01"},
    ]


def _make_sample_manifest(tmp_path: Path, *, stealth_mode: str = "semi_blind", pass_reveal_mode: str = "toast") -> SentinelManifest:
    # Create dummy snippet image, evidence image, and PDF file
    snippet_path = tmp_path / "snippet_p4.png"
    evidence_path = tmp_path / "evidence_motion.png"
    montage_png = tmp_path / "sentinel_gold_001_sub-SECRET99.png"
    pdf_path = tmp_path / "qc_manual.pdf"

    Image.new("RGB", (64, 48), color=(30, 60, 90)).save(snippet_path)
    Image.new("RGB", (64, 48), color=(90, 30, 30)).save(evidence_path)
    Image.new("RGB", (40, 30), color=(20, 40, 60)).save(montage_png)
    pdf_path.write_bytes(b"%PDF-1.4\n% minimal test pdf\n")

    item_preproc = SentinelItem(
        sentinel_id="sent_preproc_motion_01",
        pipeline="fsqc",
        qc_task="FS_preproc_workflow",
        difficulty="obvious",
        assets=SentinelAssets(
            montage_paths=[str(montage_png)],
            iqm_override={"snr_total": 12.4, "bids_name": "sub-SECRET99_T1w"},
            annotated_evidence_image_path=str(evidence_path),
        ),
        ground_truth=SentinelGroundTruth(
            expected_final_qc="FAIL",
            core_facets=["Motion"],
            expected_rule_ids=["RULE_MOTION"],
        ),
        teaching=SentinelTeachingFeedback(
            headline="Severe ringing and motion ghosts in anterior cortex",
            explanation="Concentric banding artefacts indicate head motion during T1w acquisition.",
            key_visual_cues=["Concentric anterior-posterior ghosts", "Blurred grey-white boundary"],
            annotated_image_path=str(evidence_path),
            remediation_tip="Inspect sagittal and axial views for parallel ringing bands.",
        ),
    )
    item_vol = SentinelItem(
        sentinel_id="sent_vol_hippo_01",
        pipeline="fsqc",
        qc_task="FS_volume_workflow",
        difficulty="moderate",
        assets=SentinelAssets(montage_paths=[str(montage_png)]),
        ground_truth=SentinelGroundTruth(
            expected_final_qc="FAIL",
            core_facets=["L hippocamp"],
            expected_rule_ids=["RULE_HIPPO"],
        ),
        teaching=SentinelTeachingFeedback(headline="Left hippocampus over-segmentation"),
    )
    bundle = SentinelBundle(
        bundle_id="bundle_all_01",
        pipeline="fsqc",
        items_by_task={
            "FS_preproc_workflow": item_preproc,
            "FS_volume_workflow": item_vol,
        },
        difficulty="obvious",
    )

    return SentinelManifest(
        manifest_id="firewall_test",
        pipeline="fsqc",
        stealth_mode=stealth_mode,  # type: ignore[arg-type]
        pass_reveal_mode=pass_reveal_mode,  # type: ignore[arg-type]
        documents=[
            ReferenceDocument(
                doc_id="fs_manual",
                title="Neuroimaging QC Manual",
                pdf_path=str(pdf_path),
            )
        ],
        rules=[
            QCRule(
                rule_id="RULE_MOTION",
                title="Severe Head Motion Ringing",
                summary="Fail Motion when concentric ringing obscures cortical boundaries.",
                qc_tasks=["FS_preproc_workflow"],
                severity="major",
                expected_verdict="FAIL",
                affected_facets=["Motion"],
                anchors=[
                    ReferenceAnchor(
                        doc_id="fs_manual",
                        page=4,
                        section="Section 3.2 Motion Artifacts",
                        quote="Concentric banding across the frontal cortex mandates FAIL.",
                        snippet_image_path=str(snippet_path),
                    )
                ],
                tags=["motion", "ringing"],
            ),
            QCRule(
                rule_id="RULE_HIPPO",
                title="Hippocampal Boundary Bleed",
                summary="Fail L/R hippocamp when label bleeds into temporal horn CSF.",
                qc_tasks=["FS_volume_workflow"],
                severity="major",
                expected_verdict="FAIL",
                affected_facets=["L hippocamp", "R hippocamp"],
            ),
        ],
        sentinels=[item_preproc, item_vol],
        bundles=[bundle],
        policy=AdaptivePolicy(min_gap=1, max_gap=2, reuse_cooldown_trials=0, max_reuses_per_sentinel=5),
    )


class TestStealthSanitizer:
    """Verify cohort-mimic aliases, SVG scrubbing, NIfTI descrip zeroing, virtual tabs, and IQM injection."""

    def test_presentation_alias_semi_blind_and_strict_blind(self):
        cohort = _build_real_cohort()
        real_pids = {row["participant_id"] for row in cohort}

        used: list[str] = []
        for idx in range(1, 8):
            alias, sid = generate_presentation_alias(
                cohort,
                stealth_mode="semi_blind",
                case_index=idx,
                used_aliases=used,
                seed_key="rater1:sess1",
            )
            assert re.match(r"^sub-CMH\d{4}$", alias)
            assert alias not in real_pids
            assert alias not in used
            assert sid == "ses-01"
            for forbidden in ("sentinel", "gold", "catch", "probe"):
                assert forbidden not in alias.lower()
            used.append(alias)

        strict_alias, strict_sid = generate_presentation_alias(cohort, stealth_mode="strict_blind", case_index=3)
        assert strict_alias == "Case #3"
        assert strict_sid is None

    def test_svg_sanitizer_scrubs_metadata_while_preserving_keyframes(self):
        raw_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
            "<!-- generated from sub-GOLD009 sentinel_motion_01 -->"
            "<title>sub-GOLD009 T1w recon-all</title>"
            "<desc>Reference gold fail sentinel_motion_01</desc>"
            "<metadata><subject>sub-GOLD009</subject></metadata>"
            "<style>@keyframes flicker { 0% { opacity: 1; } 50% { opacity: 0; } }</style>"
            '<g id="sub-GOLD009_layer"><rect width="100" height="100" /></g>'
            "</svg>"
        )
        cleaned = sanitize_svg_content(raw_svg, "sub-CMH8942", forbidden_tokens=["sentinel_motion_01"])
        assert "<!--" not in cleaned
        assert "<title>" not in cleaned.lower()
        assert "<desc>" not in cleaned.lower()
        assert "<metadata>" not in cleaned.lower()
        assert "sub-GOLD009" not in cleaned
        assert "sentinel_motion_01" not in cleaned
        assert "sub-CMH8942" in cleaned
        assert "@keyframes flicker" in cleaned
        assert 'viewBox="0 0 200 100"' in cleaned

    def test_nifti_descrip_zeroing_in_memory_without_disk_mutation(self, tmp_path):
        nifti_path = tmp_path / "sub-SECRET42_T1w.nii.gz"
        arr = np.arange(24, dtype=np.float32).reshape((2, 3, 4))
        img = nib.Nifti1Image(arr, np.eye(4))
        img.header["descrip"] = b"sub-SECRET42 sentinel_gold_001 /private/path"
        img.header["aux_file"] = b"sub-SECRET42_aux"
        img.header["db_name"] = b"GOLD_REF"
        img.header.extensions.append(nib.nifti1.Nifti1Extension("comment", b"secret sub-SECRET42"))
        nib.save(img, str(nifti_path))
        orig_bytes = nifti_path.read_bytes()

        sanitized_bytes = sanitize_nifti_bytes(nifti_path)

        # Disk file untouched
        assert nifti_path.read_bytes() == orig_bytes

        # Inspect sanitized in-memory bytes
        reloaded = nib.Nifti1Image.from_bytes(gzip.decompress(sanitized_bytes))
        assert bytes(reloaded.header["descrip"]).rstrip(b"\x00") == b""
        assert bytes(reloaded.header["aux_file"]).rstrip(b"\x00") == b""
        assert bytes(reloaded.header["db_name"]).rstrip(b"\x00") == b""
        assert len(reloaded.header.extensions) == 0
        assert np.allclose(np.asanyarray(reloaded.dataobj), arr)
        assert b"SECRET42" not in gzip.decompress(sanitized_bytes)

        # Strictly forbid lr_flip on NIfTI volumes
        with pytest.raises(ValueError, match="forbidden"):
            sanitize_nifti_bytes(nifti_path, allow_lr_flip=True)

    def test_virtual_montage_and_iqm_override_leak_zero_identifiers(self, tmp_path):
        img1 = tmp_path / "sentinel_gold_01_sub-LEAK1.png"
        img2 = tmp_path / "sentinel_gold_01_sub-LEAK2.png"
        Image.new("RGB", (32, 24), color=(10, 20, 30)).save(img1)
        Image.new("RGB", (32, 24), color=(40, 50, 60)).save(img2)

        montage_data, captions = build_sanitized_montage_data(
            [img1, img2],
            "sub-CMH8942",
            stealth_mode="semi_blind",
            forbidden_tokens=["sentinel_gold_01"],
        )
        assert "montage" in montage_data
        for key, caption in captions.items():
            assert "LEAK" not in key
            assert "sentinel" not in key.lower()
            assert "LEAK" not in caption
            assert "sentinel" not in caption.lower()

        cohort_df = pd.DataFrame(
            [
                {"bids_name": "sub-CMH0001_T1w", "snr_total": 45.0, "cnr": 3.2},
                {"bids_name": "sub-CMH0002_T1w", "snr_total": 42.0, "cnr": 3.0},
            ]
        )
        orig_len = len(cohort_df)
        iqm_payload = build_sanitized_iqm_payload(
            {"snr_total": 12.5, "cnr": 0.9, "sentinel_id": "sent_01", "bids_name": "sub-SECRET"},
            "sub-CMH8942",
            cohort_iqm_df=cohort_df,
        )
        assert len(cohort_df) == orig_len  # Real DataFrame untouched
        assert "sentinel_id" not in iqm_payload["metrics"]
        assert "bids_name" not in iqm_payload["metrics"]
        dist_df = iqm_payload["distribution_df"]
        assert len(dist_df) == orig_len + 1
        assert dist_df.iloc[-1]["bids_name"] == "sub-CMH8942"
        assert dist_df.iloc[-1]["snr_total"] == pytest.approx(12.5)

    @pytest.mark.parametrize(
        "qc_task, num_images, expected_labels",
        [
            ("FS_surface_workflow", 4, ["lh.pial.left", "lh.pial.right", "rh.pial.left", "rh.pial.right"]),
            ("FS_volume_workflow", 3, ["screenshots / sub-ED95", "skullstrip / sub-ED95", "hypothalamus"]),
            ("FS_preproc_workflow", 2, ["View 1", "View 2"]),
            (None, 2, ["View 1", "View 2"]),
        ],
    )
    def test_canonical_task_tab_labels_mimic_real_scans_without_leaks(self, tmp_path, qc_task, num_images, expected_labels):
        paths = []
        for idx in range(num_images):
            img_path = tmp_path / f"sentinel_secret_007_sub-LEAK{idx}_diskname.png"
            Image.new("RGB", (32, 24), color=(10 + idx * 10, 20, 30)).save(img_path)
            paths.append(img_path)

        if qc_task is not None:
            item = SentinelItem(
                sentinel_id="sentinel_secret_007",
                pipeline="fsqc",
                qc_task=qc_task,
                difficulty="obvious",
                assets=SentinelAssets(montage_paths=[str(p) for p in paths]),
                ground_truth=SentinelGroundTruth(expected_final_qc="FAIL"),
            )
            prepared = prepare_sanitized_probe_assets(item, "sub-ED95", asset_root=tmp_path)
            montage_data = prepared["montage_data"]
            captions = prepared["virtual_captions"]
        else:
            montage_data, captions = build_sanitized_montage_data(
                paths,
                "sub-ED95",
                forbidden_tokens=["sentinel_secret_007"],
            )

        view_keys = [key for key in montage_data if key != "montage"]
        assert [captions[key] for key in view_keys] == expected_labels
        for key, caption in captions.items():
            for forbidden in ("sentinel_secret_007", "sentinel", "LEAK", "diskname", "·"):
                assert forbidden not in key
                assert forbidden not in caption


class TestZeroContaminationFirewallAndStreamController:
    """Verify interstitial ReviewStreamController, abandonment requeue, event emission, and 15-col TSV purity."""

    def test_interstitial_lifecycle_never_touches_cohort_page_or_real_exports(self, tmp_path):
        cohort = _build_real_cohort()
        manifest = _make_sample_manifest(tmp_path)
        plugin = _RecordingPlugin()
        host = GamificationHost(plugin=plugin)
        engine = SentinelEngine(manifest, rater_id="rater_fw", qc_session_id="sess_fw")
        controller = ReviewStreamController(
            engine,
            manifest,
            qc_cohort=cohort,
            out_dir=tmp_path,
            gamification_host=host,
        )
        profile = RaterProfile(rater_id="rater_fw")
        current_page = 2

        # Inject interstitial probe
        probe = controller.maybe_inject_probe(["FS_preproc_workflow"], current_page=current_page, force=True)
        assert probe is not None
        assert controller.has_active_probe is True
        assert controller.should_allow_real_flush() is False
        assert len(controller.qc_cohort) == len(cohort)  # Cohort strictly unchanged

        # Display identity masked with blind alias (never internal sentinel_id)
        eff_pid, eff_sid, is_probe = controller.resolve_display_identity("sub-CMH0002", "ses-01")
        assert is_probe is True
        assert eff_pid == probe.presentation_alias
        assert eff_sid == "ses-01"
        assert probe.sentinel_id not in str(eff_pid)

        # Draft mutations stay isolated in controller.draft
        controller.record_probe_draft(
            "FS_preproc_workflow",
            final_qc="PASS",
            ratings={"Motion": "PASS"},
            notes="Looks okay to me",
            voice_note_attached=True,
            voice_note_relpath=f"sentinel_telemetry/voice_notes/rater_fw/sess_fw/{probe.slot_token}.wav",
            voice_note_transcript="Looks clean on sagittal view",
        )

        # Submit active probe (MISS -> enters REMEDIATION and builds teaching debrief)
        bundle = controller.submit_active_probe(profile=profile, now_monotonic=probe.started_at_monotonic + 5.0)
        assert controller.has_active_probe is False
        assert controller.should_allow_real_flush() is True
        assert bundle.requires_widget_reset is True
        assert bundle.preserved_real_page == current_page
        assert len(bundle.attempts) == 1
        assert bundle.attempts[0].outcome == "MISS"
        assert bundle.teaching_payload is not None

        # Events emitted cleanly via GamificationHost
        assert len(plugin.sentinel_events) == 1
        assert plugin.sentinel_events[0].outcome == "MISS"
        assert plugin.sentinel_events[0].item_token == probe.slot_token
        assert len(plugin.remediation_events) == 1
        assert plugin.remediation_events[0].new_state == "REMEDIATION"

        # Segregated telemetry files written ONLY under sentinel_telemetry/
        telemetry_dir = tmp_path / "sentinel_telemetry"
        assert telemetry_dir.is_dir()
        assert len(list(telemetry_dir.glob("*_sentinel_log.tsv"))) == 1
        assert len(list(telemetry_dir.glob("*_sentinel_summary.json"))) == 1
        assert not (tmp_path / "voice_notes").exists()
        assert not (tmp_path / "checkpoints").exists()
        assert list(tmp_path.glob("*_qc_status.tsv")) == []

    def test_abandon_active_probe_requeues_without_grading_or_flushing(self, tmp_path):
        cohort = _build_real_cohort()
        manifest = _make_sample_manifest(tmp_path)
        engine = SentinelEngine(manifest, rater_id="dodger", qc_session_id="sess_dodge")
        controller = ReviewStreamController(engine, manifest, qc_cohort=cohort, out_dir=tmp_path)

        p1 = controller.maybe_inject_probe(["FS_preproc_workflow"], current_page=1, force=True)
        assert p1 is not None
        controller.record_probe_draft("FS_preproc_workflow", final_qc="PASS")

        abandoned = controller.abandon_active_probe(reason="sidebar_click")
        assert abandoned is not None
        assert abandoned.sentinel_id == p1.sentinel_id
        assert controller.has_active_probe is False
        assert controller.draft == {}
        assert p1.sentinel_id in controller.requeued_ids
        assert engine.total_sentinels_seen == 0  # Not graded!

        # Next injection immediately re-presents the abandoned Sentinel with a rotated slot_token
        p2 = controller.maybe_inject_probe(["FS_preproc_workflow"], current_page=3, force=False)
        assert p2 is not None
        assert p2.sentinel_id == p1.sentinel_id
        assert p2.insertion_reason == "requeue"
        assert p2.slot_token != p1.slot_token

    def test_multitask_bundle_for_qc_task_all(self, tmp_path):
        cohort = _build_real_cohort()
        manifest = _make_sample_manifest(tmp_path, pass_reveal_mode="toast")
        engine = SentinelEngine(manifest, rater_id="all_tasks", qc_session_id="sess_all")
        controller = ReviewStreamController(engine, manifest, qc_cohort=cohort, out_dir=tmp_path)

        probe = controller.maybe_inject_probe(["FS_preproc_workflow", "FS_volume_workflow"], current_page=1, force=True)
        assert probe is not None
        assert probe.bundle_id == "bundle_all_01"
        assert probe.qc_tasks == ["FS_preproc_workflow", "FS_volume_workflow"]

        result = controller.submit_active_probe(
            {
                "FS_preproc_workflow": SentinelSubmission(
                    qc_task="FS_preproc_workflow",
                    ratings={"Motion": "FAIL"},
                    weapon_classes_used=["rifle"],
                    dwell_time_sec=4.0,
                ),
                "FS_volume_workflow": SentinelSubmission(
                    qc_task="FS_volume_workflow",
                    ratings={"L hippocamp": "FAIL"},
                    weapon_classes_used=["sniper"],
                    target_scope="pinpoint_facet",
                    dwell_time_sec=4.0,
                ),
            }
        )
        assert len(result.attempts) == 2
        assert all(a.outcome == "EXACT_PASS" for a in result.attempts)
        assert result.toast_message is not None
        assert "Sniper Pinpoint" in result.toast_message

    def test_layer4_filter_out_sentinels_preserves_strict_15_column_tsv(self, tmp_path):
        cohort = _build_real_cohort()
        valid_keys = cohort_page_keys(cohort)

        real_rec = QCRecord(
            participant_id="sub-CMH0001",
            session_id="ses-01",
            qc_task="FS_preproc_workflow",
            pipeline="fsqc",
            rater_id="rater1",
            final_qc="PASS",
            ratings={"Motion": "PASS", "Ringing": "PASS"},
            notes="Clean T1w",
        )
        sentinel_attempt = SentinelAttemptRecord(
            attempt_id="att_leak",
            slot_token="itm_leak",
            sentinel_id="sent_01",
            presentation_alias="sub-CMH8942",
            rater_id="rater1",
            qc_session_id="sess1",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            expected_final_qc="FAIL",
            outcome="MISS",
        )
        disguised_alias_rec = QCRecord(
            participant_id="sub-CMH8942",
            session_id="ses-01",
            qc_task="FS_preproc_workflow",
            pipeline="fsqc",
            rater_id="rater1",
            final_qc="FAIL",
        )
        tagged_dict = {
            "participant_id": "sub-CMH0002",
            "session_id": "ses-01",
            "qc_task": "FS_preproc_workflow",
            "pipeline": "fsqc",
            "rater_id": "rater1",
            "final_qc": "FAIL",
            "is_sentinel": True,
        }
        rogue_non_cohort = QCRecord(
            participant_id="sub-UNKNOWN99",
            session_id="ses-01",
            qc_task="FS_preproc_workflow",
            pipeline="fsqc",
            rater_id="rater1",
            final_qc="FAIL",
        )

        filtered = filter_out_sentinels(
            [real_rec, sentinel_attempt, disguised_alias_rec, tagged_dict, rogue_non_cohort],
            valid_cohort_keys=valid_keys,
            sentinel_aliases=["sub-CMH8942"],
        )
        assert len(filtered) == 1
        assert filtered[0].participant_id == "sub-CMH0001"

        df = build_qc_results_dataframe(filtered)
        assert len(df.columns) == 15
        assert set(df["participant_id"].unique()) == {"sub-CMH0001"}

        tsv_path = tmp_path / "rater1_fsqc_fs_preproc_workflow_qc_status.tsv"
        save_qc_results_to_csv(tsv_path, filtered)
        written_df = pd.read_csv(tsv_path, sep="\t")
        assert len(written_df.columns) == 15
        assert set(written_df["participant_id"].unique()) == {"sub-CMH0001"}

    def test_on_real_scan_committed_awards_coins_and_triggers_rapid_all_clear_probe(self, tmp_path):
        cohort = _build_real_cohort()
        manifest = _make_sample_manifest(tmp_path)
        manifest.policy.min_gap = 10
        manifest.policy.max_gap = 20
        manifest.policy.rapid_all_clear_threshold = 2
        engine = SentinelEngine(manifest, rater_id="stream_user", qc_session_id="sess_stream")
        controller = ReviewStreamController(engine, manifest, qc_cohort=cohort, out_dir=tmp_path)
        profile = RaterProfile(rater_id="stream_user")

        probe1, coins1 = controller.on_real_scan_committed(
            qc_task="FS_preproc_workflow",
            qc_tasks=["FS_preproc_workflow"],
            final_qc="PASS",
            dwell_time_sec=1.8,
            current_page=1,
            participant_id="sub-CMH0001",
            session_id="ses-01",
            profile=profile,
        )
        assert probe1 is None
        assert coins1 == 10

        probe2, coins2 = controller.on_real_scan_committed(
            qc_task="FS_preproc_workflow",
            qc_tasks=["FS_preproc_workflow"],
            final_qc="PASS",
            dwell_time_sec=1.9,
            current_page=2,
            participant_id="sub-CMH0002",
            session_id="ses-01",
            profile=profile,
        )
        assert coins2 == 10
        assert probe2 is not None
        assert probe2.insertion_reason == "rapid_all_clear"
        assert probe2.real_page_anchor == 2
        assert profile.arcade.coins == 20


class TestTelemetryHydrationAndCrossRaterReliability:
    """Verify atomic segregated logs, reload hydration durability, structured flags, and Cohen's kappa."""

    def test_hydrate_state_from_log_and_reconcile_profile(self, tmp_path):
        manifest = _make_sample_manifest(tmp_path)
        item = manifest.sentinels[0]
        engine = SentinelEngine(manifest, rater_id="resume_rater", qc_session_id="sess_res")
        profile = RaterProfile(rater_id="resume_rater")
        profile.arcade.max_unlocked_tier = 3

        writer = SentinelTelemetryWriter(
            tmp_path,
            rater_id="resume_rater",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            qc_session_id="sess_res",
        )

        # Record 1 miss -> REMEDIATION + demotion_steps=1
        a1 = engine.evaluate_submission(
            item,
            SentinelSubmission(qc_task="FS_preproc_workflow", final_qc="PASS", dwell_time_sec=3.0),
            slot_token="itm_r1",
            presentation_alias="sub-CMH7771",
            profile=profile,
        )
        writer.append_attempt(a1)
        assert writer.update_attempt_transcript("itm_r1", "Updated late transcript", voice_note_relpath="sentinel_telemetry/voice_notes/a.wav")

        # Write structured flags sidecar
        writer.append_structured_flags(
            [
                StructuredRegionFlagRecord(
                    rater_id="resume_rater",
                    qc_session_id="sess_res",
                    pipeline="fmriprep",
                    qc_task="anat_wf_qc",
                    participant_id="sub-CMH0001",
                    session_id="ses-01",
                    target_id="L_temporal",
                    hemisphere="L",
                    lobe="temporal",
                    weapon_class="rifle",
                    confidence="high",
                )
            ]
        )
        assert writer.structured_flags_path.is_file()

        # Simulate browser refresh / fresh engine + stale zero-debt profile
        hydrated = hydrate_state_from_log(writer.log_path)
        assert len(hydrated.attempts) == 1
        assert hydrated.attempts[0].voice_note_transcript == "Updated late transcript"
        assert hydrated.calibration_score == a1.score_after
        assert hydrated.remediation_debt == pytest.approx(a1.debt_after)
        assert hydrated.fsm_state == "REMEDIATION"
        assert hydrated.demotion_steps == 1
        assert "RULE_MOTION" in hydrated.weak_rule_ids
        assert hydrated.use_counts["sent_preproc_motion_01"] == 1

        fresh_engine = SentinelEngine(manifest, rater_id="resume_rater", qc_session_id="sess_res")
        fresh_engine.hydrate_from_log(writer.log_path)
        assert fresh_engine.fsm_state == "REMEDIATION"
        assert fresh_engine.calibration_score == a1.score_after

        stale_profile = RaterProfile(rater_id="resume_rater")
        stale_profile.arcade.max_unlocked_tier = 3
        reconcile_profile_with_log(stale_profile, writer.log_path)
        assert stale_profile.calibration.fsm_state == "REMEDIATION"
        assert stale_profile.arcade.demotion_steps == 1

        summary_json = json.loads(writer.summary_path.read_text(encoding="utf-8"))
        assert summary_json["total_sentinels_seen"] == 1
        assert summary_json["fsm_state"] == "REMEDIATION"

    def test_cross_rater_reliability_aggregator_cohen_kappa(self, tmp_path):
        w_a = SentinelTelemetryWriter(tmp_path, rater_id="rater_a", pipeline="fsqc", qc_task="FS_preproc_workflow", qc_session_id="s1")
        w_b = SentinelTelemetryWriter(tmp_path, rater_id="rater_b", pipeline="fsqc", qc_task="FS_preproc_workflow", qc_session_id="s2")

        # 4 shared sentinels where rater_a and rater_b agree on all 4 (2 FAIL, 2 PASS) -> kappa == 1.0
        shared_spec = [
            ("sent_1", "FAIL", "FAIL", "EXACT_PASS"),
            ("sent_2", "FAIL", "FAIL", "EXACT_PASS"),
            ("sent_3", "PASS", "PASS", "EXACT_PASS"),
            ("sent_4", "PASS", "PASS", "EXACT_PASS"),
        ]
        for idx, (sid, exp, sub, out) in enumerate(shared_spec):
            for rater_id, writer in (("rater_a", w_a), ("rater_b", w_b)):
                writer.append_attempt(
                    SentinelAttemptRecord(
                        attempt_id=f"att_{rater_id}_{idx}",
                        slot_token=f"tok_{idx}",
                        sentinel_id=sid,
                        rater_id=rater_id,
                        qc_session_id="s1",
                        pipeline="fsqc",
                        qc_task="FS_preproc_workflow",
                        expected_final_qc=exp,
                        submitted_final_qc=sub,
                        core_recall=1.0,
                        outcome=out,  # type: ignore[arg-type]
                    )
                )

        summary = aggregate_cross_rater_reliability(tmp_path / "sentinel_telemetry")
        assert summary["total_attempts"] == 8
        assert summary["overall_exact_pass_rate"] == pytest.approx(1.0)
        assert summary["raters"]["rater_a"]["sensitivity_gold_fail"] == pytest.approx(1.0)
        assert summary["raters"]["rater_a"]["specificity_gold_pass"] == pytest.approx(1.0)
        assert summary["pairwise_cohen_kappa"]["rater_a__vs__rater_b"]["cohen_kappa"] == pytest.approx(1.0)
        assert summary["mean_pairwise_kappa"] == pytest.approx(1.0)


class TestReferenceViewerAndTeachingDialog:
    """Verify Tier-1 Reference Rule Drawer and mock-safe Teaching @st.dialog."""

    def test_filter_rules_and_rating_region_diff(self, tmp_path):
        manifest = _make_sample_manifest(tmp_path)
        assert [r.rule_id for r in filter_rules(manifest, qc_task="FS_preproc_workflow")] == ["RULE_MOTION"]
        assert [r.rule_id for r in filter_rules(manifest, query="hippocamp")] == ["RULE_HIPPO"]
        assert [r.rule_id for r in filter_rules(manifest, rule_id="RULE_MOTION")] == ["RULE_MOTION"]

        sentinel = manifest.sentinels[0]
        attempt = SentinelAttemptRecord(
            attempt_id="att_diff",
            slot_token="tok_diff",
            sentinel_id=sentinel.sentinel_id,
            rater_id="r1",
            qc_session_id="s1",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            expected_final_qc="FAIL",
            submitted_final_qc="FAIL",
            expected_facets={"Motion": "FAIL"},
            submitted_facets={"Ringing": "FAIL"},
            outcome="WRONG_REGION_PARTIAL",
        )
        diff = build_rating_region_diff(attempt, sentinel)
        assert diff["core_missed"] == ["Motion"]
        assert diff["distant_fp"] == ["Ringing"]

    def test_render_drawer_and_teaching_dialog_mock_safe(self, tmp_path):
        manifest = _make_sample_manifest(tmp_path)
        sentinel = manifest.sentinels[0]
        attempt = SentinelAttemptRecord(
            attempt_id="att_teach",
            slot_token="tok_teach",
            sentinel_id=sentinel.sentinel_id,
            rater_id="r1",
            qc_session_id="s1",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            expected_final_qc="FAIL",
            submitted_final_qc="PASS",
            expected_rule_ids=["RULE_MOTION"],
            voice_note_attached=True,
            voice_note_transcript="Frontal lobes looked sharp to me",
            notes="Checked axial slices",
            points_delta=-85,
            coins_delta=-70,
            score_after=-85,
            fsm_state_after="REMEDIATION",
            demotion_steps_delta=1,
            demotion_steps_after=1,
            active_arcade_tier_after=1,
            outcome="MISS",
        )

        mock_st = MagicMock()
        mock_st.session_state = {"_sentinel_pending_teaching": {"attempt": attempt}}
        mock_st.columns.side_effect = lambda spec: [MagicMock() for _ in range(spec if isinstance(spec, int) else len(spec))]
        mock_st.text_input.return_value = "motion"
        mock_st.button.return_value = False
        # Simulate non-streamlit dialog mock (exercises landing_page.py mock-safe fallback!)
        mock_st.dialog = MagicMock()

        with patch("sentinel.reference_viewer.st", mock_st):
            rendered_rules = render_reference_rule_drawer(manifest, qc_task="FS_preproc_workflow")
            assert [r.rule_id for r in rendered_rules] == ["RULE_MOTION"]
            assert mock_st.image.called
            assert mock_st.download_button.called

            mock_st.reset_mock()
            mock_st.columns.side_effect = lambda spec: [MagicMock() for _ in range(spec if isinstance(spec, int) else len(spec))]
            mock_st.button.return_value = False

            render_teaching_dialog(attempt, sentinel, manifest)
            markdown_calls = " ".join(str(call.args[0]) for call in mock_st.markdown.call_args_list if call.args)
            assert "Frontal lobes looked sharp to me" in markdown_calls
            assert "Section 3.2 Motion Artifacts" in markdown_calls
            assert "Page 4" in markdown_calls
            assert mock_st.image.called
            assert mock_st.download_button.called
