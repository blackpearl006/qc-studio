"""Focused single-logic unit tests for Milestone 2 Sentinel & Voice Notes wiring."""

from __future__ import annotations

import base64
import io
import json
import time
import wave
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import streamlit as st
from PIL import Image

from constants import SESSION_KEYS
from gamification.events import RemediationStateChangedEvent, SentinelEvaluatedEvent
from gamification.host import GamificationHost
from gamification.profile_store import RaterProfileStore
from gamification.protocol import BaseGamificationPlugin, PluginMetadata, SlotId
from gamification.transcription import TranscriptionResult
from gamification.voice_notes import PendingTranscriptionManager, VoiceNoteRouter, read_voice_manifest
from managers.niivue_viewer_manager import NiivueViewerConfig, NiivueViewerManager
from managers.session_manager import SessionManager
from models import (
    ActiveSentinelProbe,
    QCRecord,
    QCRule,
    RaterProfile,
    ReferenceAnchor,
    ReferenceDocument,
    SentinelAttemptRecord,
    SentinelItem,
    SentinelManifest,
)
from models.sentinel_models import (
    AdaptivePolicy,
    SentinelAssets,
    SentinelGroundTruth,
    SentinelTeachingFeedback,
)
from sentinel.engine import SentinelEngine
from sentinel.stream_controller import ReviewStreamController
from sentinel.telemetry import SentinelTelemetryWriter
from utils.export import build_qc_results_dataframe

pytestmark = pytest.mark.unit


