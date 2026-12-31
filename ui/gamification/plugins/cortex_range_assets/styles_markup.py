"""Minimal Nolan/CS2 tactical HUD markup and isolated CSS for Cortex Range FPS."""

from __future__ import annotations

CORTEX_RANGE_HTML = """\
<div class="cr-shell" data-el="shell" role="region" aria-label="Cortex Range FPS Neuro-QC Viewport">
  <div class="cr-stage" data-el="stage" tabindex="0">
    <canvas class="cr-nv-canvas" data-el="nv-canvas" hidden></canvas>
    <canvas class="cr-gl-canvas" data-el="gl-canvas"></canvas>
    <canvas class="cr-2d-canvas" data-el="fb-canvas" hidden></canvas>
    <canvas class="cr-hud-canvas" data-el="hud-canvas"></canvas>

    <!-- Minimal Top-Left Tactical Telemetry -->
    <div class="cr-hud-tl" data-el="hud-top-left">
      <div class="cr-status-pill is-clear" data-el="status-pill" title="Scan QC Status">
        <span class="cr-status-dot"></span>
        <span data-el="status-text">ALL CLEAR</span>
      </div>
      <span class="cr-hud-meta" data-el="coins-pill" title="QC &amp; Calibration Coins">🪙 0</span>
      <span class="cr-hud-meta cr-view-tag" data-el="view-tag" title="Synced Anatomical View">DUAL 3D</span>
    </div>

    <!-- Single Minimal Top-Right Menu Trigger -->
    <div class="cr-hud-tr">
      <button type="button" class="cr-menu-trigger" data-act="toggle-menu" data-el="menu-btn" aria-expanded="false" title="Open Range Menu (Tab)">☰ MENU</button>
    </div>

    <!-- Sleek 1-Tap In-Range Same-Subject View Switcher Strip (auto-hides when <= 1 view tab) -->
    <div class="cr-view-strip" data-el="view-strip" role="group" aria-label="Subject Views" hidden>
      <button type="button" class="cr-view-arrow" data-view-step="-1" title="Previous Subject View (Q / Wheel Up)" aria-label="Previous Subject View">‹</button>
      <div class="cr-view-pills" data-el="view-pills"></div>
      <button type="button" class="cr-view-arrow" data-view-step="1" title="Next Subject View (E / Wheel Down)" aria-label="Next Subject View">›</button>
    </div>

    <!-- Transient Overlays -->
    <div class="cr-sentinel-banner" data-el="sentinel-banner" hidden></div>
    <div class="cr-target-lock" data-el="target-lock" hidden></div>
    <div class="cr-mic-toast" data-el="mic-toast" hidden></div>
    <div class="cr-aim-cue" data-el="aim-cue">Q/E VIEW · LMB FIRE · RMB ADS · TAB MENU</div>

    <!-- Minimal Bottom Translucent Weapon Strip + PTT Icon -->
    <div class="cr-bottom-bar" data-el="bottom-bar">
      <div class="cr-weapon-strip" data-el="weapon-row" role="group" aria-label="Weapon Slots"></div>
      <button type="button" class="cr-ptt-pill" data-act="toggle-ptt" data-el="ptt-btn" title="Walkie-Talkie Voice Note (Hold T or click)">📻 T</button>
    </div>

    <!-- Dark Glassmorphic [ ☰ MENU ] Drawer -->
    <aside class="cr-drawer" data-el="menu-drawer" aria-label="Range Settings Menu" hidden>
      <div class="cr-drawer-head">
        <span class="cr-drawer-title">CORTEX RANGE</span>
        <button type="button" class="cr-drawer-close" data-act="close-menu" aria-label="Close Menu">✕</button>
      </div>

      <div class="cr-drawer-body">
        <div class="cr-sec">
          <div class="cr-sec-lbl">Rifle Variant (Slot 2)</div>
          <div class="cr-seg" role="group" aria-label="Rifle Variant">
            <button type="button" class="cr-seg-btn is-active" data-rifle="m15">M4A1-S</button>
            <button type="button" class="cr-seg-btn" data-rifle="ak47">AK-47</button>
          </div>
        </div>

        <div class="cr-sec">
          <div class="cr-sec-lbl">Heavy Ordnance (4 / 5–7)</div>
          <div class="cr-seg cr-seg-4" data-el="heavy-row" role="group" aria-label="Heavy Ordnance"></div>
        </div>

        <div class="cr-sec">
          <div class="cr-sec-lbl">3D Renderer</div>
          <div class="cr-seg" role="group" aria-label="3D Renderer">
            <button type="button" class="cr-seg-btn is-active" data-renderer="three">3D Mesh</button>
            <button type="button" class="cr-seg-btn" data-renderer="niivue">NiiVue 3D</button>
          </div>
        </div>

        <div class="cr-sec">
          <div class="cr-sec-lbl">Surface Shading</div>
          <div class="cr-seg" role="group" aria-label="Surface Shading">
            <button type="button" class="cr-seg-btn is-active" data-shading="clinical">Clinical Cortex</button>
            <button type="button" class="cr-seg-btn" data-shading="dk_atlas">DK Atlas</button>
          </div>
        </div>

        <div class="cr-sec" data-el="view-sec">
          <div class="cr-sec-lbl">Anatomical View</div>
          <div class="cr-seg cr-seg-3" role="group" aria-label="Anatomical View">
            <button type="button" class="cr-seg-btn is-active" data-view="sync">Tab Sync</button>
            <button type="button" class="cr-seg-btn" data-view="Overview">Dual 3D</button>
            <button type="button" class="cr-seg-btn" data-view="lh.pial.left">LH Lat</button>
            <button type="button" class="cr-seg-btn" data-view="lh.pial.right">LH Med</button>
            <button type="button" class="cr-seg-btn" data-view="rh.pial.left">RH Med</button>
            <button type="button" class="cr-seg-btn" data-view="rh.pial.right">RH Lat</button>
          </div>
          <button type="button" class="cr-row-btn" data-act="toggle-xray" data-el="xray-btn" hidden>Glass-Cortex X-Ray: OFF</button>
        </div>

        <div class="cr-sec">
          <div class="cr-sec-lbl">Visual Policy</div>
          <div class="cr-seg" role="group" aria-label="Visual Policy">
            <button type="button" class="cr-seg-btn is-active" data-policy="standard">Tactical</button>
            <button type="button" class="cr-seg-btn" data-policy="non_violent">Non-Violent</button>
          </div>
        </div>

        <div class="cr-sec">
          <div class="cr-sec-lbl">Split Width</div>
          <div class="cr-seg cr-seg-3" role="group" aria-label="Split Width">
            <button type="button" class="cr-seg-btn" data-ratio="0.35">35%</button>
            <button type="button" class="cr-seg-btn is-active" data-ratio="0.45">45%</button>
            <button type="button" class="cr-seg-btn" data-ratio="0.50">50%</button>
          </div>
        </div>

        <div class="cr-sec">
          <div class="cr-sec-head">
            <span class="cr-sec-lbl">Mouse Sensitivity</span>
            <span class="cr-sec-val" data-el="sens-val">1.0×</span>
          </div>
          <input type="range" class="cr-slider" data-el="sens-slider" min="0.4" max="2.5" step="0.1" value="1.0" aria-label="Mouse Sensitivity" />
        </div>

        <div class="cr-sec cr-row-split">
          <button type="button" class="cr-row-btn" data-act="toggle-mute" data-el="mute-btn">🔊 Audio: ON</button>
          <button type="button" class="cr-row-btn" data-act="undo" data-el="undo-btn">↺ Undo [Z]</button>
        </div>

        <div class="cr-sec">
          <button type="button" class="cr-row-btn" data-act="toggle-pointer-lock" data-el="lock-btn" title="Opt-in browser Pointer Lock (Key L · Esc to release)">🔒 FPS Pointer Lock [L]: OFF</button>
        </div>

        <div class="cr-sec">
          <div class="cr-sec-lbl">Flagged Regions</div>
          <div class="cr-chips" data-el="chips"></div>
        </div>

        <div class="cr-sec cr-links-grid">
          <button type="button" class="cr-link-btn" data-act="open-controls">⌨ Controls [?]</button>
          <button type="button" class="cr-link-btn" data-act="open-reference">📖 Guide [G]</button>
          <button type="button" class="cr-link-btn cr-link-accent" data-act="open-arcade">🎯 Standalone Arcade</button>
        </div>

        <div class="cr-drawer-foot">
          <span class="cr-engine-badge" data-el="engine-badge">Three.js · Desikan-Killiany (FS)</span>
          <span class="cr-calib-tag" data-el="calib-pill">CALIB</span>
        </div>
      </div>
    </aside>
  </div>
</div>
"""

