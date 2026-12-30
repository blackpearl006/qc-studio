"""NeuroRunner: Lobe Highway — lightweight placeholder gamification plugin.

Demonstrates the generalized ``GamificationPlugin`` API with a 6-lane anatomical
lobe selector for FreeSurfer workflows (``Frontal``, ``Temporal``, ``Parietal``,
``Occipital``, ``Subcortical``, ``All-Clear``) and a 3-lane highway for single
or preproc QC tasks.
"""

from __future__ import annotations

from typing import Any, Optional

from gamification.actions import CommitAndNavigateAction, FlagRegionAction, SetRatingAction
from gamification.events import (
    ItemLoadedEvent,
    NavigationEvent,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    SentinelEvaluatedEvent,
)
from gamification.protocol import BaseGamificationPlugin, PluginEffect, PluginMetadata, RenderContext, SlotId

FREESURFER_LOBE_LANES: tuple[tuple[str, str], ...] = (
    ("frontal", "Frontal"),
    ("temporal", "Temporal"),
    ("parietal", "Parietal"),
    ("occipital", "Occipital"),
    ("subcortical", "Subcortical"),
    ("all_clear", "All-Clear"),
)

HIGHWAY_3_LANES: tuple[tuple[str, str], ...] = (
    ("FAIL", "Left: FAIL"),
    ("UNCERTAIN", "Center: UNCERTAIN"),
    ("PASS", "Right: PASS"),
)

PLACEHOLDER_NOTE = "Placeholder — extendable via Plugin API"


