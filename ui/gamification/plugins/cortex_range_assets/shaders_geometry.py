"""WebGL2 GLSL ES 3.00 shaders, 3D anatomical layouts/geometry & Canvas 2D PBR fallback."""

from __future__ import annotations

from typing import Any

# Canonical 34 bilateral Desikan-Killiany cortical parcel anchors (mirrored to 68 facets).
# Brain coordinates: x = lateral magnitude (0..1, mirrored -x LH / +x RH),
# y = inferior(-1)..superior(+1), z = posterior(-1)..anterior(+1).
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

VERT_SHADER_SRC = """\
#version 300 es
precision highp float;

layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 inNormal;
layout(location = 2) in vec3 aColor;
layout(location = 3) in float aCurv;
layout(location = 4) in float aParcelIdx;
layout(location = 5) in float aHemi;
layout(location = 6) in vec3 aCentroid;
layout(location = 7) in float aMedial;

uniform mat4 uMvp;
uniform mat4 uModelView;
uniform float uTime;
uniform float uShatter;
uniform vec4 uRipples[8];

out vec3 vLocalPos;
out vec3 vWorldPos;
out vec3 vViewPos;
out vec3 vNormal;
out vec3 vColor;
out float vCurv;
flat out int vParcelIdx;
out float vHemi;
out float vMedial;

void main() {
  vec3 pos = aPos;
  vec3 norm = normalize(inNormal);

  // Soft-body elastic cortical impact ripples.
  float rippleDisp = 0.0;
  for (int i = 0; i < 8; i++) {
    float age = uRipples[i].w;
    if (age > 0.0 && age < 2.2) {
      float dist = distance(pos, uRipples[i].xyz);
      float wave = sin(dist * 26.0 - age * 22.0) * exp(-dist * 4.2) * exp(-age * 3.1);
      rippleDisp += wave * 0.042;
    }
  }
  pos += norm * rippleDisp;

  // Timed kinetic heavy-ordnance impulse: strictly capped displacement keeps vertices behind near plane.
  if (uShatter > 0.001) {
    vec3 outDir = normalize(aCentroid + vec3(0.001, 0.04, 0.0));
    float spin = uShatter * (0.65 + fract(aParcelIdx * 0.37) * 1.15);
    float cs = cos(spin);
    float sn = sin(spin);
    vec3 rel = pos - aCentroid;
    vec3 spun = vec3(rel.x * cs - rel.z * sn, rel.y, rel.x * sn + rel.z * cs);
    float push = uShatter * (0.24 + fract(aParcelIdx * 0.19) * 0.22);
    pos = aCentroid + spun * (1.0 - 0.15 * uShatter) + outDir * push;
  }

  vec4 vp = uModelView * vec4(pos, 1.0);
  vLocalPos = aPos;
  vWorldPos = pos;
  vViewPos = vp.xyz;
  vNormal = normalize(mat3(uModelView) * norm);
  vColor = aColor;
  vCurv = aCurv;
  vParcelIdx = int(clamp(floor(aParcelIdx + 0.5), 0.0, 71.0));
  vHemi = aHemi;
  vMedial = aMedial;
  gl_Position = uMvp * vec4(pos, 1.0);
}
"""

