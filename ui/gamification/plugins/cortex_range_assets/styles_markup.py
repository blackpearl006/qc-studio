"""HTML markup and responsive isolated CSS assets for the Cortex Range FPS viewport."""

from __future__ import annotations

CORTEX_RANGE_HTML = """\
<div class="cr-shell" data-el="shell" role="region" aria-label="Cortex Range FPS Neuro-QC Viewport">
  <div class="cr-topbar">
    <div class="cr-status-pill is-clear" data-el="status-pill" title="ALL CLEAR (PASS) — Pending Confirm">
      <span class="cr-status-dot"></span>
      <span data-el="status-text">ALL CLEAR</span>
    </div>
    <div class="cr-metrics">
      <span class="cr-pill cr-coins" data-el="coins-pill" title="Calibration &amp; QC Coins">🪙0</span>
      <span class="cr-pill cr-calib" data-el="calib-pill" title="Calibration Standing: CALIBRATED">CALIB</span>
      <span class="cr-pill cr-streak" data-el="streak-pill" title="Clean Streak">🔥0</span>
      <div class="cr-split-group" role="group" aria-label="Split width">
        <button type="button" class="cr-mini-btn" data-ratio="0.35" title="35% split width">35</button>
        <button type="button" class="cr-mini-btn" data-ratio="0.42" title="42% split width">42</button>
        <button type="button" class="cr-mini-btn" data-ratio="0.50" title="50% split width">50</button>
      </div>
      <button type="button" class="cr-mini-btn" data-act="toggle-mute" data-el="mute-btn" title="Mute / Unmute audio (M)">🔊</button>
    </div>
  </div>

  <div class="cr-cam-bar">
    <div class="cr-cam-left">
      <div class="cr-btn-group" data-el="cam-group" role="group" aria-label="Camera views">
        <button type="button" class="cr-cam-btn is-active" data-cam="lateral" title="Lateral view (Q/E)">Lat</button>
        <button type="button" class="cr-cam-btn" data-cam="medial" title="Medial wall view (Q/E)">Med</button>
        <button type="button" class="cr-cam-btn" data-cam="superior" title="Superior view (Q/E)">Sup</button>
        <button type="button" class="cr-cam-btn" data-cam="inferior" title="Inferior view (Q/E)">Inf</button>
      </div>
      <div class="cr-btn-group" data-el="hemi-group" role="group" aria-label="Hemisphere selector">
        <button type="button" class="cr-cam-btn is-active" data-hemi="dual" title="Both hemispheres (X)">Dual</button>
        <button type="button" class="cr-cam-btn" data-hemi="lh" title="Left hemisphere (X)">LH</button>
        <button type="button" class="cr-cam-btn" data-hemi="rh" title="Right hemisphere (X)">RH</button>
      </div>
      <div class="cr-lobe-wrap" data-el="lobe-group">
        <select class="cr-lobe-select" data-el="lobe-select" aria-label="Lobe focus zoom" title="Zoom to cortical lobe">
          <option value="all">Lobe: All</option>
          <option value="frontal">Frontal</option>
          <option value="temporal">Temporal</option>
          <option value="parietal">Parietal</option>
          <option value="occipital">Occipital</option>
        </select>
      </div>
      <span class="cr-mode-tag" data-el="mode-tag" hidden>6 Artifact Drones · Orbit</span>
    </div>
    <div class="cr-cam-right">
      <button type="button" class="cr-cam-btn cr-atlas-btn" data-act="toggle-atlas" data-el="atlas-btn" title="Toggle vivid FreeSurfer Desikan-Killiany atlas colors" aria-pressed="false" hidden>Atlas</button>
      <button type="button" class="cr-cam-btn cr-xray-btn" data-act="toggle-xray" data-el="xray-btn" hidden>X-Ray</button>
      <button type="button" class="cr-cam-btn" data-act="toggle-rifle-variant" data-el="rifle-btn" title="Switch M15 / AK-47 silhouette" hidden>M15</button>
      <button type="button" class="cr-cam-btn" data-act="toggle-scope" data-el="scope-btn" title="Optical Sniper Scope (RMB / Shift)">Scope</button>
      <span class="cr-engine-badge" data-el="engine-badge">WebGL2 PBR</span>
    </div>
  </div>

  <div class="cr-stage" data-el="stage">
    <canvas class="cr-gl-canvas" data-el="gl-canvas"></canvas>
    <canvas class="cr-2d-canvas" data-el="fb-canvas" hidden></canvas>
    <canvas class="cr-hud-canvas" data-el="hud-canvas"></canvas>
    <div class="cr-sentinel-banner" data-el="sentinel-banner" hidden></div>
    <div class="cr-mic-toast" data-el="mic-toast" hidden></div>
    <div class="cr-stage-hint" data-el="stage-hint">Drag: Orbit · Click: Flag · RMB: Scope · T: Radio · Z: Undo</div>
  </div>

  <div class="cr-arsenal">
    <div class="cr-weapon-row" data-el="weapon-row"></div>
    <div class="cr-heavy-row" data-el="heavy-row"></div>
  </div>

  <div class="cr-footer">
    <div class="cr-chips" data-el="chips"></div>
    <div class="cr-commit-row">
      <div class="cr-dwell-wrap">
        <div class="cr-dwell-track"><div class="cr-dwell-fill" data-el="dwell-fill"></div></div>
        <span class="cr-dwell-label" data-el="dwell-label">Inspecting...</span>
      </div>
      <div class="cr-action-btns">
        <button type="button" class="cr-ptt-btn" data-act="toggle-ptt" data-el="ptt-btn" title="Walkie-Talkie Voice Note (Hold T or click)">📻 PTT [T]</button>
        <button type="button" class="cr-undo-btn" data-act="undo" data-el="undo-btn" title="Undo last shot (Z)">↩ Undo</button>
        <button type="button" class="cr-confirm-btn" data-act="confirm-next" data-el="confirm-btn">✅ CONFIRM CLEAR ↵</button>
      </div>
    </div>
  </div>
</div>
"""

