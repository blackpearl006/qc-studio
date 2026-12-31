#!/usr/bin/env python3
"""Build native FreeSurfer fsaverage5 Desikan-Killiany (aparc) + SCGM 3D brain atlas GLB.

Generates:
    1. ``ui/static/gamification/brain_atlas.glb``:
       A compact, standards-compliant glTF 2.0 binary (``.glb``) containing 106 named
       meshes under root node ``"world"`` in native RAS (mm, Z-up) coordinates:
         - 68 exact FreeSurfer ``fsaverage5`` Desikan-Killiany (``aparc``) cortical
           regions (``dk_lh_<aparc_name>`` and ``dk_rh_<aparc_name>``) with smooth
           area-weighted vertex normals computed on each continuous hemisphere
           BEFORE parcel partitioning (zero seam creases).
         - 2 medial wall closure meshes (``dk_lh_medialwall`` and ``dk_rh_medialwall``)
           combining ``unknown`` and ``corpuscallosum`` vertices so medial views have
           zero holes.
         - 36 anatomical cerebral subcortical (SCGM) meshes (``roi_211``..``roi_246``)
           extracted reproducibly from the existing Brainnetome-246 GLB (or git HEAD)
           with verified outward triangle winding and smooth area-weighted normals.
    2. ``ui/static/gamification/dk_aparc_manifest.json``:
       Deterministic metadata containing all 68 DK cortical regions with official
       FreeSurfer ``aparc.annot`` LUT hex/RGB colors and centroids, the 2 medial
       wall meshes, the 36 SCGM subcortical meshes, and verified bounding box /
       orientation statistics.

Pure-Python implementation requiring only ``nibabel`` and ``numpy`` (plus stdlib).
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_GLB = REPO_ROOT / "ui" / "static" / "gamification" / "brain_atlas.glb"
DEFAULT_OUTPUT_MANIFEST = REPO_ROOT / "ui" / "static" / "gamification" / "dk_aparc_manifest.json"
DEFAULT_BRAINNETOME_JSON = REPO_ROOT / "ui" / "static" / "gamification" / "brainnetome.json"
DEFAULT_FSQC_JSON = REPO_ROOT / "pipelines" / "fsqc" / "qc.json"
DEFAULT_CACHE_DIR = Path(tempfile.gettempdir()) / "qc_studio_fsaverage5_cache"

UPSTREAM_URLS: dict[str, str] = {
    "pial_left.gii.gz": "https://raw.githubusercontent.com/nilearn/nilearn/main/nilearn/datasets/data/fsaverage5/pial_left.gii.gz",
    "pial_right.gii.gz": "https://raw.githubusercontent.com/nilearn/nilearn/main/nilearn/datasets/data/fsaverage5/pial_right.gii.gz",
    "lh.aparc.annot": (
        "https://raw.githubusercontent.com/ThomasYeoLab/CBIG/master/stable_projects/"
        "brain_parcellation/Schaefer2018_LocalGlobal/Parcellations/FreeSurfer5.3/"
        "fsaverage5/label/lh.aparc.annot"
    ),
    "rh.aparc.annot": (
        "https://raw.githubusercontent.com/ThomasYeoLab/CBIG/master/stable_projects/"
        "brain_parcellation/Schaefer2018_LocalGlobal/Parcellations/FreeSurfer5.3/"
        "fsaverage5/label/rh.aparc.annot"
    ),
}

# Exact 1:1 mapping from official FreeSurfer aparc.annot region names (34 per hemisphere)
# to the FS_surface_workflow facet base names in pipelines/fsqc/qc.json.
APARC_TO_FS_SURFACE_BASE: dict[str, str] = {
    "bankssts": "banks sts",
    "caudalanteriorcingulate": "caudl ACC",
    "caudalmiddlefrontal": "caudl MFG",
    "cuneus": "cuneus cx",
    "entorhinal": "entorhinl",
    "fusiform": "fusif gyr",
    "inferiorparietal": "infr pari",
    "inferiortemporal": "infr temp",
    "isthmuscingulate": "isth cing",
    "lateraloccipital": "lat occip",
    "lateralorbitofrontal": "lat orbfr",
    "lingual": "lingu gyr",
    "medialorbitofrontal": "med orbfr",
    "middletemporal": "midl temp",
    "parahippocampal": "parahippo",
    "paracentral": "paracentr",
    "parsopercularis": "pars oper",
    "parsorbitalis": "pars orbt",
    "parstriangularis": "pars tria",
    "pericalcarine": "pericalcr",
    "postcentral": "postcentr",
    "posteriorcingulate": "post cing",
    "precentral": "precentrl",
    "precuneus": "precuneus",
    "rostralanteriorcingulate": "rostr ACC",
    "rostralmiddlefrontal": "rostr MFG",
    "superiorfrontal": "supr frnt",
    "superiorparietal": "supr pari",
    "superiortemporal": "supr temp",
    "supramarginal": "supramarg",
    "frontalpole": "frnt pole",
    "temporalpole": "temp pole",
    "transversetemporal": "trns temp",
    "insula": "insula cx",
}

MEDIAL_WALL_ANNOT_LABELS: frozenset[str] = frozenset({"unknown", "corpuscallosum"})

# Official Brainnetome-246 Basal Ganglia subdivisions (Fan et al., 2016) -> FS_volume_workflow bases.
_BRAINNETOME_BG_SUBDIVISION_TO_VOLUME_BASE: dict[str, str] = {
    "6_1": "caudate n",
    "6_2": "gl pallid",
    "6_3": "accumbens",
    "6_4": "putamen n",
    "6_5": "caudate n",
    "6_6": "putamen n",
}

# Reference MNI152 cortical bounding-box center from the Brainnetome-246 cortical atlas
# (used to verify fsaverage5 MNI305 vs MNI152 subcortical alignment within 3 mm).
_MNI152_REF_CORTEX_CENTER = np.array([0.8233, -17.0165, 14.2952], dtype=np.float64)

# glTF 2.0 constants
_GLTF_COMPONENT_UNSIGNED_BYTE = 5121
_GLTF_COMPONENT_UNSIGNED_SHORT = 5123
_GLTF_COMPONENT_UNSIGNED_INT = 5125
_GLTF_COMPONENT_FLOAT = 5126
_GLTF_ARRAY_BUFFER = 34962
_GLTF_ELEMENT_ARRAY_BUFFER = 34963
_GLTF_TRIANGLES = 4

_SCGM_DEFAULT_COLOR_RGB: tuple[int, int, int] = (205, 152, 138)


def _rgb_to_hex(rgb: tuple[int, int, int] | list[int]) -> str:
    """Convert an 8-bit ``(r, g, b)`` triple to lowercase ``#rrggbb``."""
    return f"#{int(rgb[0]):02x}{int(rgb[1]):02x}{int(rgb[2]):02x}"


