"""Tests for visualization auto-cropping, aspect-preserving montages, MRI cache, and interactive viewer."""

import base64
from io import BytesIO
import os
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw
import pytest

from components import interactive_image_viewer
from utils import data_loaders
from utils.image_processing import (
    auto_crop_pil_image,
    auto_crop_svg_viewbox,
    create_grid_montage,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DERIVATIVES = REPO_ROOT / "sample_data" / "derivatives"


def _parse_root_viewbox(svg_text: str) -> tuple[float, float, float, float]:
    """Extract numeric ``(vx, vy, vw, vh)`` from the root ``<svg>`` element."""
    svg_match = re.search(r"<svg\b[^>]*>", svg_text, re.IGNORECASE | re.DOTALL)
    assert svg_match is not None
    vb_match = re.search(r"""viewBox\s*=\s*["']([^"']+)["']""", svg_match.group(0), re.IGNORECASE)
    assert vb_match is not None
    parts = [float(x) for x in re.split(r"[\s,]+", vb_match.group(1).strip()) if x]
    assert len(parts) == 4
    return parts[0], parts[1], parts[2], parts[3]


class TestAutoCropPilImage:
    """Tests for ``auto_crop_pil_image`` on synthetic and real neuroimaging assets."""

    def test_trims_black_background_with_safety_padding(self):
        """Black-background images crop tightly around content while keeping clamped safety padding."""
        img = Image.new("RGB", (600, 400), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([200, 120, 399, 279], fill=(200, 180, 160))  # 200x160 content

        cropped = auto_crop_pil_image(img)

        # pad = clamp(round(0.02 * 200), 4, 16) = 4 px on every side -> 208x168
        assert cropped.size == (208, 168)
        # Verify the safety border stays intact and full bright rectangle is preserved.
        assert cropped.getpixel((0, 0)) == (0, 0, 0)
        assert cropped.getpixel((4, 4)) == (200, 180, 160)
        assert cropped.getpixel((203, 163)) == (200, 180, 160)

    def test_trims_white_background(self):
        """White-background plots (such as noddireg) trim white margins cleanly."""
        img = Image.new("RGB", (500, 500), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([150, 100, 349, 299], fill=(30, 90, 180))  # 200x200 content

        cropped = auto_crop_pil_image(img)

        assert cropped.size == (208, 208)
        assert cropped.getpixel((0, 0)) == (255, 255, 255)
        assert cropped.getpixel((4, 4)) == (30, 90, 180)

    def test_noop_when_area_savings_below_threshold(self):
        """Images with < 3% border savings (e.g. xcpd figures) are returned untouched."""
        img = Image.new("RGB", (400, 400), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([2, 2, 397, 397], fill=(180, 180, 180))

        cropped = auto_crop_pil_image(img, min_savings_pct=3.0)

        assert cropped is img
        assert cropped.size == (400, 400)

    def test_blank_and_corrupt_speck_guardrails(self):
        """Completely blank images and < 5% noise specks return the original image unchanged."""
        blank = Image.new("RGB", (300, 300), (0, 0, 0))
        assert auto_crop_pil_image(blank) is blank

        speck = Image.new("RGB", (300, 300), (0, 0, 0))
        draw = ImageDraw.Draw(speck)
        draw.rectangle([140, 140, 155, 155], fill=(255, 255, 255))  # 16x16 = 0.28% < 5%
        assert auto_crop_pil_image(speck) is speck

    def test_safety_padding_clamped_to_max_16px(self):
        """Large content spans clamp safety padding at 16 pixels."""
        img = Image.new("RGB", (2000, 1400), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([400, 300, 1399, 1099], fill=(220, 220, 220))  # 1000x800 -> 2% is 20px -> clamped to 16px

        cropped = auto_crop_pil_image(img)

        assert cropped.size == (1032, 832)

    def test_real_fsqc_pial_surface_trims_over_80_percent_preserving_cortex(self):
        """Real FS_surface_workflow pial PNG trims >80% empty black border while preserving all cortex pixels."""
        pial_path = SAMPLE_DERIVATIVES / "fsqc" / "2.1.4" / "output" / "ses-01" / "surfaces" / "sub-ED01" / "lh.pial.left.png"
        assert pial_path.is_file()

        with Image.open(pial_path) as orig:
            orig_rgb = orig.convert("RGB")
            orig_area = orig_rgb.width * orig_rgb.height
            orig_fg = sum(1 for px in orig_rgb.convert("L").tobytes() if px > 8)

            cropped = auto_crop_pil_image(orig_rgb)
            cropped_area = cropped.width * cropped.height
            cropped_fg = sum(1 for px in cropped.convert("L").tobytes() if px > 8)

        savings_pct = (1.0 - cropped_area / orig_area) * 100.0
        assert savings_pct > 80.0
        assert cropped_fg == orig_fg

    def test_real_noddireg_white_bg_and_xcpd_untouched(self):
        """Real noddireg white-bg PNG trims margins while tightly framed xcpd PNG stays untouched."""
        noddi_path = SAMPLE_DERIVATIVES / "noddireg" / "sub-CMH0001" / "figures" / "sub-CMH0001_ses-01_icvf_mean_qc.png"
        xcpd_path = SAMPLE_DERIVATIVES / "xcpd" / "sub-CMH0001" / "figures" / "sub-CMH0001_ses-01_run-1_desc-AxialBasalGangliaPutamen_T1w.png"
        assert noddi_path.is_file()
        assert xcpd_path.is_file()

        with Image.open(noddi_path) as noddi_img:
            noddi_cropped = auto_crop_pil_image(noddi_img)
            noddi_savings = (1.0 - (noddi_cropped.width * noddi_cropped.height) / (noddi_img.width * noddi_img.height)) * 100.0
            assert noddi_savings > 15.0

        with Image.open(xcpd_path) as xcpd_img:
            xcpd_cropped = auto_crop_pil_image(xcpd_img)
            assert xcpd_cropped.size == xcpd_img.size


class TestAutoCropSvgViewbox:
    """Tests for ``auto_crop_svg_viewbox`` including animated ``@keyframes`` protection."""

    def test_preserves_keyframes_and_initially_hidden_opacity_zero_layer(self):
        """Hidden CSS ``opacity: 0`` toggle layers must be included in bbox and never clipped."""
        svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">
<style type="text/css">
@keyframes toggleLayer { 0% { opacity: 1; } 100% { opacity: 0; } }
.visible-layer { opacity: 0.8; }
.hidden-layer { opacity: 0; animation: 1s infinite alternate toggleLayer; }
</style>
<rect width="1000" height="1000" fill="#000000" />
<g class="visible-layer">
  <rect x="100" y="350" width="250" height="250" fill="#ffffff" />
</g>
<g class="hidden-layer">
  <rect x="650" y="350" width="250" height="250" fill="#00ff00" />
</g>
</svg>"""

        cropped_svg = auto_crop_svg_viewbox(svg)

        vx, vy, vw, vh = _parse_root_viewbox(cropped_svg)
        # Both layers span x in [100, 900], y in [350, 600] -> hidden right-side rect MUST remain inside viewBox!
        assert vx <= 100.0
        assert vx + vw >= 900.0
        assert vy <= 350.0
        assert vy + vh >= 600.0
        # Empty top and bottom margins (y < 350 and y > 600) must be trimmed significantly.
        assert vh < 350.0
        # Styles, @keyframes, and original opacity rules must remain untouched.
        assert "@keyframes toggleLayer" in cropped_svg
        assert ".hidden-layer { opacity: 0;" in cropped_svg
        assert ".visible-layer { opacity: 0.8; }" in cropped_svg

    def test_missing_viewbox_returns_original_unchanged(self):
        """SVGs without a root ``viewBox`` are safely returned unmodified."""
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"><circle cx="100" cy="100" r="40" fill="red" /></svg>'
        assert auto_crop_svg_viewbox(svg) == svg

    def test_cairosvg_failure_returns_original_unchanged(self):
        """If ``cairosvg.svg2png`` fails, the original SVG string is safely returned."""
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect x="40" y="40" width="60" height="60" fill="red" /></svg>'
        with patch("cairosvg.svg2png", side_effect=RuntimeError("boom")):
            assert auto_crop_svg_viewbox(svg) == svg

    def test_real_fmriprep_animated_svg_preserves_keyframes_and_trims_viewbox(self):
        """Real fmriprep flicker SVG trims empty bottom margin while preserving ``@keyframes``."""
        svg_path = SAMPLE_DERIVATIVES / "fmriprep" / "sub-CMH0001" / "figures" / "sub-CMH0001_ses-01_task-rest_run-1_desc-sdc_bold.svg"
        assert svg_path.is_file()
        orig_svg = svg_path.read_text(encoding="utf-8")

        cropped_svg = auto_crop_svg_viewbox(orig_svg)

        orig_vx, orig_vy, orig_vw, orig_vh = _parse_root_viewbox(orig_svg)
        new_vx, new_vy, new_vw, new_vh = _parse_root_viewbox(cropped_svg)
        assert new_vw * new_vh < orig_vw * orig_vh
        assert "@keyframes" in cropped_svg
        assert "opacity: 0;" in cropped_svg


class TestCreateGridMontageAspectAndBackground:
    """Tests for aspect-ratio preservation and auto background detection in ``create_grid_montage``."""

    def test_mixed_aspect_7200x800_and_3200x2400_preserves_aspect_ratio_and_dark_bg(self):
        """FS_volume_workflow mixed tiles (7200x800 + 3200x2400) keep exact aspect ratios on black bg."""
        wide_tile = Image.new("RGB", (7200, 800), (0, 0, 0))
        ImageDraw.Draw(wide_tile).rectangle([20, 20, 7179, 779], fill=(240, 80, 80))

        vol_tile = Image.new("RGB", (3200, 2400), (0, 0, 0))
        ImageDraw.Draw(vol_tile).rectangle([20, 20, 3179, 2379], fill=(80, 200, 240))

        montage = create_grid_montage(
            [wide_tile, vol_tile],
            padding=10,
            max_rows=2,
            max_cols=1,
            preserve_aspect_ratio=True,
            auto_bg_color=True,
        )

        # Auto background color should be black (0, 0, 0) instead of white.
        assert montage.getpixel((0, 0)) == (0, 0, 0)

        # Cell 0: wide tile (7200x800) centered vertically inside 7200x2400 cell.
        cell0 = montage.crop((10, 10, 10 + 7200, 10 + 2400))
        bbox0 = cell0.convert("L").point(lambda p: 255 if p > 10 else 0).getbbox()
        assert bbox0 is not None
        w0, h0 = bbox0[2] - bbox0[0], bbox0[3] - bbox0[1]
        assert abs((w0 / h0) - (7160 / 760)) < 0.05

        # Cell 1: volumetric tile (3200x2400) centered horizontally inside 7200x2400 cell.
        cell1 = montage.crop((10, 20 + 2400, 10 + 7200, 20 + 4800))
        bbox1 = cell1.convert("L").point(lambda p: 255 if p > 10 else 0).getbbox()
        assert bbox1 is not None
        w1, h1 = bbox1[2] - bbox1[0], bbox1[3] - bbox1[1]
        assert abs((w1 / h1) - (3160 / 2360)) < 0.05
        # Verify horizontal centering inside the 7200px cell: left margin ≈ right margin ≈ 2000px.
        assert abs(bbox1[0] - (7200 - bbox1[2])) <= 2

    def test_default_kwargs_remain_backward_compatible(self):
        """Legacy defaults still use white background and uniform stretch."""
        tile_a = Image.new("RGB", (200, 100), (0, 0, 0))
        tile_b = Image.new("RGB", (100, 200), (0, 0, 0))

        montage = create_grid_montage([tile_a, tile_b], padding=10)

        assert montage.getpixel((0, 0)) == (255, 255, 255)

    def test_auto_bg_color_detects_white_for_white_tiles(self):
        """White-background plot tiles yield a white montage background when ``auto_bg_color=True``."""
        tile_a = Image.new("RGB", (200, 200), (255, 255, 255))
        tile_b = Image.new("RGB", (200, 200), (255, 255, 255))

        montage = create_grid_montage([tile_a, tile_b], padding=10, bg_color=(0, 0, 0), auto_bg_color=True)

        assert montage.getpixel((0, 0)) == (255, 255, 255)


class TestLoadMriDataCache:
    """Tests for bounded LRU caching and mtime invalidation in ``load_mri_data``."""

    def test_cache_hit_and_mtime_invalidation(self, temp_dir):
        """Repeated reads hit the LRU cache; modifying the file invalidates via ``mtime_ns``."""
        data_loaders._read_nifti_bytes_cached.cache_clear()
        assert data_loaders._read_nifti_bytes_cached.cache_info().maxsize == 16

        mri_file = temp_dir / "sub-01_T1w.nii.gz"
        mri_file.write_bytes(b"v1-nifti-payload")
        orig_mtime_ns = mri_file.stat().st_mtime_ns

        with patch.object(
            data_loaders,
            "_read_nifti_bytes_for_niivue",
            wraps=data_loaders._read_nifti_bytes_for_niivue,
        ) as spy_read:
            first = data_loaders.load_mri_data({"base_mri_image_path": mri_file})
            second = data_loaders.load_mri_data({"base_mri_image_path": mri_file})

            assert spy_read.call_count == 1
            assert first["base_mri_image_bytes"] == b"v1-nifti-payload"
            assert second["base_mri_image_bytes"] == b"v1-nifti-payload"
            # Callers receive distinct dicts and can wrap bytes in fresh BytesIO streams safely.
            assert first is not second
            assert BytesIO(first["base_mri_image_bytes"]).read() == b"v1-nifti-payload"

            # Modify file contents and advance mtime_ns deterministically to trigger invalidation.
            mri_file.write_bytes(b"v2-updated-payload")
            new_mtime_ns = orig_mtime_ns + 1_000_000_000
            os.utime(mri_file, ns=(new_mtime_ns, new_mtime_ns))

            third = data_loaders.load_mri_data({"base_mri_image_path": mri_file})
            assert spy_read.call_count == 2
            assert third["base_mri_image_bytes"] == b"v2-updated-payload"


class TestLoadMontageDataAutoCrop:
    """Tests for ``load_montage_data(..., auto_crop=True/False)``."""

    def test_auto_crop_flag_controls_raster_svg_and_grid_composition(self, temp_dir):
        """``auto_crop=False`` keeps raw dimensions; ``auto_crop=True`` crops rasters, SVGs, and grid bg."""
        img1 = Image.new("RGB", (400, 400), (0, 0, 0))
        ImageDraw.Draw(img1).rectangle([120, 120, 279, 279], fill=(220, 100, 100))
        p1 = temp_dir / "tile1.png"
        img1.save(p1)

        img2 = Image.new("RGB", (600, 200), (0, 0, 0))
        ImageDraw.Draw(img2).rectangle([100, 40, 499, 159], fill=(100, 220, 100))
        p2 = temp_dir / "tile2.png"
        img2.save(p2)

        svg_text = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 800">
<rect width="800" height="800" fill="#000000" />
<rect x="200" y="250" width="400" height="300" fill="#ffffff" />
</svg>"""
        p3 = temp_dir / "plot.svg"
        p3.write_text(svg_text, encoding="utf-8")

        path_dict = {"montage_path": [p1, p2, p3]}

        raw_result = data_loaders.load_montage_data(temp_dir, path_dict, auto_crop=False)
        cropped_result = data_loaders.load_montage_data(temp_dir, path_dict, auto_crop=True)

        assert raw_result is not None and cropped_result is not None
        assert "montage" in raw_result and "montage" in cropped_result

        # Raw montage uses default white bg; auto-cropped montage detects black bg.
        assert raw_result["montage"]["content"].getpixel((0, 0)) == (255, 255, 255)
        assert cropped_result["montage"]["content"].getpixel((0, 0)) == (0, 0, 0)

        # Raster tile1 was trimmed under auto_crop=True but unchanged under auto_crop=False.
        t1_key = next(k for k in raw_result if k.endswith("tile1_png"))
        assert raw_result[t1_key]["content"].size == (400, 400)
        assert cropped_result[t1_key]["content"].width < 200
        assert cropped_result[t1_key]["content"].height < 200

        # SVG viewBox was tightened under auto_crop=True but unchanged under auto_crop=False.
        svg_key = next(k for k in raw_result if k.endswith("plot_svg"))
        assert raw_result[svg_key]["content"] == svg_text
        _, _, raw_vw, raw_vh = _parse_root_viewbox(raw_result[svg_key]["content"])
        _, _, crop_vw, crop_vh = _parse_root_viewbox(cropped_result[svg_key]["content"])
        assert crop_vw * crop_vh < raw_vw * raw_vh

    def test_real_fsqc_volume_workflow_auto_crop_end_to_end(self):
        """Real FS_volume_workflow tiles load with dark bg and cropped margins under ``auto_crop=True``."""
        fsqc_root = SAMPLE_DERIVATIVES / "fsqc" / "2.1.4" / "output" / "ses-01"
        paths = [
            fsqc_root / "screenshots" / "sub-ED01" / "sub-ED01.png",
            fsqc_root / "skullstrip" / "sub-ED01" / "sub-ED01.png",
            fsqc_root / "hypothalamus" / "sub-ED01" / "hypothalamus.png",
        ]
        assert all(p.is_file() for p in paths)

        result = data_loaders.load_montage_data(
            fsqc_root,
            {"montage_path": [str(p.relative_to(fsqc_root)) for p in paths]},
            max_montage_rows=3,
            max_montage_cols=1,
            auto_crop=True,
        )

        assert result is not None
        assert "montage" in result
        assert result["montage"]["content"].getpixel((0, 0)) == (0, 0, 0)
        shots_key = next(k for k in result if "screenshots" in k)
        assert result[shots_key]["content"].size[0] < 3200
        assert result[shots_key]["content"].size[1] < 2400


class TestInteractiveImageViewer:
    """Tests for ``prepare_image_data_uri`` and ``render_interactive_image``."""

    def test_prepare_image_data_uri_for_pil_image(self):
        """PIL images encode to valid base64 PNG data URIs."""
        img = Image.new("RGB", (64, 48), (12, 34, 56))
        uri = interactive_image_viewer.prepare_image_data_uri(img)

        assert uri.startswith("data:image/png;base64,")
        decoded = base64.b64decode(uri.split(",", 1)[1])
        with Image.open(BytesIO(decoded)) as roundtrip:
            assert roundtrip.size == (64, 48)
            assert roundtrip.getpixel((0, 0)) == (12, 34, 56)

    def test_prepare_image_data_uri_for_svg_uses_strict_base64_never_raw_svg(self):
        """SVG inputs always encode to ``data:image/svg+xml;base64,...`` with no raw ``<svg``."""
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><style>@keyframes k{0%{opacity:1}100%{opacity:0}}</style></svg>'
        uri = interactive_image_viewer.prepare_image_data_uri(svg)

        assert uri.startswith("data:image/svg+xml;base64,")
        assert "<svg" not in uri.lower()
        assert base64.b64decode(uri.split(",", 1)[1]).decode("utf-8") == svg

        # Non-base64 SVG data URIs are also normalized to strict base64.
        inline_uri = f"data:image/svg+xml,{svg}"
        normalized = interactive_image_viewer.prepare_image_data_uri(inline_uri)
        assert normalized.startswith("data:image/svg+xml;base64,")
        assert "<svg" not in normalized.lower()

        # Dict entry unwrapping also works.
        dict_uri = interactive_image_viewer.prepare_image_data_uri({"type": "svg", "content": svg})
        assert dict_uri == uri

    def test_prepare_image_data_uri_rejects_empty_and_invalid_inputs(self):
        """Empty strings/bytes and unsupported types raise ValueError/TypeError."""
        with pytest.raises(ValueError):
            interactive_image_viewer.prepare_image_data_uri("")
        with pytest.raises(ValueError):
            interactive_image_viewer.prepare_image_data_uri(b"")
        with pytest.raises(TypeError):
            interactive_image_viewer.prepare_image_data_uri(12345)

    def test_render_interactive_image_with_mocked_streamlit_v2(self, monkeypatch):
        """Lazy v2 registration passes base64 payload and isolates styles under mocked Streamlit."""
        mock_renderer = MagicMock(return_value={"ok": True})
        mock_component_fn = MagicMock(return_value=mock_renderer)
        mock_v2 = SimpleNamespace(component=mock_component_fn)
        mock_st = SimpleNamespace(
            components=SimpleNamespace(v2=mock_v2),
            caption=MagicMock(),
            image=MagicMock(),
        )
        monkeypatch.setattr(interactive_image_viewer, "st", mock_st)
        monkeypatch.setattr(interactive_image_viewer, "_COMPONENT_CACHE", (None, None))

        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="20" /></svg>'
        result = interactive_image_viewer.render_interactive_image(
            svg,
            key="viewer_sub01",
            caption="sub-01 pial",
            height=480,
            allow_lock_roi=True,
        )

        assert result == {"ok": True}
        mock_component_fn.assert_called_once()
        reg_args, reg_kwargs = mock_component_fn.call_args
        assert reg_args[0] == "qc_studio.interactive_image_viewer"
        assert reg_kwargs["isolate_styles"] is True
        assert "<img" in reg_kwargs["html"]
        assert "<svg" not in reg_kwargs["html"].lower()
        assert "window.__qcStudioLockedRoi" in reg_kwargs["js"]

        mock_renderer.assert_called_once()
        call_kwargs = mock_renderer.call_args.kwargs
        assert call_kwargs["key"] == "viewer_sub01"
        assert call_kwargs["height"] == 480
        assert call_kwargs["width"] == "stretch"
        assert call_kwargs["data"]["data_uri"].startswith("data:image/svg+xml;base64,")
        assert "<svg" not in call_kwargs["data"]["data_uri"].lower()
        assert call_kwargs["data"]["allow_lock_roi"] is True
        mock_st.caption.assert_called_once_with("sub-01 pial")

        # Second render with the same v2 module reuses the cached component without re-registering.
        interactive_image_viewer.render_interactive_image(svg, key="viewer_sub02", height=520, allow_lock_roi=False)
        assert mock_component_fn.call_count == 1

    def test_render_interactive_image_falls_back_when_v2_unavailable(self, monkeypatch):
        """When ``st.components.v2`` is absent (e.g. minimal mock), gracefully fall back to ``st.image``."""
        mock_st = SimpleNamespace(
            components=SimpleNamespace(),
            caption=MagicMock(),
            image=MagicMock(),
        )
        monkeypatch.setattr(interactive_image_viewer, "st", mock_st)
        monkeypatch.setattr(interactive_image_viewer, "_COMPONENT_CACHE", (None, None))

        img = Image.new("RGB", (32, 32), (255, 0, 0))
        result = interactive_image_viewer.render_interactive_image(img, key="fallback_key", caption="Fallback caption")

        assert result is None
        mock_st.image.assert_called_once_with(img, caption="Fallback caption", width="stretch")