FRAG_SHADER_SRC = """\
#version 300 es
precision highp float;

in vec3 vLocalPos;
in vec3 vWorldPos;
in vec3 vViewPos;
in vec3 vNormal;
in vec3 vColor;
in float vCurv;
flat in int vParcelIdx;
in float vHemi;
in float vMedial;

uniform mat3 uNormalMat;
uniform float uTime;
uniform float uAlpha;
uniform float uIsNucleus;
uniform float uIsBrainstem;
uniform float uUseParcelStates;
uniform float uUseVoronoi;
uniform int uParcelCount;
uniform vec3 uParcelCenters[34];
uniform vec4 uParcelMeta[34];
uniform vec4 uParcelStates[18];
uniform float uAtlasTint;
uniform float uPolicyNonViolent;
uniform float uScanWaveY;
uniform vec3 uDomeColor;
uniform vec4 uDecals[20];
uniform vec3 uDecalColors[20];
uniform vec3 uMuzzlePos;
uniform float uMuzzleIntensity;

out vec4 fragColor;

float hashP(vec3 p) {
  p = fract(p * 0.3183099 + vec3(0.11, 0.17, 0.23));
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

float noiseP(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(hashP(i + vec3(0.0, 0.0, 0.0)), hashP(i + vec3(1.0, 0.0, 0.0)), f.x),
        mix(hashP(i + vec3(0.0, 1.0, 0.0)), hashP(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
    mix(mix(hashP(i + vec3(0.0, 0.0, 1.0)), hashP(i + vec3(1.0, 0.0, 1.0)), f.x),
        mix(hashP(i + vec3(0.0, 1.0, 1.0)), hashP(i + vec3(1.0, 1.0, 1.0)), f.x), f.y),
    f.z
  );
}

// Fast 2-octave domain-warped 3D ridged gyral/sulcal field for infinite-resolution cortical folding.
float corticalFoldField(vec3 p) {
  vec3 q = p * 3.75;
  vec3 warp = vec3(
    noiseP(q * 0.85 + vec3(1.7, -2.3, 0.9)),
    noiseP(q * 0.85 + vec3(-3.1, 1.4, 2.7)),
    noiseP(q * 0.85 + vec3(2.2, 3.5, -1.8))
  ) * 1.15;
  vec3 wp = q + warp;
  float r1 = 1.0 - abs(noiseP(wp * 1.38) * 2.0 - 1.0);
  float r2 = 1.0 - abs(noiseP(wp * 2.76 + vec3(5.3, -2.9, 4.1)) * 2.0 - 1.0);
  float ridge = clamp(r1 * 0.68 + r2 * 0.32, 0.0, 1.0);
  return smoothstep(0.14, 0.92, pow(ridge, 1.22));
}

float cerebellarFoliaField(vec3 p) {
  float wave = sin(p.y * 56.0 + p.z * 14.0 + noiseP(p * 11.0) * 2.2);
  return 0.5 + 0.5 * wave;
}

float readParcelState(int idx) {
  int c = clamp(idx, 0, 71);
  int q = c / 4;
  int r = c - q * 4;
  vec4 pack = uParcelStates[q];
  if (r == 0) return pack.x;
  if (r == 1) return pack.y;
  if (r == 2) return pack.z;
  return pack.w;
}

void main() {
  vec3 N = normalize(vNormal);
  vec3 V = normalize(-vViewPos);

  float curvAO = smoothstep(0.06, 0.88, vCurv);
  float isCerebellum = uIsBrainstem > 0.5 ? (1.0 - smoothstep(-0.39, -0.30, vLocalPos.z)) : 0.0;

  // Per-fragment 3D finite-difference gyral/sulcal normal perturbation (crisp even at 3.5x Sniper zoom!).
  if (uIsNucleus < 0.5 && uIsBrainstem < 0.5) {
    float f0 = corticalFoldField(vLocalPos);
    float eps = 0.011;
    vec3 gradLocal = vec3(
      corticalFoldField(vLocalPos + vec3(eps, 0.0, 0.0)) - f0,
      corticalFoldField(vLocalPos + vec3(0.0, eps, 0.0)) - f0,
      corticalFoldField(vLocalPos + vec3(0.0, 0.0, eps)) - f0
    ) / eps;
    vec3 gradView = uNormalMat * gradLocal;
    vec3 tangentGrad = gradView - N * dot(gradView, N);
    float gLen = length(tangentGrad);
    if (gLen > 8.5) tangentGrad *= (8.5 / gLen);
    float bumpAmp = mix(0.082, 0.048, clamp(vMedial, 0.0, 1.0));
    N = normalize(N - tangentGrad * bumpAmp);

    float microCrevice = smoothstep(0.08, 0.88, f0);
    float macroCrevice = smoothstep(0.06, 0.86, vCurv);
    curvAO = clamp(min(macroCrevice * 1.10, mix(macroCrevice, microCrevice, 0.70)), 0.04, 1.0);
  } else if (uIsBrainstem > 0.5 && isCerebellum > 0.05) {
    float c0 = cerebellarFoliaField(vLocalPos);
    float eps = 0.009;
    vec3 gradLocal = vec3(
      cerebellarFoliaField(vLocalPos + vec3(eps, 0.0, 0.0)) - c0,
      cerebellarFoliaField(vLocalPos + vec3(0.0, eps, 0.0)) - c0,
      cerebellarFoliaField(vLocalPos + vec3(0.0, 0.0, eps)) - c0
    ) / eps;
    vec3 gradView = uNormalMat * gradLocal;
    vec3 tangentGrad = gradView - N * dot(gradView, N);
    float gLen = length(tangentGrad);
    if (gLen > 7.0) tangentGrad *= (7.0 / gLen);
    N = normalize(N - tangentGrad * (0.042 * isCerebellum));
    curvAO = mix(0.84, 0.34 + 0.66 * c0, isCerebellum);
  } else if (uIsBrainstem > 0.5) {
    curvAO = 0.84;
  }

  float NdotV = max(dot(N, V), 0.001);
  float fresnel = pow(1.0 - NdotV, 3.2);

  // Smooth per-fragment Voronoi Desikan-Killiany parcel ID & anti-aliased parcel contour lines.
  int pIdx = clamp(vParcelIdx, 0, 71);
  vec3 parcelColor = vColor;
  float parcelBorder = 0.0;

  if (uUseVoronoi > 0.5 && uParcelCount > 0) {
    vec3 cPos = vec3(abs(vLocalPos.x), vLocalPos.y, vLocalPos.z);
    float bestD = 1e9;
    float secondD = 1e9;
    int bestSlot = 0;
    vec3 bestRgb = vColor;
    for (int i = 0; i < 34; i++) {
      if (i >= uParcelCount) break;
      vec3 diff = cPos - uParcelCenters[i];
      float wallDiff = abs(vMedial - uParcelMeta[i].w);
      float d = sqrt(dot(diff, diff) + wallDiff * 0.95);
      if (d < bestD) {
        secondD = bestD;
        bestD = d;
        bestSlot = i;
        bestRgb = uParcelMeta[i].rgb;
      } else if (d < secondD) {
        secondD = d;
      }
    }
    float borderGap = secondD - bestD;
    float borderAA = max(fwidth(borderGap), 0.004);
    parcelBorder = 1.0 - smoothstep(0.002, 0.010 + borderAA * 1.25, borderGap);
    pIdx = vLocalPos.x < 0.0 ? bestSlot : (34 + bestSlot);
    parcelColor = bestRgb;
  }

  // Bright clinical warm pinkish-coral pial tissue + deep sulcal crevices + fine pial micro-vessels.
  vec3 sulcalTint = vec3(0.46, 0.22, 0.24);
  vec3 gyralTint = vec3(0.95, 0.78, 0.72);
  vec3 tissueAlbedo = mix(sulcalTint, gyralTint, curvAO);

  if (uIsBrainstem > 0.5) {
    vec3 cerebCol = mix(vec3(0.52, 0.29, 0.29), vec3(0.90, 0.74, 0.68), curvAO);
    vec3 stemCol = mix(vec3(0.76, 0.68, 0.65), vec3(0.92, 0.86, 0.82), curvAO);
    tissueAlbedo = mix(stemCol, cerebCol, isCerebellum);
  } else if (uIsNucleus < 0.5) {
    float v1 = abs(noiseP(vLocalPos * 16.0) - 0.5);
    float v2 = abs(noiseP(vLocalPos * 31.0 + vec3(4.2)) - 0.5);
    float veinMask = (1.0 - smoothstep(0.007, 0.048, v1)) * 0.65 + (1.0 - smoothstep(0.006, 0.042, v2)) * 0.35;
    veinMask *= (1.0 - curvAO * 0.76);
    tissueAlbedo = mix(tissueAlbedo, vec3(0.52, 0.11, 0.15), clamp(veinMask * 0.62, 0.0, 0.56));
  }

  // Subtle Desikan-Killiany atlas tint keeping warm cortical anatomy dominant.
  float effectiveAtlas = uAtlasTint * (0.34 + 0.66 * curvAO);
  vec3 baseAlbedo = uIsNucleus > 0.5
    ? mix(parcelColor * 0.90, vec3(0.97), 0.12)
    : mix(tissueAlbedo, parcelColor, effectiveAtlas);

  // Crisp anti-aliased dark Voronoi parcel contour lines on cortical atlas (stronger in vivid Atlas mode).
  if (uAtlasTint > 0.15 && uIsNucleus < 0.5 && uIsBrainstem < 0.5) {
    float borderDarken = mix(0.28, 0.44, smoothstep(0.38, 0.78, uAtlasTint));
    baseAlbedo *= (1.0 - parcelBorder * borderDarken);
  }

  // Localized per-parcel hover / UNCERTAIN / FAIL highlight with razor-smooth Voronoi borders.
  float pState = uUseParcelStates > 0.5 ? readParcelState(pIdx) : 0.0;
  vec3 emissive = vec3(0.0);

  if (pState > 0.5 && pState < 1.5) {
    baseAlbedo = mix(baseAlbedo, mix(parcelColor, vec3(0.76, 0.97, 1.0), 0.44), 0.42);
    emissive += vec3(0.16, 0.48, 0.66) * (0.24 + fresnel * 0.85 + parcelBorder * 0.78);
  } else if (pState >= 1.5 && pState < 2.5) {
    float pulse = 0.82 + 0.18 * sin(uTime * 4.8);
    vec3 uncShade = mix(vec3(0.52, 0.28, 0.05), vec3(0.99, 0.72, 0.16), 0.30 + 0.70 * curvAO);
    baseAlbedo = mix(baseAlbedo, uncShade, 0.70);
    emissive += vec3(0.64, 0.36, 0.05) * pulse * (0.20 + fresnel * 0.62 + parcelBorder * 0.48);
  } else if (pState >= 2.5 && pState < 3.5) {
    float pulse = 0.82 + 0.18 * sin(uTime * 6.0);
    vec3 failShade = mix(vec3(0.40, 0.07, 0.09), vec3(0.96, 0.24, 0.26), 0.28 + 0.72 * curvAO);
    baseAlbedo = mix(baseAlbedo, failShade, 0.72);
    emissive += vec3(0.70, 0.11, 0.15) * pulse * (0.20 + fresnel * 0.68 + parcelBorder * 0.52);
  } else if (pState >= 3.5) {
    emissive += vec3(0.06, 0.40, 0.26) * (0.12 + fresnel * 0.42);
  }

  // Bright clinical 3-point studio lighting (hemisphere ambient + +10% boosted warm key + crisp cool rim).
  vec3 L1 = normalize(vec3(0.52, 0.70, 0.82));
  vec3 L2 = normalize(vec3(-0.76, 0.18, 0.54));
  vec3 L3 = normalize(vec3(-0.14, 0.48, -0.86));

  float diff1 = max(dot(N, L1), 0.0);
  float diff2 = max(dot(N, L2), 0.0);
  float rimBack = pow(max(dot(N, L3), 0.0), 2.0) * 0.30;
  float wrapSSS = clamp((dot(N, L1) + 0.48) / 1.48, 0.0, 1.0);
  vec3 sssTint = uIsNucleus > 0.5 ? parcelColor * 0.30 : vec3(0.96, 0.40, 0.30) * 0.25;

  vec3 H1 = normalize(L1 + V);
  vec3 H2 = normalize(L2 + V);
  float specBroad = pow(max(dot(N, H1), 0.0), 20.0) * 0.24;
  float specWet = pow(max(dot(N, H1), 0.0), 96.0) * (uIsNucleus > 0.5 ? 0.58 : 0.70 * (0.18 + curvAO * 0.82));
  float specRim = pow(max(dot(N, H2), 0.0), 34.0) * 0.22;

  float aoFactor = uIsNucleus > 0.5 ? 1.0 : (0.64 + 0.36 * curvAO);
  vec3 hemiAmb = mix(vec3(0.30, 0.33, 0.40), vec3(0.42, 0.39, 0.38), N.y * 0.5 + 0.5);
  vec3 diffuseTerm = hemiAmb + vec3(1.04, 0.99, 0.94) * (diff1 * 0.88) + vec3(0.84, 0.94, 1.06) * (diff2 * 0.28);

  vec3 lit = baseAlbedo * diffuseTerm * aoFactor
           + sssTint * (wrapSSS * (1.0 - diff1 * 0.45)) * (0.50 + 0.50 * curvAO)
           + vec3(1.0, 0.98, 0.96) * (specBroad + specWet)
           + vec3(0.64, 0.86, 1.0) * (specRim + rimBack + fresnel * (uAlpha < 0.5 ? 0.16 : 0.22))
           + uDomeColor * fresnel * (uAlpha < 0.5 ? 0.85 : 0.16)
           + emissive;

  // Dynamic muzzle flash illumination.
  if (uMuzzleIntensity > 0.01) {
    vec3 Lflash = normalize(uMuzzlePos - vViewPos);
    float flashDiff = max(dot(N, Lflash), 0.0);
    vec3 flashCol = uPolicyNonViolent > 0.5 ? vec3(0.35, 0.85, 1.0) : vec3(1.0, 0.76, 0.36);
    lit += flashCol * flashDiff * uMuzzleIntensity * 0.85;
  }

  // Persistent 3D surface impact decals (craters/scorch in standard, lab rings in non-violent).
  for (int i = 0; i < 20; i++) {
    float rad = uDecals[i].w;
    if (rad > 0.001) {
      float d = distance(vWorldPos, uDecals[i].xyz);
      if (d < rad * 1.45) {
        if (uPolicyNonViolent > 0.5) {
          float ring = 1.0 - smoothstep(0.0, rad * 0.32, abs(d - rad * 0.72));
          float core = (1.0 - smoothstep(0.0, rad * 0.35, d)) * 0.45;
          lit = mix(lit, uDecalColors[i] * 1.25, clamp(ring + core, 0.0, 0.92));
        } else {
          float charCore = 1.0 - smoothstep(0.0, rad * 0.72, d);
          float emberRing = 1.0 - smoothstep(0.0, rad * 0.28, abs(d - rad * 0.78));
          lit = mix(lit, vec3(0.06, 0.03, 0.03), charCore * 0.86);
          lit += uDecalColors[i] * emberRing * 1.25;
        }
      }
    }
  }

  // Emerald All-Clear scan-wave salute plane.
  if (uScanWaveY > -1.9 && uScanWaveY < 1.9) {
    float band = exp(-pow((vWorldPos.y - uScanWaveY) * 9.0, 2.0));
    lit += vec3(0.15, 0.96, 0.62) * band * 1.2;
  }

  // Clean front-only Fresnel glass shell translucency (zero horizontal self-overlap striping).
  float glassRim = pow(1.0 - NdotV, 2.4);
  float outAlpha = uAlpha < 0.99
    ? clamp(uAlpha * 0.52 + glassRim * (uAlpha < 0.10 ? 0.24 : 0.48), 0.02, 0.68)
    : 1.0;
  lit = pow(clamp(lit, 0.0, 1.40), vec3(0.94));
  fragColor = vec4(lit, outAlpha);
}
"""

