"""Cohesive asset modules and CS2/Nolan FPS viewport controller assembly for Cortex Range."""

from __future__ import annotations

from gamification.audio_foley import SHARED_AUDIO_FOLEY_JS
from gamification.plugins.cortex_range_assets.shaders_geometry import (
    DK_PARCEL_LAYOUT,
    FRAG_SHADER_SRC,
    PREPROC_DRONE_LAYOUT,
    SHADERS_GEOMETRY_JS,
    SUBCORTICAL_NUCLEI_LAYOUT,
    VERT_SHADER_SRC,
)
from gamification.plugins.cortex_range_assets.styles_markup import (
    CORTEX_RANGE_CSS,
    CORTEX_RANGE_HTML,
)
from gamification.plugins.cortex_range_assets.weapons_hud import WEAPONS_HUD_JS
from gamification.voice_notes import WALKIE_TALKIE_RECORDER_JS

_EMBEDDED_WALKIE_TALKIE_JS = WALKIE_TALKIE_RECORDER_JS.replace(
    "export default createWalkieTalkieRecorder;",
    "// Embedded canonical Walkie-Talkie 16 kHz WAV recorder.",
)

VIEWPORT_CONTROLLER_JS = """\
const INSTANCE_MAP = new WeakMap();
let actionSeq = 0;

const HEAVY_IDS = ["bazooka", "tank", "torpedo", "f35"];
const VIEW_ORDER = ["Overview", "lh.pial.left", "lh.pial.right", "rh.pial.left", "rh.pial.right"];
const HEMI_CYCLE = [["L", "R"], ["L"], ["R"]];

// ---------- Local Metallic AR500 Steel Target Audio Extension ----------
function createRangeFoley(initialMuted = false) {
  const base = createFoleySynth(initialMuted);
  let steelCtx = null;

  function ensureSteelCtx() {
    if (base.isMuted()) return null;
    if (!steelCtx) {
      const Ctor = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (!Ctor) return null;
      try {
        steelCtx = new Ctor();
      } catch (_err) {
        return null;
      }
    }
    if (steelCtx && steelCtx.state === "suspended" && typeof steelCtx.resume === "function") {
      try {
        const res = steelCtx.resume();
        if (res && typeof res.catch === "function") res.catch(() => {});
      } catch (_err) {
        // Ignore prior to gesture.
      }
    }
    return steelCtx;
  }

  function playSteelRing(freqs, dur, gainPeak) {
    const ac = ensureSteelCtx();
    if (!ac) return;
    const now = ac.currentTime;
    for (let i = 0; i < freqs.length; i += 1) {
      const osc = ac.createOscillator();
      osc.type = i === 0 ? "triangle" : "sine";
      osc.frequency.setValueAtTime(freqs[i], now);
      osc.frequency.exponentialRampToValueAtTime(freqs[i] * 0.96, now + dur);
      const g = ac.createGain();
      const amp = gainPeak / (1 + i * 0.55);
      g.gain.setValueAtTime(amp, now);
      g.gain.exponentialRampToValueAtTime(0.0008, now + dur);
      osc.connect(g);
      g.connect(ac.destination);
      osc.start(now);
      osc.stop(now + dur + 0.02);
    }
  }

  function play(cue, nonViolent = false) {
    if (cue === "steelPrev") {
      // Crisp AR500 steel PING!
      playSteelRing([1480, 2960, 4120], 0.34, 0.20);
      return;
    }
    if (cue === "steelNext") {
      // Resonant AR500 confirmation CLANG!
      playSteelRing([860, 1720, 2580, 3440], 0.44, 0.24);
      return;
    }
    if (cue === "steelUndo") {
      // High overhead steel gong TINK!
      playSteelRing([2280, 4560], 0.24, 0.16);
      return;
    }
    if (cue === "steelLocked") {
      playSteelRing([210, 320], 0.12, 0.12);
      return;
    }
    if (cue === "viewTick") {
      // Subtle crisp mechanical optic/lens detent tick
      playSteelRing([1920, 3840], 0.045, 0.065);
      return;
    }
    base.play(cue, nonViolent);
  }

  function destroy() {
    base.destroy();
    if (steelCtx && typeof steelCtx.close === "function") {
      try {
        const res = steelCtx.close();
        if (res && typeof res.catch === "function") res.catch(() => {});
      } catch (_err) {
        // Ignore.
      }
    }
    steelCtx = null;
  }

  return {
    play,
    setMuted: (v) => base.setMuted(v),
    isMuted: () => base.isMuted(),
    destroy,
  };
}

// ---------- Main Stateful CS2 / Nolan FPS Firing Range Controller ----------
function createController(parentElement, setTriggerValue) {
  const q = (sel) => parentElement.querySelector(`[data-el="${sel}"]`);
  const stage = q("stage");
  const nvCanvas = q("nv-canvas");
  const glCanvas = q("gl-canvas");
  const fbCanvas = q("fb-canvas");
  const hudCanvas = q("hud-canvas");

  const statusPill = q("status-pill");
  const statusText = q("status-text");
  const coinsPill = q("coins-pill");
  const viewTag = q("view-tag");
  const viewStrip = q("view-strip");
  const viewPills = q("view-pills");
  const calibPill = q("calib-pill");
  const menuBtn = q("menu-btn");
  const menuDrawer = q("menu-drawer");
  const targetLockEl = q("target-lock");
  const sentinelBanner = q("sentinel-banner");
  const micToast = q("mic-toast");
  const aimCue = q("aim-cue");
  const weaponRow = q("weapon-row");
  const heavyRow = q("heavy-row");
  const pttBtn = q("ptt-btn");
  const muteBtn = q("mute-btn");
  const undoBtn = q("undo-btn");
  const lockBtn = q("lock-btn");
  const xrayBtn = q("xray-btn");
  const chipsEl = q("chips");
  const sensSlider = q("sens-slider");
  const sensVal = q("sens-val");
  const engineBadge = q("engine-badge");

  const hudCtx = hudCanvas ? hudCanvas.getContext("2d") : null;
  const fbCtx = fbCanvas ? fbCanvas.getContext("2d") : null;
  const foley = createRangeFoley(false);

  const state = {
    pageToken: "",
    slotToken: "",
    qcTask: "",
    targetMode: "single_core",
    targets: [],
    scale: ["PASS", "FAIL", "UNCERTAIN"],
    weapons: [],
    atlas: null,
    policy: "standard",
    equippedWeaponId: "rifle",
    rifleVariant: "m15",
    heavyWeaponId: "bazooka",
    pistolMapsTo: "UNCERTAIN",
    ratingsMap: {},
    localUndoStack: [],
    undoDepth: 0,
    pageConfirmed: false,
    dwellRequiredSec: 1.5,
    dwellProgress: 1.0,
    dwellArmed: true,
    pageEnteredAtMs: Date.now(),
    muted: false,
    reducedMotion: false,
    motionPaused: false,
    panelRatio: 0.45,
    mouseSensitivity: 1.0,
    rendererMode: "three", // "three" | "niivue"
    shadingMode: "clinical", // "clinical" | "dk_atlas"
    viewSyncMode: "sync", // "sync" | explicit view key
    activeViewKey: "Overview",
    visibleHemispheres: ["L", "R"],
    brainTargetRot: { rx: 0.4386, ry: 2.3562 },
    brainCurrentRot: { rx: 0.4386, ry: 2.3562 },
    brainRotInitialized: false,
    discoveredTabs: [],
    activeLeftTabIndex: 0,
    activeLeftTabLabel: "",
    lastViewKeyMs: 0,
    lastViewKeyDir: 0,
    lastFlipKeyMs: 0,
    lastWheelViewMs: 0,
    xrayManual: false,
    xrayActive: false,
    // True FPS Camera & ADS state
    fpsYaw: 0.0,
    fpsPitch: 0.0,
    lookVelX: 0.0,
    lookVelY: 0.0,
    pointerLocked: false,
    pointerLockFallback: false,
    adsHeld: false,
    adsToggled: false,
    adsDownMs: 0,
    adsBlend: 0.0,
    sniperZoom: 3.5,
    holdBreath: false,
    menuOpen: false,
    // Target lock & VFX state
    hoveredHit: null,
    hoveredTarget: null,
    hoveredRangeAction: null,
    hoveredDistance: 4.1,
    recoil: 0.0,
    shake: 0.0,
    muzzleFlash: 0.0,
    shatter: 0.0,
    shatterImpulse: { active: false, age: 0, peakSec: 0.45, totalSec: 1.12 },
    hitMarker: { age: 9, color: "#ef4444" },
    floatingTexts: [],
    // Walkie-Talkie state
    isRecording: false,
    recElapsedSec: 0.0,
    vuHistory: new Float32Array(14),
    timeSec: 0.0,
    lastSentinelSeq: 0,
    lastUndoSyncMs: 0,
    bannerTimer: null,
    micToastTimer: null,
  };

  let currentTriggerFn = setTriggerValue;
  let threeEngine = null;
  let threeBooting = false;
  let useFallback2D = true;
  let niivueBridge = null;
  let tabObserver = null;
  let resizeObserver = null;
  let rafId = null;
  let lastFrameMs = performance.now();
  let unmountTimer = null;
  let tabResyncTimer = null;
  let lastTargetKey = "";

  // Initial Fallback 2D visibility until Three.js finishes booting
  if (glCanvas && fbCanvas) {
    glCanvas.hidden = true;
    fbCanvas.hidden = false;
  }

  const recorder = createWalkieTalkieRecorder({
    maxDurationSec: 60,
    slotToken: "",
    setTriggerValue: (name, payload) => {
      if (typeof currentTriggerFn === "function") currentTriggerFn(name, payload);
    },
    onLevel: ({ rms, elapsedSec }) => {
      state.recElapsedSec = elapsedSec || 0;
      for (let i = 0; i < state.vuHistory.length - 1; i += 1) {
        state.vuHistory[i] = state.vuHistory[i + 1];
      }
      state.vuHistory[state.vuHistory.length - 1] = clamp(rms * 2.8, 0.05, 1.0);
      wakeRender();
    },
    onComplete: () => {
      state.isRecording = false;
      foley.play("walkieStop", state.policy === "non_violent");
      syncControlsDom();
      wakeRender();
    },
    onError: (err) => {
      state.isRecording = false;
      const detail = err && err.message ? String(err.message) : "";
      const isPermOrBlocked =
        !detail ||
        /permission|denied|notallowed|notfound|secure|unsupported|unavailable|microphone/i.test(detail);
      showMicToast(isPermOrBlocked ? "🎙️ Mic blocked — use Manual Rating & Notes box" : detail);
      syncControlsDom();
      wakeRender();
    },
  });

  function showMicToast(msg) {
    if (!micToast) return;
    micToast.textContent = msg;
    micToast.hidden = false;
    if (state.micToastTimer) clearTimeout(state.micToastTimer);
    state.micToastTimer = setTimeout(() => {
      micToast.hidden = true;
    }, 4400);
  }

  function currentDwellElapsedSec() {
    return Math.max(0, (Date.now() - state.pageEnteredAtMs) / 1000);
  }

  function flaggedEntries() {
    const out = [];
    for (const t of state.targets) {
      const val = state.ratingsMap[t.target_id];
      if (val === "FAIL" || val === "UNCERTAIN") {
        out.push({ target: t, rating: val });
      }
    }
    return out;
  }

  function updateDwellMetrics() {
    const elapsed = currentDwellElapsedSec();
    const req = state.dwellRequiredSec;
    const flagged = flaggedEntries();
    state.dwellArmed = req <= 0.01 || elapsed >= req || flagged.length > 0 || state.pageConfirmed;
    state.dwellProgress = state.dwellArmed ? 1.0 : clamp(elapsed / Math.max(0.01, req), 0, 1);
  }

  function emitPluginAction(actionPayload) {
    actionSeq += 1;
    const full = {
      action_id: `cr_${state.pageToken || "page"}_${Date.now()}_${actionSeq}`,
      source: "cortex_range",
      page_token: state.pageToken,
      client_ts_ms: Date.now(),
      page_dwell_ms: Math.round(currentDwellElapsedSec() * 1000),
      ...actionPayload,
    };
    if (typeof currentTriggerFn === "function") {
      currentTriggerFn("plugin_action", full);
    }
    return full;
  }

  function getWeaponById(id) {
    return (
      state.weapons.find((w) => w.weapon_id === id) ||
      state.weapons[0] || {
        weapon_id: "rifle",
        weapon_class: "rifle",
        display_name: "M4A1-S",
        default_verdict: "FAIL",
        default_confidence: "high",
        default_precision: "standard",
        default_target_scope: "region_or_facet",
        accent: "#ef4444",
      }
    );
  }

  function isAdsActive() {
    return Boolean(state.adsHeld || state.adsToggled);
  }

  function updateXrayState() {
    const sniperScoped = state.equippedWeaponId === "sniper" && isAdsActive();
    state.xrayActive = state.targetMode === "volume_21" && (state.xrayManual || sniperScoped);
  }

  function applyAnatomicalView(viewKey, { instant = false } = {}) {
    const orientation = state.atlas && state.atlas.orientation ? state.atlas.orientation : null;
    const rot = computeBrainRotationForView(viewKey, orientation);
    state.activeViewKey = rot.viewKey;
    state.visibleHemispheres = rot.visibleHemispheres;
    state.brainTargetRot = { rx: rot.rx, ry: rot.ry };
    if (instant || !state.brainRotInitialized || state.reducedMotion) {
      state.brainCurrentRot = { rx: rot.rx, ry: rot.ry };
      state.brainRotInitialized = true;
    }
    if (viewTag) viewTag.textContent = rot.tag;
    if (niivueBridge && state.rendererMode === "niivue") {
      niivueBridge.setView(
        rot.niivue.azimuth,
        rot.niivue.elevation,
        (state.fpsYaw * 180) / Math.PI,
        (state.fpsPitch * 180) / Math.PI
      );
    }
    wakeRender();
  }

  function syncViewStripDom(tabs = state.discoveredTabs, forceActiveIdx = -1) {
    if (!viewStrip || !viewPills) return;
    if (!Array.isArray(tabs) || tabs.length <= 1) {
      viewStrip.hidden = true;
      viewPills.innerHTML = "";
      return;
    }
    viewStrip.hidden = false;
    let activeIdx = forceActiveIdx;
    if (activeIdx < 0) activeIdx = tabs.findIndex((t) => t.active);
    if (activeIdx < 0 && state.activeLeftTabIndex >= 0 && state.activeLeftTabIndex < tabs.length) {
      activeIdx = state.activeLeftTabIndex;
    }
    if (activeIdx < 0) activeIdx = 0;

    viewPills.innerHTML = "";
    for (let i = 0; i < tabs.length; i += 1) {
      const tab = tabs[i];
      const isAct = i === activeIdx;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `cr-view-pill${isAct ? " is-active" : ""}`;
      btn.setAttribute("data-view-tab-idx", String(i));
      btn.setAttribute("aria-pressed", isAct ? "true" : "false");
      btn.title = tab.rawLabel;
      btn.textContent = tab.chipLabel;
      viewPills.appendChild(btn);
    }
  }

  // ---------- Bidirectional Instant Left-Tab <-> 3D View Switcher (0ms, Zero Rerun) ----------
  function selectLeftMontageTab(idx) {
    const tabs = discoverLeftMontageTabs(parentElement);
    state.discoveredTabs = tabs;
    if (!tabs.length) {
      syncViewStripDom(tabs);
      return null;
    }
    const targetIdx = ((Number(idx) % tabs.length) + tabs.length) % tabs.length;
    const tab = tabs[targetIdx];
    state.viewSyncMode = "sync";
    state.activeLeftTabIndex = targetIdx;
    state.activeLeftTabLabel = tab.rawLabel;

    if (tab.el && typeof tab.el.click === "function") {
      try {
        tab.el.click();
      } catch (_err) {
        // Ignore stub click errors.
      }
    }

    if (tab.viewKey) {
      applyAnatomicalView(tab.viewKey);
    } else {
      if (viewTag) viewTag.textContent = tab.chipLabel;
      wakeRender();
    }

    syncViewStripDom(tabs, targetIdx);
    foley.play("viewTick", state.policy === "non_violent");
    syncControlsDom();
    wakeRender();
    return tab;
  }

  function stepSubjectView(delta) {
    const dir = delta >= 0 ? 1 : -1;
    const tabs = discoverLeftMontageTabs(parentElement);
    state.discoveredTabs = tabs;
    if (tabs.length > 1) {
      let curIdx = tabs.findIndex((t) => t.active);
      if (curIdx < 0 && state.activeLeftTabIndex >= 0 && state.activeLeftTabIndex < tabs.length) {
        curIdx = state.activeLeftTabIndex;
      }
      if (curIdx < 0) {
        const matchView = tabs.findIndex((t) => t.viewKey && t.viewKey === state.activeViewKey);
        curIdx = matchView >= 0 ? matchView : 0;
      }
      return selectLeftMontageTab(curIdx + dir);
    }

    // Fallback when subject has <= 1 left montage tab: cycle canonical 3D views cleanly
    const cur = VIEW_ORDER.indexOf(state.activeViewKey);
    const nextView = VIEW_ORDER[(cur + dir + VIEW_ORDER.length) % VIEW_ORDER.length];
    state.viewSyncMode = nextView;
    applyAnatomicalView(nextView);
    foley.play("viewTick", state.policy === "non_violent");
    syncControlsDom();
    return { viewKey: nextView, fallback: true };
  }

  function flipBilateralView() {
    const mirrorView = resolveBilateralMirrorView(state.activeViewKey);
    if (mirrorView) {
      const tabs = discoverLeftMontageTabs(parentElement);
      state.discoveredTabs = tabs;
      const matchIdx = tabs.findIndex((t) => t.viewKey === mirrorView);
      if (matchIdx >= 0) {
        return selectLeftMontageTab(matchIdx);
      }
      applyAnatomicalView(mirrorView);
      foley.play("viewTick", state.policy === "non_violent");
      syncControlsDom();
      return { viewKey: mirrorView, fallback: true };
    }

    const curIdx = state.visibleHemispheres.length === 2 ? 0 : state.visibleHemispheres[0] === "L" ? 1 : 2;
    state.visibleHemispheres = HEMI_CYCLE[(curIdx + 1) % HEMI_CYCLE.length].slice();
    if (viewTag) {
      viewTag.textContent = state.visibleHemispheres.length === 2 ? "DUAL 3D" : state.visibleHemispheres[0] === "L" ? "LH ISOLATED" : "RH ISOLATED";
    }
    foley.play("viewTick", state.policy === "non_violent");
    wakeRender();
    return { hemispheres: state.visibleHemispheres.slice() };
  }

  function handleViewStepKey(delta) {
    const dir = delta >= 0 ? 1 : -1;
    const now = Date.now();
    if (dir === state.lastViewKeyDir && now - state.lastViewKeyMs < 60) {
      return false;
    }
    state.lastViewKeyMs = now;
    state.lastViewKeyDir = dir;
    stepSubjectView(dir);
    return true;
  }

  function handleBilateralFlipKey() {
    const now = Date.now();
    if (now - state.lastFlipKeyMs < 60) {
      return false;
    }
    state.lastFlipKeyMs = now;
    flipBilateralView();
    return true;
  }

  function syncFromDocumentTabs(clickedText = "", force = false) {
    const tabs = discoverLeftMontageTabs(parentElement);
    state.discoveredTabs = tabs;
    syncViewStripDom(tabs);

    if (state.viewSyncMode !== "sync") return;
    if (clickedText) {
      const clickedIdx = tabs.findIndex((t) => t.rawLabel === String(clickedText).trim());
      if (clickedIdx >= 0) {
        state.activeLeftTabIndex = clickedIdx;
        state.activeLeftTabLabel = tabs[clickedIdx].rawLabel;
        syncViewStripDom(tabs, clickedIdx);
      }
      const resolved = resolveMontageTabView(clickedText);
      if (resolved) {
        if (force || resolved !== state.activeViewKey) {
          applyAnatomicalView(resolved, { instant: !state.brainRotInitialized });
        }
        return;
      }
      if (!isOuterPanelChromeTab(clickedText)) {
        if (viewTag) viewTag.textContent = formatMontageTabChipLabel(clickedText);
        return;
      }
    }

    const activeTab = tabs.find((t) => t.active) || null;
    if (activeTab) {
      state.activeLeftTabIndex = activeTab.index;
      state.activeLeftTabLabel = activeTab.rawLabel;
      if (activeTab.viewKey) {
        if (force || activeTab.viewKey !== state.activeViewKey) {
          applyAnatomicalView(activeTab.viewKey, { instant: !state.brainRotInitialized });
        }
        return;
      }
      if (force) applyAnatomicalView(state.activeViewKey, { instant: !state.brainRotInitialized });
      if (viewTag) viewTag.textContent = activeTab.chipLabel;
      return;
    }
    if (force) applyAnatomicalView(state.activeViewKey, { instant: !state.brainRotInitialized });
  }

  function onDocumentTabClick(e) {
    const target = e && e.target;
    const tabNode = target && typeof target.closest === "function" ? target.closest('[role="tab"]') : null;
    if (tabNode) {
      syncFromDocumentTabs(tabNode.textContent || "");
    }
  }

  function startTabObserver() {
    if (tabObserver || typeof document === "undefined") return;
    document.addEventListener?.("click", onDocumentTabClick, true);
    if (typeof MutationObserver === "function" && document.body) {
      tabObserver = new MutationObserver(() => {
        syncFromDocumentTabs();
      });
      try {
        tabObserver.observe(document.body, {
          subtree: true,
          childList: true,
          attributes: true,
          attributeFilter: ["aria-selected"],
        });
      } catch (_err) {
        tabObserver = null;
      }
    }
    syncFromDocumentTabs();
  }

  function stopTabObserver() {
    if (typeof document !== "undefined") {
      document.removeEventListener?.("click", onDocumentTabClick, true);
    }
    if (tabObserver) {
      try {
        tabObserver.disconnect();
      } catch (_err) {
        // Ignore.
      }
      tabObserver = null;
    }
  }

  // ---------- Async Boot of Offline Three.js 0.169 + Brainnetome-246 GLB ----------
  function ensureThreeBooted() {
    if (threeEngine || threeBooting || !glCanvas) return;
    const urls = (state.atlas && state.atlas.asset_urls) || DEFAULT_ASSET_URLS;
    threeBooting = true;
    loadThreeBundle(urls)
      .then(({ THREE, GLTFLoader }) => {
        const eng = createThreeRangeEngine(THREE, GLTFLoader, glCanvas, state.atlas);
        if (!eng) {
          useFallback2D = true;
          updateEngineBadge();
          return;
        }
        threeEngine = eng;
        useFallback2D = false;
        glCanvas.hidden = false;
        if (fbCanvas) fbCanvas.hidden = true;
        eng.rebuildOrbitTargets(state.targets, state.targetMode);
        updateEngineBadge();
        wakeRender();
        eng.glbLoadPromise.then(() => {
          updateEngineBadge();
          wakeRender();
        });
      })
      .catch(() => {
        useFallback2D = true;
        if (glCanvas) glCanvas.hidden = true;
        if (fbCanvas) fbCanvas.hidden = false;
        updateEngineBadge();
      })
      .finally(() => {
        threeBooting = false;
      });
  }

  async function setRendererMode(mode) {
    const next = mode === "niivue" ? "niivue" : "three";
    state.rendererMode = next;
    if (next === "niivue" && nvCanvas) {
      nvCanvas.hidden = false;
      if (!niivueBridge) {
        const urls = (state.atlas && state.atlas.asset_urls) || DEFAULT_ASSET_URLS;
        niivueBridge = createNiiVueBridge(nvCanvas, urls);
      }
      const ok = await niivueBridge.ensureLoaded();
      if (ok) {
        const rot = computeBrainRotationForView(state.activeViewKey, state.atlas && state.atlas.orientation);
        niivueBridge.setView(
          rot.niivue.azimuth,
          rot.niivue.elevation,
          (state.fpsYaw * 180) / Math.PI,
          (state.fpsPitch * 180) / Math.PI
        );
      } else {
        showMicToast("NiiVue 3D unavailable — staying on 3D Brain Mesh");
        state.rendererMode = "three";
        nvCanvas.hidden = true;
      }
    } else if (nvCanvas) {
      nvCanvas.hidden = true;
    }
    updateEngineBadge();
    syncControlsDom();
    wakeRender();
  }

  function updateEngineBadge() {
    if (!engineBadge) return;
    if (state.rendererMode === "niivue" && niivueBridge && niivueBridge.isLoaded()) {
      engineBadge.textContent = "NiiVue 3D · Volumetric";
      engineBadge.classList.remove("is-fallback");
    } else if (!useFallback2D && threeEngine) {
      engineBadge.textContent = threeEngine.isGlbLoaded()
        ? "Three.js 0.169 · Desikan-Killiany (FS)"
        : "Three.js 0.169 · Loading Atlas...";
      engineBadge.classList.remove("is-fallback");
    } else {
      engineBadge.textContent = "Canvas 2D Fallback";
      engineBadge.classList.add("is-fallback");
    }
  }

  function shortWeaponLabel(weaponId) {
    const nv = state.policy === "non_violent";
    if (nv) {
      return (
        {
          pistol: "Probe",
          rifle: "Beam",
          sniper: "Loupe",
          bazooka: "Mag Pod",
          tank: "Cryo",
          torpedo: "Sonic",
          f35: "Orbital",
        }[weaponId] || weaponId
      );
    }
    if (weaponId === "rifle") return state.rifleVariant === "ak47" ? "AK-47" : "M4A1-S";
    return (
      {
        pistol: "Pistol",
        sniper: "AWP",
        bazooka: "RPG-7",
        tank: "Tank",
        torpedo: "Torpedo",
        f35: "F-35",
      }[weaponId] || weaponId
    );
  }

  function isStagePointerLocked() {
    if (!stage || typeof document === "undefined") return false;
    const rn = typeof stage.getRootNode === "function" ? stage.getRootNode() : document;
    return (rn && rn.pointerLockElement === stage) || document.pointerLockElement === stage;
  }

  function exitStagePointerLock() {
    if (typeof document === "undefined") return;
    const rn = stage && typeof stage.getRootNode === "function" ? stage.getRootNode() : null;
    if (rn && rn.pointerLockElement && typeof rn.exitPointerLock === "function") {
      try {
        rn.exitPointerLock();
      } catch (_err) {
        // Ignore.
      }
      return;
    }
    if ((isStagePointerLocked() || document.pointerLockElement) && typeof document.exitPointerLock === "function") {
      try {
        document.exitPointerLock();
      } catch (_err) {
        // Ignore.
      }
    }
  }

  function requestStagePointerLock() {
    if (!stage || typeof stage.requestPointerLock !== "function") {
      state.pointerLockFallback = true;
      showMicToast("Pointer Lock unavailable — smooth mouse-look active");
      syncAimCue();
      return;
    }
    try {
      const res = stage.requestPointerLock();
      if (res && typeof res.catch === "function") {
        res.catch(() => {
          state.pointerLocked = false;
          state.pointerLockFallback = true;
          showMicToast("Pointer Lock blocked — smooth mouse-look active");
          syncControlsDom();
        });
      }
    } catch (_err) {
      state.pointerLocked = false;
      state.pointerLockFallback = true;
      syncControlsDom();
    }
  }

  function toggleStagePointerLock() {
    if (isStagePointerLocked()) {
      exitStagePointerLock();
    } else {
      if (state.menuOpen) setMenuOpen(false);
      requestStagePointerLock();
    }
  }

  function setMenuOpen(nextOpen) {
    state.menuOpen = Boolean(nextOpen);
    if (state.menuOpen) {
      state.adsHeld = false;
      state.adsToggled = false;
      updateXrayState();
      if (isStagePointerLocked()) {
        exitStagePointerLock();
      }
    }
    if (menuDrawer) menuDrawer.hidden = !state.menuOpen;
    if (menuBtn) {
      menuBtn.classList.toggle("is-open", state.menuOpen);
      menuBtn.setAttribute("aria-expanded", state.menuOpen ? "true" : "false");
    }
    syncAimCue();
    wakeRender();
  }

  function syncAimCue() {
    if (!aimCue) return;
    const hide = state.pointerLocked || state.menuOpen || isAdsActive();
    aimCue.classList.toggle("is-hidden", hide);
    if (!hide) {
      aimCue.textContent = "Q/E VIEW · LMB FIRE · RMB ADS · TAB MENU";
    }
  }

  function syncTargetLockDom() {
    if (!targetLockEl) return;
    if (state.hoveredRangeAction) {
      const spec = STEEL_TARGETS_SPEC[state.hoveredRangeAction];
      let text = spec ? spec.lockLabel : "";
      if (state.hoveredRangeAction === "next" && !state.dwellArmed) {
        const rem = Math.max(0.1, state.dwellRequiredSec - currentDwellElapsedSec()).toFixed(1);
        text = `⏳ NEXT ▶ (INSPECT ${rem}s)`;
      } else if (state.hoveredRangeAction === "next" && flaggedEntries().length > 0) {
        text = `CONFIRM ${flaggedEntries().length} FLAGGED & NEXT ▶`;
      }
      targetLockEl.textContent = text;
      targetLockEl.className = `cr-target-lock ${state.hoveredRangeAction === "prev" ? "is-steel-prev" : "is-steel"}`;
      targetLockEl.hidden = false;
      return;
    }
    if (state.hoveredTarget) {
      const t = state.hoveredTarget;
      const rating = state.ratingsMap[t.target_id];
      const title = formatTargetCalloutTitle(t, " · ");
      targetLockEl.textContent = rating ? `${title} [${rating}]` : title;
      targetLockEl.className = `cr-target-lock${rating === "FAIL" ? " is-fail" : rating === "UNCERTAIN" ? " is-uncertain" : ""}`;
      targetLockEl.hidden = false;
      return;
    }
    targetLockEl.hidden = true;
  }

  function syncControlsDom() {
    const flagged = flaggedEntries();
    const hasFail = flagged.some((e) => e.rating === "FAIL");
    const hasUnc = flagged.some((e) => e.rating === "UNCERTAIN");

    if (statusPill && statusText) {
      statusPill.classList.remove("is-clear", "is-uncertain", "is-fail", "is-confirmed");
      if (hasFail) {
        statusPill.classList.add("is-fail");
        statusText.textContent = `${flagged.length} FLAGGED`;
      } else if (hasUnc) {
        statusPill.classList.add("is-uncertain");
        statusText.textContent = `${flagged.length} FLAGGED`;
      } else if (state.pageConfirmed) {
        statusPill.classList.add("is-confirmed");
        statusText.textContent = "CONFIRMED";
      } else {
        statusPill.classList.add("is-clear");
        statusText.textContent = "ALL CLEAR";
      }
    }

    if (stage) {
      stage.classList.toggle("is-locked", state.pointerLocked);
      stage.classList.toggle("is-scoped", state.equippedWeaponId === "sniper" && isAdsActive());
    }

    if (weaponRow) {
      const heavySpec = getWeaponById(state.heavyWeaponId);
      const slots = [
        { slot: "1", id: "pistol", label: shortWeaponLabel("pistol"), accent: "#f59e0b" },
        { slot: "2", id: "rifle", label: shortWeaponLabel("rifle"), accent: "#ef4444" },
        { slot: "3", id: "sniper", label: shortWeaponLabel("sniper"), accent: "#38bdf8" },
        { slot: "4", id: state.heavyWeaponId, label: shortWeaponLabel(state.heavyWeaponId), accent: heavySpec.accent || "#f97316" },
      ];
      weaponRow.innerHTML = "";
      for (const s of slots) {
        const equipped = s.slot === "4" ? HEAVY_IDS.includes(state.equippedWeaponId) : state.equippedWeaponId === s.id;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `cr-weapon-slot-btn${equipped ? " is-equipped" : ""}`;
        btn.style.setProperty("--accent", s.accent);
        btn.setAttribute("data-equip", s.id);
        btn.innerHTML = `<span class="cr-slot-num">${s.slot}</span><span class="cr-weapon-name"></span>`;
        btn.querySelector(".cr-weapon-name").textContent = s.label;
        weaponRow.appendChild(btn);
      }
    }

    if (heavyRow) {
      heavyRow.innerHTML = "";
      const heavyKeys = { bazooka: "4", tank: "5", torpedo: "6", f35: "7" };
      for (const hId of HEAVY_IDS) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `cr-seg-btn${state.heavyWeaponId === hId ? " is-active" : ""}`;
        btn.setAttribute("data-heavy", hId);
        btn.title = `Equip ${shortWeaponLabel(hId)} (Key ${heavyKeys[hId] || "4"})`;
        btn.textContent = shortWeaponLabel(hId);
        heavyRow.appendChild(btn);
      }
    }

    for (const btn of parentElement.querySelectorAll("[data-rifle]")) {
      btn.classList.toggle("is-active", btn.getAttribute("data-rifle") === state.rifleVariant);
    }
    for (const btn of parentElement.querySelectorAll("[data-renderer]")) {
      btn.classList.toggle("is-active", btn.getAttribute("data-renderer") === state.rendererMode);
    }
    for (const btn of parentElement.querySelectorAll("[data-shading]")) {
      btn.classList.toggle("is-active", btn.getAttribute("data-shading") === state.shadingMode);
    }
    for (const btn of parentElement.querySelectorAll("[data-view]")) {
      const v = btn.getAttribute("data-view");
      const isActiveView = state.viewSyncMode === "sync" ? v === "sync" || v === state.activeViewKey : v === state.viewSyncMode;
      btn.classList.toggle("is-active", isActiveView);
    }
    for (const btn of parentElement.querySelectorAll("[data-policy]")) {
      btn.classList.toggle("is-active", btn.getAttribute("data-policy") === state.policy);
    }
    for (const btn of parentElement.querySelectorAll("[data-ratio]")) {
      const r = Number(btn.getAttribute("data-ratio"));
      btn.classList.toggle("is-active", Math.abs(r - state.panelRatio) < 0.03);
    }

    if (xrayBtn) {
      xrayBtn.hidden = state.targetMode !== "volume_21";
      xrayBtn.classList.toggle("is-active", state.xrayActive);
      xrayBtn.textContent = `Glass-Cortex X-Ray: ${state.xrayActive ? "ON" : "OFF"}`;
    }
    if (muteBtn) {
      muteBtn.textContent = state.muted ? "🔇 Audio: MUTED" : "🔊 Audio: ON";
    }
    if (lockBtn) {
      lockBtn.classList.toggle("is-active", state.pointerLocked);
      lockBtn.textContent = state.pointerLocked ? "🔒 FPS Pointer Lock [L]: ON" : "🔒 FPS Pointer Lock [L]: OFF";
    }
    if (undoBtn) {
      const hasUndo = state.localUndoStack.length > 0 || state.undoDepth > 0 || flagged.length > 0;
      undoBtn.disabled = !hasUndo;
    }
    if (pttBtn) {
      pttBtn.classList.toggle("is-recording", state.isRecording);
      pttBtn.textContent = state.isRecording ? `● ${state.recElapsedSec.toFixed(1)}s` : "📻 T";
    }
    if (sensSlider) sensSlider.value = String(state.mouseSensitivity);
    if (sensVal) sensVal.textContent = `${state.mouseSensitivity.toFixed(1)}×`;

    if (chipsEl) {
      chipsEl.innerHTML = "";
      if (!flagged.length) {
        const empty = document.createElement("span");
        empty.className = "cr-chip-empty";
        empty.textContent = "0 flagged (Default PASS)";
        chipsEl.appendChild(empty);
      } else {
        for (const item of flagged.slice(0, 14)) {
          const chip = document.createElement("span");
          chip.className = `cr-chip${item.rating === "UNCERTAIN" ? " is-uncertain" : ""}`;
          const lbl = document.createElement("span");
          lbl.textContent = `${item.target.target_id} (${item.rating})`;
          const xBtn = document.createElement("button");
          xBtn.type = "button";
          xBtn.className = "cr-chip-x";
          xBtn.textContent = "×";
          xBtn.setAttribute("data-clear-target", item.target.target_id);
          chip.appendChild(lbl);
          chip.appendChild(xBtn);
          chipsEl.appendChild(chip);
        }
      }
    }

    syncAimCue();
    syncTargetLockDom();
  }

  function equipWeapon(weaponId, syncPref = true) {
    const prev = state.equippedWeaponId;
    if (HEAVY_IDS.includes(weaponId)) state.heavyWeaponId = weaponId;
    state.equippedWeaponId = weaponId;
    if (weaponId !== "sniper") state.holdBreath = false;
    updateXrayState();
    if (syncPref && weaponId !== prev) {
      emitPluginAction({ action_type: "update_plugin_pref", key: "equipped_weapon_id", value: weaponId });
    }
    syncControlsDom();
    wakeRender();
  }

  function spawnFloatingText(text, color) {
    state.floatingTexts.push({ text, color, age: 0, life: 0.92 });
    if (state.floatingTexts.length > 5) state.floatingTexts.shift();
  }

  function evaluateCenterHit() {
    if (!stage) return null;
    const rect = stage.getBoundingClientRect();
    const w = Math.max(1, rect.width || stage.clientWidth || 420);
    const h = Math.max(1, rect.height || stage.clientHeight || 600);
    const aspect = Math.max(0.25, w / h);
    const hit = !useFallback2D && threeEngine ? threeEngine.raycastCenter(state, aspect) : raycastCenterFallback2D(state, w, h);
    state.hoveredHit = hit;
    state.hoveredTarget = hit && hit.hitKind === "brain_target" ? hit.target : null;
    state.hoveredRangeAction = hit && hit.hitKind === "steel_target" ? hit.rangeAction : null;
    state.hoveredDistance = hit && hit.distance ? hit.distance : 4.1;
    syncTargetLockDom();
    return hit;
  }

  // ---------- Center-Reticle Firing (ALWAYS down center crosshair — NEVER cursor coordinates!) ----------
  function fireCenterReticle() {
    updateDwellMetrics();
    const weapon = getWeaponById(state.equippedWeaponId);
    const isHeavy = weapon.weapon_class === "heavy_bulk";
    const nv = state.policy === "non_violent";
    const hit = evaluateCenterHit();

    // Instant punchy CS2 recoil, flash, casing, smoke
    state.recoil = isHeavy ? 1.0 : weapon.weapon_id === "sniper" ? 0.95 : weapon.weapon_id === "rifle" ? 0.65 : 0.45;
    state.shake = state.reducedMotion ? 0 : isHeavy ? 1.0 : weapon.weapon_id === "sniper" ? 0.48 : 0.18;
    state.muzzleFlash = 1.0;

    if (!useFallback2D && threeEngine && !state.reducedMotion) {
      const muzzlePos = threeEngine.getWorldMuzzlePos();
      threeEngine.spawnMuzzleSmoke3D(muzzlePos);
      if (!isHeavy) threeEngine.spawnBrassCasing3D(nv);
      if (hit && hit.point && !isHeavy) {
        threeEngine.spawnTracer3D(muzzlePos, hit.point, nv ? "#38bdf8" : "#fde047");
      }
    }

    // 1. Diegetic Shootable AR500 Steel Range Targets (◀ PREV, NEXT ▶, ↺ UNDO)
    if (hit && hit.hitKind === "steel_target") {
      const action = hit.rangeAction;
      foley.play(weapon.weapon_id, nv);
      if (action === "prev") {
        if (threeEngine) threeEngine.triggerSteelImpact("prev", state);
        foley.play("steelPrev", nv);
        state.hitMarker = { age: 0, color: "#facc15" };
        spawnFloatingText("◀ PREV SUBJECT", "#fef08a");
        emitPluginAction({
          action_type: "commit_and_navigate",
          direction: "previous",
          explicit_all_clear: false,
          confidence: "high",
          target_scope: "single_task",
        });
      } else if (action === "next") {
        if (!state.dwellArmed) {
          foley.play("steelLocked", nv);
          const rem = Math.max(0.1, state.dwellRequiredSec - currentDwellElapsedSec()).toFixed(1);
          spawnFloatingText(`INSPECT ${rem}s`, "#f59e0b");
          showMicToast(`Inspect scan ${rem}s more before shooting NEXT ▶`);
        } else {
          if (threeEngine) threeEngine.triggerSteelImpact("next", state);
          foley.play("steelNext", nv);
          const flagged = flaggedEntries();
          if (flagged.length === 0) foley.play("allClear", nv);
          state.hitMarker = { age: 0, color: "#34d399" };
          spawnFloatingText(flagged.length ? "CONFIRMED · NEXT ▶" : "ALL CLEAR · NEXT ▶", "#6ee7b7");
          emitPluginAction({
            action_type: "commit_and_navigate",
            direction: "next",
            explicit_all_clear: flagged.length === 0,
            confidence: flagged.length === 0 ? "explicit_pass" : "high",
            target_scope: "single_task",
          });
        }
      } else if (action === "undo") {
        if (threeEngine) threeEngine.triggerSteelImpact("undo", state);
        foley.play("steelUndo", nv);
        state.hitMarker = { age: 0, color: "#38bdf8" };
        undoLastShot({ emitAction: true });
      }
      syncControlsDom();
      wakeRender();
      return;
    }

    // 2. Heavy Ordnance (RPG-7 / Tank / Torpedo / F-35 -> All-Fail Bulk Action!)
    const verdict =
      weapon.default_verdict === "UNCERTAIN" && state.scale.includes("UNCERTAIN")
        ? "UNCERTAIN"
        : state.scale.includes("FAIL")
          ? "FAIL"
          : state.scale[state.scale.length - 1] || "FAIL";

    if (isHeavy) {
      foley.play(weapon.weapon_id, nv);
      state.hitMarker = { age: 0, color: weapon.accent || "#f97316" };
      if (!useFallback2D && threeEngine) {
        const muzzlePos = threeEngine.getWorldMuzzlePos();
        const targetVec = new threeEngine.THREE.Vector3(RANGE_BRAIN_CENTER[0], RANGE_BRAIN_CENTER[1], RANGE_BRAIN_CENTER[2]);
        threeEngine.spawnHeavyOrdnance3D(weapon.weapon_id, muzzlePos, targetVec, nv);
      }

      const prevMap = { ...state.ratingsMap };
      for (const t of state.targets) {
        state.ratingsMap[t.target_id] = verdict;
      }
      state.localUndoStack.push({ type: "bulk", prevMap });
      state.pageConfirmed = true;
      state.shatterImpulse = {
        active: true,
        age: 0,
        peakSec: state.reducedMotion ? 0.22 : 0.45,
        totalSec: state.reducedMotion ? 0.55 : 1.12,
      };
      spawnFloatingText(`ALL REGIONS · ${verdict}`, "#fca5a5");

      if (state.targetMode === "single_core") {
        emitPluginAction({
          action_type: "set_rating",
          qc_task: state.qcTask,
          rating: verdict,
          weapon_class: "heavy_bulk",
          confidence: "high",
          precision: "standard",
          target_scope: "whole_brain_bulk",
        });
      } else {
        emitPluginAction({
          action_type: "set_bulk_facets",
          qc_task: state.qcTask,
          rating: verdict,
          facet_ids: [],
          weapon_class: "heavy_bulk",
          confidence: "high",
          precision: "standard",
          target_scope: "whole_brain_bulk",
        });
      }
      syncControlsDom();
      wakeRender();
      return;
    }

    // 3. Small Arms (Pistol / M4A1-S / AK-47 / AWP Sniper)
    foley.play(weapon.weapon_id, nv);
    if (!hit || !hit.target) {
      wakeRender();
      return;
    }

    const target = hit.target;
    const prevVal = state.ratingsMap[target.target_id] ?? null;
    state.ratingsMap[target.target_id] = verdict;
    state.localUndoStack.push({ type: "single", targetId: target.target_id, prevVal });
    state.pageConfirmed = true;
    state.hitMarker = { age: 0, color: verdict === "UNCERTAIN" ? "#f59e0b" : "#ef4444" };

    if (!useFallback2D && threeEngine && hit.point) {
      threeEngine.spawnSparks3D(hit.point, hit.normal, verdict === "UNCERTAIN" ? "#f59e0b" : "#ef4444", state.reducedMotion ? 4 : 12);
      threeEngine.spawnBrainDecal3D(hit.point, hit.normal, verdict, nv);
    }

    const hitTag = state.targetMode === "single_core" ? verdict : `${target.target_id} · ${verdict}`;
    spawnFloatingText(hitTag, verdict === "UNCERTAIN" ? "#fcd34d" : "#fca5a5");

    const isPinpoint = weapon.weapon_class === "sniper" || isAdsActive();
    if (state.targetMode === "single_core") {
      emitPluginAction({
        action_type: "set_rating",
        qc_task: state.qcTask,
        rating: verdict,
        weapon_class: weapon.weapon_class,
        confidence: weapon.default_confidence,
        precision: isPinpoint ? "pinpoint" : weapon.default_precision,
        target_scope: "single_task",
      });
    } else {
      emitPluginAction({
        action_type: "flag_region",
        qc_task: state.qcTask,
        target_id: target.target_id,
        rating: verdict,
        undo: false,
        weapon_class: weapon.weapon_class,
        confidence: weapon.default_confidence,
        precision: isPinpoint ? "pinpoint" : weapon.default_precision,
        target_scope: isPinpoint ? "pinpoint_facet" : "region_or_facet",
      });
    }

    syncControlsDom();
    wakeRender();
  }

  function triggerUndoVisualFeedback(undoneLabel = "", isBulk = false) {
    state.shatterImpulse.active = false;
    if (state.reducedMotion) {
      state.shatter = 0.0;
    } else if (state.shatter > 0.02) {
      state.shatter = Math.min(state.shatter, 0.62);
    } else if (isBulk) {
      state.shatter = 0.30;
    }
    if (threeEngine) threeEngine.popLastDecal3D();
    foley.play("undo", state.policy === "non_violent");
    spawnFloatingText(undoneLabel ? `↺ UNDO_LAST_SHOT · ${undoneLabel}` : "↺ UNDO_LAST_SHOT", "#7dd3fc");
    state.lastUndoSyncMs = Date.now();
  }

  function clearSingleTarget(targetId) {
    delete state.ratingsMap[targetId];
    if (flaggedEntries().length === 0) state.pageConfirmed = false;
    triggerUndoVisualFeedback(targetId, false);
    emitPluginAction({
      action_type: "flag_region",
      qc_task: state.qcTask,
      target_id: targetId,
      rating: null,
      undo: true,
      confidence: "high",
      precision: "standard",
      target_scope: state.targetMode === "single_core" ? "single_task" : "region_or_facet",
    });
    syncControlsDom();
    wakeRender();
  }

  function undoLastShot({ emitAction = true } = {}) {
    const flaggedBefore = flaggedEntries();
    const hasUndo = state.localUndoStack.length > 0 || flaggedBefore.length > 0 || state.undoDepth > 0;
    if (!hasUndo) return false;

    const entry = state.localUndoStack.pop();
    if (entry && entry.type === "bulk") {
      state.ratingsMap = { ...entry.prevMap };
      triggerUndoVisualFeedback("ALL REGIONS", true);
      if (emitAction) {
        const passVal = state.scale.includes("PASS") ? "PASS" : state.scale[0] || "PASS";
        if (state.targetMode === "single_core") {
          emitPluginAction({
            action_type: "flag_region",
            qc_task: state.qcTask,
            target_id: state.qcTask,
            rating: null,
            undo: true,
            target_scope: "single_task",
          });
        } else {
          emitPluginAction({
            action_type: "set_bulk_facets",
            qc_task: state.qcTask,
            rating: passVal,
            facet_ids: [],
            target_scope: "whole_brain_bulk",
          });
        }
      }
    } else if (entry && entry.type === "single") {
      if (entry.prevVal) state.ratingsMap[entry.targetId] = entry.prevVal;
      else delete state.ratingsMap[entry.targetId];
      triggerUndoVisualFeedback(entry.targetId, false);
      if (emitAction) {
        emitPluginAction({
          action_type: "flag_region",
          qc_task: state.qcTask,
          target_id: entry.targetId,
          rating: entry.prevVal,
          undo: !entry.prevVal,
          target_scope: state.targetMode === "single_core" ? "single_task" : "region_or_facet",
        });
      }
    } else if (flaggedBefore.length > 0) {
      const targetId = flaggedBefore[flaggedBefore.length - 1].target.target_id;
      delete state.ratingsMap[targetId];
      triggerUndoVisualFeedback(targetId, false);
      if (emitAction) {
        emitPluginAction({
          action_type: "flag_region",
          qc_task: state.qcTask,
          target_id: targetId,
          rating: null,
          undo: true,
          confidence: "high",
          precision: "standard",
          target_scope: state.targetMode === "single_core" ? "single_task" : "region_or_facet",
        });
      }
    } else {
      triggerUndoVisualFeedback("", false);
    }

    if (flaggedEntries().length === 0) state.pageConfirmed = false;
    syncControlsDom();
    wakeRender();
    return true;
  }

  async function toggleWalkieTalkie(forceStart = null) {
    if (forceStart === true && state.isRecording) return;
    if (forceStart === false && !state.isRecording) return;
    if (state.isRecording) {
      recorder.stop();
      return;
    }
    foley.play("walkieStart", state.policy === "non_violent");
    let started = false;
    let timeoutId = null;
    try {
      const timeoutPromise = new Promise((resolve) => {
        timeoutId = setTimeout(() => resolve("timeout"), 2500);
      });
      const result = await Promise.race([
        Promise.resolve(recorder.start(state.slotToken)).catch(() => false),
        timeoutPromise,
      ]);
      if (result === "timeout") {
        recorder.cancel();
        started = false;
      } else {
        started = Boolean(result);
      }
    } catch (_err) {
      started = false;
    } finally {
      if (timeoutId !== null) clearTimeout(timeoutId);
    }
    if (started) {
      state.isRecording = true;
      state.recElapsedSec = 0;
      syncControlsDom();
      wakeRender();
    } else if (micToast && micToast.hidden) {
      showMicToast("🎙️ Mic blocked — use Manual Rating & Notes box");
    }
  }

  function hasActiveAnimations() {
    const adsTarget = isAdsActive() ? 1.0 : 0.0;
    const adsMoving = Math.abs(state.adsBlend - adsTarget) > 0.005;
    const brainRotating =
      !state.reducedMotion &&
      (Math.abs(shortestAngleDelta(state.brainCurrentRot.rx, state.brainTargetRot.rx)) > 0.002 ||
        Math.abs(shortestAngleDelta(state.brainCurrentRot.ry, state.brainTargetRot.ry)) > 0.002);
    const fxActive =
      state.recoil > 0.005 ||
      state.shake > 0.01 ||
      state.muzzleFlash > 0.01 ||
      state.shatterImpulse.active ||
      state.shatter > 0.002 ||
      state.hitMarker.age < 0.24 ||
      state.floatingTexts.length > 0 ||
      state.isRecording ||
      Math.abs(state.lookVelX) > 0.002 ||
      Math.abs(state.lookVelY) > 0.002 ||
      Boolean(threeEngine && threeEngine.hasActiveFx(state));
    const dronesMoving = state.targetMode === "preproc_drones" && !state.reducedMotion && !state.motionPaused;
    const sniperBreath = state.equippedWeaponId === "sniper" && state.adsBlend > 0.5 && !state.holdBreath && !state.reducedMotion;
    const dwellTicking = !state.dwellArmed;
    const hasPulse = Object.keys(state.ratingsMap).length > 0;
    return adsMoving || brainRotating || fxActive || dronesMoving || sniperBreath || dwellTicking || hasPulse;
  }

  function renderFrame(nowMs) {
    rafId = null;
    const dt = clamp((nowMs - lastFrameMs) / 1000, 0.001, 0.05);
    lastFrameMs = nowMs;
    if (!state.motionPaused) state.timeSec += dt;

    updateDwellMetrics();

    // Smoothly interpolate 3D brain rotation toward target view before raycasting & rendering
    const steppedRot = stepBrainRotation(state.brainCurrentRot, state.brainTargetRot, dt, state.reducedMotion);
    state.brainCurrentRot.rx = steppedRot.rx;
    state.brainCurrentRot.ry = steppedRot.ry;

    const adsTarget = isAdsActive() ? 1.0 : 0.0;
    state.adsBlend = lerp(state.adsBlend, adsTarget, clamp(dt * 14.0, 0, 1));
    state.recoil = Math.max(0, state.recoil - dt * 5.8);
    state.shake = Math.max(0, state.shake - dt * 5.0);
    state.muzzleFlash = Math.max(0, state.muzzleFlash - dt * 13.0);
    state.lookVelX = lerp(state.lookVelX, 0, clamp(dt * 12.0, 0, 1));
    state.lookVelY = lerp(state.lookVelY, 0, clamp(dt * 12.0, 0, 1));
    state.hitMarker.age += dt;
    state.floatingTexts = state.floatingTexts.filter((ft) => {
      ft.age += dt;
      return ft.age < ft.life;
    });

    if (state.shatterImpulse.active) {
      state.shatterImpulse.age += dt;
      const imp = state.shatterImpulse;
      if (imp.age >= imp.totalSec) {
        state.shatter = 0;
        imp.active = false;
      } else {
        state.shatter = computeShatterEnvelope(imp.age, imp.peakSec, imp.totalSec, state.reducedMotion);
      }
    } else if (state.shatter > 0.001) {
      state.shatter = lerp(state.shatter, 0, clamp(dt * 8.0, 0, 1));
      if (state.shatter < 0.002) state.shatter = 0;
    }

    if (!stage || !hudCtx) return;
    const rect = stage.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width || stage.clientWidth || 420));
    const height = Math.max(1, Math.round(rect.height || stage.clientHeight || 600));
    const dpr = Math.min(2, globalThis.devicePixelRatio || 1);
    const pxW = Math.round(width * dpr);
    const pxH = Math.round(height * dpr);

    // Keep AWP optical scope target-lock pill cleanly below the lower vertical stadia tick
    const scopeR = Math.min(width, height) * 0.43;
    const scopeLockY = Math.round(Math.min(height * 0.5 - 74, Math.max(scopeR * 0.52, scopeR + 10)));
    if (stage.style && typeof stage.style.setProperty === "function") {
      stage.style.setProperty("--cr-scope-lock-y", `${scopeLockY}px`);
    }

    // Keep NiiVue 3D camera synced with fpsYaw / fpsPitch mouse-look (throttled >0.25 deg)
    if (state.rendererMode === "niivue" && niivueBridge && niivueBridge.isLoaded()) {
      niivueBridge.syncMouseLook((state.fpsYaw * 180) / Math.PI, (state.fpsPitch * 180) / Math.PI);
    }

    evaluateCenterHit();

    if (!useFallback2D && threeEngine) {
      threeEngine.render(state, dt, width, height);
    } else if (fbCanvas && fbCtx) {
      if (fbCanvas.width !== pxW || fbCanvas.height !== pxH) {
        fbCanvas.width = pxW;
        fbCanvas.height = pxH;
      }
      fbCtx.save();
      fbCtx.scale(dpr, dpr);
      renderFallback2DRange(fbCtx, state, width, height);
      fbCtx.restore();
    }

    if (hudCanvas.width !== pxW || hudCanvas.height !== pxH) {
      hudCanvas.width = pxW;
      hudCanvas.height = pxH;
    }
    hudCtx.save();
    hudCtx.scale(dpr, dpr);
    drawTacticalHudOverlay(hudCtx, state, width, height, useFallback2D);
    hudCtx.restore();

    if (hasActiveAnimations()) {
      rafId = globalThis.requestAnimationFrame(renderFrame);
    }
  }

  function wakeRender() {
    if (rafId === null && typeof globalThis.requestAnimationFrame === "function") {
      lastFrameMs = performance.now();
      rafId = globalThis.requestAnimationFrame(renderFrame);
    }
  }

  // ---------- Pointer Lock + Mouse-Look Fallback + ADS + Menu Controls ----------
  function isClickOnUiOverlay(target) {
    if (!target || typeof target.closest !== "function") return false;
    return Boolean(target.closest('[data-el="menu-drawer"], [data-el="bottom-bar"], [data-el="view-strip"], [data-act="toggle-menu"]'));
  }

  function onStagePointerDown(e) {
    if (!stage || isClickOnUiOverlay(e.target)) return;
    if (state.menuOpen) {
      setMenuOpen(false);
      return;
    }
    if (e.button === 2) {
      e.preventDefault();
      state.adsHeld = true;
      state.adsDownMs = Date.now();
      updateXrayState();
      foley.play("scope", state.policy === "non_violent");
      syncControlsDom();
      wakeRender();
      return;
    }
    if (e.button !== 0) return;

    // NEVER swallow LMB clicks: smooth mouse-look is always active, and every LMB click fires immediately!
    if (typeof stage.focus === "function") {
      try {
        stage.focus({ preventScroll: true });
      } catch (_err) {
        // Ignore headless stubs.
      }
    }
    fireCenterReticle();
  }

  function onStagePointerUp(e) {
    if (e.button === 2) {
      const heldMs = Date.now() - state.adsDownMs;
      state.adsHeld = false;
      if (heldMs < 240) {
        state.adsToggled = !state.adsToggled;
      } else {
        state.adsToggled = false;
      }
      updateXrayState();
      syncControlsDom();
      wakeRender();
    }
  }

  function onPointerMove(e) {
    if (!stage || state.menuOpen || state.pointerLocked) return;

    // Smooth center-crosshair mouse-look fallback (works seamlessly before/without Pointer Lock!)
    if (isClickOnUiOverlay(e.target)) return;
    const rect = stage.getBoundingClientRect();
    const w = Math.max(1, rect.width || stage.clientWidth || 420);
    const h = Math.max(1, rect.height || stage.clientHeight || 600);
    const nx = clamp((e.clientX - rect.left) / w - 0.5, -0.5, 0.5);
    const ny = clamp((e.clientY - rect.top) / h - 0.5, -0.5, 0.5);
    const targetYaw = clamp(-nx * 1.48 * Math.min(1.35, state.mouseSensitivity), -0.88, 0.88);
    const targetPitch = clamp(-ny * 0.96 * Math.min(1.35, state.mouseSensitivity), -0.52, 0.60);
    state.lookVelX = clamp((state.fpsYaw - targetYaw) * 6.0, -1.5, 1.5);
    state.lookVelY = clamp((state.fpsPitch - targetPitch) * 6.0, -1.5, 1.5);
    state.fpsYaw = targetYaw;
    state.fpsPitch = targetPitch;
    wakeRender();
  }

  function onLockedDocumentMove(e) {
    if (!state.pointerLocked || state.menuOpen) return;
    const zoomDamp = state.equippedWeaponId === "sniper" && state.adsBlend > 0.5 ? 1.0 / Math.max(2.0, state.sniperZoom * 0.72) : 1.0;
    const mx = Number(e.movementX || 0);
    const my = Number(e.movementY || 0);
    const scale = 0.0024 * state.mouseSensitivity * zoomDamp;
    state.fpsYaw = clamp(state.fpsYaw - mx * scale, -0.88, 0.88);
    state.fpsPitch = clamp(state.fpsPitch - my * scale, -0.52, 0.60);
    state.lookVelX = clamp(mx * 0.04, -1.5, 1.5);
    state.lookVelY = clamp(my * 0.04, -1.5, 1.5);
    wakeRender();
  }

  function onWheel(e) {
    if (state.menuOpen) return;
    if (state.equippedWeaponId === "sniper" && isAdsActive()) {
      if (typeof e.preventDefault === "function") e.preventDefault();
      const delta = e.deltaY < 0 ? 0.5 : -0.5;
      state.sniperZoom = clamp(state.sniperZoom + delta, 3.5, 8.0);
      wakeRender();
      return;
    }
    const dy = Number((e && e.deltaY) || 0);
    const dx = Number((e && e.deltaX) || 0);
    if (Math.abs(dy) < 1 || Math.abs(dx) > Math.abs(dy)) return;
    if (typeof e.preventDefault === "function") e.preventDefault();
    const now = Date.now();
    if (now - state.lastWheelViewMs < 150) return;
    state.lastWheelViewMs = now;
    stepSubjectView(dy > 0 ? 1 : -1);
  }

  function onContextMenu(e) {
    e.preventDefault();
  }

  function isEditableTarget(el) {
    const checkNode = (node) => {
      if (!node || typeof node !== "object") return false;
      const tag = String(node.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
      if (node.isContentEditable) return true;
      return false;
    };
    if (checkNode(el)) return true;
    if (typeof document !== "undefined" && checkNode(document.activeElement)) return true;
    return false;
  }

  function onPointerLockChange() {
    const locked = isStagePointerLocked();
    state.pointerLocked = Boolean(locked);
    if (!locked) {
      state.adsHeld = false;
    }
    syncControlsDom();
    wakeRender();
  }

  function onPointerLockError() {
    state.pointerLocked = false;
    state.pointerLockFallback = true;
    syncControlsDom();
  }

  function onWindowKeyDown(e) {
    if (e.key === "Shift") {
      if (state.equippedWeaponId === "sniper" && isAdsActive()) {
        state.holdBreath = true;
        wakeRender();
      }
      return;
    }
    if (e.key === "Tab") {
      const activeInRange = state.pointerLocked || state.menuOpen || (stage && document.activeElement === stage);
      if (activeInRange) {
        e.preventDefault();
        setMenuOpen(!state.menuOpen);
      }
      return;
    }
    if (e.key === "Escape") {
      if (isStagePointerLocked()) {
        exitStagePointerLock();
      }
      if (state.menuOpen) {
        setMenuOpen(false);
      }
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey || isEditableTarget(e.target)) return;

    // Direct heavy ordnance hotkeys: 5 (Tank), 6 (Torpedo), 7 (F-35)
    if (e.key === "5") {
      equipWeapon("tank");
      return;
    }
    if (e.key === "6") {
      equipWeapon("torpedo");
      return;
    }
    if (e.key === "7") {
      equipWeapon("f35");
      return;
    }
    // Instant same-subject view cycling (Q/E) & bilateral mirror flip (X) with 60ms dedup guard
    if ((e.key === "q" || e.key === "Q") && !e.repeat) {
      handleViewStepKey(-1);
      return;
    }
    if ((e.key === "e" || e.key === "E") && !e.repeat) {
      handleViewStepKey(1);
      return;
    }
    if ((e.key === "x" || e.key === "X") && !e.repeat) {
      handleBilateralFlipKey();
      return;
    }
    // Opt-in browser Pointer Lock toggle via key L
    if ((e.key === "l" || e.key === "L") && !e.repeat) {
      toggleStagePointerLock();
    }
  }

  function onWindowKeyUp(e) {
    if (e.key === "Shift" && state.holdBreath) {
      state.holdBreath = false;
      wakeRender();
    }
  }

  function onShellClick(e) {
    const target = e && e.target;
    if (!target || typeof target.closest !== "function") return;

    const equipBtn = target.closest("[data-equip]");
    if (equipBtn) {
      equipWeapon(equipBtn.getAttribute("data-equip"));
      return;
    }
    const rifleBtn = target.closest("[data-rifle]");
    if (rifleBtn) {
      const v = rifleBtn.getAttribute("data-rifle") === "ak47" ? "ak47" : "m15";
      state.rifleVariant = v;
      emitPluginAction({ action_type: "update_plugin_pref", key: "rifle_variant", value: v });
      syncControlsDom();
      wakeRender();
      return;
    }
    const heavyBtn = target.closest("[data-heavy]");
    if (heavyBtn) {
      const h = heavyBtn.getAttribute("data-heavy");
      if (HEAVY_IDS.includes(h)) {
        state.heavyWeaponId = h;
        emitPluginAction({ action_type: "update_plugin_pref", key: "heavy_weapon_id", value: h });
        equipWeapon(h);
      }
      return;
    }
    const rendBtn = target.closest("[data-renderer]");
    if (rendBtn) {
      setRendererMode(rendBtn.getAttribute("data-renderer"));
      return;
    }
    const shadeBtn = target.closest("[data-shading]");
    if (shadeBtn) {
      state.shadingMode = shadeBtn.getAttribute("data-shading") === "dk_atlas" ? "dk_atlas" : "clinical";
      syncControlsDom();
      wakeRender();
      return;
    }
    const viewTabBtn = target.closest("[data-view-tab-idx]");
    if (viewTabBtn) {
      selectLeftMontageTab(Number(viewTabBtn.getAttribute("data-view-tab-idx")));
      return;
    }
    const viewStepBtn = target.closest("[data-view-step]");
    if (viewStepBtn) {
      stepSubjectView(Number(viewStepBtn.getAttribute("data-view-step")) || 1);
      return;
    }
    const viewBtn = target.closest("[data-view]");
    if (viewBtn) {
      const v = viewBtn.getAttribute("data-view");
      if (v === "sync") {
        state.viewSyncMode = "sync";
        syncFromDocumentTabs("", true);
      } else {
        const tabs = discoverLeftMontageTabs(parentElement);
        const matchIdx = tabs.findIndex((t) => t.viewKey === v);
        if (matchIdx >= 0) {
          selectLeftMontageTab(matchIdx);
        } else {
          state.viewSyncMode = v;
          applyAnatomicalView(v);
          foley.play("viewTick", state.policy === "non_violent");
        }
      }
      syncControlsDom();
      return;
    }
    const polBtn = target.closest("[data-policy]");
    if (polBtn) {
      const p = polBtn.getAttribute("data-policy") === "non_violent" ? "non_violent" : "standard";
      state.policy = p;
      emitPluginAction({ action_type: "update_plugin_pref", key: "policy", value: p });
      syncControlsDom();
      wakeRender();
      return;
    }
    const ratioBtn = target.closest("[data-ratio]");
    if (ratioBtn) {
      const nextRatio = Number(ratioBtn.getAttribute("data-ratio"));
      state.panelRatio = nextRatio;
      emitPluginAction({ action_type: "update_plugin_pref", key: "panel_ratio", value: nextRatio });
      syncControlsDom();
      return;
    }
    const clearBtn = target.closest("[data-clear-target]");
    if (clearBtn) {
      clearSingleTarget(clearBtn.getAttribute("data-clear-target"));
      return;
    }
    const actBtn = target.closest("[data-act]");
    if (!actBtn) return;
    const act = actBtn.getAttribute("data-act");
    if (act === "toggle-menu") setMenuOpen(!state.menuOpen);
    else if (act === "close-menu") setMenuOpen(false);
    else if (act === "toggle-mute") {
      state.muted = !state.muted;
      foley.setMuted(state.muted);
      emitPluginAction({ action_type: "update_plugin_pref", key: "muted", value: state.muted });
      syncControlsDom();
    } else if (act === "toggle-xray") {
      state.xrayManual = !state.xrayManual;
      updateXrayState();
      syncControlsDom();
      wakeRender();
    } else if (act === "toggle-pointer-lock") {
      toggleStagePointerLock();
    } else if (act === "toggle-ptt") {
      toggleWalkieTalkie();
    } else if (act === "undo") {
      undoLastShot({ emitAction: true });
    } else if (act === "open-reference") {
      setMenuOpen(false);
      emitPluginAction({ action_type: "update_plugin_pref", key: "toggle_reference_guide", value: true });
    } else if (act === "open-controls") {
      setMenuOpen(false);
      emitPluginAction({ action_type: "update_plugin_pref", key: "toggle_hotkey_help", value: true });
    } else if (act === "open-arcade") {
      setMenuOpen(false);
      emitPluginAction({ action_type: "update_plugin_pref", key: "open_arcade", value: true });
    }
  }

  function onSensInput(e) {
    if (!e || !e.target) return;
    state.mouseSensitivity = clamp(Number(e.target.value) || 1.0, 0.4, 2.5);
    if (sensVal) sensVal.textContent = `${state.mouseSensitivity.toFixed(1)}×`;
  }

  function onQcStudioInput(ev) {
    const detail = ev && ev.detail;
    if (!detail || !detail.action) return;
    const act = detail.action;
    const phase = detail.phase || "keydown";

    if (act === "walkie_talkie_ptt") {
      if (phase === "keydown") toggleWalkieTalkie(true);
      else if (phase === "keyup") toggleWalkieTalkie(false);
      return;
    }
    if (phase === "keyup") return;

    if (act === "fps_equip_pistol") equipWeapon("pistol");
    else if (act === "fps_equip_rifle") equipWeapon("rifle");
    else if (act === "fps_equip_sniper") equipWeapon("sniper");
    else if (act === "fps_equip_tank") equipWeapon("tank");
    else if (act === "fps_equip_torpedo") equipWeapon("torpedo");
    else if (act === "fps_equip_f35") equipWeapon("f35");
    else if (act === "fps_cycle_heavy") {
      if (HEAVY_IDS.includes(state.equippedWeaponId)) {
        const nextIdx = (HEAVY_IDS.indexOf(state.heavyWeaponId) + 1) % HEAVY_IDS.length;
        equipWeapon(HEAVY_IDS[nextIdx]);
      } else {
        equipWeapon(state.heavyWeaponId);
      }
    } else if (act === "fps_aim_up" || act === "fps_aim_down" || act === "fps_aim_left" || act === "fps_aim_right") {
      const step = isAdsActive() && state.equippedWeaponId === "sniper" ? 0.025 : 0.065;
      if (act === "fps_aim_up") state.fpsPitch = clamp(state.fpsPitch + step, -0.52, 0.60);
      if (act === "fps_aim_down") state.fpsPitch = clamp(state.fpsPitch - step, -0.52, 0.60);
      if (act === "fps_aim_left") state.fpsYaw = clamp(state.fpsYaw + step, -0.88, 0.88);
      if (act === "fps_aim_right") state.fpsYaw = clamp(state.fpsYaw - step, -0.88, 0.88);
      wakeRender();
    } else if (act === "fps_fire") {
      fireCenterReticle();
    } else if (act === "fps_scope_fire") {
      if (state.equippedWeaponId !== "sniper") {
        equipWeapon("sniper");
        state.adsToggled = true;
      } else {
        state.adsToggled = !state.adsToggled;
      }
      updateXrayState();
      foley.play("scope", state.policy === "non_violent");
      syncControlsDom();
      wakeRender();
    } else if (act === "fps_camera_prev" || act === "fps_camera_next") {
      handleViewStepKey(act === "fps_camera_next" ? 1 : -1);
    } else if (act === "fps_flip_hemisphere") {
      handleBilateralFlipKey();
    } else if (act === "fps_pause_motion") {
      state.motionPaused = !state.motionPaused;
      wakeRender();
    } else if (act === "undo_last_action") {
      // Client visual feedback without double-emitting Tier-2 undo unless explicitly requested.
      undoLastShot({ emitAction: Boolean(detail.emit_action) });
    } else if (act === "reset_zoom") {
      state.fpsYaw = 0;
      state.fpsPitch = 0;
      state.adsHeld = false;
      state.adsToggled = false;
      state.sniperZoom = 3.5;
      updateXrayState();
      syncControlsDom();
      wakeRender();
    }
  }

  function onContextLost(e) {
    e.preventDefault();
    useFallback2D = true;
    if (glCanvas) glCanvas.hidden = true;
    if (fbCanvas) fbCanvas.hidden = false;
    updateEngineBadge();
    wakeRender();
  }

  function attachListeners() {
    if (stage) {
      stage.addEventListener("pointerdown", onStagePointerDown);
      stage.addEventListener("pointerup", onStagePointerUp);
      stage.addEventListener("pointermove", onPointerMove);
      stage.addEventListener("wheel", onWheel, { passive: false });
      stage.addEventListener("contextmenu", onContextMenu);
      if (typeof ResizeObserver === "function" && !resizeObserver) {
        resizeObserver = new ResizeObserver(() => {
          if (niivueBridge && state.rendererMode === "niivue") niivueBridge.resize();
          wakeRender();
        });
        try {
          resizeObserver.observe(stage);
        } catch (_err) {
          resizeObserver = null;
        }
      }
    }
    if (sensSlider) sensSlider.addEventListener("input", onSensInput);
    parentElement.addEventListener("click", onShellClick);
    window.addEventListener("qcstudio:input", onQcStudioInput);
    window.addEventListener("keydown", onWindowKeyDown);
    window.addEventListener("keyup", onWindowKeyUp);
    if (typeof document !== "undefined") {
      document.addEventListener?.("pointerlockchange", onPointerLockChange);
      document.addEventListener?.("pointerlockerror", onPointerLockError);
      document.addEventListener?.("mousemove", onLockedDocumentMove);
    }
    if (glCanvas) glCanvas.addEventListener("webglcontextlost", onContextLost);
    startTabObserver();
  }

  function detachListeners() {
    if (stage) {
      stage.removeEventListener("pointerdown", onStagePointerDown);
      stage.removeEventListener("pointerup", onStagePointerUp);
      stage.removeEventListener("pointermove", onPointerMove);
      stage.removeEventListener("wheel", onWheel);
      stage.removeEventListener("contextmenu", onContextMenu);
    }
    if (resizeObserver) {
      try {
        resizeObserver.disconnect();
      } catch (_err) {
        // Ignore.
      }
      resizeObserver = null;
    }
    if (sensSlider) sensSlider.removeEventListener("input", onSensInput);
    parentElement.removeEventListener("click", onShellClick);
    window.removeEventListener("qcstudio:input", onQcStudioInput);
    window.removeEventListener("keydown", onWindowKeyDown);
    window.removeEventListener("keyup", onWindowKeyUp);
    if (typeof document !== "undefined") {
      document.removeEventListener?.("pointerlockchange", onPointerLockChange);
      document.removeEventListener?.("pointerlockerror", onPointerLockError);
      document.removeEventListener?.("mousemove", onLockedDocumentMove);
    }
    if (glCanvas) glCanvas.removeEventListener("webglcontextlost", onContextLost);
    stopTabObserver();
  }

  let initialized = false;

  function updateData(data, nextTriggerFn) {
    if (unmountTimer !== null) {
      clearTimeout(unmountTimer);
      unmountTimer = null;
    }
    currentTriggerFn = nextTriggerFn;
    const payload = data || {};
    const nextToken = String(payload.page_token || "");
    const tokenChanged = nextToken !== state.pageToken;

    if (!initialized) {
      if (payload.equipped_weapon_id) state.equippedWeaponId = String(payload.equipped_weapon_id);
      if (payload.rifle_variant === "ak47" || payload.rifle_variant === "m15") state.rifleVariant = payload.rifle_variant;
      if (HEAVY_IDS.includes(payload.heavy_weapon_id)) state.heavyWeaponId = payload.heavy_weapon_id;
      initialized = true;
    }

    state.pageToken = nextToken;
    state.slotToken = String(payload.slot_token || nextToken);
    recorder.setSlotToken(state.slotToken);
    state.qcTask = String(payload.qc_task || "");
    state.targetMode = payload.target_mode || "single_core";
    state.targets = Array.isArray(payload.targets) ? payload.targets : [];
    state.scale = Array.isArray(payload.scale) && payload.scale.length ? payload.scale : ["PASS", "FAIL", "UNCERTAIN"];
    state.weapons = Array.isArray(payload.weapons) ? payload.weapons : [];
    if (payload.atlas) state.atlas = payload.atlas;
    state.policy = payload.policy === "non_violent" ? "non_violent" : "standard";
    state.pistolMapsTo = payload.pistol_maps_to === "FAIL" ? "FAIL" : "UNCERTAIN";
    state.dwellRequiredSec = Math.max(0, Number(payload.dwell_required_sec || 0));
    state.pageConfirmed = Boolean(payload.page_confirmed);
    state.muted = Boolean(payload.muted);
    state.reducedMotion = Boolean(payload.reduced_motion);
    state.panelRatio = Number(payload.panel_ratio || 0.45);
    state.undoDepth = Number(payload.undo_depth || 0);
    foley.setMuted(state.muted);

    if (tokenChanged) {
      const elapsedMs = Math.max(0, Number(payload.dwell_elapsed_sec || 0) * 1000);
      state.pageEnteredAtMs = Date.now() - elapsedMs;
      state.localUndoStack = [];
      state.floatingTexts = [];
      state.shatter = 0;
      state.shatterImpulse.active = false;
      state.adsHeld = false;
      state.adsToggled = false;
      state.holdBreath = false;
      state.fpsYaw = 0;
      state.fpsPitch = 0;
      state.viewSyncMode = "sync";
      state.activeLeftTabIndex = 0;
      state.activeLeftTabLabel = "";
      if (threeEngine) threeEngine.clearDecals3D();
      if (state.isRecording) recorder.cancel();
    }

    const prevFlaggedIds = Object.keys(state.ratingsMap);
    const nextRatings = {};
    for (const t of state.targets) {
      if (t.current_rating === "FAIL" || t.current_rating === "UNCERTAIN") {
        nextRatings[t.target_id] = t.current_rating;
      }
    }
    const clearedIds = !tokenChanged ? prevFlaggedIds.filter((id) => !(id in nextRatings)) : [];
    state.ratingsMap = nextRatings;

    if (clearedIds.length > 0 && Date.now() - state.lastUndoSyncMs > 800) {
      const wasBulkClear = clearedIds.length > 1;
      state.localUndoStack = wasBulkClear
        ? []
        : state.localUndoStack.filter((item) => !(item.type === "single" && clearedIds.includes(item.targetId)));
      triggerUndoVisualFeedback(wasBulkClear ? "ALL REGIONS" : clearedIds[clearedIds.length - 1], wasBulkClear);
    }

    const targetKey = `${state.targetMode}:${state.targets.map((t) => t.target_id).join(",")}`;
    if (targetKey !== lastTargetKey) {
      lastTargetKey = targetKey;
      if (threeEngine) threeEngine.rebuildOrbitTargets(state.targets, state.targetMode);
    }

    const stats = payload.hud_stats || {};
    if (coinsPill) coinsPill.textContent = `🪙 ${Number(stats.coins || 0).toLocaleString()}`;
    if (calibPill) {
      const fsm = String(stats.fsm_state || "CALIBRATED");
      const shortMap = { CALIBRATED: "CALIB", WATCH: "WATCH", REMEDIATION: "REMED", ESCALATED_ALERT: "ALERT" };
      calibPill.textContent = shortMap[fsm] || fsm.slice(0, 6);
      calibPill.classList.remove("is-watch", "is-remediation", "is-escalated");
      if (fsm === "WATCH") calibPill.classList.add("is-watch");
      else if (fsm === "REMEDIATION") calibPill.classList.add("is-remediation");
      else if (fsm === "ESCALATED_ALERT") calibPill.classList.add("is-escalated");
    }

    const fb = payload.sentinel_feedback;
    if (fb && Number(fb.seq || 0) > state.lastSentinelSeq && sentinelBanner) {
      state.lastSentinelSeq = Number(fb.seq);
      const positive = Boolean(fb.is_positive);
      const bonus = Number(fb.sniper_pinpoint_bonus || 0) > 0 ? ` · +${fb.sniper_pinpoint_bonus} SNIPER` : "";
      const pts = Number(fb.score_delta || 0);
      const coins = Number(fb.coins_delta || 0);
      sentinelBanner.textContent = positive
        ? `🎯 VERIFIED (${fb.outcome}) ${pts >= 0 ? "+" : ""}${pts} PTS · ${coins >= 0 ? "+" : ""}${coins} 🪙${bonus}`
        : `⚠️ CALIBRATION REVIEW (${fb.outcome}) ${pts} PTS`;
      sentinelBanner.className = `cr-sentinel-banner ${positive ? "is-pass" : "is-miss"}`;
      sentinelBanner.hidden = false;
      foley.play(positive ? "sentinelPass" : "sentinelMiss", state.policy === "non_violent");
      if (state.bannerTimer) clearTimeout(state.bannerTimer);
      state.bannerTimer = setTimeout(() => {
        sentinelBanner.hidden = true;
      }, 4500);
    }

    ensureThreeBooted();
    if (state.viewSyncMode === "sync") syncFromDocumentTabs("", true);
    else {
      syncViewStripDom(discoverLeftMontageTabs(parentElement));
      applyAnatomicalView(state.viewSyncMode);
    }
    if (tokenChanged) {
      if (tabResyncTimer !== null) clearTimeout(tabResyncTimer);
      tabResyncTimer = setTimeout(() => {
        tabResyncTimer = null;
        if (parentElement.isConnected) syncFromDocumentTabs("", false);
      }, 80);
    }
    updateDwellMetrics();
    updateXrayState();
    updateEngineBadge();
    syncControlsDom();
    wakeRender();
  }

  function scheduleCleanup() {
    detachListeners();
    if (tabResyncTimer !== null) {
      clearTimeout(tabResyncTimer);
      tabResyncTimer = null;
    }
    if (rafId !== null && typeof globalThis.cancelAnimationFrame === "function") {
      globalThis.cancelAnimationFrame(rafId);
      rafId = null;
    }
    unmountTimer = setTimeout(() => {
      unmountTimer = null;
      if (!parentElement.isConnected) {
        recorder.destroy();
        foley.destroy();
        if (niivueBridge) {
          niivueBridge.dispose();
          niivueBridge = null;
        }
        if (threeEngine) {
          threeEngine.dispose();
          threeEngine = null;
        }
        INSTANCE_MAP.delete(parentElement);
      }
    }, 120);
  }

  attachListeners();
  return { updateData, attachListeners, scheduleCleanup, renderFrame, state };
}

export {
  BILATERAL_MIRROR_MAP,
  DEFAULT_ASSET_URLS,
  STEEL_TARGETS_SPEC,
  VIEW_SYNC_DEFAULTS,
  computeBrainRotationForView,
  computeDrone3DPos,
  computeResponsiveRangeLayout,
  computeShatterEnvelope,
  createFoleyEngine,
  createFoleySynth,
  createNiiVueBridge,
  createThreeRangeEngine,
  createThreeViewmodelSystem,
  discoverLeftMontageTabs,
  formatMontageTabChipLabel,
  formatTargetCalloutTitle,
  isOuterPanelChromeTab,
  projectFpsWorldPoint2D,
  raycastCenterFallback2D,
  resolveAbsoluteAssetUrl,
  resolveBilateralMirrorView,
  resolveMontageTabView,
  stepBrainRotation,
};

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  if (!parentElement) return () => {};

  let controller = INSTANCE_MAP.get(parentElement);
  if (!controller) {
    controller = createController(parentElement, setTriggerValue);
    INSTANCE_MAP.set(parentElement, controller);
  } else {
    controller.attachListeners();
  }

  controller.updateData(data, setTriggerValue);
  return () => {
    controller.scheduleCleanup();
  };
}
"""

CORTEX_RANGE_JS = "\n".join(
    [
        _EMBEDDED_WALKIE_TALKIE_JS,
        SHARED_AUDIO_FOLEY_JS,
        SHADERS_GEOMETRY_JS,
        WEAPONS_HUD_JS,
        VIEWPORT_CONTROLLER_JS,
    ]
)

__all__ = [
    "CORTEX_RANGE_CSS",
    "CORTEX_RANGE_HTML",
    "CORTEX_RANGE_JS",
    "DK_PARCEL_LAYOUT",
    "FRAG_SHADER_SRC",
    "PREPROC_DRONE_LAYOUT",
    "SHARED_AUDIO_FOLEY_JS",
    "SHADERS_GEOMETRY_JS",
    "SUBCORTICAL_NUCLEI_LAYOUT",
    "VERT_SHADER_SRC",
    "VIEWPORT_CONTROLLER_JS",
    "WEAPONS_HUD_JS",
]