def _srgb_channel_to_linear(channel_u8: int) -> float:
    """Convert an 8-bit sRGB channel [0, 255] to glTF linear float [0.0, 1.0]."""
    c = max(0.0, min(1.0, float(channel_u8) / 255.0))
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def _rgb_to_linear_rgba(rgb: tuple[int, int, int] | list[int]) -> list[float]:
    """Convert 8-bit sRGB ``(r, g, b)`` to glTF 2.0 linear ``baseColorFactor``."""
    return [
        round(_srgb_channel_to_linear(int(rgb[0])), 6),
        round(_srgb_channel_to_linear(int(rgb[1])), 6),
        round(_srgb_channel_to_linear(int(rgb[2])), 6),
        1.0,
    ]


def _download_upstream_assets(cache_dir: Path) -> dict[str, Path]:
    """Download the 4 FreeSurfer fsaverage5 assets into ``cache_dir`` if not cached."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for filename, url in UPSTREAM_URLS.items():
        dst = cache_dir / filename
        if not dst.is_file() or dst.stat().st_size == 0:
            tmp_dst = dst.with_suffix(dst.suffix + ".part")
            urllib.request.urlretrieve(url, tmp_dst)
            tmp_dst.replace(dst)
        paths[filename] = dst
    return paths


def _signed_volume(coords: np.ndarray, faces: np.ndarray) -> float:
    """Compute signed enclosed volume of a closed triangle mesh (positive = outward winding)."""
    v0 = coords[faces[:, 0]]
    v1 = coords[faces[:, 1]]
    v2 = coords[faces[:, 2]]
    return float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)


def _outward_dot_sum(coords: np.ndarray, faces: np.ndarray) -> float:
    """Compute sum of dot(face_normal, face_centroid - mesh_center) to verify outward winding."""
    v0 = coords[faces[:, 0]]
    v1 = coords[faces[:, 1]]
    v2 = coords[faces[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    fcent = (v0 + v1 + v2) / 3.0
    center = coords.mean(axis=0)
    return float(np.sum(fn * (fcent - center)))


def _ensure_outward_winding(coords: np.ndarray, faces: np.ndarray, label: str) -> np.ndarray:
    """Verify outward right-hand-rule triangle winding, flipping face orientation if inverted."""
    vol = _signed_volume(coords, faces)
    dot_sum = _outward_dot_sum(coords, faces)
    if vol < 0.0 or (abs(vol) < 1e-6 and dot_sum < 0.0):
        faces = faces[:, [0, 2, 1]].copy()
        vol = _signed_volume(coords, faces)
        dot_sum = _outward_dot_sum(coords, faces)
    if vol <= 0.0:
        raise ValueError(f"Mesh {label!r} failed outward winding check (signed_volume={vol:.4f}, dot_sum={dot_sum:.4f})")
    return faces


def _compute_area_weighted_vertex_normals(coords: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Compute smooth area-weighted unit vertex normals over an entire continuous mesh."""
    v0 = coords[faces[:, 0]]
    v1 = coords[faces[:, 1]]
    v2 = coords[faces[:, 2]]
    # Cross product magnitude equals 2 * triangle area -> natural area weighting.
    face_normals = np.cross(v1 - v0, v2 - v0)

    vnorm = np.zeros_like(coords, dtype=np.float64)
    np.add.at(vnorm, faces[:, 0], face_normals)
    np.add.at(vnorm, faces[:, 1], face_normals)
    np.add.at(vnorm, faces[:, 2], face_normals)

    lengths = np.linalg.norm(vnorm, axis=1, keepdims=True)
    degenerate = lengths[:, 0] < 1e-12
    if np.any(degenerate):
        center = coords.mean(axis=0)
        fallback = coords[degenerate] - center
        fb_len = np.linalg.norm(fallback, axis=1, keepdims=True)
        fb_len = np.where(fb_len < 1e-12, 1.0, fb_len)
        vnorm[degenerate] = fallback / fb_len
        lengths = np.linalg.norm(vnorm, axis=1, keepdims=True)

    return (vnorm / lengths).astype(np.float32)


