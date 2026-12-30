"""Stealth asset sanitizer and cohort-mimic alias generator for blind Sentinel probes.

Guarantees that blind Sentinel scans presented during review never leak their
originating ``sentinel_id``, disk filenames, source ``sub-*`` identifiers, SVG
comments/titles/descriptions, or NIfTI 80-byte ``hdr['descrip']`` fields.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import random
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from PIL import Image, ImageOps

from models.sentinel_models import SentinelItem, StealthMode

_XML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_SVG_TITLE_RE = re.compile(r"<title\b[^>]*>.*?</title>", re.IGNORECASE | re.DOTALL)
_SVG_DESC_RE = re.compile(r"<desc\b[^>]*>.*?</desc>", re.IGNORECASE | re.DOTALL)
_SVG_METADATA_RE = re.compile(r"<metadata\b[^>]*>.*?</metadata>", re.IGNORECASE | re.DOTALL)
_BIDS_SUB_RE = re.compile(r"\bsub-[A-Za-z0-9]+")
_COHORT_PATTERN_RE = re.compile(r"^(sub-)([A-Za-z_-]*?)(\d+)$")

_FORBIDDEN_ALIAS_TOKENS = ("sentinel", "gold", "catch", "probe", "calibration", "reference")

LATERALIZED_FREESURFER_TASKS: frozenset[str] = frozenset(
    {
        "FS_surface_workflow",
        "FS_volume_workflow",
    }
)


def _deterministic_rng(seed_material: str) -> random.Random:
    """Create an isolated deterministic PRNG from arbitrary seed text."""
    digest = hashlib.sha256(seed_material.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _infer_cohort_id_pattern(cohort_participant_ids: Sequence[str]) -> tuple[str, str, int]:
    """Infer ``(sub_prefix, site_prefix, digit_width)`` from cohort participant IDs.

    Examples:
        - ``["sub-CMH0001", "sub-CMH0002"]`` -> ``("sub-", "CMH", 4)``
        - ``["sub-01", "sub-02"]`` -> ``("sub-", "", 2)``
        - ``[]`` -> ``("sub-", "CASE", 4)``
    """
    counts: dict[tuple[str, str, int], int] = {}
    for raw_pid in cohort_participant_ids:
        pid = str(raw_pid or "").strip()
        if not pid:
            continue
        if not pid.startswith("sub-"):
            pid = f"sub-{pid}"
        match = _COHORT_PATTERN_RE.match(pid)
        if match:
            key = (match.group(1), match.group(2), len(match.group(3)))
            counts[key] = counts.get(key, 0) + 1

    if counts:
        best_pattern = max(counts.items(), key=lambda kv: (kv[1], kv[0][2]))[0]
        return best_pattern

    # Fallback: preserve common alphabetic prefix after 'sub-' when IDs are alphanumeric.
    for raw_pid in cohort_participant_ids:
        pid = str(raw_pid or "").strip()
        if pid.startswith("sub-") and len(pid) > 4:
            body = pid[4:]
            alpha_prefix = re.match(r"^[A-Za-z]+", body)
            if alpha_prefix:
                prefix_text = alpha_prefix.group(0)
                if not any(tok in prefix_text.lower() for tok in _FORBIDDEN_ALIAS_TOKENS):
                    return ("sub-", prefix_text, max(4, len(body) - len(prefix_text)))

    return ("sub-", "QC", 4)


def _infer_cohort_session_id(qc_cohort: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """Return the most common non-empty session label in ``qc_cohort``, or ``None``."""
    counts: dict[str, int] = {}
    for entry in qc_cohort:
        sid = entry.get("session_id")
        if sid is not None and str(sid).strip():
            sid_text = str(sid).strip()
            counts[sid_text] = counts.get(sid_text, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: kv[1])[0]


def generate_presentation_alias(
    qc_cohort: Sequence[Mapping[str, Any]] | Sequence[str],
    *,
    stealth_mode: StealthMode = "semi_blind",
    case_index: int = 1,
    used_aliases: Optional[Iterable[str]] = None,
    seed_key: str = "sentinel-alias",
) -> tuple[str, Optional[str]]:
    """Generate a blind ``(presentation_alias, presentation_session_id)`` pair.

    Under ``semi_blind`` mode, mimics the cohort's exact BIDS subject ID regex
    pattern (e.g., ``sub-CMH8942`` for a ``sub-CMH0001`` cohort) while ensuring
    zero collision with any real cohort participant ID or previously issued
    alias. Under ``strict_blind`` mode, returns an anonymized sequential
    ``Case #N`` label.

    Args:
        qc_cohort: Cohort entries (dicts with ``participant_id`` / ``session_id``)
            or plain participant ID strings.
        stealth_mode: ``'semi_blind'`` or ``'strict_blind'``.
        case_index: 1-based case counter used under ``strict_blind`` mode.
        used_aliases: Previously issued aliases to avoid colliding with.
        seed_key: Deterministic seed string for reproducible alias generation.

    Returns:
        Tuple ``(presentation_alias, presentation_session_id)``.
    """
    cohort_entries: list[Mapping[str, Any]] = []
    cohort_pids: list[str] = []
    for entry in qc_cohort:
        if isinstance(entry, Mapping):
            cohort_entries.append(entry)
            pid = str(entry.get("participant_id", "")).strip()
            if pid:
                cohort_pids.append(pid)
        else:
            pid = str(entry or "").strip()
            if pid:
                cohort_pids.append(pid)

    mimic_session = _infer_cohort_session_id(cohort_entries)

    if stealth_mode == "strict_blind":
        idx = max(1, int(case_index))
        return (f"Case #{idx}", None)

    forbidden: set[str] = set()
    for pid in cohort_pids:
        norm = pid if pid.startswith("sub-") else f"sub-{pid}"
        forbidden.add(norm.lower())
        forbidden.add(pid.lower())
    if used_aliases:
        for alias in used_aliases:
            forbidden.add(str(alias).strip().lower())

    sub_prefix, site_prefix, digit_width = _infer_cohort_id_pattern(cohort_pids)
    rng = _deterministic_rng(f"{seed_key}:{case_index}:{len(forbidden)}")

    # Search within inferred digit width first, preferring high-range numbers unlikely
    # to look like early cohort indices, then widen digit_width if saturated.
    for width in (digit_width, digit_width + 1, digit_width + 2):
        low = 10 ** max(0, width - 1) if width > 1 else 1
        high = (10**width) - 1
        mid = low + (high - low) // 2
        for attempt in range(256):
            num = rng.randint(mid, high) if attempt < 160 else rng.randint(low, high)
            candidate = f"{sub_prefix}{site_prefix}{num:0{width}d}"
            if candidate.lower() not in forbidden:
                return (candidate, mimic_session)

    fallback = f"{sub_prefix}{site_prefix}{900000 + max(1, int(case_index))}"
    return (fallback, mimic_session)


def sanitize_svg_content(
    svg_text: str,
    presentation_alias: str,
    *,
    forbidden_tokens: Optional[Iterable[str]] = None,
) -> str:
    """Strip identifying metadata, comments, and ``sub-*`` tokens from SVG XML.

    Preserves embedded ``<style>`` ``@keyframes`` animations, ``viewBox``, and
    all geometric primitives while eliminating ``<title>``, ``<desc>``,
    ``<metadata>``, XML comments, raw ``sub-*`` IDs, and any explicit
    ``forbidden_tokens`` (such as ``sentinel_id`` or source filenames).

    Args:
        svg_text: Raw SVG markup string.
        presentation_alias: Blind alias replacing any embedded ``sub-*`` tokens.
        forbidden_tokens: Additional literal strings (e.g., ``sentinel_id``) to
            scrub case-insensitively.

    Returns:
        Sanitized SVG markup string.
    """
    if not svg_text:
        return ""

    cleaned = _XML_COMMENT_RE.sub("", svg_text)
    cleaned = _SVG_TITLE_RE.sub("", cleaned)
    cleaned = _SVG_DESC_RE.sub("", cleaned)
    cleaned = _SVG_METADATA_RE.sub("", cleaned)

    alias_replacement = (
        presentation_alias if presentation_alias.startswith("sub-") else re.sub(r"[^A-Za-z0-9_-]+", "_", presentation_alias).strip("_")
    )
    if not alias_replacement:
        alias_replacement = "case"

    cleaned = _BIDS_SUB_RE.sub(alias_replacement, cleaned)

    if forbidden_tokens:
        for token in forbidden_tokens:
            tok_text = str(token or "").strip()
            if len(tok_text) >= 2:
                cleaned = re.sub(re.escape(tok_text), alias_replacement, cleaned, flags=re.IGNORECASE)

    return cleaned


def sanitize_nifti_bytes(
    source: Path | str | bytes,
    *,
    compress: Optional[bool] = None,
    allow_lr_flip: bool = False,
) -> bytes:
    """Load a NIfTI volume and return in-memory bytes with header metadata zeroed.

    Uses ``nibabel`` to zero the 80-byte ``hdr['descrip']``, ``aux_file``, and
    ``db_name`` fields and strip NIfTI header extensions that can embed file
    paths or subject IDs. Never modifies files on disk and strictly forbids
    left-right flips on 3D/4D NIfTI volumes.

    Args:
        source: Path to a ``.nii`` / ``.nii.gz`` file, or raw NIfTI bytes.
        compress: If ``True``, return gzip-compressed ``.nii.gz`` bytes; if
            ``False``, return uncompressed ``.nii`` bytes; if ``None``, match
            the input's compression format.
        allow_lr_flip: Always forbidden for NIfTI volumes; passing ``True``
            raises ``ValueError``.

    Returns:
        Sanitized NIfTI payload as in-memory ``bytes``.

    Raises:
        ValueError: If ``allow_lr_flip`` is ``True`` or input is not valid NIfTI.
    """
    if allow_lr_flip:
        raise ValueError("Left-right flip transforms (lr_flip_montage) are strictly forbidden on NIfTI volumes.")

    import nibabel as nib
    import numpy as np

    is_gzipped = False
    if isinstance(source, (bytes, bytearray)):
        raw_bytes = bytes(source)
        is_gzipped = len(raw_bytes) >= 2 and raw_bytes[:2] == b"\x1f\x8b"
        uncompressed = gzip.decompress(raw_bytes) if is_gzipped else raw_bytes
        img = nib.Nifti1Image.from_bytes(uncompressed)
    else:
        path = Path(source)
        is_gzipped = path.name.lower().endswith(".gz")
        img = nib.load(str(path))

    data = np.asanyarray(img.dataobj)
    hdr = img.header.copy()

    # Zero identifying free-text header fields (80-byte descrip + aux_file + db_name).
    if "descrip" in hdr:
        hdr["descrip"] = b""
    if "aux_file" in hdr:
        hdr["aux_file"] = b""
    if "db_name" in hdr:
        hdr["db_name"] = b""
    if hasattr(hdr, "extensions") and hdr.extensions is not None:
        hdr.extensions.clear()

    sanitized_img = nib.Nifti1Image(data, img.affine, hdr)
    nii_bytes = sanitized_img.to_bytes()

    should_compress = is_gzipped if compress is None else bool(compress)
    return gzip.compress(nii_bytes) if should_compress else nii_bytes


def sanitize_caption_text(
    text: str,
    presentation_alias: str,
    *,
    forbidden_tokens: Optional[Iterable[str]] = None,
) -> str:
    """Scrub raw subject IDs, filenames, and Sentinel tokens from UI captions/tabs."""
    cleaned = str(text or "")
    cleaned = _BIDS_SUB_RE.sub(presentation_alias, cleaned)
    if forbidden_tokens:
        for token in forbidden_tokens:
            tok = str(token or "").strip()
            if len(tok) >= 2:
                cleaned = re.sub(re.escape(tok), presentation_alias, cleaned, flags=re.IGNORECASE)
    return cleaned


_CANONICAL_TASK_VIEW_LABELS: dict[str, tuple[str, ...]] = {
    "FS_surface_workflow": (
        "lh.pial.left",
        "lh.pial.right",
        "rh.pial.left",
        "rh.pial.right",
    ),
    "FS_volume_workflow": (
        "screenshots / {alias}",
        "skullstrip / {alias}",
        "hypothalamus",
    ),
}


def _safe_virtual_tab_key(index: int, ext_type: str, presentation_alias: str, stealth_mode: StealthMode) -> str:
    """Build a blind montage dictionary key that never reveals disk paths or sentinel IDs."""
    if stealth_mode == "strict_blind":
        return f"view_{index + 1}_{ext_type}"
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", presentation_alias).strip("_") or "case"
    return f"{slug}_view_{index + 1}_{ext_type}"


def _canonical_virtual_tab_label(
    index: int,
    presentation_alias: str,
    *,
    qc_task: Optional[str] = None,
) -> str:
    """Build a stealth virtual tab label mimicking canonical real-scan view names.

    Never reads disk filenames or ``sentinel_id`` tokens, ensuring zero leakage
    while blending seamlessly with real ``FS_surface_workflow`` and
    ``FS_volume_workflow`` tab layouts.
    """
    templates = _CANONICAL_TASK_VIEW_LABELS.get(str(qc_task or "").strip())
    if templates and 0 <= index < len(templates):
        alias_clean = str(presentation_alias or "").strip() or "case"
        return templates[index].format(alias=alias_clean)
    return f"View {index + 1}"


def build_sanitized_montage_data(
    montage_paths: Sequence[str | Path],
    presentation_alias: str,
    *,
    qc_task: Optional[str] = None,
    stealth_mode: StealthMode = "semi_blind",
    forbidden_tokens: Optional[Iterable[str]] = None,
    apply_lr_flip: bool = False,
    auto_crop: bool = False,
    max_montage_rows: Optional[int] = None,
    max_montage_cols: Optional[int] = None,
    asset_root: Optional[Path] = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Build a blind in-memory montage dictionary and virtual tab caption map.

    Matches QC Studio's ``load_montage_data`` output schema
    (``{key: {"type": ..., "content": ...}}``) while replacing disk-derived keys
    with virtual alias keys and scrubbing SVGs in memory.

    Args:
        montage_paths: Sequence of SVG/PNG/JPEG file paths.
        presentation_alias: Blind subject alias for captions and SVG scrubbing.
        qc_task: Optional QC task identifier used to mimic canonical real-scan
            view tab labels (e.g., ``lh.pial.left`` for ``FS_surface_workflow``).
        stealth_mode: ``'semi_blind'`` or ``'strict_blind'``.
        forbidden_tokens: Tokens (e.g., ``sentinel_id``) to strip from SVGs.
        apply_lr_flip: Whether to horizontally mirror 2D raster montage images
            (caller MUST enforce neuroimaging lateralization safety first).
        auto_crop: Apply visualization-only empty-border auto-cropping in memory.
        max_montage_rows: Optional grid montage row ceiling.
        max_montage_cols: Optional grid montage column ceiling.
        asset_root: Optional base directory for relative montage paths.

    Returns:
        Tuple ``(montage_data_dict, virtual_captions_by_key)``.
    """
    image_data: dict[str, dict[str, Any]] = {}
    virtual_captions: dict[str, str] = {}
    pil_images_for_grid: list[Image.Image] = []

    tokens = list(forbidden_tokens or [])
    for idx, raw_path in enumerate(montage_paths):
        path = Path(raw_path)
        if not path.is_absolute() and asset_root is not None:
            path = asset_root / path
        if not path.is_file():
            continue

        ext = path.suffix.lower()
        local_tokens = tokens + [path.stem, path.name]

        if ext == ".svg":
            raw_svg = path.read_text(encoding="utf-8")
            clean_svg = sanitize_svg_content(raw_svg, presentation_alias, forbidden_tokens=local_tokens)
            if auto_crop:
                try:
                    from utils.image_processing import auto_crop_svg_viewbox

                    clean_svg = auto_crop_svg_viewbox(clean_svg)
                except Exception:
                    pass
            key = _safe_virtual_tab_key(idx, "svg", presentation_alias, stealth_mode)
            image_data[key] = {"type": "svg", "content": clean_svg}
            virtual_captions[key] = _canonical_virtual_tab_label(idx, presentation_alias, qc_task=qc_task)
        elif ext in (".png", ".jpg", ".jpeg"):
            raster_type = "png" if ext == ".png" else "jpeg"
            with Image.open(path) as img:
                pil_img = img.convert("RGB") if img.mode != "RGB" else img.copy()
            if apply_lr_flip:
                pil_img = ImageOps.mirror(pil_img)
            if auto_crop:
                try:
                    from utils.image_processing import auto_crop_pil_image

                    pil_img = auto_crop_pil_image(pil_img)
                except Exception:
                    pass
            key = _safe_virtual_tab_key(idx, raster_type, presentation_alias, stealth_mode)
            image_data[key] = {"type": raster_type, "content": pil_img}
            virtual_captions[key] = _canonical_virtual_tab_label(idx, presentation_alias, qc_task=qc_task)
            pil_images_for_grid.append(pil_img)

    if len(pil_images_for_grid) > 1:
        try:
            from utils.image_processing import create_grid_montage

            grid_img = create_grid_montage(
                pil_images_for_grid,
                max_rows=max_montage_rows,
                max_cols=max_montage_cols,
                preserve_aspect_ratio=True,
                auto_bg_color=True,
            )
            combined: dict[str, dict[str, Any]] = {"montage": {"type": "png", "content": grid_img}}
            combined.update(image_data)
            captions_combined = {"montage": "montage"}
            captions_combined.update(virtual_captions)
            return combined, captions_combined
        except Exception:
            pass

    return image_data, virtual_captions