_GEOMETRY_AND_RENDERER_JS = """\
function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}

function lerp(a, b, t) {
  return a + (b - a) * t;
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

// ---------- Deterministic 3D Gyral/Sulcal Procedural Noise ----------
function hash3(ix, iy, iz) {
  let n = (ix * 15731 + iy * 789221 + iz * 1376312589) | 0;
  n = (n << 13) ^ n;
  return 1.0 - (((n * (n * n * 15731 + 789221) + 1376312589) & 0x7fffffff) / 1073741824.0);
}

function smooth3(x, y, z) {
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const iz = Math.floor(z);
  const fx = x - ix;
  const fy = y - iy;
  const fz = z - iz;
  const ux = fx * fx * (3 - 2 * fx);
  const uy = fy * fy * (3 - 2 * fy);
  const uz = fz * fz * (3 - 2 * fz);
  const c000 = hash3(ix, iy, iz);
  const c100 = hash3(ix + 1, iy, iz);
  const c010 = hash3(ix, iy + 1, iz);
  const c110 = hash3(ix + 1, iy + 1, iz);
  const c001 = hash3(ix, iy, iz + 1);
  const c101 = hash3(ix + 1, iy, iz + 1);
  const c011 = hash3(ix, iy + 1, iz + 1);
  const c111 = hash3(ix + 1, iy + 1, iz + 1);
  const x00 = lerp(c000, c100, ux);
  const x10 = lerp(c010, c110, ux);
  const x01 = lerp(c001, c101, ux);
  const x11 = lerp(c011, c111, ux);
  return lerp(lerp(x00, x10, uy), lerp(x01, x11, uy), uz);
}

function gyralRidgeField(x, y, z) {
  const wx = x * 3.3 + 0.56 * smooth3(x * 2.1 + 3.1, y * 2.1 - 1.7, z * 2.1 + 0.8);
  const wy = y * 3.3 + 0.56 * smooth3(x * 2.1 - 4.3, y * 2.1 + 2.5, z * 2.1 - 1.9);
  const wz = z * 3.3 + 0.56 * smooth3(x * 2.1 + 1.4, y * 2.1 + 3.8, z * 2.1 + 5.2);
  const r1 = 1.0 - Math.abs(smooth3(wx * 1.40, wy * 1.40, wz * 1.40));
  const r2 = 1.0 - Math.abs(smooth3(wx * 2.75 + 7.1, wy * 2.75 - 3.3, wz * 2.75 + 2.4));
  const r3 = 1.0 - Math.abs(smooth3(wx * 5.20 - 2.1, wy * 5.20 + 6.7, wz * 5.20 - 4.8));
  const raw = clamp(r1 * 0.58 + r2 * 0.28 + r3 * 0.14, 0, 1);
  const crown = Math.pow(raw, 1.32);
  const valley = clamp((raw - 0.26) / 0.74, 0, 1);
  return clamp(crown * 0.62 + valley * 0.38, 0.02, 1.0);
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

// ---------- Minimal 4x4 Matrix & 3D Camera Math ----------
function mat4Identity() {
  return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
}

function mat4Mul(a, b) {
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col += 1) {
    const b0 = b[col * 4];
    const b1 = b[col * 4 + 1];
    const b2 = b[col * 4 + 2];
    const b3 = b[col * 4 + 3];
    out[col * 4] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3;
    out[col * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3;
    out[col * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3;
    out[col * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3;
  }
  return out;
}

function mat4Perspective(fovRad, aspect, near, far) {
  const f = 1.0 / Math.tan(fovRad * 0.5);
  const nf = 1.0 / (near - far);
  const out = new Float32Array(16);
  out[0] = f / Math.max(0.1, aspect);
  out[5] = f;
  out[10] = (far + near) * nf;
  out[11] = -1;
  out[14] = 2 * far * near * nf;
  return out;
}

function mat4Translate(tx, ty, tz) {
  const m = mat4Identity();
  m[12] = tx;
  m[13] = ty;
  m[14] = tz;
  return m;
}

function mat4RotateX(rad) {
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  return new Float32Array([1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]);
}

function mat4RotateY(rad) {
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  return new Float32Array([c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]);
}

function buildCameraMatrices(cam, width, height, targetMode = "surface_68") {
  const aspect = Math.max(0.25, width / Math.max(1, height));
  const fovDeg = 38;
  const proj = mat4Perspective((fovDeg * Math.PI) / 180, aspect, 0.1, 30.0);
  const tanHalfFov = Math.tan((fovDeg * Math.PI) / 360);
  const isOrbitMode = targetMode === "preproc_drones" || targetMode === "generic_multi";
  const minHalfW = isOrbitMode ? 1.82 : 1.44;
  const minHalfH = isOrbitMode ? 1.32 : 1.18;
  const distForW = minHalfW / (tanHalfFov * Math.max(0.52, aspect));
  const distForH = minHalfH / tanHalfFov;
  const baseDist = clamp(Math.max(3.6, distForW, distForH), 3.6, isOrbitMode ? 7.6 : 6.2);
  const dist = baseDist / clamp(cam.zoom, 0.72, 2.65);
  const trans = mat4Translate(cam.panX || 0, cam.panY || 0, -dist);
  const rx = mat4RotateX(cam.pitch);
  const ry = mat4RotateY(cam.yaw);
  const modelView = mat4Mul(trans, mat4Mul(rx, ry));
  const mvp = mat4Mul(proj, modelView);
  const rotMat = mat4Mul(rx, ry);
  const normalMat3 = new Float32Array([
    rotMat[0], rotMat[1], rotMat[2],
    rotMat[4], rotMat[5], rotMat[6],
    rotMat[8], rotMat[9], rotMat[10],
  ]);
  return { proj, modelView, mvp, rotMat, normalMat3, dist };
}

function projectPoint3D(pos, mats, width, height) {
  const m = mats.mvp;
  const mv = mats.modelView;
  const x = pos[0];
  const y = pos[1];
  const z = pos[2];
  const cx = m[0] * x + m[4] * y + m[8] * z + m[12];
  const cy = m[1] * x + m[5] * y + m[9] * z + m[13];
  const cw = m[3] * x + m[7] * y + m[11] * z + m[15];
  const vx = mv[0] * x + mv[4] * y + mv[8] * z + mv[12];
  const vy = mv[1] * x + mv[5] * y + mv[9] * z + mv[13];
  const vz = mv[2] * x + mv[6] * y + mv[10] * z + mv[14];
  const invW = Math.abs(cw) > 1e-5 ? 1.0 / cw : 1.0;
  return {
    sx: (cx * invW * 0.5 + 0.5) * width,
    sy: (0.5 - cy * invW * 0.5) * height,
    ndcZ: vz,
    depth: -vz,
    scalePx: (height * 0.62) / Math.max(0.4, -vz),
    viewPos: [vx, vy, vz],
  };
}

function rotateNormal3D(norm, rotMat) {
  return [
    rotMat[0] * norm[0] + rotMat[4] * norm[1] + rotMat[8] * norm[2],
    rotMat[1] * norm[0] + rotMat[5] * norm[1] + rotMat[9] * norm[2],
    rotMat[2] * norm[0] + rotMat[6] * norm[1] + rotMat[10] * norm[2],
  ];
}

// ---------- Bilateral 34-Centroid Voronoi Parcel Metric (1:1 Shader & Picking Match) ----------
function buildParcelVoronoiTable(targets, targetMode) {
  const centersFlat = new Float32Array(34 * 3);
  const metaFlat = new Float32Array(34 * 4);
  if (targetMode !== "surface_68" || !Array.isArray(targets) || !targets.length) {
    return { entries: [], centersFlat, metaFlat, count: 0 };
  }
  const byBase = new Map();
  const entries = [];
  for (let i = 0; i < targets.length; i += 1) {
    const t = targets[i];
    const tid = String(t.target_id || "");
    const hemi = t.hemisphere || (tid.startsWith("L ") ? "L" : tid.startsWith("R ") ? "R" : "L");
    const base = tid.length > 2 && tid[1] === " " ? tid.slice(2) : tid;
    let rec = byBase.get(base);
    if (!rec) {
      if (entries.length >= 34) continue;
      const tp = t.pos || [0.55, 0.1, 0.0];
      const rgb = hexToRgb01(t.color || "#5ea8ff");
      rec = {
        slot: entries.length,
        base,
        center: [Math.abs(tp[0]), tp[1], tp[2]],
        rgb,
        isMedial: (t.wall || "lateral") === "medial" ? 1.0 : 0.0,
        lhTargetIdx: -1,
        rhTargetIdx: -1,
      };
      byBase.set(base, rec);
      entries.push(rec);
    }
    if (hemi === "L") rec.lhTargetIdx = i;
    else if (hemi === "R") rec.rhTargetIdx = i;
  }
  for (let i = 0; i < entries.length; i += 1) {
    const e = entries[i];
    centersFlat[i * 3] = e.center[0];
    centersFlat[i * 3 + 1] = e.center[1];
    centersFlat[i * 3 + 2] = e.center[2];
    metaFlat[i * 4] = e.rgb[0];
    metaFlat[i * 4 + 1] = e.rgb[1];
    metaFlat[i * 4 + 2] = e.rgb[2];
    metaFlat[i * 4 + 3] = e.isMedial;
  }
  return { entries, centersFlat, metaFlat, count: entries.length };
}

function evaluateCorticalVoronoi(pos, medialVal, parcelTable) {
  if (!parcelTable || !parcelTable.count) {
    return { slot: 0, targetIdx: 0, color: [0.95, 0.78, 0.72], center: pos };
  }
  const cx = Math.abs(pos[0]);
  const cy = pos[1];
  const cz = pos[2];
  const isLeft = pos[0] < 0;
  let bestSlot = 0;
  let bestD = 1e9;
  for (let i = 0; i < parcelTable.count; i += 1) {
    const e = parcelTable.entries[i];
    const dx = cx - e.center[0];
    const dy = cy - e.center[1];
    const dz = cz - e.center[2];
    const wallDiff = Math.abs(medialVal - e.isMedial);
    const d = Math.sqrt(dx * dx + dy * dy + dz * dz + wallDiff * 0.95);
    if (d < bestD) {
      bestD = d;
      bestSlot = i;
    }
  }
  const hit = parcelTable.entries[bestSlot];
  const targetIdx = isLeft
    ? (hit.lhTargetIdx >= 0 ? hit.lhTargetIdx : Math.max(0, hit.rhTargetIdx))
    : (hit.rhTargetIdx >= 0 ? hit.rhTargetIdx : Math.max(0, hit.lhTargetIdx));
  const signedCenter = [isLeft ? -hit.center[0] : hit.center[0], hit.center[1], hit.center[2]];
  return { slot: bestSlot, targetIdx, color: hit.rgb, center: signedCenter };
}

// ---------- Procedural 3D Anatomical Geometry Builders ----------
function smoothMaxFillet(a, b, k) {
  const h = clamp(0.5 + (0.5 * (b - a)) / k, 0, 1);
  return lerp(a, b, h) + k * h * (1.0 - h);
}

function deformCorticalPoint(sx, sy, sz, sideSign) {
  // Sculpt unmistakably human cerebral hemisphere: deep Sylvian fissure notch, prominent
  // forward-inferior temporal pole, tentorial arch for cerebellum, central & STS sulci,
  // and a C2-smooth interhemispheric medial wall with organic anterior/posterior pole fillets.
  const lateralSide = sx * sideSign;
  let y = sy * 0.78;
  let z = sz * 1.18;

  // Unified C2-smooth medial plane fillet across lateralSide = 0 eliminates sharp anterior/posterior
  // corners in Inferior & Superior silhouettes while keeping the mid-medial wall flat along the fissure.
  const poleFactor = Math.pow(Math.abs(sz), 2.2);
  const rawOvoid = 0.27 + lateralSide * 0.51;
  const xWall = 0.052 + 0.048 * poleFactor;
  const filletRad = lerp(0.18, 0.34, poleFactor);
  let xAbs = smoothMaxFillet(rawOvoid, xWall, filletRad);

  if (lateralSide < 0) {
    // Organic anterior/posterior medial corner recess (m^2 preserves C1 horizontal tangent at poles).
    const medialDepth = -lateralSide;
    z -= sz * (0.12 * poleFactor) * (medialDepth * medialDepth);
    // Medial hilum (corpus callosum / brainstem notch), smoothly tapered into lateralSide = 0.
    const hilumFade = clamp(medialDepth / 0.25, 0, 1);
    const hilum = Math.exp(-((y + 0.08) * (y + 0.08) * 9.0 + (z - 0.04) * (z - 0.04) * 5.0));
    xAbs += hilum * hilumFade * 0.072;
  }

  let x = sideSign * xAbs;

  // Frontal pole curvature + orbital floor flattening (preserving midline clearance).
  if (z > 0.22) {
    const frontT = clamp((z - 0.22) / 0.96, 0, 1);
    const localW = Math.max(0, x * sideSign - 0.052);
    x = sideSign * (0.052 + localW * (1.0 - 0.14 * frontT * frontT));
    if (y < -0.18) y = lerp(y, -0.18, 0.42 * frontT);
  }

  // Occipital pole taper + generous tentorial arch carving space for cerebellum underneath.
  if (z < -0.22) {
    const occT = clamp((-z - 0.22) / 0.96, 0, 1);
    const localW = Math.max(0, x * sideSign - 0.052);
    x = sideSign * (0.052 + localW * (1.0 - 0.22 * occT * occT));
    if (y < -0.12) y += 0.30 * occT * clamp((-y - 0.12) / 0.62, 0, 1);
  }

  // Prominent temporal lobe overhang + forward-protruding temporal pole beneath Sylvian fissure.
  const tempMask =
    clamp((lateralSide - 0.10) / 0.60, 0, 1) *
    Math.exp(-Math.pow((y + 0.30) / 0.30, 2)) *
    Math.exp(-Math.pow((z - 0.02) / 0.56, 2));
  const tempPoleMask =
    clamp((lateralSide - 0.14) / 0.56, 0, 1) *
    Math.exp(-Math.pow((y + 0.32) / 0.22, 2)) *
    Math.exp(-Math.pow((z - 0.44) / 0.24, 2));
  x += sideSign * (tempMask * 0.22 + tempPoleMask * 0.12);
  y -= tempMask * 0.13 + tempPoleMask * 0.08;
  z += tempMask * 0.12 + tempPoleMask * 0.17;

  // Deep lateral Sylvian fissure (lateral sulcus) notch separating frontal/parietal operculum & temporal lobe.
  const sylvianY = -0.14 + clamp(-z * 0.40, -0.24, 0.28);
  const sylvianMask =
    clamp((lateralSide - 0.18) / 0.52, 0, 1) *
    Math.exp(-Math.pow((y - sylvianY) / 0.085, 2)) *
    clamp((z + 0.52) / 0.38, 0, 1) *
    clamp((0.64 - z) / 0.30, 0, 1);

  // Central sulcus (Rolando) oblique groove separating frontal & parietal lobes.
  const centralZ = -0.06 - y * 0.22;
  const centralMask =
    clamp((y + 0.05) / 0.55, 0, 1) *
    clamp((lateralSide + 0.12) / 0.6, 0, 1) *
    Math.exp(-Math.pow((z - centralZ) / 0.062, 2));

  // Superior temporal sulcus running parallel beneath Sylvian fissure.
  const stsY = sylvianY - 0.22;
  const stsMask =
    clamp((lateralSide - 0.26) / 0.55, 0, 1) *
    Math.exp(-Math.pow((y - stsY) / 0.062, 2)) *
    clamp((z + 0.55) / 0.35, 0, 1) *
    clamp((0.46 - z) / 0.35, 0, 1);

  // Medial parieto-occipital & calcarine sulci.
  const medialMask = clamp((-lateralSide - 0.10) / 0.45, 0, 1);
  const calcarineMask =
    medialMask *
    Math.exp(-Math.pow((y + 0.06 - (z + 0.72) * 0.24) / 0.06, 2)) *
    clamp((-z - 0.32) / 0.3, 0, 1);

  const gyrus = gyralRidgeField(x * 1.18, y * 1.18, z * 1.18);
  const sulcusCarve = sylvianMask * 0.132 + centralMask * 0.056 + stsMask * 0.048 + calcarineMask * 0.048;
  const medialScale = lerp(0.48, 1.0, clamp((lateralSide + 0.18) / 0.36, 0, 1));
  const disp = ((gyrus - 0.44) * 0.072 - sulcusCarve) * medialScale;

  x += sx * disp;
  // Strictly preserve hemisphere sign across medial fissure so vLocalPos.x always identifies L/R cleanly.
  if (x * sideSign < 0.032) {
    x = sideSign * 0.032;
  }
  y += sy * disp + 0.05;
  z += sz * disp;

  const curv = clamp(gyrus - sulcusCarve * 5.2, 0.02, 1.0);
  const isMedial = lateralSide < -0.14;
  return { pos: [x, y, z], curv, isMedial, medialVal: isMedial ? 1.0 : 0.0 };
}

function buildHemisphereGeometry(sideSign, targets, targetMode, rings = 48, segs = 64, prebuiltTable = null) {
  const parcelTable = prebuiltTable || buildParcelVoronoiTable(targets, targetMode);
  const verts = [];
  const basePos = [];
  const curvs = [];
  const isMedials = [];
  const medialVals = [];
  const parcelIds = [];
  const colors = [];
  const normals = [];
  const centroids = [];
  const indices = [];

  for (let r = 0; r <= rings; r += 1) {
    const phi = (r / rings) * Math.PI;
    const sinPhi = Math.sin(phi);
    const cosPhi = Math.cos(phi);
    for (let s = 0; s <= segs; s += 1) {
      const theta = (s / segs) * Math.PI * 2;
      const sx = sinPhi * Math.cos(theta);
      const sy = cosPhi;
      const sz = sinPhi * Math.sin(theta);
      const deformed = deformCorticalPoint(sx, sy, sz, sideSign);
      const assigned = evaluateCorticalVoronoi(deformed.pos, deformed.medialVal, parcelTable);
      basePos.push(deformed.pos);
      curvs.push(deformed.curv);
      isMedials.push(Boolean(deformed.isMedial));
      medialVals.push(deformed.medialVal);
      parcelIds.push(assigned.targetIdx);
      colors.push(assigned.color);
      normals.push([0, 0, 0]);
      centroids.push(assigned.center);
    }
  }

  const rowStride = segs + 1;
  // Outward counter-clockwise (CCW) triangle winding so face normals strictly face outward.
  for (let r = 0; r < rings; r += 1) {
    for (let s = 0; s < segs; s += 1) {
      const i0 = r * rowStride + s;
      const i1 = i0 + 1;
      const i2 = i0 + rowStride;
      const i3 = i2 + 1;
      indices.push(i0, i1, i2, i1, i3, i2);
    }
  }

  // Accumulate smooth outward area-weighted vertex normals from CCW triangles.
  for (let t = 0; t < indices.length; t += 3) {
    const a = basePos[indices[t]];
    const b = basePos[indices[t + 1]];
    const c = basePos[indices[t + 2]];
    const abx = b[0] - a[0];
    const aby = b[1] - a[1];
    const abz = b[2] - a[2];
    const acx = c[0] - a[0];
    const acy = c[1] - a[1];
    const acz = c[2] - a[2];
    const nx = aby * acz - abz * acy;
    const ny = abz * acx - abx * acz;
    const nz = abx * acy - aby * acx;
    for (let k = 0; k < 3; k += 1) {
      const vn = normals[indices[t + k]];
      vn[0] += nx;
      vn[1] += ny;
      vn[2] += nz;
    }
  }

  // Weld seam normals across theta=0 / theta=2pi and average poles for seamless shading.
  for (let r = 0; r <= rings; r += 1) {
    const aIdx = r * rowStride;
    const bIdx = aIdx + segs;
    const na = normals[aIdx];
    const nb = normals[bIdx];
    const sx = na[0] + nb[0];
    const sy = na[1] + nb[1];
    const sz = na[2] + nb[2];
    na[0] = nb[0] = sx;
    na[1] = nb[1] = sy;
    na[2] = nb[2] = sz;
  }
  for (const poleRow of [0, rings]) {
    let px = 0;
    let py = 0;
    let pz = 0;
    for (let s = 0; s < segs; s += 1) {
      const vn = normals[poleRow * rowStride + s];
      px += vn[0];
      py += vn[1];
      pz += vn[2];
    }
    for (let s = 0; s <= segs; s += 1) {
      const vn = normals[poleRow * rowStride + s];
      vn[0] = px;
      vn[1] = py;
      vn[2] = pz;
    }
  }

  const centerX = sideSign * 0.36;
  const centerY = 0.05;
  const centerZ = 0.0;
  const hemiVal = sideSign < 0 ? -1.0 : 1.0;
  const pickSamples = [];
  const sampleStep = basePos.length > 2600 ? 2 : 1;
  for (let i = 0; i < basePos.length; i += 1) {
    const p = basePos[i];
    const n = normals[i];
    const nl = Math.hypot(n[0], n[1], n[2]);
    let nx;
    let ny;
    let nz;
    if (nl < 1e-6) {
      const rx = p[0] - centerX;
      const ry = p[1] - centerY;
      const rz = p[2] - centerZ;
      const rl = Math.hypot(rx, ry, rz) || 1.0;
      nx = rx / rl;
      ny = ry / rl;
      nz = rz / rl;
    } else {
      nx = n[0] / nl;
      ny = n[1] / nl;
      nz = n[2] / nl;
    }
    const col = colors[i];
    const cen = centroids[i];
    // Vertex layout (16 floats): pos(3), norm(3), color(3), curv(1), parcelIdx(1), hemi(1), centroid(3), medialVal(1)
    verts.push(
      p[0],
      p[1],
      p[2],
      nx,
      ny,
      nz,
      col[0],
      col[1],
      col[2],
      curvs[i],
      parcelIds[i],
      hemiVal,
      cen[0],
      cen[1],
      cen[2],
      medialVals[i]
    );
    if (i % sampleStep === 0) {
      pickSamples.push({
        pos: p,
        norm: [nx, ny, nz],
        parcelIdx: parcelIds[i],
        hemi: sideSign < 0 ? "lh" : "rh",
        isMedial: isMedials[i],
        medialVal: medialVals[i],
      });
    }
  }

  return {
    vertices: new Float32Array(verts),
    indices: new Uint16Array(indices),
    pickSamples,
    center: [centerX, centerY, centerZ],
    parcelTable,
  };
}

function buildEllipsoidGeometry(pos, radii, shape, colorHex, parcelIdx, hemiVal, rings = 14, segs = 18) {
  const col = hexToRgb01(colorHex);
  const verts = [];
  const indices = [];
  const basePos = [];
  const analyticNormals = [];
  const accumNormals = [];

  for (let r = 0; r <= rings; r += 1) {
    const phi = (r / rings) * Math.PI;
    const sinPhi = Math.sin(phi);
    const cosPhi = Math.cos(phi);
    for (let s = 0; s <= segs; s += 1) {
      const theta = (s / segs) * Math.PI * 2;
      let lx = sinPhi * Math.cos(theta);
      let ly = cosPhi;
      let lz = sinPhi * Math.sin(theta);

      if (shape === "arch") {
        ly += Math.cos(lz * 1.45) * 0.42 - 0.16;
      } else if (shape === "seahorse") {
        ly -= Math.sin(lz * 1.7) * 0.35;
        lx += Math.cos(lz * 1.6) * 0.18 * (hemiVal || 1);
      } else if (shape === "stem") {
        const pons = Math.exp(-Math.pow((ly - 0.22) / 0.32, 2)) * 0.38;
        lz += pons;
        lx *= 1.0 + pons * 0.45 - clamp(-ly, 0, 1) * 0.34;
      } else if (shape === "cerebellum") {
        const folia = Math.sin(ly * 18.0 + lz * 6.0) * 0.055;
        lx *= 1.0 + folia;
        lz *= 1.0 + folia;
      }

      const wx = pos[0] + lx * radii[0];
      const wy = pos[1] + ly * radii[1];
      const wz = pos[2] + lz * radii[2];
      basePos.push([wx, wy, wz]);
      analyticNormals.push([lx / Math.max(0.02, radii[0]), ly / Math.max(0.02, radii[1]), lz / Math.max(0.02, radii[2])]);
      accumNormals.push([0, 0, 0]);
    }
  }

  const stride = segs + 1;
  // Outward counter-clockwise (CCW) winding matching outward normals.
  for (let r = 0; r < rings; r += 1) {
    for (let s = 0; s < segs; s += 1) {
      const i0 = r * stride + s;
      const i1 = i0 + 1;
      const i2 = i0 + stride;
      const i3 = i2 + 1;
      indices.push(i0, i1, i2, i1, i3, i2);
    }
  }

  for (let t = 0; t < indices.length; t += 3) {
    const a = basePos[indices[t]];
    const b = basePos[indices[t + 1]];
    const c = basePos[indices[t + 2]];
    const abx = b[0] - a[0];
    const aby = b[1] - a[1];
    const abz = b[2] - a[2];
    const acx = c[0] - a[0];
    const acy = c[1] - a[1];
    const acz = c[2] - a[2];
    const nx = aby * acz - abz * acy;
    const ny = abz * acx - abx * acz;
    const nz = abx * acy - aby * acx;
    for (let k = 0; k < 3; k += 1) {
      const vn = accumNormals[indices[t + k]];
      vn[0] += nx;
      vn[1] += ny;
      vn[2] += nz;
    }
  }

  for (let r = 0; r <= rings; r += 1) {
    const aIdx = r * stride;
    const bIdx = aIdx + segs;
    const na = accumNormals[aIdx];
    const nb = accumNormals[bIdx];
    const sx = na[0] + nb[0];
    const sy = na[1] + nb[1];
    const sz = na[2] + nb[2];
    na[0] = nb[0] = sx;
    na[1] = nb[1] = sy;
    na[2] = nb[2] = sz;
  }

  for (let i = 0; i < basePos.length; i += 1) {
    const p = basePos[i];
    const fn = accumNormals[i];
    const fl = Math.hypot(fn[0], fn[1], fn[2]);
    const useN = fl > 1e-6 ? fn : analyticNormals[i];
    const nl = Math.hypot(useN[0], useN[1], useN[2]) || 1.0;
    verts.push(
      p[0],
      p[1],
      p[2],
      useN[0] / nl,
      useN[1] / nl,
      useN[2] / nl,
      col[0],
      col[1],
      col[2],
      0.85,
      parcelIdx,
      hemiVal,
      pos[0],
      pos[1],
      pos[2],
      0.0
    );
  }
  return { vertices: new Float32Array(verts), indices: new Uint16Array(indices), center: pos };
}

function mergeGeometries(list) {
  let totalVerts = 0;
  let totalIndices = 0;
  for (const g of list) {
    totalVerts += g.vertices.length;
    totalIndices += g.indices.length;
  }
  const vertices = new Float32Array(totalVerts);
  const indices = new Uint16Array(totalIndices);
  let vOff = 0;
  let iOff = 0;
  let vBase = 0;
  for (const g of list) {
    vertices.set(g.vertices, vOff);
    for (let k = 0; k < g.indices.length; k += 1) {
      indices[iOff + k] = g.indices[k] + vBase;
    }
    vBase += g.vertices.length / 16;
    vOff += g.vertices.length;
    iOff += g.indices.length;
  }
  return { vertices, indices };
}

function buildCerebellumBrainstemParts() {
  // Anatomical cerebellum lobes + vermis + brainstem (pons/medulla) seated cleanly beneath hemispheres.
  const lhCereb = buildEllipsoidGeometry([-0.29, -0.49, -0.56], [0.27, 0.20, 0.24], "cerebellum", "#d9a99d", 0, -1, 16, 22);
  const rhCereb = buildEllipsoidGeometry([0.29, -0.49, -0.56], [0.27, 0.20, 0.24], "cerebellum", "#d9a99d", 0, 1, 16, 22);
  const vermis = buildEllipsoidGeometry([0.0, -0.48, -0.60], [0.11, 0.17, 0.20], "cerebellum", "#d4a397", 0, 0, 12, 16);
  const stem = buildEllipsoidGeometry([0.0, -0.54, -0.22], [0.14, 0.34, 0.15], "stem", "#e4d5cd", 0, 0, 16, 20);
  return {
    lhPart: mergeGeometries([lhCereb]),
    rhPart: mergeGeometries([rhCereb]),
    midPart: mergeGeometries([vermis, stem]),
  };
}

// ---------- WebGL2 PBR Renderer Wrapper ----------
function createWebGLBrainRenderer(canvas) {
  let gl = null;
  try {
    gl = canvas.getContext("webgl2", {
      alpha: true,
      antialias: true,
      depth: true,
      powerPreference: "high-performance",
      preserveDrawingBuffer: true,
    });
  } catch (_err) {
    gl = null;
  }
  if (!gl) return null;

  function compile(type, src) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  const vs = compile(gl.VERTEX_SHADER, VERT_SHADER_SRC);
  const fs = compile(gl.FRAGMENT_SHADER, FRAG_SHADER_SRC);
  if (!vs || !fs) {
    if (vs) gl.deleteShader(vs);
    if (fs) gl.deleteShader(fs);
    return null;
  }
  const prog = gl.createProgram();
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    gl.deleteProgram(prog);
    return null;
  }

  const loc = {
    uMvp: gl.getUniformLocation(prog, "uMvp"),
    uModelView: gl.getUniformLocation(prog, "uModelView"),
    uNormalMat: gl.getUniformLocation(prog, "uNormalMat"),
    uTime: gl.getUniformLocation(prog, "uTime"),
    uShatter: gl.getUniformLocation(prog, "uShatter"),
    uRipples: gl.getUniformLocation(prog, "uRipples"),
    uAlpha: gl.getUniformLocation(prog, "uAlpha"),
    uIsNucleus: gl.getUniformLocation(prog, "uIsNucleus"),
    uIsBrainstem: gl.getUniformLocation(prog, "uIsBrainstem"),
    uUseParcelStates: gl.getUniformLocation(prog, "uUseParcelStates"),
    uUseVoronoi: gl.getUniformLocation(prog, "uUseVoronoi"),
    uParcelCount: gl.getUniformLocation(prog, "uParcelCount"),
    uParcelCenters: gl.getUniformLocation(prog, "uParcelCenters"),
    uParcelMeta: gl.getUniformLocation(prog, "uParcelMeta"),
    uParcelStates: gl.getUniformLocation(prog, "uParcelStates"),
    uAtlasTint: gl.getUniformLocation(prog, "uAtlasTint"),
    uPolicyNonViolent: gl.getUniformLocation(prog, "uPolicyNonViolent"),
    uScanWaveY: gl.getUniformLocation(prog, "uScanWaveY"),
    uDomeColor: gl.getUniformLocation(prog, "uDomeColor"),
    uDecals: gl.getUniformLocation(prog, "uDecals"),
    uDecalColors: gl.getUniformLocation(prog, "uDecalColors"),
    uMuzzlePos: gl.getUniformLocation(prog, "uMuzzlePos"),
    uMuzzleIntensity: gl.getUniformLocation(prog, "uMuzzleIntensity"),
  };

  function uploadMesh(geom) {
    const vao = gl.createVertexArray();
    const vbo = gl.createBuffer();
    const ebo = gl.createBuffer();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, geom.vertices, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ebo);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, geom.indices, gl.STATIC_DRAW);
    const stride = 16 * 4;
    const attrs = [
      [0, 3, 0],
      [1, 3, 12],
      [2, 3, 24],
      [3, 1, 36],
      [4, 1, 40],
      [5, 1, 44],
      [6, 3, 48],
      [7, 1, 60],
    ];
    for (const [idx, size, offset] of attrs) {
      gl.enableVertexAttribArray(idx);
      gl.vertexAttribPointer(idx, size, gl.FLOAT, false, stride, offset);
    }
    gl.bindVertexArray(null);
    return { vao, vbo, ebo, count: geom.indices.length, pickSamples: geom.pickSamples || [] };
  }

  function freeMesh(mesh) {
    if (!mesh || !gl) return;
    gl.deleteVertexArray(mesh.vao);
    gl.deleteBuffer(mesh.vbo);
    gl.deleteBuffer(mesh.ebo);
  }

  let lhMesh = null;
  let rhMesh = null;
  let nucleiMesh = null;
  const bustParts = buildCerebellumBrainstemParts();
  let lhCerebMesh = uploadMesh(bustParts.lhPart);
  let rhCerebMesh = uploadMesh(bustParts.rhPart);
  let midBustMesh = uploadMesh(bustParts.midPart);
  let parcelTable = buildParcelVoronoiTable([], "single_core");
  let disposed = false;

  function rebuildMeshes(targets, targetMode) {
    freeMesh(lhMesh);
    freeMesh(rhMesh);
    freeMesh(nucleiMesh);
    parcelTable = buildParcelVoronoiTable(targets, targetMode);
    lhMesh = uploadMesh(buildHemisphereGeometry(-1, targets, targetMode, 48, 64, parcelTable));
    rhMesh = uploadMesh(buildHemisphereGeometry(1, targets, targetMode, 48, 64, parcelTable));
    if (targetMode === "volume_21" && targets.length > 0) {
      const geoms = targets.map((t, i) =>
        buildEllipsoidGeometry(
          t.pos || [0, 0, 0],
          t.radii || [0.1, 0.1, 0.1],
          t.shape || "oval",
          t.color || "#38bdf8",
          i,
          t.hemisphere === "L" ? -1 : t.hemisphere === "R" ? 1 : 0
        )
      );
      nucleiMesh = uploadMesh(mergeGeometries(geoms));
    } else {
      nucleiMesh = null;
    }
    return { lhSamples: lhMesh.pickSamples, rhSamples: rhMesh.pickSamples, parcelTable };
  }

  function render(state, mats, width, height) {
    if (disposed || !gl || gl.isContextLost()) return false;
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    gl.viewport(0, 0, width, height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.CULL_FACE);
    gl.cullFace(gl.BACK);
    gl.frontFace(gl.CCW);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(prog);

    gl.uniformMatrix4fv(loc.uMvp, false, mats.mvp);
    gl.uniformMatrix4fv(loc.uModelView, false, mats.modelView);
    gl.uniformMatrix3fv(loc.uNormalMat, false, mats.normalMat3);
    gl.uniform1f(loc.uTime, state.timeSec);
    gl.uniform1f(loc.uShatter, state.shatter);
    gl.uniform1f(loc.uPolicyNonViolent, state.policy === "non_violent" ? 1.0 : 0.0);
    gl.uniform1f(loc.uScanWaveY, state.scanWaveY);
    gl.uniform3fv(loc.uDomeColor, state.domeColor);
    gl.uniform1i(loc.uParcelCount, parcelTable.count);
    gl.uniform3fv(loc.uParcelCenters, parcelTable.centersFlat);
    gl.uniform4fv(loc.uParcelMeta, parcelTable.metaFlat);
    gl.uniform4fv(loc.uParcelStates, state.parcelStates);
    gl.uniform4fv(loc.uRipples, state.rippleFlat);
    gl.uniform4fv(loc.uDecals, state.decalFlat);
    gl.uniform3fv(loc.uDecalColors, state.decalColorFlat);
    gl.uniform3fv(loc.uMuzzlePos, [0.55, -0.45, -1.2]);
    gl.uniform1f(loc.uMuzzleIntensity, state.muzzleFlash);

    const drawMesh = (mesh) => {
      if (!mesh) return;
      gl.bindVertexArray(mesh.vao);
      gl.drawElements(gl.TRIANGLES, mesh.count, gl.UNSIGNED_SHORT, 0);
    };

    const showLH = state.hemiMode !== "rh";
    const showRH = state.hemiMode !== "lh";

    if (state.targetMode === "volume_21") {
      // Pass 1: Solid glowing 21 subcortical/cerebellar/brainstem nuclei.
      if (nucleiMesh) {
        gl.depthMask(true);
        gl.uniform1f(loc.uAlpha, 1.0);
        gl.uniform1f(loc.uIsNucleus, 1.0);
        gl.uniform1f(loc.uIsBrainstem, 0.0);
        gl.uniform1f(loc.uUseParcelStates, 1.0);
        gl.uniform1f(loc.uUseVoronoi, 0.0);
        gl.uniform1f(loc.uAtlasTint, 0.85);
        drawMesh(nucleiMesh);
      }
      // Pass 2: Translucent front-only Fresnel glass cortex shell.
      gl.depthMask(false);
      const glassAlpha = state.xrayActive ? 0.05 : 0.16;
      gl.uniform1f(loc.uAlpha, glassAlpha);
      gl.uniform1f(loc.uIsNucleus, 0.0);
      gl.uniform1f(loc.uIsBrainstem, 0.0);
      gl.uniform1f(loc.uUseParcelStates, 0.0);
      gl.uniform1f(loc.uUseVoronoi, 0.0);
      gl.uniform1f(loc.uAtlasTint, 0.06);
      if (showLH) drawMesh(lhMesh);
      if (showRH) drawMesh(rhMesh);
      gl.depthMask(true);
    } else if (state.targetMode === "preproc_drones") {
      // Translucent T1w brain bust + subtle cerebellum/brainstem surrounded by 6 orbiting artifact drones.
      gl.depthMask(true);
      gl.uniform1f(loc.uAlpha, 0.72);
      gl.uniform1f(loc.uIsNucleus, 0.0);
      gl.uniform1f(loc.uIsBrainstem, 1.0);
      gl.uniform1f(loc.uUseParcelStates, 0.0);
      gl.uniform1f(loc.uUseVoronoi, 0.0);
      gl.uniform1f(loc.uAtlasTint, 0.0);
      if (showLH) drawMesh(lhCerebMesh);
      if (showRH) drawMesh(rhCerebMesh);
      drawMesh(midBustMesh);

      gl.uniform1f(loc.uAlpha, 0.82);
      gl.uniform1f(loc.uIsBrainstem, 0.0);
      gl.uniform1f(loc.uAtlasTint, 0.08);
      if (showLH) drawMesh(lhMesh);
      if (showRH) drawMesh(rhMesh);
    } else {
      // Solid photorealistic folded cortex + anatomical cerebellum & brainstem bust (surface_68, single_core, generic_multi).
      gl.depthMask(true);
      gl.uniform1f(loc.uAlpha, 1.0);
      gl.uniform1f(loc.uIsNucleus, 0.0);
      gl.uniform1f(loc.uIsBrainstem, 1.0);
      gl.uniform1f(loc.uUseParcelStates, 0.0);
      gl.uniform1f(loc.uUseVoronoi, 0.0);
      gl.uniform1f(loc.uAtlasTint, 0.0);
      if (showLH) drawMesh(lhCerebMesh);
      if (showRH) drawMesh(rhCerebMesh);
      drawMesh(midBustMesh);

      gl.uniform1f(loc.uIsBrainstem, 0.0);
      gl.uniform1f(loc.uUseParcelStates, state.targetMode === "generic_multi" ? 0.0 : 1.0);
      gl.uniform1f(loc.uUseVoronoi, state.targetMode === "surface_68" ? 1.0 : 0.0);
      const surfaceAtlasTint = state.atlasVivid ? 0.78 : 0.38;
      gl.uniform1f(loc.uAtlasTint, state.targetMode === "surface_68" ? surfaceAtlasTint : 0.06);
      if (showLH) drawMesh(lhMesh);
      if (showRH) drawMesh(rhMesh);
    }

    gl.bindVertexArray(null);
    return true;
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    try {
      freeMesh(lhMesh);
      freeMesh(rhMesh);
      freeMesh(nucleiMesh);
      freeMesh(lhCerebMesh);
      freeMesh(rhCerebMesh);
      freeMesh(midBustMesh);
      lhMesh = null;
      rhMesh = null;
      nucleiMesh = null;
      lhCerebMesh = null;
      rhCerebMesh = null;
      midBustMesh = null;
      if (gl && prog) gl.deleteProgram(prog);
      const loseExt = gl && typeof gl.getExtension === "function" ? gl.getExtension("WEBGL_lose_context") : null;
      if (loseExt && typeof loseExt.loseContext === "function") {
        loseExt.loseContext();
      }
    } catch (_err) {
      // Ignore WebGL cleanup errors on already-lost contexts.
    }
    gl = null;
  }

  return { rebuildMeshes, render, dispose, gl };
}

// ---------- Canvas 2D PBR Fallback Brain Renderer ----------
function renderFallback2DBrain(ctx, state, mats, width, height) {
  ctx.clearRect(0, 0, width, height);
  const center = projectPoint3D([0, 0, 0], mats, width, height);
  const radius = center.scalePx * 0.92;
  const shatterOffset = state.shatter * radius * 0.65;

  // Holographic containment dome aura.
  const dc = state.domeColor;
  const domeRgb = `${Math.round(dc[0] * 255)}, ${Math.round(dc[1] * 255)}, ${Math.round(dc[2] * 255)}`;
  const aura = ctx.createRadialGradient(center.sx, center.sy, radius * 0.2, center.sx, center.sy, radius * 1.24);
  aura.addColorStop(0, `rgba(${domeRgb}, 0.08)`);
  aura.addColorStop(0.75, `rgba(${domeRgb}, 0.14)`);
  aura.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = aura;
  ctx.beginPath();
  ctx.arc(center.sx, center.sy, radius * 1.24, 0, Math.PI * 2);
  ctx.fill();

  const isGlass = state.targetMode === "volume_21" || state.targetMode === "preproc_drones";
  const cortexAlpha = state.targetMode === "volume_21" ? (state.xrayActive ? 0.16 : 0.34) : isGlass ? 0.72 : 0.96;

  // Anatomical cerebellum & brainstem silhouette behind/beneath hemispheres.
  if (state.targetMode !== "volume_21") {
    const cerebPr = projectPoint3D([0, -0.50, -0.56], mats, width, height);
    const stemPr = projectPoint3D([0, -0.58, -0.22], mats, width, height);
    ctx.save();
    ctx.globalAlpha = cortexAlpha * 0.92;
    ctx.fillStyle = "#d9b4aa";
    ctx.beginPath();
    ctx.ellipse(stemPr.sx, stemPr.sy, stemPr.scalePx * 0.14, stemPr.scalePx * 0.30, 0.12, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#c9968c";
    ctx.beginPath();
    ctx.ellipse(cerebPr.sx, cerebPr.sy, cerebPr.scalePx * 0.34, cerebPr.scalePx * 0.21, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(88, 38, 42, 0.45)";
    ctx.lineWidth = 1.2;
    for (let f = -2; f <= 2; f += 1) {
      ctx.beginPath();
      ctx.moveTo(cerebPr.sx - cerebPr.scalePx * 0.26, cerebPr.sy + f * cerebPr.scalePx * 0.06);
      ctx.lineTo(cerebPr.sx + cerebPr.scalePx * 0.26, cerebPr.sy + f * cerebPr.scalePx * 0.06);
      ctx.stroke();
    }
    ctx.restore();
  }

  // Draw sculpted LH & RH brain lobes with warm clinical pial tissue & gyral creases.
  const hemis = [];
  if (state.hemiMode !== "rh") hemis.push(-1);
  if (state.hemiMode !== "lh") hemis.push(1);

  for (const side of hemis) {
    const hCenter = projectPoint3D([side * (0.34 + state.shatter * 0.55), 0.05, 0.0], mats, width, height);
    const rx = hCenter.scalePx * 0.70;
    const ry = hCenter.scalePx * 0.56;
    ctx.save();
    ctx.globalAlpha = cortexAlpha;
    const grad = ctx.createRadialGradient(
      hCenter.sx - rx * 0.28,
      hCenter.sy - ry * 0.32,
      rx * 0.08,
      hCenter.sx,
      hCenter.sy,
      Math.max(rx, ry) * 1.15
    );
    grad.addColorStop(0, "#f5cabd");
    grad.addColorStop(0.55, "#d8a095");
    grad.addColorStop(1, "#784244");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.ellipse(hCenter.sx, hCenter.sy, rx, ry, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = `rgba(${domeRgb}, 0.48)`;
    ctx.lineWidth = 1.6;
    ctx.stroke();

    // Winding gyral/sulcal contour ribbons.
    ctx.strokeStyle = "rgba(104, 44, 48, 0.52)";
    ctx.lineWidth = 2.0;
    for (let g = -2; g <= 2; g += 1) {
      ctx.beginPath();
      ctx.moveTo(hCenter.sx - rx * 0.65, hCenter.sy + g * ry * 0.25);
      ctx.bezierCurveTo(
        hCenter.sx - rx * 0.15,
        hCenter.sy + g * ry * 0.25 - 12,
        hCenter.sx + rx * 0.25,
        hCenter.sy + g * ry * 0.25 + 14,
        hCenter.sx + rx * 0.65,
        hCenter.sy + g * ry * 0.25 - 4
      );
      ctx.stroke();
    }
    ctx.restore();
  }

  // Render depth-sorted anatomical targets (68 DK patches or 21 nuclei).
  if (state.targetMode === "surface_68" || state.targetMode === "volume_21") {
    const projected = state.targets
      .map((t, i) => {
        if (state.hemiMode === "lh" && t.hemisphere === "R") return null;
        if (state.hemiMode === "rh" && t.hemisphere === "L") return null;
        const pos = t.pos || [0, 0, 0];
        const shifted = [pos[0] * (1 + state.shatter * 0.9), pos[1] * (1 + state.shatter * 0.9), pos[2] * (1 + state.shatter * 0.9)];
        const pr = projectPoint3D(shifted, mats, width, height);
        return { t, i, pr };
      })
      .filter(Boolean)
      .sort((a, b) => b.pr.depth - a.pr.depth);

    for (const item of projected) {
      const { t, i, pr } = item;
      const rating = state.ratingsMap[t.target_id];
      const hovered = state.hoveredIdx === i;
      const vividSurface = state.targetMode === "surface_68" && Boolean(state.atlasVivid);
      const rPx = state.targetMode === "volume_21"
        ? clamp(pr.scalePx * 0.14, 7, 22)
        : clamp(pr.scalePx * (vividSurface ? 0.112 : 0.085), 5, vividSurface ? 18 : 14);
      ctx.save();
      ctx.beginPath();
      ctx.arc(pr.sx, pr.sy, rPx, 0, Math.PI * 2);
      if (rating === "FAIL") {
        ctx.fillStyle = "rgba(239, 68, 68, 0.86)";
      } else if (rating === "UNCERTAIN") {
        ctx.fillStyle = "rgba(245, 158, 11, 0.86)";
      } else if (hovered) {
        ctx.fillStyle = "rgba(125, 211, 252, 0.92)";
      } else {
        ctx.fillStyle = t.color || "#38bdf8";
        ctx.globalAlpha = state.targetMode === "volume_21" ? 0.88 : vividSurface ? 0.82 : 0.38;
      }
      ctx.fill();
      ctx.lineWidth = rating || hovered ? 2.2 : vividSurface ? 1.5 : 1.0;
      ctx.strokeStyle = rating || hovered ? "#ffffff" : vividSurface ? "rgba(15,23,42,0.72)" : "rgba(255,255,255,0.35)";
      ctx.stroke();
      ctx.restore();
    }
  }

  // Shatter shards if heavy weapon fired.
  if (shatterOffset > 2) {
    ctx.save();
    for (let k = 0; k < 18; k += 1) {
      const ang = (k / 18) * Math.PI * 2 + state.shatter * 1.4;
      const sx = center.sx + Math.cos(ang) * (radius * 0.5 + shatterOffset);
      const sy = center.sy + Math.sin(ang) * (radius * 0.42 + shatterOffset * 0.85);
      ctx.fillStyle = state.policy === "non_violent" ? "rgba(56,189,248,0.75)" : "rgba(242,192,180,0.85)";
      ctx.beginPath();
      ctx.moveTo(sx, sy - 7);
      ctx.lineTo(sx + 8, sy + 5);
      ctx.lineTo(sx - 7, sy + 6);
      ctx.closePath();
      ctx.fill();
    }
    ctx.restore();
  }
}
"""

SHADERS_GEOMETRY_JS = (
    f"const VERT_SHADER_SRC = `{VERT_SHADER_SRC}`;\n\n" f"const FRAG_SHADER_SRC = `{FRAG_SHADER_SRC}`;\n\n" f"{_GEOMETRY_AND_RENDERER_JS}"
)

__all__ = [
    "DK_PARCEL_LAYOUT",
    "FRAG_SHADER_SRC",
    "PREPROC_DRONE_LAYOUT",
    "SHADERS_GEOMETRY_JS",
    "SUBCORTICAL_NUCLEI_LAYOUT",
    "VERT_SHADER_SRC",
]
