"""Frameless WebGL2 PBR + Canvas 2D anatomical 3D viewport for Cortex Range FPS.

Provides lazy, mock-safe singleton registration of
``st.components.v2.component("qc_studio.cortex_range_fps", isolate_styles=True)``
with a stable component key across subjects (updating via ``data``-diffing only),
demand-driven rendering (0 fps when idle), explicit WebGL2 context disposal on
unmount, and automatic fallback to an ultra-detailed Canvas 2D PBR software
renderer whenever WebGL2 is unavailable or ``webglcontextlost`` fires.

100% offline / SSH-safe: zero external CDN imports, zero external audio assets.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict

from gamification.arsenal import ResolvedWeapon, get_arcade_weapons, get_qc_weapons
from gamification.protocol import TargetDescriptor
from gamification.voice_notes import MAX_VOICE_NOTE_DURATION_SEC, WALKIE_TALKIE_RECORDER_JS
from models.gamification_models import GamificationPolicy

logger = logging.getLogger(__name__)

CORTEX_RANGE_COMPONENT_NAME = "qc_studio.cortex_range_fps"
CORTEX_RANGE_COMPONENT_KEY = "qc_studio_cortex_range_fps_viewport"

TargetMode = Literal["surface_68", "volume_21", "preproc_drones", "single_core", "generic_multi"]
RifleVariant = Literal["m15", "ak47"]
CameraViewPreset = Literal["lateral", "medial", "superior", "inferior"]
HemisphereViewPreset = Literal["dual", "lh", "rh"]

HEAVY_WEAPON_IDS: tuple[str, ...] = ("bazooka", "tank", "torpedo", "f35")
CAMERA_VIEWS: tuple[CameraViewPreset, ...] = ("lateral", "medial", "superior", "inferior")
HEMISPHERE_VIEWS: tuple[HemisphereViewPreset, ...] = ("dual", "lh", "rh")
SPLIT_RATIO_PRESETS: tuple[float, ...] = (0.35, 0.42, 0.50)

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

_GENERIC_PALETTE: tuple[str, ...] = (
    "#38bdf8",
    "#fb923c",
    "#34d399",
    "#c084fc",
    "#f472b6",
    "#facc15",
    "#2dd4bf",
    "#60a5fa",
)

# Forbidden privacy/blind-sentinel keys never allowed in client payloads.
_FORBIDDEN_CLIENT_KEYS: frozenset[str] = frozenset(
    {
        "participant_id",
        "is_sentinel",
        "sentinel_id",
        "gold_verdict",
        "gold_facets",
        "file_path",
        "dataset_dir",
    }
)


class CortexRangeTriggerResult(BaseModel):
    """Validated trigger snapshot extracted from one Cortex Range v2 render call."""

    model_config = ConfigDict(frozen=True)

    plugin_action: Optional[dict[str, Any]] = None
    voice_note_blob: Optional[dict[str, Any]] = None


def detect_target_mode(qc_task: str, targets: Sequence[TargetDescriptor]) -> TargetMode:
    """Auto-detect the anatomical 3D staging mode for any QC Studio workflow.

    Args:
        qc_task: Active QC task identifier (e.g., ``'FS_surface_workflow'``).
        targets: Normalized ``TargetDescriptor`` sequence for the task.

    Returns:
        One of ``'surface_68'``, ``'volume_21'``, ``'preproc_drones'``,
        ``'single_core'``, or ``'generic_multi'``.
    """
    task_lower = str(qc_task or "").strip().lower()
    if not targets:
        if "surface" in task_lower:
            return "surface_68"
        if "volume" in task_lower:
            return "volume_21"
        if "preproc" in task_lower:
            return "preproc_drones"
        return "single_core"

    if len(targets) == 1 and targets[0].kind == "verdict":
        return "single_core"

    kind_counts: dict[str, int] = {}
    for target in targets:
        kind_counts[target.kind] = kind_counts.get(target.kind, 0) + 1

    if kind_counts.get("cortical", 0) > 0:
        return "surface_68"
    if kind_counts.get("volumetric", 0) > 0:
        return "volume_21"
    if kind_counts.get("artifact", 0) > 0:
        return "preproc_drones"
    if len(targets) == 1:
        return "single_core"
    return "generic_multi"


def _fibonacci_orbit_point(index: int, total: int, radius: float = 1.38) -> list[float]:
    """Compute an evenly spaced 3D Fibonacci-sphere point for arbitrary custom facets."""
    count = max(1, total)
    golden_angle = 2.399963229728653
    y_unit = 1.0 - (2.0 * (index + 0.5) / count)
    ring_r = max(0.0, 1.0 - y_unit * y_unit) ** 0.5
    theta = golden_angle * index
    x = ring_r * radius * _cos(theta)
    z = ring_r * radius * _sin(theta)
    y = y_unit * (radius * 0.72)
    return [round(x, 4), round(y, 4), round(z, 4)]


def _cos(angle: float) -> float:
    import math

    return math.cos(angle)


def _sin(angle: float) -> float:
    import math

    return math.sin(angle)


def _dk_anchor_for_target(target: TargetDescriptor) -> dict[str, Any]:
    """Resolve 3D cortical parcel anchor metadata for a Desikan-Killiany facet."""
    tid = target.target_id
    sign = -1.0 if target.hemisphere == "L" or tid.startswith("L ") else 1.0
    base = tid[2:] if len(tid) > 2 and tid[1] == " " else tid
    spec = DK_PARCEL_LAYOUT.get(base)
    if spec is None:
        return {
            "pos": [round(sign * 0.55, 4), 0.1, 0.0],
            "wall": "lateral",
            "color": "#5ea8ff",
        }
    return {
        "pos": [round(sign * float(spec["x"]), 4), float(spec["y"]), float(spec["z"])],
        "wall": spec["wall"],
        "color": spec["color"],
    }


def build_renderer_targets(
    targets: Sequence[TargetDescriptor],
    target_mode: TargetMode,
) -> list[dict[str, Any]]:
    """Convert ``TargetDescriptor`` objects into 3D-annotated client payloads."""
    total = len(targets)
    serialized: list[dict[str, Any]] = []

    for idx, target in enumerate(targets):
        entry: dict[str, Any] = {
            "index": idx,
            "target_id": target.target_id,
            "label": target.label,
            "kind": target.kind,
            "hemisphere": target.hemisphere,
            "lobe": target.lobe,
            "cluster": target.cluster,
            "current_rating": target.current_rating,
            "scale": list(target.scale),
        }

        if target_mode == "surface_68":
            anchor = _dk_anchor_for_target(target)
            entry.update(anchor)
        elif target_mode == "volume_21":
            spec = SUBCORTICAL_NUCLEI_LAYOUT.get(target.target_id)
            if spec is not None:
                entry["pos"] = list(spec["pos"])
                entry["radii"] = list(spec["radii"])
                entry["shape"] = spec["shape"]
                entry["color"] = spec["color"]
            else:
                entry["pos"] = _fibonacci_orbit_point(idx, total, radius=0.45)
                entry["radii"] = [0.09, 0.09, 0.09]
                entry["shape"] = "oval"
                entry["color"] = _GENERIC_PALETTE[idx % len(_GENERIC_PALETTE)]
        elif target_mode == "preproc_drones":
            spec = PREPROC_DRONE_LAYOUT.get(target.target_id)
            if spec is not None:
                entry.update(spec)
            else:
                entry.update(
                    {
                        "archetype": "gyro_jitter",
                        "orbit_r": 1.38,
                        "orbit_y": round(((idx % 3) - 1) * 0.25, 3),
                        "phase": round(idx * 1.05, 3),
                        "speed": 0.28,
                        "color": _GENERIC_PALETTE[idx % len(_GENERIC_PALETTE)],
                        "code": target.target_id[:3].upper(),
                        "hint": target.label,
                    }
                )
        elif target_mode == "generic_multi":
            entry["pos"] = _fibonacci_orbit_point(idx, total, radius=1.35)
            entry["color"] = _GENERIC_PALETTE[idx % len(_GENERIC_PALETTE)]
            entry["code"] = target.target_id[:4].upper()
        else:
            entry["pos"] = [0.0, 0.0, 0.0]
            entry["color"] = "#10b981"

        serialized.append(entry)

    return serialized


def build_renderer_weapons(
    policy: GamificationPolicy = "standard",
    *,
    mode: Literal["qc", "standalone_arcade"] = "qc",
    active_arcade_tier: int = 6,
    pistol_maps_to: str = "UNCERTAIN",
) -> list[dict[str, Any]]:
    """Build the policy-resolved 7-weapon payload from ``ui/gamification/arsenal.py``.

    Real QC mode ALWAYS unlocks all 7 weapons from Scan #1.
    """
    weapons: list[ResolvedWeapon] = get_arcade_weapons(active_arcade_tier, policy) if mode == "standalone_arcade" else get_qc_weapons(policy)
    normalized_pistol = "FAIL" if str(pistol_maps_to).strip().upper() == "FAIL" else "UNCERTAIN"

    accent_by_id: dict[str, str] = {
        "pistol": "#f59e0b",
        "rifle": "#ef4444",
        "sniper": "#38bdf8",
        "bazooka": "#f97316",
        "tank": "#eab308",
        "torpedo": "#06b6d4",
        "f35": "#ec4899",
    }

    payload: list[dict[str, Any]] = []
    for weapon in weapons:
        verdict = normalized_pistol if weapon.weapon_id == "pistol" else weapon.default_verdict
        payload.append(
            {
                "tier": weapon.tier,
                "weapon_id": weapon.weapon_id,
                "weapon_class": weapon.weapon_class,
                "display_name": weapon.display_name,
                "standard_name": weapon.standard_name,
                "non_violent_name": weapon.non_violent_name,
                "rank_title": weapon.rank_title,
                "hotkey_slot": weapon.hotkey_slot,
                "default_verdict": verdict,
                "default_confidence": weapon.default_confidence,
                "default_precision": weapon.default_precision,
                "default_target_scope": weapon.default_target_scope,
                "accent": accent_by_id.get(weapon.weapon_id, "#ef4444"),
                "unlocked": weapon.unlocked,
            }
        )
    return payload


def _strip_forbidden_keys(mapping: Mapping[str, Any]) -> dict[str, Any]:
    """Recursively strip privacy- or blind-sentinel-sensitive keys."""
    clean: dict[str, Any] = {}
    for key, value in mapping.items():
        if str(key) in _FORBIDDEN_CLIENT_KEYS:
            continue
        if isinstance(value, Mapping):
            clean[str(key)] = _strip_forbidden_keys(value)
        else:
            clean[str(key)] = value
    return clean


def build_renderer_payload(
    *,
    page_token: str,
    slot_token: str,
    qc_task: str,
    pipeline: str,
    targets: Sequence[TargetDescriptor],
    policy: GamificationPolicy = "standard",
    mode: Literal["qc", "standalone_arcade"] = "qc",
    active_arcade_tier: int = 6,
    equipped_weapon_id: str = "rifle",
    rifle_variant: RifleVariant = "m15",
    heavy_weapon_id: str = "bazooka",
    pistol_maps_to: str = "UNCERTAIN",
    dwell_required_sec: float = 1.5,
    dwell_elapsed_sec: float = 0.0,
    page_confirmed: bool = False,
    is_revisit: bool = False,
    muted: bool = False,
    reduced_motion: bool = False,
    gamification_keys_enabled: bool = True,
    panel_ratio: float = 0.42,
    undo_depth: int = 0,
    hud_stats: Optional[Mapping[str, Any]] = None,
    sentinel_feedback: Optional[Mapping[str, Any]] = None,
    voice_enabled: bool = True,
    extra_hints: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Build the privacy-safe JSON payload sent to ``qc_studio.cortex_range_fps``.

    Guarantees that ``participant_id``, raw disk paths, and pre-commit
    ``is_sentinel`` flags are NEVER serialized to the client.
    """
    target_mode = detect_target_mode(qc_task, targets)
    renderer_targets = build_renderer_targets(targets, target_mode)
    weapons = build_renderer_weapons(
        policy,
        mode=mode,
        active_arcade_tier=active_arcade_tier,
        pistol_maps_to=pistol_maps_to,
    )
    scale = list(targets[0].scale) if targets else ["PASS", "FAIL", "UNCERTAIN"]

    safe_stats = _strip_forbidden_keys(hud_stats or {})
    safe_feedback = _strip_forbidden_keys(sentinel_feedback) if sentinel_feedback else None
    safe_extra = _strip_forbidden_keys(extra_hints or {})

    return {
        "version": 1,
        "page_token": str(page_token or ""),
        "slot_token": str(slot_token or page_token or ""),
        "qc_task": str(qc_task or ""),
        "pipeline": str(pipeline or ""),
        "target_mode": target_mode,
        "targets": renderer_targets,
        "scale": scale,
        "weapons": weapons,
        "policy": policy,
        "mode": mode,
        "equipped_weapon_id": equipped_weapon_id,
        "rifle_variant": rifle_variant if rifle_variant in ("m15", "ak47") else "m15",
        "heavy_weapon_id": heavy_weapon_id if heavy_weapon_id in HEAVY_WEAPON_IDS else "bazooka",
        "pistol_maps_to": "FAIL" if str(pistol_maps_to).upper() == "FAIL" else "UNCERTAIN",
        "dwell_required_sec": max(0.0, float(dwell_required_sec)),
        "dwell_elapsed_sec": max(0.0, float(dwell_elapsed_sec)),
        "page_confirmed": bool(page_confirmed),
        "is_revisit": bool(is_revisit),
        "muted": bool(muted),
        "reduced_motion": bool(reduced_motion),
        "gamification_keys_enabled": bool(gamification_keys_enabled),
        "panel_ratio": float(panel_ratio),
        "undo_depth": max(0, int(undo_depth)),
        "hud_stats": safe_stats,
        "sentinel_feedback": safe_feedback,
        "voice_enabled": bool(voice_enabled),
        "voice_max_duration_sec": int(MAX_VOICE_NOTE_DURATION_SEC),
        "hints": safe_extra,
    }