def build_sanitized_iqm_payload(
    iqm_override: Mapping[str, Any],
    presentation_alias: str,
    *,
    cohort_iqm_df: Optional[pd.DataFrame] = None,
    subject_column: str = "bids_name",
) -> dict[str, Any]:
    """Build sanitized IQM metrics and optional in-memory distribution DataFrame.

    Never mutates ``cohort_iqm_df`` in place and strips any source identifying
    columns, replacing the highlighted subject key with ``presentation_alias``.

    Args:
        iqm_override: Metric overrides configured on ``SentinelAssets``.
        presentation_alias: Blind alias shown on violin highlights or metric tables.
        cohort_iqm_df: Optional real cohort IQM distribution DataFrame.
        subject_column: Identifier column name in ``cohort_iqm_df``.

    Returns:
        Dict with keys ``'metrics'`` (dict) and optionally ``'distribution_df'``
        (a new ``pd.DataFrame`` containing an in-memory row for ``presentation_alias``).
    """
    identifying_keys = {"bids_name", "subject", "subject_id", "participant_id", "sentinel_id", "source_path"}
    clean_metrics: dict[str, Any] = {str(k): v for k, v in iqm_override.items() if str(k).lower() not in identifying_keys}
    result: dict[str, Any] = {
        "subject_alias": presentation_alias,
        "metrics": clean_metrics,
    }

    if cohort_iqm_df is not None and not cohort_iqm_df.empty and clean_metrics:
        df_copy = cohort_iqm_df.copy()
        col_name = subject_column
        if col_name not in df_copy.columns:
            for candidate in ("bids_name", "participant_id", "subject_id", "subject"):
                if candidate in df_copy.columns:
                    col_name = candidate
                    break
        synthetic_row: dict[str, Any] = {col: pd.NA for col in df_copy.columns}
        if col_name in df_copy.columns:
            synthetic_row[col_name] = presentation_alias
        for metric_key, metric_val in clean_metrics.items():
            if metric_key in df_copy.columns:
                synthetic_row[metric_key] = metric_val
        df_out = pd.concat([df_copy, pd.DataFrame([synthetic_row])], ignore_index=True)
        result["distribution_df"] = df_out

    return result


