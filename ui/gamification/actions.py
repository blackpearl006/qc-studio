"""Unified Tier-2 PluginAction models emitted by gamification plugins."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from gamification.arsenal import WeaponClass

ActionConfidence = Literal["low", "high", "explicit_pass"]
ActionPrecision = Literal["standard", "pinpoint"]
ActionTargetScope = Literal["single_task", "region_or_facet", "pinpoint_facet", "whole_brain_bulk"]


class BasePluginAction(BaseModel):
    """Frozen base model for all authoritative Tier-2 plugin actions."""

    model_config = ConfigDict(frozen=True)

    action_id: str = Field(description="Globally/session-unique action ID for idempotent deduplication.")
    source: str = Field(default="plugin", description="Originating plugin or input source identifier.")
    page_token: str = Field(default="", description="Opaque token of the item on which the action originated.")
    weapon_class: Optional[WeaponClass] = Field(default=None, description="Weapon class semantics, if applicable.")
    confidence: ActionConfidence = Field(default="high", description="Confidence level of the rater action.")
    precision: ActionPrecision = Field(default="standard", description="Targeting precision of the rater action.")
    target_scope: ActionTargetScope = Field(default="single_task", description="Spatial or task scope of the action.")
    client_ts_ms: int = Field(default=0, ge=0, description="Client-side UTC timestamp in milliseconds.")
    page_dwell_ms: int = Field(default=0, ge=0, description="Client-measured dwell time on the active item in ms.")

    @field_validator("action_id", mode="before")
    @classmethod
    def _validate_action_id(cls, value: object) -> str:
        """Reject empty or whitespace-only ``action_id`` values."""
        if not isinstance(value, str) or not value.strip():
            raise ValueError("action_id must be a non-empty string.")
        return value.strip()


class SetRatingAction(BasePluginAction):
    """Set the task-level verdict on a single-rating QC task."""

    action_type: Literal["set_rating"] = "set_rating"
    qc_task: str = Field(description="Target QC task identifier.")
    rating: str = Field(description="Selected rating value (e.g., PASS, FAIL, UNCERTAIN).")
    target_scope: ActionTargetScope = Field(default="single_task")


class FlagRegionAction(BasePluginAction):
    """Flag or clear a specific facet, cortical parcel, nucleus, or artifact."""

    action_type: Literal["flag_region"] = "flag_region"
    qc_task: str = Field(description="Target QC task identifier.")
    target_id: str = Field(description="Canonical facet or anatomical target identifier.")
    rating: Optional[str] = Field(default="FAIL", description="Rating to apply, or None when undoing a flag.")
    undo: bool = Field(default=False, description="True when undoing/reverting a previous flag action.")
    target_scope: ActionTargetScope = Field(default="region_or_facet")


class SetBulkFacetsAction(BasePluginAction):
    """Apply one rating across all facets (or a specified subset) of a multi-facet task."""

    action_type: Literal["set_bulk_facets"] = "set_bulk_facets"
    qc_task: str = Field(description="Target QC task identifier.")
    rating: str = Field(description="Bulk rating value to apply (e.g., FAIL for heavy ordnance, PASS for All-Pass).")
    facet_ids: tuple[str, ...] = Field(
        default=(),
        description="Optional subset of facet IDs; empty tuple applies to all facets in the task.",
    )
    target_scope: ActionTargetScope = Field(default="whole_brain_bulk")


class CommitAndNavigateAction(BasePluginAction):
    """Commit the current item (including explicit All-Clear confirmation) and navigate."""

    action_type: Literal["commit_and_navigate"] = "commit_and_navigate"
    direction: Literal["next", "previous"] = Field(default="next", description="Navigation direction after commit.")
    explicit_all_clear: bool = Field(
        default=False,
        description="True when confirming an intact Default-PASS item with zero flagged regions.",
    )
    confidence: ActionConfidence = Field(default="explicit_pass")
    target_scope: ActionTargetScope = Field(default="single_task")


class OpenReferenceRuleAction(BasePluginAction):
    """Request opening the QC reference rule drawer or jumping to a specific rule."""

    action_type: Literal["open_reference_rule"] = "open_reference_rule"
    rule_id: Optional[str] = Field(default=None, description="Specific rule identifier to inspect.")
    qc_task: str = Field(default="", description="Optional QC task context.")
    query: str = Field(default="", description="Optional free-text search query.")


class UpdatePluginPrefAction(BasePluginAction):
    """Update a per-rater plugin or display preference (e.g., panel ratio, mute, policy)."""

    action_type: Literal["update_plugin_pref"] = "update_plugin_pref"
    key: str = Field(description="Preference key to update.")
    value: Any = Field(description="New preference value.")


PluginAction = Annotated[
    Union[
        SetRatingAction,
        FlagRegionAction,
        SetBulkFacetsAction,
        CommitAndNavigateAction,
        OpenReferenceRuleAction,
        UpdatePluginPrefAction,
    ],
    Field(discriminator="action_type"),
]

_PLUGIN_ACTION_ADAPTER: TypeAdapter[PluginAction] = TypeAdapter(PluginAction)


def parse_plugin_action(payload: PluginAction | dict[str, Any]) -> PluginAction:
    """Validate and parse a raw dictionary or ``PluginAction`` instance.

    Args:
        payload: Action instance or JSON-compatible mapping with ``action_type``.

    Returns:
        Validated frozen ``PluginAction`` union member.
    """
    if isinstance(payload, BasePluginAction):
        return payload
    return _PLUGIN_ACTION_ADAPTER.validate_python(payload)
