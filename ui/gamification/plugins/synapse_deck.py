"""Synapse Deck — lightweight card-hand placeholder gamification plugin.

Demonstrates the generalized ``GamificationPlugin`` API with a 3-card
``PASS`` / ``UNCERTAIN`` / ``FAIL`` verdict hand and a combo/score counter.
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

VERDICT_CARDS: tuple[tuple[str, str, Literal["explicit_pass", "low", "high"]], ...] = (
    ("PASS", "🟢 PASS", "explicit_pass"),
    ("UNCERTAIN", "🟡 UNCERTAIN", "low"),
    ("FAIL", "🔴 FAIL", "high"),
)

PLACEHOLDER_NOTE = "Placeholder — extendable via Plugin API"


class SynapseDeckPlugin(BaseGamificationPlugin):
    """Clean placeholder plugin implementing a 3-card verdict hand with combo scoring."""

    _metadata: PluginMetadata = PluginMetadata(
        plugin_id="synapse_deck",
        display_name="Synapse Deck",
        version="0.1.0",
        description="Placeholder 3-card PASS / UNCERTAIN / FAIL roguelike hand plugin.",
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
        self._score: int = 0
        self._combo: int = 0
        self._max_combo: int = 0
        self._cards_played: int = 0
        self._items_seen: int = 0

    def _next_action_id(self, suffix: str) -> str:
        """Return a unique deterministic action ID for this plugin instance."""
        self._action_seq += 1
        return f"synapse_deck-{suffix}-{self._action_seq}"

    def play_verdict_card(self, ctx: RenderContext, rating: str) -> PluginEffect:
        """Emit canonical ``PluginAction``(s) for playing a ``PASS`` / ``UNCERTAIN`` / ``FAIL`` card."""
        normalized = rating.strip().upper()
        confidence: Literal["explicit_pass", "low", "high"] = (
            "explicit_pass" if normalized == "PASS" else ("low" if normalized == "UNCERTAIN" else "high")
        )
        page_token = ctx.item_token or ""
        qc_task = ctx.qc_task or "qc"
        self._cards_played += 1

        multi_targets = [t for t in ctx.targets if t.kind != "verdict"]
        if multi_targets:
            if normalized == "PASS":
                action = CommitAndNavigateAction(
                    action_id=self._next_action_id("pass-hand"),
                    source=self.metadata.plugin_id,
                    page_token=page_token,
                    direction="next",
                    explicit_all_clear=True,
                    confidence="explicit_pass",
                    target_scope="single_task",
                )
                return PluginEffect(actions=(action,), telemetry_patch={"last_card": normalized})
            chosen = next((t for t in multi_targets if t.current_rating is None), multi_targets[0])
            action = FlagRegionAction(
                action_id=self._next_action_id(f"flag-{normalized.lower()}"),
                source=self.metadata.plugin_id,
                page_token=page_token,
                qc_task=qc_task,
                target_id=chosen.target_id,
                rating=normalized,
                confidence=confidence,
                target_scope="region_or_facet",
            )
            return PluginEffect(actions=(action,), telemetry_patch={"last_card": normalized, "target_id": chosen.target_id})

        set_action = SetRatingAction(
            action_id=self._next_action_id(f"card-{normalized.lower()}"),
            source=self.metadata.plugin_id,
            page_token=page_token,
            qc_task=qc_task,
            rating=normalized,
            confidence=confidence,
            target_scope="single_task",
        )
        if normalized == "PASS":
            commit_action = CommitAndNavigateAction(
                action_id=self._next_action_id("commit-pass"),
                source=self.metadata.plugin_id,
                page_token=page_token,
                direction="next",
                explicit_all_clear=True,
                confidence="explicit_pass",
                target_scope="single_task",
            )
            return PluginEffect(actions=(set_action, commit_action), telemetry_patch={"last_card": normalized})

        return PluginEffect(actions=(set_action,), telemetry_patch={"last_card": normalized})

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        """Render the lightweight 3-card verdict hand and combo/score HUD in ``SIDE_PANEL_RIGHT``."""
        if ctx.slot != SlotId.SIDE_PANEL_RIGHT:
            return PluginEffect()

        ui = container
        if ui is None:
            import streamlit as st

            ui = st

        ui.subheader("🃏 Synapse Deck")
        m_cols = ui.columns(2)
        m_cols[0].metric("Deck Score", str(self._score))
        m_cols[1].metric("Combo", f"x{max(1, self._combo)}")

        card_cols = ui.columns(3)
        for col, (rating, label, _conf) in zip(card_cols, VERDICT_CARDS):
            if col.button(label, key=f"sd_card_{rating}_{ctx.page_index}", width="stretch"):
                return self.play_verdict_card(ctx, rating)

        if ui.button("Play Hand & Next ▶️", key=f"sd_commit_{ctx.page_index}", width="stretch"):
            return PluginEffect(
                actions=(
                    CommitAndNavigateAction(
                        action_id=self._next_action_id("commit-hand"),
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
        """Count loaded scans."""
        self._items_seen += 1
        return None

    def on_rating_submitted(self, event: RatingSubmittedEvent) -> Optional[PluginEffect]:
        """Award combo-multiplied placeholder score on submitted ratings."""
        self._combo += 1
        self._max_combo = max(self._max_combo, self._combo)
        self._score += 10 * self._combo
        return None

    def on_region_flagged(self, event: RegionFlaggedEvent) -> Optional[PluginEffect]:
        """Add small region-flagging score."""
        self._score += 5
        return None

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent) -> Optional[PluginEffect]:
        """Boost combo on clean Calibration Checks and reset combo on misses."""
        if event.outcome == "EXACT_PASS":
            self._combo += 2
            self._max_combo = max(self._max_combo, self._combo)
            self._score += 50
        else:
            self._combo = 0
        return None

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Return lightweight JSON-serializable deck telemetry."""
        return {
            "score": self._score,
            "combo": self._combo,
            "max_combo": self._max_combo,
            "cards_played": self._cards_played,
            "items_seen": self._items_seen,
        }


__all__ = ["PLACEHOLDER_NOTE", "SynapseDeckPlugin", "VERDICT_CARDS"]
