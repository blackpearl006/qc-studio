"""Error-isolated gamification plugin host and sidecar telemetry exporter."""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from gamification.bridge import ActionDispatchResult, QCActionBridge
from gamification.events import EVENT_HOOK_MAP, AnyGamificationEvent
from gamification.plugins.null_plugin import NullGamificationPlugin
from gamification.profile_store import sanitize_rater_id
from gamification.protocol import GamificationPlugin, PluginEffect, RenderContext
from gamification.registry import PluginLoadError, PluginRegistry

logger = logging.getLogger(__name__)

_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")


def _sanitize_filename_segment(value: str, fallback: str) -> str:
    """Sanitize a filename segment for sidecar telemetry export."""
    raw = str(value).strip()
    if not raw or "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw or raw == ".":
        return fallback
    cleaned = _SAFE_SLUG_RE.sub("_", raw)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned).lstrip("._").rstrip("_")
    return cleaned[:64] if cleaned else fallback


class GamificationHost:
    """Supervises the active :class:`GamificationPlugin` with strict error isolation.

    All plugin lifecycle hooks, slot renders, and telemetry calls execute inside
    ``try/except`` guards so plugin bugs log and record non-blocking warnings
    without ever interrupting core QC Studio execution.
    """

    def __init__(
        self,
        plugin: Optional[GamificationPlugin] = None,
        *,
        bridge: Optional[QCActionBridge] = None,
        warnings: Optional[list[str]] = None,
    ) -> None:
        """Initialize the host with an active plugin and action bridge.

        Args:
            plugin: Active :class:`GamificationPlugin` instance; defaults to
                :class:`NullGamificationPlugin`.
            bridge: Optional :class:`QCActionBridge`; created automatically if
                omitted.
            warnings: Optional initial non-blocking warning messages.
        """
        self._plugin: GamificationPlugin = plugin if plugin is not None else NullGamificationPlugin()
        self._bridge: QCActionBridge = bridge if bridge is not None else QCActionBridge()
        self._warnings: list[str] = list(warnings) if warnings else []
        self._event_log: list[dict[str, Any]] = []
        self._telemetry_patches: dict[str, Any] = {}

    @classmethod
    def from_spec(
        cls,
        spec: Optional[str],
        *,
        config: Optional[dict[str, Any]] = None,
        registry: Optional[PluginRegistry] = None,
        bridge: Optional[QCActionBridge] = None,
    ) -> GamificationHost:
        """Construct a host from a CLI plugin specification with safe fallback.

        If loading ``spec`` fails for any reason, logs a warning, records a
        non-blocking warning on the host, and falls back to
        :class:`NullGamificationPlugin`.

        Args:
            spec: Plugin ID, entry point name, ``'module.path:ClassName'``, or
                ``None``/``'none'``.
            config: Optional plugin configuration dictionary.
            registry: Optional :class:`PluginRegistry` instance.
            bridge: Optional :class:`QCActionBridge` instance.

        Returns:
            Initialized :class:`GamificationHost`.
        """
        active_registry = registry if registry is not None else PluginRegistry()
        init_warnings: list[str] = []
        try:
            plugin = active_registry.load(spec, config=config)
        except (PluginLoadError, Exception) as exc:  # noqa: BLE001
            warning_msg = f"Failed to load gamification plugin {spec!r}; falling back to 'none': {exc}"
            logger.warning(warning_msg)
            init_warnings.append(warning_msg)
            plugin = NullGamificationPlugin()
        return cls(plugin=plugin, bridge=bridge, warnings=init_warnings)

    @property
    def plugin(self) -> GamificationPlugin:
        """Active gamification plugin instance."""
        return self._plugin

    @property
    def bridge(self) -> QCActionBridge:
        """Action bridge mediating Tier-2 plugin actions."""
        return self._bridge

    @property
    def is_active(self) -> bool:
        """Return ``True`` when a non-null gamification plugin is mounted."""
        return self._plugin.metadata.plugin_id != "none"

    @property
    def warnings(self) -> tuple[str, ...]:
        """Immutable snapshot of recorded non-blocking plugin warnings."""
        return tuple(self._warnings)

    @property
    def event_log(self) -> tuple[dict[str, Any], ...]:
        """Immutable snapshot of opaque lifecycle events recorded by the host."""
        return tuple(self._event_log)

    def record_warning(self, message: str) -> None:
        """Log and record a non-blocking warning."""
        logger.warning(message)
        self._warnings.append(message)

    def pop_warnings(self) -> list[str]:
        """Return and clear all currently recorded non-blocking warnings."""
        pending = list(self._warnings)
        self._warnings.clear()
        return pending

    def _apply_effect(self, effect: Optional[PluginEffect]) -> PluginEffect:
        """Process returned ``PluginEffect`` actions and telemetry patches safely."""
        if effect is None:
            return PluginEffect()
        if not isinstance(effect, PluginEffect):
            self.record_warning(f"Plugin {self._plugin.metadata.plugin_id!r} returned non-PluginEffect object ({type(effect).__name__}); ignoring.")
            return PluginEffect()

        if effect.actions:
            self._bridge.enqueue_many(effect.actions)
        if effect.telemetry_patch:
            self._telemetry_patches.update(effect.telemetry_patch)
        return effect

    def dispatch_event(self, event: AnyGamificationEvent) -> PluginEffect:
        """Dispatch a frozen lifecycle event to the active plugin with error isolation.

        Args:
            event: One of the 10 canonical frozen gamification events.

        Returns:
            ``PluginEffect`` returned by the plugin, or an empty
            ``PluginEffect()`` on no-op or isolated error.
        """
        hook_name = EVENT_HOOK_MAP.get(event.event_type)
        if self.is_active:
            self._event_log.append(event.model_dump(mode="json"))

        if not hook_name:
            self.record_warning(f"No hook mapped for event_type={event.event_type!r}.")
            return PluginEffect()

        hook = getattr(self._plugin, hook_name, None)
        if not callable(hook):
            self.record_warning(f"Plugin {self._plugin.metadata.plugin_id!r} is missing callable hook {hook_name!r}.")
            return PluginEffect()

        try:
            raw_effect = hook(event)
        except Exception as exc:  # noqa: BLE001
            self.record_warning(f"Plugin {self._plugin.metadata.plugin_id!r} raised in {hook_name}: {exc}")
            return PluginEffect()

        return self._apply_effect(raw_effect)

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """Render ``ctx.slot`` on the active plugin inside an error-isolation guard.

        Skips rendering cleanly when the active plugin does not declare
        ``ctx.slot`` in ``metadata.supported_slots``.

        Args:
            ctx: Privacy-safe :class:`RenderContext` snapshot.
            container: Optional Streamlit container or mock mount target.

        Returns:
            ``PluginEffect`` returned by the plugin, or empty ``PluginEffect()``.
        """
        if not self.is_active or ctx.slot not in self._plugin.metadata.supported_slots:
            return PluginEffect()

        try:
            raw_effect = self._plugin.render_slot(ctx, container)
        except Exception as exc:  # noqa: BLE001
            self.record_warning(f"Plugin {self._plugin.metadata.plugin_id!r} raised in render_slot({ctx.slot.value}): {exc}")
            return PluginEffect()

        return self._apply_effect(raw_effect)

    def flush_actions(self, *, active_page_token: Optional[str] = None) -> list[ActionDispatchResult]:
        """Flush queued actions on the host's :class:`QCActionBridge`."""
        return self._bridge.flush_pending(active_page_token=active_page_token)

    @staticmethod
    def build_telemetry_path(
        out_dir: Path | str,
        *,
        rater_id: str,
        pipeline: str,
        qc_task: str,
        session_id: str,
    ) -> Path:
        """Construct the sidecar telemetry path under ``<out_dir>/gamification/``.

        Produces ``<out_dir>/gamification/<rater>_<pipeline>_<task>_<session_id>.json``
        with every filename component safely sanitized.

        Args:
            out_dir: Root QC Studio output directory.
            rater_id: Rater identifier.
            pipeline: Pipeline identifier.
            qc_task: QC task identifier.
            session_id: QC session identifier.

        Returns:
            Resolved target JSON path within ``<out_dir>/gamification/``.
        """
        safe_rater = sanitize_rater_id(rater_id)
        safe_pipeline = _sanitize_filename_segment(pipeline, "pipeline")
        safe_task = _sanitize_filename_segment(qc_task, "task")
        safe_session = _sanitize_filename_segment(session_id, "session")

        gamification_dir = (Path(out_dir).expanduser().resolve()) / "gamification"
        filename = f"{safe_rater}_{safe_pipeline}_{safe_task}_{safe_session}.json"
        target = (gamification_dir / filename).resolve()
        if target.parent != gamification_dir:
            raise ValueError("Resolved telemetry export path escapes gamification output directory.")
        return target

    def export_telemetry(
        self,
        out_dir: Path | str,
        *,
        rater_id: str,
        pipeline: str,
        qc_task: str,
        session_id: str,
    ) -> Optional[Path]:
        """Atomically export sidecar gamification telemetry JSON.

        Never touches QC Studio's 15-column ``*_qc_status.tsv`` files and never
        crashes core QC on plugin or I/O errors.

        Args:
            out_dir: Root QC Studio output directory.
            rater_id: Rater identifier.
            pipeline: Pipeline identifier.
            qc_task: QC task identifier.
            session_id: QC session identifier.

        Returns:
            Path to the written sidecar JSON file, or ``None`` if export failed.
        """
        try:
            target_path = self.build_telemetry_path(
                out_dir,
                rater_id=rater_id,
                pipeline=pipeline,
                qc_task=qc_task,
                session_id=session_id,
            )
        except Exception as exc:  # noqa: BLE001
            self.record_warning(f"Failed to resolve gamification telemetry export path: {exc}")
            return None

        plugin_snapshot: dict[str, Any] = {}
        try:
            raw_snapshot = self._plugin.get_telemetry_snapshot()
            if isinstance(raw_snapshot, dict):
                plugin_snapshot = raw_snapshot
            else:
                self.record_warning(
                    f"Plugin {self._plugin.metadata.plugin_id!r} returned non-dict telemetry snapshot ({type(raw_snapshot).__name__})."
                )
        except Exception as exc:  # noqa: BLE001
            self.record_warning(f"Plugin {self._plugin.metadata.plugin_id!r} raised in get_telemetry_snapshot: {exc}")

        payload = {
            "schema_version": "1.0",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "rater_id": sanitize_rater_id(rater_id),
            "pipeline": pipeline,
            "qc_task": qc_task,
            "session_id": session_id,
            "plugin": self._plugin.metadata.model_dump(mode="json"),
            "plugin_telemetry": plugin_snapshot,
            "telemetry_patches": dict(self._telemetry_patches),
            "events": list(self._event_log),
            "warnings": list(self._warnings),
        }

        tmp_path: Optional[Path] = None
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            serialized = json.dumps(payload, indent=2, default=str) + "\n"
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target_path.parent,
                prefix=f".{target_path.stem}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(serialized)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            os.replace(tmp_path, target_path)
            tmp_path = None
            return target_path
        except Exception as exc:  # noqa: BLE001
            self.record_warning(f"Failed to export gamification sidecar telemetry to {target_path}: {exc}")
            return None
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
