"""Standalone Arcade Mode ("Artifact Outbreak") for QC Studio.

Provides an opt-in, full-width 5-wave interactive FPS arcade experience that
strictly gates playable weapons to ``profile.arcade.active_arcade_tier``
(``max(0, max_unlocked_tier - demotion_steps)``) earned through accurate real
QC work and Sentinel calibration checks.

Isolation invariants:
    - Never touches ``qc_records`` or ``*_qc_status.tsv``.
    - Never adds QC coins from arcade play (coins are earned solely via real QC).
    - Preserves ``current_page`` when returning to QC mode.
"""

from __future__ import annotations

from collections.abc import Callable
import importlib
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from gamification.arsenal import (
    ARSENAL_BY_ID,
    ARSENAL_TIERS,
    MAX_ARSENAL_TIER,
    ResolvedWeapon,
    WeaponSpec,
    get_arcade_weapons,
    get_rank_title_for_tier,
)
from gamification.profile_store import RaterProfileStore
from managers.session_manager import SessionManager
from models.gamification_models import CalibrationFSMState, GamificationPolicy, RaterProfile

STANDALONE_ARCADE_COMPONENT_NAME = "qc_studio.standalone_arcade"
_SEEN_ROUND_IDS_STATE_KEY = "_arcade_seen_round_ids"
_MAX_SEEN_ROUND_IDS = 128

ARCADE_DOCK_SHORT_LABELS: dict[str, dict[str, str]] = {
    "standard": {
        "pistol": "Small Pistol",
        "rifle": "AK-47 / M15",
        "sniper": "Optical Sniper",
        "bazooka": "Bazooka",
        "tank": "Tank Cannon",
        "torpedo": "Torpedo Strike",
        "f35": "F-35 Airstrike",
    },
    "non_violent": {
        "pistol": "Caution Probe",
        "rifle": "Crimson Beam",
        "sniper": "Laser Loupe",
        "bazooka": "Mag. Pod",
        "tank": "Cryo Chamber",
        "torpedo": "Wash Wave",
        "f35": "Orbital Beam",
    },
}

_CACHED_FACTORY: Any = None
_CACHED_COMPONENT: Any = None


def get_arcade_dock_label(weapon_id: str, policy: GamificationPolicy = "standard", fallback: str = "") -> str:
    """Return a concise non-truncating dock label aligned with ``arsenal.py`` policies."""
    effective_policy = "non_violent" if policy == "non_violent" else "standard"
    label = ARCADE_DOCK_SHORT_LABELS[effective_policy].get(weapon_id)
    if label:
        return label
    spec = ARSENAL_BY_ID.get(weapon_id)
    if spec is not None:
        return spec.display_name_for_policy(effective_policy)
    return fallback or weapon_id


class ArcadeRoundCompletePayload(BaseModel):
    """Validated payload emitted by the client when an arcade round concludes."""

    model_config = ConfigDict(frozen=True)

    round_id: str = Field(min_length=1, description="Unique client-generated round identifier for deduplication.")
    score: int = Field(default=0, ge=0, description="Final arcade score achieved in this round.")
    wave_reached: int = Field(default=1, ge=1, le=5, description="Highest wave reached (1..5).")
    accuracy_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Shot accuracy percentage (0..100).")
    weapon_used: str = Field(default="pistol", description="Primary weapon ID used during the round.")


class ArcadeProgressionSnapshot(BaseModel):
    """Derived progression, locker, and demotion state rendered by the Arcade HUD."""

    model_config = ConfigDict(frozen=True)

    rater_id: str
    rater_id_display: str
    policy: GamificationPolicy
    rank_title: str
    earned_rank_title: str
    coins: int
    lifetime_coins_earned: int
    sentinels_passed: int
    fsm_state: CalibrationFSMState
    max_unlocked_tier: int
    demotion_steps: int
    grounded_tiers: int
    active_arcade_tier: int
    playable_weapons: tuple[ResolvedWeapon, ...]
    locker_weapons: tuple[ResolvedWeapon, ...]
    next_tier_spec: Optional[WeaponSpec] = None
    coins_progress: float = Field(default=1.0, ge=0.0, le=1.0)
    sentinels_progress: float = Field(default=1.0, ge=0.0, le=1.0)
    overall_progress: float = Field(default=1.0, ge=0.0, le=1.0)
    demotion_notice: Optional[str] = None
    high_score: int = 0
    arcade_rounds_played: int = 0


def build_demotion_notice(profile: RaterProfile) -> Optional[str]:
    """Build a motivating calibration demotion notice when ``demotion_steps > 0``.

    Returns ``None`` when the rater has no active calibration demotion.
    """
    steps = max(0, int(profile.arcade.demotion_steps))
    if steps <= 0:
        return None
    max_tier = max(0, min(MAX_ARSENAL_TIER, int(profile.arcade.max_unlocked_tier)))
    grounded = min(steps, max_tier) if max_tier > 0 else steps
    return (
        f"{grounded} tier(s) temporarily grounded due to QC Calibration — "
        "pass 2 consecutive clean Calibration Checks in QC to restore +1 tier, "
        "or return to Calibrated to restore your full arsenal!"
    )


def build_arcade_progression_snapshot(
    profile: RaterProfile,
    policy: GamificationPolicy = "standard",
) -> ArcadeProgressionSnapshot:
    """Compute strict earned-arsenal gating, next-tier progress, and demotion status."""
    effective_policy: GamificationPolicy = "non_violent" if policy == "non_violent" else "standard"
    max_unlocked = max(0, min(MAX_ARSENAL_TIER, int(profile.arcade.max_unlocked_tier)))
    demotion_steps = max(0, int(profile.arcade.demotion_steps))
    active_tier = profile.arcade.active_arcade_tier
    grounded_tiers = max(0, max_unlocked - active_tier)

    playable = tuple(get_arcade_weapons(active_tier, effective_policy))
    all_resolved: list[ResolvedWeapon] = []
    for spec in ARSENAL_TIERS:
        all_resolved.append(
            ResolvedWeapon(
                tier=spec.tier,
                weapon_id=spec.weapon_id,
                weapon_class=spec.weapon_class,
                display_name=spec.display_name_for_policy(effective_policy),
                standard_name=spec.standard_name,
                non_violent_name=spec.non_violent_name,
                policy=effective_policy,
                rank_title=spec.rank_title,
                coins_req=spec.coins_req,
                min_sentinels=spec.min_sentinels,
                default_confidence=spec.default_confidence,
                default_precision=spec.default_precision,
                default_target_scope=spec.default_target_scope,
                default_verdict=spec.default_verdict,
                hotkey_slot=spec.hotkey_slot,
                unlocked=spec.tier <= active_tier,
            )
        )

    next_spec = ARSENAL_TIERS[max_unlocked + 1] if max_unlocked < MAX_ARSENAL_TIER else None
    coins = max(0, int(profile.arcade.coins))
    sentinels = max(0, int(profile.calibration.total_sentinels_passed))

    if next_spec is None:
        coins_prog = 1.0
        sentinels_prog = 1.0
        overall_prog = 1.0
    else:
        coins_prog = 1.0 if next_spec.coins_req <= 0 else min(1.0, coins / float(next_spec.coins_req))
        sentinels_prog = 1.0 if next_spec.min_sentinels <= 0 else min(1.0, sentinels / float(next_spec.min_sentinels))
        overall_prog = min(1.0, max(0.0, 0.5 * (coins_prog + sentinels_prog)))

    return ArcadeProgressionSnapshot(
        rater_id=profile.rater_id,
        rater_id_display=profile.rater_id_display or profile.rater_id,
        policy=effective_policy,
        rank_title=get_rank_title_for_tier(active_tier),
        earned_rank_title=get_rank_title_for_tier(max_unlocked),
        coins=coins,
        lifetime_coins_earned=max(0, int(profile.arcade.lifetime_coins_earned)),
        sentinels_passed=sentinels,
        fsm_state=profile.calibration.fsm_state,
        max_unlocked_tier=max_unlocked,
        demotion_steps=demotion_steps,
        grounded_tiers=grounded_tiers,
        active_arcade_tier=active_tier,
        playable_weapons=playable,
        locker_weapons=tuple(all_resolved),
        next_tier_spec=next_spec,
        coins_progress=round(coins_prog, 4),
        sentinels_progress=round(sentinels_prog, 4),
        overall_progress=round(overall_prog, 4),
        demotion_notice=build_demotion_notice(profile),
        high_score=max(0, int(profile.arcade.high_score)),
        arcade_rounds_played=max(0, int(profile.arcade.arcade_rounds_played)),
    )


def record_arcade_round_complete(
    payload: ArcadeRoundCompletePayload | dict[str, Any] | None,
    *,
    profile_store: Optional[RaterProfileStore],
    rater_id: str,
    seen_round_ids: Optional[list[str]] = None,
    fallback_profile: Optional[RaterProfile] = None,
    rater_id_display: Optional[str] = None,
) -> tuple[RaterProfile, bool]:
    """Atomically record a completed Standalone Arcade round without modifying QC coins.

    Deduplicates repeated Streamlit reruns via ``round_id``. Updates only
    ``arcade.high_score``, ``arcade.arcade_rounds_played``, and (when unlocked)
    ``arcade.equipped_arcade_weapon``. Never modifies ``arcade.coins``,
    ``arcade.lifetime_coins_earned``, or calibration fields.

    Returns:
        Tuple ``(profile, recorded)`` where ``recorded`` is ``True`` only when
        a new, unseen ``round_id`` was applied.
    """
    current = (
        profile_store.load(rater_id, rater_id_display=rater_id_display)
        if profile_store is not None
        else (fallback_profile if fallback_profile is not None else RaterProfile(rater_id=rater_id))
    )
    if payload is None:
        return current, False

    try:
        parsed = payload if isinstance(payload, ArcadeRoundCompletePayload) else ArcadeRoundCompletePayload.model_validate(payload)
    except ValidationError:
        return current, False

    if seen_round_ids is not None and parsed.round_id in seen_round_ids:
        return current, False

    def _mutate(prof: RaterProfile) -> RaterProfile:
        new_high = max(int(prof.arcade.high_score), int(parsed.score))
        new_rounds = int(prof.arcade.arcade_rounds_played) + 1
        equipped = prof.arcade.equipped_arcade_weapon
        weapon_spec = ARSENAL_BY_ID.get(parsed.weapon_used)
        if weapon_spec is not None and weapon_spec.tier <= prof.arcade.active_arcade_tier:
            equipped = weapon_spec.weapon_id
        updated_arcade = prof.arcade.model_copy(
            update={
                "high_score": new_high,
                "arcade_rounds_played": new_rounds,
                "equipped_arcade_weapon": equipped,
            }
        )
        return prof.model_copy(update={"arcade": updated_arcade})

    if profile_store is not None:
        updated = profile_store.update(rater_id, _mutate, rater_id_display=rater_id_display)
    else:
        updated = _mutate(current)

    if seen_round_ids is not None:
        seen_round_ids.append(parsed.round_id)
        if len(seen_round_ids) > _MAX_SEEN_ROUND_IDS:
            del seen_round_ids[: len(seen_round_ids) - _MAX_SEEN_ROUND_IDS]

    return updated, True


def return_to_qc(
    on_return_to_qc: Optional[Callable[[], None]] = None,
    *,
    rerun: bool = True,
    st_module: Any = None,
) -> None:
    """Switch cleanly back to QC mode without touching ``current_page`` or ``qc_records``."""
    SessionManager.set_gamification_view_mode("qc")
    if callable(on_return_to_qc):
        on_return_to_qc()
    if rerun:
        st_mod = _import_streamlit(st_module)
        rerun_fn = getattr(st_mod, "rerun", None)
        if callable(rerun_fn):
            try:
                rerun_fn()
            except Exception:  # noqa: BLE001
                pass


STANDALONE_ARCADE_HTML = """\
<div class="qa-shell" tabindex="0" role="application" aria-label="Artifact Outbreak Standalone Arcade">
  <div class="qa-topbar">
    <div class="qa-wave-pill"><span class="qa-wave-dot"></span><span data-role="wave-label">WAVE 1/5 — CORTICAL SWEEP</span></div>
    <div class="qa-stats-group">
      <div class="qa-stat"><span class="qa-stat-k">SCORE</span><strong data-role="score">0</strong></div>
      <div class="qa-stat"><span class="qa-stat-k">COMBO</span><strong data-role="combo">x1</strong></div>
      <div class="qa-stat"><span class="qa-stat-k">ACC</span><strong data-role="acc">100%</strong></div>
      <div class="qa-stat"><span class="qa-stat-k">BEST</span><strong data-role="best">0</strong></div>
    </div>
    <div class="qa-controls-group">
      <button type="button" class="qa-btn qa-btn-ghost" data-action="rifle-variant" title="Switch Rifle Pattern: M15 / AK-47 (V)" hidden>🔫 M15</button>
      <button type="button" class="qa-btn qa-btn-ghost" data-action="mute" title="Toggle Audio (M)">🔊 SFX</button>
      <button type="button" class="qa-btn qa-btn-ghost" data-action="finish" title="End current run and save score">🏁 End Run</button>
    </div>
  </div>
  <div class="qa-stage">
    <canvas class="qa-canvas"></canvas>
    <div class="qa-overlay qa-start-overlay" data-role="start-overlay">
      <div class="qa-card">
        <div class="qa-eyebrow">STANDALONE ARCADE · 5-WAVE FPS RANGE</div>
        <h2 class="qa-title">ARTIFACT OUTBREAK</h2>
        <p class="qa-sub" data-role="start-loadout"></p>
        <div class="qa-wave-brief">
          <div><strong>Waves 1–3:</strong> Purge pulsing corrupted cortical lobes &amp; glowing deep nuclei. Spare emerald healthy tissue! Sniper 3× scope scores 2× crits.</div>
          <div><strong>Wave 4:</strong> Intercept the swooping Artifact Drone Swarm (Motion, Ringing, Aliasing, Susceptibility).</div>
          <div><strong>Wave 5 Boss:</strong> Survive <em>Catastrophic Scan Meltdown</em> — target the cyan core or unleash unlocked Heavy Strikes!</div>
        </div>
        <div class="qa-key-strip">
          <span><kbd>LMB</kbd> Fire</span>
          <span><kbd>RMB</kbd>/<kbd>Shift</kbd> 3× Scope</span>
          <span><kbd>1</kbd>–<kbd>7</kbd>/<kbd>Scroll</kbd> Weapons</span>
          <span><kbd>V</kbd> M15/AK-47</span>
          <span><kbd>M</kbd> Mute</span>
        </div>
        <button type="button" class="qa-btn qa-btn-primary" data-action="start">▶ LAUNCH WAVE 1</button>
      </div>
    </div>
    <div class="qa-overlay qa-summary-overlay" data-role="summary-overlay" hidden>
      <div class="qa-card">
        <div class="qa-eyebrow" data-role="summary-badge">ROUND COMPLETE</div>
        <h2 class="qa-title" data-role="summary-title">OUTBREAK CONTAINED!</h2>
        <div class="qa-summary-grid">
          <div class="qa-sum-box"><span>SCORE</span><strong data-role="sum-score">0</strong></div>
          <div class="qa-sum-box"><span>WAVE</span><strong data-role="sum-wave">1/5</strong></div>
          <div class="qa-sum-box"><span>ACCURACY</span><strong data-role="sum-acc">0%</strong></div>
          <div class="qa-sum-box"><span>MAX COMBO</span><strong data-role="sum-combo">x1</strong></div>
        </div>
        <p class="qa-sub" data-role="summary-note">High score synced to your Rater Profile (QC Coins are earned exclusively in QC).</p>
        <button type="button" class="qa-btn qa-btn-primary" data-action="restart">↻ PLAY AGAIN</button>
      </div>
    </div>
  </div>
  <div class="qa-dock" data-role="weapon-dock"></div>
</div>
"""

STANDALONE_ARCADE_CSS = """\
:host, .qa-shell {
  display: block;
  width: 100%;
  box-sizing: border-box;
  font-family: var(--st-font, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
  color: #e2e8f0;
}
.qa-shell {
  background: linear-gradient(180deg, #060a14 0%, #0d1526 100%);
  border: 1px solid rgba(56, 189, 248, 0.28);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: 0 20px 52px rgba(2, 6, 23, 0.62);
  outline: none;
}
.qa-topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 14px;
  background: rgba(11, 18, 34, 0.94);
  border-bottom: 1px solid rgba(148, 163, 184, 0.18);
}
.qa-wave-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.05em;
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.12);
  border: 1px solid rgba(56, 189, 248, 0.38);
  padding: 4px 11px;
  border-radius: 999px;
  white-space: nowrap;
}
.qa-wave-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #38bdf8;
  box-shadow: 0 0 10px #38bdf8;
}
.qa-stats-group {
  display: flex;
  align-items: center;
  gap: 16px;
}
.qa-stat {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  line-height: 1.1;
}
.qa-stat-k {
  font-size: 10px;
  letter-spacing: 0.08em;
  color: #94a3b8;
}
.qa-stat strong {
  font-size: 15px;
  color: #f8fafc;
  font-variant-numeric: tabular-nums;
}
.qa-controls-group {
  display: flex;
  align-items: center;
  gap: 6px;
}
.qa-btn {
  appearance: none;
  border: 1px solid rgba(148, 163, 184, 0.32);
  background: rgba(30, 41, 59, 0.88);
  color: #f8fafc;
  font-size: 12px;
  font-weight: 600;
  border-radius: 8px;
  padding: 5px 11px;
  cursor: pointer;
  white-space: nowrap;
  transition: transform 0.08s ease, background 0.15s ease, border-color 0.15s ease;
}
.qa-btn[hidden] {
  display: none;
}
.qa-btn:hover {
  background: rgba(51, 65, 85, 0.96);
  border-color: rgba(56, 189, 248, 0.72);
}
.qa-btn:active {
  transform: scale(0.97);
}
.qa-btn-primary {
  background: linear-gradient(135deg, #0284c7 0%, #2563eb 100%);
  border-color: rgba(125, 211, 252, 0.75);
  padding: 11px 26px;
  font-size: 14px;
  letter-spacing: 0.05em;
  box-shadow: 0 8px 24px rgba(14, 165, 233, 0.38);
}
.qa-btn-primary:hover {
  background: linear-gradient(135deg, #0ea5e9 0%, #3b82f6 100%);
}
.qa-stage {
  position: relative;
  width: 100%;
  height: 540px;
  background: radial-gradient(circle at 50% 42%, #111c33 0%, #050912 82%);
  user-select: none;
  -webkit-user-select: none;
  overflow: hidden;
}
.qa-canvas {
  display: block;
  width: 100%;
  height: 100%;
  cursor: crosshair;
}
.qa-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(4, 8, 18, 0.76);
  backdrop-filter: blur(5px);
  padding: 16px;
  z-index: 6;
}
.qa-overlay[hidden] {
  display: none;
}
.qa-card {
  max-width: 620px;
  width: 100%;
  text-align: center;
  background: rgba(15, 23, 42, 0.95);
  border: 1px solid rgba(56, 189, 248, 0.38);
  border-radius: 14px;
  padding: 20px 24px;
  box-shadow: 0 22px 54px rgba(0, 0, 0, 0.65);
}
.qa-eyebrow {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #38bdf8;
  margin-bottom: 4px;
}
.qa-title {
  margin: 0 0 8px 0;
  font-size: 26px;
  letter-spacing: 0.04em;
  color: #f8fafc;
}
.qa-sub {
  margin: 0 0 12px 0;
  font-size: 13px;
  color: #cbd5e1;
  line-height: 1.45;
}
.qa-wave-brief {
  text-align: left;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: #cbd5e1;
  background: rgba(2, 6, 23, 0.58);
  border: 1px solid rgba(148, 163, 184, 0.18);
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 12px;
}
.qa-key-strip {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
  font-size: 12px;
  color: #94a3b8;
  margin-bottom: 14px;
}
.qa-key-strip kbd {
  display: inline-block;
  padding: 2px 6px;
  font-size: 11px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  color: #f8fafc;
  background: #1e293b;
  border: 1px solid rgba(148, 163, 184, 0.42);
  border-radius: 4px;
}
.qa-summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  margin: 14px 0;
}
.qa-sum-box {
  background: rgba(2, 6, 23, 0.6);
  border: 1px solid rgba(56, 189, 248, 0.24);
  border-radius: 10px;
  padding: 10px 8px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.qa-sum-box span {
  font-size: 10px;
  letter-spacing: 0.08em;
  color: #94a3b8;
}
.qa-sum-box strong {
  font-size: 18px;
  color: #38bdf8;
}
.qa-dock {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 6px;
  padding: 9px 10px;
  background: rgba(8, 13, 25, 0.98);
  border-top: 1px solid rgba(148, 163, 184, 0.16);
}
.qa-slot {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: space-between;
  gap: 3px;
  min-width: 0;
  padding: 7px 8px;
  border-radius: 8px;
  border: 1px solid rgba(148, 163, 184, 0.22);
  background: rgba(15, 23, 42, 0.88);
  color: #e2e8f0;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
  transition: border-color 0.12s ease, transform 0.08s ease, box-shadow 0.12s ease;
}
.qa-slot:hover:not(:disabled) {
  border-color: rgba(56, 189, 248, 0.72);
  transform: translateY(-1px);
}
.qa-slot.is-active {
  border-color: #38bdf8;
  background: rgba(14, 116, 144, 0.28);
  box-shadow: inset 0 0 0 1px rgba(56, 189, 248, 0.5), 0 0 14px rgba(56, 189, 248, 0.18);
}
.qa-slot.is-grounded {
  border-color: rgba(245, 158, 11, 0.55);
  background: rgba(120, 53, 15, 0.24);
  color: #fcd34d;
  cursor: not-allowed;
}
.qa-slot.is-locked {
  opacity: 0.54;
  cursor: not-allowed;
}
.qa-slot-head {
  width: 100%;
  display: flex;
  justify-content: space-between;
  font-size: 10px;
  font-weight: 700;
  color: #94a3b8;
}
.qa-slot-name {
  font-size: 11px;
  font-weight: 700;
  line-height: 1.18;
  white-space: normal;
  overflow-wrap: break-word;
  width: 100%;
}
.qa-slot-meta {
  font-size: 10px;
  font-weight: 600;
  color: #7dd3fc;
  white-space: nowrap;
}
.qa-slot.is-grounded .qa-slot-meta {
  color: #fbbf24;
}
.qa-slot.is-locked .qa-slot-meta {
  color: #94a3b8;
}
.qa-slot-cd {
  position: absolute;
  left: 0;
  bottom: 0;
  height: 3px;
  background: linear-gradient(90deg, #38bdf8, #a855f7);
  width: 0%;
  transition: width 0.08s linear;
}
"""

