"""Unit tests for ui/input/keymap.py."""

import json

import pytest

from input.keymap import (
    CORTEX_RANGE_KEYMAP_SPEC,
    INPUT_MODE_PRIORITY_ORDER,
    NEURO_RUNNER_KEYMAP_SPEC,
    NIIVUE_RESERVED_KEYS,
    GameKeymapSpec,
    InputMode,
    KeyBinding,
    KeymapRegistry,
    KeymapValidationError,
    build_client_keymap_payload,
    normalize_combo,
    validate_binding,
)

pytestmark = pytest.mark.unit


class TestInputModePriority:
    """Verify strict InputMode priority ordering."""

    def test_priority_inequality_chain(self):
        assert InputMode.BLOCKED_EDITABLE > InputMode.MODAL_OVERLAY > InputMode.VIEWER_3D_FOCUSED > InputMode.GAMIFICATION_MODE > InputMode.QC_NORMAL

    def test_priority_order_tuple_descending(self):
        assert INPUT_MODE_PRIORITY_ORDER == (
            InputMode.BLOCKED_EDITABLE,
            InputMode.MODAL_OVERLAY,
            InputMode.VIEWER_3D_FOCUSED,
            InputMode.GAMIFICATION_MODE,
            InputMode.QC_NORMAL,
        )


class TestComboNormalization:
    """Verify canonical key combination parsing."""

    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("1", ((), "1")),
            ("Shift+1", (("Shift",), "1")),
            ("Alt+Left", (("Alt",), "ArrowLeft")),
            ("alt+arrowleft", (("Alt",), "ArrowLeft")),
            ("Alt+Right", (("Alt",), "ArrowRight")),
            ("Shift+Mod+S", (("Mod", "Shift"), "s")),
            ("Mod+Shift+S", (("Mod", "Shift"), "s")),
            ("Esc", ((), "Escape")),
            ("Escape", ((), "Escape")),
            ("Space", ((), "Space")),
            (" ", ((), "Space")),
            ("?", ((), "?")),
            ("[", ((), "[")),
            ("]", ((), "]")),
            ("Alt+Shift+H", (("Alt", "Shift"), "h")),
            ("Alt+G", (("Alt",), "g")),
            ("Shift+F", (("Shift",), "f")),
            ("F", ((), "f")),
            ("Shift+ArrowDown", (("Shift",), "ArrowDown")),
            ("f6", ((), "F6")),
        ],
    )
    def test_normalize_valid_combos(self, raw, expected):
        assert normalize_combo(raw) == expected

    @pytest.mark.parametrize("bad", ["", "   ", "Shift+", "+1", "Super+1", "Shift+Shift+1", "Mod", "UnknownKey"])
    def test_normalize_invalid_combos_rejected(self, bad):
        with pytest.raises(KeymapValidationError):
            normalize_combo(bad)


