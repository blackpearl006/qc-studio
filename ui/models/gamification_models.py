"""Pydantic models for opt-in gamification profiles, calibration, and arcade progression."""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

GamificationPolicy = Literal["standard", "non_violent"]
CalibrationFSMState = Literal["CALIBRATED", "WATCH", "REMEDIATION", "ESCALATED_ALERT"]

PANEL_RATIO_MIN = 0.33
PANEL_RATIO_MAX = 0.50
MAX_RATER_ID_LENGTH = 64

_SAFE_RATER_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def sanitize_rater_id(rater_id: str) -> str:
    """Validate and sanitize a rater identifier for safe filesystem storage.

    Blocks empty/whitespace strings, path separators (``/`` and ``\\``),
    parent-directory traversal sequences (``..``), null bytes, and single-dot
    names. Other non-filename characters (such as spaces) are normalized to
    underscores.

    Args:
        rater_id: Raw rater identifier provided by the CLI or landing page.

    Returns:
        Sanitized filesystem-safe rater identifier.

    Raises:
        ValueError: If ``rater_id`` is not a string, is empty, contains
            forbidden path tokens, or has no safe characters remaining.
    """
    if not isinstance(rater_id, str):
        raise ValueError("Rater ID must be a string.")

    raw = rater_id.strip()
    if not raw:
        raise ValueError("Rater ID must not be empty.")

    if "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw or raw == ".":
        raise ValueError(f"Rater ID contains forbidden path characters or sequences: {rater_id!r}")

    sanitized = _SAFE_RATER_CHARS_RE.sub("_", raw)
    sanitized = _MULTI_UNDERSCORE_RE.sub("_", sanitized)
    sanitized = sanitized.lstrip("._").rstrip("_")
    sanitized = sanitized[:MAX_RATER_ID_LENGTH].rstrip("_")

    if not sanitized or ".." in sanitized or sanitized == ".":
        raise ValueError(f"Rater ID contains no valid identifier characters: {rater_id!r}")

    return sanitized


class RaterPreferences(BaseModel):
    """Per-rater UI and gamification presentation preferences."""

    model_config = ConfigDict(validate_assignment=True)

    plugin_id: str = Field(default="none", description="Active gamification plugin identifier.")
    panel_ratio: float = Field(
        default=0.42,
        description="Right-hand gamification arena width fraction, clamped to [0.33, 0.50].",
    )
    policy: GamificationPolicy = Field(
        default="standard",
        description="Visual/naming policy for weapon themes ('standard' or 'non_violent').",
    )
    auto_crop: bool = Field(default=True, description="Enable visualization-only empty-border auto-cropping.")
    muted: bool = Field(default=False, description="Mute plugin audio cues.")
    reduced_motion: bool = Field(default=False, description="Reduce animations and screen-shake effects.")

    @field_validator("plugin_id", mode="before")
    @classmethod
    def _normalize_plugin_id(cls, value: object) -> str:
        """Normalize empty or whitespace plugin IDs to ``'none'``."""
        if value is None:
            return "none"
        text = str(value).strip()
        return text if text else "none"

    @field_validator("panel_ratio", mode="after")
    @classmethod
    def _clamp_panel_ratio(cls, value: float) -> float:
        """Clamp finite ``panel_ratio`` values into ``[0.33, 0.50]``."""
        if not math.isfinite(value):
            raise ValueError("panel_ratio must be a finite number.")
        return max(PANEL_RATIO_MIN, min(PANEL_RATIO_MAX, float(value)))


class CalibrationSummary(BaseModel):
    """Persistent summary of a rater's Sentinel calibration standing."""

    calibration_score: int = Field(default=0, description="Cumulative calibration score.")
    remediation_debt: float = Field(default=0.0, ge=0.0, description="Accumulated remediation debt.")
    fsm_state: CalibrationFSMState = Field(default="CALIBRATED", description="Current calibration FSM state.")
    consecutive_exact_passes: int = Field(default=0, ge=0, description="Consecutive exact Sentinel passes.")
    consecutive_misses: int = Field(default=0, ge=0, description="Consecutive Sentinel misses.")
    total_sentinels_seen: int = Field(default=0, ge=0, description="Total Sentinel probes completed.")
    total_sentinels_passed: int = Field(default=0, ge=0, description="Total Sentinel probes passed.")
    weak_rule_ids: list[str] = Field(default_factory=list, description="Rule IDs recently missed by this rater.")