# 100% offline zero-CDN interactive 5-wave Canvas2D FPS arcade with procedural
# Web Audio foley, 7-tier 3D-perspective first-person weapon viewmodels
# (standard and non_violent policies), optical 3x Sniper scope (hiding hip-fire
# weapon when ADS), shaded sulcal cortical lobes & glowing subcortical nuclei,
# tactile combat juice (micro-shake, tracers, brass casings, hit popups, boss HP
# drain trail), artifact drone swarm, and dramatic heavy strike VFX.
STANDALONE_ARCADE_JS = """\
const WEAPON_STATS = {
  pistol:  { dmg: 22,  fireMs: 215, cdMs: 0,     auto: false, scope: false, heavy: false, casings: true,  color: "#f59e0b", accent: "#fde68a", recoil: 10, shake: 3.2 },
  rifle:   { dmg: 26,  fireMs: 112, cdMs: 0,     auto: true,  scope: false, heavy: false, casings: true,  color: "#ef4444", accent: "#fca5a5", recoil: 12, shake: 4.2 },
  sniper:  { dmg: 64,  fireMs: 520, cdMs: 0,     auto: false, scope: true,  heavy: false, casings: true,  color: "#38bdf8", accent: "#bae6fd", recoil: 20, shake: 6.5 },
  bazooka: { dmg: 180, fireMs: 400, cdMs: 4500,  auto: false, scope: false, heavy: true,  casings: false, color: "#f97316", accent: "#fed7aa", recoil: 26, shake: 12.5 },
  tank:    { dmg: 250, fireMs: 450, cdMs: 6500,  auto: false, scope: false, heavy: true,  casings: false, color: "#22c55e", accent: "#bbf7d0", recoil: 30, shake: 15.0 },
  torpedo: { dmg: 310, fireMs: 500, cdMs: 8500,  auto: false, scope: false, heavy: true,  casings: false, color: "#06b6d4", accent: "#a5f3fc", recoil: 22, shake: 11.5 },
  f35:     { dmg: 440, fireMs: 600, cdMs: 11000, auto: false, scope: false, heavy: true,  casings: false, color: "#a855f7", accent: "#e9d5ff", recoil: 18, shake: 14.0 },
};

const SHORT_DOCK_LABELS = {
  standard: {
    pistol: "Small Pistol",
    rifle: "AK-47 / M15",
    sniper: "Optical Sniper",
    bazooka: "Bazooka",
    tank: "Tank Cannon",
    torpedo: "Torpedo Strike",
    f35: "F-35 Airstrike",
  },
  non_violent: {
    pistol: "Caution Probe",
    rifle: "Crimson Beam",
    sniper: "Laser Loupe",
    bazooka: "Mag. Pod",
    tank: "Cryo Chamber",
    torpedo: "Wash Wave",
    f35: "Orbital Beam",
  },
};

const WAVE_TITLES = [
  "WAVE 1/5 — CORTICAL SWEEP",
  "WAVE 2/5 — DUAL HEMISPHERE",
  "WAVE 3/5 — DEEP NUCLEI X-RAY",
  "WAVE 4/5 — ARTIFACT DRONE SWARM",
  "WAVE 5/5 — BOSS: SCAN MELTDOWN",
];

const WAVE_SUBTITLES = [
  "Purge corrupted cortical lobes · Spare emerald healthy tissue",
  "Dual-hemisphere outbreak · Watch your crossfire",
  "Subcortical X-Ray active · Sniper 3× scope lands CRIT ×2!",
  "Intercept swooping MRI Artifact Drones before perimeter breach",
  "Neutralize shield nodes & strike the cyan neural core!",
];

const DRONE_ARTIFACTS = ["Motion", "Ringing", "Aliasing", "Susceptibility", "Cropped", "Inhomogeneity"];

// Normalized sulcal fold spline points for one hemisphere (x in 0..1 lateral, y in -1..1 anterior-posterior)
const HEMISPHERE_SULCI = [
  [[0.16, -0.78], [0.42, -0.70], [0.64, -0.58]],
  [[0.22, -0.54], [0.52, -0.44], [0.80, -0.26]],
  [[0.12, -0.30], [0.44, -0.18], [0.76, -0.02], [0.92, 0.12]],
  [[0.16, -0.04], [0.46, 0.08], [0.78, 0.24]],
  [[0.28, 0.24], [0.58, 0.34], [0.86, 0.44]],
  [[0.14, 0.46], [0.44, 0.56], [0.72, 0.66]],
  [[0.20, 0.72], [0.46, 0.80], [0.64, 0.74]],
  [[0.52, -0.66], [0.46, -0.34], [0.54, -0.04]],
  [[0.62, 0.06], [0.54, 0.38], [0.48, 0.68]],
  [[0.30, -0.42], [0.24, -0.08], [0.32, 0.28]],
];

function roundRectPath(c, x, y, w, h, r) {
  const rad = Math.min(r, Math.abs(w) * 0.5, Math.abs(h) * 0.5);
  c.beginPath();
  c.moveTo(x + rad, y);
  c.lineTo(x + w - rad, y);
  c.quadraticCurveTo(x + w, y, x + w, y + rad);
  c.lineTo(x + w, y + h - rad);
  c.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  c.lineTo(x + rad, y + h);
  c.quadraticCurveTo(x, y + h, x, y + h - rad);
  c.lineTo(x, y + rad);
  c.quadraticCurveTo(x, y, x + rad, y);
  c.closePath();
}

function measureTextSafe(c, text) {
  if (typeof c.measureText === "function") {
    try {
      return c.measureText(text).width;
    } catch (_err) {
      return text.length * 7;
    }
  }
  return text.length * 7;
}

function createFoleyEngine(initialMuted) {
  let ctx = null;
  let muted = Boolean(initialMuted);

  function ensureCtx() {
    if (muted) return null;
    if (!ctx && typeof window !== "undefined") {
      const AudioCtor = window.AudioContext || window.webkitAudioContext;
      if (AudioCtor) {
        try { ctx = new AudioCtor(); } catch (_err) { ctx = null; }
      }
    }
    if (ctx && ctx.state === "suspended" && typeof ctx.resume === "function") {
      try { ctx.resume(); } catch (_err) { /* ignore */ }
    }
    return ctx;
  }

  function tone(freqStart, freqEnd, dur, type, gainPeak, delaySec = 0) {
    const ac = ensureCtx();
    if (!ac) return;
    const t0 = ac.currentTime + delaySec;
    const osc = ac.createOscillator();
    const gain = ac.createGain();
    osc.type = type || "sawtooth";
    osc.frequency.setValueAtTime(Math.max(30, freqStart), t0);
    osc.frequency.exponentialRampToValueAtTime(Math.max(30, freqEnd), t0 + dur);
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.linearRampToValueAtTime(gainPeak, t0 + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(gain);
    gain.connect(ac.destination);
    osc.start(t0);
    osc.stop(t0 + dur + 0.02);
  }

  function noiseBurst(dur, gainPeak, cutoffHz = 900, delaySec = 0) {
    const ac = ensureCtx();
    if (!ac) return;
    const t0 = ac.currentTime + delaySec;
    const len = Math.max(1, Math.floor(ac.sampleRate * dur));
    const buf = ac.createBuffer(1, len, ac.sampleRate);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < len; i += 1) ch[i] = (Math.random() * 2 - 1) * (1 - i / len);
    const src = ac.createBufferSource();
    src.buffer = buf;
    const flt = ac.createBiquadFilter();
    flt.type = "lowpass";
    flt.frequency.setValueAtTime(cutoffHz, t0);
    const gain = ac.createGain();
    gain.gain.setValueAtTime(gainPeak, t0);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    src.connect(flt);
    flt.connect(gain);
    gain.connect(ac.destination);
    src.start(t0);
  }

  return {
    isMuted: () => muted,
    setMuted(val) { muted = Boolean(val); },
    playWeapon(id) {
      if (id === "pistol") { tone(380, 115, 0.09, "triangle", 0.14); noiseBurst(0.06, 0.12, 1850); }
      else if (id === "rifle") { tone(265, 72, 0.08, "sawtooth", 0.15); noiseBurst(0.07, 0.16, 2250); }
      else if (id === "sniper") { tone(195, 44, 0.24, "sawtooth", 0.20); noiseBurst(0.18, 0.20, 1450); }
      else if (id === "bazooka") { tone(145, 40, 0.44, "sawtooth", 0.22); noiseBurst(0.40, 0.24, 650); }
      else if (id === "tank") { tone(112, 30, 0.50, "square", 0.24); noiseBurst(0.44, 0.26, 460); }
      else if (id === "torpedo") { tone(880, 620, 0.18, "sine", 0.14); tone(95, 38, 0.45, "triangle", 0.22, 0.12); noiseBurst(0.36, 0.20, 520, 0.12); }
      else if (id === "f35") { tone(960, 210, 0.56, "sawtooth", 0.16); noiseBurst(0.58, 0.22, 1650); noiseBurst(0.44, 0.25, 450, 0.22); }
    },
    playHit(isCrit) {
      if (isCrit) { tone(760, 1360, 0.12, "sine", 0.15); tone(1020, 1620, 0.14, "triangle", 0.12, 0.05); }
      else { tone(540, 810, 0.06, "triangle", 0.10); }
    },
    playPenalty() { tone(180, 92, 0.18, "sawtooth", 0.15); },
    playLocked() { tone(240, 175, 0.07, "square", 0.08); },
    playScope(on) { tone(on ? 420 : 680, on ? 740 : 390, 0.08, "sine", 0.07); },
    playWaveClear() { tone(523, 523, 0.10, "triangle", 0.12, 0); tone(659, 659, 0.10, "triangle", 0.12, 0.09); tone(784, 1046, 0.22, "triangle", 0.14, 0.18); },
    close() { if (ctx && typeof ctx.close === "function") { try { ctx.close(); } catch (_err) { /* ignore */ } } ctx = null; },
  };
}

function makeRoundId() {
  return `arc_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const payload = data || {};
  const shell = parentElement?.querySelector?.(".qa-shell");
  const canvas = parentElement?.querySelector?.(".qa-canvas");
  if (!shell || !canvas) return () => {};

  const ctx2d = typeof canvas.getContext === "function" ? canvas.getContext("2d") : null;
  if (!ctx2d) return () => {};

  const waveLabelEl = shell.querySelector('[data-role="wave-label"]');
  const scoreEl = shell.querySelector('[data-role="score"]');
  const comboEl = shell.querySelector('[data-role="combo"]');
  const accEl = shell.querySelector('[data-role="acc"]');
  const bestEl = shell.querySelector('[data-role="best"]');
  const startOverlay = shell.querySelector('[data-role="start-overlay"]');
  const startLoadoutEl = shell.querySelector('[data-role="start-loadout"]');
  const summaryOverlay = shell.querySelector('[data-role="summary-overlay"]');
  const summaryBadgeEl = shell.querySelector('[data-role="summary-badge"]');
  const summaryTitleEl = shell.querySelector('[data-role="summary-title"]');
  const sumScoreEl = shell.querySelector('[data-role="sum-score"]');
  const sumWaveEl = shell.querySelector('[data-role="sum-wave"]');
  const sumAccEl = shell.querySelector('[data-role="sum-acc"]');
  const sumComboEl = shell.querySelector('[data-role="sum-combo"]');
  const summaryNoteEl = shell.querySelector('[data-role="summary-note"]');
  const dockEl = shell.querySelector('[data-role="weapon-dock"]');
  const rifleVarBtn = shell.querySelector('[data-action="rifle-variant"]');
  const muteBtn = shell.querySelector('[data-action="mute"]');
  const finishBtn = shell.querySelector('[data-action="finish"]');
  const startBtn = shell.querySelector('[data-action="start"]');
  const restartBtn = shell.querySelector('[data-action="restart"]');

  const policy = payload.policy === "non_violent" ? "non_violent" : "standard";
  const nv = policy === "non_violent";
  const reducedMotion = Boolean(payload.reduced_motion);
  const activeTier = Math.max(0, Math.min(6, Number(payload.active_arcade_tier || 0)));
  const maxUnlockedTier = Math.max(activeTier, Math.min(6, Number(payload.max_unlocked_tier || activeTier)));
  const lockerWeapons = Array.isArray(payload.locker_weapons) ? payload.locker_weapons : [];
  const playableWeapons = Array.isArray(payload.weapons) && payload.weapons.length > 0
    ? payload.weapons
    : [{ tier: 0, weapon_id: "pistol", display_name: nv ? "Amber Caution Probe" : "Small Pistol", rank_title: "Trainee" }];
  const unlockedIds = new Set(playableWeapons.map((w) => w.weapon_id));
  const foley = createFoleyEngine(Boolean(payload.muted));

  const state = {
    phase: "start",
    wave: 1,
    score: 0,
    bestScore: Math.max(0, Number(payload.high_score || 0)),
    combo: 1,
    maxCombo: 1,
    shotsFired: 0,
    shotsHit: 0,
    weaponId: playableWeapons[0].weapon_id,
    rifleVariant: payload.rifle_variant === "ak47" ? "ak47" : "m15",
    weaponUseCounts: {},
    lastShotAt: -9999,
    cooldownUntil: {},
    mouseX: 440,
    mouseY: 235,
    mouseDown: false,
    rmbDown: false,
    shiftDown: false,
    recoil: 0,
    muzzleFlash: 0,
    muzzleX: 615,
    muzzleY: 385,
    ejectX: 660,
    ejectY: 430,
    shake: 0,
    ambientFlash: 0,
    ambientFlashColor: "#38bdf8",
    hitMarker: 0,
    hitMarkerColor: "#4ade80",
    hitMarkerCrit: false,
    waveClearTimer: 0,
    waveBannerText: "",
    waveBannerSub: "",
    waveBannerColor: "#38bdf8",
    waveBannerTimer: 0,
    waveBannerMax: 1.8,
    bannerText: "",
    bannerColor: "#38bdf8",
    bannerTimer: 0,
    time: 0,
    roundEmitted: false,
    hipWeaponDrawnLastFrame: false,
    targets: [],
    boss: null,
    particles: [],
    casings: [],
    floats: [],
    vfx: [],
    stars: Array.from({ length: 48 }, (_, idx) => ({
      x: ((idx * 173 + 41) % 1000) / 1000,
      y: ((idx * 293 + 17) % 1000) / 1000,
      r: 0.7 + (idx % 3) * 0.65,
      s: 0.22 + (idx % 5) * 0.14,
    })),
  };

  function getWeaponMeta(id) {
    return playableWeapons.find((w) => w.weapon_id === id) || lockerWeapons.find((w) => w.weapon_id === id) || playableWeapons[0];
  }

  function getDockLabel(w) {
    if (w && typeof w.short_label === "string" && w.short_label.trim()) return w.short_label.trim();
    const map = SHORT_DOCK_LABELS[policy] || SHORT_DOCK_LABELS.standard;
    return map[w.weapon_id] || w.display_name || w.weapon_id;
  }

  function isScoped() {
    return state.weaponId === "sniper" && (state.rmbDown || state.shiftDown);
  }

  function showBanner(text, color = "#38bdf8", dur = 1.35) {
    state.bannerText = text;
    state.bannerColor = color;
    state.bannerTimer = dur;
  }

  function showWaveBanner(title, subtitle = "", color = "#38bdf8", dur = 1.85) {
    state.waveBannerText = title;
    state.waveBannerSub = subtitle;
    state.waveBannerColor = color;
    state.waveBannerTimer = dur;
    state.waveBannerMax = dur;
  }

  function syncDebugSnapshot() {
    if (!parentElement) return;
    parentElement.__qcArcadeState = {
      phase: state.phase,
      wave: state.wave,
      weaponId: state.weaponId,
      rifleVariant: state.rifleVariant,
      policy,
      scoped: isScoped(),
      hipWeaponDrawnLastFrame: state.hipWeaponDrawnLastFrame,
      score: state.score,
      combo: state.combo,
      shake: state.shake,
      vfxCount: state.vfx.length,
      casingCount: state.casings.length,
      floatTexts: state.floats.map((f) => f.text),
      waveBannerText: state.waveBannerText,
      bossHp: state.boss ? state.boss.hp : null,
      targetCount: state.targets.length,
      targets: state.targets.map((t) => ({ id: t.id, x: t.x, y: t.y, corrupted: Boolean(t.corrupted) })),
    };
  }

  function resizeCanvas() {
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(320, Math.floor(rect.width || 880));
    const h = Math.max(360, Math.floor(rect.height || 540));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { w, h };
  }

  function renderDock() {
    if (!dockEl) return;
    const list = lockerWeapons.length > 0 ? lockerWeapons : playableWeapons;
    dockEl.innerHTML = "";
    list.forEach((w, idx) => {
      const unlocked = unlockedIds.has(w.weapon_id);
      const grounded = !unlocked && Number(w.tier) <= maxUnlockedTier;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "qa-slot" + (state.weaponId === w.weapon_id ? " is-active" : "") + (grounded ? " is-grounded" : "") + (!unlocked && !grounded ? " is-locked" : "");
      btn.disabled = !unlocked;
      btn.dataset.weaponId = w.weapon_id;
      btn.title = `${w.display_name} (Tier ${w.tier} · ${w.rank_title})`;
      const statusTxt = unlocked ? (WEAPON_STATS[w.weapon_id]?.heavy ? "HEAVY" : "READY") : grounded ? "GROUNDED" : `🔒 ${w.rank_title}`;
      btn.innerHTML =
        `<div class="qa-slot-head"><span>[${idx + 1}]</span><span>T${w.tier}</span></div>` +
        `<div class="qa-slot-name">${getDockLabel(w)}</div>` +
        `<div class="qa-slot-meta">${statusTxt}</div>` +
        `<div class="qa-slot-cd" data-cd="${w.weapon_id}"></div>`;
      btn.addEventListener("click", () => equipWeapon(w.weapon_id));
      dockEl.appendChild(btn);
    });
  }

  function updateHud() {
    if (waveLabelEl) waveLabelEl.textContent = WAVE_TITLES[Math.max(0, Math.min(4, state.wave - 1))];
    if (scoreEl) scoreEl.textContent = String(state.score);
    if (comboEl) comboEl.textContent = `x${state.combo}`;
    const acc = state.shotsFired > 0 ? Math.round((state.shotsHit / state.shotsFired) * 100) : 100;
    if (accEl) accEl.textContent = `${acc}%`;
    if (bestEl) bestEl.textContent = String(Math.max(state.bestScore, state.score));
    if (muteBtn) muteBtn.textContent = foley.isMuted() ? "🔇 Muted" : "🔊 SFX";
    if (rifleVarBtn) {
      rifleVarBtn.hidden = nv || state.weaponId !== "rifle";
      rifleVarBtn.textContent = state.rifleVariant === "ak47" ? "🔫 AK-47" : "🔫 M15";
    }
    syncDebugSnapshot();
  }

  function toggleRifleVariant() {
    if (nv || state.weaponId !== "rifle") return;
    state.rifleVariant = state.rifleVariant === "m15" ? "ak47" : "m15";
    showBanner(
      state.rifleVariant === "ak47" ? "RIFLE PATTERN: AK-47 (Walnut + Curved Mag)" : "RIFLE PATTERN: M15 Tactical (Quad-Rail + Holo)",
      "#ef4444",
      1.1,
    );
    updateHud();
  }

  function equipWeapon(id) {
    if (!unlockedIds.has(id)) {
      const meta = getWeaponMeta(id);
      foley.playLocked();
      showBanner(`LOCKED: Earn ${meta.rank_title || "higher rank"} in QC!`, "#f59e0b", 1.25);
      return;
    }
    state.weaponId = id;
    if (id !== "sniper") {
      state.rmbDown = false;
      state.shiftDown = false;
    }
    renderDock();
    const meta = getWeaponMeta(id);
    showBanner(`EQUIPPED: ${meta.display_name}`, WEAPON_STATS[id]?.color || "#38bdf8", 0.95);
    updateHud();
  }

  function spawnWave(waveNum) {
    state.wave = waveNum;
    state.targets = [];
    state.boss = null;
    if (waveNum === 1) {
      const lobes = [
        { label: "L Frontal",   ang: -2.52, dist: 78, corrupted: true,  hp: 44 },
        { label: "L Parietal",  ang: -1.57, dist: 74, corrupted: false, hp: 40 },
        { label: "R Frontal",   ang: -0.62, dist: 78, corrupted: false, hp: 40 },
        { label: "R Temporal",  ang:  0.54, dist: 86, corrupted: true,  hp: 44 },
        { label: "R Occipital", ang:  1.57, dist: 78, corrupted: true,  hp: 44 },
        { label: "L Temporal",  ang:  2.60, dist: 86, corrupted: true,  hp: 44 },
      ];
      lobes.forEach((l, i) => state.targets.push({ id: `w1_${i}`, kind: "lobe", radius: 23, maxHp: l.hp, hitFlash: 0, seed: i * 1.41 + 1, scorchMarks: [], ...l }));
    } else if (waveNum === 2) {
      const lobes = [
        { label: "L Precentral", ang: -2.72, dist: 88, corrupted: true,  hp: 62 },
        { label: "L Precuneus",  ang: -1.96, dist: 78, corrupted: true,  hp: 62 },
        { label: "R Parietal",   ang: -1.18, dist: 78, corrupted: false, hp: 50 },
        { label: "R Precentral", ang: -0.42, dist: 88, corrupted: true,  hp: 62 },
        { label: "R Fusiform",   ang:  0.42, dist: 88, corrupted: false, hp: 50 },
        { label: "R Occipital",  ang:  1.18, dist: 86, corrupted: true,  hp: 62 },
        { label: "L Lingual",    ang:  1.96, dist: 86, corrupted: true,  hp: 62 },
        { label: "L Entorhinal", ang:  2.72, dist: 88, corrupted: true,  hp: 62 },
      ];
      lobes.forEach((l, i) => state.targets.push({ id: `w2_${i}`, kind: "lobe", radius: 20, maxHp: l.hp, hitFlash: 0, seed: i * 1.73 + 2, scorchMarks: [], ...l }));
    } else if (waveNum === 3) {
      const nuclei = [
        { label: "L Hippocampus", ang: -2.64, dist: 66, corrupted: true,  hp: 90,  deep: true, shape: "hippo" },
        { label: "L Putamen",     ang: -1.86, dist: 74, corrupted: true,  hp: 90,  deep: true, shape: "ovoid" },
        { label: "R Hippocampus", ang: -0.96, dist: 68, corrupted: true,  hp: 90,  deep: true, shape: "hippo" },
        { label: "R Thalamus",    ang: -0.14, dist: 56, corrupted: false, hp: 60,  deep: true, shape: "ovoid" },
        { label: "R Caudate",     ang:  0.76, dist: 64, corrupted: true,  hp: 85,  deep: true, shape: "hippo" },
        { label: "M Brainstem",   ang:  1.57, dist: 86, corrupted: true,  hp: 100, deep: true, shape: "stem" },
        { label: "L Cerebellum",  ang:  2.26, dist: 82, corrupted: false, hp: 60,  deep: true, shape: "cerebellum" },
        { label: "L Amygdala",    ang:  2.98, dist: 52, corrupted: true,  hp: 85,  deep: true, shape: "almond" },
      ];
      nuclei.forEach((n, i) => state.targets.push({ id: `w3_${i}`, kind: "nucleus", radius: 17, maxHp: n.hp, hitFlash: 0, seed: i * 2.13 + 3, scorchMarks: [], ...n }));
    } else if (waveNum === 4) {
      for (let i = 0; i < 10; i += 1) {
        const label = DRONE_ARTIFACTS[i % DRONE_ARTIFACTS.length];
        state.targets.push({
          id: `w4_${i}`,
          kind: "drone",
          label,
          corrupted: true,
          hp: 58,
          maxHp: 58,
          radius: 23,
          hitFlash: 0,
          seed: i * 1.19 + 4,
          phase: i * 0.72,
          speedX: 0.85 + (i % 4) * 0.22,
          speedY: 1.15 + (i % 3) * 0.26,
          baseY: 0.22 + (i % 4) * 0.14,
          x: 220,
          y: 165,
          vx: 0,
        });
      }
    } else if (waveNum === 5) {
      state.boss = {
        label: "CATASTROPHIC SCAN MELTDOWN",
        hp: 1150,
        displayHp: 1150,
        maxHp: 1150,
        radius: 88,
        x: 440,
        y: 220,
        coreAngle: 0,
        stagger: 0,
        hitFlash: 0,
      };
      for (let i = 0; i < 4; i += 1) {
        state.targets.push({
          id: `w5_orb_${i}`,
          kind: "boss_node",
          label: DRONE_ARTIFACTS[i % 4],
          corrupted: true,
          deep: true,
          hp: 85,
          maxHp: 85,
          radius: 19,
          hitFlash: 0,
          seed: i * 1.57 + 5,
          ang: (i * Math.PI) / 2,
          dist: 124,
        });
      }
    }
    const title = WAVE_TITLES[waveNum - 1] || WAVE_TITLES[0];
    const sub = WAVE_SUBTITLES[waveNum - 1] || "";
    showWaveBanner(title, sub, waveNum === 5 ? "#f43f5e" : "#38bdf8", 2.0);
    updateHud();
  }

  function spawnParticles(x, y, color, count = 16, speed = 180) {
    const n = reducedMotion ? Math.min(6, count) : count;
    for (let i = 0; i < n; i += 1) {
      const a = Math.random() * Math.PI * 2;
      const sp = (0.28 + Math.random() * 0.92) * speed;
      state.particles.push({
        x, y,
        vx: Math.cos(a) * sp,
        vy: Math.sin(a) * sp,
        life: 0.30 + Math.random() * 0.38,
        maxLife: 0.68,
        size: 1.8 + Math.random() * 3.6,
        color,
        glow: i % 3 === 0,
      });
    }
  }

  function spawnBrassCasing(wid) {
    if (reducedMotion) return;
    const isSniper = wid === "sniper";
    const isRifle = wid === "rifle";
    state.casings.push({
      x: state.ejectX + (Math.random() - 0.5) * 6,
      y: state.ejectY + (Math.random() - 0.5) * 6,
      vx: (isSniper ? 120 : 145) + Math.random() * 85,
      vy: -(165 + Math.random() * 95),
      rot: Math.random() * Math.PI * 2,
      vRot: (13 + Math.random() * 14) * (Math.random() < 0.5 ? 1 : -1),
      len: isSniper ? 14 : isRifle ? 11 : 8,
      wid: isSniper ? 4.4 : isRifle ? 3.8 : 3.2,
      life: 0.92,
      maxLife: 0.92,
      energy: nv,
      color: nv ? (WEAPON_STATS[wid]?.accent || "#7dd3fc") : "#facc15",
    });
  }

  function addFloat(x, y, text, color = "#f8fafc", scale = 1.0) {
    state.floats.push({ x, y, text, color, scale, life: 0.95, maxLife: 0.95 });
  }

  function primaryWeaponUsed() {
    let best = state.weaponId;
    let maxCount = -1;
    for (const [wid, cnt] of Object.entries(state.weaponUseCounts)) {
      if (cnt > maxCount) { maxCount = cnt; best = wid; }
    }
    return best;
  }

  function finishRound(victory) {
    if (state.phase === "summary") return;
    state.phase = "summary";
    state.mouseDown = false;
    state.rmbDown = false;
    state.shiftDown = false;
    const acc = state.shotsFired > 0 ? Math.round((state.shotsHit / state.shotsFired) * 1000) / 10 : 100.0;
    const isNewBest = state.score > state.bestScore;
    if (isNewBest) state.bestScore = state.score;
    if (victory) foley.playWaveClear();

    if (summaryBadgeEl) summaryBadgeEl.textContent = victory ? "🏆 ALL 5 WAVES CLEARED" : "ROUND COMPLETE";
    if (summaryTitleEl) summaryTitleEl.textContent = isNewBest ? "NEW HIGH SCORE!" : (victory ? "MELTDOWN NEUTRALIZED!" : "RUN RECORDED");
    if (sumScoreEl) sumScoreEl.textContent = String(state.score);
    if (sumWaveEl) sumWaveEl.textContent = `${state.wave}/5`;
    if (sumAccEl) sumAccEl.textContent = `${Math.round(acc)}%`;
    if (sumComboEl) sumComboEl.textContent = `x${state.maxCombo}`;
    if (summaryNoteEl) {
      summaryNoteEl.textContent = activeTier < 6
        ? "High score saved! Return to QC to earn Coins & pass Calibration Checks to unlock stronger weapons."
        : "Ace Auditor loadout mastered! High score saved to your Rater Profile.";
    }
    if (summaryOverlay) summaryOverlay.hidden = false;
    if (startOverlay) startOverlay.hidden = true;
    parentElement.__qcArcadeSummary = {
      victory: Boolean(victory),
      isNewBest,
      score: state.score,
      wave: state.wave,
      acc: Math.round(acc),
      maxCombo: state.maxCombo,
    };
    updateHud();

    if (!state.roundEmitted && typeof setTriggerValue === "function") {
      state.roundEmitted = true;
      setTriggerValue("arcade_round_complete", {
        round_id: makeRoundId(),
        score: state.score,
        wave_reached: state.wave,
        accuracy_pct: acc,
        weapon_used: primaryWeaponUsed(),
      });
    }
  }

  function startNewRun() {
    state.phase = "playing";
    state.score = 0;
    state.combo = 1;
    state.maxCombo = 1;
    state.shotsFired = 0;
    state.shotsHit = 0;
    state.weaponUseCounts = {};
    state.cooldownUntil = {};
    state.particles = [];
    state.casings = [];
    state.floats = [];
    state.vfx = [];
    state.roundEmitted = false;
    state.waveClearTimer = 0;
    state.hitMarker = 0;
    state.ambientFlash = 0;
    parentElement.__qcArcadeSummary = null;
    if (startOverlay) startOverlay.hidden = true;
    if (summaryOverlay) summaryOverlay.hidden = true;
    spawnWave(1);
    shell.focus();
  }

  function applyDamageToTarget(t, dmg, isCrit, wColor, hitX = t.x, hitY = t.y) {
    t.hp -= dmg;
    t.hitFlash = 1.0;
    if (Array.isArray(t.scorchMarks) && t.scorchMarks.length < 5) {
      t.scorchMarks.push({
        dx: Math.max(-t.radius * 0.55, Math.min(t.radius * 0.55, hitX - t.x)),
        dy: Math.max(-t.radius * 0.55, Math.min(t.radius * 0.55, hitY - t.y)),
        r: 4 + Math.random() * 4,
      });
    }
    const pts = Math.round(dmg * (1 + state.combo * 0.25) * (isCrit ? 1.5 : 1));
    state.score += pts;
    state.combo = Math.min(8, state.combo + 1);
    state.maxCombo = Math.max(state.maxCombo, state.combo);
    state.hitMarker = 0.22;
    state.hitMarkerColor = isCrit ? "#38bdf8" : "#4ade80";
    state.hitMarkerCrit = isCrit;
    foley.playHit(isCrit);
    spawnParticles(hitX, hitY, isCrit ? "#38bdf8" : wColor, isCrit ? 24 : 15, isCrit ? 235 : 170);
    addFloat(hitX, hitY - 14, isCrit ? `CRIT ×2! +${pts}` : `+${pts}`, isCrit ? "#38bdf8" : "#4ade80", isCrit ? 1.18 : 1.0);
  }

  function computeWeaponPose(w, h, wid) {
    const aimDx = Math.max(-1, Math.min(1, (state.mouseX - w * 0.5) / (w * 0.5)));
    const aimDy = Math.max(-1, Math.min(1, (state.mouseY - h * 0.5) / (h * 0.5)));
    const bobX = Math.cos(state.time * 1.9) * 3.5;
    const bobY = Math.sin(state.time * 3.8) * 3.2;
    const yLift = wid === "pistol" ? -28 : wid === "sniper" ? -20 : 0;
    const baseX = w * 0.72 + aimDx * 40 + bobX + state.recoil * 0.7;
    const baseY = h + 14 + yLift + aimDy * 18 + bobY + state.recoil * 1.55;
    const angle = -0.44 + aimDx * 0.15 - aimDy * 0.08 + state.recoil * 0.0055;
    const ca = Math.cos(angle);
    const sa = Math.sin(angle);
    const localToWorld = (lx, ly) => [baseX + lx * ca - ly * sa, baseY + lx * sa + ly * ca];
    const muzzleYByWeapon = {
      pistol: -204,
      rifle: -296,
      sniper: -336,
      bazooka: -274,
      tank: -320,
      torpedo: -264,
      f35: -176,
    };
    const ejectByWeapon = {
      pistol: [15, -138],
      rifle: [19, -114],
      sniper: [22, -102],
    };
    const [muzzleX, muzzleY] = localToWorld(0, muzzleYByWeapon[wid] || -210);
    const ej = ejectByWeapon[wid] || [18, -110];
    const [ejectX, ejectY] = localToWorld(ej[0], ej[1]);
    return { aimDx, aimDy, bobX, bobY, baseX, baseY, angle, localToWorld, muzzleX, muzzleY, ejectX, ejectY };
  }

  function fireCurrentWeapon(nowMs) {
    if (state.phase !== "playing" || state.waveClearTimer > 0) return;
    const wid = state.weaponId;
    if (!unlockedIds.has(wid)) return;
    const stat = WEAPON_STATS[wid] || WEAPON_STATS.pistol;
    if (nowMs - state.lastShotAt < stat.fireMs) return;
    const cdUntil = state.cooldownUntil[wid] || 0;
    if (nowMs < cdUntil) {
      foley.playLocked();
      return;
    }

    state.lastShotAt = nowMs;
    if (stat.cdMs > 0) state.cooldownUntil[wid] = nowMs + stat.cdMs;
    state.shotsFired += 1;
    state.weaponUseCounts[wid] = (state.weaponUseCounts[wid] || 0) + 1;
    state.recoil = reducedMotion ? stat.recoil * 0.35 : stat.recoil;
    state.muzzleFlash = 1.0;
    state.shake = reducedMotion ? 0 : stat.shake;
    state.ambientFlash = reducedMotion ? 0 : (stat.heavy ? 0.55 : 0.16);
    state.ambientFlashColor = stat.color;
    foley.playWeapon(wid);

    const x = state.mouseX;
    const y = state.mouseY;
    const { w, h } = resizeCanvas();
    const pose = computeWeaponPose(w, h, wid);
    state.muzzleX = pose.muzzleX;
    state.muzzleY = pose.muzzleY;
    state.ejectX = pose.ejectX;
    state.ejectY = pose.ejectY;
    const startX = isScoped() ? w * 0.5 : pose.muzzleX;
    const startY = isScoped() ? h - 24 : pose.muzzleY;

    if (stat.casings && !isScoped()) {
      spawnBrassCasing(wid);
    }

    if (stat.heavy) {
      const dur = wid === "f35" ? 1.35 : wid === "torpedo" ? 0.96 : 0.86;
      state.vfx.push({
        kind: wid,
        x0: startX,
        y0: startY,
        x,
        y,
        w,
        h,
        t: 0,
        dur,
        color: stat.color,
        accent: stat.accent,
      });
      let anyHit = false;
      const blastRadius = wid === "bazooka" ? 180 : wid === "tank" ? 235 : 9999;
      for (const t of state.targets) {
        if (!t.corrupted || t.hp <= 0) continue;
        const d = Math.hypot(t.x - x, t.y - y);
        if (d <= blastRadius + t.radius) {
          applyDamageToTarget(t, stat.dmg, false, stat.color);
          anyHit = true;
        }
      }
      if (state.boss && state.boss.hp > 0) {
        const dBoss = Math.hypot(state.boss.x - x, state.boss.y - y);
        if (dBoss <= blastRadius + state.boss.radius || wid === "torpedo" || wid === "f35") {
          state.boss.hp = Math.max(0, state.boss.hp - stat.dmg);
          state.boss.stagger = 0.5;
          state.boss.hitFlash = 1.0;
          const pts = stat.dmg * 2;
          state.score += pts;
          state.combo = Math.min(8, state.combo + 1);
          state.maxCombo = Math.max(state.maxCombo, state.combo);
          state.hitMarker = 0.28;
          state.hitMarkerColor = stat.accent;
          state.hitMarkerCrit = true;
          spawnParticles(state.boss.x, state.boss.y, stat.color, 38, 310);
          addFloat(state.boss.x, state.boss.y - 44, `HEAVY STRIKE -${stat.dmg}!`, stat.accent, 1.24);
          anyHit = true;
        }
      }
      if (anyHit) state.shotsHit += 1;
    } else {
      state.vfx.push({
        kind: "tracer",
        x0: startX,
        y0: startY,
        x1: x,
        y1: y,
        t: 0,
        dur: wid === "sniper" ? 0.24 : 0.16,
        color: stat.color,
        accent: stat.accent,
        width: wid === "sniper" ? 3.8 : wid === "rifle" ? 2.6 : 2.1,
      });
      let hitTarget = null;
      let bestDist = Infinity;
      for (const t of state.targets) {
        if (t.hp <= 0) continue;
        const d = Math.hypot(t.x - x, t.y - y);
        if (d <= t.radius + (isScoped() ? 9 : 6) && d < bestDist) {
          hitTarget = t;
          bestDist = d;
        }
      }
      if (hitTarget) {
        if (!hitTarget.corrupted) {
          state.combo = 1;
          hitTarget.hitFlash = 0.9;
          state.hitMarker = 0.26;
          state.hitMarkerColor = "#fbbf24";
          state.hitMarkerCrit = false;
          foley.playPenalty();
          spawnParticles(hitTarget.x, hitTarget.y, "#fbbf24", 12, 130);
          addFloat(hitTarget.x, hitTarget.y - 16, "HEALTHY PENALTY!", "#fbbf24", 1.12);
          showBanner("HEALTHY PENALTY — SPARE EMERALD TISSUE! COMBO RESET", "#f59e0b", 1.2);
        } else {
          state.shotsHit += 1;
          const isCrit = wid === "sniper" && (Boolean(hitTarget.deep) || isScoped());
          const dmg = isCrit ? stat.dmg * 2 : stat.dmg;
          applyDamageToTarget(hitTarget, dmg, isCrit, stat.color, x, y);
        }
      } else if (state.boss && state.boss.hp > 0) {
        const dBoss = Math.hypot(state.boss.x - x, state.boss.y - y);
        if (dBoss <= state.boss.radius) {
          state.shotsHit += 1;
          const isCrit = wid === "sniper" && (dBoss <= 36 || isScoped());
          const dmg = isCrit ? stat.dmg * 2 : stat.dmg;
          state.boss.hp = Math.max(0, state.boss.hp - dmg);
          state.boss.hitFlash = 0.85;
          const pts = Math.round(dmg * (1 + state.combo * 0.2));
          state.score += pts;
          state.combo = Math.min(8, state.combo + 1);
          state.maxCombo = Math.max(state.maxCombo, state.combo);
          state.hitMarker = 0.22;
          state.hitMarkerColor = isCrit ? "#38bdf8" : "#4ade80";
          state.hitMarkerCrit = isCrit;
          foley.playHit(isCrit);
          spawnParticles(x, y, isCrit ? "#38bdf8" : stat.color, isCrit ? 24 : 13, 195);
          addFloat(x, y - 16, isCrit ? `CRIT ×2! +${pts}` : `+${pts}`, isCrit ? "#38bdf8" : "#4ade80", isCrit ? 1.18 : 1.0);
        }
      } else {
        spawnParticles(x, y, "#64748b", 6, 85);
      }
    }

    state.targets = state.targets.filter((t) => !t.corrupted || t.hp > 0);
    checkWaveCompletion();
    updateHud();
  }

  function checkWaveCompletion() {
    if (state.wave < 5) {
      const remainingCorrupted = state.targets.some((t) => t.corrupted && t.hp > 0);
      if (!remainingCorrupted && state.waveClearTimer <= 0) {
        foley.playWaveClear();
        const bonus = 150 * state.wave;
        state.score += bonus;
        showWaveBanner(`WAVE ${state.wave} CLEARED!`, `WAVE BONUS +${bonus} · PREPARING NEXT WAVE`, "#4ade80", 1.35);
        state.waveClearTimer = 1.3;
      }
    } else if (state.boss && state.boss.hp <= 0) {
      state.score += 1000;
      spawnParticles(state.boss.x, state.boss.y, "#f43f5e", 52, 340);
      finishRound(true);
    }
  }

  function getBrainCenter(w, h) {
    const swayX = Math.sin(state.time * (state.wave * 0.52)) * (state.wave === 1 ? 54 : 88);
    const swayY = Math.cos(state.time * 0.88) * 20;
    return { bx: w * 0.5 + swayX, by: h * 0.43 + swayY };
  }

  function updateTargets(dt, w, h) {
    const cx = w * 0.5;
    const breath = 1 + Math.sin(state.time * 2.2) * 0.018;
    if (state.wave <= 3) {
      const { bx, by } = getBrainCenter(w, h);
      const rotSpeed = state.wave === 1 ? 0.48 : state.wave === 2 ? 0.78 : 0.66;
      for (const t of state.targets) {
        t.hitFlash = Math.max(0, (t.hitFlash || 0) - dt * 6.5);
        const a = t.ang + state.time * rotSpeed;
        t.x = bx + Math.cos(a) * t.dist * 1.14 * breath;
        t.y = by + Math.sin(a) * t.dist * 0.88 * breath;
      }
    } else if (state.wave === 4) {
      for (const t of state.targets) {
        t.hitFlash = Math.max(0, (t.hitFlash || 0) - dt * 6.5);
        const prevX = t.x;
        t.x = cx + Math.sin(state.time * t.speedX + t.phase) * (w * 0.36);
        t.y = h * t.baseY + Math.cos(state.time * t.speedY + t.phase * 1.3) * 56;
        t.vx = (t.x - prevX) / Math.max(0.008, dt);
      }
    } else if (state.wave === 5 && state.boss) {
      state.boss.stagger = Math.max(0, state.boss.stagger - dt);
      state.boss.hitFlash = Math.max(0, (state.boss.hitFlash || 0) - dt * 5.0);
      state.boss.displayHp += (state.boss.hp - state.boss.displayHp) * Math.min(1, dt * 4.5);
      if (Math.abs(state.boss.displayHp - state.boss.hp) < 1) state.boss.displayHp = state.boss.hp;
      state.boss.x = cx + Math.sin(state.time * 0.92) * (w * 0.21);
      state.boss.y = h * 0.39 + Math.cos(state.time * 1.32) * 28;
      state.boss.coreAngle += dt * 1.9;
      for (const t of state.targets) {
        t.hitFlash = Math.max(0, (t.hitFlash || 0) - dt * 6.5);
        const a = t.ang + state.time * 1.42;
        t.x = state.boss.x + Math.cos(a) * t.dist;
        t.y = state.boss.y + Math.sin(a) * t.dist * 0.74;
      }
    }
  }

  function traceHemisphereContour(c, side, rx, ry) {
    const s = side;
    c.beginPath();
    c.moveTo(s * rx * 0.04, -ry * 0.94);
    c.bezierCurveTo(s * rx * 0.56, -ry * 0.98, s * rx * 0.96, -ry * 0.62, s * rx * 0.99, -ry * 0.14);
    c.bezierCurveTo(s * rx * 1.04,  ry * 0.28, s * rx * 0.88,  ry * 0.78, s * rx * 0.52,  ry * 0.96);
    c.bezierCurveTo(s * rx * 0.26,  ry * 1.02, s * rx * 0.06,  ry * 0.94, s * rx * 0.04,  ry * 0.76);
    c.bezierCurveTo(s * rx * 0.01,  ry * 0.26, s * rx * 0.02, -ry * 0.32, s * rx * 0.04, -ry * 0.94);
    c.closePath();
  }

  function drawShadedCortexBrain(c, bx, by, waveNum, scopedMode) {
    const xray = waveNum === 3;
    const breath = 1 + Math.sin(state.time * 2.2) * 0.018;
    const rx = 132;
    const ry = 112;

    c.save();
    c.translate(bx, by);
    c.scale(breath, breath);

    // Subtle volumetric ambient aura behind cortex
    const aura = c.createRadialGradient(0, 0, 24, 0, 0, rx * 1.35);
    if (xray) {
      aura.addColorStop(0, scopedMode ? "rgba(56, 189, 248, 0.24)" : "rgba(56, 189, 248, 0.15)");
      aura.addColorStop(0.65, "rgba(14, 116, 144, 0.06)");
      aura.addColorStop(1, "rgba(6, 10, 20, 0)");
    } else {
      aura.addColorStop(0, "rgba(148, 163, 184, 0.14)");
      aura.addColorStop(0.7, "rgba(30, 41, 59, 0.06)");
      aura.addColorStop(1, "rgba(6, 10, 20, 0)");
    }
    c.fillStyle = aura;
    c.beginPath();
    c.arc(0, 0, rx * 1.32, 0, Math.PI * 2);
    c.fill();

    // Draw Left (-1) and Right (+1) cortical hemispheres with volumetric gyri/sulci shading
    for (const side of [-1, 1]) {
      c.save();
      traceHemisphereContour(c, side, rx, ry);

      const lg = c.createRadialGradient(side * rx * 0.34 - 18, -ry * 0.38, 14, side * rx * 0.44, 0, rx * 1.05);
      if (xray) {
        lg.addColorStop(0, scopedMode ? "rgba(125, 211, 252, 0.18)" : "rgba(56, 189, 248, 0.14)");
        lg.addColorStop(0.65, "rgba(15, 36, 66, 0.24)");
        lg.addColorStop(1, scopedMode ? "rgba(56, 189, 248, 0.38)" : "rgba(56, 189, 248, 0.26)");
      } else {
        lg.addColorStop(0, "#b8c4d8");
        lg.addColorStop(0.35, "#7d8fa8");
        lg.addColorStop(0.74, "#41526b");
        lg.addColorStop(1, "#1c2638");
      }
      c.fillStyle = lg;
      c.fill();

      // Clip interior for gyral/sulcal folds
      c.save();
      c.clip();

      // Subtle dorsal-left rim light sheen
      if (!xray) {
        const spec = c.createRadialGradient(side * rx * 0.30 - 20, -ry * 0.45, 6, side * rx * 0.32, -ry * 0.25, rx * 0.72);
        spec.addColorStop(0, "rgba(248, 250, 252, 0.24)");
        spec.addColorStop(1, "rgba(248, 250, 252, 0)");
        c.fillStyle = spec;
        c.fillRect(-rx * 1.1, -ry * 1.1, rx * 2.2, ry * 2.2);
      }

      // Organic cortical sulcal grooves + raised gyral ridge highlights
      c.lineCap = "round";
      c.lineJoin = "round";
      for (let idx = 0; idx < HEMISPHERE_SULCI.length; idx += 1) {
        const pts = HEMISPHERE_SULCI[idx];
        const asym = side > 0 ? 0.03 * Math.sin(idx * 2.1) : 0;

        // Pass 1: Dark ambient-occlusion sulcus crease
        c.strokeStyle = xray ? "rgba(56, 189, 248, 0.26)" : "rgba(15, 23, 42, 0.56)";
        c.lineWidth = xray ? 2.0 : 4.8;
        c.beginPath();
        for (let k = 0; k < pts.length; k += 1) {
          const px = side * (pts[k][0] + asym) * rx;
          const py = (pts[k][1] + asym * 0.5) * ry;
          if (k === 0) c.moveTo(px, py);
          else {
            const prevX = side * (pts[k - 1][0] + asym) * rx;
            const prevY = (pts[k - 1][1] + asym * 0.5) * ry;
            c.quadraticCurveTo(prevX, py, px, py);
          }
        }
        c.stroke();

        // Pass 2: Offset specular gyral crown rim highlight
        c.strokeStyle = xray ? "rgba(186, 230, 253, 0.22)" : "rgba(226, 232, 240, 0.23)";
        c.lineWidth = xray ? 1.1 : 1.7;
        c.beginPath();
        for (let k = 0; k < pts.length; k += 1) {
          const px = side * (pts[k][0] + asym) * rx - 2.0;
          const py = (pts[k][1] + asym * 0.5) * ry - 2.0;
          if (k === 0) c.moveTo(px, py);
          else {
            const prevX = side * (pts[k - 1][0] + asym) * rx - 2.0;
            const prevY = (pts[k - 1][1] + asym * 0.5) * ry - 2.0;
            c.quadraticCurveTo(prevX, py, px, py);
          }
        }
        c.stroke();
      }
      c.restore();

      // Crisp cortical Fresnel border
      traceHemisphereContour(c, side, rx, ry);
      c.strokeStyle = xray
        ? (scopedMode ? "rgba(125, 211, 252, 0.85)" : "rgba(56, 189, 248, 0.58)")
        : "rgba(148, 163, 184, 0.52)";
      c.lineWidth = xray ? 2.2 : 1.8;
      c.stroke();
      c.restore();
    }

    // Longitudinal interhemispheric fissure shadow
    c.strokeStyle = xray ? "rgba(56, 189, 248, 0.42)" : "rgba(7, 11, 20, 0.88)";
    c.lineWidth = xray ? 2 : 5;
    c.beginPath();
    c.moveTo(0, -ry * 0.92);
    c.lineTo(0, ry * 0.90);
    c.stroke();

    // Wave 3 translucent butterfly ventricles & corpus callosum silhouette
    if (xray) {
      c.strokeStyle = scopedMode ? "rgba(186, 230, 253, 0.45)" : "rgba(125, 211, 252, 0.25)";
      c.fillStyle = "rgba(14, 165, 233, 0.14)";
      c.lineWidth = 1.4;
      for (const side of [-1, 1]) {
        c.beginPath();
        c.moveTo(side * 6, -34);
        c.quadraticCurveTo(side * 34, -20, side * 24, 18);
        c.quadraticCurveTo(side * 12, 34, side * 6, 14);
        c.closePath();
        c.fill();
        c.stroke();
      }
    }
    c.restore();
  }

  function traceOrganicLobePath(c, radius, seed, time) {
    const steps = 16;
    c.beginPath();
    for (let i = 0; i <= steps; i += 1) {
      const a = (i / steps) * Math.PI * 2;
      const wobble = 1 + 0.12 * Math.sin(a * 3 + seed) + 0.08 * Math.cos(a * 5 - seed * 1.4 + time * 1.8);
      const r = radius * wobble;
      const px = Math.cos(a) * r;
      const py = Math.sin(a) * r * 0.92;
      if (i === 0) c.moveTo(px, py);
      else c.lineTo(px, py);
    }
    c.closePath();
  }

  function traceNucleusShape(c, shape, r) {
    c.beginPath();
    if (shape === "hippo") {
      c.arc(0, 0, r * 0.92, -Math.PI * 0.78, Math.PI * 0.62, false);
      c.arc(r * 0.15, r * 0.06, r * 0.44, Math.PI * 0.58, -Math.PI * 0.75, true);
      c.closePath();
    } else if (shape === "almond") {
      c.moveTo(0, -r * 1.05);
      c.quadraticCurveTo(r * 1.08, -r * 0.15, 0, r * 1.02);
      c.quadraticCurveTo(-r * 1.08, -r * 0.15, 0, -r * 1.05);
      c.closePath();
    } else if (shape === "stem") {
      c.moveTo(-r * 0.62, -r * 0.95);
      c.quadraticCurveTo(0, -r * 1.12, r * 0.62, -r * 0.95);
      c.quadraticCurveTo(r * 0.85, -r * 0.12, r * 0.42, r * 1.06);
      c.lineTo(-r * 0.42, r * 1.06);
      c.quadraticCurveTo(-r * 0.85, -r * 0.12, -r * 0.62, -r * 0.95);
      c.closePath();
    } else if (shape === "cerebellum") {
      c.ellipse(0, 0, r * 1.18, r * 0.82, 0, 0, Math.PI * 2);
    } else {
      c.ellipse(0, 0, r * 1.05, r * 0.82, -0.22, 0, Math.PI * 2);
    }
  }

  function drawTargetEntity(c, t, scopedMode) {
    c.save();
    c.translate(t.x, t.y);
    const pulse = 1 + Math.sin(state.time * (t.corrupted ? 6.2 : 2.6) + (t.seed || 0)) * (t.corrupted ? 0.08 : 0.035);
    const hoverDist = Math.hypot(state.mouseX - t.x, state.mouseY - t.y);
    const isHovered = hoverDist <= t.radius + 14;

    if (t.kind === "drone") {
      // Swooping armored MRI Artifact Drone
      const bank = Math.max(-0.32, Math.min(0.32, (t.vx || 0) * 0.0012));
      c.save();
      c.rotate(bank);
      // Outer rotating interference halo
      c.strokeStyle = "rgba(244, 63, 94, 0.55)";
      c.lineWidth = 1.8;
      c.beginPath();
      c.arc(0, 0, t.radius + 6 * pulse, state.time * 2.5, state.time * 2.5 + Math.PI * 1.45);
      c.stroke();
      // Twin thruster flame plumes
      const flame = 8 + Math.sin(state.time * 28 + t.seed) * 3;
      c.fillStyle = "#38bdf8";
      c.beginPath();
      c.moveTo(-t.radius * 0.65, t.radius * 0.45);
      c.lineTo(-t.radius * 0.48, t.radius * 0.45 + flame);
      c.lineTo(-t.radius * 0.30, t.radius * 0.45);
      c.moveTo(t.radius * 0.30, t.radius * 0.45);
      c.lineTo(t.radius * 0.48, t.radius * 0.45 + flame);
      c.lineTo(t.radius * 0.65, t.radius * 0.45);
      c.fill();
      // Swept metallic stealth drone wings
      const dg = c.createLinearGradient(0, -t.radius, 0, t.radius);
      dg.addColorStop(0, t.hitFlash > 0.2 ? "#ffffff" : "#fda4af");
      dg.addColorStop(0.35, "#e11d48");
      dg.addColorStop(1, "#4c0519");
      c.fillStyle = dg;
      c.strokeStyle = "#fecdd3";
      c.lineWidth = 1.6;
      c.beginPath();
      c.moveTo(0, -t.radius * 1.05);
      c.lineTo(t.radius * 1.24, -t.radius * 0.12);
      c.lineTo(t.radius * 0.78, t.radius * 0.65);
      c.lineTo(0, t.radius * 0.36);
      c.lineTo(-t.radius * 0.78, t.radius * 0.65);
      c.lineTo(-t.radius * 1.24, -t.radius * 0.12);
      c.closePath();
      c.fill();
      c.stroke();
      // Optical sensor eye
      c.fillStyle = "#090d1a";
      c.beginPath();
      c.arc(0, -2, 8.5, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#fbbf24";
      c.beginPath();
      c.arc(0, -2, 4.2, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#ffffff";
      c.beginPath();
      c.arc(-1.6, -3.5, 1.5, 0, Math.PI * 2);
      c.fill();
      c.restore();
    } else if (t.kind === "boss_node") {
      // Orbiting Shield Crystal Node
      c.save();
      c.rotate(state.time * 1.6 + t.seed);
      const ng = c.createRadialGradient(-4, -4, 2, 0, 0, t.radius * 1.2);
      ng.addColorStop(0, t.hitFlash > 0.2 ? "#ffffff" : "#fde047");
      ng.addColorStop(0.5, "#f43f5e");
      ng.addColorStop(1, "#881337");
      c.fillStyle = ng;
      c.strokeStyle = "#fda4af";
      c.lineWidth = 2;
      c.beginPath();
      for (let k = 0; k < 6; k += 1) {
        const a = (k / 6) * Math.PI * 2;
        const px = Math.cos(a) * t.radius;
        const py = Math.sin(a) * t.radius;
        if (k === 0) c.moveTo(px, py); else c.lineTo(px, py);
      }
      c.closePath();
      c.fill();
      c.stroke();
      c.restore();
    } else if (t.kind === "nucleus") {
      // Deep Subcortical Nucleus with anatomical silhouette & bioluminescent glow
      const glowR = t.radius * (scopedMode && t.corrupted ? 1.95 : 1.55) * pulse;
      const halo = c.createRadialGradient(0, 0, 3, 0, 0, glowR);
      if (t.corrupted) {
        halo.addColorStop(0, scopedMode ? "rgba(56, 189, 248, 0.55)" : "rgba(251, 146, 60, 0.52)");
        halo.addColorStop(0.55, "rgba(232, 121, 249, 0.28)");
        halo.addColorStop(1, "rgba(232, 121, 249, 0)");
      } else {
        halo.addColorStop(0, "rgba(52, 211, 153, 0.36)");
        halo.addColorStop(1, "rgba(16, 185, 129, 0)");
      }
      c.fillStyle = halo;
      c.beginPath();
      c.arc(0, 0, glowR, 0, Math.PI * 2);
      c.fill();

      traceNucleusShape(c, t.shape || "ovoid", t.radius);
      const ng = c.createRadialGradient(-t.radius * 0.3, -t.radius * 0.35, 2, 0, 0, t.radius * 1.15);
      if (t.hitFlash > 0.2) {
        ng.addColorStop(0, "#ffffff");
        ng.addColorStop(0.5, "#fde68a");
        ng.addColorStop(1, "#f43f5e");
      } else if (t.corrupted) {
        ng.addColorStop(0, "#fef08a");
        ng.addColorStop(0.38, "#f43f5e");
        ng.addColorStop(0.75, "#c026d3");
        ng.addColorStop(1, "#581c87");
      } else {
        ng.addColorStop(0, "#a7f3d0");
        ng.addColorStop(0.5, "#10b981");
        ng.addColorStop(1, "#064e3b");
      }
      c.fillStyle = ng;
      c.fill();
      c.strokeStyle = t.corrupted ? (scopedMode ? "#7dd3fc" : "#f5d0fe") : "#a7f3d0";
      c.lineWidth = scopedMode && t.corrupted ? 2.4 : 1.7;
      c.stroke();

      // Cerebellar folia striations
      if (t.shape === "cerebellum") {
        c.strokeStyle = "rgba(6, 78, 59, 0.55)";
        c.lineWidth = 1.2;
        for (let row = -2; row <= 2; row += 1) {
          c.beginPath();
          c.moveTo(-t.radius * 0.8, row * 4.2);
          c.lineTo(t.radius * 0.8, row * 4.2);
          c.stroke();
        }
      }
      // X-Ray critical core ring when scoped on corrupted deep nuclei
      if (scopedMode && t.corrupted) {
        c.strokeStyle = "#38bdf8";
        c.lineWidth = 1.5;
        c.beginPath();
        c.arc(0, 0, t.radius * 0.52 * pulse, 0, Math.PI * 2);
        c.stroke();
      }
    } else {
      // Waves 1-2 Organic Shaded Cortical Lobe Region
      const auraR = t.radius * (t.corrupted ? 1.58 : 1.32) * pulse;
      const halo = c.createRadialGradient(0, 0, 4, 0, 0, auraR);
      if (t.corrupted) {
        halo.addColorStop(0, "rgba(251, 146, 60, 0.45)");
        halo.addColorStop(0.55, "rgba(244, 63, 94, 0.24)");
        halo.addColorStop(1, "rgba(244, 63, 94, 0)");
      } else {
        halo.addColorStop(0, "rgba(52, 211, 153, 0.26)");
        halo.addColorStop(1, "rgba(16, 185, 129, 0)");
      }
      c.fillStyle = halo;
      c.beginPath();
      c.arc(0, 0, auraR, 0, Math.PI * 2);
      c.fill();

      c.save();
      traceOrganicLobePath(c, t.radius, t.seed || 1, state.time);
      const lg = c.createRadialGradient(-t.radius * 0.3, -t.radius * 0.35, 3, 0, 0, t.radius * 1.15);
      if (t.hitFlash > 0.2) {
        lg.addColorStop(0, "#ffffff");
        lg.addColorStop(0.45, "#fde047");
        lg.addColorStop(1, "#e11d48");
      } else if (t.corrupted) {
        lg.addColorStop(0, "#fde047");
        lg.addColorStop(0.32, "#f97316");
        lg.addColorStop(0.68, "#e11d48");
        lg.addColorStop(1, "#7f1d1d");
      } else {
        lg.addColorStop(0, "#6ee7b7");
        lg.addColorStop(0.48, "#10b981");
        lg.addColorStop(1, "#065f46");
      }
      c.fillStyle = lg;
      c.fill();

      // Internal mini-sulcal fold texture inside lobe patch
      c.save();
      c.clip();
      c.strokeStyle = t.corrupted ? "rgba(69, 10, 10, 0.58)" : "rgba(6, 78, 59, 0.48)";
      c.lineWidth = 2.1;
      c.lineCap = "round";
      c.beginPath();
      c.moveTo(-t.radius * 0.72, -t.radius * 0.22);
      c.quadraticCurveTo(0, t.radius * 0.14, t.radius * 0.70, -t.radius * 0.18);
      c.moveTo(-t.radius * 0.50, t.radius * 0.34);
      c.quadraticCurveTo(t.radius * 0.12, t.radius * 0.10, t.radius * 0.58, t.radius * 0.40);
      c.stroke();
      // Localized scorch marks from hits
      if (Array.isArray(t.scorchMarks)) {
        for (const sm of t.scorchMarks) {
          c.fillStyle = "rgba(15, 23, 42, 0.58)";
          c.beginPath();
          c.arc(sm.dx, sm.dy, sm.r, 0, Math.PI * 2);
          c.fill();
        }
      }
      c.restore();

      // Re-trace outer organic lobe contour for crisp illuminated rim border
      traceOrganicLobePath(c, t.radius, t.seed || 1, state.time);
      c.strokeStyle = t.corrupted ? "rgba(254, 215, 170, 0.88)" : "rgba(167, 243, 208, 0.88)";
      c.lineWidth = 1.9;
      c.stroke();
      c.restore();

      // Subtle healthy checkmark badge so players immediately read clean tissue
      if (!t.corrupted) {
        c.strokeStyle = "rgba(236, 253, 245, 0.90)";
        c.lineWidth = 2;
        c.beginPath();
        c.moveTo(-5, 0);
        c.lineTo(-1, 4);
        c.lineTo(6, -4);
        c.stroke();
      }
    }

    // Hover targeting corner brackets
    if (isHovered && state.phase === "playing" && !scopedMode) {
      const br = t.radius + 7;
      const len = 7;
      c.strokeStyle = t.corrupted ? "#38bdf8" : "#fbbf24";
      c.lineWidth = 1.8;
      c.beginPath();
      c.moveTo(-br, -br + len); c.lineTo(-br, -br); c.lineTo(-br + len, -br);
      c.moveTo(br - len, -br);  c.lineTo(br, -br);  c.lineTo(br, -br + len);
      c.moveTo(-br, br - len);  c.lineTo(-br, br);  c.lineTo(-br + len, br);
      c.moveTo(br - len, br);   c.lineTo(br, br);   c.lineTo(br, br - len);
      c.stroke();
    }

    // Crisp HP micro-bar for damaged corrupted targets
    if (t.corrupted && t.hp < t.maxHp) {
      c.fillStyle = "rgba(4, 8, 18, 0.88)";
      c.fillRect(-21, -t.radius - 13, 42, 6);
      c.fillStyle = "#fb7185";
      c.fillRect(-20, -t.radius - 12, 40 * Math.max(0, t.hp / t.maxHp), 4);
    }

    // Readable dark pill label below target (suppressed inside 3x scope; scope renders un-zoomed lock pill)
    if (!scopedMode) {
      c.font = "700 10px system-ui, sans-serif";
      const lw = measureTextSafe(c, t.label) + 12;
      const ly = t.radius + 6;
      roundRectPath(c, -lw * 0.5, ly, lw, 16, 6);
      c.fillStyle = "rgba(6, 10, 20, 0.84)";
      c.fill();
      c.strokeStyle = t.corrupted ? "rgba(251, 113, 133, 0.48)" : "rgba(52, 211, 153, 0.48)";
      c.lineWidth = 1;
      c.stroke();
      c.fillStyle = t.corrupted ? "#ffe4e6" : "#a7f3d0";
      c.textAlign = "center";
      c.fillText(t.label, 0, ly + 11);
    }
    c.restore();
  }

  function drawBossEntity(c, w, h, scopedMode) {
    const b = state.boss;
    if (!b) return;

    // Crackling energy tether arcs to live shield nodes
    for (const t of state.targets) {
      if (t.kind !== "boss_node") continue;
      c.save();
      c.strokeStyle = "rgba(251, 113, 133, 0.52)";
      c.lineWidth = 2;
      c.beginPath();
      c.moveTo(b.x, b.y);
      const midX = (b.x + t.x) * 0.5 + Math.sin(state.time * 18 + t.seed) * 10;
      const midY = (b.y + t.y) * 0.5 + Math.cos(state.time * 15 + t.seed) * 10;
      c.quadraticCurveTo(midX, midY, t.x, t.y);
      c.stroke();
      c.restore();
    }

    c.save();
    const jitterX = b.stagger > 0 ? Math.sin(state.time * 65) * 5 * b.stagger : 0;
    const jitterY = b.stagger > 0 ? Math.cos(state.time * 55) * 4 * b.stagger : 0;
    c.translate(b.x + jitterX, b.y + jitterY);
    const pulse = 1 + Math.sin(state.time * 4.8) * 0.036;
    c.scale(pulse, pulse);

    // Molten crimson-amber meltdown corona
    const bg = c.createRadialGradient(0, 0, 14, 0, 0, b.radius * 1.48);
    bg.addColorStop(0, b.hitFlash > 0.2 ? "#fef08a" : "#fb7185");
    bg.addColorStop(0.45, "rgba(225, 29, 72, 0.65)");
    bg.addColorStop(0.75, "rgba(136, 19, 55, 0.24)");
    bg.addColorStop(1, "rgba(136, 19, 55, 0)");
    c.fillStyle = bg;
    c.beginPath();
    c.arc(0, 0, b.radius * 1.45, 0, Math.PI * 2);
    c.fill();

    // Corrupted Mega-Cortex dual hemispheres with glowing molten sulci
    const rx = 86;
    const ry = 78;
    for (const side of [-1, 1]) {
      c.save();
      traceHemisphereContour(c, side, rx, ry);
      const hg = c.createRadialGradient(side * 24, -22, 10, side * 32, 0, rx * 1.05);
      if (b.hitFlash > 0.25) {
        hg.addColorStop(0, "#fff1f2");
        hg.addColorStop(0.5, "#fb7185");
        hg.addColorStop(1, "#881337");
      } else {
        hg.addColorStop(0, "#7f1d1d");
        hg.addColorStop(0.55, "#3b0a18");
        hg.addColorStop(1, "#140610");
      }
      c.fillStyle = hg;
      c.fill();

      c.save();
      c.clip();
      c.strokeStyle = b.stagger > 0 ? "#fde047" : "#fb923c";
      c.lineWidth = 2.6;
      c.lineCap = "round";
      for (let idx = 0; idx < 7; idx += 1) {
        const pts = HEMISPHERE_SULCI[idx];
        c.beginPath();
        for (let k = 0; k < pts.length; k += 1) {
          const px = side * pts[k][0] * rx;
          const py = pts[k][1] * ry;
          if (k === 0) c.moveTo(px, py);
          else c.quadraticCurveTo(side * pts[k - 1][0] * rx, py, px, py);
        }
        c.stroke();
      }
      c.restore();

      traceHemisphereContour(c, side, rx, ry);
      c.strokeStyle = "#fda4af";
      c.lineWidth = 2.6;
      c.stroke();
      c.restore();
    }

    // Multi-ring rotating critical cyan neural core
    const coreR = 22 + Math.sin(state.time * 7.5) * 2.5;
    const cg = c.createRadialGradient(-4, -4, 2, 0, 0, coreR * 1.25);
    cg.addColorStop(0, "#ffffff");
    cg.addColorStop(0.45, "#38bdf8");
    cg.addColorStop(1, "#0369a1");
    c.fillStyle = cg;
    c.beginPath();
    c.arc(0, 0, coreR, 0, Math.PI * 2);
    c.fill();

    c.strokeStyle = scopedMode ? "#fde047" : "#e0f2fe";
    c.lineWidth = 2.2;
    c.beginPath();
    c.arc(0, 0, 32, b.coreAngle, b.coreAngle + Math.PI * 1.15);
    c.stroke();
    c.beginPath();
    c.arc(0, 0, 37, -b.coreAngle * 1.3, -b.coreAngle * 1.3 + Math.PI * 0.9);
    c.stroke();
    c.restore();

    // Crisp Armored Boss HP Bar with delayed white/gold damage drain trail
    const bw = Math.min(500, w - 48);
    const bx = (w - bw) * 0.5;
    const by = 12;
    const bh = 26;
    const hpRatio = Math.max(0, Math.min(1, b.hp / b.maxHp));
    const trailRatio = Math.max(hpRatio, Math.min(1, (b.displayHp ?? b.hp) / b.maxHp));

    c.save();
    roundRectPath(c, bx, by, bw, bh, 7);
    c.fillStyle = "rgba(8, 12, 24, 0.92)";
    c.fill();

    // Delayed damage drain trail
    if (trailRatio > hpRatio) {
      roundRectPath(c, bx + 3, by + 3, (bw - 6) * trailRatio, bh - 6, 4);
      c.fillStyle = "rgba(253, 224, 71, 0.78)";
      c.fill();
    }

    // Active crimson gradient HP fill
    if (hpRatio > 0) {
      const fillW = Math.max(4, (bw - 6) * hpRatio);
      const hpGrad = c.createLinearGradient(bx, by, bx, by + bh);
      hpGrad.addColorStop(0, "#fb7185");
      hpGrad.addColorStop(0.5, "#e11d48");
      hpGrad.addColorStop(1, "#9f1239");
      roundRectPath(c, bx + 3, by + 3, fillW, bh - 6, 4);
      c.fillStyle = hpGrad;
      c.fill();
    }

    // Tactical 25% segment notches
    c.strokeStyle = "rgba(8, 12, 24, 0.65)";
    c.lineWidth = 1.5;
    for (const frac of [0.25, 0.5, 0.75]) {
      const tx = bx + 3 + (bw - 6) * frac;
      c.beginPath();
      c.moveTo(tx, by + 3);
      c.lineTo(tx, by + bh - 3);
      c.stroke();
    }

    roundRectPath(c, bx, by, bw, bh, 7);
    c.strokeStyle = hpRatio < 0.3 ? "#fde047" : "rgba(253, 164, 175, 0.78)";
    c.lineWidth = 1.8;
    c.stroke();

    c.fillStyle = "#f8fafc";
    c.font = "800 11px system-ui, sans-serif";
    c.textAlign = "center";
    c.fillText(`${b.label}  ·  ${Math.ceil(b.hp)} / ${b.maxHp} HP`, w * 0.5, by + 17);
    c.restore();
  }

  function drawVfxAndCombatJuice(c, w, h) {
    // Heavy Strikes & Glowing Ballistic Tracers
    for (const fx of state.vfx) {
      const p = Math.min(1, fx.t / fx.dur);
      c.save();
      if (fx.kind === "tracer") {
        // Tapered glowing ballistic tracer with hot core + impact spark ring
        const fade = Math.max(0, 1 - p);
        const grad = c.createLinearGradient(fx.x0, fx.y0, fx.x1, fx.y1);
        grad.addColorStop(0, "rgba(255, 255, 255, 0)");
        grad.addColorStop(0.45, fx.color);
        grad.addColorStop(1, fx.accent || "#ffffff");

        c.globalAlpha = fade * 0.48;
        c.strokeStyle = fx.color;
        c.lineWidth = (fx.width || 2.5) * 3.0;
        c.lineCap = "round";
        c.beginPath();
        c.moveTo(fx.x0, fx.y0);
        c.lineTo(fx.x1, fx.y1);
        c.stroke();

        c.globalAlpha = fade;
        c.strokeStyle = grad;
        c.lineWidth = fx.width || 2.4;
        c.beginPath();
        c.moveTo(fx.x0, fx.y0);
        c.lineTo(fx.x1, fx.y1);
        c.stroke();

        // Impact ring spark at destination
        c.strokeStyle = fx.accent || "#ffffff";
        c.lineWidth = 2 * fade;
        c.beginPath();
        c.arc(fx.x1, fx.y1, 4 + p * 22, 0, Math.PI * 2);
        c.stroke();
      } else if (fx.kind === "bazooka") {
        // Bazooka rocket flight + smoke trail + muzzle backblast -> shockwave blast
        const impactP = 0.28;
        if (p < impactP) {
          const fp = p / impactP;
          const rx = fx.x0 + (fx.x - fx.x0) * fp;
          const ry = fx.y0 + (fx.y - fx.y0) * fp;
          // Muzzle backblast flash
          const backAlpha = Math.max(0, 1 - fp * 2.2);
          if (backAlpha > 0) {
            c.fillStyle = nv ? `rgba(56, 189, 248, ${backAlpha * 0.55})` : `rgba(251, 146, 60, ${backAlpha * 0.65})`;
            c.beginPath();
            c.arc(fx.x0, fx.y0, 20 + fp * 44, 0, Math.PI * 2);
            c.fill();
          }
          // Billowing curling smoke trail behind rocket
          for (let k = 0; k < 10; k += 1) {
            const frac = (k / 10) * fp;
            const sx = fx.x0 + (fx.x - fx.x0) * frac + Math.sin(k * 2.4 + state.time * 12) * 5;
            const sy = fx.y0 + (fx.y - fx.y0) * frac + Math.cos(k * 2.1) * 4;
            c.fillStyle = nv ? `rgba(186, 230, 253, ${0.42 * (1 - k / 12)})` : `rgba(203, 213, 225, ${0.48 * (1 - k / 12)})`;
            c.beginPath();
            c.arc(sx, sy, 5 + (1 - frac) * 14, 0, Math.PI * 2);
            c.fill();
          }
          // Streaking rocket warhead & glowing exhaust
          const ang = Math.atan2(fx.y - fx.y0, fx.x - fx.x0);
          c.save();
          c.translate(rx, ry);
          c.rotate(ang);
          c.fillStyle = "#fde047";
          c.beginPath();
          c.ellipse(-14, 0, 14, 5.5, 0, 0, Math.PI * 2);
          c.fill();
          c.fillStyle = nv ? "#38bdf8" : "#f97316";
          c.beginPath();
          c.moveTo(14, 0);
          c.lineTo(-8, -5);
          c.lineTo(-8, 5);
          c.closePath();
          c.fill();
          c.restore();
        } else {
          const bp = (p - impactP) / (1 - impactP);
          const maxR = 180;
          // Lingering smoke ribbon
          c.strokeStyle = nv ? `rgba(125, 211, 252, ${(1 - bp) * 0.32})` : `rgba(203, 213, 225, ${(1 - bp) * 0.35})`;
          c.lineWidth = 10 * (1 - bp) + 2;
          c.beginPath();
          c.moveTo(fx.x0, fx.y0);
          c.lineTo(fx.x, fx.y);
          c.stroke();
          // Multi-ring detonation wave
          const bg = c.createRadialGradient(fx.x, fx.y, 4, fx.x, fx.y, 24 + bp * maxR);
          bg.addColorStop(0, `rgba(255, 255, 255, ${(1 - bp) * 0.72})`);
          bg.addColorStop(0.35, nv ? `rgba(56, 189, 248, ${(1 - bp) * 0.45})` : `rgba(249, 115, 22, ${(1 - bp) * 0.50})`);
          bg.addColorStop(1, "rgba(249, 115, 22, 0)");
          c.fillStyle = bg;
          c.beginPath();
          c.arc(fx.x, fx.y, 24 + bp * maxR, 0, Math.PI * 2);
          c.fill();
          c.strokeStyle = nv ? "#7dd3fc" : "#fb923c";
          c.globalAlpha = 1 - bp;
          c.lineWidth = 7 * (1 - bp) + 1.5;
          c.beginPath();
          c.arc(fx.x, fx.y, 18 + bp * maxR, 0, Math.PI * 2);
          c.stroke();
        }
      } else if (fx.kind === "tank") {
        // Tank Turret Muzzle Shock-Cone + Supersonic Shell + Double Shockwave
        const ang = Math.atan2(fx.y - fx.y0, fx.x - fx.x0);
        if (p < 0.35) {
          const mp = p / 0.35;
          c.save();
          c.translate(fx.x0, fx.y0);
          c.rotate(ang);
          c.fillStyle = nv ? `rgba(103, 232, 249, ${(1 - mp) * 0.65})` : `rgba(254, 240, 138, ${(1 - mp) * 0.72})`;
          c.beginPath();
          c.moveTo(0, 0);
          c.lineTo(75 + mp * 45, -34 - mp * 18);
          c.lineTo(75 + mp * 45, 34 + mp * 18);
          c.closePath();
          c.fill();
          c.restore();
          // Supersonic shell tracer
          c.strokeStyle = nv ? "#a5f3fc" : "#fef08a";
          c.globalAlpha = 1 - mp;
          c.lineWidth = 6 * (1 - mp) + 1.5;
          c.beginPath();
          c.moveTo(fx.x0, fx.y0);
          c.lineTo(fx.x, fx.y);
          c.stroke();
        }
        const maxR = 235;
        const bg = c.createRadialGradient(fx.x, fx.y, 6, fx.x, fx.y, 26 + p * maxR * 0.85);
        bg.addColorStop(0, `rgba(255, 255, 255, ${(1 - p) * 0.65})`);
        bg.addColorStop(0.4, nv ? `rgba(6, 182, 212, ${(1 - p) * 0.42})` : `rgba(34, 197, 94, ${(1 - p) * 0.38})`);
        bg.addColorStop(1, "rgba(34, 197, 94, 0)");
        c.fillStyle = bg;
        c.beginPath();
        c.arc(fx.x, fx.y, 26 + p * maxR * 0.85, 0, Math.PI * 2);
        c.fill();
        for (let ring = 0; ring < 2; ring += 1) {
          const rp = Math.max(0, Math.min(1, p * 1.15 - ring * 0.16));
          if (rp > 0 && rp < 1) {
            c.strokeStyle = ring === 0 ? (nv ? "#67e8f9" : "#fde047") : fx.color;
            c.globalAlpha = 1 - rp;
            c.lineWidth = (8 - ring * 3) * (1 - rp) + 1.5;
            c.beginPath();
            c.arc(fx.x, fx.y, 16 + rp * maxR, 0, Math.PI * 2);
            c.stroke();
          }
        }
      } else if (fx.kind === "torpedo") {
        // Torpedo Hydro-Wake Shockwall + Concentric Hydro-Wake Rings + Cavitation Tracks
        const waveX = p * (fx.w + 200) - 100;
        const g = c.createLinearGradient(waveX - 110, 0, waveX + 48, 0);
        g.addColorStop(0, "rgba(6, 182, 212, 0)");
        g.addColorStop(0.55, "rgba(34, 211, 238, 0.36)");
        g.addColorStop(0.86, "rgba(165, 243, 252, 0.84)");
        g.addColorStop(1, "rgba(255, 255, 255, 0)");
        c.fillStyle = g;
        c.fillRect(waveX - 110, 0, 158, fx.h);

        // Dual foaming torpedo cavitation tracks
        for (const ty of [fx.h * 0.34, fx.h * 0.56]) {
          c.strokeStyle = `rgba(165, 243, 252, ${(1 - p) * 0.72})`;
          c.lineWidth = 4;
          c.beginPath();
          c.moveTo(Math.max(0, waveX - 240), ty);
          c.lineTo(waveX + 18, ty);
          c.stroke();
          // Torpedo nosecone glint
          c.fillStyle = "#e0f2fe";
          c.beginPath();
          c.ellipse(waveX + 18, ty, 12, 4, 0, 0, Math.PI * 2);
          c.fill();
        }
        // Expanding concentric hydro-wake sonar rings
        for (let k = 0; k < 4; k += 1) {
          const rp = Math.max(0, Math.min(1, p * 1.65 - k * 0.2));
          if (rp > 0 && rp < 1) {
            const rx = fx.w * (0.18 + k * 0.21);
            const ry = fx.h * (k % 2 === 0 ? 0.36 : 0.54);
            c.strokeStyle = `rgba(103, 232, 249, ${(1 - rp) * 0.82})`;
            c.lineWidth = 3 * (1 - rp) + 1;
            c.beginPath();
            c.ellipse(rx, ry, 18 + rp * 86, 12 + rp * 54, 0, 0, Math.PI * 2);
            c.stroke();
          }
        }
      } else if (fx.kind === "f35") {
        // Ground-lock targeting laser beam + ring
        if (p < 0.45) {
          const lp = p / 0.45;
          c.strokeStyle = nv ? `rgba(56, 189, 248, ${(1 - lp) * 0.85})` : `rgba(192, 132, 252, ${(1 - lp) * 0.85})`;
          c.lineWidth = 2.4;
          c.beginPath();
          c.moveTo(fx.x0, fx.y0);
          c.lineTo(fx.x, fx.y);
          c.stroke();
          c.beginPath();
          c.arc(fx.x, fx.y, 34 * (1 - lp * 0.4), state.time * 6, state.time * 6 + Math.PI * 1.5);
          c.stroke();
        }

        if (nv) {
          // Non-violent: Orbital Clean-Sweep Photonic Beam sweeping across viewport
          const beamX = -70 + p * (fx.w + 140);
          const bg = c.createLinearGradient(beamX - 65, 0, beamX + 65, 0);
          bg.addColorStop(0, "rgba(56, 189, 248, 0)");
          bg.addColorStop(0.42, "rgba(56, 189, 248, 0.48)");
          bg.addColorStop(0.5, "rgba(255, 255, 255, 0.92)");
          bg.addColorStop(0.58, "rgba(168, 85, 247, 0.48)");
          bg.addColorStop(1, "rgba(168, 85, 247, 0)");
          c.fillStyle = bg;
          c.fillRect(beamX - 65, 0, 130, fx.h);
          for (let k = 0; k < 3; k += 1) {
            const rp = Math.max(0, Math.min(1, p * 1.8 - k * 0.22));
            if (rp > 0 && rp < 1) {
              c.strokeStyle = `rgba(125, 211, 252, ${(1 - rp) * 0.8})`;
              c.lineWidth = 2.5;
              c.beginPath();
              c.arc(beamX, fx.h * (0.28 + k * 0.18), 16 + rp * 72, 0, Math.PI * 2);
              c.stroke();
            }
          }
        } else {
          // Standard: Swept Delta-Wing F-35 Stealth Jet Flyover with Afterburners & Wingtip Contrails
          const jetX = -110 + p * (fx.w + 260);
          const jetY = fx.h * 0.34 - p * 125 + 32;
          const bankAng = -0.18;

          // Twin curling wingtip contrails
          for (const wingOffset of [-28, 28]) {
            const trailGrad = c.createLinearGradient(jetX - 280, jetY + 54, jetX - 18, jetY);
            trailGrad.addColorStop(0, "rgba(226, 232, 240, 0)");
            trailGrad.addColorStop(0.6, "rgba(226, 232, 240, 0.42)");
            trailGrad.addColorStop(1, "rgba(248, 250, 252, 0.85)");
            c.strokeStyle = trailGrad;
            c.lineWidth = 3.2;
            c.beginPath();
            c.moveTo(jetX - 270, jetY + 48 + wingOffset * 0.85);
            c.quadraticCurveTo(jetX - 120, jetY + 20 + wingOffset * 0.9, jetX - 14, jetY + wingOffset);
            c.stroke();
          }

          // F-35 Stealth Fighter Airframe
          c.save();
          c.translate(jetX, jetY);
          c.rotate(bankAng);

          // Twin Mach Afterburner Plumes + shock diamonds
          const abLen = 36 + Math.sin(state.time * 48) * 9;
          const abGrad = c.createLinearGradient(-22, 0, -22 - abLen, 0);
          abGrad.addColorStop(0, "#ffffff");
          abGrad.addColorStop(0.28, "#38bdf8");
          abGrad.addColorStop(0.62, "#f97316");
          abGrad.addColorStop(1, "rgba(249, 115, 22, 0)");
          c.fillStyle = abGrad;
          c.beginPath();
          c.moveTo(-20, -6);
          c.lineTo(-22 - abLen, 0);
          c.lineTo(-20, 6);
          c.closePath();
          c.fill();

          // Swept Trapezoidal Stealth Delta Wings & Canted Tail Fins
          const bodyGrad = c.createLinearGradient(0, -34, 0, 34);
          bodyGrad.addColorStop(0, "#cbd5e1");
          bodyGrad.addColorStop(0.42, "#475569");
          bodyGrad.addColorStop(1, "#1e293b");
          c.fillStyle = bodyGrad;
          c.strokeStyle = "#e2e8f0";
          c.lineWidth = 1.3;
          c.beginPath();
          c.moveTo(52, 0);         // Sharp chined radar nosecone
          c.lineTo(18, -8);        // Forward intake chine
          c.lineTo(-8, -36);       // Leading edge port delta wing
          c.lineTo(-24, -30);      // Wingtip
          c.lineTo(-16, -12);      // Trailing edge
          c.lineTo(-34, -18);      // Canted tail stabilizer
          c.lineTo(-36, -6);
          c.lineTo(-22, -5);       // Exhaust nozzle
          c.lineTo(-22, 5);
          c.lineTo(-36, 6);
          c.lineTo(-34, 18);       // Starboard tail stabilizer
          c.lineTo(-16, 12);
          c.lineTo(-24, 30);       // Starboard wingtip
          c.lineTo(-8, 36);        // Starboard delta wing
          c.lineTo(18, 8);
          c.closePath();
          c.fill();
          c.stroke();

          // Gold-tinted stealth cockpit canopy glint
          c.fillStyle = "#fbbf24";
          c.beginPath();
          c.ellipse(18, 0, 12, 3.6, 0, 0, Math.PI * 2);
          c.fill();
          c.fillStyle = "#fef9c3";
          c.beginPath();
          c.ellipse(21, -1, 5, 1.3, 0, 0, Math.PI * 2);
          c.fill();
          c.restore();

          // Cascading precision airstrike detonation columns along strike path
          for (let k = 0; k < 4; k += 1) {
            const blastP = Math.max(0, Math.min(1, p * 2.15 - k * 0.22 - 0.12));
            if (blastP > 0 && blastP < 1) {
              const bx = fx.w * (0.20 + k * 0.20);
              const by = fx.h * 0.44;
              const dg = c.createRadialGradient(bx, by, 5, bx, by, 24 + blastP * 98);
              dg.addColorStop(0, `rgba(255, 255, 255, ${(1 - blastP) * 0.65})`);
              dg.addColorStop(0.4, `rgba(192, 132, 252, ${(1 - blastP) * 0.52})`);
              dg.addColorStop(1, "rgba(168, 85, 247, 0)");
              c.fillStyle = dg;
              c.beginPath();
              c.arc(bx, by, 24 + blastP * 98, 0, Math.PI * 2);
              c.fill();
              c.strokeStyle = `rgba(233, 213, 255, ${(1 - blastP) * 0.78})`;
              c.lineWidth = 3 * (1 - blastP) + 1;
              c.beginPath();
              c.arc(bx, by, 18 + blastP * 104, 0, Math.PI * 2);
              c.stroke();
            }
          }
        }
      }
      c.restore();
    }

    // Spinning Ejected Brass Casings (or energy pips in non_violent)
    for (const cs of state.casings) {
      c.save();
      c.translate(cs.x, cs.y);
      c.rotate(cs.rot);
      c.globalAlpha = Math.max(0, Math.min(1, (cs.life / cs.maxLife) * 1.4));
      if (cs.energy) {
        c.fillStyle = cs.color;
        c.beginPath();
        c.arc(0, 0, cs.wid * 0.75, 0, Math.PI * 2);
        c.fill();
      } else {
        const cg = c.createLinearGradient(-cs.len * 0.5, -cs.wid * 0.5, -cs.len * 0.5, cs.wid * 0.5);
        cg.addColorStop(0, "#fef08a");
        cg.addColorStop(0.45, "#eab308");
        cg.addColorStop(1, "#92400e");
        c.fillStyle = cg;
        c.fillRect(-cs.len * 0.5, -cs.wid * 0.5, cs.len, cs.wid);
        c.fillStyle = "#78350f";
        c.fillRect(cs.len * 0.3, -cs.wid * 0.55, cs.len * 0.2, cs.wid * 1.1);
      }
      c.restore();
    }

    // Impact Sparks & Embers
    for (const pt of state.particles) {
      c.save();
      c.globalAlpha = Math.max(0, pt.life / pt.maxLife);
      c.fillStyle = pt.color;
      if (pt.glow) {
        c.beginPath();
        c.arc(pt.x, pt.y, pt.size * 0.65, 0, Math.PI * 2);
        c.fill();
      } else {
        c.fillRect(pt.x - pt.size * 0.5, pt.y - pt.size * 0.5, pt.size, pt.size);
      }
      c.restore();
    }

    // Floating Hit-Confirm Popups (CRIT x2!, +150, HEALTHY PENALTY!)
    for (const fl of state.floats) {
      const p = 1 - fl.life / fl.maxLife;
      const popScale = (fl.scale || 1.0) * (p < 0.14 ? 0.72 + (p / 0.14) * 0.44 : 1.0);
      c.save();
      c.translate(fl.x, fl.y);
      c.scale(popScale, popScale);
      c.globalAlpha = Math.max(0, Math.min(1, (fl.life / fl.maxLife) * 1.35));
      c.font = "900 13px system-ui, sans-serif";
      c.textAlign = "center";
      c.strokeStyle = "rgba(4, 8, 18, 0.92)";
      c.lineWidth = 3.5;
      c.strokeText(fl.text, 0, 0);
      c.fillStyle = fl.color;
      c.fillText(fl.text, 0, 0);
      c.restore();
    }
  }

  function drawSceneWorld(c, w, h, scopedMode = false) {
    // Deep observatory atmospheric radial backdrop
    const grad = c.createRadialGradient(w * 0.5, h * 0.42, 24, w * 0.5, h * 0.5, Math.max(w, h) * 0.76);
    grad.addColorStop(0, scopedMode ? "#0d2544" : "#122544");
    grad.addColorStop(0.58, "#081224");
    grad.addColorStop(1, "#04070f");
    c.fillStyle = grad;
    c.fillRect(0, 0, w, h);

    // Subtle transient floor/atmosphere flash on heavy impact (decays rapidly)
    if (state.ambientFlash > 0.02 && !scopedMode) {
      c.save();
      c.globalAlpha = state.ambientFlash * 0.18;
      c.fillStyle = state.ambientFlashColor;
      c.fillRect(0, 0, w, h);
      c.restore();
    }

    // Perspective holographic grid floor with scanline sweep
    c.save();
    const horizon = h * 0.69;
    const floorGrad = c.createLinearGradient(0, horizon, 0, h);
    floorGrad.addColorStop(0, "rgba(56, 189, 248, 0.08)");
    floorGrad.addColorStop(1, "rgba(15, 23, 42, 0)");
    c.fillStyle = floorGrad;
    c.fillRect(0, horizon, w, h - horizon);

    c.strokeStyle = "rgba(56, 189, 248, 0.12)";
    c.lineWidth = 1;
    for (let i = -9; i <= 9; i += 1) {
      c.beginPath();
      c.moveTo(w * 0.5 + i * 32, horizon);
      c.lineTo(w * 0.5 + i * 162, h);
      c.stroke();
    }
    const scrollPhase = (state.time * 0.35) % 1;
    for (let row = 0; row < 7; row += 1) {
      const frac = Math.min(1, (row + scrollPhase) / 6.5);
      const y = horizon + Math.pow(frac, 1.55) * (h - horizon);
      c.beginPath();
      c.moveTo(0, y);
      c.lineTo(w, y);
      c.stroke();
    }
    c.restore();

    // Twinkling depth-layered synaptic starfield motes
    for (const s of state.stars) {
      const alpha = 0.22 + 0.34 * Math.sin(state.time * s.s * 3.1 + s.x * 14);
      c.fillStyle = `rgba(125, 211, 252, ${alpha.toFixed(2)})`;
      c.beginPath();
      c.arc(s.x * w, s.y * h * 0.71, s.r, 0, Math.PI * 2);
      c.fill();
    }

    // Shaded Sulcal Cortical Brain for Waves 1-3
    if (state.wave <= 3) {
      const { bx, by } = getBrainCenter(w, h);
      drawShadedCortexBrain(c, bx, by, state.wave, scopedMode);
    }

    // Wave 5 Boss Mega-Brain
    if (state.wave === 5 && state.boss) {
      drawBossEntity(c, w, h, scopedMode);
    }

    // Draw Targets (Shaded Cortical Lobes, Glowing Deep Nuclei, Drones, Boss Shield Nodes)
    for (const t of state.targets) {
      drawTargetEntity(c, t, scopedMode);
    }

    // VFX, Tracers, Brass Casings, Sparks & Floating Popups
    drawVfxAndCombatJuice(c, w, h);

    // Compact tactical corner counter pill (outside scoped magnification)
    if (!scopedMode && state.phase === "playing") {
      const rem = state.wave === 5 && state.boss
        ? `BOSS HP ${Math.ceil((state.boss.hp / state.boss.maxHp) * 100)}%`
        : `CORRUPTED: ${state.targets.filter((t) => t.corrupted && t.hp > 0).length}`;
      c.save();
      c.font = "700 10px ui-monospace, monospace";
      const pw = measureTextSafe(c, rem) + 20;
      roundRectPath(c, 14, 14, pw, 22, 6);
      c.fillStyle = "rgba(8, 13, 25, 0.78)";
      c.fill();
      c.strokeStyle = "rgba(56, 189, 248, 0.38)";
      c.lineWidth = 1;
      c.stroke();
      c.fillStyle = "#7dd3fc";
      c.textAlign = "left";
      c.fillText(rem, 24, 29);
      c.restore();
    }
  }

  function drawGlovedHandAndForearm(c, x, y, mirror = 1, isLeftSupport = false) {
    c.save();
    c.translate(x, y);
    c.scale(mirror, 1);

    const sleeveMain = nv ? "#163252" : "#1b2434";
    const sleeveEdge = nv ? "#38bdf8" : "#475569";
    const gloveMain = nv ? "#0f4c75" : "#2b3648";
    const gloveHi = nv ? "#38bdf8" : "#64748b";
    const knuckleCol = nv ? "#bae6fd" : "#475569";

    // Forearm sleeve with directional gradient shading
    const sg = c.createLinearGradient(-26, 0, 34, 80);
    sg.addColorStop(0, sleeveEdge);
    sg.addColorStop(0.35, sleeveMain);
    sg.addColorStop(1, "#0b1120");
    c.fillStyle = sg;
    c.beginPath();
    c.moveTo(-18, 10);
    c.lineTo(24, 8);
    c.lineTo(44, 118);
    c.lineTo(-10, 122);
    c.closePath();
    c.fill();

    // Wrist cuff strap
    c.fillStyle = nv ? "#0ea5e9" : "#334155";
    roundRectPath(c, -20, 4, 46, 13, 4);
    c.fill();
    c.strokeStyle = "rgba(255, 255, 255, 0.18)";
    c.lineWidth = 1;
    c.stroke();

    // Sculpted tactical glove palm
    const gg = c.createLinearGradient(-24, -40, 24, 12);
    gg.addColorStop(0, gloveHi);
    gg.addColorStop(0.45, gloveMain);
    gg.addColorStop(1, "#111827");
    c.fillStyle = gg;
    roundRectPath(c, -24, -36, 46, 44, 12);
    c.fill();
    c.strokeStyle = "rgba(226, 232, 240, 0.22)";
    c.lineWidth = 1.2;
    c.stroke();

    // Articulated wrapped fingers & padded knuckle guards
    if (!isLeftSupport) {
      for (let f = 0; f < 3; f += 1) {
        const fy = -26 + f * 10.5;
        c.fillStyle = gloveMain;
        roundRectPath(c, -28, fy, 20, 8.5, 4);
        c.fill();
        c.strokeStyle = "rgba(255, 255, 255, 0.15)";
        c.lineWidth = 0.9;
        c.stroke();
        // Knuckle pad highlight
        c.fillStyle = knuckleCol;
        c.fillRect(-13, fy + 1.5, 5, 5.5);
      }
      // Opposing thumb resting along frame
      c.fillStyle = gloveHi;
      roundRectPath(c, -22, -44, 13, 20, 6);
      c.fill();
    } else {
      for (let f = 0; f < 4; f += 1) {
        const fx = -20 + f * 9.5;
        c.fillStyle = gloveMain;
        roundRectPath(c, fx, -44, 8, 18, 3.5);
        c.fill();
        c.strokeStyle = "rgba(255, 255, 255, 0.16)";
        c.lineWidth = 0.9;
        c.stroke();
      }
    }
    c.restore();
  }

  function drawFirstPersonHandsAndWeapon(c, w, h) {
    // Hard invariant: hide hip-fire weapon completely when Optical Sniper ADS/Scope is active!
    if (isScoped()) {
      state.hipWeaponDrawnLastFrame = false;
      return;
    }
    state.hipWeaponDrawnLastFrame = true;

    const wid = state.weaponId;
    const stat = WEAPON_STATS[wid] || WEAPON_STATS.pistol;
    const { aimDx, aimDy, bobX, bobY, baseX, baseY, angle, localToWorld } = computeWeaponPose(w, h, wid);

    // Optional left-hand walkie-talkie radio for F-35 airstrike controller
    if (wid === "f35") {
      c.save();
      const lx = w * 0.19 + aimDx * 18 - bobX * 0.6;
      const ly = h - 32 + aimDy * 10 + bobY;
      c.translate(lx, ly);
      c.rotate(0.22);
      // Whip antenna
      c.strokeStyle = "#94a3b8";
      c.lineWidth = 3;
      c.beginPath();
      c.moveTo(-16, -98);
      c.lineTo(-20, -148);
      c.stroke();
      c.fillStyle = nv ? "#38bdf8" : "#a855f7";
      c.beginPath();
      c.arc(-20, -150, 3.5, 0, Math.PI * 2);
      c.fill();
      // Angled ruggedized radio body
      const rg = c.createLinearGradient(-32, -104, 32, -18);
      rg.addColorStop(0, nv ? "#1e3a5f" : "#334155");
      rg.addColorStop(1, "#0f172a");
      c.fillStyle = rg;
      roundRectPath(c, -30, -102, 58, 86, 8);
      c.fill();
      c.strokeStyle = nv ? "#38bdf8" : "#a855f7";
      c.lineWidth = 2;
      c.stroke();
      // Glowing radar sweep display
      c.fillStyle = "#042f2e";
      roundRectPath(c, -22, -92, 42, 30, 4);
      c.fill();
      c.strokeStyle = "#2dd4bf";
      c.lineWidth = 1.2;
      c.beginPath();
      c.arc(-1, -77, 10, 0, Math.PI * 2);
      c.stroke();
      const sw = state.time * 3.5;
      c.beginPath();
      c.moveTo(-1, -77);
      c.lineTo(-1 + Math.cos(sw) * 10, -77 + Math.sin(sw) * 10);
      c.stroke();
      // Speaker grille slits
      c.fillStyle = "rgba(148, 163, 184, 0.45)";
      for (let row = 0; row < 4; row += 1) c.fillRect(-18, -54 + row * 6, 34, 2.5);
      // Left gloved hand cradling radio
      drawGlovedHandAndForearm(c, 2, 0, -1, false);
      c.restore();
    }

    c.save();
    c.translate(baseX, baseY);
    c.rotate(angle);

    // Default local muzzle & ejection port (overridden per weapon below)
    let muzzleLocal = [0, -210];
    let ejectLocal = [18, -110];

    // Left support forearm cradling forward handguard on two-handed long arms
    if (wid === "rifle" || wid === "sniper" || wid === "bazooka" || wid === "torpedo") {
      c.save();
      c.translate(-22, -138);
      c.rotate(0.58);
      drawGlovedHandAndForearm(c, 0, 26, -1, true);
      c.restore();
    }

    if (wid === "pistol") {
      // TIER 0: Foreshortened 3D Small Pistol / Amber Caution Probe
      const blowback = Math.min(20, state.recoil * 1.45);
      // Under-frame dust cover & trigger guard
      c.fillStyle = "#111827";
      c.beginPath();
      c.moveTo(-22, -74);
      c.lineTo(14, -74);
      c.lineTo(9, -184);
      c.lineTo(-13, -184);
      c.closePath();
      c.fill();

      // Side perspective plane of slide (facing camera left)
      const sideGrad = c.createLinearGradient(-24, -196 + blowback, -4, -78 + blowback);
      sideGrad.addColorStop(0, nv ? "#d97706" : "#475569");
      sideGrad.addColorStop(0.5, nv ? "#92400e" : "#1e293b");
      sideGrad.addColorStop(1, "#0f172a");
      c.fillStyle = sideGrad;
      c.beginPath();
      c.moveTo(-25, -72 + blowback);
      c.lineTo(-14, -76 + blowback);
      c.lineTo(-9, -196 + blowback);
      c.lineTo(-16, -192 + blowback);
      c.closePath();
      c.fill();

      // Top brushed metallic slide plane with specular highlight
      const topGrad = c.createLinearGradient(-14, -196 + blowback, 16, -72 + blowback);
      topGrad.addColorStop(0, nv ? "#fef08a" : "#cbd5e1");
      topGrad.addColorStop(0.32, nv ? "#f59e0b" : "#64748b");
      topGrad.addColorStop(0.75, nv ? "#b45309" : "#334155");
      topGrad.addColorStop(1, "#1e293b");
      c.fillStyle = topGrad;
      c.beginPath();
      c.moveTo(-14, -74 + blowback);
      c.lineTo(16, -74 + blowback);
      c.lineTo(10, -196 + blowback);
      c.lineTo(-9, -196 + blowback);
      c.closePath();
      c.fill();
      c.strokeStyle = "rgba(248, 250, 252, 0.32)";
      c.lineWidth = 1.2;
      c.stroke();

      // Ejection port / calibration emitter bar + brushed bronze barrel hood
      c.fillStyle = nv ? "#fde047" : "#b45309";
      roundRectPath(c, -1, -148 + blowback * 0.5, 11, 22, 2);
      c.fill();
      c.fillStyle = nv ? "#fef9c3" : "#fbbf24";
      c.fillRect(1, -146 + blowback * 0.5, 3, 18);
      // Tactical under-barrel rail & recessed trigger guard
      c.fillStyle = "#1e293b";
      c.fillRect(-19, -186, 5, 22);
      c.strokeStyle = "#475569";
      c.lineWidth = 2;
      c.strokeRect(-22, -70, 14, 24);
      // Slide serrations
      c.strokeStyle = "rgba(15, 23, 42, 0.7)";
      c.lineWidth = 1.6;
      for (let s = 0; s < 5; s += 1) {
        const sy = -90 - s * 6 + blowback;
        c.beginPath();
        c.moveTo(-21, sy);
        c.lineTo(-13, sy - 2);
        c.stroke();
      }
      // Glowing tritium iron sights (rear 2-dot + amber front post)
      c.fillStyle = "#0f172a";
      c.fillRect(-10, -82 + blowback, 22, 6);
      c.fillStyle = "#4ade80";
      c.fillRect(-7, -81 + blowback, 3.5, 3.5);
      c.fillRect(6, -81 + blowback, 3.5, 3.5);
      c.fillStyle = "#f59e0b";
      c.fillRect(-2, -195 + blowback, 5, 7);

      muzzleLocal = [0, -204];
      ejectLocal = [15, -138];
      drawGlovedHandAndForearm(c, 4, -22, 1, false);
    } else if (wid === "rifle") {
      // TIER 1: Angled 3D M15 Tactical (Quad-Rail + Holo) / AK-47 (Walnut + Curved Mag) / Crimson Precision Beam
      const isAK = !nv && state.rifleVariant === "ak47";

      // Curved AK magazine or angled M15 mag sweeping below receiver
      c.fillStyle = nv ? "#be123c" : isAK ? "#7c2d12" : "#1e293b";
      c.beginPath();
      if (isAK) {
        c.moveTo(-14, -124);
        c.quadraticCurveTo(-36, -110, -48, -68);
        c.lineTo(-30, -64);
        c.quadraticCurveTo(-20, -96, -2, -118);
      } else {
        c.moveTo(-12, -124);
        c.lineTo(-34, -84);
        c.lineTo(-18, -80);
        c.lineTo(0, -118);
      }
      c.closePath();
      c.fill();
      c.strokeStyle = "rgba(255,255,255,0.16)";
      c.lineWidth = 1;
      c.stroke();

      // Tapered rifled barrel + compensator extending far toward reticle
      const brGrad = c.createLinearGradient(-7, -285, 7, -285);
      brGrad.addColorStop(0, "#1e293b");
      brGrad.addColorStop(0.45, nv ? "#fda4af" : "#cbd5e1");
      brGrad.addColorStop(1, "#0f172a");
      c.fillStyle = brGrad;
      c.beginPath();
      c.moveTo(-6, -214);
      c.lineTo(6, -214);
      c.lineTo(4.2, -282);
      c.lineTo(-4.2, -282);
      c.closePath();
      c.fill();
      // Slotted muzzle brake / flash hider
      c.fillStyle = nv ? "#fb7185" : "#334155";
      c.fillRect(-5.5, -294, 11, 14);
      c.fillStyle = "#090d1a";
      c.fillRect(-4, -290, 8, 2.5);
      c.fillRect(-4, -285, 8, 2.5);

      // Forward handguard: Walnut Wood (AK-47) vs Picatinny Quad-Rail (M15) vs Ruby Photonic Rails (Non-Violent)
      const hgGrad = c.createLinearGradient(-18, -220, 18, -140);
      if (nv) {
        hgGrad.addColorStop(0, "#fda4af");
        hgGrad.addColorStop(0.5, "#e11d48");
        hgGrad.addColorStop(1, "#4c0519");
      } else if (isAK) {
        hgGrad.addColorStop(0, "#d97706");
        hgGrad.addColorStop(0.45, "#9a3412");
        hgGrad.addColorStop(1, "#431407");
      } else {
        hgGrad.addColorStop(0, "#64748b");
        hgGrad.addColorStop(0.45, "#1e293b");
        hgGrad.addColorStop(1, "#090d1a");
      }
      c.fillStyle = hgGrad;
      c.beginPath();
      c.moveTo(-17, -140);
      c.lineTo(15, -140);
      c.lineTo(10, -224);
      c.lineTo(-11, -224);
      c.closePath();
      c.fill();
      c.strokeStyle = "rgba(255,255,255,0.22)";
      c.lineWidth = 1;
      c.stroke();

      // Quad-rail cooling slots (M15) or woodgrain/gas-tube sheen (AK-47)
      if (isAK) {
        c.strokeStyle = "rgba(254, 215, 170, 0.30)";
        c.lineWidth = 1.2;
        c.beginPath();
        c.moveTo(-6, -146); c.lineTo(-4, -218);
        c.moveTo(4, -146); c.lineTo(2, -218);
        c.stroke();
      } else {
        c.fillStyle = nv ? "#ffe4e6" : "#0f172a";
        for (let slot = 0; slot < 6; slot += 1) {
          const sy = -152 - slot * 11;
          c.fillRect(-10, sy, 4.5, 5.5);
          c.fillRect(5, sy, 4.5, 5.5);
        }
      }

      // Upper Receiver (3D bevelled top + left side face)
      const recTop = c.createLinearGradient(-14, -145, 18, -50);
      recTop.addColorStop(0, nv ? "#fecdd3" : "#94a3b8");
      recTop.addColorStop(0.4, nv ? "#be123c" : "#334155");
      recTop.addColorStop(1, "#0f172a");
      c.fillStyle = recTop;
      c.beginPath();
      c.moveTo(-22, -52);
      c.lineTo(20, -52);
      c.lineTo(15, -142);
      c.lineTo(-17, -142);
      c.closePath();
      c.fill();
      c.strokeStyle = "rgba(248, 250, 252, 0.25)";
      c.lineWidth = 1.2;
      c.stroke();

      // Mounted Optic: Glowing Holographic Reflex Sight (M15 / Non-Violent) or AK Iron Hood
      if (isAK) {
        c.strokeStyle = "#cbd5e1";
        c.lineWidth = 2.2;
        c.beginPath();
        c.arc(0, -242, 6, Math.PI, Math.PI * 2);
        c.stroke();
        c.fillStyle = "#ef4444";
        c.fillRect(-1, -246, 2.2, 6);
      } else {
        c.fillStyle = "#0f172a";
        c.strokeStyle = nv ? "#fb7185" : "#64748b";
        c.lineWidth = 1.8;
        roundRectPath(c, -13, -124, 26, 22, 4);
        c.fill();
        c.stroke();
        c.fillStyle = "rgba(239, 68, 68, 0.16)";
        c.fillRect(-9, -120, 18, 13);
        c.fillStyle = "#ef4444";
        c.beginPath();
        c.arc(0, -114, 2.4, 0, Math.PI * 2);
        c.fill();
      }

      muzzleLocal = [0, -296];
      ejectLocal = [19, -114];
      drawGlovedHandAndForearm(c, 10, -12, 1, false);
    } else if (wid === "sniper") {
      // TIER 2: Long Foreshortened Optical Sniper Rifle / Micro-Focus Laser Loupe (hidden when scoped!)
      // Long fluted stainless/gunmetal heavy barrel
      const sb = c.createLinearGradient(-7, -320, 7, -320);
      sb.addColorStop(0, "#1e293b");
      sb.addColorStop(0.45, nv ? "#bae6fd" : "#e2e8f0");
      sb.addColorStop(1, "#0f172a");
      c.fillStyle = sb;
      c.beginPath();
      c.moveTo(-7, -155);
      c.lineTo(7, -155);
      c.lineTo(4.5, -318);
      c.lineTo(-4.5, -318);
      c.closePath();
      c.fill();
      // Dual-baffle heavy muzzle brake
      c.fillStyle = nv ? "#0284c7" : "#334155";
      c.fillRect(-8, -334, 16, 18);
      c.fillStyle = "#38bdf8";
      c.fillRect(-6, -329, 12, 3);
      c.fillRect(-6, -322, 12, 3);

      // Sculpted precision chassis & receiver
      const cg = c.createLinearGradient(-20, -165, 20, -45);
      cg.addColorStop(0, nv ? "#7dd3fc" : "#64748b");
      cg.addColorStop(0.5, nv ? "#0369a1" : "#1e293b");
      cg.addColorStop(1, "#090d1a");
      c.fillStyle = cg;
      c.beginPath();
      c.moveTo(-22, -46);
      c.lineTo(20, -46);
      c.lineTo(13, -172);
      c.lineTo(-14, -172);
      c.closePath();
      c.fill();

      // Chrome bolt-action handle extending right
      if (!nv) {
        c.strokeStyle = "#e2e8f0";
        c.lineWidth = 4;
        c.beginPath();
        c.moveTo(16, -96);
        c.lineTo(34, -84);
        c.stroke();
        c.fillStyle = "#cbd5e1";
        c.beginPath();
        c.arc(36, -82, 5.5, 0, Math.PI * 2);
        c.fill();
      }

      // Variable Optical Scope Tube + Elevation Turret + Cyan Anti-Reflective Lens Glint
      const scGrad = c.createLinearGradient(-15, -210, 15, -210);
      scGrad.addColorStop(0, "#0f172a");
      scGrad.addColorStop(0.45, "#475569");
      scGrad.addColorStop(1, "#020617");
      c.fillStyle = scGrad;
      c.beginPath();
      c.moveTo(-14, -76);
      c.lineTo(14, -76);
      c.lineTo(10, -210);
      c.lineTo(-10, -210);
      c.closePath();
      c.fill();
      c.strokeStyle = "#38bdf8";
      c.lineWidth = 1.6;
      c.stroke();

      // Scope objective bell lens glint
      c.fillStyle = "rgba(56, 189, 248, 0.58)";
      c.beginPath();
      c.ellipse(0, -211, 11, 4.5, 0, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#e0f2fe";
      c.beginPath();
      c.ellipse(-3, -212, 4, 1.4, 0, 0, Math.PI * 2);
      c.fill();
      // Scope elevation turret
      c.fillStyle = "#334155";
      roundRectPath(c, -6, -142, 12, 12, 2);
      c.fill();

      muzzleLocal = [0, -336];
      ejectLocal = [22, -102];
      drawGlovedHandAndForearm(c, 10, -10, 1, false);
    } else if (wid === "bazooka") {
      // TIER 3: Shoulder-Mounted Cylindrical Bazooka / Magnetic Containment Pod
      const tubeG = c.createLinearGradient(-34, -180, 34, -180);
      if (nv) {
        tubeG.addColorStop(0, "#0c4a6e");
        tubeG.addColorStop(0.38, "#38bdf8");
        tubeG.addColorStop(0.7, "#0369a1");
        tubeG.addColorStop(1, "#082f49");
      } else {
        tubeG.addColorStop(0, "#1f2e1f");
        tubeG.addColorStop(0.38, "#6b7f5a");
        tubeG.addColorStop(0.72, "#374631");
        tubeG.addColorStop(1, "#141d14");
      }
      c.fillStyle = tubeG;
      c.beginPath();
      c.moveTo(-34, -30);
      c.lineTo(34, -30);
      c.lineTo(22, -252);
      c.lineTo(-22, -252);
      c.closePath();
      c.fill();
      c.strokeStyle = "rgba(255,255,255,0.20)";
      c.lineWidth = 1.4;
      c.stroke();

      // Flared blast bell + hazard stripe ring / magnetic coils
      c.fillStyle = nv ? "#0284c7" : "#1e293b";
      c.beginPath();
      c.moveTo(-22, -242);
      c.lineTo(22, -242);
      c.lineTo(27, -264);
      c.lineTo(-27, -264);
      c.closePath();
      c.fill();
      c.strokeStyle = "#f97316";
      c.lineWidth = 3;
      c.beginPath();
      c.moveTo(-24, -250);
      c.lineTo(24, -250);
      c.stroke();

      // Exposed warhead nosecone (or glowing plasma core) when off cooldown
      const nowMs = typeof performance !== "undefined" ? performance.now() : Date.now();
      if ((state.cooldownUntil.bazooka || 0) <= nowMs) {
        c.fillStyle = nv ? "#fde047" : "#dc2626";
        c.beginPath();
        c.moveTo(-14, -264);
        c.quadraticCurveTo(0, -296, 14, -264);
        c.closePath();
        c.fill();
      }
      // Side ladder sight
      c.strokeStyle = "#fb923c";
      c.lineWidth = 2;
      c.strokeRect(-36, -196, 12, 34);

      muzzleLocal = [0, -274];
      drawGlovedHandAndForearm(c, 18, -18, 1, false);
    } else if (wid === "tank") {
      // TIER 4: First-Person Heavy Armored Tank Turret Cupola & 120mm Rifled Cannon
      const barrelKick = Math.min(34, state.recoil * 1.4);
      // Heavy foreshortened 120mm cannon barrel with bore evacuator
      const cb = c.createLinearGradient(-22, -260, 22, -260);
      cb.addColorStop(0, nv ? "#164e63" : "#1f2937");
      cb.addColorStop(0.4, nv ? "#67e8f9" : "#9ca3af");
      cb.addColorStop(0.75, nv ? "#0e7490" : "#4b5563");
      cb.addColorStop(1, "#111827");
      c.fillStyle = cb;
      c.beginPath();
      c.moveTo(-20, -110 + barrelKick);
      c.lineTo(20, -110 + barrelKick);
      c.lineTo(11, -304 + barrelKick);
      c.lineTo(-11, -304 + barrelKick);
      c.closePath();
      c.fill();
      // Mid-barrel bore evacuator bulge
      c.fillStyle = nv ? "#22d3ee" : "#6b7280";
      roundRectPath(c, -18, -228 + barrelKick, 36, 36, 8);
      c.fill();
      // Heavy slotted muzzle brake
      c.fillStyle = nv ? "#cffafe" : "#eab308";
      roundRectPath(c, -15, -318 + barrelKick, 30, 18, 3);
      c.fill();

      // Reactive armor mantlet housing framing foreground with bolted armor plates
      const mg = c.createLinearGradient(-56, -124, 56, 10);
      mg.addColorStop(0, nv ? "#0e7490" : "#4b5563");
      mg.addColorStop(0.5, nv ? "#083344" : "#1f2937");
      mg.addColorStop(1, "#090d1a");
      c.fillStyle = mg;
      c.beginPath();
      c.moveTo(-62, 14);
      c.lineTo(-46, -126);
      c.lineTo(46, -126);
      c.lineTo(66, 14);
      c.closePath();
      c.fill();
      c.strokeStyle = nv ? "#22d3ee" : "#22c55e";
      c.lineWidth = 2;
      c.stroke();

      // Bolted ERA armor segments & steel rivets
      c.fillStyle = "rgba(15, 23, 42, 0.45)";
      roundRectPath(c, -36, -112, 72, 24, 4);
      c.fill();
      roundRectPath(c, -44, -76, 88, 28, 4);
      c.fill();
      c.fillStyle = "#94a3b8";
      for (const [rx, ry] of [[-38, -118], [38, -118], [-44, -56], [44, -56], [-48, -18], [48, -18]]) {
        c.beginPath();
        c.arc(rx, ry, 2.5, 0, Math.PI * 2);
        c.fill();
      }
      // Coaxial laser rangefinder optic box
      c.fillStyle = "#090d1a";
      roundRectPath(c, -38, -106, 22, 16, 3);
      c.fill();
      c.fillStyle = nv ? "#67e8f9" : "#22c55e";
      c.beginPath();
      c.arc(-27, -98, 5.5, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#dcfce7";
      c.beginPath();
      c.arc(-29, -100, 1.8, 0, Math.PI * 2);
      c.fill();

      muzzleLocal = [0, -320 + barrelKick];
    } else if (wid === "torpedo") {
      // TIER 5: Naval Hydro-Torpedo Launcher Tube / Ultrasonic Wash Transducer
      const tg = c.createLinearGradient(-32, -160, 32, -160);
      tg.addColorStop(0, "#082f49");
      tg.addColorStop(0.42, "#38bdf8");
      tg.addColorStop(0.76, "#0f172a");
      tg.addColorStop(1, "#020617");
      c.fillStyle = tg;
      c.beginPath();
      c.moveTo(-34, -34);
      c.lineTo(34, -34);
      c.lineTo(22, -258);
      c.lineTo(-22, -258);
      c.closePath();
      c.fill();
      c.strokeStyle = "#06b6d4";
      c.lineWidth = 2;
      c.stroke();

      // Pulsing cyan cavitation induction rings along barrel
      for (let r = 0; r < 4; r += 1) {
        const ry = -96 - r * 38;
        const rw = 29 - r * 2.4;
        const glow = 0.55 + 0.4 * Math.sin(state.time * 7 - r * 0.9);
        c.strokeStyle = `rgba(103, 232, 249, ${glow.toFixed(2)})`;
        c.lineWidth = 4;
        c.beginPath();
        c.moveTo(-rw, ry);
        c.lineTo(rw, ry);
        c.stroke();
      }
      // Brass pressure gauge dial on side
      c.fillStyle = "#0f172a";
      c.strokeStyle = "#f59e0b";
      c.lineWidth = 2;
      c.beginPath();
      c.arc(-28, -112, 11, 0, Math.PI * 2);
      c.fill();
      c.stroke();
      c.strokeStyle = "#22d3ee";
      c.beginPath();
      c.moveTo(-28, -112);
      c.lineTo(-22, -118);
      c.stroke();

      muzzleLocal = [0, -264];
      drawGlovedHandAndForearm(c, 16, -16, 1, false);
    } else {
      // TIER 6: F-35 Tactical Laser Target Designator / Orbital Clean-Sweep Uplink
      const dg = c.createLinearGradient(-34, -180, 34, -70);
      dg.addColorStop(0, nv ? "#38bdf8" : "#64748b");
      dg.addColorStop(0.45, "#1e293b");
      dg.addColorStop(1, "#090d1a");
      c.fillStyle = dg;
      c.beginPath();
      c.moveTo(-34, -74);
      c.lineTo(34, -74);
      c.lineTo(24, -172);
      c.lineTo(-24, -172);
      c.closePath();
      c.fill();
      c.strokeStyle = nv ? "#38bdf8" : "#c084fc";
      c.lineWidth = 2.2;
      c.stroke();

      // Dual stealth optical emitter lenses
      for (const lx of [-11, 11]) {
        c.fillStyle = "#090d1a";
        c.beginPath();
        c.arc(lx, -168, 9, 0, Math.PI * 2);
        c.fill();
        c.fillStyle = nv ? "#38bdf8" : "#c084fc";
        c.beginPath();
        c.arc(lx, -168, 5, 0, Math.PI * 2);
        c.fill();
      }
      // Illuminated HUD target-lock screen on back of designator
      c.fillStyle = nv ? "rgba(56, 189, 248, 0.24)" : "rgba(168, 85, 247, 0.25)";
      roundRectPath(c, -20, -138, 40, 34, 4);
      c.fill();
      c.strokeStyle = nv ? "#7dd3fc" : "#e9d5ff";
      c.lineWidth = 1.4;
      c.beginPath();
      c.arc(0, -121, 9, 0, Math.PI * 2);
      c.moveTo(-13, -121); c.lineTo(13, -121);
      c.moveTo(0, -134); c.lineTo(0, -108);
      c.stroke();

      muzzleLocal = [0, -176];
      drawGlovedHandAndForearm(c, 8, -18, 1, false);
    }

    // Anisotropic starburst muzzle flash + hot weapon glow
    if (state.muzzleFlash > 0.05) {
      const mf = state.muzzleFlash;
      const rad = (stat.heavy ? 48 : 30) * mf + 10;
      const fg = c.createRadialGradient(muzzleLocal[0], muzzleLocal[1], 2, muzzleLocal[0], muzzleLocal[1], rad);
      fg.addColorStop(0, "#ffffff");
      fg.addColorStop(0.32, nv ? "rgba(125, 211, 252, 0.92)" : (stat.accent || "#fef08a"));
      fg.addColorStop(1, "rgba(249, 115, 22, 0)");
      c.fillStyle = fg;
      c.beginPath();
      c.arc(muzzleLocal[0], muzzleLocal[1], rad, 0, Math.PI * 2);
      c.fill();
      // 4-point cross flash spikes
      c.fillStyle = `rgba(255, 255, 255, ${(mf * 0.85).toFixed(2)})`;
      c.beginPath();
      c.ellipse(muzzleLocal[0], muzzleLocal[1], rad * 1.15, rad * 0.16, 0, 0, Math.PI * 2);
      c.ellipse(muzzleLocal[0], muzzleLocal[1], rad * 0.18, rad * 1.1, 0, 0, Math.PI * 2);
      c.fill();
    }

    c.restore();

    // Update exact world-space muzzle & ejection port positions for tracers, rockets & brass casings
    const [mx, my] = localToWorld(muzzleLocal[0], muzzleLocal[1]);
    const [ex, ey] = localToWorld(ejectLocal[0], ejectLocal[1]);
    state.muzzleX = mx;
    state.muzzleY = my;
    state.ejectX = ex;
    state.ejectY = ey;

    // Subtle live ground-lock laser pointer when F-35 designator is equipped & playing
    if (wid === "f35" && state.phase === "playing") {
      c.save();
      c.strokeStyle = nv ? "rgba(56, 189, 248, 0.34)" : "rgba(192, 132, 252, 0.38)";
      c.lineWidth = 1.4;
      c.setLineDash([6, 5]);
      c.beginPath();
      c.moveTo(mx, my);
      c.lineTo(state.mouseX, state.mouseY);
      c.stroke();
      c.restore();
    }
  }

  function findHoveredTarget() {
    for (const t of state.targets) {
      if (t.hp <= 0) continue;
      if (Math.hypot(t.x - state.mouseX, t.y - state.mouseY) <= t.radius + 10) return t;
    }
    return null;
  }

  function drawCrosshairAndScope(c, w, h) {
    const x = state.mouseX;
    const y = state.mouseY;
    const stat = WEAPON_STATS[state.weaponId] || WEAPON_STATS.pistol;

    if (isScoped()) {
      const r = 114;
      // Subtle peripheral scope vignette blackout (even-odd hole around scope lens)
      c.save();
      c.fillStyle = "rgba(2, 5, 12, 0.72)";
      c.beginPath();
      c.rect(0, 0, w, h);
      c.arc(x, y, r, 0, Math.PI * 2, true);
      c.fill("evenodd");
      c.restore();

      // Live 3.0x optical magnification with X-Ray isolation highlight (NO hip-fire weapon!)
      c.save();
      c.beginPath();
      c.arc(x, y, r, 0, Math.PI * 2);
      c.clip();
      c.translate(x, y);
      c.scale(3, 3);
      c.translate(-x, -y);
      drawSceneWorld(c, w, h, true);
      c.restore();

      // Precision Mil-Dot Ballistic Reticle & Anodized Lens Housing
      c.save();
      // Subtle curved glass glare highlight
      const glare = c.createRadialGradient(x - r * 0.36, y - r * 0.36, 4, x, y, r);
      glare.addColorStop(0, "rgba(186, 230, 253, 0.14)");
      glare.addColorStop(0.65, "rgba(56, 189, 248, 0)");
      glare.addColorStop(1, "rgba(2, 6, 23, 0.42)");
      c.fillStyle = glare;
      c.beginPath();
      c.arc(x, y, r, 0, Math.PI * 2);
      c.fill();

      // Hairlines + Mil-dot ticks
      c.strokeStyle = "rgba(56, 189, 248, 0.85)";
      c.lineWidth = 1.1;
      c.beginPath();
      c.moveTo(x - r, y); c.lineTo(x - 10, y);
      c.moveTo(x + 10, y); c.lineTo(x + r, y);
      c.moveTo(x, y - r); c.lineTo(x, y - 10);
      c.moveTo(x, y + 10); c.lineTo(x, y + r);
      c.stroke();

      c.fillStyle = "#bae6fd";
      for (const step of [-66, -44, -22, 22, 44, 66]) {
        c.beginPath();
        c.arc(x + step, y, 1.8, 0, Math.PI * 2);
        c.arc(x, y + step, 1.8, 0, Math.PI * 2);
        c.fill();
      }
      // Illuminated center precision dot
      c.fillStyle = "#38bdf8";
      c.beginPath();
      c.arc(x, y, 2.4, 0, Math.PI * 2);
      c.fill();

      // Outer metallic anodized scope bezel
      c.strokeStyle = "#0f172a";
      c.lineWidth = 8;
      c.beginPath();
      c.arc(x, y, r + 3, 0, Math.PI * 2);
      c.stroke();
      c.strokeStyle = "#38bdf8";
      c.lineWidth = 2.4;
      c.beginPath();
      c.arc(x, y, r, 0, Math.PI * 2);
      c.stroke();

      // Top dark translucent pill: OPTIC 3.0x badge (never overlaps center reticle)
      const topTxt = nv ? "OPTIC 3.0× · LOUPE X-RAY" : "OPTIC 3.0× · 2× DEEP CRIT";
      c.font = "700 10px ui-monospace, monospace";
      const tw = measureTextSafe(c, topTxt) + 18;
      const topY = Math.max(12, y - r - 28);
      const pillX = Math.max(12, Math.min(w - tw - 12, x - tw * 0.5));
      roundRectPath(c, pillX, topY, tw, 20, 6);
      c.fillStyle = "rgba(6, 10, 20, 0.88)";
      c.fill();
      c.strokeStyle = "rgba(56, 189, 248, 0.65)";
      c.lineWidth = 1.2;
      c.stroke();
      c.fillStyle = "#bae6fd";
      c.textAlign = "center";
      c.fillText(topTxt, pillX + tw * 0.5, topY + 14);

      // Bottom target lock readout pill (auto-sized, zero truncation)
      const locked = findHoveredTarget();
      if (locked) {
        const lockTxt = locked.corrupted ? `LOCK: ${locked.label} · CRIT ×2` : `HOLD FIRE: ${locked.label} (HEALTHY)`;
        const lw = measureTextSafe(c, lockTxt) + 20;
        const botY = Math.min(h - 32, y + r + 10);
        const lx = Math.max(12, Math.min(w - lw - 12, x - lw * 0.5));
        roundRectPath(c, lx, botY, lw, 20, 6);
        c.fillStyle = "rgba(6, 10, 20, 0.90)";
        c.fill();
        c.strokeStyle = locked.corrupted ? "#38bdf8" : "#fbbf24";
        c.lineWidth = 1.2;
        c.stroke();
        c.fillStyle = locked.corrupted ? "#e0f2fe" : "#fde68a";
        c.fillText(lockTxt, lx + lw * 0.5, botY + 14);
      }
      c.restore();
      return;
    }

    // Dynamic tactical hip-fire crosshair
    c.save();
    c.strokeStyle = stat.color;
    c.lineWidth = 2;
    const gap = 6 + state.recoil * 0.62;
    c.beginPath();
    c.moveTo(x - gap - 11, y); c.lineTo(x - gap, y);
    c.moveTo(x + gap, y); c.lineTo(x + gap + 11, y);
    c.moveTo(x, y - gap - 11); c.lineTo(x, y - gap);
    c.moveTo(x, y + gap); c.lineTo(x, y + gap + 11);
    c.stroke();
    c.fillStyle = "#f8fafc";
    c.beginPath();
    c.arc(x, y, 2, 0, Math.PI * 2);
    c.fill();

    // Crisp FPS Hitmarker X-ticks on impact
    if (state.hitMarker > 0.01) {
      const hm = state.hitMarker / 0.24;
      const d0 = state.hitMarkerCrit ? 7 : 6;
      const d1 = state.hitMarkerCrit ? 16 : 13;
      c.globalAlpha = Math.min(1, hm * 1.4);
      c.strokeStyle = state.hitMarkerColor;
      c.lineWidth = state.hitMarkerCrit ? 2.6 : 2.0;
      c.beginPath();
      c.moveTo(x - d1, y - d1); c.lineTo(x - d0, y - d0);
      c.moveTo(x + d1, y - d1); c.lineTo(x + d0, y - d0);
      c.moveTo(x - d1, y + d1); c.lineTo(x - d0, y + d0);
      c.moveTo(x + d1, y + d1); c.lineTo(x + d0, y + d0);
      c.stroke();
    }
    c.restore();
  }

  function drawHudBanners(c, w, h) {
    // Dramatic Upper-Center Wave Transition Banner
    if (state.waveBannerTimer > 0 && state.waveBannerText) {
      const alpha = Math.min(1, state.waveBannerTimer * 1.8, (state.waveBannerMax - state.waveBannerTimer) * 5.0 + 0.15);
      const bw = Math.min(540, w - 40);
      const bh = state.waveBannerSub ? 50 : 34;
      const bx = (w - bw) * 0.5;
      const by = state.wave === 5 && state.boss ? 48 : 22;

      c.save();
      c.globalAlpha = Math.max(0, Math.min(1, alpha));
      roundRectPath(c, bx, by, bw, bh, 9);
      c.fillStyle = "rgba(8, 13, 25, 0.88)";
      c.fill();
      c.strokeStyle = state.waveBannerColor;
      c.lineWidth = 1.8;
      c.stroke();

      c.fillStyle = state.waveBannerColor;
      c.font = "800 14px system-ui, sans-serif";
      c.textAlign = "center";
      c.fillText(state.waveBannerText, w * 0.5, by + 21);
      if (state.waveBannerSub) {
        c.fillStyle = "#cbd5e1";
        c.font = "600 11px system-ui, sans-serif";
        c.fillText(state.waveBannerSub, w * 0.5, by + 39);
      }
      c.restore();
    }

    // Compact Bottom-Center Status / Penalty Toast
    if (state.bannerTimer > 0 && state.bannerText) {
      c.save();
      c.globalAlpha = Math.min(1, state.bannerTimer * 1.5);
      c.font = "700 12px system-ui, sans-serif";
      const tw = Math.min(w - 36, Math.max(220, measureTextSafe(c, state.bannerText) + 32));
      const bx = (w - tw) * 0.5;
      const by = h - 42;
      roundRectPath(c, bx, by, tw, 28, 7);
      c.fillStyle = "rgba(8, 13, 25, 0.88)";
      c.fill();
      c.strokeStyle = state.bannerColor;
      c.lineWidth = 1.4;
      c.stroke();
      c.fillStyle = state.bannerColor;
      c.textAlign = "center";
      c.fillText(state.bannerText, w * 0.5, by + 18);
      c.restore();
    }
  }

  let rafId = 0;
  let lastFrameMs = typeof performance !== "undefined" ? performance.now() : Date.now();

  function tick(nowMs) {
    const dt = Math.min(0.05, Math.max(0.001, (nowMs - lastFrameMs) / 1000));
    lastFrameMs = nowMs;
    state.time += dt;
    state.recoil = Math.max(0, state.recoil - dt * 56);
    state.muzzleFlash = Math.max(0, state.muzzleFlash - dt * 12);
    state.shake = Math.max(0, state.shake - dt * 38);
    state.ambientFlash = Math.max(0, state.ambientFlash - dt * 4.5);
    state.hitMarker = Math.max(0, state.hitMarker - dt);
    if (state.bannerTimer > 0) state.bannerTimer = Math.max(0, state.bannerTimer - dt);
    if (state.waveBannerTimer > 0) state.waveBannerTimer = Math.max(0, state.waveBannerTimer - dt);

    const { w, h } = resizeCanvas();
    if (state.phase === "playing") {
      if (state.waveClearTimer > 0) {
        state.waveClearTimer -= dt;
        if (state.waveClearTimer <= 0) spawnWave(state.wave + 1);
      } else {
        updateTargets(dt, w, h);
        const stat = WEAPON_STATS[state.weaponId];
        if (state.mouseDown && stat && stat.auto) fireCurrentWeapon(nowMs);
      }
    }

    for (const pt of state.particles) { pt.x += pt.vx * dt; pt.y += pt.vy * dt; pt.life -= dt; }
    state.particles = state.particles.filter((pt) => pt.life > 0);
    for (const cs of state.casings) {
      cs.x += cs.vx * dt;
      cs.y += cs.vy * dt;
      cs.vy += 640 * dt;
      cs.rot += cs.vRot * dt;
      cs.life -= dt;
    }
    state.casings = state.casings.filter((cs) => cs.life > 0 && cs.y < h + 40);
    for (const fl of state.floats) { fl.y -= 36 * dt; fl.life -= dt; }
    state.floats = state.floats.filter((fl) => fl.life > 0);
    for (const fx of state.vfx) { fx.t += dt; }
    state.vfx = state.vfx.filter((fx) => fx.t < fx.dur);

    // Update heavy cooldown bars in dock
    if (dockEl) {
      for (const bar of dockEl.querySelectorAll("[data-cd]")) {
        const wid = bar.dataset.cd;
        const stat = WEAPON_STATS[wid];
        const until = state.cooldownUntil[wid] || 0;
        const pct = stat && stat.cdMs > 0 && until > nowMs ? Math.min(100, ((until - nowMs) / stat.cdMs) * 100) : 0;
        bar.style.width = `${pct.toFixed(1)}%`;
      }
    }

    ctx2d.save();
    if (state.shake > 0.2) {
      ctx2d.translate((Math.random() - 0.5) * state.shake, (Math.random() - 0.5) * state.shake);
    }
    drawSceneWorld(ctx2d, w, h, false);
    if (!isScoped()) {
      drawFirstPersonHandsAndWeapon(ctx2d, w, h);
    } else {
      state.hipWeaponDrawnLastFrame = false;
    }
    drawHudBanners(ctx2d, w, h);
    drawCrosshairAndScope(ctx2d, w, h);
    ctx2d.restore();

    syncDebugSnapshot();

    if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
      rafId = window.requestAnimationFrame(tick);
    }
  }

  function onPointerMove(e) {
    const rect = canvas.getBoundingClientRect();
    state.mouseX = e.clientX - rect.left;
    state.mouseY = e.clientY - rect.top;
  }
  function onPointerDown(e) {
    onPointerMove(e);
    if (e.button === 2) {
      state.rmbDown = true;
      if (state.weaponId === "sniper") foley.playScope(true);
      syncDebugSnapshot();
      return;
    }
    if (e.button === 0) {
      state.mouseDown = true;
      fireCurrentWeapon(typeof performance !== "undefined" ? performance.now() : Date.now());
    }
  }
  function onPointerUp(e) {
    if (e.button === 2) {
      if (state.rmbDown && state.weaponId === "sniper") foley.playScope(false);
      state.rmbDown = false;
      syncDebugSnapshot();
    }
    if (e.button === 0) state.mouseDown = false;
  }
  function onContextMenu(e) { e.preventDefault(); }
  function onWheel(e) {
    if (playableWeapons.length <= 1) return;
    e.preventDefault();
    const cur = playableWeapons.findIndex((w) => w.weapon_id === state.weaponId);
    const next = (cur + (e.deltaY > 0 ? 1 : -1) + playableWeapons.length) % playableWeapons.length;
    equipWeapon(playableWeapons[next].weapon_id);
  }
  function onKeyDown(e) {
    if (e.key === "Shift") {
      if (!state.shiftDown && state.weaponId === "sniper") foley.playScope(true);
      state.shiftDown = true;
      syncDebugSnapshot();
    } else if (e.key === "v" || e.key === "V") {
      toggleRifleVariant();
    } else if (e.key === "m" || e.key === "M") {
      foley.setMuted(!foley.isMuted());
      updateHud();
    } else if (/^[1-7]$/.test(e.key)) {
      const idx = Number(e.key) - 1;
      const list = lockerWeapons.length > 0 ? lockerWeapons : playableWeapons;
      if (list[idx]) equipWeapon(list[idx].weapon_id);
    }
  }
  function onKeyUp(e) {
    if (e.key === "Shift") {
      if (state.shiftDown && state.weaponId === "sniper") foley.playScope(false);
      state.shiftDown = false;
      syncDebugSnapshot();
    }
  }

  const onMuteClick = () => { foley.setMuted(!foley.isMuted()); updateHud(); };
  const onFinishClick = () => { if (state.phase === "playing") finishRound(false); };

  canvas.addEventListener("pointermove", onPointerMove);
  canvas.addEventListener("pointerdown", onPointerDown);
  if (typeof window !== "undefined") window.addEventListener("pointerup", onPointerUp);
  canvas.addEventListener("contextmenu", onContextMenu);
  canvas.addEventListener("wheel", onWheel, { passive: false });
  shell.addEventListener("keydown", onKeyDown);
  if (typeof window !== "undefined") window.addEventListener("keyup", onKeyUp);
  if (rifleVarBtn) rifleVarBtn.addEventListener("click", toggleRifleVariant);
  if (muteBtn) muteBtn.addEventListener("click", onMuteClick);
  if (finishBtn) finishBtn.addEventListener("click", onFinishClick);
  if (startBtn) startBtn.addEventListener("click", startNewRun);
  if (restartBtn) restartBtn.addEventListener("click", startNewRun);

  if (startLoadoutEl) {
    const names = playableWeapons.map((w) => w.display_name).join(" · ");
    startLoadoutEl.textContent = `Active Loadout (Tier ${activeTier} · ${payload.rank_title || "Trainee"}): ${names}`;
  }
  const savedSummary = parentElement.__qcArcadeSummary;
  if (savedSummary && summaryOverlay && startOverlay) {
    state.phase = "summary";
    if (summaryBadgeEl) summaryBadgeEl.textContent = savedSummary.victory ? "🏆 ALL 5 WAVES CLEARED" : "ROUND COMPLETE";
    if (summaryTitleEl) summaryTitleEl.textContent = savedSummary.isNewBest ? "NEW HIGH SCORE!" : (savedSummary.victory ? "MELTDOWN NEUTRALIZED!" : "RUN RECORDED");
    if (sumScoreEl) sumScoreEl.textContent = String(savedSummary.score);
    if (sumWaveEl) sumWaveEl.textContent = `${savedSummary.wave}/5`;
    if (sumAccEl) sumAccEl.textContent = `${savedSummary.acc}%`;
    if (sumComboEl) sumComboEl.textContent = `x${savedSummary.maxCombo}`;
    startOverlay.hidden = true;
    summaryOverlay.hidden = false;
  }
  renderDock();
  updateHud();
  if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
    rafId = window.requestAnimationFrame(tick);
  }

  return () => {
    if (rafId && typeof window !== "undefined" && typeof window.cancelAnimationFrame === "function") {
      window.cancelAnimationFrame(rafId);
    }
    canvas.removeEventListener("pointermove", onPointerMove);
    canvas.removeEventListener("pointerdown", onPointerDown);
    if (typeof window !== "undefined") window.removeEventListener("pointerup", onPointerUp);
    canvas.removeEventListener("contextmenu", onContextMenu);
    canvas.removeEventListener("wheel", onWheel);
    shell.removeEventListener("keydown", onKeyDown);
    if (typeof window !== "undefined") window.removeEventListener("keyup", onKeyUp);
    if (rifleVarBtn) rifleVarBtn.removeEventListener("click", toggleRifleVariant);
    if (muteBtn) muteBtn.removeEventListener("click", onMuteClick);
    if (finishBtn) finishBtn.removeEventListener("click", onFinishClick);
    if (startBtn) startBtn.removeEventListener("click", startNewRun);
    if (restartBtn) restartBtn.removeEventListener("click", startNewRun);
    foley.close();
  };
}
"""


