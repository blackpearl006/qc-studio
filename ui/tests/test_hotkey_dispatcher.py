"""Unit tests for ui/input/dispatcher.py (100% Streamlit-free)."""

import sys

import pytest
from pydantic import ValidationError

from input.dispatcher import (
    ActionHandlers,
    HotkeyDispatcher,
    HotkeyEvent,
    should_mount_hotkey_router,
)
from input.keymap import InputMode

pytestmark = pytest.mark.unit


def _make_event(
    *,
    seq: int = 1,
    page_token: str = "p1",
    action: str = "rate_pass",
    combo: str = "1",
    tier: int = 2,
    phase: str = "keydown",
    input_mode: str | InputMode = InputMode.QC_NORMAL,
    source: str = "window",
    client_ts_ms: int = 1700000000000,
    page_dwell_ms: int = 2500,
    payload: dict | None = None,
) -> dict:
    return {
        "seq": seq,
        "page_token": page_token,
        "action": action,
        "combo": combo,
        "tier": tier,
        "phase": phase,
        "input_mode": input_mode,
        "source": source,
        "client_ts_ms": client_ts_ms,
        "page_dwell_ms": page_dwell_ms,
        "payload": payload or {},
    }


class TestMountGate:
    """Verify should_mount_hotkey_router truth table."""

    @pytest.mark.parametrize(
        "landing_complete, on_qc_viewer_page, in_arcade_mode, expected",
        [
            (True, True, False, True),
            (False, True, False, False),
            (True, False, False, False),
            (True, True, True, False),
            (False, False, False, False),
            (False, True, True, False),
            (True, False, True, False),
            (False, False, True, False),
        ],
    )
    def test_mount_gate_truth_table(self, landing_complete, on_qc_viewer_page, in_arcade_mode, expected):
        assert should_mount_hotkey_router(landing_complete, on_qc_viewer_page, in_arcade_mode) is expected


class TestHotkeyEventModel:
    """Verify HotkeyEvent Pydantic v2 schema validation."""

    def test_parses_string_and_enum_input_modes(self):
        ev_str = HotkeyEvent.model_validate(_make_event(input_mode="VIEWER_3D_FOCUSED"))
        ev_enum = HotkeyEvent.model_validate(_make_event(input_mode=InputMode.MODAL_OVERLAY))
        assert ev_str.input_mode == InputMode.VIEWER_3D_FOCUSED
        assert ev_enum.input_mode == InputMode.MODAL_OVERLAY

    @pytest.mark.parametrize(
        "override",
        [
            {"seq": 0},
            {"seq": -3},
            {"page_token": ""},
            {"action": "   "},
            {"client_ts_ms": -1},
            {"page_dwell_ms": -10},
            {"input_mode": "UNKNOWN_MODE"},
            {"tier": 3},
        ],
    )
    def test_rejects_invalid_event_fields(self, override):
        with pytest.raises(ValidationError):
            HotkeyEvent.model_validate(_make_event(**override))