class _SpySentinelPlugin(BaseGamificationPlugin):
    """Minimal plugin recording Sentinel & Remediation events."""

    _metadata = PluginMetadata(
        plugin_id="spy_sentinel",
        display_name="Spy Sentinel",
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


class _StubSTTBackend:
    """Deterministic in-memory transcription backend for async staleness tests."""

    backend_id = "stub_stt"

    def __init__(self, text: str = "Severe frontal motion ghosting") -> None:
        self._text = text

    def is_available(self) -> bool:
        return True

    def transcribe(self, audio_path: Path, *, sample_rate: int = 16000) -> TranscriptionResult:
        _ = (audio_path, sample_rate)
        return TranscriptionResult(text=self._text, language="en", confidence=0.98, backend=self.backend_id, latency_ms=5)


def _ctx_mock() -> MagicMock:
    m = MagicMock()
    m.__enter__ = MagicMock(return_value=m)
    m.__exit__ = MagicMock(return_value=False)
    return m


def _columns_side_effect(spec, **_kwargs):
    n = spec if isinstance(spec, int) else len(spec)
    return tuple(_ctx_mock() for _ in range(n))


@contextmanager
def _session_state_ctx(initial: dict | None = None):
    state = dict(initial or {})
    with patch.object(st, "session_state", state):
        SessionManager.init_session_state()
        yield state


def _make_wav_bytes(duration_sec: float = 0.25, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    n_frames = max(1, int(duration_sec * sample_rate))
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x01" * n_frames)
    return buf.getvalue()


def _make_cohort() -> list[dict[str, str]]:
    return [
        {"participant_id": "sub-CMH0001", "session_id": "ses-01"},
        {"participant_id": "sub-CMH0002", "session_id": "ses-01"},
        {"participant_id": "sub-CMH0003", "session_id": "ses-01"},
    ]


def _make_manifest(tmp_path: Path, *, stealth_mode: str = "semi_blind", policy_overrides: dict | None = None) -> SentinelManifest:
    img_path = tmp_path / "sentinel_motion_sub-SECRET99.png"
    Image.new("RGB", (32, 24), color=(40, 80, 120)).save(img_path)

    policy = AdaptivePolicy(**(policy_overrides or {}))
    return SentinelManifest(
        manifest_id="m2_test_manifest",
        pipeline="fsqc",
        stealth_mode=stealth_mode,  # type: ignore[arg-type]
        policy=policy,
        documents=[ReferenceDocument(doc_id="fsqc_manual", title="FSQC Manual")],
        rules=[
            QCRule(
                rule_id="RULE_MOTION",
                title="Motion Ringing Artifact",
                summary="Flag severe concentric motion ringing.",
                qc_tasks=["FS_preproc_workflow"],
                expected_verdict="FAIL",
                affected_facets=["Motion"],
                anchors=[ReferenceAnchor(doc_id="fsqc_manual", page=4, section="2.1", quote="Severe motion ghosts fail.")],
            )
        ],
        sentinels=[
            SentinelItem(
                sentinel_id="sent_motion_01",
                pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                difficulty="obvious",
                assets=SentinelAssets(
                    montage_paths=[str(img_path)],
                    iqm_override={"snr_total": 11.2, "bids_name": "sub-SECRET99"},
                ),
                ground_truth=SentinelGroundTruth(
                    expected_final_qc="FAIL",
                    core_facets=["Motion"],
                    expected_rule_ids=["RULE_MOTION"],
                ),
                teaching=SentinelTeachingFeedback(
                    headline="Motion ghosting missed",
                    explanation="Concentric banding visible across anterior slices.",
                ),
                min_dwell_sec=0.0,
            )
        ],
    )


def _mount_active_probe(
    tmp_path: Path,
    *,
    stealth_mode: str = "semi_blind",
    host: GamificationHost | None = None,
    policy_overrides: dict | None = None,
) -> tuple[ReviewStreamController, ActiveSentinelProbe, SentinelManifest]:
    manifest = _make_manifest(tmp_path, stealth_mode=stealth_mode, policy_overrides=policy_overrides)
    engine = SentinelEngine(manifest, rater_id="alice", qc_session_id="sess01", pipeline="fsqc")
    writer = SentinelTelemetryWriter(tmp_path, rater_id="alice", pipeline="fsqc", qc_task="FS_preproc_workflow", qc_session_id="sess01")
    controller = ReviewStreamController(
        engine,
        manifest,
        qc_cohort=_make_cohort(),
        out_dir=tmp_path,
        asset_root=tmp_path,
        gamification_host=host,
        telemetry_writer=writer,
    )
    probe = controller.maybe_inject_probe(["FS_preproc_workflow"], current_page=2, force=True)
    assert probe is not None
    SessionManager.set_rater_id("alice")
    SessionManager.set_qc_session_id("sess01")
    SessionManager.set_runtime_out_dir(str(tmp_path))
    SessionManager.set_sentinel_state(
        {
            "manifest": manifest,
            "manifest_path": str(tmp_path / "manifest.json"),
            "asset_root": str(tmp_path),
            "engine": engine,
            "controller": controller,
            "telemetry_writer": writer,
            "active_probe": probe,
            "draft": controller.draft,
            "issued_aliases": list(controller.issued_aliases),
        }
    )
    return controller, probe, manifest


# ---------------------------------------------------------------------------
# 1. Models re-export
# ---------------------------------------------------------------------------


def test_models_package_reexports_sentinel_types():
    import models

    expected = [
        "SentinelManifest",
        "SentinelItem",
        "SentinelAttemptRecord",
        "ActiveSentinelProbe",
        "QCRule",
        "ReferenceDocument",
        "ReferenceAnchor",
    ]
    for name in expected:
        assert name in models.__all__
        assert getattr(models, name) is not None


# ---------------------------------------------------------------------------
# 2. Seam 1: main.py initialization & identity resolution
# ---------------------------------------------------------------------------


def test_seam1_sentinel_inert_when_unconfigured(tmp_path):
    from main import _init_sentinel_runtime, _init_voice_runtime

    with _session_state_ctx():
        ctx = {"sentinel_config": None, "qc_config_path": "", "transcription_backend": "deferred"}
        host = GamificationHost()
        ctrl = _init_sentinel_runtime(
            ctx,
            host=host,
            qc_pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            qc_tasks=["FS_preproc_workflow"],
            qc_cohort=_make_cohort(),
            out_dir=str(tmp_path),
        )
        _init_voice_runtime(ctx, out_dir=str(tmp_path), sentinel_active=False, gamification_enabled=False)

        assert ctrl is None
        assert SessionManager.get_sentinel_state() is None
        assert SessionManager.is_voice_notes_enabled() is False
        assert SessionManager.get_voice_note_router() is None


def test_seam1_sentinel_initializes_from_cli_flag(tmp_path):
    from main import _init_sentinel_runtime, _init_voice_runtime

    manifest = _make_manifest(tmp_path)
    manifest_file = tmp_path / "sentinel_manifest.json"
    manifest_file.write_text(manifest.model_dump_json(), encoding="utf-8")

    with _session_state_ctx():
        SessionManager.set_rater_id("alice")
        SessionManager.set_qc_session_id("sess01")
        ctx = {"sentinel_config": str(manifest_file), "qc_config_path": "", "transcription_backend": "deferred"}
        ctrl = _init_sentinel_runtime(
            ctx,
            host=GamificationHost(),
            qc_pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            qc_tasks=["FS_preproc_workflow"],
            qc_cohort=_make_cohort(),
            out_dir=str(tmp_path),
        )
        _init_voice_runtime(ctx, out_dir=str(tmp_path), sentinel_active=ctrl is not None, gamification_enabled=False)

        assert isinstance(ctrl, ReviewStreamController)
        assert isinstance(SessionManager.get_sentinel_engine(), SentinelEngine)
        assert isinstance(SessionManager.get_voice_note_router(), VoiceNoteRouter)
        assert isinstance(SessionManager.get_pending_transcription_manager(), PendingTranscriptionManager)
        assert SessionManager.is_voice_notes_enabled() is True


def test_seam1_resolves_qctask_sentinel_manifest_from_qc_json(tmp_path):
    from main import _resolve_sentinel_config_path

    manifest_file = tmp_path / "task_sentinel.json"
    manifest_file.write_text(_make_manifest(tmp_path).model_dump_json(), encoding="utf-8")
    qc_json = tmp_path / "qc.json"
    qc_json.write_text(json.dumps({"FS_preproc_workflow": {"sentinel_manifest": "task_sentinel.json"}}), encoding="utf-8")

    resolved = _resolve_sentinel_config_path({"sentinel_config": None, "qc_config_path": str(qc_json)}, ["FS_preproc_workflow"])
    assert resolved == manifest_file.resolve()


def test_seam1_effective_identity_masks_real_subject_during_probe(tmp_path):
    from main import _resolve_effective_identity

    with _session_state_ctx():
        _, probe, _ = _mount_active_probe(tmp_path)
        eff_pid, eff_sid, active = _resolve_effective_identity("sub-CMH0002", "ses-01")

        assert active is probe
        assert eff_pid == probe.presentation_alias
        assert eff_pid != "sub-CMH0002"
        assert eff_sid == probe.presentation_session_id


# ---------------------------------------------------------------------------
# 3. Seam 2: sidebar_cohort_nav.py stealth & forced-nav short-circuit
# ---------------------------------------------------------------------------


def test_seam2_sidebar_masks_caption_and_hides_current_badge_during_probe(tmp_path):
    from views.sidebar_cohort_nav import render_sidebar_cohort_subjects

    with _session_state_ctx():
        SessionManager.set_landing_page_complete(True)
        SessionManager.set_current_page(2)
        _, probe, _ = _mount_active_probe(tmp_path, stealth_mode="semi_blind")

        captions: list[str] = []
        button_labels: list[str] = []
        with (
            patch.object(st, "sidebar", _ctx_mock()),
            patch.object(st, "container", return_value=_ctx_mock()),
            patch.object(st, "caption", side_effect=lambda txt, *a, **kw: captions.append(str(txt))),
            patch.object(st, "text_input", return_value=""),
            patch.object(st, "button", side_effect=lambda label, *a, **kw: button_labels.append(str(label)) or False),
        ):
            render_sidebar_cohort_subjects(
                qc_cohort=_make_cohort(),
                total_participants=3,
                qc_task="FS_preproc_workflow",
                qc_tasks=["FS_preproc_workflow"],
                show_subject_filter=True,
                show_subject_list=True,
            )

        assert any(probe.presentation_alias in c for c in captions)
        assert not any("sub-CMH0002" in c for c in captions)
        assert not any("— current" in label for label in button_labels)


def test_seam2_sidebar_hides_unvisited_real_ids_under_strict_blind(tmp_path):
    from views.sidebar_cohort_nav import render_sidebar_cohort_subjects

    with _session_state_ctx():
        SessionManager.set_landing_page_complete(True)
        SessionManager.set_current_page(2)
        SessionManager.add_qc_record(
            QCRecord(
                participant_id="sub-CMH0001",
                session_id="ses-01",
                qc_task="FS_preproc_workflow",
                pipeline="fsqc",
                rater_id="alice",
                final_qc="PASS",
            )
        )
        _mount_active_probe(tmp_path, stealth_mode="strict_blind")

        button_labels: list[str] = []
        with (
            patch.object(st, "sidebar", _ctx_mock()),
            patch.object(st, "container", return_value=_ctx_mock()),
            patch.object(st, "caption"),
            patch.object(st, "text_input", return_value=""),
            patch.object(st, "button", side_effect=lambda label, *a, **kw: button_labels.append(str(label)) or False),
        ):
            render_sidebar_cohort_subjects(
                qc_cohort=_make_cohort(),
                total_participants=3,
                qc_task="FS_preproc_workflow",
                qc_tasks=["FS_preproc_workflow"],
                show_subject_filter=True,
                show_subject_list=True,
            )

        assert any("sub-CMH0001" in label for label in button_labels)
        assert not any("sub-CMH0002" in label for label in button_labels)
        assert not any("sub-CMH0003" in label for label in button_labels)


def test_seam2_forced_navigation_short_circuits_and_requeues_probe(tmp_path):
    from views.sidebar_cohort_nav import _flush_qc_before_forced_navigation

    with _session_state_ctx():
        controller, probe, _ = _mount_active_probe(tmp_path)
        _flush_qc_before_forced_navigation(
            {
                "participant_id": probe.presentation_alias,
                "session_id": "ses-01",
                "qc_pipeline": "fsqc",
                "qc_tasks": ["FS_preproc_workflow"],
            }
        )

        assert SessionManager.get_qc_records() == []
        assert SessionManager.get_active_sentinel_probe() is None
        assert probe.sentinel_id in controller.requeued_ids


# ---------------------------------------------------------------------------
# 4. Seam 3: qc_viewer.py callback diversion, Reference Drawer & Teaching Dialog
# ---------------------------------------------------------------------------


def test_seam3_rating_and_notes_callbacks_divert_to_probe_draft(tmp_path):
    from components.qc_viewer import (
        _notes_widget_key,
        _on_notes_change,
        _on_rating_change,
        _rating_widget_key,
    )

    with _session_state_ctx() as state:
        _, probe, _ = _mount_active_probe(tmp_path)
        rver = SessionManager.get_rating_version()
        nver = SessionManager.get_notes_version()
        state[_rating_widget_key("FS_preproc_workflow", rver)] = "FAIL"
        state[_notes_widget_key("FS_preproc_workflow", nver)] = "Strong ringing artifact"

        _on_rating_change(probe.presentation_alias, "ses-01", "fsqc", "FS_preproc_workflow", rver, nver)
        _on_notes_change(probe.presentation_alias, "ses-01", "fsqc", "FS_preproc_workflow", rver, nver)

        assert SessionManager.get_qc_records() == []
        draft = state["_sentinel_state"]["draft"]["FS_preproc_workflow"]
        assert draft["final_qc"] == "FAIL"
        assert draft["notes"] == "Strong ringing artifact"


def test_seam3_multifacet_bulk_callback_diverts_to_probe_draft(tmp_path):
    from components.qc_viewer import _multifacet_bulk_widget_key, _on_multifacet_bulk_change

    rating_cfg = {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": ["Motion", "Ringing"]}
    with _session_state_ctx() as state:
        _, probe, _ = _mount_active_probe(tmp_path)
        rver = SessionManager.get_rating_version()
        nver = SessionManager.get_notes_version()
        state[_multifacet_bulk_widget_key("FS_preproc_workflow", rver)] = "FAIL"

        _on_multifacet_bulk_change(probe.presentation_alias, "ses-01", "fsqc", "FS_preproc_workflow", rver, nver, rating_cfg)

        assert SessionManager.get_qc_records() == []
        draft = state["_sentinel_state"]["draft"]["FS_preproc_workflow"]
        assert draft["ratings"] == {"Motion": "FAIL", "Ringing": "FAIL"}
        assert draft["target_scope"] == "whole_brain_bulk"


def test_seam3_reference_rule_drawer_renders_when_toggled(tmp_path):
    from components.qc_viewer import display_qc_viewers

    qc_json = tmp_path / "qc.json"
    qc_json.write_text(json.dumps({"FS_preproc_workflow": {"display_name": "Preproc"}}), encoding="utf-8")

    with _session_state_ctx():
        _, probe, manifest = _mount_active_probe(tmp_path)
        SessionManager.set_show_reference_guide(True)
        SessionManager.set_panel_selection({"niivue": False, "montage": True, "iqm": False})

        with (
            patch("components.qc_viewer.render_reference_rule_drawer") as mock_drawer,
            patch.object(st, "expander", return_value=_ctx_mock()),
            patch.object(st, "columns", side_effect=_columns_side_effect),
            patch.object(st, "caption"),
            patch.object(st, "markdown"),
            patch.object(st, "image"),
            patch.object(st, "radio", return_value=None),
            patch.object(st, "button", return_value=False),
            patch.object(st, "text_area", return_value=""),
            patch.object(st, "info"),
        ):
            display_qc_viewers(
                dataset_dir=str(tmp_path),
                qc_config_path=str(qc_json),
                substitution_values={"participant_id": probe.presentation_alias, "session_id": "ses-01"},
                participant_id=probe.presentation_alias,
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                qc_tasks=["FS_preproc_workflow"],
                total_participants=3,
                qc_cohort=_make_cohort(),
            )

        mock_drawer.assert_called_once()
        assert mock_drawer.call_args.args[0] == manifest
        assert mock_drawer.call_args.kwargs["qc_task"] == "FS_preproc_workflow"


def test_seam3_teaching_dialog_renders_on_miss_with_voice_note(tmp_path):
    from components.qc_viewer import _trigger_next_page, display_qc_viewers

    qc_json = tmp_path / "qc.json"
    qc_json.write_text(json.dumps({"FS_preproc_workflow": {"display_name": "Preproc"}}), encoding="utf-8")

    with _session_state_ctx():
        controller, probe, manifest = _mount_active_probe(tmp_path)
        controller.record_probe_draft(
            "FS_preproc_workflow",
            final_qc="PASS",
            voice_note_transcript="Looks clean to me",
        )
        _trigger_next_page(
            3,
            participant_id=probe.presentation_alias,
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_preproc_workflow"],
            trigger_rerun=False,
            out_dir=str(tmp_path),
        )

        with (
            patch("components.qc_viewer.render_teaching_dialog") as mock_dialog,
            patch.object(st, "columns", side_effect=_columns_side_effect),
            patch.object(st, "caption"),
            patch.object(st, "markdown"),
            patch.object(st, "radio", return_value=None),
            patch.object(st, "button", return_value=False),
            patch.object(st, "text_area", return_value=""),
            patch.object(st, "info"),
        ):
            display_qc_viewers(
                dataset_dir=str(tmp_path),
                qc_config_path=str(qc_json),
                substitution_values={"participant_id": "sub-CMH0002", "session_id": "ses-01"},
                participant_id="sub-CMH0002",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                qc_tasks=["FS_preproc_workflow"],
                total_participants=3,
                qc_cohort=_make_cohort(),
            )

        mock_dialog.assert_called_once()
        attempt_arg, sentinel_arg, manifest_arg = mock_dialog.call_args.args
        assert attempt_arg.outcome == "MISS"
        assert attempt_arg.voice_note_transcript == "Looks clean to me"
        assert sentinel_arg.sentinel_id == "sent_motion_01"
        assert manifest_arg == manifest


# ---------------------------------------------------------------------------
# 5. Seam 4: next/autoplay probe evaluation, widget bump & real coin award
# ---------------------------------------------------------------------------


def test_seam4_next_commit_evaluates_probe_persists_telemetry_emits_events_and_bumps_versions(tmp_path):
    from components.qc_viewer import _trigger_next_page

    spy = _SpySentinelPlugin()
    host = GamificationHost(spy)

    with _session_state_ctx():
        SessionManager.set_gamification_runtime(host)
        SessionManager.set_gamification_plugin_id(spy.metadata.plugin_id)
        SessionManager.set_current_page(2)

        store = RaterProfileStore.for_output_dir(tmp_path)
        profile = store.load("alice")
        profile.arcade.coins = 500
        profile.arcade.max_unlocked_tier = 2
        SessionManager.set_gamification_profile(profile)

        controller, probe, _ = _mount_active_probe(tmp_path, host=host, policy_overrides={"remediation_consecutive_misses": 1})
        controller.record_probe_draft("FS_preproc_workflow", final_qc="PASS")
        SessionManager.set_page_confirmed(True)

        old_token = probe.slot_token
        rver_before = SessionManager.get_rating_version()
        nver_before = SessionManager.get_notes_version()

        ok = _trigger_next_page(
            3,
            participant_id=probe.presentation_alias,
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_preproc_workflow"],
            trigger_rerun=False,
            out_dir=str(tmp_path),
        )

        assert ok is True
        assert SessionManager.get_qc_records() == []
        assert SessionManager.get_active_sentinel_probe() is None
        assert SessionManager.get_current_page() == 2
        assert SessionManager.get_rating_version() == rver_before + 1
        assert SessionManager.get_notes_version() == nver_before + 1
        assert SessionManager.get_active_slot_token() != old_token
        assert len(spy.sentinel_events) == 1
        assert spy.sentinel_events[0].outcome == "MISS"
        assert len(spy.remediation_events) == 1
        assert spy.remediation_events[0].new_state == "REMEDIATION"

        telemetry_logs = list((tmp_path / "sentinel_telemetry").glob("*_sentinel_log.tsv"))
        assert len(telemetry_logs) == 1

        reloaded_profile = store.load("alice")
        assert reloaded_profile.arcade.demotion_steps == 1
        assert reloaded_profile.calibration.fsm_state == "REMEDIATION"


def test_seam4_autoplay_commit_evaluates_active_probe_without_contaminating_records(tmp_path):
    from components.qc_viewer import try_autoplay_advance_if_due

    with _session_state_ctx():
        SessionManager.set_current_page(2)
        SessionManager.set_autoplay_enabled(True)
        SessionManager.set_autoplay_duration(2)
        SessionManager.set_autoplay_start_time(time.time() - 10.0)
        controller, probe, _ = _mount_active_probe(tmp_path)
        controller.record_probe_draft("FS_preproc_workflow", final_qc="FAIL", ratings={"Motion": "FAIL"})
        rver_before = SessionManager.get_rating_version()

        with patch("components.qc_viewer.request_navigation_rerun"):
            try_autoplay_advance_if_due(
                participant_id=probe.presentation_alias,
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                qc_tasks=["FS_preproc_workflow"],
                total_participants=3,
                qc_cohort=_make_cohort(),
                out_dir=str(tmp_path),
            )

        assert SessionManager.get_qc_records() == []
        assert SessionManager.get_active_sentinel_probe() is None
        assert SessionManager.get_current_page() == 2
        assert SessionManager.get_rating_version() == rver_before + 1


def test_seam4_real_scan_commit_awards_coins_and_persists_profile(tmp_path):
    from components.qc_viewer import _rating_widget_key, _trigger_next_page

    spy = _SpySentinelPlugin()
    host = GamificationHost(spy)

    with _session_state_ctx() as state:
        SessionManager.set_rater_id("alice")
        SessionManager.set_gamification_runtime(host)
        SessionManager.set_gamification_plugin_id(spy.metadata.plugin_id)
        SessionManager.set_current_page(1)
        SessionManager.set_page_confirmed(True)

        store = RaterProfileStore.for_output_dir(tmp_path)
        SessionManager.set_gamification_profile(store.load("alice"))
        rver = SessionManager.get_rating_version()
        state[_rating_widget_key("FS_surface_workflow", rver)] = "PASS"

        ok = _trigger_next_page(
            2,
            participant_id="sub-CMH0001",
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_surface_workflow"],
            page_dwell_ms=4000,
            trigger_rerun=False,
            out_dir=str(tmp_path),
        )

        assert ok is True
        persisted = store.load("alice")
        assert persisted.arcade.coins == 25
        assert persisted.total_real_scans_rated == 1


# ---------------------------------------------------------------------------
# 6. Seam 5: create_checkpoint skips probe draft
# ---------------------------------------------------------------------------


def test_seam5_create_checkpoint_skips_probe_draft_and_snapshots_real_records_only(tmp_path):
    from components.qc_viewer import _rating_widget_key, _trigger_create_checkpoint

    with _session_state_ctx() as state:
        SessionManager.set_rater_id("alice")
        SessionManager.add_qc_record(
            QCRecord(
                participant_id="sub-CMH0001",
                session_id="ses-01",
                qc_task="FS_preproc_workflow",
                pipeline="fsqc",
                rater_id="alice",
                final_qc="PASS",
            )
        )
        _, probe, _ = _mount_active_probe(tmp_path)
        rver = SessionManager.get_rating_version()
        state[_rating_widget_key("FS_preproc_workflow", rver)] = "FAIL"

        _trigger_create_checkpoint(
            participant_id=probe.presentation_alias,
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_preproc_workflow"],
            out_dir=str(tmp_path),
        )

        checkpoints = list((tmp_path / "checkpoints").glob("*.tsv"))
        assert len(checkpoints) == 1
        df = pd.read_csv(checkpoints[0], sep="\t", dtype=str)
        assert list(df["participant_id"]) == ["sub-CMH0001"]
        assert probe.presentation_alias not in set(df["participant_id"])
        assert len(df.columns) == 15


# ---------------------------------------------------------------------------
# 7. Seam 6: Layer-4 defense-in-depth firewall (SessionManager & export)
# ---------------------------------------------------------------------------


def test_seam6_session_manager_add_qc_record_rejects_sentinel_records():
    with _session_state_ctx():
        sentinel_attempt = SentinelAttemptRecord(
            attempt_id="att_1",
            slot_token="tok_1",
            sentinel_id="sent_motion_01",
            rater_id="alice",
            qc_session_id="sess01",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            expected_final_qc="FAIL",
            outcome="MISS",
        )
        tagged_obj = SimpleNamespace(participant_id="sub-FAKE", session_id="ses-01", pipeline="fsqc", qc_task="t", is_sentinel=True)
        real_rec = QCRecord(
            participant_id="sub-CMH0001",
            session_id="ses-01",
            qc_task="FS_preproc_workflow",
            pipeline="fsqc",
            rater_id="alice",
            final_qc="PASS",
        )

        SessionManager.add_qc_record(sentinel_attempt)
        SessionManager.add_qc_record({"participant_id": "sub-FAKE", "is_sentinel": True})
        SessionManager.add_qc_record(tagged_obj)
        SessionManager.add_qc_record(real_rec)

        stored = SessionManager.get_qc_records()
        assert len(stored) == 1
        assert stored[0].participant_id == "sub-CMH0001"


def test_seam6_export_dataframe_filters_sentinels_and_keeps_15_columns():
    real_rec = QCRecord(
        participant_id="sub-CMH0001",
        session_id="ses-01",
        qc_task="FS_preproc_workflow",
        pipeline="fsqc",
        rater_id="alice",
        final_qc="PASS",
    )
    sentinel_attempt = SentinelAttemptRecord(
        attempt_id="att_2",
        slot_token="tok_2",
        sentinel_id="sent_motion_01",
        rater_id="alice",
        qc_session_id="sess01",
        pipeline="fsqc",
        qc_task="FS_preproc_workflow",
        expected_final_qc="FAIL",
        outcome="EXACT_PASS",
    )
    df = build_qc_results_dataframe([real_rec, sentinel_attempt, {"participant_id": "sub-FAKE", "is_sentinel": True}])

    assert len(df) == 1
    assert list(df["participant_id"]) == ["sub-CMH0001"]
    assert len(df.columns) == 15


# ---------------------------------------------------------------------------
# 8. NiiVue stealth support
# ---------------------------------------------------------------------------


def test_niivue_stealth_uses_opaque_slot_token_and_virtual_filename():
    cfg = NiivueViewerConfig("multiplanar", "cool", False, False, True, True, False)
    mri_data = {
        "base_mri_image_bytes": b"nifti_bytes",
        "base_mri_image_path": Path("/secret/sent_motion_01_sub-SECRET99.nii.gz"),
    }

    kwargs = NiivueViewerManager.build_viewer_kwargs(
        mri_data,
        cfg,
        participant_id="sub-SECRET99",
        session_id="ses-01",
        task_suffix="FS_volume_workflow",
        slot_token="opaque_tok_99",
        filename_override="sub-CMH8942_base.nii.gz",
    )

    assert kwargs["filename"] == "sub-CMH8942_base.nii.gz"
    assert "opaque_tok_99" in kwargs["key"]
    assert "sub-SECRET99" not in kwargs["key"]
    assert "sent_motion_01" not in kwargs["filename"]


# ---------------------------------------------------------------------------
# 9. Resume durability (landing_page.py)
# ---------------------------------------------------------------------------


def test_resume_import_hydrates_engine_and_reconciles_profile_from_sentinel_log(tmp_path):
    from views.landing_page import _reconcile_sentinel_telemetry_on_resume

    writer = SentinelTelemetryWriter(tmp_path, rater_id="alice", pipeline="fsqc", qc_task="FS_preproc_workflow", qc_session_id="prev_sess")
    writer.append_attempt(
        SentinelAttemptRecord(
            attempt_id="att_miss_1",
            slot_token="tok_prev",
            sentinel_id="sent_motion_01",
            rater_id="alice",
            qc_session_id="prev_sess",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            difficulty="obvious",
            expected_final_qc="FAIL",
            submitted_final_qc="PASS",
            points_delta=-85,
            debt_delta=3.5,
            coins_delta=-70,
            score_after=-85,
            debt_after=3.5,
            effective_debt_after=4.35,
            outcome="MISS",
            fsm_state_before="CALIBRATED",
            fsm_state_after="REMEDIATION",
            demotion_steps_delta=1,
            demotion_steps_after=1,
            active_arcade_tier_after=1,
        )
    )

    store = RaterProfileStore.for_output_dir(tmp_path)
    fresh_profile = RaterProfile(rater_id="alice", rater_id_display="Alice")
    fresh_profile.arcade.max_unlocked_tier = 2
    fresh_profile.arcade.demotion_steps = 0
    store.save(fresh_profile)

    with _session_state_ctx():
        SessionManager.set_rater_id("alice")
        manifest = _make_manifest(tmp_path)
        engine = SentinelEngine(manifest, rater_id="alice", qc_session_id="new_sess", pipeline="fsqc")
        SessionManager.set_sentinel_state({"manifest": manifest, "engine": engine})

        hydrated = _reconcile_sentinel_telemetry_on_resume(tmp_path, rater_id="alice", qc_pipeline="fsqc")

        assert hydrated is not None
        assert engine.remediation_debt == pytest.approx(3.5)
        assert engine.fsm_state == "REMEDIATION"
        assert engine.demotion_steps == 1
        reconciled_profile = store.load("alice")
        assert reconciled_profile.calibration.remediation_debt == pytest.approx(3.5)
        assert reconciled_profile.arcade.demotion_steps == 1


# ---------------------------------------------------------------------------
# 10. Walkie-Talkie & Core Voice Notes routing + staleness protection
# ---------------------------------------------------------------------------


def test_walkie_talkie_routes_real_audio_to_voice_notes_and_manifest(tmp_path):
    from components.qc_viewer import handle_voice_note_blob

    wav_b64 = base64.b64encode(_make_wav_bytes()).decode("ascii")
    with _session_state_ctx():
        SessionManager.set_rater_id("alice")
        SessionManager.set_qc_session_id("sess01")
        SessionManager.set_runtime_out_dir(str(tmp_path))
        SessionManager.set_active_real_slot_context(
            participant_id="sub-CMH0001",
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_task="FS_preproc_workflow",
        )
        token = SessionManager.get_active_slot_token(1)
        result = handle_voice_note_blob({"slot_token": token, "audio_b64": wav_b64, "mime_type": "audio/wav"})

        assert result is not None
        assert result.is_sentinel is False
        assert result.audio_path is not None and result.audio_path.is_file()
        assert (tmp_path / "voice_notes") in result.audio_path.parents
        assert not (tmp_path / "sentinel_telemetry").exists()
        assert len(read_voice_manifest(tmp_path / "voice_notes" / "voice_manifest.jsonl")) == 1


def test_walkie_talkie_segregates_sentinel_audio_from_real_voice_notes(tmp_path):
    from components.qc_viewer import handle_voice_note_blob

    wav_b64 = base64.b64encode(_make_wav_bytes()).decode("ascii")
    with _session_state_ctx() as state:
        _, probe, _ = _mount_active_probe(tmp_path)
        result = handle_voice_note_blob({"slot_token": probe.slot_token, "audio_b64": wav_b64, "mime_type": "audio/wav"})

        assert result is not None
        assert result.is_sentinel is True
        assert result.audio_path is not None and result.audio_path.is_file()
        assert (tmp_path / "sentinel_telemetry" / "voice_notes") in result.audio_path.parents
        assert not (tmp_path / "voice_notes").exists()
        draft = state["_sentinel_state"]["draft"]["FS_preproc_workflow"]
        assert draft["voice_note_attached"] is True
        assert draft["voice_note_relpath"] is not None


def test_walkie_talkie_stale_slot_token_rejected_and_async_transcript_patches_history_only(tmp_path):
    from components.qc_viewer import _notes_widget_key, handle_voice_note_blob, poll_pending_voice_transcriptions

    wav_b64 = base64.b64encode(_make_wav_bytes()).decode("ascii")
    with _session_state_ctx() as state:
        SessionManager.set_rater_id("alice")
        SessionManager.set_qc_session_id("sess01")
        SessionManager.set_runtime_out_dir(str(tmp_path))
        SessionManager.set_current_page(1)
        SessionManager.add_qc_record(
            QCRecord(
                participant_id="sub-CMH0001",
                session_id="ses-01",
                qc_task="FS_preproc_workflow",
                pipeline="fsqc",
                rater_id="alice",
                final_qc="FAIL",
                notes="",
            )
        )
        SessionManager.set_active_real_slot_context(
            participant_id="sub-CMH0001",
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_task="FS_preproc_workflow",
        )
        token_page_1 = SessionManager.get_active_slot_token(1)

        # Stale token rejected cleanly
        assert handle_voice_note_blob({"slot_token": "wrong_stale_tok", "audio_b64": wav_b64}) is None

        # Valid recording on page 1 submitted to async STT backend
        pending_mgr = PendingTranscriptionManager()
        SessionManager.set_pending_transcription_manager(pending_mgr)
        stub_backend = _StubSTTBackend("Motion ghosting in anterior slices")
        res = handle_voice_note_blob(
            {"slot_token": token_page_1, "audio_b64": wav_b64, "mime_type": "audio/wav"},
            backend=stub_backend,
            pending_manager=pending_mgr,
        )
        assert res is not None

        # Navigate to page 2 BEFORE polling completed background transcription
        SessionManager.set_current_page(2)
        nver_page_2 = SessionManager.get_notes_version()
        state[_notes_widget_key("FS_preproc_workflow", nver_page_2)] = "Page 2 clean note"
        assert pending_mgr.wait_all(timeout=3.0) is True

        poll_pending_voice_transcriptions(qc_task="FS_preproc_workflow", pending_manager=pending_mgr)

        # Active page 2 note untouched; historical page 1 QCRecord patched!
        assert state[_notes_widget_key("FS_preproc_workflow", nver_page_2)] == "Page 2 clean note"
        rec_p1 = SessionManager.get_qc_record_for_participant("sub-CMH0001", "ses-01", "FS_preproc_workflow")
        assert rec_p1 is not None
        assert "Motion ghosting in anterior slices" in (rec_p1.notes or "")


def test_core_voice_note_fallback_renders_and_routes_when_enabled(tmp_path):
    from components.qc_viewer import _render_task_core_voice_note

    wav_bytes = _make_wav_bytes()
    uploaded_stub = SimpleNamespace(getvalue=lambda: wav_bytes, type="audio/wav")
    st_stub = SimpleNamespace(audio_input=lambda *a, **kw: uploaded_stub, session_state={})

    with _session_state_ctx():
        SessionManager.set_rater_id("alice")
        SessionManager.set_qc_session_id("sess01")
        SessionManager.set_runtime_out_dir(str(tmp_path))
        SessionManager.set_voice_notes_enabled(True)

        result = _render_task_core_voice_note(
            participant_id="sub-CMH0001",
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            nver=0,
            out_dir=str(tmp_path),
            st_module=st_stub,
        )

        assert result is not None
        assert result.is_sentinel is False
        assert result.audio_path is not None and result.audio_path.is_file()


# ---------------------------------------------------------------------------
# 11. Loop 1 Sentinel Blindness & Final-Scan Debrief Regressions
# ---------------------------------------------------------------------------


def test_pagination_header_blinded_during_active_probe_never_renders_page_2_of_1(tmp_path):
    from components import qc_viewer

    written: list[str] = []
    with _session_state_ctx():
        # Classic non-sentinel session renders standard "Page X of Y"
        with patch.object(qc_viewer.st, "write", side_effect=lambda msg: written.append(str(msg))):
            qc_viewer._display_qc_pagination_header(1, 3)
        assert written[-1] == "**Page 1 of 3**"

        # Active Sentinel probe on single-subject session (current_page=2 > total_participants=1)
        SessionManager.add_qc_record(
            QCRecord(
                participant_id="sub-CMH0001",
                session_id="ses-01",
                qc_task="FS_preproc_workflow",
                pipeline="fsqc",
                rater_id="alice",
                final_qc="PASS",
            )
        )
        _mount_active_probe(tmp_path)
        with patch.object(qc_viewer.st, "write", side_effect=lambda msg: written.append(str(msg))):
            qc_viewer._display_qc_pagination_header(2, 1)
        assert "Page 2 of 1" not in written[-1]
        assert written[-1] == "**Reviewed: 1 / 1**"


def test_prepare_sanitized_probe_assets_inherits_session_montage_grid(tmp_path):
    from sentinel.sanitizer import prepare_sanitized_probe_assets

    paths: list[str] = []
    for idx in range(4):
        p = tmp_path / f"surf_{idx}.png"
        Image.new("RGB", (200, 150), color=(30 + idx * 10, 60, 90)).save(p)
        paths.append(str(p))

    item = SentinelItem(
        sentinel_id="sent_surf_grid",
        pipeline="fsqc",
        qc_task="FS_surface_workflow",
        difficulty="obvious",
        assets=SentinelAssets(montage_paths=paths),
        ground_truth=SentinelGroundTruth(expected_final_qc="FAIL"),
    )

    with _session_state_ctx():
        # Default SessionManager grid is 1x4 -> horizontal strip (width >> height)
        SessionManager.set_montage_max_rows(1)
        SessionManager.set_montage_max_cols(4)
        san_1x4 = prepare_sanitized_probe_assets(item, "sub-ED73", asset_root=tmp_path)
        img_1x4 = san_1x4["montage_data"]["montage"]["content"]
        assert img_1x4.size == (4 * 200 + 50, 150 + 20)

        # Custom SessionManager 2x2 grid -> 2x2 layout
        SessionManager.set_montage_max_rows(2)
        SessionManager.set_montage_max_cols(2)
        san_2x2 = prepare_sanitized_probe_assets(item, "sub-ED73", asset_root=tmp_path)
        img_2x2 = san_2x2["montage_data"]["montage"]["content"]
        assert img_2x2.size == (2 * 200 + 30, 2 * 150 + 30)


def test_congratulations_page_renders_last_sentinel_debrief_card_on_final_scan_miss(tmp_path):
    from views import congratulations_page

    manifest = _make_manifest(tmp_path)
    sentinel_item = manifest.sentinels[0]
    attempt = SentinelAttemptRecord(
        attempt_id="att_final_miss",
        slot_token="tok_final",
        sentinel_id=sentinel_item.sentinel_id,
        rater_id="alice",
        qc_session_id="sess01",
        pipeline="fsqc",
        qc_task="FS_preproc_workflow",
        difficulty="obvious",
        expected_final_qc="FAIL",
        submitted_final_qc="PASS",
        points_delta=-85,
        coins_delta=-70,
        score_after=-85,
        outcome="MISS",
        fsm_state_after="WATCH",
    )

    mock_st = MagicMock()
    mock_st.session_state = {}
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False

    with (
        patch.object(congratulations_page, "st", mock_st),
        patch("managers.session_manager.st", mock_st),
    ):
        SessionManager.init_session_state()
        SessionManager.set_rater_id("alice")
        profile = RaterProfile(rater_id="alice")
        profile.calibration.total_sentinels_seen = 1
        SessionManager.set_gamification_profile(profile)
        mock_st.session_state["_sentinel_last_feedback"] = {
            "attempt": attempt,
            "sentinel": sentinel_item,
            "toast_message": None,
        }

        congratulations_page.show_congratulations_page(
            qc_task="FS_preproc_workflow",
            out_dir=str(tmp_path),
            total_participants=1,
            drop_duplicates=True,
            cohort_complete=True,
            qc_tasks=["FS_preproc_workflow"],
            qc_pipeline="fsqc",
        )

    subheaders = [call.args[0] for call in mock_st.subheader.call_args_list if call.args]
    assert any("Last Calibration Check Debrief" in h for h in subheaders)
    error_msgs = [call.args[0] for call in mock_st.error.call_args_list if call.args]
    assert any("Missed Defect" in m and "Gold standard: `FAIL`" in m for m in error_msgs)
    markdown_msgs = [call.args[0] for call in mock_st.markdown.call_args_list if call.args]
    assert any("Motion ghosting missed" in m for m in markdown_msgs)


def test_congratulations_page_renders_last_sentinel_debrief_card_on_final_scan_pass(tmp_path):
    from views import congratulations_page

    mock_st = MagicMock()
    mock_st.session_state = {}
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False

    with (
        patch.object(congratulations_page, "st", mock_st),
        patch("managers.session_manager.st", mock_st),
    ):
        SessionManager.init_session_state()
        SessionManager.set_rater_id("alice")
        profile = RaterProfile(rater_id="alice")
        profile.calibration.total_sentinels_seen = 1
        profile.calibration.total_sentinels_passed = 1
        SessionManager.set_gamification_profile(profile)
        SessionManager.set_sentinel_pending_toast("Calibration Check Passed! +25 pts · +50 coins")

        congratulations_page.show_congratulations_page(
            qc_task="FS_preproc_workflow",
            out_dir=str(tmp_path),
            total_participants=1,
            drop_duplicates=True,
            cohort_complete=True,
            qc_tasks=["FS_preproc_workflow"],
            qc_pipeline="fsqc",
        )

    subheaders = [call.args[0] for call in mock_st.subheader.call_args_list if call.args]
    assert any("Last Calibration Check Debrief" in h for h in subheaders)
    success_msgs = [call.args[0] for call in mock_st.success.call_args_list if call.args]
    assert any("Calibration Check Passed!" in m for m in success_msgs)


def test_congratulations_page_omits_sentinel_debrief_when_no_sentinels_seen(tmp_path):
    from views import congratulations_page

    mock_st = MagicMock()
    mock_st.session_state = {}
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False

    with (
        patch.object(congratulations_page, "st", mock_st),
        patch("managers.session_manager.st", mock_st),
    ):
        SessionManager.init_session_state()
        SessionManager.set_rater_id("alice")
        profile = RaterProfile(rater_id="alice")
        profile.calibration.total_sentinels_seen = 0
        SessionManager.set_gamification_profile(profile)
        mock_st.session_state["_sentinel_last_feedback"] = {"toast_message": "Stale toast"}

        congratulations_page.show_congratulations_page(
            qc_task="FS_preproc_workflow",
            out_dir=str(tmp_path),
            total_participants=1,
            drop_duplicates=True,
            cohort_complete=True,
            qc_tasks=["FS_preproc_workflow"],
            qc_pipeline="fsqc",
        )

    subheaders = [call.args[0] for call in mock_st.subheader.call_args_list if call.args]
    assert not any("Last Calibration Check Debrief" in h for h in subheaders)


# ---------------------------------------------------------------------------
# 12. Loop 3 Regressions: Keyboard Z Undo on Sentinel Probes & Final-Scan Modal
# ---------------------------------------------------------------------------


def test_keyboard_z_undoes_last_cortex_range_shot_on_active_sentinel_probe(tmp_path):
    from components import qc_viewer
    from gamification.actions import FlagRegionAction
    from gamification.plugins.cortex_range import CortexRangePlugin
    from input.dispatcher import HotkeyDispatcher
    from input.keymap import InputMode

    plugin = CortexRangePlugin()
    host = GamificationHost(plugin)
    facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]

    with _session_state_ctx() as state:
        SessionManager.set_gamification_runtime(host)
        SessionManager.set_gamification_plugin_id("cortex_range")
        _, probe, _ = _mount_active_probe(tmp_path, host=host)
        state["_qc_rating_cfg_by_task"] = {
            "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
        }
        common_kw = dict(
            participant_id=probe.presentation_alias,
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_preproc_workflow"],
            current_page=2,
            total_participants=3,
            qc_cohort=_make_cohort(),
            out_dir=str(tmp_path),
        )

        for idx, target in enumerate(("Motion", "Ringing"), start=1):
            shot = FlagRegionAction(
                action_id=f"probe_shot_{idx}",
                page_token=probe.slot_token,
                qc_task="FS_preproc_workflow",
                target_id=target,
                rating="FAIL",
                weapon_class="rifle",
            )
            assert qc_viewer.apply_plugin_action(shot, **common_kw) is True

        dispatcher = HotkeyDispatcher(handlers=qc_viewer.build_hotkey_action_handlers(**common_kw), gamification_keys_enabled=True)

        def _z_ev(seq: int) -> dict:
            return {
                "seq": seq,
                "page_token": probe.slot_token,
                "action": "undo_last_action",
                "combo": "Z",
                "input_mode": InputMode.GAMIFICATION_MODE,
                "client_ts_ms": 1000 + seq * 100,
                "page_dwell_ms": 1500,
            }

        # First Z reverts Ringing inside probe draft while preserving Motion and zero qc_records pollution
        assert dispatcher.dispatch(_z_ev(1), expected_page_token=probe.slot_token, active_game_id="cortex_range").handled is True
        draft = state["_sentinel_state"]["draft"]["FS_preproc_workflow"]
        assert draft["ratings"]["Ringing"] == "PASS" and draft["ratings"]["Motion"] == "FAIL"
        assert draft["final_qc"] == "FAIL" and SessionManager.get_qc_records() == []
        assert len(plugin.state.shot_history) == 1

        # Second Z reverts Motion -> clears probe draft rating cleanly & restores unconfirmed state
        assert dispatcher.dispatch(_z_ev(2), expected_page_token=probe.slot_token, active_game_id="cortex_range").handled is True
        draft_after = state["_sentinel_state"]["draft"]["FS_preproc_workflow"]
        assert draft_after["final_qc"] is None and draft_after["ratings"] == {}
        assert SessionManager.is_page_confirmed() is False and SessionManager.get_qc_records() == []


def test_keyboard_z_fallback_undo_reverts_active_sentinel_probe_without_plugin_undo_method(tmp_path):
    from components import qc_viewer
    from gamification.actions import FlagRegionAction
    from input.dispatcher import HotkeyDispatcher
    from input.keymap import InputMode

    host = GamificationHost(_SpySentinelPlugin())
    facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]

    with _session_state_ctx() as state:
        SessionManager.set_gamification_runtime(host)
        SessionManager.set_gamification_plugin_id("neuro_runner")
        _, probe, _ = _mount_active_probe(tmp_path, host=host)
        state["_qc_rating_cfg_by_task"] = {
            "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
        }

        qc_viewer.apply_plugin_action(
            FlagRegionAction(
                action_id="probe_fb_shot_1",
                page_token=probe.slot_token,
                qc_task="FS_preproc_workflow",
                target_id="Motion",
                rating="FAIL",
            ),
            participant_id=probe.presentation_alias,
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_preproc_workflow"],
            current_page=2,
            total_participants=3,
            qc_cohort=_make_cohort(),
        )
        assert state["_sentinel_state"]["draft"]["FS_preproc_workflow"]["final_qc"] == "FAIL"

        dispatcher = HotkeyDispatcher(
            handlers=qc_viewer.build_hotkey_action_handlers(
                participant_id=probe.presentation_alias,
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_preproc_workflow"],
                current_page=2,
                total_participants=3,
                qc_cohort=_make_cohort(),
                out_dir=str(tmp_path),
            ),
            gamification_keys_enabled=True,
        )
        res = dispatcher.dispatch(
            {
                "seq": 1,
                "page_token": probe.slot_token,
                "action": "undo_last_action",
                "combo": "Z",
                "input_mode": InputMode.GAMIFICATION_MODE,
                "client_ts_ms": 1000,
                "page_dwell_ms": 1500,
            },
            expected_page_token=probe.slot_token,
            active_game_id="neuro_runner",
        )
        assert res.handled is True
        draft = state["_sentinel_state"]["draft"]["FS_preproc_workflow"]
        assert draft["final_qc"] is None
        assert draft["ratings"] == {}
        assert SessionManager.is_page_confirmed() is False
        assert SessionManager.get_qc_records() == []


def test_congratulations_page_debrief_button_opens_full_teaching_dialog_and_clears_auto_popup(tmp_path):
    from views import congratulations_page

    manifest = _make_manifest(tmp_path)
    sentinel_item = manifest.sentinels[0]
    attempt = SentinelAttemptRecord(
        attempt_id="att_final_modal",
        slot_token="tok_final_modal",
        sentinel_id=sentinel_item.sentinel_id,
        rater_id="alice",
        qc_session_id="sess01",
        pipeline="fsqc",
        qc_task="FS_preproc_workflow",
        difficulty="obvious",
        expected_final_qc="FAIL",
        submitted_final_qc="PASS",
        points_delta=-85,
        coins_delta=-70,
        score_after=-85,
        outcome="MISS",
        fsm_state_after="WATCH",
    )

    mock_st = MagicMock()
    mock_st.session_state = {}
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.button.return_value = False

    with (
        patch.object(congratulations_page, "st", mock_st),
        patch("managers.session_manager.st", mock_st),
        patch.object(congratulations_page, "render_teaching_dialog") as mock_dialog,
    ):
        SessionManager.init_session_state()
        SessionManager.set_rater_id("alice")
        profile = RaterProfile(rater_id="alice")
        profile.calibration.total_sentinels_seen = 1
        SessionManager.set_gamification_profile(profile)
        SessionManager.set_sentinel_state({"manifest": manifest, "asset_root": str(tmp_path)})
        SessionManager.set_sentinel_pending_teaching({"attempt": attempt, "sentinel": sentinel_item})

        # First render: preserves teaching data in _sentinel_last_feedback, clears auto-popup key, does not auto-open
        congratulations_page.show_congratulations_page(
            qc_task="FS_preproc_workflow",
            out_dir=str(tmp_path),
            total_participants=1,
            drop_duplicates=True,
            cohort_complete=True,
            qc_tasks=["FS_preproc_workflow"],
            qc_pipeline="fsqc",
        )
        assert SessionManager.get_sentinel_pending_teaching() is None
        assert mock_st.session_state["_sentinel_last_feedback"]["attempt"] is attempt
        assert mock_st.session_state["_sentinel_last_feedback"]["sentinel"] is sentinel_item
        mock_dialog.assert_not_called()

        # Second render: clicking the debrief button invokes render_teaching_dialog with preserved payload
        mock_st.button.side_effect = lambda label, *a, **kw: "View Full Calibration Debrief" in str(label)
        congratulations_page.show_congratulations_page(
            qc_task="FS_preproc_workflow",
            out_dir=str(tmp_path),
            total_participants=1,
            drop_duplicates=True,
            cohort_complete=True,
            qc_tasks=["FS_preproc_workflow"],
            qc_pipeline="fsqc",
        )
        mock_dialog.assert_called_once()
        assert mock_dialog.call_args.args == (attempt, sentinel_item, manifest)
        assert mock_dialog.call_args.kwargs["asset_root"] == str(tmp_path)
