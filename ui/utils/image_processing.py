"""Image processing utilities for QC Studio.

This module provides functions for auto-cropping visualization images and SVGs,
as well as creating aspect-ratio-safe grid montages.
"""

from collections import Counter
from io import BytesIO
import math
from pathlib import Path
import re
import statistics
from typing import Optional

from PIL import Image, ImageChops, ImageOps

from .data_loaders import _load_image_from_file

_MIN_CONTENT_AREA_FRACTION = 0.05
_MIN_PAD_PX = 4
_MAX_PAD_PX = 16

_ROOT_SVG_TAG_RE = re.compile(r"<svg\b[^>]*>", re.IGNORECASE | re.DOTALL)
_VIEWBOX_ATTR_RE = re.compile(
    r"""(\bviewBox\s*=\s*)(["'])\s*"""
    r"""([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*[,\s]\s*"""
    r"""([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*[,\s]\s*"""
    r"""([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*[,\s]\s*"""
    r"""([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*\2""",
    re.IGNORECASE,
)
_CSS_ZERO_OPACITY_RE = re.compile(
    r"(?<![a-zA-Z0-9_-])opacity\s*:\s*(?:0(?:\.0+)?|\.0+)(?![.\d])",
    re.IGNORECASE,
)
_ATTR_ZERO_OPACITY_RE = re.compile(
    r"""(?<![a-zA-Z0-9_-])(opacity\s*=\s*)(["'])(?:0(?:\.0+)?|\.0+)\2""",
    re.IGNORECASE,
)


def _detect_corner_bg_color(img: Image.Image) -> tuple[int, int, int]:
    """Detect the majority RGB background color from an image's four corners."""
    rgb = img.convert("RGB") if img.mode != "RGB" else img
    w, h = rgb.size
    corners = [
        rgb.getpixel((0, 0)),
        rgb.getpixel((w - 1, 0)),
        rgb.getpixel((0, h - 1)),
        rgb.getpixel((w - 1, h - 1)),
    ]
    return Counter(corners).most_common(1)[0][0]


def _detect_dominant_bg_color(
    images: list[Image.Image],
    default: tuple[int, int, int] = (255, 255, 255),
) -> tuple[int, int, int]:
    """Detect the dominant corner background color across a list of images."""
    all_corners: list[tuple[int, int, int]] = []
    for img in images:
        if img.width <= 0 or img.height <= 0:
            continue
        rgb = img.convert("RGB") if img.mode != "RGB" else img
        w, h = rgb.size
        all_corners.extend(
            [
                rgb.getpixel((0, 0)),
                rgb.getpixel((w - 1, 0)),
                rgb.getpixel((0, h - 1)),
                rgb.getpixel((w - 1, h - 1)),
            ]
        )
    if not all_corners:
        return default
    return Counter(all_corners).most_common(1)[0][0]


def _content_bbox_for_image(img: Image.Image, tolerance: int = 8) -> Optional[tuple[int, int, int, int]]:
    """Compute the tight foreground bounding box against the detected border background.

    Handles both opaque images (black MRI/FreeSurfer or white plot backgrounds)
    and transparent-background RGBA/LA images (such as rasterized SVGs without
    an explicit background rectangle).
    """
    w, h = img.size
    if w <= 0 or h <= 0:
        return None

    if img.mode in ("RGBA", "LA"):
        alpha = img.getchannel("A")
        corner_alphas = [
            alpha.getpixel((0, 0)),
            alpha.getpixel((w - 1, 0)),
            alpha.getpixel((0, h - 1)),
            alpha.getpixel((w - 1, h - 1)),
        ]
        if sum(1 for a in corner_alphas if a <= tolerance) >= 3:
            mask = alpha.point(lambda p: 255 if p > tolerance else 0)
            return mask.getbbox()

    rgb = img.convert("RGB") if img.mode != "RGB" else img
    bg_color = _detect_corner_bg_color(rgb)
    bg = Image.new("RGB", rgb.size, bg_color)
    diff = ImageChops.difference(rgb, bg).convert("L")
    mask = diff.point(lambda p: 255 if p > tolerance else 0)
    return mask.getbbox()


