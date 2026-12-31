"""Three.js 0.169 tactical firing range, real Brainnetome-246 GLB loader, NiiVue 3D bridge,
diegetic AR500 steel targets, left-tab view-sync math, and Canvas 2D fallback renderer."""

from __future__ import annotations

from typing import Any

# Canonical 34 bilateral Desikan-Killiany cortical parcel anchors (mirrored to 68 facets).
# Preserved as public facade metadata for renderer targets and DK atlas tint palette.
DK_PARCEL_LAYOUT: dict[str, dict[str, Any]] = {
    # Frontal lobe (14 bilateral pairs)
    "frnt pole": {"x": 0.24, "y": 0.04, "z": 0.96, "wall": "lateral", "lobe": "frontal", "color": "#5ea8ff"},
    "supr frnt": {"x": 0.28, "y": 0.72, "z": 0.48, "wall": "lateral", "lobe": "frontal", "color": "#4f94eb"},
    "rostr MFG": {"x": 0.54, "y": 0.34, "z": 0.74, "wall": "lateral", "lobe": "frontal", "color": "#64b2ff"},
    "caudl MFG": {"x": 0.58, "y": 0.54, "z": 0.28, "wall": "lateral", "lobe": "frontal", "color": "#508ee0"},
    "precentrl": {"x": 0.60, "y": 0.56, "z": -0.02, "wall": "lateral", "lobe": "frontal", "color": "#3f82d6"},
    "pars oper": {"x": 0.68, "y": 0.18, "z": 0.26, "wall": "lateral", "lobe": "frontal", "color": "#74bcff"},
    "pars tria": {"x": 0.66, "y": 0.14, "z": 0.48, "wall": "lateral", "lobe": "frontal", "color": "#66b0f5"},
    "pars orbt": {"x": 0.58, "y": -0.06, "z": 0.64, "wall": "lateral", "lobe": "frontal", "color": "#59a2e8"},
    "lat orbfr": {"x": 0.38, "y": -0.24, "z": 0.68, "wall": "ventral", "lobe": "frontal", "color": "#4990d9"},
    "med orbfr": {"x": 0.14, "y": -0.22, "z": 0.66, "wall": "medial", "lobe": "frontal", "color": "#4c8bd4"},
    "rostr ACC": {"x": 0.10, "y": 0.08, "z": 0.56, "wall": "medial", "lobe": "frontal", "color": "#70a5f0"},
    "caudl ACC": {"x": 0.10, "y": 0.30, "z": 0.26, "wall": "medial", "lobe": "frontal", "color": "#5d95e6"},
    "paracentr": {"x": 0.12, "y": 0.72, "z": -0.10, "wall": "medial", "lobe": "frontal", "color": "#4c86db"},
    "insula cx": {"x": 0.50, "y": 0.02, "z": 0.10, "wall": "lateral", "lobe": "frontal", "color": "#7cc6ff"},
    # Temporal lobe (9 bilateral pairs)
    "temp pole": {"x": 0.50, "y": -0.34, "z": 0.48, "wall": "lateral", "lobe": "temporal", "color": "#f59e42"},
    "supr temp": {"x": 0.74, "y": -0.08, "z": 0.08, "wall": "lateral", "lobe": "temporal", "color": "#f0a44d"},
    "banks sts": {"x": 0.68, "y": -0.06, "z": -0.32, "wall": "lateral", "lobe": "temporal", "color": "#eb9038"},
    "midl temp": {"x": 0.76, "y": -0.28, "z": -0.02, "wall": "lateral", "lobe": "temporal", "color": "#e38c34"},
    "infr temp": {"x": 0.64, "y": -0.48, "z": -0.08, "wall": "ventral", "lobe": "temporal", "color": "#d67d29"},
    "trns temp": {"x": 0.62, "y": -0.02, "z": -0.12, "wall": "lateral", "lobe": "temporal", "color": "#f7b25e"},
    "entorhinl": {"x": 0.24, "y": -0.42, "z": 0.14, "wall": "medial", "lobe": "temporal", "color": "#e8842e"},
    "parahippo": {"x": 0.24, "y": -0.40, "z": -0.16, "wall": "medial", "lobe": "temporal", "color": "#db7925"},
    "fusif gyr": {"x": 0.44, "y": -0.50, "z": -0.28, "wall": "ventral", "lobe": "temporal", "color": "#cf7223"},
    # Parietal lobe (7 bilateral pairs)
    "postcentr": {"x": 0.60, "y": 0.56, "z": -0.24, "wall": "lateral", "lobe": "parietal", "color": "#39c298"},
    "supramarg": {"x": 0.72, "y": 0.26, "z": -0.34, "wall": "lateral", "lobe": "parietal", "color": "#44cfa4"},
    "supr pari": {"x": 0.42, "y": 0.70, "z": -0.52, "wall": "lateral", "lobe": "parietal", "color": "#2eb58b"},
    "infr pari": {"x": 0.62, "y": 0.24, "z": -0.62, "wall": "lateral", "lobe": "parietal", "color": "#3dc79c"},
    "precuneus": {"x": 0.12, "y": 0.48, "z": -0.58, "wall": "medial", "lobe": "parietal", "color": "#2da882"},
    "post cing": {"x": 0.10, "y": 0.30, "z": -0.22, "wall": "medial", "lobe": "parietal", "color": "#48cca3"},
    "isth cing": {"x": 0.12, "y": 0.10, "z": -0.44, "wall": "medial", "lobe": "parietal", "color": "#34b88f"},
    # Occipital lobe (4 bilateral pairs)
    "lat occip": {"x": 0.48, "y": -0.08, "z": -0.88, "wall": "lateral", "lobe": "occipital", "color": "#b47aff"},
    "cuneus cx": {"x": 0.12, "y": 0.16, "z": -0.84, "wall": "medial", "lobe": "occipital", "color": "#a466f5"},
    "pericalcr": {"x": 0.12, "y": -0.06, "z": -0.86, "wall": "medial", "lobe": "occipital", "color": "#c08cff"},
    "lingu gyr": {"x": 0.18, "y": -0.28, "z": -0.74, "wall": "medial", "lobe": "occipital", "color": "#9b5de8"},
}

# Canonical 21 FreeSurfer volumetric subcortical/cerebellar/brainstem 3D nuclei layout.
_VOLUME_BASE_LAYOUT: dict[str, dict[str, Any]] = {
    "whol thal": {"x": 0.16, "y": 0.02, "z": -0.08, "rx": 0.12, "ry": 0.10, "rz": 0.18, "shape": "oval", "color": "#38bdf8"},
    "ventrl DC": {"x": 0.12, "y": -0.14, "z": -0.06, "rx": 0.09, "ry": 0.08, "rz": 0.11, "shape": "oval", "color": "#2dd4bf"},
    "caudate n": {"x": 0.17, "y": 0.19, "z": 0.16, "rx": 0.08, "ry": 0.14, "rz": 0.24, "shape": "arch", "color": "#34d399"},
    "putamen n": {"x": 0.34, "y": 0.01, "z": 0.08, "rx": 0.09, "ry": 0.14, "rz": 0.21, "shape": "oval", "color": "#a78bfa"},
    "gl pallid": {"x": 0.25, "y": -0.01, "z": 0.05, "rx": 0.07, "ry": 0.09, "rz": 0.13, "shape": "oval", "color": "#fbbf24"},
    "accumbens": {"x": 0.13, "y": -0.06, "z": 0.30, "rx": 0.07, "ry": 0.07, "rz": 0.08, "shape": "oval", "color": "#fb7185"},
    "hippocamp": {"x": 0.28, "y": -0.22, "z": -0.12, "rx": 0.08, "ry": 0.08, "rz": 0.22, "shape": "seahorse", "color": "#60a5fa"},
    "whol amyg": {"x": 0.27, "y": -0.21, "z": 0.12, "rx": 0.08, "ry": 0.08, "rz": 0.09, "shape": "almond", "color": "#f43f5e"},
    "cerebl cx": {"x": 0.32, "y": -0.50, "z": -0.56, "rx": 0.24, "ry": 0.18, "rz": 0.22, "shape": "cerebellum", "color": "#fb923c"},
    "cerebl WM": {"x": 0.25, "y": -0.49, "z": -0.52, "rx": 0.14, "ry": 0.11, "rz": 0.13, "shape": "oval", "color": "#67e8f9"},
}

SUBCORTICAL_NUCLEI_LAYOUT: dict[str, dict[str, Any]] = {
    "M brainstem": {
        "pos": [0.0, -0.44, -0.18],
        "radii": [0.13, 0.34, 0.14],
        "shape": "stem",
        "color": "#cbd5e1",
        "cluster": "midline",
    }
}
for _vol_base, _vol_spec in _VOLUME_BASE_LAYOUT.items():
    for _hemi_code, _sign in (("L", -1.0), ("R", 1.0)):
        SUBCORTICAL_NUCLEI_LAYOUT[f"{_hemi_code} {_vol_base}"] = {
            "pos": [round(_sign * _vol_spec["x"], 4), _vol_spec["y"], _vol_spec["z"]],
            "radii": [_vol_spec["rx"], _vol_spec["ry"], _vol_spec["rz"]],
            "shape": _vol_spec["shape"],
            "color": _vol_spec["color"],
        }

# Canonical 6 FreeSurfer preprocessing artifact target drones.
PREPROC_DRONE_LAYOUT: dict[str, dict[str, Any]] = {
    "Cropped": {
        "archetype": "crop_frame",
        "orbit_r": 1.38,
        "orbit_y": 0.42,
        "phase": 0.25,
        "speed": 0.26,
        "color": "#fb7185",
        "code": "CRP",
        "hint": "FOV clipping / skull or cortex cut off",
    },
    "Aliasing": {
        "archetype": "ghost_rings",
        "orbit_r": 1.44,
        "orbit_y": 0.16,
        "phase": 1.30,
        "speed": 0.30,
        "color": "#c084fc",
        "code": "ALIAS",
        "hint": "Phase wrap-around / fold-over ghosting",
    },
    "Motion": {
        "archetype": "gyro_jitter",
        "orbit_r": 1.34,
        "orbit_y": -0.22,
        "phase": 2.35,
        "speed": 0.38,
        "color": "#f97316",
        "code": "MOTN",
        "hint": "Head motion blur / banding ripples",
    },
    "Susceptibility": {
        "archetype": "dipole_warp",
        "orbit_r": 1.42,
        "orbit_y": 0.34,
        "phase": 3.40,
        "speed": 0.24,
        "color": "#38bdf8",
        "code": "SUS",
        "hint": "B0 magnetic dropout / geometric warp",
    },
    "Ringing": {
        "archetype": "gibbs_dish",
        "orbit_r": 1.36,
        "orbit_y": -0.34,
        "phase": 4.45,
        "speed": 0.32,
        "color": "#facc15",
        "code": "RNG",
        "hint": "Gibbs truncation concentric ringing",
    },
    "Inhomogeneity": {
        "archetype": "bias_lantern",
        "orbit_r": 1.45,
        "orbit_y": -0.04,
        "phase": 5.50,
        "speed": 0.22,
        "color": "#2dd4bf",
        "code": "BIAS",
        "hint": "RF intensity bias / shading gradient",
    },
}

# Retained for backward-compatible facade exports (Three.js MeshPhysicalMaterial powers runtime PBR).
VERT_SHADER_SRC = "#version 300 es\nprecision highp float;\nin vec3 aPos;\nvoid main(){gl_Position=vec4(aPos,1.0);}\n"
FRAG_SHADER_SRC = "#version 300 es\nprecision highp float;\nout vec4 fragColor;\nvoid main(){fragColor=vec4(0.85,0.63,0.58,1.0);}\n"

