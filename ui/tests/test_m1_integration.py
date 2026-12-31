"""Milestone 1 core integration tests for hotkeys, auto-crop, split layout, and gamification wiring."""

from __future__ import annotations

import json
import sys
import time
import types
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import streamlit as st

from constants import SESSION_KEYS
from gamification.actions import (
    CommitAndNavigateAction,
    FlagRegionAction,
    OpenReferenceRuleAction,
    SetBulkFacetsAction,
    SetRatingAction,
    UpdatePluginPrefAction,
)
from gamification.host import GamificationHost
from gamification.plugins.null_plugin import NullGamificationPlugin
from gamification.profile_store import RaterProfileStore
from gamification.protocol import BaseGamificationPlugin, PluginEffect, PluginMetadata, RenderContext, SlotId
from managers.session_manager import SessionManager
from models import (
    ArcadeProgression,
    CalibrationSummary,
    QCTask,
    RaterPreferences,
    RaterProfile,
    sanitize_rater_id,
)
from utils.export import build_qc_results_dataframe

pytestmark = pytest.mark.integration


class _SpyGamificationPlugin(BaseGamificationPlugin):
    """Test plugin claiming all 6 UI slots and recording every received event and render context."""

    _metadata = PluginMetadata(
        plugin_id="spy_fps",
        display_name="Spy FPS Plugin",
        version="0.1.0",
        supported_slots=(
            SlotId.LANDING_CONFIG,
            SlotId.SIDEBAR_COMPACT,
            SlotId.HUD_TOP,
            SlotId.SIDE_PANEL_RIGHT,
            SlotId.OVERLAY_MODAL,
            SlotId.SUMMARY_RECAP,
        ),
        supports_standalone_arcade=True,
        supports_non_violent_policy=True,
        default_panel_ratio=0.42,
    )

    def __init__(self) -> None:
        super().__init__()
        self.rendered_slots: list[RenderContext] = []
        self.events: list[object] = []

    def render_slot(self, ctx: RenderContext, container=None) -> PluginEffect:
        self.rendered_slots.append(ctx)
        return PluginEffect()

    def on_session_start(self, event):
        self.events.append(event)
        return None

    def on_item_loaded(self, event):
        self.events.append(event)
        return None

    def on_rating_submitted(self, event):
        self.events.append(event)
        return None

    def on_region_flagged(self, event):
        self.events.append(event)
        return None

    def on_rule_reference_requested(self, event):
        self.events.append(event)
        return None

    def on_note_edited(self, event):
        self.events.append(event)
        return None

    def on_navigation(self, event):
        self.events.append(event)
        return None

    def on_session_complete(self, event):
        self.events.append(event)
        return None


def _ctx_mock():
    m = MagicMock()
    m.__enter__ = MagicMock(return_value=m)
    m.__exit__ = MagicMock(return_value=False)
    return m


def _columns_side_effect(spec, **kwargs):
    n = spec if isinstance(spec, int) else len(spec)
    return tuple(_ctx_mock() for _ in range(n))


@contextmanager
def _session_state_ctx(initial: dict | None = None):
    state = dict(initial or {})
    with patch.object(st, "session_state", state):
        SessionManager.init_session_state()
        yield state