def auto_crop_pil_image(
    img: Image.Image,
    tolerance: int = 8,
    pad_frac: float = 0.02,
    min_savings_pct: float = 3.0,
) -> Image.Image:
    """Trim uniform empty borders from a PIL image in memory with safety guardrails.

    Dynamically detects the majority 4-corner background color (handling both
    black MRI/FreeSurfer renders and white plot backgrounds) and crops to the
    tight foreground bounding box with symmetric safety padding so pial
    contours and ``L``/``R`` orientation markers are never clipped.

    Args:
        img: Source PIL image to inspect and optionally crop.
        tolerance: Per-pixel grayscale difference threshold above background
            considered foreground (default: 8).
        pad_frac: Symmetric safety margin as a fraction of ``max(cw, ch)``,
            clamped to ``[4, 16]`` pixels (default: 0.02).
        min_savings_pct: Minimum area reduction percentage required to apply a
            crop; images below this threshold are returned unchanged (default: 3.0).

    Returns:
        PIL.Image: Cropped image, or the original image unchanged if any
        guardrail triggers (blank/corrupt content, ``< 5%`` foreground area, or
        area savings below ``min_savings_pct``).
    """
    w, h = img.size
    if w <= 0 or h <= 0:
        return img

    bbox = _content_bbox_for_image(img, tolerance=tolerance)
    if bbox is None:
        return img

    left, top, right, bottom = bbox
    cw = right - left
    ch = bottom - top
    orig_area = w * h

    # Blank/corrupt guardrail: avoid cropping down to tiny noise specks.
    if (cw * ch) / orig_area < _MIN_CONTENT_AREA_FRACTION:
        return img

    pad = max(_MIN_PAD_PX, min(_MAX_PAD_PX, round(pad_frac * max(cw, ch))))
    x0 = max(0, left - pad)
    y0 = max(0, top - pad)
    x1 = min(w, right + pad)
    y1 = min(h, bottom + pad)

    cropped_area = (x1 - x0) * (y1 - y0)
    savings_pct = (1.0 - (cropped_area / orig_area)) * 100.0
    if savings_pct < min_savings_pct:
        return img

    return img.crop((x0, y0, x1, y1))


def _format_svg_number(value: float) -> str:
    """Format a floating-point SVG viewBox coordinate without trailing zeros."""
    formatted = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if formatted in ("", "-0") else formatted


