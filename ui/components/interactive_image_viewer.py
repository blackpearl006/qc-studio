"""Interactive zoom, pan, rubber-band box-zoom, and ROI-lock image viewer.

Uses a lazily registered ``st.components.v2`` component with style isolation so
both raster images and animated ``@keyframes`` SVGs render safely inside an
``<img>`` tag (via base64 data URIs — never raw inline ``<svg>``) with zero
iframe focus traps.
"""

import base64
from io import BytesIO
import re
from typing import Any, Optional, Union
from urllib.parse import unquote

from PIL import Image
import streamlit as st

COMPONENT_NAME = "qc_studio.interactive_image_viewer"

_ALLOWED_BASE64_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/webp;base64,",
    "data:image/svg+xml;base64,",
)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE = b"\xff\xd8\xff"

_INTERACTIVE_VIEWER_HTML = """
<div class="qc-iv-root" role="region" aria-label="Interactive QC image viewer">
  <div class="qc-iv-viewport">
    <div class="qc-iv-stage">
      <img class="qc-iv-img" draggable="false" alt="" />
    </div>
    <div class="qc-iv-rubberband" hidden></div>
    <div class="qc-iv-toolbar">
      <span class="qc-iv-zoom-badge">1.0x</span>
      <button type="button" class="qc-iv-btn" data-action="zoom-out" title="Zoom out">-</button>
      <button type="button" class="qc-iv-btn" data-action="zoom-in" title="Zoom in">+</button>
      <button type="button" class="qc-iv-btn" data-action="reset" title="Reset view (0 or double-click)">Reset</button>
      <button
        type="button"
        class="qc-iv-btn qc-iv-lock-btn"
        data-action="toggle-lock"
        aria-pressed="false"
        title="Keep current pan and zoom across subjects"
      >Lock ROI across subjects</button>
    </div>
    <div class="qc-iv-hint">Scroll: zoom (1x-8x) · Drag: pan · Shift+Drag: box zoom · Dbl-click / 0: reset</div>
  </div>
</div>
"""

_INTERACTIVE_VIEWER_CSS = """
.qc-iv-root {
  width: 100%;
  box-sizing: border-box;
  font-family: var(--st-font, system-ui, -apple-system, sans-serif);
}
.qc-iv-viewport {
  position: relative;
  width: 100%;
  height: 520px;
  overflow: hidden;
  background: #0e1117;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 8px;
  user-select: none;
  -webkit-user-select: none;
  touch-action: none;
  cursor: zoom-in;
}
.qc-iv-viewport.is-zoomed {
  cursor: grab;
}
.qc-iv-viewport.is-panning {
  cursor: grabbing;
}
.qc-iv-viewport.is-box-zooming {
  cursor: crosshair;
}
.qc-iv-stage {
  position: absolute;
  inset: 0;
  transform-origin: 0 0;
  will-change: transform;
  display: flex;
  align-items: center;
  justify-content: center;
}
.qc-iv-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  pointer-events: none;
  display: block;
}
.qc-iv-rubberband {
  position: absolute;
  border: 1.5px dashed #38bdf8;
  background: rgba(56, 189, 248, 0.18);
  pointer-events: none;
  z-index: 4;
  box-sizing: border-box;
}
.qc-iv-toolbar {
  position: absolute;
  top: 8px;
  right: 8px;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 6px;
  background: rgba(15, 23, 42, 0.82);
  border: 1px solid rgba(148, 163, 184, 0.28);
  border-radius: 6px;
  backdrop-filter: blur(4px);
}
.qc-iv-zoom-badge {
  color: #e2e8f0;
  font-size: 12px;
  font-weight: 600;
  min-width: 34px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.qc-iv-btn {
  appearance: none;
  border: 1px solid rgba(148, 163, 184, 0.35);
  background: rgba(30, 41, 59, 0.9);
  color: #f8fafc;
  font-size: 12px;
  line-height: 1;
  padding: 5px 8px;
  border-radius: 4px;
  cursor: pointer;
}
.qc-iv-btn:hover {
  background: rgba(51, 65, 85, 0.95);
}
.qc-iv-lock-btn.is-locked {
  border-color: #38bdf8;
  background: rgba(14, 116, 144, 0.85);
  color: #ffffff;
}
.qc-iv-hint {
  position: absolute;
  left: 8px;
  bottom: 8px;
  z-index: 3;
  padding: 3px 7px;
  border-radius: 4px;
  background: rgba(15, 23, 42, 0.68);
  color: rgba(226, 232, 240, 0.85);
  font-size: 11px;
  pointer-events: none;
}
"""

