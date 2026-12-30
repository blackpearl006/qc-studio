"""Core plugin protocol, UI slot identifiers, descriptors, and render context."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from gamification.actions import PluginAction
from gamification.events import (
    ItemLoadedEvent,
    NavigationEvent,
    NoteEditedEvent,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    RemediationStateChangedEvent,
    RuleReferenceRequestedEvent,
    SentinelEvaluatedEvent,
    SessionCompletedEvent,
    SessionStartedEvent,
)
from models.gamification_models import GamificationPolicy, RaterProfile

TargetKind = Literal["verdict", "artifact", "cortical", "volumetric", "facet"]
Hemisphere = Literal["L", "R", "M"]
AnatomicalLobe = Literal["frontal", "temporal", "parietal", "occipital", "subcortical", "cerebellum"]


class SlotId(str, Enum):
    """Supported UI mount slots for opt-in gamification plugins."""

    LANDING_CONFIG = "landing_config"
    SIDEBAR_COMPACT = "sidebar_compact"
    HUD_TOP = "hud_top"
    SIDE_PANEL_RIGHT = "side_panel_right"
    OVERLAY_MODAL = "overlay_modal"
    SUMMARY_RECAP = "summary_recap"


class TargetDescriptor(BaseModel):
    """Normalized description of a single rateable target for plugin rendering."""

    model_config = ConfigDict(frozen=True)

    target_id: str = Field(description="Exact facet name or task ID used by QC Studio.")
    label: str = Field(description="Human-readable label for display.")
    kind: TargetKind = Field(description="Target category: verdict, artifact, cortical, volumetric, or facet.")
    hemisphere: Optional[Hemisphere] = Field(default=None, description="Hemisphere ('L', 'R', 'M') if applicable.")
    lobe: Optional[AnatomicalLobe] = Field(default=None, description="Canonical anatomical lobe, if applicable.")
    cluster: Optional[str] = Field(default=None, description="Canonical volumetric adjacency cluster, if applicable.")
    current_rating: Optional[str] = Field(default=None, description="Current rating value, or None if unrated.")
    scale: tuple[str, ...] = Field(default=("PASS", "FAIL", "UNCERTAIN"), description="Allowed rating options.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional anatomical or workflow metadata.")


class PluginMetadata(BaseModel):
    """Static metadata describing a gamification plugin."""

    model_config = ConfigDict(frozen=True)

    plugin_id: str = Field(description="Unique machine-readable plugin identifier.")
    display_name: str = Field(description="Human-readable plugin title.")
    version: str = Field(default="0.1.0", description="Plugin semantic version string.")
    description: str = Field(default="", description="Short description of the plugin experience.")
    author: str = Field(default="", description="Plugin author or maintainer.")
    supported_slots: tuple[SlotId, ...] = Field(default=(), description="UI slots this plugin renders into.")
    supports_standalone_arcade: bool = Field(default=False, description="Whether the plugin exposes a Standalone Arcade view.")
    supports_non_violent_policy: bool = Field(default=True, description="Whether the plugin supports non-violent skins.")
    default_panel_ratio: float = Field(default=0.42, description="Preferred right-side panel ratio (0.33..0.50).")
    requires_webgl: bool = Field(default=False, description="Whether the plugin requires browser WebGL.")


class RenderContext(BaseModel):
    """Privacy-safe snapshot passed to a plugin when rendering a UI slot.

    Never contains raw ``participant_id``, disk paths, or ``is_sentinel``.
    """

    model_config = ConfigDict(frozen=True)

    slot: SlotId = Field(description="Target UI slot currently being rendered.")
    session_id: str = Field(description="Active QC session identifier.")
    item_token: Optional[str] = Field(default=None, description="Opaque token of the currently displayed item.")
    qc_task: str = Field(default="", description="Primary active QC task identifier.")
    qc_tasks: tuple[str, ...] = Field(default=(), description="All active QC tasks on the page.")
    pipeline: str = Field(default="", description="Active QC pipeline identifier.")
    page_index: int = Field(default=0, ge=0, description="Displayed 1-based page index.")
    total_items: int = Field(default=0, ge=0, description="Total real cohort items.")
    targets: tuple[TargetDescriptor, ...] = Field(default=(), description="Normalized targets for the active task.")
    policy: GamificationPolicy = Field(default="standard", description="Active naming/visual policy.")
    panel_ratio: float = Field(default=0.42, description="Active right-panel width fraction.")
    mode: Literal["qc", "standalone_arcade"] = Field(default="qc", description="Execution mode ('qc' or 'standalone_arcade').")
    profile: Optional[RaterProfile] = Field(default=None, description="Current rater profile snapshot.")
    plugin_config: dict[str, Any] = Field(default_factory=dict, description="Validated plugin configuration options.")
    extra: dict[str, Any] = Field(default_factory=dict, description="Non-sensitive auxiliary rendering hints.")


class PluginEffect(BaseModel):
    """Structured side effects returned by plugin hooks or slot renders."""

    model_config = ConfigDict(frozen=True)

    actions: tuple[PluginAction, ...] = Field(default=(), description="Tier-2 actions to enqueue on QCActionBridge.")
    toast: Optional[str] = Field(default=None, description="Optional non-blocking notification text.")
    sound_cue: Optional[str] = Field(default=None, description="Optional client audio cue identifier.")
    request_rerun: bool = Field(default=False, description="Hint that the host should trigger a Streamlit rerun.")
    telemetry_patch: dict[str, Any] = Field(default_factory=dict, description="Optional sidecar telemetry attributes.")


@runtime_checkable
class GamificationPlugin(Protocol):
    """Structural protocol implemented by all opt-in QC Studio gamification plugins."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        ...

    def configure(self, config: dict[str, Any]) -> None:
        """Apply plugin-specific configuration options prior to session start."""
        ...

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """Render plugin UI for ``ctx.slot`` inside an optional Streamlit container."""
        ...

    def on_session_start(self, event: SessionStartedEvent) -> Optional[PluginEffect]:
        """Handle session initialization."""
        ...

    def on_item_loaded(self, event: ItemLoadedEvent) -> Optional[PluginEffect]:
        """Handle a new scan or blind Sentinel item loading."""
        ...

    def on_rating_submitted(self, event: RatingSubmittedEvent) -> Optional[PluginEffect]:
        """Handle a rating submission or commit."""
        ...

    def on_region_flagged(self, event: RegionFlaggedEvent) -> Optional[PluginEffect]:
        """Handle a single region, facet, or artifact flag event."""
        ...

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent) -> Optional[PluginEffect]:
        """Handle post-commit Sentinel grading feedback."""
        ...

    def on_remediation_state_changed(self, event: RemediationStateChangedEvent) -> Optional[PluginEffect]:
        """Handle a calibration FSM state transition."""
        ...

    def on_rule_reference_requested(self, event: RuleReferenceRequestedEvent) -> Optional[PluginEffect]:
        """Handle a request to inspect reference QC guidelines."""
        ...

    def on_note_edited(self, event: NoteEditedEvent) -> Optional[PluginEffect]:
        """Handle a text or Walkie-Talkie voice note update."""
        ...

    def on_navigation(self, event: NavigationEvent) -> Optional[PluginEffect]:
        """Handle page navigation or Standalone Arcade mode switches."""
        ...

    def on_session_complete(self, event: SessionCompletedEvent) -> Optional[PluginEffect]:
        """Handle completion of the QC session."""
        ...

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable sidecar telemetry payload for export."""
        ...


class BaseGamificationPlugin:
    """Convenience base class with safe no-op defaults for ``GamificationPlugin``."""

    _metadata: PluginMetadata = PluginMetadata(
        plugin_id="base",
        display_name="Base Plugin",
    )

    def __init__(self) -> None:
        self._config: dict[str, Any] = {}

    @property
    def metadata(self) -> PluginMetadata:
        """Return static plugin metadata."""
        return self._metadata

    def configure(self, config: dict[str, Any]) -> None:
        """Store plugin configuration dictionary."""
        self._config = dict(config)

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """No-op default slot renderer."""
        return PluginEffect()

    def on_session_start(self, event: SessionStartedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_item_loaded(self, event: ItemLoadedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_rating_submitted(self, event: RatingSubmittedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_region_flagged(self, event: RegionFlaggedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_remediation_state_changed(self, event: RemediationStateChangedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_rule_reference_requested(self, event: RuleReferenceRequestedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_note_edited(self, event: NoteEditedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_navigation(self, event: NavigationEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def on_session_complete(self, event: SessionCompletedEvent) -> Optional[PluginEffect]:
        """No-op default hook."""
        return None

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Return empty sidecar telemetry by default."""
        return {}
