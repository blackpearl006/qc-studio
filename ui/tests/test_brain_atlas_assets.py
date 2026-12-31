"""Verification tests for native FreeSurfer fsaverage5 Desikan-Killiany (aparc) + SCGM 3D atlas assets."""

from __future__ import annotations

import gzip
import json
import math
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from gamification.brain_atlas_map import (
    ATLAS_GLB_ORIENTATION,
    CORTICAL_ROI_NAMES,
    DK68_CENTROIDS_MNI,
    DK68_TO_ROIS_MAP,
    DK_APARC_COLORS,
    DK_APARC_TO_FS_SURFACE_BASE,
    MEDIAL_WALL_ROI_NAMES,
    ROI_CENTROIDS_MNI,
    ROI_HEMI_MAP,
    ROI_TO_DK68_MAP,
    ROI_TO_VOL21_MAP,
    STATIC_ASSET_FILES,
    STATIC_ASSET_URLS,
    SUBCORTICAL_ROI_NAMES,
    VOL21_CENTROIDS_MNI,
    VOL21_PROCEDURAL_ANCHORS,
    VOL21_TO_ROIS_MAP,
    build_atlas_mapping_payload,
    normalize_roi_name,
    parse_glb_bounds,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FSQC_JSON_PATH = REPO_ROOT / "pipelines" / "fsqc" / "qc.json"
HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")


def _load_fsqc_facets() -> tuple[list[str], list[str]]:
    with FSQC_JSON_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return (
        data["FS_surface_workflow"]["rating"]["facets"],
        data["FS_volume_workflow"]["rating"]["facets"],
    )


def _read_glb_chunks(path: Path) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    magic, version, total_length = struct.unpack_from("<4sII", raw, 0)
    assert magic == b"glTF" and version == 2 and total_length == len(raw)
    json_len, json_type = struct.unpack_from("<I4s", raw, 12)
    assert json_type == b"JSON"
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    bin_off = 20 + json_len
    bin_len, bin_type = struct.unpack_from("<I4s", raw, bin_off)
    assert bin_type == b"BIN\x00"
    return gltf, raw[bin_off + 8 : bin_off + 8 + bin_len]


def test_all_static_assets_exist_and_are_valid_binaries() -> None:
    """Every offline static asset exists, is non-empty, and matches verified GLB bounds and manifest."""
    for key, path in STATIC_ASSET_FILES.items():
        assert path.is_file(), f"Missing static asset {key}: {path}"
        assert path.stat().st_size > 0, f"Empty static asset {key}: {path}"

    manifest = json.loads(STATIC_ASSET_FILES["dk_aparc_manifest_json"].read_text(encoding="utf-8"))
    assert manifest["atlas"] == "desikan_killiany_aparc"
    assert manifest["surface_template"] == "fsaverage5"
    assert manifest["counts"]["total_meshes"] == 106
    assert manifest["counts"]["cortical_dk68_meshes"] == 68
    assert manifest["counts"]["medial_wall_meshes"] == 2
    assert manifest["counts"]["subcortical_scgm_meshes"] == 36
    assert manifest["counts"]["targetable_rois"] == 104

    # Verify GLB v2 magic, exact 106 meshes (68 DK + 2 medial wall + 36 SCGM), and orientation bounds.
    glb_info = parse_glb_bounds(STATIC_ASSET_FILES["brain_atlas_glb"])
    mesh_names = glb_info["mesh_node_names"]
    assert len(mesh_names) == 106
    assert len(set(mesh_names)) == 106
    expected_set = CORTICAL_ROI_NAMES | MEDIAL_WALL_ROI_NAMES | SUBCORTICAL_ROI_NAMES
    assert set(mesh_names) == expected_set

    assert glb_info["bbox_min"] == ATLAS_GLB_ORIENTATION["bbox_min"] == manifest["bounds"]["bbox_min"]
    assert glb_info["bbox_max"] == ATLAS_GLB_ORIENTATION["bbox_max"] == manifest["bounds"]["bbox_max"]
    assert glb_info["center"] == ATLAS_GLB_ORIENTATION["center"] == manifest["bounds"]["center"]
    assert glb_info["extents"] == ATLAS_GLB_ORIENTATION["extents"] == manifest["bounds"]["extents"]
    assert glb_info["bounding_radius"] == ATLAS_GLB_ORIENTATION["bounding_radius"] == manifest["bounds"]["bounding_radius"]

    # Verify RAS Z-up anatomical orientation directly from manifest hemisphere & overall bounds.
    lh_min, lh_max = manifest["bounds"]["lh_bbox_min"], manifest["bounds"]["lh_bbox_max"]
    rh_min, rh_max = manifest["bounds"]["rh_bbox_min"], manifest["bounds"]["rh_bbox_max"]
    assert lh_min[0] < -60.0 and lh_max[0] <= 5.0
    assert rh_min[0] >= -5.0 and rh_max[0] > 60.0
    assert glb_info["bbox_max"][1] > 55.0 and glb_info["bbox_min"][1] < -80.0
    assert glb_info["bbox_max"][2] > 65.0 and glb_info["bbox_min"][2] < -35.0

    # Verify SCGM subcortical envelope sits strictly inside fsaverage5 cortical pial envelope.
    scgm_min, scgm_max = manifest["bounds"]["scgm_bbox_min"], manifest["bounds"]["scgm_bbox_max"]
    for axis in range(3):
        assert scgm_min[axis] > glb_info["bbox_min"][axis]
        assert scgm_max[axis] < glb_info["bbox_max"][axis]

    # Verify NIfTI-1 gzip magic
    with STATIC_ASSET_FILES["brain_volume_nii"].open("rb") as fh:
        assert fh.read(2) == b"\x1f\x8b"
    with gzip.open(STATIC_ASSET_FILES["brain_volume_nii"], "rb") as gz:
        hdr = gz.read(348)
    assert struct.unpack("<i", hdr[0:4])[0] == 348
    assert hdr[344:348] == b"n+1\x00"


def test_glb_geometry_smooth_continuous_normals_and_gltf2_compliance() -> None:
    """Every GLB mesh has valid glTF 2.0 POSITION min/max, unit NORMALs, and seamless normals across DK borders."""
    gltf, bin_data = _read_glb_chunks(STATIC_ASSET_FILES["brain_atlas_glb"])
    assert gltf["nodes"][0]["name"] == "world"
    assert len(gltf["nodes"][0]["children"]) == 106

    accessors = gltf["accessors"]
    buffer_views = gltf["bufferViews"]
    meshes = gltf["meshes"]

    lh_seam_normals: dict[tuple[float, float, float], list[tuple[float, float, float]]] = {}
    rh_seam_normals: dict[tuple[float, float, float], list[tuple[float, float, float]]] = {}

    for node in gltf["nodes"]:
        if "mesh" not in node:
            continue
        name = str(node["name"])
        prim = meshes[node["mesh"]]["primitives"][0]
        assert "POSITION" in prim["attributes"]
        assert "NORMAL" in prim["attributes"]
        assert "indices" in prim

        pacc = accessors[prim["attributes"]["POSITION"]]
        nacc = accessors[prim["attributes"]["NORMAL"]]
        assert "min" in pacc and "max" in pacc and len(pacc["min"]) == 3 and len(pacc["max"]) == 3
        assert pacc["count"] == nacc["count"] and pacc["count"] > 0

        pbv = buffer_views[pacc["bufferView"]]
        nbv = buffer_views[nacc["bufferView"]]
        assert pbv["byteOffset"] % 4 == 0
        assert nbv["byteOffset"] % 4 == 0

        poff = pbv["byteOffset"] + pacc.get("byteOffset", 0)
        noff = nbv["byteOffset"] + nacc.get("byteOffset", 0)

        for i in range(pacc["count"]):
            px, py, pz = struct.unpack_from("<fff", bin_data, poff + i * 12)
            nx, ny, nz = struct.unpack_from("<fff", bin_data, noff + i * 12)
            nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
            assert abs(nlen - 1.0) < 1e-3, f"Non-unit normal on {name}: len={nlen}"
            if name.startswith("dk_lh_"):
                lh_seam_normals.setdefault((px, py, pz), []).append((nx, ny, nz))
            elif name.startswith("dk_rh_"):
                rh_seam_normals.setdefault((px, py, pz), []).append((nx, ny, nz))

    # Shared vertices along DK parcel boundaries must carry identical smooth normals from continuous hemisphere mesh.
    for hemi_label, seam_map in (("LH", lh_seam_normals), ("RH", rh_seam_normals)):
        shared_count = 0
        for normals in seam_map.values():
            if len(normals) > 1:
                shared_count += 1
                n0 = normals[0]
                for other in normals[1:]:
                    diff = math.sqrt((n0[0] - other[0]) ** 2 + (n0[1] - other[1]) ** 2 + (n0[2] - other[2]) ** 2)
                    assert diff < 1e-5, f"{hemi_label} seam normal discontinuity: {diff}"
        assert shared_count > 1000, f"Expected >1000 shared boundary vertices on {hemi_label}, found {shared_count}"


def test_glb_loads_cleanly_in_threejs_with_outward_normals_and_all_views() -> None:
    """Real Three.js 0.169 + GLTFLoader.js parses brain_atlas.glb with 0 errors, 106 meshes, and valid DK68 hits."""
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node binary not available on PATH")

    payload = build_atlas_mapping_payload()
    script = f"""
import assert from "node:assert/strict";
import fs from "node:fs";
import * as THREE from {json.dumps(str(STATIC_ASSET_FILES["three_js"].resolve()))};
import {{ GLTFLoader }} from {json.dumps(str(STATIC_ASSET_FILES["gltf_loader_js"].resolve()))};

const warnings = [];
const origWarn = console.warn;
console.warn = (...args) => {{ warnings.push(args.join(" ")); origWarn(...args); }};

const buf = fs.readFileSync({json.dumps(str(STATIC_ASSET_FILES["brain_atlas_glb"].resolve()))});
const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
const gltf = await new Promise((res, rej) => new GLTFLoader().parse(ab, "", res, rej));
assert.equal(warnings.length, 0, `Unexpected GLTFLoader warnings: ${{warnings.join("; ")}}`);

const atlas = {json.dumps(payload)};
const meshes = [];
gltf.scene.traverse((obj) => {{
  if (obj.isMesh) meshes.push(obj);
}});
assert.equal(meshes.length, 106);

const corticalMeshes = meshes.filter((m) => atlas.cortical_rois.includes(m.name));
const medialMeshes = meshes.filter((m) => atlas.medial_wall_rois.includes(m.name));
const subcorticalMeshes = meshes.filter((m) => atlas.subcortical_rois.includes(m.name));
assert.equal(corticalMeshes.length, 68);
assert.equal(medialMeshes.length, 2);
assert.equal(subcorticalMeshes.length, 36);

// Verify unit normals exist on every mesh and outward hemisphere orientation.
for (const m of meshes) {{
  const nAttr = m.geometry.getAttribute("normal");
  assert.ok(nAttr && nAttr.count === m.geometry.getAttribute("position").count, `Missing NORMAL on ${{m.name}}`);
}}

const box = new THREE.Box3().setFromObject(gltf.scene);
for (let k = 0; k < 3; k += 1) {{
  assert.ok(Math.abs(box.min.getComponent(k) - atlas.orientation.bbox_min[k]) < 1e-3);
  assert.ok(Math.abs(box.max.getComponent(k) - atlas.orientation.bbox_max[k]) < 1e-3);
}}

// Raycast across all 5 canonical fsqc camera views in raw RAS space to verify zero-hole cortical + medial hits.
const center = new THREE.Vector3(...atlas.orientation.center);
const radius = atlas.orientation.bounding_radius;
const rc = new THREE.Raycaster();

for (const [viewKey, spec] of Object.entries(atlas.orientation.camera_views)) {{
  const dir = new THREE.Vector3(...spec.camera_direction_raw_mni).normalize();
  const origin = center.clone().addScaledVector(dir, radius * spec.distance_multiplier);
  const targetMeshes = meshes.filter(
    (m) => !atlas.subcortical_rois.includes(m.name) && spec.visible_hemispheres.includes(atlas.roi_hemi[m.name])
  );
  // Cast central ray directly through hemisphere center (and slight dorsal offset for medial views)
  const hemiCenter = center.clone();
  if (spec.visible_hemispheres.length === 1) {{
    hemiCenter.x = spec.visible_hemispheres[0] === "L" ? -30 : 30;
  }}
  rc.set(origin, hemiCenter.clone().sub(origin).normalize());
  const hits = rc.intersectObjects(targetMeshes, false);
  assert.ok(hits.length > 0, `Expected surface hit for ${{viewKey}}`);
  // Outward normal check on first hit: front-facing triangle normal should oppose ray direction.
  assert.ok(hits[0].face && hits[0].face.normal.dot(rc.ray.direction) < 0, `Inward winding detected on ${{viewKey}} (${{hits[0].object.name}})`);

  // Also cast toward superior cortical surface to confirm a DK68 facet hit on every view.
  const corticalTarget = hemiCenter.clone().add(new THREE.Vector3(0, 0, 26));
  rc.set(origin, corticalTarget.sub(origin).normalize());
  const dkHits = rc.intersectObjects(corticalMeshes.filter((m) => spec.visible_hemispheres.includes(atlas.roi_hemi[m.name])), false);
  assert.ok(dkHits.length > 0 && Boolean(atlas.roi_to_dk68[dkHits[0].object.name]), `Expected DK68 hit for ${{viewKey}}`);
}}
console.log("THREE_DK_ATLAS_OK");
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Three.js GLB verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "THREE_DK_ATLAS_OK" in proc.stdout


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


def test_native_dk68_1to1_mapping_and_official_freesurfer_lut_colors() -> None:
    """ROI_TO_DK68_MAP is an exact 1:1 bijection with all 68 FS_surface_workflow facets and official aparc LUT colors."""
    surface_facets, _ = _load_fsqc_facets()
    assert len(surface_facets) == 68
    assert len(DK_APARC_TO_FS_SURFACE_BASE) == 34
    assert len(CORTICAL_ROI_NAMES) == 68
    assert len(SUBCORTICAL_ROI_NAMES) == 36
    assert MEDIAL_WALL_ROI_NAMES == frozenset({"dk_lh_medialwall", "dk_rh_medialwall"})
    assert len(ROI_TO_DK68_MAP) == 68
    assert len(ROI_HEMI_MAP) == 106
    assert len(ROI_CENTROIDS_MNI) == 106
    assert len(DK68_CENTROIDS_MNI) == 68

    # Exact 1:1 bijection: every cortical mesh maps to a unique FS_surface_workflow facet and vice versa.
    assert set(ROI_TO_DK68_MAP.keys()) == CORTICAL_ROI_NAMES
    assert set(ROI_TO_DK68_MAP.values()) == set(surface_facets)
    assert set(DK68_TO_ROIS_MAP.keys()) == set(surface_facets)
    assert all(len(rois) == 1 for rois in DK68_TO_ROIS_MAP.values())

    # Strict hemisphere preservation across all 68 cortical DK meshes + 2 medial wall meshes.
    for roi_key, facet in ROI_TO_DK68_MAP.items():
        hemi = ROI_HEMI_MAP[roi_key]
        expected_prefix = "dk_lh_" if hemi == "L" else "dk_rh_"
        assert roi_key.startswith(expected_prefix)
        assert facet.startswith(f"{hemi} "), f"Hemisphere mismatch: {roi_key} ({hemi}) -> {facet}"

    assert ROI_HEMI_MAP["dk_lh_medialwall"] == "L"
    assert ROI_HEMI_MAP["dk_rh_medialwall"] == "R"

    # Official FreeSurfer aparc.annot LUT hex colors exist for every facet, cortical mesh, and medial wall.
    for facet in surface_facets:
        assert facet in DK_APARC_COLORS
        assert HEX_COLOR_RE.match(DK_APARC_COLORS[facet])
    for roi_key in CORTICAL_ROI_NAMES | MEDIAL_WALL_ROI_NAMES:
        assert roi_key in DK_APARC_COLORS
        assert HEX_COLOR_RE.match(DK_APARC_COLORS[roi_key])

    # Verify exact official FreeSurfer aparc.annot LUT values and bilateral symmetry.
    expected_lut_spot_checks = {
        "bankssts": ("banks sts", "#196428"),
        "precentral": ("precentrl", "#3c14dc"),
        "postcentral": ("postcentr", "#dc1414"),
        "insula": ("insula cx", "#ffc020"),
        "superiorfrontal": ("supr frnt", "#14dca0"),
        "frontalpole": ("frnt pole", "#640064"),
        "temporalpole": ("temp pole", "#464646"),
    }
    for aparc_name, (base_facet, expected_hex) in expected_lut_spot_checks.items():
        assert DK_APARC_COLORS[f"L {base_facet}"] == expected_hex
        assert DK_APARC_COLORS[f"R {base_facet}"] == expected_hex
        assert DK_APARC_COLORS[f"dk_lh_{aparc_name}"] == expected_hex
        assert DK_APARC_COLORS[f"dk_rh_{aparc_name}"] == expected_hex


def test_roi_to_vol21_and_procedural_anchors_cover_fsqc_volume_structures_cleanly() -> None:
    """ROI_TO_VOL21_MAP maps all 36 SCGM ROIs cleanly and procedural anchors cover the remaining 7 facets."""
    _, volume_facets = _load_fsqc_facets()
    assert len(volume_facets) == 21
    assert len(ROI_TO_VOL21_MAP) == 36
    assert set(ROI_TO_VOL21_MAP.keys()) == SUBCORTICAL_ROI_NAMES
    assert set(VOL21_CENTROIDS_MNI.keys()) == set(volume_facets)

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
    """build_atlas_mapping_payload() returns clean JSON-serializable DK-68 + SCGM-36 payload and canonical views."""
    payload = build_atlas_mapping_payload()
    serialized = json.dumps(payload)
    assert len(serialized) > 1000
    assert payload["atlas"] == "desikan_killiany_aparc"
    assert payload["atlas_label"] == "FreeSurfer Desikan-Killiany (aparc)"
    assert payload["roi_count"] == 104
    assert payload["cortical_roi_count"] == 68
    assert payload["subcortical_roi_count"] == 36
    assert payload["medial_wall_rois"] == ["dk_lh_medialwall", "dk_rh_medialwall"]
    assert payload["dk_aparc_colors"] == DK_APARC_COLORS
    assert len(payload["cortical_rois"]) == 68
    assert len(payload["subcortical_rois"]) == 36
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

    # normalize_roi_name accepts both FreeSurfer DK mesh names and legacy roi_### / int ids.
    assert normalize_roi_name("dk_lh_bankssts") == "dk_lh_bankssts"
    assert normalize_roi_name("DK_RH_INSULA") == "dk_rh_insula"
    assert normalize_roi_name("dk_lh_medialwall") == "dk_lh_medialwall"
    assert normalize_roi_name(1) == "roi_001"
    assert normalize_roi_name("roi_7") == "roi_007"
    assert normalize_roi_name("roi_211") == "roi_211"
    assert normalize_roi_name("roi_246") == "roi_246"

    with pytest.raises(ValueError):
        normalize_roi_name("dk_lh_nonexistent")
    with pytest.raises(ValueError):
        normalize_roi_name("roi_999")
    with pytest.raises(ValueError):
        normalize_roi_name(True)