_INTERACTIVE_VIEWER_JS = """
export default function(component) {
  const { data, parentElement } = component;
  const payload = data || {};
  const viewport = parentElement.querySelector(".qc-iv-viewport");
  const stage = parentElement.querySelector(".qc-iv-stage");
  const img = parentElement.querySelector(".qc-iv-img");
  const rubberband = parentElement.querySelector(".qc-iv-rubberband");
  const zoomBadge = parentElement.querySelector(".qc-iv-zoom-badge");
  const lockBtn = parentElement.querySelector(".qc-iv-lock-btn");
  const toolbar = parentElement.querySelector(".qc-iv-toolbar");

  if (!viewport || !stage || !img) {
    return () => {};
  }

  const MIN_SCALE = 1.0;
  const MAX_SCALE = 8.0;
  const allowLockRoi = payload.allow_lock_roi !== false;
  const heightPx = Number(payload.height) > 0 ? Number(payload.height) : 520;
  viewport.style.height = `${heightPx}px`;

  if (lockBtn) {
    lockBtn.style.display = allowLockRoi ? "" : "none";
  }

  img.alt = payload.caption || "QC image";
  img.src = payload.data_uri || "";

  const state = {
    scale: 1.0,
    tx: 0.0,
    ty: 0.0,
    locked: false,
    mode: null,
    startX: 0,
    startY: 0,
    startTx: 0,
    startTy: 0,
    boxStartX: 0,
    boxStartY: 0,
    boxCurX: 0,
    boxCurY: 0,
  };

  function clamp(value, minVal, maxVal) {
    return Math.min(maxVal, Math.max(minVal, value));
  }

  function viewportSize() {
    const rect = viewport.getBoundingClientRect();
    return {
      vw: rect.width > 0 ? rect.width : viewport.clientWidth || 1,
      vh: rect.height > 0 ? rect.height : viewport.clientHeight || heightPx,
    };
  }

  function clampTranslation() {
    const { vw, vh } = viewportSize();
    const minTx = vw * (1 - state.scale);
    const minTy = vh * (1 - state.scale);
    state.tx = clamp(state.tx, minTx, 0);
    state.ty = clamp(state.ty, minTy, 0);
  }

  function persistLockedRoi() {
    if (!allowLockRoi) {
      return;
    }
    const { vw, vh } = viewportSize();
    if (state.locked) {
      window.__qcStudioLockedRoi = {
        locked: true,
        scale: state.scale,
        txFrac: vw > 0 ? state.tx / vw : 0,
        tyFrac: vh > 0 ? state.ty / vh : 0,
      };
    } else {
      window.__qcStudioLockedRoi = {
        locked: false,
        scale: 1.0,
        txFrac: 0,
        tyFrac: 0,
      };
    }
  }

  function applyTransform(shouldPersist = true) {
    clampTranslation();
    stage.style.transform = `translate(${state.tx}px, ${state.ty}px) scale(${state.scale})`;
    if (zoomBadge) {
      zoomBadge.textContent = `${state.scale.toFixed(1)}x`;
    }
    viewport.classList.toggle("is-zoomed", state.scale > 1.001);
    if (lockBtn) {
      lockBtn.classList.toggle("is-locked", state.locked);
      lockBtn.setAttribute("aria-pressed", state.locked ? "true" : "false");
      lockBtn.textContent = state.locked ? "ROI Locked" : "Lock ROI across subjects";
    }
    if (shouldPersist && state.locked) {
      persistLockedRoi();
    }
  }

  function restoreLockedRoi() {
    const saved = window.__qcStudioLockedRoi;
    if (allowLockRoi && saved && saved.locked) {
      const { vw, vh } = viewportSize();
      state.locked = true;
      state.scale = clamp(Number(saved.scale) || 1.0, MIN_SCALE, MAX_SCALE);
      state.tx = (Number(saved.txFrac) || 0) * vw;
      state.ty = (Number(saved.tyFrac) || 0) * vh;
      applyTransform(false);
    } else {
      state.locked = false;
      state.scale = 1.0;
      state.tx = 0.0;
      state.ty = 0.0;
      applyTransform(false);
    }
  }

  function resetView() {
    state.scale = 1.0;
    state.tx = 0.0;
    state.ty = 0.0;
    applyTransform(true);
  }

  function zoomAtPoint(factor, cursorX, cursorY) {
    const nextScale = clamp(state.scale * factor, MIN_SCALE, MAX_SCALE);
    const ratio = nextScale / state.scale;
    state.tx = cursorX - (cursorX - state.tx) * ratio;
    state.ty = cursorY - (cursorY - state.ty) * ratio;
    state.scale = nextScale;
    applyTransform(true);
  }

  function zoomCenter(factor) {
    const { vw, vh } = viewportSize();
    zoomAtPoint(factor, vw / 2, vh / 2);
  }

  function onWheel(e) {
    e.preventDefault();
    const rect = viewport.getBoundingClientRect();
    const cursorX = e.clientX - rect.left;
    const cursorY = e.clientY - rect.top;
    const factor = Math.exp(-e.deltaY * 0.002);
    zoomAtPoint(factor, cursorX, cursorY);
  }

  function updateRubberband() {
    if (!rubberband) {
      return;
    }
    const left = Math.min(state.boxStartX, state.boxCurX);
    const top = Math.min(state.boxStartY, state.boxCurY);
    const width = Math.abs(state.boxCurX - state.boxStartX);
    const height = Math.abs(state.boxCurY - state.boxStartY);
    rubberband.style.left = `${left}px`;
    rubberband.style.top = `${top}px`;
    rubberband.style.width = `${width}px`;
    rubberband.style.height = `${height}px`;
  }

  function onPointerDown(e) {
    if (e.button !== 0) {
      return;
    }
    if (toolbar && toolbar.contains(e.target)) {
      return;
    }
    const rect = viewport.getBoundingClientRect();
    if (e.shiftKey) {
      state.mode = "box";
      state.boxStartX = clamp(e.clientX - rect.left, 0, rect.width);
      state.boxStartY = clamp(e.clientY - rect.top, 0, rect.height);
      state.boxCurX = state.boxStartX;
      state.boxCurY = state.boxStartY;
      viewport.classList.add("is-box-zooming");
      if (rubberband) {
        rubberband.hidden = false;
        updateRubberband();
      }
      viewport.setPointerCapture(e.pointerId);
      e.preventDefault();
    } else if (state.scale > 1.001) {
      state.mode = "pan";
      state.startX = e.clientX;
      state.startY = e.clientY;
      state.startTx = state.tx;
      state.startTy = state.ty;
      viewport.classList.add("is-panning");
      viewport.setPointerCapture(e.pointerId);
      e.preventDefault();
    }
  }

  function onPointerMove(e) {
    if (!state.mode) {
      return;
    }
    if (state.mode === "pan") {
      state.tx = state.startTx + (e.clientX - state.startX);
      state.ty = state.startTy + (e.clientY - state.startY);
      applyTransform(true);
    } else if (state.mode === "box") {
      const rect = viewport.getBoundingClientRect();
      state.boxCurX = clamp(e.clientX - rect.left, 0, rect.width);
      state.boxCurY = clamp(e.clientY - rect.top, 0, rect.height);
      updateRubberband();
    }
  }

  function finishPointer(e) {
    if (!state.mode) {
      return;
    }
    if (state.mode === "box") {
      viewport.classList.remove("is-box-zooming");
      if (rubberband) {
        rubberband.hidden = true;
      }
      const bx = Math.min(state.boxStartX, state.boxCurX);
      const by = Math.min(state.boxStartY, state.boxCurY);
      const bw = Math.abs(state.boxCurX - state.boxStartX);
      const bh = Math.abs(state.boxCurY - state.boxStartY);
      if (bw >= 12 && bh >= 12) {
        const { vw, vh } = viewportSize();
        const centerX = bx + bw / 2;
        const centerY = by + bh / 2;
        const unscaledX = (centerX - state.tx) / state.scale;
        const unscaledY = (centerY - state.ty) / state.scale;
        const fitFactor = Math.min(vw / bw, vh / bh);
        const nextScale = clamp(state.scale * fitFactor, MIN_SCALE, MAX_SCALE);
        state.scale = nextScale;
        state.tx = vw / 2 - unscaledX * nextScale;
        state.ty = vh / 2 - unscaledY * nextScale;
        applyTransform(true);
      }
    } else if (state.mode === "pan") {
      viewport.classList.remove("is-panning");
    }
    state.mode = null;
    if (e && e.pointerId !== undefined && viewport.hasPointerCapture(e.pointerId)) {
      viewport.releasePointerCapture(e.pointerId);
    }
  }

  function onDoubleClick(e) {
    if (toolbar && toolbar.contains(e.target)) {
      return;
    }
    resetView();
  }

  function onToolbarClick(e) {
    const btn = e.target.closest("[data-action]");
    if (!btn) {
      return;
    }
    const action = btn.getAttribute("data-action");
    if (action === "zoom-in") {
      zoomCenter(1.35);
    } else if (action === "zoom-out") {
      zoomCenter(1 / 1.35);
    } else if (action === "reset") {
      resetView();
    } else if (action === "toggle-lock" && allowLockRoi) {
      state.locked = !state.locked;
      persistLockedRoi();
      applyTransform(false);
    }
  }

  function isEditableTarget(target) {
    if (!target) {
      return false;
    }
    const tag = (target.tagName || "").toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target.isContentEditable);
  }

  function isVisible() {
    const rect = viewport.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function onKeyDown(e) {
    if (e.key !== "0" || e.ctrlKey || e.metaKey || e.altKey) {
      return;
    }
    if (isEditableTarget(e.target) || isEditableTarget(document.activeElement)) {
      return;
    }
    if (!isVisible()) {
      return;
    }
    resetView();
  }

  function onCustomInput(e) {
    if (e && e.detail && e.detail.action === "reset_zoom" && isVisible()) {
      resetView();
    }
  }

  function onResize() {
    if (state.locked && window.__qcStudioLockedRoi && window.__qcStudioLockedRoi.locked) {
      restoreLockedRoi();
    } else {
      applyTransform(false);
    }
  }

  viewport.addEventListener("wheel", onWheel, { passive: false });
  viewport.addEventListener("pointerdown", onPointerDown);
  viewport.addEventListener("pointermove", onPointerMove);
  viewport.addEventListener("pointerup", finishPointer);
  viewport.addEventListener("pointercancel", finishPointer);
  viewport.addEventListener("dblclick", onDoubleClick);
  if (toolbar) {
    toolbar.addEventListener("click", onToolbarClick);
  }
  window.addEventListener("keydown", onKeyDown);
  window.addEventListener("qcstudio:input", onCustomInput);
  window.addEventListener("resize", onResize);

  const rafId = window.requestAnimationFrame(() => restoreLockedRoi());

  return () => {
    window.cancelAnimationFrame(rafId);
    viewport.removeEventListener("wheel", onWheel);
    viewport.removeEventListener("pointerdown", onPointerDown);
    viewport.removeEventListener("pointermove", onPointerMove);
    viewport.removeEventListener("pointerup", finishPointer);
    viewport.removeEventListener("pointercancel", finishPointer);
    viewport.removeEventListener("dblclick", onDoubleClick);
    if (toolbar) {
      toolbar.removeEventListener("click", onToolbarClick);
    }
    window.removeEventListener("keydown", onKeyDown);
    window.removeEventListener("qcstudio:input", onCustomInput);
    window.removeEventListener("resize", onResize);
  };
}
"""

