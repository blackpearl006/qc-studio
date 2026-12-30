"""Idempotent action bridge mediating Tier-2 ``PluginAction`` execution before widget render."""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict

from gamification.actions import PluginAction, parse_plugin_action

logger = logging.getLogger(__name__)

ActionHandler = Callable[[PluginAction], Any]
DispatchStatus = Literal["applied", "duplicate", "stale", "unhandled", "error"]

# Actions that remain valid even if page_token does not match active_page_token
_PAGE_AGNOSTIC_ACTION_TYPES = frozenset({"open_reference_rule", "update_plugin_pref"})


class ActionDispatchResult(BaseModel):
    """Structured outcome of attempting to dispatch one ``PluginAction``."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    action_id: str
    action_type: str
    status: DispatchStatus
    error: Optional[str] = None
    result: Any = None


class QCActionBridge:
    """Queues, deduplicates, and dispatches ``PluginAction``s prior to Streamlit widget rendering.

    Features:
        - Bounded FIFO ring/set deduplication on ``action_id`` so Streamlit reruns
          or duplicated client triggers never double-apply an action.
        - Stale ``page_token`` filtering on page-scoped actions.
        - Pre-widget callback execution (either per-``action_type`` handlers or a
          unified ``pre_widget_callback``) with full error isolation.
    """

    def __init__(
        self,
        *,
        max_seen_ids: int = 2048,
        pre_widget_callback: Optional[ActionHandler] = None,
        handlers: Optional[Mapping[str, ActionHandler]] = None,
    ) -> None:
        """Initialize the action bridge.

        Args:
            max_seen_ids: Maximum number of processed ``action_id`` values
                retained in the bounded deduplication ring.
            pre_widget_callback: Optional fallback callback invoked before
                widgets render when no per-``action_type`` handler matches.
            handlers: Optional mapping of ``action_type`` -> handler callable.

        Raises:
            ValueError: If ``max_seen_ids`` is less than 1.
        """
        if not isinstance(max_seen_ids, int) or max_seen_ids < 1:
            raise ValueError(f"max_seen_ids must be a positive integer, got {max_seen_ids!r}.")

        self._max_seen_ids = max_seen_ids
        self._seen_order: deque[str] = deque()
        self._seen_set: set[str] = set()
        self._pending: deque[PluginAction] = deque()
        self._pre_widget_callback: Optional[ActionHandler] = pre_widget_callback
        self._handlers: dict[str, ActionHandler] = dict(handlers) if handlers else {}

    @property
    def max_seen_ids(self) -> int:
        """Maximum size of the bounded ``action_id`` deduplication ring."""
        return self._max_seen_ids

    @property
    def pending_count(self) -> int:
        """Number of queued actions awaiting pre-widget flush."""
        return len(self._pending)

    @property
    def pending_actions(self) -> tuple[PluginAction, ...]:
        """Immutable snapshot of currently queued actions."""
        return tuple(self._pending)

    @property
    def seen_count(self) -> int:
        """Number of deduplicated ``action_id`` values currently tracked."""
        return len(self._seen_set)

    def has_seen(self, action_id: str) -> bool:
        """Return whether ``action_id`` is currently recorded in the dedup ring."""
        return action_id in self._seen_set

    def clear_seen(self) -> None:
        """Clear all tracked ``action_id`` entries."""
        self._seen_order.clear()
        self._seen_set.clear()

    def clear_pending(self) -> None:
        """Drop all pending queued actions without executing them."""
        self._pending.clear()

    def set_pre_widget_callback(self, callback: Optional[ActionHandler]) -> None:
        """Register or replace the unified pre-widget fallback callback."""
        self._pre_widget_callback = callback

    def register_handler(self, action_type: str, callback: ActionHandler) -> None:
        """Register a handler callback for a specific ``action_type``."""
        self._handlers[action_type] = callback

    def enqueue(self, action: PluginAction | dict[str, Any]) -> PluginAction:
        """Validate and append one action to the pending pre-widget queue.

        Args:
            action: ``PluginAction`` instance or raw dictionary payload.

        Returns:
            Validated ``PluginAction`` instance added to the queue.
        """
        parsed = parse_plugin_action(action)
        self._pending.append(parsed)
        return parsed

    def enqueue_many(self, actions: Iterable[PluginAction | dict[str, Any]]) -> list[PluginAction]:
        """Validate and append multiple actions to the pending queue."""
        return [self.enqueue(action) for action in actions]

    def _record_seen(self, action_id: str) -> None:
        """Insert ``action_id`` into the bounded FIFO deduplication ring."""
        if action_id in self._seen_set:
            return
        if len(self._seen_order) >= self._max_seen_ids:
            evicted = self._seen_order.popleft()
            self._seen_set.discard(evicted)
        self._seen_order.append(action_id)
        self._seen_set.add(action_id)

    def dispatch(
        self,
        action: PluginAction | dict[str, Any],
        *,
        active_page_token: Optional[str] = None,
        handlers: Optional[Mapping[str, ActionHandler]] = None,
        pre_widget_callback: Optional[ActionHandler] = None,
    ) -> ActionDispatchResult:
        """Execute a single ``PluginAction`` with idempotency and staleness guards.

        Args:
            action: ``PluginAction`` instance or raw dictionary payload.
            active_page_token: Current active opaque page token. When supplied,
                page-scoped actions with a mismatched non-empty ``page_token``
                are rejected with status ``'stale'``.
            handlers: Optional per-call handler overrides by ``action_type``.
            pre_widget_callback: Optional per-call fallback callback override.

        Returns:
            ``ActionDispatchResult`` describing the outcome.
        """
        parsed = parse_plugin_action(action)

        if parsed.action_id in self._seen_set:
            return ActionDispatchResult(
                action_id=parsed.action_id,
                action_type=parsed.action_type,
                status="duplicate",
            )

        if (
            active_page_token is not None
            and parsed.page_token
            and parsed.action_type not in _PAGE_AGNOSTIC_ACTION_TYPES
            and parsed.page_token != active_page_token
        ):
            return ActionDispatchResult(
                action_id=parsed.action_id,
                action_type=parsed.action_type,
                status="stale",
            )

        handler: Optional[ActionHandler] = None
        if handlers and parsed.action_type in handlers:
            handler = handlers[parsed.action_type]
        elif parsed.action_type in self._handlers:
            handler = self._handlers[parsed.action_type]
        elif pre_widget_callback is not None:
            handler = pre_widget_callback
        else:
            handler = self._pre_widget_callback

        if handler is None:
            return ActionDispatchResult(
                action_id=parsed.action_id,
                action_type=parsed.action_type,
                status="unhandled",
            )

        try:
            callback_result = handler(parsed)
        except Exception as exc:  # noqa: BLE001
            logger.warning("QCActionBridge handler failed for %s (%s): %s", parsed.action_type, parsed.action_id, exc)
            return ActionDispatchResult(
                action_id=parsed.action_id,
                action_type=parsed.action_type,
                status="error",
                error=str(exc),
            )

        self._record_seen(parsed.action_id)
        return ActionDispatchResult(
            action_id=parsed.action_id,
            action_type=parsed.action_type,
            status="applied",
            result=callback_result,
        )

    def flush_pending(
        self,
        *,
        active_page_token: Optional[str] = None,
        handlers: Optional[Mapping[str, ActionHandler]] = None,
        pre_widget_callback: Optional[ActionHandler] = None,
    ) -> list[ActionDispatchResult]:
        """Drain the pending queue in FIFO order and dispatch each action.

        Intended to run at the start of a Streamlit rerun before any rating or
        navigation widgets are instantiated.

        Args:
            active_page_token: Active opaque page token for staleness checks.
            handlers: Optional per-call handler overrides by ``action_type``.
            pre_widget_callback: Optional per-call fallback callback override.

        Returns:
            Ordered list of ``ActionDispatchResult`` records for every drained
            action.
        """
        results: list[ActionDispatchResult] = []
        while self._pending:
            action = self._pending.popleft()
            results.append(
                self.dispatch(
                    action,
                    active_page_token=active_page_token,
                    handlers=handlers,
                    pre_widget_callback=pre_widget_callback,
                )
            )
        return results