CORTEX_RANGE_CSS = """\
.cr-shell {
  font-family: var(--st-font, "Inter", "SF Pro Display", system-ui, -apple-system, sans-serif);
  background: #06080d;
  color: #e6ecf5;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 10px;
  overflow: hidden;
  box-shadow: 0 18px 44px rgba(0, 0, 0, 0.68), inset 0 1px 0 rgba(255, 255, 255, 0.05);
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
.cr-stage {
  position: relative;
  width: 100%;
  height: clamp(560px, 76vh, 660px);
  background: radial-gradient(ellipse at 50% 34%, #141a24 0%, #090d14 58%, #04060a 100%);
  overflow: hidden;
  cursor: crosshair;
  touch-action: none;
  outline: none;
}
.cr-stage.is-locked,
.cr-stage.is-scoped {
  cursor: none;
}
.cr-nv-canvas,
.cr-gl-canvas,
.cr-2d-canvas,
.cr-hud-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
}
.cr-nv-canvas { z-index: 1; pointer-events: none; }
.cr-gl-canvas,
.cr-2d-canvas { z-index: 2; }
.cr-hud-canvas { z-index: 4; pointer-events: none; }

/* Top-Left Minimal Nolan/CS2 HUD */
.cr-hud-tl {
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 6;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  pointer-events: none;
  max-width: calc(100% - 108px);
  flex-wrap: nowrap;
  overflow: hidden;
}
.cr-status-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.10em;
  text-transform: uppercase;
  white-space: nowrap;
  background: rgba(8, 12, 18, 0.72);
  border: 1px solid rgba(52, 211, 153, 0.42);
  color: #a7f3d0;
  backdrop-filter: blur(8px);
}
.cr-status-pill.is-uncertain {
  border-color: rgba(245, 158, 11, 0.58);
  color: #fde68a;
}
.cr-status-pill.is-fail {
  border-color: rgba(239, 68, 68, 0.62);
  color: #fecaca;
}
.cr-status-pill.is-confirmed {
  border-color: rgba(52, 211, 153, 0.78);
  background: rgba(6, 78, 59, 0.72);
  color: #ecfdf5;
}
.cr-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  box-shadow: 0 0 8px currentColor;
}
.cr-hud-meta {
  padding: 4px 8px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  font-variant-numeric: tabular-nums;
  background: rgba(8, 12, 18, 0.68);
  border: 1px solid rgba(255, 255, 255, 0.10);
  color: #cbd5e1;
  backdrop-filter: blur(8px);
  white-space: nowrap;
}
.cr-view-tag {
  color: #93c5fd;
  border-color: rgba(147, 197, 253, 0.24);
}

/* Single Top-Right [ ☰ MENU ] Trigger */
.cr-hud-tr {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 8;
}
.cr-menu-trigger {
  appearance: none;
  padding: 5px 10px;
  border-radius: 4px;
  background: rgba(10, 14, 21, 0.78);
  border: 1px solid rgba(255, 255, 255, 0.16);
  color: #e6ecf5;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  cursor: pointer;
  backdrop-filter: blur(10px);
  transition: background 120ms ease, border-color 120ms ease;
}
.cr-menu-trigger:hover,
.cr-menu-trigger.is-open {
  background: rgba(24, 32, 46, 0.92);
  border-color: rgba(255, 255, 255, 0.34);
}

/* Sleek 1-Tap In-Range Same-Subject View Switcher Strip */
.cr-view-strip {
  position: absolute;
  top: 38px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 6;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px 3px;
  border-radius: 5px;
  background: rgba(8, 12, 18, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.11);
  backdrop-filter: blur(10px);
  max-width: calc(100% - 20px);
  pointer-events: auto;
  transition: opacity 180ms ease;
}
.cr-stage.is-scoped .cr-view-strip {
  opacity: 0;
  pointer-events: none;
}
.cr-view-pills {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}
.cr-view-pills::-webkit-scrollbar {
  display: none;
}
.cr-view-arrow,
.cr-view-pill {
  appearance: none;
  border: 1px solid transparent;
  border-radius: 3px;
  background: transparent;
  color: #94a3b8;
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: clamp(8.5px, 1.9cqw, 9.5px);
  font-weight: 700;
  letter-spacing: 0.05em;
  line-height: 1.15;
  padding: 3px 6px;
  white-space: nowrap;
  cursor: pointer;
  flex-shrink: 0;
  transition: background 110ms ease, color 110ms ease, border-color 110ms ease;
}
.cr-view-arrow {
  padding: 2px 5px;
  font-size: 11px;
  color: #cbd5e1;
}
.cr-view-arrow:hover,
.cr-view-pill:hover {
  background: rgba(255, 255, 255, 0.09);
  color: #ffffff;
}
.cr-view-pill.is-active {
  background: rgba(56, 189, 248, 0.20);
  border-color: rgba(125, 211, 252, 0.58);
  color: #f0f9ff;
  box-shadow: 0 0 8px rgba(56, 189, 248, 0.22);
}

/* Center 1-Line Target Lock Readout */
.cr-target-lock {
  position: absolute;
  top: calc(50% + 28px);
  left: 50%;
  transform: translateX(-50%);
  z-index: 6;
  padding: 3px 10px;
  border-radius: 3px;
  background: rgba(6, 9, 14, 0.78);
  border: 1px solid rgba(255, 255, 255, 0.16);
  color: #f1f5f9;
  font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
  white-space: nowrap;
  max-width: calc(100% - 28px);
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
}
.cr-stage.is-scoped .cr-target-lock {
  top: calc(50% + var(--cr-scope-lock-y, 128px));
}
.cr-target-lock.is-fail {
  border-color: rgba(239, 68, 68, 0.65);
  color: #fecaca;
}
.cr-target-lock.is-uncertain {
  border-color: rgba(245, 158, 11, 0.65);
  color: #fde68a;
}
.cr-target-lock.is-steel {
  border-color: rgba(52, 211, 153, 0.55);
  color: #d1fae5;
}
.cr-target-lock.is-steel-prev {
  border-color: rgba(250, 204, 21, 0.55);
  color: #fef08a;
}

.cr-sentinel-banner {
  position: absolute;
  top: 66px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 7;
  padding: 5px 12px;
  border-radius: 4px;
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.06em;
  backdrop-filter: blur(10px);
  pointer-events: none;
  white-space: nowrap;
}
.cr-sentinel-banner.is-pass {
  background: rgba(6, 78, 59, 0.90);
  border: 1px solid #34d399;
  color: #ecfdf5;
}
.cr-sentinel-banner.is-miss {
  background: rgba(127, 29, 29, 0.92);
  border: 1px solid #f87171;
  color: #fee2e2;
}

.cr-mic-toast {
  position: absolute;
  bottom: 50px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 7;
  padding: 5px 11px;
  border-radius: 4px;
  background: rgba(10, 14, 22, 0.92);
  border: 1px solid rgba(250, 204, 21, 0.55);
  color: #fef08a;
  font-size: 10.5px;
  font-weight: 600;
  white-space: nowrap;
  max-width: calc(100% - 24px);
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
}

.cr-aim-cue {
  position: absolute;
  bottom: 48px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 5;
  padding: 3px 8px;
  border-radius: 3px;
  background: rgba(6, 9, 14, 0.58);
  color: rgba(226, 232, 240, 0.74);
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: clamp(8px, 1.95cqw, 10px);
  letter-spacing: 0.05em;
  line-height: 1.25;
  text-align: center;
  max-width: calc(100% - 16px);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
  transition: opacity 320ms ease;
}
.cr-aim-cue.is-hidden {
  opacity: 0;
}

/* Minimal Bottom Translucent Weapon Strip */
.cr-bottom-bar {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 10px;
  z-index: 6;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  pointer-events: auto;
}
.cr-weapon-strip {
  display: flex;
  align-items: center;
  gap: 4px;
  background: rgba(8, 12, 18, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.10);
  border-radius: 5px;
  padding: 3px;
  backdrop-filter: blur(10px);
  flex: 1;
  min-width: 0;
}
.cr-weapon-slot-btn {
  appearance: none;
  flex: 1;
  min-width: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 4px 5px;
  border: none;
  border-bottom: 2px solid transparent;
  border-radius: 3px;
  background: transparent;
  color: #94a3b8;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.04em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
  transition: background 110ms ease, color 110ms ease, border-color 110ms ease;
}
.cr-weapon-slot-btn:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #f1f5f9;
}
.cr-weapon-slot-btn.is-equipped {
  background: rgba(255, 255, 255, 0.09);
  color: #ffffff;
  border-bottom-color: var(--accent, #e2e8f0);
}
.cr-slot-num {
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 9.5px;
  opacity: 0.75;
  color: var(--accent, #cbd5e1);
}
.cr-ptt-pill {
  appearance: none;
  flex-shrink: 0;
  padding: 6px 9px;
  border-radius: 5px;
  background: rgba(8, 12, 18, 0.76);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #cbd5e1;
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.05em;
  cursor: pointer;
  backdrop-filter: blur(10px);
  white-space: nowrap;
  transition: background 120ms ease, border-color 120ms ease, color 120ms ease;
}
.cr-ptt-pill:hover {
  border-color: rgba(255, 255, 255, 0.32);
  color: #ffffff;
}
.cr-ptt-pill.is-recording {
  background: rgba(153, 27, 27, 0.85);
  border-color: #f87171;
  color: #fef2f2;
  box-shadow: 0 0 14px rgba(239, 68, 68, 0.45);
}

/* Dark Glassmorphic [ ☰ MENU ] Drawer */
.cr-drawer {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(292px, 88%);
  z-index: 12;
  background: rgba(8, 11, 17, 0.92);
  border-left: 1px solid rgba(255, 255, 255, 0.12);
  backdrop-filter: blur(18px);
  display: flex;
  flex-direction: column;
  box-shadow: -14px 0 36px rgba(0, 0, 0, 0.65);
}
.cr-drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 7px 11px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
.cr-drawer-title {
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.16em;
  color: #e2e8f0;
}
.cr-drawer-close {
  appearance: none;
  background: transparent;
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #cbd5e1;
  border-radius: 4px;
  width: 22px;
  height: 22px;
  font-size: 11px;
  cursor: pointer;
}
.cr-drawer-close:hover {
  background: rgba(255, 255, 255, 0.08);
  color: #ffffff;
}
.cr-drawer-body {
  padding: 7px 11px 8px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 1;
}
.cr-sec {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.cr-sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.cr-sec-lbl {
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.11em;
  text-transform: uppercase;
  color: #8b97a8;
}
.cr-sec-val {
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 9.5px;
  color: #e2e8f0;
}
.cr-seg {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px;
}
.cr-seg-3 {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.cr-seg-4 {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
.cr-seg-btn,
.cr-row-btn,
.cr-link-btn {
  appearance: none;
  padding: 4px 5px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(255, 255, 255, 0.10);
  color: #cbd5e1;
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
  line-height: 1.2;
  cursor: pointer;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition: background 110ms ease, border-color 110ms ease, color 110ms ease;
}
.cr-seg-btn:hover,
.cr-row-btn:hover,
.cr-link-btn:hover {
  background: rgba(255, 255, 255, 0.09);
  border-color: rgba(255, 255, 255, 0.24);
  color: #ffffff;
}
.cr-seg-btn.is-active,
.cr-row-btn.is-active {
  background: rgba(255, 255, 255, 0.14);
  border-color: rgba(147, 197, 253, 0.65);
  color: #ffffff;
}
.cr-row-btn:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}
.cr-row-split {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}
.cr-slider {
  width: 100%;
  accent-color: #93c5fd;
  cursor: pointer;
}
.cr-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 3px;
  max-height: 44px;
  overflow-y: auto;
}
.cr-chip-empty {
  font-size: 10px;
  color: #6ee7b7;
}
.cr-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: 3px;
  font-size: 9.5px;
  font-weight: 700;
  background: rgba(239, 68, 68, 0.18);
  border: 1px solid rgba(239, 68, 68, 0.45);
  color: #fecaca;
}
.cr-chip.is-uncertain {
  background: rgba(245, 158, 11, 0.18);
  border-color: rgba(245, 158, 11, 0.45);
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
}
.cr-links-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}
.cr-link-accent {
  grid-column: 1 / -1;
  border-color: rgba(52, 211, 153, 0.42);
  color: #a7f3d0;
}
.cr-drawer-foot {
  margin-top: auto;
  padding-top: 5px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.cr-engine-badge {
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 9px;
  color: #94a3b8;
  letter-spacing: 0.04em;
}
.cr-engine-badge.is-fallback {
  color: #fcd34d;
}
.cr-calib-tag {
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 9px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 3px;
  background: rgba(16, 185, 129, 0.15);
  color: #6ee7b7;
}
.cr-calib-tag.is-watch { background: rgba(245, 158, 11, 0.18); color: #fde68a; }
.cr-calib-tag.is-remediation { background: rgba(249, 115, 22, 0.22); color: #fdba74; }
.cr-calib-tag.is-escalated { background: rgba(239, 68, 68, 0.22); color: #fca5a5; }

@container crshell (max-width: 380px) {
  .cr-hud-tl {
    gap: 4px;
  }
  .cr-status-pill {
    padding: 3px 6px;
    font-size: 9px;
  }
  .cr-weapon-slot-btn {
    font-size: 9.5px;
    padding: 4px 3px;
  }
  .cr-hud-meta {
    font-size: 9px;
    padding: 3px 6px;
  }
  .cr-view-pill {
    padding: 2px 4px;
    font-size: 8.5px;
    letter-spacing: 0.03em;
  }
  .cr-view-arrow {
    padding: 2px 4px;
  }
  .cr-aim-cue {
    font-size: clamp(8px, 1.95cqw, 10px);
    letter-spacing: 0.03em;
    padding: 2px 6px;
  }
}
"""

__all__ = ["CORTEX_RANGE_HTML", "CORTEX_RANGE_CSS"]