class TestDeduplicationAndPageToken:
    """Verify monotonic seq deduplication and stale page_token rejection."""

    def test_rejects_empty_and_malformed_events(self):
        dispatcher = HotkeyDispatcher()
        assert dispatcher.dispatch(None, expected_page_token="p1").reason == "empty_event"
        assert dispatcher.dispatch({"bad": "shape"}, expected_page_token="p1").reason == "invalid_event"
        assert dispatcher.dispatch("not-a-dict", expected_page_token="p1").reason == "invalid_event"

    def test_rejects_tier1_events_in_python_dispatcher(self):
        dispatcher = HotkeyDispatcher()
        res = dispatcher.dispatch(_make_event(seq=1, tier=1, action="reset_zoom"), expected_page_token="p1")
        assert res.handled is False
        assert res.reason == "tier1_client_only"
        assert dispatcher.last_seq == 0

    def test_enforces_strictly_monotonic_seq_and_state_roundtrip(self):
        called = []
        handlers = ActionHandlers(on_rate=lambda rating, ev: called.append((rating, ev.seq)))
        dispatcher = HotkeyDispatcher(handlers=handlers)

        r1 = dispatcher.dispatch(_make_event(seq=1, action="rate_pass"), expected_page_token="p1")
        r_dup = dispatcher.dispatch(_make_event(seq=1, action="rate_pass"), expected_page_token="p1")
        r_old = dispatcher.dispatch(_make_event(seq=1, action="rate_fail"), expected_page_token="p1")
        r2 = dispatcher.dispatch(_make_event(seq=5, action="rate_fail"), expected_page_token="p1")
        r_back = dispatcher.dispatch(_make_event(seq=4, action="rate_uncertain"), expected_page_token="p1")

        assert r1.handled is True
        assert r_dup.handled is False and r_dup.reason == "duplicate_or_stale_seq"
        assert r_old.handled is False and r_old.reason == "duplicate_or_stale_seq"
        assert r2.handled is True
        assert r_back.handled is False and r_back.reason == "duplicate_or_stale_seq"
        assert called == [("PASS", 1), ("FAIL", 5)]

        # Rehydrate across simulated Streamlit rerun via snapshot_state/from_state.
        restored = HotkeyDispatcher.from_state(dispatcher.snapshot_state(), handlers=handlers)
        assert restored.last_seq == 5
        assert restored.dispatch(_make_event(seq=5), expected_page_token="p1").reason == "duplicate_or_stale_seq"
        assert restored.dispatch(_make_event(seq=6, action="rate_uncertain"), expected_page_token="p1").handled is True
        assert called[-1] == ("UNCERTAIN", 6)

    def test_rejects_stale_page_token_and_advances_seq(self):
        called = []
        dispatcher = HotkeyDispatcher(handlers=ActionHandlers(on_next_subject=lambda ev: called.append(ev.seq)))

        res = dispatcher.dispatch(_make_event(seq=10, page_token="page-old", action="next_subject"), expected_page_token="page-new")
        assert res.handled is False
        assert res.reason == "stale_page_token"
        assert dispatcher.last_seq == 10
        assert called == []

        # Replaying seq 10 on the new page is still blocked by monotonic seq.
        replay = dispatcher.dispatch(_make_event(seq=10, page_token="page-new", action="next_subject"), expected_page_token="page-new")
        assert replay.handled is False
        assert replay.reason == "duplicate_or_stale_seq"


