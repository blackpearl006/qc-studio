"""Canonical 7-tier weapon arsenal registry and Dual-Mode unlock helpers.

Hard Isolation Invariant:
    - Real QC mode (``get_qc_weapons``) ALWAYS returns all 7 tiers unlocked
      from scan #1 so scientific rating expressiveness is never restricted.
    - Standalone Arcade mode (``get_arcade_weapons``) strictly gates playable
      tiers to ``0..active_arcade_tier``, driven by accurate QC progression
      and temporary calibration demotion.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict

from models.gamification_models import CalibrationFSMState, GamificationPolicy

WeaponClass = Literal["pistol", "rifle", "sniper", "heavy_bulk"]
WeaponConfidence = Literal["low", "high"]
WeaponPrecision = Literal["standard", "pinpoint"]
WeaponTargetScope = Literal["region_or_facet", "pinpoint_facet", "whole_brain_bulk"]
WeaponDefaultVerdict = Literal["UNCERTAIN", "FAIL"]

_VALID_POLICIES = ("standard", "non_violent")
_VALID_FSM_STATES = ("CALIBRATED", "WATCH", "REMEDIATION", "ESCALATED_ALERT")


class WeaponSpec(BaseModel):
    """Immutable specification of one tier in the canonical 7-tier arsenal."""

    model_config = ConfigDict(frozen=True)

    tier: int
    weapon_id: str
    weapon_class: WeaponClass
    standard_name: str
    non_violent_name: str
    rank_title: str
    coins_req: int
    min_sentinels: int
    default_confidence: WeaponConfidence
    default_precision: WeaponPrecision
    default_target_scope: WeaponTargetScope
    default_verdict: WeaponDefaultVerdict
    hotkey_slot: str

    def display_name_for_policy(self, policy: GamificationPolicy = "standard") -> str:
        """Return the themed weapon display name for the given policy."""
        _validate_policy(policy)
        return self.non_violent_name if policy == "non_violent" else self.standard_name


class ResolvedWeapon(BaseModel):
    """Policy-resolved weapon entry ready for UI rendering or plugin payloads."""

    model_config = ConfigDict(frozen=True)

    tier: int
    weapon_id: str
    weapon_class: WeaponClass
    display_name: str
    standard_name: str
    non_violent_name: str
    policy: GamificationPolicy
    rank_title: str
    coins_req: int
    min_sentinels: int
    default_confidence: WeaponConfidence
    default_precision: WeaponPrecision
    default_target_scope: WeaponTargetScope
    default_verdict: WeaponDefaultVerdict
    hotkey_slot: str
    unlocked: bool = True


ARSENAL_TIERS: tuple[WeaponSpec, ...] = (
    WeaponSpec(
        tier=0,
        weapon_id="pistol",
        weapon_class="pistol",
        standard_name="Small Pistol",
        non_violent_name="Amber Caution Probe",
        rank_title="Trainee",
        coins_req=0,
        min_sentinels=0,
        default_confidence="low",
        default_precision="standard",
        default_target_scope="region_or_facet",
        default_verdict="UNCERTAIN",
        hotkey_slot="1",
    ),
    WeaponSpec(
        tier=1,
        weapon_id="rifle",
        weapon_class="rifle",
        standard_name="AK-47 / M15 Tactical Rifle",
        non_violent_name="Crimson Precision Beam",
        rank_title="Scout",
        coins_req=150,
        min_sentinels=1,
        default_confidence="high",
        default_precision="standard",
        default_target_scope="region_or_facet",
        default_verdict="FAIL",
        hotkey_slot="2",
    ),
    WeaponSpec(
        tier=2,
        weapon_id="sniper",
        weapon_class="sniper",
        standard_name="Optical Sniper Rifle",
        non_violent_name="Micro-Focus Laser Loupe",
        rank_title="Marksman",
        coins_req=400,
        min_sentinels=3,
        default_confidence="high",
        default_precision="pinpoint",
        default_target_scope="pinpoint_facet",
        default_verdict="FAIL",
        hotkey_slot="3",
    ),
    WeaponSpec(
        tier=3,
        weapon_id="bazooka",
        weapon_class="heavy_bulk",
        standard_name="Bazooka / Missile Launcher",
        non_violent_name="Magnetic Containment Pod",
        rank_title="Specialist",
        coins_req=800,
        min_sentinels=5,
        default_confidence="high",
        default_precision="standard",
        default_target_scope="whole_brain_bulk",
        default_verdict="FAIL",
        hotkey_slot="4",
    ),
    WeaponSpec(
        tier=4,
        weapon_id="tank",
        weapon_class="heavy_bulk",
        standard_name="Tank Cannon",
        non_violent_name="Cryo-Freeze Chamber",
        rank_title="Commander",
        coins_req=1400,
        min_sentinels=8,
        default_confidence="high",
        default_precision="standard",
        default_target_scope="whole_brain_bulk",
        default_verdict="FAIL",
        hotkey_slot="4",
    ),
    WeaponSpec(
        tier=5,
        weapon_id="torpedo",
        weapon_class="heavy_bulk",
        standard_name="Torpedo Strike",
        non_violent_name="Ultrasonic Wash Wave",
        rank_title="Vanguard",
        coins_req=2200,
        min_sentinels=12,
        default_confidence="high",
        default_precision="standard",
        default_target_scope="whole_brain_bulk",
        default_verdict="FAIL",
        hotkey_slot="4",
    ),
    WeaponSpec(
        tier=6,
        weapon_id="f35",
        weapon_class="heavy_bulk",
        standard_name="F-35 Fighter Jet Airstrike",
        non_violent_name="Orbital Clean-Sweep Beam",
        rank_title="Ace Auditor",
        coins_req=3200,
        min_sentinels=16,
        default_confidence="high",
        default_precision="standard",
        default_target_scope="whole_brain_bulk",
        default_verdict="FAIL",
        hotkey_slot="4",
    ),
)

ARSENAL_BY_ID: dict[str, WeaponSpec] = {spec.weapon_id: spec for spec in ARSENAL_TIERS}
MAX_ARSENAL_TIER = len(ARSENAL_TIERS) - 1


def _validate_policy(policy: str) -> None:
    """Validate that ``policy`` is one of the supported gamification policies."""
    if policy not in _VALID_POLICIES:
        raise ValueError(f"Unsupported gamification policy: {policy!r}. Expected one of {_VALID_POLICIES}.")


def _resolve_weapon(spec: WeaponSpec, policy: GamificationPolicy, *, unlocked: bool = True) -> ResolvedWeapon:
    """Build a policy-resolved weapon entry from a canonical ``WeaponSpec``."""
    return ResolvedWeapon(
        tier=spec.tier,
        weapon_id=spec.weapon_id,
        weapon_class=spec.weapon_class,
        display_name=spec.display_name_for_policy(policy),
        standard_name=spec.standard_name,
        non_violent_name=spec.non_violent_name,
        policy=policy,
        rank_title=spec.rank_title,
        coins_req=spec.coins_req,
        min_sentinels=spec.min_sentinels,
        default_confidence=spec.default_confidence,
        default_precision=spec.default_precision,
        default_target_scope=spec.default_target_scope,
        default_verdict=spec.default_verdict,
        hotkey_slot=spec.hotkey_slot,
        unlocked=unlocked,
    )


def get_weapon_spec(weapon_id: str) -> WeaponSpec:
    """Look up a canonical weapon specification by ``weapon_id``.

    Args:
        weapon_id: Canonical weapon identifier (e.g., ``'pistol'``, ``'f35'``).

    Returns:
        Matching ``WeaponSpec``.

    Raises:
        KeyError: If ``weapon_id`` is not in the canonical arsenal.
    """
    if weapon_id not in ARSENAL_BY_ID:
        raise KeyError(f"Unknown weapon_id: {weapon_id!r}")
    return ARSENAL_BY_ID[weapon_id]


def get_weapon_by_tier(tier: int) -> WeaponSpec:
    """Return the canonical weapon specification for tier index ``0..6``.

    Args:
        tier: Integer tier index in ``[0, 6]``.

    Returns:
        Matching ``WeaponSpec``.

    Raises:
        ValueError: If ``tier`` is outside ``0..6``.
    """
    if not isinstance(tier, int) or tier < 0 or tier > MAX_ARSENAL_TIER:
        raise ValueError(f"Arsenal tier must be an integer in [0, {MAX_ARSENAL_TIER}], got {tier!r}.")
    return ARSENAL_TIERS[tier]


def get_rank_title_for_tier(tier: int) -> str:
    """Return the canonical rank title for ``tier``, clamped to ``[0, 6]``."""
    clamped = max(0, min(MAX_ARSENAL_TIER, int(tier)))
    return ARSENAL_TIERS[clamped].rank_title


def get_qc_weapons(policy: GamificationPolicy = "standard") -> list[ResolvedWeapon]:
    """Return all 7 canonical weapons for Real QC mode.

    Real QC mode ALWAYS unlocks all 7 tiers from Scan #1 regardless of coin
    balance, Sentinel count, or calibration state.

    Args:
        policy: Theme policy (``'standard'`` or ``'non_violent'``).

    Returns:
        Ordered list of all 7 policy-resolved weapons (tiers 0 through 6).
    """
    _validate_policy(policy)
    return [_resolve_weapon(spec, policy, unlocked=True) for spec in ARSENAL_TIERS]


def get_arcade_weapons(active_arcade_tier: int, policy: GamificationPolicy = "standard") -> list[ResolvedWeapon]:
    """Return playable Standalone Arcade weapons strictly within ``0..active_arcade_tier``.

    Args:
        active_arcade_tier: Effective Standalone Arcade tier after demotion,
            clamped to ``[0, 6]``.
        policy: Theme policy (``'standard'`` or ``'non_violent'``).

    Returns:
        Ordered list of policy-resolved weapons for tiers ``0..clamped_tier``.
    """
    _validate_policy(policy)
    clamped_tier = max(0, min(MAX_ARSENAL_TIER, int(active_arcade_tier)))
    return [_resolve_weapon(spec, policy, unlocked=True) for spec in ARSENAL_TIERS[: clamped_tier + 1]]


def compute_eligible_tier(
    coins: int,
    total_sentinels_passed: int,
    fsm_state: CalibrationFSMState,
    bootcamp_multiplier: float = 1.0,
) -> int:
    """Compute the highest Standalone Arcade tier eligible for unlock.

    Progression is frozen (returns ``0``) whenever ``fsm_state`` is
    ``'REMEDIATION'`` or ``'ESCALATED_ALERT'``. Otherwise, returns the highest
    tier ``0..6`` whose scaled ``coins_req`` and ``min_sentinels`` thresholds
    are both satisfied.

    Args:
        coins: Available or lifetime qualifying coin count.
        total_sentinels_passed: Cumulative Sentinel probes passed.
        fsm_state: Current calibration FSM state.
        bootcamp_multiplier: Positive multiplier scaling tier thresholds for
            short workshops (e.g., ``0.4``).

    Returns:
        Eligible tier index in ``[0, 6]``.

    Raises:
        ValueError: If ``fsm_state`` is unrecognized or
            ``bootcamp_multiplier`` is not a positive finite number.
    """
    if fsm_state not in _VALID_FSM_STATES:
        raise ValueError(f"Unsupported calibration FSM state: {fsm_state!r}. Expected one of {_VALID_FSM_STATES}.")
    if not math.isfinite(bootcamp_multiplier) or bootcamp_multiplier <= 0:
        raise ValueError(f"bootcamp_multiplier must be a positive finite number, got {bootcamp_multiplier!r}.")

    if fsm_state in ("REMEDIATION", "ESCALATED_ALERT"):
        return 0

    effective_coins = max(0, int(coins))
    effective_sentinels = max(0, int(total_sentinels_passed))

    eligible = 0
    for spec in ARSENAL_TIERS:
        req_coins = 0 if spec.coins_req == 0 else int(math.ceil(spec.coins_req * bootcamp_multiplier))
        req_sentinels = 0 if spec.min_sentinels == 0 else max(1, int(math.ceil(spec.min_sentinels * bootcamp_multiplier)))
        if effective_coins >= req_coins and effective_sentinels >= req_sentinels:
            eligible = spec.tier
        else:
            break

    return eligible
