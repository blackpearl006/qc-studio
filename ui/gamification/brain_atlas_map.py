"""Native FreeSurfer fsaverage5 Desikan-Killiany (aparc) + SCGM 3D atlas mapping and asset registry.

Provides exact 1:1 mapping from the 106 sub-meshes of
``ui/static/gamification/brain_atlas.glb`` (built reproducibly via
``scripts/build_dk_atlas_glb.py`` from FreeSurfer ``fsaverage5`` pial surfaces,
``lh.aparc.annot`` / ``rh.aparc.annot``, and Brainnetome-246 SCGM nuclei) to:

    - All 68 ``FS_surface_workflow`` Desikan-Killiany cortical facets in
      ``pipelines/fsqc/qc.json`` with **exact 1:1 correspondence**
      (``dk_lh_<aparc_name>`` -> ``"L <fsqc_facet>"``,
      ``dk_rh_<aparc_name>`` -> ``"R <fsqc_facet>"``), plus official FreeSurfer
      ``aparc.annot`` LUT hex colors (``DK_APARC_COLORS``).
    - Both medial wall closure meshes (``dk_lh_medialwall``, ``dk_rh_medialwall``)
      combining ``unknown`` and ``corpuscallosum`` vertices so medial hemisphere
      views (``lh.pial.right``, ``rh.pial.left``) render with zero holes.
    - All 36 cerebral subcortical (SCGM) meshes (``roi_211``..``roi_246``) ->
      their exact 14 cerebral subcortical ``FS_volume_workflow`` facets, plus
      MNI-RAS procedural anchor descriptors for the 7 non-cerebral
      ventral-diencephalic, brainstem, and cerebellar ``FS_volume_workflow``
      facets.

Also exports ``ATLAS_GLB_ORIENTATION`` (verified directly against
``brain_atlas.glb`` vertex buffers and FreeSurfer ``fsqc`` montage views) and
``STATIC_ASSET_URLS`` (served offline via Streamlit static serving at
``/app/static/gamification/...``).
"""

from __future__ import annotations

import copy
import json
import math
import re
import struct
from pathlib import Path
from typing import Any, Literal

HemisphereCode = Literal["L", "R"]

# Root directories resolved relative to this module (ui/gamification/brain_atlas_map.py)
_UI_DIR: Path = Path(__file__).resolve().parent.parent
STATIC_ASSET_DIR: Path = _UI_DIR / "static" / "gamification"

# Exact offline Streamlit static-serving URLs (requires [server] enableStaticServing = true)
STATIC_ASSET_URLS: dict[str, str] = {
    "three_js": "/app/static/gamification/three.module.min.js",
    "gltf_loader_js": "/app/static/gamification/GLTFLoader.js",
    "niivue_js": "/app/static/gamification/niivue.min.js",
    "brain_atlas_glb": "/app/static/gamification/brain_atlas.glb",
    "brain_volume_nii": "/app/static/gamification/brain_volume.nii.gz",
    "brainnetome_json": "/app/static/gamification/brainnetome.json",
    "dk_scgm82_json": "/app/static/gamification/dk.scgm82.json",
    "dk_aparc_manifest_json": "/app/static/gamification/dk_aparc_manifest.json",
}

STATIC_ASSET_FILES: dict[str, Path] = {key: STATIC_ASSET_DIR / url.rsplit("/", 1)[-1] for key, url in STATIC_ASSET_URLS.items()}

