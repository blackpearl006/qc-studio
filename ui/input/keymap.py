"""Canonical keymap registry, priority modes, and startup validation for QC-Studio.

Defines the collision-free Two-Tier input keymap shared by the Python dispatcher
and the frameless ``st.components.v2`` client hotkey router.
"""

from __future__ import annotations

from enum import IntEnum
import re
from typing import Any, Iterable, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class InputMode(IntEnum):
    """Strict input routing priority stack (higher integer value = higher priority).

    Priority order:
    ``BLOCKED_EDITABLE > MODAL_OVERLAY > VIEWER_3D_FOCUSED > GAMIFICATION_MODE > QC_NORMAL``.
    """

    QC_NORMAL = 10
    GAMIFICATION_MODE = 20
    VIEWER_3D_FOCUSED = 30
    MODAL_OVERLAY = 40
    BLOCKED_EDITABLE = 50


INPUT_MODE_PRIORITY_ORDER: tuple[InputMode, ...] = (
    InputMode.BLOCKED_EDITABLE,
    InputMode.MODAL_OVERLAY,
    InputMode.VIEWER_3D_FOCUSED,
    InputMode.GAMIFICATION_MODE,
    InputMode.QC_NORMAL,
)

# Canonical modifier ordering used for deduplication and client serialization.
_MODIFIER_ORDER: tuple[str, ...] = ("Mod", "Ctrl", "Meta", "Alt", "Shift")
_MODIFIER_ALIASES: dict[str, str] = {
    "mod": "Mod",
    "cmdorctrl": "Mod",
    "ctrlormeta": "Mod",
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "meta": "Meta",
    "cmd": "Meta",
    "command": "Meta",
    "alt": "Alt",
    "option": "Alt",
    "opt": "Alt",
    "shift": "Shift",
}

_KEY_ALIASES: dict[str, str] = {
    "esc": "Escape",
    "escape": "Escape",
    "enter": "Enter",
    "return": "Enter",
    "space": "Space",
    "spacebar": "Space",
    " ": "Space",
    "left": "ArrowLeft",
    "arrowleft": "ArrowLeft",
    "right": "ArrowRight",
    "arrowright": "ArrowRight",
    "up": "ArrowUp",
    "arrowup": "ArrowUp",
    "down": "ArrowDown",
    "arrowdown": "ArrowDown",
    "tab": "Tab",
    "backspace": "Backspace",
    "delete": "Delete",
    "del": "Delete",
}

_FUNCTION_KEY_RE = re.compile(r"^f([1-9]|1[0-2])$", re.IGNORECASE)

# Streamlit permanently reserves R (rerun) and C (clear cache) across all modifiers.
STREAMLIT_RESERVED_KEYS: frozenset[str] = frozenset({"r", "c"})

# Browser-reserved chords with Mod / Ctrl / Meta.
BROWSER_RESERVED_MOD_KEYS: frozenset[str] = frozenset({"t", "w", "n", "r", "l", "p", "s"})

# Browser/OS-reserved function keys.
BROWSER_RESERVED_FUNCTION_KEYS: frozenset[str] = frozenset({"F1", "F2", "F3", "F4", "F5", "F6"})

# Native NiiVue keys preserved while VIEWER_3D_FOCUSED is active.
NIIVUE_RESERVED_KEYS: frozenset[str] = frozenset({"v", "c", "h", "j", "k", "l"})

_PRIMARY_CMD_MODS: frozenset[str] = frozenset({"Mod", "Ctrl", "Meta"})


class KeymapValidationError(ValueError):
    """Raised when a key binding or keymap violates collision or reservation rules."""