class TestStartupValidator:
    """Verify Streamlit, browser, NiiVue, tier, and duplicate validation guardrails."""

    @pytest.mark.parametrize(
        "combo",
        [
            "r",
            "R",
            "Shift+r",
            "Alt+R",
            "Ctrl+r",
            "Meta+R",
            "Mod+r",
            "Mod+Shift+r",
            "c",
            "C",
            "Shift+c",
            "Alt+C",
            "Ctrl+c",
            "Meta+C",
            "Mod+c",
            "Mod+Shift+c",
        ],
    )
    def test_rejects_streamlit_reserved_r_and_c_with_or_without_modifiers(self, combo):
        binding = KeyBinding(combo=combo, action="bad_action")
        with pytest.raises(KeymapValidationError, match="Streamlit-reserved"):
            validate_binding(binding)

    @pytest.mark.parametrize(
        "combo",
        [
            "Mod+T",
            "Mod+W",
            "Mod+N",
            "Mod+R",
            "Mod+L",
            "Mod+P",
            "Mod+S",
            "Ctrl+t",
            "Meta+w",
            "Ctrl+s",
            "Meta+l",
            "F1",
            "F2",
            "F3",
            "F4",
            "F5",
            "F6",
            "Shift+F1",
            "Alt+F4",
            "Mod+F5",
        ],
    )
    def test_rejects_browser_reserved_combos_and_f1_to_f6(self, combo):
        binding = KeyBinding(combo=combo, action="bad_browser_combo")
        with pytest.raises(KeymapValidationError):
            validate_binding(binding)

    def test_allows_mod_shift_s_for_checkpoint(self):
        binding = KeyBinding(combo="Mod+Shift+S", action="create_checkpoint")
        assert validate_binding(binding) == (("Mod", "Shift"), "s")

    def test_rejects_tier2_repeat_or_keyup(self):
        with pytest.raises(KeymapValidationError, match="allow_repeat"):
            validate_binding(KeyBinding(combo="1", action="rate_pass", tier=2, allow_repeat=True))
        with pytest.raises(KeymapValidationError, match="emit_keyup"):
            validate_binding(KeyBinding(combo="1", action="rate_pass", tier=2, emit_keyup=True))

    @pytest.mark.parametrize("key", sorted(NIIVUE_RESERVED_KEYS - {"c"}))
    def test_rejects_forwarding_bare_niivue_reserved_keys(self, key):
        binding = KeyBinding(combo=key, action="hijack_niivue", forward_from_3d_viewer=True)
        with pytest.raises(KeymapValidationError, match="NiiVue-reserved"):
            validate_binding(binding)

    def test_rejects_duplicate_bindings_in_core_mode(self):
        dup = (
            KeyBinding(combo="Esc", action="escape_one"),
            KeyBinding(combo="Escape", action="escape_two"),
        )
        with pytest.raises(KeymapValidationError, match="Duplicate binding"):
            KeymapRegistry(core_bindings=dup)

    def test_rejects_duplicate_bindings_in_same_game_spec(self):
        registry = KeymapRegistry.default()
        bad_spec = GameKeymapSpec(
            plugin_id="dup_game",
            display_name="DUP",
            bindings=(
                KeyBinding(combo="1", action="slot_one", scope=InputMode.GAMIFICATION_MODE, tier=1),
                KeyBinding(combo="1", action="slot_one_dup", scope=InputMode.GAMIFICATION_MODE, tier=1),
            ),
        )
        with pytest.raises(KeymapValidationError, match="Duplicate binding"):
            registry.register_game_spec(bad_spec)

    def test_rejects_game_spec_hijacking_global_protected_binding(self):
        registry = KeymapRegistry.default()
        bad_spec = GameKeymapSpec(
            plugin_id="rogue_game",
            display_name="ROGUE",
            bindings=(KeyBinding(combo="n", action="steal_notes_key", scope=InputMode.GAMIFICATION_MODE, tier=1),),
        )
        with pytest.raises(KeymapValidationError, match="cannot hijack protected global binding"):
            registry.register_game_spec(bad_spec)


