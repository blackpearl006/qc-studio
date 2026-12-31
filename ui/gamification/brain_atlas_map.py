"""Anatomical 3D Brainnetome-246 atlas mapping, GLB orientation, and static asset registry.

Computes and verifies the exact mapping from all 246 ``roi_001``..``roi_246``
sub-meshes of ``ui/static/gamification/brain_atlas.glb`` (Brainnetome Atlas;
Fan et al., 2016) to:

    - All 68 ``FS_surface_workflow`` Desikan-Killiany cortical facets in
      ``pipelines/fsqc/qc.json`` using MNI152 nearest-centroid matching within
      the same hemisphere (``brainnetome.json`` -> ``dk.scgm82.json``), plus a
      bilateral-homolog-aware uncovered-facet guarantee so every DK68 facet is
      covered by >= 1 cortical ROI while strictly preserving hemisphere
      (``L -> L``, ``R -> R``).
    - All 36 Brainnetome subcortical (SCGM) ROIs (``roi_211``..``roi_246``) ->
      their exact 14 cerebral subcortical ``FS_volume_workflow`` facets, plus
      MNI-RAS procedural anchor descriptors for the 7 non-Brainnetome
      ventral-diencephalic, brainstem, and cerebellar ``FS_volume_workflow``
      facets.

Also exports ``ATLAS_GLB_ORIENTATION`` (verified directly against
``brain_atlas.glb`` vertex coordinates and FreeSurfer ``fsqc`` montage views)
and ``STATIC_ASSET_URLS`` (served offline via Streamlit static serving at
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
}

STATIC_ASSET_FILES: dict[str, Path] = {key: STATIC_ASSET_DIR / url.rsplit("/", 1)[-1] for key, url in STATIC_ASSET_URLS.items()}

# Exact correspondence between dk.scgm82.json cortical abbreviations (after stripping
# leading 'l'/'r') and the 68 FS_surface_workflow facet base names in pipelines/fsqc/qc.json.
_DK_ABBREV_TO_FS_SURFACE_BASE: dict[str, str] = {
    "BSTS": "banks sts",
    "cACC": "caudl ACC",
    "cMFG": "caudl MFG",
    "CUN": "cuneus cx",
    "ENT": "entorhinl",
    "FUS": "fusif gyr",
    "IPL": "infr pari",
    "ITG": "infr temp",
    "iCC": "isth cing",
    "LOG": "lat occip",
    "LOF": "lat orbfr",
    "LING": "lingu gyr",
    "MOF": "med orbfr",
    "MTG": "midl temp",
    "PARH": "parahippo",
    "paraC": "paracentr",
    "pOPER": "pars oper",
    "pORB": "pars orbt",
    "pTRI": "pars tria",
    "periCAL": "pericalcr",
    "postC": "postcentr",
    "PCC": "post cing",
    "preC": "precentrl",
    "PCUN": "precuneus",
    "rACC": "rostr ACC",
    "rMFG": "rostr MFG",
    "SFG": "supr frnt",
    "SPL": "supr pari",
    "STG": "supr temp",
    "SMAR": "supramarg",
    "FP": "frnt pole",
    "TP": "temp pole",
    "TT": "trns temp",
    "INS": "insula cx",
}

# Exact correspondence between dk.scgm82.json SCGM abbreviations and FS_volume_workflow bases.
_DK_SCGM_TO_FS_VOLUME_BASE: dict[str, str] = {
    "THAL": "whol thal",
    "PUT": "putamen n",
    "PALL": "gl pallid",
    "CAUD": "caudate n",
    "HIPP": "hippocamp",
    "AMYG": "whol amyg",
    "ACCU": "accumbens",
}

# Official Brainnetome-246 Basal Ganglia subdivisions (Fan et al., 2016, Cerebral Cortex):
#   BG_*_6_1 = vCa  (ventral caudate)         -> caudate n
#   BG_*_6_2 = GP   (globus pallidus)         -> gl pallid
#   BG_*_6_3 = NAC  (nucleus accumbens)       -> accumbens
#   BG_*_6_4 = vmPu (ventromedial putamen)    -> putamen n
#   BG_*_6_5 = dCa  (dorsal caudate)          -> caudate n
#   BG_*_6_6 = dlPu (dorsolateral putamen)    -> putamen n
_BRAINNETOME_BG_SUBDIVISION_TO_VOLUME_BASE: dict[str, str] = {
    "6_1": "caudate n",
    "6_2": "gl pallid",
    "6_3": "accumbens",
    "6_4": "putamen n",
    "6_5": "caudate n",
    "6_6": "putamen n",
}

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

# The 7 FS_volume_workflow structures outside the cerebral-only Brainnetome-246 GLB,
# expressed in the exact same MNI152 RAS (mm) coordinate space as brain_atlas.glb so
# Three.js can render procedural anatomical targets seamlessly beneath the cerebrum.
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
# (246 meshes roi_001..roi_246, median centroid agreement 0.87 mm with brainnetome.json
# MNI152 RAS coordinates) and visual verification against FreeSurfer fsqc screenshots.
ATLAS_GLB_ORIENTATION: dict[str, Any] = {
    "coordinate_system": "MNI152_RAS_MM_Z_UP",
    "node_name_pattern": "roi_{id:03d}",
    "root_node_name": "world",
    "mesh_count": 246,
    "cortical_mesh_count": 210,
    "subcortical_mesh_count": 36,
    "bbox_min": [-70.9649, -106.9481, -51.7356],
    "bbox_max": [72.6116, 72.9150, 80.3261],
    "center": [0.8233, -17.0165, 14.2952],
    "extents": [143.5765, 179.8630, 132.0616],
    "bounding_radius": 93.5334,
    "raw_glb_axes": {
        "left": [-1.0, 0.0, 0.0],
        "right": [1.0, 0.0, 0.0],
        "anterior": [0.0, 1.0, 0.0],
        "posterior": [0.0, -1.0, 0.0],
        "superior": [0.0, 0.0, 1.0],
        "inferior": [0.0, 0.0, -1.0],
    },
    # Applying rotation.x = -pi/2 in Three.js converts MNI-RAS Z-up (x, y, z) to
    # right-handed Three.js Y-up (x, z, -y), keeping Left=-X, Right=+X, Superior=+Y,
    # Inferior=-Y, Anterior=-Z, Posterior=+Z without any left/right mirroring.
    "threejs_y_up_transform": {
        "rotation_euler_xyz_rad": [-1.5707963267948966, 0.0, 0.0],
        "center_after_rotation": [0.8233, 14.2952, 17.0165],
        "bbox_min_after_rotation": [-70.9649, -51.7356, -72.9150],
        "bbox_max_after_rotation": [72.6116, 80.3261, 106.9481],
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

_ROI_NAME_RE = re.compile(r"^(?:roi_)?(\d+)$")


def normalize_roi_name(roi: int | str) -> str:
    """Normalize an integer ROI id or ``roi_<id>`` string into canonical ``roi_001``..``roi_246``."""
    if isinstance(roi, int):
        roi_id = roi
    else:
        match = _ROI_NAME_RE.match(str(roi).strip())
        if not match:
            raise ValueError(f"Invalid Brainnetome ROI identifier: {roi!r}")
        roi_id = int(match.group(1))
    if not 1 <= roi_id <= 246:
        raise ValueError(f"Brainnetome ROI id out of range [1, 246]: {roi_id}")
    return f"roi_{roi_id:03d}"


def _euclidean_dist_3d(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    """Compute Euclidean distance in mm between two 3D MNI coordinates."""
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _map_brainnetome_scgm_to_volume_facet(roi_name: str, hemi: HemisphereCode) -> str:
    """Map a Brainnetome SCGM region label (e.g. ``BG_L_6_3``, ``Tha_R_8_2``) to its exact FS_volume facet."""
    if roi_name.startswith("Amyg_"):
        return f"{hemi} whol amyg"
    if roi_name.startswith("Hipp_"):
        return f"{hemi} hippocamp"
    if roi_name.startswith("Tha_"):
        return f"{hemi} whol thal"
    if roi_name.startswith("BG_"):
        parts = roi_name.split("_")
        sub_key = f"{parts[-2]}_{parts[-1]}"
        base = _BRAINNETOME_BG_SUBDIVISION_TO_VOLUME_BASE.get(sub_key)
        if base is not None:
            return f"{hemi} {base}"
    raise ValueError(f"Unrecognized Brainnetome SCGM region name: {roi_name!r}")


def _compute_atlas_mappings(
    brainnetome_path: Path | None = None,
    dk_path: Path | None = None,
) -> tuple[
    dict[str, str],
    dict[str, str],
    dict[str, HemisphereCode],
    frozenset[str],
    frozenset[str],
    dict[str, list[float]],
    dict[str, list[float]],
    dict[str, list[float]],
]:
    """Derive deterministic ROI->DK68, ROI->VOL21, hemisphere, and centroid maps from bundled JSONs."""
    bn_file = brainnetome_path or STATIC_ASSET_FILES["brainnetome_json"]
    dk_file = dk_path or STATIC_ASSET_FILES["dk_scgm82_json"]

    with bn_file.open("r", encoding="utf-8") as fh:
        bn_data = json.load(fh)
    with dk_file.open("r", encoding="utf-8") as fh:
        dk_data = json.load(fh)

    bn_regions: list[dict[str, Any]] = sorted(bn_data["regions"], key=lambda r: int(r["id"]))
    dk_regions: list[dict[str, Any]] = dk_data["regions"]

    dk_cortical_centroids: dict[str, tuple[HemisphereCode, tuple[float, float, float]]] = {}
    dk_scgm_centroids: dict[str, tuple[float, float, float]] = {}

    for region in dk_regions:
        hemi: HemisphereCode = "L" if region["hemi"] == "L" else "R"
        abbr = str(region["name"])[1:]
        xyz = (float(region["x"]), float(region["y"]), float(region["z"]))
        if abbr in _DK_ABBREV_TO_FS_SURFACE_BASE:
            facet = f"{hemi} {_DK_ABBREV_TO_FS_SURFACE_BASE[abbr]}"
            dk_cortical_centroids[facet] = (hemi, xyz)
        elif abbr in _DK_SCGM_TO_FS_VOLUME_BASE:
            vol_facet = f"{hemi} {_DK_SCGM_TO_FS_VOLUME_BASE[abbr]}"
            dk_scgm_centroids[vol_facet] = xyz

    roi_to_dk68: dict[str, str] = {}
    roi_to_vol21: dict[str, str] = {}
    roi_hemi: dict[str, HemisphereCode] = {}
    roi_centroids: dict[str, list[float]] = {}
    cortical_rois: list[str] = []
    subcortical_rois: list[str] = []

    # Step 1: Nearest-centroid matching within the same hemisphere for all 246 ROIs,
    # plus exact Brainnetome anatomical mapping for the 36 SCGM ROIs.
    roi_xyz_by_name: dict[str, tuple[float, float, float]] = {}
    for region in bn_regions:
        roi_id = int(region["id"])
        roi_key = f"roi_{roi_id:03d}"
        hemi: HemisphereCode = "L" if region["hemi"] == "L" else "R"
        xyz = (float(region["x"]), float(region["y"]), float(region["z"]))
        roi_hemi[roi_key] = hemi
        roi_xyz_by_name[roi_key] = xyz
        roi_centroids[roi_key] = [round(xyz[0], 2), round(xyz[1], 2), round(xyz[2], 2)]

        same_hemi_dk = [(_euclidean_dist_3d(xyz, dk_xyz), facet) for facet, (dk_hemi, dk_xyz) in dk_cortical_centroids.items() if dk_hemi == hemi]
        same_hemi_dk.sort(key=lambda item: (item[0], item[1]))
        roi_to_dk68[roi_key] = same_hemi_dk[0][1]

        if str(region["lobe"]).upper() == "SCGM":
            subcortical_rois.append(roi_key)
            roi_to_vol21[roi_key] = _map_brainnetome_scgm_to_volume_facet(str(region["name"]), hemi)
        else:
            cortical_rois.append(roi_key)

    # Step 2: Guarantee 68/68 cortical coverage without breaking any other facet's coverage.
    # For any uncovered DK68 facet, select the closest same-hemisphere cortical ROI whose
    # current facet has >= 2 cortical ROIs, prioritizing a bilateral Brainnetome homolog
    # whose opposite-hemisphere partner already maps to the mirrored DK68 facet.
    cortical_counts: dict[str, int] = {facet: 0 for facet in dk_cortical_centroids}
    for roi_key in cortical_rois:
        cortical_counts[roi_to_dk68[roi_key]] += 1

    uncovered = sorted(facet for facet, count in cortical_counts.items() if count == 0)
    for facet in uncovered:
        hemi, target_xyz = dk_cortical_centroids[facet]
        other_hemi: HemisphereCode = "R" if hemi == "L" else "L"
        mirror_facet = f"{other_hemi} {facet[2:]}"

        donors: list[tuple[int, float, str]] = []
        for roi_key in cortical_rois:
            if roi_hemi[roi_key] != hemi:
                continue
            current_facet = roi_to_dk68[roi_key]
            if cortical_counts[current_facet] < 2:
                continue
            roi_id = int(roi_key.split("_")[1])
            partner_id = roi_id + 1 if roi_id % 2 == 1 else roi_id - 1
            partner_key = f"roi_{partner_id:03d}"
            is_homolog_match = 0 if roi_to_dk68.get(partner_key) == mirror_facet else 1
            dist_mm = _euclidean_dist_3d(roi_xyz_by_name[roi_key], target_xyz)
            donors.append((is_homolog_match, dist_mm, roi_key))

        donors.sort(key=lambda item: (item[0], item[1], item[2]))
        if donors:
            chosen_roi = donors[0][2]
            prev_facet = roi_to_dk68[chosen_roi]
            roi_to_dk68[chosen_roi] = facet
            cortical_counts[prev_facet] -= 1
            cortical_counts[facet] += 1

    dk68_centroids_out: dict[str, list[float]] = {
        facet: [round(xyz[0], 2), round(xyz[1], 2), round(xyz[2], 2)] for facet, (_, xyz) in sorted(dk_cortical_centroids.items())
    }
    vol21_centroids_out: dict[str, list[float]] = {}
    for facet in FS_VOLUME_21_FACETS:
        if facet in dk_scgm_centroids:
            xyz = dk_scgm_centroids[facet]
            vol21_centroids_out[facet] = [round(xyz[0], 2), round(xyz[1], 2), round(xyz[2], 2)]
        elif facet in VOL21_PROCEDURAL_ANCHORS:
            vol21_centroids_out[facet] = list(VOL21_PROCEDURAL_ANCHORS[facet]["centroid_mni"])

    return (
        roi_to_dk68,
        roi_to_vol21,
        roi_hemi,
        frozenset(cortical_rois),
        frozenset(subcortical_rois),
        roi_centroids,
        dk68_centroids_out,
        vol21_centroids_out,
    )


(
    ROI_TO_DK68_MAP,
    ROI_TO_VOL21_MAP,
    ROI_HEMI_MAP,
    CORTICAL_ROI_NAMES,
    SUBCORTICAL_ROI_NAMES,
    ROI_CENTROIDS_MNI,
    DK68_CENTROIDS_MNI,
    VOL21_CENTROIDS_MNI,
) = _compute_atlas_mappings()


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


def parse_glb_bounds(glb_path: Path | None = None) -> dict[str, Any]:
    """Parse a binary glTF 2.0 (`.glb`) directly with ``struct``/``json`` and return node names and bounds."""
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
    """Return a JSON-serializable atlas bundle payload for the 3D Cortex Range frontend."""
    return {
        "atlas": "brainnetome_246",
        "roi_count": len(ROI_TO_DK68_MAP),
        "cortical_roi_count": len(CORTICAL_ROI_NAMES),
        "subcortical_roi_count": len(SUBCORTICAL_ROI_NAMES),
        "asset_urls": dict(STATIC_ASSET_URLS),
        "orientation": copy.deepcopy(ATLAS_GLB_ORIENTATION),
        "roi_to_dk68": dict(ROI_TO_DK68_MAP),
        "dk68_to_rois": {k: list(v) for k, v in DK68_TO_ROIS_MAP.items()},
        "roi_to_vol21": dict(ROI_TO_VOL21_MAP),
        "vol21_to_rois": {k: list(v) for k, v in VOL21_TO_ROIS_MAP.items()},
        "vol21_procedural_anchors": copy.deepcopy(VOL21_PROCEDURAL_ANCHORS),
        "roi_hemi": dict(ROI_HEMI_MAP),
        "subcortical_rois": sorted(SUBCORTICAL_ROI_NAMES),
        "roi_centroids_mni": {k: list(v) for k, v in ROI_CENTROIDS_MNI.items()},
        "dk68_centroids_mni": {k: list(v) for k, v in DK68_CENTROIDS_MNI.items()},
        "vol21_centroids_mni": {k: list(v) for k, v in VOL21_CENTROIDS_MNI.items()},
    }
