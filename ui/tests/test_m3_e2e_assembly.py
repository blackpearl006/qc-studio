"""Concise single-logic tests verifying M3 end-to-end assembly and registry glue."""

from __future__ import annotations

import base64
import inspect
import io
import json
import wave
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import streamlit as st

import app as app_module
from components import qc_viewer
from gamification.host import GamificationHost
from gamification.plugins import (
    CortexRangePlugin,
    CortexReconPlugin,
    NeuroRunnerPlugin,
    NullGamificationPlugin,
    SynapseDeckPlugin,
)
from gamification.plugins.cortex_range_renderer import reset_cortex_range_component_cache
from gamification.protocol import GamificationPlugin
from gamification.registry import BUILTIN_PLUGIN_IDS, PluginRegistry
from gamification.voice_notes import VoiceNoteRouter, read_voice_manifest
from managers.session_manager import SessionManager
from models import RaterProfile, SentinelManifest
from sentinel.engine import SentinelEngine
from sentinel.sanitizer import prepare_sanitized_probe_assets
from sentinel.stream_controller import ReviewStreamController
from sentinel.telemetry import SentinelTelemetryWriter
from views import arcade_page, landing_page

pytestmark = pytest.mark.integration

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEMO_MANIFEST_PATH = _REPO_ROOT / "sample_data" / "demo_sentinel_manifest.json"


def _ctx_mock() -> MagicMock:
    m = MagicMock()
    m.__enter__ = MagicMock(return_value=m)
    m.__exit__ = MagicMock(return_value=False)
    return m


def _columns_side_effect(spec, **_kwargs):
    n = spec if isinstance(spec, int) else len(spec)
    return tuple(_ctx_mock() for _ in range(n))


def _make_wav_b64(duration_sec: float = 0.2, sample_rate: int = 16000) -> str:
    buf = io.BytesIO()
    n_frames = max(1, int(duration_sec * sample_rate))
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x01" * n_frames)
    return base64.b64encode(buf.getvalue()).decode("ascii")


@contextmanager
def _session_state_ctx(initial: dict | None = None):
    state = dict(initial or {})
    with patch.object(st, "session_state", state):
        SessionManager.init_session_state()
        yield state


# ---------------------------------------------------------------------------
# 1. Registry & built-in plugin exports
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("plugin_id", "expected_cls"),
    [
        ("none", NullGamificationPlugin),
        ("cortex_range", CortexRangePlugin),
        ("neuro_runner", NeuroRunnerPlugin),
        ("synapse_deck", SynapseDeckPlugin),
        ("cortex_recon", CortexReconPlugin),
    ],
)
def test_registry_resolves_all_five_builtin_plugins(plugin_id: str, expected_cls: type):
    registry = PluginRegistry()
    plugin = registry.load(plugin_id)

    assert isinstance(plugin, expected_cls)
    assert isinstance(plugin, GamificationPlugin)
    assert plugin.metadata.plugin_id == plugin_id
    assert plugin_id in registry.list_available()


def test_registry_picker_order_matches_expected_builtins():
    registry = PluginRegistry()
    picker_options = registry.list_picker_options()

    assert tuple(picker_options[: len(BUILTIN_PLUGIN_IDS)]) == (
        "none",
        "cortex_range",
        "neuro_runner",
        "synapse_deck",
        "cortex_recon",
    )


# ---------------------------------------------------------------------------
# 2. Demo Sentinel Manifest validation & asset existence
# ---------------------------------------------------------------------------


def test_demo_sentinel_manifest_validates_and_all_asset_paths_exist_on_disk():
    assert _DEMO_MANIFEST_PATH.is_file(), f"Missing demo manifest at {_DEMO_MANIFEST_PATH}"
    manifest = SentinelManifest.model_validate_json(_DEMO_MANIFEST_PATH.read_text(encoding="utf-8"))
    asset_root = _DEMO_MANIFEST_PATH.parent

    covered_tasks = {item.qc_task for item in manifest.sentinels}
    assert {"FS_preproc_workflow", "FS_surface_workflow", "FS_volume_workflow"} <= covered_tasks

    all_items = list(manifest.sentinels)
    for bundle in manifest.bundles:
        all_items.extend(bundle.items_by_task.values())

    referenced_paths: list[str] = []
    for item in all_items:
        if item.assets.base_mri_image_path:
            referenced_paths.append(item.assets.base_mri_image_path)
        if item.assets.overlay_mri_image_path:
            referenced_paths.append(item.assets.overlay_mri_image_path)
        referenced_paths.extend(item.assets.montage_paths)
        if item.assets.annotated_evidence_image_path:
            referenced_paths.append(item.assets.annotated_evidence_image_path)
        if item.teaching.annotated_image_path:
            referenced_paths.append(item.teaching.annotated_image_path)
    for rule in manifest.rules:
        for anchor in rule.anchors:
            if anchor.snippet_image_path:
                referenced_paths.append(anchor.snippet_image_path)

    assert referenced_paths, "Demo manifest must reference real asset files."
    for rel_path in referenced_paths:
        resolved = (asset_root / rel_path).resolve()
        assert resolved.is_file(), f"Demo manifest asset missing on disk: {rel_path} ({resolved})"


