"""Pure-Python Tier-2 hotkey event validation, deduplication, and dispatch.

This module has zero Streamlit dependency so it can be unit-tested in isolation
and wired cleanly before widget rendering in ``ui/main.py`` / ``ui/components/qc_viewer.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .keymap import InputMode, KeymapRegistry, normalize_combo


def should_mount_hotkey_router(
    landing_complete: bool,
    on_qc_viewer_page: bool,
    in_arcade_mode: bool,
) -> bool:
    """Gate mounting of the QC hotkey router.

    Enforces ``landing_complete and on_qc_viewer_page and not in_arcade_mode`` so
    QC hotkeys never fire on the landing form, congratulations page, or standalone
    Arcade mode.
    """
    return bool(landing_complete) and bool(on_qc_viewer_page) and not bool(in_arcade_mode)


class HotkeyEvent(BaseModel):
    """Validated Tier-2 hotkey trigger payload emitted by the client router."""

    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0, description="Strictly monotonic client event sequence number")
    page_token: str = Field(min_length=1, description="Opaque token identifying the active review page/slot")
    action: str = Field(min_length=1, description="Canonical action identifier")
    client_ts_ms: int = Field(ge=0, description="Client epoch timestamp in milliseconds")
    page_dwell_ms: int = Field(ge=0, description="Elapsed dwell time on the active page in milliseconds")
    combo: str = Field(default="", description="Human-readable key combination that triggered this event")
    tier: Literal[1, 2] = Field(default=2, description="Input tier (dispatcher processes Tier 2)")
    phase: Literal["keydown", "keyup"] = Field(default="keydown", description="Keyboard event phase")
    input_mode: InputMode = Field(default=InputMode.QC_NORMAL, description="Client-observed input priority mode")
    source: Literal["window", "iframe"] = Field(default="window", description="DOM origin of the event")
    payload: dict[str, Any] = Field(default_factory=dict, description="Optional static metadata from keymap")

    @field_validator("input_mode", mode="before")
    @classmethod
    def _coerce_input_mode(cls, value: Any) -> InputMode:
        if isinstance(value, InputMode):
            return value
        if isinstance(value, str):
            key = value.strip().upper()
            if key in InputMode.__members__:
                return InputMode[key]
            raise ValueError(f"Unknown input_mode: {value!r}")
        if isinstance(value, int):
            return InputMode(value)
        raise ValueError(f"Invalid input_mode: {value!r}")

    @field_validator("action", "page_token")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must be non-empty")
        return cleaned


class DispatchResult(BaseModel):
    """Structured result returned by ``HotkeyDispatcher.dispatch``."""

    model_config = ConfigDict(frozen=True)

    handled: bool = Field(description="True when the event was accepted and executed")
    action: str = Field(default="", description="Canonical action identifier if event was valid")
    seq: int | None = Field(default=None, description="Sequence number of the event if parsed")
    reason: str = Field(default="ok", description="Machine-readable outcome code")
    effective_mode: InputMode | None = Field(default=None, description="Priority mode enforced for this event")
    needs_rerun: bool = Field(default=False, description="Hint to caller that UI state mutated and needs rerun")
    focus_directive: dict[str, Any] | None = Field(
        default=None,
        description="Optional focus directive to forward back to the client router",
    )


@dataclass
class ActionHandlers:
    """Injected callback interface executed by ``HotkeyDispatcher`` for Tier-2 actions.

    Every callback is optional so callers and tests can bind only the actions they own.
    """

    on_rate: Callable[[str, HotkeyEvent], Any] | None = None
    on_bulk_rate: Callable[[str, HotkeyEvent], Any] | None = None
    on_prev_subject: Callable[[HotkeyEvent], Any] | None = None
    on_next_subject: Callable[[HotkeyEvent], Any] | None = None
    on_commit_and_next: Callable[[HotkeyEvent], Any] | None = None
    on_facet_step: Callable[[int, HotkeyEvent], Any] | None = None
    on_task_step: Callable[[int, HotkeyEvent], Any] | None = None
    on_toggle_autoplay: Callable[[HotkeyEvent], Any] | None = None
    on_focus_notes: Callable[[HotkeyEvent], Any] | None = None
    on_toggle_reference_guide: Callable[[HotkeyEvent], Any] | None = None
    on_toggle_mute: Callable[[HotkeyEvent], Any] | None = None
    on_create_checkpoint: Callable[[HotkeyEvent], Any] | None = None
    on_toggle_cheatsheet: Callable[[HotkeyEvent], Any] | None = None
    on_escape_or_blur: Callable[[HotkeyEvent], Any] | None = None
    on_toggle_hotkeys_enabled: Callable[[HotkeyEvent], Any] | None = None
    on_toggle_gamification_keys: Callable[[HotkeyEvent], Any] | None = None
    on_undo_last_action: Callable[[HotkeyEvent], Any] | None = None
    on_custom_action: Callable[[HotkeyEvent], Any] | None = None


_SINGLE_RATE_ACTIONS: dict[str, str] = {
    "rate_pass": "PASS",
    "rate_fail": "FAIL",
    "rate_uncertain": "UNCERTAIN",
}

_BULK_RATE_ACTIONS: dict[str, str] = {
    "bulk_rate_pass": "PASS",
    "bulk_rate_fail": "FAIL",
    "bulk_rate_uncertain": "UNCERTAIN",
    "runner_emergency_detour": "FAIL",
}

_STEP_FACET_ACTIONS: dict[str, int] = {
    "facet_prev": -1,
    "facet_next": 1,
}

_STEP_TASK_ACTIONS: dict[str, int] = {
    "task_prev": -1,
    "task_next": 1,
}


class HotkeyDispatcher:
    """Validates, deduplicates, mode-checks, and dispatches Tier-2 ``HotkeyEvent`` objects.

    Attributes:
        last_seq: Highest client ``seq`` already observed.
        enabled: Global kill-switch toggled via ``Alt+Shift+H`` or sidebar switch.
        gamification_keys_enabled: Whether ``GAMIFICATION_MODE`` keys are active (``Alt+G``).
        focus_directive_seq: Monotonic counter for outgoing client focus directives.
    """

    def __init__(
        self,
        handlers: ActionHandlers | None = None,
        *,
        registry: KeymapRegistry | None = None,
        enabled: bool = True,
        gamification_keys_enabled: bool = True,
        last_seq: int = 0,
        focus_directive_seq: int = 0,
        allow_reenable_shortcut: bool = True,
    ) -> None:
        self._handlers = handlers if handlers is not None else ActionHandlers()
        self._registry = registry if registry is not None else KeymapRegistry.default()
        self.enabled: bool = bool(enabled)
        self.gamification_keys_enabled: bool = bool(gamification_keys_enabled)
        self.last_seq: int = max(0, int(last_seq))
        self.focus_directive_seq: int = max(0, int(focus_directive_seq))
        self._allow_reenable_shortcut: bool = bool(allow_reenable_shortcut)

    def snapshot_state(self) -> dict[str, Any]:
        """Serialize mutable dispatcher state for persistence in session state."""
        return {
            "last_seq": self.last_seq,
            "enabled": self.enabled,
            "gamification_keys_enabled": self.gamification_keys_enabled,
            "focus_directive_seq": self.focus_directive_seq,
        }

    @classmethod
    def from_state(
        cls,
        state: dict[str, Any] | None,
        handlers: ActionHandlers | None = None,
        *,
        registry: KeymapRegistry | None = None,
        allow_reenable_shortcut: bool = True,
    ) -> HotkeyDispatcher:
        """Reconstruct a ``HotkeyDispatcher`` from a previously saved ``snapshot_state``."""
        data = state or {}
        return cls(
            handlers=handlers,
            registry=registry,
            enabled=bool(data.get("enabled", True)),
            gamification_keys_enabled=bool(data.get("gamification_keys_enabled", True)),
            last_seq=int(data.get("last_seq", 0)),
            focus_directive_seq=int(data.get("focus_directive_seq", 0)),
            allow_reenable_shortcut=allow_reenable_shortcut,
        )

    def _resolve_effective_mode(
        self,
        client_mode: InputMode,
        server_mode: InputMode | None,
        active_game_id: str | None,
    ) -> InputMode:
        effective = max(client_mode, server_mode) if server_mode is not None else client_mode
        if effective == InputMode.GAMIFICATION_MODE and (not active_game_id or not self.gamification_keys_enabled):
            return InputMode.QC_NORMAL
        return effective

    def _is_action_permitted(
        self,
        event: HotkeyEvent,
        effective_mode: InputMode,
        active_game_id: str | None,
    ) -> bool:
        allowed = self._registry.allowed_tier2_actions(effective_mode, active_game_id=active_game_id)
        if event.action not in allowed:
            return False

        # In BLOCKED_EDITABLE, commit_and_next is only permitted via Mod+Enter, never plain Enter.
        if effective_mode == InputMode.BLOCKED_EDITABLE and event.action == "commit_and_next":
            if not event.combo:
                return False
            try:
                modifiers, key = normalize_combo(event.combo)
            except ValueError:
                return False
            return key == "Enter" and any(mod in modifiers for mod in ("Mod", "Ctrl", "Meta"))

        return True

    def _next_focus_directive(self, target: Literal["notes", "blur"]) -> dict[str, Any]:
        self.focus_directive_seq += 1
        return {"seq": self.focus_directive_seq, "target": target}

    def dispatch(
        self,
        raw_event: HotkeyEvent | dict[str, Any] | None,
        *,
        expected_page_token: str,
        current_mode: InputMode | None = None,
        active_game_id: str | None = None,
        handlers: ActionHandlers | None = None,
    ) -> DispatchResult:
        """Validate, deduplicate, mode-check, and invoke the handler for one Tier-2 event.

        Args:
            raw_event: Raw trigger dictionary from ``mount_hotkey_router`` or a
                pre-validated ``HotkeyEvent`` instance (or ``None``).
            expected_page_token: Token of the currently rendered QC page/slot.
            current_mode: Optional server-known ``InputMode`` (for example
                ``InputMode.MODAL_OVERLAY`` while an ``@st.dialog`` is open).
                Combined via ``max(event.input_mode, current_mode)`` so higher-priority
                guards always win.
            active_game_id: Optional active gamification plugin ID (e.g. ``"cortex_range"``).
            handlers: Optional per-call ``ActionHandlers`` override.

        Returns:
            A ``DispatchResult`` describing whether the event was executed or why it was dropped.
        """
        if raw_event is None:
            return DispatchResult(handled=False, reason="empty_event")

        if isinstance(raw_event, HotkeyEvent):
            event = raw_event
        elif isinstance(raw_event, dict):
            try:
                event = HotkeyEvent.model_validate(raw_event)
            except ValidationError:
                return DispatchResult(handled=False, reason="invalid_event")
        else:
            return DispatchResult(handled=False, reason="invalid_event")

        if event.tier != 2 or event.phase != "keydown":
            return DispatchResult(
                handled=False,
                action=event.action,
                seq=event.seq,
                reason="tier1_client_only",
            )

        if event.seq <= self.last_seq:
            return DispatchResult(
                handled=False,
                action=event.action,
                seq=event.seq,
                reason="duplicate_or_stale_seq",
            )
        self.last_seq = event.seq

        if event.page_token != expected_page_token:
            return DispatchResult(
                handled=False,
                action=event.action,
                seq=event.seq,
                reason="stale_page_token",
            )

        effective_mode = self._resolve_effective_mode(event.input_mode, current_mode, active_game_id)

        if not self.enabled:
            can_reenable = self._allow_reenable_shortcut and event.action == "toggle_hotkeys_enabled" and effective_mode < InputMode.MODAL_OVERLAY
            if not can_reenable:
                return DispatchResult(
                    handled=False,
                    action=event.action,
                    seq=event.seq,
                    reason="hotkeys_disabled",
                    effective_mode=effective_mode,
                )

        if not self._is_action_permitted(event, effective_mode, active_game_id):
            return DispatchResult(
                handled=False,
                action=event.action,
                seq=event.seq,
                reason=f"blocked_by_{effective_mode.name.lower()}",
                effective_mode=effective_mode,
            )

        active_handlers = handlers if handlers is not None else self._handlers
        return self._invoke_handler(event, effective_mode, active_handlers)

    def _invoke_handler(
        self,
        event: HotkeyEvent,
        effective_mode: InputMode,
        handlers: ActionHandlers,
    ) -> DispatchResult:
        action = event.action

        if action in _SINGLE_RATE_ACTIONS:
            if handlers.on_rate is None:
                return DispatchResult(
                    handled=False,
                    action=action,
                    seq=event.seq,
                    reason="unhandled_action",
                    effective_mode=effective_mode,
                )
            handlers.on_rate(_SINGLE_RATE_ACTIONS[action], event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=True,
            )

        if action in _BULK_RATE_ACTIONS:
            if handlers.on_bulk_rate is None:
                return DispatchResult(
                    handled=False,
                    action=action,
                    seq=event.seq,
                    reason="unhandled_action",
                    effective_mode=effective_mode,
                )
            handlers.on_bulk_rate(_BULK_RATE_ACTIONS[action], event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=True,
            )

        if action in _STEP_FACET_ACTIONS:
            if handlers.on_facet_step is None:
                return DispatchResult(
                    handled=False,
                    action=action,
                    seq=event.seq,
                    reason="unhandled_action",
                    effective_mode=effective_mode,
                )
            handlers.on_facet_step(_STEP_FACET_ACTIONS[action], event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=True,
            )

        if action in _STEP_TASK_ACTIONS:
            if handlers.on_task_step is None:
                return DispatchResult(
                    handled=False,
                    action=action,
                    seq=event.seq,
                    reason="unhandled_action",
                    effective_mode=effective_mode,
                )
            handlers.on_task_step(_STEP_TASK_ACTIONS[action], event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=True,
            )

        if action == "toggle_hotkeys_enabled":
            self.enabled = not self.enabled
            if handlers.on_toggle_hotkeys_enabled is not None:
                handlers.on_toggle_hotkeys_enabled(event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=True,
            )

        if action == "toggle_gamification_keys":
            self.gamification_keys_enabled = not self.gamification_keys_enabled
            if handlers.on_toggle_gamification_keys is not None:
                handlers.on_toggle_gamification_keys(event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=True,
            )

        if action == "focus_notes":
            directive = self._next_focus_directive("notes")
            if handlers.on_focus_notes is not None:
                handlers.on_focus_notes(event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=True,
                focus_directive=directive,
            )

        if action == "escape_or_blur":
            directive = self._next_focus_directive("blur")
            if handlers.on_escape_or_blur is not None:
                handlers.on_escape_or_blur(event)
            return DispatchResult(
                handled=True,
                action=action,
                seq=event.seq,
                reason="ok",
                effective_mode=effective_mode,
                needs_rerun=handlers.on_escape_or_blur is not None,
                focus_directive=directive,
            )

        simple_map: dict[str, Callable[[HotkeyEvent], Any] | None] = {
            "prev_subject": handlers.on_prev_subject,
            "next_subject": handlers.on_next_subject,
            "commit_and_next": handlers.on_commit_and_next,
            "toggle_autoplay": handlers.on_toggle_autoplay,
            "toggle_reference_guide": handlers.on_toggle_reference_guide,
            "toggle_mute": handlers.on_toggle_mute,
            "create_checkpoint": handlers.on_create_checkpoint,
            "toggle_cheatsheet": handlers.on_toggle_cheatsheet,
            "undo_last_action": handlers.on_undo_last_action,
        }
        callback = simple_map.get(action, handlers.on_custom_action)
        if callback is None:
            return DispatchResult(
                handled=False,
                action=action,
                seq=event.seq,
                reason="unhandled_action",
                effective_mode=effective_mode,
            )
        callback(event)
        return DispatchResult(
            handled=True,
            action=action,
            seq=event.seq,
            reason="ok",
            effective_mode=effective_mode,
            needs_rerun=True,
        )
