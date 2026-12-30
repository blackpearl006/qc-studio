"""Cohesive asset modules and viewport controller assembly for Cortex Range FPS."""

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

const CAM_ANGLES = {
  lateral: { yaw: -1.35, pitch: 0.10 },
  medial: { yaw: 1.52, pitch: 0.08 },
  superior: { yaw: 0.0, pitch: 1.38 },
  inferior: { yaw: 0.0, pitch: -1.34 },
};
const CAM_ORDER = ["lateral", "medial", "superior", "inferior"];
const HEMI_ORDER = ["dual", "lh", "rh"];
const HEAVY_IDS = ["bazooka", "tank", "torpedo", "f35"];

const LOBE_CAMERA = {
  all: { yaw: -1.35, pitch: 0.10, zoom: 1.0, panX: 0, panY: 0 },
  frontal: { yaw: -0.78, pitch: 0.18, zoom: 1.48, panX: -0.18, panY: -0.06 },
  temporal: { yaw: -1.52, pitch: -0.10, zoom: 1.52, panX: 0.02, panY: 0.18 },
  parietal: { yaw: -1.72, pitch: 0.44, zoom: 1.48, panX: 0.12, panY: -0.18 },
  occipital: { yaw: -2.55, pitch: 0.04, zoom: 1.52, panX: 0.16, panY: 0.04 },
};