class TestPriorityModeAndKillSwitch:
    """Verify priority stack enforcement and enabled/gamification toggles."""

    def test_blocked_editable_permits_only_escape_and_mod_enter(self):
        commits = []
        escapes = []
        rates = []
        dispatcher = HotkeyDispatcher(
            handlers=ActionHandlers(
                on_commit_and_next=lambda ev: commits.append(ev.combo),
                on_escape_or_blur=lambda ev: escapes.append(ev.seq),
                on_rate=lambda rating, ev: rates.append(rating),
            )
        )

        # Rate and plain Enter blocked in BLOCKED_EDITABLE
        r_rate = dispatcher.dispatch(
            _make_event(seq=1, action="rate_pass", combo="1", input_mode=InputMode.BLOCKED_EDITABLE),
            expected_page_token="p1",
        )
        r_plain_enter = dispatcher.dispatch(
            _make_event(seq=2, action="commit_and_next", combo="Enter", input_mode=InputMode.BLOCKED_EDITABLE),
            expected_page_token="p1",
        )
        assert r_rate.handled is False and r_rate.reason == "blocked_by_blocked_editable"
        assert r_plain_enter.handled is False and r_plain_enter.reason == "blocked_by_blocked_editable"

        # Mod+Enter and Esc permitted in BLOCKED_EDITABLE
        r_mod_enter = dispatcher.dispatch(
            _make_event(seq=3, action="commit_and_next", combo="Mod+Enter", input_mode=InputMode.BLOCKED_EDITABLE),
            expected_page_token="p1",
        )
        r_esc = dispatcher.dispatch(
            _make_event(seq=4, action="escape_or_blur", combo="Esc", input_mode=InputMode.BLOCKED_EDITABLE),
            expected_page_token="p1",
        )
        assert r_mod_enter.handled is True
        assert r_esc.handled is True
        assert r_esc.focus_directive == {"seq": 1, "target": "blur"}
        assert commits == ["Mod+Enter"]
        assert escapes == [4]
        assert rates == []

    def test_server_modal_overlay_overrides_client_qc_normal(self):
        rates = []
        escapes = []
        dispatcher = HotkeyDispatcher(
            handlers=ActionHandlers(
                on_rate=lambda r, ev: rates.append(r),
                on_escape_or_blur=lambda ev: escapes.append(ev.seq),
            )
        )

        # Client claims QC_NORMAL, server knows MODAL_OVERLAY is open.
        blocked = dispatcher.dispatch(
            _make_event(seq=1, action="rate_pass", input_mode=InputMode.QC_NORMAL),
            expected_page_token="p1",
            current_mode=InputMode.MODAL_OVERLAY,
        )
        assert blocked.handled is False
        assert blocked.reason == "blocked_by_modal_overlay"
        assert blocked.effective_mode == InputMode.MODAL_OVERLAY

        esc = dispatcher.dispatch(
            _make_event(seq=2, action="escape_or_blur", combo="Esc", input_mode=InputMode.QC_NORMAL),
            expected_page_token="p1",
            current_mode=InputMode.MODAL_OVERLAY,
        )
        assert esc.handled is True
        assert escapes == [2]
        assert rates == []

    def test_viewer_3d_focused_allows_only_forwarded_actions(self):
        events = []
        dispatcher = HotkeyDispatcher(
            handlers=ActionHandlers(
                on_rate=lambda r, ev: events.append(("rate", r)),
                on_prev_subject=lambda ev: events.append(("prev",)),
                on_toggle_autoplay=lambda ev: events.append(("autoplay",)),
            )
        )

        assert (
            dispatcher.dispatch(
                _make_event(seq=1, action="rate_fail", combo="2", input_mode=InputMode.VIEWER_3D_FOCUSED, source="iframe"),
                expected_page_token="p1",
            ).handled
            is True
        )
        assert (
            dispatcher.dispatch(
                _make_event(seq=2, action="prev_subject", combo="Alt+Left", input_mode=InputMode.VIEWER_3D_FOCUSED, source="iframe"),
                expected_page_token="p1",
            ).handled
            is True
        )
        blocked = dispatcher.dispatch(
            _make_event(seq=3, action="toggle_autoplay", combo="Space", input_mode=InputMode.VIEWER_3D_FOCUSED, source="iframe"),
            expected_page_token="p1",
        )
        assert blocked.handled is False
        assert blocked.reason == "blocked_by_viewer_3d_focused"
        assert events == [("rate", "FAIL"), ("prev",)]

    def test_gamification_mode_and_alt_g_toggle(self):
        log = []
        dispatcher = HotkeyDispatcher(
            handlers=ActionHandlers(
                on_rate=lambda r, ev: log.append(("rate", r)),
                on_bulk_rate=lambda r, ev: log.append(("bulk", r)),
                on_undo_last_action=lambda ev: log.append(("undo",)),
                on_toggle_gamification_keys=lambda ev: log.append(("toggle_game",)),
            )
        )

        # In GAMIFICATION_MODE (cortex_range), '1' belongs to FPS Pistol (Tier 1), so Tier 2 rate_pass is blocked.
        r_blocked = dispatcher.dispatch(
            _make_event(seq=1, action="rate_pass", combo="1", input_mode=InputMode.GAMIFICATION_MODE),
            expected_page_token="p1",
            active_game_id="cortex_range",
        )
        assert r_blocked.handled is False
        assert r_blocked.reason == "blocked_by_gamification_mode"

        # Undo ('Z') and bulk override ('Shift+2') succeed in FPS mode.
        assert (
            dispatcher.dispatch(
                _make_event(seq=2, action="undo_last_action", combo="Z", input_mode=InputMode.GAMIFICATION_MODE),
                expected_page_token="p1",
                active_game_id="cortex_range",
            ).handled
            is True
        )
        assert (
            dispatcher.dispatch(
                _make_event(seq=3, action="bulk_rate_fail", combo="Shift+2", input_mode=InputMode.GAMIFICATION_MODE),
                expected_page_token="p1",
                active_game_id="cortex_range",
            ).handled
            is True
        )

        # Alt+G turns off game keys -> falls back to QC_NORMAL where rate_pass works and undo_last_action is blocked.
        assert (
            dispatcher.dispatch(
                _make_event(seq=4, action="toggle_gamification_keys", combo="Alt+G", input_mode=InputMode.GAMIFICATION_MODE),
                expected_page_token="p1",
                active_game_id="cortex_range",
            ).handled
            is True
        )
        assert dispatcher.gamification_keys_enabled is False

        assert (
            dispatcher.dispatch(
                _make_event(seq=5, action="rate_pass", combo="1", input_mode=InputMode.GAMIFICATION_MODE),
                expected_page_token="p1",
                active_game_id="cortex_range",
            ).handled
            is True
        )
        r_undo_blocked = dispatcher.dispatch(
            _make_event(seq=6, action="undo_last_action", combo="Z", input_mode=InputMode.GAMIFICATION_MODE),
            expected_page_token="p1",
            active_game_id="cortex_range",
        )
        assert r_undo_blocked.handled is False
        assert r_undo_blocked.effective_mode == InputMode.QC_NORMAL
        assert log == [("undo",), ("bulk", "FAIL"), ("toggle_game",), ("rate", "PASS")]

    def test_kill_switch_blocks_actions_and_supports_reenable_toggle(self):
        toggled = []
        rated = []
        dispatcher = HotkeyDispatcher(
            handlers=ActionHandlers(
                on_toggle_hotkeys_enabled=lambda ev: toggled.append(ev.seq),
                on_rate=lambda r, ev: rated.append(r),
            )
        )

        # Alt+Shift+H disables hotkeys
        r_off = dispatcher.dispatch(_make_event(seq=1, action="toggle_hotkeys_enabled", combo="Alt+Shift+H"), expected_page_token="p1")
        assert r_off.handled is True
        assert dispatcher.enabled is False

        # Subsequent actions blocked
        r_blocked = dispatcher.dispatch(_make_event(seq=2, action="rate_pass", combo="1"), expected_page_token="p1")
        assert r_blocked.handled is False
        assert r_blocked.reason == "hotkeys_disabled"

        # Alt+Shift+H re-enables hotkeys
        r_on = dispatcher.dispatch(_make_event(seq=3, action="toggle_hotkeys_enabled", combo="Alt+Shift+H"), expected_page_token="p1")
        assert r_on.handled is True
        assert dispatcher.enabled is True

        r_ok = dispatcher.dispatch(_make_event(seq=4, action="rate_pass", combo="1"), expected_page_token="p1")
        assert r_ok.handled is True
        assert toggled == [1, 3]
        assert rated == ["PASS"]

        # When allow_reenable_shortcut=False, even Alt+Shift+H is blocked while disabled.
        locked = HotkeyDispatcher(enabled=False, allow_reenable_shortcut=False)
        r_locked = locked.dispatch(_make_event(seq=1, action="toggle_hotkeys_enabled", combo="Alt+Shift+H"), expected_page_token="p1")
        assert r_locked.handled is False
        assert r_locked.reason == "hotkeys_disabled"