def _import_streamlit(st_module: Any | None = None) -> Any | None:
    """Return ``st_module`` or lazily import ``streamlit`` without failing in headless tests."""
    if st_module is not None:
        return st_module
    try:
        return importlib.import_module("streamlit")
    except Exception:  # noqa: BLE001
        return None


def _resolve_v2_component_factory(st_mod: Any | None) -> Any | None:
    """Safely locate ``st.components.v2.component`` when present and callable."""
    if st_mod is None:
        return None
    components = getattr(st_mod, "components", None)
    if components is None:
        return None
    v2 = getattr(components, "v2", None)
    if v2 is None:
        return None
    factory = getattr(v2, "component", None)
    return factory if callable(factory) else None


def reset_standalone_arcade_component_cache() -> None:
    """Reset the cached Streamlit v2 component handle (for unit test isolation)."""
    global _CACHED_FACTORY, _CACHED_COMPONENT
    _CACHED_FACTORY = None
    _CACHED_COMPONENT = None


def get_standalone_arcade_component(st_module: Any | None = None) -> Any | None:
    """Lazily register and return ``st.components.v2.component("qc_studio.standalone_arcade")``.

    Deferred until first call and guarded so mocked Streamlit modules never fail
    on import or invocation.
    """
    global _CACHED_FACTORY, _CACHED_COMPONENT
    st_mod = _import_streamlit(st_module)
    factory = _resolve_v2_component_factory(st_mod)
    if factory is None:
        return None

    if _CACHED_COMPONENT is not None and _CACHED_FACTORY is factory:
        return _CACHED_COMPONENT

    try:
        registered = factory(
            STANDALONE_ARCADE_COMPONENT_NAME,
            html=STANDALONE_ARCADE_HTML,
            css=STANDALONE_ARCADE_CSS,
            js=STANDALONE_ARCADE_JS,
            isolate_styles=True,
        )
    except Exception:  # noqa: BLE001
        return None

    if not callable(registered):
        return None

    _CACHED_FACTORY = factory
    _CACHED_COMPONENT = registered
    return registered


