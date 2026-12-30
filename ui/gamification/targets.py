"""Task-to-target mapping for FreeSurfer surface, volumetric, preproc, and generic QC tasks.

Maps:
    - All 68 Desikan-Killiany cortical facets (``FS_surface_workflow``) to exact
      ``(hemisphere, lobe)`` pairs across ``frontal``, ``temporal``,
      ``parietal``, and ``occipital``.
    - All 21 subcortical/cerebellar/brainstem volumetric facets
      (``FS_volume_workflow``) to exact ``(hemisphere, cluster)`` pairs and
      ``subcortical`` / ``cerebellum`` lobes.
    - All 6 raw/preproc distortion facets (``FS_preproc_workflow``) to
      ``kind="artifact"``.
    - Single-rating tasks (e.g., ``fmriprep``, ``qsiprep``, ``xcpd``,
      ``noddireg``) to ``kind="verdict"``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Optional

from constants import QC_RATINGS
from gamification.protocol import AnatomicalLobe, Hemisphere, TargetDescriptor
from models.qc_models import RatingConfig

# Canonical Desikan-Killiany cortical parcel base name -> (lobe, full anatomical label)
_DK_BASE_TO_LOBE: dict[str, tuple[AnatomicalLobe, str]] = {
    # Frontal lobe (14 bilateral pairs = 28 facets)
    "frnt pole": ("frontal", "Frontal Pole"),
    "precentrl": ("frontal", "Precentral Gyrus"),
    "supr frnt": ("frontal", "Superior Frontal Gyrus"),
    "rostr ACC": ("frontal", "Rostral Anterior Cingulate"),
    "caudl ACC": ("frontal", "Caudal Anterior Cingulate"),
    "med orbfr": ("frontal", "Medial Orbitofrontal"),
    "caudl MFG": ("frontal", "Caudal Middle Frontal"),
    "rostr MFG": ("frontal", "Rostral Middle Frontal"),
    "lat orbfr": ("frontal", "Lateral Orbitofrontal"),
    "pars orbt": ("frontal", "Pars Orbitalis"),
    "pars tria": ("frontal", "Pars Triangularis"),
    "pars oper": ("frontal", "Pars Opercularis"),
    "paracentr": ("frontal", "Paracentral Lobule"),
    "insula cx": ("frontal", "Insular Cortex"),
    # Temporal lobe (9 bilateral pairs = 18 facets)
    "temp pole": ("temporal", "Temporal Pole"),
    "banks sts": ("temporal", "Banks of Superior Temporal Sulcus"),
    "supr temp": ("temporal", "Superior Temporal Gyrus"),
    "midl temp": ("temporal", "Middle Temporal Gyrus"),
    "infr temp": ("temporal", "Inferior Temporal Gyrus"),
    "trns temp": ("temporal", "Transverse Temporal Gyrus"),
    "entorhinl": ("temporal", "Entorhinal Cortex"),
    "fusif gyr": ("temporal", "Fusiform Gyrus"),
    "parahippo": ("temporal", "Parahippocampal Gyrus"),
    # Parietal lobe (7 bilateral pairs = 14 facets)
    "postcentr": ("parietal", "Postcentral Gyrus"),
    "supramarg": ("parietal", "Supramarginal Gyrus"),
    "supr pari": ("parietal", "Superior Parietal Lobule"),
    "precuneus": ("parietal", "Precuneus"),
    "post cing": ("parietal", "Posterior Cingulate"),
    "isth cing": ("parietal", "Isthmus Cingulate"),
    "infr pari": ("parietal", "Inferior Parietal Lobule"),
    # Occipital lobe (4 bilateral pairs = 8 facets)
    "cuneus cx": ("occipital", "Cuneus Cortex"),
    "pericalcr": ("occipital", "Pericalcarine Cortex"),
    "lingu gyr": ("occipital", "Lingual Gyrus"),
    "lat occip": ("occipital", "Lateral Occipital Cortex"),
}

# Exact 68-facet FreeSurfer surface map: facet_name -> (hemisphere, lobe)
FS_SURFACE_FACET_MAP: dict[str, tuple[Hemisphere, AnatomicalLobe]] = {}
_FS_SURFACE_LABELS: dict[str, str] = {}
for _base, (_lobe, _full_name) in _DK_BASE_TO_LOBE.items():
    for _hemi, _hemi_word in (("L", "Left"), ("R", "Right")):
        _facet_name = f"{_hemi} {_base}"
        FS_SURFACE_FACET_MAP[_facet_name] = (_hemi, _lobe)
        _FS_SURFACE_LABELS[_facet_name] = f"{_hemi_word} {_full_name}"

# Canonical volumetric base name -> (cluster, lobe, full anatomical label)
_VOLUME_BASE_TO_CLUSTER: dict[str, tuple[str, AnatomicalLobe, str]] = {
    # Diencephalon
    "whol thal": ("diencephalon", "subcortical", "Whole Thalamus"),
    "ventrl DC": ("diencephalon", "subcortical", "Ventral Diencephalon"),
    # Striatum
    "gl pallid": ("striatum", "subcortical", "Globus Pallidus"),
    "putamen n": ("striatum", "subcortical", "Putamen"),
    "caudate n": ("striatum", "subcortical", "Caudate Nucleus"),
    "accumbens": ("striatum", "subcortical", "Nucleus Accumbens"),
    # Medial Temporal
    "hippocamp": ("medial_temporal", "subcortical", "Hippocampus"),
    "whol amyg": ("medial_temporal", "subcortical", "Whole Amygdala"),
    # Cerebellum
    "cerebl WM": ("cerebellum", "cerebellum", "Cerebellar White Matter"),
    "cerebl cx": ("cerebellum", "cerebellum", "Cerebellar Cortex"),
}

# Exact 21-facet FreeSurfer volumetric map: facet_name -> (hemisphere, cluster)
FS_VOLUME_FACET_MAP: dict[str, tuple[Hemisphere, str]] = {
    "M brainstem": ("M", "midline"),
}
_FS_VOLUME_LOBES: dict[str, AnatomicalLobe] = {
    "M brainstem": "subcortical",
}
_FS_VOLUME_LABELS: dict[str, str] = {
    "M brainstem": "Midline Brainstem",
}
for _base, (_cluster, _lobe, _full_name) in _VOLUME_BASE_TO_CLUSTER.items():
    for _hemi, _hemi_word in (("L", "Left"), ("R", "Right")):
        _facet_name = f"{_hemi} {_base}"
        FS_VOLUME_FACET_MAP[_facet_name] = (_hemi, _cluster)
        _FS_VOLUME_LOBES[_facet_name] = _lobe
        _FS_VOLUME_LABELS[_facet_name] = f"{_hemi_word} {_full_name}"

# Exact 6-facet FreeSurfer preproc artifact set
FS_PREPROC_ARTIFACTS: frozenset[str] = frozenset(
    {
        "Cropped",
        "Aliasing",
        "Motion",
        "Susceptibility",
        "Ringing",
        "Inhomogeneity",
    }
)


def _normalize_rating_config(rating_config: RatingConfig | Mapping[str, Any] | None) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Extract normalized ``(rating_type, scale, facets)`` from a rating config."""
    if rating_config is None:
        return ("single", tuple(QC_RATINGS), ())

    if isinstance(rating_config, RatingConfig):
        cfg_type = rating_config.type
        scale = tuple(rating_config.scale) if rating_config.scale else tuple(QC_RATINGS)
        facets = tuple(rating_config.facets)
        return (cfg_type, scale, facets)

    if isinstance(rating_config, Mapping):
        raw_type = str(rating_config.get("type", "single")).strip().lower()
        cfg_type = "multi" if raw_type == "multi" else "single"
        raw_scale = rating_config.get("scale")
        scale = tuple(str(x).strip() for x in raw_scale if str(x).strip()) if isinstance(raw_scale, (list, tuple)) else tuple(QC_RATINGS)
        if not scale:
            scale = tuple(QC_RATINGS)
        raw_facets = rating_config.get("facets")
        facets = tuple(str(x).strip() for x in raw_facets if str(x).strip()) if isinstance(raw_facets, (list, tuple)) else ()
        return (cfg_type, scale, facets)

    raise TypeError(f"Unsupported rating_config type: {type(rating_config).__name__}")