def is_lr_flip_allowed_for_sentinel(sentinel: SentinelItem) -> bool:
    """Return ``True`` only when horizontal mirroring is neuroimaging-safe.

    Enforces two hard neuroimaging invariants:
    1. NEVER allowed when base or overlay NIfTI volumes are present.
    2. Strictly forbidden on lateralized FreeSurfer tasks
       (``FS_surface_workflow``, ``FS_volume_workflow``) unless
       ``sentinel.assets.mirror_relabels_hemisphere`` is explicitly ``True``.
    """
    if sentinel.assets.base_mri_image_path or sentinel.assets.overlay_mri_image_path:
        return False
    if sentinel.qc_task in LATERALIZED_FREESURFER_TASKS:
        return bool(sentinel.assets.mirror_relabels_hemisphere)
    return True


_UNSET: Any = object()


def _resolve_session_montage_grid(
    max_montage_rows: Any,
    max_montage_cols: Any,
) -> tuple[Optional[int], Optional[int]]:
    """Resolve montage grid ceilings, inheriting ``SessionManager`` settings when omitted."""
    rows = max_montage_rows
    cols = max_montage_cols
    if rows is _UNSET or cols is _UNSET:
        try:
            from managers.session_manager import SessionManager

            if rows is _UNSET:
                session_rows = SessionManager.get_montage_max_rows()
                rows = int(session_rows) if isinstance(session_rows, int) and not isinstance(session_rows, bool) else None
            if cols is _UNSET:
                session_cols = SessionManager.get_montage_max_cols()
                cols = int(session_cols) if isinstance(session_cols, int) and not isinstance(session_cols, bool) else None
        except Exception:
            if rows is _UNSET:
                rows = None
            if cols is _UNSET:
                cols = None
    return (rows, cols)