CORTEX_RANGE_HTML = """\
<div class="cr-shell" role="region" aria-label="Cortex Range FPS Neuro-QC Viewport">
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
      <button type="button" class="cr-cam-btn cr-xray-btn" data-act="toggle-xray" data-el="xray-btn" hidden>X-Ray</button>
      <button type="button" class="cr-cam-btn" data-act="toggle-rifle-variant" data-el="rifle-btn" title="Switch M15 / AK-47 silhouette" hidden>M15</button>
      <button type="button" class="cr-cam-btn" data-act="toggle-scope" data-el="scope-btn" title="Optical Sniper Scope (RMB / Shift)">Scope</button>
      <span class="cr-engine-badge" data-el="engine-badge">WebGL2</span>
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
        <button type="button" class="cr-confirm-btn" data-act="confirm-next" data-el="confirm-btn">✅ CONFIRM ALL CLEAR &amp; NEXT ↵</button>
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
  flex-wrap: nowrap;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 4px 8px;
  background: rgba(9, 14, 26, 0.88);
  border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}
.cr-cam-left {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  flex-wrap: nowrap;
}
.cr-cam-right {
  display: flex;
  align-items: center;
  gap: 3px;
  flex-shrink: 0;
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
  max-width: 78px;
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
  min-width: 102px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.cr-dwell-label.is-armed { color: #6ee7b7; }
.cr-action-btns {
  display: grid;
  grid-template-columns: auto auto 1fr;
  gap: 5px;
}
.cr-ptt-btn, .cr-undo-btn, .cr-confirm-btn {
  appearance: none;
  border-radius: 7px;
  padding: 6px 8px;
  font-size: 11px;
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
"""

# Embed the canonical Walkie-Talkie 16 kHz WAV recorder directly into the ESM module
# (strip only its trailing default export so this module exports the v2 component default).
_EMBEDDED_WALKIE_TALKIE_JS = WALKIE_TALKIE_RECORDER_JS.replace(
    "export default createWalkieTalkieRecorder;",
    "// Embedded canonical Walkie-Talkie 16 kHz WAV recorder.",
)