def _infer_hemisphere_prefix(facet_name: str) -> Optional[Hemisphere]:
    """Infer hemisphere prefix (``'L'``, ``'R'``, or ``'M'``) for generic multi-facet names."""
    if facet_name.startswith("L "):
        return "L"
    if facet_name.startswith("R "):
        return "R"
    if facet_name.startswith("M "):
        return "M"
    return None


def build_targets_for_task(
    qc_task: str,
    rating_config: RatingConfig | Mapping[str, Any] | None = None,
    current_ratings: Mapping[str, Optional[str]] | Optional[str] = None,
) -> list[TargetDescriptor]:
    """Build normalized :class:`TargetDescriptor` entries for a QC task.

    Args:
        qc_task: QC task key from ``qc.json`` (e.g., ``'FS_surface_workflow'``).
        rating_config: Task rating schema (``RatingConfig``, dict, or ``None``
            for legacy single-rating tasks).
        current_ratings: Optional current ratings mapping ``{facet: rating}``
            or a single rating string for single-rating tasks.

    Returns:
        Ordered list of ``TargetDescriptor`` objects representing every
        rateable target on the task.
    """
    cfg_type, scale, facets = _normalize_rating_config(rating_config)

    if cfg_type != "multi" or not facets:
        if isinstance(current_ratings, Mapping):
            rating = current_ratings.get(qc_task)
        else:
            rating = current_ratings
        return [
            TargetDescriptor(
                target_id=qc_task,
                label=qc_task,
                kind="verdict",
                hemisphere=None,
                lobe=None,
                cluster=None,
                current_rating=rating,
                scale=scale,
                metadata={"qc_task": qc_task},
            )
        ]

    ratings_map: Mapping[str, Optional[str]] = current_ratings if isinstance(current_ratings, Mapping) else {}
    targets: list[TargetDescriptor] = []

    for index, facet in enumerate(facets):
        rating = ratings_map.get(facet)

        if facet in FS_SURFACE_FACET_MAP:
            hemisphere, lobe = FS_SURFACE_FACET_MAP[facet]
            targets.append(
                TargetDescriptor(
                    target_id=facet,
                    label=_FS_SURFACE_LABELS[facet],
                    kind="cortical",
                    hemisphere=hemisphere,
                    lobe=lobe,
                    cluster=None,
                    current_rating=rating,
                    scale=scale,
                    metadata={"qc_task": qc_task, "facet_index": index, "atlas": "desikan_killiany"},
                )
            )
        elif facet in FS_VOLUME_FACET_MAP:
            hemisphere, cluster = FS_VOLUME_FACET_MAP[facet]
            targets.append(
                TargetDescriptor(
                    target_id=facet,
                    label=_FS_VOLUME_LABELS[facet],
                    kind="volumetric",
                    hemisphere=hemisphere,
                    lobe=_FS_VOLUME_LOBES[facet],
                    cluster=cluster,
                    current_rating=rating,
                    scale=scale,
                    metadata={"qc_task": qc_task, "facet_index": index, "atlas": "aseg"},
                )
            )
        elif facet in FS_PREPROC_ARTIFACTS:
            targets.append(
                TargetDescriptor(
                    target_id=facet,
                    label=facet,
                    kind="artifact",
                    hemisphere=None,
                    lobe=None,
                    cluster=None,
                    current_rating=rating,
                    scale=scale,
                    metadata={"qc_task": qc_task, "facet_index": index, "category": "preproc_artifact"},
                )
            )
        else:
            targets.append(
                TargetDescriptor(
                    target_id=facet,
                    label=facet,
                    kind="facet",
                    hemisphere=_infer_hemisphere_prefix(facet),
                    lobe=None,
                    cluster=None,
                    current_rating=rating,
                    scale=scale,
                    metadata={"qc_task": qc_task, "facet_index": index},
                )
            )

    return targets