def extract_arcade_round_payload(result: Any) -> dict[str, Any] | None:
    """Safely extract ``arcade_round_complete`` trigger dictionary from a v2 result."""
    if result is None:
        return None

    raw: Any = None
    if isinstance(result, dict):
        raw = result.get("arcade_round_complete")
    else:
        getter = getattr(result, "get", None)
        if callable(getter):
            try:
                raw = getter("arcade_round_complete")
            except Exception:  # noqa: BLE001
                raw = None
        if raw is None and hasattr(result, "arcade_round_complete"):
            raw = getattr(result, "arcade_round_complete", None)

    return dict(raw) if isinstance(raw, dict) else None


def _noop_callback() -> None:
    """Default no-op trigger callback required by Streamlit v2 to expose trigger state."""


def mount_standalone_arcade(
    snapshot: ArcadeProgressionSnapshot,
    *,
    muted: bool = False,
    reduced_motion: bool = False,
    key: str = "qc_studio_standalone_arcade",
    on_arcade_round_complete_change: Optional[Callable[[], None]] = None,
    st_module: Any | None = None,
) -> dict[str, Any] | None:
    """Mount the Standalone Arcade v2 component and return any round-complete payload."""
    component = get_standalone_arcade_component(st_module=st_module)
    if component is None:
        return None

    def _serialize_weapon(w: ResolvedWeapon) -> dict[str, Any]:
        entry = w.model_dump(mode="json")
        entry["short_label"] = get_arcade_dock_label(w.weapon_id, snapshot.policy, w.display_name)
        return entry

    data = {
        "policy": snapshot.policy,
        "rank_title": snapshot.rank_title,
        "active_arcade_tier": snapshot.active_arcade_tier,
        "max_unlocked_tier": snapshot.max_unlocked_tier,
        "demotion_steps": snapshot.demotion_steps,
        "high_score": snapshot.high_score,
        "muted": bool(muted),
        "reduced_motion": bool(reduced_motion),
        "weapons": [_serialize_weapon(w) for w in snapshot.playable_weapons],
        "locker_weapons": [_serialize_weapon(w) for w in snapshot.locker_weapons],
    }

    try:
        result = component(
            data=data,
            key=key,
            on_arcade_round_complete_change=on_arcade_round_complete_change or _noop_callback,
        )
    except Exception:  # noqa: BLE001
        return None

    return extract_arcade_round_payload(result)


