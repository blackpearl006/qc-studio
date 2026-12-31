"""Frameless Three.js 0.169 + Brainnetome-246 GLB + NiiVue 3D viewport facade for Cortex Range FPS.

Provides lazy, mock-safe singleton registration of
``st.components.v2.component("qc_studio.cortex_range_fps", isolate_styles=True)``
with a stable component key across subjects (updating via ``data``-diffing only),
passing ``build_atlas_mapping_payload()`` and offline ``STATIC_ASSET_URLS`` cleanly
to the frontend with graceful Canvas 2D fallback whenever WebGL2/Three.js is
unavailable (e.g., headless Node unit tests).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict

from gamification.arsenal import ResolvedWeapon, get_arcade_weapons, get_qc_weapons
from gamification.audio_foley import SHARED_AUDIO_FOLEY_JS
from gamification.brain_atlas_map import STATIC_ASSET_URLS, build_atlas_mapping_payload
from gamification.plugins.cortex_range_assets import (
    CORTEX_RANGE_CSS,
    CORTEX_RANGE_HTML,
    CORTEX_RANGE_JS,
    DK_PARCEL_LAYOUT,
    FRAG_SHADER_SRC,
    PREPROC_DRONE_LAYOUT,
    SUBCORTICAL_NUCLEI_LAYOUT,
    VERT_SHADER_SRC,
)
from gamification.protocol import TargetDescriptor
from gamification.voice_notes import MAX_VOICE_NOTE_DURATION_SEC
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
SPLIT_RATIO_PRESETS: tuple[float, ...] = (0.35, 0.45, 0.50)

_GENERIC_PALETTE: tuple[str, ...] = ("#38bdf8", "#fb923c", "#34d399", "#c084fc", "#f472b6", "#facc15", "#2dd4bf", "#60a5fa")

# Forbidden privacy/blind-sentinel keys never allowed in client payloads.
_FORBIDDEN_CLIENT_KEYS: frozenset[str] = frozenset(
    {"participant_id", "is_sentinel", "sentinel_id", "gold_verdict", "gold_facets", "file_path", "dataset_dir"}
)


class CortexRangeTriggerResult(BaseModel):
    """Validated trigger snapshot extracted from one Cortex Range v2 render call."""

    model_config = ConfigDict(frozen=True)

    plugin_action: Optional[dict[str, Any]] = None
    voice_note_blob: Optional[dict[str, Any]] = None


def detect_target_mode(qc_task: str, targets: Sequence[TargetDescriptor]) -> TargetMode:
    """Auto-detect the anatomical 3D staging mode for any QC Studio workflow."""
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
    x = ring_r * radius * math.cos(theta)
    z = ring_r * radius * math.sin(theta)
    y = y_unit * (radius * 0.72)
    return [round(x, 4), round(y, 4), round(z, 4)]


def _dk_anchor_for_target(target: TargetDescriptor) -> dict[str, Any]:
    """Resolve 3D cortical parcel anchor metadata for a Desikan-Killiany facet."""
    tid = target.target_id
    sign = -1.0 if target.hemisphere == "L" or tid.startswith("L ") else 1.0
    base = tid[2:] if len(tid) > 2 and tid[1] == " " else tid
    spec = DK_PARCEL_LAYOUT.get(base)
    if spec is None:
        return {"pos": [round(sign * 0.55, 4), 0.1, 0.0], "wall": "lateral", "color": "#5ea8ff"}
    return {"pos": [round(sign * float(spec["x"]), 4), float(spec["y"]), float(spec["z"])], "wall": spec["wall"], "color": spec["color"]}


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
            entry.update(_dk_anchor_for_target(target))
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
    """Build the policy-resolved 7-weapon payload from ``ui/gamification/arsenal.py``."""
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
    panel_ratio: float = 0.45,
    undo_depth: int = 0,
    hud_stats: Optional[Mapping[str, Any]] = None,
    sentinel_feedback: Optional[Mapping[str, Any]] = None,
    voice_enabled: bool = True,
    extra_hints: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Build the privacy-safe JSON payload sent to ``qc_studio.cortex_range_fps``."""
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
    atlas_payload = build_atlas_mapping_payload()

    return {
        "version": 2,
        "page_token": str(page_token or ""),
        "slot_token": str(slot_token or page_token or ""),
        "qc_task": str(qc_task or ""),
        "pipeline": str(pipeline or ""),
        "target_mode": target_mode,
        "targets": renderer_targets,
        "scale": scale,
        "weapons": weapons,
        "atlas": atlas_payload,
        "static_asset_urls": dict(STATIC_ASSET_URLS),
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
    v2 = getattr(getattr(st_module, "components", None), "v2", None)
    factory = getattr(v2, "component", None)
    return factory if callable(factory) else None


def get_cortex_range_component(st_module: Any | None = None) -> Callable[..., Any] | None:
    """Lazily register and return ``qc_studio.cortex_range_fps`` via ``st.components.v2``."""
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
    """Mount the persistent Cortex Range FPS v2 viewport with a stable key."""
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


render_cortex_range_viewport = mount_cortex_range_viewport

__all__ = [
    "CAMERA_VIEWS",
    "CORTEX_RANGE_COMPONENT_KEY",
    "CORTEX_RANGE_COMPONENT_NAME",
    "CORTEX_RANGE_CSS",
    "CORTEX_RANGE_HTML",
    "CORTEX_RANGE_JS",
    "DK_PARCEL_LAYOUT",
    "FRAG_SHADER_SRC",
    "HEAVY_WEAPON_IDS",
    "HEMISPHERE_VIEWS",
    "PREPROC_DRONE_LAYOUT",
    "SHARED_AUDIO_FOLEY_JS",
    "SPLIT_RATIO_PRESETS",
    "STATIC_ASSET_URLS",
    "SUBCORTICAL_NUCLEI_LAYOUT",
    "VERT_SHADER_SRC",
    "CameraViewPreset",
    "CortexRangeTriggerResult",
    "HemisphereViewPreset",
    "RifleVariant",
    "TargetMode",
    "build_renderer_payload",
    "build_renderer_targets",
    "build_renderer_weapons",
    "detect_target_mode",
    "extract_cortex_range_triggers",
    "get_cortex_range_component",
    "mount_cortex_range_viewport",
    "render_cortex_range_viewport",
    "reset_cortex_range_component_cache",
]