class TestM1CliFlagsAndArcadeOnly:
    """Verify M1 CLI flags, env defaults, JSON config parsing, and --arcade_only relaxation."""

    @pytest.fixture(autouse=True)
    def _stub_streamlit(self, monkeypatch):
        before = set(sys.modules)
        streamlit_stub = MagicMock()
        streamlit_stub.__path__ = []
        monkeypatch.setitem(sys.modules, "streamlit", streamlit_stub)
        monkeypatch.setitem(sys.modules, "streamlit.components", MagicMock())
        monkeypatch.setitem(sys.modules, "streamlit.components.v1", MagicMock())
        monkeypatch.delitem(sys.modules, "main", raising=False)
        yield
        for mod_name in list(sys.modules):
            if mod_name not in before:
                sys.modules.pop(mod_name, None)

    def test_parse_args_defaults_and_env_override(self, monkeypatch):
        monkeypatch.delenv("QC_STUDIO_GAMIFICATION", raising=False)
        from main import parse_args

        base_argv = [
            "--dataset_dir",
            "/data",
            "--participant_list",
            "/p.tsv",
            "--qc_pipeline",
            "fsqc",
            "--qc_task",
            "FS_surface_workflow",
            "--output_dir",
            "/out",
            "--qc_json",
            "qc.json",
        ]
        args = parse_args(base_argv)
        assert args.gamification == "none"
        assert args.gamification_config is None
        assert args.gamification_policy == "standard"
        assert args.gamification_profile_dir is None
        assert args.sentinel_config is None
        assert args.transcription_backend == "deferred"
        assert args.arcade_only is False

        monkeypatch.setenv("QC_STUDIO_GAMIFICATION", "cortex_range")
        args_env = parse_args(base_argv)
        assert args_env.gamification == "cortex_range"

    def test_parse_args_new_flags_and_validation(self):
        from main import parse_args

        args = parse_args(
            [
                "--dataset_dir",
                "/data",
                "--participant_list",
                "/p.tsv",
                "--qc_pipeline",
                "fsqc",
                "--qc_task",
                "FS_preproc_workflow",
                "--output_dir",
                "/out",
                "--qc_json",
                "qc.json",
                "--gamification",
                "cortex_range",
                "--gamification_config",
                '{"difficulty": "bootcamp"}',
                "--gamification_policy",
                "non_violent",
                "--gamification_profile_dir",
                "/profiles",
                "--sentinel_config",
                "/sentinels.json",
                "--transcription_backend",
                "faster_whisper",
            ]
        )
        assert args.gamification == "cortex_range"
        assert args.gamification_policy == "non_violent"
        assert args.gamification_profile_dir == "/profiles"
        assert args.sentinel_config == "/sentinels.json"
        assert args.transcription_backend == "faster_whisper"

        with pytest.raises(SystemExit):
            parse_args(
                [
                    "--dataset_dir",
                    "/data",
                    "--participant_list",
                    "/p.tsv",
                    "--qc_pipeline",
                    "fsqc",
                    "--qc_task",
                    "FS_preproc_workflow",
                    "--output_dir",
                    "/out",
                    "--qc_json",
                    "qc.json",
                    "--gamification_policy",
                    "invalid_policy",
                ]
            )

    def test_arcade_only_relaxes_dataset_args(self, tmp_path, monkeypatch):
        import main

        args = main.parse_args(["--arcade_only", "--output_dir", str(tmp_path), "--rater_id", "alice"])
        assert args.arcade_only is True
        assert args.dataset_dir is None
        assert args.participant_list is None
        assert args.qc_json is None

        args_prof = main.parse_args(["--arcade_only", "--gamification_profile_dir", str(tmp_path / "prof"), "--rater_id", "bob"])
        assert args_prof.arcade_only is True
        assert args_prof.gamification_profile_dir == str(tmp_path / "prof")

        with pytest.raises(SystemExit):
            main.parse_args(["--arcade_only", "--rater_id", "alice"])

        monkeypatch.setattr(
            sys,
            "argv",
            ["main.py", "--arcade_only", "--output_dir", str(tmp_path), "--rater_id", "alice", "--gamification_policy", "non_violent"],
        )
        ctx = main.get_cli_run_context()
        assert ctx["arcade_only"] is True
        assert ctx["total_participants"] == 0
        assert ctx["qc_cohort"] == []
        assert ctx["rater_id"] == "alice"
        assert ctx["gamification_policy"] == "non_violent"

    def test_parse_gamification_config_inline_and_file(self, tmp_path):
        import main

        assert main._parse_gamification_config('{"speed": 2}') == {"speed": 2}
        cfg_file = tmp_path / "gcfg.json"
        cfg_file.write_text(json.dumps({"theme": "neon"}), encoding="utf-8")
        assert main._parse_gamification_config(str(cfg_file)) == {"theme": "neon"}
        assert main._parse_gamification_config("{bad-json") == {}

    def test_cli_omitting_session_list_falls_back_to_filesystem_without_pybids(self, tmp_path, monkeypatch):
        import main

        (tmp_path / "bids" / "sub-01" / "ses-02").mkdir(parents=True)
        (tmp_path / "bids" / "sub-01" / "ses-01").mkdir(parents=True)
        qc_json = tmp_path / "qc.json"
        qc_json.write_text(json.dumps({"FS_surface_workflow": {}}), encoding="utf-8")
        participants = tmp_path / "participants.tsv"
        pd.DataFrame({"participant_id": ["sub-01"]}).to_csv(participants, sep="\t", index=False)

        monkeypatch.setitem(sys.modules, "bids", None)
        monkeypatch.setattr(main.SessionManager, "get_qc_cohort_order", lambda: None)
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "main.py",
                "--dataset_dir",
                str(tmp_path),
                "--participant_list",
                str(participants),
                "--qc_pipeline",
                "fsqc",
                "--qc_task",
                "FS_surface_workflow",
                "--output_dir",
                str(tmp_path / "out"),
                "--qc_json",
                str(qc_json),
            ],
        )

        ctx = main.get_cli_run_context()
        assert ctx["session_ids"] == ["ses-01", "ses-02"]
        assert [row["session_id"] for row in ctx["qc_cohort"]] == ["ses-01", "ses-02"]

    def test_cli_omitting_session_list_returns_none_when_no_session_dirs_and_no_pybids(self, tmp_path, monkeypatch):
        import main

        qc_json = tmp_path / "qc.json"
        qc_json.write_text(json.dumps({"FS_surface_workflow": {}}), encoding="utf-8")
        participants = tmp_path / "participants.tsv"
        pd.DataFrame({"participant_id": ["sub-01"]}).to_csv(participants, sep="\t", index=False)

        monkeypatch.setitem(sys.modules, "bids", None)
        monkeypatch.setattr(main.SessionManager, "get_qc_cohort_order", lambda: None)
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "main.py",
                "--dataset_dir",
                str(tmp_path),
                "--participant_list",
                str(participants),
                "--qc_pipeline",
                "fsqc",
                "--qc_task",
                "FS_surface_workflow",
                "--output_dir",
                str(tmp_path / "out"),
                "--qc_json",
                str(qc_json),
            ],
        )

        ctx = main.get_cli_run_context()
        assert ctx["session_ids"] is None
        assert ctx["qc_cohort"] == [{"participant_id": "sub-01", "session_id": None}]

    def test_cli_qc_json_resolves_cwd_relative_path_before_ui_dir(self, tmp_path, monkeypatch):
        import main

        monkeypatch.chdir(tmp_path)
        rel_cfg = Path("pipelines") / "fsqc" / "qc.json"
        rel_cfg.parent.mkdir(parents=True)
        rel_cfg.write_text(json.dumps({"FS_surface_workflow": {}}), encoding="utf-8")
        participants = tmp_path / "participants.tsv"
        pd.DataFrame({"participant_id": ["sub-01"]}).to_csv(participants, sep="\t", index=False)

        monkeypatch.setattr(main.SessionManager, "get_qc_cohort_order", lambda: None)
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "main.py",
                "--dataset_dir",
                str(tmp_path),
                "--participant_list",
                str(participants),
                "--session_list",
                "ses-01",
                "--qc_pipeline",
                "fsqc",
                "--qc_task",
                "FS_surface_workflow",
                "--output_dir",
                str(tmp_path / "out"),
                "--qc_json",
                "pipelines/fsqc/qc.json",
            ],
        )

        ctx = main.get_cli_run_context()
        assert Path(ctx["qc_config_path"]) == rel_cfg.resolve()

    def test_init_gamification_runtime_persists_active_plugin_id_in_profile(self, tmp_path):
        import main

        spy_host = GamificationHost(_SpyGamificationPlugin())
        mock_st = MagicMock()
        mock_st.session_state = {}
        ctx = {
            "gamification": "spy_fps",
            "gamification_policy": "standard",
            "gamification_config": {},
            "gamification_profile_dir": "",
            "arcade_only": False,
        }

        with (
            patch.object(main, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
            patch.object(main.GamificationHost, "from_spec", return_value=spy_host),
        ):
            SessionManager.init_session_state()
            SessionManager.set_rater_id("eval_rater")
            main._init_gamification_runtime(
                ctx,
                qc_pipeline="fsqc",
                qc_tasks=["FS_surface_workflow"],
                total_participants=1,
                out_dir=str(tmp_path),
            )

        reloaded = RaterProfileStore.for_output_dir(tmp_path).load("eval_rater")
        assert reloaded.preferences.plugin_id == "spy_fps"


class TestM1ModelsAndSessionManager:
    """Verify QCTask extensions, models re-exports, and SessionManager typed getters/resets."""

    def test_qc_task_optional_gamification_and_sentinel_manifest(self, tmp_path):
        task_default = QCTask()
        assert task_default.gamification is None
        assert task_default.sentinel_manifest is None

        manifest = tmp_path / "sentinels.json"
        task_custom = QCTask(gamification={"mode": "fps"}, sentinel_manifest=str(manifest))
        assert task_custom.gamification == {"mode": "fps"}
        assert task_custom.sentinel_manifest == manifest

    def test_models_reexports_gamification_models(self):
        assert sanitize_rater_id("Dr. Alice") == "Dr._Alice"
        profile = RaterProfile(rater_id="alice")
        assert isinstance(profile.preferences, RaterPreferences)
        assert isinstance(profile.calibration, CalibrationSummary)
        assert isinstance(profile.arcade, ArcadeProgression)

    def test_session_manager_keys_getters_and_reset(self):
        with _session_state_ctx() as state:
            assert SessionManager.is_hotkeys_enabled() is True
            assert SessionManager.get_montage_auto_crop() is False
            assert SessionManager.is_interactive_zoom_enabled() is False
            assert SessionManager.get_gamification_plugin_id() == "none"
            assert SessionManager.is_gamification_active() is False
            assert SessionManager.get_gamification_view_mode() == "qc"
            assert SessionManager.is_page_confirmed() is False

            # Panel ratio clamping & smart screen-size seeding
            SessionManager.set_gamification_panel_ratio(0.99)
            assert SessionManager.get_gamification_panel_ratio() == 0.50
            SessionManager.set_gamification_panel_ratio(0.10)
            assert SessionManager.get_gamification_panel_ratio() == 0.33
            assert SessionManager.seed_gamification_panel_ratio_for_screen_size("14 or less") == 0.35
            assert SessionManager.seed_gamification_panel_ratio_for_screen_size("26-30") == 0.45

            # Opaque HMAC token stability and privacy
            SessionManager.set_qc_session_id("20261230T200000Z")
            tok1 = SessionManager.get_or_create_page_item_token(1)
            tok1_again = SessionManager.get_or_create_page_item_token(1)
            tok2 = SessionManager.get_or_create_page_item_token(2)
            assert tok1 == tok1_again
            assert tok1 != tok2
            assert tok1.startswith("itm_")
            assert "sub-" not in tok1

            # Reset clears active_qc_facet and page_confirmed
            SessionManager.set_active_qc_facet(7)
            SessionManager.set_page_confirmed(True)
            SessionManager.reset_for_new_participant()
            assert SessionManager.get_active_qc_facet() == 0
            assert SessionManager.is_page_confirmed() is False
            assert state[SESSION_KEYS["active_qc_facet"]] == 0
            assert state[SESSION_KEYS["page_confirmed"]] is False


class TestM1SvgAutoCropAndFocusTrapFixes:
    """Verify SVG base64 <img> replacement, autoplay tab_index=-1, auto_crop, and interactive viewer."""

    def test_render_image_svg_uses_base64_img_never_iframe(self):
        from components import qc_viewer

        mock_st = MagicMock()
        mock_st.session_state = {SESSION_KEYS["interactive_zoom_enabled"]: False}
        svg_xml = '<svg viewBox="0 0 100 100"><style>@keyframes f{0%{opacity:0}100%{opacity:1}}</style><rect width="10" height="10"/></svg>'
        with (
            patch.object(qc_viewer, "st", mock_st),
            patch.object(SessionManager, "is_interactive_zoom_enabled", return_value=False),
        ):
            qc_viewer._render_image({"type": "svg", "content": svg_xml}, "desc-sdc.svg")

        mock_st.iframe.assert_not_called()
        mock_st.markdown.assert_called_once()
        rendered_html = mock_st.markdown.call_args.args[0]
        assert rendered_html.startswith('<img src="data:image/svg+xml;base64,')
        assert "<svg" not in rendered_html
        assert mock_st.markdown.call_args.kwargs["unsafe_allow_html"] is True

    def test_render_image_uses_interactive_viewer_when_enabled(self):
        from components import qc_viewer

        with (
            patch.object(SessionManager, "is_interactive_zoom_enabled", return_value=True),
            patch.object(qc_viewer, "render_interactive_image") as mock_iv,
        ):
            qc_viewer._render_image({"type": "svg", "content": "<svg></svg>"}, "anat.svg")

        mock_iv.assert_called_once()
        assert mock_iv.call_args.kwargs["allow_lock_roi"] is True
        assert "height" not in mock_iv.call_args.kwargs

    def test_compute_adaptive_viewer_height_adapts_wide_montage_and_svg_viewbox(self):
        from PIL import Image
        from components.interactive_image_viewer import compute_adaptive_viewer_height

        # Wide 1x4 surface montage clamps compactly to min_height (260) instead of 520+ dark bars
        wide_1x4 = Image.new("RGB", (3200, 600), (0, 0, 0))
        assert compute_adaptive_viewer_height(wide_1x4) == 260

        # Medium landscape montage computes round(760 / (1600/600)) + 48 = 333
        med_1x2 = Image.new("RGB", (1600, 600), (0, 0, 0))
        assert compute_adaptive_viewer_height(med_1x2) == 333

        # Square image clamps at max_height (520)
        square = Image.new("RGB", (800, 800), (0, 0, 0))
        assert compute_adaptive_viewer_height(square) == 520

        # SVG viewBox parsing: round(760 / (1000/400)) + 48 = 352
        svg_wide = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 400"><rect width="1000" height="400"/></svg>'
        assert compute_adaptive_viewer_height({"type": "svg", "content": svg_wide}) == 352

        # Missing dimensions fall back cleanly to max_height
        assert compute_adaptive_viewer_height("<svg></svg>") == 520

    def test_render_interactive_image_defaults_to_adaptive_height_and_respects_explicit_override(self, monkeypatch):
        from PIL import Image
        from types import SimpleNamespace
        from components import interactive_image_viewer

        mock_renderer = MagicMock(return_value={"ok": True})
        mock_v2 = SimpleNamespace(component=MagicMock(return_value=mock_renderer))
        mock_st = SimpleNamespace(components=SimpleNamespace(v2=mock_v2), caption=MagicMock(), image=MagicMock())
        monkeypatch.setattr(interactive_image_viewer, "st", mock_st)
        monkeypatch.setattr(interactive_image_viewer, "_COMPONENT_CACHE", (None, None))

        wide_img = Image.new("RGB", (3200, 600), (10, 20, 30))
        interactive_image_viewer.render_interactive_image(wide_img, key="iv_adaptive")
        assert mock_renderer.call_args.kwargs["height"] == 260
        assert mock_renderer.call_args.kwargs["data"]["height"] == 260

        interactive_image_viewer.render_interactive_image(wide_img, key="iv_explicit", height=480)
        assert mock_renderer.call_args.kwargs["height"] == 480
        assert mock_renderer.call_args.kwargs["data"]["height"] == 480

    def test_display_montage_panel_forwards_auto_crop_flag(self):
        from components import qc_viewer

        with (
            _session_state_ctx({SESSION_KEYS["montage_auto_crop"]: True}),
            patch.object(qc_viewer, "_load_montage_data_cached", return_value=None) as mock_cached,
            patch.object(qc_viewer.st, "caption"),
            patch.object(qc_viewer.st, "info"),
        ):
            qc_viewer._display_montage_panel("/data", {"montage_path": ["a.png"]})

        assert mock_cached.call_args.kwargs["auto_crop"] is True

    def test_autoplay_banner_passes_tab_index_minus_one_when_supported(self):
        from components import qc_viewer

        captured = {}

        def _fake_iframe(src, *, height="content", tab_index=None):
            captured["src"] = src
            captured["height"] = height
            captured["tab_index"] = tab_index

        with (
            _session_state_ctx({"autoplay_enabled": True, "autoplay_start_time": time.time(), "autoplay_duration": 5}),
            patch.object(qc_viewer.st, "iframe", _fake_iframe),
        ):
            qc_viewer._render_autoplay_countdown_main_banner()

        assert captured["tab_index"] == -1
        assert captured["height"] == 76

    def test_landing_montage_settings_updates_auto_crop(self):
        from views import landing_page

        mock_st = MagicMock()
        mock_st.session_state = {}
        mock_st.form.return_value = _ctx_mock()
        mock_st.columns.side_effect = _columns_side_effect
        mock_st.number_input.return_value = 2
        # checkboxes: use_auto_rows=False, use_auto_cols=False, use_auto_crop=True
        mock_st.checkbox.side_effect = [False, False, True]
        mock_st.form_submit_button.return_value = True

        with (
            patch.object(landing_page, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
        ):
            SessionManager.init_session_state()
            landing_page._display_montage_settings()
            assert SessionManager.get_montage_auto_crop() is True

        checkbox_labels = [call.args[0] for call in mock_st.checkbox.call_args_list]
        assert checkbox_labels[:2] == ["Auto rows", "Auto cols"]


class TestM1HotkeysAndSidebarWiring:
    """Verify hotkey routing, search-filter preservation, sidebar controls, and shared helpers."""

    def test_hotkey_nav_triggered_preserves_sidebar_search(self):
        from views.sidebar_cohort_nav import _hold_search_across_nav, _nav_triggered

        state = {
            SESSION_KEYS["sidebar_subject_search"]: "ses-02",
            SESSION_KEYS["hotkey_nav_triggered"]: True,
        }
        with patch("views.sidebar_cohort_nav.st") as mock_st:
            mock_st.session_state = state
            assert _nav_triggered() is True
            _hold_search_across_nav()
            assert state["sidebar_subject_search_input"] == "ses-02"

    def test_sidebar_hotkey_controls_toggle_and_open_help(self):
        from views import sidebar_cohort_nav

        mock_st = MagicMock()
        mock_st.session_state = {}
        mock_st.columns.side_effect = _columns_side_effect
        mock_st.checkbox.return_value = False
        mock_st.button.return_value = True

        with (
            patch.object(sidebar_cohort_nav, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
        ):
            SessionManager.init_session_state()
            sidebar_cohort_nav._render_sidebar_hotkey_controls()
            assert SessionManager.is_hotkeys_enabled() is False
            assert SessionManager.get_show_hotkey_help() is True
            mock_st.rerun.assert_called_once()

    def test_hotkey_cheatsheet_dialog_renders_and_closes(self):
        from components import qc_viewer

        mock_st = MagicMock()
        mock_st.session_state = {SESSION_KEYS["show_hotkey_help"]: True}
        mock_st.button.return_value = True

        with (
            patch.object(qc_viewer, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
        ):
            qc_viewer._render_hotkey_cheatsheet_dialog(active_game_id="cortex_range")
            assert SessionManager.get_show_hotkey_help() is False
            assert mock_st.table.call_count == 3
            mock_st.rerun.assert_called_once()

    def test_hotkey_action_handlers_rate_navigate_and_checkpoint(self, tmp_path):
        from components import qc_viewer
        from input.dispatcher import HotkeyDispatcher

        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]
        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            state["_qc_rating_cfg_by_task"] = {
                "anat_wf_qc": {"type": "single", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": []},
            }
            page_token = SessionManager.get_or_create_page_item_token(1)
            handlers = qc_viewer.build_hotkey_action_handlers(
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fmriprep",
                qc_tasks=["anat_wf_qc"],
                current_page=1,
                total_participants=2,
                qc_cohort=cohort,
                out_dir=str(tmp_path),
            )
            dispatcher = HotkeyDispatcher(handlers=handlers)

            # Press 2 -> rate_fail
            res_rate = dispatcher.dispatch(
                {"seq": 1, "page_token": page_token, "action": "rate_fail", "client_ts_ms": 1000, "page_dwell_ms": 1200},
                expected_page_token=page_token,
            )
            assert res_rate.handled is True
            rec = SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "anat_wf_qc")
            assert rec is not None
            assert rec.final_qc == "FAIL"

            # Press Mod+Shift+S -> create_checkpoint
            res_cp = dispatcher.dispatch(
                {"seq": 2, "page_token": page_token, "action": "create_checkpoint", "client_ts_ms": 1100, "page_dwell_ms": 1300},
                expected_page_token=page_token,
            )
            assert res_cp.handled is True
            checkpoints = list((tmp_path / "checkpoints").glob("*.tsv"))
            assert len(checkpoints) == 1

            # Press ArrowRight -> next_subject
            res_next = dispatcher.dispatch(
                {"seq": 3, "page_token": page_token, "action": "next_subject", "client_ts_ms": 1200, "page_dwell_ms": 1400},
                expected_page_token=page_token,
            )
            assert res_next.handled is True
            assert SessionManager.get_current_page() == 2
            assert SessionManager.is_hotkey_nav_triggered() is True

    def test_keyboard_z_undoes_last_cortex_range_shot_on_real_scan_and_preserves_earlier_shots(self):
        from components import qc_viewer
        from gamification.plugins.cortex_range import CortexRangePlugin
        from input.dispatcher import HotkeyDispatcher
        from input.keymap import InputMode

        plugin = CortexRangePlugin()
        host = GamificationHost(plugin)
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [{"participant_id": "sub-01", "session_id": "ses-01"}]
        common_kw = dict(
            participant_id="sub-01",
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_preproc_workflow"],
            current_page=1,
            total_participants=1,
            qc_cohort=cohort,
        )

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("cortex_range")
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }
            tok = SessionManager.get_active_slot_token(1)

            for idx, target in enumerate(("Motion", "Ringing"), start=1):
                shot = FlagRegionAction(
                    action_id=f"shot_{idx}", page_token=tok, qc_task="FS_preproc_workflow", target_id=target, rating="FAIL", weapon_class="rifle"
                )
                assert qc_viewer.apply_plugin_action(shot, **common_kw) is True
            assert len(plugin.state.shot_history) == 2

            dispatcher = HotkeyDispatcher(handlers=qc_viewer.build_hotkey_action_handlers(**common_kw), gamification_keys_enabled=True)

            def _z_ev(seq: int) -> dict:
                return {
                    "seq": seq,
                    "page_token": tok,
                    "action": "undo_last_action",
                    "combo": "Z",
                    "input_mode": InputMode.GAMIFICATION_MODE,
                    "client_ts_ms": 1000 + seq * 100,
                    "page_dwell_ms": 1200,
                }

            # First Z reverts Ringing while preserving Motion and remaining shot_history
            assert dispatcher.dispatch(_z_ev(1), expected_page_token=tok, active_game_id="cortex_range").handled is True
            rec = SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "FS_preproc_workflow")
            assert rec is not None and rec.ratings["Ringing"] == "PASS" and rec.ratings["Motion"] == "FAIL"
            assert rec.final_qc == "Mixed" and len(plugin.state.shot_history) == 1

            # Second Z reverts Motion -> no remaining flags -> unconfirmed scan & record removed
            assert dispatcher.dispatch(_z_ev(2), expected_page_token=tok, active_game_id="cortex_range").handled is True
            assert SessionManager.is_page_confirmed() is False
            assert SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "FS_preproc_workflow") is None
            assert plugin.state.shot_history == []

    def test_keyboard_z_fallback_undo_stack_reverts_and_clears_on_participant_reset(self):
        from components import qc_viewer
        from input.dispatcher import HotkeyDispatcher
        from input.keymap import InputMode

        host = GamificationHost(_SpyGamificationPlugin())
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("neuro_runner")
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }
            page_token = SessionManager.get_active_slot_token(1)

            for idx, target in enumerate(("Motion", "Ringing"), start=1):
                qc_viewer.apply_plugin_action(
                    FlagRegionAction(
                        action_id=f"fb_shot_{idx}",
                        page_token=page_token,
                        qc_task="FS_preproc_workflow",
                        target_id=target,
                        rating="FAIL",
                    ),
                    participant_id="sub-01",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=1,
                    total_participants=2,
                    qc_cohort=cohort,
                )

            dispatcher = HotkeyDispatcher(
                handlers=qc_viewer.build_hotkey_action_handlers(
                    participant_id="sub-01",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=1,
                    total_participants=2,
                    qc_cohort=cohort,
                ),
                gamification_keys_enabled=True,
            )
            res = dispatcher.dispatch(
                {
                    "seq": 1,
                    "page_token": page_token,
                    "action": "undo_last_action",
                    "combo": "Z",
                    "input_mode": InputMode.GAMIFICATION_MODE,
                    "client_ts_ms": 1000,
                    "page_dwell_ms": 1200,
                },
                expected_page_token=page_token,
                active_game_id="neuro_runner",
            )
            assert res.handled is True
            rec = SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "FS_preproc_workflow")
            assert rec is not None
            assert rec.ratings["Ringing"] == "PASS"
            assert rec.ratings["Motion"] == "FAIL"
            assert len(qc_viewer._get_page_undo_stack()) == 1

            # Resetting for a new participant automatically invalidates/clears the per-page undo stack
            SessionManager.reset_for_new_participant()
            assert qc_viewer._get_page_undo_stack() == []


