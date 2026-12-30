"""Cortex Recon — lightweight dossier & connectome placeholder gamification plugin.

Demonstrates the generalized ``GamificationPlugin`` API with a Connectome node
progress counter and ``APPROVED`` / ``HOLD`` / ``QUARANTINE`` stamp buttons.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from gamification.actions import CommitAndNavigateAction, FlagRegionAction, SetRatingAction
from gamification.events import (
    ItemLoadedEvent,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    SentinelEvaluatedEvent,
)
from gamification.protocol import BaseGamificationPlugin, PluginEffect, PluginMetadata, RenderContext, SlotId

RECON_STAMPS: tuple[tuple[str, str, str, Literal["explicit_pass", "low", "high"]], ...] = (
    ("APPROVED", "✅ APPROVED", "PASS", "explicit_pass"),
    ("HOLD", "⏸️ HOLD", "UNCERTAIN", "low"),
    ("QUARANTINE", "⛔ QUARANTINE", "FAIL", "high"),
)

_STAMP_TO_RATING: dict[str, tuple[str, Literal["explicit_pass", "low", "high"]]] = {
    stamp: (rating, conf) for stamp, _label, rating, conf in RECON_STAMPS
}

PLACEHOLDER_NOTE = "Placeholder — extendable via Plugin API"


class CortexReconPlugin(BaseGamificationPlugin):
    """Clean placeholder plugin implementing a Connectome dossier with inspection stamps."""

    _metadata: PluginMetadata = PluginMetadata(
        plugin_id="cortex_recon",
        display_name="Cortex Recon",
        version="0.1.0",
        description="Placeholder connectome progress counter & APPROVED / HOLD / QUARANTINE stamp plugin.",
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
        self._mapped_tokens: set[str] = set()
        self._stamps_applied: int = 0
        self._audits_seen: int = 0
        self._audits_passed: int = 0
        self._last_stamp: Optional[str] = None

    def _next_action_id(self, suffix: str) -> str:
        """Return a unique deterministic action ID for this plugin instance."""
        self._action_seq += 1
        return f"cortex_recon-{suffix}-{self._action_seq}"

    def apply_stamp(self, ctx: RenderContext, stamp: str) -> PluginEffect:
        """Emit canonical ``PluginAction``(s) for ``APPROVED``, ``HOLD``, or ``QUARANTINE``."""
        normalized = stamp.strip().upper()
        if normalized not in _STAMP_TO_RATING:
            raise ValueError(f"Unsupported Cortex Recon stamp: {stamp!r}")

        rating, confidence = _STAMP_TO_RATING[normalized]
        page_token = ctx.item_token or ""
        qc_task = ctx.qc_task or "qc"
        self._stamps_applied += 1
        self._last_stamp = normalized

        multi_targets = [t for t in ctx.targets if t.kind != "verdict"]
        if multi_targets:
            if rating == "PASS":
                action = CommitAndNavigateAction(
                    action_id=self._next_action_id("stamp-approved"),
                    source=self.metadata.plugin_id,
                    page_token=page_token,
                    direction="next",
                    explicit_all_clear=True,
                    confidence="explicit_pass",
                    target_scope="single_task",
                )
                return PluginEffect(actions=(action,), telemetry_patch={"stamp": normalized})

            chosen = next((t for t in multi_targets if t.current_rating is None), multi_targets[0])
            action = FlagRegionAction(
                action_id=self._next_action_id(f"stamp-{normalized.lower()}"),
                source=self.metadata.plugin_id,
                page_token=page_token,
                qc_task=qc_task,
                target_id=chosen.target_id,
                rating=rating,
                confidence=confidence,
                target_scope="region_or_facet",
            )
            return PluginEffect(actions=(action,), telemetry_patch={"stamp": normalized, "target_id": chosen.target_id})

        set_action = SetRatingAction(
            action_id=self._next_action_id(f"stamp-{normalized.lower()}"),
            source=self.metadata.plugin_id,
            page_token=page_token,
            qc_task=qc_task,
            rating=rating,
            confidence=confidence,
            target_scope="single_task",
        )
        if rating == "PASS":
            commit_action = CommitAndNavigateAction(
                action_id=self._next_action_id("file-approved"),
                source=self.metadata.plugin_id,
                page_token=page_token,
                direction="next",
                explicit_all_clear=True,
                confidence="explicit_pass",
                target_scope="single_task",
            )
            return PluginEffect(actions=(set_action, commit_action), telemetry_patch={"stamp": normalized})

        return PluginEffect(actions=(set_action,), telemetry_patch={"stamp": normalized})

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """Render the lightweight Connectome progress counter and stamp pad in ``SIDE_PANEL_RIGHT``."""
        if ctx.slot != SlotId.SIDE_PANEL_RIGHT:
            return PluginEffect()

        ui = container
        if ui is None:
            import streamlit as st

            ui = st

        ui.subheader("🧠 Cortex Recon")
        total = max(1, int(ctx.total_items)) if ctx.total_items > 0 else max(1, len(self._mapped_tokens))
        mapped = len(self._mapped_tokens)
        progress = min(1.0, mapped / float(total))
        ui.metric("Connectome Nodes Mapped", f"{mapped} / {ctx.total_items}" if ctx.total_items > 0 else str(mapped))
        ui.progress(progress)

        stamp_cols = ui.columns(3)
        for col, (stamp_id, label, _rating, _conf) in zip(stamp_cols, RECON_STAMPS):
            if col.button(label, key=f"cr_stamp_{stamp_id}_{ctx.page_index}", width="stretch"):
                return self.apply_stamp(ctx, stamp_id)

        if ui.button("📋 File Dossier & Next", key=f"cr_file_{ctx.page_index}", width="stretch"):
            return PluginEffect(
                actions=(
                    CommitAndNavigateAction(
                        action_id=self._next_action_id("file-dossier"),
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
        """Reset transient stamp state when a new dossier loads."""
        self._last_stamp = None
        return None

    def on_rating_submitted(self, event: RatingSubmittedEvent) -> Optional[PluginEffect]:
        """Increment unique connectome node progress on committed ratings."""
        if event.item_token:
            self._mapped_tokens.add(event.item_token)
        return None

    def on_region_flagged(self, event: RegionFlaggedEvent) -> Optional[PluginEffect]:
        """Record region flag without double-counting connectome completion."""
        return None

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent) -> Optional[PluginEffect]:
        """Track Reviewer audit calibration checks."""
        self._audits_seen += 1
        if event.outcome == "EXACT_PASS":
            self._audits_passed += 1
        return None

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Return lightweight JSON-serializable connectome telemetry."""
        return {
            "nodes_mapped": len(self._mapped_tokens),
            "stamps_applied": self._stamps_applied,
            "audits_seen": self._audits_seen,
            "audits_passed": self._audits_passed,
            "last_stamp": self._last_stamp,
        }


__all__ = ["CortexReconPlugin", "PLACEHOLDER_NOTE", "RECON_STAMPS"]
