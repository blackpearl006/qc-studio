"""Verification tests for offline 3D brain atlas assets, Three.js/NiiVue bundles, and ROI mappings."""

from __future__ import annotations

import gzip
import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from gamification.brain_atlas_map import (
    ATLAS_GLB_ORIENTATION,
    CORTICAL_ROI_NAMES,
    DK68_TO_ROIS_MAP,
    ROI_HEMI_MAP,
    ROI_TO_DK68_MAP,
    ROI_TO_VOL21_MAP,
    STATIC_ASSET_FILES,
    STATIC_ASSET_URLS,
    SUBCORTICAL_ROI_NAMES,
    VOL21_PROCEDURAL_ANCHORS,
    VOL21_TO_ROIS_MAP,
    build_atlas_mapping_payload,
    normalize_roi_name,
    parse_glb_bounds,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FSQC_JSON_PATH = REPO_ROOT / "pipelines" / "fsqc" / "qc.json"


def _load_fsqc_facets() -> tuple[list[str], list[str]]:
    with FSQC_JSON_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return (
        data["FS_surface_workflow"]["rating"]["facets"],
        data["FS_volume_workflow"]["rating"]["facets"],
    )


def test_all_static_assets_exist_and_are_valid_binaries() -> None:
    """Every offline static asset exists, is non-empty, and has valid magic bytes."""
    for key, path in STATIC_ASSET_FILES.items():
        assert path.is_file(), f"Missing static asset {key}: {path}"
        assert path.stat().st_size > 0, f"Empty static asset {key}: {path}"

    # Verify GLB v2 magic and exact 246 roi_001..roi_246 nodes matching ATLAS_GLB_ORIENTATION
    glb_info = parse_glb_bounds(STATIC_ASSET_FILES["brain_atlas_glb"])
    expected_nodes = [f"roi_{i:03d}" for i in range(1, 247)]
    assert glb_info["mesh_node_names"] == expected_nodes
    assert glb_info["bbox_min"] == ATLAS_GLB_ORIENTATION["bbox_min"]
    assert glb_info["bbox_max"] == ATLAS_GLB_ORIENTATION["bbox_max"]
    assert glb_info["center"] == ATLAS_GLB_ORIENTATION["center"]
    assert glb_info["bounding_radius"] == ATLAS_GLB_ORIENTATION["bounding_radius"]

    # Verify NIfTI-1 gzip magic
    with STATIC_ASSET_FILES["brain_volume_nii"].open("rb") as fh:
        assert fh.read(2) == b"\x1f\x8b"
    with gzip.open(STATIC_ASSET_FILES["brain_volume_nii"], "rb") as gz:
        hdr = gz.read(348)
    assert struct.unpack("<i", hdr[0:4])[0] == 348
    assert hdr[344:348] == b"n+1\x00"


def test_streamlit_configs_enable_static_serving() -> None:
    """Both root .streamlit/config.toml and ui/.streamlit/config.toml enable static serving."""
    for rel in (".streamlit/config.toml", "ui/.streamlit/config.toml"):
        cfg_path = REPO_ROOT / rel
        assert cfg_path.is_file(), f"Missing {rel}"
        text = cfg_path.read_text(encoding="utf-8")
        assert "[server]" in text
        assert re.search(r"(?m)^\s*enableStaticServing\s*=\s*true\s*$", text)


def test_js_bundles_have_clean_imports_and_pass_node_check() -> None:
    """GLTFLoader.js imports only ./three.module.min.js with zero bare specifiers and passes node --check."""
    loader_src = STATIC_ASSET_FILES["gltf_loader_js"].read_text(encoding="utf-8")
    es_imports = re.findall(r"""(?m)^\s*import\s+[\s\S]*?\bfrom\s+['"]([^'"]+)['"]""", loader_src)
    assert es_imports == ["./three.module.min.js"]
    assert "from 'three'" not in loader_src
    assert 'from "three"' not in loader_src

    niivue_src = STATIC_ASSET_FILES["niivue_js"].read_text(encoding="utf-8")
    niivue_imports = re.findall(r"""(?m)^\s*import\s+[\s\S]*?\bfrom\s+['"]([^'"]+)['"]""", niivue_src)
    assert niivue_imports == []
    assert "Niivue" in niivue_src and "SLICE_TYPE" in niivue_src

    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node binary not available on PATH")

    for key in ("three_js", "gltf_loader_js", "niivue_js"):
        proc = subprocess.run(
            [node_bin, "--check", str(STATIC_ASSET_FILES[key])],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"node --check failed for {key}: {proc.stderr}"


def test_roi_to_dk68_covers_all_68_fsqc_surface_facets_with_hemisphere_preservation() -> None:
    """ROI_TO_DK68_MAP maps all 246 ROIs and covers all 68 FS_surface_workflow facets with L->L and R->R."""
    surface_facets, _ = _load_fsqc_facets()
    assert len(surface_facets) == 68
    assert len(ROI_TO_DK68_MAP) == 246
    assert len(ROI_HEMI_MAP) == 246
    assert len(CORTICAL_ROI_NAMES) == 210
    assert len(SUBCORTICAL_ROI_NAMES) == 36

    # Exact 68/68 coverage across all ROIs AND across cortical ROIs alone
    assert set(ROI_TO_DK68_MAP.values()) == set(surface_facets)
    cortical_covered = {ROI_TO_DK68_MAP[roi] for roi in CORTICAL_ROI_NAMES}
    assert cortical_covered == set(surface_facets)
    assert set(DK68_TO_ROIS_MAP.keys()) == set(surface_facets)

    # Strict hemisphere preservation for all 246 ROIs
    for roi_key, facet in ROI_TO_DK68_MAP.items():
        hemi = ROI_HEMI_MAP[roi_key]
        assert facet.startswith(f"{hemi} "), f"Hemisphere mismatch: {roi_key} ({hemi}) -> {facet}"


def test_roi_to_vol21_and_procedural_anchors_cover_fsqc_volume_structures_cleanly() -> None:
    """ROI_TO_VOL21_MAP maps all 36 SCGM ROIs cleanly and procedural anchors cover the remaining 7 facets."""
    _, volume_facets = _load_fsqc_facets()
    assert len(volume_facets) == 21
    assert len(ROI_TO_VOL21_MAP) == 36
    assert set(ROI_TO_VOL21_MAP.keys()) == SUBCORTICAL_ROI_NAMES

    # Every SCGM ROI maps to a valid FS_volume_workflow facet with matching hemisphere
    for roi_key, facet in ROI_TO_VOL21_MAP.items():
        assert facet in volume_facets
        hemi = ROI_HEMI_MAP[roi_key]
        assert facet.startswith(f"{hemi} "), f"Hemisphere mismatch: {roi_key} ({hemi}) -> {facet}"

    # Combined GLB SCGM facets (14) + MNI procedural anchors (7: ventrl DC, brainstem, cerebellum) = all 21 facets
    glb_vol_facets = set(ROI_TO_VOL21_MAP.values())
    procedural_vol_facets = set(VOL21_PROCEDURAL_ANCHORS.keys())
    assert len(glb_vol_facets) == 14
    assert len(procedural_vol_facets) == 7
    assert glb_vol_facets.isdisjoint(procedural_vol_facets)
    assert glb_vol_facets | procedural_vol_facets == set(volume_facets)
    assert set(VOL21_TO_ROIS_MAP.keys()) == set(volume_facets)


def test_atlas_mapping_payload_and_orientation_camera_views() -> None:
    """build_atlas_mapping_payload() returns clean JSON-serializable data with all 5 canonical camera views."""
    payload = build_atlas_mapping_payload()
    serialized = json.dumps(payload)
    assert len(serialized) > 1000
    assert payload["asset_urls"] == STATIC_ASSET_URLS
    assert all(url.startswith("/app/static/gamification/") for url in payload["asset_urls"].values())

    camera_views = payload["orientation"]["camera_views"]
    expected_views = {"lh.pial.left", "lh.pial.right", "rh.pial.left", "rh.pial.right", "Overview"}
    assert set(camera_views.keys()) == expected_views
    assert camera_views["lh.pial.left"]["visible_hemispheres"] == ["L"]
    assert camera_views["lh.pial.right"]["visible_hemispheres"] == ["L"]
    assert camera_views["rh.pial.left"]["visible_hemispheres"] == ["R"]
    assert camera_views["rh.pial.right"]["visible_hemispheres"] == ["R"]
    assert camera_views["Overview"]["visible_hemispheres"] == ["L", "R"]

    assert normalize_roi_name(1) == "roi_001"
    assert normalize_roi_name("roi_7") == "roi_007"
    assert normalize_roi_name("roi_246") == "roi_246"