class NeuroRunnerPlugin(BaseGamificationPlugin):
    """Clean placeholder plugin implementing a Lobe Highway lane selector."""

    _metadata: PluginMetadata = PluginMetadata(
        plugin_id="neuro_runner",
        display_name="NeuroRunner: Lobe Highway",
        version="0.1.0",
        description="Placeholder 6-lobe FreeSurfer & 3-lane distortion highway plugin.",
        author="Nipoppy QC-Studio",
        supported_slots=(SlotId.SIDE_PANEL_RIGHT,),
        supports_standalone_arcade=False,
        supports_non_violent_policy=True,
        default_panel_ratio=0.38,
        requires_webgl=False,
    )

    def __init__(self) -> None:
        super().__init__()
        self._action_seq: int = 0
        self._active_lane: str = "all_clear"
        self._items_seen: int = 0
        self._lanes_selected: int = 0
        self._sentinels_passed: int = 0

    def _next_action_id(self, suffix: str) -> str:
        """Return a unique deterministic action ID for this plugin instance."""
        self._action_seq += 1
        return f"neuro_runner-{suffix}-{self._action_seq}"

    @staticmethod
    def is_freesurfer_lobe_track(ctx: RenderContext) -> bool:
        """Return ``True`` when the active workflow maps to FreeSurfer cortical/volumetric lobes."""
        if ctx.qc_task in ("FS_surface_workflow", "FS_volume_workflow"):
            return True
        return any(target.kind in ("cortical", "volumetric") for target in ctx.targets)

    def select_lobe_lane(self, ctx: RenderContext, lane_id: str) -> PluginEffect:
        """Emit canonical ``PluginAction``(s) for one of the 6 FreeSurfer lobe lanes."""
        self._active_lane = lane_id
        self._lanes_selected += 1
        page_token = ctx.item_token or ""
        qc_task = ctx.qc_task or "FS_surface_workflow"

        if lane_id == "all_clear":
            action = CommitAndNavigateAction(
                action_id=self._next_action_id("all_clear"),
                source=self.metadata.plugin_id,
                page_token=page_token,
                direction="next",
                explicit_all_clear=True,
                confidence="explicit_pass",
                target_scope="single_task",
            )
            return PluginEffect(actions=(action,), telemetry_patch={"active_lane": lane_id})

        matching_lobes = {"subcortical", "cerebellum"} if lane_id == "subcortical" else {lane_id}
        candidates = [t for t in ctx.targets if t.lobe in matching_lobes]
        unflagged = [t for t in candidates if t.current_rating is None]
        chosen = unflagged[0] if unflagged else (candidates[0] if candidates else None)
        target_id = chosen.target_id if chosen is not None else lane_id

        action = FlagRegionAction(
            action_id=self._next_action_id(f"lobe-{lane_id}"),
            source=self.metadata.plugin_id,
            page_token=page_token,
            qc_task=qc_task,
            target_id=target_id,
            rating="FAIL",
            confidence="high",
            target_scope="region_or_facet",
        )
        return PluginEffect(actions=(action,), telemetry_patch={"active_lane": lane_id, "flagged_target": target_id})

    def select_highway_lane(self, ctx: RenderContext, rating: str) -> PluginEffect:
        """Emit canonical ``PluginAction``(s) for the 3-lane single/preproc highway."""
        self._active_lane = rating.lower()
        self._lanes_selected += 1
        page_token = ctx.item_token or ""
        qc_task = ctx.qc_task or "qc"

        if rating == "PASS":
            actions = (
                SetRatingAction(
                    action_id=self._next_action_id("lane-pass"),
                    source=self.metadata.plugin_id,
                    page_token=page_token,
                    qc_task=qc_task,
                    rating="PASS",
                    confidence="explicit_pass",
                    target_scope="single_task",
                ),
                CommitAndNavigateAction(
                    action_id=self._next_action_id("commit-pass"),
                    source=self.metadata.plugin_id,
                    page_token=page_token,
                    direction="next",
                    explicit_all_clear=True,
                    confidence="explicit_pass",
                    target_scope="single_task",
                ),
            )
            return PluginEffect(actions=actions, telemetry_patch={"active_lane": "pass"})

        artifact_targets = [t for t in ctx.targets if t.kind == "artifact"]
        if artifact_targets:
            chosen = next((t for t in artifact_targets if t.current_rating is None), artifact_targets[0])
            action = FlagRegionAction(
                action_id=self._next_action_id(f"artifact-{rating.lower()}"),
                source=self.metadata.plugin_id,
                page_token=page_token,
                qc_task=qc_task,
                target_id=chosen.target_id,
                rating=rating,
                confidence="low" if rating == "UNCERTAIN" else "high",
                target_scope="region_or_facet",
            )
            return PluginEffect(actions=(action,), telemetry_patch={"active_lane": rating.lower()})

        action = SetRatingAction(
            action_id=self._next_action_id(f"lane-{rating.lower()}"),
            source=self.metadata.plugin_id,
            page_token=page_token,
            qc_task=qc_task,
            rating=rating,
            confidence="low" if rating == "UNCERTAIN" else "high",
            target_scope="single_task",
        )
        return PluginEffect(actions=(action,), telemetry_patch={"active_lane": rating.lower()})

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """Render the lightweight Lobe Highway placeholder panel in ``SIDE_PANEL_RIGHT``."""
        if ctx.slot != SlotId.SIDE_PANEL_RIGHT:
            return PluginEffect()

        ui = container
        if ui is None:
            import streamlit as st

            ui = st

        ui.subheader("🏃 NeuroRunner: Lobe Highway")
        ui.caption(f"Active lane: **{self._active_lane.replace('_', ' ').title()}** · Scans run: {self._items_seen}")

        if self.is_freesurfer_lobe_track(ctx):
            ui.markdown("**FreeSurfer 6-Lane Lobe Selector**")
            cols = ui.columns(2)
            for idx, (lane_id, label) in enumerate(FREESURFER_LOBE_LANES):
                if cols[idx % 2].button(label, key=f"nr_lobe_{lane_id}_{ctx.page_index}", width="stretch"):
                    return self.select_lobe_lane(ctx, lane_id)
        else:
            ui.markdown("**3-Lane Distortion Highway**")
            cols = ui.columns(3)
            for col, (rating, label) in zip(cols, HIGHWAY_3_LANES):
                if col.button(label, key=f"nr_hwy_{rating}_{ctx.page_index}", width="stretch"):
                    return self.select_highway_lane(ctx, rating)

        if ui.button("🚀 Blast Gate & Next", key=f"nr_commit_{ctx.page_index}", width="stretch"):
            return PluginEffect(
                actions=(
                    CommitAndNavigateAction(
                        action_id=self._next_action_id("blast-gate"),
                        source=self.metadata.plugin_id,
                        page_token=ctx.item_token or "",
                        direction="next",
                        explicit_all_clear=False,
                        confidence="high",
                        target_scope="single_task",
                    ),
                )
            )

        ui.caption(PLACEHOLDER_NOTE)
        return PluginEffect()

    def on_item_loaded(self, event: ItemLoadedEvent) -> Optional[PluginEffect]:
        """Track newly loaded scans and reset default cruise lane."""
        self._items_seen += 1
        self._active_lane = "all_clear"
        return None

    def on_rating_submitted(self, event: RatingSubmittedEvent) -> Optional[PluginEffect]:
        """Record committed verdicts."""
        if event.final_qc:
            self._active_lane = event.final_qc.lower()
        return None

    def on_region_flagged(self, event: RegionFlaggedEvent) -> Optional[PluginEffect]:
        """Mirror flagged anatomical lobe into the active lane indicator."""
        if event.group:
            self._active_lane = event.group
        return None

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent) -> Optional[PluginEffect]:
        """Count passed Calibration Checks."""
        if event.outcome == "EXACT_PASS":
            self._sentinels_passed += 1
        return None

    def on_navigation(self, event: NavigationEvent) -> Optional[PluginEffect]:
        """Reset lane indicator on navigation transitions."""
        self._active_lane = "all_clear"
        return None

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Return lightweight JSON-serializable plugin telemetry."""
        return {
            "active_lane": self._active_lane,
            "items_seen": self._items_seen,
            "lanes_selected": self._lanes_selected,
            "sentinels_passed": self._sentinels_passed,
        }


__all__ = ["FREESURFER_LOBE_LANES", "HIGHWAY_3_LANES", "NeuroRunnerPlugin", "PLACEHOLDER_NOTE"]