_CORTEX_RANGE_CORE_JS = """\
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
  // Domain-warped ridged fBM producing plump rounded cortical gyri & narrow winding sulci.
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
  const minHalfH = isOrbitMode ? 1.32 : 1.16;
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
  return { proj, modelView, mvp, rotMat, dist };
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

// ---------- Procedural 3D Anatomical Geometry Builders ----------
function deformCorticalPoint(sx, sy, sz, sideSign) {
  // Sculpt realistic human cerebral hemisphere with Sylvian fissure, temporal pole,
  // frontal/occipital curvature, central & superior temporal sulci, and flat medial longitudinal wall.
  const lateralSide = sx * sideSign;
  let x = sx * 0.62;
  let y = sy * 0.80;
  let z = sz * 1.18;

  // Flatten medial wall cleanly against interhemispheric longitudinal fissure (no L/R overlap).
  if (lateralSide < 0) {
    x = sx * 0.14;
    const hilum = Math.exp(-((y + 0.08) * (y + 0.08) * 9.0 + (z - 0.04) * (z - 0.04) * 5.0));
    x += sideSign * hilum * 0.09;
  }

  // Frontal pole rounding + slight orbital floor flattening.
  if (z > 0.25) {
    const frontT = clamp((z - 0.25) / 0.93, 0, 1);
    x *= 1.0 - 0.14 * frontT * frontT;
    if (y < -0.22) y = lerp(y, -0.22, 0.36 * frontT);
  }

  // Occipital pole taper + tentorial arch space for cerebellum.
  if (z < -0.25) {
    const occT = clamp((-z - 0.25) / 0.93, 0, 1);
    x *= 1.0 - 0.22 * occT * occT;
    if (y < -0.18) y += 0.26 * occT * clamp((-y - 0.18) / 0.6, 0, 1);
  }

  // Temporal lobe lateral-inferior overhang + temporal pole.
  const tempMask =
    clamp((lateralSide - 0.12) / 0.65, 0, 1) *
    Math.exp(-Math.pow((y + 0.30) / 0.32, 2)) *
    Math.exp(-Math.pow((z - 0.04) / 0.56, 2));
  x += sideSign * tempMask * 0.20;
  y -= tempMask * 0.11;
  z += tempMask * 0.14;

  // Deep Sylvian fissure (lateral sulcus) groove above temporal lobe.
  const sylvianY = -0.12 + clamp(-z * 0.38, -0.22, 0.26);
  const sylvianMask =
    clamp((lateralSide - 0.22) / 0.58, 0, 1) *
    Math.exp(-Math.pow((y - sylvianY) / 0.082, 2)) *
    clamp((z + 0.48) / 0.4, 0, 1) *
    clamp((0.58 - z) / 0.35, 0, 1);

  // Central sulcus (Rolando) oblique groove separating frontal & parietal lobes.
  const centralZ = -0.06 - y * 0.22;
  const centralMask =
    clamp((y + 0.05) / 0.55, 0, 1) *
    clamp((lateralSide + 0.12) / 0.6, 0, 1) *
    Math.exp(-Math.pow((z - centralZ) / 0.062, 2));

  // Superior temporal sulcus running below Sylvian fissure.
  const stsY = sylvianY - 0.22;
  const stsMask =
    clamp((lateralSide - 0.30) / 0.55, 0, 1) *
    Math.exp(-Math.pow((y - stsY) / 0.06, 2)) *
    clamp((z + 0.55) / 0.35, 0, 1) *
    clamp((0.42 - z) / 0.35, 0, 1);

  // Medial parieto-occipital & calcarine sulci.
  const medialMask = clamp((-lateralSide - 0.10) / 0.45, 0, 1);
  const calcarineMask =
    medialMask *
    Math.exp(-Math.pow((y + 0.06 - (z + 0.72) * 0.24) / 0.06, 2)) *
    clamp((-z - 0.32) / 0.3, 0, 1);

  // Deeper multi-octave gyral & sulcal ridges with dark valley AO.
  const gyrus = gyralRidgeField(x * 1.18, y * 1.18, z * 1.18);
  const sulcusCarve = sylvianMask * 0.115 + centralMask * 0.056 + stsMask * 0.044 + calcarineMask * 0.048;
  const medialScale = lateralSide < 0 ? 0.52 : 1.0;
  const disp = ((gyrus - 0.44) * 0.088 - sulcusCarve) * medialScale;

  x += sx * disp + sideSign * 0.18;
  y += sy * disp + 0.04;
  z += sz * disp;

  const curv = clamp(gyrus - sulcusCarve * 4.8, 0.02, 1.0);
  const isMedial = lateralSide < -0.14;
  return { pos: [x, y, z], curv, isMedial };
}

function assignSurfaceParcel(pos, isMedial, sideSign, targets, targetMode) {
  if (targetMode !== "surface_68" || !targets.length) {
    return { parcelIdx: 0, color: [0.85, 0.72, 0.69] };
  }
  const hemiChar = sideSign < 0 ? "L" : "R";
  let bestIdx = 0;
  let bestDist = 1e9;
  let bestColor = "#5ea8ff";
  for (let i = 0; i < targets.length; i += 1) {
    const t = targets[i];
    if (t.hemisphere && t.hemisphere !== hemiChar) continue;
    const tp = t.pos || [0, 0, 0];
    const dx = pos[0] - tp[0];
    const dy = pos[1] - tp[1];
    const dz = pos[2] - tp[2];
    let d2 = dx * dx + dy * dy + dz * dz;
    const wall = t.wall || "lateral";
    if (isMedial && wall !== "medial") d2 += 0.95;
    if (!isMedial && wall === "medial") d2 += 0.95;
    if (d2 < bestDist) {
      bestDist = d2;
      bestIdx = i;
      bestColor = t.color || "#5ea8ff";
    }
  }
  return { parcelIdx: bestIdx, color: hexToRgb01(bestColor) };
}

function buildHemisphereGeometry(sideSign, targets, targetMode, rings = 48, segs = 64) {
  const verts = [];
  const basePos = [];
  const curvs = [];
  const isMedials = [];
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
      const assigned = assignSurfaceParcel(deformed.pos, deformed.isMedial, sideSign, targets, targetMode);
      basePos.push(deformed.pos);
      curvs.push(deformed.curv);
      isMedials.push(Boolean(deformed.isMedial));
      parcelIds.push(assigned.parcelIdx);
      colors.push(assigned.color);
      normals.push([0, 0, 0]);
      const pTarget = targets[assigned.parcelIdx];
      centroids.push(pTarget && pTarget.pos ? pTarget.pos : deformed.pos);
    }
  }

  const rowStride = segs + 1;
  // Outward counter-clockwise (CCW) triangle winding so face normals strictly face outward!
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

  // Compute crisp Desikan-Killiany parcel boundary groove factor per vertex.
  const borders = new Float32Array(basePos.length);
  if (targetMode === "surface_68" && targets.length > 1) {
    for (let r = 0; r <= rings; r += 1) {
      for (let s = 0; s <= segs; s += 1) {
        const idx = r * rowStride + s;
        const pid = parcelIds[idx];
        const rUp = Math.max(0, r - 1) * rowStride + s;
        const rDn = Math.min(rings, r + 1) * rowStride + s;
        const sLt = r * rowStride + ((s - 1 + segs) % segs);
        const sRt = r * rowStride + ((s + 1) % segs);
        if (
          parcelIds[rUp] !== pid ||
          parcelIds[rDn] !== pid ||
          parcelIds[sLt] !== pid ||
          parcelIds[sRt] !== pid
        ) {
          borders[idx] = 1.0;
        }
      }
    }
  }

  const centerX = sideSign * 0.36;
  const centerY = 0.04;
  const centerZ = 0.0;
  const hemiVal = sideSign < 0 ? -1.0 : 1.0;
  const pickSamples = [];
  const sampleStep = basePos.length > 2200 ? 2 : 1;
  for (let i = 0; i < basePos.length; i += 1) {
    const p = basePos[i];
    const n = normals[i];
    let nl = Math.hypot(n[0], n[1], n[2]);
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
    // Vertex layout (16 floats): pos(3), norm(3), color(3), curv(1), parcelIdx(1), hemi(1), centroid(3), border(1)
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
      borders[i]
    );
    if (i % sampleStep === 0) {
      pickSamples.push({
        pos: p,
        norm: [nx, ny, nz],
        parcelIdx: parcelIds[i],
        hemi: sideSign < 0 ? "lh" : "rh",
        isMedial: isMedials[i],
      });
    }
  }

  return {
    vertices: new Float32Array(verts),
    indices: new Uint16Array(indices),
    pickSamples,
    center: [centerX, centerY, centerZ],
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
        const folia = Math.sin(ly * 18.0 + lz * 6.0) * 0.06;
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

  // Compute smooth outward normals from CCW faces for accurate folia/pons/arch shading.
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

// ---------- WebGL2 PBR Shader Sources (GLSL ES 3.00) ----------
const VERT_SHADER_SRC = `#version 300 es
precision highp float;

layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 inNormal;
layout(location = 2) in vec3 aColor;
layout(location = 3) in float aCurv;
layout(location = 4) in float aParcelIdx;
layout(location = 5) in float aHemi;
layout(location = 6) in vec3 aCentroid;
layout(location = 7) in float aBorder;

uniform mat4 uMvp;
uniform mat4 uModelView;
uniform float uTime;
uniform float uShatter;
uniform vec4 uRipples[8];

out vec3 vWorldPos;
out vec3 vViewPos;
out vec3 vNormal;
out vec3 vColor;
out float vCurv;
flat out int vParcelIdx;
out float vHemi;
out float vBorder;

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
  vWorldPos = pos;
  vViewPos = vp.xyz;
  vNormal = normalize(mat3(uModelView) * norm);
  vColor = aColor;
  vCurv = aCurv;
  vParcelIdx = int(clamp(floor(aParcelIdx + 0.5), 0.0, 71.0));
  vHemi = aHemi;
  vBorder = aBorder;
  gl_Position = uMvp * vec4(pos, 1.0);
}
`;

const FRAG_SHADER_SRC = `#version 300 es
precision highp float;

in vec3 vWorldPos;
in vec3 vViewPos;
in vec3 vNormal;
in vec3 vColor;
in float vCurv;
flat in int vParcelIdx;
in float vHemi;
in float vBorder;

uniform float uTime;
uniform float uAlpha;
uniform float uIsNucleus;
uniform float uUseParcelStates;
uniform float uAtlasTint;
uniform float uPolicyNonViolent;
uniform float uScanWaveY;
uniform vec3 uDomeColor;
uniform float uParcelStates[72];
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
    mix(mix(hashP(i + vec3(0,0,0)), hashP(i + vec3(1,0,0)), f.x),
        mix(hashP(i + vec3(0,1,0)), hashP(i + vec3(1,1,0)), f.x), f.y),
    mix(mix(hashP(i + vec3(0,0,1)), hashP(i + vec3(1,0,1)), f.x),
        mix(hashP(i + vec3(0,1,1)), hashP(i + vec3(1,1,1)), f.x), f.y),
    f.z
  );
}

void main() {
  vec3 N = normalize(vNormal);
  vec3 V = normalize(-vViewPos);
  float NdotV = max(dot(N, V), 0.001);
  float fresnel = pow(1.0 - NdotV, 3.6);

  // Ultra-realistic moist pial cortex + deep sulcal valley AO + pial micro-vasculature.
  float curvAO = smoothstep(0.04, 0.90, vCurv);
  vec3 sulcalTint = vec3(0.24, 0.11, 0.12);
  vec3 gyralTint = vec3(0.90, 0.74, 0.70);
  vec3 tissueAlbedo = mix(sulcalTint, gyralTint, curvAO);

  // Procedural branching pial capillaries tucked inside sulcal troughs.
  float v1 = abs(noiseP(vWorldPos * 16.0) - 0.5);
  float v2 = abs(noiseP(vWorldPos * 31.0 + vec3(4.2)) - 0.5);
  float veinMask = smoothstep(0.052, 0.008, v1) * 0.65 + smoothstep(0.044, 0.006, v2) * 0.35;
  veinMask *= (1.0 - curvAO * 0.70) * (1.0 - uIsNucleus);
  tissueAlbedo = mix(tissueAlbedo, vec3(0.38, 0.06, 0.10), clamp(veinMask * 0.88, 0.0, 0.78));

  // Balanced Desikan-Killiany parcel tint attenuated in deep sulcal troughs so sulci stay crisp.
  float effectiveAtlas = uAtlasTint * (0.48 + 0.52 * curvAO);
  vec3 baseAlbedo = uIsNucleus > 0.5
    ? mix(vColor * 0.88, vec3(0.96), 0.12)
    : mix(tissueAlbedo, vColor, effectiveAtlas);

  // Distinct anatomical Desikan-Killiany parcel boundary grooves.
  float borderMask = clamp(vBorder, 0.0, 1.0) * (1.0 - uIsNucleus);
  if (uAtlasTint > 0.15) {
    baseAlbedo *= (1.0 - borderMask * 0.22);
  }

  // Localized per-parcel hover / UNCERTAIN / FAIL highlight (never washes whole brain!).
  int pIdx = clamp(vParcelIdx, 0, 71);
  float pState = uUseParcelStates > 0.5 ? uParcelStates[pIdx] : 0.0;
  vec3 emissive = vec3(0.0);

  if (pState > 0.5 && pState < 1.5) {
    // Hovered parcel highlight + luminous parcel border.
    baseAlbedo = mix(baseAlbedo, mix(vColor, vec3(0.72, 0.96, 1.0), 0.45), 0.46);
    emissive += vec3(0.14, 0.42, 0.58) * (0.28 + fresnel * 0.9 + borderMask * 0.45);
  } else if (pState >= 1.5 && pState < 2.5) {
    // UNCERTAIN (Amber scorch preserving sulcal depth)
    float pulse = 0.78 + 0.22 * sin(uTime * 4.8);
    vec3 uncShade = mix(vec3(0.45, 0.24, 0.04), vec3(0.98, 0.68, 0.14), 0.35 + 0.65 * curvAO);
    baseAlbedo = mix(baseAlbedo, uncShade, 0.72);
    emissive += vec3(0.62, 0.34, 0.04) * pulse * (0.22 + fresnel * 0.65);
  } else if (pState >= 2.5 && pState < 3.5) {
    // FAIL (Crimson scorch preserving sulcal depth & specular readability)
    float pulse = 0.78 + 0.22 * sin(uTime * 6.0);
    vec3 failShade = mix(vec3(0.32, 0.05, 0.07), vec3(0.94, 0.20, 0.24), 0.32 + 0.68 * curvAO);
    baseAlbedo = mix(baseAlbedo, failShade, 0.74);
    emissive += vec3(0.68, 0.09, 0.14) * pulse * (0.22 + fresnel * 0.72);
  } else if (pState >= 3.5) {
    // Explicitly confirmed PASS (Subtle emerald sheen)
    emissive += vec3(0.05, 0.38, 0.24) * (0.12 + fresnel * 0.45);
  }

  // Three-point clinical studio lighting + wet pial clearcoat specular + warm cortical SSS.
  vec3 L1 = normalize(vec3(0.55, 0.72, 0.78));
  vec3 L2 = normalize(vec3(-0.78, 0.12, 0.50));
  vec3 L3 = normalize(vec3(-0.14, 0.52, -0.84));

  float diff1 = max(dot(N, L1), 0.0);
  float diff2 = max(dot(N, L2), 0.0);
  float rimBack = pow(max(dot(N, L3), 0.0), 2.2) * 0.24;
  float wrapSSS = clamp((dot(N, L1) + 0.45) / 1.45, 0.0, 1.0);
  vec3 sssTint = uIsNucleus > 0.5 ? vColor * 0.32 : vec3(0.92, 0.34, 0.25) * 0.24;

  vec3 H1 = normalize(L1 + V);
  vec3 H2 = normalize(L2 + V);
  float specBroad = pow(max(dot(N, H1), 0.0), 22.0) * 0.20;
  float specWet = pow(max(dot(N, H1), 0.0), 112.0) * (uIsNucleus > 0.5 ? 0.60 : 0.58 * (0.30 + curvAO * 0.70));
  float specRim = pow(max(dot(N, H2), 0.0), 40.0) * 0.18;

  // Ambient occlusion deepens sulcal troughs cleanly.
  float aoFactor = uIsNucleus > 0.5 ? 1.0 : (0.58 + 0.42 * curvAO);

  vec3 lit = baseAlbedo * (0.20 + diff1 * 0.78 + diff2 * 0.24) * aoFactor
           + sssTint * (wrapSSS * (1.0 - diff1 * 0.48)) * (0.55 + 0.45 * curvAO)
           + vec3(1.0, 0.97, 0.95) * (specBroad + specWet)
           + vec3(0.55, 0.82, 1.0) * (specRim + rimBack)
           + uDomeColor * fresnel * (uAlpha < 0.5 ? 0.85 : 0.18)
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
          float ring = smoothstep(rad * 0.32, 0.0, abs(d - rad * 0.72));
          float core = smoothstep(rad * 0.35, 0.0, d) * 0.45;
          lit = mix(lit, uDecalColors[i] * 1.25, clamp(ring + core, 0.0, 0.92));
        } else {
          float charCore = smoothstep(rad * 0.72, 0.0, d);
          float emberRing = smoothstep(rad * 0.28, 0.0, abs(d - rad * 0.78));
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

  // Clean front-only Fresnel glass shell translucency (zero horizontal self-overlap striping!).
  float glassRim = pow(1.0 - NdotV, 2.4);
  float outAlpha = uAlpha < 0.99
    ? clamp(uAlpha * 0.52 + glassRim * (uAlpha < 0.10 ? 0.24 : 0.48), 0.02, 0.64)
    : 1.0;
  lit = pow(clamp(lit, 0.0, 1.35), vec3(0.95));
  fragColor = vec4(lit, outAlpha);
}
`;

// ---------- Procedural Web Audio Foley Synth (Zero External Files) ----------
function createFoleySynth() {
  let ctx = null;
  let muted = false;

  function ensureCtx() {
    if (muted) return null;
    if (!ctx) {
      const Ctor = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (!Ctor) return null;
      try {
        ctx = new Ctor();
      } catch (_err) {
        return null;
      }
    }
    if (ctx && ctx.state === "suspended" && typeof ctx.resume === "function") {
      ctx.resume().catch(() => {});
    }
    return ctx;
  }

  function noiseBurst(audioCtx, duration, gainPeak, filterType, freqStart, freqEnd) {
    const len = Math.max(1, Math.floor(audioCtx.sampleRate * duration));
    const buf = audioCtx.createBuffer(1, len, audioCtx.sampleRate);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < len; i += 1) ch[i] = Math.random() * 2 - 1;
    const src = audioCtx.createBufferSource();
    src.buffer = buf;
    const flt = audioCtx.createBiquadFilter();
    flt.type = filterType || "bandpass";
    const now = audioCtx.currentTime;
    flt.frequency.setValueAtTime(freqStart, now);
    if (freqEnd && freqEnd !== freqStart) {
      flt.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), now + duration);
    }
    const g = audioCtx.createGain();
    g.gain.setValueAtTime(gainPeak, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + duration);
    src.connect(flt);
    flt.connect(g);
    g.connect(audioCtx.destination);
    src.start(now);
    src.stop(now + duration + 0.01);
  }

  function tone(audioCtx, type, fStart, fEnd, dur, gainPeak, delay = 0) {
    const now = audioCtx.currentTime + delay;
    const osc = audioCtx.createOscillator();
    osc.type = type;
    osc.frequency.setValueAtTime(fStart, now);
    if (fEnd && fEnd !== fStart) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(20, fEnd), now + dur);
    }
    const g = audioCtx.createGain();
    g.gain.setValueAtTime(gainPeak, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + dur);
    osc.connect(g);
    g.connect(audioCtx.destination);
    osc.start(now);
    osc.stop(now + dur + 0.02);
  }

  function play(cue, nonViolent = false) {
    const ac = ensureCtx();
    if (!ac) return;
    if (nonViolent && ["pistol", "rifle", "sniper", "bazooka", "tank", "torpedo", "f35"].includes(cue)) {
      if (cue === "pistol") {
        tone(ac, "sine", 780, 420, 0.11, 0.16);
      } else if (cue === "rifle") {
        tone(ac, "triangle", 980, 320, 0.12, 0.18);
        tone(ac, "sine", 1420, 620, 0.08, 0.09);
      } else if (cue === "sniper") {
        tone(ac, "sine", 1680, 260, 0.24, 0.22);
        tone(ac, "triangle", 840, 220, 0.18, 0.12, 0.02);
      } else {
        tone(ac, "sine", 540, 120, 0.45, 0.22);
        tone(ac, "triangle", 1180, 360, 0.36, 0.14, 0.05);
      }
      return;
    }

    switch (cue) {
      case "pistol":
        noiseBurst(ac, 0.09, 0.24, "bandpass", 1800, 480);
        tone(ac, "triangle", 260, 72, 0.08, 0.22);
        break;
      case "rifle":
        noiseBurst(ac, 0.13, 0.34, "bandpass", 1450, 260);
        tone(ac, "sawtooth", 195, 55, 0.10, 0.25);
        break;
      case "sniper":
        noiseBurst(ac, 0.26, 0.44, "lowpass", 2400, 160);
        tone(ac, "sawtooth", 150, 34, 0.24, 0.32);
        tone(ac, "square", 1120, 760, 0.05, 0.07, 0.26);
        break;
      case "bazooka":
        noiseBurst(ac, 0.32, 0.22, "bandpass", 640, 1800);
        noiseBurst(ac, 0.52, 0.45, "lowpass", 520, 70);
        tone(ac, "sine", 110, 28, 0.46, 0.38, 0.08);
        break;
      case "tank":
        noiseBurst(ac, 0.58, 0.5, "lowpass", 420, 55);
        tone(ac, "sine", 95, 24, 0.52, 0.44);
        tone(ac, "triangle", 480, 140, 0.14, 0.14, 0.12);
        break;
      case "torpedo":
        tone(ac, "sine", 1320, 1300, 0.26, 0.18);
        noiseBurst(ac, 0.42, 0.32, "bandpass", 720, 180);
        tone(ac, "sine", 125, 32, 0.44, 0.34, 0.18);
        break;
      case "f35":
        noiseBurst(ac, 0.56, 0.32, "bandpass", 2400, 380);
        tone(ac, "sawtooth", 420, 140, 0.42, 0.16);
        tone(ac, "sine", 120, 30, 0.38, 0.36, 0.24);
        break;
      case "scope":
        tone(ac, "sine", 1480, 920, 0.045, 0.09);
        break;
      case "walkieStart":
        tone(ac, "square", 1180, 1520, 0.055, 0.08);
        noiseBurst(ac, 0.05, 0.09, "highpass", 2400, 1800);
        break;
      case "walkieStop":
        noiseBurst(ac, 0.08, 0.11, "bandpass", 2100, 900);
        tone(ac, "square", 920, 640, 0.06, 0.07, 0.03);
        break;
      case "undo":
        tone(ac, "sine", 340, 860, 0.20, 0.14);
        tone(ac, "triangle", 520, 1180, 0.16, 0.08, 0.04);
        break;
      case "allClear":
        tone(ac, "sine", 523.25, 523.25, 0.24, 0.12, 0.0);
        tone(ac, "sine", 659.25, 659.25, 0.24, 0.12, 0.07);
        tone(ac, "sine", 783.99, 783.99, 0.32, 0.13, 0.14);
        tone(ac, "sine", 1046.5, 1046.5, 0.36, 0.10, 0.21);
        break;
      case "sentinelPass":
        tone(ac, "triangle", 660, 880, 0.16, 0.14, 0.0);
        tone(ac, "sine", 990, 1320, 0.26, 0.15, 0.11);
        break;
      case "sentinelMiss":
        tone(ac, "sawtooth", 240, 165, 0.24, 0.12, 0.0);
        tone(ac, "triangle", 175, 130, 0.28, 0.12, 0.16);
        break;
      default:
        break;
    }
  }

  return {
    play,
    setMuted: (val) => {
      muted = Boolean(val);
    },
    destroy: () => {
      if (ctx && typeof ctx.close === "function") {
        ctx.close().catch(() => {});
      }
      ctx = null;
    },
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
    uTime: gl.getUniformLocation(prog, "uTime"),
    uShatter: gl.getUniformLocation(prog, "uShatter"),
    uRipples: gl.getUniformLocation(prog, "uRipples"),
    uAlpha: gl.getUniformLocation(prog, "uAlpha"),
    uIsNucleus: gl.getUniformLocation(prog, "uIsNucleus"),
    uUseParcelStates: gl.getUniformLocation(prog, "uUseParcelStates"),
    uAtlasTint: gl.getUniformLocation(prog, "uAtlasTint"),
    uPolicyNonViolent: gl.getUniformLocation(prog, "uPolicyNonViolent"),
    uScanWaveY: gl.getUniformLocation(prog, "uScanWaveY"),
    uDomeColor: gl.getUniformLocation(prog, "uDomeColor"),
    uParcelStates: gl.getUniformLocation(prog, "uParcelStates"),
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
  let disposed = false;

  function rebuildMeshes(targets, targetMode) {
    freeMesh(lhMesh);
    freeMesh(rhMesh);
    freeMesh(nucleiMesh);
    lhMesh = uploadMesh(buildHemisphereGeometry(-1, targets, targetMode));
    rhMesh = uploadMesh(buildHemisphereGeometry(1, targets, targetMode));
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
    return { lhSamples: lhMesh.pickSamples, rhSamples: rhMesh.pickSamples };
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
    gl.uniform1f(loc.uTime, state.timeSec);
    gl.uniform1f(loc.uShatter, state.shatter);
    gl.uniform1f(loc.uPolicyNonViolent, state.policy === "non_violent" ? 1.0 : 0.0);
    gl.uniform1f(loc.uScanWaveY, state.scanWaveY);
    gl.uniform3fv(loc.uDomeColor, state.domeColor);
    gl.uniform1fv(loc.uParcelStates, state.parcelStates);
    gl.uniform4fv(loc.uRipples, state.rippleFlat);
    gl.uniform4fv(loc.uDecals, state.decalFlat);
    gl.uniform3fv(loc.uDecalColors, state.decalColorFlat);
    gl.uniform3fv(loc.uMuzzlePos, [0.55, -0.45, -1.2]);
    gl.uniform1f(loc.uMuzzleIntensity, state.muzzleFlash);

    const drawHemi = (mesh) => {
      if (!mesh) return;
      gl.bindVertexArray(mesh.vao);
      gl.drawElements(gl.TRIANGLES, mesh.count, gl.UNSIGNED_SHORT, 0);
    };

    const showLH = state.hemiMode !== "rh";
    const showRH = state.hemiMode !== "lh";

    if (state.targetMode === "volume_21") {
      // Pass 1: Solid glowing 21 subcortical nuclei.
      if (nucleiMesh) {
        gl.depthMask(true);
        gl.uniform1f(loc.uAlpha, 1.0);
        gl.uniform1f(loc.uIsNucleus, 1.0);
        gl.uniform1f(loc.uUseParcelStates, 1.0);
        gl.uniform1f(loc.uAtlasTint, 0.85);
        gl.bindVertexArray(nucleiMesh.vao);
        gl.drawElements(gl.TRIANGLES, nucleiMesh.count, gl.UNSIGNED_SHORT, 0);
      }
      // Pass 2: Translucent front-only Fresnel glass cortex shell (CULL_FACE eliminates self-overlap striping).
      gl.depthMask(false);
      gl.enable(gl.CULL_FACE);
      gl.cullFace(gl.BACK);
      const glassAlpha = state.xrayActive ? 0.05 : 0.16;
      gl.uniform1f(loc.uAlpha, glassAlpha);
      gl.uniform1f(loc.uIsNucleus, 0.0);
      gl.uniform1f(loc.uUseParcelStates, 0.0);
      gl.uniform1f(loc.uAtlasTint, 0.06);
      if (showLH) drawHemi(lhMesh);
      if (showRH) drawHemi(rhMesh);
      gl.depthMask(true);
    } else if (state.targetMode === "preproc_drones") {
      // Translucent T1w brain bust surrounded by 6 orbiting 3D drones (drawn crisply in HUD pass).
      gl.depthMask(true);
      gl.uniform1f(loc.uAlpha, 0.78);
      gl.uniform1f(loc.uIsNucleus, 0.0);
      gl.uniform1f(loc.uUseParcelStates, 0.0);
      gl.uniform1f(loc.uAtlasTint, 0.08);
      if (showLH) drawHemi(lhMesh);
      if (showRH) drawHemi(rhMesh);
    } else {
      // Solid ultra-detailed PBR cortical brain (surface_68, single_core, generic_multi).
      gl.depthMask(true);
      gl.uniform1f(loc.uAlpha, 1.0);
      gl.uniform1f(loc.uIsNucleus, 0.0);
      gl.uniform1f(loc.uUseParcelStates, state.targetMode === "generic_multi" ? 0.0 : 1.0);
      gl.uniform1f(loc.uAtlasTint, state.targetMode === "surface_68" ? 0.44 : 0.08);
      if (showLH) drawHemi(lhMesh);
      if (showRH) drawHemi(rhMesh);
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
      lhMesh = null;
      rhMesh = null;
      nucleiMesh = null;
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

  // Draw sculpted LH & RH brain lobes with procedural gyral creases.
  const hemis = [];
  if (state.hemiMode !== "rh") hemis.push(-1);
  if (state.hemiMode !== "lh") hemis.push(1);

  for (const side of hemis) {
    const hCenter = projectPoint3D([side * (0.34 + state.shatter * 0.55), 0.04, 0.0], mats, width, height);
    const rx = hCenter.scalePx * 0.68;
    const ry = hCenter.scalePx * 0.56;
    ctx.save();
    ctx.globalAlpha = cortexAlpha;
    const grad = ctx.createRadialGradient(hCenter.sx - rx * 0.28, hCenter.sy - ry * 0.32, rx * 0.1, hCenter.sx, hCenter.sy, Math.max(rx, ry) * 1.15);
    grad.addColorStop(0, "#ebd0c7");
    grad.addColorStop(0.55, "#c5988e");
    grad.addColorStop(1, "#5c3938");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.ellipse(hCenter.sx, hCenter.sy, rx, ry, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = `rgba(${domeRgb}, 0.45)`;
    ctx.lineWidth = 1.6;
    ctx.stroke();

    // Gyral sulcus contour ribbons.
    ctx.strokeStyle = "rgba(74, 34, 34, 0.48)";
    ctx.lineWidth = 2.0;
    for (let g = -2; g <= 2; g += 1) {
      ctx.beginPath();
      ctx.moveTo(hCenter.sx - rx * 0.65, hCenter.sy + g * ry * 0.26);
      ctx.bezierCurveTo(
        hCenter.sx - rx * 0.15,
        hCenter.sy + g * ry * 0.26 - 12,
        hCenter.sx + rx * 0.25,
        hCenter.sy + g * ry * 0.26 + 14,
        hCenter.sx + rx * 0.65,
        hCenter.sy + g * ry * 0.26 - 4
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
      const pState = state.parcelStates[i] || 0;
      const rPx = state.targetMode === "volume_21" ? clamp(pr.scalePx * 0.14, 7, 22) : clamp(pr.scalePx * 0.085, 5, 14);
      ctx.save();
      ctx.beginPath();
      ctx.arc(pr.sx, pr.sy, rPx, 0, Math.PI * 2);
      if (pState >= 2.5 && pState < 3.5) {
        ctx.fillStyle = "rgba(239, 68, 68, 0.86)";
      } else if (pState >= 1.5 && pState < 2.5) {
        ctx.fillStyle = "rgba(245, 158, 11, 0.86)";
      } else if (pState >= 0.5 && pState < 1.5) {
        ctx.fillStyle = "rgba(125, 211, 252, 0.92)";
      } else {
        ctx.fillStyle = t.color || "#38bdf8";
        ctx.globalAlpha = state.targetMode === "volume_21" ? 0.88 : 0.42;
      }
      ctx.fill();
      ctx.lineWidth = pState >= 0.5 ? 2.2 : 1.0;
      ctx.strokeStyle = pState >= 0.5 ? "#ffffff" : "rgba(255,255,255,0.35)";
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
      ctx.fillStyle = state.policy === "non_violent" ? "rgba(56,189,248,0.75)" : "rgba(218,166,154,0.8)";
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

// ---------- 3D Drone & Generic Node Overlay + First-Person Hands & 7 Weapons ----------
function computeDrone3DPos(target, timeSec, reducedMotion) {
  const t = reducedMotion ? 0 : timeSec;
  const ang = (target.phase || 0) + t * (target.speed || 0.25);
  const r = target.orbit_r || 1.38;
  const y = (target.orbit_y || 0) + Math.sin(ang * 2.0) * (reducedMotion ? 0 : 0.08);
  return [Math.cos(ang) * r, y, Math.sin(ang) * r];
}

function drawPreprocDronesAndGenericNodes(ctx, state, mats, width, height) {
  if (state.targetMode !== "preproc_drones" && state.targetMode !== "generic_multi") return [];
  const centerPr = projectPoint3D([0, 0, 0], mats, width, height);
  const hitList = [];
  const items = state.targets
    .map((t, i) => {
      const pos3 =
        state.targetMode === "preproc_drones"
          ? computeDrone3DPos(t, state.timeSec, state.reducedMotion)
          : t.pos || [1.2, 0, 0];
      const pr = projectPoint3D(pos3, mats, width, height);
      return { t, i, pos3, pr };
    })
    .sort((a, b) => b.pr.depth - a.pr.depth);

  for (const item of items) {
    const { t, i, pos3, pr } = item;
    const rating = state.ratingsMap[t.target_id];
    const hovered = state.hoveredIdx === i;
    const col = rating === "FAIL" ? "#ef4444" : rating === "UNCERTAIN" ? "#f59e0b" : t.color || "#38bdf8";
    const size = clamp(pr.scalePx * 0.14, 15, 28);

    // Laser telemetry tether to brain bust.
    ctx.save();
    ctx.strokeStyle = hovered || rating ? col : "rgba(148, 163, 184, 0.26)";
    ctx.lineWidth = hovered ? 1.8 : 1.0;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(centerPr.sx, centerPr.sy);
    ctx.lineTo(pr.sx, pr.sy);
    ctx.stroke();
    ctx.setLineDash([]);

    // Distinct 3D silhouette per artifact drone archetype.
    ctx.translate(pr.sx, pr.sy);
    const spin = state.reducedMotion ? 0 : state.timeSec * 1.4 + i;
    ctx.fillStyle = "rgba(10, 17, 34, 0.88)";
    ctx.strokeStyle = col;
    ctx.lineWidth = hovered ? 2.6 : 1.8;

    const arch = t.archetype || "node";
    if (arch === "crop_frame") {
      ctx.strokeRect(-size * 0.85, -size * 0.85, size * 1.7, size * 1.7);
      ctx.fillRect(-size * 0.55, -size * 0.55, size * 1.1, size * 1.1);
      ctx.strokeStyle = "#fff";
      ctx.beginPath();
      ctx.moveTo(-size, -size * 0.2);
      ctx.lineTo(size, -size * 0.2);
      ctx.stroke();
    } else if (arch === "ghost_rings") {
      ctx.beginPath();
      ctx.arc(-size * 0.24, 0, size * 0.72, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.globalAlpha = 0.65;
      ctx.beginPath();
      ctx.arc(size * 0.30, 0, size * 0.72, 0, Math.PI * 2);
      ctx.stroke();
    } else if (arch === "gyro_jitter") {
      const jit = state.reducedMotion ? 0 : Math.sin(state.timeSec * 18 + i) * 2.2;
      ctx.translate(jit, 0);
      ctx.beginPath();
      ctx.ellipse(0, 0, size * 1.0, size * 0.45, spin, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.ellipse(0, 0, size * 1.0, size * 0.45, -spin, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(0, 0, size * 0.46, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    } else if (arch === "dipole_warp") {
      ctx.beginPath();
      ctx.moveTo(0, -size);
      ctx.lineTo(size * 0.9, 0);
      ctx.lineTo(0, size);
      ctx.lineTo(-size * 0.9, 0);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    } else if (arch === "gibbs_dish") {
      for (const frac of [1.0, 0.68, 0.36]) {
        ctx.beginPath();
        ctx.arc(0, 0, size * frac, 0, Math.PI * 2);
        if (frac === 0.36) ctx.fill();
        ctx.stroke();
      }
    } else {
      ctx.beginPath();
      ctx.arc(0, 0, size * 0.78, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }

    // Lock-on target brackets + crisp label.
    if (hovered || rating) {
      ctx.strokeStyle = "#f8fafc";
      ctx.lineWidth = 1.6;
      const b = size * 1.12;
      ctx.strokeRect(-b, -b, b * 2, b * 2);
    }
    ctx.fillStyle = "#f8fafc";
    ctx.font = "700 10px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(t.target_id, 0, size + 13);
    ctx.restore();

    hitList.push({ index: i, sx: pr.sx, sy: pr.sy, r: size * 1.25, depth: pr.depth, pos3 });
  }
  return hitList;
}

function makeLinearGrad(ctx, x0, y0, x1, y1, stops, fallback) {
  if (typeof ctx.createLinearGradient === "function") {
    const g = ctx.createLinearGradient(x0, y0, x1, y1);
    if (g && typeof g.addColorStop === "function") {
      for (const [pos, col] of stops) g.addColorStop(pos, col);
      return g;
    }
  }
  return fallback;
}

function drawTacticalGlove(ctx, x, y, scale, nv) {
  const cuffGrad = makeLinearGrad(
    ctx,
    x + 6 * scale,
    y + 42 * scale,
    x + 48 * scale,
    y - 10 * scale,
    nv
      ? [[0, "#0f294a"], [0.5, "#1e3a5f"], [1, "#0b1a30"]]
      : [[0, "#111827"], [0.5, "#1f2937"], [1, "#0b0f19"]],
    nv ? "#1e3a5f" : "#1f2937"
  );
  // Forearm sleeve entering from bottom-right edge.
  ctx.fillStyle = cuffGrad;
  ctx.beginPath();
  ctx.moveTo(x - 6 * scale, y + 6 * scale);
  ctx.lineTo(x + 28 * scale, y - 4 * scale);
  ctx.lineTo(x + 62 * scale, y + 64 * scale);
  ctx.lineTo(x + 12 * scale, y + 72 * scale);
  ctx.closePath();
  ctx.fill();

  // Tactile glove cuff band
  ctx.fillStyle = nv ? "#0284c7" : "#374151";
  roundedRectPath(ctx, x - 4 * scale, y + 2 * scale, 34 * scale, 10 * scale, 4 * scale);
  ctx.fill();

  // Sculpted gloved palm & articulated gripping fingers
  const gloveGrad = makeLinearGrad(
    ctx,
    x - 16 * scale,
    y - 18 * scale,
    x + 24 * scale,
    y + 10 * scale,
    nv
      ? [[0, "#38bdf8"], [0.55, "#0284c7"], [1, "#075985"]]
      : [[0, "#4b5563"], [0.5, "#273142"], [1, "#111827"]],
    nv ? "#0ea5e9" : "#334155"
  );
  ctx.fillStyle = gloveGrad;
  roundedRectPath(ctx, x - 16 * scale, y - 16 * scale, 40 * scale, 24 * scale, 7 * scale);
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.22)";
  ctx.lineWidth = 1.1;
  ctx.stroke();

  // Articulated knuckles & wrapped grip fingers
  for (let f = 0; f < 3; f += 1) {
    const fx = x - 13 * scale + f * 9.5 * scale;
    ctx.fillStyle = nv ? "rgba(186, 230, 253, 0.45)" : "rgba(148, 163, 184, 0.28)";
    roundedRectPath(ctx, fx, y - 14 * scale, 7.5 * scale, 11 * scale, 3 * scale);
    ctx.fill();
  }
  // Thumb resting along receiver safety
  ctx.fillStyle = gloveGrad;
  roundedRectPath(ctx, x - 18 * scale, y - 22 * scale, 15 * scale, 8 * scale, 4 * scale);
  ctx.fill();
}

function drawFirstPersonWeapon(ctx, state, width, height) {
  // Completely hide hip-fire weapon while looking through Optical Sniper Scope (ADS)!
  if (state.scoped) {
    return [state.cursorX, state.cursorY];
  }

  const wId = state.equippedWeaponId;
  const nv = state.policy === "non_violent";
  const nx = clamp(state.cursorX / Math.max(1, width) - 0.5, -0.5, 0.5);
  const ny = clamp(state.cursorY / Math.max(1, height) - 0.5, -0.5, 0.5);
  const swayX = state.reducedMotion ? 0 : Math.sin(state.timeSec * 1.9) * 3.8 + nx * -16;
  const swayY = state.reducedMotion ? 0 : Math.cos(state.timeSec * 3.8) * 2.4 + ny * -11;
  const recoil = state.recoil;

  // Perspective anchor in bottom-right pointing diagonally up-left toward reticle!
  const scale = clamp(Math.min(width, height) / 410, 0.78, 1.16);
  const aimYaw = -0.56 + nx * 0.22 - ny * 0.14;
  const kickBack = recoil * 24 * scale;
  const kickPitch = recoil * 0.16;

  const baseX = width * 0.80 + swayX + Math.cos(aimYaw) * kickBack;
  const baseY = height * 0.99 + swayY + Math.sin(aimYaw) * -kickBack + recoil * 10 * scale;

  ctx.save();
  ctx.translate(baseX, baseY);
  // First-person angled perspective transform (pointing diagonally up-left toward crosshair).
  ctx.rotate(aimYaw + kickPitch);
  ctx.scale(scale, scale);

  const steelGrad = makeLinearGrad(
    ctx,
    -150,
    -26,
    -150,
    18,
    [[0, "#94a3b8"], [0.22, "#475569"], [0.58, "#1e293b"], [1, "#0b1120"]],
    "#334155"
  );
  const darkMetal = makeLinearGrad(
    ctx,
    -120,
    -22,
    -120,
    20,
    [[0, "#475569"], [0.35, "#1e293b"], [1, "#090e1a"]],
    "#1e293b"
  );
  const barrelGrad = makeLinearGrad(
    ctx,
    -170,
    -10,
    -170,
    6,
    [[0, "#e2e8f0"], [0.35, "#64748b"], [0.75, "#1e293b"], [1, "#0f172a"]],
    "#64748b"
  );

  let muzzleLocal = [-135, -12];

  if (wId === "pistol") {
    // Angled Tactical Pistol / Amber Clinical Caution Probe
    // Support hand cupping grip
    drawTacticalGlove(ctx, -18, 16, 0.82, nv);
    // Perspective tapered slide (wider near camera, narrower toward front sight)
    ctx.fillStyle = nv
      ? makeLinearGrad(ctx, -95, -24, -95, 6, [[0, "#fde68a"], [0.35, "#f59e0b"], [1, "#92400e"]], "#f59e0b")
      : steelGrad;
    ctx.beginPath();
    ctx.moveTo(22, -26);
    ctx.lineTo(-94, -18);
    ctx.lineTo(-96, -2);
    ctx.lineTo(24, 2);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.lineWidth = 1.1;
    ctx.stroke();

    // Top brushed bevel highlight & slide serrations
    ctx.fillStyle = "rgba(248, 250, 252, 0.32)";
    ctx.beginPath();
    ctx.moveTo(18, -24);
    ctx.lineTo(-90, -17);
    ctx.lineTo(-90, -12);
    ctx.lineTo(18, -17);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(15,23,42,0.55)";
    ctx.lineWidth = 1.5;
    for (let s = 0; s < 5; s += 1) {
      ctx.beginPath();
      ctx.moveTo(10 - s * 6, -20);
      ctx.lineTo(8 - s * 6, -4);
      ctx.stroke();
    }

    // Ejection port + glowing tritium amber iron sights
    ctx.fillStyle = "#090d16";
    ctx.fillRect(-38, -17, 20, 6);
    ctx.fillStyle = "#f59e0b";
    ctx.fillRect(-92, -22, 6, 4);
    ctx.fillRect(10, -29, 7, 4);
    // Polymer lower frame & trigger guard
    ctx.fillStyle = "#111827";
    ctx.beginPath();
    ctx.moveTo(16, 0);
    ctx.lineTo(-82, -2);
    ctx.lineTo(-76, 8);
    ctx.lineTo(14, 14);
    ctx.closePath();
    ctx.fill();
    drawTacticalGlove(ctx, 6, 22, 0.92, nv);
    muzzleLocal = [-98, -10];
  } else if (wId === "rifle") {
    const isAK = !nv && state.rifleVariant === "ak47";
    // Forward support hand holding handguard
    drawTacticalGlove(ctx, -64, 16, 0.84, nv);

    if (isAK) {
      // AK-47: Stamped dark steel receiver + warm walnut wood furniture + curved banana mag + hooded front sight post!
      const walnutGrad = makeLinearGrad(
        ctx,
        -118,
        -16,
        -118,
        14,
        [[0, "#d97706"], [0.35, "#b45309"], [0.72, "#78350f"], [1, "#451a03"]],
        "#9a5828"
      );
      // Curved steel banana magazine
      ctx.fillStyle = makeLinearGrad(ctx, -56, 8, -32, 66, [[0, "#475569"], [0.5, "#1e293b"], [1, "#0f172a"]], "#1e293b");
      ctx.beginPath();
      ctx.moveTo(-48, 4);
      ctx.lineTo(-26, 6);
      ctx.quadraticCurveTo(-36, 42, -58, 66);
      ctx.lineTo(-76, 58);
      ctx.quadraticCurveTo(-56, 36, -48, 4);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "rgba(255,255,255,0.14)";
      ctx.lineWidth = 1;
      ctx.stroke();

      // Buttstock (walnut) & stamped steel receiver
      ctx.fillStyle = walnutGrad;
      ctx.beginPath();
      ctx.moveTo(20, -18);
      ctx.lineTo(74, -8);
      ctx.lineTo(70, 26);
      ctx.lineTo(14, 12);
      ctx.closePath();
      ctx.fill();

      ctx.fillStyle = darkMetal;
      ctx.beginPath();
      ctx.moveTo(24, -22);
      ctx.lineTo(-64, -18);
      ctx.lineTo(-64, 8);
      ctx.lineTo(24, 12);
      ctx.closePath();
      ctx.fill();
      // Receiver dust-cover metallic highlight
      ctx.fillStyle = "rgba(226, 232, 240, 0.22)";
      ctx.fillRect(-58, -17, 74, 4);

      // Warm walnut handguard + upper gas tube
      ctx.fillStyle = walnutGrad;
      ctx.beginPath();
      ctx.moveTo(-64, -14);
      ctx.lineTo(-124, -11);
      ctx.lineTo(-122, 6);
      ctx.lineTo(-64, 7);
      ctx.closePath();
      ctx.fill();
      // Woodgrain specular streak
      ctx.strokeStyle = "rgba(254, 215, 170, 0.34)";
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(-68, -9);
      ctx.lineTo(-118, -7);
      ctx.stroke();

      // Upper gas tube + steel barrel + hooded front sight post + slanted muzzle brake
      ctx.fillStyle = barrelGrad;
      ctx.fillRect(-144, -15, 22, 5);
      ctx.fillRect(-176, -8, 54, 8);
      // Hooded AK front sight post
      ctx.fillStyle = "#334155";
      ctx.beginPath();
      ctx.moveTo(-162, -8);
      ctx.lineTo(-156, -24);
      ctx.lineTo(-149, -24);
      ctx.lineTo(-145, -8);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#f97316";
      ctx.fillRect(-154, -22, 3, 6);
      // Slant brake
      ctx.fillStyle = "#94a3b8";
      ctx.beginPath();
      ctx.moveTo(-176, -9);
      ctx.lineTo(-188, -10);
      ctx.lineTo(-184, 1);
      ctx.lineTo(-176, 1);
      ctx.closePath();
      ctx.fill();
      muzzleLocal = [-190, -5];
    } else if (nv) {
      // Non-Violent Clinical Laser Collimator
      const labGrad = makeLinearGrad(ctx, -160, -22, -160, 14, [[0, "#fda4af"], [0.4, "#e11d48"], [1, "#881337"]], "#be123c");
      ctx.fillStyle = labGrad;
      ctx.beginPath();
      ctx.moveTo(32, -24);
      ctx.lineTo(-148, -14);
      ctx.lineTo(-148, 4);
      ctx.lineTo(32, 12);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "#fecdd3";
      ctx.lineWidth = 1.2;
      ctx.stroke();
      // Focusing emitter rings
      ctx.fillStyle = "#38bdf8";
      for (let r = 0; r < 3; r += 1) {
        ctx.fillRect(-144 + r * 14, -15, 4, 20);
      }
      muzzleLocal = [-156, -5];
    } else {
      // M15 Tactical Carbine: Matte carbon quad-rail + glowing cyan/red holographic optic!
      // Straight polymer mag
      ctx.fillStyle = "#111827";
      ctx.beginPath();
      ctx.moveTo(-42, 6);
      ctx.lineTo(-22, 6);
      ctx.lineTo(-28, 52);
      ctx.lineTo(-48, 50);
      ctx.closePath();
      ctx.fill();

      // Matte carbon upper/lower receiver
      ctx.fillStyle = darkMetal;
      ctx.beginPath();
      ctx.moveTo(32, -22);
      ctx.lineTo(-68, -19);
      ctx.lineTo(-68, 9);
      ctx.lineTo(32, 13);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "rgba(148,163,184,0.28)";
      ctx.lineWidth = 1;
      ctx.stroke();

      // Quad-rail handguard with vented heat slots & Picatinny notches
      ctx.fillStyle = steelGrad;
      ctx.beginPath();
      ctx.moveTo(-68, -18);
      ctx.lineTo(-140, -14);
      ctx.lineTo(-140, 6);
      ctx.lineTo(-68, 8);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#090e1a";
      for (let v = 0; v < 5; v += 1) {
        ctx.fillRect(-78 - v * 12, -10, 7, 6);
        // Top Picatinny rail teeth
        ctx.fillRect(-78 - v * 12, -20, 5, 3);
      }

      // Tapered barrel + multi-port muzzle flash hider
      ctx.fillStyle = barrelGrad;
      ctx.fillRect(-182, -8, 44, 7);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillRect(-190, -10, 10, 11);

      // Glowing Holographic Optic Housing (cyan/red reticle glass)
      ctx.fillStyle = "#0f172a";
      roundedRectPath(ctx, -38, -42, 42, 22, 4);
      ctx.fill();
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.fillStyle = "rgba(56, 189, 248, 0.28)";
      ctx.fillRect(-33, -38, 32, 14);
      // Glowing holographic red-dot center
      ctx.fillStyle = "#ef4444";
      ctx.beginPath();
      ctx.arc(-17, -31, 3.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "rgba(239, 68, 68, 0.7)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(-17, -31, 6.5, 0, Math.PI * 2);
      ctx.stroke();
      muzzleLocal = [-194, -5];
    }
    drawTacticalGlove(ctx, 10, 22, 0.94, nv);
  } else if (wId === "sniper") {
    // Optical Sniper Rifle: Long fluted barrel + folded twin bipod + high-mount scope with lens glint!
    drawTacticalGlove(ctx, -68, 16, 0.84, nv);

    // Folded twin bipod legs tucked below forend
    ctx.strokeStyle = "#64748b";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(-124, 6);
    ctx.lineTo(-162, 18);
    ctx.moveTo(-120, 8);
    ctx.lineTo(-154, 24);
    ctx.stroke();

    // Precision chassis stock & receiver
    ctx.fillStyle = nv
      ? makeLinearGrad(ctx, -90, -20, -90, 12, [[0, "#38bdf8"], [0.5, "#0284c7"], [1, "#0c4a6e"]], "#0284c7")
      : darkMetal;
    ctx.beginPath();
    ctx.moveTo(42, -20);
    ctx.lineTo(-116, -15);
    ctx.lineTo(-116, 7);
    ctx.lineTo(42, 13);
    ctx.closePath();
    ctx.fill();

    // Bolt-action handle gleaming on right side
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(-4, -8);
    ctx.lineTo(4, 6);
    ctx.stroke();
    ctx.fillStyle = "#cbd5e1";
    ctx.beginPath();
    ctx.arc(5, 8, 4.5, 0, Math.PI * 2);
    ctx.fill();

    // Long match-grade fluted barrel + side-ported muzzle brake
    ctx.fillStyle = barrelGrad;
    ctx.beginPath();
    ctx.moveTo(-114, -12);
    ctx.lineTo(-206, -9);
    ctx.lineTo(-206, -2);
    ctx.lineTo(-114, 1);
    ctx.closePath();
    ctx.fill();
    // Fluting groove line
    ctx.strokeStyle = "rgba(15, 23, 42, 0.65)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(-118, -6);
    ctx.lineTo(-200, -5);
    ctx.stroke();
    // Oversized rectangular muzzle brake
    ctx.fillStyle = "#38bdf8";
    roundedRectPath(ctx, -220, -13, 18, 15, 2);
    ctx.fill();
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(-216, -10, 4, 9);
    ctx.fillRect(-209, -10, 4, 9);

    // High-mount variable telescopic scope + rings + shimmering cyan-emerald objective glint
    ctx.fillStyle = "#334155";
    ctx.fillRect(-68, -22, 8, 8);
    ctx.fillRect(-22, -23, 8, 8);
    const scopeGrad = makeLinearGrad(ctx, -104, -46, -104, -22, [[0, "#64748b"], [0.35, "#1e293b"], [1, "#020617"]], "#0f172a");
    ctx.fillStyle = scopeGrad;
    ctx.beginPath();
    ctx.moveTo(4, -44);
    ctx.lineTo(-102, -48);
    ctx.lineTo(-102, -22);
    ctx.lineTo(4, -24);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 1.5;
    ctx.stroke();
    // Elevation turret + glowing objective lens glint
    ctx.fillStyle = "#475569";
    ctx.fillRect(-48, -53, 14, 7);
    const lensGlow = ctx.createRadialGradient(-102, -35, 2, -102, -35, 13);
    if (lensGlow && typeof lensGlow.addColorStop === "function") {
      lensGlow.addColorStop(0, "rgba(224, 242, 254, 0.95)");
      lensGlow.addColorStop(0.45, "rgba(56, 189, 248, 0.72)");
      lensGlow.addColorStop(1, "rgba(56, 189, 248, 0)");
      ctx.fillStyle = lensGlow;
    } else {
      ctx.fillStyle = "#38bdf8";
    }
    ctx.beginPath();
    ctx.arc(-102, -35, 12, 0, Math.PI * 2);
    ctx.fill();
    drawTacticalGlove(ctx, 12, 22, 0.94, nv);
    muzzleLocal = [-224, -6];
  } else if (wId === "bazooka") {
    // Tapered Shoulder-Fired Rocket Launcher / Magnetic Containment Pod
    const tubeGrad = makeLinearGrad(
      ctx,
      -165,
      -34,
      -165,
      14,
      nv
        ? [[0, "#38bdf8"], [0.4, "#0369a1"], [1, "#082f49"]]
        : [[0, "#6b7d5c"], [0.35, "#3f4f3c"], [0.8, "#263124"], [1, "#141a13"]],
      nv ? "#0369a1" : "#3f4f3c"
    );
    ctx.fillStyle = tubeGrad;
    ctx.beginPath();
    ctx.moveTo(48, -36);
    ctx.lineTo(-162, -26);
    ctx.lineTo(-162, 8);
    ctx.lineTo(48, 16);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.lineWidth = 1.2;
    ctx.stroke();
    // Muzzle blast collar + hazard orange band + visible warhead nose
    ctx.fillStyle = nv ? "#7dd3fc" : "#f97316";
    ctx.fillRect(-162, -26, 14, 34);
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(-114, -27, 10, 35);
    ctx.fillStyle = nv ? "#bae6fd" : "#ef4444";
    ctx.beginPath();
    ctx.moveTo(-162, -21);
    ctx.lineTo(-182, -9);
    ctx.lineTo(-162, 3);
    ctx.closePath();
    ctx.fill();
    // Side iron-ring optical sight
    ctx.strokeStyle = nv ? "#7dd3fc" : "#fb923c";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(-84, -36, 9, 0, Math.PI * 2);
    ctx.stroke();
    drawTacticalGlove(ctx, -32, 20, 0.92, nv);
    muzzleLocal = [-186, -9];
  } else if (wId === "tank") {
    // Armored Tank Turret Cannon / Cryo-Freeze Chamber
    const armorGrad = makeLinearGrad(
      ctx,
      -120,
      -34,
      -120,
      24,
      nv
        ? [[0, "#67e8f9"], [0.4, "#0e7490"], [1, "#083344"]]
        : [[0, "#9ca3af"], [0.35, "#4b5563"], [0.8, "#1f2937"], [1, "#111827"]],
      nv ? "#0e7490" : "#374151"
    );
    // Chamfered reactive armor turret mantlet
    ctx.fillStyle = armorGrad;
    ctx.beginPath();
    ctx.moveTo(56, -38);
    ctx.lineTo(-82, -32);
    ctx.lineTo(-96, -16);
    ctx.lineTo(-96, 16);
    ctx.lineTo(56, 26);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.lineWidth = 1.4;
    ctx.stroke();
    // Heavy main cannon barrel + cylindrical bore evacuator + muzzle brake
    ctx.fillStyle = barrelGrad;
    ctx.beginPath();
    ctx.moveTo(-90, -18);
    ctx.lineTo(-206, -13);
    ctx.lineTo(-206, 5);
    ctx.lineTo(-90, 10);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = armorGrad;
    roundedRectPath(ctx, -158, -21, 34, 34, 6);
    ctx.fill();
    ctx.fillStyle = nv ? "#cffafe" : "#eab308";
    ctx.fillRect(-212, -16, 12, 24);
    drawTacticalGlove(ctx, 10, 26, 0.92, nv);
    muzzleLocal = [-216, -4];
  } else if (wId === "torpedo") {
    // Pressurized Naval Torpedo Pod / Ultrasonic Wash Wave
    const hydroGrad = makeLinearGrad(ctx, -160, -30, -160, 16, [[0, "#38bdf8"], [0.25, "#0f172a"], [0.8, "#020617"], [1, "#083344"]], "#0f172a");
    ctx.fillStyle = hydroGrad;
    ctx.beginPath();
    ctx.moveTo(44, -32);
    ctx.lineTo(-162, -24);
    ctx.lineTo(-162, 10);
    ctx.lineTo(44, 18);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 2;
    ctx.stroke();
    // Glowing cyan cavitation coils
    for (let ring = 0; ring < 4; ring += 1) {
      ctx.fillStyle = ring % 2 === 0 ? "#22d3ee" : "#0891b2";
      ctx.fillRect(-146 + ring * 26, -24, 6, 35);
    }
    drawTacticalGlove(ctx, -16, 22, 0.92, nv);
    muzzleLocal = [-172, -7];
  } else {
    // F-35 Tactical Target Designator Console / Orbital Clean-Sweep Controller
    const padGrad = makeLinearGrad(ctx, -78, -54, 24, 20, [[0, "#334155"], [0.5, "#1e293b"], [1, "#090e1a"]], "#1e293b");
    ctx.fillStyle = padGrad;
    roundedRectPath(ctx, -84, -52, 106, 72, 9);
    ctx.fill();
    ctx.strokeStyle = nv ? "#38bdf8" : "#ec4899";
    ctx.lineWidth = 2;
    ctx.stroke();
    // Live targeting radar screen
    ctx.fillStyle = nv ? "rgba(14, 165, 233, 0.22)" : "rgba(236, 72, 153, 0.22)";
    ctx.fillRect(-74, -42, 86, 44);
    ctx.strokeStyle = nv ? "#7dd3fc" : "#f472b6";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.arc(-31, -20, 14, 0, Math.PI * 2);
    ctx.moveTo(-50, -20);
    ctx.lineTo(-12, -20);
    ctx.moveTo(-31, -38);
    ctx.lineTo(-31, -2);
    ctx.stroke();
    // Glowing top laser designator emitter diode
    ctx.fillStyle = nv ? "#38bdf8" : "#f43f5e";
    ctx.beginPath();
    ctx.arc(-78, -52, 5, 0, Math.PI * 2);
    ctx.fill();
    drawTacticalGlove(ctx, 10, 22, 0.92, nv);
    muzzleLocal = [-78, -54];
  }

  // Dynamic multi-layered muzzle flash bloom
  if (state.muzzleFlash > 0.05) {
    const rad = 26 + state.muzzleFlash * 50;
    const fg = ctx.createRadialGradient(muzzleLocal[0], muzzleLocal[1], 2, muzzleLocal[0], muzzleLocal[1], rad);
    if (fg && typeof fg.addColorStop === "function") {
      fg.addColorStop(0, "#ffffff");
      fg.addColorStop(0.32, nv ? "rgba(56, 189, 248, 0.92)" : "rgba(254, 240, 138, 0.95)");
      fg.addColorStop(0.68, nv ? "rgba(14, 165, 233, 0.45)" : "rgba(249, 115, 22, 0.55)");
      fg.addColorStop(1, "rgba(249, 115, 22, 0)");
      ctx.fillStyle = fg;
    } else {
      ctx.fillStyle = nv ? "#38bdf8" : "#fde047";
    }
    ctx.beginPath();
    ctx.arc(muzzleLocal[0], muzzleLocal[1], rad, 0, Math.PI * 2);
    ctx.fill();
  }

  ctx.restore();

  // Transform muzzleLocal back to viewport screen coordinates so tracers start cleanly at barrel tip!
  const ang = aimYaw + kickPitch;
  const c = Math.cos(ang);
  const s = Math.sin(ang);
  const mx = baseX + (muzzleLocal[0] * c - muzzleLocal[1] * s) * scale;
  const my = baseY + (muzzleLocal[0] * s + muzzleLocal[1] * c) * scale;
  return [mx, my];
}

function drawWalkieTalkieProp(ctx, state, width, height) {
  const lift = state.walkieLift;
  const x = 16;
  const y = height - 66 - lift * 64;
  const w = 68;
  const h = 92;

  ctx.save();
  ctx.translate(x, y);

  // Antenna
  ctx.strokeStyle = "#94a3b8";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(14, 0);
  ctx.lineTo(14, -26 - lift * 8);
  ctx.stroke();

  // Radio chassis
  ctx.fillStyle = "#0f172a";
  ctx.strokeStyle = state.isRecording ? "#ef4444" : "rgba(148, 163, 184, 0.45)";
  ctx.lineWidth = state.isRecording ? 2.2 : 1.4;
  roundedRectPath(ctx, 0, 0, w, h, 9);
  ctx.fill();
  ctx.stroke();

  // TX LED
  ctx.fillStyle = state.isRecording ? "#ef4444" : "#10b981";
  ctx.beginPath();
  ctx.arc(54, 12, 4.5, 0, Math.PI * 2);
  ctx.fill();
  if (state.isRecording) {
    ctx.fillStyle = "rgba(239, 68, 68, 0.35)";
    ctx.beginPath();
    ctx.arc(54, 12, 10, 0, Math.PI * 2);
    ctx.fill();
  }

  // Real-time VU Waveform LCD
  ctx.fillStyle = "#040812";
  ctx.fillRect(8, 22, w - 16, 26);
  ctx.strokeStyle = state.isRecording ? "#f97316" : "#38bdf8";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  const bars = state.vuHistory;
  for (let i = 0; i < bars.length; i += 1) {
    const bx = 10 + (i / Math.max(1, bars.length - 1)) * (w - 20);
    const amp = state.isRecording ? clamp(bars[i] * 26, 1.5, 11) : 1.5;
    const by = 35 + (i % 2 === 0 ? -amp : amp);
    if (i === 0) ctx.moveTo(bx, by);
    else ctx.lineTo(bx, by);
  }
  ctx.stroke();

  // Speaker grille + status text
  ctx.fillStyle = "#cbd5e1";
  ctx.font = "700 9px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(state.isRecording ? `TX ${state.recElapsedSec.toFixed(1)}s` : "RADIO [T]", w / 2, 64);

  ctx.restore();
}

function drawSniperOpticalScope(ctx, sourceCanvas, state, width, height) {
  if (!state.scoped) return;
  const cx = state.cursorX;
  const cy = state.cursorY;
  const scopeR = Math.min(width, height) * 0.31;
  const zoom = 3.5;

  ctx.save();
  // Peripheral darkened optical vignette.
  ctx.fillStyle = "rgba(2, 6, 15, 0.78)";
  ctx.beginPath();
  ctx.rect(0, 0, width, height);
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2, true);
  ctx.fill();

  // 3.5x magnified lens sampling the rendered 3D viewport.
  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2);
  ctx.clip();
  const srcW = sourceCanvas.width;
  const srcH = sourceCanvas.height;
  const dprX = srcW / Math.max(1, width);
  const dprY = srcH / Math.max(1, height);
  const sampleW = (scopeR * 2) / zoom;
  const sampleH = (scopeR * 2) / zoom;
  try {
    ctx.drawImage(
      sourceCanvas,
      (cx - sampleW / 2) * dprX,
      (cy - sampleH / 2) * dprY,
      sampleW * dprX,
      sampleH * dprY,
      cx - scopeR,
      cy - scopeR,
      scopeR * 2,
      scopeR * 2
    );
  } catch (_err) {
    // Ignore drawImage errors on 0-sized canvas.
  }

  // Subtle green/cyan night-optic tint + mil-dot stadia.
  ctx.fillStyle = state.xrayActive ? "rgba(14, 165, 233, 0.08)" : "rgba(16, 185, 129, 0.05)";
  ctx.fillRect(cx - scopeR, cy - scopeR, scopeR * 2, scopeR * 2);

  ctx.strokeStyle = "rgba(125, 211, 252, 0.85)";
  ctx.lineWidth = 1.1;
  ctx.beginPath();
  ctx.moveTo(cx - scopeR, cy);
  ctx.lineTo(cx - 8, cy);
  ctx.moveTo(cx + 8, cy);
  ctx.lineTo(cx + scopeR, cy);
  ctx.moveTo(cx, cy - scopeR);
  ctx.lineTo(cx, cy - 8);
  ctx.moveTo(cx, cy + 8);
  ctx.lineTo(cx, cy + scopeR);
  ctx.stroke();

  // Mil-dot ticks
  for (let m = -3; m <= 3; m += 1) {
    if (m === 0) continue;
    const off = m * (scopeR * 0.22);
    ctx.beginPath();
    ctx.arc(cx + off, cy, 2, 0, Math.PI * 2);
    ctx.arc(cx, cy + off, 2, 0, Math.PI * 2);
    ctx.fillStyle = "#38bdf8";
    ctx.fill();
  }
  ctx.fillStyle = "#ef4444";
  ctx.beginPath();
  ctx.arc(cx, cy, 2.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // Lens bevel ring + high-contrast dark translucent telemetry pills.
  ctx.strokeStyle = "#38bdf8";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2);
  ctx.stroke();

  // Top optic pill (dark translucent backing so text stays 100% readable over bright X-Ray lens)
  const tag = state.xrayActive ? "OPTIC 3.5x · X-RAY ISOLATION" : "OPTIC 3.5x · PINPOINT LOCK";
  ctx.font = "700 9.5px monospace";
  const tagW = Math.min(width - 16, ctx.measureText(tag).width + 18);
  const tagX = clamp(cx - tagW / 2, 8, width - tagW - 8);
  const tagY = clamp(cy - scopeR - 22, 6, height - 30);
  ctx.fillStyle = "rgba(4, 10, 22, 0.88)";
  ctx.strokeStyle = "rgba(56, 189, 248, 0.65)";
  ctx.lineWidth = 1.2;
  roundedRectPath(ctx, tagX, tagY, tagW, 18, 9);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#bae6fd";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(tag, tagX + tagW / 2, tagY + 9);

  // Bottom full target parcel readout pill (auto-fits width/font so ZERO text clipping!)
  if (state.hoveredTarget) {
    const t = state.hoveredTarget;
    const rating = state.ratingsMap[t.target_id];
    const statusSuffix = rating ? ` [${rating}]` : "";
    const lockLine = `${t.target_id} · ${t.label}${statusSuffix}`;
    let fontSize = 9.5;
    ctx.font = `700 ${fontSize}px monospace`;
    let textW = ctx.measureText(lockLine).width;
    const maxPillW = Math.max(120, width - 20);
    while (textW + 18 > maxPillW && fontSize > 7.5) {
      fontSize -= 0.5;
      ctx.font = `700 ${fontSize}px monospace`;
      textW = ctx.measureText(lockLine).width;
    }
    const pillW = Math.min(maxPillW, textW + 18);
    const pillX = clamp(cx - pillW / 2, 8, width - pillW - 8);
    const pillY = clamp(cy + scopeR + 6, 26, height - 24);
    ctx.fillStyle = "rgba(4, 10, 22, 0.92)";
    ctx.strokeStyle = rating === "FAIL" ? "#ef4444" : rating === "UNCERTAIN" ? "#f59e0b" : "#38bdf8";
    ctx.lineWidth = 1.3;
    roundedRectPath(ctx, pillX, pillY, pillW, 19, 9);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = rating === "FAIL" ? "#fecaca" : rating === "UNCERTAIN" ? "#fde68a" : "#e0f2fe";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(lockLine, pillX + pillW / 2, pillY + 9.5);
  }
  ctx.restore();
}

function drawAnatomicalCompass(ctx, mats, width, height) {
  const axes = [
    { label: "L", pos: [-1.18, 0, 0], color: "#60a5fa" },
    { label: "R", pos: [1.18, 0, 0], color: "#f472b6" },
    { label: "A", pos: [0, 0, 1.38], color: "#34d399" },
    { label: "P", pos: [0, 0, -1.38], color: "#94a3b8" },
    { label: "S", pos: [0, 1.08, 0], color: "#fde047" },
    { label: "I", pos: [0, -1.02, 0], color: "#94a3b8" },
  ];
  ctx.save();
  ctx.font = "700 10px monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  for (const ax of axes) {
    const pr = projectPoint3D(ax.pos, mats, width, height);
    if (pr.sx < 14 || pr.sx > width - 14 || pr.sy < 14 || pr.sy > height - 24) continue;
    ctx.globalAlpha = clamp(1.15 - pr.depth * 0.16, 0.25, 0.85);
    ctx.fillStyle = ax.color;
    ctx.fillText(ax.label, pr.sx, pr.sy);
  }
  ctx.restore();
}

function drawHeavySpecialVfx(ctx, state, width, height) {
  const fx = state.heavyFx;
  if (!fx || fx.age >= fx.duration) return;
  const p = clamp(fx.age / fx.duration, 0, 1);
  const nv = state.policy === "non_violent";
  const mz = state.lastMuzzlePos || [width * 0.72, height * 0.84];

  ctx.save();
  if (fx.weaponId === "f35") {
    // Ground-lock laser designator beam from Walkie-Talkie / designator + rotating target lock reticle!
    if (p < 0.72) {
      const beamAlpha = 1.0 - p * 0.8;
      ctx.strokeStyle = nv ? `rgba(56, 189, 248, ${beamAlpha})` : `rgba(244, 63, 94, ${beamAlpha})`;
      ctx.lineWidth = 2.0;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.moveTo(48, height - 118);
      ctx.lineTo(fx.tx, fx.ty);
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(fx.tx, fx.ty);
      ctx.stroke();
      ctx.setLineDash([]);

      const lr = 28 * (1 - p * 0.35);
      ctx.save();
      ctx.translate(fx.tx, fx.ty);
      ctx.rotate(p * 3.2);
      ctx.strokeStyle = nv ? "#38bdf8" : "#f43f5e";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(0, 0, lr, 0, Math.PI * 2);
      ctx.moveTo(-lr - 12, 0);
      ctx.lineTo(lr + 12, 0);
      ctx.moveTo(0, -lr - 12);
      ctx.lineTo(0, lr + 12);
      ctx.stroke();
      ctx.restore();
    }

    // Supersonic swept delta-wing F-35 flyover with twin afterburners & wingtip vortex contrails!
    const jetX = lerp(-90, width + 120, p);
    const jetY = lerp(height * 0.25, height * 0.08, p);
    const jetAng = Math.atan2(height * -0.17, width + 210);

    // Twin wingtip vortex contrails
    ctx.strokeStyle = "rgba(226, 232, 240, 0.42)";
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(jetX - 210, jetY + 12);
    ctx.lineTo(jetX - 18, jetY - 14);
    ctx.moveTo(jetX - 210, jetY + 40);
    ctx.lineTo(jetX - 18, jetY + 16);
    ctx.stroke();

    // Triple guided missile salvo diving with glowing smoke trails + impact shockwave
    for (let s = 0; s < 3; s += 1) {
      const sp = clamp((p - 0.12 - s * 0.08) / 0.40, 0, 1);
      if (sp > 0 && sp < 1) {
        const mx = lerp(jetX - 20, fx.tx + (s - 1) * 28, sp);
        const my = lerp(jetY + 10, fx.ty + (s - 1) * 14, sp);
        ctx.strokeStyle = nv ? "rgba(125, 211, 252, 0.78)" : "rgba(253, 224, 71, 0.9)";
        ctx.lineWidth = 3.0;
        ctx.beginPath();
        ctx.moveTo(mx - 22, my - 18);
        ctx.lineTo(mx, my);
        ctx.stroke();
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(mx, my, 3.2, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // Impact shockwave ring after missiles land
    if (p > 0.42) {
      const bp = clamp((p - 0.42) / 0.58, 0, 1);
      const rad = bp * Math.min(width, height) * 0.54;
      ctx.strokeStyle = nv ? `rgba(56, 189, 248, ${1 - bp})` : `rgba(249, 115, 22, ${1 - bp})`;
      ctx.lineWidth = 4 * (1 - bp) + 1;
      ctx.beginPath();
      ctx.arc(fx.tx, fx.ty, rad, 0, Math.PI * 2);
      ctx.stroke();
    }

    // Detailed swept delta-wing F-35 Lightning II silhouette + glowing twin afterburner plumes
    ctx.save();
    ctx.translate(jetX, jetY);
    ctx.rotate(jetAng);
    // Twin glowing afterburner plumes
    const flameLen = 28 + Math.sin(p * 60) * 7;
    ctx.fillStyle = nv ? "rgba(56, 189, 248, 0.88)" : "rgba(249, 115, 22, 0.92)";
    ctx.beginPath();
    ctx.moveTo(-24, -5);
    ctx.lineTo(-24 - flameLen, -3);
    ctx.lineTo(-24, -1);
    ctx.moveTo(-24, 1);
    ctx.lineTo(-24 - flameLen, 3);
    ctx.lineTo(-24, 5);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#e0f2fe";
    ctx.fillRect(-32, -3.5, 9, 7);

    // Swept stealth fuselage & delta wings + twin tail stabilizers
    ctx.fillStyle = nv ? "#38bdf8" : "#cbd5e1";
    ctx.beginPath();
    ctx.moveTo(36, 0);
    ctx.lineTo(12, -5);
    ctx.lineTo(-10, -24);
    ctx.lineTo(-18, -22);
    ctx.lineTo(-14, -7);
    ctx.lineTo(-26, -12);
    ctx.lineTo(-28, -5);
    ctx.lineTo(-24, 0);
    ctx.lineTo(-28, 5);
    ctx.lineTo(-26, 12);
    ctx.lineTo(-14, 7);
    ctx.lineTo(-18, 22);
    ctx.lineTo(-10, 24);
    ctx.lineTo(12, 5);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#475569";
    ctx.lineWidth = 1;
    ctx.stroke();
    // Golden-tinted stealth cockpit canopy glint
    ctx.fillStyle = "#fbbf24";
    ctx.beginPath();
    ctx.ellipse(14, 0, 7, 2.5, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  } else if (fx.weaponId === "torpedo") {
    // Hydro-cavitation torpedo wake with bubble rings + expanding naval sonar shockwaves!
    const streakT = clamp(p / 0.44, 0, 1);
    const sx = lerp(mz[0], fx.tx, streakT);
    const sy = lerp(mz[1], fx.ty, streakT);
    if (streakT < 1) {
      ctx.strokeStyle = "rgba(34, 211, 238, 0.85)";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(sx, sy);
      ctx.stroke();
      // Cavitation bubble wake rings along trajectory
      for (let b = 1; b <= 6; b += 1) {
        const bt = streakT * (b / 7);
        const bx = lerp(mz[0], fx.tx, bt);
        const by = lerp(mz[1], fx.ty, bt);
        ctx.strokeStyle = `rgba(165, 243, 252, ${0.7 - bt * 0.4})`;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.arc(bx, by, 3 + (1 - bt) * 8, 0, Math.PI * 2);
        ctx.stroke();
      }
      // Sleek torpedo warhead nose
      ctx.fillStyle = "#e0f2fe";
      ctx.beginPath();
      ctx.arc(sx, sy, 5, 0, Math.PI * 2);
      ctx.fill();
    }
    const r = p * Math.max(width, height) * 0.62;
    for (const scaleR of [1.0, 0.68, 0.38]) {
      ctx.strokeStyle = `rgba(6, 182, 212, ${(1 - p) * scaleR})`;
      ctx.lineWidth = 4 * (1 - p) + 1;
      ctx.beginPath();
      ctx.arc(fx.tx, fx.ty, r * scaleR, 0, Math.PI * 2);
      ctx.stroke();
    }
  } else if (fx.weaponId === "bazooka") {
    // Bazooka: glowing muzzle backblast + smoke-trailed rocket warhead + fiery detonation!
    if (p < 0.25) {
      const bf = 1 - p / 0.25;
      ctx.fillStyle = nv ? `rgba(125, 211, 252, ${bf * 0.65})` : `rgba(251, 146, 60, ${bf * 0.72})`;
      ctx.beginPath();
      ctx.arc(width * 0.88, height * 0.96, 46 * bf, 0, Math.PI * 2);
      ctx.fill();
    }
    if (p < 0.38) {
      const rt = p / 0.38;
      const rx = lerp(mz[0], fx.tx, rt);
      const ry = lerp(mz[1], fx.ty, rt);
      // Billowing smoke plume puffs
      for (let s = 0; s < 7; s += 1) {
        const st = rt * (s / 7);
        const sx = lerp(mz[0], fx.tx, st);
        const sy = lerp(mz[1], fx.ty, st);
        ctx.fillStyle = nv ? "rgba(186, 230, 253, 0.35)" : "rgba(226, 232, 240, 0.38)";
        ctx.beginPath();
        ctx.arc(sx, sy, 4 + (1 - st) * 10, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.strokeStyle = nv ? "#7dd3fc" : "#fde047";
      ctx.lineWidth = 3.5;
      ctx.beginPath();
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(rx, ry);
      ctx.stroke();
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(rx, ry, 5, 0, Math.PI * 2);
      ctx.fill();
    }
    const r = p * Math.min(width, height) * 0.56;
    const g = ctx.createRadialGradient(fx.tx, fx.ty, r * 0.08, fx.tx, fx.ty, Math.max(8, r));
    if (g && typeof g.addColorStop === "function") {
      if (nv) {
        g.addColorStop(0, `rgba(224, 242, 254, ${0.85 * (1 - p)})`);
        g.addColorStop(0.5, `rgba(56, 189, 248, ${0.65 * (1 - p)})`);
        g.addColorStop(1, "rgba(14, 165, 233, 0)");
      } else {
        g.addColorStop(0, `rgba(255, 251, 235, ${0.92 * (1 - p)})`);
        g.addColorStop(0.45, `rgba(249, 115, 22, ${0.72 * (1 - p)})`);
        g.addColorStop(1, "rgba(239, 68, 68, 0)");
      }
      ctx.fillStyle = g;
    } else {
      ctx.fillStyle = nv ? "#38bdf8" : "#f97316";
    }
    ctx.beginPath();
    ctx.arc(fx.tx, fx.ty, Math.max(8, r), 0, Math.PI * 2);
    ctx.fill();
  } else {
    // Tank: armored barrel lateral brake blast jets + blinding kinetic sabot streak + concussive rings!
    if (p < 0.24) {
      const mb = 1 - p / 0.24;
      ctx.fillStyle = nv ? `rgba(103, 232, 249, ${mb * 0.8})` : `rgba(254, 240, 138, ${mb * 0.88})`;
      ctx.beginPath();
      ctx.ellipse(mz[0] - 8, mz[1] - 6, 34 * mb, 14 * mb, -0.55, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 4.5 * mb;
      ctx.beginPath();
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(fx.tx, fx.ty);
      ctx.stroke();
    }
    const r = p * Math.min(width, height) * 0.60;
    ctx.strokeStyle = nv ? `rgba(103, 232, 249, ${1 - p})` : `rgba(250, 204, 21, ${1 - p})`;
    ctx.lineWidth = 5 * (1 - p) + 1;
    ctx.beginPath();
    ctx.arc(fx.tx, fx.ty, Math.max(6, r), 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = nv ? `rgba(56, 189, 248, ${(1 - p) * 0.7})` : `rgba(249, 115, 22, ${(1 - p) * 0.7})`;
    ctx.lineWidth = 2.5 * (1 - p) + 0.5;
    ctx.beginPath();
    ctx.arc(fx.tx, fx.ty, Math.max(4, r * 0.58), 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
}

function drawFloatingTexts(ctx, state) {
  if (!state.floatingTexts.length) return;
  ctx.save();
  ctx.font = "700 10.5px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  for (const ft of state.floatingTexts) {
    const a = clamp(1 - ft.age / ft.life, 0, 1);
    const rise = ft.age * 36;
    const tw = ctx.measureText(ft.text).width + 14;
    const fx = ft.x;
    const fy = ft.y - 16 - rise;
    ctx.globalAlpha = a;
    ctx.fillStyle = "rgba(6, 12, 24, 0.88)";
    ctx.strokeStyle = ft.color;
    ctx.lineWidth = 1.2;
    roundedRectPath(ctx, fx - tw / 2, fy - 10, tw, 20, 10);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = ft.color;
    ctx.fillText(ft.text, fx, fy);
  }
  ctx.restore();
}

function drawReticleAndTooltip(ctx, state, width, height) {
  const cx = state.cursorX;
  const cy = state.cursorY;

  if (!state.scoped) {
    ctx.save();
    const hoverCol = state.hoveredTarget ? "#38bdf8" : "rgba(226, 232, 240, 0.72)";
    ctx.strokeStyle = hoverCol;
    ctx.lineWidth = 1.6;
    const gap = state.hoveredTarget ? 5 : 7;
    const arm = 12;
    ctx.beginPath();
    ctx.moveTo(cx - arm, cy);
    ctx.lineTo(cx - gap, cy);
    ctx.moveTo(cx + gap, cy);
    ctx.lineTo(cx + arm, cy);
    ctx.moveTo(cx, cy - arm);
    ctx.lineTo(cx, cy - gap);
    ctx.moveTo(cx, cy + gap);
    ctx.lineTo(cx, cy + arm);
    ctx.stroke();
    ctx.fillStyle = hoverCol;
    ctx.beginPath();
    ctx.arc(cx, cy, 1.8, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  // Hit-marker X flash
  if (state.hitMarker.age < 0.24) {
    const a = 1 - state.hitMarker.age / 0.24;
    ctx.save();
    ctx.strokeStyle = state.hitMarker.color;
    ctx.globalAlpha = a;
    ctx.lineWidth = 2.4;
    const x = state.hitMarker.x;
    const y = state.hitMarker.y;
    const s = 11 + state.hitMarker.age * 24;
    ctx.beginPath();
    ctx.moveTo(x - s, y - s);
    ctx.lineTo(x - 4, y - 4);
    ctx.moveTo(x + s, y - s);
    ctx.lineTo(x + 4, y - 4);
    ctx.moveTo(x - s, y + s);
    ctx.lineTo(x - 4, y + 4);
    ctx.moveTo(x + s, y + s);
    ctx.lineTo(x + 4, y + 4);
    ctx.stroke();
    ctx.restore();
  }

  // Floating hit-confirm text near impact point
  drawFloatingTexts(ctx, state);

  // Floating anatomical parcel / nucleus / drone tooltip (suppressed while Scoped so center mil-dot stays 100% clear!).
  if (state.hoveredTarget && !state.scoped) {
    const t = state.hoveredTarget;
    const rating = state.ratingsMap[t.target_id];
    const line1 = `${t.target_id} — ${t.label}`;
    const metaParts = [];
    if (t.lobe) metaParts.push(t.lobe.toUpperCase());
    if (t.cluster) metaParts.push(t.cluster.toUpperCase());
    if (t.hint) metaParts.push(t.hint);
    metaParts.push(rating ? `FLAGGED: ${rating}` : "INTACT (PASS)");
    const line2 = metaParts.join(" · ");

    ctx.save();
    ctx.font = "700 11px system-ui, sans-serif";
    const w1 = ctx.measureText(line1).width;
    ctx.font = "600 10px system-ui, sans-serif";
    const w2 = ctx.measureText(line2).width;
    const boxW = Math.min(width - 20, Math.max(w1, w2) + 18);
    const boxH = 38;
    const tx = clamp(cx + 16, 8, width - boxW - 8);
    const ty = clamp(cy - boxH - 12, 8, height - boxH - 28);

    ctx.fillStyle = "rgba(8, 14, 28, 0.92)";
    ctx.strokeStyle = rating === "FAIL" ? "#ef4444" : rating === "UNCERTAIN" ? "#f59e0b" : "#38bdf8";
    ctx.lineWidth = 1.3;
    roundedRectPath(ctx, tx, ty, boxW, boxH, 7);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#f8fafc";
    ctx.font = "700 11px system-ui, sans-serif";
    ctx.fillText(line1, tx + 9, ty + 15);
    ctx.fillStyle = rating === "FAIL" ? "#fca5a5" : rating === "UNCERTAIN" ? "#fcd34d" : "#7dd3fc";
    ctx.font = "600 10px system-ui, sans-serif";
    ctx.fillText(line2, tx + 9, ty + 30);
    ctx.restore();
  }
}

// ---------- Main Stateful Viewport Controller ----------
function createController(parentElement, setTriggerValue) {
  const q = (sel) => parentElement.querySelector(`[data-el="${sel}"]`);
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
    xrayManual: false,
    xrayActive: false,
    cursorX: 200,
    cursorY: 180,
    hoveredIdx: -1,
    hoveredTarget: null,
    lhSamples: [],
    rhSamples: [],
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
    lastMuzzlePos: [280, 290],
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
    bannerTimer: null,
    micToastTimer: null,
  };

  let currentTriggerFn = setTriggerValue;
  let rafId = null;
  let lastFrameMs = performance.now();
  let dirty = true;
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
    for (let i = 0; i < Math.min(72, state.targets.length); i += 1) {
      const t = state.targets[i];
      const val = state.ratingsMap[t.target_id];
      if (val === "FAIL") state.parcelStates[i] = 3.0;
      else if (val === "UNCERTAIN") state.parcelStates[i] = 2.0;
      else if (i === state.hoveredIdx) state.parcelStates[i] = 1.0;
      else if (state.pageConfirmed) state.parcelStates[i] = 4.0;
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
    if (lobeGroup) lobeGroup.hidden = state.targetMode !== "surface_68";
    if (lobeSelect && lobeSelect.value !== state.lobeFocus) lobeSelect.value = state.lobeFocus;
    if (modeTag) {
      modeTag.hidden = !isDroneMode;
      modeTag.textContent = `${state.targets.length} Artifact Drones · Orbit`;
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

    // Compact weapon hotbar (Slots 1, 2, 3, 4) + Heavy selector pills (zero '...' truncation at 35% width!).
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

    // Flagged regions chip tray.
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
        confirmBtn.textContent = "✅ CONFIRM FLAGGED & NEXT ↵";
      } else if (armed) {
        confirmBtn.textContent = "✅ CONFIRM ALL CLEAR & NEXT ↵";
      } else {
        confirmBtn.textContent = `⏳ INSPECTING (${Math.max(0, req - elapsed).toFixed(1)}s)...`;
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
          // In dual-hemisphere mode, inner medial walls are occluded by the contralateral hemisphere.
          if (state.hemiMode === "dual" && s.isMedial) continue;
          const rn = rotateNormal3D(s.norm, mats.rotMat);
          // Strictly front-facing normal check (outward normal must point toward camera!).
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
              best = { idx: s.parcelIdx, target: state.targets[s.parcelIdx], hitPos3: s.pos, score, depth: pr.depth };
            }
          }
        }
      }
      return best || { idx: -1, target: null, hitPos3: [0, 0, 0] };
    }

    // single_core: check bounding sphere around brain center.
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
        x: rect.width * 0.78,
        y: rect.height * 0.80,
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
    const mz = state.scoped ? [width * 0.5, height * 0.92] : state.lastMuzzlePos || [width * 0.70, height * 0.82];

    const picked = pickTargetAt(px, py, mats, width, height);
    if (!isHeavy && !picked.target) {
      // Missed empty space: still play tactile dry recoil + tracer without flagging!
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
      // Timed kinetic shatter impulse: blasts out over 0.45s then magnetically reassembles to 0.0 by 1.12s!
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

  function clearSingleTarget(targetId) {
    delete state.ratingsMap[targetId];
    state.shatterImpulse.active = false;
    state.shatter = 0.0;
    if (state.decals.length > 0) state.decals.pop();
    foley.play("undo", state.policy === "non_violent");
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

  function undoLastShot() {
    state.shatterImpulse.active = false;
    state.shatter = 0.0;
    if (state.decals.length > 0) state.decals.pop();
    foley.play("undo", state.policy === "non_violent");

    const entry = state.localUndoStack.pop();
    if (entry && entry.type === "bulk") {
      state.ratingsMap = { ...entry.prevMap };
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
    } else if (entry && entry.type === "single") {
      if (entry.prevVal) state.ratingsMap[entry.targetId] = entry.prevVal;
      else delete state.ratingsMap[entry.targetId];
      emitPluginAction({
        action_type: "flag_region",
        qc_task: state.qcTask,
        target_id: entry.targetId,
        rating: entry.prevVal,
        undo: !entry.prevVal,
        target_scope: state.targetMode === "single_core" ? "single_task" : "region_or_facet",
      });
    } else {
      const flagged = flaggedEntries();
      if (flagged.length > 0) {
        clearSingleTarget(flagged[flagged.length - 1].target.target_id);
        return;
      }
    }
    syncParcelUniforms();
    syncControlsDom();
    wakeRender();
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
    try {
      started = await recorder.start(state.slotToken);
    } catch (_err) {
      started = false;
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

  function hasActiveAnimations() {
    const camMoving =
      Math.abs(state.cam.yaw - state.targetCam.yaw) > 0.002 ||
      Math.abs(state.cam.pitch - state.targetCam.pitch) > 0.002 ||
      Math.abs(state.cam.zoom - state.targetCam.zoom) > 0.002 ||
      Math.abs(state.cam.panX - state.targetCam.panX) > 0.002 ||
      Math.abs(state.cam.panY - state.targetCam.panY) > 0.002;
    const shatterMoving = state.shatterImpulse.active || state.shatter > 0.002;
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
      Math.abs(state.walkieLift - (state.isRecording ? 1 : 0)) > 0.01;
    const dronesMoving = state.targetMode === "preproc_drones" && !state.reducedMotion && !state.motionPaused;
    const dwellTicking = !isDwellSatisfied();
    return camMoving || shatterMoving || fxActive || dronesMoving || dwellTicking;
  }

  function renderFrame(nowMs) {
    rafId = null;
    const dt = clamp((nowMs - lastFrameMs) / 1000, 0.001, 0.05);
    lastFrameMs = nowMs;
    if (!state.motionPaused) state.timeSec += dt;

    // Smoothly damp camera, recoil, muzzle flash, timed kinetic shatter impulse, walkie-talkie lift.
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
    const f35Painting = Boolean(state.heavyFx && state.heavyFx.weaponId === "f35" && state.heavyFx.age < 0.65);
    state.walkieLift = lerp(state.walkieLift, state.isRecording || f35Painting ? 1 : 0, clamp(dt * 10, 0, 1));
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

    // Update soft-body ripples & decals uniform arrays.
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
    const height = Math.max(1, Math.round(rect.height || stage.clientHeight || 410));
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

    // Render 3D anatomical brain (WebGL2 or automatic Canvas 2D PBR fallback).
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

    // Render HiDPI 2D HUD layer (drones, tracers, particles, weapon VM, scope, Walkie-Talkie, tooltips).
    if (hudCanvas.width !== pxW || hudCanvas.height !== pxH) {
      hudCanvas.width = pxW;
      hudCanvas.height = pxH;
    }
    hudCtx.save();
    hudCtx.scale(dpr, dpr);
    hudCtx.clearRect(0, 0, width, height);

    drawAnatomicalCompass(hudCtx, mats, width, height);
    state.droneHits = drawPreprocDronesAndGenericNodes(hudCtx, state, mats, width, height);

    // Dual-layer glowing ballistic tracers with fade tail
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

    // Impact sparks & spinning metallic brass shell casings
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
    dirty = false;

    if (hasActiveAnimations()) {
      rafId = globalThis.requestAnimationFrame(renderFrame);
    }
  }

  function wakeRender() {
    dirty = true;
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

    // Clicking docked Walkie-Talkie prop in lower-left corner toggles PTT!
    if (px >= 12 && px <= 92 && py >= rect.height - 135) {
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
      undoLastShot();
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
      const rect = stage ? stage.getBoundingClientRect() : { width: 420, height: 410 };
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

    // Hydrate current ratings from authoritative Python targets.
    const nextRatings = {};
    for (const t of state.targets) {
      if (t.current_rating === "FAIL" || t.current_rating === "UNCERTAIN") {
        nextRatings[t.target_id] = t.current_rating;
      }
    }
    state.ratingsMap = nextRatings;

    // Rebuild 3D meshes only when target schema changes.
    const meshKey = `${state.targetMode}:${state.targets.map((t) => t.target_id).join(",")}`;
    if (meshKey !== lastMeshKey) {
      lastMeshKey = meshKey;
      if (!useFallback2D && glRenderer) {
        const samples = glRenderer.rebuildMeshes(state.targets, state.targetMode);
        state.lhSamples = samples.lhSamples;
        state.rhSamples = samples.rhSamples;
      } else {
        state.lhSamples = buildHemisphereGeometry(-1, state.targets, state.targetMode, 28, 36).pickSamples;
        state.rhSamples = buildHemisphereGeometry(1, state.targets, state.targetMode, 28, 36).pickSamples;
      }
    }

    // Sync HUD counters from profile/host stats.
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

    // Post-commit Sentinel calibration feedback banner (never pre-commit).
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
  return { updateData, attachListeners, scheduleCleanup };
}

export {
  buildCameraMatrices,
  buildEllipsoidGeometry,
  buildHemisphereGeometry,
  computeShatterEnvelope,
  projectPoint3D,
  rotateNormal3D,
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

CORTEX_RANGE_JS = f"{_EMBEDDED_WALKIE_TALKIE_JS}\n{_CORTEX_RANGE_CORE_JS}"

_CACHED_FACTORY: Any = None
_CACHED_COMPONENT: Callable[..., Any] | None = None


def reset_cortex_range_component_cache() -> None:
    """Clear the lazy singleton cache (intended for unit test isolation)."""
    global _CACHED_FACTORY, _CACHED_COMPONENT
    _CACHED_FACTORY = None
    _CACHED_COMPONENT = None


def _import_streamlit(st_module: Any | None = None) -> Any | None:
    """Safely return an explicit or imported ``streamlit`` module."""
    if st_module is not None:
        return st_module
    try:
        import streamlit as st
    except Exception:
        return None
    return st


def _resolve_v2_component_factory(st_module: Any) -> Callable[..., Any] | None:
    """Safely locate ``st.components.v2.component`` if present and callable."""
    if st_module is None:
        return None
    components = getattr(st_module, "components", None)
    if components is None:
        return None
    v2 = getattr(components, "v2", None)
    if v2 is None:
        return None
    factory = getattr(v2, "component", None)
    return factory if callable(factory) else None


def get_cortex_range_component(st_module: Any | None = None) -> Callable[..., Any] | None:
    """Lazily register and return ``qc_studio.cortex_range_fps`` via ``st.components.v2``.

    Deferred until first call and guarded so mocked ``streamlit`` modules never
    fail on import or invocation.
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
            CORTEX_RANGE_COMPONENT_NAME,
            html=CORTEX_RANGE_HTML,
            css=CORTEX_RANGE_CSS,
            js=CORTEX_RANGE_JS,
            isolate_styles=True,
        )
    except Exception:
        return None

    if not callable(registered):
        return None

    _CACHED_FACTORY = factory
    _CACHED_COMPONENT = registered
    return registered


