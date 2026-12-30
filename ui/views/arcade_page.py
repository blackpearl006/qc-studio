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

_CACHED_FACTORY: Any = None
_CACHED_COMPONENT: Any = None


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
          <div><strong>Waves 1–3:</strong> Purge glowing corrupted cortical lobes &amp; deep nuclei. Avoid healthy tissue! Sniper 3× scope scores 2× deep-nucleus crits.</div>
          <div><strong>Wave 4:</strong> Intercept the swooping Artifact Drone Swarm (Motion, Ringing, Aliasing, Susceptibility).</div>
          <div><strong>Wave 5 Boss:</strong> Survive <em>Catastrophic Scan Meltdown</em> — chip away with small arms or unleash unlocked Heavy Strikes!</div>
        </div>
        <div class="qa-key-strip">
          <span><kbd>LMB</kbd> Fire</span>
          <span><kbd>RMB</kbd>/<kbd>Shift</kbd> 3× Sniper Scope</span>
          <span><kbd>1</kbd>–<kbd>7</kbd>/<kbd>Scroll</kbd> Weapons</span>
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
  background: linear-gradient(180deg, #070b14 0%, #0d1526 100%);
  border: 1px solid rgba(56, 189, 248, 0.25);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: 0 18px 48px rgba(2, 6, 23, 0.55);
  outline: none;
}
.qa-topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  background: rgba(15, 23, 42, 0.92);
  border-bottom: 1px solid rgba(148, 163, 184, 0.18);
}
.qa-wave-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.12);
  border: 1px solid rgba(56, 189, 248, 0.35);
  padding: 5px 10px;
  border-radius: 999px;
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
  gap: 14px;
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
  gap: 8px;
}
.qa-btn {
  appearance: none;
  border: 1px solid rgba(148, 163, 184, 0.32);
  background: rgba(30, 41, 59, 0.85);
  color: #f8fafc;
  font-size: 12px;
  font-weight: 600;
  border-radius: 8px;
  padding: 6px 12px;
  cursor: pointer;
  transition: transform 0.08s ease, background 0.15s ease, border-color 0.15s ease;
}
.qa-btn:hover {
  background: rgba(51, 65, 85, 0.95);
  border-color: rgba(56, 189, 248, 0.65);
}
.qa-btn:active {
  transform: scale(0.97);
}
.qa-btn-primary {
  background: linear-gradient(135deg, #0284c7 0%, #2563eb 100%);
  border-color: rgba(125, 211, 252, 0.7);
  padding: 11px 26px;
  font-size: 14px;
  letter-spacing: 0.05em;
  box-shadow: 0 8px 24px rgba(14, 165, 233, 0.35);
}
.qa-btn-primary:hover {
  background: linear-gradient(135deg, #0ea5e9 0%, #3b82f6 100%);
}
.qa-stage {
  position: relative;
  width: 100%;
  height: 540px;
  background: radial-gradient(circle at 50% 42%, #111c33 0%, #060912 80%);
  user-select: none;
  -webkit-user-select: none;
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
  padding: 18px;
  z-index: 6;
}
.qa-overlay[hidden] {
  display: none;
}
.qa-card {
  max-width: 600px;
  width: 100%;
  text-align: center;
  background: rgba(15, 23, 42, 0.94);
  border: 1px solid rgba(56, 189, 248, 0.35);
  border-radius: 14px;
  padding: 22px 24px;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.6);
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
  margin: 0 0 14px 0;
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
  background: rgba(2, 6, 23, 0.55);
  border: 1px solid rgba(148, 163, 184, 0.18);
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 14px;
}
.qa-key-strip {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
  font-size: 12px;
  color: #94a3b8;
  margin-bottom: 16px;
}
.qa-key-strip kbd {
  display: inline-block;
  padding: 2px 6px;
  font-size: 11px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  color: #f8fafc;
  background: #1e293b;
  border: 1px solid rgba(148, 163, 184, 0.4);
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
  border: 1px solid rgba(56, 189, 248, 0.22);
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
  padding: 10px 12px;
  background: rgba(9, 14, 26, 0.96);
  border-top: 1px solid rgba(148, 163, 184, 0.16);
}
.qa-slot {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 7px 8px;
  border-radius: 8px;
  border: 1px solid rgba(148, 163, 184, 0.22);
  background: rgba(15, 23, 42, 0.85);
  color: #e2e8f0;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
  transition: border-color 0.12s ease, transform 0.08s ease;
}
.qa-slot:hover:not(:disabled) {
  border-color: rgba(56, 189, 248, 0.7);
}
.qa-slot.is-active {
  border-color: #38bdf8;
  background: rgba(14, 116, 144, 0.26);
  box-shadow: inset 0 0 0 1px rgba(56, 189, 248, 0.45);
}
.qa-slot.is-grounded {
  border-color: rgba(245, 158, 11, 0.5);
  background: rgba(120, 53, 15, 0.22);
  color: #fcd34d;
  cursor: not-allowed;
}
.qa-slot.is-locked {
  opacity: 0.48;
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
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  width: 100%;
}
.qa-slot-meta {
  font-size: 10px;
  color: #7dd3fc;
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
  background: #38bdf8;
  width: 0%;
  transition: width 0.08s linear;
}
"""

# 100% offline zero-CDN interactive 5-wave Canvas2D FPS arcade with procedural
# Web Audio foley, 7-tier first-person hands & weapon viewmodels (standard and
# non_violent skins), optical 3x Sniper scope (RMB/Shift), rotating brain waves,
# artifact drone swarm, Catastrophic Scan Meltdown boss, and heavy strike VFX.
STANDALONE_ARCADE_JS = """\
const WEAPON_STATS = {
  pistol:  { dmg: 22, fireMs: 220, cdMs: 0,     auto: false, scope: false, heavy: false, color: "#f59e0b", accent: "#fde68a", recoil: 9 },
  rifle:   { dmg: 26, fireMs: 110, cdMs: 0,     auto: true,  scope: false, heavy: false, color: "#ef4444", accent: "#fca5a5", recoil: 11 },
  sniper:  { dmg: 64, fireMs: 520, cdMs: 0,     auto: false, scope: true,  heavy: false, color: "#38bdf8", accent: "#bae6fd", recoil: 18 },
  bazooka: { dmg: 180, fireMs: 400, cdMs: 4500, auto: false, scope: false, heavy: true,  color: "#f97316", accent: "#fed7aa", recoil: 24 },
  tank:    { dmg: 250, fireMs: 450, cdMs: 6500, auto: false, scope: false, heavy: true,  color: "#22c55e", accent: "#bbf7d0", recoil: 28 },
  torpedo: { dmg: 310, fireMs: 500, cdMs: 8500, auto: false, scope: false, heavy: true,  color: "#06b6d4", accent: "#a5f3fc", recoil: 22 },
  f35:     { dmg: 440, fireMs: 600, cdMs: 11000, auto: false, scope: false, heavy: true, color: "#a855f7", accent: "#e9d5ff", recoil: 20 },
};

const WAVE_TITLES = [
  "WAVE 1/5 — CORTICAL SWEEP",
  "WAVE 2/5 — DUAL HEMISPHERE",
  "WAVE 3/5 — DEEP NUCLEI X-RAY",
  "WAVE 4/5 — ARTIFACT DRONE SWARM",
  "WAVE 5/5 — BOSS: SCAN MELTDOWN",
];

const DRONE_ARTIFACTS = ["Motion", "Ringing", "Aliasing", "Susceptibility", "Cropped", "Inhomogeneity"];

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
      if (id === "pistol") { tone(360, 110, 0.09, "triangle", 0.14); noiseBurst(0.06, 0.12, 1800); }
      else if (id === "rifle") { tone(260, 75, 0.08, "sawtooth", 0.15); noiseBurst(0.07, 0.16, 2200); }
      else if (id === "sniper") { tone(190, 48, 0.24, "sawtooth", 0.20); noiseBurst(0.18, 0.20, 1400); }
      else if (id === "bazooka") { tone(140, 42, 0.42, "sawtooth", 0.22); noiseBurst(0.38, 0.24, 650); }
      else if (id === "tank") { tone(110, 32, 0.48, "square", 0.24); noiseBurst(0.42, 0.26, 480); }
      else if (id === "torpedo") { tone(880, 620, 0.18, "sine", 0.14); tone(95, 38, 0.45, "triangle", 0.22, 0.12); noiseBurst(0.36, 0.20, 520, 0.12); }
      else if (id === "f35") { tone(920, 210, 0.52, "sawtooth", 0.16); noiseBurst(0.55, 0.22, 1600); noiseBurst(0.42, 0.25, 450, 0.20); }
    },
    playHit(isCrit) {
      if (isCrit) { tone(740, 1320, 0.12, "sine", 0.15); tone(980, 1560, 0.14, "triangle", 0.12, 0.05); }
      else { tone(520, 780, 0.06, "triangle", 0.10); }
    },
    playPenalty() { tone(180, 95, 0.18, "sawtooth", 0.15); },
    playLocked() { tone(240, 180, 0.07, "square", 0.08); },
    playScope(on) { tone(on ? 420 : 680, on ? 720 : 400, 0.08, "sine", 0.07); },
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
  const muteBtn = shell.querySelector('[data-action="mute"]');
  const finishBtn = shell.querySelector('[data-action="finish"]');
  const startBtn = shell.querySelector('[data-action="start"]');
  const restartBtn = shell.querySelector('[data-action="restart"]');

  const policy = payload.policy === "non_violent" ? "non_violent" : "standard";
  const reducedMotion = Boolean(payload.reduced_motion);
  const activeTier = Math.max(0, Math.min(6, Number(payload.active_arcade_tier || 0)));
  const maxUnlockedTier = Math.max(activeTier, Math.min(6, Number(payload.max_unlocked_tier || activeTier)));
  const lockerWeapons = Array.isArray(payload.locker_weapons) ? payload.locker_weapons : [];
  const playableWeapons = Array.isArray(payload.weapons) && payload.weapons.length > 0
    ? payload.weapons
    : [{ tier: 0, weapon_id: "pistol", display_name: policy === "non_violent" ? "Amber Caution Probe" : "Small Pistol", rank_title: "Trainee" }];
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
    weaponUseCounts: {},
    lastShotAt: 0,
    cooldownUntil: {},
    mouseX: 420,
    mouseY: 240,
    mouseDown: false,
    rmbDown: false,
    shiftDown: false,
    recoil: 0,
    muzzleFlash: 0,
    shake: 0,
    waveClearTimer: 0,
    bannerText: "",
    bannerColor: "#38bdf8",
    bannerTimer: 0,
    time: 0,
    roundEmitted: false,
    targets: [],
    boss: null,
    particles: [],
    floats: [],
    vfx: [],
    stars: Array.from({ length: 42 }, (_, idx) => ({
      x: ((idx * 173) % 1000) / 1000,
      y: ((idx * 293) % 1000) / 1000,
      r: 0.8 + (idx % 3) * 0.7,
      s: 0.25 + (idx % 5) * 0.12,
    })),
  };

  function getWeaponMeta(id) {
    return playableWeapons.find((w) => w.weapon_id === id) || lockerWeapons.find((w) => w.weapon_id === id) || playableWeapons[0];
  }

  function isScoped() {
    return state.weaponId === "sniper" && (state.rmbDown || state.shiftDown);
  }

  function showBanner(text, color = "#38bdf8", dur = 1.4) {
    state.bannerText = text;
    state.bannerColor = color;
    state.bannerTimer = dur;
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
      const statusTxt = unlocked ? (WEAPON_STATS[w.weapon_id]?.heavy ? "HEAVY" : "READY") : grounded ? "GROUNDED" : `🔒 ${w.rank_title}`;
      btn.innerHTML =
        `<div class="qa-slot-head"><span>[${idx + 1}]</span><span>T${w.tier}</span></div>` +
        `<div class="qa-slot-name">${w.display_name}</div>` +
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
  }

  function equipWeapon(id) {
    if (!unlockedIds.has(id)) {
      const meta = getWeaponMeta(id);
      foley.playLocked();
      showBanner(`LOCKED: Earn ${meta.rank_title || "higher rank"} in QC!`, "#f59e0b", 1.2);
      return;
    }
    state.weaponId = id;
    renderDock();
    const meta = getWeaponMeta(id);
    showBanner(`EQUIPPED: ${meta.display_name}`, WEAPON_STATS[id]?.color || "#38bdf8", 0.9);
  }

  function spawnWave(waveNum) {
    state.wave = waveNum;
    state.targets = [];
    state.boss = null;
    if (waveNum === 1) {
      const lobes = [
        { label: "L Frontal", ang: -2.2, dist: 84, corrupted: true, hp: 44 },
        { label: "R Frontal", ang: -0.9, dist: 84, corrupted: false, hp: 40 },
        { label: "L Temporal", ang: 2.5, dist: 92, corrupted: true, hp: 44 },
        { label: "R Temporal", ang: 0.6, dist: 92, corrupted: true, hp: 44 },
        { label: "L Parietal", ang: -1.65, dist: 72, corrupted: false, hp: 40 },
        { label: "R Occipital", ang: 1.55, dist: 82, corrupted: true, hp: 44 },
      ];
      lobes.forEach((l, i) => state.targets.push({ id: `w1_${i}`, kind: "lobe", radius: 24, maxHp: l.hp, ...l }));
    } else if (waveNum === 2) {
      const lobes = [
        { label: "L Precentral", ang: -2.5, dist: 92, corrupted: true, hp: 62 },
        { label: "R Precentral", ang: -0.6, dist: 92, corrupted: true, hp: 62 },
        { label: "L Entorhinal", ang: 2.7, dist: 88, corrupted: true, hp: 62 },
        { label: "R Fusiform", ang: 0.45, dist: 88, corrupted: false, hp: 50 },
        { label: "L Precuneus", ang: -1.8, dist: 76, corrupted: true, hp: 62 },
        { label: "R Parietal", ang: -1.25, dist: 76, corrupted: false, hp: 50 },
        { label: "L Lingual", ang: 2.05, dist: 94, corrupted: true, hp: 62 },
        { label: "R Occipital", ang: 1.1, dist: 94, corrupted: true, hp: 62 },
      ];
      lobes.forEach((l, i) => state.targets.push({ id: `w2_${i}`, kind: "lobe", radius: 21, maxHp: l.hp, ...l }));
    } else if (waveNum === 3) {
      const nuclei = [
        { label: "L Hippocampus", ang: -2.3, dist: 58, corrupted: true, hp: 90, deep: true },
        { label: "R Hippocampus", ang: -0.8, dist: 58, corrupted: true, hp: 90, deep: true },
        { label: "L Amygdala", ang: 2.5, dist: 46, corrupted: true, hp: 85, deep: true },
        { label: "R Thalamus", ang: 0.65, dist: 42, corrupted: false, hp: 60, deep: true },
        { label: "L Putamen", ang: -1.6, dist: 64, corrupted: true, hp: 90, deep: true },
        { label: "R Caudate", ang: 1.6, dist: 54, corrupted: true, hp: 85, deep: true },
        { label: "M Brainstem", ang: 1.57, dist: 88, corrupted: true, hp: 100, deep: true },
        { label: "L Cerebellum", ang: 2.1, dist: 82, corrupted: false, hp: 60, deep: true },
      ];
      nuclei.forEach((n, i) => state.targets.push({ id: `w3_${i}`, kind: "nucleus", radius: 16, maxHp: n.hp, ...n }));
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
          phase: i * 0.72,
          speedX: 0.85 + (i % 4) * 0.22,
          speedY: 1.15 + (i % 3) * 0.26,
          baseY: 0.22 + (i % 4) * 0.14,
          x: 200,
          y: 160,
        });
      }
    } else if (waveNum === 5) {
      state.boss = {
        label: "CATASTROPHIC SCAN MELTDOWN",
        hp: 1150,
        maxHp: 1150,
        radius: 86,
        x: 440,
        y: 210,
        coreAngle: 0,
        stagger: 0,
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
          ang: (i * Math.PI) / 2,
          dist: 122,
        });
      }
    }
    showBanner(WAVE_TITLES[waveNum - 1], waveNum === 5 ? "#f43f5e" : "#38bdf8", 1.7);
    updateHud();
  }

  function spawnParticles(x, y, color, count = 16, speed = 180) {
    const n = reducedMotion ? Math.min(6, count) : count;
    for (let i = 0; i < n; i += 1) {
      const a = Math.random() * Math.PI * 2;
      const sp = (0.3 + Math.random() * 0.9) * speed;
      state.particles.push({
        x, y,
        vx: Math.cos(a) * sp,
        vy: Math.sin(a) * sp,
        life: 0.35 + Math.random() * 0.35,
        maxLife: 0.7,
        size: 2 + Math.random() * 3.5,
        color,
      });
    }
  }

  function addFloat(x, y, text, color = "#f8fafc") {
    state.floats.push({ x, y, text, color, life: 0.85, maxLife: 0.85 });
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
    state.floats = [];
    state.vfx = [];
    state.roundEmitted = false;
    state.waveClearTimer = 0;
    parentElement.__qcArcadeSummary = null;
    if (startOverlay) startOverlay.hidden = true;
    if (summaryOverlay) summaryOverlay.hidden = true;
    spawnWave(1);
    shell.focus();
  }

  function applyDamageToTarget(t, dmg, isCrit, wColor) {
    t.hp -= dmg;
    const pts = Math.round(dmg * (1 + state.combo * 0.25) * (isCrit ? 1.5 : 1));
    state.score += pts;
    state.combo = Math.min(8, state.combo + 1);
    state.maxCombo = Math.max(state.maxCombo, state.combo);
    foley.playHit(isCrit);
    spawnParticles(t.x, t.y, isCrit ? "#38bdf8" : wColor, isCrit ? 22 : 14, isCrit ? 220 : 160);
    addFloat(t.x, t.y - 14, isCrit ? `2× CRIT! -${dmg}` : `+${pts}`, isCrit ? "#38bdf8" : "#4ade80");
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
    state.shake = reducedMotion ? 0 : (stat.heavy ? 12 : 3.5);
    foley.playWeapon(wid);

    const x = state.mouseX;
    const y = state.mouseY;
    const { w, h } = resizeCanvas();

    if (stat.heavy) {
      state.vfx.push({ kind: wid, x, y, w, h, t: 0, dur: wid === "f35" ? 1.05 : 0.72, color: stat.color });
      let anyHit = false;
      const blastRadius = wid === "bazooka" ? 170 : wid === "tank" ? 230 : 9999;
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
          state.boss.stagger = 0.45;
          const pts = stat.dmg * 2;
          state.score += pts;
          state.combo = Math.min(8, state.combo + 1);
          state.maxCombo = Math.max(state.maxCombo, state.combo);
          spawnParticles(state.boss.x, state.boss.y, stat.color, 34, 290);
          addFloat(state.boss.x, state.boss.y - 40, `HEAVY HIT -${stat.dmg}!`, stat.accent);
          anyHit = true;
        }
      }
      if (anyHit) state.shotsHit += 1;
    } else {
      state.vfx.push({ kind: "tracer", x0: w * 0.64, y0: h - 72, x1: x, y1: y, t: 0, dur: 0.14, color: stat.color });
      let hitTarget = null;
      let bestDist = Infinity;
      for (const t of state.targets) {
        if (t.hp <= 0) continue;
        const d = Math.hypot(t.x - x, t.y - y);
        if (d <= t.radius + (isScoped() ? 8 : 5) && d < bestDist) {
          hitTarget = t;
          bestDist = d;
        }
      }
      if (hitTarget) {
        if (!hitTarget.corrupted) {
          state.combo = 1;
          foley.playPenalty();
          spawnParticles(hitTarget.x, hitTarget.y, "#fbbf24", 10, 120);
          addFloat(hitTarget.x, hitTarget.y - 12, "HEALTHY TISSUE! COMBO x1", "#fbbf24");
          showBanner("WATCH FIRE — HEALTHY TISSUE HIT! COMBO RESET", "#f59e0b", 1.1);
        } else {
          state.shotsHit += 1;
          const isCrit = wid === "sniper" && (Boolean(hitTarget.deep) || isScoped());
          const dmg = isCrit ? stat.dmg * 2 : stat.dmg;
          applyDamageToTarget(hitTarget, dmg, isCrit, stat.color);
        }
      } else if (state.boss && state.boss.hp > 0) {
        const dBoss = Math.hypot(state.boss.x - x, state.boss.y - y);
        if (dBoss <= state.boss.radius) {
          state.shotsHit += 1;
          const isCrit = wid === "sniper" && dBoss <= 34;
          const dmg = isCrit ? stat.dmg * 2 : stat.dmg;
          state.boss.hp = Math.max(0, state.boss.hp - dmg);
          const pts = Math.round(dmg * (1 + state.combo * 0.2));
          state.score += pts;
          state.combo = Math.min(8, state.combo + 1);
          state.maxCombo = Math.max(state.maxCombo, state.combo);
          foley.playHit(isCrit);
          spawnParticles(x, y, isCrit ? "#38bdf8" : stat.color, isCrit ? 22 : 12, 180);
          addFloat(x, y - 16, isCrit ? `CORE CRIT! -${dmg}` : `-${dmg}`, isCrit ? "#38bdf8" : "#f8fafc");
        }
      } else {
        spawnParticles(x, y, "#64748b", 5, 80);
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
        state.score += 150 * state.wave;
        showBanner(`WAVE ${state.wave} CLEARED! +${150 * state.wave}`, "#4ade80", 1.3);
        state.waveClearTimer = 1.25;
      }
    } else if (state.boss && state.boss.hp <= 0) {
      state.score += 1000;
      spawnParticles(state.boss.x, state.boss.y, "#f43f5e", 45, 320);
      finishRound(true);
    }
  }

  function updateTargets(dt, w, h) {
    const cx = w * 0.5;
    const cy = h * 0.43;
    if (state.wave <= 3) {
      const rotSpeed = state.wave === 1 ? 0.55 : state.wave === 2 ? 0.85 : 0.72;
      const swayX = Math.sin(state.time * (state.wave * 0.55)) * (state.wave === 1 ? 58 : 96);
      const swayY = Math.cos(state.time * 0.9) * 24;
      for (const t of state.targets) {
        const a = t.ang + state.time * rotSpeed;
        t.x = cx + swayX + Math.cos(a) * t.dist * 1.15;
        t.y = cy + swayY + Math.sin(a) * t.dist * 0.88;
      }
    } else if (state.wave === 4) {
      for (const t of state.targets) {
        t.x = cx + Math.sin(state.time * t.speedX + t.phase) * (w * 0.36);
        t.y = h * t.baseY + Math.cos(state.time * t.speedY + t.phase * 1.3) * 58;
      }
    } else if (state.wave === 5 && state.boss) {
      state.boss.stagger = Math.max(0, state.boss.stagger - dt);
      state.boss.x = cx + Math.sin(state.time * 0.95) * (w * 0.22);
      state.boss.y = h * 0.36 + Math.cos(state.time * 1.35) * 32;
      state.boss.coreAngle += dt * 1.8;
      for (const t of state.targets) {
        const a = t.ang + state.time * 1.45;
        t.x = state.boss.x + Math.cos(a) * t.dist;
        t.y = state.boss.y + Math.sin(a) * t.dist * 0.75;
      }
    }
  }

  function drawSceneWorld(c, w, h) {
    const grad = c.createRadialGradient(w * 0.5, h * 0.4, 30, w * 0.5, h * 0.5, Math.max(w, h) * 0.72);
    grad.addColorStop(0, "#13223f");
    grad.addColorStop(1, "#050912");
    c.fillStyle = grad;
    c.fillRect(0, 0, w, h);

    // Perspective holographic grid floor
    c.save();
    c.strokeStyle = "rgba(56, 189, 248, 0.11)";
    c.lineWidth = 1;
    const horizon = h * 0.68;
    for (let i = -8; i <= 8; i += 1) {
      c.beginPath();
      c.moveTo(w * 0.5 + i * 34, horizon);
      c.lineTo(w * 0.5 + i * 150, h);
      c.stroke();
    }
    for (let row = 0; row < 6; row += 1) {
      const y = horizon + Math.pow(row / 5, 1.5) * (h - horizon);
      c.beginPath();
      c.moveTo(0, y);
      c.lineTo(w, y);
      c.stroke();
    }
    c.restore();

    for (const s of state.stars) {
      const alpha = 0.25 + 0.3 * Math.sin(state.time * s.s * 3 + s.x * 12);
      c.fillStyle = `rgba(125, 211, 252, ${alpha.toFixed(2)})`;
      c.beginPath();
      c.arc(s.x * w, s.y * h * 0.72, s.r, 0, Math.PI * 2);
      c.fill();
    }

    // Brain silhouette for Waves 1-3
    if (state.wave <= 3) {
      const bx = w * 0.5 + Math.sin(state.time * (state.wave * 0.55)) * (state.wave === 1 ? 58 : 96);
      const by = h * 0.43 + Math.cos(state.time * 0.9) * 24;
      c.save();
      c.translate(bx, by);
      c.fillStyle = state.wave === 3 ? "rgba(56, 189, 248, 0.08)" : "rgba(148, 163, 184, 0.14)";
      c.strokeStyle = state.wave === 3 ? "rgba(56, 189, 248, 0.45)" : "rgba(148, 163, 184, 0.38)";
      c.lineWidth = 2;
      c.beginPath();
      c.ellipse(-44, 0, 74, 96, -0.08, 0, Math.PI * 2);
      c.ellipse(44, 0, 74, 96, 0.08, 0, Math.PI * 2);
      c.fill();
      c.stroke();
      c.strokeStyle = "rgba(56, 189, 248, 0.22)";
      c.beginPath();
      c.moveTo(0, -90);
      c.lineTo(0, 90);
      c.stroke();
      c.restore();
    }

    // Boss Mega-Brain (Wave 5)
    if (state.wave === 5 && state.boss) {
      const b = state.boss;
      c.save();
      c.translate(b.x, b.y);
      const pulse = 1 + Math.sin(state.time * 5) * 0.04;
      c.scale(pulse, pulse);
      const bg = c.createRadialGradient(0, 0, 12, 0, 0, b.radius * 1.25);
      bg.addColorStop(0, b.stagger > 0 ? "#fde047" : "#fb7185");
      bg.addColorStop(0.55, "#be123c");
      bg.addColorStop(1, "rgba(136, 19, 55, 0.05)");
      c.fillStyle = bg;
      c.beginPath();
      c.arc(0, 0, b.radius * 1.15, 0, Math.PI * 2);
      c.fill();

      c.fillStyle = "rgba(15, 23, 42, 0.72)";
      c.strokeStyle = "#fda4af";
      c.lineWidth = 3;
      c.beginPath();
      c.ellipse(-28, 0, 56, 72, -0.1, 0, Math.PI * 2);
      c.ellipse(28, 0, 56, 72, 0.1, 0, Math.PI * 2);
      c.fill();
      c.stroke();

      // Critical glowing core
      c.fillStyle = "#38bdf8";
      c.beginPath();
      c.arc(0, 0, 22 + Math.sin(state.time * 8) * 3, 0, Math.PI * 2);
      c.fill();
      c.strokeStyle = "#e0f2fe";
      c.lineWidth = 2;
      c.beginPath();
      c.arc(0, 0, 32, b.coreAngle, b.coreAngle + Math.PI * 1.2);
      c.stroke();
      c.restore();

      // Boss HP Bar
      const bw = Math.min(460, w * 0.62);
      const bx = (w - bw) * 0.5;
      c.fillStyle = "rgba(15, 23, 42, 0.88)";
      c.fillRect(bx, 14, bw, 22);
      c.fillStyle = "#f43f5e";
      c.fillRect(bx + 2, 16, Math.max(0, (bw - 4) * (b.hp / b.maxHp)), 18);
      c.strokeStyle = "rgba(253, 164, 175, 0.65)";
      c.strokeRect(bx, 14, bw, 22);
      c.fillStyle = "#f8fafc";
      c.font = "700 11px system-ui, sans-serif";
      c.textAlign = "center";
      c.fillText(`${b.label} — ${Math.ceil(b.hp)} / ${b.maxHp} HP`, w * 0.5, 29);
    }

    // Draw Targets (Lobes, Deep Nuclei, Drones, Boss Nodes)
    for (const t of state.targets) {
      c.save();
      c.translate(t.x, t.y);
      const pulse = 1 + Math.sin(state.time * 6 + t.radius) * 0.08;
      if (t.kind === "drone") {
        // Swooping Artifact Drone
        c.strokeStyle = "rgba(244, 63, 94, 0.5)";
        c.lineWidth = 2;
        c.beginPath();
        c.arc(0, 0, t.radius + 6 * pulse, 0, Math.PI * 2);
        c.stroke();
        c.fillStyle = "#f43f5e";
        c.beginPath();
        c.moveTo(0, -t.radius);
        c.lineTo(t.radius * 1.15, 0);
        c.lineTo(0, t.radius * 0.85);
        c.lineTo(-t.radius * 1.15, 0);
        c.closePath();
        c.fill();
        c.fillStyle = "#0f172a";
        c.beginPath();
        c.arc(0, 0, 7, 0, Math.PI * 2);
        c.fill();
      } else {
        const fill = t.corrupted ? (t.deep ? "#e879f9" : "#f43f5e") : "#10b981";
        c.fillStyle = t.corrupted ? "rgba(244, 63, 94, 0.22)" : "rgba(16, 185, 129, 0.16)";
        c.beginPath();
        c.arc(0, 0, t.radius * 1.35 * pulse, 0, Math.PI * 2);
        c.fill();
        c.fillStyle = fill;
        c.strokeStyle = "#f8fafc";
        c.lineWidth = 2;
        c.beginPath();
        c.arc(0, 0, t.radius, 0, Math.PI * 2);
        c.fill();
        c.stroke();
      }
      if (t.corrupted && t.hp < t.maxHp) {
        c.fillStyle = "rgba(2, 6, 23, 0.8)";
        c.fillRect(-20, -t.radius - 11, 40, 5);
        c.fillStyle = "#fb7185";
        c.fillRect(-19, -t.radius - 10, 38 * Math.max(0, t.hp / t.maxHp), 3);
      }
      c.fillStyle = t.corrupted ? "#ffe4e6" : "#a7f3d0";
      c.font = "700 10px system-ui, sans-serif";
      c.textAlign = "center";
      c.fillText(t.label, 0, t.radius + 13);
      c.restore();
    }

    // Heavy Strike & Tracer VFX
    for (const fx of state.vfx) {
      const p = Math.min(1, fx.t / fx.dur);
      c.save();
      if (fx.kind === "tracer") {
        c.strokeStyle = fx.color;
        c.globalAlpha = 1 - p;
        c.lineWidth = 2.5;
        c.beginPath();
        c.moveTo(fx.x0, fx.y0);
        c.lineTo(fx.x1, fx.y1);
        c.stroke();
      } else if (fx.kind === "bazooka" || fx.kind === "tank") {
        const maxR = fx.kind === "tank" ? 230 : 170;
        c.strokeStyle = fx.color;
        c.globalAlpha = 1 - p;
        c.lineWidth = 8 * (1 - p) + 2;
        c.beginPath();
        c.arc(fx.x, fx.y, 18 + p * maxR, 0, Math.PI * 2);
        c.stroke();
        c.fillStyle = fx.color;
        c.globalAlpha = (1 - p) * 0.25;
        c.beginPath();
        c.arc(fx.x, fx.y, 12 + p * maxR * 0.7, 0, Math.PI * 2);
        c.fill();
      } else if (fx.kind === "torpedo") {
        const waveX = p * (fx.w + 160) - 80;
        const g = c.createLinearGradient(waveX - 70, 0, waveX + 40, 0);
        g.addColorStop(0, "rgba(6, 182, 212, 0)");
        g.addColorStop(0.65, "rgba(34, 211, 238, 0.55)");
        g.addColorStop(1, "rgba(165, 243, 252, 0.92)");
        c.fillStyle = g;
        c.fillRect(waveX - 70, 0, 110, fx.h);
      } else if (fx.kind === "f35") {
        const jetX = -80 + p * (fx.w + 220);
        const jetY = fx.h * 0.28 - p * 90 + 40;
        // Twin supersonic contrails
        c.strokeStyle = "rgba(233, 213, 255, 0.65)";
        c.lineWidth = 3;
        c.beginPath();
        c.moveTo(jetX - 240, jetY + 75);
        c.lineTo(jetX, jetY);
        c.stroke();
        // F-35 Delta silhouette
        c.save();
        c.translate(jetX, jetY);
        c.rotate(-0.22);
        c.fillStyle = policy === "non_violent" ? "#38bdf8" : "#c084fc";
        c.beginPath();
        c.moveTo(42, 0);
        c.lineTo(-24, -26);
        c.lineTo(-10, 0);
        c.lineTo(-24, 26);
        c.closePath();
        c.fill();
        c.fillStyle = "#fde047";
        c.beginPath();
        c.arc(-18, 0, 8, 0, Math.PI * 2);
        c.fill();
        c.restore();
        // Cascading airstrike detonation columns
        for (let k = 0; k < 4; k += 1) {
          const blastP = Math.max(0, Math.min(1, p * 2.2 - k * 0.24));
          if (blastP > 0 && blastP < 1) {
            const bx = fx.w * (0.2 + k * 0.2);
            const by = fx.h * 0.44;
            c.fillStyle = `rgba(192, 132, 252, ${(1 - blastP) * 0.42})`;
            c.beginPath();
            c.arc(bx, by, 25 + blastP * 95, 0, Math.PI * 2);
            c.fill();
          }
        }
      }
      c.restore();
    }

    // Particles & Floating Numbers
    for (const pt of state.particles) {
      c.fillStyle = pt.color;
      c.globalAlpha = Math.max(0, pt.life / pt.maxLife);
      c.fillRect(pt.x - pt.size * 0.5, pt.y - pt.size * 0.5, pt.size, pt.size);
    }
    c.globalAlpha = 1;
    for (const fl of state.floats) {
      c.save();
      c.globalAlpha = Math.max(0, fl.life / fl.maxLife);
      c.fillStyle = fl.color;
      c.font = "800 13px system-ui, sans-serif";
      c.textAlign = "center";
      c.fillText(fl.text, fl.x, fl.y);
      c.restore();
    }
  }

  function drawFirstPersonHandsAndWeapon(c, w, h) {
    const wid = state.weaponId;
    const stat = WEAPON_STATS[wid] || WEAPON_STATS.pistol;
    const swayX = ((state.mouseX / w) - 0.5) * 38;
    const swayY = ((state.mouseY / h) - 0.5) * 20 + Math.sin(state.time * 3.1) * 4;
    const baseX = w * 0.67 + swayX;
    const baseY = h - 18 + swayY + state.recoil * 1.45;
    const glove = policy === "non_violent" ? "#1e3a5f" : "#334155";

    c.save();
    // Left support hand (raises walkie-talkie target designator on F-35!)
    if (wid === "f35") {
      c.fillStyle = glove;
      c.fillRect(w * 0.16 + swayX * 0.5, h - 110 + swayY, 44, 118);
      c.fillStyle = "#1e293b";
      c.strokeStyle = "#a855f7";
      c.lineWidth = 2;
      c.fillRect(w * 0.15 + swayX * 0.5, h - 172 + swayY, 54, 78);
      c.strokeRect(w * 0.15 + swayX * 0.5, h - 172 + swayY, 54, 78);
      c.fillStyle = "#22c55e";
      c.fillRect(w * 0.165 + swayX * 0.5, h - 156 + swayY, 34, 18);
    }

    c.translate(baseX, baseY);
    c.rotate(-0.08 - state.recoil * 0.008);

    // Muzzle / Emitter Flash
    if (state.muzzleFlash > 0.05) {
      c.save();
      c.globalAlpha = state.muzzleFlash;
      c.fillStyle = stat.accent;
      c.beginPath();
      c.arc(-34, -124, 24 * state.muzzleFlash + 8, 0, Math.PI * 2);
      c.fill();
      c.restore();
    }

    // Weapon Silhouette
    c.fillStyle = "#1e293b";
    c.strokeStyle = stat.color;
    c.lineWidth = 2.5;
    if (wid === "pistol") {
      c.fillRect(-38, -112, 46, 26);
      c.strokeRect(-38, -112, 46, 26);
      c.fillStyle = stat.color;
      c.fillRect(-34, -104, 30, 5);
    } else if (wid === "rifle") {
      c.fillRect(-74, -118, 128, 28);
      c.strokeRect(-74, -118, 128, 28);
      c.fillStyle = stat.color;
      c.fillRect(-68, -110, 58, 6);
      c.fillRect(-8, -90, 18, 36);
    } else if (wid === "sniper") {
      c.fillRect(-108, -114, 162, 22);
      c.strokeRect(-108, -114, 162, 22);
      c.fillStyle = "#0f172a";
      c.fillRect(-44, -138, 62, 20);
      c.strokeRect(-44, -138, 62, 20);
      c.fillStyle = stat.color;
      c.fillRect(-102, -108, 68, 5);
    } else {
      // Heavy Ordnance Tube / Launcher / Pod
      c.fillRect(-88, -134, 152, 44);
      c.strokeRect(-88, -134, 152, 44);
      c.fillStyle = stat.color;
      c.fillRect(-80, -122, 120, 10);
      c.fillStyle = stat.accent;
      c.beginPath();
      c.arc(-86, -112, 16, 0, Math.PI * 2);
      c.fill();
    }

    // Gloved First-Person Right Hand & Forearm
    c.fillStyle = glove;
    c.beginPath();
    if (typeof c.roundRect === "function") {
      c.roundRect(-14, -88, 52, 108, 14);
    } else {
      c.rect(-14, -88, 52, 108);
    }
    c.fill();
    c.strokeStyle = "rgba(148, 163, 184, 0.35)";
    c.lineWidth = 1.5;
    c.stroke();
    c.restore();
  }

  function drawCrosshairAndScope(c, w, h) {
    const x = state.mouseX;
    const y = state.mouseY;
    const stat = WEAPON_STATS[state.weaponId] || WEAPON_STATS.pistol;

    if (isScoped()) {
      const r = 104;
      c.save();
      c.beginPath();
      c.arc(x, y, r, 0, Math.PI * 2);
      c.clip();
      // Live 3x optical magnification centered on reticle
      c.translate(x, y);
      c.scale(3, 3);
      c.translate(-x, -y);
      drawSceneWorld(c, w, h);
      c.restore();

      c.save();
      c.strokeStyle = "#38bdf8";
      c.lineWidth = 3;
      c.beginPath();
      c.arc(x, y, r, 0, Math.PI * 2);
      c.stroke();
      c.strokeStyle = "rgba(56, 189, 248, 0.78)";
      c.lineWidth = 1.2;
      c.beginPath();
      c.moveTo(x - r, y); c.lineTo(x + r, y);
      c.moveTo(x, y - r); c.lineTo(x, y + r);
      c.stroke();
      c.fillStyle = "#bae6fd";
      c.font = "700 10px ui-monospace, monospace";
      c.textAlign = "center";
      c.fillText("3.0× OPTIC · 2× DEEP CRIT", x, y + r - 12);
      c.restore();
      return;
    }

    c.save();
    c.strokeStyle = stat.color;
    c.lineWidth = 2;
    const gap = 6 + state.recoil * 0.6;
    c.beginPath();
    c.moveTo(x - gap - 10, y); c.lineTo(x - gap, y);
    c.moveTo(x + gap, y); c.lineTo(x + gap + 10, y);
    c.moveTo(x, y - gap - 10); c.lineTo(x, y - gap);
    c.moveTo(x, y + gap); c.lineTo(x, y + gap + 10);
    c.stroke();
    c.fillStyle = "#f8fafc";
    c.beginPath();
    c.arc(x, y, 2, 0, Math.PI * 2);
    c.fill();
    c.restore();
  }

  let rafId = 0;
  let lastFrameMs = typeof performance !== "undefined" ? performance.now() : Date.now();

  function tick(nowMs) {
    const dt = Math.min(0.05, Math.max(0.001, (nowMs - lastFrameMs) / 1000));
    lastFrameMs = nowMs;
    state.time += dt;
    state.recoil = Math.max(0, state.recoil - dt * 52);
    state.muzzleFlash = Math.max(0, state.muzzleFlash - dt * 11);
    state.shake = Math.max(0, state.shake - dt * 36);
    if (state.bannerTimer > 0) state.bannerTimer = Math.max(0, state.bannerTimer - dt);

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
    for (const fl of state.floats) { fl.y -= 34 * dt; fl.life -= dt; }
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
    drawSceneWorld(ctx2d, w, h);
    if (!isScoped()) drawFirstPersonHandsAndWeapon(ctx2d, w, h);
    drawCrosshairAndScope(ctx2d, w, h);

    if (state.bannerTimer > 0 && state.bannerText) {
      ctx2d.save();
      ctx2d.globalAlpha = Math.min(1, state.bannerTimer * 1.4);
      ctx2d.fillStyle = "rgba(15, 23, 42, 0.84)";
      ctx2d.fillRect(w * 0.5 - 210, h - 62, 420, 30);
      ctx2d.strokeStyle = state.bannerColor;
      ctx2d.strokeRect(w * 0.5 - 210, h - 62, 420, 30);
      ctx2d.fillStyle = state.bannerColor;
      ctx2d.font = "700 12px system-ui, sans-serif";
      ctx2d.textAlign = "center";
      ctx2d.fillText(state.bannerText, w * 0.5, h - 43);
      ctx2d.restore();
    }
    ctx2d.restore();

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

    data = {
        "policy": snapshot.policy,
        "rank_title": snapshot.rank_title,
        "active_arcade_tier": snapshot.active_arcade_tier,
        "max_unlocked_tier": snapshot.max_unlocked_tier,
        "demotion_steps": snapshot.demotion_steps,
        "high_score": snapshot.high_score,
        "muted": bool(muted),
        "reduced_motion": bool(reduced_motion),
        "weapons": [w.model_dump(mode="json") for w in snapshot.playable_weapons],
        "locker_weapons": [w.model_dump(mode="json") for w in snapshot.locker_weapons],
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
    kpi_cols[2].metric("Calibration Checks Passed", str(snapshot.sentinels_passed))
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
    header_left, header_right = st_mod.columns([0.78, 0.22])
    header_left.title("🎮 Artifact Outbreak — Standalone Arcade")
    header_left.caption(f"Rater: **{display_name}** · Earn QC Coins & pass Calibration Checks in real QC to unlock stronger arcade weapons.")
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
    "ArcadeProgressionSnapshot",
    "ArcadeRoundCompletePayload",
    "STANDALONE_ARCADE_COMPONENT_NAME",
    "STANDALONE_ARCADE_CSS",
    "STANDALONE_ARCADE_HTML",
    "STANDALONE_ARCADE_JS",
    "build_arcade_progression_snapshot",
    "build_demotion_notice",
    "extract_arcade_round_payload",
    "get_standalone_arcade_component",
    "mount_standalone_arcade",
    "record_arcade_round_complete",
    "reset_standalone_arcade_component_cache",
    "return_to_qc",
    "show_arcade_page",
]
