"""Default zero-impact ``NullGamificationPlugin`` mounted when ``--gamification none``."""

from __future__ import annotations

from typing import Any

from gamification.protocol import BaseGamificationPlugin, PluginEffect, PluginMetadata, RenderContext


class NullGamificationPlugin(BaseGamificationPlugin):
    """Strict no-op plugin preserving 100% of core QC Studio behavior."""

    _metadata: PluginMetadata = PluginMetadata(
        plugin_id="none",
        display_name="None (Core QC Studio)",
        version="1.0.0",
        description="Zero-impact default plugin when gamification is disabled.",
        author="Nipoppy QC-Studio",
        supported_slots=(),
        supports_standalone_arcade=False,
        supports_non_violent_policy=True,
        default_panel_ratio=0.33,
        requires_webgl=False,
    )

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """Render nothing and emit no side effects."""
        return PluginEffect()

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Return empty telemetry."""
        return {}