class ArcadeProgression(BaseModel):
    """Standalone Arcade coin economy, unlock progression, and demotion state.

    Note:
        This state affects Standalone Arcade mode only. Real QC mode always
        grants full access to all 7 weapon tiers regardless of progression or
        demotion steps.
    """

    coins: int = Field(default=0, ge=0, description="Current spendable coin balance.")
    lifetime_coins_earned: int = Field(default=0, ge=0, description="Cumulative coins earned across sessions.")
    paid_real_scan_hashes: list[str] = Field(
        default_factory=list,
        description="Opaque hashes of real scans already rewarded to prevent double-dipping.",
    )
    rank_title: str = Field(default="Trainee", description="Current rank title corresponding to unlocked tier.")
    max_unlocked_tier: int = Field(default=0, description="Highest Standalone Arcade arsenal tier unlocked (0..6).")
    demotion_steps: int = Field(default=0, description="Temporary Standalone Arcade tier demotions from remediation.")
    equipped_arcade_weapon: str = Field(default="pistol", description="Currently equipped Standalone Arcade weapon ID.")
    high_score: int = Field(default=0, ge=0, description="Highest score achieved in Standalone Arcade mode.")
    arcade_rounds_played: int = Field(default=0, ge=0, description="Total Standalone Arcade rounds completed.")
    unlocked_cosmetics: list[str] = Field(default_factory=list, description="Unlocked visual cosmetics.")

    @computed_field
    @property
    def active_arcade_tier(self) -> int:
        """Return currently playable Standalone Arcade tier in ``[0, 6]`` after demotion."""
        return max(0, min(6, self.max_unlocked_tier) - max(0, self.demotion_steps))


class RaterProfile(BaseModel):
    """Persistent per-rater profile stored as JSON under ``gamification/profiles/``."""

    schema_version: str = Field(default="1.0", description="Profile JSON schema version.")
    rater_id: str = Field(description="Sanitized filesystem-safe rater identifier.")
    rater_id_display: str = Field(default="", description="Human-readable display name for the rater.")
    revision: int = Field(default=1, ge=1, description="Monotonically increasing persisted revision counter.")
    created_at: str = Field(default_factory=_utc_now_iso, description="Profile creation timestamp (UTC ISO-8601).")
    updated_at: str = Field(default_factory=_utc_now_iso, description="Profile last-updated timestamp (UTC ISO-8601).")
    total_real_scans_rated: int = Field(default=0, ge=0, description="Total non-sentinel real scans rated.")
    total_sessions: int = Field(default=0, ge=0, description="Total QC sessions started.")
    preferences: RaterPreferences = Field(default_factory=RaterPreferences, description="Rater UI/plugin preferences.")
    calibration: CalibrationSummary = Field(default_factory=CalibrationSummary, description="Calibration summary.")
    arcade: ArcadeProgression = Field(default_factory=ArcadeProgression, description="Standalone Arcade progression.")

    @field_validator("rater_id", mode="before")
    @classmethod
    def _validate_rater_id(cls, value: object) -> str:
        """Ensure ``rater_id`` is sanitized and free of path traversal sequences."""
        if not isinstance(value, str):
            raise ValueError("rater_id must be a string.")
        return sanitize_rater_id(value)

    @model_validator(mode="after")
    def _ensure_display_name(self) -> RaterProfile:
        """Default ``rater_id_display`` to the sanitized ``rater_id`` if unset."""
        if not self.rater_id_display.strip():
            self.rater_id_display = self.rater_id
        return self