def normalize_combo(combo: str) -> tuple[tuple[str, ...], str]:
    """Parse and canonicalize a key combination string.

    Args:
        combo: Human-readable combo such as ``"Shift+1"``, ``"Alt+Left"``,
            ``"Mod+Shift+S"``, ``"Esc"``, ``"?"``, or ``"Space"``.

    Returns:
        A ``(modifiers, key)`` tuple where ``modifiers`` is sorted in canonical
        order ``("Mod", "Ctrl", "Meta", "Alt", "Shift")`` and ``key`` uses
        canonical naming (lowercase letters ``'a'..'z'``, digits ``'0'..'9'``,
        ``'ArrowLeft'``, ``'Escape'``, ``'Enter'``, ``'Space'``, ``'F1'..'F12'``,
        or punctuation like ``'?'``, ``'['``, ``']'``).

    Raises:
        KeymapValidationError: If ``combo`` is empty, malformed, or contains
            unknown modifiers.
    """
    if not isinstance(combo, str):
        raise KeymapValidationError("Key combo must be a non-empty string.")
    if combo == " ":
        return ((), "Space")
    if not combo.strip():
        raise KeymapValidationError("Key combo must be a non-empty string.")

    raw = combo.strip()

    parts = [part.strip() for part in raw.split("+")]
    if any(part == "" for part in parts):
        raise KeymapValidationError(f"Malformed key combo {combo!r}: empty token around '+'.")

    modifier_set: set[str] = set()
    key_token = parts[-1]
    for mod_token in parts[:-1]:
        canonical_mod = _MODIFIER_ALIASES.get(mod_token.lower())
        if canonical_mod is None:
            raise KeymapValidationError(f"Unknown modifier {mod_token!r} in combo {combo!r}.")
        if canonical_mod in modifier_set:
            raise KeymapValidationError(f"Duplicate modifier {canonical_mod!r} in combo {combo!r}.")
        modifier_set.add(canonical_mod)

    if key_token.lower() in _MODIFIER_ALIASES:
        raise KeymapValidationError(f"Key combo {combo!r} is missing a non-modifier base key.")

    lower_key = key_token.lower()
    if lower_key in _KEY_ALIASES:
        canonical_key = _KEY_ALIASES[lower_key]
    elif _FUNCTION_KEY_RE.match(key_token):
        canonical_key = key_token.upper()
    elif len(key_token) == 1 and key_token.isalpha():
        canonical_key = key_token.lower()
    elif len(key_token) == 1:
        canonical_key = key_token
    else:
        raise KeymapValidationError(f"Unsupported key name {key_token!r} in combo {combo!r}.")

    ordered_mods = tuple(mod for mod in _MODIFIER_ORDER if mod in modifier_set)
    return ordered_mods, canonical_key


def format_canonical_combo(modifiers: tuple[str, ...], key: str) -> str:
    """Format normalized ``(modifiers, key)`` back into a canonical string."""
    if not modifiers:
        return key
    return "+".join((*modifiers, key))