def _compact_submesh(
    coords: np.ndarray,
    normals: np.ndarray,
    sub_faces: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Remap a triangle subset onto its minimal unique vertex/normal arrays."""
    unique_verts, inverse = np.unique(sub_faces.reshape(-1), return_inverse=True)
    sub_coords = coords[unique_verts].astype(np.float32, copy=True)
    sub_normals = normals[unique_verts].astype(np.float32, copy=True)
    remapped_faces = inverse.reshape(-1, 3).astype(np.uint32, copy=True)
    return sub_coords, sub_normals, remapped_faces


def _parse_glb_bytes(glb_bytes: bytes) -> tuple[dict[str, Any], bytes]:
    """Parse raw GLB v2 bytes into ``(gltf_json_dict, bin_chunk_bytes)``."""
    if len(glb_bytes) < 20:
        raise ValueError("Source GLB is too short to be valid glTF 2.0 binary")
    magic, version, _total_length = struct.unpack_from("<4sII", glb_bytes, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError(f"Invalid source GLB header: magic={magic!r}, version={version}")
    json_len, json_type = struct.unpack_from("<I4s", glb_bytes, 12)
    if json_type != b"JSON":
        raise ValueError(f"Expected JSON chunk in source GLB, got {json_type!r}")
    json_start = 20
    gltf = json.loads(glb_bytes[json_start : json_start + json_len].decode("utf-8"))
    bin_header_off = json_start + json_len
    bin_len, bin_type = struct.unpack_from("<I4s", glb_bytes, bin_header_off)
    if bin_type != b"BIN\x00":
        raise ValueError(f"Expected BIN chunk in source GLB, got {bin_type!r}")
    bin_start = bin_header_off + 8
    return gltf, glb_bytes[bin_start : bin_start + bin_len]


def _read_scgm_source_glb_bytes(
    source_glb: Path | None,
    output_glb: Path,
    git_ref: str | None,
) -> bytes:
    """Locate and read raw GLB bytes containing ``roi_211``..``roi_246`` subcortical meshes."""
    if source_glb is not None:
        return source_glb.read_bytes()

    if git_ref:
        rel_path = output_glb.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
        proc = subprocess.run(
            ["git", "show", f"{git_ref}:{rel_path}"],
            cwd=REPO_ROOT,
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0 and len(proc.stdout) > 20:
            return proc.stdout

    if output_glb.is_file():
        data = output_glb.read_bytes()
        gltf, _ = _parse_glb_bytes(data)
        names = {str(n.get("name", "")) for n in gltf.get("nodes", []) if "mesh" in n}
        expected = {f"roi_{rid:03d}" for rid in range(211, 247)}
        if expected.issubset(names):
            return data

    # Final fallback: git show HEAD:ui/static/gamification/brain_atlas.glb
    rel_path = DEFAULT_OUTPUT_GLB.relative_to(REPO_ROOT).as_posix()
    proc = subprocess.run(
        ["git", "show", f"HEAD:{rel_path}"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    )
    return proc.stdout


def _extract_scgm_meshes(
    glb_bytes: bytes,
    brainnetome_json_path: Path,
) -> list[dict[str, Any]]:
    """Extract the 36 real anatomical SCGM subcortical meshes (``roi_211``..``roi_246``)."""
    gltf, bin_data = _parse_glb_bytes(glb_bytes)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    accessors = gltf.get("accessors", [])
    buffer_views = gltf.get("bufferViews", [])

    bn_data = json.loads(brainnetome_json_path.read_text(encoding="utf-8"))
    bn_by_id = {int(region["id"]): region for region in bn_data["regions"]}

    node_by_name = {str(node.get("name", "")): node for node in nodes if "mesh" in node}
    dtype_by_component = {
        _GLTF_COMPONENT_UNSIGNED_BYTE: "<u1",
        _GLTF_COMPONENT_UNSIGNED_SHORT: "<u2",
        _GLTF_COMPONENT_UNSIGNED_INT: "<u4",
    }

    extracted: list[dict[str, Any]] = []
    for roi_id in range(211, 247):
        roi_name = f"roi_{roi_id:03d}"
        if roi_name not in node_by_name:
            raise ValueError(f"Missing subcortical mesh {roi_name!r} in source GLB")
        node = node_by_name[roi_name]
        prim = meshes[node["mesh"]]["primitives"][0]

        pos_acc = accessors[prim["attributes"]["POSITION"]]
        pos_bv = buffer_views[pos_acc["bufferView"]]
        pos_off = pos_bv.get("byteOffset", 0) + pos_acc.get("byteOffset", 0)
        pos_stride = pos_bv.get("byteStride", 12)
        if pos_stride == 12:
            coords = np.frombuffer(bin_data, dtype="<f4", count=pos_acc["count"] * 3, offset=pos_off).reshape(-1, 3).astype(np.float64)
        else:
            coords = np.array(
                [struct.unpack_from("<fff", bin_data, pos_off + i * pos_stride) for i in range(pos_acc["count"])],
                dtype=np.float64,
            )

        idx_acc = accessors[prim["indices"]]
        idx_bv = buffer_views[idx_acc["bufferView"]]
        idx_off = idx_bv.get("byteOffset", 0) + idx_acc.get("byteOffset", 0)
        idx_dtype = dtype_by_component[int(idx_acc["componentType"])]
        faces = np.frombuffer(bin_data, dtype=idx_dtype, count=idx_acc["count"], offset=idx_off).reshape(-1, 3).astype(np.int32)

        faces = _ensure_outward_winding(coords, faces, roi_name)
        normals = _compute_area_weighted_vertex_normals(coords, faces)

        bn_region = bn_by_id[roi_id]
        hemi = "L" if bn_region["hemi"] == "L" else "R"
        bn_name = str(bn_region["name"])
        vol_facet = _map_brainnetome_scgm_to_volume_facet(bn_name, hemi)

        extracted.append(
            {
                "mesh_name": roi_name,
                "roi_id": roi_id,
                "brainnetome_name": bn_name,
                "hemi": hemi,
                "fsqc_volume_facet": vol_facet,
                "coords": coords.astype(np.float32),
                "normals": normals,
                "faces": faces.astype(np.uint32),
                "color_rgb": list(_SCGM_DEFAULT_COLOR_RGB),
                "color_hex": _rgb_to_hex(_SCGM_DEFAULT_COLOR_RGB),
            }
        )

    return extracted


def _map_brainnetome_scgm_to_volume_facet(bn_name: str, hemi: str) -> str:
    """Map a Brainnetome SCGM label (e.g. ``BG_L_6_3``, ``Tha_R_8_2``) to its FS_volume_workflow facet."""
    if bn_name.startswith("Amyg_"):
        return f"{hemi} whol amyg"
    if bn_name.startswith("Hipp_"):
        return f"{hemi} hippocamp"
    if bn_name.startswith("Tha_"):
        return f"{hemi} whol thal"
    if bn_name.startswith("BG_"):
        parts = bn_name.split("_")
        sub_key = f"{parts[-2]}_{parts[-1]}"
        base = _BRAINNETOME_BG_SUBDIVISION_TO_VOLUME_BASE.get(sub_key)
        if base is not None:
            return f"{hemi} {base}"
    raise ValueError(f"Unrecognized Brainnetome SCGM label: {bn_name!r}")


def _build_hemisphere_dk_meshes(
    hemi_short: str,
    gii_path: Path,
    annot_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any], np.ndarray]:
    """Partition one ``fsaverage5`` hemisphere into 34 DK cortical meshes + 1 medial wall mesh."""
    hemi_code = "L" if hemi_short == "lh" else "R"

    gii = nib.load(str(gii_path))
    coords = np.asarray(gii.darrays[0].data, dtype=np.float64)
    faces = np.asarray(gii.darrays[1].data, dtype=np.int32)

    # Verify RAS orientation before meshing.
    min_xyz = coords.min(axis=0)
    max_xyz = coords.max(axis=0)
    if hemi_code == "L":
        if not (min_xyz[0] < -60.0 and max_xyz[0] <= 5.0):
            raise ValueError(f"LH pial X range unexpected for RAS mm: [{min_xyz[0]:.2f}, {max_xyz[0]:.2f}]")
    else:
        if not (min_xyz[0] >= -5.0 and max_xyz[0] > 60.0):
            raise ValueError(f"RH pial X range unexpected for RAS mm: [{min_xyz[0]:.2f}, {max_xyz[0]:.2f}]")
    if not (max_xyz[1] > 55.0 and min_xyz[1] < -80.0):
        raise ValueError(f"{hemi_short} pial Y range unexpected for RAS mm: [{min_xyz[1]:.2f}, {max_xyz[1]:.2f}]")
    if not (max_xyz[2] > 65.0 and min_xyz[2] < -35.0):
        raise ValueError(f"{hemi_short} pial Z range unexpected for RAS mm: [{min_xyz[2]:.2f}, {max_xyz[2]:.2f}]")

    # 1. Verify outward winding and compute smooth continuous normals BEFORE partitioning!
    faces = _ensure_outward_winding(coords, faces, f"{hemi_short}.pial")
    vertex_normals = _compute_area_weighted_vertex_normals(coords, faces)

    # 2. Read official FreeSurfer aparc.annot labels & LUT colors.
    labels, ctab, raw_names = nib.freesurfer.read_annot(str(annot_path))
    decoded_names = [n.decode("utf-8") if isinstance(n, bytes) else str(n) for n in raw_names]
    if len(labels) != len(coords):
        raise ValueError(f"{hemi_short} annot length ({len(labels)}) != surface vertex count ({len(coords)})")

    medial_indices = {idx for idx, name in enumerate(decoded_names) if name in MEDIAL_WALL_ANNOT_LABELS}
    valid_cortical_indices = [idx for idx, name in enumerate(decoded_names) if name in APARC_TO_FS_SURFACE_BASE]
    if len(valid_cortical_indices) != 34:
        raise ValueError(f"Expected 34 cortical aparc labels in {annot_path}, found {len(valid_cortical_indices)}")

    # Sentinel bucket -1 represents unified medial wall (unknown + corpuscallosum + unassigned < 0).
    face_vlabels = labels[faces]  # shape (F, 3)
    tri_bucket = np.full(len(faces), -1, dtype=np.int32)
    for fi in range(len(faces)):
        a, b, c = int(face_vlabels[fi, 0]), int(face_vlabels[fi, 1]), int(face_vlabels[fi, 2])
        # Collapse unknown / corpuscallosum / <0 to -1 before majority voting so medial wall votes together.
        ba = -1 if (a < 0 or a in medial_indices) else a
        bb = -1 if (b < 0 or b in medial_indices) else b
        bc = -1 if (c < 0 or c in medial_indices) else c
        if ba == bb or ba == bc:
            tri_bucket[fi] = ba
        elif bb == bc:
            tri_bucket[fi] = bb
        else:
            # 3-way tie: pick first valid non-medial-wall vertex label.
            chosen = -1
            for cand in (ba, bb, bc):
                if cand >= 0:
                    chosen = cand
                    break
            tri_bucket[fi] = chosen

    cortical_entries: list[dict[str, Any]] = []
    assigned_triangles = 0

    for idx in valid_cortical_indices:
        aparc_name = decoded_names[idx]
        fsqc_facet = f"{hemi_code} {APARC_TO_FS_SURFACE_BASE[aparc_name]}"
        mesh_name = f"dk_{hemi_short}_{aparc_name}"
        mask = tri_bucket == idx
        sub_faces = faces[mask]
        if len(sub_faces) == 0:
            raise ValueError(f"DK cortical parcel {mesh_name!r} received 0 triangles")
        assigned_triangles += len(sub_faces)

        sub_coords, sub_normals, remapped_faces = _compact_submesh(coords, vertex_normals, sub_faces)
        rgb = [int(ctab[idx, 0]), int(ctab[idx, 1]), int(ctab[idx, 2])]
        cortical_entries.append(
            {
                "mesh_name": mesh_name,
                "aparc_name": aparc_name,
                "aparc_index": int(idx),
                "hemi": hemi_code,
                "fsqc_facet": fsqc_facet,
                "color_rgb": rgb,
                "color_hex": _rgb_to_hex(rgb),
                "coords": sub_coords,
                "normals": sub_normals,
                "faces": remapped_faces,
            }
        )

    # Build unified medial wall closure mesh so medial views have zero holes.
    mw_mask = tri_bucket == -1
    mw_faces = faces[mw_mask]
    if len(mw_faces) == 0:
        raise ValueError(f"Medial wall mesh dk_{hemi_short}_medialwall received 0 triangles")
    assigned_triangles += len(mw_faces)

    if assigned_triangles != len(faces):
        raise ValueError(f"{hemi_short} triangle conservation failed: {assigned_triangles} != {len(faces)}")

    mw_coords, mw_normals, mw_remapped = _compact_submesh(coords, vertex_normals, mw_faces)
    cc_idx = decoded_names.index("corpuscallosum")
    unk_idx = decoded_names.index("unknown")
    cc_rgb = [int(ctab[cc_idx, 0]), int(ctab[cc_idx, 1]), int(ctab[cc_idx, 2])]
    unk_rgb = [int(ctab[unk_idx, 0]), int(ctab[unk_idx, 1]), int(ctab[unk_idx, 2])]
    medial_wall_entry: dict[str, Any] = {
        "mesh_name": f"dk_{hemi_short}_medialwall",
        "aparc_labels": ["unknown", "corpuscallosum"],
        "hemi": hemi_code,
        "color_rgb": cc_rgb,
        "color_hex": _rgb_to_hex(cc_rgb),
        "unknown_color_rgb": unk_rgb,
        "unknown_color_hex": _rgb_to_hex(unk_rgb),
        "coords": mw_coords,
        "normals": mw_normals,
        "faces": mw_remapped,
    }

    return cortical_entries, medial_wall_entry, coords


def _pad4(buf: bytearray, pad_byte: bytes = b"\x00") -> None:
    """Pad ``buf`` in-place to a 4-byte boundary per glTF 2.0 binary rules."""
    rem = len(buf) % 4
    if rem:
        buf.extend(pad_byte * (4 - rem))


def _pack_glb(mesh_entries: list[dict[str, Any]]) -> bytes:
    """Pack an ordered list of mesh entries into a standards-compliant glTF 2.0 ``.glb``."""
    bin_buf = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    material_index_by_key: dict[tuple[str, str], int] = {}
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = [{"name": "world", "children": list(range(1, len(mesh_entries) + 1))}]

    for mesh_idx, entry in enumerate(mesh_entries):
        coords = np.ascontiguousarray(entry["coords"], dtype="<f4")
        normals = np.ascontiguousarray(entry["normals"], dtype="<f4")
        faces = np.ascontiguousarray(entry["faces"])

        n_verts = int(coords.shape[0])
        if n_verts == 0 or faces.shape[0] == 0:
            raise ValueError(f"Empty geometry for mesh {entry['mesh_name']!r}")

        # 1. Indices bufferView & accessor (uint16 when < 65535 vertices to avoid WebGL restart index).
        if n_verts < 65535:
            idx_arr = np.ascontiguousarray(faces.reshape(-1), dtype="<u2")
            idx_comp = _GLTF_COMPONENT_UNSIGNED_SHORT
        else:
            idx_arr = np.ascontiguousarray(faces.reshape(-1), dtype="<u4")
            idx_comp = _GLTF_COMPONENT_UNSIGNED_INT

        _pad4(bin_buf)
        idx_offset = len(bin_buf)
        idx_bytes = idx_arr.tobytes()
        bin_buf.extend(idx_bytes)
        idx_bv_idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": idx_offset,
                "byteLength": len(idx_bytes),
                "target": _GLTF_ELEMENT_ARRAY_BUFFER,
            }
        )
        idx_acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": idx_bv_idx,
                "componentType": idx_comp,
                "count": int(idx_arr.size),
                "type": "SCALAR",
                "min": [int(idx_arr.min())],
                "max": [int(idx_arr.max())],
            }
        )

        # 2. POSITION bufferView & accessor (required float32 VEC3 with min/max per glTF 2.0 spec).
        _pad4(bin_buf)
        pos_offset = len(bin_buf)
        pos_bytes = coords.tobytes()
        bin_buf.extend(pos_bytes)
        pos_bv_idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": pos_offset,
                "byteLength": len(pos_bytes),
                "target": _GLTF_ARRAY_BUFFER,
            }
        )
        pos_acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": pos_bv_idx,
                "componentType": _GLTF_COMPONENT_FLOAT,
                "count": n_verts,
                "type": "VEC3",
                "min": [float(v) for v in coords.min(axis=0)],
                "max": [float(v) for v in coords.max(axis=0)],
            }
        )

        # 3. NORMAL bufferView & accessor (unit-length float32 VEC3).
        _pad4(bin_buf)
        norm_offset = len(bin_buf)
        norm_bytes = normals.tobytes()
        bin_buf.extend(norm_bytes)
        norm_bv_idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": norm_offset,
                "byteLength": len(norm_bytes),
                "target": _GLTF_ARRAY_BUFFER,
            }
        )
        norm_acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": norm_bv_idx,
                "componentType": _GLTF_COMPONENT_FLOAT,
                "count": n_verts,
                "type": "VEC3",
                "min": [float(v) for v in normals.min(axis=0)],
                "max": [float(v) for v in normals.max(axis=0)],
            }
        )

        # 4. Material (deduplicated by color hex & role).
        role = str(entry["role"])
        color_hex = str(entry["color_hex"])
        mat_key = (role, color_hex)
        if mat_key not in material_index_by_key:
            mat_name = f"mat_{role}_{color_hex.lstrip('#')}"
            roughness = 0.55 if role == "medial_wall" else (0.48 if role == "subcortical" else 0.42)
            material_index_by_key[mat_key] = len(materials)
            materials.append(
                {
                    "name": mat_name,
                    "pbrMetallicRoughness": {
                        "baseColorFactor": _rgb_to_linear_rgba(entry["color_rgb"]),
                        "metallicFactor": 0.02,
                        "roughnessFactor": roughness,
                    },
                }
            )
        mat_idx = material_index_by_key[mat_key]

        mesh_extras: dict[str, Any] = {
            "role": role,
            "hemi": entry["hemi"],
            "color_hex": color_hex,
        }
        if "fsqc_facet" in entry:
            mesh_extras["fsqc_facet"] = entry["fsqc_facet"]
            mesh_extras["aparc_name"] = entry["aparc_name"]
        if "fsqc_volume_facet" in entry:
            mesh_extras["fsqc_volume_facet"] = entry["fsqc_volume_facet"]
            mesh_extras["region_id"] = entry["roi_id"]

        meshes.append(
            {
                "name": entry["mesh_name"],
                "extras": mesh_extras,
                "primitives": [
                    {
                        "attributes": {
                            "POSITION": pos_acc_idx,
                            "NORMAL": norm_acc_idx,
                        },
                        "indices": idx_acc_idx,
                        "material": mat_idx,
                        "mode": _GLTF_TRIANGLES,
                    }
                ],
            }
        )
        nodes.append({"name": entry["mesh_name"], "mesh": mesh_idx})

    _pad4(bin_buf)

    gltf_doc: dict[str, Any] = {
        "asset": {
            "version": "2.0",
            "generator": "qc-studio/scripts/build_dk_atlas_glb.py",
        },
        "scene": 0,
        "scenes": [{"name": "brain_atlas", "nodes": [0]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_buf)}],
    }

    json_bytes = bytearray(json.dumps(gltf_doc, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
    _pad4(json_bytes, b" ")

    total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    header = struct.pack("<4sII", b"glTF", 2, total_length)
    json_chunk_header = struct.pack("<I4s", len(json_bytes), b"JSON")
    bin_chunk_header = struct.pack("<I4s", len(bin_buf), b"BIN\x00")
    return bytes(header + json_chunk_header + json_bytes + bin_chunk_header + bin_buf)


def _compute_bounds_summary(all_coords: np.ndarray) -> dict[str, Any]:
    """Compute exact 4-decimal bbox, center, extents, and bounding radius matching ``parse_glb_bounds``."""
    gmin = all_coords.min(axis=0).astype(np.float64)
    gmax = all_coords.max(axis=0).astype(np.float64)
    center = (gmin + gmax) / 2.0
    extents = gmax - gmin
    diff = all_coords.astype(np.float64) - center
    radius = float(math.sqrt(float(np.max(np.sum(diff * diff, axis=1)))))
    return {
        "bbox_min": [round(float(v), 4) for v in gmin],
        "bbox_max": [round(float(v), 4) for v in gmax],
        "center": [round(float(v), 4) for v in center],
        "extents": [round(float(v), 4) for v in extents],
        "bounding_radius": round(radius, 4),
    }


def _round_vec(vec: np.ndarray, ndigits: int = 2) -> list[float]:
    """Round a 3D numpy vector into a plain Python float list."""
    return [round(float(v), ndigits) for v in vec]


def build_dk_atlas_glb(
    *,
    output_glb: Path = DEFAULT_OUTPUT_GLB,
    output_manifest: Path = DEFAULT_OUTPUT_MANIFEST,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    scgm_source_glb: Path | None = None,
    scgm_git_ref: str | None = None,
    brainnetome_json: Path = DEFAULT_BRAINNETOME_JSON,
    fsqc_json: Path = DEFAULT_FSQC_JSON,
) -> dict[str, Any]:
    """Build ``brain_atlas.glb`` and ``dk_aparc_manifest.json`` and return the manifest dict."""
    upstream = _download_upstream_assets(cache_dir)

    # Read SCGM meshes into memory BEFORE overwriting output_glb!
    scgm_glb_bytes = _read_scgm_source_glb_bytes(scgm_source_glb, output_glb, scgm_git_ref)
    scgm_entries = _extract_scgm_meshes(scgm_glb_bytes, brainnetome_json)

    # Build LH and RH Desikan-Killiany cortical + medial wall meshes from fsaverage5.
    lh_cortical, lh_medial, lh_coords = _build_hemisphere_dk_meshes(
        "lh",
        upstream["pial_left.gii.gz"],
        upstream["lh.aparc.annot"],
    )
    rh_cortical, rh_medial, rh_coords = _build_hemisphere_dk_meshes(
        "rh",
        upstream["pial_right.gii.gz"],
        upstream["rh.aparc.annot"],
    )

    # Cross-check exact 68/68 FS_surface_workflow coverage against pipelines/fsqc/qc.json.
    if fsqc_json.is_file():
        fsqc_data = json.loads(fsqc_json.read_text(encoding="utf-8"))
        expected_surface = set(fsqc_data["FS_surface_workflow"]["rating"]["facets"])
        built_surface = {e["fsqc_facet"] for e in lh_cortical + rh_cortical}
        if built_surface != expected_surface:
            missing = sorted(expected_surface - built_surface)
            extra = sorted(built_surface - expected_surface)
            raise ValueError(f"DK68 facets mismatch pipelines/fsqc/qc.json (missing={missing}, extra={extra})")

    # Verify MNI305 (fsaverage5) vs MNI152 (SCGM) alignment and containment.
    cortex_all = np.vstack([lh_coords, rh_coords])
    cortex_min = cortex_all.min(axis=0)
    cortex_max = cortex_all.max(axis=0)
    cortex_center = (cortex_min + cortex_max) / 2.0
    center_diff = cortex_center - _MNI152_REF_CORTEX_CENTER
    center_diff_norm = float(np.linalg.norm(center_diff))

    translation_offset = np.zeros(3, dtype=np.float64)
    if center_diff_norm > 3.0:
        translation_offset = center_diff.copy()
        for entry in scgm_entries:
            entry["coords"] = (entry["coords"].astype(np.float64) + translation_offset).astype(np.float32)

    scgm_all = np.vstack([e["coords"].astype(np.float64) for e in scgm_entries])
    scgm_min = scgm_all.min(axis=0)
    scgm_max = scgm_all.max(axis=0)
    if not (np.all(scgm_min > cortex_min) and np.all(scgm_max < cortex_max)):
        raise ValueError(
            f"SCGM subcortical bbox [{scgm_min.round(2)}, {scgm_max.round(2)}] is not strictly "
            f"inside fsaverage5 cortical bbox [{cortex_min.round(2)}, {cortex_max.round(2)}]"
        )

    # Assemble deterministic ordered mesh list: 34 LH + 34 RH + 2 medial wall + 36 SCGM = 106 meshes.
    ordered_meshes: list[dict[str, Any]] = []
    for entry in lh_cortical + rh_cortical:
        ordered_meshes.append({**entry, "role": "cortical"})
    for entry in (lh_medial, rh_medial):
        ordered_meshes.append({**entry, "role": "medial_wall"})
    for entry in scgm_entries:
        ordered_meshes.append({**entry, "role": "subcortical"})

    if len(ordered_meshes) != 106:
        raise ValueError(f"Expected exactly 106 meshes (68 DK + 2 medial wall + 36 SCGM), got {len(ordered_meshes)}")

    glb_bytes = _pack_glb(ordered_meshes)

    all_mesh_coords = np.vstack([entry["coords"].astype(np.float64) for entry in ordered_meshes])
    bounds = _compute_bounds_summary(all_mesh_coords)
    bounds.update(
        {
            "lh_bbox_min": _round_vec(lh_coords.min(axis=0), 4),
            "lh_bbox_max": _round_vec(lh_coords.max(axis=0), 4),
            "rh_bbox_min": _round_vec(rh_coords.min(axis=0), 4),
            "rh_bbox_max": _round_vec(rh_coords.max(axis=0), 4),
            "scgm_bbox_min": _round_vec(scgm_min, 4),
            "scgm_bbox_max": _round_vec(scgm_max, 4),
            "scgm_translation_offset_mm": _round_vec(translation_offset, 4),
            "cortex_vs_mni152_center_diff_mm": _round_vec(center_diff, 4),
            "cortex_vs_mni152_center_diff_norm_mm": round(center_diff_norm, 4),
        }
    )

    manifest: dict[str, Any] = {
        "atlas": "desikan_killiany_aparc",
        "atlas_label": "FreeSurfer Desikan-Killiany (aparc)",
        "surface_template": "fsaverage5",
        "coordinate_system": "FSAVERAGE5_RAS_MM_Z_UP",
        "sources": {
            "pial_left": UPSTREAM_URLS["pial_left.gii.gz"],
            "pial_right": UPSTREAM_URLS["pial_right.gii.gz"],
            "lh_aparc_annot": UPSTREAM_URLS["lh.aparc.annot"],
            "rh_aparc_annot": UPSTREAM_URLS["rh.aparc.annot"],
            "scgm_subcortical": "Brainnetome-246 SCGM subcortical meshes (roi_211..roi_246)",
        },
        "counts": {
            "total_meshes": len(ordered_meshes),
            "cortical_dk68_meshes": len(lh_cortical) + len(rh_cortical),
            "medial_wall_meshes": 2,
            "subcortical_scgm_meshes": len(scgm_entries),
            "targetable_rois": len(lh_cortical) + len(rh_cortical) + len(scgm_entries),
            "glb_bytes": len(glb_bytes),
        },
        "bounds": bounds,
        "cortical_regions": [
            {
                "mesh_name": e["mesh_name"],
                "aparc_name": e["aparc_name"],
                "aparc_index": e["aparc_index"],
                "hemi": e["hemi"],
                "fsqc_facet": e["fsqc_facet"],
                "color_rgb": e["color_rgb"],
                "color_hex": e["color_hex"],
                "centroid_ras": _round_vec(e["coords"].mean(axis=0), 2),
                "bbox_min": _round_vec(e["coords"].min(axis=0), 2),
                "bbox_max": _round_vec(e["coords"].max(axis=0), 2),
                "vertex_count": int(e["coords"].shape[0]),
                "triangle_count": int(e["faces"].shape[0]),
            }
            for e in (lh_cortical + rh_cortical)
        ],
        "medial_wall_regions": [
            {
                "mesh_name": e["mesh_name"],
                "aparc_labels": e["aparc_labels"],
                "hemi": e["hemi"],
                "color_rgb": e["color_rgb"],
                "color_hex": e["color_hex"],
                "unknown_color_rgb": e["unknown_color_rgb"],
                "unknown_color_hex": e["unknown_color_hex"],
                "centroid_ras": _round_vec(e["coords"].mean(axis=0), 2),
                "bbox_min": _round_vec(e["coords"].min(axis=0), 2),
                "bbox_max": _round_vec(e["coords"].max(axis=0), 2),
                "vertex_count": int(e["coords"].shape[0]),
                "triangle_count": int(e["faces"].shape[0]),
            }
            for e in (lh_medial, rh_medial)
        ],
        "subcortical_regions": [
            {
                "mesh_name": e["mesh_name"],
                "roi_id": e["roi_id"],
                "brainnetome_name": e["brainnetome_name"],
                "hemi": e["hemi"],
                "fsqc_volume_facet": e["fsqc_volume_facet"],
                "centroid_ras": _round_vec(e["coords"].mean(axis=0), 2),
                "bbox_min": _round_vec(e["coords"].min(axis=0), 2),
                "bbox_max": _round_vec(e["coords"].max(axis=0), 2),
                "vertex_count": int(e["coords"].shape[0]),
                "triangle_count": int(e["faces"].shape[0]),
            }
            for e in scgm_entries
        ],
    }

    output_glb.parent.mkdir(parents=True, exist_ok=True)
    output_manifest.parent.mkdir(parents=True, exist_ok=True)
    output_glb.write_bytes(glb_bytes)
    output_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    return manifest


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-glb", type=Path, default=DEFAULT_OUTPUT_GLB, help="Destination path for brain_atlas.glb")
    parser.add_argument(
        "--output-manifest",
        type=Path,
        default=DEFAULT_OUTPUT_MANIFEST,
        help="Destination path for dk_aparc_manifest.json",
    )
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR, help="Local cache for downloaded fsaverage5 files")
    parser.add_argument(
        "--scgm-source-glb",
        type=Path,
        default=None,
        help="Optional path to a GLB containing roi_211..roi_246 subcortical meshes",
    )
    parser.add_argument(
        "--scgm-git-ref",
        type=str,
        default=None,
        help="Optional git ref (e.g. HEAD) from which to extract roi_211..roi_246",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    manifest = build_dk_atlas_glb(
        output_glb=args.output_glb,
        output_manifest=args.output_manifest,
        cache_dir=args.cache_dir,
        scgm_source_glb=args.scgm_source_glb,
        scgm_git_ref=args.scgm_git_ref,
    )
    counts = manifest["counts"]
    bounds = manifest["bounds"]
    print(
        f"Built {args.output_glb} ({counts['glb_bytes']:,} bytes): "
        f"{counts['total_meshes']} meshes "
        f"({counts['cortical_dk68_meshes']} DK cortical + {counts['medial_wall_meshes']} medial wall + "
        f"{counts['subcortical_scgm_meshes']} SCGM subcortical)"
    )
    print(f"Bounds: min={bounds['bbox_min']} max={bounds['bbox_max']} center={bounds['center']} r={bounds['bounding_radius']}")
    print(f"Manifest written to {args.output_manifest}")


if __name__ == "__main__":
    main()
