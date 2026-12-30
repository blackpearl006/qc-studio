"""Frameless Streamlit v2 hotkey router component for QC-Studio.

Provides lazy, test-safe singleton registration of
``st.components.v2.component("qc_studio.hotkey_router", isolate_styles=False)``
and inline ESM JavaScript for Two-Tier keyboard routing:

- Tier 1 (0 ms client-local): dispatches ``window.dispatchEvent(new CustomEvent("qcstudio:input", ...))``
- Tier 2 (authoritative Python): emits ``setTriggerValue("hotkey_event", ...)``
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .keymap import GameKeymapSpec, KeymapRegistry, build_client_keymap_payload

HOTKEY_ROUTER_COMPONENT_NAME = "qc_studio.hotkey_router"

HOTKEY_ROUTER_HTML = '<div class="qc-hotkey-router-root" aria-hidden="true"></div>'

HOTKEY_ROUTER_CSS = ".qc-hotkey-router-root { display: none; width: 0; height: 0; pointer-events: none; }"

# Inline ESM JS (~205 LOC): capture-phase keydown/keyup router, editable & modal
# guards, e.repeat block on Tier-2 actions, monotonic seq + page_dwell_ms,
# same-origin iframe MutationObserver bridge (NiiVue preservation), Tier-1
# CustomEvent & Tier-2 setTriggerValue dispatch, and focus directives.
HOTKEY_ROUTER_JS = """\
let seq = 0;
let trackedPageToken = null;
let pageEnteredMs = Date.now();
let lastFocusDirectiveSeq = 0;

const NON_TEXT_INPUTS = new Set(["button", "submit", "reset", "radio", "checkbox"]);
const EDITABLE_SELECTOR = '[contenteditable="true"], [contenteditable=""], [role="textbox"], [role="combobox"], [role="searchbox"]';

function isEditableElement(el) {
  if (!el || el.nodeType !== 1) return false;
  const tag = (el.tagName || "").toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag === "INPUT") return !NON_TEXT_INPUTS.has((el.type || "text").toLowerCase());
  const ce = el.getAttribute?.("contenteditable");
  if (el.isContentEditable || ce === "" || ce === "true") return true;
  const role = (el.getAttribute?.("role") || "").toLowerCase();
  if (role === "textbox" || role === "combobox" || role === "searchbox") return true;
  return Boolean(typeof el.closest === "function" && el.closest(EDITABLE_SELECTOR));
}

function isModalOpen() {
  for (const dialog of document.querySelectorAll('[role="dialog"], [data-testid="stDialog"]')) {
    if (dialog.hidden || dialog.getAttribute("aria-hidden") === "true") continue;
    const style = typeof window.getComputedStyle === "function" ? window.getComputedStyle(dialog) : null;
    if (!style || (style.display !== "none" && style.visibility !== "hidden")) return true;
  }
  return false;
}

function isViewer3DFocused(source) {
  if (source === "iframe") return true;
  const active = document.activeElement;
  if (!active || active.nodeType !== 1) return false;
  const tag = (active.tagName || "").toUpperCase();
  return tag === "IFRAME" || tag === "CANVAS" || Boolean(active.closest?.("[data-niivue-viewer], .niivue-canvas"));
}

function normalizeEventKey(e) {
  const mod = Boolean(e.ctrlKey || e.metaKey);
  const alt = Boolean(e.altKey);
  const shift = Boolean(e.shiftKey);
  let key = e.key || "";
  if (key === " " || e.code === "Space") key = "Space";
  else if (key === "Esc" || key === "Escape") key = "Escape";
  else if (key === "?") key = "?";
  else if (e.code && /^Digit([0-9])$/.test(e.code) && (shift || alt)) key = e.code.slice(5);
  else if (e.code && /^Key([A-Z])$/.test(e.code) && alt) key = e.code.slice(3).toLowerCase();
  else if (key.length === 1 && /[a-zA-Z]/.test(key)) key = key.toLowerCase();
  return { key, mod, ctrl: Boolean(e.ctrlKey), meta: Boolean(e.metaKey), alt, shift };
}

function matchesBinding(norm, binding) {
  if (!binding || norm.key !== binding.key) return false;
  const mods = binding.modifiers || [];
  if (mods.includes("Mod")) {
    if (!norm.mod) return false;
  } else if (norm.ctrl !== mods.includes("Ctrl") || norm.meta !== mods.includes("Meta")) {
    return false;
  }
  if (norm.alt !== mods.includes("Alt")) return false;
  return binding.key === "?" || norm.shift === mods.includes("Shift");
}

function findBinding(norm, list) {
  return Array.isArray(list) ? list.find((b) => matchesBinding(norm, b)) || null : null;
}