def test_demo_sentinel_manifest_sanitizes_assets_across_all_three_workflows():
    manifest = SentinelManifest.model_validate_json(_DEMO_MANIFEST_PATH.read_text(encoding="utf-8"))
    asset_root = _DEMO_MANIFEST_PATH.parent

    for task_name in ("FS_preproc_workflow", "FS_surface_workflow", "FS_volume_workflow"):
        item = next(s for s in manifest.sentinels if s.qc_task == task_name)
        sanitized = prepare_sanitized_probe_assets(item, "sub-DEMO8842", asset_root=asset_root)
        assert sanitized["montage_data"], f"Expected sanitized montage data for {task_name}"


# ---------------------------------------------------------------------------
# 3. CortexRangePlugin voice_note_blob -> qc_viewer -> VoiceNoteRouter (Real & Sentinel)
# ---------------------------------------------------------------------------


def _run_viewer_with_cortex_range_voice_blob(
    tmp_path: Path,
    monkeypatch,
    *,
    is_sentinel: bool,
) -> tuple[CortexRangePlugin, dict]:
    reset_cortex_range_component_cache()
    plugin = CortexRangePlugin()
    host = GamificationHost(plugin)
    captured_ctx: dict = {}

    qc_json = tmp_path / "qc.json"
    qc_json.write_text(
        json.dumps(
            {
                "FS_preproc_workflow": {
                    "display_name": "FS Preproc",
                    "rating": {
                        "type": "multi",
                        "scale": ["PASS", "FAIL", "UNCERTAIN"],
                        "facets": ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"],
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    wav_b64 = _make_wav_b64()
    cohort = [{"participant_id": "sub-CMH0001", "session_id": "ses-01"}]

    with _session_state_ctx():
        SessionManager.set_rater_id("alice")
        SessionManager.set_qc_session_id("sess_m3")
        SessionManager.set_runtime_out_dir(str(tmp_path))
        SessionManager.set_gamification_runtime(host)
        SessionManager.set_gamification_plugin_id("cortex_range")
        SessionManager.set_gamification_panel_ratio(0.45)
        SessionManager.set_gamification_profile(RaterProfile(rater_id="alice", rater_id_display="Alice"))
        SessionManager.set_voice_notes_enabled(True)
        SessionManager.set_voice_note_router(VoiceNoteRouter(tmp_path))
        SessionManager.set_panel_selection({"niivue": False, "montage": False, "iqm": False})

        manifest = SentinelManifest.model_validate_json(_DEMO_MANIFEST_PATH.read_text(encoding="utf-8"))
        engine = SentinelEngine(manifest, rater_id="alice", qc_session_id="sess_m3", pipeline="fsqc")
        writer = SentinelTelemetryWriter(tmp_path, rater_id="alice", pipeline="fsqc", qc_task="FS_preproc_workflow", qc_session_id="sess_m3")
        controller = ReviewStreamController(
            engine,
            manifest,
            qc_cohort=cohort,
            out_dir=tmp_path,
            asset_root=_DEMO_MANIFEST_PATH.parent,
            gamification_host=host,
            telemetry_writer=writer,
        )

        if is_sentinel:
            probe = controller.maybe_inject_probe(["FS_preproc_workflow"], current_page=1, force=True)
            assert probe is not None
            SessionManager.set_sentinel_state(
                {
                    "manifest": manifest,
                    "asset_root": str(_DEMO_MANIFEST_PATH.parent),
                    "engine": engine,
                    "controller": controller,
                    "telemetry_writer": writer,
                    "active_probe": probe,
                    "draft": controller.draft,
                    "issued_aliases": list(controller.issued_aliases),
                }
            )
            expected_token = probe.slot_token
            display_pid = probe.presentation_alias
        else:
            SessionManager.set_sentinel_state(
                {
                    "manifest": manifest,
                    "asset_root": str(_DEMO_MANIFEST_PATH.parent),
                    "engine": engine,
                    "controller": controller,
                    "telemetry_writer": writer,
                    "active_probe": None,
                    "draft": {},
                    "issued_aliases": [],
                }
            )
            expected_token = SessionManager.get_active_slot_token(1)
            display_pid = "sub-CMH0001"

        emitted_voice = {
            "slot_token": expected_token,
            "audio_b64": wav_b64,
            "mime_type": "audio/wav",
            "sample_rate": 16000,
            "duration_sec": 0.2,
            "size_bytes": len(base64.b64decode(wav_b64)),
            "recorded_at_ms": 1700000002000,
        }
        fake_renderer = MagicMock(return_value={"plugin_action": None, "voice_note_blob": emitted_voice})
        fake_v2_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value=fake_renderer))))
        monkeypatch.setattr("gamification.plugins.cortex_range._import_streamlit", lambda st_module=None: fake_v2_st)

        orig_render_slot = plugin.render_slot

        def _spy_render_slot(ctx, container=None):
            if ctx.slot.value == "side_panel_right":
                captured_ctx["ctx"] = ctx
            return orig_render_slot(ctx, container=container)

        monkeypatch.setattr(plugin, "render_slot", _spy_render_slot)

        with (
            patch.object(qc_viewer, "_is_real_streamlit_widget", return_value=False),
            patch.object(st, "columns", side_effect=_columns_side_effect),
            patch.object(st, "expander", return_value=_ctx_mock()),
            patch.object(st, "markdown"),
            patch.object(st, "caption"),
            patch.object(st, "info"),
            patch.object(st, "success"),
            patch.object(st, "warning"),
            patch.object(st, "radio", return_value=None),
            patch.object(st, "button", return_value=False),
            patch.object(st, "text_area", return_value=""),
        ):
            qc_viewer.display_qc_viewers(
                dataset_dir=str(tmp_path),
                qc_config_path=str(qc_json),
                substitution_values={"participant_id": display_pid, "session_id": "ses-01"},
                participant_id=display_pid,
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                qc_tasks=["FS_preproc_workflow"],
                total_participants=1,
                qc_cohort=cohort,
            )

        captured_ctx["sentinel_draft"] = dict((SessionManager.get_sentinel_state() or {}).get("draft", {}))
        captured_ctx["expected_token"] = expected_token
        return plugin, captured_ctx


def test_cortex_range_voice_note_blob_flows_to_real_voice_notes_with_render_context_fields(tmp_path, monkeypatch):
    plugin, info = _run_viewer_with_cortex_range_voice_blob(tmp_path, monkeypatch, is_sentinel=False)

    ctx = info["ctx"]
    assert ctx.extra["slot_token"] == info["expected_token"]
    assert callable(ctx.extra["on_voice_note_blob"])
    assert callable(ctx.extra["voice_note_handler"])
    assert ctx.profile is not None and ctx.profile.rater_id == "alice"
    assert ctx.panel_ratio == pytest.approx(0.45)
    assert ctx.extra["sentinel_state"]["fsm_state"] == "CALIBRATED"
    assert "is_sentinel" not in ctx.extra["sentinel_state"]
    assert "active_probe" not in ctx.extra["sentinel_state"]

    real_manifest = tmp_path / "voice_notes" / "voice_manifest.jsonl"
    assert real_manifest.is_file()
    assert len(read_voice_manifest(real_manifest)) == 1
    assert not (tmp_path / "sentinel_telemetry" / "voice_notes").exists()
    assert plugin.state.voice_notes_recorded == 1


def test_cortex_range_voice_note_blob_segregates_sentinel_slot_cleanly(tmp_path, monkeypatch):
    plugin, info = _run_viewer_with_cortex_range_voice_blob(tmp_path, monkeypatch, is_sentinel=True)

    ctx = info["ctx"]
    assert ctx.extra["slot_token"] == info["expected_token"]
    assert "is_sentinel" not in ctx.extra["sentinel_state"]
    assert "active_probe" not in ctx.extra["sentinel_state"]

    sentinel_wavs = list((tmp_path / "sentinel_telemetry" / "voice_notes").rglob("*.wav"))
    assert len(sentinel_wavs) == 1
    assert not (tmp_path / "voice_notes").exists()
    assert info["sentinel_draft"]["FS_preproc_workflow"]["voice_note_attached"] is True
    assert plugin.state.voice_notes_recorded == 1


# ---------------------------------------------------------------------------
# 4. app.py -> real views.arcade_page.show_arcade_page kwarg compatibility
# ---------------------------------------------------------------------------


def test_app_invokes_real_show_arcade_page_with_valid_kwargs(tmp_path):
    sig = inspect.signature(arcade_page.show_arcade_page)
    captured_kwargs: dict = {}

    def _validated_stub(**kwargs):
        bound = sig.bind(**kwargs)
        bound.apply_defaults()
        captured_kwargs.update(kwargs)
        return RaterProfile(rater_id=kwargs.get("rater_id") or "rater")

    mock_st = MagicMock()
    mock_st.session_state = {"_arcade_only_mode": True}

    with (
        patch.object(app_module, "st", mock_st),
        patch("managers.session_manager.st", mock_st),
        patch.object(arcade_page, "show_arcade_page", side_effect=_validated_stub),
    ):
        SessionManager.init_session_state()
        SessionManager.set_rater_id("alice")
        SessionManager.set_gamification_plugin_id("cortex_range")
        SessionManager.set_gamification_policy("non_violent")
        SessionManager.set_gamification_view_mode("arcade")

        app_module.app(
            dataset_dir="",
            participant_id=None,
            session_id=None,
            qc_pipeline="fsqc",
            qc_task="FS_surface_workflow",
            qc_config_path="",
            out_dir=str(tmp_path),
            total_participants=0,
            drop_duplicates=True,
            participant_list="",
        )

    assert captured_kwargs == {
        "rater_id": "alice",
        "policy": "non_violent",
        "arcade_only": True,
        "out_dir": str(tmp_path),
        "qc_pipeline": "fsqc",
        "qc_task": "FS_surface_workflow",
    }


# ---------------------------------------------------------------------------
# 5. Landing page opt-in plugin picker
# ---------------------------------------------------------------------------


def test_landing_page_plugin_picker_lists_builtins_and_mounts_selected_plugin(tmp_path):
    qc_json = tmp_path / "qc.json"
    qc_json.write_text(json.dumps({"FS_preproc_workflow": {"display_name": "FS Preproc"}}), encoding="utf-8")

    mock_st = MagicMock()
    mock_st.session_state = {}
    mock_st.form.return_value = _ctx_mock()
    mock_st.columns.side_effect = _columns_side_effect
    mock_st.checkbox.return_value = False
    mock_st.selectbox.return_value = "m15"
    mock_st.text_input.return_value = "alice"
    mock_st.radio.return_value = "Beginner (<1 year experience)"
    mock_st.slider.return_value = 5
    mock_st.number_input.return_value = 1
    mock_st.file_uploader.return_value = None
    mock_st.form_submit_button.return_value = False
    mock_st.sidebar.button.return_value = False
    mock_st.sidebar.radio.side_effect = lambda *_a, **kw: kw["options"][kw.get("index", 0)]
    mock_st.sidebar.selectbox.return_value = "cortex_range"

    with (
        patch.object(landing_page, "st", mock_st),
        patch("managers.session_manager.st", mock_st),
        patch("managers.panel_layout_manager.st", mock_st),
        patch("gamification.plugins.cortex_range._import_streamlit", return_value=mock_st),
        patch.object(landing_page.pd, "read_csv", return_value=pd.DataFrame({"participant_id": ["sub-CMH0001"]})),
    ):
        SessionManager.init_session_state()
        landing_page.show_landing_page(
            qc_pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            out_dir=str(tmp_path),
            participant_list="participants.tsv",
            qc_config_path=str(qc_json),
        )

        picker_calls = [c for c in mock_st.sidebar.selectbox.call_args_list if c.kwargs.get("key") == "landing_page_gamification_plugin_select"]
        assert len(picker_calls) == 1
        assert picker_calls[0].kwargs["options"][:5] == [
            "none",
            "cortex_range",
            "neuro_runner",
            "synapse_deck",
            "cortex_recon",
        ]
        host = SessionManager.get_gamification_runtime()
        assert host is not None and host.is_active is True
        assert isinstance(host.plugin, CortexRangePlugin)
        assert SessionManager.get_gamification_plugin_id() == "cortex_range"