class TestCanonicalKeymapCoverage:
    """Verify the exact reconciled keymap from implementation_plan.md."""

    def test_core_qc_and_global_bindings_complete(self):
        registry = KeymapRegistry.default()
        expected = {
            "1": "rate_pass",
            "2": "rate_fail",
            "3": "rate_uncertain",
            "Shift+1": "bulk_rate_pass",
            "Shift+2": "bulk_rate_fail",
            "Shift+3": "bulk_rate_uncertain",
            "ArrowLeft": "prev_subject",
            "ArrowRight": "next_subject",
            "Alt+Left": "prev_subject",
            "Alt+Right": "next_subject",
            "ArrowUp": "facet_prev",
            "ArrowDown": "facet_next",
            "[": "task_prev",
            "]": "task_next",
            "Enter": "commit_and_next",
            "Space": "toggle_autoplay",
            "n": "focus_notes",
            "t": "walkie_talkie_ptt",
            "g": "toggle_reference_guide",
            "0": "reset_zoom",
            "m": "toggle_mute",
            "Mod+Shift+S": "create_checkpoint",
            "?": "toggle_cheatsheet",
            "Esc": "escape_or_blur",
            "Alt+Shift+H": "toggle_hotkeys_enabled",
            "Alt+G": "toggle_gamification_keys",
        }
        for combo, expected_action in expected.items():
            resolved = registry.resolve_binding(combo, InputMode.QC_NORMAL)
            assert resolved is not None, f"Missing Core QC binding for {combo}"
            assert resolved.action == expected_action

    def test_cortex_range_fps_bindings_complete(self):
        registry = KeymapRegistry.default()
        expected = {
            "1": ("fps_equip_pistol", 1),
            "2": ("fps_equip_rifle", 1),
            "3": ("fps_equip_sniper", 1),
            "4": ("fps_cycle_heavy", 1),
            "W": ("fps_aim_up", 1),
            "A": ("fps_aim_left", 1),
            "S": ("fps_aim_down", 1),
            "D": ("fps_aim_right", 1),
            "F": ("fps_fire", 1),
            "Shift+F": ("fps_scope_fire", 1),
            "Q": ("fps_camera_prev", 1),
            "E": ("fps_camera_next", 1),
            "X": ("fps_flip_hemisphere", 1),
            "Z": ("undo_last_action", 2),
            "Space": ("fps_pause_motion", 1),
        }
        for combo, (action, tier) in expected.items():
            resolved = registry.resolve_binding(combo, InputMode.GAMIFICATION_MODE, active_game_id="cortex_range")
            assert resolved is not None, f"Missing FPS binding for {combo}"
            assert resolved.action == action
            assert resolved.tier == tier

        # Direct bulk overrides and global keys remain reachable in FPS mode.
        assert registry.resolve_binding("Shift+1", InputMode.GAMIFICATION_MODE, active_game_id="cortex_range").action == "bulk_rate_pass"
        assert registry.resolve_binding("Enter", InputMode.GAMIFICATION_MODE, active_game_id="cortex_range").action == "commit_and_next"
        assert registry.resolve_binding("Alt+G", InputMode.GAMIFICATION_MODE, active_game_id="cortex_range").action == "toggle_gamification_keys"
        assert registry.resolve_binding("Q", InputMode.GAMIFICATION_MODE, active_game_id="cortex_range").description == (
            "Previous view of current subject (tab + 3D)"
        )
        assert registry.resolve_binding("E", InputMode.GAMIFICATION_MODE, active_game_id="cortex_range").description == (
            "Next view of current subject (tab + 3D)"
        )

    def test_neuro_runner_bindings_complete(self):
        registry = KeymapRegistry.default()
        expected = {
            "A": ("runner_lane_left", 1),
            "D": ("runner_lane_right", 1),
            "1": ("runner_select_lane_1", 1),
            "2": ("runner_select_lane_2", 1),
            "3": ("runner_select_lane_3", 1),
            "4": ("runner_select_lane_4", 1),
            "5": ("runner_select_lane_5", 1),
            "6": ("runner_select_lane_6", 1),
            "Shift+ArrowDown": ("runner_emergency_detour", 2),
            "Enter": ("commit_and_next", 2),
            "Space": ("runner_brake_toggle", 1),
            "Z": ("undo_last_action", 2),
        }
        for combo, (action, tier) in expected.items():
            resolved = registry.resolve_binding(combo, InputMode.GAMIFICATION_MODE, active_game_id="neuro_runner")
            assert resolved is not None, f"Missing NeuroRunner binding for {combo}"
            assert resolved.action == action
            assert resolved.tier == tier

    def test_mode_resolution_guards(self):
        registry = KeymapRegistry.default()

        # BLOCKED_EDITABLE allows only Esc and Mod+Enter.
        assert registry.resolve_binding("Esc", InputMode.BLOCKED_EDITABLE).action == "escape_or_blur"
        assert registry.resolve_binding("Mod+Enter", InputMode.BLOCKED_EDITABLE).action == "commit_and_next"
        assert registry.resolve_binding("Enter", InputMode.BLOCKED_EDITABLE) is None
        assert registry.resolve_binding("1", InputMode.BLOCKED_EDITABLE) is None

        # MODAL_OVERLAY allows only Esc.
        assert registry.resolve_binding("Esc", InputMode.MODAL_OVERLAY).action == "escape_or_blur"
        assert registry.resolve_binding("Mod+Enter", InputMode.MODAL_OVERLAY) is None
        assert registry.resolve_binding("1", InputMode.MODAL_OVERLAY) is None

        # VIEWER_3D_FOCUSED preserves NiiVue keys and forwards 1/2/3, Alt+Left/Right, Esc.
        for nv_key in ("v", "c", "h", "j", "k", "l"):
            assert registry.resolve_binding(nv_key, InputMode.VIEWER_3D_FOCUSED) is None
        assert registry.resolve_binding("1", InputMode.VIEWER_3D_FOCUSED).action == "rate_pass"
        assert registry.resolve_binding("2", InputMode.VIEWER_3D_FOCUSED).action == "rate_fail"
        assert registry.resolve_binding("3", InputMode.VIEWER_3D_FOCUSED).action == "rate_uncertain"
        assert registry.resolve_binding("Alt+Left", InputMode.VIEWER_3D_FOCUSED).action == "prev_subject"
        assert registry.resolve_binding("Alt+Right", InputMode.VIEWER_3D_FOCUSED).action == "next_subject"
        assert registry.resolve_binding("Esc", InputMode.VIEWER_3D_FOCUSED).action == "escape_or_blur"
        assert registry.resolve_binding("ArrowLeft", InputMode.VIEWER_3D_FOCUSED) is None