def _resolve_store_and_profile(
    *,
    profile_store: Optional[RaterProfileStore],
    rater_id: Optional[str],
    out_dir: Optional[str | Path],
) -> tuple[Optional[RaterProfileStore], str, str, RaterProfile]:
    """Resolve the active ``RaterProfileStore``, rater ID, display name, and profile."""
    store = profile_store
    if store is None:
        profile_dir = SessionManager.get_gamification_profile_dir()
        if profile_dir:
            store = RaterProfileStore(profile_dir)
        elif out_dir:
            store = RaterProfileStore.for_output_dir(out_dir)

    session_profile = SessionManager.get_gamification_profile()
    resolved_rater = (
        (str(rater_id).strip() if rater_id else "")
        or SessionManager.get_rater_id()
        or (session_profile.rater_id if session_profile is not None else "")
        or "rater"
    )
    display_name = SessionManager.get_rater_id_display() or resolved_rater

    if store is not None:
        profile = store.load(resolved_rater, rater_id_display=display_name)
    elif session_profile is not None and session_profile.rater_id == resolved_rater:
        profile = session_profile
    else:
        profile = RaterProfile(rater_id=resolved_rater, rater_id_display=display_name)

    return store, profile.rater_id, profile.rater_id_display, profile


def _render_progression_hud(st_mod: Any, snapshot: ArcadeProgressionSnapshot) -> None:
    """Render the Arsenal Locker, KPI HUD, next-tier progress bar, and demotion banner."""
    if snapshot.demotion_notice:
        st_mod.warning(f"⚠️ {snapshot.demotion_notice}")

    kpi_cols = st_mod.columns(5)
    kpi_cols[0].metric("Rank", snapshot.rank_title)
    kpi_cols[1].metric("QC Coins", f"{snapshot.coins:,}")
    kpi_cols[2].metric("Calibration Checks", str(snapshot.sentinels_passed))
    kpi_cols[3].metric("Active Arsenal Tier", f"Tier {snapshot.active_arcade_tier} / {MAX_ARSENAL_TIER}")
    kpi_cols[4].metric("Arcade High Score", f"{snapshot.high_score:,}")

    if snapshot.next_tier_spec is not None:
        next_name = snapshot.next_tier_spec.display_name_for_policy(snapshot.policy)
        progress_text = (
            f"Next Unlock — **Tier {snapshot.next_tier_spec.tier}: {next_name}** "
            f"({snapshot.next_tier_spec.rank_title}) · "
            f"Coins: {snapshot.coins:,} / {snapshot.next_tier_spec.coins_req:,} · "
            f"Calibration Checks: {snapshot.sentinels_passed} / {snapshot.next_tier_spec.min_sentinels}"
        )
        st_mod.progress(snapshot.overall_progress, text=progress_text)
    else:
        st_mod.progress(1.0, text="🏆 Full 7-Tier Arsenal Unlocked (Ace Auditor)!")

    st_mod.markdown("#### Arsenal Locker")
    locker_cols = st_mod.columns(len(snapshot.locker_weapons))
    for col, weapon in zip(locker_cols, snapshot.locker_weapons):
        if weapon.unlocked:
            badge = "✅ READY"
        elif weapon.tier <= snapshot.max_unlocked_tier:
            badge = "⚠️ GROUNDED"
        else:
            badge = f"🔒 {weapon.coins_req:,}c / {weapon.min_sentinels}✔"
        col.markdown(f"**T{weapon.tier} · {weapon.display_name}**  \n{badge}")