def _extract_dict_field(result: Any, field_name: str) -> Optional[dict[str, Any]]:
    """Safely extract one trigger dictionary field from a Streamlit v2 ComponentResult."""
    if result is None:
        return None
    raw: Any = None
    if isinstance(result, dict):
        raw = result.get(field_name)
    else:
        getter = getattr(result, "get", None)
        if callable(getter):
            try:
                raw = getter(field_name)
            except Exception:
                raw = None
        if raw is None and hasattr(result, field_name):
            raw = getattr(result, field_name, None)
    return dict(raw) if isinstance(raw, dict) else None


def extract_cortex_range_triggers(result: Any) -> CortexRangeTriggerResult:
    """Safely extract ``plugin_action`` and ``voice_note_blob`` trigger dicts."""
    return CortexRangeTriggerResult(
        plugin_action=_extract_dict_field(result, "plugin_action"),
        voice_note_blob=_extract_dict_field(result, "voice_note_blob"),
    )


def _noop_callback() -> None:
    """Default trigger callback required by Streamlit v2 to expose trigger state."""


def mount_cortex_range_viewport(
    payload: dict[str, Any],
    *,
    key: str = CORTEX_RANGE_COMPONENT_KEY,
    on_plugin_action_change: Callable[[], None] | None = None,
    on_voice_note_blob_change: Callable[[], None] | None = None,
    st_module: Any | None = None,
) -> Optional[CortexRangeTriggerResult]:
    """Mount the persistent Cortex Range FPS v2 viewport with a stable key.

    Returns ``None`` if ``st.components.v2`` is unavailable; otherwise returns
    :class:`CortexRangeTriggerResult` containing any newly emitted triggers.
    """
    component = get_cortex_range_component(st_module=st_module)
    if component is None:
        return None

    try:
        result = component(
            data=payload,
            key=key,
            width="stretch",
            on_plugin_action_change=on_plugin_action_change or _noop_callback,
            on_voice_note_blob_change=on_voice_note_blob_change or _noop_callback,
        )
    except TypeError:
        try:
            result = component(
                data=payload,
                key=key,
                on_plugin_action_change=on_plugin_action_change or _noop_callback,
                on_voice_note_blob_change=on_voice_note_blob_change or _noop_callback,
            )
        except Exception:
            return None
    except Exception:
        return None

    return extract_cortex_range_triggers(result)