SHADERS_GEOMETRY_JS = """\
// ---------- Core Math, Orientation & Left-Tab Sync ----------
function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function shortestAngleDelta(cur, target) {
  return ((target - cur + Math.PI * 3) % (Math.PI * 2)) - Math.PI;
}

function shortestAngleLerp(cur, target, t) {
  return cur + shortestAngleDelta(cur, target) * t;
}

function roundedRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w * 0.5, h * 0.5);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

function hexToRgb01(hex) {
  const clean = String(hex || "#64748b").replace("#", "");
  const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean.padEnd(6, "0");
  const num = parseInt(full.slice(0, 6), 16) || 0;
  return [((num >> 16) & 255) / 255, ((num >> 8) & 255) / 255, (num & 255) / 255];
}

function computeShatterEnvelope(ageSec, peakSec = 0.45, totalSec = 1.12, reducedMotion = false) {
  const maxAmp = reducedMotion ? 0.24 : 1.0;
  if (ageSec <= 0 || ageSec >= totalSec) return 0.0;
  if (ageSec <= peakSec) {
    const t = clamp(ageSec / Math.max(0.01, peakSec), 0, 1);
    return maxAmp * (1.0 - Math.pow(1.0 - t, 3));
  }
  const u = clamp((ageSec - peakSec) / Math.max(0.01, totalSec - peakSec), 0, 1);
  return maxAmp * Math.pow(1.0 - u, 2.2);
}

const DEFAULT_ASSET_URLS = {
  three_js: "/app/static/gamification/three.module.min.js",
  gltf_loader_js: "/app/static/gamification/GLTFLoader.js",
  niivue_js: "/app/static/gamification/niivue.min.js",
  brain_atlas_glb: "/app/static/gamification/brain_atlas.glb",
  brain_volume_nii: "/app/static/gamification/brain_volume.nii.gz",
};

const RANGE_CAMERA_ORIGIN = [0.0, 0.08, 4.10];
const RANGE_BRAIN_CENTER = [0.0, 0.08, 0.0];
const STEEL_TARGETS_SPEC = {
  prev: {
    action: "prev",
    pos: [-1.18, -0.52, -0.35],
    rotY: 0.28,
    size: [0.52, 0.40],
    shape: "plate",
    title: "◀ PREV",
    subtitle: "SUBJECT",
    lockLabel: "◀ PREV SUBJECT",
    accent: "#eab308",
    subColor: "#fde68a",
  },
  next: {
    action: "next",
    pos: [1.18, -0.52, -0.35],
    rotY: -0.28,
    size: [0.52, 0.40],
    shape: "plate",
    title: "NEXT ▶",
    subtitle: "CONFIRM",
    lockLabel: "CONFIRM & NEXT ▶",
    accent: "#10b981",
    subColor: "#a7f3d0",
  },
  undo: {
    action: "undo",
    pos: [0.0, 1.20, -0.35],
    rotY: 0.0,
    size: [0.48, 0.48],
    shape: "disc",
    title: "↺ UNDO",
    subtitle: "LAST SHOT",
    lockLabel: "↺ UNDO LAST SHOT",
    accent: "#38bdf8",
    subColor: "#bae6fd",
  },
};

function computeResponsiveRangeLayout(aspect = 0.75) {
  const safeAspect = Math.max(0.32, Number(aspect) || 0.75);
  const camZ = RANGE_CAMERA_ORIGIN[2] + clamp(0.85 - safeAspect, 0, 0.45) * 1.45;
  const camY = RANGE_CAMERA_ORIGIN[1];
  const targetZ = -0.35;
  const dist = camZ - targetZ;
  const fovRad = (50.0 * Math.PI) / 180.0;
  const visHalfH = Math.tan(fovRad * 0.5) * dist;
  const visHalfW = visHalfH * safeAspect;

  const plateW = STEEL_TARGETS_SPEC.prev.size[0];
  const plateH = STEEL_TARGETS_SPEC.prev.size[1];
  const plateRotY = 0.28; // ~16 deg angled inward toward shooter
  const halfPlateProj = plateW * 0.5 * Math.cos(plateRotY) + 0.07;
  const maxSafeX = Math.max(0.70, visHalfW - halfPlateProj);
  const plateX = Math.min(1.68, Math.min(maxSafeX, Math.max(0.76, visHalfW * 0.70)));
  const plateY = -0.52;

  const undoR = STEEL_TARGETS_SPEC.undo.size[0] * 0.5;
  const undoY = clamp(1.18 + Math.max(0, 0.75 - safeAspect) * 0.14, 1.18, 1.24);
  const droneOrbitBase = Math.min(1.22, Math.max(0.72, visHalfW * 0.72));

  return {
    aspect: safeAspect,
    camZ,
    camY,
    dist,
    visHalfW,
    visHalfH,
    plateX,
    plateY,
    plateRotY,
    plateSize: [plateW, plateH],
    undoY,
    undoR,
    droneOrbitBase,
    steelPos: {
      prev: [-plateX, plateY, targetZ],
      next: [plateX, plateY, targetZ],
      undo: [0.0, undoY, targetZ],
    },
  };
}

const VIEW_SYNC_DEFAULTS = {
  Overview: {
    tag: "DUAL 3D",
    visibleHemispheres: ["L", "R"],
    dirYup: [-0.6402, 0.4247, -0.6402],
    niivue: { azimuth: 135, elevation: 22 },
  },
  "lh.pial.left": {
    tag: "LH LATERAL",
    visibleHemispheres: ["L"],
    dirYup: [-1.0, 0.0, 0.0],
    niivue: { azimuth: 270, elevation: 0 },
  },
  "lh.pial.right": {
    tag: "LH MEDIAL",
    visibleHemispheres: ["L"],
    dirYup: [1.0, 0.0, 0.0],
    niivue: { azimuth: 90, elevation: 0 },
  },
  "rh.pial.left": {
    tag: "RH MEDIAL",
    visibleHemispheres: ["R"],
    dirYup: [-1.0, 0.0, 0.0],
    niivue: { azimuth: 270, elevation: 0 },
  },
  "rh.pial.right": {
    tag: "RH LATERAL",
    visibleHemispheres: ["R"],
    dirYup: [1.0, 0.0, 0.0],
    niivue: { azimuth: 90, elevation: 0 },
  },
};

const BILATERAL_MIRROR_MAP = {
  "lh.pial.left": "rh.pial.right",
  "rh.pial.right": "lh.pial.left",
  "lh.pial.right": "rh.pial.left",
  "rh.pial.left": "lh.pial.right",
};

function resolveBilateralMirrorView(viewKey) {
  return BILATERAL_MIRROR_MAP[String(viewKey || "")] || null;
}

function resolveMontageTabView(tabText) {
  const raw = String(tabText || "").trim().toLowerCase();
  if (!raw) return null;
  if (raw.includes("lh.pial.left") || (raw.includes("lh") && raw.includes("lateral"))) return "lh.pial.left";
  if (raw.includes("lh.pial.right") || (raw.includes("lh") && raw.includes("medial"))) return "lh.pial.right";
  if (raw.includes("rh.pial.left") || (raw.includes("rh") && raw.includes("medial"))) return "rh.pial.left";
  if (raw.includes("rh.pial.right") || (raw.includes("rh") && raw.includes("lateral"))) return "rh.pial.right";
  if (raw === "overview" || raw.includes("overview")) return "Overview";
  return null;
}

function isOuterPanelChromeTab(rawLabel) {
  const norm = String(rawLabel || "").trim().toLowerCase();
  if (!norm) return true;
  if (norm === "montage" || norm === "qc metrics" || norm === "metrics") return true;
  if (norm.includes("3d mri") || norm.includes("niivue")) return true;
  return false;
}

function formatMontageTabChipLabel(rawLabel) {
  const raw = String(rawLabel || "").trim();
  if (!raw) return "VIEW";
  const canonical = resolveMontageTabView(raw);
  if (canonical === "Overview") return "ALL";
  if (canonical === "lh.pial.left") return "LH-L";
  if (canonical === "lh.pial.right") return "LH-M";
  if (canonical === "rh.pial.left") return "RH-M";
  if (canonical === "rh.pial.right") return "RH-L";

  let cleaned = raw
    .replace(/\\s*\\/\\s*sub-[^/\\s]+.*$/i, "")
    .replace(/\\s*\\/\\s*ses-[^/\\s]+.*$/i, "")
    .replace(/\\.(png|jpe?g|svg|webp)$/i, "")
    .trim();
  if (!cleaned) cleaned = raw;

  const knownAliases = {
    screenshots: "SCREEN",
    screenshot: "SCREEN",
    skullstrip: "SKULL",
    "skull-strip": "SKULL",
    skull_strip: "SKULL",
    hypothalamus: "HYPO",
    hippocampus: "HIPPO",
    subcortical: "SUBCORT",
    cerebellum: "CEREB",
    brainstem: "STEM",
    surfaces: "SURF",
    surface: "SURF",
    reconall: "RECON",
    bbregister: "BBREG",
    coreg: "COREG",
    brainmask: "MASK",
  };
  const lower = cleaned.toLowerCase();
  if (knownAliases[lower]) return knownAliases[lower];

  if (cleaned.includes("/")) {
    const parts = cleaned
      .split("/")
      .map((p) => p.trim())
      .filter(Boolean);
    cleaned = parts[0] || cleaned;
    if (knownAliases[cleaned.toLowerCase()]) return knownAliases[cleaned.toLowerCase()];
  }

  cleaned = cleaned
    .replace(/^sub-[a-z0-9]+[_-]?/i, "")
    .replace(/^ses-[a-z0-9]+[_-]?/i, "")
    .replace(/^run-\\d+[_-]?/i, "")
    .replace(/^desc-/i, "")
    .replace(/[_-]+/g, " ")
    .trim();
  if (!cleaned) cleaned = raw;

  const upper = cleaned.toUpperCase();
  return upper.length <= 9 ? upper : upper.slice(0, 9).trim();
}

function isTabElementSelected(el, groupSize) {
  if (el && typeof el.getAttribute === "function") {
    const ariaSel = el.getAttribute("aria-selected");
    if (ariaSel !== null && ariaSel !== undefined) {
      return String(ariaSel).toLowerCase() === "true";
    }
  }
  if (el && typeof el === "object") {
    if ("ariaSelected" in el && el.ariaSelected !== undefined && el.ariaSelected !== null) {
      return String(el.ariaSelected).toLowerCase() === "true";
    }
    if ("selected" in el && typeof el.selected === "boolean") {
      return el.selected;
    }
  }
  return groupSize === 1;
}

function discoverLeftMontageTabs(excludeRoot = null) {
  if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") {
    return [];
  }
  const allTabs = Array.from(document.querySelectorAll('[role="tab"]'));
  if (!allTabs.length) return [];

  const buckets = new Map();
  const defaultBucketKey = "__default__";
  for (const el of allTabs) {
    if (!el) continue;
    if (excludeRoot && typeof excludeRoot.contains === "function" && excludeRoot.contains(el)) continue;
    if (typeof el.closest === "function") {
      if (el.closest(".cr-shell")) continue;
      if (el.closest('[data-testid="stSidebar"], aside')) continue;
      if (el.closest('[role="dialog"], [data-testid="stDialog"]')) continue;
      if (el.closest("[hidden]")) continue;
    }
    const rawLabel = String(el.textContent || "").trim();
    if (!rawLabel || isOuterPanelChromeTab(rawLabel)) continue;

    const tablist = typeof el.closest === "function" ? el.closest('[role="tablist"]') : null;
    const key = tablist || defaultBucketKey;
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push({ el, rawLabel });
  }

  if (!buckets.size) return [];
  const groups = Array.from(buckets.values());
  let chosen = groups[0];
  for (const group of groups) {
    if (group.some((item) => resolveMontageTabView(item.rawLabel) !== null)) {
      chosen = group;
      break;
    }
  }

  const groupSize = chosen.length;
  return chosen.map((item, idx) => ({
    index: idx,
    el: item.el,
    rawLabel: item.rawLabel,
    viewKey: resolveMontageTabView(item.rawLabel),
    chipLabel: formatMontageTabChipLabel(item.rawLabel),
    active: isTabElementSelected(item.el, groupSize),
  }));
}

function stepBrainRotation(curRot, targetRot, dt, reducedMotion = false) {
  const curRx = Number(curRot && curRot.rx != null ? curRot.rx : 0);
  const curRy = Number(curRot && curRot.ry != null ? curRot.ry : 0);
  const tgtRx = Number(targetRot && targetRot.rx != null ? targetRot.rx : curRx);
  const tgtRy = Number(targetRot && targetRot.ry != null ? targetRot.ry : curRy);
  if (reducedMotion) {
    return { rx: tgtRx, ry: tgtRy, settled: true };
  }
  const safeDt = clamp(Number(dt) || 0.016, 0.001, 0.05);
  // Frame-rate-independent exponential smoothing at ~14/s (~180ms settle)
  const alpha = 1.0 - Math.exp(-14.0 * safeDt);
  let nextRx = shortestAngleLerp(curRx, tgtRx, alpha);
  let nextRy = shortestAngleLerp(curRy, tgtRy, alpha);
  const remX = Math.abs(shortestAngleDelta(nextRx, tgtRx));
  const remY = Math.abs(shortestAngleDelta(nextRy, tgtRy));
  const settled = remX <= 0.002 && remY <= 0.002;
  if (settled) {
    nextRx = tgtRx;
    nextRy = tgtRy;
  }
  return { rx: nextRx, ry: nextRy, settled };
}

function computeBrainRotationForView(viewKey, orientation = null) {
  const key = VIEW_SYNC_DEFAULTS[viewKey] ? viewKey : "Overview";
  const def = VIEW_SYNC_DEFAULTS[key];
  const camSpec = orientation && orientation.camera_views && orientation.camera_views[key];
  const dir = (camSpec && camSpec.camera_direction_three_yup) || def.dirYup;
  const vis = (camSpec && camSpec.visible_hemispheres) || def.visibleHemispheres;

  // Brain sits at origin facing FPS camera at +Z (Euler XYZ: Ry rotates dir into YZ plane, Rx tilts dir to +Z).
  const dx = Number(dir[0] || 0);
  const dy = Number(dir[1] || 0);
  const dz = Number(dir[2] || 0);
  const horiz = Math.hypot(dx, dz);
  const ry = horiz > 1e-6 ? -Math.atan2(dx, dz) : 0.0;
  const rx = Math.atan2(dy, Math.max(1e-6, horiz));

  return {
    viewKey: key,
    rx,
    ry,
    visibleHemispheres: Array.isArray(vis) ? vis.slice() : ["L", "R"],
    tag: def.tag,
    niivue: { ...def.niivue },
  };
}

function resolveAbsoluteAssetUrl(url) {
  const str = String(url || "").trim();
  if (!str) return "";
  try {
    if (globalThis.window && globalThis.window.location && globalThis.window.location.origin) {
      return new URL(str, globalThis.window.location.origin).href;
    }
  } catch (_err) {
    // Fallback to raw path in headless environments.
  }
  return str;
}

function computeDrone3DPos(target, timeSec, reducedMotion, orbitBase = null) {
  const t = reducedMotion ? 0 : timeSec;
  const ang = (target.phase || 0) + t * (target.speed || 0.25);
  const rawR = target.orbit_r || 1.38;
  const r = orbitBase && orbitBase > 0 ? (rawR / 1.40) * orbitBase : rawR;
  const y = (target.orbit_y || 0) + Math.sin(ang * 2.0) * (reducedMotion ? 0 : 0.07);
  return [Math.cos(ang) * r, y + RANGE_BRAIN_CENTER[1], Math.sin(ang) * r];
}

// ---------- Cached Offline ESM Loaders (Three.js 0.169 + GLTFLoader + Brain GLB + NiiVue) ----------
let _threeBundlePromise = null;
let _atlasGlbPromise = null;
let _niivueModulePromise = null;

function loadThreeBundle(assetUrls) {
  if (_threeBundlePromise) return _threeBundlePromise;
  const urls = { ...DEFAULT_ASSET_URLS, ...(assetUrls || {}) };
  const threeHref = resolveAbsoluteAssetUrl(urls.three_js);
  const gltfHref = resolveAbsoluteAssetUrl(urls.gltf_loader_js);
  if (!threeHref || !gltfHref || typeof globalThis.window === "undefined" || !globalThis.window.location) {
    return Promise.reject(new Error("Three.js offline ESM unavailable in headless environment"));
  }
  _threeBundlePromise = Promise.all([
    import(/* @vite-ignore */ threeHref),
    import(/* @vite-ignore */ gltfHref),
  ])
    .then(([THREE, gltfMod]) => {
      if (!THREE || !THREE.WebGLRenderer || !gltfMod || !gltfMod.GLTFLoader) {
        throw new Error("Invalid Three.js / GLTFLoader exports");
      }
      return { THREE, GLTFLoader: gltfMod.GLTFLoader };
    })
    .catch((err) => {
      _threeBundlePromise = null;
      throw err;
    });
  return _threeBundlePromise;
}

function loadBrainAtlasGlb(GLTFLoader, assetUrls) {
  if (_atlasGlbPromise) return _atlasGlbPromise;
  const urls = { ...DEFAULT_ASSET_URLS, ...(assetUrls || {}) };
  const glbHref = resolveAbsoluteAssetUrl(urls.brain_atlas_glb);
  _atlasGlbPromise = new Promise((resolve, reject) => {
    const loader = new GLTFLoader();
    loader.load(
      glbHref,
      (gltf) => resolve(gltf.scene),
      undefined,
      (err) => {
        _atlasGlbPromise = null;
        reject(err || new Error("Failed to load brain_atlas.glb"));
      }
    );
  });
  return _atlasGlbPromise;
}

function loadNiivueModule(assetUrls) {
  if (_niivueModulePromise) return _niivueModulePromise;
  const urls = { ...DEFAULT_ASSET_URLS, ...(assetUrls || {}) };
  const nvHref = resolveAbsoluteAssetUrl(urls.niivue_js);
  if (!nvHref || typeof globalThis.window === "undefined" || !globalThis.window.location) {
    return Promise.reject(new Error("NiiVue unavailable in headless environment"));
  }
  _niivueModulePromise = import(/* @vite-ignore */ nvHref)
    .then((mod) => {
      if (!mod || !mod.Niivue) throw new Error("Missing Niivue export");
      return mod;
    })
    .catch((err) => {
      _niivueModulePromise = null;
      throw err;
    });
  return _niivueModulePromise;
}

// ---------- Optional NiiVue 3D Volumetric Bridge ----------
function createNiiVueBridge(canvas, assetUrls) {
  let nv = null;
  let loaded = false;
  let loading = false;
  let disposed = false;
  let baseView = { azimuth: 135, elevation: 22 };
  let lastApplied = { azimuth: NaN, elevation: NaN };

  function applyRenderAngles(azimuth, elevation, force = false) {
    const normAz = ((Number(azimuth || 0) % 360) + 360) % 360;
    const clampedEl = clamp(Number(elevation || 0), -85, 85);
    if (!force && Number.isFinite(lastApplied.azimuth) && Number.isFinite(lastApplied.elevation)) {
      const rawDiff = Math.abs(normAz - lastApplied.azimuth);
      const azDelta = Math.min(rawDiff, 360 - rawDiff);
      const elDelta = Math.abs(clampedEl - lastApplied.elevation);
      if (azDelta <= 0.25 && elDelta <= 0.25) return false;
    }
    lastApplied = { azimuth: normAz, elevation: clampedEl };
    if (loaded && nv && typeof nv.setRenderAzimuthElevation === "function") {
      try {
        nv.setRenderAzimuthElevation(normAz, clampedEl);
        return true;
      } catch (_err) {
        // Ignore transient resize/render errors.
      }
    }
    return false;
  }

  async function ensureLoaded() {
    if (loaded || loading || disposed || !canvas) return loaded;
    loading = true;
    try {
      const mod = await loadNiivueModule(assetUrls);
      if (disposed) return false;
      const urls = { ...DEFAULT_ASSET_URLS, ...(assetUrls || {}) };
      const volHref = resolveAbsoluteAssetUrl(urls.brain_volume_nii);
      nv = new mod.Niivue({
        backColor: [0.025, 0.032, 0.045, 1.0],
        show3Dcrosshair: false,
        isOrientCube: false,
        isColorbar: false,
        dragMode: 0,
      });
      await nv.attachToCanvas(canvas);
      await nv.loadVolumes([{ url: volHref, colormap: "gray" }]);
      const renderType = (mod.SLICE_TYPE && mod.SLICE_TYPE.RENDER) !== undefined ? mod.SLICE_TYPE.RENDER : 4;
      if (typeof nv.setSliceType === "function") nv.setSliceType(renderType);
      loaded = true;
      applyRenderAngles(baseView.azimuth, baseView.elevation, true);
      return true;
    } catch (_err) {
      loaded = false;
      return false;
    } finally {
      loading = false;
    }
  }

  function setView(azimuth, elevation, offsetYawDeg = 0, offsetPitchDeg = 0) {
    baseView = { azimuth: Number(azimuth || 0), elevation: Number(elevation || 0) };
    applyRenderAngles(baseView.azimuth + Number(offsetYawDeg || 0), baseView.elevation + Number(offsetPitchDeg || 0), true);
  }

  function syncMouseLook(fpsYawDeg, fpsPitchDeg) {
    return applyRenderAngles(baseView.azimuth + Number(fpsYawDeg || 0), baseView.elevation + Number(fpsPitchDeg || 0), false);
  }

  function resize() {
    if (loaded && nv && typeof nv.resizeListener === "function") {
      try {
        nv.resizeListener();
      } catch (_err) {
        // Ignore.
      }
    }
  }

  function dispose() {
    disposed = true;
    if (nv && typeof nv.cleanup === "function") {
      try {
        nv.cleanup();
      } catch (_err) {
        // Ignore cleanup errors.
      }
    }
    nv = null;
    loaded = false;
  }

  return { ensureLoaded, setView, syncMouseLook, resize, dispose, isLoaded: () => loaded };
}

// ---------- Offscreen Procedural Textures for Architectural Range & Steel Targets ----------
function createConcreteFloorTexture(THREE) {
  if (typeof document === "undefined") return null;
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 512;
  const ctx = c.getContext("2d");
  if (!ctx) return null;

  ctx.fillStyle = "#0e1219";
  ctx.fillRect(0, 0, 512, 512);

  // Subtle dark concrete grain
  for (let i = 0; i < 2400; i += 1) {
    const gx = (i * 97) % 512;
    const gy = (i * 193) % 512;
    const shade = 14 + (i % 14);
    ctx.fillStyle = `rgb(${shade}, ${shade + 3}, ${shade + 8})`;
    ctx.fillRect(gx, gy, 3, 3);
  }

  // Range lane markings & 5m / 10m distance stencils
  ctx.strokeStyle = "rgba(148, 163, 184, 0.16)";
  ctx.lineWidth = 3;
  ctx.strokeRect(18, 18, 476, 476);
  ctx.beginPath();
  ctx.moveTo(256, 0);
  ctx.lineTo(256, 512);
  ctx.moveTo(0, 170);
  ctx.lineTo(512, 170);
  ctx.moveTo(0, 340);
  ctx.lineTo(512, 340);
  ctx.stroke();

  ctx.fillStyle = "rgba(203, 213, 225, 0.24)";
  ctx.font = "700 22px monospace";
  ctx.textAlign = "center";
  ctx.fillText("5M · RANGE BAY 01", 256, 330);
  ctx.fillText("10M · SPECIMEN LINE", 256, 160);

  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(2, 2);
  return tex;
}

function createSteelPlateTexture(THREE, title, subtitle, accentHex, shape, subColorHex = null) {
  if (typeof document === "undefined") return null;
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 512;
  const ctx = c.getContext("2d");
  if (!ctx) return null;

  // Brushed dark AR500 steel base for crisp high-contrast stencil legibility
  const grad = ctx.createLinearGradient(0, 0, 512, 512);
  grad.addColorStop(0, "#2f3847");
  grad.addColorStop(0.5, "#1d2430");
  grad.addColorStop(1, "#121720");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 512, 512);

  // Horizontal brushed metallic streaks & subtle impact scuffs
  for (let y = 0; y < 512; y += 3) {
    const a = 0.024 + ((y * 17) % 9) * 0.006;
    ctx.fillStyle = `rgba(226, 232, 240, ${a})`;
    ctx.fillRect(0, y, 512, 1);
  }
  for (let i = 0; i < 16; i += 1) {
    const px = 70 + ((i * 89) % 372);
    const py = 70 + ((i * 137) % 372);
    ctx.fillStyle = "rgba(8, 12, 20, 0.38)";
    ctx.beginPath();
    ctx.arc(px, py, 5 + (i % 5), 0, Math.PI * 2);
    ctx.fill();
  }

  // Border framing
  ctx.strokeStyle = accentHex;
  ctx.lineWidth = shape === "disc" ? 18 : 16;
  if (shape === "disc") {
    ctx.beginPath();
    ctx.arc(256, 256, 232, 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = "rgba(255,255,255,0.24)";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(256, 256, 200, 0, Math.PI * 2);
    ctx.stroke();
  } else {
    ctx.strokeRect(18, 18, 476, 476);
    ctx.fillStyle = accentHex;
    ctx.fillRect(18, 18, 476, 24);
    ctx.fillRect(18, 470, 476, 24);
    // Corner bolts
    ctx.fillStyle = "#94a3b8";
    for (const [bx, by] of [[48, 64], [464, 64], [48, 448], [464, 448]]) {
      ctx.beginPath();
      ctx.arc(bx, by, 10, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  // Center sighting bullseye ring
  ctx.strokeStyle = "rgba(255,255,255,0.14)";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(256, 245, shape === "disc" ? 136 : 122, 0, Math.PI * 2);
  ctx.stroke();

  // Dark contrast pill behind subtitle so hover emissive never washes out CONFIRM/SUBJECT/LAST SHOT
  ctx.fillStyle = "rgba(6, 10, 16, 0.78)";
  if (shape === "disc") {
    roundedRectPath(ctx, 104, 292, 304, 66, 14);
  } else {
    roundedRectPath(ctx, 78, 298, 356, 74, 12);
  }
  ctx.fill();
  ctx.strokeStyle = accentHex;
  ctx.lineWidth = 3;
  ctx.stroke();

  // High-contrast military stencil text with crisp drop shadow
  ctx.save();
  ctx.shadowColor = "rgba(0, 0, 0, 0.92)";
  ctx.shadowBlur = 12;
  ctx.shadowOffsetY = 3;
  ctx.fillStyle = "#ffffff";
  ctx.font = shape === "disc" ? "900 88px system-ui, sans-serif" : "900 94px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(title, 256, shape === "disc" ? 216 : 212);

  ctx.fillStyle = subColorHex || accentHex;
  ctx.font = shape === "disc" ? "900 42px monospace" : "900 46px monospace";
  ctx.fillText(subtitle, 256, shape === "disc" ? 326 : 336);
  ctx.restore();

  const tex = new THREE.CanvasTexture(c);
  tex.anisotropy = 4;
  return tex;
}

// ---------- Procedural Tactical-Bay PMREM Studio Reflection Environment ----------
function createRangePmremEnvironment(THREE, renderer) {
  if (!THREE || !THREE.PMREMGenerator || !renderer) return null;
  try {
    const pmrem = new THREE.PMREMGenerator(renderer);
    if (typeof pmrem.compileEquirectangularShader === "function") {
      pmrem.compileEquirectangularShader();
    }
    const envScene = new THREE.Scene();
    envScene.background = new THREE.Color(0x161f2e);

    // Subtle matte slate tactical enclosure
    const boxMat = new THREE.MeshBasicMaterial({ color: 0x202b3d, side: THREE.BackSide });
    envScene.add(new THREE.Mesh(new THREE.BoxGeometry(12, 8, 12), boxMat));

    // Bright HDR overhead cool-white fluorescent bars (crisp specular highlights on gun rails/barrels)
    const barMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(0xf4f8ff).multiplyScalar(3.2) });
    for (const z of [-2.8, 0.0, 2.8]) {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(7.2, 0.16, 0.78), barMat);
      bar.position.set(0, 3.65, z);
      envScene.add(bar);
    }
    const overheadSoft = new THREE.Mesh(
      new THREE.PlaneGeometry(8.5, 4.4),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(0xdbeafe).multiplyScalar(1.8), side: THREE.DoubleSide })
    );
    overheadSoft.rotation.x = Math.PI / 2;
    overheadSoft.position.set(0, 3.85, 0);
    envScene.add(overheadSoft);

    // Warm tungsten left reflector + cool steel-blue right reflector for realistic edge separation
    const warmPanel = new THREE.Mesh(
      new THREE.PlaneGeometry(6.8, 3.2),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(0xffd7a8).multiplyScalar(2.0), side: THREE.DoubleSide })
    );
    warmPanel.rotation.y = Math.PI / 2;
    warmPanel.position.set(-5.6, 1.15, 0.8);
    envScene.add(warmPanel);

    const coolPanel = new THREE.Mesh(
      new THREE.PlaneGeometry(6.8, 3.2),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(0x93c5fd).multiplyScalar(1.9), side: THREE.DoubleSide })
    );
    coolPanel.rotation.y = -Math.PI / 2;
    coolPanel.position.set(5.6, 1.15, 0.4);
    envScene.add(coolPanel);

    // Front soft studio fill card behind viewer so rear sights/receiver/EOTech hood gleam cleanly
    const frontFill = new THREE.Mesh(
      new THREE.PlaneGeometry(7.2, 3.4),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(0xe2ecff).multiplyScalar(1.6), side: THREE.DoubleSide })
    );
    frontFill.position.set(0.3, 1.35, 5.6);
    frontFill.rotation.y = Math.PI;
    envScene.add(frontFill);

    // Subtle cyan range-floor bounce
    const floorBounce = new THREE.Mesh(
      new THREE.PlaneGeometry(10.0, 10.0),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(0x164e63).multiplyScalar(1.3), side: THREE.DoubleSide })
    );
    floorBounce.rotation.x = -Math.PI / 2;
    floorBounce.position.set(0, -3.7, 0);
    envScene.add(floorBounce);

    const rt = pmrem.fromScene(envScene, 0.04);
    envScene.traverse((obj) => {
      if (obj.geometry && typeof obj.geometry.dispose === "function") obj.geometry.dispose();
      if (obj.material && typeof obj.material.dispose === "function") obj.material.dispose();
    });
    pmrem.dispose();
    return rt;
  } catch (_err) {
    return null;
  }
}

// ---------- Full Three.js 0.169 Firing Range Engine ----------
function createThreeRangeEngine(THREE, GLTFLoader, canvas, atlasData) {
  let renderer = null;
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      antialias: true,
      powerPreference: "high-performance",
      preserveDrawingBuffer: true,
    });
  } catch (_err) {
    return null;
  }
  if (!renderer) return null;

  renderer.autoClear = false;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  renderer.setPixelRatio(Math.min(2, globalThis.devicePixelRatio || 1));

  // Main Firing Range Scene + FPS Camera
  const sceneWorld = new THREE.Scene();
  sceneWorld.fog = new THREE.FogExp2(0x06090f, 0.055);
  const cameraWorld = new THREE.PerspectiveCamera(50, 1.0, 0.08, 40.0);
  cameraWorld.position.set(RANGE_CAMERA_ORIGIN[0], RANGE_CAMERA_ORIGIN[1], RANGE_CAMERA_ORIGIN[2]);
  cameraWorld.rotation.order = "YXZ";

  // Dedicated 3D Foreground Weapon Viewmodel System (from weapons_hud.py)
  const vmSystem = createThreeViewmodelSystem(THREE);

  // Procedural Tactical-Bay PMREM reflection environment for realistic PBR metals & cortical sheen
  const pmremRT = createRangePmremEnvironment(THREE, renderer);
  if (pmremRT && pmremRT.texture) {
    vmSystem.sceneVM.environment = pmremRT.texture;
    sceneWorld.environment = pmremRT.texture;
  }

  // ---------- Architectural Lighting (Christopher Nolan Tenet x CS2 Dark Lab) ----------
  const hemiLight = new THREE.HemisphereLight(0xdbe7ff, 0x161b26, 0.72);
  sceneWorld.add(hemiLight);

  const centerSpot = new THREE.SpotLight(0xfff4e6, 38, 16, Math.PI * 0.28, 0.55, 1.4);
  centerSpot.position.set(0.0, 3.6, 1.5);
  centerSpot.target.position.set(0.0, 0.05, 0.0);
  sceneWorld.add(centerSpot);
  sceneWorld.add(centerSpot.target);

  const keyDir = new THREE.DirectionalLight(0xf6f8ff, 1.35);
  keyDir.position.set(2.4, 3.2, 3.8);
  sceneWorld.add(keyDir);

  const rimDir = new THREE.DirectionalLight(0x7cb8ff, 0.85);
  rimDir.position.set(-3.0, 1.8, -2.6);
  sceneWorld.add(rimDir);

  const leftPlateLight = new THREE.PointLight(0xfef08a, 4.8, 6.0, 1.6);
  leftPlateLight.position.set(-1.18, 0.55, 0.85);
  sceneWorld.add(leftPlateLight);

  const rightPlateLight = new THREE.PointLight(0x6ee7b7, 4.8, 6.0, 1.6);
  rightPlateLight.position.set(1.18, 0.55, 0.85);
  sceneWorld.add(rightPlateLight);

  const muzzleWorldLight = new THREE.PointLight(0xffb454, 0.0, 9.0, 1.5);
  muzzleWorldLight.position.set(0.2, -0.1, 3.2);
  sceneWorld.add(muzzleWorldLight);

  // ---------- Architectural Range Bay Geometry ----------
  const rangeGroup = new THREE.Group();
  sceneWorld.add(rangeGroup);
  const bayShellGroup = new THREE.Group();
  rangeGroup.add(bayShellGroup);

  const floorTex = createConcreteFloorTexture(THREE);
  const concreteMat = new THREE.MeshStandardMaterial({
    color: 0x1a202c,
    map: floorTex,
    roughness: 0.86,
    metalness: 0.14,
    envMapIntensity: 0.28,
  });
  const wallMat = new THREE.MeshStandardMaterial({
    color: 0x0e131b,
    roughness: 0.90,
    metalness: 0.18,
    envMapIntensity: 0.24,
  });
  const gunmetalMat = new THREE.MeshStandardMaterial({
    color: 0x333d4e,
    roughness: 0.34,
    metalness: 0.72,
    envMapIntensity: 0.85,
  });
  const baffleMat = new THREE.MeshStandardMaterial({
    color: 0x141a24,
    roughness: 0.82,
    metalness: 0.25,
    envMapIntensity: 0.28,
  });

  // Floor & Ceiling
  const floorMesh = new THREE.Mesh(new THREE.PlaneGeometry(14, 14), concreteMat);
  floorMesh.rotation.x = -Math.PI / 2;
  floorMesh.position.set(0, -1.62, -0.5);
  bayShellGroup.add(floorMesh);

  const ceilMesh = new THREE.Mesh(new THREE.PlaneGeometry(14, 14), wallMat);
  ceilMesh.rotation.x = Math.PI / 2;
  ceilMesh.position.set(0, 3.15, -0.5);
  bayShellGroup.add(ceilMesh);

  // Far Backstop Wall + Side Tactical Lane Walls
  const backWall = new THREE.Mesh(new THREE.PlaneGeometry(14, 6.2), wallMat);
  backWall.position.set(0, 0.8, -4.6);
  bayShellGroup.add(backWall);

  for (const side of [-1, 1]) {
    const sWall = new THREE.Mesh(new THREE.PlaneGeometry(14, 6.2), wallMat);
    sWall.rotation.y = side < 0 ? Math.PI / 2 : -Math.PI / 2;
    sWall.position.set(side * 5.2, 0.8, -0.5);
    bayShellGroup.add(sWall);
    // Vertical acoustic concrete ribs
    for (let z = -3.8; z <= 3.0; z += 1.35) {
      const rib = new THREE.Mesh(new THREE.BoxGeometry(0.18, 4.8, 0.26), baffleMat);
      rib.position.set(side * 5.05, 0.78, z);
      bayShellGroup.add(rib);
    }
  }

  // Overhead Steel Trusses & Spotlight Hoods with Subtle Volumetric Light Cones
  const coneMat = new THREE.MeshBasicMaterial({
    color: 0xdbeafe,
    transparent: true,
    opacity: 0.032,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  for (const zBeam of [-2.4, -0.35, 1.8]) {
    const truss = new THREE.Mesh(new THREE.BoxGeometry(10.4, 0.16, 0.22), gunmetalMat);
    truss.position.set(0, 2.92, zBeam);
    bayShellGroup.add(truss);
  }
  for (const [lx, col] of [[-1.55, 0xfef08a], [0.0, 0xf8fafc], [1.55, 0x6ee7b7]]) {
    const hood = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.22, 0.22, 14), gunmetalMat);
    hood.position.set(lx, 2.74, -0.2);
    bayShellGroup.add(hood);
    const bulb = new THREE.Mesh(
      new THREE.CircleGeometry(0.16, 14),
      new THREE.MeshBasicMaterial({ color: col })
    );
    bulb.rotation.x = Math.PI / 2;
    bulb.position.set(lx, 2.62, -0.2);
    bayShellGroup.add(bulb);

    const volCone = new THREE.Mesh(new THREE.ConeGeometry(1.05, 3.6, 18, 1, true), coneMat);
    volCone.position.set(lx, 0.85, -0.2);
    bayShellGroup.add(volCone);
  }

  // Center Hydraulic Specimen Pedestal + Diegetic Status LED Ring
  const pedGroup = new THREE.Group();
  pedGroup.position.set(0, -1.62, 0);
  rangeGroup.add(pedGroup);

  const pedBase = new THREE.Mesh(new THREE.CylinderGeometry(0.76, 0.92, 0.24, 28), gunmetalMat);
  pedBase.position.y = 0.12;
  pedGroup.add(pedBase);

  const pedColumn = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.36, 0.42, 20), baffleMat);
  pedColumn.position.y = 0.38;
  pedGroup.add(pedColumn);

  const pedDeck = new THREE.Mesh(new THREE.CylinderGeometry(0.68, 0.62, 0.10, 28), gunmetalMat);
  pedDeck.position.y = 0.60;
  pedGroup.add(pedDeck);

  const pedLedMat = new THREE.MeshBasicMaterial({ color: 0x10b981 });
  const pedLedRing = new THREE.Mesh(new THREE.TorusGeometry(0.67, 0.022, 10, 48), pedLedMat);
  pedLedRing.rotation.x = Math.PI / 2;
  pedLedRing.position.y = 0.65;
  pedGroup.add(pedLedRing);

  // ---------- Diegetic Shootable Hinged AR500 Steel Range Targets ----------
  const steelTargets = {};
  const steelRaycastMeshes = [];
  let activeLayout = computeResponsiveRangeLayout(0.75);

  for (const key of ["prev", "next", "undo"]) {
    const spec = STEEL_TARGETS_SPEC[key];
    const root = new THREE.Group();
    root.position.set(spec.pos[0], spec.pos[1], spec.pos[2]);
    root.rotation.y = spec.rotY;
    rangeGroup.add(root);

    // Mount frame / stanchion sized cleanly for pedestal-flanking plates and overhead gong
    if (spec.shape === "disc") {
      const hanger = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 1.65, 10), gunmetalMat);
      hanger.position.set(0, 1.12, 0);
      root.add(hanger);
      const crossbar = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.044, 0.055), gunmetalMat);
      crossbar.position.set(0, 0.30, 0);
      root.add(crossbar);
      for (const sx of [-0.11, 0.11]) {
        const chain = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.12, 8), gunmetalMat);
        chain.position.set(sx, 0.24, 0);
        root.add(chain);
      }
    } else {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.070, 0.88, 0.070), gunmetalMat);
      post.position.set(0, -0.66, 0);
      root.add(post);
      const foot = new THREE.Mesh(new THREE.BoxGeometry(0.40, 0.06, 0.26), gunmetalMat);
      foot.position.set(0, -1.07, 0);
      root.add(foot);
    }

    // Hinged pivot group for spring-loaded knockback!
    const hingePivot = new THREE.Group();
    const pivotOffsetY = spec.shape === "disc" ? 0.27 : -0.20;
    hingePivot.position.set(0, pivotOffsetY, 0);
    root.add(hingePivot);

    const tex = createSteelPlateTexture(THREE, spec.title, spec.subtitle, spec.accent, spec.shape, spec.subColor);
    const faceMat = new THREE.MeshStandardMaterial({
      color: 0xe6edf6,
      map: tex,
      metalness: 0.52,
      roughness: 0.36,
      envMapIntensity: 0.72,
      emissive: new THREE.Color(spec.accent),
      emissiveIntensity: 0.03,
    });
    const edgeMat = new THREE.MeshStandardMaterial({
      color: 0x475569,
      metalness: 0.74,
      roughness: 0.28,
      envMapIntensity: 0.95,
    });
    const rimAccentMat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(spec.accent),
      emissive: new THREE.Color(spec.accent),
      emissiveIntensity: 0.25,
      metalness: 0.45,
      roughness: 0.32,
    });

    const hitData = {
      hitKind: "steel_target",
      rangeAction: spec.action,
      label: spec.lockLabel,
      accent: spec.accent,
    };

    let plateMesh = null;
    if (spec.shape === "disc") {
      const gongRadius = spec.size[0] * 0.5;
      // 3D brushed steel gong cylinder body + upright front-facing CircleGeometry face (never rotated 90 deg!)
      const gongBody = new THREE.Mesh(
        new THREE.CylinderGeometry(gongRadius, gongRadius, 0.048, 32),
        edgeMat
      );
      gongBody.rotation.x = Math.PI / 2;
      gongBody.position.set(0, -pivotOffsetY, 0);
      gongBody.userData = hitData;
      hingePivot.add(gongBody);
      steelRaycastMeshes.push(gongBody);

      plateMesh = new THREE.Mesh(new THREE.CircleGeometry(gongRadius * 0.985, 32), faceMat);
      plateMesh.position.set(0, -pivotOffsetY, 0.0255);
      plateMesh.userData = hitData;
      hingePivot.add(plateMesh);
      steelRaycastMeshes.push(plateMesh);

      const gongRim = new THREE.Mesh(new THREE.TorusGeometry(gongRadius, 0.012, 8, 32), rimAccentMat);
      gongRim.position.set(0, -pivotOffsetY, 0.022);
      hingePivot.add(gongRim);
    } else {
      plateMesh = new THREE.Mesh(
        new THREE.BoxGeometry(spec.size[0], spec.size[1], 0.048),
        [edgeMat, edgeMat, edgeMat, edgeMat, faceMat, edgeMat]
      );
      plateMesh.position.set(0, -pivotOffsetY, 0);
      plateMesh.userData = hitData;
      hingePivot.add(plateMesh);
      steelRaycastMeshes.push(plateMesh);

      // Sleek metallic hover trim bezel around outer edge so hover glows crisp without washing out text!
      const bw = spec.size[0] + 0.024;
      const bh = spec.size[1] + 0.024;
      const t = 0.016;
      const topBar = new THREE.Mesh(new THREE.BoxGeometry(bw, t, 0.056), rimAccentMat);
      topBar.position.set(0, -pivotOffsetY + bh * 0.5, 0.002);
      const botBar = new THREE.Mesh(new THREE.BoxGeometry(bw, t, 0.056), rimAccentMat);
      botBar.position.set(0, -pivotOffsetY - bh * 0.5, 0.002);
      const leftBar = new THREE.Mesh(new THREE.BoxGeometry(t, bh, 0.056), rimAccentMat);
      leftBar.position.set(-bw * 0.5, -pivotOffsetY, 0.002);
      const rightBar = new THREE.Mesh(new THREE.BoxGeometry(t, bh, 0.056), rimAccentMat);
      rightBar.position.set(bw * 0.5, -pivotOffsetY, 0.002);
      hingePivot.add(topBar, botBar, leftBar, rightBar);
    }

    // Diegetic LED Dwell-Arming Strip underneath the right NEXT ▶ steel target
    let dwellBarFill = null;
    let dwellBarMat = null;
    if (key === "next") {
      const housing = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.064, 0.055), gunmetalMat);
      housing.position.set(0, -0.275, 0.025);
      root.add(housing);

      dwellBarMat = new THREE.MeshBasicMaterial({ color: 0xf59e0b });
      dwellBarFill = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.036, 0.024), dwellBarMat);
      dwellBarFill.position.set(0, -0.275, 0.055);
      root.add(dwellBarFill);
    }

    steelTargets[key] = {
      key,
      spec,
      root,
      hingePivot,
      plateMesh,
      faceMat,
      rimAccentMat,
      dwellBarFill,
      dwellBarMat,
      hingeAngle: 0.0,
      hingeVel: 0.0,
    };
  }

  function syncResponsiveLayout(aspect) {
    activeLayout = computeResponsiveRangeLayout(aspect);
    cameraWorld.position.set(RANGE_CAMERA_ORIGIN[0], activeLayout.camY, activeLayout.camZ);

    if (steelTargets.prev) {
      steelTargets.prev.root.position.set(-activeLayout.plateX, activeLayout.plateY, -0.35);
      steelTargets.prev.root.rotation.y = activeLayout.plateRotY;
    }
    if (steelTargets.next) {
      steelTargets.next.root.position.set(activeLayout.plateX, activeLayout.plateY, -0.35);
      steelTargets.next.root.rotation.y = -activeLayout.plateRotY;
    }
    if (steelTargets.undo) {
      steelTargets.undo.root.position.set(0.0, activeLayout.undoY, -0.35);
    }
    leftPlateLight.position.set(-activeLayout.plateX, 0.55, 0.85);
    rightPlateLight.position.set(activeLayout.plateX, 0.55, 0.85);
    return activeLayout;
  }

  // ---------- Real 3D Brain Specimen Assembly (Brainnetome-246 GLB + Procedural MNI Anchors) ----------
  const brainRootGroup = new THREE.Group();
  brainRootGroup.position.set(RANGE_BRAIN_CENTER[0], RANGE_BRAIN_CENTER[1], RANGE_BRAIN_CENTER[2]);
  sceneWorld.add(brainRootGroup);

  const brainRotGroup = new THREE.Group();
  brainRotGroup.rotation.order = "XYZ";
  brainRootGroup.add(brainRotGroup);

  // MNI-RAS Z-up -> Three.js Y-up transform container
  const orientation = (atlasData && atlasData.orientation) || {};
  const mniCenter = orientation.center || [0.8233, -17.0165, 14.2952];
  const mniRadius = orientation.bounding_radius || 93.5334;
  const brainScale = 0.92 / Math.max(1.0, mniRadius);

  const brainMniGroup = new THREE.Group();
  brainMniGroup.rotation.x = -Math.PI / 2;
  brainMniGroup.scale.setScalar(brainScale);
  brainRotGroup.add(brainMniGroup);

  const brainGlbOffset = new THREE.Group();
  brainGlbOffset.position.set(-mniCenter[0], -mniCenter[1], -mniCenter[2]);
  brainMniGroup.add(brainGlbOffset);

  const decalsGroup = new THREE.Group();
  brainRotGroup.add(decalsGroup);

  const dronesGroup = new THREE.Group();
  sceneWorld.add(dronesGroup);

  const worldFxGroup = new THREE.Group();
  sceneWorld.add(worldFxGroup);

  const roiMeshes = [];
  const proceduralVolMeshes = [];
  const droneMeshes = [];
  let glbLoaded = false;

  const roiToDk68 = (atlasData && atlasData.roi_to_dk68) || {};
  const roiToVol21 = (atlasData && atlasData.roi_to_vol21) || {};
  const roiHemi = (atlasData && atlasData.roi_hemi) || {};
  const subcorticalSet = new Set((atlasData && atlasData.subcortical_rois) || []);
  const medialWallSet = new Set((atlasData && atlasData.medial_wall_rois) || []);
  const dkAparcColors = (atlasData && atlasData.dk_aparc_colors) || {};
  const volAnchors = (atlasData && atlasData.vol21_procedural_anchors) || {};

  // Build 7 MNI-aligned procedural volumetric anchors (ventral DC, brainstem, cerebellum WM/CX)
  for (const [facetId, anchor] of Object.entries(volAnchors)) {
    const semi = anchor.semi_axes_mm || [10, 10, 10];
    const cen = anchor.centroid_mni || [0, 0, 0];
    const isStem = anchor.shape === "capsule";
    const geo = isStem
      ? new THREE.CapsuleGeometry(semi[0], Math.max(4, semi[2] * 1.4), 10, 18)
      : new THREE.SphereGeometry(1.0, 22, 18);
    if (isStem) {
      // CapsuleGeometry is Y-aligned; raw MNI superior-inferior axis is Z!
      geo.rotateX(Math.PI / 2);
    } else {
      geo.scale(semi[0], semi[1], semi[2]);
    }
    const mat = new THREE.MeshPhysicalMaterial({
      color: 0xd9a89d,
      roughness: 0.48,
      metalness: 0.04,
      clearcoat: 0.25,
      clearcoatRoughness: 0.35,
      envMapIntensity: 0.45,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(cen[0], cen[1], cen[2]);
    mesh.userData = {
      hitKind: "brain_vol_anchor",
      facetId,
      hemi: anchor.hemisphere || "M",
      cluster: anchor.cluster || "subcortical",
      homePos: new THREE.Vector3(cen[0], cen[1], cen[2]),
      outDir: new THREE.Vector3(cen[0] - mniCenter[0], cen[1] - mniCenter[1], cen[2] - mniCenter[2]).normalize(),
    };
    brainGlbOffset.add(mesh);
    proceduralVolMeshes.push(mesh);
  }

  // Async load the native FreeSurfer fsaverage5 Desikan-Killiany (aparc) + SCGM GLB
  const glbLoadPromise = loadBrainAtlasGlb(GLTFLoader, atlasData && atlasData.asset_urls)
    .then((rawScene) => {
      const cloned = rawScene.clone(true);
      let meshOrdinal = 0;
      cloned.traverse((obj) => {
        if (!obj.isMesh) return;
        meshOrdinal += 1;
        const roiName = String(obj.name || "").trim();
        const isSub = subcorticalSet.has(roiName);
        const isMedialWall = medialWallSet.has(roiName);
        const hemi =
          roiHemi[roiName] ||
          (roiName.startsWith("dk_lh_")
            ? "L"
            : roiName.startsWith("dk_rh_")
              ? "R"
              : parseInt(roiName.replace("roi_", ""), 10) % 2 === 1
                ? "L"
                : "R");
        const dk68 = roiToDk68[roiName] || "";
        const vol21 = roiToVol21[roiName] || "";

        if (obj.geometry) {
          obj.geometry.computeBoundingBox();
          if (!obj.geometry.attributes.normal) obj.geometry.computeVertexNormals();
        }
        const cen = new THREE.Vector3();
        if (obj.geometry && obj.geometry.boundingBox) {
          obj.geometry.boundingBox.getCenter(cen);
        }
        const outDir = cen.clone().sub(new THREE.Vector3(mniCenter[0], mniCenter[1], mniCenter[2]));
        if (outDir.lengthSq() < 1e-4) outDir.set(hemi === "L" ? -1 : 1, 0.2, 0);
        outDir.normalize();

        obj.material = new THREE.MeshPhysicalMaterial({
          color: 0xdba397,
          roughness: 0.38,
          metalness: 0.03,
          clearcoat: 0.32,
          clearcoatRoughness: 0.28,
          envMapIntensity: 0.45,
        });
        obj.userData = {
          hitKind: "brain_roi",
          roiName,
          hemi,
          isSubcortical: isSub,
          isMedialWall,
          dk68Facet: dk68,
          vol21Facet: vol21,
          homePos: obj.position.clone(),
          outDir,
          seed: meshOrdinal * 0.37,
        };
        roiMeshes.push(obj);
      });
      brainGlbOffset.add(cloned);
      glbLoaded = true;
      return true;
    })
    .catch(() => {
      glbLoaded = false;
      return false;
    });

  // ---------- 3D Orbiting Drones / Generic Multi-Target Meshes ----------
  function rebuildOrbitTargets(targets, targetMode) {
    while (dronesGroup.children.length > 0) {
      const child = dronesGroup.children[0];
      dronesGroup.remove(child);
    }
    droneMeshes.length = 0;
    if (targetMode !== "preproc_drones" && targetMode !== "generic_multi") return;

    for (let i = 0; i < targets.length; i += 1) {
      const t = targets[i];
      const g = new THREE.Group();
      const accent = new THREE.Color(t.color || "#38bdf8");
      const hullMat = new THREE.MeshStandardMaterial({
        color: 0x1e2633,
        metalness: 0.85,
        roughness: 0.24,
      });
      const coreMat = new THREE.MeshStandardMaterial({
        color: accent,
        emissive: accent,
        emissiveIntensity: 0.72,
        roughness: 0.2,
        metalness: 0.3,
      });

      const core = new THREE.Mesh(new THREE.OctahedronGeometry(0.14, 1), coreMat);
      const ring = new THREE.Mesh(new THREE.TorusGeometry(0.22, 0.025, 10, 28), hullMat);
      const ring2 = new THREE.Mesh(new THREE.TorusGeometry(0.20, 0.018, 8, 24), coreMat);
      ring2.rotation.x = Math.PI / 2;
      g.add(core, ring, ring2);

      // Generous invisible collider sphere for crisp center-reticle sniper shots
      const hitSphere = new THREE.Mesh(
        new THREE.SphereGeometry(0.27, 12, 10),
        new THREE.MeshBasicMaterial({ visible: false })
      );
      hitSphere.userData = {
        hitKind: "orbit_target",
        targetIndex: i,
        targetId: t.target_id,
      };
      g.add(hitSphere);
      g.userData = { target: t, index: i, coreMat, ring, ring2 };

      dronesGroup.add(g);
      droneMeshes.push({ group: g, collider: hitSphere, target: t, index: i, coreMat });
    }
  }

  // ---------- World Ballistic VFX (3D Tracers, Sparks, Brass Casings, Smoke, Decals, Heavy 3D Ordnance) ----------
  const activeVfx = [];
  const decalMeshes = [];

  function spawnTracer3D(fromVec, toVec, hexColor) {
    const dir = toVec.clone().sub(fromVec);
    const len = Math.max(0.05, dir.length());
    const geo = new THREE.CylinderGeometry(0.008, 0.014, len, 6);
    geo.rotateX(Math.PI / 2);
    const mat = new THREE.MeshBasicMaterial({
      color: new THREE.Color(hexColor || "#fde047"),
      transparent: true,
      opacity: 0.95,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.copy(fromVec).addScaledVector(dir, 0.5);
    mesh.lookAt(toVec);
    worldFxGroup.add(mesh);
    activeVfx.push({ kind: "tracer", mesh, age: 0, life: 0.14 });
  }

  function spawnSparks3D(point, normal, hexColor, count = 14) {
    const col = new THREE.Color(hexColor || "#fde047");
    const baseN = normal ? normal.clone().normalize() : new THREE.Vector3(0, 0, 1);
    for (let i = 0; i < count; i += 1) {
      const mat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 1.0 });
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.018, 0.09), mat);
      mesh.position.copy(point);
      const vel = baseN
        .clone()
        .multiplyScalar(2.0 + Math.random() * 3.8)
        .add(new THREE.Vector3((Math.random() - 0.5) * 4.2, 0.8 + Math.random() * 3.4, (Math.random() - 0.5) * 4.2));
      worldFxGroup.add(mesh);
      activeVfx.push({ kind: "spark", mesh, vel, age: 0, life: 0.28 + Math.random() * 0.28 });
    }
  }

  function spawnBrassCasing3D(nonViolent) {
    const mat = new THREE.MeshStandardMaterial({
      color: nonViolent ? 0x7dd3fc : 0xd4a438,
      metalness: 0.92,
      roughness: 0.22,
    });
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.032, 8), mat);
    const localPos = new THREE.Vector3(0.24, -0.14, -0.35);
    localPos.applyQuaternion(cameraWorld.quaternion).add(cameraWorld.position);
    mesh.position.copy(localPos);
    const vel = new THREE.Vector3(1.15 + Math.random() * 0.6, 0.85 + Math.random() * 0.45, -0.2 + Math.random() * 0.4)
      .applyQuaternion(cameraWorld.quaternion);
    const spin = new THREE.Vector3(14 + Math.random() * 10, 11 + Math.random() * 12, 8);
    worldFxGroup.add(mesh);
    activeVfx.push({ kind: "casing", mesh, vel, spin, age: 0, life: 0.85 });
  }

  function spawnMuzzleSmoke3D(fromVec) {
    for (let i = 0; i < 3; i += 1) {
      const mat = new THREE.MeshBasicMaterial({
        color: 0x94a3b8,
        transparent: true,
        opacity: 0.24,
        depthWrite: false,
      });
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(0.045 + i * 0.012, 8, 6), mat);
      mesh.position.copy(fromVec).add(new THREE.Vector3((Math.random() - 0.5) * 0.06, 0.02, -0.05));
      const vel = new THREE.Vector3((Math.random() - 0.5) * 0.25, 0.35 + Math.random() * 0.25, -0.45);
      worldFxGroup.add(mesh);
      activeVfx.push({ kind: "smoke", mesh, vel, age: 0, life: 0.48 });
    }
  }

  function spawnBrainDecal3D(worldPoint, worldNormal, rating, nonViolent) {
    const localPt = brainRotGroup.worldToLocal(worldPoint.clone());
    const invQ = brainRotGroup.getWorldQuaternion(new THREE.Quaternion()).invert();
    const localN = (worldNormal ? worldNormal.clone() : new THREE.Vector3(0, 0, 1)).applyQuaternion(invQ).normalize();
    const accent = rating === "UNCERTAIN" ? 0xf59e0b : 0xef4444;
    const g = new THREE.Group();
    if (nonViolent) {
      const ring = new THREE.Mesh(
        new THREE.RingGeometry(0.032, 0.052, 20),
        new THREE.MeshBasicMaterial({ color: accent, side: THREE.DoubleSide, transparent: true, opacity: 0.92 })
      );
      g.add(ring);
    } else {
      const scorch = new THREE.Mesh(
        new THREE.CircleGeometry(0.044, 16),
        new THREE.MeshBasicMaterial({ color: 0x0b0505, side: THREE.DoubleSide, transparent: true, opacity: 0.85 })
      );
      const ember = new THREE.Mesh(
        new THREE.RingGeometry(0.034, 0.054, 18),
        new THREE.MeshBasicMaterial({ color: accent, side: THREE.DoubleSide, transparent: true, opacity: 0.92 })
      );
      ember.position.z = 0.002;
      g.add(scorch, ember);
    }
    g.position.copy(localPt).addScaledVector(localN, 0.012);
    g.lookAt(localPt.clone().add(localN));
    decalsGroup.add(g);
    decalMeshes.push(g);
    if (decalMeshes.length > 24) {
      const old = decalMeshes.shift();
      decalsGroup.remove(old);
    }
  }

  function popLastDecal3D() {
    if (!decalMeshes.length) return;
    const last = decalMeshes.pop();
    decalsGroup.remove(last);
  }

  function clearDecals3D() {
    while (decalMeshes.length > 0) {
      decalsGroup.remove(decalMeshes.pop());
    }
  }

  function spawnShockwaveRing(pos, hexColor) {
    const mat = new THREE.MeshBasicMaterial({
      color: new THREE.Color(hexColor),
      transparent: true,
      opacity: 0.88,
      side: THREE.DoubleSide,
    });
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.16, 0.28, 32), mat);
    ring.position.copy(pos);
    ring.lookAt(cameraWorld.position);
    worldFxGroup.add(ring);
    activeVfx.push({ kind: "shockwave", mesh: ring, age: 0, life: 0.62 });
  }

  function build3DF35Jet(nonViolent) {
    const jet = new THREE.Group();
    const hullMat = new THREE.MeshStandardMaterial({
      color: nonViolent ? 0x38bdf8 : 0x5c6675,
      metalness: 0.86,
      roughness: 0.24,
    });
    const canopyMat = new THREE.MeshPhysicalMaterial({
      color: 0xfbbf24,
      metalness: 0.4,
      roughness: 0.12,
      clearcoat: 1.0,
    });
    // Sleek stealth fuselage along +X
    const fuse = new THREE.Mesh(new THREE.ConeGeometry(0.16, 1.35, 6), hullMat);
    fuse.rotation.z = -Math.PI / 2;
    fuse.scale.set(1.0, 1.0, 0.48);
    jet.add(fuse);

    // Swept delta wings
    const wingShape = new THREE.Shape();
    wingShape.moveTo(0.28, 0.0);
    wingShape.lineTo(-0.24, 0.78);
    wingShape.lineTo(-0.42, 0.72);
    wingShape.lineTo(-0.34, 0.0);
    wingShape.lineTo(-0.42, -0.72);
    wingShape.lineTo(-0.24, -0.78);
    wingShape.closePath();
    const wingGeo = new THREE.ExtrudeGeometry(wingShape, { depth: 0.035, bevelEnabled: false });
    wingGeo.rotateX(Math.PI / 2);
    const wings = new THREE.Mesh(wingGeo, hullMat);
    wings.position.set(0.0, 0.02, 0.0);
    jet.add(wings);

    // Canted twin vertical tails
    for (const side of [-1, 1]) {
      const fin = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.22, 0.025), hullMat);
      fin.position.set(-0.48, 0.11, side * 0.15);
      fin.rotation.x = side * 0.34;
      jet.add(fin);
    }

    // Gold-tinted stealth canopy
    const canopy = new THREE.Mesh(new THREE.SphereGeometry(0.10, 12, 8), canopyMat);
    canopy.scale.set(2.2, 0.65, 0.72);
    canopy.position.set(0.24, 0.07, 0);
    jet.add(canopy);

    // Glowing afterburner plume
    const burner = new THREE.Mesh(
      new THREE.ConeGeometry(0.09, 0.55, 10),
      new THREE.MeshBasicMaterial({ color: nonViolent ? 0x38bdf8 : 0xf97316, transparent: true, opacity: 0.92 })
    );
    burner.rotation.z = Math.PI / 2;
    burner.position.set(-0.88, 0, 0);
    jet.add(burner);

    const jetLight = new THREE.PointLight(nonViolent ? 0x38bdf8 : 0xf97316, 12, 6);
    jetLight.position.set(-0.75, -0.1, 0);
    jet.add(jetLight);
    return jet;
  }

  function spawnHeavyOrdnance3D(weaponId, fromVec, targetVec, nonViolent) {
    if (weaponId === "f35") {
      const jet = build3DF35Jet(nonViolent);
      jet.position.set(-6.5, 1.95, -0.65);
      worldFxGroup.add(jet);
      activeVfx.push({
        kind: "f35",
        mesh: jet,
        start: new THREE.Vector3(-6.5, 1.95, -0.65),
        end: new THREE.Vector3(6.8, 2.25, -0.55),
        target: targetVec.clone(),
        nonViolent,
        dropped: false,
        age: 0,
        life: 1.05,
      });
      return;
    }

    // 3D RPG-7 rocket / Tank shell / Torpedo projectile streaking downrange
    const proj = new THREE.Group();
    const accent = weaponId === "torpedo" ? 0x06b6d4 : weaponId === "tank" ? 0xeab308 : nonViolent ? 0x38bdf8 : 0xf97316;
    const body = new THREE.Mesh(
      new THREE.CylinderGeometry(0.032, 0.042, 0.36, 10),
      new THREE.MeshStandardMaterial({ color: weaponId === "torpedo" ? 0x0891b2 : 0x364135, metalness: 0.72, roughness: 0.3 })
    );
    body.rotation.x = Math.PI / 2;
    const nose = new THREE.Mesh(
      new THREE.ConeGeometry(0.052, 0.14, 10),
      new THREE.MeshBasicMaterial({ color: accent })
    );
    nose.rotation.x = Math.PI / 2;
    nose.position.z = 0.22;
    const flame = new THREE.Mesh(
      new THREE.ConeGeometry(0.042, 0.24, 8),
      new THREE.MeshBasicMaterial({ color: nonViolent ? 0x7dd3fc : 0xfef08a, transparent: true, opacity: 0.92 })
    );
    flame.rotation.x = -Math.PI / 2;
    flame.position.z = -0.26;
    const light = new THREE.PointLight(accent, 14, 5.5);
    proj.add(body, nose, flame, light);
    proj.position.copy(fromVec);
    proj.lookAt(targetVec);
    worldFxGroup.add(proj);
    activeVfx.push({
      kind: "rocket",
      mesh: proj,
      start: fromVec.clone(),
      end: targetVec.clone(),
      accent,
      age: 0,
      life: weaponId === "tank" ? 0.16 : 0.30,
    });
  }

  function triggerSteelImpact(key, state) {
    const st = steelTargets[key];
    if (!st) return;
    st.hingeVel = -9.5;
    const wp = new THREE.Vector3();
    st.plateMesh.getWorldPosition(wp);
    const n = new THREE.Vector3(0, 0, 1).applyQuaternion(st.root.quaternion);
    spawnSparks3D(wp, n, st.spec.accent, state.reducedMotion ? 4 : 20);
  }

  // ---------- Material Sync for All 246 ROIs + 7 Volumetric Anchors + Pedestal LED ----------
  function syncSceneVisuals(state) {
    const targetById = new Map();
    for (const t of state.targets) targetById.set(t.target_id, t);

    const visHemis = state.visibleHemispheres || ["L", "R"];
    const showL = visHemis.includes("L");
    const showR = visHemis.includes("R");
    const pulseFail = 0.78 + 0.22 * Math.sin(state.timeSec * 6.0);
    const pulseUnc = 0.78 + 0.22 * Math.sin(state.timeSec * 4.5);
    const hoveredId = state.hoveredTarget ? state.hoveredTarget.target_id : null;
    const hoveredSteel = state.hoveredRangeAction || null;
    const isVivid = state.shadingMode === "dk_atlas";
    const isVol = state.targetMode === "volume_21";
    const isPreproc = state.targetMode === "preproc_drones";
    const isSingle = state.targetMode === "single_core";
    const singleRating = isSingle && state.targets[0] ? state.ratingsMap[state.targets[0].target_id] : null;
    const shatter = state.shatter || 0;

    // Pedestal status ring color
    const flaggedCount = Object.keys(state.ratingsMap).length;
    const anyFail = Object.values(state.ratingsMap).includes("FAIL");
    const anyUnc = Object.values(state.ratingsMap).includes("UNCERTAIN");
    if (anyFail) pedLedMat.color.setHex(0xef4444);
    else if (anyUnc) pedLedMat.color.setHex(0xf59e0b);
    else pedLedMat.color.setHex(0x10b981);

    // Steel targets highlight (crisp bezel rim glow without washing out stencil contrast) + NEXT LED dwell bar
    for (const [k, st] of Object.entries(steelTargets)) {
      const isHov = hoveredSteel === k;
      st.faceMat.emissiveIntensity = isHov ? 0.11 : 0.03;
      if (st.rimAccentMat) {
        st.rimAccentMat.emissiveIntensity = isHov ? 1.15 : 0.25;
      }
      if (k === "next" && st.dwellBarFill && st.dwellBarMat) {
        const pct = clamp(state.dwellProgress, 0.04, 1.0);
        st.dwellBarFill.scale.x = pct;
        st.dwellBarFill.position.x = -0.23 * (1.0 - pct);
        if (flaggedCount > 0) {
          st.dwellBarMat.color.setHex(anyFail ? 0xef4444 : 0xf59e0b);
        } else if (state.dwellArmed) {
          st.dwellBarMat.color.setHex(0x10b981);
        } else {
          st.dwellBarMat.color.setHex(0xf59e0b);
        }
      }
    }

    // Hide opaque range bay & brain meshes cleanly when NiiVue 3D renders underneath
    const showBrainVisual = state.rendererMode !== "niivue";
    bayShellGroup.visible = showBrainVisual;
    pedGroup.visible = showBrainVisual;

    for (let i = 0; i < roiMeshes.length; i += 1) {
      const mesh = roiMeshes[i];
      const u = mesh.userData;
      const hemiOk = u.hemi === "L" ? showL : showR;

      // Shatter radial displacement (bounded & reversible)
      if (shatter > 0.001) {
        const disp = shatter * (26.0 + (u.seed % 1.0) * 20.0);
        mesh.position.copy(u.homePos).addScaledVector(u.outDir, disp);
      } else {
        mesh.position.copy(u.homePos);
      }

      if (!hemiOk) {
        mesh.visible = false;
        continue;
      }

      const mat = mesh.material;
      if (isVol) {
        mesh.visible = showBrainVisual;
        if (u.isSubcortical) {
          const facetId = u.vol21Facet;
          const tMeta = targetById.get(facetId);
          const rating = state.ratingsMap[facetId];
          const isHov = hoveredId && hoveredId === facetId;
          mat.transparent = false;
          mat.opacity = 1.0;
          mat.depthWrite = true;
          if (rating === "FAIL") {
            mat.color.setHex(0xef4444);
            mat.emissive.setHex(0x991b1b);
            mat.emissiveIntensity = 0.65 * pulseFail;
          } else if (rating === "UNCERTAIN") {
            mat.color.setHex(0xf59e0b);
            mat.emissive.setHex(0x92400e);
            mat.emissiveIntensity = 0.58 * pulseUnc;
          } else {
            mat.color.set(tMeta ? tMeta.color : "#38bdf8");
            mat.emissive.set(isHov ? "#7dd3fc" : (tMeta ? tMeta.color : "#38bdf8"));
            mat.emissiveIntensity = isHov ? 0.65 : 0.16;
          }
        } else {
          // Glass Cortex X-Ray shell over deep nuclei
          mat.transparent = true;
          mat.opacity = state.xrayActive ? 0.045 : 0.15;
          mat.depthWrite = false;
          mat.roughness = 0.38;
          mat.clearcoat = 0.32;
          mat.envMapIntensity = 0.45;
          mat.color.setHex(0xcbd5e1);
          mat.emissive.setHex(0x1e3a5f);
          mat.emissiveIntensity = state.xrayActive ? 0.10 : 0.18;
        }
      } else {
        // Cortical surface / preproc / single_core / generic_multi
        if (u.isSubcortical) {
          mesh.visible = false;
          continue;
        }
        mesh.visible = showBrainVisual;
        // Dynamically calibrate PBR specular sheen so DK Atlas LUT colors stay rich & saturated
        if (isVivid) {
          mat.roughness = 0.64;
          mat.clearcoat = 0.06;
          mat.envMapIntensity = 0.22;
        } else {
          mat.roughness = 0.38;
          mat.clearcoat = 0.32;
          mat.envMapIntensity = 0.45;
        }
        if (u.isMedialWall) {
          // Neutral FreeSurfer corpus callosum / medial wall (non-targetable occluder)
          mat.transparent = isPreproc;
          mat.opacity = isPreproc ? 0.65 : 1.0;
          mat.depthWrite = !isPreproc;
          mat.color.setHex(isVivid ? 0x6b7280 : 0x8f7470);
          mat.emissive.setHex(0x111827);
          mat.emissiveIntensity = 0.08;
          continue;
        }
        const facetId = u.dk68Facet;
        const tMeta = targetById.get(facetId);
        const aparcHex = dkAparcColors[facetId] || dkAparcColors[u.roiName] || (tMeta && tMeta.color);
        const rating = isSingle ? singleRating : state.ratingsMap[facetId];
        const isHov = isSingle
          ? Boolean(hoveredId)
          : Boolean(hoveredId && hoveredId === facetId);

        mat.transparent = isPreproc;
        mat.opacity = isPreproc ? 0.72 : 1.0;
        mat.depthWrite = !isPreproc;

        if (rating === "FAIL") {
          mat.color.setHex(0xdc2626);
          mat.emissive.setHex(0x991b1b);
          mat.emissiveIntensity = 0.55 * pulseFail;
        } else if (rating === "UNCERTAIN") {
          mat.color.setHex(0xf59e0b);
          mat.emissive.setHex(0x92400e);
          mat.emissiveIntensity = 0.52 * pulseUnc;
        } else if (isVivid && aparcHex) {
          mat.color.set(aparcHex);
          mat.emissive.setHex(isHov ? 0x38bdf8 : 0x000000);
          mat.emissiveIntensity = isHov ? 0.42 : 0.0;
        } else {
          // Realistic warm wet clinical pial tissue with subtle FreeSurfer aparc tint
          const baseCol = new THREE.Color(0xd7a095);
          if (aparcHex) {
            baseCol.lerp(new THREE.Color(aparcHex), 0.14);
          }
          mat.color.copy(baseCol);
          mat.emissive.setHex(isHov ? 0x38bdf8 : 0x220c0e);
          mat.emissiveIntensity = isHov ? 0.42 : 0.06;
        }
      }
    }

    // 7 Procedural volumetric anchors (cerebellum + brainstem + ventral DC) — strictly exclusive to volume_21!
    for (const mesh of proceduralVolMeshes) {
      const u = mesh.userData;
      const hemiOk = u.hemi === "M" ? true : (u.hemi === "L" ? showL : showR);
      if (shatter > 0.001) {
        mesh.position.copy(u.homePos).addScaledVector(u.outDir, shatter * 24.0);
      } else {
        mesh.position.copy(u.homePos);
      }
      if (!isVol || !hemiOk || !showBrainVisual) {
        mesh.visible = false;
        continue;
      }
      mesh.visible = true;
      const mat = mesh.material;
      const tMeta = targetById.get(u.facetId);
      const rating = state.ratingsMap[u.facetId];
      const isHov = hoveredId === u.facetId;
      if (rating === "FAIL") {
        mat.color.setHex(0xef4444);
        mat.emissive.setHex(0x991b1b);
        mat.emissiveIntensity = 0.65 * pulseFail;
      } else if (rating === "UNCERTAIN") {
        mat.color.setHex(0xf59e0b);
        mat.emissive.setHex(0x92400e);
        mat.emissiveIntensity = 0.58 * pulseUnc;
      } else {
        mat.color.set(tMeta ? tMeta.color : "#cbd5e1");
        mat.emissive.set(isHov ? "#7dd3fc" : (tMeta ? tMeta.color : "#64748b"));
        mat.emissiveIntensity = isHov ? 0.62 : 0.16;
      }
    }

    // Orbiting Drones / Generic Multi targets (responsively scaled so all 6 stay inside narrow viewports)
    const genericScale = Math.min(1.05, Math.max(0.68, activeLayout.droneOrbitBase / 1.15));
    for (const dm of droneMeshes) {
      const pos3 =
        state.targetMode === "preproc_drones"
          ? computeDrone3DPos(dm.target, state.timeSec, state.reducedMotion, activeLayout.droneOrbitBase)
          : [
              (dm.target.pos ? dm.target.pos[0] : 1.2) * genericScale,
              (dm.target.pos ? dm.target.pos[1] : 0.0) * genericScale + RANGE_BRAIN_CENTER[1],
              (dm.target.pos ? dm.target.pos[2] : 0.0) * genericScale,
            ];
      dm.group.position.set(pos3[0], pos3[1], pos3[2]);
      if (!state.reducedMotion) {
        dm.group.userData.ring.rotation.z = state.timeSec * 1.6 + dm.index;
        dm.group.userData.ring2.rotation.y = -state.timeSec * 1.9 + dm.index;
      }
      const rating = state.ratingsMap[dm.target.target_id];
      const isHov = hoveredId === dm.target.target_id;
      if (rating === "FAIL") dm.coreMat.color.setHex(0xef4444);
      else if (rating === "UNCERTAIN") dm.coreMat.color.setHex(0xf59e0b);
      else dm.coreMat.color.set(dm.target.color || "#38bdf8");
      dm.coreMat.emissive.copy(dm.coreMat.color);
      dm.coreMat.emissiveIntensity = isHov ? 1.45 : rating ? 1.05 : 0.65;
    }
  }

  // ---------- Center-Reticle Raycast (ALWAYS NDC (0, 0)!) ----------
  const raycaster = new THREE.Raycaster();
  const centerNdc = new THREE.Vector2(0, 0);

  function syncBrainRotation(state) {
    const rot = (state && (state.brainCurrentRot || state.brainTargetRot)) || null;
    if (!rot) return;
    brainRotGroup.rotation.x = Number(rot.rx || 0);
    brainRotGroup.rotation.y = Number(rot.ry || 0);
  }

  function raycastCenter(state, aspect = null) {
    if (aspect && aspect > 0) {
      syncResponsiveLayout(aspect);
    }
    syncBrainRotation(state);
    cameraWorld.updateMatrixWorld(true);
    rangeGroup.updateMatrixWorld(true);
    brainRootGroup.updateMatrixWorld(true);
    raycaster.setFromCamera(centerNdc, cameraWorld);

    // 1. Check diegetic AR500 steel range targets first
    const steelHits = raycaster.intersectObjects(steelRaycastMeshes, false);
    if (steelHits.length > 0) {
      const h = steelHits[0];
      const u = h.object.userData;
      return {
        hitKind: "steel_target",
        rangeAction: u.rangeAction,
        label: u.label,
        point: h.point.clone(),
        normal: h.face ? h.face.normal.clone().transformDirection(h.object.matrixWorld) : new THREE.Vector3(0, 0, 1),
        distance: h.distance,
        target: null,
      };
    }

    // 2. Check orbiting Artifact Drones / Generic Multi targets
    if (droneMeshes.length > 0) {
      const colliders = droneMeshes.map((d) => d.collider);
      const dHits = raycaster.intersectObjects(colliders, false);
      if (dHits.length > 0) {
        const h = dHits[0];
        const t = state.targets[h.object.userData.targetIndex] || null;
        return {
          hitKind: "brain_target",
          target: t,
          targetId: t ? t.target_id : "",
          point: h.point.clone(),
          normal: new THREE.Vector3(0, 0, 1),
          distance: h.distance,
        };
      }
      if (state.targetMode === "preproc_drones" || state.targetMode === "generic_multi") {
        return null;
      }
    }

    // 3. Check real anatomical brain meshes (246 Brainnetome ROIs + 7 MNI procedural anchors)
    const visHemis = state.visibleHemispheres || ["L", "R"];
    const showL = visHemis.includes("L");
    const showR = visHemis.includes("R");
    const candidates = [];
    if (state.targetMode === "volume_21") {
      for (const m of roiMeshes) {
        if (m.userData.isSubcortical && (m.userData.hemi === "L" ? showL : showR)) candidates.push(m);
      }
      for (const m of proceduralVolMeshes) {
        if (m.userData.hemi === "M" || (m.userData.hemi === "L" ? showL : showR)) candidates.push(m);
      }
    } else {
      for (const m of roiMeshes) {
        if (!m.userData.isSubcortical && (m.userData.hemi === "L" ? showL : showR)) candidates.push(m);
      }
    }

    if (candidates.length > 0) {
      const bHits = raycaster.intersectObjects(candidates, false);
      if (bHits.length > 0) {
        const h = bHits[0];
        const u = h.object.userData;
        if (u.isMedialWall && state.targetMode !== "single_core") {
          return null;
        }
        let tid = "";
        if (state.targetMode === "single_core") {
          tid = state.targets[0] ? state.targets[0].target_id : state.qcTask;
        } else if (state.targetMode === "volume_21") {
          tid = u.hitKind === "brain_vol_anchor" ? u.facetId : u.vol21Facet;
        } else {
          tid = u.dk68Facet;
        }
        const targetObj = state.targets.find((t) => t.target_id === tid) || (state.targetMode === "single_core" ? state.targets[0] : null);
        if (targetObj) {
          return {
            hitKind: "brain_target",
            target: targetObj,
            targetId: targetObj.target_id,
            roiName: u.roiName || u.facetId || "",
            point: h.point.clone(),
            normal: h.face ? h.face.normal.clone().transformDirection(h.object.matrixWorld) : new THREE.Vector3(0, 0, 1),
            distance: h.distance,
          };
        }
      }
    }
    return null;
  }

  function stepVfxAndSprings(dt, state) {
    // Spring-hinged steel target knockback physics
    for (const st of Object.values(steelTargets)) {
      const stiffness = 62.0;
      const damping = 9.5;
      const acc = -stiffness * st.hingeAngle - damping * st.hingeVel;
      st.hingeVel += acc * dt;
      st.hingeAngle = clamp(st.hingeAngle + st.hingeVel * dt, -1.25, 0.35);
      if (Math.abs(st.hingeAngle) < 0.002 && Math.abs(st.hingeVel) < 0.005) {
        st.hingeAngle = 0;
        st.hingeVel = 0;
      }
      st.hingePivot.rotation.x = st.hingeAngle;
    }

    // Dynamic world muzzle-flash light
    muzzleWorldLight.intensity = state.muzzleFlash * 22.0;
    muzzleWorldLight.color.setHex(state.policy === "non_violent" ? 0x38bdf8 : 0xffb454);

    // Step 3D VFX
    for (let i = activeVfx.length - 1; i >= 0; i -= 1) {
      const fx = activeVfx[i];
      fx.age += dt;
      const t = clamp(fx.age / fx.life, 0, 1);

      if (fx.kind === "tracer") {
        fx.mesh.material.opacity = (1.0 - t) * 0.95;
      } else if (fx.kind === "spark") {
        fx.vel.y -= 9.5 * dt;
        fx.mesh.position.addScaledVector(fx.vel, dt);
        fx.mesh.material.opacity = 1.0 - t;
      } else if (fx.kind === "casing") {
        fx.vel.y -= 7.8 * dt;
        fx.mesh.position.addScaledVector(fx.vel, dt);
        fx.mesh.rotation.x += fx.spin.x * dt;
        fx.mesh.rotation.y += fx.spin.y * dt;
      } else if (fx.kind === "smoke") {
        fx.mesh.position.addScaledVector(fx.vel, dt);
        fx.mesh.scale.setScalar(1.0 + t * 2.4);
        fx.mesh.material.opacity = (1.0 - t) * 0.24;
      } else if (fx.kind === "shockwave") {
        fx.mesh.scale.setScalar(1.0 + t * 7.8);
        fx.mesh.material.opacity = (1.0 - t) * 0.85;
      } else if (fx.kind === "rocket") {
        fx.mesh.position.lerpVectors(fx.start, fx.end, t);
        if (t >= 1.0) {
          spawnShockwaveRing(fx.end, fx.accent);
          spawnSparks3D(fx.end, new THREE.Vector3(0, 0, 1), fx.accent, 22);
        }
      } else if (fx.kind === "f35") {
        fx.mesh.position.lerpVectors(fx.start, fx.end, t);
        if (!fx.dropped && t >= 0.42) {
          fx.dropped = true;
          spawnShockwaveRing(fx.target, fx.nonViolent ? "#38bdf8" : "#f97316");
          spawnSparks3D(fx.target, new THREE.Vector3(0, 0.3, 1), fx.nonViolent ? "#38bdf8" : "#fb923c", 26);
        }
      }

      if (fx.age >= fx.life) {
        worldFxGroup.remove(fx.mesh);
        activeVfx.splice(i, 1);
      }
    }
  }

  function hasActiveFx(state) {
    if (activeVfx.length > 0) return true;
    for (const st of Object.values(steelTargets)) {
      if (Math.abs(st.hingeAngle) > 0.002 || Math.abs(st.hingeVel) > 0.005) return true;
    }
    if (state && state.brainTargetRot && !state.reducedMotion) {
      if (
        Math.abs(shortestAngleDelta(brainRotGroup.rotation.x, state.brainTargetRot.rx)) > 0.002 ||
        Math.abs(shortestAngleDelta(brainRotGroup.rotation.y, state.brainTargetRot.ry)) > 0.002
      ) {
        return true;
      }
    }
    return false;
  }

  function getWorldMuzzlePos() {
    const localMuzzle = vmSystem.getMuzzleOffsetLocal();
    return localMuzzle.applyQuaternion(cameraWorld.quaternion).add(cameraWorld.position);
  }

  function render(state, dt, width, height) {
    const aspect = Math.max(0.25, width / Math.max(1, height));
    if (canvas.width !== Math.round(width * renderer.getPixelRatio()) || canvas.height !== Math.round(height * renderer.getPixelRatio())) {
      renderer.setSize(width, height, false);
    }
    syncResponsiveLayout(aspect);

    // Smooth brain rotation sync (controller steps state.brainCurrentRot once per frame; standalone calls step directly)
    if (state.brainCurrentRot) {
      brainRotGroup.rotation.x = state.brainCurrentRot.rx;
      brainRotGroup.rotation.y = state.brainCurrentRot.ry;
    } else if (state.brainTargetRot) {
      const stepped = stepBrainRotation(
        { rx: brainRotGroup.rotation.x, ry: brainRotGroup.rotation.y },
        state.brainTargetRot,
        dt,
        Boolean(state.reducedMotion)
      );
      brainRotGroup.rotation.x = stepped.rx;
      brainRotGroup.rotation.y = stepped.ry;
    }

    // FPS Camera Orientation + Recoil Kick + Sniper Breathing Sway + FOV Zoom
    const breathAmp = state.equippedWeaponId === "sniper" && state.adsBlend > 0.5 && !state.holdBreath && !state.reducedMotion ? 0.0042 : 0.0;
    const breathX = breathAmp ? Math.sin(state.timeSec * 1.45) * breathAmp : 0.0;
    const breathY = breathAmp ? Math.cos(state.timeSec * 2.15) * breathAmp * 0.72 : 0.0;
    const kickPitch = state.recoil * (state.equippedWeaponId === "sniper" ? 0.048 : state.equippedWeaponId === "pistol" ? 0.018 : 0.026);
    const shakeX = state.reducedMotion ? 0 : (Math.random() - 0.5) * state.shake * 0.022;
    const shakeY = state.reducedMotion ? 0 : (Math.random() - 0.5) * state.shake * 0.022;

    cameraWorld.rotation.y = state.fpsYaw + breathX + shakeX;
    cameraWorld.rotation.x = clamp(state.fpsPitch + kickPitch + breathY + shakeY, -0.78, 0.78);

    // Smooth FOV zoom on ADS (Sniper zooms 50 -> 16..7 deg via magnification, Rifle/Pistol subtle focus zoom 50 -> 40/44)
    let targetFov = 50.0;
    if (state.adsBlend > 0.001) {
      if (state.equippedWeaponId === "sniper") {
        const sniperFov = clamp(50.0 / Math.max(3.5, state.sniperZoom || 3.5), 6.2, 15.0);
        targetFov = lerp(50.0, sniperFov, state.adsBlend);
      } else if (state.equippedWeaponId === "rifle") {
        targetFov = lerp(50.0, 39.0, state.adsBlend);
      } else if (state.equippedWeaponId === "pistol") {
        targetFov = lerp(50.0, 44.0, state.adsBlend);
      }
    }
    if (Math.abs(cameraWorld.fov - targetFov) > 0.02 || Math.abs(cameraWorld.aspect - aspect) > 0.002) {
      cameraWorld.fov = targetFov;
      cameraWorld.aspect = aspect;
      cameraWorld.updateProjectionMatrix();
    }

    stepVfxAndSprings(dt, state);
    syncSceneVisuals(state);
    vmSystem.update(dt, state, aspect);

    // Pass 1: Firing Range + Real 3D Brain + Steel Targets
    renderer.setClearColor(0x06080d, state.rendererMode === "niivue" ? 0.0 : 1.0);
    renderer.clear();
    renderer.render(sceneWorld, cameraWorld);

    // Pass 2: Depth-cleared 3D Down-the-Barrel PBR Foreground Weapon Viewmodel
    const hideVmForScope = state.equippedWeaponId === "sniper" && state.adsBlend > 0.72;
    if (!hideVmForScope) {
      renderer.clearDepth();
      renderer.render(vmSystem.sceneVM, vmSystem.cameraVM);
    }
  }

  function dispose() {
    try {
      clearDecals3D();
      const disposeTree = (root) => {
        if (!root || typeof root.traverse !== "function") return;
        root.traverse((obj) => {
          if (obj.geometry && typeof obj.geometry.dispose === "function") obj.geometry.dispose();
          const m = obj.material;
          if (Array.isArray(m)) {
            for (const sub of m) {
              if (sub && sub.map && typeof sub.map.dispose === "function") sub.map.dispose();
              if (sub && typeof sub.dispose === "function") sub.dispose();
            }
          } else if (m) {
            if (m.map && typeof m.map.dispose === "function") m.map.dispose();
            if (typeof m.dispose === "function") m.dispose();
          }
        });
      };
      disposeTree(sceneWorld);
      disposeTree(vmSystem.sceneVM);
      if (pmremRT && typeof pmremRT.dispose === "function") pmremRT.dispose();
      vmSystem.dispose();
      renderer.dispose();
    } catch (_err) {
      // Ignore WebGL cleanup errors.
    }
  }

  return {
    THREE,
    glbLoadPromise,
    isGlbLoaded: () => glbLoaded,
    rebuildOrbitTargets,
    raycastCenter,
    spawnTracer3D,
    spawnSparks3D,
    spawnBrassCasing3D,
    spawnMuzzleSmoke3D,
    spawnBrainDecal3D,
    popLastDecal3D,
    clearDecals3D,
    spawnHeavyOrdnance3D,
    triggerSteelImpact,
    getWorldMuzzlePos,
    syncBrainRotation,
    hasActiveFx,
    render,
    dispose,
  };
}

// ---------- Graceful Canvas 2D Fallback Firing Range (Headless Tests & Non-WebGL Fallback) ----------
function projectFpsWorldPoint2D(worldPos, state, width, height) {
  const aspect = Math.max(0.25, width / Math.max(1, height));
  const layout = computeResponsiveRangeLayout(aspect);
  let fov = 50.0;
  if (state.adsBlend > 0.001) {
    if (state.equippedWeaponId === "sniper") {
      fov = lerp(50.0, clamp(50.0 / Math.max(3.5, state.sniperZoom || 3.5), 6.2, 15.0), state.adsBlend);
    } else if (state.equippedWeaponId === "rifle") {
      fov = lerp(50.0, 39.0, state.adsBlend);
    } else if (state.equippedWeaponId === "pistol") {
      fov = lerp(50.0, 44.0, state.adsBlend);
    }
  }
  const dx = worldPos[0] - RANGE_CAMERA_ORIGIN[0];
  const dy = worldPos[1] - layout.camY;
  const dz = worldPos[2] - layout.camZ;

  // Apply inverse camera YXZ rotation: Ry(-fpsYaw), then Rx(-fpsPitch)
  const cy = Math.cos(-state.fpsYaw);
  const sy = Math.sin(-state.fpsYaw);
  const x1 = dx * cy + dz * sy;
  const z1 = -dx * sy + dz * cy;

  const cx = Math.cos(-state.fpsPitch);
  const sx = Math.sin(-state.fpsPitch);
  const y2 = dy * cx - z1 * sx;
  const z2 = dy * sx + z1 * cx;

  const depth = -z2;
  if (depth <= 0.1) return { visible: false, sx: -999, sy: -999, depth: 0.1, scalePx: 0 };
  const f = 1.0 / Math.tan((fov * Math.PI) / 360.0);
  const ndcX = (x1 * f) / (aspect * depth);
  const ndcY = (y2 * f) / depth;
  return {
    visible: true,
    sx: (ndcX * 0.5 + 0.5) * width,
    sy: (0.5 - ndcY * 0.5) * height,
    depth,
    scalePx: (height * 0.5 * f) / depth,
  };
}

function raycastCenterFallback2D(state, width, height) {
  const cx = width * 0.5;
  const cy = height * 0.5;
  const aspect = Math.max(0.25, width / Math.max(1, height));
  const layout = computeResponsiveRangeLayout(aspect);

  // 1. Diegetic steel range targets (prev, next, undo) at responsive coordinates
  for (const key of ["prev", "next", "undo"]) {
    const spec = STEEL_TARGETS_SPEC[key];
    const pos = layout.steelPos[key] || spec.pos;
    const pr = projectFpsWorldPoint2D(pos, state, width, height);
    if (!pr.visible) continue;
    const hw = spec.size[0] * 0.54 * pr.scalePx;
    const hh = spec.size[1] * 0.54 * pr.scalePx;
    if (Math.abs(cx - pr.sx) <= hw && Math.abs(cy - pr.sy) <= hh) {
      return {
        hitKind: "steel_target",
        rangeAction: spec.action,
        label: spec.lockLabel,
        distance: pr.depth,
        target: null,
      };
    }
  }

  // 2. Orbiting drones or generic multi targets (responsive orbit radius)
  if (state.targetMode === "preproc_drones" || state.targetMode === "generic_multi") {
    let best = null;
    const genericScale = Math.min(1.05, Math.max(0.68, layout.droneOrbitBase / 1.15));
    for (let i = 0; i < state.targets.length; i += 1) {
      const t = state.targets[i];
      const pos3 =
        state.targetMode === "preproc_drones"
          ? computeDrone3DPos(t, state.timeSec, state.reducedMotion, layout.droneOrbitBase)
          : [
              (t.pos ? t.pos[0] : 1.2) * genericScale,
              (t.pos ? t.pos[1] : 0.0) * genericScale + RANGE_BRAIN_CENTER[1],
              (t.pos ? t.pos[2] : 0.0) * genericScale,
            ];
      const pr = projectFpsWorldPoint2D(pos3, state, width, height);
      if (!pr.visible) continue;
      const r = Math.max(18, 0.28 * pr.scalePx);
      const d = Math.hypot(cx - pr.sx, cy - pr.sy);
      if (d <= r && (!best || pr.depth < best.distance)) {
        best = { hitKind: "brain_target", target: t, targetId: t.target_id, distance: pr.depth };
      }
    }
    return best;
  }

  // 3. Brain targets (single_core / surface_68 / volume_21)
  const visHemis = state.visibleHemispheres || ["L", "R"];
  const showL = visHemis.includes("L");
  const showR = visHemis.includes("R");
  const brainPr = projectFpsWorldPoint2D(RANGE_BRAIN_CENTER, state, width, height);
  if (!brainPr.visible) return null;

  const brainRadPx = 0.94 * brainPr.scalePx;
  if (Math.hypot(cx - brainPr.sx, cy - brainPr.sy) > brainRadPx * 1.08) return null;

  if (state.targetMode === "single_core" && state.targets[0]) {
    return { hitKind: "brain_target", target: state.targets[0], targetId: state.targets[0].target_id, distance: brainPr.depth };
  }

  // Rotate each target anchor by current interpolated brain rotation (Ry then Rx) into world space
  const activeRot = state.brainCurrentRot || state.brainTargetRot;
  const ry = activeRot.ry;
  const rx = activeRot.rx;
  const cyR = Math.cos(ry);
  const syR = Math.sin(ry);
  const cxR = Math.cos(rx);
  const sxR = Math.sin(rx);
  let best = null;

  const isLateralOnlyView = state.activeViewKey === "lh.pial.left" || state.activeViewKey === "rh.pial.right" || state.activeViewKey === "Overview";
  for (let i = 0; i < state.targets.length; i += 1) {
    const t = state.targets[i];
    if (t.hemisphere === "L" && !showL) continue;
    if (t.hemisphere === "R" && !showR) continue;
    if (state.targetMode === "surface_68" && isLateralOnlyView && t.wall === "medial") continue;
    const p = t.pos || [0, 0, 0];
    // Convert DK layout (x=L/R, y=S/I, z=A(+)/P(-)) into Y-up (Anterior=-Z)
    const lx = p[0] * 0.72;
    const ly = p[1] * 0.68;
    const lz = -p[2] * 0.82;
    const x1 = lx * cyR + lz * syR;
    const z1 = -lx * syR + lz * cyR;
    const y2 = ly * cxR - z1 * sxR;
    const z2 = ly * sxR + z1 * cxR;
    const pr = projectFpsWorldPoint2D([x1, y2 + RANGE_BRAIN_CENTER[1], z2], state, width, height);
    if (!pr.visible) continue;
    const d = Math.hypot(cx - pr.sx, cy - pr.sy);
    const score = d + pr.depth * 18.0;
    if (!best || score < best.score) {
      best = { hitKind: "brain_target", target: t, targetId: t.target_id, distance: pr.depth, score };
    }
  }
  return best;
}

function renderFallback2DRange(ctx, state, width, height) {
  ctx.clearRect(0, 0, width, height);
  // Dark Nolan/CS2 architectural firing range backdrop
  const bg = ctx.createRadialGradient(width * 0.5, height * 0.36, 20, width * 0.5, height * 0.5, Math.max(width, height) * 0.8);
  bg.addColorStop(0, "#151c27");
  bg.addColorStop(0.55, "#0a0e15");
  bg.addColorStop(1, "#040609");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, width, height);

  // Subtle range lane lines
  const floorY = height * 0.72;
  ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, floorY);
  ctx.lineTo(width, floorY);
  ctx.stroke();

  // Draw the 3 diegetic steel targets (◀ PREV, NEXT ▶, ↺ UNDO) at responsive coordinates
  const layout = computeResponsiveRangeLayout(Math.max(0.25, width / Math.max(1, height)));
  for (const key of ["prev", "next", "undo"]) {
    const spec = STEEL_TARGETS_SPEC[key];
    const pr = projectFpsWorldPoint2D(layout.steelPos[key] || spec.pos, state, width, height);
    if (!pr.visible) continue;
    const pw = spec.size[0] * pr.scalePx;
    const ph = spec.size[1] * pr.scalePx;
    const isHov = state.hoveredRangeAction === key;

    ctx.save();
    ctx.translate(pr.sx, pr.sy);
    ctx.fillStyle = isHov ? "#2c3647" : "#1c232e";
    ctx.strokeStyle = spec.accent;
    ctx.lineWidth = isHov ? 2.6 : 1.6;
    if (spec.shape === "disc") {
      ctx.beginPath();
      ctx.arc(0, 0, pw * 0.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    } else {
      roundedRectPath(ctx, -pw * 0.5, -ph * 0.5, pw, ph, 5);
      ctx.fill();
      ctx.stroke();
    }
    ctx.fillStyle = "#f1f5f9";
    ctx.font = "800 12px monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(spec.title, 0, -4);
    ctx.fillStyle = spec.accent;
    ctx.font = "700 9px monospace";
    ctx.fillText(spec.subtitle, 0, 12);

    if (key === "next") {
      const barW = pw * 0.9;
      ctx.fillStyle = "#0f172a";
      ctx.fillRect(-barW * 0.5, ph * 0.5 + 6, barW, 6);
      ctx.fillStyle = state.dwellArmed ? "#10b981" : "#f59e0b";
      ctx.fillRect(-barW * 0.5, ph * 0.5 + 6, barW * clamp(state.dwellProgress, 0.05, 1.0), 6);
    }
    ctx.restore();
  }

  // Center 3D brain silhouette on pedestal
  const bPr = projectFpsWorldPoint2D(RANGE_BRAIN_CENTER, state, width, height);
  if (bPr.visible) {
    const r = 0.88 * bPr.scalePx;
    ctx.save();
    ctx.fillStyle = state.shadingMode === "dk_atlas" ? "#4f7ec8" : "#c68f84";
    ctx.globalAlpha = state.targetMode === "volume_21" ? (state.xrayActive ? 0.12 : 0.28) : 0.92;
    ctx.beginPath();
    ctx.ellipse(bPr.sx, bPr.sy, r * 0.94, r * 0.78, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.25)";
    ctx.lineWidth = 1.4;
    ctx.stroke();
    ctx.restore();
  }
}
"""

__all__ = [
    "DK_PARCEL_LAYOUT",
    "FRAG_SHADER_SRC",
    "PREPROC_DRONE_LAYOUT",
    "SHADERS_GEOMETRY_JS",
    "SUBCORTICAL_NUCLEI_LAYOUT",
    "VERT_SHADER_SRC",
]