# Cached as (v2_module_ref, component_callable) so real Streamlit registers once
# while mocked `st` objects in tests never leak across test boundaries.
_COMPONENT_CACHE: tuple[Any, Any] = (None, None)


def prepare_image_data_uri(image_or_svg: Union[Image.Image, str, bytes, bytearray, dict]) -> str:
    """Encode a PIL image, SVG string, or image bytes as a base64 data URI.

    PIL images are encoded to ``data:image/png;base64,...``. SVG inputs are
    strictly encoded to ``data:image/svg+xml;base64,...`` so they can be
    rendered inside an ``<img>`` element (preserving CSS ``@keyframes`` while
    preventing XSS and eliminating iframe focus traps). Raw inline ``<svg>``
    markup is never returned.

    Args:
        image_or_svg: A ``PIL.Image.Image``, raw SVG XML string, existing
            base64 image data URI, raw PNG/JPEG/SVG bytes, or a montage entry
            dict containing a ``"content"`` key.

    Returns:
        str: Base64-encoded image data URI.

    Raises:
        ValueError: If the input is empty or cannot be encoded as a supported
            image/SVG data URI.
        TypeError: If ``image_or_svg`` has an unsupported type.
    """
    if isinstance(image_or_svg, dict) and "content" in image_or_svg:
        image_or_svg = image_or_svg["content"]

    if isinstance(image_or_svg, Image.Image):
        buf = BytesIO()
        image_or_svg.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"

    if isinstance(image_or_svg, (bytes, bytearray)):
        raw = bytes(image_or_svg)
        if not raw:
            raise ValueError("Empty image byte payload")
        if raw.startswith(_PNG_SIGNATURE):
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:image/png;base64,{b64}"
        if raw.startswith(_JPEG_SIGNATURE):
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("Unsupported binary image payload; expected PNG, JPEG, or UTF-8 SVG") from exc
        if "<svg" in decoded.lower():
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:image/svg+xml;base64,{b64}"
        raise ValueError("Unsupported byte payload; expected PNG, JPEG, or SVG content")

    if isinstance(image_or_svg, str):
        text = image_or_svg.strip()
        if not text:
            raise ValueError("Empty SVG or data URI string")

        lower_text = text.lower()
        for prefix in _ALLOWED_BASE64_PREFIXES:
            if lower_text.startswith(prefix):
                payload = text[len(prefix) :]
                return f"{prefix}{payload}"

        # Normalize any non-base64 SVG data URI (e.g. utf8/charset or raw comma) into strict base64 encoding.
        if lower_text.startswith("data:image/svg+xml") and "," in text:
            svg_markup = unquote(text.split(",", 1)[1])
            b64 = base64.b64encode(svg_markup.encode("utf-8")).decode("ascii")
            return f"data:image/svg+xml;base64,{b64}"

        b64 = base64.b64encode(image_or_svg.encode("utf-8")).decode("ascii")
        return f"data:image/svg+xml;base64,{b64}"

    raise TypeError(f"Unsupported image_or_svg type: {type(image_or_svg).__name__}")


