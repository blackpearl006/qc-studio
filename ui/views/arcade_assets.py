"""Offline HTML, CSS, Three.js 3D brain range, and Canvas2D fallback FPS assets for Standalone Arcade.

Separates the browser presentation bundle (``ARCADE_HTML``, ``ARCADE_CSS``,
``ARCADE_JS``) from Python progression, state, and Streamlit wiring in
``views.arcade_page``. Renders real Three.js ``brain_atlas.glb`` + down-the-barrel
CS2/PUBG PBR weapons with Pointer-Lock & RMB ADS when WebGL2 is available,
falling back gracefully to Canvas 2D in headless/non-WebGL environments.
Audio synthesis automatically reuses ``gamification.audio_foley.SHARED_AUDIO_FOLEY_JS``
when available, falling back to a minimal silent no-op stub otherwise.
"""

from __future__ import annotations

import importlib

ARCADE_HTML = """\
<div class="qa-shell" tabindex="0" role="application" aria-label="Artifact Outbreak Standalone Arcade">
  <div class="qa-topbar">
    <div class="qa-top-left">
      <div class="qa-wave-pill"><span class="qa-wave-dot"></span><span data-role="wave-label">WAVE 1/5 — CORTICAL SWEEP</span></div>
      <span class="qa-mode-badge" data-role="renderer-badge" title="Active renderer">2D FALLBACK</span>
    </div>
    <div class="qa-stats-group">
      <div class="qa-stat"><span class="qa-stat-k">SCORE</span><strong data-role="score">0</strong></div>
      <div class="qa-stat"><span class="qa-stat-k">COMBO</span><strong data-role="combo">x1</strong></div>
      <div class="qa-stat"><span class="qa-stat-k">ACC</span><strong data-role="acc">100%</strong></div>
      <div class="qa-stat"><span class="qa-stat-k">BEST</span><strong data-role="best">0</strong></div>
    </div>
    <div class="qa-controls-group">
      <button type="button" class="qa-btn qa-btn-ghost" data-action="pointer-lock" title="Toggle FPS Pointer-Lock Mouse-Look (L key, ESC to unlock)">🎯 FPS Lock</button>
      <button type="button" class="qa-btn qa-btn-ghost" data-action="menu-toggle" title="Open Tactical Menu (Audio, Sensitivity, Arsenal Locker)">☰ MENU</button>
      <button type="button" class="qa-btn qa-btn-ghost" data-action="finish" title="End current run and save score">🏁 End Run</button>
    </div>
  </div>
  <div class="qa-stage" data-role="stage">
    <canvas class="qa-gl-canvas" data-role="gl-canvas"></canvas>
    <canvas class="qa-canvas"></canvas>
    <div class="qa-lock-hint" data-role="lock-hint">LMB: Fire · RMB: ADS/Scope · F: 3.5×/8× · 1–7: Arsenal · L: FPS Lock</div>
    <aside class="qa-menu-drawer" data-role="menu-drawer" hidden>
      <div class="qa-menu-head">
        <span>TACTICAL RANGE MENU</span>
        <button type="button" class="qa-menu-close" data-action="menu-close" aria-label="Close Menu">✕</button>
      </div>
      <div class="qa-menu-section">
        <div class="qa-menu-row">
          <span>Audio Foley (M)</span>
          <button type="button" class="qa-btn qa-btn-ghost" data-action="mute">🔊 SFX</button>
        </div>
        <div class="qa-menu-row">
          <span>Aim Sensitivity</span>
          <div class="qa-slider-wrap">
            <input type="range" min="0.3" max="2.5" step="0.1" value="1.0" data-role="sensitivity-slider" aria-label="Aim sensitivity" />
            <strong data-role="sensitivity-val">1.0×</strong>
          </div>
        </div>
        <div class="qa-menu-row" data-role="rifle-row">
          <span>Rifle Pattern (V)</span>
          <button type="button" class="qa-btn qa-btn-ghost" data-action="rifle-variant">🔫 M4A1-S Holo</button>
        </div>
        <div class="qa-menu-row">
          <span>AWP Scope Zoom (F)</span>
          <button type="button" class="qa-btn qa-btn-ghost" data-action="sniper-zoom">🔭 3.5×</button>
        </div>
        <div class="qa-menu-row">
          <span>FPS Mouse-Look</span>
          <button type="button" class="qa-btn qa-btn-ghost" data-action="menu-lock">🎯 Engage Lock</button>
        </div>
      </div>
      <div class="qa-menu-section">
        <div class="qa-menu-subhead">ARSENAL LOCKER</div>
        <div class="qa-menu-demotion" data-role="menu-demotion" hidden></div>
        <div class="qa-menu-locker" data-role="menu-locker"></div>
      </div>
      <div class="qa-menu-footer">
        <button type="button" class="qa-btn qa-btn-return" data-action="return-to-qc">⬅️ Return to QC</button>
      </div>
    </aside>
    <div class="qa-overlay qa-start-overlay" data-role="start-overlay">
      <div class="qa-card">
        <div class="qa-eyebrow">STANDALONE ARCADE · 3D BRAINNETOME FIRING RANGE</div>
        <h2 class="qa-title">ARTIFACT OUTBREAK</h2>
        <p class="qa-sub" data-role="start-loadout"></p>
        <div class="qa-wave-brief">
          <div><strong>Waves 1–3:</strong> Purge corrupted crimson/amber gyri &amp; deep subcortical nuclei on the real 3D brain atlas. Spare emerald healthy tissue! AWP 3.5×/8× X-Ray scope scores 2× crits.</div>
          <div><strong>Wave 4:</strong> Intercept 3D metallic orbiting Artifact Drones (Motion, Ringing, Aliasing, Susceptibility).</div>
          <div><strong>Wave 5 Boss:</strong> Survive <em>Catastrophic Scan Meltdown</em> — chip HP with small arms or obliterate chunks with earned Heavy Strikes!</div>
        </div>
        <div class="qa-key-strip">
          <span><kbd>LMB</kbd> Fire</span>
          <span><kbd>RMB</kbd> ADS / Scope</span>
          <span><kbd>F</kbd> 3.5×/8× Zoom</span>
          <span><kbd>1</kbd>–<kbd>7</kbd> Arsenal</span>
          <span><kbd>V</kbd> M4A1-S/AK-47</span>
          <span><kbd>L</kbd> FPS Lock</span>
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

ARCADE_CSS = """\
:host, .qa-shell {
  display: block;
  width: 100%;
  box-sizing: border-box;
  font-family: var(--st-font, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
  color: #e2e8f0;
}
.qa-shell {
  background: linear-gradient(180deg, #04070e 0%, #090f1d 100%);
  border: 1px solid rgba(56, 189, 248, 0.24);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 24px 58px rgba(2, 6, 23, 0.72);
  outline: none;
}
.qa-topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 12px;
  background: rgba(7, 11, 20, 0.96);
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}
.qa-top-left {
  display: flex;
  align-items: center;
  gap: 8px;
}
.qa-wave-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.10);
  border: 1px solid rgba(56, 189, 248, 0.34);
  padding: 4px 10px;
  border-radius: 999px;
  white-space: nowrap;
}
.qa-mode-badge {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #94a3b8;
  background: rgba(30, 41, 59, 0.85);
  border: 1px solid rgba(148, 163, 184, 0.24);
  padding: 3px 7px;
  border-radius: 6px;
  white-space: nowrap;
}
.qa-mode-badge.is-3d {
  color: #34d399;
  border-color: rgba(52, 211, 153, 0.42);
  background: rgba(6, 78, 59, 0.32);
}
.qa-wave-dot {
  width: 7px;
  height: 7px;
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
  line-height: 1.08;
}
.qa-stat-k {
  font-size: 9px;
  letter-spacing: 0.09em;
  color: #64748b;
}
.qa-stat strong {
  font-size: 14px;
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
  border: 1px solid rgba(148, 163, 184, 0.28);
  background: rgba(20, 29, 46, 0.90);
  color: #f8fafc;
  font-size: 11px;
  font-weight: 600;
  border-radius: 7px;
  padding: 5px 10px;
  cursor: pointer;
  white-space: nowrap;
  transition: transform 0.08s ease, background 0.14s ease, border-color 0.14s ease;
}
.qa-btn[hidden] {
  display: none;
}
.qa-btn:hover {
  background: rgba(38, 52, 76, 0.96);
  border-color: rgba(56, 189, 248, 0.72);
}
.qa-btn:active {
  transform: scale(0.97);
}
.qa-btn.is-locked-on {
  border-color: rgba(52, 211, 153, 0.7);
  background: rgba(6, 78, 59, 0.45);
  color: #a7f3d0;
}
.qa-btn-primary {
  background: linear-gradient(135deg, #0284c7 0%, #2563eb 100%);
  border-color: rgba(125, 211, 252, 0.75);
  padding: 11px 26px;
  font-size: 13px;
  letter-spacing: 0.06em;
  box-shadow: 0 8px 24px rgba(14, 165, 233, 0.36);
}
.qa-btn-primary:hover {
  background: linear-gradient(135deg, #0ea5e9 0%, #3b82f6 100%);
}
.qa-btn-return {
  width: 100%;
  background: rgba(15, 23, 42, 0.95);
  border-color: rgba(56, 189, 248, 0.42);
  color: #bae6fd;
  padding: 7px 12px;
}
.qa-stage {
  position: relative;
  width: 100%;
  height: 580px;
  background: radial-gradient(circle at 50% 42%, #0e172a 0%, #04070e 84%);
  user-select: none;
  -webkit-user-select: none;
  overflow: hidden;
}
.qa-gl-canvas {
  position: absolute;
  inset: 0;
  display: none;
  width: 100%;
  height: 100%;
  z-index: 1;
}
.qa-canvas {
  position: relative;
  display: block;
  width: 100%;
  height: 100%;
  cursor: crosshair;
  z-index: 2;
}
.qa-lock-hint {
  position: absolute;
  left: 12px;
  bottom: 10px;
  z-index: 4;
  font-size: 10px;
  letter-spacing: 0.04em;
  color: rgba(203, 213, 225, 0.82);
  background: rgba(5, 9, 18, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.22);
  border-radius: 6px;
  padding: 4px 9px;
  white-space: nowrap;
  max-width: calc(100% - 24px);
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
}
.qa-menu-drawer {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 288px;
  max-height: calc(100% - 20px);
  overflow-y: auto;
  z-index: 9;
  background: rgba(8, 13, 24, 0.96);
  border: 1px solid rgba(56, 189, 248, 0.36);
  border-radius: 10px;
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.72);
  backdrop-filter: blur(8px);
}
.qa-menu-drawer[hidden] {
  display: none;
}
.qa-menu-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 9px 12px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #7dd3fc;
}
.qa-menu-close {
  appearance: none;
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 13px;
  cursor: pointer;
  padding: 2px 6px;
}
.qa-menu-close:hover {
  color: #f8fafc;
}
.qa-menu-section {
  padding: 10px 12px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.14);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.qa-menu-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  color: #cbd5e1;
}
.qa-slider-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
}
.qa-slider-wrap input[type="range"] {
  width: 96px;
  accent-color: #38bdf8;
}
.qa-slider-wrap strong {
  font-size: 11px;
  min-width: 30px;
  text-align: right;
  color: #7dd3fc;
}
.qa-menu-subhead {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.09em;
  color: #94a3b8;
}
.qa-menu-demotion {
  font-size: 10px;
  line-height: 1.35;
  color: #fde68a;
  background: rgba(120, 53, 15, 0.34);
  border: 1px solid rgba(245, 158, 11, 0.45);
  border-radius: 6px;
  padding: 6px 8px;
}
.qa-menu-demotion[hidden] {
  display: none;
}
.qa-menu-locker {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.qa-locker-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 4px 7px;
  border-radius: 6px;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.14);
  font-size: 10px;
}
.qa-locker-item.is-ready {
  border-color: rgba(52, 211, 153, 0.32);
}
.qa-locker-item.is-grounded {
  border-color: rgba(245, 158, 11, 0.4);
  color: #fcd34d;
}
.qa-locker-item.is-locked {
  opacity: 0.62;
}
.qa-menu-footer {
  padding: 10px 12px;
}
.qa-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(4, 7, 14, 0.78);
  backdrop-filter: blur(6px);
  padding: 16px;
  z-index: 7;
}
.qa-overlay[hidden] {
  display: none;
}
.qa-card {
  max-width: 620px;
  width: 100%;
  text-align: center;
  background: rgba(11, 18, 32, 0.96);
  border: 1px solid rgba(56, 189, 248, 0.34);
  border-radius: 12px;
  padding: 20px 24px;
  box-shadow: 0 22px 54px rgba(0, 0, 0, 0.68);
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
  letter-spacing: 0.05em;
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
  padding: 8px 10px;
  background: rgba(6, 10, 18, 0.98);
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
  padding: 6px 8px;
  border-radius: 7px;
  border: 1px solid rgba(148, 163, 184, 0.20);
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
  opacity: 0.52;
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

# Shared constants, anatomical sulci splines, and Canvas2D drawing helpers.
_ARCADE_PREAMBLE_JS = """\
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
    rifle: "M4A1-S / AK-47",
    sniper: "AWP Sniper",
    bazooka: "RPG-7 Bazooka",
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
"""

# Minimal silent no-op fallback used only when gamification.audio_foley is absent.
_FALLBACK_ARCADE_FOLEY_JS = """\
function createFoleyEngine(initialMuted) {
  let muted = Boolean(initialMuted);
  const noop = () => {};
  return {
    isMuted: () => muted,
    setMuted(val) { muted = Boolean(val); },
    playWeapon: noop, playHit: noop, playPenalty: noop,
    playLocked: noop, playScope: noop, playWaveClear: noop, close: noop,
  };
}
"""

# Interactive 5-wave Canvas2D FPS runtime with 7-tier 3D-perspective first-person
# viewmodels (standard and non_violent policies), optical 3x Sniper scope,
# shaded sulcal cortical lobes & glowing subcortical nuclei, tactile combat juice,
# artifact drone swarm, and dramatic heavy strike VFX.
_ARCADE_RUNTIME_JS = """\
function resolveArcadeFoley(initialMuted, nonViolent) {
  let base = null;
  if (typeof createFoleyEngine === "function") {
    base = createFoleyEngine(Boolean(initialMuted));
  } else if (typeof createFoleySynth === "function") {
    base = createFoleySynth(Boolean(initialMuted));
  }
  let muted = Boolean(initialMuted);
  if (base && typeof base.setMuted === "function") base.setMuted(muted);
  const callCue = (cue) => {
    if (base && typeof base.play === "function") base.play(cue, Boolean(nonViolent));
  };
  return {
    isMuted: () => (base && typeof base.isMuted === "function" ? Boolean(base.isMuted()) : muted),
    setMuted(val) {
      muted = Boolean(val);
      if (base && typeof base.setMuted === "function") base.setMuted(muted);
    },
    playWeapon(id) {
      if (base && typeof base.playWeapon === "function") base.playWeapon(id, Boolean(nonViolent));
      else callCue(id);
    },
    playHit(isCrit) {
      if (base && typeof base.playHit === "function") base.playHit(Boolean(isCrit));
      else callCue(isCrit ? "sentinelPass" : "scope");
    },
    playPenalty() {
      if (base && typeof base.playPenalty === "function") base.playPenalty();
      else callCue("sentinelMiss");
    },
    playLocked() {
      if (base && typeof base.playLocked === "function") base.playLocked();
      else callCue("walkieStop");
    },
    playScope(on) {
      if (base && typeof base.playScope === "function") base.playScope(Boolean(on));
      else callCue("scope");
    },
    playWaveClear() {
      if (base && typeof base.playWaveClear === "function") base.playWaveClear();
      else callCue("allClear");
    },
    close() {
      if (base && typeof base.close === "function") base.close();
      else if (base && typeof base.destroy === "function") base.destroy();
    },
  };
}

function makeRoundId() {
  return `arc_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

function resolveStaticAssetUrl(path) {
  if (!path) return "";
  try {
    if (typeof window !== "undefined" && window.location && window.location.origin && window.location.origin !== "null") {
      return new URL(path, window.location.origin).href;
    }
  } catch (_err) {
    // Fallback to raw relative path.
  }
  return String(path);
}

function canBootThreeWebGL(glCanvas, assetUrls) {
  if (!glCanvas || !assetUrls || !assetUrls.three_js || !assetUrls.gltf_loader_js || !assetUrls.brain_atlas_glb) return false;
  if (typeof window === "undefined" || typeof document === "undefined") return false;
  if (typeof window.WebGL2RenderingContext !== "function") return false;
  if (!window.location || !window.location.origin || window.location.origin === "null") return false;
  return true;
}

function createThreeArcadeEngine(opts) {
  const { glCanvas, state, payload, nv, reducedMotion, onReady, onFallback } = opts;
  const assetUrls = payload.asset_urls || {};
  const orientation = payload.atlas_orientation || {};
  const subcorticalSet = new Set(Array.isArray(payload.subcortical_rois) ? payload.subcortical_rois : []);

  let THREE = null;
  let renderer = null;
  let sceneWorld = null;
  let cameraWorld = null;
  let sceneVM = null;
  let cameraVM = null;
  let envRenderTarget = null;
  let raycaster = null;
  let weaponPivot = null;
  let weaponModels = {};
  let muzzleLight = null;
  let brainRig = null;
  let brainInner = null;
  let placeholderBrain = null;
  let pedestalRingA = null;
  let pedestalRingB = null;
  let droneGroup = null;
  let bossGroup = null;
  let bossCoreMesh = null;
  let bossRingMesh = null;
  let fxGroup = null;
  const roiMeshes = new Map();
  const roiToTargetId = new Map();
  const targetToRois = new Map();
  const droneMeshesById = new Map();
  const bossNodeMeshesById = new Map();
  const fxList = [];
  const sparkList = [];
  const casing3dList = [];

  let active = false;
  let glbLoaded = false;
  let disposed = false;
  let contextLostHandler = null;
  let lastAspect = 16 / 9;
  let swayX = 0;
  let swayY = 0;

  const BRAIN_NORM_RADIUS = 1.90;
  const BRAIN_REST_Y = 0.22;

  const WEAPON_POSES = {
    pistol:     { hipPos: [0.212, -0.114, -0.55], hipRot: [0.036, 0.112, -0.020], adsPos: [0.0, -0.056, -0.31], adsRot: [0.0, 0.0, 0.0], adsFov: 48, muzzle: [0, 0.026, -0.37], eject: [0.036, 0.034, -0.04] },
    rifle_m15:  { hipPos: [0.242, -0.124, -0.60], hipRot: [0.028, 0.095, -0.015], adsPos: [0.0, -0.080, -0.26], adsRot: [0.0, 0.0, 0.0], adsFov: 41, muzzle: [0, 0.012, -0.66], eject: [0.046, 0.020, -0.04] },
    rifle_ak47: { hipPos: [0.242, -0.126, -0.60], hipRot: [0.028, 0.095, -0.015], adsPos: [0.0, -0.055, -0.28], adsRot: [0.0, 0.0, 0.0], adsFov: 44, muzzle: [0, 0.008, -0.67], eject: [0.046, 0.024, -0.04] },
    sniper:     { hipPos: [0.252, -0.124, -0.62], hipRot: [0.020, 0.088, -0.010], adsPos: [0.0, -0.084, -0.24], adsRot: [0.0, 0.0, 0.0], adsFov: 16, muzzle: [0, 0.028, -0.78], eject: [0.050, 0.028, 0.02] },
    bazooka:    { hipPos: [0.260, -0.128, -0.55], hipRot: [0.022, 0.080,  0.000], adsPos: [0.05, -0.105, -0.35], adsRot: [0.0, 0.0, 0.0], adsFov: 47, muzzle: [0, 0.020, -0.72], eject: [0.0, 0.0, 0.0] },
    tank:       { hipPos: [0.260, -0.136, -0.58], hipRot: [0.022, 0.075,  0.000], adsPos: [0.05, -0.125, -0.38], adsRot: [0.0, 0.0, 0.0], adsFov: 46, muzzle: [0, 0.020, -0.70], eject: [0.0, 0.0, 0.0] },
    torpedo:    { hipPos: [0.228, -0.128, -0.53], hipRot: [0.028, 0.090,  0.000], adsPos: [0.0, -0.090, -0.34], adsRot: [0.0, 0.0, 0.0], adsFov: 46, muzzle: [0, 0.018, -0.44], eject: [0.0, 0.0, 0.0] },
    f35:        { hipPos: [0.208, -0.124, -0.51], hipRot: [0.028, 0.090,  0.000], adsPos: [0.0, -0.065, -0.31], adsRot: [0.0, 0.0, 0.0], adsFov: 46, muzzle: [0.03, 0.016, -0.28], eject: [0.0, 0.0, 0.0] },
  };

  function activeWeaponKey() {
    if (state.weaponId === "rifle") return state.rifleVariant === "ak47" && !nv ? "rifle_ak47" : "rifle_m15";
    return state.weaponId;
  }

  function isScoped() {
    return state.weaponId === "sniper" && (state.rmbDown || state.shiftDown);
  }

  function makeMat(hex, optsMat = {}) {
    return new THREE.MeshStandardMaterial({
      color: hex,
      metalness: optsMat.metalness ?? 0.65,
      roughness: optsMat.roughness ?? 0.34,
      emissive: optsMat.emissive ?? 0x000000,
      emissiveIntensity: optsMat.emissiveIntensity ?? 0.0,
      envMapIntensity: optsMat.envMapIntensity ?? 1.15,
      transparent: Boolean(optsMat.transparent),
      opacity: optsMat.opacity ?? 1.0,
      side: optsMat.doubleSide ? THREE.DoubleSide : THREE.FrontSide,
    });
  }

  function addBox(parent, w, h, d, x, y, z, mat) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.set(x, y, z);
    parent.add(m);
    return m;
  }

  function addCyl(parent, rt, rb, len, segs, x, y, z, rx, ry, rz, mat) {
    const m = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, len, segs), mat);
    m.position.set(x, y, z);
    m.rotation.set(rx, ry, rz);
    parent.add(m);
    return m;
  }

  function createStudioEnvironment() {
    if (!THREE || typeof THREE.PMREMGenerator !== "function") return null;
    if (!renderer || typeof renderer.getRenderTarget !== "function" || typeof renderer.setRenderTarget !== "function") {
      return null;
    }
    try {
      const envScene = new THREE.Scene();
      envScene.background = new THREE.Color(0x182336);
      const addPanel = (w, h, d, x, y, z, hex) => {
        const panel = new THREE.Mesh(
          new THREE.BoxGeometry(w, h, d),
          new THREE.MeshBasicMaterial({ color: hex }),
        );
        panel.position.set(x, y, z);
        envScene.add(panel);
      };
      // Overhead fluorescent tactical softboxes
      addPanel(7.0, 0.14, 1.8, 0, 4.2, -1.6, 0xf8fbff);
      addPanel(5.8, 0.14, 1.5, 0, 4.2, 2.2, 0xeef6ff);
      addPanel(4.8, 0.14, 1.4, 0, 4.2, -5.2, 0xdbeafe);
      // Warm tungsten key bounce panels (front-right)
      addPanel(0.18, 3.8, 5.6, 4.8, 1.6, 1.8, 0xffdfb0);
      addPanel(3.8, 2.4, 0.18, 2.2, 1.8, 4.6, 0xffe8c8);
      // Cool cyan rim bounce panels (rear-left)
      addPanel(0.18, 3.8, 5.8, -4.8, 1.5, -1.8, 0x4cc9ff);
      addPanel(4.4, 2.6, 0.18, -2.0, 1.2, -5.4, 0x38bdf8);
      // Soft slate floor & rear fill so gun undersides never crush to black
      addPanel(11.0, 0.18, 11.0, 0, -3.4, 0, 0x2c3c56);
      addPanel(4.6, 2.6, 0.18, -1.8, 0.9, 4.8, 0x566c8a);

      const pmrem = new THREE.PMREMGenerator(renderer);
      if (typeof pmrem.compileEquirectangularShader === "function") {
        pmrem.compileEquirectangularShader();
      }
      const rt = pmrem.fromScene(envScene, 0.04);
      pmrem.dispose();
      envScene.traverse((obj) => {
        if (obj.geometry && typeof obj.geometry.dispose === "function") obj.geometry.dispose();
        if (obj.material && typeof obj.material.dispose === "function") obj.material.dispose();
      });
      return rt;
    } catch (_err) {
      return null;
    }
  }

  function buildRangeEnvironment() {
    sceneWorld.background = new THREE.Color(0x05080f);
    sceneWorld.fog = new THREE.FogExp2(0x05080f, 0.036);

    // Cinematic Nolan/CS2 4-point specimen & tactical bay lighting
    sceneWorld.add(new THREE.HemisphereLight(0xe6f0ff, 0x1d2739, 0.95));

    const specimenSpot = new THREE.SpotLight(0xfff4e2, 42, 18, Math.PI * 0.34, 0.56, 1.35);
    specimenSpot.position.set(0.0, 3.6, -1.4);
    specimenSpot.target.position.set(0.0, BRAIN_REST_Y, -3.35);
    sceneWorld.add(specimenSpot);
    sceneWorld.add(specimenSpot.target);

    const keyLight = new THREE.DirectionalLight(0xfff2e0, 1.78);
    keyLight.position.set(3.4, 4.6, 3.8);
    sceneWorld.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x5ec8ff, 1.32);
    rimLight.position.set(-4.2, 2.5, -5.8);
    sceneWorld.add(rimLight);

    const underFill = new THREE.DirectionalLight(0xf6be78, 0.48);
    underFill.position.set(3.6, -1.1, -1.2);
    sceneWorld.add(underFill);

    // Floor slab + tactical lane grid
    const floorMat = makeMat(0x0d1422, { metalness: 0.28, roughness: 0.78 });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(18, 22), floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(0, -1.62, -4.5);
    sceneWorld.add(floor);

    const grid = new THREE.GridHelper(18, 24, 0x1e3a5f, 0x101c30);
    grid.position.set(0, -1.61, -4.5);
    sceneWorld.add(grid);

    // Glowing range distance strips (5m, 10m, 15m)
    const stripMat = makeMat(0x38bdf8, { metalness: 0.2, roughness: 0.3, emissive: 0x0284c7, emissiveIntensity: 0.85 });
    for (const rz of [-1.2, -3.35, -6.2]) {
      addBox(sceneWorld, 5.8, 0.015, 0.04, 0, -1.60, rz, stripMat);
    }

    // Backstop ballistic steel wall + side firing bay walls
    const wallMat = makeMat(0x0f1829, { metalness: 0.52, roughness: 0.54 });
    const trimMat = makeMat(0x283548, { metalness: 0.74, roughness: 0.32 });
    const cyanLed = makeMat(0x38bdf8, { metalness: 0.1, roughness: 0.2, emissive: 0x38bdf8, emissiveIntensity: 1.25 });
    const amberLed = makeMat(0xf59e0b, { metalness: 0.1, roughness: 0.2, emissive: 0xf59e0b, emissiveIntensity: 0.9 });

    addBox(sceneWorld, 14.0, 6.2, 0.35, 0, 1.3, -9.2, wallMat);
    addBox(sceneWorld, 0.35, 6.2, 16.0, -5.6, 1.3, -3.2, wallMat);
    addBox(sceneWorld, 0.35, 6.2, 16.0, 5.6, 1.3, -3.2, wallMat);
    // Overhead industrial steel trusses
    for (const tz of [-1.0, -3.6, -6.4]) {
      addBox(sceneWorld, 11.4, 0.22, 0.24, 0, 3.65, tz, trimMat);
      addBox(sceneWorld, 3.2, 0.05, 0.08, 0, 3.52, tz, cyanLed);
    }
    // Side vertical range pillars with LED strips
    for (const sx of [-5.35, 5.35]) {
      for (const sz of [-1.6, -4.4, -7.2]) {
        addBox(sceneWorld, 0.26, 5.2, 0.28, sx, 1.0, sz, trimMat);
        addBox(sceneWorld, 0.05, 3.2, 0.05, sx * 0.96, 1.0, sz + 0.14, sz === -4.4 ? amberLed : cyanLed);
      }
    }
    // Foreground armored shooting bench rail
    addBox(sceneWorld, 7.2, 0.16, 0.72, 0, -1.16, 1.15, trimMat);
    addBox(sceneWorld, 7.2, 0.025, 0.04, 0, -1.07, 0.82, cyanLed);

    // Central anodized neuro-specimen pedestal + counter-rotating holo rings (spaced cleanly below enlarged hero brain)
    const pedBase = addCyl(sceneWorld, 1.34, 1.58, 0.26, 32, 0, -1.49, -3.35, 0, 0, 0, trimMat);
    pedBase.receiveShadow = true;
    pedestalRingA = new THREE.Mesh(
      new THREE.TorusGeometry(1.46, 0.022, 12, 64),
      makeMat(0x38bdf8, { metalness: 0.2, roughness: 0.2, emissive: 0x0ea5e9, emissiveIntensity: 1.4 }),
    );
    pedestalRingA.rotation.x = Math.PI / 2;
    pedestalRingA.position.set(0, -1.32, -3.35);
    sceneWorld.add(pedestalRingA);

    pedestalRingB = new THREE.Mesh(
      new THREE.TorusGeometry(1.14, 0.014, 10, 48),
      makeMat(0x22d3ee, { metalness: 0.2, roughness: 0.2, emissive: 0x06b6d4, emissiveIntensity: 0.95 }),
    );
    pedestalRingB.rotation.x = Math.PI / 2;
    pedestalRingB.position.set(0, -1.28, -3.35);
    sceneWorld.add(pedestalRingB);

    // Specimen brain rig + immediate lightweight fallback geometry while GLB streams
    brainRig = new THREE.Group();
    brainRig.position.set(0, BRAIN_REST_Y, -3.35);
    sceneWorld.add(brainRig);

    brainInner = new THREE.Group();
    brainRig.add(brainInner);

    placeholderBrain = new THREE.Group();
    const phMat = makeMat(0xc9b5a6, { metalness: 0.06, roughness: 0.50, transparent: true, opacity: 0.78 });
    const phL = new THREE.Mesh(new THREE.SphereGeometry(0.92, 24, 20), phMat);
    phL.scale.set(0.84, 0.92, 1.18);
    phL.position.x = -0.43;
    const phR = new THREE.Mesh(new THREE.SphereGeometry(0.92, 24, 20), phMat.clone());
    phR.scale.set(0.84, 0.92, 1.18);
    phR.position.x = 0.43;
    placeholderBrain.add(phL, phR);
    brainRig.add(placeholderBrain);

    droneGroup = new THREE.Group();
    sceneWorld.add(droneGroup);

    bossGroup = new THREE.Group();
    bossGroup.visible = false;
    sceneWorld.add(bossGroup);

    // Exposed glowing cyan neural boss core inside Wave 5 boss
    bossCoreMesh = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.32, 2),
      makeMat(0x38bdf8, { metalness: 0.25, roughness: 0.18, emissive: 0x0ea5e9, emissiveIntensity: 2.0 }),
    );
    bossCoreMesh.userData.bossCore = true;
    bossGroup.add(bossCoreMesh);

    bossRingMesh = new THREE.Mesh(
      new THREE.TorusGeometry(0.56, 0.025, 10, 48),
      makeMat(0xf43f5e, { metalness: 0.4, roughness: 0.25, emissive: 0xf43f5e, emissiveIntensity: 1.5 }),
    );
    bossGroup.add(bossRingMesh);

    fxGroup = new THREE.Group();
    sceneWorld.add(fxGroup);
  }

  function buildWeaponModels3D() {
    // Strong 3-point + frontal fill studio lighting dedicated to sceneVM foreground weapons
    sceneVM.add(new THREE.HemisphereLight(0xf1f6ff, 0x2b394e, 1.38));
    const vmKey = new THREE.DirectionalLight(0xfff1dc, 2.25);
    vmKey.position.set(1.6, 2.2, 2.1);
    sceneVM.add(vmKey);
    const vmRim = new THREE.DirectionalLight(0x7dd3fc, 1.55);
    vmRim.position.set(-2.1, 1.3, -1.5);
    sceneVM.add(vmRim);
    const vmFrontFill = new THREE.DirectionalLight(0xdbe7f5, 0.92);
    vmFrontFill.position.set(-0.35, 0.55, 2.4);
    sceneVM.add(vmFrontFill);

    weaponPivot = new THREE.Group();
    sceneVM.add(weaponPivot);

    muzzleLight = new THREE.PointLight(0xffd27d, 0, 4.5);
    muzzleLight.position.set(0, 0.06, -0.72);
    weaponPivot.add(muzzleLight);

    // Upgraded AAA PBR materials (readable brushed gunmetal, machined steel, polymer, walnut, tactical gloves)
    const gunmetal = makeMat(0x465160, { metalness: 0.72, roughness: 0.28, envMapIntensity: 1.35 });
    const machinedSteel = makeMat(0x94a3b8, { metalness: 0.84, roughness: 0.22, envMapIntensity: 1.45 });
    const darkSteel = makeMat(0x333f50, { metalness: 0.68, roughness: 0.34, envMapIntensity: 1.25 });
    const polymer = makeMat(0x2d3644, { metalness: 0.14, roughness: 0.60, envMapIntensity: 0.95 });
    const walnut = makeMat(0x8a4f26, { metalness: 0.06, roughness: 0.48, envMapIntensity: 0.85 });
    const olive = makeMat(0x475c48, { metalness: 0.18, roughness: 0.54, envMapIntensity: 0.95 });
    const warheadMat = makeMat(0xb91c1c, { metalness: 0.42, roughness: 0.34, envMapIntensity: 1.15 });
    const sleeveMat = makeMat(nv ? 0x264060 : 0x2b3342, { metalness: 0.08, roughness: 0.78, envMapIntensity: 0.85 });
    const cuffStrapMat = makeMat(nv ? 0x38bdf8 : 0xa38056, { metalness: 0.16, roughness: 0.54, envMapIntensity: 1.05 });
    const gloveMat = makeMat(nv ? 0x355880 : 0x46505e, { metalness: 0.10, roughness: 0.64, envMapIntensity: 1.08 });
    const fingerPadMat = makeMat(nv ? 0x4f7ca8 : 0x5d6777, { metalness: 0.12, roughness: 0.56, envMapIntensity: 1.12 });
    const knuckleMat = makeMat(nv ? 0x7dd3fc : 0x94a3b8, { metalness: 0.48, roughness: 0.30, envMapIntensity: 1.38 });
    const nvChassis = makeMat(0xdbe4f0, { metalness: 0.46, roughness: 0.25, envMapIntensity: 1.3 });
    const tritium = makeMat(0x4ade80, { metalness: 0.1, roughness: 0.2, emissive: 0x22c55e, emissiveIntensity: 2.2 });
    const holoRed = makeMat(0xff3b47, { metalness: 0.1, roughness: 0.2, emissive: 0xef4444, emissiveIntensity: 2.5, doubleSide: true });
    const cyanGlow = makeMat(0x38bdf8, { metalness: 0.15, roughness: 0.2, emissive: 0x38bdf8, emissiveIntensity: 2.1, doubleSide: true });
    const amberGlow = makeMat(0xfbbf24, { metalness: 0.15, roughness: 0.2, emissive: 0xf59e0b, emissiveIntensity: 2.1 });
    const purpleGlow = makeMat(0xc084fc, { metalness: 0.2, roughness: 0.2, emissive: 0xa855f7, emissiveIntensity: 2.2 });
    const opticGlass = makeMat(0x38bdf8, { metalness: 0.12, roughness: 0.08, transparent: true, opacity: 0.22, doubleSide: true });

    function addKnucklePods(parent, coords) {
      const podGeo = new THREE.SphereGeometry(0.0085, 8, 6);
      for (const [kx, ky, kz] of coords) {
        const pod = new THREE.Mesh(podGeo, knuckleMat);
        pod.position.set(kx, ky, kz);
        pod.scale.set(1.05, 0.82, 1.15);
        parent.add(pod);
      }
    }

    function buildGlovedHand(side, style = "rifle_right") {
      const g = new THREE.Group();
      g.userData.isGlovedHand = true;
      g.userData.handSide = side;
      g.userData.handStyle = style;

      if (style === "pistol_left") {
        // CS2/PUBG two-hand thumbs-forward support grip cupping left/front of pistol grip
        addCyl(g, 0.030, 0.039, 0.28, 12, -0.048, -0.056, 0.152, Math.PI / 2 + 0.34, 0, 0.36, sleeveMat);
        addCyl(g, 0.033, 0.034, 0.028, 12, -0.025, -0.019, 0.056, Math.PI / 2 + 0.30, 0, 0.30, cuffStrapMat);
        addBox(g, 0.016, 0.014, 0.020, -0.032, -0.002, 0.052, knuckleMat);
        // Sculpted outer-left palm + armored knuckle plate facing camera
        const palm = addBox(g, 0.026, 0.058, 0.072, -0.016, -0.006, 0.004, gloveMat);
        palm.rotation.x = -0.18;
        const guard = addBox(g, 0.014, 0.052, 0.022, -0.028, -0.008, -0.024, knuckleMat);
        guard.rotation.x = -0.18;
        addKnucklePods(g, [
          [-0.033, 0.011, -0.026],
          [-0.034, -0.004, -0.024],
          [-0.034, -0.019, -0.021],
          [-0.033, -0.033, -0.018],
        ]);
        // 4 overlapping articulated support fingers wrapping front of grip
        for (let f = 0; f < 4; f += 1) {
          addBox(g, 0.048, 0.013, 0.019, -0.002, 0.010 - f * 0.016, -0.038 + f * 0.002, fingerPadMat);
        }
        // Iconic thumbs-forward tactical left thumb resting along left frame below slide
        const lThumb = addBox(g, 0.016, 0.016, 0.056, -0.020, 0.028, -0.030, fingerPadMat);
        lThumb.rotation.x = -0.06;
        addBox(g, 0.014, 0.011, 0.014, -0.020, 0.030, -0.054, knuckleMat);
        return g;
      }

      if (style === "forend_left") {
        // Tactical C-clamp / forend support hand cradling rifle, AWP, or RPG-7 handguard
        addCyl(g, 0.030, 0.039, 0.30, 12, -0.060, -0.068, 0.148, Math.PI / 2 + 0.42, 0, 0.38, sleeveMat);
        addCyl(g, 0.033, 0.034, 0.028, 12, -0.028, -0.024, 0.054, Math.PI / 2 + 0.36, 0, 0.32, cuffStrapMat);
        addBox(g, 0.018, 0.013, 0.020, -0.035, -0.008, 0.048, knuckleMat);
        // Cupped palm under handguard + outer-left metacarpal shell & carbon knuckles
        addBox(g, 0.062, 0.024, 0.084, -0.004, -0.020, 0.0, gloveMat);
        addBox(g, 0.018, 0.042, 0.074, -0.034, -0.004, 0.002, gloveMat);
        addBox(g, 0.012, 0.020, 0.056, -0.042, 0.002, -0.004, knuckleMat);
        addKnucklePods(g, [
          [-0.044, 0.004, -0.024],
          [-0.045, 0.004, -0.008],
          [-0.045, 0.002, 0.008],
          [-0.044, -0.001, 0.023],
        ]);
        // 4 curled fingers hugging right side of forend
        for (let f = 0; f < 4; f += 1) {
          addBox(g, 0.016, 0.034, 0.015, 0.028, 0.002, -0.026 + f * 0.017, fingerPadMat);
        }
        // High tactical thumb riding along left flank of handguard (stays clear below optic/iron rail)
        const fThumb = addBox(g, 0.016, 0.016, 0.054, -0.032, 0.020, -0.012, fingerPadMat);
        fThumb.rotation.y = -0.14;
        fThumb.rotation.x = -0.08;
        return g;
      }

      if (style === "side_grip") {
        // Ergonomic side-console tactical grip (Tank yoke, Torpedo & F-35 designators)
        addCyl(g, 0.029, 0.038, 0.27, 12, side * 0.036, -0.054, 0.148, Math.PI / 2 + 0.34, 0, -side * 0.26, sleeveMat);
        addCyl(g, 0.032, 0.033, 0.026, 12, side * 0.018, -0.018, 0.054, Math.PI / 2 + 0.28, 0, -side * 0.20, cuffStrapMat);
        addBox(g, 0.016, 0.013, 0.018, side * 0.024, -0.003, 0.050, knuckleMat);
        addBox(g, 0.046, 0.052, 0.072, side * 0.008, -0.004, 0.002, gloveMat);
        addBox(g, 0.014, 0.044, 0.046, side * 0.030, 0.002, -0.008, knuckleMat);
        addKnucklePods(g, [
          [side * 0.034, 0.012, -0.024],
          [side * 0.035, -0.002, -0.022],
          [side * 0.035, -0.016, -0.019],
          [side * 0.034, -0.029, -0.016],
        ]);
        for (let f = 0; f < 3; f += 1) {
          addBox(g, 0.034, 0.014, 0.018, -side * 0.010, 0.006 - f * 0.017, -0.034, fingerPadMat);
        }
        const sThumb = addBox(g, 0.017, 0.016, 0.048, -side * 0.014, 0.024, -0.012, fingerPadMat);
        sThumb.rotation.x = -0.14;
        return g;
      }

      // Default: "pistol_right" / "rifle_right" firing hand wrapping pistol grip + trigger guard
      addCyl(g, 0.030, 0.039, 0.27, 12, 0.024, -0.050, 0.155, Math.PI / 2 + 0.32, 0, -0.20, sleeveMat);
      addCyl(g, 0.033, 0.034, 0.028, 12, 0.014, -0.016, 0.056, Math.PI / 2 + 0.26, 0, -0.16, cuffStrapMat);
      addBox(g, 0.018, 0.013, 0.020, 0.016, 0.002, 0.052, knuckleMat);
      // Sculpted back-of-hand & armored knuckle bridge
      const rPalm = addBox(g, 0.052, 0.050, 0.072, 0.010, -0.004, 0.006, gloveMat);
      rPalm.rotation.x = -0.18;
      const rGuard = addBox(g, 0.056, 0.016, 0.026, 0.012, 0.016, -0.018, knuckleMat);
      rGuard.rotation.x = -0.18;
      addKnucklePods(g, [
        [0.034, 0.014, -0.024],
        [0.036, 0.000, -0.022],
        [0.036, -0.015, -0.019],
        [0.034, -0.029, -0.016],
      ]);
      // Middle, ring, pinky fingers wrapped snugly across front of grip
      for (let f = 0; f < 3; f += 1) {
        addBox(g, 0.044, 0.014, 0.020, -0.005, -0.008 - f * 0.017, -0.030, fingerPadMat);
      }
      // Extended index finger resting cleanly along trigger guard / trigger
      const triggerFinger = addBox(g, 0.014, 0.014, 0.050, 0.024, 0.012, -0.042, fingerPadMat);
      triggerFinger.rotation.y = 0.14;
      // High firing thumb wrapping over backstrap onto left side of grip (visible to camera!)
      const rThumbBase = addBox(g, 0.020, 0.018, 0.036, -0.016, 0.022, 0.012, gloveMat);
      rThumbBase.rotation.y = -0.22;
      const rThumbTip = addBox(g, 0.016, 0.016, 0.036, -0.022, 0.024, -0.016, fingerPadMat);
      rThumbTip.rotation.x = -0.10;
      return g;
    }

    function buildMuzzleFlash(poseKey) {
      const pose = WEAPON_POSES[poseKey] || WEAPON_POSES.pistol;
      const flash = new THREE.Group();
      const outerMat = new THREE.MeshBasicMaterial({ color: nv ? 0x38bdf8 : 0xf97316, transparent: true, opacity: 0.82, side: THREE.DoubleSide });
      const coreMat = new THREE.MeshBasicMaterial({ color: nv ? 0xbae6fd : 0xfff3b0, transparent: true, opacity: 0.94, side: THREE.DoubleSide });
      for (let a = 0; a < 3; a += 1) {
        const pl = new THREE.Mesh(new THREE.PlaneGeometry(0.15, 0.052), a === 0 ? coreMat : outerMat);
        pl.rotation.z = (a * Math.PI) / 3;
        flash.add(pl);
      }
      const cone = new THREE.Mesh(new THREE.ConeGeometry(0.044, 0.20, 8), outerMat);
      cone.rotation.x = -Math.PI / 2;
      cone.position.z = -0.09;
      flash.add(cone);
      flash.position.set(pose.muzzle[0], pose.muzzle[1], pose.muzzle[2]);
      flash.visible = false;
      return flash;
    }

    // Tier 0: Tactical USP-S Pistol (brushed gunmetal slide, machined steel bevel/barrel, polymer frame, dual gloved hands)
    const pistol = new THREE.Group();
    if (nv) {
      addCyl(pistol, 0.022, 0.028, 0.30, 16, 0, 0.022, -0.14, Math.PI / 2, 0, 0, nvChassis);
      addCyl(pistol, 0.025, 0.025, 0.04, 16, 0, 0.022, -0.05, Math.PI / 2, 0, 0, machinedSteel);
      addCyl(pistol, 0.017, 0.017, 0.05, 16, 0, 0.022, -0.31, Math.PI / 2, 0, 0, amberGlow);
      addBox(pistol, 0.046, 0.054, 0.15, 0, -0.010, -0.01, polymer);
      const nvGrip = addBox(pistol, 0.038, 0.108, 0.058, 0, -0.068, 0.050, polymer);
      nvGrip.rotation.x = -0.22;
    } else {
      // Polymer lower frame, trigger guard & angled tactical grip
      addBox(pistol, 0.042, 0.032, 0.24, 0, -0.008, -0.04, polymer);
      addBox(pistol, 0.044, 0.008, 0.12, 0, -0.022, -0.11, machinedSteel); // under-barrel Picatinny rail
      addBox(pistol, 0.012, 0.032, 0.044, 0, -0.036, -0.005, polymer);
      const pGrip = addBox(pistol, 0.038, 0.112, 0.060, 0, -0.072, 0.052, polymer);
      pGrip.rotation.x = -0.22;

      // Reciprocating brushed gunmetal slide + machined steel top ridge, ejection port & serrations
      const slideGroup = new THREE.Group();
      pistol.add(slideGroup);
      pistol.userData.slideGroup = slideGroup;
      addBox(slideGroup, 0.046, 0.040, 0.25, 0, 0.026, -0.042, gunmetal);
      addBox(slideGroup, 0.034, 0.007, 0.245, 0, 0.047, -0.042, machinedSteel);
      addBox(slideGroup, 0.048, 0.014, 0.048, 0.004, 0.034, -0.035, machinedSteel); // ejection port
      for (let s = 0; s < 4; s += 1) {
        addBox(slideGroup, 0.048, 0.028, 0.005, 0, 0.025, 0.026 + s * 0.012, darkSteel);
      }
      // Glowing 3-dot tritium iron sights
      addBox(slideGroup, 0.011, 0.013, 0.012, -0.014, 0.054, 0.068, darkSteel);
      addBox(slideGroup, 0.011, 0.013, 0.012, 0.014, 0.054, 0.068, darkSteel);
      addBox(slideGroup, 0.0048, 0.0048, 0.004, -0.014, 0.055, 0.074, tritium);
      addBox(slideGroup, 0.0048, 0.0048, 0.004, 0.014, 0.055, 0.074, tritium);
      addBox(slideGroup, 0.006, 0.014, 0.012, 0, 0.054, -0.155, darkSteel);
      addBox(slideGroup, 0.0048, 0.0048, 0.004, 0, 0.055, -0.149, tritium);

      // Machined suppressor with steel collar & muzzle ring
      addCyl(pistol, 0.016, 0.016, 0.19, 16, 0, 0.026, -0.255, Math.PI / 2, 0, 0, darkSteel);
      addCyl(pistol, 0.018, 0.018, 0.022, 16, 0, 0.026, -0.175, Math.PI / 2, 0, 0, machinedSteel);
      addCyl(pistol, 0.017, 0.017, 0.014, 16, 0, 0.026, -0.345, Math.PI / 2, 0, 0, machinedSteel);
    }
    const pRHand = buildGlovedHand(1, "pistol_right");
    pRHand.position.set(0.008, -0.054, 0.056);
    const pLHand = buildGlovedHand(-1, "pistol_left");
    pLHand.position.set(-0.016, -0.056, 0.044);
    pLHand.rotation.y = 0.14;
    pistol.add(pRHand, pLHand);
    pistol.userData.handGroups = [pRHand, pLHand];
    pistol.userData.muzzleFlash = buildMuzzleFlash("pistol");
    pistol.add(pistol.userData.muzzleFlash);
    weaponModels.pistol = pistol;

    // Tier 1A: M4A1-S with 3D EOTech Holographic Sight (or Crimson Precision Beam)
    const m15 = new THREE.Group();
    if (nv) {
      addCyl(m15, 0.026, 0.034, 0.50, 16, 0, 0.014, -0.28, Math.PI / 2, 0, 0, nvChassis);
      addBox(m15, 0.058, 0.062, 0.25, 0, 0.004, -0.02, gunmetal);
      addBox(m15, 0.062, 0.012, 0.25, 0, 0.038, -0.02, machinedSteel);
      addCyl(m15, 0.020, 0.020, 0.06, 16, 0, 0.014, -0.56, Math.PI / 2, 0, 0, holoRed);
      const nvRifleGrip = addBox(m15, 0.036, 0.098, 0.052, 0, -0.072, 0.078, polymer);
      nvRifleGrip.rotation.x = -0.24;
    } else {
      addBox(m15, 0.056, 0.066, 0.26, 0, 0.0, 0.0, gunmetal);
      addBox(m15, 0.062, 0.012, 0.26, 0, 0.038, -0.01, machinedSteel); // Picatinny top rail
      addBox(m15, 0.054, 0.056, 0.27, 0, 0.006, -0.27, darkSteel); // quad-rail handguard
      addBox(m15, 0.058, 0.010, 0.26, 0, 0.036, -0.27, machinedSteel);
      for (let v = 0; v < 4; v += 1) {
        addBox(m15, 0.058, 0.012, 0.024, 0, 0.006, -0.17 - v * 0.054, polymer);
      }
      addCyl(m15, 0.018, 0.018, 0.26, 16, 0, 0.008, -0.52, Math.PI / 2, 0, 0, darkSteel);
      addCyl(m15, 0.020, 0.020, 0.024, 16, 0, 0.008, -0.41, Math.PI / 2, 0, 0, machinedSteel);
      const mMag = addBox(m15, 0.032, 0.14, 0.064, 0, -0.095, -0.08, polymer);
      mMag.rotation.x = 0.16;
      const mGrip = addBox(m15, 0.036, 0.10, 0.052, 0, -0.075, 0.08, polymer);
      mGrip.rotation.x = -0.26;
      addCyl(m15, 0.024, 0.026, 0.18, 12, 0, 0.005, 0.22, Math.PI / 2, 0, 0, polymer);
      // Reciprocating machined steel bolt carrier
      const mBolt = new THREE.Group();
      addBox(mBolt, 0.012, 0.022, 0.076, 0.028, 0.012, -0.02, machinedSteel);
      m15.add(mBolt);
      m15.userData.boltGroup = mBolt;
      // 3D EOTech Holographic Optic Hood + translucent glass + floating crimson holo ring & dot
      const holoHood = new THREE.Group();
      holoHood.position.set(0, 0.068, -0.015);
      addBox(holoHood, 0.054, 0.015, 0.080, 0, -0.020, 0, darkSteel);
      addBox(holoHood, 0.009, 0.052, 0.062, -0.026, 0.012, 0, gunmetal);
      addBox(holoHood, 0.009, 0.052, 0.062, 0.026, 0.012, 0, gunmetal);
      addBox(holoHood, 0.060, 0.009, 0.062, 0, 0.038, 0, machinedSteel);
      const lens = new THREE.Mesh(new THREE.PlaneGeometry(0.044, 0.042), opticGlass);
      lens.position.set(0, 0.012, -0.006);
      holoHood.add(lens);
      const reticleRing = new THREE.Mesh(new THREE.RingGeometry(0.0085, 0.0105, 24), holoRed);
      reticleRing.position.set(0, 0.012, -0.005);
      holoHood.add(reticleRing);
      const reticleDot = new THREE.Mesh(new THREE.CircleGeometry(0.0022, 12), holoRed);
      reticleDot.position.set(0, 0.012, -0.004);
      holoHood.add(reticleDot);
      m15.add(holoHood);
    }
    const mRHand = buildGlovedHand(1, "rifle_right");
    mRHand.position.set(0.006, -0.056, 0.078);
    const mLHand = buildGlovedHand(-1, "forend_left");
    mLHand.position.set(-0.004, -0.026, -0.245);
    m15.add(mRHand, mLHand);
    m15.userData.handGroups = [mRHand, mLHand];
    m15.userData.muzzleFlash = buildMuzzleFlash("rifle_m15");
    m15.add(m15.userData.muzzleFlash);
    weaponModels.rifle_m15 = m15;

    // Tier 1B: AK-47 with stamped gunmetal receiver, oiled walnut wood furniture & machined steel sights
    const ak47 = new THREE.Group();
    addBox(ak47, 0.056, 0.068, 0.26, 0, 0.0, 0.0, gunmetal);
    addBox(ak47, 0.050, 0.022, 0.24, 0, 0.036, 0.005, machinedSteel);
    const akStock = addBox(ak47, 0.046, 0.078, 0.22, 0, -0.016, 0.23, walnut);
    akStock.rotation.x = -0.10;
    addBox(ak47, 0.054, 0.046, 0.22, 0, -0.006, -0.24, walnut);
    addCyl(ak47, 0.022, 0.022, 0.19, 14, 0, 0.028, -0.23, Math.PI / 2, 0, 0, walnut);
    addCyl(ak47, 0.012, 0.012, 0.12, 12, 0, 0.028, -0.37, Math.PI / 2, 0, 0, darkSteel);
    addCyl(ak47, 0.012, 0.013, 0.30, 14, 0, 0.004, -0.49, Math.PI / 2, 0, 0, gunmetal);
    addCyl(ak47, 0.016, 0.014, 0.055, 12, 0, 0.004, -0.65, Math.PI / 2, 0, 0, machinedSteel);
    const akMag1 = addBox(ak47, 0.034, 0.11, 0.066, 0, -0.085, -0.09, darkSteel);
    akMag1.rotation.x = 0.22;
    const akMag2 = addBox(ak47, 0.034, 0.095, 0.062, 0, -0.165, -0.12, darkSteel);
    akMag2.rotation.x = 0.44;
    const akGrip = addBox(ak47, 0.036, 0.095, 0.050, 0, -0.072, 0.085, walnut);
    akGrip.rotation.x = -0.26;
    const akBolt = new THREE.Group();
    addBox(akBolt, 0.038, 0.014, 0.048, 0.032, 0.024, -0.04, machinedSteel);
    ak47.add(akBolt);
    ak47.userData.boltGroup = akBolt;
    // Rear tangent iron sight notch + hooded glowing front sight post
    addBox(ak47, 0.014, 0.014, 0.032, -0.012, 0.054, -0.095, darkSteel);
    addBox(ak47, 0.014, 0.014, 0.032, 0.012, 0.054, -0.095, darkSteel);
    addBox(ak47, 0.005, 0.036, 0.014, 0, 0.034, -0.59, darkSteel);
    const akRing = new THREE.Mesh(new THREE.TorusGeometry(0.016, 0.0035, 8, 16), machinedSteel);
    akRing.position.set(0, 0.048, -0.59);
    ak47.add(akRing);
    addBox(ak47, 0.004, 0.012, 0.004, 0, 0.048, -0.59, tritium);
    const akRHand = buildGlovedHand(1, "rifle_right");
    akRHand.position.set(0.006, -0.054, 0.082);
    const akLHand = buildGlovedHand(-1, "forend_left");
    akLHand.position.set(-0.004, -0.028, -0.235);
    ak47.add(akRHand, akLHand);
    ak47.userData.handGroups = [akRHand, akLHand];
    ak47.userData.muzzleFlash = buildMuzzleFlash("rifle_ak47");
    ak47.add(ak47.userData.muzzleFlash);
    weaponModels.rifle_ak47 = ak47;

    // Tier 2: AWP / L96A1 Optical Ballistic Sniper (or Precision Laser Loupe)
    const sniper = new THREE.Group();
    const chassisMat = nv ? nvChassis : olive;
    addBox(sniper, 0.060, 0.072, 0.36, 0, -0.006, -0.06, chassisMat);
    addBox(sniper, 0.046, 0.064, 0.18, 0, -0.012, 0.18, chassisMat);
    const snGrip = addBox(sniper, 0.038, 0.092, 0.050, 0, -0.066, 0.086, chassisMat);
    snGrip.rotation.x = -0.24;
    addBox(sniper, 0.052, 0.044, 0.28, 0, 0.026, -0.04, gunmetal);
    addCyl(sniper, 0.015, 0.019, 0.54, 16, 0, 0.028, -0.47, Math.PI / 2, 0, 0, machinedSteel);
    addBox(sniper, 0.036, 0.030, 0.074, 0, 0.028, -0.75, darkSteel);
    const snBolt = new THREE.Group();
    snBolt.position.set(0.028, 0.026, 0.04);
    addBox(snBolt, 0.042, 0.010, 0.014, 0.020, 0, 0, machinedSteel);
    const knob = new THREE.Mesh(new THREE.SphereGeometry(0.012, 10, 8), machinedSteel);
    knob.position.set(0.044, -0.004, 0);
    snBolt.add(knob);
    sniper.add(snBolt);
    sniper.userData.boltGroup = snBolt;
    // Variable ballistic optic scope + machined scope rings
    addBox(sniper, 0.020, 0.028, 0.022, 0, 0.058, -0.14, machinedSteel);
    addBox(sniper, 0.020, 0.028, 0.022, 0, 0.058, 0.02, machinedSteel);
    addCyl(sniper, 0.022, 0.022, 0.28, 18, 0, 0.084, -0.07, Math.PI / 2, 0, 0, darkSteel);
    addCyl(sniper, 0.031, 0.023, 0.09, 18, 0, 0.084, -0.24, Math.PI / 2, 0, 0, gunmetal);
    addCyl(sniper, 0.025, 0.023, 0.07, 18, 0, 0.084, 0.09, Math.PI / 2, 0, 0, gunmetal);
    addCyl(sniper, 0.022, 0.022, 0.01, 18, 0, 0.084, -0.29, Math.PI / 2, 0, 0, cyanGlow);
    const snRHand = buildGlovedHand(1, "rifle_right");
    snRHand.position.set(0.008, -0.052, 0.088);
    const snLHand = buildGlovedHand(-1, "forend_left");
    snLHand.position.set(-0.004, -0.034, -0.215);
    sniper.add(snRHand, snLHand);
    sniper.userData.handGroups = [snRHand, snLHand];
    sniper.userData.muzzleFlash = buildMuzzleFlash("sniper");
    sniper.add(sniper.userData.muzzleFlash);
    weaponModels.sniper = sniper;

    // Tier 3: RPG-7 Bazooka (or Magnetic Containment Pod)
    const bazooka = new THREE.Group();
    addCyl(bazooka, 0.045, 0.045, 0.70, 20, 0, 0.02, -0.14, Math.PI / 2, 0, 0, nv ? nvChassis : olive);
    addCyl(bazooka, 0.054, 0.054, 0.24, 18, 0, 0.02, -0.08, Math.PI / 2, 0, 0, nv ? cyanGlow : walnut);
    addCyl(bazooka, 0.050, 0.050, 0.032, 18, 0, 0.02, -0.42, Math.PI / 2, 0, 0, machinedSteel);
    addCyl(bazooka, 0.056, 0.038, 0.12, 18, 0, 0.02, -0.54, Math.PI / 2, 0, 0, nv ? cyanGlow : warheadMat);
    const warhead = new THREE.Mesh(
      new THREE.ConeGeometry(0.056, 0.16, 18),
      nv ? nvChassis : warheadMat,
    );
    warhead.rotation.x = -Math.PI / 2;
    warhead.position.set(0, 0.02, -0.68);
    bazooka.add(warhead);
    addBox(bazooka, 0.008, 0.074, 0.008, -0.036, 0.084, -0.34, machinedSteel);
    addBox(bazooka, 0.008, 0.074, 0.008, 0.036, 0.084, -0.34, machinedSteel);
    addBox(bazooka, 0.074, 0.006, 0.008, 0, 0.104, -0.34, tritium);
    // Ergonomic rear trigger grip & front vertical foregrip
    const bzRearGrip = addBox(bazooka, 0.028, 0.084, 0.034, 0, -0.056, -0.045, polymer);
    bzRearGrip.rotation.x = -0.18;
    addBox(bazooka, 0.028, 0.074, 0.032, 0, -0.048, -0.235, polymer);
    const bzRHand = buildGlovedHand(1, "rifle_right");
    bzRHand.position.set(0.008, -0.052, -0.045);
    const bzLHand = buildGlovedHand(-1, "forend_left");
    bzLHand.position.set(-0.006, -0.046, -0.235);
    bazooka.add(bzRHand, bzLHand);
    bazooka.userData.handGroups = [bzRHand, bzLHand];
    bazooka.userData.muzzleFlash = buildMuzzleFlash("bazooka");
    bazooka.add(bazooka.userData.muzzleFlash);
    weaponModels.bazooka = bazooka;

    // Tier 4: 120mm Tank Sabot Cannon (or Cryo Chamber)
    const tank = new THREE.Group();
    addBox(tank, 0.12, 0.10, 0.34, 0, -0.01, -0.02, gunmetal);
    addCyl(tank, 0.048, 0.058, 0.62, 22, 0, 0.018, -0.38, Math.PI / 2, 0, 0, nv ? nvChassis : olive);
    addCyl(tank, 0.072, 0.072, 0.16, 22, 0, 0.018, -0.40, Math.PI / 2, 0, 0, machinedSteel);
    addCyl(tank, 0.044, 0.044, 0.02, 22, 0, 0.018, -0.69, Math.PI / 2, 0, 0, nv ? cyanGlow : amberGlow);
    addBox(tank, 0.024, 0.076, 0.032, 0.048, -0.052, 0.020, darkSteel);
    addBox(tank, 0.024, 0.072, 0.032, -0.056, -0.048, -0.125, darkSteel);
    const tkRHand = buildGlovedHand(1, "side_grip");
    tkRHand.position.set(0.048, -0.046, 0.020);
    const tkLHand = buildGlovedHand(-1, "side_grip");
    tkLHand.position.set(-0.056, -0.042, -0.125);
    tank.add(tkRHand, tkLHand);
    tank.userData.handGroups = [tkRHand, tkLHand];
    tank.userData.muzzleFlash = buildMuzzleFlash("tank");
    tank.add(tank.userData.muzzleFlash);
    weaponModels.tank = tank;

    // Tier 5: Sonar Torpedo Designator (or Wash Wave)
    const torpedo = new THREE.Group();
    addBox(torpedo, 0.11, 0.084, 0.24, 0, 0.01, -0.14, gunmetal);
    addBox(torpedo, 0.116, 0.012, 0.22, 0, 0.054, -0.14, machinedSteel);
    addCyl(torpedo, 0.028, 0.030, 0.18, 18, 0, 0.018, -0.33, Math.PI / 2, 0, 0, machinedSteel);
    addBox(torpedo, 0.082, 0.054, 0.01, 0, 0.015, -0.016, cyanGlow);
    const tpRHand = buildGlovedHand(1, "side_grip");
    tpRHand.position.set(0.058, -0.032, -0.060);
    const tpLHand = buildGlovedHand(-1, "side_grip");
    tpLHand.position.set(-0.058, -0.032, -0.060);
    torpedo.add(tpRHand, tpLHand);
    torpedo.userData.handGroups = [tpRHand, tpLHand];
    torpedo.userData.muzzleFlash = buildMuzzleFlash("torpedo");
    torpedo.add(torpedo.userData.muzzleFlash);
    weaponModels.torpedo = torpedo;

    // Tier 6: F-35 Laser Target Designator (or Orbital Beam)
    const f35 = new THREE.Group();
    addBox(f35, 0.13, 0.084, 0.18, 0, 0.008, -0.10, gunmetal);
    addBox(f35, 0.136, 0.012, 0.16, 0, 0.052, -0.10, machinedSteel);
    addCyl(f35, 0.022, 0.024, 0.12, 16, -0.032, 0.016, -0.22, Math.PI / 2, 0, 0, machinedSteel);
    addCyl(f35, 0.022, 0.024, 0.12, 16, 0.032, 0.016, -0.22, Math.PI / 2, 0, 0, machinedSteel);
    addCyl(f35, 0.016, 0.016, 0.012, 16, 0.032, 0.016, -0.285, Math.PI / 2, 0, 0, nv ? cyanGlow : purpleGlow);
    addBox(f35, 0.092, 0.050, 0.01, 0, 0.012, -0.006, nv ? cyanGlow : purpleGlow);
    const fRHand = buildGlovedHand(1, "side_grip");
    fRHand.position.set(0.066, -0.028, -0.058);
    const fLHand = buildGlovedHand(-1, "side_grip");
    fLHand.position.set(-0.066, -0.028, -0.058);
    f35.add(fRHand, fLHand);
    f35.userData.handGroups = [fRHand, fLHand];
    f35.userData.muzzleFlash = buildMuzzleFlash("f35");
    f35.add(f35.userData.muzzleFlash);
    weaponModels.f35 = f35;

    for (const grp of Object.values(weaponModels)) {
      grp.visible = false;
      weaponPivot.add(grp);
    }
  }

  function rebuildTargetRoiBindings() {
    roiToTargetId.clear();
    targetToRois.clear();
    for (const t of state.targets) {
      if (Array.isArray(t.rois) && t.rois.length > 0) {
        targetToRois.set(t.id, t.rois);
        for (const r of t.rois) roiToTargetId.set(r, t.id);
      }
    }
  }

  function buildDroneMesh3D(t) {
    const grp = new THREE.Group();
    grp.userData.targetId = t.id;
    const hullMat = makeMat(0x334155, { metalness: 0.88, roughness: 0.24 });
    const ringMat = makeMat(0xef4444, { metalness: 0.45, roughness: 0.25, emissive: 0xdc2626, emissiveIntensity: 1.4 });
    const eyeMat = makeMat(0xfef08a, { metalness: 0.1, roughness: 0.15, emissive: 0xf59e0b, emissiveIntensity: 2.2 });

    const body = new THREE.Mesh(new THREE.OctahedronGeometry(0.22, 1), hullMat);
    body.userData.targetId = t.id;
    grp.add(body);

    const gimbal = new THREE.Mesh(new THREE.TorusGeometry(0.32, 0.025, 10, 32), ringMat);
    gimbal.userData.targetId = t.id;
    grp.add(gimbal);

    for (const sx of [-1, 1]) {
      const fin = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.045, 0.12), hullMat);
      fin.position.set(sx * 0.28, 0, 0);
      fin.rotation.z = sx * 0.22;
      fin.userData.targetId = t.id;
      grp.add(fin);
    }

    const eye = new THREE.Mesh(new THREE.SphereGeometry(0.085, 14, 12), eyeMat);
    eye.position.set(0, 0, 0.19);
    eye.userData.targetId = t.id;
    grp.add(eye);

    grp.userData.gimbal = gimbal;
    grp.userData.bodyMat = hullMat;
    grp.userData.ringMat = ringMat;
    return grp;
  }

  function buildBossNodeMesh3D(t) {
    const grp = new THREE.Group();
    grp.userData.targetId = t.id;
    const mat = makeMat(0xf97316, { metalness: 0.65, roughness: 0.28, emissive: 0xea580c, emissiveIntensity: 1.45 });
    const crystal = new THREE.Mesh(new THREE.OctahedronGeometry(0.22, 0), mat);
    crystal.userData.targetId = t.id;
    grp.add(crystal);
    const halo = new THREE.Mesh(
      new THREE.TorusGeometry(0.30, 0.02, 8, 24),
      makeMat(0xf43f5e, { metalness: 0.3, roughness: 0.2, emissive: 0xf43f5e, emissiveIntensity: 1.3 }),
    );
    halo.userData.targetId = t.id;
    grp.add(halo);
    grp.userData.mat = mat;
    grp.userData.halo = halo;
    return grp;
  }

  function clearGroupChildren(grp, map) {
    if (!grp) return;
    while (grp.children.length > 0) {
      const ch = grp.children.pop();
      grp.remove(ch);
    }
    if (map) map.clear();
  }

  function syncWaveObjects() {
    if (!active || !THREE) return;
    rebuildTargetRoiBindings();
    clearGroupChildren(droneGroup, droneMeshesById);
    for (const [id, mesh] of bossNodeMeshesById.entries()) {
      bossGroup.remove(mesh);
      bossNodeMeshesById.delete(id);
    }
    if (state.wave === 4) {
      for (const t of state.targets) {
        if (t.kind === "drone") {
          const dm = buildDroneMesh3D(t);
          droneGroup.add(dm);
          droneMeshesById.set(t.id, dm);
        }
      }
    }
    if (state.wave === 5 && state.boss) {
      bossGroup.visible = true;
      for (const t of state.targets) {
        if (t.kind === "boss_node") {
          const bm = buildBossNodeMesh3D(t);
          bossGroup.add(bm);
          bossNodeMeshesById.set(t.id, bm);
        }
      }
    } else if (bossGroup) {
      bossGroup.visible = false;
    }
  }

  function weaponLocalToWorld(lx, ly, lz) {
    const v = new THREE.Vector3(lx, ly, lz);
    if (weaponPivot && weaponPivot.visible) {
      weaponPivot.updateMatrixWorld(true);
      v.applyMatrix4(weaponPivot.matrixWorld);
    } else {
      v.set(0, -0.06, -0.45);
    }
    cameraWorld.updateMatrixWorld(true);
    return v.applyMatrix4(cameraWorld.matrixWorld);
  }

  function getMuzzleWorldPosition() {
    const pose = WEAPON_POSES[activeWeaponKey()] || WEAPON_POSES.pistol;
    return weaponLocalToWorld(pose.muzzle[0], pose.muzzle[1], pose.muzzle[2]);
  }

  function spawnTracer3D(startVec, endVec, colorHex, dur = 0.16, radius = 0.012) {
    if (!active || !THREE || !fxGroup) return;
    const dir = new THREE.Vector3().subVectors(endVec, startVec);
    const len = Math.max(0.05, dir.length());
    const geom = new THREE.CylinderGeometry(radius, radius * 0.5, len, 6);
    geom.rotateX(Math.PI / 2);
    const mat = new THREE.MeshBasicMaterial({ color: colorHex, transparent: true, opacity: 0.92 });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.position.copy(startVec).addScaledVector(dir, 0.5);
    mesh.lookAt(endVec);
    fxGroup.add(mesh);
    fxList.push({ mesh, geom, mat, t: 0, dur, kind: "tracer" });
  }

  function spawnShockwave3D(posVec, colorHex, maxScale = 2.6, dur = 0.65) {
    if (!active || !THREE || !fxGroup) return;
    const geom = new THREE.SphereGeometry(0.45, 22, 16);
    const mat = new THREE.MeshBasicMaterial({ color: colorHex, transparent: true, opacity: 0.72, wireframe: false });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.position.copy(posVec);
    fxGroup.add(mesh);
    fxList.push({ mesh, geom, mat, t: 0, dur, maxScale, kind: "shockwave" });
  }

  function spawnSparks3D(posVec, colorHex, count = 16) {
    if (!active || !THREE || !fxGroup) return;
    const n = reducedMotion ? Math.min(5, count) : count;
    const geom = new THREE.BoxGeometry(0.036, 0.036, 0.036);
    for (let i = 0; i < n; i += 1) {
      const mat = new THREE.MeshBasicMaterial({ color: colorHex, transparent: true, opacity: 0.95 });
      const mesh = new THREE.Mesh(geom, mat);
      mesh.position.copy(posVec);
      fxGroup.add(mesh);
      sparkList.push({
        mesh,
        mat,
        vx: (Math.random() - 0.5) * 4.4,
        vy: (Math.random() - 0.25) * 4.0,
        vz: (Math.random() - 0.5) * 4.4,
        life: 0.34 + Math.random() * 0.28,
        maxLife: 0.62,
      });
    }
  }

  function spawnCasing3D(wid) {
    if (!active || !THREE || !fxGroup || reducedMotion || !weaponPivot || !weaponPivot.visible) return;
    const pose = WEAPON_POSES[activeWeaponKey()] || WEAPON_POSES.pistol;
    const start = weaponLocalToWorld(pose.eject[0], pose.eject[1], pose.eject[2]);
    const geom = new THREE.CylinderGeometry(0.008, 0.008, wid === "sniper" ? 0.042 : 0.028, 8);
    const mat = makeMat(nv ? 0x38bdf8 : 0xfacc15, { metalness: 0.92, roughness: 0.22 });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.position.copy(start);
    fxGroup.add(mesh);
    casing3dList.push({
      mesh,
      geom,
      mat,
      vx: 1.15 + Math.random() * 0.65,
      vy: 1.2 + Math.random() * 0.55,
      vz: 0.15 + Math.random() * 0.35,
      life: 0.85,
    });
  }

  function spawnHeavyOrdnance3D(wid, startVec, targetVec, colorHex) {
    if (!active || !THREE || !fxGroup) return;
    if (wid === "f35") {
      // Swept-wing 3D F-35 stealth jet banking across the upper firing range
      const jet = new THREE.Group();
      const jMat = makeMat(0x1e293b, { metalness: 0.82, roughness: 0.28 });
      const glowMat = makeMat(nv ? 0x38bdf8 : 0xc084fc, { metalness: 0.1, roughness: 0.2, emissive: nv ? 0x38bdf8 : 0xa855f7, emissiveIntensity: 2.2 });
      const fuselage = new THREE.Mesh(new THREE.ConeGeometry(0.14, 1.15, 6), jMat);
      fuselage.rotation.z = -Math.PI / 2;
      jet.add(fuselage);
      const wing = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.03, 1.25), jMat);
      wing.position.set(-0.08, 0, 0);
      jet.add(wing);
      const burner = new THREE.Mesh(new THREE.SphereGeometry(0.11, 12, 10), glowMat);
      burner.position.set(-0.60, 0, 0);
      jet.add(burner);
      jet.position.set(-6.5, 2.25, -3.5);
      fxGroup.add(jet);
      fxList.push({ mesh: jet, t: 0, dur: 1.05, kind: "f35", targetVec: targetVec.clone(), colorHex });
      spawnTracer3D(startVec, targetVec, nv ? 0x38bdf8 : 0xc084fc, 0.55, 0.014);
      spawnShockwave3D(targetVec, colorHex, 3.6, 0.9);
      spawnSparks3D(targetVec, colorHex, 34);
      return;
    }
    const proj = new THREE.Mesh(
      new THREE.CylinderGeometry(0.032, 0.044, 0.42, 12),
      makeMat(colorHex, { metalness: 0.65, roughness: 0.25, emissive: colorHex, emissiveIntensity: 1.6 }),
    );
    proj.geometry.rotateX(Math.PI / 2);
    proj.position.copy(startVec);
    proj.lookAt(targetVec);
    fxGroup.add(proj);
    fxList.push({ mesh: proj, startVec: startVec.clone(), endVec: targetVec.clone(), t: 0, dur: 0.34, kind: "projectile", colorHex });
    spawnShockwave3D(targetVec, colorHex, wid === "tank" ? 3.1 : 2.6, 0.72);
    spawnSparks3D(targetVec, colorHex, 28);
  }

  function projectToScreen(worldVec, w, h) {
    if (!cameraWorld || !worldVec) return { x: w * 0.5, y: h * 0.5 };
    const p = worldVec.clone().project(cameraWorld);
    return {
      x: (p.x * 0.5 + 0.5) * w,
      y: (-p.y * 0.5 + 0.5) * h,
    };
  }

  function syncCameraPose() {
    if (!active || !cameraWorld) return;
    const shakeRad = reducedMotion ? 0 : (state.shake * 0.0014);
    const sx = shakeRad > 0 ? (Math.random() - 0.5) * shakeRad : 0;
    const sy = shakeRad > 0 ? (Math.random() - 0.5) * shakeRad : 0;
    cameraWorld.rotation.order = "YXZ";
    cameraWorld.rotation.y = state.camYaw + sx;
    cameraWorld.rotation.x = state.camPitch + sy + state.recoil * 0.0015;
    cameraWorld.position.set(0, 0.22, 2.75);
    cameraWorld.updateMatrixWorld(true);
  }

  function pickAim(w, h) {
    if (!active || !raycaster || !cameraWorld) return null;
    syncCameraPose();
    // Always fire down the centered FPS reticle (mouse hover & Pointer Lock both steer cameraWorld!)
    raycaster.setFromCamera(new THREE.Vector2(0, 0), cameraWorld);

    // Wave 4: prioritize 3D Artifact Drones
    if (state.wave === 4 && droneGroup && droneGroup.children.length > 0) {
      const hits = raycaster.intersectObjects(droneGroup.children, true);
      for (const hit of hits) {
        const tid = hit.object?.userData?.targetId;
        const t = state.targets.find((item) => item.id === tid && item.hp > 0);
        if (t) {
          return { kind: "target", target: t, worldPoint: hit.point.clone(), screenPoint: projectToScreen(hit.point, w, h), roiName: t.label };
        }
      }
    }

    // Wave 5: check Shield Pylons + Boss Cyan Core + Colossal 3D Brain
    if (state.wave === 5 && state.boss && state.boss.hp > 0) {
      const nodeMeshes = Array.from(bossNodeMeshesById.values());
      if (nodeMeshes.length > 0) {
        const nodeHits = raycaster.intersectObjects(nodeMeshes, true);
        for (const hit of nodeHits) {
          const tid = hit.object?.userData?.targetId;
          const t = state.targets.find((item) => item.id === tid && item.hp > 0);
          if (t) {
            return { kind: "target", target: t, worldPoint: hit.point.clone(), screenPoint: projectToScreen(hit.point, w, h), roiName: t.label };
          }
        }
      }
      if (bossCoreMesh) {
        const coreHits = raycaster.intersectObject(bossCoreMesh, false);
        if (coreHits.length > 0) {
          return { kind: "boss_core", target: null, worldPoint: coreHits[0].point.clone(), screenPoint: projectToScreen(coreHits[0].point, w, h), roiName: "NEURAL CORE" };
        }
      }
      const bossBrainObjs = glbLoaded ? Array.from(roiMeshes.values()) : (placeholderBrain ? [placeholderBrain] : []);
      const bHits = raycaster.intersectObjects(bossBrainObjs, true);
      if (bHits.length > 0) {
        return { kind: "boss", target: null, worldPoint: bHits[0].point.clone(), screenPoint: projectToScreen(bHits[0].point, w, h), roiName: "MELTDOWN BOSS" };
      }
    }

    // Waves 1-3: real brain_atlas.glb ROI meshes (in Wave 3, test deep subcortical nuclei first!)
    if (state.wave <= 3) {
      const subMeshes = [];
      const allMeshes = [];
      for (const [rName, mesh] of roiMeshes.entries()) {
        if (subcorticalSet.has(rName) || mesh.userData.isSubcortical) subMeshes.push(mesh);
        allMeshes.push(mesh);
      }
      const testOrder = state.wave === 3 ? [subMeshes] : [allMeshes];
      for (const bucket of testOrder) {
        if (bucket.length === 0) continue;
        const hits = raycaster.intersectObjects(bucket, false);
        for (const hit of hits) {
          const rName = hit.object?.userData?.roiName;
          const tid = roiToTargetId.get(rName);
          if (tid) {
            const t = state.targets.find((item) => item.id === tid && (!item.corrupted || item.hp > 0));
            if (t) {
              return { kind: "target", target: t, worldPoint: hit.point.clone(), screenPoint: projectToScreen(hit.point, w, h), roiName: rName };
            }
          }
          // If hit neutral brain tissue on Waves 1-2, check proximity to active target ROI cluster
          if (state.wave <= 2 && hits[0]) {
            const pt = hit.point;
            let bestT = null;
            let bestD = 0.54;
            for (const t of state.targets) {
              if (t.corrupted && t.hp <= 0) continue;
              if (t.worldPos) {
                const d = pt.distanceTo(t.worldPos);
                if (d < bestD) { bestD = d; bestT = t; }
              }
            }
            if (bestT) {
              return { kind: "target", target: bestT, worldPoint: pt.clone(), screenPoint: projectToScreen(pt, w, h), roiName: rName || bestT.label };
            }
            return { kind: "neutral", target: null, worldPoint: pt.clone(), screenPoint: projectToScreen(pt, w, h), roiName: rName || "cortex" };
          }
        }
      }
    }

    const fallbackPt = new THREE.Vector3();
    raycaster.ray.at(5.8, fallbackPt);
    return { kind: "none", target: null, worldPoint: fallbackPt, screenPoint: projectToScreen(fallbackPt, w, h), roiName: "" };
  }

  function updateRoiMaterials(dt) {
    if (!glbLoaded) return;
    const pulse = 0.5 + 0.5 * Math.sin(state.time * 4.8);
    const xrayActive = state.wave === 3 || isScoped();
    const wave5Boss = state.wave === 5 && state.boss && state.boss.hp > 0;
    const byId = new Map(state.targets.map((t) => [t.id, t]));

    for (const [rName, mesh] of roiMeshes.entries()) {
      const mat = mesh.material;
      if (!mat) continue;
      const isSub = subcorticalSet.has(rName) || Boolean(mesh.userData.isSubcortical);

      if (wave5Boss) {
        const flash = state.boss.hitFlash || 0;
        if (isSub) {
          mat.color.setHex(0x38bdf8);
          mat.emissive.setHex(0x0ea5e9);
          mat.emissiveIntensity = 0.95;
          mat.transparent = false;
          mat.opacity = 1.0;
          mat.depthWrite = true;
        } else {
          mat.color.setHex(flash > 0.25 ? 0xfef08a : 0xc83737);
          mat.emissive.setHex(flash > 0.25 ? 0xf59e0b : 0x7f1d1d);
          mat.emissiveIntensity = 0.26 + 0.22 * pulse + flash * 1.1;
          mat.transparent = true;
          mat.opacity = isScoped() ? 0.26 : 0.84;
          mat.depthWrite = !isScoped();
        }
        continue;
      }

      if (state.wave === 4) {
        // Intact serene anatomical cortex with subtle emerald sheen while Artifact Drones swarm outside
        mat.color.setHex(isSub ? 0x38bdf8 : 0x8cc9b0);
        mat.emissive.setHex(isSub ? 0x0284c7 : 0x065f46);
        mat.emissiveIntensity = 0.14;
        mat.transparent = false;
        mat.opacity = 1.0;
        mat.depthWrite = true;
        continue;
      }

      const tid = roiToTargetId.get(rName);
      const t = tid ? byId.get(tid) : null;
      if (t && t.corrupted && t.hp > 0) {
        const fl = t.hitFlash || 0;
        // Vivid glowing crimson (#ef4444) / deep amber (#f59e0b) with restrained emissive so sulci stay razor-sharp
        mat.color.setHex(fl > 0.2 ? 0xffffff : (t.deep ? 0xf59e0b : 0xef4444));
        mat.emissive.setHex(fl > 0.2 ? 0xfde047 : (t.deep ? 0xb45309 : 0x991b1b));
        mat.emissiveIntensity = 0.26 + 0.24 * pulse + fl * 1.2;
        mat.transparent = false;
        mat.opacity = 1.0;
        mat.depthWrite = true;
      } else if (t && !t.corrupted) {
        const fl = t.hitFlash || 0;
        // Clean anatomical emerald (#10b981) protected tissue with full gyral relief
        mat.color.setHex(fl > 0.2 ? 0xfde047 : 0x10b981);
        mat.emissive.setHex(fl > 0.2 ? 0xf59e0b : 0x064e3b);
        mat.emissiveIntensity = 0.16 + fl * 1.0;
        mat.transparent = false;
        mat.opacity = 1.0;
        mat.depthWrite = true;
      } else if (xrayActive && !isSub) {
        // Translucent frosted X-Ray cortex exposing glowing deep nuclei
        mat.color.setHex(0x7dd3fc);
        mat.emissive.setHex(0x0c4a6e);
        mat.emissiveIntensity = 0.18;
        mat.transparent = true;
        mat.opacity = isScoped() ? 0.10 : 0.18;
        mat.depthWrite = false;
      } else {
        // Matte-organic anatomical slate-ivory pial cortex (#c9b5a6) so every sulcus & gyrus pops
        mat.color.setHex(isSub ? 0xb3a196 : 0xc9b5a6);
        mat.emissive.setHex(0x181312);
        mat.emissiveIntensity = 0.06;
        mat.transparent = false;
        mat.opacity = 1.0;
        mat.depthWrite = true;
      }
    }
    void dt;
  }

  function updateWorldPositions(dt, w, h) {
    if (!active || !THREE) return;
    // Animate pedestal holo rings
    if (pedestalRingA) {
      pedestalRingA.rotation.z += dt * 0.55;
      pedestalRingA.material.emissive.setHex(state.wave === 5 ? 0xf43f5e : 0x0ea5e9);
    }
    if (pedestalRingB) pedestalRingB.rotation.z -= dt * 0.88;

    // Gentle anatomical specimen presentation rotation + hover bob
    if (brainRig) {
      const targetScale = state.wave === 5 && state.boss ? 1.24 : 1.0;
      const curS = brainRig.scale.x + (targetScale - brainRig.scale.x) * Math.min(1, dt * 4.5);
      brainRig.scale.setScalar(curS);
      const spinSpeed = state.wave === 5 ? 0.52 : state.wave === 2 ? 0.34 : 0.24;
      if (!reducedMotion) {
        brainRig.rotation.y += dt * spinSpeed;
        brainRig.position.y = BRAIN_REST_Y + Math.sin(state.time * 1.9) * 0.05;
      }
      brainRig.updateMatrixWorld(true);
    }

    // Update target world & projected screen anchors for Waves 1-3
    if (state.wave <= 3 && glbLoaded) {
      const tmpBox = new THREE.Box3();
      const tmpCenter = new THREE.Vector3();
      for (const t of state.targets) {
        const rois = targetToRois.get(t.id) || [];
        if (rois.length > 0) {
          tmpBox.makeEmpty();
          for (const rn of rois) {
            const m = roiMeshes.get(rn);
            if (m) tmpBox.expandByObject(m);
          }
          if (!tmpBox.isEmpty()) {
            tmpBox.getCenter(tmpCenter);
            t.worldPos = tmpCenter.clone();
            const sp = projectToScreen(tmpCenter, w, h);
            t.x = sp.x;
            t.y = sp.y;
          }
        }
      }
    }

    // Animate 3D Wave 4 Artifact Drones
    if (state.wave === 4) {
      const activeIds = new Set(state.targets.filter((t) => t.hp > 0).map((t) => t.id));
      for (const [id, dm] of droneMeshesById.entries()) {
        if (!activeIds.has(id)) {
          droneGroup.remove(dm);
          droneMeshesById.delete(id);
          continue;
        }
        const t = state.targets.find((item) => item.id === id);
        if (!t) continue;
        const ang = state.time * (0.72 + (t.speedX || 0.9) * 0.32) + (t.phase || 0);
        const rad = 2.25 + Math.sin(state.time * 1.3 + (t.seed || 0)) * 0.38;
        const dx = Math.cos(ang) * rad;
        const dy = ((t.baseY || 0.4) - 0.42) * 2.4 + Math.sin(state.time * (t.speedY || 1.2) + (t.phase || 0)) * 0.48;
        const dz = -3.35 + Math.sin(ang) * 1.55;
        dm.position.set(dx, dy, dz);
        dm.lookAt(cameraWorld.position);
        if (dm.userData.gimbal) dm.userData.gimbal.rotation.z += dt * 3.8;
        if (dm.userData.ringMat) {
          dm.userData.ringMat.emissiveIntensity = t.hitFlash > 0.15 ? 3.5 : 1.35;
        }
        t.worldPos = dm.position.clone();
        const sp = projectToScreen(dm.position, w, h);
        t.x = sp.x;
        t.y = sp.y;
      }
    }

    // Animate Wave 5 Boss Core & Shield Pylons
    if (state.wave === 5 && state.boss && bossGroup) {
      bossGroup.position.copy(brainRig.position);
      if (bossCoreMesh) {
        bossCoreMesh.rotation.y += dt * 2.2;
        bossCoreMesh.rotation.x += dt * 1.4;
      }
      if (bossRingMesh) {
        bossRingMesh.rotation.z -= dt * 1.9;
        bossRingMesh.rotation.x = Math.PI * 0.35 + Math.sin(state.time) * 0.2;
      }
      const spBoss = projectToScreen(brainRig.position, w, h);
      state.boss.x = spBoss.x;
      state.boss.y = spBoss.y;
      const activeIds = new Set(state.targets.filter((t) => t.hp > 0).map((t) => t.id));
      for (const [id, bm] of bossNodeMeshesById.entries()) {
        if (!activeIds.has(id)) {
          bossGroup.remove(bm);
          bossNodeMeshesById.delete(id);
          continue;
        }
        const t = state.targets.find((item) => item.id === id);
        if (!t) continue;
        const a = (t.ang || 0) + state.time * 1.35;
        bm.position.set(Math.cos(a) * 2.15, Math.sin(a * 1.2) * 0.76, Math.sin(a) * 1.65);
        bm.rotation.y += dt * 2.8;
        if (bm.userData.halo) bm.userData.halo.rotation.x += dt * 3.4;
        const worldPos = bm.position.clone().add(bossGroup.position);
        t.worldPos = worldPos;
        const sp = projectToScreen(worldPos, w, h);
        t.x = sp.x;
        t.y = sp.y;
      }
    }
  }

  function updateCameraAndWeapon(dt, w, h) {
    if (!active || !cameraWorld || !weaponPivot) return;
    const wKey = activeWeaponKey();
    const pose = WEAPON_POSES[wKey] || WEAPON_POSES.pistol;
    const aspect = w / Math.max(1, h);
    lastAspect = aspect;

    // Smooth RMB ADS blend
    const adsWanted = state.rmbDown || (state.weaponId === "sniper" && state.shiftDown);
    state.adsBlend += ((adsWanted ? 1 : 0) - state.adsBlend) * Math.min(1, dt * 13.5);

    // Camera FOV interpolation (Sniper supports 3.5x = 16deg and 8.0x = 7.5deg)
    const targetFov = isScoped()
      ? (state.sniperZoom >= 7 ? 7.5 : 16.0)
      : (58.0 + (pose.adsFov - 58.0) * state.adsBlend);
    if (Math.abs(cameraWorld.fov - targetFov) > 0.05) {
      cameraWorld.fov += (targetFov - cameraWorld.fov) * Math.min(1, dt * 14.0);
      cameraWorld.updateProjectionMatrix();
    }

    // Smoothly decay mouse-look velocity for weapon inertia sway
    state.lookVelX = (state.lookVelX || 0) * Math.max(0, 1 - dt * 10);
    state.lookVelY = (state.lookVelY || 0) * Math.max(0, 1 - dt * 10);
    syncCameraPose();

    // Show active 3D weapon model (hide hip-fire weapon completely when Sniper optical scope engaged!)
    for (const [key, grp] of Object.entries(weaponModels)) {
      grp.visible = key === wKey;
    }
    const activeGrp = weaponModels[wKey] || weaponModels.pistol;
    const hideForScope = isScoped();
    weaponPivot.visible = !hideForScope;
    state.hipWeaponDrawnLastFrame = !hideForScope;

    if (!hideForScope) {
      const b = state.adsBlend;
      const narrowScale = Math.min(1.0, Math.max(0.58, aspect / 1.32));
      const hipX = pose.hipPos[0] * narrowScale;
      const hipY = pose.hipPos[1] + (1.0 - narrowScale) * 0.025;
      const hipZ = pose.hipPos[2] - (1.0 - narrowScale) * 0.06;

      swayX += (Math.max(-0.028, Math.min(0.028, -(state.lookVelX || 0) * 0.024)) - swayX) * Math.min(1, dt * 10);
      swayY += (Math.max(-0.022, Math.min(0.022, -(state.lookVelY || 0) * 0.020)) - swayY) * Math.min(1, dt * 10);
      const bobX = reducedMotion ? 0 : Math.cos(state.time * 1.8) * 0.0045 * (1 - b * 0.78);
      const bobY = reducedMotion ? 0 : Math.sin(state.time * 3.6) * 0.0038 * (1 - b * 0.78);
      const kickZ = state.recoil * 0.0036;
      const kickPitch = state.recoil * 0.0068;

      weaponPivot.position.set(
        hipX + (pose.adsPos[0] - hipX) * b + swayX * (1 - b * 0.72) + bobX,
        hipY + (pose.adsPos[1] - hipY) * b + swayY * (1 - b * 0.72) + bobY - state.recoil * 0.0008,
        hipZ + (pose.adsPos[2] - hipZ) * b + kickZ,
      );
      weaponPivot.rotation.set(
        pose.hipRot[0] + (pose.adsRot[0] - pose.hipRot[0]) * b + kickPitch + swayY * 0.65,
        pose.hipRot[1] + (pose.adsRot[1] - pose.hipRot[1]) * b + swayX * 0.75,
        pose.hipRot[2] + (pose.adsRot[2] - pose.hipRot[2]) * b - swayX * 0.35,
      );

      // Reciprocating pistol slide, rifle/sniper bolt & 3D muzzle flash star
      if (activeGrp) {
        if (activeGrp.userData.slideGroup) {
          activeGrp.userData.slideGroup.position.z = Math.min(0.045, state.recoil * 0.0035);
        }
        if (activeGrp.userData.boltGroup) {
          activeGrp.userData.boltGroup.position.z = Math.min(0.05, state.recoil * 0.0032);
        }
        if (activeGrp.userData.muzzleFlash) {
          const mf = activeGrp.userData.muzzleFlash;
          const showFlash = !reducedMotion && state.muzzleFlash > 0.25;
          mf.visible = showFlash;
          if (showFlash) {
            const s = 0.7 + state.muzzleFlash * 0.65;
            mf.scale.setScalar(s);
            mf.rotation.z = state.time * 42.0;
          }
        }
      }
    }

    if (muzzleLight) {
      muzzleLight.intensity = state.muzzleFlash * 5.2;
    }
  }

  function updateFx3D(dt) {
    if (!active || !fxGroup) return;
    for (let i = fxList.length - 1; i >= 0; i -= 1) {
      const fx = fxList[i];
      fx.t += dt;
      const p = Math.min(1, fx.t / fx.dur);
      if (fx.kind === "tracer") {
        fx.mat.opacity = Math.max(0, 1 - p);
      } else if (fx.kind === "shockwave") {
        const s = 0.5 + p * (fx.maxScale || 2.6);
        fx.mesh.scale.setScalar(s);
        fx.mat.opacity = Math.max(0, (1 - p) * 0.62);
      } else if (fx.kind === "projectile") {
        fx.mesh.position.lerpVectors(fx.startVec, fx.endVec, p);
      } else if (fx.kind === "f35") {
        fx.mesh.position.x = -6.8 + p * 13.8;
        fx.mesh.position.y = 2.15 + Math.sin(p * Math.PI) * 0.35;
        fx.mesh.rotation.x = Math.sin(p * Math.PI) * 0.25;
      }
      if (fx.t >= fx.dur) {
        fxGroup.remove(fx.mesh);
        if (fx.geom) fx.geom.dispose();
        if (fx.mat) fx.mat.dispose();
        fxList.splice(i, 1);
      }
    }
    for (let i = sparkList.length - 1; i >= 0; i -= 1) {
      const sp = sparkList[i];
      sp.life -= dt;
      sp.mesh.position.x += sp.vx * dt;
      sp.mesh.position.y += sp.vy * dt;
      sp.mesh.position.z += sp.vz * dt;
      sp.vy -= 7.5 * dt;
      sp.mat.opacity = Math.max(0, sp.life / sp.maxLife);
      if (sp.life <= 0) {
        fxGroup.remove(sp.mesh);
        sp.mat.dispose();
        sparkList.splice(i, 1);
      }
    }
    for (let i = casing3dList.length - 1; i >= 0; i -= 1) {
      const cs = casing3dList[i];
      cs.life -= dt;
      cs.mesh.position.x += cs.vx * dt;
      cs.mesh.position.y += cs.vy * dt;
      cs.mesh.position.z += cs.vz * dt;
      cs.vy -= 6.8 * dt;
      cs.mesh.rotation.x += 14 * dt;
      cs.mesh.rotation.z += 11 * dt;
      if (cs.life <= 0) {
        fxGroup.remove(cs.mesh);
        cs.geom.dispose();
        cs.mat.dispose();
        casing3dList.splice(i, 1);
      }
    }
  }

  function resize(w, h) {
    if (!active || !renderer || !cameraWorld) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const aspect = w / Math.max(1, h);
    lastAspect = aspect;
    renderer.setPixelRatio(dpr);
    renderer.setSize(w, h, false);
    cameraWorld.aspect = aspect;
    cameraWorld.updateProjectionMatrix();
    if (cameraVM) {
      cameraVM.aspect = aspect;
      cameraVM.updateProjectionMatrix();
    }
  }

  function render(dt, w, h) {
    if (!active || !renderer || !sceneWorld || !cameraWorld) return;
    updateWorldPositions(dt, w, h);
    updateRoiMaterials(dt);
    updateCameraAndWeapon(dt, w, h);
    updateFx3D(dt);
    if (typeof renderer.clear === "function") renderer.clear();
    renderer.render(sceneWorld, cameraWorld);
    if (sceneVM && cameraVM && weaponPivot && weaponPivot.visible) {
      if (typeof renderer.clearDepth === "function") renderer.clearDepth();
      renderer.render(sceneVM, cameraVM);
    }
  }

  function disposeSceneResources(scn) {
    if (!scn) return;
    scn.traverse((obj) => {
      if (obj.geometry && typeof obj.geometry.dispose === "function") obj.geometry.dispose();
      if (obj.material) {
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        for (const m of mats) {
          if (m && typeof m.dispose === "function") m.dispose();
        }
      }
    });
  }

  function dispose() {
    disposed = true;
    active = false;
    if (contextLostHandler && glCanvas) {
      glCanvas.removeEventListener("webglcontextlost", contextLostHandler);
      contextLostHandler = null;
    }
    disposeSceneResources(sceneWorld);
    disposeSceneResources(sceneVM);
    if (envRenderTarget && typeof envRenderTarget.dispose === "function") {
      try { envRenderTarget.dispose(); } catch (_err) { /* ignore */ }
    }
    envRenderTarget = null;
    if (renderer && typeof renderer.dispose === "function") {
      try { renderer.dispose(); } catch (_err) { /* ignore */ }
    }
    renderer = null;
    sceneWorld = null;
    cameraWorld = null;
    sceneVM = null;
    cameraVM = null;
  }

  async function boot() {
    if (!canBootThreeWebGL(glCanvas, assetUrls)) return;
    try {
      const threeMod = await import(resolveStaticAssetUrl(assetUrls.three_js));
      const loaderMod = await import(resolveStaticAssetUrl(assetUrls.gltf_loader_js));
      if (disposed) return;
      THREE = threeMod;
      const GLTFLoader = loaderMod.GLTFLoader;
      if (!THREE || !THREE.WebGLRenderer || !GLTFLoader) {
        if (onFallback) onFallback();
        return;
      }
      renderer = new THREE.WebGLRenderer({ canvas: glCanvas, antialias: true, powerPreference: "high-performance", alpha: false });
      renderer.autoClear = false;
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1.24;
      if (THREE.SRGBColorSpace) renderer.outputColorSpace = THREE.SRGBColorSpace;

      sceneWorld = new THREE.Scene();
      cameraWorld = new THREE.PerspectiveCamera(58, lastAspect, 0.04, 48);
      sceneVM = new THREE.Scene();
      cameraVM = new THREE.PerspectiveCamera(48, lastAspect, 0.015, 8.0);
      raycaster = new THREE.Raycaster();

      envRenderTarget = createStudioEnvironment();
      if (envRenderTarget && envRenderTarget.texture) {
        sceneWorld.environment = envRenderTarget.texture;
        sceneVM.environment = envRenderTarget.texture;
        if ("environmentIntensity" in sceneWorld) sceneWorld.environmentIntensity = 0.85;
        if ("environmentIntensity" in sceneVM) sceneVM.environmentIntensity = 1.35;
      }

      buildRangeEnvironment();
      buildWeaponModels3D();

      contextLostHandler = (ev) => {
        ev.preventDefault();
        active = false;
        glCanvas.style.display = "none";
        if (onFallback) onFallback();
      };
      glCanvas.addEventListener("webglcontextlost", contextLostHandler);
      glCanvas.style.display = "block";
      active = true;
      syncWaveObjects();
      if (onReady) onReady(false);

      // Stream real offline /app/static/gamification/brain_atlas.glb
      const loader = new GLTFLoader();
      loader.load(
        resolveStaticAssetUrl(assetUrls.brain_atlas_glb),
        (gltf) => {
          if (disposed || !brainInner || !gltf || !gltf.scene) return;
          const root = gltf.scene;
          const rot = Array.isArray(orientation.rotation_euler_xyz_rad) ? orientation.rotation_euler_xyz_rad : [-Math.PI / 2, 0, 0];
          root.rotation.set(rot[0], rot[1], rot[2]);
          root.updateMatrixWorld(true);
          const box = new THREE.Box3().setFromObject(root);
          const center = new THREE.Vector3();
          const size = new THREE.Vector3();
          box.getCenter(center);
          box.getSize(size);
          const radius = Math.max(1, size.length() * 0.5);
          const scale = BRAIN_NORM_RADIUS / radius;
          root.position.set(-center.x * scale, -center.y * scale, -center.z * scale);
          root.scale.setScalar(scale);

          const MatCtor = THREE.MeshPhysicalMaterial || THREE.MeshStandardMaterial;
          root.traverse((obj) => {
            if (obj.isMesh) {
              const name = String(obj.name || "");
              if (obj.geometry) {
                if (typeof obj.geometry.computeBoundingBox === "function") obj.geometry.computeBoundingBox();
                if (!obj.geometry.attributes?.normal && typeof obj.geometry.computeVertexNormals === "function") {
                  obj.geometry.computeVertexNormals();
                }
              }
              obj.userData.roiName = name;
              obj.userData.isSubcortical = subcorticalSet.has(name);
              const matOpts = {
                color: 0xc9b5a6,
                metalness: 0.04,
                roughness: 0.44,
                emissive: 0x181312,
                emissiveIntensity: 0.06,
                envMapIntensity: 0.72,
              };
              if (THREE.MeshPhysicalMaterial && MatCtor === THREE.MeshPhysicalMaterial) {
                matOpts.clearcoat = 0.28;
                matOpts.clearcoatRoughness = 0.34;
              }
              obj.material = new MatCtor(matOpts);
              if (name) roiMeshes.set(name, obj);
            }
          });

          brainInner.add(root);
          if (placeholderBrain) placeholderBrain.visible = false;
          glbLoaded = true;
          rebuildTargetRoiBindings();
          if (onReady) onReady(true);
        },
        undefined,
        () => {
          // Keep procedural 3D brain silhouette if GLB stream fails.
        },
      );
    } catch (_err) {
      active = false;
      if (glCanvas) glCanvas.style.display = "none";
      if (onFallback) onFallback();
    }
  }

  boot();

  function getVisualTelemetry(w, h) {
    const out = {
      brainNormRadius: BRAIN_NORM_RADIUS,
      brainRestY: BRAIN_REST_Y,
      brainWorldY: brainRig ? Number(brainRig.position.y.toFixed(3)) : BRAIN_REST_Y,
      activeWeaponKey: activeWeaponKey(),
      vmHands: [],
    };
    if (!active || !THREE || !cameraVM || !weaponPivot) return out;
    const grp = weaponModels[activeWeaponKey()];
    const hands = grp && Array.isArray(grp.userData?.handGroups) ? grp.userData.handGroups : [];
    if (!hands.length) return out;
    weaponPivot.updateMatrixWorld(true);
    cameraVM.updateMatrixWorld(true);
    for (const hg of hands) {
      const p = new THREE.Vector3(0, 0, 0).applyMatrix4(hg.matrixWorld).project(cameraVM);
      out.vmHands.push({
        side: hg.userData.handSide || 0,
        style: hg.userData.handStyle || "",
        visible: Boolean(weaponPivot.visible && grp.visible),
        x: Number(((p.x * 0.5 + 0.5) * w).toFixed(1)),
        y: Number(((-p.y * 0.5 + 0.5) * h).toFixed(1)),
      });
    }
    return out;
  }

  return {
    isActive: () => active,
    isGlbLoaded: () => glbLoaded,
    hasEnvMap: () => Boolean(envRenderTarget && envRenderTarget.texture && sceneVM && sceneVM.environment && sceneWorld && sceneWorld.environment),
    getVisualTelemetry,
    syncCameraPose,
    resize,
    render,
    syncWaveObjects,
    pickAim,
    getMuzzleWorldPosition,
    projectToScreen,
    spawnTracer3D,
    spawnSparks3D,
    spawnCasing3D,
    spawnHeavyOrdnance3D,
    dispose,
  };
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const payload = data || {};
  const shell = parentElement?.querySelector?.(".qa-shell");
  const canvas = parentElement?.querySelector?.(".qa-canvas");
  if (!shell || !canvas) return () => {};

  const ctx2d = typeof canvas.getContext === "function" ? canvas.getContext("2d") : null;
  if (!ctx2d) return () => {};

  const stageEl = shell.querySelector('[data-role="stage"]');
  const glCanvas = shell.querySelector('[data-role="gl-canvas"]');
  const waveLabelEl = shell.querySelector('[data-role="wave-label"]');
  const rendererBadgeEl = shell.querySelector('[data-role="renderer-badge"]');
  const scoreEl = shell.querySelector('[data-role="score"]');
  const comboEl = shell.querySelector('[data-role="combo"]');
  const accEl = shell.querySelector('[data-role="acc"]');
  const bestEl = shell.querySelector('[data-role="best"]');
  const lockHintEl = shell.querySelector('[data-role="lock-hint"]');
  const menuDrawerEl = shell.querySelector('[data-role="menu-drawer"]');
  const menuLockerEl = shell.querySelector('[data-role="menu-locker"]');
  const menuDemotionEl = shell.querySelector('[data-role="menu-demotion"]');
  const sensSliderEl = shell.querySelector('[data-role="sensitivity-slider"]');
  const sensValEl = shell.querySelector('[data-role="sensitivity-val"]');
  const rifleRowEl = shell.querySelector('[data-role="rifle-row"]');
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
  const pointerLockBtn = shell.querySelector('[data-action="pointer-lock"]');
  const menuToggleBtn = shell.querySelector('[data-action="menu-toggle"]');
  const menuCloseBtn = shell.querySelector('[data-action="menu-close"]');
  const menuLockBtn = shell.querySelector('[data-action="menu-lock"]');
  const sniperZoomBtn = shell.querySelector('[data-action="sniper-zoom"]');
  const returnToQcBtn = shell.querySelector('[data-action="return-to-qc"]');
  const rifleVarBtn = shell.querySelector('[data-action="rifle-variant"]');
  const muteBtn = shell.querySelector('[data-action="mute"]');
  const finishBtn = shell.querySelector('[data-action="finish"]');
  const startBtn = shell.querySelector('[data-action="start"]');
  const restartBtn = shell.querySelector('[data-action="restart"]');

  const policy = payload.policy === "non_violent" ? "non_violent" : "standard";
  const nv = policy === "non_violent";
  const reducedMotion = Boolean(payload.reduced_motion);
  const arcadeOnly = Boolean(payload.arcade_only);
  const activeTier = Math.max(0, Math.min(6, Number(payload.active_arcade_tier || 0)));
  const maxUnlockedTier = Math.max(activeTier, Math.min(6, Number(payload.max_unlocked_tier || activeTier)));
  const lockerWeapons = Array.isArray(payload.locker_weapons) ? payload.locker_weapons : [];
  const playableWeapons = Array.isArray(payload.weapons) && payload.weapons.length > 0
    ? payload.weapons
    : [{ tier: 0, weapon_id: "pistol", display_name: nv ? "Amber Caution Probe" : "Small Pistol", rank_title: "Trainee" }];
  const unlockedIds = new Set(playableWeapons.map((w) => w.weapon_id));
  const foley = resolveArcadeFoley(Boolean(payload.muted), nv);
  const roiWaves = payload.arcade_roi_waves || {};
  const assetUrls = payload.asset_urls || {};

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
    sniperZoom: 3.5,
    sensitivity: 1.0,
    pointerLocked: false,
    menuOpen: false,
    camYaw: 0,
    camPitch: 0,
    lookVelX: 0,
    lookVelY: 0,
    adsBlend: 0,
    hovered3d: null,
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

  let threeEngine = null;
  function updateRendererBadge() {
    if (!rendererBadgeEl) return;
    if (threeEngine && threeEngine.isActive()) {
      rendererBadgeEl.textContent = threeEngine.isGlbLoaded() ? "3D GLB" : "3D INIT";
      rendererBadgeEl.className = "qa-mode-badge is-3d";
    } else {
      rendererBadgeEl.textContent = "2D";
      rendererBadgeEl.className = "qa-mode-badge";
    }
  }

  threeEngine = createThreeArcadeEngine({
    glCanvas,
    state,
    payload,
    nv,
    reducedMotion,
    onReady: () => {
      updateRendererBadge();
      const { w, h } = resizeCanvas();
      if (threeEngine) threeEngine.resize(w, h);
    },
    onFallback: () => {
      updateRendererBadge();
    },
  });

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
    const rect = typeof canvas.getBoundingClientRect === "function" ? canvas.getBoundingClientRect() : null;
    const vw = Math.max(320, Math.floor((rect && rect.width) || 880));
    const vh = Math.max(360, Math.floor((rect && rect.height) || 540));
    const vmTel = threeEngine && typeof threeEngine.getVisualTelemetry === "function"
      ? threeEngine.getVisualTelemetry(vw, vh)
      : null;
    parentElement.__qcArcadeState = {
      phase: state.phase,
      wave: state.wave,
      weaponId: state.weaponId,
      rifleVariant: state.rifleVariant,
      policy,
      rendererMode: threeEngine && threeEngine.isActive() ? "three_3d" : "canvas_2d",
      envMapActive: Boolean(threeEngine && typeof threeEngine.hasEnvMap === "function" && threeEngine.hasEnvMap()),
      brainAtlasUrl: assetUrls.brain_atlas_glb || "",
      brainNormRadius: vmTel ? vmTel.brainNormRadius : null,
      brainWorldY: vmTel ? vmTel.brainWorldY : null,
      vmHands: vmTel ? vmTel.vmHands : [],
      scoped: isScoped(),
      adsBlend: Number(state.adsBlend.toFixed(3)),
      sniperZoom: state.sniperZoom,
      sensitivity: state.sensitivity,
      pointerLocked: state.pointerLocked,
      shotsFired: state.shotsFired,
      camYaw: Number(state.camYaw.toFixed(4)),
      camPitch: Number(state.camPitch.toFixed(4)),
      menuOpen: state.menuOpen,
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
      targets: state.targets.map((t) => ({
        id: t.id,
        label: t.label,
        rois: Array.isArray(t.rois) ? t.rois : [],
        x: t.x,
        y: t.y,
        labelX: typeof t.labelX === "number" ? t.labelX : t.x,
        labelY: typeof t.labelY === "number" ? t.labelY : t.y + t.radius + 14,
        corrupted: Boolean(t.corrupted),
      })),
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
      if (threeEngine && threeEngine.isActive()) threeEngine.resize(w, h);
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

  function renderMenuLocker() {
    if (!menuLockerEl) return;
    const list = lockerWeapons.length > 0 ? lockerWeapons : playableWeapons;
    menuLockerEl.innerHTML = "";
    list.forEach((w) => {
      const unlocked = unlockedIds.has(w.weapon_id);
      const grounded = !unlocked && Number(w.tier) <= maxUnlockedTier;
      const row = document.createElement("div");
      row.className = "qa-locker-item " + (unlocked ? "is-ready" : grounded ? "is-grounded" : "is-locked");
      const badge = unlocked ? "✅ READY" : grounded ? "⚠️ GROUNDED" : `🔒 ${w.coins_req || 0}c / ${w.min_sentinels || 0}✔`;
      row.innerHTML = `<span>T${w.tier} · ${w.display_name}</span><strong>${badge}</strong>`;
      menuLockerEl.appendChild(row);
    });
    if (menuDemotionEl) {
      if (payload.demotion_notice) {
        menuDemotionEl.hidden = false;
        menuDemotionEl.textContent = `⚠️ ${payload.demotion_notice}`;
      } else {
        menuDemotionEl.hidden = true;
      }
    }
  }

  function getPointerLockTarget() {
    return stageEl || canvas;
  }

  function isStagePointerLocked() {
    const stage = getPointerLockTarget();
    if (!stage) return false;
    const root = typeof stage.getRootNode === "function" ? stage.getRootNode() : null;
    const rootEl = root && root.pointerLockElement ? root.pointerLockElement : null;
    const docEl = typeof document !== "undefined" ? document.pointerLockElement : null;
    return Boolean(
      (rootEl && (rootEl === stage || rootEl === canvas)) ||
      (docEl && (docEl === stage || docEl === canvas)),
    );
  }

  function hasActivePointerLock() {
    if (isStagePointerLocked()) return true;
    const stage = getPointerLockTarget();
    const root = stage && typeof stage.getRootNode === "function" ? stage.getRootNode() : null;
    if (root && root.pointerLockElement) return true;
    return Boolean(typeof document !== "undefined" && document.pointerLockElement);
  }

  function setMenuOpen(open) {
    state.menuOpen = Boolean(open);
    if (menuDrawerEl) menuDrawerEl.hidden = !state.menuOpen;
    if (state.menuOpen && hasActivePointerLock() && typeof document !== "undefined" && typeof document.exitPointerLock === "function") {
      try { document.exitPointerLock(); } catch (_err) { /* ignore */ }
    }
    if (state.menuOpen) renderMenuLocker();
    updateHud();
  }

  function togglePointerLock() {
    if (typeof document === "undefined") return;
    if (hasActivePointerLock()) {
      if (typeof document.exitPointerLock === "function") {
        try { document.exitPointerLock(); } catch (_err) { /* ignore */ }
      }
      return;
    }
    const target = getPointerLockTarget();
    if (target && typeof target.requestPointerLock === "function") {
      setMenuOpen(false);
      try {
        const res = target.requestPointerLock();
        if (res && typeof res.catch === "function") res.catch(() => {});
      } catch (_err) { /* ignore */ }
    }
  }

  function toggleSniperZoom() {
    state.sniperZoom = state.sniperZoom >= 7 ? 3.5 : 8.0;
    foley.playScope(true);
    showBanner(`AWP BALLISTIC SCOPE: ${state.sniperZoom.toFixed(1)}×`, "#38bdf8", 0.9);
    updateHud();
  }

  function updateHud() {
    if (waveLabelEl) waveLabelEl.textContent = WAVE_TITLES[Math.max(0, Math.min(4, state.wave - 1))];
    if (scoreEl) scoreEl.textContent = String(state.score);
    if (comboEl) comboEl.textContent = `x${state.combo}`;
    const acc = state.shotsFired > 0 ? Math.round((state.shotsHit / state.shotsFired) * 100) : 100;
    if (accEl) accEl.textContent = `${acc}%`;
    if (bestEl) bestEl.textContent = String(Math.max(state.bestScore, state.score));
    if (muteBtn) muteBtn.textContent = foley.isMuted() ? "🔇 Muted" : "🔊 SFX";
    if (sensValEl) sensValEl.textContent = `${state.sensitivity.toFixed(1)}×`;
    if (sniperZoomBtn) sniperZoomBtn.textContent = `🔭 ${state.sniperZoom.toFixed(1)}×`;
    if (pointerLockBtn) {
      pointerLockBtn.textContent = state.pointerLocked ? "🎯 Locked (ESC)" : "🎯 FPS Lock";
      pointerLockBtn.className = "qa-btn qa-btn-ghost" + (state.pointerLocked ? " is-locked-on" : "");
    }
    if (menuLockBtn) menuLockBtn.textContent = state.pointerLocked ? "🔓 Release Lock" : "🎯 Engage Lock";
    if (lockHintEl) {
      lockHintEl.textContent = state.pointerLocked
        ? "FPS LOCK ON · LMB: Fire · RMB: ADS/Scope · F: 3.5×/8× · ESC: Unlock"
        : "LMB: Fire · RMB: ADS/Scope · F: 3.5×/8× · 1–7: Arsenal · L: FPS Lock";
    }
    if (canvas && canvas.style) {
      const fpsHideCursor = Boolean(threeEngine && threeEngine.isActive() && state.phase === "playing" && !state.menuOpen);
      canvas.style.cursor = fpsHideCursor ? "none" : "crosshair";
    }
    if (rifleRowEl) rifleRowEl.hidden = nv;
    if (rifleVarBtn) {
      rifleVarBtn.hidden = nv;
      rifleVarBtn.textContent = state.rifleVariant === "ak47" ? "🔫 AK-47 Iron" : "🔫 M4A1-S Holo";
    }
    if (returnToQcBtn) returnToQcBtn.hidden = arcadeOnly;
    updateRendererBadge();
    syncDebugSnapshot();
  }

  function toggleRifleVariant() {
    if (nv) return;
    state.rifleVariant = state.rifleVariant === "m15" ? "ak47" : "m15";
    showBanner(
      state.rifleVariant === "ak47" ? "RIFLE PATTERN: AK-47 (Walnut + Iron Sights)" : "RIFLE PATTERN: M4A1-S (EOTech Holographic Sight)",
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

  function attachRoisForWave(waveKey, entries) {
    const waveSpecs = Array.isArray(roiWaves[waveKey]) ? roiWaves[waveKey] : [];
    const byLabel = new Map(waveSpecs.map((item) => [String(item.label || ""), item]));
    return entries.map((entry, idx) => {
      const spec = byLabel.get(entry.label) || waveSpecs[idx];
      const rois = spec && Array.isArray(spec.rois) ? spec.rois.slice() : [];
      return { ...entry, rois };
    });
  }

  function spawnWave(waveNum) {
    state.wave = waveNum;
    state.targets = [];
    state.boss = null;
    if (waveNum === 1) {
      const lobes = attachRoisForWave("wave_1", [
        { label: "L Frontal",   ang: -2.62, dist: 90, corrupted: true,  hp: 44 },
        { label: "L Parietal",  ang: -1.57, dist: 90, corrupted: false, hp: 40 },
        { label: "R Frontal",   ang: -0.52, dist: 90, corrupted: false, hp: 40 },
        { label: "R Temporal",  ang:  0.52, dist: 90, corrupted: true,  hp: 44 },
        { label: "R Occipital", ang:  1.57, dist: 90, corrupted: true,  hp: 44 },
        { label: "L Temporal",  ang:  2.62, dist: 90, corrupted: true,  hp: 44 },
      ]);
      lobes.forEach((l, i) => state.targets.push({ id: `w1_${i}`, kind: "lobe", radius: 23, maxHp: l.hp, hitFlash: 0, seed: i * 1.41 + 1, scorchMarks: [], ...l }));
    } else if (waveNum === 2) {
      const lobes = attachRoisForWave("wave_2", [
        { label: "L Precentral", ang: -2.72, dist: 88, corrupted: true,  hp: 62 },
        { label: "L Precuneus",  ang: -1.96, dist: 84, corrupted: true,  hp: 62 },
        { label: "R Parietal",   ang: -1.18, dist: 84, corrupted: false, hp: 50 },
        { label: "R Precentral", ang: -0.42, dist: 88, corrupted: true,  hp: 62 },
        { label: "R Fusiform",   ang:  0.42, dist: 88, corrupted: false, hp: 50 },
        { label: "R Occipital",  ang:  1.18, dist: 86, corrupted: true,  hp: 62 },
        { label: "L Lingual",    ang:  1.96, dist: 86, corrupted: true,  hp: 62 },
        { label: "L Entorhinal", ang:  2.72, dist: 88, corrupted: true,  hp: 62 },
      ]);
      lobes.forEach((l, i) => state.targets.push({ id: `w2_${i}`, kind: "lobe", radius: 20, maxHp: l.hp, hitFlash: 0, seed: i * 1.73 + 2, scorchMarks: [], ...l }));
    } else if (waveNum === 3) {
      const nuclei = attachRoisForWave("wave_3", [
        { label: "L Hippocampus", ang: -2.64, dist: 70, corrupted: true,  hp: 90,  deep: true, shape: "hippo" },
        { label: "L Putamen",     ang: -1.86, dist: 74, corrupted: true,  hp: 90,  deep: true, shape: "ovoid" },
        { label: "R Hippocampus", ang: -0.96, dist: 70, corrupted: true,  hp: 90,  deep: true, shape: "hippo" },
        { label: "R Thalamus",    ang: -0.14, dist: 62, corrupted: false, hp: 60,  deep: true, shape: "ovoid" },
        { label: "R Caudate",     ang:  0.76, dist: 66, corrupted: true,  hp: 85,  deep: true, shape: "hippo" },
        { label: "L Thalamus",    ang:  1.57, dist: 86, corrupted: true,  hp: 95,  deep: true, shape: "stem" },
        { label: "R Putamen",     ang:  2.26, dist: 82, corrupted: false, hp: 60,  deep: true, shape: "cerebellum" },
        { label: "L Amygdala",    ang:  2.98, dist: 60, corrupted: true,  hp: 85,  deep: true, shape: "almond" },
      ]);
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
    if (threeEngine && threeEngine.isActive()) threeEngine.syncWaveObjects();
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
    if (hasActivePointerLock() && typeof document !== "undefined" && typeof document.exitPointerLock === "function") {
      try { document.exitPointerLock(); } catch (_err) { /* ignore */ }
    }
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
    state.camYaw = 0;
    state.camPitch = 0;
    setMenuOpen(false);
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
    addFloat(hitX, hitY - 14, isCrit ? `CRIT ×2! +${pts}` : `+${pts}`, isCrit ? "#7dd3fc" : "#fde047", isCrit ? 1.20 : 1.04);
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
    if (state.phase !== "playing" || state.waveClearTimer > 0 || state.menuOpen) return;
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

    const { w, h } = resizeCanvas();
    const useThree3d = Boolean(threeEngine && threeEngine.isActive());
    const x = useThree3d || state.pointerLocked ? w * 0.5 : state.mouseX;
    const y = useThree3d || state.pointerLocked ? h * 0.5 : state.mouseY;

    // Real Three.js 3D Raycast Combat Path
    if (useThree3d) {
      const pick = threeEngine.pickAim(w, h);
      const muzzlePos = threeEngine.getMuzzleWorldPosition();
      const colorInt = parseInt(String(stat.color || "#38bdf8").replace("#", ""), 16) || 0x38bdf8;
      if (stat.casings && !isScoped()) threeEngine.spawnCasing3D(wid);

      if (stat.heavy) {
        const hitPt = pick && pick.worldPoint ? pick.worldPoint : muzzlePos;
        threeEngine.spawnHeavyOrdnance3D(wid, muzzlePos, hitPt, colorInt);
        let anyHit = false;
        const worldBlastRadius = wid === "bazooka" ? 2.2 : wid === "tank" ? 2.9 : 99.0;
        for (const t of state.targets) {
          if (!t.corrupted || t.hp <= 0) continue;
          const dWorld = t.worldPos && hitPt ? t.worldPos.distanceTo(hitPt) : 0;
          if (dWorld <= worldBlastRadius) {
            const sp = t.worldPos ? threeEngine.projectToScreen(t.worldPos, w, h) : { x, y };
            applyDamageToTarget(t, stat.dmg, false, stat.color, sp.x, sp.y);
            if (t.worldPos) threeEngine.spawnSparks3D(t.worldPos, colorInt, 14);
            anyHit = true;
          }
        }
        if (state.boss && state.boss.hp > 0) {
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
          addFloat(state.boss.x, state.boss.y - 44, `HEAVY STRIKE -${stat.dmg}!`, stat.accent, 1.24);
          anyHit = true;
        }
        if (anyHit) state.shotsHit += 1;
      } else {
        const endPt = pick && pick.worldPoint ? pick.worldPoint : muzzlePos;
        threeEngine.spawnTracer3D(muzzlePos, endPt, colorInt, wid === "sniper" ? 0.22 : 0.14, wid === "sniper" ? 0.016 : 0.010);
        if (pick && pick.kind === "target" && pick.target) {
          const hitTarget = pick.target;
          const sx = pick.screenPoint ? pick.screenPoint.x : x;
          const sy = pick.screenPoint ? pick.screenPoint.y : y;
          if (!hitTarget.corrupted) {
            state.combo = 1;
            hitTarget.hitFlash = 0.9;
            state.hitMarker = 0.26;
            state.hitMarkerColor = "#fbbf24";
            state.hitMarkerCrit = false;
            foley.playPenalty();
            threeEngine.spawnSparks3D(endPt, 0xfbbf24, 12);
            addFloat(sx, sy - 16, "HEALTHY PENALTY!", "#fde047", 1.16);
            showBanner("HEALTHY PENALTY — SPARE EMERALD TISSUE! COMBO RESET", "#fde047", 1.35);
          } else {
            state.shotsHit += 1;
            const isCrit = wid === "sniper" && (Boolean(hitTarget.deep) || isScoped());
            const dmg = isCrit ? stat.dmg * 2 : stat.dmg;
            applyDamageToTarget(hitTarget, dmg, isCrit, stat.color, sx, sy);
            threeEngine.spawnSparks3D(endPt, isCrit ? 0x38bdf8 : colorInt, isCrit ? 22 : 14);
          }
        } else if (pick && (pick.kind === "boss" || pick.kind === "boss_core") && state.boss && state.boss.hp > 0) {
          state.shotsHit += 1;
          const isCrit = wid === "sniper" && (pick.kind === "boss_core" || isScoped());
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
          threeEngine.spawnSparks3D(endPt, isCrit ? 0x38bdf8 : colorInt, isCrit ? 22 : 12);
          const sx = pick.screenPoint ? pick.screenPoint.x : x;
          const sy = pick.screenPoint ? pick.screenPoint.y : y;
          addFloat(sx, sy - 16, isCrit ? `CRIT ×2! +${pts}` : `+${pts}`, isCrit ? "#7dd3fc" : "#fde047", isCrit ? 1.20 : 1.04);
        } else if (pick && pick.worldPoint) {
          threeEngine.spawnSparks3D(pick.worldPoint, 0x64748b, 6);
        }
      }

      state.targets = state.targets.filter((t) => !t.corrupted || t.hp > 0);
      checkWaveCompletion();
      updateHud();
      return;
    }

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
          addFloat(hitTarget.x, hitTarget.y - 16, "HEALTHY PENALTY!", "#fde047", 1.16);
          showBanner("HEALTHY PENALTY — SPARE EMERALD TISSUE! COMBO RESET", "#fde047", 1.35);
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
          addFloat(x, y - 16, isCrit ? `CRIT ×2! +${pts}` : `+${pts}`, isCrit ? "#7dd3fc" : "#fde047", isCrit ? 1.20 : 1.04);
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

  function computeTargetLabelBox(t, labelWidth) {
    const lw = labelWidth;
    const lh = 16;
    if (typeof t.orbitAngle === "number") {
      const ux = Math.cos(t.orbitAngle);
      const uy = Math.sin(t.orbitAngle);
      const ownR = t.radius * 1.15 + 6;
      const cx = t.x + ux * ownR + Math.tanh(ux * 2.6) * (lw * 0.5);
      const cy = t.y + uy * ownR + Math.tanh(uy * 2.6) * (lh * 0.5);
      return { cx, cy, x: cx - lw * 0.5, y: cy - lh * 0.5, w: lw, h: lh };
    }
    const cx = t.x;
    const y = t.y + t.radius + 6;
    return { cx, cy: y + lh * 0.5, x: cx - lw * 0.5, y, w: lw, h: lh };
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
        t.orbitAngle = a;
        t.x = bx + Math.cos(a) * t.dist * 1.14 * breath;
        t.y = by + Math.sin(a) * t.dist * 0.88 * breath;
      }
    } else if (state.wave === 4) {
      for (const t of state.targets) {
        t.hitFlash = Math.max(0, (t.hitFlash || 0) - dt * 6.5);
        t.orbitAngle = undefined;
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
        t.orbitAngle = a;
        t.x = state.boss.x + Math.cos(a) * t.dist;
        t.y = state.boss.y + Math.sin(a) * t.dist * 0.74;
      }
    }
    for (const t of state.targets) {
      const box = computeTargetLabelBox(t, t.label.length * 6.5 + 12);
      t.labelX = box.cx;
      t.labelY = box.cy;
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

    // Crisp HP micro-bar for damaged corrupted targets (stays clear of top-facing outward labels)
    if (t.corrupted && t.hp < t.maxHp) {
      const hpY = typeof t.orbitAngle === "number" && Math.sin(t.orbitAngle) < -0.35 ? t.radius + 6 : -t.radius - 13;
      c.fillStyle = "rgba(4, 8, 18, 0.88)";
      c.fillRect(-21, hpY, 42, 6);
      c.fillStyle = "#fb7185";
      c.fillRect(-20, hpY + 1, 40 * Math.max(0, t.hp / t.maxHp), 4);
    }
    c.restore();
  }

  function drawTargetLabel(c, t) {
    // Readable dark pill label rendered in a dedicated top pass so lobes never occlude text
    c.save();
    c.font = "700 10px system-ui, sans-serif";
    const lw = measureTextSafe(c, t.label) + 12;
    const box = computeTargetLabelBox(t, lw);
    t.labelX = box.cx;
    t.labelY = box.cy;
    roundRectPath(c, box.x, box.y, box.w, box.h, 6);
    c.fillStyle = "rgba(6, 10, 20, 0.86)";
    c.fill();
    c.strokeStyle = t.corrupted ? "rgba(251, 113, 133, 0.52)" : "rgba(52, 211, 153, 0.52)";
    c.lineWidth = 1;
    c.stroke();
    c.fillStyle = t.corrupted ? "#ffe4e6" : "#a7f3d0";
    c.textAlign = "center";
    c.fillText(t.label, box.cx, box.y + 11);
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
    // Render target label pills in a dedicated top pass (suppressed inside 3x scope)
    if (!scopedMode) {
      for (const t of state.targets) {
        drawTargetLabel(c, t);
      }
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
    const waveBaseY = state.wave === 5 && state.boss ? 42 : 12;
    const waveBh = state.waveBannerSub ? 50 : 34;

    // Dramatic Upper-Center Wave Transition Banner
    if (state.waveBannerTimer > 0 && state.waveBannerText) {
      const alpha = Math.min(1, state.waveBannerTimer * 1.8, (state.waveBannerMax - state.waveBannerTimer) * 5.0 + 0.15);
      const bw = Math.min(540, w - 40);
      const bx = (w - bw) * 0.5;
      const by = waveBaseY;

      c.save();
      c.globalAlpha = Math.max(0, Math.min(1, alpha));
      roundRectPath(c, bx, by, bw, waveBh, 9);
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

    // Upper-Center Feedback / Penalty Toast (cleanly stacked below Wave banner, zero overlap over hero brain!)
    if (state.bannerTimer > 0 && state.bannerText) {
      c.save();
      c.globalAlpha = Math.min(1, state.bannerTimer * 1.8);
      c.font = "800 12px system-ui, sans-serif";
      const tw = Math.min(w - 36, Math.max(220, measureTextSafe(c, state.bannerText) + 36));
      const bx = (w - tw) * 0.5;
      const by = state.waveBannerTimer > 0 && state.waveBannerText
        ? waveBaseY + waveBh + 8
        : waveBaseY;
      roundRectPath(c, bx, by, tw, 28, 8);
      c.fillStyle = "rgba(5, 9, 18, 0.92)";
      c.fill();
      c.strokeStyle = state.bannerColor;
      c.lineWidth = 1.6;
      c.stroke();
      c.fillStyle = state.bannerColor;
      c.textAlign = "center";
      c.fillText(state.bannerText, w * 0.5, by + 18);
      c.restore();
    }
  }

  function draw3dHudOverlay(c, w, h) {
    c.clearRect(0, 0, w, h);
    const x = w * 0.5;
    const y = h * 0.5;
    const stat = WEAPON_STATS[state.weaponId] || WEAPON_STATS.pistol;

    // Subtle ambient weapon discharge vignette flash
    if (state.ambientFlash > 0.02) {
      c.save();
      c.fillStyle = state.ambientFlashColor || "#38bdf8";
      c.globalAlpha = Math.min(0.18, state.ambientFlash * 0.28);
      c.fillRect(0, 0, w, h);
      c.restore();
    }

    // Wave 5 Boss HP Bar
    if (state.wave === 5 && state.boss && state.boss.hp > 0) {
      const bw = Math.min(460, w - 80);
      const bx = (w - bw) * 0.5;
      const by = 12;
      const hpFrac = Math.max(0, state.boss.hp / state.boss.maxHp);
      c.save();
      roundRectPath(c, bx, by, bw, 22, 6);
      c.fillStyle = "rgba(6, 10, 18, 0.86)";
      c.fill();
      roundRectPath(c, bx + 2, by + 2, Math.max(0, (bw - 4) * hpFrac), 18, 5);
      c.fillStyle = "#f43f5e";
      c.fill();
      c.strokeStyle = "rgba(244, 63, 94, 0.72)";
      c.lineWidth = 1.3;
      roundRectPath(c, bx, by, bw, 22, 6);
      c.stroke();
      c.fillStyle = "#f8fafc";
      c.font = "800 11px ui-monospace, monospace";
      c.textAlign = "center";
      c.fillText(`CATASTROPHIC SCAN MELTDOWN · ${Math.ceil(state.boss.hp)} / ${state.boss.maxHp} HP`, w * 0.5, by + 15);
      c.restore();
    }

    // High-contrast luminous floating projected score / CRIT / penalty callouts
    for (const fl of state.floats) {
      const frac = Math.max(0, fl.life / Math.max(0.01, fl.maxLife));
      const pop = frac > 0.86 ? 0.84 + ((1 - frac) / 0.14) * 0.26 : 1.0;
      const alpha = Math.min(1, frac / 0.35);
      c.save();
      c.translate(fl.x, fl.y);
      c.scale(pop, pop);
      c.globalAlpha = Math.max(0, alpha);
      c.font = `900 ${Math.round(15 * (fl.scale || 1))}px system-ui, sans-serif`;
      c.textAlign = "center";
      c.lineJoin = "round";
      c.shadowColor = "rgba(2, 6, 23, 0.96)";
      c.shadowBlur = 8;
      c.shadowOffsetX = 0;
      c.shadowOffsetY = 2;
      c.strokeStyle = "rgba(2, 6, 23, 0.96)";
      c.lineWidth = 4.2;
      c.strokeText(fl.text, 0, 0);
      c.fillStyle = fl.color || "#fde047";
      c.fillText(fl.text, 0, 0);
      c.restore();
    }

    // AWP 3.5x / 8.0x Ballistic Optical Scope (transparent lens over real zoomed 3D X-Ray Three.js viewport)
    if (isScoped()) {
      const r = Math.min(w, h) * 0.34;
      c.save();
      c.fillStyle = "rgba(2, 5, 11, 0.86)";
      c.beginPath();
      c.rect(0, 0, w, h);
      c.arc(x, y, r, 0, Math.PI * 2, true);
      c.fill("evenodd");

      c.strokeStyle = "rgba(56, 189, 248, 0.85)";
      c.lineWidth = 1.1;
      c.beginPath();
      c.moveTo(x - r, y); c.lineTo(x - 10, y);
      c.moveTo(x + 10, y); c.lineTo(x + r, y);
      c.moveTo(x, y - r); c.lineTo(x, y - 10);
      c.moveTo(x, y + 10); c.lineTo(x, y + r);
      c.stroke();

      c.fillStyle = "#bae6fd";
      for (const step of [-90, -60, -30, 30, 60, 90]) {
        c.beginPath();
        c.arc(x + step, y, 1.8, 0, Math.PI * 2);
        c.arc(x, y + step, 1.8, 0, Math.PI * 2);
        c.fill();
      }
      c.fillStyle = "#38bdf8";
      c.beginPath();
      c.arc(x, y, 2.5, 0, Math.PI * 2);
      c.fill();

      c.strokeStyle = "#090d16";
      c.lineWidth = 9;
      c.beginPath();
      c.arc(x, y, r + 4, 0, Math.PI * 2);
      c.stroke();
      c.strokeStyle = "#38bdf8";
      c.lineWidth = 2.0;
      c.beginPath();
      c.arc(x, y, r, 0, Math.PI * 2);
      c.stroke();

      const zoomTxt = nv ? `LOUPE ${state.sniperZoom.toFixed(1)}× · X-RAY` : `AWP ${state.sniperZoom.toFixed(1)}× · X-RAY · 2× CRIT [F]`;
      c.font = "700 10px ui-monospace, monospace";
      const tw = measureTextSafe(c, zoomTxt) + 18;
      const topY = Math.max(12, y - r - 28);
      roundRectPath(c, x - tw * 0.5, topY, tw, 20, 6);
      c.fillStyle = "rgba(5, 9, 18, 0.90)";
      c.fill();
      c.strokeStyle = "rgba(56, 189, 248, 0.65)";
      c.lineWidth = 1.1;
      c.stroke();
      c.fillStyle = "#bae6fd";
      c.textAlign = "center";
      c.fillText(zoomTxt, x, topY + 14);
      c.restore();
    } else if (state.adsBlend < 0.72) {
      // Dynamic CS2 crosshair (fades smoothly out when looking right down pistol tritium / EOTech iron sights)
      const hov = state.hovered3d;
      const crossColor = hov && hov.kind === "target" && hov.target
        ? (hov.target.corrupted ? "#ef4444" : "#10b981")
        : stat.color;
      c.save();
      c.globalAlpha = Math.max(0.18, 1 - state.adsBlend * 1.15);
      c.strokeStyle = crossColor;
      c.lineWidth = 1.8;
      const gap = 5 + state.recoil * 0.55;
      c.beginPath();
      c.moveTo(x - gap - 10, y); c.lineTo(x - gap, y);
      c.moveTo(x + gap, y); c.lineTo(x + gap + 10, y);
      c.moveTo(x, y - gap - 10); c.lineTo(x, y - gap);
      c.moveTo(x, y + gap); c.lineTo(x, y + gap + 10);
      c.stroke();
      c.fillStyle = "#f8fafc";
      c.beginPath();
      c.arc(x, y, 1.8, 0, Math.PI * 2);
      c.fill();
      c.restore();
    }

    // Crisp FPS Hitmarker X-ticks
    if (state.hitMarker > 0.01) {
      const hm = state.hitMarker / 0.24;
      const d0 = state.hitMarkerCrit ? 7 : 6;
      const d1 = state.hitMarkerCrit ? 16 : 13;
      c.save();
      c.globalAlpha = Math.min(1, hm * 1.4);
      c.strokeStyle = state.hitMarkerColor;
      c.lineWidth = state.hitMarkerCrit ? 2.6 : 2.0;
      c.beginPath();
      c.moveTo(x - d1, y - d1); c.lineTo(x - d0, y - d0);
      c.moveTo(x + d1, y - d1); c.lineTo(x + d0, y - d0);
      c.moveTo(x - d1, y + d1); c.lineTo(x - d0, y + d0);
      c.moveTo(x + d1, y + d1); c.lineTo(x + d0, y + d0);
      c.stroke();
      c.restore();
    }

    // Live hovered 3D anatomy target readout below crosshair
    const hov = state.hovered3d;
    if (state.phase === "playing" && hov && (hov.kind === "target" || hov.kind === "boss_core")) {
      let tag = "";
      let borderCol = "#38bdf8";
      if (hov.kind === "boss_core") {
        tag = "NEURAL CORE · 2× CRIT WEAKPOINT";
        borderCol = "#38bdf8";
      } else if (hov.target) {
        const t = hov.target;
        const roiSuffix = hov.roiName && hov.roiName !== t.label ? ` (${hov.roiName})` : "";
        tag = t.corrupted
          ? `${t.label}${roiSuffix} · ${Math.ceil(t.hp)} HP`
          : `HOLD FIRE: ${t.label}${roiSuffix} · HEALTHY`;
        borderCol = t.corrupted ? "#ef4444" : "#10b981";
      }
      if (tag) {
        c.save();
        c.font = "700 10px ui-monospace, monospace";
        const tw = measureTextSafe(c, tag) + 18;
        const ty = Math.min(h - 38, y + (isScoped() ? Math.min(w, h) * 0.34 + 12 : 24));
        const tx = Math.max(12, Math.min(w - tw - 12, x - tw * 0.5));
        roundRectPath(c, tx, ty, tw, 20, 5);
        c.fillStyle = "rgba(5, 9, 18, 0.88)";
        c.fill();
        c.strokeStyle = borderCol;
        c.lineWidth = 1.2;
        c.stroke();
        c.fillStyle = "#f8fafc";
        c.textAlign = "center";
        c.fillText(tag, tx + tw * 0.5, ty + 14);
        c.restore();
      }
    }

    drawHudBanners(c, w, h);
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
    const useThree = Boolean(threeEngine && threeEngine.isActive());

    if (state.phase === "playing") {
      if (state.waveClearTimer > 0) {
        state.waveClearTimer -= dt;
        if (state.waveClearTimer <= 0) spawnWave(state.wave + 1);
      } else {
        if (!useThree) {
          updateTargets(dt, w, h);
        } else {
          for (const t of state.targets) {
            t.hitFlash = Math.max(0, (t.hitFlash || 0) - dt * 6.5);
          }
          if (state.boss) {
            state.boss.hitFlash = Math.max(0, (state.boss.hitFlash || 0) - dt * 5.0);
            state.boss.stagger = Math.max(0, state.boss.stagger - dt);
          }
        }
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

    if (useThree) {
      threeEngine.render(dt, w, h);
      state.hovered3d = state.phase === "playing" ? threeEngine.pickAim(w, h) : null;
      draw3dHudOverlay(ctx2d, w, h);
    } else {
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
    }

    syncDebugSnapshot();

    if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
      rafId = window.requestAnimationFrame(tick);
    }
  }

  const handledEvents = new WeakSet();
  function markEventHandled(e) {
    if (!e || typeof e !== "object") return true;
    if (handledEvents.has(e)) return false;
    handledEvents.add(e);
    return true;
  }

  function isOverlayUiTarget(target) {
    if (!target || target === stageEl || target === canvas || target === glCanvas) return false;
    if (typeof target.closest === "function") {
      return Boolean(target.closest(".qa-menu-drawer, .qa-overlay, button, input"));
    }
    return false;
  }

  function onPointerLockChange() {
    state.pointerLocked = isStagePointerLocked();
    updateHud();
  }

  function onPointerLockError() {
    state.pointerLocked = false;
    updateHud();
  }

  function onPointerMove(e) {
    if (!markEventHandled(e)) return;
    if (state.menuOpen) return;
    const rect = canvas.getBoundingClientRect();
    const rw = Math.max(1, rect.width || 880);
    const rh = Math.max(1, rect.height || 540);
    if (state.pointerLocked) {
      const mx = Number(e.movementX || 0);
      const my = Number(e.movementY || 0);
      const zoomScale = isScoped() ? (state.sniperZoom >= 7 ? 0.20 : 0.36) : (state.adsBlend > 0.5 ? 0.62 : 1.0);
      const sens = 0.0022 * state.sensitivity * zoomScale;
      state.camYaw = Math.max(-0.62, Math.min(0.62, state.camYaw - mx * sens));
      state.camPitch = Math.max(-0.42, Math.min(0.42, state.camPitch - my * sens));
      state.lookVelX = Math.max(-1.5, Math.min(1.5, mx * 0.04));
      state.lookVelY = Math.max(-1.5, Math.min(1.5, my * 0.04));
      state.mouseX = rw * 0.5;
      state.mouseY = rh * 0.5;
      if (threeEngine && threeEngine.isActive()) threeEngine.syncCameraPose();
      return;
    }
    if (isOverlayUiTarget(e.target)) return;
    if (typeof e.clientX === "number" && typeof e.clientY === "number") {
      state.mouseX = e.clientX - rect.left;
      state.mouseY = e.clientY - rect.top;
    }
    if (threeEngine && threeEngine.isActive()) {
      const nx = Math.max(-0.5, Math.min(0.5, state.mouseX / rw - 0.5));
      const ny = Math.max(-0.5, Math.min(0.5, state.mouseY / rh - 0.5));
      const sensScale = Math.max(0.55, Math.min(1.4, state.sensitivity));
      const targetYaw = Math.max(-0.62, Math.min(0.62, -nx * 1.18 * sensScale));
      const targetPitch = Math.max(-0.42, Math.min(0.42, -ny * 0.78 * sensScale));
      state.lookVelX = Math.max(-1.5, Math.min(1.5, (state.camYaw - targetYaw) * 6.0));
      state.lookVelY = Math.max(-1.5, Math.min(1.5, (state.camPitch - targetPitch) * 6.0));
      state.camYaw = targetYaw;
      state.camPitch = targetPitch;
      threeEngine.syncCameraPose();
    }
  }
  function onPointerDown(e) {
    if (!markEventHandled(e)) return;
    if (state.menuOpen || isOverlayUiTarget(e.target)) return;
    if (!state.pointerLocked && typeof e.clientX === "number" && typeof e.clientY === "number") {
      const rect = canvas.getBoundingClientRect();
      const rw = Math.max(1, rect.width || 880);
      const rh = Math.max(1, rect.height || 540);
      state.mouseX = e.clientX - rect.left;
      state.mouseY = e.clientY - rect.top;
      if (threeEngine && threeEngine.isActive()) {
        const nx = Math.max(-0.5, Math.min(0.5, state.mouseX / rw - 0.5));
        const ny = Math.max(-0.5, Math.min(0.5, state.mouseY / rh - 0.5));
        const sensScale = Math.max(0.55, Math.min(1.4, state.sensitivity));
        state.camYaw = Math.max(-0.62, Math.min(0.62, -nx * 1.18 * sensScale));
        state.camPitch = Math.max(-0.42, Math.min(0.42, -ny * 0.78 * sensScale));
        threeEngine.syncCameraPose();
      }
    }
    if (e.button === 2) {
      state.rmbDown = true;
      if (state.weaponId === "sniper") foley.playScope(true);
      syncDebugSnapshot();
      return;
    }
    if (e.button === 0) {
      // Never swallow LMB shots: fire immediately down the center reticle (or 2D cursor)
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
    if (!markEventHandled(e)) return;
    if (isScoped()) {
      e.preventDefault();
      toggleSniperZoom();
      return;
    }
    if (playableWeapons.length <= 1) return;
    e.preventDefault();
    const cur = playableWeapons.findIndex((w) => w.weapon_id === state.weaponId);
    const next = (cur + (e.deltaY > 0 ? 1 : -1) + playableWeapons.length) % playableWeapons.length;
    equipWeapon(playableWeapons[next].weapon_id);
  }
  function onDocumentPointerMove(e) {
    if (!state.pointerLocked) return;
    onPointerMove(e);
  }
  function onKeyDown(e) {
    if (!markEventHandled(e)) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const tag = e.target && e.target.tagName ? String(e.target.tagName).toUpperCase() : "";
    if (tag === "TEXTAREA" || (tag === "INPUT" && String(e.target.type || "").toLowerCase() !== "range")) return;
    if (e.key === "Shift") {
      if (!state.shiftDown && state.weaponId === "sniper") foley.playScope(true);
      state.shiftDown = true;
      syncDebugSnapshot();
    } else if (e.key === "l" || e.key === "L") {
      togglePointerLock();
    } else if (e.key === "f" || e.key === "F") {
      toggleSniperZoom();
    } else if (e.key === "v" || e.key === "V") {
      toggleRifleVariant();
    } else if (e.key === "m" || e.key === "M") {
      foley.setMuted(!foley.isMuted());
      updateHud();
    } else if (e.key === "Escape" && state.menuOpen) {
      setMenuOpen(false);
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
  const onMenuToggleClick = () => setMenuOpen(!state.menuOpen);
  const onMenuCloseClick = () => setMenuOpen(false);
  const onSensInput = (e) => {
    const val = Number(e?.target?.value ?? 1.0);
    if (!Number.isNaN(val)) {
      state.sensitivity = Math.max(0.3, Math.min(2.5, val));
      updateHud();
    }
  };
  const onReturnToQcClick = () => {
    if (arcadeOnly) return;
    if (typeof setTriggerValue === "function") {
      setTriggerValue("arcade_action", { action: "return_to_qc", action_id: makeRoundId() });
    }
  };

  const lockRoot = stageEl && typeof stageEl.getRootNode === "function" ? stageEl.getRootNode() : null;
  const hasSeparateShadowRoot = Boolean(lockRoot && lockRoot !== document && typeof lockRoot.addEventListener === "function");

  canvas.addEventListener("pointermove", onPointerMove);
  canvas.addEventListener("pointerdown", onPointerDown);
  if (stageEl && stageEl !== canvas) {
    stageEl.addEventListener("pointermove", onPointerMove);
    stageEl.addEventListener("pointerdown", onPointerDown);
    stageEl.addEventListener("contextmenu", onContextMenu);
    stageEl.addEventListener("wheel", onWheel, { passive: false });
  }
  if (typeof window !== "undefined") {
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("keydown", onKeyDown);
  }
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("pointerlockchange", onPointerLockChange);
    document.addEventListener("pointerlockerror", onPointerLockError);
    document.addEventListener("pointermove", onDocumentPointerMove);
  }
  if (hasSeparateShadowRoot) {
    lockRoot.addEventListener("pointerlockchange", onPointerLockChange);
  }
  canvas.addEventListener("contextmenu", onContextMenu);
  canvas.addEventListener("wheel", onWheel, { passive: false });
  shell.addEventListener("keydown", onKeyDown);
  if (typeof window !== "undefined") window.addEventListener("keyup", onKeyUp);
  if (pointerLockBtn) pointerLockBtn.addEventListener("click", togglePointerLock);
  if (menuLockBtn) menuLockBtn.addEventListener("click", togglePointerLock);
  if (menuToggleBtn) menuToggleBtn.addEventListener("click", onMenuToggleClick);
  if (menuCloseBtn) menuCloseBtn.addEventListener("click", onMenuCloseClick);
  if (sensSliderEl) sensSliderEl.addEventListener("input", onSensInput);
  if (sniperZoomBtn) sniperZoomBtn.addEventListener("click", toggleSniperZoom);
  if (returnToQcBtn) returnToQcBtn.addEventListener("click", onReturnToQcClick);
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
  renderMenuLocker();
  updateHud();
  if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
    rafId = window.requestAnimationFrame(tick);
  }

  return () => {
    if (rafId && typeof window !== "undefined" && typeof window.cancelAnimationFrame === "function") {
      window.cancelAnimationFrame(rafId);
    }
    if (threeEngine) threeEngine.dispose();
    if (typeof document !== "undefined") {
      if (typeof document.removeEventListener === "function") {
        document.removeEventListener("pointerlockchange", onPointerLockChange);
        document.removeEventListener("pointerlockerror", onPointerLockError);
        document.removeEventListener("pointermove", onDocumentPointerMove);
      }
      if (hasActivePointerLock() && typeof document.exitPointerLock === "function") {
        try { document.exitPointerLock(); } catch (_err) { /* ignore */ }
      }
    }
    if (hasSeparateShadowRoot && typeof lockRoot.removeEventListener === "function") {
      lockRoot.removeEventListener("pointerlockchange", onPointerLockChange);
    }
    canvas.removeEventListener("pointermove", onPointerMove);
    canvas.removeEventListener("pointerdown", onPointerDown);
    if (stageEl && stageEl !== canvas) {
      stageEl.removeEventListener("pointermove", onPointerMove);
      stageEl.removeEventListener("pointerdown", onPointerDown);
      stageEl.removeEventListener("contextmenu", onContextMenu);
      stageEl.removeEventListener("wheel", onWheel);
    }
    if (typeof window !== "undefined") {
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("keydown", onKeyDown);
    }
    canvas.removeEventListener("contextmenu", onContextMenu);
    canvas.removeEventListener("wheel", onWheel);
    shell.removeEventListener("keydown", onKeyDown);
    if (typeof window !== "undefined") window.removeEventListener("keyup", onKeyUp);
    if (pointerLockBtn) pointerLockBtn.removeEventListener("click", togglePointerLock);
    if (menuLockBtn) menuLockBtn.removeEventListener("click", togglePointerLock);
    if (menuToggleBtn) menuToggleBtn.removeEventListener("click", onMenuToggleClick);
    if (menuCloseBtn) menuCloseBtn.removeEventListener("click", onMenuCloseClick);
    if (sensSliderEl) sensSliderEl.removeEventListener("input", onSensInput);
    if (sniperZoomBtn) sniperZoomBtn.removeEventListener("click", toggleSniperZoom);
    if (returnToQcBtn) returnToQcBtn.removeEventListener("click", onReturnToQcClick);
    if (rifleVarBtn) rifleVarBtn.removeEventListener("click", toggleRifleVariant);
    if (muteBtn) muteBtn.removeEventListener("click", onMuteClick);
    if (finishBtn) finishBtn.removeEventListener("click", onFinishClick);
    if (startBtn) startBtn.removeEventListener("click", startNewRun);
    if (restartBtn) restartBtn.removeEventListener("click", startNewRun);
    foley.close();
  };
}
"""


def _resolve_arcade_foley_js() -> str:
    """Return shared Web Audio foley JS from ``gamification.audio_foley`` when available.

    Falls back cleanly to the minimal silent no-op stub if
    ``gamification.audio_foley`` is not present or does not expose a non-empty
    ``SHARED_AUDIO_FOLEY_JS`` string.
    """
    try:
        audio_mod = importlib.import_module("gamification.audio_foley")
    except Exception:  # noqa: BLE001
        return _FALLBACK_ARCADE_FOLEY_JS

    shared_js = getattr(audio_mod, "SHARED_AUDIO_FOLEY_JS", None)
    if isinstance(shared_js, str) and shared_js.strip():
        return shared_js.strip()
    return _FALLBACK_ARCADE_FOLEY_JS


def build_arcade_js(*, foley_js: str | None = None) -> str:
    """Assemble the complete offline ESM JS bundle for Standalone Arcade.

    Args:
        foley_js: Optional procedural Web Audio foley JS snippet override. When
            ``None``, resolves automatically via :func:`_resolve_arcade_foley_js`.

    Returns:
        Self-contained ES module JavaScript string for Streamlit v2 components.
    """
    resolved_foley = foley_js.strip() if isinstance(foley_js, str) and foley_js.strip() else _resolve_arcade_foley_js()
    return f"{_ARCADE_PREAMBLE_JS}\n{resolved_foley}\n{_ARCADE_RUNTIME_JS}"


ARCADE_JS = build_arcade_js()

# Backward-compatible aliases retained for existing callers and unit tests.
STANDALONE_ARCADE_HTML = ARCADE_HTML
STANDALONE_ARCADE_CSS = ARCADE_CSS
STANDALONE_ARCADE_JS = ARCADE_JS

__all__ = [
    "ARCADE_CSS",
    "ARCADE_HTML",
    "ARCADE_JS",
    "STANDALONE_ARCADE_CSS",
    "STANDALONE_ARCADE_HTML",
    "STANDALONE_ARCADE_JS",
    "_resolve_arcade_foley_js",
    "build_arcade_js",
]