def prepare_sanitized_probe_assets(
    sentinel: SentinelItem,
    presentation_alias: str,
    *,
    stealth_mode: StealthMode = "semi_blind",
    applied_transforms: Optional[Sequence[str]] = None,
    auto_crop: bool = False,
    max_montage_rows: Any = _UNSET,
    max_montage_cols: Any = _UNSET,
    asset_root: Optional[Path] = None,
    cohort_iqm_df: Optional[pd.DataFrame] = None,
) -> dict[str, Any]:
    """Sanitize all visual, NIfTI, and IQM assets for a Sentinel item in memory.

    Args:
        sentinel: Source ``SentinelItem`` being prepared for blind presentation.
        presentation_alias: Cohort-mimic or anonymized case alias.
        stealth_mode: ``'semi_blind'`` or ``'strict_blind'``.
        applied_transforms: Validated list of visual reuse transforms.
        auto_crop: Whether to auto-crop 2D montages in memory.
        max_montage_rows: Optional montage grid row ceiling; inherits ``SessionManager`` when omitted.
        max_montage_cols: Optional montage grid column ceiling; inherits ``SessionManager`` when omitted.
        asset_root: Optional base directory for resolving relative asset paths.
        cohort_iqm_df: Optional cohort IQM table for in-memory violin injection.

    Returns:
        Dictionary with keys ``'mri_data'``, ``'montage_data'``,
        ``'virtual_captions'``, ``'iqm_data'``, and ``'applied_transforms'``.
    """
    transforms = list(applied_transforms or [])
    apply_lr_flip = "lr_flip_montage" in transforms
    if apply_lr_flip and not is_lr_flip_allowed_for_sentinel(sentinel):
        raise ValueError(
            f"Transform 'lr_flip_montage' is forbidden for sentinel_id={sentinel.sentinel_id!r} "
            f"(qc_task={sentinel.qc_task!r}, mirror_relabels_hemisphere={sentinel.assets.mirror_relabels_hemisphere})."
        )

    mri_data: dict[str, Any] = {}
    for prefix, raw_path in (
        ("base", sentinel.assets.base_mri_image_path),
        ("overlay", sentinel.assets.overlay_mri_image_path),
    ):
        if not raw_path:
            continue
        path = Path(raw_path)
        if not path.is_absolute() and asset_root is not None:
            path = asset_root / path
        if path.is_file():
            mri_data[f"{prefix}_mri_image_bytes"] = sanitize_nifti_bytes(path, allow_lr_flip=False)
            mri_data[f"{prefix}_mri_virtual_name"] = f"{presentation_alias}_{prefix}.nii.gz"

    eff_rows, eff_cols = _resolve_session_montage_grid(max_montage_rows, max_montage_cols)
    forbidden_tokens = [sentinel.sentinel_id]
    montage_data, virtual_captions = build_sanitized_montage_data(
        sentinel.assets.montage_paths,
        presentation_alias,
        qc_task=sentinel.qc_task,
        stealth_mode=stealth_mode,
        forbidden_tokens=forbidden_tokens,
        apply_lr_flip=apply_lr_flip,
        auto_crop=auto_crop,
        max_montage_rows=eff_rows,
        max_montage_cols=eff_cols,
        asset_root=asset_root,
    )

    iqm_override = dict(sentinel.assets.iqm_override)
    if sentinel.assets.iqm_path and not iqm_override:
        iqm_file = Path(sentinel.assets.iqm_path)
        if not iqm_file.is_absolute() and asset_root is not None:
            iqm_file = asset_root / iqm_file
        if iqm_file.is_file():
            import json

            try:
                loaded = json.loads(iqm_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    iqm_override.update(loaded)
            except (OSError, ValueError):
                pass

    iqm_data = build_sanitized_iqm_payload(
        iqm_override,
        presentation_alias,
        cohort_iqm_df=cohort_iqm_df,
    )

    return {
        "mri_data": mri_data,
        "montage_data": montage_data,
        "virtual_captions": virtual_captions,
        "iqm_data": iqm_data,
        "applied_transforms": transforms,
    }


def sanitize_nifti_bytes_from_buffer(buffer: io.BytesIO, *, compress: Optional[bool] = None) -> bytes:
    """Convenience wrapper accepting an in-memory ``BytesIO`` NIfTI buffer."""
    return sanitize_nifti_bytes(buffer.getvalue(), compress=compress, allow_lr_flip=False)