// ---------- Main Stateful Viewport Controller ----------
function createController(parentElement, setTriggerValue) {
  const q = (sel) => parentElement.querySelector(`[data-el="${sel}"]`);
  const shellEl = q("shell") || parentElement;
  const stage = q("stage");
  const glCanvas = q("gl-canvas");
  const fbCanvas = q("fb-canvas");
  const hudCanvas = q("hud-canvas");
  const statusPill = q("status-pill");
  const statusText = q("status-text");
  const coinsPill = q("coins-pill");
  const calibPill = q("calib-pill");
  const streakPill = q("streak-pill");
  const muteBtn = q("mute-btn");
  const camGroup = q("cam-group");
  const hemiGroup = q("hemi-group");
  const lobeGroup = q("lobe-group");
  const lobeSelect = q("lobe-select");
  const modeTag = q("mode-tag");
  const atlasBtn = q("atlas-btn");
  const xrayBtn = q("xray-btn");
  const rifleBtn = q("rifle-btn");
  const scopeBtn = q("scope-btn");
  const engineBadge = q("engine-badge");
  const sentinelBanner = q("sentinel-banner");
  const micToast = q("mic-toast");
  const stageHint = q("stage-hint");
  const weaponRow = q("weapon-row");
  const heavyRow = q("heavy-row");
  const chipsEl = q("chips");
  const dwellFill = q("dwell-fill");
  const dwellLabel = q("dwell-label");
  const pttBtn = q("ptt-btn");
  const undoBtn = q("undo-btn");
  const confirmBtn = q("confirm-btn");

  const hudCtx = hudCanvas ? hudCanvas.getContext("2d") : null;
  const fbCtx = fbCanvas ? fbCanvas.getContext("2d") : null;
  const foley = createFoleySynth();

  let glRenderer = glCanvas ? createWebGLBrainRenderer(glCanvas) : null;
  let useFallback2D = !glRenderer;
  if (useFallback2D && glCanvas && fbCanvas) {
    glCanvas.hidden = true;
    fbCanvas.hidden = false;
  }

  const state = {
    pageToken: "",
    slotToken: "",
    qcTask: "",
    targetMode: "single_core",
    targets: [],
    scale: ["PASS", "FAIL", "UNCERTAIN"],
    weapons: [],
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
    pageEnteredAtMs: Date.now(),
    muted: false,
    reducedMotion: false,
    motionPaused: false,
    panelRatio: 0.42,
    camPreset: "lateral",
    hemiMode: "dual",
    lobeFocus: "all",
    cam: { yaw: -1.35, pitch: 0.10, zoom: 1.0, panX: 0, panY: 0 },
    targetCam: { yaw: -1.35, pitch: 0.10, zoom: 1.0, panX: 0, panY: 0 },
    scoped: false,
    atlasVivid: false,
    xrayManual: false,
    xrayActive: false,
    cursorX: 200,
    cursorY: 180,
    hoveredIdx: -1,
    hoveredTarget: null,
    lhSamples: [],
    rhSamples: [],
    parcelTable: buildParcelVoronoiTable([], "single_core"),
    droneHits: [],
    parcelStates: new Float32Array(72),
    domeColor: new Float32Array([0.08, 0.78, 0.54]),
    rippleFlat: new Float32Array(32),
    ripples: [],
    decalFlat: new Float32Array(80),
    decalColorFlat: new Float32Array(60),
    decals: [],
    tracers: [],
    particles: [],
    floatingTexts: [],
    lastMuzzlePos: [280, 260],
    recoil: 0,
    shake: 0,
    muzzleFlash: 0,
    shatter: 0,
    shatterImpulse: { active: false, age: 0, peakSec: 0.45, totalSec: 1.12 },
    scanWaveY: -2.5,
    scanWaveActive: false,
    heavyFx: null,
    hitMarker: { age: 9, x: 0, y: 0, color: "#ef4444" },
    hasInteracted: false,
    isRecording: false,
    recElapsedSec: 0,
    walkieLift: 0,
    vuHistory: new Float32Array(14),
    timeSec: 0,
    lastSentinelSeq: 0,
    lastUndoSyncMs: 0,
    bannerTimer: null,
    micToastTimer: null,
  };

  let currentTriggerFn = setTriggerValue;
  let rafId = null;
  let lastFrameMs = performance.now();
  let unmountTimer = null;
  let dragInfo = null;
  let lastMeshKey = "";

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
      showMicToast(isPermOrBlocked ? "🎙️ Mic blocked — use Voice Note box" : detail);
      syncControlsDom();
      wakeRender();
    },
  });

  function markInteracted() {
    if (state.hasInteracted) return;
    state.hasInteracted = true;
    if (stageHint) stageHint.classList.add("is-faded");
  }

  function showMicToast(msg) {
    if (!micToast) return;
    micToast.textContent = msg;
    micToast.hidden = false;
    if (state.micToastTimer) clearTimeout(state.micToastTimer);
    state.micToastTimer = setTimeout(() => {
      micToast.hidden = true;
    }, 5200);
  }

  function updateEngineBadge() {
    if (!engineBadge) return;
    engineBadge.textContent = useFallback2D ? "Canvas 2D PBR" : "WebGL2 PBR";
    engineBadge.classList.toggle("is-fallback", useFallback2D);
  }

  function switchToFallback2D() {
    useFallback2D = true;
    if (glCanvas) glCanvas.hidden = true;
    if (fbCanvas) fbCanvas.hidden = false;
    updateEngineBadge();
    wakeRender();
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

  function isDwellSatisfied() {
    return state.dwellRequiredSec <= 0.01 || currentDwellElapsedSec() >= state.dwellRequiredSec || flaggedEntries().length > 0 || state.pageConfirmed;
  }

  function getViewportWidth() {
    const stageW = stage ? stage.getBoundingClientRect().width || stage.clientWidth : 0;
    const shellW = shellEl ? shellEl.clientWidth : 0;
    return Math.max(1, Math.round(stageW || shellW || 420));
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
    return state.weapons.find((w) => w.weapon_id === id) || state.weapons[0] || {
      weapon_id: "rifle",
      weapon_class: "rifle",
      display_name: "Tactical Rifle",
      default_verdict: "FAIL",
      default_confidence: "high",
      default_precision: "standard",
      default_target_scope: "region_or_facet",
      accent: "#ef4444",
    };
  }

  function syncParcelUniforms() {
    state.parcelStates.fill(0);
    const flagged = flaggedEntries();
    if (state.targetMode === "surface_68" && state.parcelTable && state.parcelTable.count > 0) {
      for (let slot = 0; slot < state.parcelTable.count; slot += 1) {
        const entry = state.parcelTable.entries[slot];
        const lhIdx = entry.lhTargetIdx;
        const rhIdx = entry.rhTargetIdx;
        if (lhIdx >= 0 && lhIdx < state.targets.length) {
          const val = state.ratingsMap[state.targets[lhIdx].target_id];
          if (val === "FAIL") state.parcelStates[slot] = 3.0;
          else if (val === "UNCERTAIN") state.parcelStates[slot] = 2.0;
          else if (lhIdx === state.hoveredIdx) state.parcelStates[slot] = 1.0;
          else if (state.pageConfirmed) state.parcelStates[slot] = 4.0;
        }
        if (rhIdx >= 0 && rhIdx < state.targets.length) {
          const val = state.ratingsMap[state.targets[rhIdx].target_id];
          if (val === "FAIL") state.parcelStates[34 + slot] = 3.0;
          else if (val === "UNCERTAIN") state.parcelStates[34 + slot] = 2.0;
          else if (rhIdx === state.hoveredIdx) state.parcelStates[34 + slot] = 1.0;
          else if (state.pageConfirmed) state.parcelStates[34 + slot] = 4.0;
        }
      }
    } else {
      for (let i = 0; i < Math.min(72, state.targets.length); i += 1) {
        const t = state.targets[i];
        const val = state.ratingsMap[t.target_id];
        if (val === "FAIL") state.parcelStates[i] = 3.0;
        else if (val === "UNCERTAIN") state.parcelStates[i] = 2.0;
        else if (i === state.hoveredIdx) state.parcelStates[i] = 1.0;
        else if (state.pageConfirmed) state.parcelStates[i] = 4.0;
      }
    }

    const hasFail = flagged.some((e) => e.rating === "FAIL");
    const hasUnc = flagged.some((e) => e.rating === "UNCERTAIN");
    if (hasFail) {
      state.domeColor.set([0.94, 0.25, 0.28]);
    } else if (hasUnc) {
      state.domeColor.set([0.96, 0.65, 0.14]);
    } else {
      state.domeColor.set([0.08, 0.80, 0.56]);
    }
  }

  function shortWeaponLabel(weaponId) {
    const nv = state.policy === "non_violent";
    if (nv) {
      const mapNv = {
        pistol: "Probe",
        rifle: "Laser",
        sniper: "Loupe",
        bazooka: "Mag Pod",
        tank: "Cryo",
        torpedo: "Sonic",
        f35: "Orbital",
      };
      return mapNv[weaponId] || weaponId;
    }
    const mapStd = {
      pistol: "Pistol",
      rifle: "M15/AK",
      sniper: "Sniper",
      bazooka: "Bazooka",
      tank: "Tank",
      torpedo: "Torpedo",
      f35: "F-35",
    };
    return mapStd[weaponId] || weaponId;
  }

  function syncControlsDom() {
    const flagged = flaggedEntries();
    const hasFail = flagged.some((e) => e.rating === "FAIL");
    const hasUnc = flagged.some((e) => e.rating === "UNCERTAIN");

    if (statusPill && statusText) {
      statusPill.classList.remove("is-clear", "is-uncertain", "is-fail", "is-confirmed");
      if (hasFail) {
        statusPill.classList.add("is-fail");
        statusText.textContent = `FAIL (${flagged.length})`;
        statusPill.title = `DEFECTS FLAGGED (${flagged.length})`;
      } else if (hasUnc) {
        statusPill.classList.add("is-uncertain");
        statusText.textContent = `UNCERTAIN (${flagged.length})`;
        statusPill.title = `UNCERTAIN FLAGGED (${flagged.length})`;
      } else if (state.pageConfirmed) {
        statusPill.classList.add("is-confirmed");
        statusText.textContent = "CONFIRMED";
        statusPill.title = "CONFIRMED ALL CLEAR (PASS)";
      } else {
        statusPill.classList.add("is-clear");
        statusText.textContent = "ALL CLEAR";
        statusPill.title = "ALL CLEAR (PASS) — Pending Confirm";
      }
    }

    const isDroneMode = state.targetMode === "preproc_drones";
    if (muteBtn) muteBtn.textContent = state.muted ? "🔇" : "🔊";
    if (camGroup) camGroup.hidden = isDroneMode;
    if (hemiGroup) hemiGroup.hidden = !(state.targetMode === "surface_68" || state.targetMode === "volume_21");
    // Hide Lobe selector in volume_21, preproc_drones, single_core, and generic_multi (surface_68 only).
    if (lobeGroup) lobeGroup.hidden = state.targetMode !== "surface_68";
    if (lobeSelect && lobeSelect.value !== state.lobeFocus) lobeSelect.value = state.lobeFocus;
    if (modeTag) {
      modeTag.hidden = !isDroneMode;
      modeTag.textContent = `${state.targets.length} Artifact Drones · Orbit`;
    }
    if (atlasBtn) {
      atlasBtn.hidden = state.targetMode !== "surface_68";
      atlasBtn.classList.toggle("is-active", Boolean(state.atlasVivid));
      atlasBtn.setAttribute("aria-pressed", state.atlasVivid ? "true" : "false");
      atlasBtn.title = state.atlasVivid
        ? "Atlas: Vivid FreeSurfer Desikan-Killiany colors (click for realistic wet pial)"
        : "Atlas: Realistic wet pial cortex (click for vivid FreeSurfer DK colors)";
    }
    if (xrayBtn) {
      xrayBtn.hidden = state.targetMode !== "volume_21";
      xrayBtn.classList.toggle("is-active", state.xrayActive);
    }
    if (rifleBtn) {
      rifleBtn.hidden = !(state.equippedWeaponId === "rifle" && state.policy === "standard");
      rifleBtn.textContent = state.rifleVariant === "ak47" ? "AK-47" : "M15";
    }
    if (scopeBtn) scopeBtn.classList.toggle("is-active", state.scoped);
    if (stage) stage.classList.toggle("is-scoped", state.scoped);

    for (const btn of parentElement.querySelectorAll("[data-ratio]")) {
      const r = Number(btn.getAttribute("data-ratio"));
      btn.classList.toggle("is-active", Math.abs(r - state.panelRatio) < 0.025);
    }
    for (const btn of parentElement.querySelectorAll("[data-cam]")) {
      btn.classList.toggle("is-active", btn.getAttribute("data-cam") === state.camPreset);
    }
    for (const btn of parentElement.querySelectorAll("[data-hemi]")) {
      btn.classList.toggle("is-active", btn.getAttribute("data-hemi") === state.hemiMode);
    }

    if (weaponRow) {
      const heavySpec = getWeaponById(state.heavyWeaponId);
      const rifleRole = state.policy === "standard" ? `FAIL · ${state.rifleVariant === "ak47" ? "AK" : "M15"}` : "FAIL · High";
      const slots = [
        { slot: "1", weapon: getWeaponById("pistol"), label: shortWeaponLabel("pistol"), role: state.pistolMapsTo },
        { slot: "2", weapon: getWeaponById("rifle"), label: shortWeaponLabel("rifle"), role: rifleRole },
        { slot: "3", weapon: getWeaponById("sniper"), label: shortWeaponLabel("sniper"), role: "Pinpoint" },
        { slot: "4", weapon: heavySpec, label: state.policy === "non_violent" ? "Sweep" : "Heavy", role: "All-Fail" },
      ];
      weaponRow.innerHTML = "";
      for (const item of slots) {
        const w = item.weapon;
        const equipped =
          item.slot === "4"
            ? HEAVY_IDS.includes(state.equippedWeaponId)
            : state.equippedWeaponId === w.weapon_id;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `cr-weapon-btn${equipped ? " is-equipped" : ""}`;
        btn.style.setProperty("--accent", w.accent || "#38bdf8");
        btn.setAttribute("data-equip", item.slot === "4" ? state.heavyWeaponId : w.weapon_id);
        btn.title = `${w.display_name} (${item.role})`;
        btn.innerHTML = `<span class="cr-weapon-top"><span class="cr-weapon-slot">[${item.slot}]</span><span class="cr-weapon-name"></span></span><span class="cr-weapon-role">${item.role}</span>`;
        btn.querySelector(".cr-weapon-name").textContent = item.label;
        weaponRow.appendChild(btn);
      }
    }

    if (heavyRow) {
      heavyRow.innerHTML = "";
      for (const hId of HEAVY_IDS) {
        const hw = getWeaponById(hId);
        const btn = document.createElement("button");
        btn.type = "button";
        const active = state.heavyWeaponId === hId && HEAVY_IDS.includes(state.equippedWeaponId);
        btn.className = `cr-heavy-pill${active ? " is-active" : ""}`;
        btn.setAttribute("data-heavy", hId);
        btn.title = hw.display_name;
        btn.textContent = shortWeaponLabel(hId);
        heavyRow.appendChild(btn);
      }
    }

    if (chipsEl) {
      chipsEl.innerHTML = "";
      if (!flagged.length) {
        const empty = document.createElement("span");
        empty.className = "cr-chip-empty";
        empty.textContent = "🟢 Intact scan — 0 flagged regions (Default PASS)";
        chipsEl.appendChild(empty);
      } else {
        for (const item of flagged.slice(0, 14)) {
          const chip = document.createElement("span");
          chip.className = `cr-chip${item.rating === "UNCERTAIN" ? " is-uncertain" : ""}`;
          const labelSpan = document.createElement("span");
          labelSpan.textContent = `${item.target.target_id} (${item.rating})`;
          const xBtn = document.createElement("button");
          xBtn.type = "button";
          xBtn.className = "cr-chip-x";
          xBtn.textContent = "×";
          xBtn.title = `Clear ${item.target.target_id}`;
          xBtn.setAttribute("data-clear-target", item.target.target_id);
          chip.appendChild(labelSpan);
          chip.appendChild(xBtn);
          chipsEl.appendChild(chip);
        }
        if (flagged.length > 14) {
          const more = document.createElement("span");
          more.className = "cr-chip";
          more.textContent = `+${flagged.length - 14} more`;
          chipsEl.appendChild(more);
        }
      }
    }

    if (pttBtn) {
      pttBtn.classList.toggle("is-recording", state.isRecording);
      pttBtn.textContent = state.isRecording ? `● REC ${state.recElapsedSec.toFixed(1)}s` : "📻 PTT [T]";
    }
    if (undoBtn) {
      const hasUndo = state.localUndoStack.length > 0 || state.undoDepth > 0 || flagged.length > 0;
      undoBtn.disabled = !hasUndo;
    }

    updateDwellDom();
  }

  function updateDwellDom() {
    const elapsed = currentDwellElapsedSec();
    const req = state.dwellRequiredSec;
    const flagged = flaggedEntries();
    const armed = isDwellSatisfied();
    const pct = req <= 0.01 ? 100 : clamp((elapsed / req) * 100, 0, 100);
    const viewW = getViewportWidth();
    const isNarrow = viewW < 395 || state.panelRatio <= 0.38;
    if (shellEl && shellEl.classList) {
      shellEl.classList.toggle("is-compact", viewW < 360);
    }

    if (dwellFill) {
      dwellFill.style.width = `${armed ? 100 : pct.toFixed(1)}%`;
      dwellFill.classList.toggle("is-armed", armed);
    }
    if (dwellLabel) {
      dwellLabel.classList.toggle("is-armed", armed);
      if (flagged.length > 0) {
        dwellLabel.textContent = `${flagged.length} Flagged · Ready`;
      } else if (armed) {
        dwellLabel.textContent = req <= 0.01 ? "Revisit · Armed" : "Dwell OK · Armed";
      } else {
        dwellLabel.textContent = `Inspect ${elapsed.toFixed(1)}s / ${req.toFixed(1)}s`;
      }
    }
    if (confirmBtn) {
      confirmBtn.classList.toggle("is-waiting", !armed);
      confirmBtn.classList.toggle("is-flagged", flagged.length > 0);
      if (flagged.length > 0) {
        confirmBtn.textContent = isNarrow ? "✅ CONFIRM FLAGGED ↵" : "✅ CONFIRM FLAGGED & NEXT ↵";
      } else if (armed) {
        confirmBtn.textContent = isNarrow ? "✅ CONFIRM CLEAR ↵" : "✅ CONFIRM ALL CLEAR & NEXT ↵";
      } else {
        const rem = Math.max(0, req - elapsed).toFixed(1);
        confirmBtn.textContent = isNarrow ? `⏳ WAIT (${rem}s)...` : `⏳ INSPECTING (${rem}s)...`;
      }
    }
  }

  function equipWeapon(weaponId, syncPref = true) {
    const prevWeapon = state.equippedWeaponId;
    if (HEAVY_IDS.includes(weaponId)) {
      state.heavyWeaponId = weaponId;
    }
    state.equippedWeaponId = weaponId;
    if (weaponId !== "sniper" && state.scoped) {
      state.scoped = false;
      updateXrayState();
    }
    if (syncPref && weaponId !== prevWeapon) {
      emitPluginAction({ action_type: "update_plugin_pref", key: "equipped_weapon_id", value: weaponId });
    }
    syncControlsDom();
    wakeRender();
  }

  function updateXrayState() {
    state.xrayActive = state.targetMode === "volume_21" && (state.xrayManual || state.scoped);
  }

  function setScoped(nextScoped) {
    const val = Boolean(nextScoped);
    if (val === state.scoped) return;
    state.scoped = val;
    if (val && state.equippedWeaponId !== "sniper") {
      state.equippedWeaponId = "sniper";
      emitPluginAction({ action_type: "update_plugin_pref", key: "equipped_weapon_id", value: "sniper" });
    }
    updateXrayState();
    foley.play("scope", state.policy === "non_violent");
    syncControlsDom();
    wakeRender();
  }

  function setCameraPreset(preset) {
    if (!CAM_ANGLES[preset]) return;
    state.camPreset = preset;
    state.lobeFocus = "all";
    state.hoveredIdx = -1;
    state.hoveredTarget = null;
    let targetYaw = CAM_ANGLES[preset].yaw;
    if (preset === "medial") {
      if (state.hemiMode === "dual" && state.targetMode === "surface_68") {
        state.hemiMode = "lh";
      }
      targetYaw = state.hemiMode === "rh" ? -1.52 : 1.52;
    } else if (preset === "lateral") {
      targetYaw = state.hemiMode === "rh" ? 1.35 : -1.35;
    }
    state.targetCam.yaw = targetYaw;
    state.targetCam.pitch = CAM_ANGLES[preset].pitch;
    state.targetCam.zoom = 1.0;
    state.targetCam.panX = 0;
    state.targetCam.panY = 0;
    syncControlsDom();
    wakeRender();
  }

  function setLobeFocus(lobe) {
    const cfg = LOBE_CAMERA[lobe] || LOBE_CAMERA.all;
    state.lobeFocus = lobe;
    state.hoveredIdx = -1;
    state.hoveredTarget = null;
    state.targetCam = { ...cfg };
    syncControlsDom();
    wakeRender();
  }

  function pickTargetAt(px, py, mats, width, height) {
    if (!state.targets.length) return { idx: -1, target: null, hitPos3: [0, 0, 0] };

    if (state.targetMode === "preproc_drones" || state.targetMode === "generic_multi") {
      let best = null;
      for (let i = 0; i < state.targets.length; i += 1) {
        const t = state.targets[i];
        const pos3 =
          state.targetMode === "preproc_drones"
            ? computeDrone3DPos(t, state.timeSec, state.reducedMotion)
            : t.pos || [1.2, 0, 0];
        const pr = projectPoint3D(pos3, mats, width, height);
        const r = clamp(pr.scalePx * 0.14, 15, 28) * 1.28;
        const d = Math.hypot(px - pr.sx, py - pr.sy);
        if (d <= r && (!best || pr.depth < best.depth)) {
          best = { idx: i, target: t, hitPos3: pos3, depth: pr.depth };
        }
      }
      return best || { idx: -1, target: null, hitPos3: [0, 0, 0] };
    }

    if (state.targetMode === "volume_21") {
      let best = null;
      for (let i = 0; i < state.targets.length; i += 1) {
        const t = state.targets[i];
        if (state.hemiMode === "lh" && t.hemisphere === "R") continue;
        if (state.hemiMode === "rh" && t.hemisphere === "L") continue;
        const pos = t.pos || [0, 0, 0];
        const pr = projectPoint3D(pos, mats, width, height);
        const rPx = clamp(pr.scalePx * (state.xrayActive ? 0.16 : 0.13), 10, 28);
        const d = Math.hypot(px - pr.sx, py - pr.sy);
        if (d <= rPx && (!best || pr.depth < best.depth)) {
          best = { idx: i, target: t, hitPos3: pos, depth: pr.depth };
        }
      }
      return best || { idx: -1, target: null, hitPos3: [0, 0, 0] };
    }

    if (state.targetMode === "surface_68") {
      const pools = [];
      if (state.hemiMode !== "rh") pools.push(state.lhSamples);
      if (state.hemiMode !== "lh") pools.push(state.rhSamples);
      let best = null;
      const pickRad = state.scoped ? 18 : 24;
      for (const samples of pools) {
        for (let i = 0; i < samples.length; i += 1) {
          const s = samples[i];
          if (state.hemiMode === "dual" && s.isMedial) continue;
          const rn = rotateNormal3D(s.norm, mats.rotMat);
          if (rn[2] <= 0.02) continue;
          const pr = projectPoint3D(s.pos, mats, width, height);
          const vp = pr.viewPos;
          const vLen = Math.hypot(vp[0], vp[1], vp[2]) || 1.0;
          const ndotv = (rn[0] * -vp[0] + rn[1] * -vp[1] + rn[2] * -vp[2]) / vLen;
          if (ndotv <= 0.08) continue;
          const d = Math.hypot(px - pr.sx, py - pr.sy);
          if (d <= pickRad) {
            const score = pr.depth * 26 + d * 0.45;
            if (!best || score < best.score) {
              best = { sample: s, score, depth: pr.depth };
            }
          }
        }
      }
      if (!best) return { idx: -1, target: null, hitPos3: [0, 0, 0] };
      // Evaluate the EXACT SAME 34-centroid Voronoi metric as FRAG_SHADER_SRC for 1:1 hover/highlight/click match!
      const voronoiHit = evaluateCorticalVoronoi(best.sample.pos, best.sample.medialVal, state.parcelTable);
      return {
        idx: voronoiHit.targetIdx,
        target: state.targets[voronoiHit.targetIdx] || null,
        hitPos3: best.sample.pos,
        depth: best.depth,
      };
    }

    const cPr = projectPoint3D([0, 0, 0], mats, width, height);
    const d = Math.hypot(px - cPr.sx, py - cPr.sy);
    if (d <= cPr.scalePx * 0.96) {
      return {
        idx: 0,
        target: state.targets[0],
        hitPos3: [((px - cPr.sx) / Math.max(1, cPr.scalePx)) * 0.85, -((py - cPr.sy) / Math.max(1, cPr.scalePx)) * 0.85, 0.48],
      };
    }
    return { idx: -1, target: null, hitPos3: [0, 0, 0] };
  }

  function addDecalAndRipple(pos3, rating) {
    const col = rating === "UNCERTAIN" ? [0.96, 0.65, 0.14] : [0.95, 0.24, 0.28];
    state.ripples.push({ pos: pos3, age: 0.001 });
    if (state.ripples.length > 8) state.ripples.shift();
    state.decals.push({ pos: pos3, rad: 0.12, color: col });
    if (state.decals.length > 20) state.decals.shift();
  }

  function spawnParticles(sx, sy, color, count, spawnCasing = false) {
    if (state.reducedMotion) return;
    for (let i = 0; i < count; i += 1) {
      const ang = Math.random() * Math.PI * 2;
      const spd = 45 + Math.random() * 165;
      state.particles.push({
        x: sx,
        y: sy,
        vx: Math.cos(ang) * spd,
        vy: Math.sin(ang) * spd - 35,
        age: 0,
        life: 0.28 + Math.random() * 0.35,
        color,
        w: 2 + Math.random() * 3.5,
        h: 2 + Math.random() * 3.5,
      });
    }
    if (spawnCasing && stage) {
      const rect = stage.getBoundingClientRect();
      state.particles.push({
        x: rect.width * 0.76,
        y: rect.height * 0.78,
        vx: 72 + Math.random() * 58,
        vy: -145 - Math.random() * 50,
        age: 0,
        life: 0.62,
        color: state.policy === "non_violent" ? "#7dd3fc" : "#eab308",
        w: 7.5,
        h: 3.0,
        isCasing: true,
        rot: Math.random() * Math.PI,
        vrot: 14 + Math.random() * 14,
      });
    }
  }

  function spawnFloatingText(sx, sy, text, color) {
    state.floatingTexts.push({ x: sx, y: sy, text, color, age: 0, life: 0.95 });
    if (state.floatingTexts.length > 6) state.floatingTexts.shift();
  }

  function fireEquippedWeapon(px, py) {
    if (!stage) return;
    markInteracted();
    const rect = stage.getBoundingClientRect();
    const width = Math.max(1, rect.width);
    const height = Math.max(1, rect.height);
    const shakeMag = state.reducedMotion ? 0 : state.shake * 0.06;
    const renderCam =
      shakeMag > 0.001
        ? {
            ...state.cam,
            panX: (state.cam.panX || 0) + (Math.random() * 2 - 1) * shakeMag,
            panY: (state.cam.panY || 0) + (Math.random() * 2 - 1) * shakeMag,
          }
        : state.cam;
    const mats = buildCameraMatrices(renderCam, width, height, state.targetMode);
    const weapon = getWeaponById(state.equippedWeaponId);
    const isHeavy = weapon.weapon_class === "heavy_bulk";
    const mz = state.scoped ? [width * 0.5, height * 0.92] : state.lastMuzzlePos || [width * 0.70, height * 0.78];

    const picked = pickTargetAt(px, py, mats, width, height);
    if (!isHeavy && !picked.target) {
      state.recoil = 0.55;
      state.muzzleFlash = 0.7;
      foley.play(weapon.weapon_id, state.policy === "non_violent");
      state.tracers.push({ x0: mz[0], y0: mz[1], x1: px, y1: py, age: 0, life: 0.14, color: weapon.accent });
      wakeRender();
      return;
    }

    const verdict = weapon.default_verdict === "UNCERTAIN" && state.scale.includes("UNCERTAIN")
      ? "UNCERTAIN"
      : state.scale.includes("FAIL")
        ? "FAIL"
        : state.scale[state.scale.length - 1] || "FAIL";

    state.recoil = isHeavy ? 1.0 : weapon.weapon_id === "sniper" ? 0.92 : weapon.weapon_id === "rifle" ? 0.68 : 0.48;
    state.shake = state.reducedMotion ? 0 : isHeavy ? 1.0 : weapon.weapon_id === "sniper" ? 0.50 : weapon.weapon_id === "rifle" ? 0.24 : 0.14;
    state.muzzleFlash = 1.0;
    state.hitMarker = { age: 0, x: px, y: py, color: weapon.accent || "#ef4444" };
    state.tracers.push({ x0: mz[0], y0: mz[1], x1: px, y1: py, age: 0, life: isHeavy ? 0.30 : 0.18, color: weapon.accent || "#ef4444" });
    spawnParticles(px, py, weapon.accent || "#ef4444", isHeavy ? 28 : 14, !isHeavy);
    foley.play(weapon.weapon_id, state.policy === "non_violent");

    if (isHeavy) {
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
      state.heavyFx = {
        weaponId: weapon.weapon_id,
        age: 0,
        duration: weapon.weapon_id === "f35" ? 1.05 : 0.74,
        tx: width * 0.5,
        ty: height * 0.48,
      };
      addDecalAndRipple([0, 0, 0.5], verdict);
      spawnFloatingText(width * 0.5, height * 0.44, `ALL REGIONS · ${verdict}`, verdict === "FAIL" ? "#fca5a5" : "#fde68a");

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
    } else {
      const target = picked.target;
      const prevVal = state.ratingsMap[target.target_id] ?? null;
      state.ratingsMap[target.target_id] = verdict;
      state.localUndoStack.push({ type: "single", targetId: target.target_id, prevVal });
      state.pageConfirmed = true;
      addDecalAndRipple(picked.hitPos3, verdict);
      const hitTag = state.targetMode === "single_core" ? verdict : `${target.target_id} · ${verdict}`;
      spawnFloatingText(px, py, hitTag, verdict === "UNCERTAIN" ? "#fcd34d" : "#fca5a5");

      if (state.targetMode === "single_core") {
        emitPluginAction({
          action_type: "set_rating",
          qc_task: state.qcTask,
          rating: verdict,
          weapon_class: weapon.weapon_class,
          confidence: weapon.default_confidence,
          precision: state.scoped ? "pinpoint" : weapon.default_precision,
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
          precision: state.scoped || weapon.weapon_class === "sniper" ? "pinpoint" : weapon.default_precision,
          target_scope: state.scoped || weapon.weapon_class === "sniper" ? "pinpoint_facet" : "region_or_facet",
        });
      }
    }

    syncParcelUniforms();
    syncControlsDom();
    wakeRender();
  }

  function triggerUndoVisualFeedback(undoneLabel = "", isBulk = false) {
    // Reverse-gravity magnetic reassembly: stop outward expansion and smoothly pull fragments back to 0.
    state.shatterImpulse.active = false;
    if (state.reducedMotion) {
      state.shatter = 0.0;
    } else if (state.shatter > 0.02) {
      state.shatter = Math.min(state.shatter, 0.65);
    } else if (isBulk) {
      state.shatter = 0.34;
    }
    if (state.decals.length > 0) state.decals.pop();
    foley.play("undo", state.policy === "non_violent");
    const rect = stage ? stage.getBoundingClientRect() : { width: 420, height: 375 };
    const w = Math.max(1, rect.width || 420);
    const h = Math.max(1, rect.height || 375);
    const label = undoneLabel ? `↩ UNDO_LAST_SHOT · ${undoneLabel}` : "↩ UNDO_LAST_SHOT";
    spawnFloatingText(w * 0.5, h * 0.42, label, "#7dd3fc");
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
    syncParcelUniforms();
    syncControlsDom();
    wakeRender();
  }

  function undoLastShot({ emitAction = true } = {}) {
    const flaggedBefore = flaggedEntries();
    const hasUndo =
      state.localUndoStack.length > 0 ||
      flaggedBefore.length > 0 ||
      state.decals.length > 0 ||
      state.undoDepth > 0;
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
    syncParcelUniforms();
    syncControlsDom();
    wakeRender();
    return true;
  }

  function triggerConfirmNext() {
    if (!isDwellSatisfied()) {
      const rem = Math.max(0.1, state.dwellRequiredSec - currentDwellElapsedSec());
      showMicToast(`Inspect scan for ${rem.toFixed(1)}s more before confirming All-Clear.`);
      wakeRender();
      return;
    }
    const flagged = flaggedEntries();
    if (flagged.length === 0) {
      state.scanWaveActive = true;
      state.scanWaveY = -1.35;
      foley.play("allClear", state.policy === "non_violent");
    }
    emitPluginAction({
      action_type: "commit_and_navigate",
      direction: "next",
      explicit_all_clear: flagged.length === 0,
      confidence: flagged.length === 0 ? "explicit_pass" : "high",
      target_scope: "single_task",
    });
    wakeRender();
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
      showMicToast("🎙️ Mic blocked — use Voice Note box");
    }
  }

  function targetWalkieLiftLevel() {
    const f35Painting = Boolean(state.heavyFx && state.heavyFx.weaponId === "f35" && state.heavyFx.age < 0.72);
    if (state.isRecording || f35Painting) return 1.0;
    if (state.equippedWeaponId === "f35") return 0.52;
    return 0.0;
  }

  function hasActiveAnimations() {
    const camMoving =
      Math.abs(state.cam.yaw - state.targetCam.yaw) > 0.002 ||
      Math.abs(state.cam.pitch - state.targetCam.pitch) > 0.002 ||
      Math.abs(state.cam.zoom - state.targetCam.zoom) > 0.002 ||
      Math.abs(state.cam.panX - state.targetCam.panX) > 0.002 ||
      Math.abs(state.cam.panY - state.targetCam.panY) > 0.002;
    const shatterMoving = state.shatterImpulse.active || state.shatter > 0.002;
    const liftTarget = targetWalkieLiftLevel();
    const fxActive =
      state.recoil > 0.005 ||
      state.shake > 0.01 ||
      state.muzzleFlash > 0.01 ||
      state.ripples.length > 0 ||
      state.tracers.length > 0 ||
      state.particles.length > 0 ||
      state.floatingTexts.length > 0 ||
      state.scanWaveActive ||
      Boolean(state.heavyFx) ||
      state.hitMarker.age < 0.25 ||
      state.isRecording ||
      Math.abs(state.walkieLift - liftTarget) > 0.01;
    const dronesMoving = state.targetMode === "preproc_drones" && !state.reducedMotion && !state.motionPaused;
    const dwellTicking = !isDwellSatisfied();
    return camMoving || shatterMoving || fxActive || dronesMoving || dwellTicking;
  }

  function renderFrame(nowMs) {
    rafId = null;
    const dt = clamp((nowMs - lastFrameMs) / 1000, 0.001, 0.05);
    lastFrameMs = nowMs;
    if (!state.motionPaused) state.timeSec += dt;

    const camK = clamp(dt * 11, 0, 1);
    state.cam.yaw = lerp(state.cam.yaw, state.targetCam.yaw, camK);
    state.cam.pitch = lerp(state.cam.pitch, state.targetCam.pitch, camK);
    state.cam.zoom = lerp(state.cam.zoom, state.targetCam.zoom, camK);
    state.cam.panX = lerp(state.cam.panX, state.targetCam.panX, camK);
    state.cam.panY = lerp(state.cam.panY, state.targetCam.panY, camK);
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
      state.shatter = lerp(state.shatter, 0, clamp(dt * 8, 0, 1));
      if (state.shatter < 0.002) state.shatter = 0;
    }
    state.recoil = Math.max(0, state.recoil - dt * 5.2);
    state.shake = Math.max(0, state.shake - dt * 4.5);
    state.muzzleFlash = Math.max(0, state.muzzleFlash - dt * 11.0);
    state.walkieLift = lerp(state.walkieLift, targetWalkieLiftLevel(), clamp(dt * 10, 0, 1));
    state.hitMarker.age += dt;
    state.floatingTexts = state.floatingTexts.filter((ft) => {
      ft.age += dt;
      return ft.age < ft.life;
    });

    if (state.scanWaveActive) {
      state.scanWaveY += dt * 3.8;
      if (state.scanWaveY > 1.8) {
        state.scanWaveActive = false;
        state.scanWaveY = -2.5;
      }
    }
    if (state.heavyFx) {
      state.heavyFx.age += dt;
      if (state.heavyFx.age >= state.heavyFx.duration) state.heavyFx = null;
    }

    state.ripples = state.ripples.filter((r) => {
      r.age += dt;
      return r.age < 2.2;
    });
    state.rippleFlat.fill(0);
    for (let i = 0; i < Math.min(8, state.ripples.length); i += 1) {
      const r = state.ripples[i];
      state.rippleFlat[i * 4] = r.pos[0];
      state.rippleFlat[i * 4 + 1] = r.pos[1];
      state.rippleFlat[i * 4 + 2] = r.pos[2];
      state.rippleFlat[i * 4 + 3] = r.age;
    }
    state.decalFlat.fill(0);
    state.decalColorFlat.fill(0);
    for (let i = 0; i < Math.min(20, state.decals.length); i += 1) {
      const d = state.decals[i];
      state.decalFlat[i * 4] = d.pos[0];
      state.decalFlat[i * 4 + 1] = d.pos[1];
      state.decalFlat[i * 4 + 2] = d.pos[2];
      state.decalFlat[i * 4 + 3] = d.rad;
      state.decalColorFlat[i * 3] = d.color[0];
      state.decalColorFlat[i * 3 + 1] = d.color[1];
      state.decalColorFlat[i * 3 + 2] = d.color[2];
    }

    if (!stage || !hudCtx) return;
    const rect = stage.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width || stage.clientWidth || 420));
    const height = Math.max(1, Math.round(rect.height || stage.clientHeight || 375));
    const dpr = Math.min(2, globalThis.devicePixelRatio || 1);
    const pxW = Math.round(width * dpr);
    const pxH = Math.round(height * dpr);
    const shakeMag = state.reducedMotion ? 0 : state.shake * 0.06;
    const renderCam =
      shakeMag > 0.001
        ? {
            ...state.cam,
            panX: (state.cam.panX || 0) + (Math.random() * 2 - 1) * shakeMag,
            panY: (state.cam.panY || 0) + (Math.random() * 2 - 1) * shakeMag,
          }
        : state.cam;
    const mats = buildCameraMatrices(renderCam, width, height, state.targetMode);

    syncParcelUniforms();

    if (!useFallback2D && glRenderer) {
      const ok = glRenderer.render(state, mats, pxW, pxH);
      if (!ok) switchToFallback2D();
    }
    if (useFallback2D && fbCanvas && fbCtx) {
      if (fbCanvas.width !== pxW || fbCanvas.height !== pxH) {
        fbCanvas.width = pxW;
        fbCanvas.height = pxH;
      }
      fbCtx.save();
      fbCtx.scale(dpr, dpr);
      renderFallback2DBrain(fbCtx, state, mats, width, height);
      fbCtx.restore();
    }

    if (hudCanvas.width !== pxW || hudCanvas.height !== pxH) {
      hudCanvas.width = pxW;
      hudCanvas.height = pxH;
    }
    hudCtx.save();
    hudCtx.scale(dpr, dpr);
    hudCtx.clearRect(0, 0, width, height);

    drawAnatomicalCompass(hudCtx, mats, width, height);
    state.droneHits = drawPreprocDronesAndGenericNodes(hudCtx, state, mats, width, height);

    state.tracers = state.tracers.filter((tr) => {
      tr.age += dt;
      if (tr.age >= tr.life) return false;
      const a = 1 - tr.age / tr.life;
      hudCtx.save();
      hudCtx.lineCap = "round";
      hudCtx.strokeStyle = tr.color;
      hudCtx.globalAlpha = a * 0.48;
      hudCtx.lineWidth = 6.5 * a;
      hudCtx.beginPath();
      hudCtx.moveTo(tr.x0, tr.y0);
      hudCtx.lineTo(tr.x1, tr.y1);
      hudCtx.stroke();
      hudCtx.strokeStyle = "#ffffff";
      hudCtx.globalAlpha = a;
      hudCtx.lineWidth = 1.9;
      hudCtx.beginPath();
      hudCtx.moveTo(tr.x0, tr.y0);
      hudCtx.lineTo(tr.x1, tr.y1);
      hudCtx.stroke();
      hudCtx.restore();
      return true;
    });

    state.particles = state.particles.filter((pt) => {
      pt.age += dt;
      if (pt.age >= pt.life) return false;
      pt.x += pt.vx * dt;
      pt.y += pt.vy * dt;
      pt.vy += (pt.isCasing ? 380 : 260) * dt;
      hudCtx.save();
      hudCtx.globalAlpha = 1 - pt.age / pt.life;
      if (pt.isCasing) {
        pt.rot = (pt.rot || 0) + (pt.vrot || 14) * dt;
        hudCtx.translate(pt.x, pt.y);
        hudCtx.rotate(pt.rot);
        hudCtx.fillStyle = pt.color;
        hudCtx.fillRect(-(pt.w || 7) / 2, -(pt.h || 3) / 2, pt.w || 7, pt.h || 3);
        hudCtx.fillStyle = "rgba(255,255,255,0.65)";
        hudCtx.fillRect(-(pt.w || 7) / 2 + 1, -(pt.h || 3) / 2, (pt.w || 7) - 2, 1);
      } else {
        hudCtx.fillStyle = pt.color;
        hudCtx.fillRect(pt.x, pt.y, pt.w || 3, pt.h || 3);
      }
      hudCtx.restore();
      return true;
    });

    drawHeavySpecialVfx(hudCtx, state, width, height);
    drawWalkieTalkieProp(hudCtx, state, width, height);
    state.lastMuzzlePos = drawFirstPersonWeapon(hudCtx, state, width, height);
    drawSniperOpticalScope(hudCtx, useFallback2D ? fbCanvas : glCanvas, state, width, height);
    drawReticleAndTooltip(hudCtx, state, width, height);
    hudCtx.restore();

    updateDwellDom();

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

  // ---------- Event Listeners (Pointer, Wheel, Tier-1 qcstudio:input, WebGL Lost) ----------
  function onPointerDown(e) {
    if (!stage) return;
    const rect = stage.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    state.cursorX = px;
    state.cursorY = py;

    if (e.button === 2) {
      e.preventDefault();
      setScoped(true);
      return;
    }
    if (e.button !== 0) return;

    if (px >= 10 && px <= 96 && py >= rect.height - 155) {
      toggleWalkieTalkie();
      return;
    }

    dragInfo = { startX: px, startY: py, lastX: px, lastY: py, moved: false };
    stage.setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e) {
    if (!stage) return;
    const rect = stage.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    state.cursorX = px;
    state.cursorY = py;

    if (dragInfo) {
      const dx = px - dragInfo.lastX;
      const dy = py - dragInfo.lastY;
      if (Math.hypot(px - dragInfo.startX, py - dragInfo.startY) > 5) {
        dragInfo.moved = true;
        markInteracted();
        stage.classList.add("is-orbiting");
      }
      if (dragInfo.moved) {
        state.targetCam.yaw += dx * 0.011;
        state.targetCam.pitch = clamp(state.targetCam.pitch + dy * 0.010, -1.45, 1.45);
        dragInfo.lastX = px;
        dragInfo.lastY = py;
        wakeRender();
        return;
      }
    }

    const mats = buildCameraMatrices(state.cam, Math.max(1, rect.width), Math.max(1, rect.height), state.targetMode);
    const picked = pickTargetAt(px, py, mats, Math.max(1, rect.width), Math.max(1, rect.height));
    state.hoveredIdx = picked.idx;
    state.hoveredTarget = picked.target;
    wakeRender();
  }

  function onPointerUp(e) {
    if (e.button === 2) {
      setScoped(false);
      return;
    }
    if (!dragInfo) return;
    const wasOrbit = dragInfo.moved;
    const rect = stage.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    dragInfo = null;
    stage.classList.remove("is-orbiting");
    if (stage.hasPointerCapture?.(e.pointerId)) stage.releasePointerCapture(e.pointerId);
    if (!wasOrbit) {
      fireEquippedWeapon(px, py);
    }
  }

  function onPointerLeave() {
    if (state.hoveredIdx !== -1 || state.hoveredTarget !== null) {
      state.hoveredIdx = -1;
      state.hoveredTarget = null;
      wakeRender();
    }
  }

  function onContextMenu(e) {
    e.preventDefault();
  }

  function onWheel(e) {
    e.preventDefault();
    state.targetCam.zoom = clamp(state.targetCam.zoom * Math.exp(-e.deltaY * 0.0014), 0.78, 2.55);
    wakeRender();
  }

  function onShellClick(e) {
    const ratioBtn = e.target.closest?.("[data-ratio]");
    if (ratioBtn) {
      const nextRatio = Number(ratioBtn.getAttribute("data-ratio"));
      state.panelRatio = nextRatio;
      emitPluginAction({ action_type: "update_plugin_pref", key: "panel_ratio", value: nextRatio });
      syncControlsDom();
      return;
    }
    const camBtn = e.target.closest?.("[data-cam]");
    if (camBtn) {
      setCameraPreset(camBtn.getAttribute("data-cam"));
      return;
    }
    const hemiBtn = e.target.closest?.("[data-hemi]");
    if (hemiBtn) {
      state.hemiMode = hemiBtn.getAttribute("data-hemi");
      if (state.camPreset === "medial" || state.camPreset === "lateral") {
        setCameraPreset(state.camPreset);
        return;
      }
      syncControlsDom();
      wakeRender();
      return;
    }
    const lobeBtn = e.target.closest?.("[data-lobe]");
    if (lobeBtn) {
      setLobeFocus(lobeBtn.getAttribute("data-lobe"));
      return;
    }
    const equipBtn = e.target.closest?.("[data-equip]");
    if (equipBtn) {
      equipWeapon(equipBtn.getAttribute("data-equip"));
      return;
    }
    const heavyBtn = e.target.closest?.("[data-heavy]");
    if (heavyBtn) {
      equipWeapon(heavyBtn.getAttribute("data-heavy"));
      return;
    }
    const clearBtn = e.target.closest?.("[data-clear-target]");
    if (clearBtn) {
      clearSingleTarget(clearBtn.getAttribute("data-clear-target"));
      return;
    }
    const actBtn = e.target.closest?.("[data-act]");
    if (!actBtn) return;
    const act = actBtn.getAttribute("data-act");
    if (act === "toggle-mute") {
      state.muted = !state.muted;
      foley.setMuted(state.muted);
      emitPluginAction({ action_type: "update_plugin_pref", key: "muted", value: state.muted });
      syncControlsDom();
    } else if (act === "toggle-atlas") {
      state.atlasVivid = !state.atlasVivid;
      syncControlsDom();
      wakeRender();
    } else if (act === "toggle-xray") {
      state.xrayManual = !state.xrayManual;
      updateXrayState();
      syncControlsDom();
      wakeRender();
    } else if (act === "toggle-rifle-variant") {
      state.rifleVariant = state.rifleVariant === "ak47" ? "m15" : "ak47";
      emitPluginAction({ action_type: "update_plugin_pref", key: "rifle_variant", value: state.rifleVariant });
      syncControlsDom();
      wakeRender();
    } else if (act === "toggle-scope") {
      setScoped(!state.scoped);
    } else if (act === "toggle-ptt") {
      toggleWalkieTalkie();
    } else if (act === "undo") {
      undoLastShot({ emitAction: true });
    } else if (act === "confirm-next") {
      triggerConfirmNext();
    }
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
    else if (act === "fps_cycle_heavy") {
      if (HEAVY_IDS.includes(state.equippedWeaponId)) {
        const nextIdx = (HEAVY_IDS.indexOf(state.heavyWeaponId) + 1) % HEAVY_IDS.length;
        equipWeapon(HEAVY_IDS[nextIdx]);
      } else {
        equipWeapon(state.heavyWeaponId);
      }
    } else if (act === "fps_aim_up" || act === "fps_aim_down" || act === "fps_aim_left" || act === "fps_aim_right") {
      const rect = stage ? stage.getBoundingClientRect() : { width: 420, height: 375 };
      const step = state.scoped ? 9 : 18;
      if (act === "fps_aim_up") state.cursorY = clamp(state.cursorY - step, 8, rect.height - 8);
      if (act === "fps_aim_down") state.cursorY = clamp(state.cursorY + step, 8, rect.height - 8);
      if (act === "fps_aim_left") state.cursorX = clamp(state.cursorX - step, 8, rect.width - 8);
      if (act === "fps_aim_right") state.cursorX = clamp(state.cursorX + step, 8, rect.width - 8);
      const mats = buildCameraMatrices(state.cam, Math.max(1, rect.width), Math.max(1, rect.height), state.targetMode);
      const picked = pickTargetAt(state.cursorX, state.cursorY, mats, Math.max(1, rect.width), Math.max(1, rect.height));
      state.hoveredIdx = picked.idx;
      state.hoveredTarget = picked.target;
      wakeRender();
    } else if (act === "fps_fire") {
      fireEquippedWeapon(state.cursorX, state.cursorY);
    } else if (act === "fps_scope_fire") {
      setScoped(!state.scoped);
    } else if (act === "fps_camera_prev" || act === "fps_camera_next") {
      const cur = CAM_ORDER.indexOf(state.camPreset);
      const delta = act === "fps_camera_next" ? 1 : -1;
      setCameraPreset(CAM_ORDER[(cur + delta + CAM_ORDER.length) % CAM_ORDER.length]);
    } else if (act === "fps_flip_hemisphere") {
      const cur = HEMI_ORDER.indexOf(state.hemiMode);
      state.hemiMode = HEMI_ORDER[(cur + 1) % HEMI_ORDER.length];
      syncControlsDom();
      wakeRender();
    } else if (act === "fps_pause_motion") {
      state.motionPaused = !state.motionPaused;
      wakeRender();
    } else if (act === "undo_last_action") {
      // Trigger identical client-side reverse-gravity magnetic reassembly + decal removal + UNDO_LAST_SHOT
      // feedback; emitAction defaults false so Tier-2 Python on_undo_last_action never double-undoes.
      undoLastShot({ emitAction: Boolean(detail.emit_action) });
    } else if (act === "reset_zoom") {
      setCameraPreset("lateral");
    }
  }

  function onShiftKey(e) {
    if (e.key !== "Shift") return;
    if (state.equippedWeaponId !== "sniper" && !state.scoped) return;
    if (e.type === "keydown" && !e.repeat) setScoped(true);
    else if (e.type === "keyup") setScoped(false);
  }

  function onContextLost(e) {
    e.preventDefault();
    switchToFallback2D();
  }

  function onContextRestored() {
    if (glCanvas) {
      glRenderer = createWebGLBrainRenderer(glCanvas);
      if (glRenderer) {
        useFallback2D = false;
        glCanvas.hidden = false;
        if (fbCanvas) fbCanvas.hidden = true;
        lastMeshKey = "";
        updateEngineBadge();
        wakeRender();
      }
    }
  }

  function onLobeChange(e) {
    if (e && e.target && e.target.value) {
      setLobeFocus(e.target.value);
    }
  }

  function attachListeners() {
    if (stage) {
      stage.addEventListener("pointerdown", onPointerDown);
      stage.addEventListener("pointermove", onPointerMove);
      stage.addEventListener("pointerup", onPointerUp);
      stage.addEventListener("pointercancel", onPointerUp);
      stage.addEventListener("pointerleave", onPointerLeave);
      stage.addEventListener("contextmenu", onContextMenu);
      stage.addEventListener("wheel", onWheel, { passive: false });
    }
    if (lobeSelect) lobeSelect.addEventListener("change", onLobeChange);
    parentElement.addEventListener("click", onShellClick);
    window.addEventListener("qcstudio:input", onQcStudioInput);
    window.addEventListener("keydown", onShiftKey);
    window.addEventListener("keyup", onShiftKey);
    if (glCanvas) {
      glCanvas.addEventListener("webglcontextlost", onContextLost);
      glCanvas.addEventListener("webglcontextrestored", onContextRestored);
    }
  }

  function detachListeners() {
    if (stage) {
      stage.removeEventListener("pointerdown", onPointerDown);
      stage.removeEventListener("pointermove", onPointerMove);
      stage.removeEventListener("pointerup", onPointerUp);
      stage.removeEventListener("pointercancel", onPointerUp);
      stage.removeEventListener("pointerleave", onPointerLeave);
      stage.removeEventListener("contextmenu", onContextMenu);
      stage.removeEventListener("wheel", onWheel);
    }
    if (lobeSelect) lobeSelect.removeEventListener("change", onLobeChange);
    parentElement.removeEventListener("click", onShellClick);
    window.removeEventListener("qcstudio:input", onQcStudioInput);
    window.removeEventListener("keydown", onShiftKey);
    window.removeEventListener("keyup", onShiftKey);
    if (glCanvas) {
      glCanvas.removeEventListener("webglcontextlost", onContextLost);
      glCanvas.removeEventListener("webglcontextrestored", onContextRestored);
    }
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
    state.policy = payload.policy === "non_violent" ? "non_violent" : "standard";
    state.pistolMapsTo = payload.pistol_maps_to === "FAIL" ? "FAIL" : "UNCERTAIN";
    state.dwellRequiredSec = Math.max(0, Number(payload.dwell_required_sec || 0));
    state.pageConfirmed = Boolean(payload.page_confirmed);
    state.muted = Boolean(payload.muted);
    state.reducedMotion = Boolean(payload.reduced_motion);
    state.panelRatio = Number(payload.panel_ratio || 0.42);
    state.undoDepth = Number(payload.undo_depth || 0);
    foley.setMuted(state.muted);

    if (tokenChanged) {
      const elapsedMs = Math.max(0, Number(payload.dwell_elapsed_sec || 0) * 1000);
      state.pageEnteredAtMs = Date.now() - elapsedMs;
      state.decals = [];
      state.ripples = [];
      state.floatingTexts = [];
      state.localUndoStack = [];
      state.shatter = 0;
      state.shatterImpulse.active = false;
      state.hoveredIdx = -1;
      state.hoveredTarget = null;
      state.scoped = false;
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

    // Mirror reverse-gravity magnetic reassembly + decal pop + UNDO_LAST_SHOT feedback when Tier-2 Python
    // on_undo_last_action reverts a target without a prior client undo (no duplicate emit).
    if (clearedIds.length > 0 && Date.now() - state.lastUndoSyncMs > 800) {
      const wasBulkClear = clearedIds.length > 1;
      state.localUndoStack = wasBulkClear
        ? []
        : state.localUndoStack.filter((item) => !(item.type === "single" && clearedIds.includes(item.targetId)));
      triggerUndoVisualFeedback(wasBulkClear ? "ALL REGIONS" : clearedIds[clearedIds.length - 1], wasBulkClear);
    }

    const meshKey = `${state.targetMode}:${state.targets.map((t) => t.target_id).join(",")}`;
    if (meshKey !== lastMeshKey) {
      lastMeshKey = meshKey;
      if (!useFallback2D && glRenderer) {
        const built = glRenderer.rebuildMeshes(state.targets, state.targetMode);
        state.lhSamples = built.lhSamples;
        state.rhSamples = built.rhSamples;
        state.parcelTable = built.parcelTable;
      } else {
        const table = buildParcelVoronoiTable(state.targets, state.targetMode);
        state.parcelTable = table;
        state.lhSamples = buildHemisphereGeometry(-1, state.targets, state.targetMode, 28, 36, table).pickSamples;
        state.rhSamples = buildHemisphereGeometry(1, state.targets, state.targetMode, 28, 36, table).pickSamples;
      }
    }

    const stats = payload.hud_stats || {};
    if (coinsPill) coinsPill.textContent = `🪙${Number(stats.coins || 0).toLocaleString()}`;
    if (streakPill) streakPill.textContent = `🔥${Number(stats.streak || 0)}`;
    if (calibPill) {
      const fsm = String(stats.fsm_state || "CALIBRATED");
      const shortMap = {
        CALIBRATED: "CALIB",
        WATCH: "WATCH",
        REMEDIATION: "REMED",
        ESCALATED_ALERT: "ALERT",
      };
      calibPill.textContent = shortMap[fsm] || fsm.slice(0, 6);
      calibPill.title = `Calibration Standing: ${fsm.replace("_", " ")}`;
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
        ? `🎯 CALIBRATION VERIFIED (${fb.outcome}) ${pts >= 0 ? "+" : ""}${pts} PTS · ${coins >= 0 ? "+" : ""}${coins} 🪙${bonus}`
        : `⚠️ CALIBRATION REVIEW (${fb.outcome}) ${pts} PTS · Check Reference Guide`;
      sentinelBanner.className = `cr-sentinel-banner ${positive ? "is-pass" : "is-miss"}`;
      sentinelBanner.hidden = false;
      foley.play(positive ? "sentinelPass" : "sentinelMiss", state.policy === "non_violent");
      if (state.bannerTimer) clearTimeout(state.bannerTimer);
      state.bannerTimer = setTimeout(() => {
        sentinelBanner.hidden = true;
      }, 4800);
    }

    updateXrayState();
    updateEngineBadge();
    syncParcelUniforms();
    syncControlsDom();
    wakeRender();
  }

  function scheduleCleanup() {
    detachListeners();
    if (rafId !== null && typeof globalThis.cancelAnimationFrame === "function") {
      globalThis.cancelAnimationFrame(rafId);
      rafId = null;
    }
    unmountTimer = setTimeout(() => {
      unmountTimer = null;
      if (!parentElement.isConnected) {
        recorder.destroy();
        foley.destroy();
        if (glRenderer) {
          glRenderer.dispose();
          glRenderer = null;
        }
        INSTANCE_MAP.delete(parentElement);
      }
    }, 120);
  }

  attachListeners();
  return { updateData, attachListeners, scheduleCleanup, renderFrame };
}

export {
  FRAG_SHADER_SRC,
  VERT_SHADER_SRC,
  buildCameraMatrices,
  buildCerebellumBrainstemParts,
  buildEllipsoidGeometry,
  buildHemisphereGeometry,
  buildParcelVoronoiTable,
  computeShatterEnvelope,
  computeWeaponAimPose,
  createFoleyEngine,
  createFoleySynth,
  deformCorticalPoint,
  drawFirstPersonWeapon,
  evaluateCorticalVoronoi,
  formatTargetCalloutTitle,
  projectPoint3D,
  rotateNormal3D,
  transformWeaponLocalPoint,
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