def auto_crop_svg_viewbox(
    svg_text: str,
    tolerance: int = 8,
    pad_frac: float = 0.02,
    min_savings_pct: float = 3.0,
    probe_dpi: int = 36,
) -> str:
    """Tighten an SVG's root ``viewBox`` to trim empty borders while preserving styles.

    Neutralizes CSS ``opacity: 0`` rules on a temporary probe copy before
    low-DPI rasterization with ``cairosvg`` so initially hidden ``@keyframes``
    toggle layers are included in the bounding box and never clipped. Only the
    root ``<svg viewBox="...">`` attribute is rewritten in the returned string,
    preserving 100% of ``<style>``, ``@keyframes``, and vector fidelity.

    Args:
        svg_text: Raw SVG markup string.
        tolerance: Per-pixel grayscale difference threshold above background
            considered foreground (default: 8).
        pad_frac: Symmetric viewBox safety padding as a fraction of the tight
            content span ``max(tw, th)`` (default: 0.02).
        min_savings_pct: Minimum area reduction percentage required to rewrite
            ``viewBox`` (default: 3.0).
        probe_dpi: Low DPI used for the temporary rasterization probe
            (default: 36).

    Returns:
        str: SVG string with tightened root ``viewBox``, or the original
        ``svg_text`` unchanged if ``viewBox`` is absent, ``cairosvg`` fails, or
        any guardrail triggers.
    """
    if not isinstance(svg_text, str) or not svg_text.strip():
        return svg_text

    svg_match = _ROOT_SVG_TAG_RE.search(svg_text)
    if svg_match is None:
        return svg_text

    root_tag = svg_match.group(0)
    vb_match = _VIEWBOX_ATTR_RE.search(root_tag)
    if vb_match is None:
        return svg_text

    vx = float(vb_match.group(3))
    vy = float(vb_match.group(4))
    vw = float(vb_match.group(5))
    vh = float(vb_match.group(6))
    if vw <= 0.0 or vh <= 0.0:
        return svg_text

    # Neutralize opacity: 0 only on the temporary probe copy so hidden
    # @keyframes toggle layers contribute to the measured content bounds.
    probe_svg = _CSS_ZERO_OPACITY_RE.sub("opacity: 1", svg_text)
    probe_svg = _ATTR_ZERO_OPACITY_RE.sub(r"\g<1>\g<2>1\g<2>", probe_svg)

    try:
        import cairosvg

        png_bytes = cairosvg.svg2png(bytestring=probe_svg.encode("utf-8"), dpi=probe_dpi)
        with Image.open(BytesIO(png_bytes)) as probe_img:
            probe_img.load()
            img_w, img_h = probe_img.size
            if img_w <= 0 or img_h <= 0:
                return svg_text
            bbox = _content_bbox_for_image(probe_img, tolerance=tolerance)
    except Exception:
        return svg_text

    if bbox is None:
        return svg_text

    left, top, right, bottom = bbox
    cw = right - left
    ch = bottom - top
    if (cw * ch) / (img_w * img_h) < _MIN_CONTENT_AREA_FRACTION:
        return svg_text

    sx = vw / img_w
    sy = vh / img_h
    tx0 = vx + left * sx
    ty0 = vy + top * sy
    tx1 = vx + right * sx
    ty1 = vy + bottom * sy
    tw = tx1 - tx0
    th = ty1 - ty0

    pad_v = pad_frac * max(tw, th)
    new_vx = max(vx, tx0 - pad_v)
    new_vy = max(vy, ty0 - pad_v)
    new_vx1 = min(vx + vw, tx1 + pad_v)
    new_vy1 = min(vy + vh, ty1 + pad_v)
    new_vw = new_vx1 - new_vx
    new_vh = new_vy1 - new_vy
    if new_vw <= 0.0 or new_vh <= 0.0:
        return svg_text

    savings_pct = (1.0 - (new_vw * new_vh) / (vw * vh)) * 100.0
    if savings_pct < min_savings_pct:
        return svg_text

    quote = vb_match.group(2)
    new_vb_value = " ".join(_format_svg_number(v) for v in (new_vx, new_vy, new_vw, new_vh))
    new_root_tag = root_tag[: vb_match.start()] + f"{vb_match.group(1)}{quote}{new_vb_value}{quote}" + root_tag[vb_match.end() :]
    return svg_text[: svg_match.start()] + new_root_tag + svg_text[svg_match.end() :]


def _pack_mixed_aspect_banner_montage(
    regular_images: list[Image.Image],
    banner_images: list[Image.Image],
    *,
    padding: int,
    bg_color: tuple[int, int, int],
    max_rows: Optional[int],
    max_cols: Optional[int],
) -> Image.Image:
    """Pack regular tiles on top row(s) and ultra-wide banner tiles on full-width rows below."""
    reg_cell_w = max(img.width for img in regular_images)
    reg_cell_h = max(img.height for img in regular_images)
    n_reg = len(regular_images)

    col_limit = min(max_cols, n_reg) if max_cols else n_reg
    if max_rows == 1:
        reg_cols = max(1, col_limit)
    else:
        reg_cols = max(1, min(col_limit, max(2, math.ceil(math.sqrt(n_reg))) if n_reg > 1 else 1))
    reg_rows = (n_reg + reg_cols - 1) // reg_cols

    inner_width = reg_cols * reg_cell_w + max(0, reg_cols - 1) * padding

    # Fit regular tiles into uniform regular cells (preserving exact aspect ratio).
    fitted_regular: list[Image.Image] = []
    for img in regular_images:
        tile = img.convert("RGB") if img.mode != "RGB" else img
        if tile.width != reg_cell_w or tile.height != reg_cell_h:
            tile = ImageOps.contain(tile, (reg_cell_w, reg_cell_h), method=Image.Resampling.LANCZOS)
        fitted_regular.append(tile)

    # Fit each ultra-wide banner tile cleanly across the full canvas inner width without upscaling.
    fitted_banners: list[Image.Image] = []
    for img in banner_images:
        tile = img.convert("RGB") if img.mode != "RGB" else img
        if tile.width > inner_width:
            scaled_h = max(1, round(tile.height * (inner_width / tile.width)))
            tile = tile.resize((inner_width, scaled_h), Image.Resampling.LANCZOS)
        fitted_banners.append(tile)

    reg_block_h = reg_rows * reg_cell_h + max(0, reg_rows - 1) * padding
    banner_block_h = sum(b.height for b in fitted_banners) + len(fitted_banners) * padding
    total_width = inner_width + 2 * padding
    total_height = padding + reg_block_h + banner_block_h + padding

    montage = Image.new("RGB", (total_width, total_height), bg_color)

    for idx, tile in enumerate(fitted_regular):
        r = idx // reg_cols
        c = idx % reg_cols
        x = padding + c * (reg_cell_w + padding) + (reg_cell_w - tile.width) // 2
        y = padding + r * (reg_cell_h + padding) + (reg_cell_h - tile.height) // 2
        montage.paste(tile, (x, y))

    cursor_y = padding + reg_block_h + padding
    for banner in fitted_banners:
        x = padding + (inner_width - banner.width) // 2
        montage.paste(banner, (x, cursor_y))
        cursor_y += banner.height + padding

    return montage