class TestM1SplitLayoutAndTwoStageCommit:
    """Verify 35%-50% split layout, anti-crushing tabs, 68-facet expander, and Two-Stage Default-PASS Commit."""

    def test_split_layout_wraps_once_and_switches_niivue_to_tabs(self, tmp_path):
        from components import qc_viewer

        plugin = _SpyGamificationPlugin()
        host = GamificationHost(plugin)
        base_nii = tmp_path / "sub-01_T1w.nii.gz"
        base_nii.write_bytes(b"nii")

        mock_st = MagicMock()
        mock_st.session_state = {}
        mock_st.columns.side_effect = _columns_side_effect
        mock_st.tabs.side_effect = lambda labels: tuple(_ctx_mock() for _ in labels)
        mock_st.expander.return_value = _ctx_mock()
        mock_st.button.return_value = False

        with (
            patch.object(qc_viewer, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
            patch.object(
                qc_viewer,
                "parse_qc_config",
                return_value={
                    "display_name": "Task",
                    "base_mri_image_path": base_nii,
                    "overlay_mri_image_path": None,
                    "montage_path": None,
                    "iqm_path": None,
                    "rating": {"type": "single", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": []},
                },
            ),
            patch.object(qc_viewer, "_display_montage_panel"),
            patch.object(qc_viewer, "_display_qc_rating_for_task"),
            patch.object(qc_viewer, "_get_or_render_niivue_config", return_value=MagicMock()),
            patch.object(qc_viewer.NiivueViewerManager, "render_viewer"),
            patch.object(qc_viewer.NiivueViewerManager, "render_controls_panel"),
        ):
            SessionManager.init_session_state()
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_gamification_panel_ratio(0.45)
            SessionManager.set_panel_selection({"niivue": True, "montage": True, "iqm": False})

            qc_viewer.display_qc_viewers(
                dataset_dir=str(tmp_path),
                qc_config_path="qc.json",
                substitution_values={},
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fmriprep",
                qc_task="t1",
                qc_tasks=["t1", "t2"],
                total_participants=3,
            )

        # Outer split column called with [0.55, 0.45], NOT nested [0.3, 0.7]
        col_specs = [call.args[0] for call in mock_st.columns.call_args_list if call.args]
        assert [0.55, 0.45] in col_specs
        assert [0.3, 0.7] not in col_specs
        assert mock_st.tabs.call_count == 2  # once per task inside main_col
        rendered_slot_ids = [ctx.slot for ctx in plugin.rendered_slots]
        assert SlotId.HUD_TOP in rendered_slot_ids
        assert SlotId.SIDE_PANEL_RIGHT in rendered_slot_ids
        assert SlotId.OVERLAY_MODAL in rendered_slot_ids

    def test_multifacet_over_12_collapses_into_adaptive_expander_and_stays_unrated(self):
        from components import qc_viewer

        plugin = _SpyGamificationPlugin()
        host = GamificationHost(plugin)
        facets_68 = [f"L region_{i}" if i < 34 else f"R region_{i}" for i in range(68)]

        mock_st = MagicMock()
        mock_st.session_state = {}
        mock_st.columns.side_effect = _columns_side_effect
        mock_st.expander.return_value = _ctx_mock()
        mock_st.button.return_value = False

        with (
            patch.object(qc_viewer, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
        ):
            SessionManager.init_session_state()
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_default_qc_rating("PASS")  # Must still be unrated (None) under gamification!

            qc_viewer._display_qc_rating_for_task(
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_task="FS_surface_workflow",
                rating_config={"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets_68},
                task_has_data_sources=True,
                side_panel_active=True,
                side_panel_ratio=0.48,
            )

        mock_st.expander.assert_called_once_with("📋 All Facet Ratings (manual override)", expanded=False)
        # At ratio >= 0.45, adaptive column count is 2 (68 / 2 = 34 rows of 2 cols)
        facet_col_calls = [call.args[0] for call in mock_st.columns.call_args_list if call.args and isinstance(call.args[0], int)]
        assert facet_col_calls == [2] * 34
        # Every facet radio index must be None (Two-Stage Default-PASS Commit invariant)
        assert all(call.kwargs.get("index") is None for call in mock_st.radio.call_args_list)

    def test_six_facet_preproc_collapses_into_adaptive_expander_under_split_view(self):
        from components import qc_viewer

        plugin = _SpyGamificationPlugin()
        host = GamificationHost(plugin)
        facets_6 = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]

        for ratio, expected_cols in ((0.50, [2, 2, 2]), (0.35, [3, 3])):
            mock_st = MagicMock()
            mock_st.session_state = {}
            mock_st.columns.side_effect = _columns_side_effect
            mock_st.expander.return_value = _ctx_mock()
            mock_st.button.return_value = False

            with (
                patch.object(qc_viewer, "st", mock_st),
                patch("managers.session_manager.st", mock_st),
            ):
                SessionManager.init_session_state()
                SessionManager.set_gamification_runtime(host)
                SessionManager.set_gamification_plugin_id("spy_fps")
                qc_viewer._display_qc_rating_for_task(
                    participant_id="sub-01",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_task="FS_preproc_workflow",
                    rating_config={"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets_6},
                    task_has_data_sources=True,
                    side_panel_active=True,
                    side_panel_ratio=ratio,
                )

            mock_st.expander.assert_called_once_with("📋 All Facet Ratings (manual override)", expanded=False)
            facet_col_calls = [call.args[0] for call in mock_st.columns.call_args_list if call.args and isinstance(call.args[0], int)]
            assert facet_col_calls == expected_cols

        # Classic (--gamification none, side_panel_active=False) stays uncollapsed at RATING_FACET_COLUMNS
        mock_st_classic = MagicMock()
        mock_st_classic.session_state = {}
        mock_st_classic.columns.side_effect = _columns_side_effect
        mock_st_classic.button.return_value = False
        with (
            patch.object(qc_viewer, "st", mock_st_classic),
            patch("managers.session_manager.st", mock_st_classic),
        ):
            SessionManager.init_session_state()
            qc_viewer._display_qc_rating_for_task(
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                rating_config={"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets_6},
                task_has_data_sources=True,
                side_panel_active=False,
                side_panel_ratio=0.0,
            )
        mock_st_classic.expander.assert_not_called()
        classic_cols = [call.args[0] for call in mock_st_classic.columns.call_args_list if call.args and isinstance(call.args[0], int)]
        assert classic_cols == [12]

    def test_side_panel_suppresses_duplicate_controls_when_plugin_embeds_panel_controls(self):
        from components import qc_viewer

        class _EmbeddedControlsPlugin(_SpyGamificationPlugin):
            embeds_panel_controls = True

        side_ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="sess1", qc_task="FS_surface_workflow")

        # Plugin with embeds_panel_controls=True suppresses duplicate Status / Confirm / Split buttons
        mock_st_emb = MagicMock()
        mock_st_emb.session_state = {}
        mock_st_emb.columns.side_effect = _columns_side_effect
        mock_st_emb.button.return_value = False
        with (
            patch.object(qc_viewer, "st", mock_st_emb),
            patch("managers.session_manager.st", mock_st_emb),
        ):
            SessionManager.init_session_state()
            qc_viewer._render_gamification_side_panel_body(
                host=GamificationHost(_EmbeddedControlsPlugin()),
                side_ctx=side_ctx,
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_surface_workflow"],
                total_participants=2,
                participant_ids=["sub-01", "sub-02"],
                qc_cohort=[
                    {"participant_id": "sub-01", "session_id": "ses-01"},
                    {"participant_id": "sub-02", "session_id": "ses-01"},
                ],
            )
        mock_st_emb.info.assert_not_called()
        mock_st_emb.success.assert_not_called()
        mock_st_emb.button.assert_not_called()

        # Placeholder plugin (embeds_panel_controls=False) keeps Status / Confirm / Split controls intact
        mock_st_std = MagicMock()
        mock_st_std.session_state = {}
        mock_st_std.columns.side_effect = _columns_side_effect
        mock_st_std.button.return_value = False
        with (
            patch.object(qc_viewer, "st", mock_st_std),
            patch("managers.session_manager.st", mock_st_std),
        ):
            SessionManager.init_session_state()
            qc_viewer._render_gamification_side_panel_body(
                host=GamificationHost(_SpyGamificationPlugin()),
                side_ctx=side_ctx,
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_surface_workflow"],
                total_participants=2,
                participant_ids=["sub-01", "sub-02"],
                qc_cohort=[
                    {"participant_id": "sub-01", "session_id": "ses-01"},
                    {"participant_id": "sub-02", "session_id": "ses-01"},
                ],
            )
        mock_st_std.info.assert_called_once()
        button_labels = [call.args[0] for call in mock_st_std.button.call_args_list]
        assert any("Confirm All-Clear" in lbl for lbl in button_labels)
        assert any("35%" in lbl for lbl in button_labels)

    def test_volumetric_tab_names_disambiguate_parent_dirs_with_numeric_fallback(self):
        from components import qc_viewer

        vol_keys = [
            "screenshots_sub-ED01_sub-ED01_png",
            "skullstrip_sub-ED01_sub-ED01_png",
            "hypothalamus_sub-ED01_hypothalamus_png",
        ]
        assert qc_viewer._unique_montage_tab_names(vol_keys) == [
            "screenshots / sub-ED01",
            "skullstrip / sub-ED01",
            "hypothalamus",
        ]
        assert qc_viewer._unique_montage_tab_names(["dup_png", "dup_jpeg"]) == ["dup", "dup (2)"]

    def test_mixed_aspect_overview_packs_wide_strip_below_regular_tiles(self):
        from PIL import Image, ImageDraw
        from utils.image_processing import create_grid_montage

        tile_a = Image.new("RGB", (3200, 2400), (0, 0, 0))
        ImageDraw.Draw(tile_a).rectangle([100, 100, 3100, 2300], fill=(200, 100, 100))
        tile_b = Image.new("RGB", (3200, 2400), (0, 0, 0))
        ImageDraw.Draw(tile_b).rectangle([100, 100, 3100, 2300], fill=(100, 200, 100))
        wide_strip = Image.new("RGB", (7200, 800), (0, 0, 0))
        ImageDraw.Draw(wide_strip).rectangle([100, 100, 7100, 700], fill=(100, 100, 220))

        packed = create_grid_montage(
            [tile_a, tile_b, wide_strip],
            padding=10,
            max_rows=1,
            max_cols=4,
            preserve_aspect_ratio=True,
            auto_bg_color=True,
        )
        # Compact landscape aspect (~2.05) instead of crushed 10.8:1 strip
        assert packed.width / packed.height < 3.0
        assert packed.getpixel((0, 0)) == (0, 0, 0)

        # Legacy preserve_aspect_ratio=False stays untouched (uniform 1x3 stretch)
        legacy = create_grid_montage(
            [tile_a, tile_b, wide_strip],
            padding=10,
            max_rows=1,
            max_cols=4,
            preserve_aspect_ratio=False,
        )
        assert legacy.width == 3 * 7200 + 40
        assert legacy.height == 2400 + 20

    def test_two_stage_forced_sidebar_jump_and_checkpoint_never_flush_unconfirmed_pass(self, tmp_path):
        from components import qc_viewer
        from views.sidebar_cohort_nav import _flush_qc_before_forced_navigation

        host = GamificationHost(_SpyGamificationPlugin())
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }

            _flush_qc_before_forced_navigation(
                {
                    "participant_id": "sub-01",
                    "session_id": "ses-01",
                    "qc_pipeline": "fsqc",
                    "qc_tasks": ["FS_preproc_workflow"],
                }
            )
            qc_viewer._trigger_create_checkpoint("sub-01", "ses-01", "fsqc", ["FS_preproc_workflow"], str(tmp_path))
            assert SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "FS_preproc_workflow") is None

    def test_two_stage_dwell_gate_blocks_early_explicit_all_clear(self):
        from components import qc_viewer

        host = GamificationHost(_SpyGamificationPlugin())
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_gamification_min_dwell_sec(1.5)
            SessionManager.set_gamification_page_entered_at(time.time())
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }

            early_commit = CommitAndNavigateAction(
                action_id="act_early",
                page_token=SessionManager.get_or_create_page_item_token(1),
                direction="next",
                explicit_all_clear=True,
                page_dwell_ms=400,
            )
            applied = qc_viewer.apply_plugin_action(
                early_commit,
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_preproc_workflow"],
                current_page=1,
                total_participants=2,
                qc_cohort=cohort,
            )
            assert applied is False
            assert SessionManager.get_current_page() == 1
            assert SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "FS_preproc_workflow") is None
            assert "_pending_dwell_gate_msg" in state

    def test_two_stage_valid_dwell_explicit_all_clear_commits_15col_all_pass(self):
        from components import qc_viewer

        host = GamificationHost(_SpyGamificationPlugin())
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_gamification_min_dwell_sec(1.5)
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }

            valid_commit = CommitAndNavigateAction(
                action_id="act_ok",
                page_token=SessionManager.get_or_create_page_item_token(1),
                direction="next",
                explicit_all_clear=True,
                page_dwell_ms=2000,
            )
            applied_ok = qc_viewer.apply_plugin_action(
                valid_commit,
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_preproc_workflow"],
                current_page=1,
                total_participants=2,
                qc_cohort=cohort,
            )
            assert applied_ok is True
            assert SessionManager.get_current_page() == 2
            rec1 = SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "FS_preproc_workflow")
            assert rec1 is not None
            assert rec1.final_qc == "All-Pass"
            assert all(v == "PASS" for v in rec1.ratings.values())
            assert len(build_qc_results_dataframe([rec1]).columns) == 15

    def test_two_stage_single_shot_fills_unshot_pass_and_undo_restores_unconfirmed(self):
        from components import qc_viewer

        host = GamificationHost(_SpyGamificationPlugin())
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_current_page(2)
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }

            shot = FlagRegionAction(
                action_id="act_shot_1",
                page_token=SessionManager.get_or_create_page_item_token(2),
                qc_task="FS_preproc_workflow",
                target_id="Motion",
                rating="FAIL",
                weapon_class="rifle",
                confidence="high",
            )
            assert (
                qc_viewer.apply_plugin_action(
                    shot,
                    participant_id="sub-02",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=2,
                    total_participants=2,
                    qc_cohort=cohort,
                )
                is True
            )
            rec2 = SessionManager.get_qc_record_for_participant("sub-02", "ses-01", "FS_preproc_workflow")
            assert rec2 is not None
            assert rec2.final_qc == "Mixed"
            assert rec2.ratings["Motion"] == "FAIL"
            assert rec2.ratings["Aliasing"] == "PASS"
            assert SessionManager.is_page_confirmed() is True

            undo = FlagRegionAction(
                action_id="act_undo_1",
                page_token=SessionManager.get_or_create_page_item_token(2),
                qc_task="FS_preproc_workflow",
                target_id="Motion",
                rating=None,
                undo=True,
            )
            assert (
                qc_viewer.apply_plugin_action(
                    undo,
                    participant_id="sub-02",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=2,
                    total_participants=2,
                    qc_cohort=cohort,
                )
                is True
            )
            assert SessionManager.is_page_confirmed() is False
            assert SessionManager.get_qc_record_for_participant("sub-02", "ses-01", "FS_preproc_workflow") is None

    def test_two_stage_heavy_bulk_and_auxiliary_plugin_actions(self):
        from components import qc_viewer

        host = GamificationHost(_SpyGamificationPlugin())
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_current_page(2)
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
                "single_t": {"type": "single", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": []},
            }

            bulk = SetBulkFacetsAction(
                action_id="act_heavy_1",
                page_token=SessionManager.get_or_create_page_item_token(2),
                qc_task="FS_preproc_workflow",
                rating="FAIL",
                weapon_class="heavy_bulk",
            )
            assert (
                qc_viewer.apply_plugin_action(
                    bulk,
                    participant_id="sub-02",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=2,
                    total_participants=2,
                    qc_cohort=cohort,
                )
                is True
            )
            rec_bulk = SessionManager.get_qc_record_for_participant("sub-02", "ses-01", "FS_preproc_workflow")
            assert rec_bulk is not None
            assert rec_bulk.final_qc == "All-Fail"

            assert (
                qc_viewer.apply_plugin_action(
                    OpenReferenceRuleAction(action_id="act_ref", rule_id="FS_MOTION_01"),
                    participant_id="sub-02",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=2,
                    total_participants=2,
                    qc_cohort=cohort,
                )
                is True
            )
            assert SessionManager.get_show_reference_guide() is True

            assert (
                qc_viewer.apply_plugin_action(
                    UpdatePluginPrefAction(action_id="act_pref", key="panel_ratio", value=0.49),
                    participant_id="sub-02",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=2,
                    total_participants=2,
                    qc_cohort=cohort,
                )
                is True
            )
            assert SessionManager.get_gamification_panel_ratio() == 0.49

            assert (
                qc_viewer.apply_plugin_action(
                    SetRatingAction(action_id="act_single", qc_task="single_t", rating="UNCERTAIN", weapon_class="pistol", confidence="low"),
                    participant_id="sub-02",
                    session_id="ses-01",
                    qc_pipeline="fmriprep",
                    qc_tasks=["single_t"],
                    current_page=2,
                    total_participants=2,
                    qc_cohort=cohort,
                )
                is True
            )
            rec_single = SessionManager.get_qc_record_for_participant("sub-02", "ses-01", "single_t")
            assert rec_single is not None
            assert rec_single.final_qc == "UNCERTAIN"

    def test_evicted_all_none_multifacet_widgets_rehydrate_hud_and_flagged_regions(self):
        from components import qc_viewer
        from models import QCRecord

        spy = _SpyGamificationPlugin()
        host = GamificationHost(spy)
        cfg = {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": ["L temp pole", "R pars tria"]}

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_current_page(1)
            state["_qc_rating_cfg_by_task"] = {"FS_surface_workflow": cfg}
            SessionManager.set_qc_records(
                [
                    QCRecord(
                        participant_id="sub-01",
                        session_id="ses-01",
                        pipeline="fsqc",
                        qc_task="FS_surface_workflow",
                        rater_id="rater1",
                        final_qc="Mixed",
                        ratings={"L temp pole": "PASS", "R pars tria": "FAIL"},
                    )
                ]
            )

            # Evicted multi-facet widget keys yield a non-empty dict of all-None values.
            _, evicted_map = qc_viewer._collect_task_rating_payload("FS_surface_workflow", SessionManager.get_rating_version(), cfg)
            assert evicted_map == {"L temp pole": None, "R pars tria": None}

            assert qc_viewer._collect_flagged_regions_for_tasks("sub-01", "ses-01", ["FS_surface_workflow"]) == [
                ("FS_surface_workflow", "R pars tria", "FAIL")
            ]

            with patch.object(qc_viewer, "parse_qc_config", return_value={"rating": cfg}):
                targets = qc_viewer._render_primary_gamification_hud(
                    host=host,
                    qc_config_path="dummy.json",
                    substitution_values={},
                    participant_id="sub-01",
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    primary_task="FS_surface_workflow",
                    tasks=["FS_surface_workflow"],
                    total_participants=1,
                    active_probe=None,
                )

            by_id = {t.target_id: t.current_rating for t in targets}
            assert by_id == {"L temp pole": "PASS", "R pars tria": "FAIL"}
            hud_slots = [ctx for ctx in spy.rendered_slots if ctx.slot == SlotId.HUD_TOP]
            assert len(hud_slots) == 1
            assert {t.target_id: t.current_rating for t in hud_slots[0].targets} == by_id

    def test_diegetic_prev_action_navigates_previous_without_rubber_stamping(self):
        from components import qc_viewer

        spy = _SpyGamificationPlugin()
        host = GamificationHost(spy)
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_current_page(2)
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }

            prev_action = CommitAndNavigateAction(
                action_id="diegetic_prev_1",
                page_token=SessionManager.get_or_create_page_item_token(2),
                direction="previous",
                explicit_all_clear=False,
                page_dwell_ms=500,
            )
            applied = qc_viewer.apply_plugin_action(
                prev_action,
                participant_id="sub-02",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_preproc_workflow"],
                current_page=2,
                total_participants=2,
                qc_cohort=cohort,
            )
            assert applied is True
            assert SessionManager.get_current_page() == 1
            assert SessionManager.get_qc_record_for_participant("sub-02", "ses-01", "FS_preproc_workflow") is None
            nav_events = [e for e in spy.events if getattr(e, "event_type", None) == "navigation"]
            assert nav_events and nav_events[-1].direction == "previous" and nav_events[-1].committed is False

    def test_diegetic_prev_action_abandons_active_sentinel_probe_cleanly(self):
        from components import qc_viewer
        from models.sentinel_models import ActiveSentinelProbe

        host = GamificationHost(_SpyGamificationPlugin())
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]
        probe = ActiveSentinelProbe(
            sentinel_id="s_prev_01",
            qc_tasks=["FS_preproc_workflow"],
            slot_token="snt_prev_tok",
            presentation_alias="sub-DEMO9001",
            presentation_session_id="ses-01",
            injected_at_real_page=2,
        )
        fake_controller = MagicMock()
        fake_controller.has_active_probe = True

        with _session_state_ctx():
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_current_page(2)
            SessionManager.set_sentinel_state({"active_probe": probe, "draft": {"FS_preproc_workflow": {"final_qc": "FAIL"}}})

            with (
                patch.object(qc_viewer, "_get_sentinel_controller", return_value=fake_controller),
                patch.object(SessionManager, "sync_sentinel_state_from_controller"),
            ):
                applied = qc_viewer.apply_plugin_action(
                    CommitAndNavigateAction(
                        action_id="diegetic_prev_probe",
                        page_token=probe.slot_token,
                        direction="previous",
                        explicit_all_clear=False,
                    ),
                    participant_id=probe.presentation_alias,
                    session_id="ses-01",
                    qc_pipeline="fsqc",
                    qc_tasks=["FS_preproc_workflow"],
                    current_page=2,
                    total_participants=2,
                    qc_cohort=cohort,
                )

            assert applied is True
            fake_controller.abandon_active_probe.assert_called_once_with(reason="previous_navigation")
            assert SessionManager.get_current_page() == 1
            assert SessionManager.get_qc_records() == []

    def test_diegetic_next_action_commits_pending_unshot_facets_into_mixed(self):
        from components import qc_viewer

        host = GamificationHost(_SpyGamificationPlugin())
        facets = ["Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"]
        cohort = [
            {"participant_id": "sub-01", "session_id": "ses-01"},
            {"participant_id": "sub-02", "session_id": "ses-01"},
        ]

        with _session_state_ctx() as state:
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            state["_qc_rating_cfg_by_task"] = {
                "FS_preproc_workflow": {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": facets},
            }
            rver = SessionManager.get_rating_version()
            # Simulate a confirmed partial edit (1 facet FAIL, remaining 5 unshot/None)
            state[qc_viewer._facet_rating_widget_key("FS_preproc_workflow", "Motion", rver)] = "FAIL"
            SessionManager.set_page_confirmed(True)

            applied = qc_viewer.apply_plugin_action(
                CommitAndNavigateAction(
                    action_id="diegetic_next_partial",
                    page_token=SessionManager.get_or_create_page_item_token(1),
                    direction="next",
                    explicit_all_clear=False,
                    page_dwell_ms=2200,
                ),
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_preproc_workflow"],
                current_page=1,
                total_participants=2,
                qc_cohort=cohort,
            )
            assert applied is True
            assert SessionManager.get_current_page() == 2
            rec = SessionManager.get_qc_record_for_participant("sub-01", "ses-01", "FS_preproc_workflow")
            assert rec is not None
            assert rec.final_qc == "Mixed"
            assert rec.ratings["Motion"] == "FAIL"
            assert rec.ratings["Aliasing"] == "PASS"

    def test_menu_pref_actions_open_arcade_and_toggle_reference_and_hotkey_modals(self):
        from components import qc_viewer

        spy = _SpyGamificationPlugin()
        host = GamificationHost(spy)
        cohort = [{"participant_id": "sub-01", "session_id": "ses-01"}]
        common = dict(
            participant_id="sub-01",
            session_id="ses-01",
            qc_pipeline="fsqc",
            qc_tasks=["FS_preproc_workflow"],
            current_page=1,
            total_participants=1,
            qc_cohort=cohort,
        )

        with _session_state_ctx():
            SessionManager.set_rater_id("rater1")
            SessionManager.set_qc_session_id("sess1")
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")

            assert (
                qc_viewer.apply_plugin_action(UpdatePluginPrefAction(action_id="m_ref_1", key="toggle_reference_guide", value=True), **common) is True
            )
            assert SessionManager.get_show_reference_guide() is True
            assert (
                qc_viewer.apply_plugin_action(UpdatePluginPrefAction(action_id="m_ref_2", key="toggle_reference_guide", value=True), **common) is True
            )
            assert SessionManager.get_show_reference_guide() is False

            assert qc_viewer.apply_plugin_action(UpdatePluginPrefAction(action_id="m_hk_1", key="toggle_hotkey_help", value=True), **common) is True
            assert SessionManager.get_show_hotkey_help() is True
            assert qc_viewer.apply_plugin_action(UpdatePluginPrefAction(action_id="m_hk_2", key="toggle_hotkey_help", value=True), **common) is True
            assert SessionManager.get_show_hotkey_help() is False

            assert qc_viewer.apply_plugin_action(UpdatePluginPrefAction(action_id="m_arc_1", key="open_arcade", value=True), **common) is True
            assert SessionManager.get_gamification_view_mode() == "arcade"
            assert SessionManager.get_qc_records() == []
            assert any(getattr(e, "direction", None) == "arcade_enter" for e in spy.events)

    def test_minimal_chrome_suppresses_hud_top_and_side_panel_clutter_and_collapses_left_controls(self):
        from components import qc_viewer

        class _MinimalChromePlugin(_SpyGamificationPlugin):
            embeds_panel_controls = True
            minimal_chrome = True

        plugin = _MinimalChromePlugin()
        host = GamificationHost(plugin)
        cfg = {"type": "multi", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": ["Motion", "Ringing", "Aliasing", "Cropped"]}

        mock_st = MagicMock()
        mock_st.session_state = {}
        mock_st.columns.side_effect = _columns_side_effect
        mock_st.expander.return_value = _ctx_mock()
        mock_st.button.return_value = False

        with (
            patch.object(qc_viewer, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
            patch.object(qc_viewer, "parse_qc_config", return_value={"rating": cfg}),
        ):
            SessionManager.init_session_state()
            SessionManager.set_gamification_runtime(host)
            SessionManager.set_gamification_plugin_id("spy_fps")
            mock_st.session_state["_qc_rating_cfg_by_task"] = {"FS_preproc_workflow": cfg}
            rver = SessionManager.get_rating_version()
            mock_st.session_state[qc_viewer._facet_rating_widget_key("FS_preproc_workflow", "Motion", rver)] = "FAIL"

            # 1. HUD_TOP is suppressed while targets & ItemLoadedEvent still initialize cleanly
            targets = qc_viewer._render_primary_gamification_hud(
                host=host,
                qc_config_path="dummy.json",
                substitution_values={},
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                primary_task="FS_preproc_workflow",
                tasks=["FS_preproc_workflow"],
                total_participants=2,
                active_probe=None,
            )
            assert len(targets) == 4
            assert not any(ctx.slot == SlotId.HUD_TOP for ctx in plugin.rendered_slots)
            assert any(getattr(e, "event_type", None) == "item_loaded" for e in plugin.events)

            # 2. Side panel suppresses Flagged Regions markdown, STATUS banners, and Confirm/Split buttons
            side_ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="sess1", qc_task="FS_preproc_workflow")
            qc_viewer._render_gamification_side_panel_body(
                host=host,
                side_ctx=side_ctx,
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_tasks=["FS_preproc_workflow"],
                total_participants=2,
                participant_ids=["sub-01", "sub-02"],
                qc_cohort=[
                    {"participant_id": "sub-01", "session_id": "ses-01"},
                    {"participant_id": "sub-02", "session_id": "ses-01"},
                ],
            )
            mock_st.markdown.assert_not_called()
            mock_st.info.assert_not_called()
            mock_st.success.assert_not_called()
            mock_st.button.assert_not_called()

            # 3. Left column collapses radios + notes into a single "Manual Rating & Notes" expander with zero Rate header
            qc_viewer._display_qc_rating_for_task(
                participant_id="sub-01",
                session_id="ses-01",
                qc_pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                rating_config=cfg,
                task_has_data_sources=True,
                side_panel_active=True,
                side_panel_ratio=0.45,
                minimal_chrome=True,
            )
            mock_st.expander.assert_called_once_with("Manual Rating & Notes", expanded=False)
            mock_st.markdown.assert_not_called()
            mock_st.caption.assert_not_called()


class TestM1PluginLifecycleArcadeModeAndZeroImpact:
    """Verify Arcade routing (suppressing QC sidebar & autoplay), fallback view, and recap telemetry."""

    def test_app_shows_arcade_fallback_when_module_missing(self, tmp_path):
        import app as app_module

        mock_st = MagicMock()
        mock_st.session_state = {}
        mock_st.button.return_value = True

        real_import_module = app_module.importlib.import_module

        def _missing_arcade_import(name: str, package=None):
            if name == "views.arcade_page":
                raise ModuleNotFoundError("No module named 'views.arcade_page'")
            return real_import_module(name, package)

        with (
            patch.object(app_module, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
        ):
            SessionManager.init_session_state()
            SessionManager.set_rater_id("alice")
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_gamification_policy("non_violent")
            SessionManager.set_gamification_view_mode("arcade")

            with patch.object(app_module.importlib, "import_module", side_effect=_missing_arcade_import):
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
            mock_st.info.assert_called_once()
            assert SessionManager.get_gamification_view_mode() == "qc"
            mock_st.rerun.assert_called_once()

    def test_app_routes_to_real_arcade_page_with_expected_kwargs(self, monkeypatch, tmp_path):
        import app as app_module
        import views.arcade_page as real_arcade_page

        mock_st = MagicMock()
        mock_st.session_state = {}
        expected_kwargs = {
            "rater_id": "alice",
            "policy": "non_violent",
            "arcade_only": False,
            "out_dir": str(tmp_path),
            "qc_pipeline": "fsqc",
            "qc_task": "FS_surface_workflow",
        }

        with (
            patch.object(app_module, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
        ):
            SessionManager.init_session_state()
            SessionManager.set_rater_id("alice")
            SessionManager.set_gamification_plugin_id("spy_fps")
            SessionManager.set_gamification_policy("non_violent")

            # Dynamically stubbed arcade module receives full kwargs
            called = {}
            fake_arcade = types.ModuleType("views.arcade_page")
            fake_arcade.show_arcade_page = lambda **kwargs: called.update(kwargs)
            monkeypatch.setitem(sys.modules, "views.arcade_page", fake_arcade)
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
            assert called == expected_kwargs

            # Real views.arcade_page module routes cleanly with identical kwargs
            monkeypatch.setitem(sys.modules, "views.arcade_page", real_arcade_page)
            SessionManager.set_gamification_view_mode("arcade")
            with patch.object(real_arcade_page, "show_arcade_page") as mock_real_arcade:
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
                mock_real_arcade.assert_called_once_with(**expected_kwargs)

    def test_main_suppresses_sidebar_and_autoplay_in_arcade_mode_and_hydrates_profile(self, tmp_path, monkeypatch):
        import main
        from components.qc_viewer import AUTOPLAY_RUN_CTX_KEY

        # Seed a persisted profile with custom panel_ratio
        store = RaterProfileStore.for_output_dir(tmp_path)
        profile = store.load("alice")
        profile.preferences.panel_ratio = 0.47
        store.save(profile)

        spy_plugin = _SpyGamificationPlugin()
        spy_host = GamificationHost(spy_plugin)

        state = {"current_page": 1, AUTOPLAY_RUN_CTX_KEY: {"stale": True}}
        mock_st = MagicMock()
        mock_st.session_state = state

        ctx = {
            "dataset_dir": str(tmp_path),
            "participant_list": str(tmp_path / "p.tsv"),
            "session_list": "ses-01",
            "qc_pipeline": "fsqc",
            "qc_task": "FS_preproc_workflow",
            "qc_tasks": ["FS_preproc_workflow"],
            "qc_config_path": str(tmp_path / "qc.json"),
            "out_dir": str(tmp_path),
            "total_participants": 1,
            "drop_duplicates": True,
            "participant_ids": ["sub-01"],
            "qc_cohort": [{"participant_id": "sub-01", "session_id": "ses-01"}],
            "rater_id": "alice",
            "gamification": "spy_fps",
            "gamification_policy": "standard",
            "arcade_only": True,
        }

        sidebar_called = []
        app_called = []
        hotkey_mounted = []

        with (
            patch.object(main, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
            patch.object(main, "get_cli_run_context", return_value=ctx),
            patch.object(main.GamificationHost, "from_spec", return_value=spy_host),
            patch.object(main, "render_sidebar_cohort_subjects", side_effect=lambda **kw: sidebar_called.append(kw)),
            patch.object(main, "mount_hotkey_router", side_effect=lambda **kw: hotkey_mounted.append(kw)),
            patch.object(main, "app", side_effect=lambda **kw: app_called.append(kw)),
        ):
            main.main()
            assert SessionManager.get_gamification_view_mode() == "arcade"
            assert SessionManager.get_gamification_profile().rater_id == "alice"
            assert SessionManager.get_gamification_panel_ratio() == 0.47

        assert sidebar_called == []
        assert hotkey_mounted == []
        assert AUTOPLAY_RUN_CTX_KEY not in state
        assert len(app_called) == 1
        assert any(getattr(e, "event_type", None) == "session_started" for e in spy_plugin.events)

    def test_main_dispatches_hotkey_and_plugin_actions_before_sidebar_and_app(self, tmp_path):
        import main

        order: list[str] = []
        state = {
            SESSION_KEYS["current_page"]: 1,
            SESSION_KEYS["landing_page_complete"]: True,
            SESSION_KEYS["sidebar_subject_search"]: "ses-01",
            "_qc_rating_cfg_by_task": {"anat_wf_qc": {"type": "single", "scale": ["PASS", "FAIL", "UNCERTAIN"], "facets": []}},
        }
        mock_st = MagicMock()
        mock_st.session_state = state

        ctx = {
            "dataset_dir": str(tmp_path),
            "participant_list": str(tmp_path / "p.tsv"),
            "session_list": "ses-01",
            "qc_pipeline": "fmriprep",
            "qc_task": "anat_wf_qc",
            "qc_tasks": ["anat_wf_qc"],
            "qc_config_path": str(tmp_path / "qc.json"),
            "out_dir": str(tmp_path),
            "total_participants": 2,
            "drop_duplicates": True,
            "participant_ids": ["sub-01", "sub-02"],
            "qc_cohort": [
                {"participant_id": "sub-01", "session_id": "ses-01"},
                {"participant_id": "sub-02", "session_id": "ses-01"},
            ],
            "rater_id": "rater1",
            "gamification": "none",
            "arcade_only": False,
        }

        def _fake_mount(**kwargs):
            order.append("hotkey_router")
            return {
                "seq": 1,
                "page_token": kwargs["page_token"],
                "action": "next_subject",
                "client_ts_ms": 1000,
                "page_dwell_ms": 2000,
            }

        def _fake_sidebar(**kwargs):
            order.append(f"sidebar:page={kwargs['navigation_kwargs']['current_page']}")
            assert state[SESSION_KEYS["hotkey_nav_triggered"]] is True

        def _fake_app(**kwargs):
            order.append(f"app:pid={kwargs['participant_id']}")

        with (
            patch.object(main, "st", mock_st),
            patch("managers.session_manager.st", mock_st),
            patch.object(main, "get_cli_run_context", return_value=ctx),
            patch.object(main, "mount_hotkey_router", side_effect=_fake_mount),
            patch.object(main, "render_sidebar_cohort_subjects", side_effect=_fake_sidebar),
            patch.object(main, "app", side_effect=_fake_app),
        ):
            main.main()

        assert order == ["hotkey_router", "sidebar:page=2", "app:pid=sub-02"]
        assert state[SESSION_KEYS["hotkey_last_seq"]] == 1

    def test_congratulations_page_emits_session_complete_mounts_recap_and_exports_sidecar(self, tmp_path):
        from views import congratulations_page

        spy_plugin = _SpyGamificationPlugin()
        spy_host = GamificationHost(spy_plugin)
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
            SessionManager.set_qc_session_id("20261230T200000Z")
            SessionManager.set_gamification_runtime(spy_host)
            SessionManager.set_gamification_plugin_id("spy_fps")

            congratulations_page.show_congratulations_page(
                qc_task="FS_preproc_workflow",
                out_dir=str(tmp_path),
                total_participants=1,
                drop_duplicates=True,
                cohort_complete=True,
                qc_tasks=["FS_preproc_workflow"],
                qc_pipeline="fsqc",
            )

        assert any(getattr(e, "event_type", None) == "session_completed" for e in spy_plugin.events)
        assert any(ctx.slot == SlotId.SUMMARY_RECAP for ctx in spy_plugin.rendered_slots)
        sidecar_files = list((tmp_path / "gamification").glob("*.json"))
        assert len(sidecar_files) == 1

    def test_default_gamification_none_leaves_null_host_and_zero_sidecar_writes(self, tmp_path):
        from views import congratulations_page

        null_host = GamificationHost(NullGamificationPlugin())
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
            SessionManager.set_gamification_runtime(null_host)
            congratulations_page.show_congratulations_page(
                qc_task="anat_wf_qc",
                out_dir=str(tmp_path),
                total_participants=1,
                drop_duplicates=True,
                cohort_complete=True,
                qc_tasks=["anat_wf_qc"],
                qc_pipeline="fmriprep",
            )

        assert not (tmp_path / "gamification").exists()