CORTEX_RANGE_CSS = """\
.cr-shell {
  font-family: var(--st-font, "Inter", system-ui, -apple-system, sans-serif);
  background: radial-gradient(circle at 50% 0%, #101c33 0%, #070b14 78%);
  color: #e2e8f0;
  border: 1px solid rgba(56, 189, 248, 0.24);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 12px 32px rgba(2, 6, 23, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.06);
  user-select: none;
  -webkit-user-select: none;
  box-sizing: border-box;
  width: 100%;
  container-type: inline-size;
  container-name: crshell;
}
.cr-shell [hidden] {
  display: none !important;
}
.cr-topbar {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 5px 8px;
  background: rgba(15, 23, 42, 0.90);
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}
.cr-status-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.03em;
  text-transform: uppercase;
  white-space: nowrap;
  flex-shrink: 0;
  border: 1px solid rgba(16, 185, 129, 0.45);
  background: rgba(16, 185, 129, 0.14);
  color: #6ee7b7;
}
.cr-status-pill.is-uncertain {
  border-color: rgba(245, 158, 11, 0.55);
  background: rgba(245, 158, 11, 0.16);
  color: #fcd34d;
}
.cr-status-pill.is-fail {
  border-color: rgba(239, 68, 68, 0.6);
  background: rgba(239, 68, 68, 0.18);
  color: #fca5a5;
}
.cr-status-pill.is-confirmed {
  border-color: rgba(52, 211, 153, 0.75);
  background: rgba(16, 185, 129, 0.28);
  color: #d1fae5;
}
.cr-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  box-shadow: 0 0 8px currentColor;
}
.cr-metrics {
  display: flex;
  align-items: center;
  gap: 3px;
  flex-wrap: nowrap;
  min-width: 0;
}
.cr-pill {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 5px;
  border-radius: 5px;
  background: rgba(30, 41, 59, 0.85);
  border: 1px solid rgba(148, 163, 184, 0.2);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.cr-coins { color: #fde047; border-color: rgba(250, 204, 21, 0.3); }
.cr-calib { color: #6ee7b7; }
.cr-calib.is-watch { color: #fde047; border-color: rgba(250, 204, 21, 0.35); }
.cr-calib.is-remediation { color: #fdba74; border-color: rgba(249, 115, 22, 0.45); }
.cr-calib.is-escalated { color: #fca5a5; border-color: rgba(239, 68, 68, 0.55); }
.cr-streak { color: #fb923c; }
.cr-split-group, .cr-btn-group {
  display: inline-flex;
  align-items: center;
  background: rgba(15, 23, 42, 0.85);
  border: 1px solid rgba(148, 163, 184, 0.2);
  border-radius: 5px;
  overflow: hidden;
  flex-shrink: 0;
}
.cr-mini-btn, .cr-cam-btn {
  appearance: none;
  border: none;
  background: transparent;
  color: #cbd5e1;
  font-size: 10px;
  font-weight: 600;
  padding: 3px 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: background 120ms ease, color 120ms ease;
}
.cr-mini-btn:hover, .cr-cam-btn:hover {
  background: rgba(56, 189, 248, 0.16);
  color: #f8fafc;
}
.cr-mini-btn.is-active, .cr-cam-btn.is-active {
  background: rgba(14, 165, 233, 0.32);
  color: #e0f2fe;
}
.cr-cam-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 3px 4px;
  padding: 4px 7px;
  background: rgba(9, 14, 26, 0.88);
  border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}
.cr-cam-left {
  display: flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
  flex-wrap: wrap;
}
.cr-cam-right {
  display: flex;
  align-items: center;
  gap: 3px;
  flex-shrink: 0;
  margin-left: auto;
}
.cr-lobe-wrap {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}
.cr-lobe-select {
  appearance: auto;
  background: rgba(15, 23, 42, 0.92);
  color: #cbd5e1;
  border: 1px solid rgba(148, 163, 184, 0.25);
  border-radius: 5px;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 4px;
  cursor: pointer;
  max-width: 74px;
}
.cr-lobe-select:focus {
  outline: 1px solid rgba(56, 189, 248, 0.65);
}
.cr-mode-tag {
  font-size: 10px;
  font-weight: 700;
  color: #7dd3fc;
  letter-spacing: 0.02em;
  white-space: nowrap;
}
.cr-atlas-btn {
  border: 1px solid rgba(148, 163, 184, 0.25);
  border-radius: 999px;
  padding: 2px 6px;
}
.cr-atlas-btn.is-active {
  background: rgba(168, 85, 247, 0.34);
  border-color: rgba(192, 132, 252, 0.72);
  color: #f3e8ff;
  box-shadow: 0 0 8px rgba(168, 85, 247, 0.28);
}
.cr-xray-btn.is-active {
  background: rgba(56, 189, 248, 0.35);
  color: #7dd3fc;
}
.cr-engine-badge {
  font-size: 9px;
  font-weight: 700;
  padding: 2px 5px;
  border-radius: 4px;
  background: rgba(16, 185, 129, 0.14);
  border: 1px solid rgba(16, 185, 129, 0.35);
  color: #6ee7b7;
  letter-spacing: 0.03em;
  white-space: nowrap;
}
.cr-engine-badge.is-fallback {
  background: rgba(245, 158, 11, 0.14);
  border-color: rgba(245, 158, 11, 0.38);
  color: #fcd34d;
}
.cr-stage {
  position: relative;
  width: 100%;
  height: 375px;
  background: radial-gradient(ellipse at 50% 42%, #13223d 0%, #091122 52%, #04070e 100%);
  overflow: hidden;
  cursor: crosshair;
  touch-action: none;
}
.cr-stage.is-orbiting { cursor: grabbing; }
.cr-stage.is-scoped { cursor: none; }
.cr-gl-canvas, .cr-2d-canvas, .cr-hud-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
}
.cr-hud-canvas { pointer-events: none; z-index: 3; }
.cr-gl-canvas, .cr-2d-canvas { z-index: 1; }
.cr-sentinel-banner {
  position: absolute;
  top: 10px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 6;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.03em;
  backdrop-filter: blur(8px);
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.45);
  pointer-events: none;
  white-space: nowrap;
}
.cr-sentinel-banner.is-pass {
  background: rgba(6, 78, 59, 0.9);
  border: 1px solid #34d399;
  color: #d1fae5;
}
.cr-sentinel-banner.is-miss {
  background: rgba(127, 29, 29, 0.92);
  border: 1px solid #f87171;
  color: #fee2e2;
}
.cr-mic-toast {
  position: absolute;
  bottom: 28px;
  left: 92px;
  right: 10px;
  z-index: 7;
  padding: 5px 9px;
  border-radius: 7px;
  background: rgba(15, 23, 42, 0.94);
  border: 1px solid rgba(250, 204, 21, 0.55);
  color: #fef08a;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.3;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.5);
}
.cr-stage-hint {
  position: absolute;
  left: 94px;
  right: 10px;
  bottom: 7px;
  z-index: 4;
  text-align: right;
  font-size: 9.5px;
  color: rgba(203, 213, 225, 0.72);
  pointer-events: none;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.92);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition: opacity 400ms ease;
}
.cr-stage-hint.is-faded {
  opacity: 0;
}
.cr-arsenal {
  padding: 5px 8px 4px;
  background: rgba(10, 15, 29, 0.94);
  border-top: 1px solid rgba(148, 163, 184, 0.16);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.cr-weapon-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 4px;
}
.cr-weapon-btn {
  appearance: none;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
  padding: 4px 6px;
  border-radius: 7px;
  border: 1px solid rgba(148, 163, 184, 0.22);
  background: rgba(20, 29, 49, 0.85);
  color: #e2e8f0;
  cursor: pointer;
  text-align: left;
  transition: transform 90ms ease, border-color 120ms ease, background 120ms ease;
}
.cr-weapon-btn:hover {
  border-color: rgba(56, 189, 248, 0.55);
  background: rgba(30, 41, 69, 0.95);
}
.cr-weapon-btn.is-equipped {
  border-color: var(--accent, #38bdf8);
  background: linear-gradient(180deg, rgba(30, 41, 70, 0.96), rgba(15, 23, 42, 0.96));
  box-shadow: 0 0 0 1px var(--accent, #38bdf8), 0 0 14px rgba(56, 189, 248, 0.22);
  transform: translateY(-1px);
}
.cr-weapon-top {
  display: flex;
  align-items: center;
  gap: 4px;
  width: 100%;
}
.cr-weapon-slot {
  font-size: 9.5px;
  font-weight: 800;
  color: var(--accent, #38bdf8);
  letter-spacing: 0.03em;
  flex-shrink: 0;
}
.cr-weapon-name {
  font-size: 11px;
  font-weight: 700;
  line-height: 1.15;
  white-space: nowrap;
}
.cr-weapon-role {
  font-size: 9px;
  color: #94a3b8;
  font-weight: 600;
  white-space: nowrap;
}
.cr-heavy-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 4px;
}
.cr-heavy-pill {
  appearance: none;
  border: 1px solid rgba(148, 163, 184, 0.2);
  background: rgba(15, 23, 42, 0.78);
  color: #cbd5e1;
  border-radius: 6px;
  padding: 3px 4px;
  font-size: 10px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
  text-align: center;
}
.cr-heavy-pill:hover {
  border-color: rgba(249, 115, 22, 0.55);
  color: #fff7ed;
}
.cr-heavy-pill.is-active {
  border-color: #f97316;
  background: rgba(249, 115, 22, 0.22);
  color: #fed7aa;
}
.cr-footer {
  padding: 5px 8px 7px;
  background: rgba(7, 11, 20, 0.96);
  border-top: 1px solid rgba(148, 163, 184, 0.14);
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.cr-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-height: 20px;
  max-height: 52px;
  overflow-y: auto;
}
.cr-chip-empty {
  font-size: 10.5px;
  color: #6ee7b7;
  font-weight: 600;
}
.cr-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  border: 1px solid rgba(239, 68, 68, 0.45);
  background: rgba(239, 68, 68, 0.18);
  color: #fecaca;
}
.cr-chip.is-uncertain {
  border-color: rgba(245, 158, 11, 0.5);
  background: rgba(245, 158, 11, 0.18);
  color: #fde68a;
}
.cr-chip-x {
  appearance: none;
  border: none;
  background: transparent;
  color: inherit;
  font-weight: 800;
  cursor: pointer;
  padding: 0 2px;
  line-height: 1;
}
.cr-commit-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.cr-dwell-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
}
.cr-dwell-track {
  flex: 1;
  height: 5px;
  border-radius: 999px;
  background: rgba(30, 41, 59, 0.95);
  overflow: hidden;
  border: 1px solid rgba(148, 163, 184, 0.18);
}
.cr-dwell-fill {
  height: 100%;
  width: 0%;
  background: linear-gradient(90deg, #f59e0b, #10b981);
  transition: width 120ms linear;
}
.cr-dwell-fill.is-armed {
  background: linear-gradient(90deg, #10b981, #34d399);
  box-shadow: 0 0 10px rgba(16, 185, 129, 0.7);
}
.cr-dwell-label {
  font-size: 10px;
  font-weight: 700;
  color: #94a3b8;
  min-width: 96px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.cr-dwell-label.is-armed { color: #6ee7b7; }
.cr-action-btns {
  display: grid;
  grid-template-columns: auto auto minmax(0, 1fr);
  gap: 4px;
}
.cr-ptt-btn, .cr-undo-btn, .cr-confirm-btn {
  appearance: none;
  border-radius: 7px;
  padding: 6px 7px;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
  border: 1px solid rgba(148, 163, 184, 0.25);
  background: rgba(30, 41, 59, 0.92);
  color: #e2e8f0;
  transition: background 120ms ease, border-color 120ms ease, transform 80ms ease;
}
.cr-ptt-btn.is-recording {
  border-color: #ef4444;
  background: rgba(220, 38, 38, 0.34);
  color: #fecaca;
  box-shadow: 0 0 14px rgba(239, 68, 68, 0.45);
}
.cr-undo-btn:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}
.cr-confirm-btn {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  border-color: rgba(16, 185, 129, 0.55);
  background: linear-gradient(135deg, rgba(6, 95, 70, 0.92), rgba(5, 150, 105, 0.92));
  color: #ecfdf5;
}
.cr-confirm-btn.is-waiting {
  border-color: rgba(245, 158, 11, 0.45);
  background: rgba(51, 65, 85, 0.85);
  color: #fde68a;
}
.cr-confirm-btn.is-flagged {
  border-color: rgba(239, 68, 68, 0.65);
  background: linear-gradient(135deg, rgba(153, 27, 27, 0.92), rgba(220, 38, 38, 0.9));
  color: #fef2f2;
}
.cr-confirm-btn:hover { transform: translateY(-1px); }

@container crshell (max-width: 360px) {
  .cr-engine-badge {
    display: none;
  }
  .cr-cam-bar {
    padding: 3px 6px;
    gap: 2px 3px;
  }
  .cr-cam-btn, .cr-mini-btn {
    padding: 2px 4px;
    font-size: 9.5px;
  }
  .cr-lobe-select {
    max-width: 68px;
    font-size: 9.5px;
    padding: 2px 3px;
  }
  .cr-ptt-btn, .cr-undo-btn, .cr-confirm-btn {
    padding: 5px 5px;
    font-size: 10px;
  }
}
.cr-shell.is-compact .cr-engine-badge {
  display: none;
}
.cr-shell.is-compact .cr-cam-btn,
.cr-shell.is-compact .cr-mini-btn {
  padding: 2px 4px;
  font-size: 9.5px;
}
.cr-shell.is-compact .cr-ptt-btn,
.cr-shell.is-compact .cr-undo-btn,
.cr-shell.is-compact .cr-confirm-btn {
  padding: 5px 5px;
  font-size: 10px;
}
"""

__all__ = ["CORTEX_RANGE_HTML", "CORTEX_RANGE_CSS"]