class KeyBinding(BaseModel):
    """Canonical declaration of a single keyboard shortcut binding."""

    model_config = ConfigDict(frozen=True)

    combo: str = Field(description="Human-readable key combination, e.g. 'Shift+1', 'Alt+Left', 'Mod+Shift+S'")
    action: str = Field(min_length=1, description="Canonical action identifier dispatched by router/dispatcher")
    scope: InputMode = Field(default=InputMode.QC_NORMAL, description="Input mode in which this binding applies")
    tier: Literal[1, 2] = Field(default=2, description="1 = client-local 0ms CustomEvent; 2 = authoritative Python trigger")
    description: str = Field(default="", description="Short user-facing description for cheat-sheet and HUD")
    global_protected: bool = Field(default=False, description="True if binding is always-on across QC and game modes")
    allow_in_editable: bool = Field(default=False, description="Allow firing while an editable element has focus")
    allow_in_modal: bool = Field(default=False, description="Allow firing while a modal dialog is open")
    forward_from_3d_viewer: bool = Field(default=False, description="Forward from same-origin 3D viewer (NiiVue) iframe")
    allow_repeat: bool = Field(default=False, description="Allow held-key e.repeat events (always False for Tier 2)")
    emit_keyup: bool = Field(default=False, description="Also emit Tier-1 keyup CustomEvents (e.g. PTT or aim)")
    payload: dict[str, Any] = Field(default_factory=dict, description="Static metadata attached to emitted events")

    @field_validator("action")
    @classmethod
    def _strip_action(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("action must be non-empty")
        return cleaned

    def normalized(self) -> tuple[tuple[str, ...], str]:
        """Return the canonical ``(modifiers, key)`` representation of this binding."""
        return normalize_combo(self.combo)

    def canonical_combo(self) -> str:
        """Return the canonical formatted combo string."""
        modifiers, key = self.normalized()
        return format_canonical_combo(modifiers, key)

    def to_client_dict(self) -> dict[str, Any]:
        """Serialize this binding into a JSON-safe dictionary for the JS router."""
        modifiers, key = self.normalized()
        return {
            "combo": self.combo,
            "canonical_combo": format_canonical_combo(modifiers, key),
            "key": key,
            "modifiers": list(modifiers),
            "action": self.action,
            "tier": self.tier,
            "scope": self.scope.name,
            "description": self.description,
            "global_protected": self.global_protected,
            "allow_in_editable": self.allow_in_editable,
            "allow_in_modal": self.allow_in_modal,
            "forward_from_3d_viewer": self.forward_from_3d_viewer,
            "allow_repeat": self.allow_repeat,
            "emit_keyup": self.emit_keyup,
            "payload": dict(self.payload),
        }


class GameKeymapSpec(BaseModel):
    """Game-plugin keymap overlay active while ``InputMode.GAMIFICATION_MODE`` is enabled."""

    model_config = ConfigDict(frozen=True)

    plugin_id: str = Field(min_length=1, description="Owning gamification plugin identifier")
    display_name: str = Field(min_length=1, description="Short HUD pill label, e.g. 'FPS KEYS'")
    bindings: tuple[KeyBinding, ...] = Field(default_factory=tuple, description="Bindings owned by this game plugin")
    overrides_numeric_ratings: bool = Field(
        default=True,
        description="Whether this game claims numeric rating keys (1/2/3...) while GAMIFICATION_MODE is active",
    )


def validate_binding(binding: KeyBinding) -> tuple[tuple[str, ...], str]:
    """Validate a single ``KeyBinding`` against Streamlit, browser, NiiVue, and tier rules.

    Raises:
        KeymapValidationError: If the binding violates any safety or reservation rule.
    """
    modifiers, key = binding.normalized()
    mod_set = set(modifiers)

    # 1. Streamlit permanently reserves 'r' and 'c' (with or without modifiers).
    if key in STREAMLIT_RESERVED_KEYS:
        raise KeymapValidationError(
            f"Binding {binding.combo!r} -> {binding.action!r} uses Streamlit-reserved key {key!r} " "(reserved with or without modifiers)."
        )

    # 2. Browser/OS-reserved function keys F1-F6 (with or without modifiers).
    if key in BROWSER_RESERVED_FUNCTION_KEYS:
        raise KeymapValidationError(f"Binding {binding.combo!r} -> {binding.action!r} uses browser-reserved function key {key!r}.")

    # 3. Browser-reserved Mod/Ctrl/Meta combos (Mod+T/W/N/R/L/P/S without Shift/Alt).
    if key in BROWSER_RESERVED_MOD_KEYS and mod_set and mod_set.issubset(_PRIMARY_CMD_MODS):
        raise KeymapValidationError(f"Binding {binding.combo!r} -> {binding.action!r} conflicts with browser-reserved combo Mod+{key.upper()}.")

    # 4. Tier-2 actions must never allow key-repeat bursts or keyup triggers.
    if binding.tier == 2 and binding.allow_repeat:
        raise KeymapValidationError(f"Tier-2 binding {binding.combo!r} -> {binding.action!r} cannot set allow_repeat=True.")
    if binding.tier == 2 and binding.emit_keyup:
        raise KeymapValidationError(f"Tier-2 binding {binding.combo!r} -> {binding.action!r} cannot set emit_keyup=True.")

    # 5. Forwarded 3D viewer bindings must never hijack NiiVue's bare native keys.
    if binding.forward_from_3d_viewer and not modifiers and key in NIIVUE_RESERVED_KEYS:
        raise KeymapValidationError(f"Binding {binding.combo!r} -> {binding.action!r} cannot forward NiiVue-reserved key {key!r}.")

    return modifiers, key


def build_core_bindings() -> tuple[KeyBinding, ...]:
    """Return the canonical Global + Core QC bindings from ``implementation_plan.md``."""
    return (
        # Global Always-On (Protected) bindings
        KeyBinding(
            combo="Enter",
            action="commit_and_next",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Confirm All-Clear / Commit & Next (dwell-gated)",
            global_protected=True,
        ),
        KeyBinding(
            combo="Mod+Enter",
            action="commit_and_next",
            scope=InputMode.BLOCKED_EDITABLE,
            tier=2,
            description="Commit & Next while inside notes editor",
            global_protected=True,
            allow_in_editable=True,
        ),
        KeyBinding(
            combo="ArrowLeft",
            action="prev_subject",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Previous subject",
            global_protected=True,
        ),
        KeyBinding(
            combo="ArrowRight",
            action="next_subject",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Next subject",
            global_protected=True,
        ),
        KeyBinding(
            combo="Alt+Left",
            action="prev_subject",
            scope=InputMode.VIEWER_3D_FOCUSED,
            tier=2,
            description="Previous subject (works inside 3D viewer)",
            global_protected=True,
            forward_from_3d_viewer=True,
        ),
        KeyBinding(
            combo="Alt+Right",
            action="next_subject",
            scope=InputMode.VIEWER_3D_FOCUSED,
            tier=2,
            description="Next subject (works inside 3D viewer)",
            global_protected=True,
            forward_from_3d_viewer=True,
        ),
        KeyBinding(
            combo="n",
            action="focus_notes",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Focus text notes",
            global_protected=True,
        ),
        KeyBinding(
            combo="t",
            action="walkie_talkie_ptt",
            scope=InputMode.QC_NORMAL,
            tier=1,
            description="Walkie-Talkie push-to-talk",
            global_protected=True,
            emit_keyup=True,
        ),
        KeyBinding(
            combo="g",
            action="toggle_reference_guide",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Toggle Reference Guide drawer",
            global_protected=True,
        ),
        KeyBinding(
            combo="0",
            action="reset_zoom",
            scope=InputMode.QC_NORMAL,
            tier=1,
            description="Reset image zoom and pan",
            global_protected=True,
        ),
        KeyBinding(
            combo="m",
            action="toggle_mute",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Mute / unmute audio",
            global_protected=True,
        ),
        KeyBinding(
            combo="Mod+Shift+S",
            action="create_checkpoint",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Create progress checkpoint",
            global_protected=True,
        ),
        KeyBinding(
            combo="?",
            action="toggle_cheatsheet",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Toggle keyboard shortcuts cheat-sheet",
            global_protected=True,
        ),
        KeyBinding(
            combo="Esc",
            action="escape_or_blur",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Blur active input / exit 3D viewer / close modal",
            global_protected=True,
            allow_in_editable=True,
            allow_in_modal=True,
            forward_from_3d_viewer=True,
        ),
        KeyBinding(
            combo="Alt+Shift+H",
            action="toggle_hotkeys_enabled",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Enable / disable hotkeys kill-switch",
            global_protected=True,
        ),
        KeyBinding(
            combo="Alt+G",
            action="toggle_gamification_keys",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Toggle game keys vs core QC keys",
            global_protected=True,
        ),
        # Core QC (QC_NORMAL) bindings
        KeyBinding(
            combo="1",
            action="rate_pass",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Rate active task/facet PASS",
            forward_from_3d_viewer=True,
            payload={"rating": "PASS"},
        ),
        KeyBinding(
            combo="2",
            action="rate_fail",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Rate active task/facet FAIL",
            forward_from_3d_viewer=True,
            payload={"rating": "FAIL"},
        ),
        KeyBinding(
            combo="3",
            action="rate_uncertain",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Rate active task/facet UNCERTAIN",
            forward_from_3d_viewer=True,
            payload={"rating": "UNCERTAIN"},
        ),
        KeyBinding(
            combo="Shift+1",
            action="bulk_rate_pass",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Bulk rate all facets PASS",
            payload={"rating": "PASS", "bulk": True},
        ),
        KeyBinding(
            combo="Shift+2",
            action="bulk_rate_fail",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Bulk rate all facets FAIL",
            payload={"rating": "FAIL", "bulk": True},
        ),
        KeyBinding(
            combo="Shift+3",
            action="bulk_rate_uncertain",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Bulk rate all facets UNCERTAIN",
            payload={"rating": "UNCERTAIN", "bulk": True},
        ),
        KeyBinding(
            combo="ArrowUp",
            action="facet_prev",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Previous facet cursor",
        ),
        KeyBinding(
            combo="ArrowDown",
            action="facet_next",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Next facet cursor",
        ),
        KeyBinding(
            combo="[",
            action="task_prev",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Previous QC task",
        ),
        KeyBinding(
            combo="]",
            action="task_next",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Next QC task",
        ),
        KeyBinding(
            combo="Space",
            action="toggle_autoplay",
            scope=InputMode.QC_NORMAL,
            tier=2,
            description="Toggle autoplay play / pause",
        ),
    )


CORTEX_RANGE_KEYMAP_SPEC = GameKeymapSpec(
    plugin_id="cortex_range",
    display_name="FPS KEYS",
    overrides_numeric_ratings=True,
    bindings=(
        KeyBinding(
            combo="1",
            action="fps_equip_pistol",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Equip Small Pistol (UNCERTAIN)",
            payload={"weapon_class": "pistol", "slot": 1},
        ),
        KeyBinding(
            combo="2",
            action="fps_equip_rifle",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Equip AK-47 / M15 Tactical Rifle (FAIL)",
            payload={"weapon_class": "rifle", "slot": 2},
        ),
        KeyBinding(
            combo="3",
            action="fps_equip_sniper",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Equip Optical Sniper Rifle (Pinpoint FAIL)",
            payload={"weapon_class": "sniper", "slot": 3},
        ),
        KeyBinding(
            combo="4",
            action="fps_cycle_heavy",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Equip / cycle Heavy Bulk Ordnance (All-Fail)",
            payload={"weapon_class": "heavy_bulk", "slot": 4},
        ),
        KeyBinding(
            combo="W",
            action="fps_aim_up",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Aim reticle up",
            allow_repeat=True,
            emit_keyup=True,
            payload={"axis": "y", "delta": -1},
        ),
        KeyBinding(
            combo="A",
            action="fps_aim_left",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Aim reticle left",
            allow_repeat=True,
            emit_keyup=True,
            payload={"axis": "x", "delta": -1},
        ),
        KeyBinding(
            combo="S",
            action="fps_aim_down",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Aim reticle down",
            allow_repeat=True,
            emit_keyup=True,
            payload={"axis": "y", "delta": 1},
        ),
        KeyBinding(
            combo="D",
            action="fps_aim_right",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Aim reticle right",
            allow_repeat=True,
            emit_keyup=True,
            payload={"axis": "x", "delta": 1},
        ),
        KeyBinding(
            combo="F",
            action="fps_fire",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Fire equipped weapon",
        ),
        KeyBinding(
            combo="Shift+F",
            action="fps_scope_fire",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Toggle optical sniper scope / pinpoint fire",
        ),
        KeyBinding(
            combo="Q",
            action="fps_camera_prev",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Previous view of current subject (tab + 3D)",
        ),
        KeyBinding(
            combo="E",
            action="fps_camera_next",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Next view of current subject (tab + 3D)",
        ),
        KeyBinding(
            combo="X",
            action="fps_flip_hemisphere",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Mirror flip L/R hemisphere view (tab + 3D)",
        ),
        KeyBinding(
            combo="Z",
            action="undo_last_action",
            scope=InputMode.GAMIFICATION_MODE,
            tier=2,
            description="Undo last shot",
        ),
        KeyBinding(
            combo="Space",
            action="fps_pause_motion",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Pause / resume idle arena animation",
        ),
    ),
)


NEURO_RUNNER_KEYMAP_SPEC = GameKeymapSpec(
    plugin_id="neuro_runner",
    display_name="RUNNER KEYS",
    overrides_numeric_ratings=True,
    bindings=(
        KeyBinding(
            combo="A",
            action="runner_lane_left",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Steer one lobe lane left",
            payload={"delta": -1},
        ),
        KeyBinding(
            combo="D",
            action="runner_lane_right",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Steer one lobe lane right",
            payload={"delta": 1},
        ),
        KeyBinding(
            combo="1",
            action="runner_select_lane_1",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Jump to Lane 1 (Frontal / Left)",
            payload={"lane": 1},
        ),
        KeyBinding(
            combo="2",
            action="runner_select_lane_2",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Jump to Lane 2 (Temporal / Center)",
            payload={"lane": 2},
        ),
        KeyBinding(
            combo="3",
            action="runner_select_lane_3",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Jump to Lane 3 (Parietal / Right)",
            payload={"lane": 3},
        ),
        KeyBinding(
            combo="4",
            action="runner_select_lane_4",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Jump to Lane 4 (Occipital)",
            payload={"lane": 4},
        ),
        KeyBinding(
            combo="5",
            action="runner_select_lane_5",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Jump to Lane 5 (Subcortical / Cerebellum)",
            payload={"lane": 5},
        ),
        KeyBinding(
            combo="6",
            action="runner_select_lane_6",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Jump to Lane 6 (All-Clear Express)",
            payload={"lane": 6},
        ),
        KeyBinding(
            combo="Shift+ArrowDown",
            action="runner_emergency_detour",
            scope=InputMode.GAMIFICATION_MODE,
            tier=2,
            description="Emergency Detour (All-Fail)",
            payload={"rating": "FAIL", "bulk": True},
        ),
        KeyBinding(
            combo="Enter",
            action="commit_and_next",
            scope=InputMode.GAMIFICATION_MODE,
            tier=2,
            description="Blast Gate (Confirm & Next)",
        ),
        KeyBinding(
            combo="Space",
            action="runner_brake_toggle",
            scope=InputMode.GAMIFICATION_MODE,
            tier=1,
            description="Brake / hold background motion",
        ),
        KeyBinding(
            combo="Z",
            action="undo_last_action",
            scope=InputMode.GAMIFICATION_MODE,
            tier=2,
            description="Undo last lane flag",
        ),
    ),
)


class KeymapRegistry:
    """Validated registry of global, core QC, and game-plugin keymaps."""

    def __init__(
        self,
        core_bindings: Iterable[KeyBinding] | None = None,
        game_specs: Iterable[GameKeymapSpec] | None = None,
    ) -> None:
        self._global_bindings: dict[tuple[tuple[str, ...], str], KeyBinding] = {}
        self._qc_bindings: dict[tuple[tuple[str, ...], str], KeyBinding] = {}
        self._game_specs: dict[str, GameKeymapSpec] = {}
        self._game_bindings_by_id: dict[str, dict[tuple[tuple[str, ...], str], KeyBinding]] = {}

        bindings = tuple(core_bindings) if core_bindings is not None else build_core_bindings()
        self._register_core_bindings(bindings)

        if game_specs is not None:
            for spec in game_specs:
                self.register_game_spec(spec)

    @classmethod
    def default(cls) -> KeymapRegistry:
        """Create the default validated registry with Core QC, Cortex Range FPS, and NeuroRunner."""
        return cls(
            core_bindings=build_core_bindings(),
            game_specs=(CORTEX_RANGE_KEYMAP_SPEC, NEURO_RUNNER_KEYMAP_SPEC),
        )

    def _register_core_bindings(self, bindings: tuple[KeyBinding, ...]) -> None:
        seen_core: dict[tuple[tuple[str, ...], str], KeyBinding] = {}
        for binding in bindings:
            norm = validate_binding(binding)
            if norm in seen_core:
                existing = seen_core[norm]
                raise KeymapValidationError(
                    f"Duplicate binding for {format_canonical_combo(*norm)!r} in core keymap: " f"{existing.action!r} and {binding.action!r}."
                )
            seen_core[norm] = binding
            if binding.global_protected:
                self._global_bindings[norm] = binding
            else:
                self._qc_bindings[norm] = binding

    def register_game_spec(self, spec: GameKeymapSpec) -> None:
        """Validate and register a game plugin keymap overlay.

        Raises:
            KeymapValidationError: If any binding is reserved, duplicated within the
                spec, or attempts to hijack a protected global binding to a different action.
        """
        seen: dict[tuple[tuple[str, ...], str], KeyBinding] = {}
        for binding in spec.bindings:
            norm = validate_binding(binding)
            if norm in seen:
                existing = seen[norm]
                raise KeymapValidationError(
                    f"Duplicate binding for {format_canonical_combo(*norm)!r} in game spec {spec.plugin_id!r}: "
                    f"{existing.action!r} and {binding.action!r}."
                )
            global_existing = self._global_bindings.get(norm)
            if global_existing is not None and global_existing.action != binding.action:
                raise KeymapValidationError(
                    f"Game spec {spec.plugin_id!r} cannot hijack protected global binding "
                    f"{format_canonical_combo(*norm)!r} ({global_existing.action!r} -> {binding.action!r})."
                )
            seen[norm] = binding

        self._game_specs[spec.plugin_id] = spec
        self._game_bindings_by_id[spec.plugin_id] = seen

    def get_game_spec(self, plugin_id: str | None) -> GameKeymapSpec | None:
        """Look up a registered ``GameKeymapSpec`` by plugin ID."""
        if not plugin_id:
            return None
        return self._game_specs.get(plugin_id)

    @property
    def global_bindings(self) -> tuple[KeyBinding, ...]:
        """Return all global protected bindings."""
        return tuple(self._global_bindings.values())

    @property
    def qc_bindings(self) -> tuple[KeyBinding, ...]:
        """Return all core ``QC_NORMAL`` bindings."""
        return tuple(self._qc_bindings.values())

    @property
    def all_core_bindings(self) -> tuple[KeyBinding, ...]:
        """Return global protected and core ``QC_NORMAL`` bindings combined."""
        return (*self._global_bindings.values(), *self._qc_bindings.values())

    @property
    def registered_game_ids(self) -> tuple[str, ...]:
        """Return all registered game plugin IDs."""
        return tuple(self._game_specs.keys())

    def resolve_binding(
        self,
        combo: str,
        mode: InputMode,
        *,
        active_game_id: str | None = None,
    ) -> KeyBinding | None:
        """Resolve a key combo under a specific ``InputMode`` priority level."""
        norm = normalize_combo(combo)

        if mode == InputMode.BLOCKED_EDITABLE:
            for binding in self.all_core_bindings:
                if binding.allow_in_editable and binding.normalized() == norm:
                    return binding
            return None

        if mode == InputMode.MODAL_OVERLAY:
            for binding in self.all_core_bindings:
                if binding.allow_in_modal and binding.normalized() == norm:
                    return binding
            return None

        if mode == InputMode.VIEWER_3D_FOCUSED:
            modifiers, key = norm
            if not modifiers and key in NIIVUE_RESERVED_KEYS:
                return None
            for binding in self.all_core_bindings:
                if binding.forward_from_3d_viewer and binding.normalized() == norm:
                    return binding
            return None

        if mode == InputMode.GAMIFICATION_MODE and active_game_id:
            game_map = self._game_bindings_by_id.get(active_game_id, {})
            if norm in game_map:
                return game_map[norm]
            if norm in self._global_bindings:
                return self._global_bindings[norm]
            # Fall through to non-conflicting core bindings (e.g., Shift+1/2/3, ArrowUp/Down, [/]).
            return self._qc_bindings.get(norm)

        # QC_NORMAL (or GAMIFICATION_MODE without an active game spec)
        if norm in self._global_bindings:
            return self._global_bindings[norm]
        return self._qc_bindings.get(norm)

    def allowed_tier2_actions(
        self,
        mode: InputMode,
        *,
        active_game_id: str | None = None,
    ) -> frozenset[str]:
        """Return the set of Tier-2 actions permitted under ``mode``."""
        if mode == InputMode.BLOCKED_EDITABLE:
            return frozenset(b.action for b in self.all_core_bindings if b.tier == 2 and b.allow_in_editable)

        if mode == InputMode.MODAL_OVERLAY:
            return frozenset(b.action for b in self.all_core_bindings if b.tier == 2 and b.allow_in_modal)

        if mode == InputMode.VIEWER_3D_FOCUSED:
            return frozenset(b.action for b in self.all_core_bindings if b.tier == 2 and b.forward_from_3d_viewer)

        if mode == InputMode.GAMIFICATION_MODE and active_game_id and active_game_id in self._game_bindings_by_id:
            game_map = self._game_bindings_by_id[active_game_id]
            actions: set[str] = {b.action for b in game_map.values() if b.tier == 2}
            actions.update(b.action for b in self._global_bindings.values() if b.tier == 2)
            for norm, binding in self._qc_bindings.items():
                if binding.tier == 2 and norm not in game_map:
                    actions.add(binding.action)
            return frozenset(actions)

        return frozenset(b.action for b in self.all_core_bindings if b.tier == 2)

    def get_cheatsheet_sections(self, active_game_id: str | None = None) -> dict[str, list[KeyBinding]]:
        """Group bindings into display sections for the ``?`` cheat-sheet modal."""
        sections: dict[str, list[KeyBinding]] = {
            "Global (Always On)": list(self._global_bindings.values()),
            "Core QC": list(self._qc_bindings.values()),
        }
        spec = self.get_game_spec(active_game_id)
        if spec is not None:
            sections[spec.display_name] = list(spec.bindings)
        return sections


def build_client_keymap_payload(
    active_game_spec: GameKeymapSpec | str | None = None,
    *,
    registry: KeymapRegistry | None = None,
    hotkeys_enabled: bool = True,
    gamification_keys_enabled: bool = True,
) -> dict[str, Any]:
    """Build a JSON-serializable keymap configuration payload for the client JS router.

    Args:
        active_game_spec: Optional ``GameKeymapSpec`` instance, registered plugin ID
            string (e.g. ``"cortex_range"`` or ``"neuro_runner"``), or ``None`` for
            Core QC mode only.
        registry: Optional ``KeymapRegistry``; defaults to ``KeymapRegistry.default()``.
        hotkeys_enabled: Global hotkeys kill-switch flag.
        gamification_keys_enabled: Whether ``GAMIFICATION_MODE`` bindings are active
            (toggled at runtime via ``Alt+G``).

    Returns:
        A JSON-serializable dictionary consumed by ``ui/input/hotkey_router.py``.

    Raises:
        KeymapValidationError: If an inline ``GameKeymapSpec`` fails startup validation
            or an unknown ``active_game_spec`` string ID is passed.
    """
    reg = registry if registry is not None else KeymapRegistry.default()

    resolved_spec: GameKeymapSpec | None = None
    if isinstance(active_game_spec, str):
        resolved_spec = reg.get_game_spec(active_game_spec)
        if resolved_spec is None:
            raise KeymapValidationError(f"Unknown game keymap plugin_id: {active_game_spec!r}.")
    elif isinstance(active_game_spec, GameKeymapSpec):
        # Validate inline game specs against the same startup guardrails.
        temp_registry = KeymapRegistry(core_bindings=reg.all_core_bindings)
        temp_registry.register_game_spec(active_game_spec)
        resolved_spec = active_game_spec

    all_core = reg.all_core_bindings
    editable_allowed = [b.to_client_dict() for b in all_core if b.allow_in_editable]
    modal_allowed = [b.to_client_dict() for b in all_core if b.allow_in_modal]
    viewer_3d_forwarded = [b.to_client_dict() for b in all_core if b.forward_from_3d_viewer]

    game_bindings = [b.to_client_dict() for b in resolved_spec.bindings] if resolved_spec is not None else []
    game_keys_active = bool(gamification_keys_enabled and resolved_spec is not None and game_bindings)

    return {
        "version": 1,
        "hotkeys_enabled": bool(hotkeys_enabled),
        "gamification_keys_enabled": game_keys_active,
        "active_game_id": resolved_spec.plugin_id if resolved_spec is not None else None,
        "active_game_label": resolved_spec.display_name if resolved_spec is not None else None,
        "mode_priority": [mode.name for mode in INPUT_MODE_PRIORITY_ORDER],
        "niivue_preserved_keys": sorted(NIIVUE_RESERVED_KEYS),
        "global_bindings": [b.to_client_dict() for b in reg.global_bindings],
        "qc_bindings": [b.to_client_dict() for b in reg.qc_bindings],
        "game_bindings": game_bindings,
        "viewer_3d_forwarded_bindings": viewer_3d_forwarded,
        "editable_allowed_bindings": editable_allowed,
        "modal_allowed_bindings": modal_allowed,
    }
