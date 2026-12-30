"""Plugin registry supporting built-ins, Python entry points, and dynamic module loading."""

from __future__ import annotations

import importlib
import importlib.metadata
import logging
import re
from collections.abc import Callable
from typing import Any, Optional

from gamification.plugins.cortex_range import CortexRangePlugin
from gamification.plugins.cortex_recon import CortexReconPlugin
from gamification.plugins.neuro_runner import NeuroRunnerPlugin
from gamification.plugins.null_plugin import NullGamificationPlugin
from gamification.plugins.synapse_deck import SynapseDeckPlugin
from gamification.protocol import GamificationPlugin

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "qc_studio.gamification"
BUILTIN_PLUGIN_IDS: tuple[str, ...] = (
    "none",
    "cortex_range",
    "neuro_runner",
    "synapse_deck",
    "cortex_recon",
)
_MODULE_SPEC_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*$")

PluginFactory = Callable[[], GamificationPlugin]


class PluginLoadError(RuntimeError):
    """Raised when a requested gamification plugin cannot be resolved or validated."""


class PluginRegistry:
    """Discovers, validates, and instantiates opt-in gamification plugins.

    Resolution order for ``load(spec)``:
        1. Empty string or ``'none'`` -> built-in :class:`NullGamificationPlugin`.
        2. Explicitly registered built-in plugin IDs.
        3. Installed ``importlib.metadata`` entry points in group
           ``'qc_studio.gamification'``.
        4. Dynamic ``'module.path:ClassName'`` import specifications.
    """

    def __init__(self, *, entry_point_group: str = ENTRY_POINT_GROUP) -> None:
        """Initialize the registry with built-in plugins."""
        self._entry_point_group = entry_point_group
        self._builtins: dict[str, PluginFactory] = {
            "none": NullGamificationPlugin,
            "cortex_range": CortexRangePlugin,
            "neuro_runner": NeuroRunnerPlugin,
            "synapse_deck": SynapseDeckPlugin,
            "cortex_recon": CortexReconPlugin,
        }

    @property
    def entry_point_group(self) -> str:
        """Return the ``importlib.metadata`` entry-point group name."""
        return self._entry_point_group

    def register(self, plugin_id: str, factory: PluginFactory, *, overwrite: bool = False) -> None:
        """Register a built-in plugin class or zero-argument factory.

        Args:
            plugin_id: Machine-readable plugin identifier.
            factory: Class or zero-argument callable returning a plugin instance.
            overwrite: Allow replacing an existing registration when ``True``.

        Raises:
            ValueError: If ``plugin_id`` is empty or already registered while
                ``overwrite`` is ``False``.
        """
        normalized = plugin_id.strip()
        if not normalized:
            raise ValueError("plugin_id must be a non-empty string.")
        if normalized in self._builtins and not overwrite:
            raise ValueError(f"Plugin ID {normalized!r} is already registered.")
        self._builtins[normalized] = factory

    def discover_entry_points(self) -> dict[str, Any]:
        """Discover installed entry points for ``self.entry_point_group``."""
        discovered: dict[str, Any] = {}
        try:
            eps = importlib.metadata.entry_points(group=self._entry_point_group)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to inspect entry points for %s: %s", self._entry_point_group, exc)
            return discovered

        for ep in eps:
            if ep.name not in discovered:
                discovered[ep.name] = ep
        return discovered

    def list_available(self) -> list[str]:
        """Return sorted list of available built-in and entry-point plugin IDs."""
        names = set(self._builtins.keys()) | set(self.discover_entry_points().keys())
        return sorted(names)

    def list_picker_options(self) -> list[str]:
        """Return available plugin IDs ordered for UI pickers (built-ins first, then extras)."""
        available = set(self._builtins.keys()) | set(self.discover_entry_points().keys())
        ordered = [pid for pid in BUILTIN_PLUGIN_IDS if pid in available]
        extras = sorted(available - set(ordered))
        return ordered + extras

    def _instantiate_and_validate(self, target: Any, spec: str, config: Optional[dict[str, Any]]) -> GamificationPlugin:
        """Instantiate a class/factory, check protocol compliance, and configure it."""
        try:
            instance = target() if callable(target) else target
        except Exception as exc:  # noqa: BLE001
            raise PluginLoadError(f"Failed to instantiate gamification plugin {spec!r}: {exc}") from exc

        if not isinstance(instance, GamificationPlugin):
            raise PluginLoadError(f"Loaded object for {spec!r} ({type(instance).__name__}) does not satisfy the GamificationPlugin protocol.")

        if config is not None:
            try:
                instance.configure(dict(config))
            except Exception as exc:  # noqa: BLE001
                raise PluginLoadError(f"Failed to configure gamification plugin {spec!r}: {exc}") from exc

        return instance

    def _load_from_module_spec(self, spec: str, config: Optional[dict[str, Any]]) -> GamificationPlugin:
        """Dynamically load a plugin from a ``'module.path:ClassName'`` string."""
        if not _MODULE_SPEC_RE.match(spec):
            raise PluginLoadError(f"Invalid dynamic plugin specification {spec!r}. Expected 'module.path:ClassName'.")

        module_path, attr_name = spec.split(":", 1)
        try:
            module = importlib.import_module(module_path)
        except Exception as exc:  # noqa: BLE001
            raise PluginLoadError(f"Failed to import plugin module {module_path!r} for {spec!r}: {exc}") from exc

        if not hasattr(module, attr_name):
            raise PluginLoadError(f"Module {module_path!r} does not define attribute {attr_name!r}.")

        target = getattr(module, attr_name)
        return self._instantiate_and_validate(target, spec, config)

    def load(self, spec: Optional[str], config: Optional[dict[str, Any]] = None) -> GamificationPlugin:
        """Resolve, instantiate, validate, and optionally configure a plugin.

        Args:
            spec: Built-in plugin ID, entry-point name, ``'module.path:ClassName'``
                string, or ``None``/``'none'`` for :class:`NullGamificationPlugin`.
            config: Optional plugin configuration dictionary passed to
                ``plugin.configure(config)``.

        Returns:
            Validated :class:`GamificationPlugin` instance.

        Raises:
            PluginLoadError: If ``spec`` cannot be found, imported,
                instantiated, configured, or fails protocol validation.
        """
        normalized = "none" if spec is None else spec.strip()
        if not normalized:
            normalized = "none"

        if normalized in self._builtins:
            return self._instantiate_and_validate(self._builtins[normalized], normalized, config)

        entry_points = self.discover_entry_points()
        if normalized in entry_points:
            ep = entry_points[normalized]
            try:
                loaded_target = ep.load()
            except Exception as exc:  # noqa: BLE001
                raise PluginLoadError(f"Failed to load entry point {normalized!r}: {exc}") from exc
            return self._instantiate_and_validate(loaded_target, normalized, config)

        if ":" in normalized:
            return self._load_from_module_spec(normalized, config)

        raise PluginLoadError(f"Unknown gamification plugin {normalized!r}. Available plugins: {', '.join(self.list_available())}.")