def create_grid_montage(
    images,
    padding=10,
    bg_color=(255, 255, 255),
    max_rows=None,
    max_cols=None,
    preserve_aspect_ratio: bool = False,
    auto_bg_color: bool = False,
):
    """Create a grid montage of images with aspect ratio close to 1 (square).

    Arranges multiple images in a grid layout optimized for square aspect ratio.
    By default all images are resized to uniform cell dimensions for backward
    compatibility; set ``preserve_aspect_ratio=True`` to fit each tile into its
    cell via ``ImageOps.contain`` without distortion, and ``auto_bg_color=True``
    to detect the dominant corner background color across tiles.

    Args:
            images: List of PIL.Image objects or file paths (str/Path) to images.
                            Supported formats: SVG, PNG, JPG, JPEG.
                            Can mix PIL Images and file paths in the same list.
            padding: Padding (in pixels) between images and around the border (default: 10)
            bg_color: RGB tuple for background/padding color (default: white).
                    Ignored when ``auto_bg_color=True`` and tiles are non-empty.
            max_rows: Maximum number of rows in grid (default: None for auto-calculate).
                              If set, limits grid to this many rows.
            max_cols: Maximum number of columns in grid (default: None for auto-calculate).
                              If set, limits grid to this many columns.
            preserve_aspect_ratio: If True, fit each tile into its grid cell
                    using ``ImageOps.contain`` and center it on the montage
                    background instead of stretching to ``(max_width, max_height)``
                    (default: False).
            auto_bg_color: If True, detect the dominant corner background color
                    across all tiles instead of using ``bg_color`` (default: False).

    Returns:
            PIL.Image: Montage image combining all input images in grid layout

    Raises:
            ValueError: If images list is empty or file loading fails

    Example:
            >>> from PIL import Image
            >>> # Using PIL Images
            >>> img1 = Image.open('image1.png')
            >>> img2 = Image.open('image2.png')
            >>> montage = create_grid_montage([img1, img2])
            >>>
            >>> # Using file paths (mix of SVG and raster)
            >>> montage = create_grid_montage(['plot1.svg', 'plot2.png', 'plot3.jpg'])
            >>>
            >>> # With custom grid constraints
            >>> montage = create_grid_montage([img1, img2, img3, img4], max_rows=2, max_cols=2)
    """
    if not images:
        raise ValueError("images list cannot be empty")

    # Load all images, converting file paths to PIL Images as needed
    loaded_images = []
    for img_input in images:
        if isinstance(img_input, Image.Image):
            # Already a PIL Image
            if img_input.mode != "RGB":
                img_input = img_input.convert("RGB")
            loaded_images.append(img_input)
        elif isinstance(img_input, (str, Path)):
            # File path - load and convert if necessary
            try:
                img = _load_image_from_file(img_input)
                loaded_images.append(img)
            except ValueError as e:
                print(f"Error loading image {img_input}: {e}")
                raise
        else:
            raise ValueError(f"Invalid image input: {type(img_input)}. " f"Expected PIL.Image or file path (str/Path)")

    images = loaded_images
    effective_bg_color = _detect_dominant_bg_color(images, default=bg_color) if auto_bg_color else bg_color

    # Mixed-aspect packing for preserve_aspect_ratio=True when not forced to a single column:
    # prevents ultra-wide strips (e.g., 7200x800 hypothalamus) from inflating every cell
    # or squishing adjacent 4:3 volumetric tiles into a tiny strip.
    if preserve_aspect_ratio and len(images) >= 2 and max_cols != 1:
        aspects = [img.width / max(1, img.height) for img in images]
        min_ar = min(aspects)
        max_ar = max(aspects)
        if max_ar / max(min_ar, 1e-6) >= 2.5:
            median_ar = statistics.median(aspects)
            banner_threshold = max(3.5, 2.2 * median_ar)
            banner_imgs = [img for img, ar in zip(images, aspects) if ar >= banner_threshold]
            regular_imgs = [img for img, ar in zip(images, aspects) if ar < banner_threshold]
            if banner_imgs and regular_imgs:
                return _pack_mixed_aspect_banner_montage(
                    regular_imgs,
                    banner_imgs,
                    padding=padding,
                    bg_color=effective_bg_color,
                    max_rows=max_rows,
                    max_cols=max_cols,
                )

    # Find target size for individual images.
    # For non-banner mixed-aspect inputs under preserve_aspect_ratio=True (and multi-col),
    # use median cell dimensions so extreme outliers do not shrink normal tiles.
    if preserve_aspect_ratio and len(images) >= 2 and max_cols != 1:
        aspects = [img.width / max(1, img.height) for img in images]
        if max(aspects) / max(min(aspects), 1e-6) >= 2.5:
            max_width = max(1, int(round(statistics.median(img.width for img in images))))
            max_height = max(1, int(round(statistics.median(img.height for img in images))))
        else:
            max_width = max(img.width for img in images)
            max_height = max(img.height for img in images)
    else:
        max_width = max(img.width for img in images)
        max_height = max(img.height for img in images)

    # Calculate optimal grid dimensions for aspect ratio close to 1
    # considering both the number of images AND their inherent aspect ratio
    num_images = len(images)

    best_rows = 1
    best_cols = num_images
    best_ratio_diff = abs(((best_cols * max_width) / (best_rows * max_height)) - 1)

    # Define the range of columns to search
    # If max_cols is specified, limit search to that value
    col_range_max = max_cols if max_cols else num_images
    col_range_max = min(col_range_max, num_images)  # Can't have more cols than images

    # Try different grid arrangements
    for test_cols in range(1, col_range_max + 1):
        test_rows = (num_images + test_cols - 1) // test_cols

        # Skip if exceeds max_rows constraint
        if max_rows and test_rows > max_rows:
            continue

        # Calculate what the final montage aspect ratio would be
        # (ignoring padding for simplicity as it's usually small)
        montage_aspect_ratio = (test_cols * max_width) / (test_rows * max_height)
        ratio_diff = abs(montage_aspect_ratio - 1)

        if ratio_diff < best_ratio_diff:
            best_ratio_diff = ratio_diff
            best_rows = test_rows
            best_cols = test_cols

    rows, cols = best_rows, best_cols

    # Prepare tiles for placement in uniform cells
    prepared_images = []
    for img in images:
        if img.mode != "RGB":
            img = img.convert("RGB")
        if preserve_aspect_ratio:
            if img.width != max_width or img.height != max_height:
                img = ImageOps.contain(img, (max_width, max_height), method=Image.Resampling.LANCZOS)
        elif img.width != max_width or img.height != max_height:
            img = img.resize((max_width, max_height), Image.Resampling.LANCZOS)
        prepared_images.append(img)

    # Calculate total montage dimensions
    total_width = cols * max_width + (cols + 1) * padding
    total_height = rows * max_height + (rows + 1) * padding

    # Create montage background
    montage = Image.new("RGB", (total_width, total_height), effective_bg_color)

    # Place images in grid (centered within each cell when aspect ratio is preserved)
    for idx, img in enumerate(prepared_images):
        row = idx // cols
        col = idx % cols
        x = col * max_width + (col + 1) * padding
        y = row * max_height + (row + 1) * padding
        if preserve_aspect_ratio:
            x += (max_width - img.width) // 2
            y += (max_height - img.height) // 2
        montage.paste(img, (x, y))

    return montage