class TestAllActionHandlersDispatch:
    """Verify every canonical Tier-2 action invokes its injected callback cleanly."""

    def test_dispatches_all_core_and_game_actions(self):
        log = []
        handlers = ActionHandlers(
            on_rate=lambda rating, ev: log.append(("rate", rating)),
            on_bulk_rate=lambda rating, ev: log.append(("bulk_rate", rating)),
            on_prev_subject=lambda ev: log.append(("prev_subject",)),
            on_next_subject=lambda ev: log.append(("next_subject",)),
            on_commit_and_next=lambda ev: log.append(("commit_and_next", ev.page_dwell_ms)),
            on_facet_step=lambda delta, ev: log.append(("facet_step", delta)),
            on_task_step=lambda delta, ev: log.append(("task_step", delta)),
            on_toggle_autoplay=lambda ev: log.append(("toggle_autoplay",)),
            on_focus_notes=lambda ev: log.append(("focus_notes",)),
            on_toggle_reference_guide=lambda ev: log.append(("toggle_reference_guide",)),
            on_toggle_mute=lambda ev: log.append(("toggle_mute",)),
            on_create_checkpoint=lambda ev: log.append(("create_checkpoint",)),
            on_toggle_cheatsheet=lambda ev: log.append(("toggle_cheatsheet",)),
            on_escape_or_blur=lambda ev: log.append(("escape_or_blur",)),
            on_undo_last_action=lambda ev: log.append(("undo_last_action",)),
        )
        dispatcher = HotkeyDispatcher(handlers=handlers)

        core_actions = [
            ("rate_pass", "1"),
            ("rate_fail", "2"),
            ("rate_uncertain", "3"),
            ("bulk_rate_pass", "Shift+1"),
            ("bulk_rate_fail", "Shift+2"),
            ("bulk_rate_uncertain", "Shift+3"),
            ("prev_subject", "ArrowLeft"),
            ("next_subject", "ArrowRight"),
            ("commit_and_next", "Enter"),
            ("facet_prev", "ArrowUp"),
            ("facet_next", "ArrowDown"),
            ("task_prev", "["),
            ("task_next", "]"),
            ("toggle_autoplay", "Space"),
            ("focus_notes", "n"),
            ("toggle_reference_guide", "g"),
            ("toggle_mute", "m"),
            ("create_checkpoint", "Mod+Shift+S"),
            ("toggle_cheatsheet", "?"),
            ("escape_or_blur", "Esc"),
        ]
        seq = 0
        focus_directives = []
        for action, combo in core_actions:
            seq += 1
            res = dispatcher.dispatch(
                _make_event(seq=seq, action=action, combo=combo, page_dwell_ms=3000),
                expected_page_token="p1",
            )
            assert res.handled is True, f"Failed to handle {action}: {res}"
            if res.focus_directive is not None:
                focus_directives.append(res.focus_directive)

        # NeuroRunner Emergency Detour maps to on_bulk_rate("FAIL") and undo maps to on_undo_last_action.
        seq += 1
        assert (
            dispatcher.dispatch(
                _make_event(seq=seq, action="runner_emergency_detour", combo="Shift+ArrowDown", input_mode=InputMode.GAMIFICATION_MODE),
                expected_page_token="p1",
                active_game_id="neuro_runner",
            ).handled
            is True
        )
        seq += 1
        assert (
            dispatcher.dispatch(
                _make_event(seq=seq, action="undo_last_action", combo="Z", input_mode=InputMode.GAMIFICATION_MODE),
                expected_page_token="p1",
                active_game_id="neuro_runner",
            ).handled
            is True
        )

        assert focus_directives == [
            {"seq": 1, "target": "notes"},
            {"seq": 2, "target": "blur"},
        ]
        assert log == [
            ("rate", "PASS"),
            ("rate", "FAIL"),
            ("rate", "UNCERTAIN"),
            ("bulk_rate", "PASS"),
            ("bulk_rate", "FAIL"),
            ("bulk_rate", "UNCERTAIN"),
            ("prev_subject",),
            ("next_subject",),
            ("commit_and_next", 3000),
            ("facet_step", -1),
            ("facet_step", 1),
            ("task_step", -1),
            ("task_step", 1),
            ("toggle_autoplay",),
            ("focus_notes",),
            ("toggle_reference_guide",),
            ("toggle_mute",),
            ("create_checkpoint",),
            ("toggle_cheatsheet",),
            ("escape_or_blur",),
            ("bulk_rate", "FAIL"),
            ("undo_last_action",),
        ]

    def test_unregistered_handler_returns_unhandled_action(self):
        dispatcher = HotkeyDispatcher(handlers=ActionHandlers())
        res = dispatcher.dispatch(_make_event(seq=1, action="create_checkpoint", combo="Mod+Shift+S"), expected_page_token="p1")
        assert res.handled is False
        assert res.reason == "unhandled_action"

    def test_dispatcher_module_does_not_import_streamlit(self):
        # Verify ui/input/dispatcher.py has zero runtime dependency on streamlit.
        import inspect
        import input.dispatcher as dispatcher_mod

        src = inspect.getsource(dispatcher_mod)
        assert "import streamlit" not in src
        assert "from streamlit" not in src
        assert "streamlit" not in getattr(dispatcher_mod, "__dict__", {})
        assert "input.dispatcher" in sys.modules