class TestClientPayloadSerialization:
    """Verify build_client_keymap_payload serialization and validation."""

    def test_payload_core_qc_only_json_serializable(self):
        payload = build_client_keymap_payload(None)
        round_tripped = json.loads(json.dumps(payload))

        assert round_tripped["version"] == 1
        assert round_tripped["hotkeys_enabled"] is True
        assert round_tripped["gamification_keys_enabled"] is False
        assert round_tripped["active_game_id"] is None
        assert round_tripped["game_bindings"] == []
        assert round_tripped["mode_priority"] == [m.name for m in INPUT_MODE_PRIORITY_ORDER]
        assert set(round_tripped["niivue_preserved_keys"]) == NIIVUE_RESERVED_KEYS
        assert {b["canonical_combo"] for b in round_tripped["editable_allowed_bindings"]} == {"Escape", "Mod+Enter"}
        assert {b["canonical_combo"] for b in round_tripped["modal_allowed_bindings"]} == {"Escape"}

    def test_payload_with_fps_spec_and_plugin_id(self):
        payload_by_id = build_client_keymap_payload("cortex_range")
        payload_by_spec = build_client_keymap_payload(CORTEX_RANGE_KEYMAP_SPEC)
        assert payload_by_id == payload_by_spec
        assert payload_by_id["gamification_keys_enabled"] is True
        assert payload_by_id["active_game_id"] == "cortex_range"
        assert payload_by_id["active_game_label"] == "FPS KEYS"
        assert len(payload_by_id["game_bindings"]) == len(CORTEX_RANGE_KEYMAP_SPEC.bindings)

    def test_payload_with_neuro_runner_and_toggles(self):
        payload = build_client_keymap_payload(NEURO_RUNNER_KEYMAP_SPEC, hotkeys_enabled=False, gamification_keys_enabled=False)
        assert payload["hotkeys_enabled"] is False
        assert payload["gamification_keys_enabled"] is False
        assert payload["active_game_id"] == "neuro_runner"
        assert len(payload["game_bindings"]) == len(NEURO_RUNNER_KEYMAP_SPEC.bindings)

    def test_payload_rejects_unknown_plugin_id_and_invalid_inline_spec(self):
        with pytest.raises(KeymapValidationError, match="Unknown game keymap"):
            build_client_keymap_payload("nonexistent_plugin")

        bad_spec = GameKeymapSpec(
            plugin_id="bad_inline",
            display_name="BAD",
            bindings=(KeyBinding(combo="r", action="reload_crash", scope=InputMode.GAMIFICATION_MODE, tier=1),),
        )
        with pytest.raises(KeymapValidationError, match="Streamlit-reserved"):
            build_client_keymap_payload(bad_spec)