def _get_interactive_image_component():
    """Lazily register and return the ``st.components.v2`` viewer component.

    Returns ``None`` when ``st.components.v2.component`` is unavailable (for
    example, under minimal Streamlit stubs).
    """
    global _COMPONENT_CACHE

    components_mod = getattr(st, "components", None)
    v2_mod = getattr(components_mod, "v2", None)
    register_fn = getattr(v2_mod, "component", None)
    if not callable(register_fn):
        return None

    cached_v2, cached_component = _COMPONENT_CACHE
    if cached_v2 is v2_mod and cached_component is not None:
        return cached_component

    try:
        component = register_fn(
            COMPONENT_NAME,
            html=_INTERACTIVE_VIEWER_HTML,
            css=_INTERACTIVE_VIEWER_CSS,
            js=_INTERACTIVE_VIEWER_JS,
            isolate_styles=True,
        )
    except Exception:
        return None

    _COMPONENT_CACHE = (v2_mod, component)
    return component


_SVG_TAG_RE = re.compile(r"<svg\b[^>]*>", re.IGNORECASE | re.DOTALL)
_SVG_VIEWBOX_RE = re.compile(r"""viewBox\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_SVG_WIDTH_RE = re.compile(r"""\bwidth\s*=\s*["']\s*([0-9]+(?:\.[0-9]+)?)\s*(?:px)?\s*["']""", re.IGNORECASE)
_SVG_HEIGHT_RE = re.compile(r"""\bheight\s*=\s*["']\s*([0-9]+(?:\.[0-9]+)?)\s*(?:px)?\s*["']""", re.IGNORECASE)


def _parse_svg_dimensions(svg_text: str) -> Optional[tuple[float, float]]:
    """Extract positive ``(width, height)`` from an SVG ``viewBox`` or root attributes."""
    tag_match = _SVG_TAG_RE.search(svg_text)
    if not tag_match:
        return None
    svg_tag = tag_match.group(0)

    vb_match = _SVG_VIEWBOX_RE.search(svg_tag)
    if vb_match:
        parts = [tok for tok in re.split(r"[\s,]+", vb_match.group(1).strip()) if tok]
        if len(parts) == 4:
            try:
                vw = float(parts[2])
                vh = float(parts[3])
                if vw > 0 and vh > 0:
                    return (vw, vh)
            except ValueError:
                pass

    w_match = _SVG_WIDTH_RE.search(svg_tag)
    h_match = _SVG_HEIGHT_RE.search(svg_tag)
    if w_match and h_match:
        try:
            w = float(w_match.group(1))
            h = float(h_match.group(1))
            if w > 0 and h > 0:
                return (w, h)
        except ValueError:
            pass
    return None


def _extract_image_dimensions(image_or_svg: Union[Image.Image, str, bytes, bytearray, dict]) -> Optional[tuple[float, float]]:
    """Return intrinsic ``(width, height)`` for a PIL image, raster bytes, SVG, or data URI."""
    if isinstance(image_or_svg, dict) and "content" in image_or_svg:
        image_or_svg = image_or_svg["content"]

    if isinstance(image_or_svg, Image.Image):
        w, h = float(image_or_svg.width), float(image_or_svg.height)
        return (w, h) if w > 0 and h > 0 else None

    if isinstance(image_or_svg, (bytes, bytearray)):
        raw = bytes(image_or_svg)
        if not raw:
            return None
        try:
            with Image.open(BytesIO(raw)) as img:
                w, h = float(img.width), float(img.height)
                if w > 0 and h > 0:
                    return (w, h)
        except Exception:
            pass
        try:
            return _parse_svg_dimensions(raw.decode("utf-8"))
        except UnicodeDecodeError:
            return None

    if isinstance(image_or_svg, str):
        text = image_or_svg.strip()
        if not text:
            return None
        lower = text.lower()
        if lower.startswith("data:image/svg+xml;base64,"):
            try:
                decoded = base64.b64decode(text.split(",", 1)[1]).decode("utf-8")
                return _parse_svg_dimensions(decoded)
            except Exception:
                return None
        if lower.startswith("data:image/svg+xml") and "," in text:
            return _parse_svg_dimensions(unquote(text.split(",", 1)[1]))
        if lower.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")):
            try:
                raw = base64.b64decode(text.split(",", 1)[1])
                with Image.open(BytesIO(raw)) as img:
                    w, h = float(img.width), float(img.height)
                    if w > 0 and h > 0:
                        return (w, h)
            except Exception:
                return None
        return _parse_svg_dimensions(text)

    return None


def compute_adaptive_viewer_height(
    image_or_svg: Union[Image.Image, str, bytes, bytearray, dict],
    *,
    viewport_width: int = 760,
    min_height: int = 260,
    max_height: int = 520,
    chrome_padding: int = 48,
) -> int:
    """Compute an aspect-ratio-adaptive viewport height so wide montages render without empty bars.

    Reads intrinsic ``(w, h)`` from PIL images, raster bytes, or SVG ``viewBox``/attributes
    and computes ``clamp(round(viewport_width / aspect) + chrome_padding, min_height, max_height)``.
    Falls back to ``max_height`` when dimensions cannot be determined.
    """
    lo = min(int(min_height), int(max_height))
    hi = max(int(min_height), int(max_height))
    dims = _extract_image_dimensions(image_or_svg)
    if dims is None:
        return hi
    w, h = dims
    if w <= 0 or h <= 0 or viewport_width <= 0:
        return hi
    aspect = w / h
    target = round(float(viewport_width) / aspect) + int(chrome_padding)
    return max(lo, min(hi, int(target)))


def render_interactive_image(
    image_or_svg: Union[Image.Image, str, bytes, bytearray, dict],
    *,
    key: str,
    caption: Optional[str] = None,
    height: Optional[int] = None,
    allow_lock_roi: bool = True,
):
    """Render an interactive pan/zoom/box-zoom/ROI-lock image viewer in Streamlit.

    Args:
        image_or_svg: PIL image, raw SVG XML string, image bytes, or montage
            dict entry containing ``"content"``.
        key: Unique Streamlit component key.
        caption: Optional caption displayed beneath the viewer and attached as
            image alt text.
        height: Optional explicit viewer viewport height in pixels. When omitted
            (``None``), adapts automatically via :func:`compute_adaptive_viewer_height`.
        allow_lock_roi: Whether to show the "Lock ROI across subjects" toggle
            backed by ``window.__qcStudioLockedRoi`` (default: True).

    Returns:
        Component result from ``st.components.v2`` when available, or ``None``
        when falling back to ``st.image``.
    """
    data_uri = prepare_image_data_uri(image_or_svg)
    resolved_height = int(height) if height is not None else compute_adaptive_viewer_height(image_or_svg)
    component = _get_interactive_image_component()
    if component is not None:
        result = component(
            key=key,
            data={
                "data_uri": data_uri,
                "caption": caption or "",
                "height": resolved_height,
                "allow_lock_roi": bool(allow_lock_roi),
            },
            height=resolved_height,
            width="stretch",
        )
        if caption:
            st.caption(caption)
        return result

    fallback_source = image_or_svg["content"] if isinstance(image_or_svg, dict) and "content" in image_or_svg else image_or_svg
    if isinstance(fallback_source, Image.Image):
        st.image(fallback_source, caption=caption, width="stretch")
    else:
        st.image(data_uri, caption=caption, width="stretch")
    return None