# Exact 1:1 correspondence between official FreeSurfer aparc.annot cortical region
# names (34 per hemisphere) and FS_surface_workflow facet base names in pipelines/fsqc/qc.json.
DK_APARC_TO_FS_SURFACE_BASE: dict[str, str] = {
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

FS_SURFACE_BASE_TO_DK_APARC: dict[str, str] = {base: aparc for aparc, base in DK_APARC_TO_FS_SURFACE_BASE.items()}

# All 21 canonical FS_volume_workflow facets in pipelines/fsqc/qc.json order.
FS_VOLUME_21_FACETS: tuple[str, ...] = (
    "L whol thal",
    "R whol thal",
    "L gl pallid",
    "R gl pallid",
    "L putamen n",
    "R putamen n",
    "L caudate n",
    "R caudate n",
    "L accumbens",
    "R accumbens",
    "L ventrl DC",
    "R ventrl DC",
    "L hippocamp",
    "R hippocamp",
    "L whol amyg",
    "R whol amyg",
    "M brainstem",
    "L cerebl WM",
    "R cerebl WM",
    "L cerebl cx",
    "R cerebl cx",
)

# The 7 FS_volume_workflow structures outside the cerebral SCGM subcortical GLB meshes,
# expressed in the exact same RAS (mm) coordinate space as brain_atlas.glb so Three.js
# can render procedural anatomical targets seamlessly beneath the cerebrum.
VOL21_PROCEDURAL_ANCHORS: dict[str, dict[str, Any]] = {
    "L ventrl DC": {
        "mesh_key": "vol_l_ventrl_dc",
        "hemisphere": "L",
        "cluster": "diencephalon",
        "centroid_mni": [-9.5, -15.5, -10.0],
        "semi_axes_mm": [7.5, 9.0, 6.5],
        "shape": "ellipsoid",
    },
    "R ventrl DC": {
        "mesh_key": "vol_r_ventrl_dc",
        "hemisphere": "R",
        "cluster": "diencephalon",
        "centroid_mni": [9.5, -15.5, -10.0],
        "semi_axes_mm": [7.5, 9.0, 6.5],
        "shape": "ellipsoid",
    },
    "M brainstem": {
        "mesh_key": "vol_m_brainstem",
        "hemisphere": "M",
        "cluster": "midline",
        "centroid_mni": [0.0, -28.0, -34.0],
        "semi_axes_mm": [11.5, 13.0, 22.0],
        "shape": "capsule",
    },
    "L cerebl WM": {
        "mesh_key": "vol_l_cerebl_wm",
        "hemisphere": "L",
        "cluster": "cerebellum",
        "centroid_mni": [-19.0, -56.0, -33.0],
        "semi_axes_mm": [14.0, 14.0, 11.5],
        "shape": "ellipsoid",
    },
    "R cerebl WM": {
        "mesh_key": "vol_r_cerebl_wm",
        "hemisphere": "R",
        "cluster": "cerebellum",
        "centroid_mni": [19.0, -56.0, -33.0],
        "semi_axes_mm": [14.0, 14.0, 11.5],
        "shape": "ellipsoid",
    },
    "L cerebl cx": {
        "mesh_key": "vol_l_cerebl_cx",
        "hemisphere": "L",
        "cluster": "cerebellum",
        "centroid_mni": [-26.0, -64.0, -37.0],
        "semi_axes_mm": [22.0, 22.0, 16.5],
        "shape": "ellipsoid",
    },
    "R cerebl cx": {
        "mesh_key": "vol_r_cerebl_cx",
        "hemisphere": "R",
        "cluster": "cerebellum",
        "centroid_mni": [26.0, -64.0, -37.0],
        "semi_axes_mm": [22.0, 22.0, 16.5],
        "shape": "ellipsoid",
    },
}

# Verified directly from ui/static/gamification/brain_atlas.glb vertex buffers
# (106 meshes: 68 FreeSurfer fsaverage5 DK cortical + 2 medial wall + 36 SCGM subcortical)
# and verified against FreeSurfer fsqc montage views.
ATLAS_GLB_ORIENTATION: dict[str, Any] = {
    "coordinate_system": "FSAVERAGE5_RAS_MM_Z_UP",
    "atlas": "desikan_killiany_aparc",
    "node_name_pattern": "dk_{hemi}_{aparc_name} | dk_{hemi}_medialwall | roi_{id:03d}",
    "root_node_name": "world",
    "mesh_count": 106,
    "cortical_mesh_count": 68,
    "medial_wall_mesh_count": 2,
    "subcortical_mesh_count": 36,
    "bbox_min": [-68.7888, -104.692, -48.3923],
    "bbox_max": [69.8464, 69.1561, 79.211],
    "center": [0.5288, -17.768, 15.4093],
    "extents": [138.6352, 173.8481, 127.6032],
    "bounding_radius": 91.7431,
    "raw_glb_axes": {
        "left": [-1.0, 0.0, 0.0],
        "right": [1.0, 0.0, 0.0],
        "anterior": [0.0, 1.0, 0.0],
        "posterior": [0.0, -1.0, 0.0],
        "superior": [0.0, 0.0, 1.0],
        "inferior": [0.0, 0.0, -1.0],
    },
    # Applying rotation.x = -pi/2 in Three.js converts RAS Z-up (x, y, z) to
    # right-handed Three.js Y-up (x, z, -y), keeping Left=-X, Right=+X, Superior=+Y,
    # Inferior=-Y, Anterior=-Z, Posterior=+Z without any left/right mirroring.
    "threejs_y_up_transform": {
        "rotation_euler_xyz_rad": [-1.5707963267948966, 0.0, 0.0],
        "center_after_rotation": [0.5288, 15.4093, 17.768],
        "bbox_min_after_rotation": [-68.7888, -48.3923, -69.1561],
        "bbox_max_after_rotation": [69.8464, 79.211, 104.692],
        "axes": {
            "left": [-1.0, 0.0, 0.0],
            "right": [1.0, 0.0, 0.0],
            "superior": [0.0, 1.0, 0.0],
            "inferior": [0.0, -1.0, 0.0],
            "anterior": [0.0, 0.0, -1.0],
            "posterior": [0.0, 0.0, 1.0],
        },
    },
    "camera_views": {
        "lh.pial.left": {
            "label": "LH Lateral (lh.pial.left)",
            "visible_hemispheres": ["L"],
            "camera_direction_raw_mni": [-1.0, 0.0, 0.0],
            "up_raw_mni": [0.0, 0.0, 1.0],
            "camera_direction_three_yup": [-1.0, 0.0, 0.0],
            "up_three_yup": [0.0, 1.0, 0.0],
            "distance_multiplier": 3.0,
            "screen_left_anatomy": "Anterior",
            "screen_right_anatomy": "Posterior",
            "screen_up_anatomy": "Superior",
        },
        "lh.pial.right": {
            "label": "LH Medial (lh.pial.right)",
            "visible_hemispheres": ["L"],
            "camera_direction_raw_mni": [1.0, 0.0, 0.0],
            "up_raw_mni": [0.0, 0.0, 1.0],
            "camera_direction_three_yup": [1.0, 0.0, 0.0],
            "up_three_yup": [0.0, 1.0, 0.0],
            "distance_multiplier": 3.0,
            "screen_left_anatomy": "Posterior",
            "screen_right_anatomy": "Anterior",
            "screen_up_anatomy": "Superior",
        },
        "rh.pial.left": {
            "label": "RH Medial (rh.pial.left)",
            "visible_hemispheres": ["R"],
            "camera_direction_raw_mni": [-1.0, 0.0, 0.0],
            "up_raw_mni": [0.0, 0.0, 1.0],
            "camera_direction_three_yup": [-1.0, 0.0, 0.0],
            "up_three_yup": [0.0, 1.0, 0.0],
            "distance_multiplier": 3.0,
            "screen_left_anatomy": "Anterior",
            "screen_right_anatomy": "Posterior",
            "screen_up_anatomy": "Superior",
        },
        "rh.pial.right": {
            "label": "RH Lateral (rh.pial.right)",
            "visible_hemispheres": ["R"],
            "camera_direction_raw_mni": [1.0, 0.0, 0.0],
            "up_raw_mni": [0.0, 0.0, 1.0],
            "camera_direction_three_yup": [1.0, 0.0, 0.0],
            "up_three_yup": [0.0, 1.0, 0.0],
            "distance_multiplier": 3.0,
            "screen_left_anatomy": "Posterior",
            "screen_right_anatomy": "Anterior",
            "screen_up_anatomy": "Superior",
        },
        "Overview": {
            "label": "Dual-Hemisphere Overview",
            "visible_hemispheres": ["L", "R"],
            "camera_direction_raw_mni": [-0.6402, 0.6402, 0.4247],
            "up_raw_mni": [0.0, 0.0, 1.0],
            "camera_direction_three_yup": [-0.6402, 0.4247, -0.6402],
            "up_three_yup": [0.0, 1.0, 0.0],
            "distance_multiplier": 3.2,
            "screen_left_anatomy": "Right-Anterior",
            "screen_right_anatomy": "Left-Posterior",
            "screen_up_anatomy": "Superior",
        },
    },
}

MEDIAL_WALL_ROI_NAMES: frozenset[str] = frozenset({"dk_lh_medialwall", "dk_rh_medialwall"})

_ROI_NUM_RE = re.compile(r"^(?:roi_)?(\d+)$", re.IGNORECASE)
_DK_MESH_RE = re.compile(r"^dk_(lh|rh)_([a-z0-9_]+)$", re.IGNORECASE)


def _load_atlas_mappings(
    manifest_path: Path | None = None,
) -> tuple[
    dict[str, str],
    dict[str, str],
    dict[str, HemisphereCode],
    frozenset[str],
    frozenset[str],
    dict[str, str],
    dict[str, list[float]],
    dict[str, list[float]],
    dict[str, list[float]],
]:
    """Load exact 1:1 DK-68 cortical, medial-wall, and SCGM-36 mappings from ``dk_aparc_manifest.json``."""
    path = manifest_path or STATIC_ASSET_FILES["dk_aparc_manifest_json"]
    with path.open("r", encoding="utf-8") as fh:
        manifest = json.load(fh)

    roi_to_dk68: dict[str, str] = {}
    roi_to_vol21: dict[str, str] = {}
    roi_hemi: dict[str, HemisphereCode] = {}
    dk_aparc_colors: dict[str, str] = {}
    roi_centroids: dict[str, list[float]] = {}
    dk68_centroids: dict[str, list[float]] = {}
    cortical_rois: list[str] = []
    subcortical_rois: list[str] = []

    # 1. All 68 native FreeSurfer Desikan-Killiany cortical regions (exact 1:1 mapping + official LUT colors).
    for region in manifest["cortical_regions"]:
        mesh_name = str(region["mesh_name"])
        hemi: HemisphereCode = "L" if region["hemi"] == "L" else "R"
        facet = str(region["fsqc_facet"])
        color_hex = str(region["color_hex"]).lower()
        centroid = [round(float(c), 2) for c in region["centroid_ras"]]

        cortical_rois.append(mesh_name)
        roi_to_dk68[mesh_name] = facet
        roi_hemi[mesh_name] = hemi
        dk_aparc_colors[facet] = color_hex
        dk_aparc_colors[mesh_name] = color_hex
        roi_centroids[mesh_name] = centroid
        dk68_centroids[facet] = list(centroid)

    # 2. Both medial wall closure meshes (non-targetable background tissue, zero medial-view holes).
    for region in manifest["medial_wall_regions"]:
        mesh_name = str(region["mesh_name"])
        hemi = "L" if region["hemi"] == "L" else "R"
        color_hex = str(region["color_hex"]).lower()
        centroid = [round(float(c), 2) for c in region["centroid_ras"]]

        roi_hemi[mesh_name] = hemi
        dk_aparc_colors[mesh_name] = color_hex
        roi_centroids[mesh_name] = centroid

    # 3. All 36 anatomical SCGM subcortical meshes (roi_211..roi_246) -> 14 cerebral FS_volume_workflow facets.
    vol_centroid_accum: dict[str, list[list[float]]] = {}
    for region in manifest["subcortical_regions"]:
        mesh_name = str(region["mesh_name"])
        hemi = "L" if region["hemi"] == "L" else "R"
        vol_facet = str(region["fsqc_volume_facet"])
        centroid = [round(float(c), 2) for c in region["centroid_ras"]]

        subcortical_rois.append(mesh_name)
        roi_to_vol21[mesh_name] = vol_facet
        roi_hemi[mesh_name] = hemi
        roi_centroids[mesh_name] = centroid
        vol_centroid_accum.setdefault(vol_facet, []).append(centroid)

    vol21_centroids: dict[str, list[float]] = {}
    for facet in FS_VOLUME_21_FACETS:
        if facet in vol_centroid_accum:
            pts = vol_centroid_accum[facet]
            n = float(len(pts))
            vol21_centroids[facet] = [
                round(sum(p[0] for p in pts) / n, 2),
                round(sum(p[1] for p in pts) / n, 2),
                round(sum(p[2] for p in pts) / n, 2),
            ]
        elif facet in VOL21_PROCEDURAL_ANCHORS:
            vol21_centroids[facet] = list(VOL21_PROCEDURAL_ANCHORS[facet]["centroid_mni"])

    return (
        roi_to_dk68,
        roi_to_vol21,
        roi_hemi,
        frozenset(cortical_rois),
        frozenset(subcortical_rois),
        dk_aparc_colors,
        roi_centroids,
        dict(sorted(dk68_centroids.items())),
        vol21_centroids,
    )


(
    ROI_TO_DK68_MAP,
    ROI_TO_VOL21_MAP,
    ROI_HEMI_MAP,
    CORTICAL_ROI_NAMES,
    SUBCORTICAL_ROI_NAMES,
    DK_APARC_COLORS,
    ROI_CENTROIDS_MNI,
    DK68_CENTROIDS_MNI,
    VOL21_CENTROIDS_MNI,
) = _load_atlas_mappings()


def _build_reverse_map(mapping: dict[str, str], keys: tuple[str, ...] | None = None) -> dict[str, list[str]]:
    """Build deterministic ``{facet: [roi_name, ...]}`` reverse index."""
    result: dict[str, list[str]] = {facet: [] for facet in keys} if keys is not None else {}
    for roi_key, facet in mapping.items():
        result.setdefault(facet, []).append(roi_key)
    for roi_list in result.values():
        roi_list.sort()
    return result


DK68_TO_ROIS_MAP: dict[str, list[str]] = _build_reverse_map(ROI_TO_DK68_MAP)
VOL21_TO_ROIS_MAP: dict[str, list[str]] = _build_reverse_map(ROI_TO_VOL21_MAP, keys=FS_VOLUME_21_FACETS)


def normalize_roi_name(roi: int | str) -> str:
    """Normalize a FreeSurfer DK mesh name (``dk_{lh,rh}_*``) or numeric/``roi_###`` identifier."""
    if isinstance(roi, bool):
        raise ValueError(f"Invalid ROI identifier: {roi!r}")
    if isinstance(roi, int):
        if not 1 <= roi <= 246:
            raise ValueError(f"Numeric ROI id out of range [1, 246]: {roi}")
        return f"roi_{roi:03d}"

    raw = str(roi).strip()
    dk_match = _DK_MESH_RE.match(raw)
    if dk_match:
        canonical = f"dk_{dk_match.group(1).lower()}_{dk_match.group(2).lower()}"
        if canonical in CORTICAL_ROI_NAMES or canonical in MEDIAL_WALL_ROI_NAMES:
            return canonical
        raise ValueError(f"Unknown FreeSurfer Desikan-Killiany mesh identifier: {roi!r}")

    num_match = _ROI_NUM_RE.match(raw)
    if num_match:
        roi_id = int(num_match.group(1))
        if not 1 <= roi_id <= 246:
            raise ValueError(f"Numeric ROI id out of range [1, 246]: {roi_id}")
        return f"roi_{roi_id:03d}"

    raise ValueError(f"Invalid brain atlas ROI identifier: {roi!r}")


def parse_glb_bounds(glb_path: Path | None = None) -> dict[str, Any]:
    """Parse a binary glTF 2.0 (``.glb``) directly with ``struct``/``json`` and return node names and bounds."""
    path = glb_path or STATIC_ASSET_FILES["brain_atlas_glb"]
    with path.open("rb") as fh:
        header = fh.read(12)
        if len(header) < 12:
            raise ValueError(f"GLB file too short: {path}")
        magic, version, total_length = struct.unpack("<4sII", header)
        if magic != b"glTF" or version != 2:
            raise ValueError(f"Invalid GLB header magic={magic!r}, version={version}")
        json_len, json_type = struct.unpack("<I4s", fh.read(8))
        if json_type != b"JSON":
            raise ValueError(f"Expected GLB JSON chunk, got {json_type!r}")
        gltf = json.loads(fh.read(json_len).decode("utf-8"))
        bin_len, bin_type = struct.unpack("<I4s", fh.read(8))
        if bin_type != b"BIN\x00":
            raise ValueError(f"Expected GLB BIN chunk, got {bin_type!r}")
        bin_data = fh.read(bin_len)

    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    accessors = gltf.get("accessors", [])
    buffer_views = gltf.get("bufferViews", [])

    gmin = [float("inf"), float("inf"), float("inf")]
    gmax = [float("-inf"), float("-inf"), float("-inf")]
    mesh_node_names: list[str] = []

    for node in nodes:
        if "mesh" not in node:
            continue
        mesh_node_names.append(str(node.get("name", "")))
        mesh = meshes[node["mesh"]]
        pos_idx = mesh["primitives"][0]["attributes"]["POSITION"]
        acc = accessors[pos_idx]
        bv = buffer_views[acc["bufferView"]]
        offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = bv.get("byteStride", 12)
        for i in range(acc["count"]):
            x, y, z = struct.unpack_from("<fff", bin_data, offset + i * stride)
            if x < gmin[0]:
                gmin[0] = x
            if y < gmin[1]:
                gmin[1] = y
            if z < gmin[2]:
                gmin[2] = z
            if x > gmax[0]:
                gmax[0] = x
            if y > gmax[1]:
                gmax[1] = y
            if z > gmax[2]:
                gmax[2] = z

    center = [(gmin[k] + gmax[k]) / 2.0 for k in range(3)]
    extents = [gmax[k] - gmin[k] for k in range(3)]

    max_r2 = 0.0
    for node in nodes:
        if "mesh" not in node:
            continue
        mesh = meshes[node["mesh"]]
        acc = accessors[mesh["primitives"][0]["attributes"]["POSITION"]]
        bv = buffer_views[acc["bufferView"]]
        offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = bv.get("byteStride", 12)
        for i in range(acc["count"]):
            x, y, z = struct.unpack_from("<fff", bin_data, offset + i * stride)
            r2 = (x - center[0]) ** 2 + (y - center[1]) ** 2 + (z - center[2]) ** 2
            if r2 > max_r2:
                max_r2 = r2

    return {
        "total_length": total_length,
        "mesh_node_names": mesh_node_names,
        "bbox_min": [round(v, 4) for v in gmin],
        "bbox_max": [round(v, 4) for v in gmax],
        "center": [round(v, 4) for v in center],
        "extents": [round(v, 4) for v in extents],
        "bounding_radius": round(math.sqrt(max_r2), 4),
    }


def build_atlas_mapping_payload() -> dict[str, Any]:
    """Return a JSON-serializable native FreeSurfer DK-68 + SCGM-36 atlas bundle payload."""
    return {
        "atlas": "desikan_killiany_aparc",
        "atlas_label": "FreeSurfer Desikan-Killiany (aparc)",
        "roi_count": len(CORTICAL_ROI_NAMES) + len(SUBCORTICAL_ROI_NAMES),
        "cortical_roi_count": len(CORTICAL_ROI_NAMES),
        "subcortical_roi_count": len(SUBCORTICAL_ROI_NAMES),
        "medial_wall_rois": sorted(MEDIAL_WALL_ROI_NAMES),
        "dk_aparc_colors": dict(DK_APARC_COLORS),
        "asset_urls": dict(STATIC_ASSET_URLS),
        "orientation": copy.deepcopy(ATLAS_GLB_ORIENTATION),
        "roi_to_dk68": dict(ROI_TO_DK68_MAP),
        "dk68_to_rois": {k: list(v) for k, v in DK68_TO_ROIS_MAP.items()},
        "roi_to_vol21": dict(ROI_TO_VOL21_MAP),
        "vol21_to_rois": {k: list(v) for k, v in VOL21_TO_ROIS_MAP.items()},
        "vol21_procedural_anchors": copy.deepcopy(VOL21_PROCEDURAL_ANCHORS),
        "roi_hemi": dict(ROI_HEMI_MAP),
        "cortical_rois": sorted(CORTICAL_ROI_NAMES),
        "subcortical_rois": sorted(SUBCORTICAL_ROI_NAMES),
        "roi_centroids_mni": {k: list(v) for k, v in ROI_CENTROIDS_MNI.items()},
        "dk68_centroids_mni": {k: list(v) for k, v in DK68_CENTROIDS_MNI.items()},
        "vol21_centroids_mni": {k: list(v) for k, v in VOL21_CENTROIDS_MNI.items()},
    }