def show_arcade_page(
    profile_store: Optional[RaterProfileStore] = None,
    rater_id: Optional[str] = None,
    policy: GamificationPolicy = "standard",
    on_return_to_qc: Optional[Callable[[], None]] = None,
    arcade_only: bool = False,
    *,
    out_dir: Optional[str | Path] = None,
    qc_pipeline: Optional[str] = None,
    qc_task: Optional[str] = None,
    st_module: Any = None,
) -> RaterProfile:
    """Render Standalone Arcade Mode ("Artifact Outbreak") with earned-arsenal gating.

    Compatible with both direct invocation
    ``show_arcade_page(profile_store=..., rater_id=..., policy=..., on_return_to_qc=..., arcade_only=...)``
    and ``ui/app.py``'s dynamic hook
    ``show_arcade_page(out_dir=out_dir, qc_pipeline=qc_pipeline, qc_task=qc_task)``.

    Args:
        profile_store: Optional :class:`RaterProfileStore` override.
        rater_id: Optional rater identifier override.
        policy: Theme policy (``'standard'`` or ``'non_violent'``).
        on_return_to_qc: Optional callback invoked when returning to QC mode.
        arcade_only: When ``True``, hides the ``Return to QC`` button.
        out_dir: Optional QC output directory passed by ``ui/app.py``.
        qc_pipeline: Optional pipeline context passed by ``ui/app.py``.
        qc_task: Optional QC task context passed by ``ui/app.py``.
        st_module: Optional Streamlit module override for unit testing.

    Returns:
        Latest :class:`RaterProfile` snapshot after processing any completed round.
    """
    del qc_pipeline, qc_task  # Standalone Arcade intentionally isolates itself from active QC tasks.
    st_mod = _import_streamlit(st_module)
    if st_mod is None:
        raise RuntimeError("Streamlit is required to render the Standalone Arcade page.")

    effective_policy: GamificationPolicy = policy
    if out_dir is not None and profile_store is None and policy == "standard":
        session_policy = SessionManager.get_gamification_policy()
        if session_policy in ("standard", "non_violent"):
            effective_policy = session_policy  # type: ignore[assignment]

    session_state = getattr(st_mod, "session_state", None)
    effective_arcade_only = bool(arcade_only or (isinstance(session_state, dict) and session_state.get("_arcade_only_mode", False)))

    store, resolved_rater_id, display_name, profile = _resolve_store_and_profile(
        profile_store=profile_store,
        rater_id=rater_id,
        out_dir=out_dir,
    )

    # Top header bar + Return-to-QC control (hidden when --arcade_only)
    header_left, header_right = st_mod.columns([0.80, 0.20])
    header_left.title("🎮 Artifact Outbreak")
    header_left.caption(
        f"Standalone Arcade · Rater: **{display_name}** · Earn QC Coins & pass Calibration Checks in real QC to unlock stronger arcade weapons."
    )
    if not effective_arcade_only:
        if header_right.button("⬅️ Return to QC", key="arcade_return_to_qc_btn", width="stretch"):
            return_to_qc(on_return_to_qc=on_return_to_qc, rerun=True, st_module=st_mod)

    snapshot = build_arcade_progression_snapshot(profile, policy=effective_policy)
    _render_progression_hud(st_mod, snapshot)

    round_payload = mount_standalone_arcade(
        snapshot,
        muted=profile.preferences.muted or SessionManager.is_gamification_muted(),
        reduced_motion=profile.preferences.reduced_motion,
        st_module=st_mod,
    )
    if round_payload is None and get_standalone_arcade_component(st_module=st_mod) is None:
        st_mod.info("Interactive Arcade canvas requires Streamlit v2 components.")

    seen_ids: Optional[list[str]] = None
    if session_state is not None:
        raw_seen = session_state.get(_SEEN_ROUND_IDS_STATE_KEY) if hasattr(session_state, "get") else None
        if isinstance(raw_seen, list):
            seen_ids = raw_seen
        else:
            seen_ids = []
            try:
                session_state[_SEEN_ROUND_IDS_STATE_KEY] = seen_ids
            except Exception:  # noqa: BLE001
                pass

    if round_payload is not None:
        prev_high = profile.arcade.high_score
        updated_profile, recorded = record_arcade_round_complete(
            round_payload,
            profile_store=store,
            rater_id=resolved_rater_id,
            seen_round_ids=seen_ids,
            fallback_profile=profile,
            rater_id_display=display_name,
        )
        if recorded:
            profile = updated_profile
            SessionManager.set_gamification_profile(profile)
            if profile.arcade.high_score > prev_high:
                st_mod.success(f"🏆 New Arcade High Score: {profile.arcade.high_score:,} (Rounds played: {profile.arcade.arcade_rounds_played})!")
            else:
                st_mod.info(
                    f"Arcade round recorded! Best score: {profile.arcade.high_score:,} (Rounds played: {profile.arcade.arcade_rounds_played})."
                )
    else:
        SessionManager.set_gamification_profile(profile)

    st_mod.caption("ℹ️ Standalone Arcade tracks your High Score and Rounds Played only — QC Coins must be earned through accurate QC.")
    return profile


__all__ = [
    "ARCADE_DOCK_SHORT_LABELS",
    "ArcadeProgressionSnapshot",
    "ArcadeRoundCompletePayload",
    "STANDALONE_ARCADE_COMPONENT_NAME",
    "STANDALONE_ARCADE_CSS",
    "STANDALONE_ARCADE_HTML",
    "STANDALONE_ARCADE_JS",
    "build_arcade_progression_snapshot",
    "build_demotion_notice",
    "extract_arcade_round_payload",
    "get_arcade_dock_label",
    "get_standalone_arcade_component",
    "mount_standalone_arcade",
    "record_arcade_round_complete",
    "reset_standalone_arcade_component_cache",
    "return_to_qc",
    "show_arcade_page",
]