function safeIframeActiveElement(iframeEl) {
  try {
    return iframeEl?.contentDocument?.activeElement || null;
  } catch (_err) {
    return null;
  }
}

function blurToMainDocument(iframeEl) {
  const iframeActive = safeIframeActiveElement(iframeEl);
  if (iframeActive && typeof iframeActive.blur === "function") iframeActive.blur();
  const active = document.activeElement;
  if (active && active !== document.body && typeof active.blur === "function") active.blur();
  if (typeof window.focus === "function") window.focus();
}

function applyFocusDirective(directive) {
  if (!directive || typeof directive.seq !== "number" || directive.seq <= lastFocusDirectiveSeq) return;
  lastFocusDirectiveSeq = directive.seq;
  const run = () => {
    if (directive.target === "blur") return blurToMainDocument(null);
    const el = directive.selector
      ? document.querySelector(directive.selector)
      : directive.target === "notes"
        ? document.querySelector('textarea[aria-label*="Notes" i]:not([disabled])') || document.querySelector("textarea:not([disabled])")
        : null;
    if (el && typeof el.focus === "function") el.focus();
  };
  if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(run);
  else run();
}

export default function (component) {
  const { data, setTriggerValue } = component;
  const cfg = (data && data.keymap) || {};
  const pageToken = (data && data.page_token) || "";
  const niivueKeys = new Set(cfg.niivue_preserved_keys || ["v", "c", "h", "j", "k", "l"]);

  if (pageToken && pageToken !== trackedPageToken) {
    const isTransition = trackedPageToken !== null;
    trackedPageToken = pageToken;
    pageEnteredMs = Date.now();
    if (isTransition && data?.blur_on_page_change !== false) {
      const active = document.activeElement;
      if (active && (active.tagName === "IFRAME" || isEditableElement(active))) {
        blurToMainDocument(active.tagName === "IFRAME" ? active : null);
      }
    }
  }
  applyFocusDirective(data?.focus_directive);

  function resolveModeAndBinding(e, source, iframeEl) {
    const editable = isEditableElement(e.target) || isEditableElement(safeIframeActiveElement(iframeEl)) || isEditableElement(document.activeElement);
    const norm = normalizeEventKey(e);
    let inputMode = "QC_NORMAL";
    if (editable) inputMode = "BLOCKED_EDITABLE";
    else if (isModalOpen()) inputMode = "MODAL_OVERLAY";
    else if (isViewer3DFocused(source)) inputMode = "VIEWER_3D_FOCUSED";
    else if (cfg.gamification_keys_enabled && Array.isArray(cfg.game_bindings) && cfg.game_bindings.length > 0) inputMode = "GAMIFICATION_MODE";

    if (cfg.hotkeys_enabled === false) {
      const toggle = findBinding(norm, cfg.global_bindings);
      return toggle && toggle.action === "toggle_hotkeys_enabled" && inputMode !== "BLOCKED_EDITABLE" && inputMode !== "MODAL_OVERLAY"
        ? { inputMode, binding: toggle }
        : null;
    }

    let binding = null;
    if (inputMode === "BLOCKED_EDITABLE") binding = findBinding(norm, cfg.editable_allowed_bindings);
    else if (inputMode === "MODAL_OVERLAY") binding = findBinding(norm, cfg.modal_allowed_bindings);
    else if (inputMode === "VIEWER_3D_FOCUSED") {
      if (!norm.mod && !norm.alt && !norm.shift && niivueKeys.has(norm.key)) return null;
      binding = findBinding(norm, cfg.viewer_3d_forwarded_bindings);
    } else if (inputMode === "GAMIFICATION_MODE") {
      binding = findBinding(norm, cfg.game_bindings) || findBinding(norm, cfg.global_bindings) || findBinding(norm, cfg.qc_bindings);
    } else {
      binding = findBinding(norm, cfg.global_bindings) || findBinding(norm, cfg.qc_bindings);
    }
    return binding ? { inputMode, binding } : null;
  }

  function handleKeyEvent(e, phase, source, iframeEl) {
    if (e.defaultPrevented || e.isComposing) return;
    const resolved = resolveModeAndBinding(e, source, iframeEl);
    if (!resolved) return;
    const { inputMode, binding } = resolved;

    if (phase === "keyup") {
      if (binding.tier !== 1 || !binding.emit_keyup) return;
    } else if ((binding.tier === 2 && e.repeat) || (binding.tier === 1 && e.repeat && !binding.allow_repeat)) {
      return;
    }

    e.preventDefault?.();
    e.stopPropagation?.();
    if (phase === "keydown" && (binding.action === "escape_or_blur" || inputMode === "BLOCKED_EDITABLE")) {
      blurToMainDocument(iframeEl);
    }

    const nowMs = Date.now();
    seq += 1;
    const detail = {
      seq,
      page_token: pageToken,
      action: binding.action,
      combo: binding.combo,
      tier: binding.tier,
      phase,
      input_mode: inputMode,
      source,
      client_ts_ms: nowMs,
      page_dwell_ms: Math.max(0, nowMs - pageEnteredMs),
      payload: binding.payload || {},
    };
    if (binding.tier === 1) window.dispatchEvent(new CustomEvent("qcstudio:input", { detail }));
    else setTriggerValue("hotkey_event", detail);
  }

  const onWindowKeyDown = (e) => handleKeyEvent(e, "keydown", "window", null);
  const onWindowKeyUp = (e) => handleKeyEvent(e, "keyup", "window", null);
  window.addEventListener("keydown", onWindowKeyDown, true);
  window.addEventListener("keyup", onWindowKeyUp, true);

  const iframeCleanups = new Map();
  const detachIframe = (el) => {
    const fn = iframeCleanups.get(el);
    if (fn) { fn(); iframeCleanups.delete(el); }
  };
  function attachIframe(iframeEl) {
    if (!iframeEl || iframeEl.tagName !== "IFRAME") return;
    detachIframe(iframeEl);
    try {
      const win = iframeEl.contentWindow;
      if (!win || !iframeEl.contentDocument) return;
      const onDown = (ev) => handleKeyEvent(ev, "keydown", "iframe", iframeEl);
      const onUp = (ev) => handleKeyEvent(ev, "keyup", "iframe", iframeEl);
      const onLoad = () => attachIframe(iframeEl);
      win.addEventListener("keydown", onDown, true);
      win.addEventListener("keyup", onUp, true);
      iframeEl.addEventListener("load", onLoad);
      iframeCleanups.set(iframeEl, () => {
        try { win.removeEventListener("keydown", onDown, true); win.removeEventListener("keyup", onUp, true); } catch (_err) {}
        iframeEl.removeEventListener("load", onLoad);
      });
    } catch (_err) {
      /* cross-origin iframe safely skipped */
    }
  }

  for (const frame of document.querySelectorAll("iframe")) attachIframe(frame);
  let observer = null;
  if (typeof MutationObserver === "function" && document.body) {
    observer = new MutationObserver((mutations) => {
      for (const m of mutations) {
        for (const n of m.addedNodes || []) {
          if (n.nodeType !== 1) continue;
          if (n.tagName === "IFRAME") attachIframe(n);
          else for (const nested of n.querySelectorAll?.("iframe") || []) attachIframe(nested);
        }
        for (const n of m.removedNodes || []) {
          if (n.nodeType !== 1) continue;
          if (n.tagName === "IFRAME") detachIframe(n);
          else for (const nested of n.querySelectorAll?.("iframe") || []) detachIframe(nested);
        }
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
  }

  return () => {
    window.removeEventListener("keydown", onWindowKeyDown, true);
    window.removeEventListener("keyup", onWindowKeyUp, true);
    observer?.disconnect();
    for (const cleanup of iframeCleanups.values()) cleanup();
    iframeCleanups.clear();
  };
}
"""


class FocusDirective(BaseModel):
    """One-shot focus instruction passed from Python to the client hotkey router."""

    model_config = ConfigDict(frozen=True)

    seq: int = Field(gt=0, description="Monotonic directive counter preventing duplicate execution on reruns")
    target: Literal["notes", "blur", "selector"] = Field(description="Focus target behavior")
    selector: str | None = Field(default=None, description="Optional CSS selector for 'notes' or 'selector' targets")


_CACHED_FACTORY: Any = None
_CACHED_COMPONENT: Callable[..., Any] | None = None


def reset_hotkey_router_component_cache() -> None:
    """Clear the lazy singleton cache (intended for unit test isolation)."""
    global _CACHED_FACTORY, _CACHED_COMPONENT
    _CACHED_FACTORY = None
    _CACHED_COMPONENT = None


def _import_streamlit(st_module: Any | None = None) -> Any | None:
    if st_module is not None:
        return st_module
    try:
        import streamlit as st
    except Exception:
        return None
    return st


def _resolve_v2_component_factory(st_module: Any) -> Callable[..., Any] | None:
    """Safely locate ``st.components.v2.component`` if present and callable."""
    if st_module is None:
        return None
    if not hasattr(st_module, "components"):
        return None
    components = getattr(st_module, "components", None)
    if components is None or not hasattr(components, "v2"):
        return None
    v2 = getattr(components, "v2", None)
    if v2 is None or not hasattr(v2, "component"):
        return None
    factory = getattr(v2, "component", None)
    if not callable(factory):
        return None
    return factory


def get_hotkey_router_component(st_module: Any | None = None) -> Callable[..., Any] | None:
    """Lazily register and return the frameless ``st.components.v2`` hotkey router.

    Registration is deferred until first call (never at import time) and guarded by
    ``hasattr`` and ``callable`` checks so test suites that replace ``streamlit``
    with a ``MagicMock`` never fail on import or invocation.

    Args:
        st_module: Optional Streamlit module override for dependency injection in tests.

    Returns:
        The registered callable ``ComponentRenderer``, or ``None`` if Streamlit
        components v2 is unavailable.
    """
    global _CACHED_FACTORY, _CACHED_COMPONENT
    st_mod = _import_streamlit(st_module)
    factory = _resolve_v2_component_factory(st_mod)
    if factory is None:
        return None

    if _CACHED_COMPONENT is not None and _CACHED_FACTORY is factory:
        return _CACHED_COMPONENT

    try:
        registered = factory(
            HOTKEY_ROUTER_COMPONENT_NAME,
            html=HOTKEY_ROUTER_HTML,
            css=HOTKEY_ROUTER_CSS,
            js=HOTKEY_ROUTER_JS,
            isolate_styles=False,
        )
    except Exception:
        return None

    if not callable(registered):
        return None

    _CACHED_FACTORY = factory
    _CACHED_COMPONENT = registered
    return registered


def extract_hotkey_event_payload(result: Any) -> dict[str, Any] | None:
    """Safely extract the ``hotkey_event`` trigger dictionary from a v2 ``ComponentResult``.

    Returns ``None`` if ``result`` is ``None``, lacks ``hotkey_event``, or returns a
    non-mapping stub (for example a ``MagicMock`` under unit tests).
    """
    if result is None:
        return None

    raw: Any = None
    if isinstance(result, dict):
        raw = result.get("hotkey_event")
    else:
        getter = getattr(result, "get", None)
        if callable(getter):
            try:
                raw = getter("hotkey_event")
            except Exception:
                raw = None
        if raw is None and hasattr(result, "hotkey_event"):
            raw = getattr(result, "hotkey_event", None)

    return dict(raw) if isinstance(raw, dict) else None


def _noop_callback() -> None:
    """Default no-op trigger callback required by Streamlit v2 to expose trigger state."""


def mount_hotkey_router(
    *,
    page_token: str,
    keymap_payload: dict[str, Any] | None = None,
    active_game_spec: GameKeymapSpec | str | None = None,
    registry: KeymapRegistry | None = None,
    hotkeys_enabled: bool = True,
    gamification_keys_enabled: bool = True,
    focus_directive: FocusDirective | dict[str, Any] | None = None,
    blur_on_page_change: bool = True,
    key: str = "qc_studio_hotkey_router",
    on_hotkey_event_change: Callable[[], None] | None = None,
    st_module: Any | None = None,
) -> dict[str, Any] | None:
    """Mount the frameless hotkey router component and return any triggered Tier-2 payload.

    Args:
        page_token: Opaque identifier for the active QC page/slot.
        keymap_payload: Optional pre-built payload from ``build_client_keymap_payload``.
        active_game_spec: Optional active ``GameKeymapSpec`` or plugin ID used if
            ``keymap_payload`` is omitted.
        registry: Optional ``KeymapRegistry`` used if ``keymap_payload`` is omitted.
        hotkeys_enabled: Global hotkeys enable/disable state.
        gamification_keys_enabled: Whether game-mode bindings are active.
        focus_directive: Optional one-shot focus instruction for notes or blur.
        blur_on_page_change: Blur iframes/inputs back to main doc on ``page_token`` change.
        key: Stable Streamlit component key.
        on_hotkey_event_change: Optional Streamlit callback invoked when trigger fires.
        st_module: Optional Streamlit module override for testing.

    Returns:
        The raw ``hotkey_event`` trigger dictionary if one fired on this rerun,
        otherwise ``None``.
    """
    component = get_hotkey_router_component(st_module=st_module)
    if component is None:
        return None

    payload = (
        keymap_payload
        if keymap_payload is not None
        else build_client_keymap_payload(
            active_game_spec=active_game_spec,
            registry=registry,
            hotkeys_enabled=hotkeys_enabled,
            gamification_keys_enabled=gamification_keys_enabled,
        )
    )

    directive_dict: dict[str, Any] | None
    if isinstance(focus_directive, FocusDirective):
        directive_dict = focus_directive.model_dump()
    elif isinstance(focus_directive, dict):
        directive_dict = dict(focus_directive)
    else:
        directive_dict = None

    data = {
        "page_token": str(page_token),
        "keymap": payload,
        "blur_on_page_change": bool(blur_on_page_change),
        "focus_directive": directive_dict,
    }

    try:
        result = component(
            data=data,
            key=key,
            on_hotkey_event_change=on_hotkey_event_change or _noop_callback,
        )
    except Exception:
        return None

    return extract_hotkey_event_payload(result)
