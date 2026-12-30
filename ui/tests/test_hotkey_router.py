"""Unit and JS runtime tests for ui/input/hotkey_router.py."""

import importlib
import json
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from input.hotkey_router import (
    HOTKEY_ROUTER_COMPONENT_NAME,
    HOTKEY_ROUTER_CSS,
    HOTKEY_ROUTER_HTML,
    HOTKEY_ROUTER_JS,
    FocusDirective,
    extract_hotkey_event_payload,
    get_hotkey_router_component,
    mount_hotkey_router,
    reset_hotkey_router_component_cache,
)
from input.keymap import build_client_keymap_payload

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _clear_router_cache():
    reset_hotkey_router_component_cache()
    yield
    reset_hotkey_router_component_cache()


class TestLazySingletonRegistration:
    """Verify test-safe lazy registration of the frameless v2 component."""

    def test_import_does_not_touch_streamlit_or_register_component(self, monkeypatch):
        streamlit_stub = MagicMock()
        monkeypatch.setitem(sys.modules, "streamlit", streamlit_stub)
        monkeypatch.delitem(sys.modules, "input.hotkey_router", raising=False)

        mod = importlib.import_module("input.hotkey_router")
        assert mod.HOTKEY_ROUTER_COMPONENT_NAME == "qc_studio.hotkey_router"
        streamlit_stub.components.v2.component.assert_not_called()

    def test_lazy_singleton_registers_once_with_isolate_styles_false(self):
        fake_renderer = MagicMock(return_value={"hotkey_event": None})
        fake_factory = MagicMock(return_value=fake_renderer)
        fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=fake_factory)))

        comp1 = get_hotkey_router_component(st_module=fake_st)
        comp2 = get_hotkey_router_component(st_module=fake_st)

        assert comp1 is fake_renderer
        assert comp2 is fake_renderer
        fake_factory.assert_called_once_with(
            HOTKEY_ROUTER_COMPONENT_NAME,
            html=HOTKEY_ROUTER_HTML,
            css=HOTKEY_ROUTER_CSS,
            js=HOTKEY_ROUTER_JS,
            isolate_styles=False,
        )

    @pytest.mark.parametrize(
        "fake_st",
        [
            SimpleNamespace(),
            SimpleNamespace(components=None),
            SimpleNamespace(components=SimpleNamespace()),
            SimpleNamespace(components=SimpleNamespace(v2=None)),
            SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace())),
            SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component="not_callable"))),
            SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value="not_callable")))),
            SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(side_effect=RuntimeError("boom"))))),
        ],
    )
    def test_unavailable_v2_returns_none_without_raising(self, fake_st):
        assert get_hotkey_router_component(st_module=fake_st) is None
        assert mount_hotkey_router(page_token="p1", st_module=fake_st) is None

    def test_magicmock_streamlit_never_fails_or_leaks_mock_event(self):
        st_mock = MagicMock()
        result = mount_hotkey_router(page_token="sub-01:ses-01:1", st_module=st_mock)
        assert result is None
        st_mock.components.v2.component.assert_called_once()


class TestMountAndPayloadExtraction:
    """Verify mount_hotkey_router arguments and ComponentResult extraction."""

    def test_mount_passes_data_and_extracts_trigger_event(self):
        emitted_event = {
            "seq": 1,
            "page_token": "tok-1",
            "action": "rate_pass",
            "combo": "1",
            "tier": 2,
            "phase": "keydown",
            "input_mode": "QC_NORMAL",
            "source": "window",
            "client_ts_ms": 1700000000000,
            "page_dwell_ms": 1200,
            "payload": {"rating": "PASS"},
        }
        result_obj = SimpleNamespace(hotkey_event=emitted_event)
        fake_renderer = MagicMock(return_value=result_obj)
        fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value=fake_renderer))))

        directive = FocusDirective(seq=2, target="notes")
        got = mount_hotkey_router(
            page_token="tok-1",
            active_game_spec="cortex_range",
            hotkeys_enabled=True,
            gamification_keys_enabled=True,
            focus_directive=directive,
            key="custom_router_key",
            st_module=fake_st,
        )

        assert got == emitted_event
        kwargs = fake_renderer.call_args.kwargs
        assert kwargs["key"] == "custom_router_key"
        assert callable(kwargs["on_hotkey_event_change"])
        assert kwargs["data"]["page_token"] == "tok-1"
        assert kwargs["data"]["keymap"]["active_game_id"] == "cortex_range"
        assert kwargs["data"]["focus_directive"] == {"seq": 2, "target": "notes", "selector": None}
        assert kwargs["data"]["blur_on_page_change"] is True

    def test_extract_hotkey_event_payload_variants(self):
        assert extract_hotkey_event_payload(None) is None
        assert extract_hotkey_event_payload(MagicMock()) is None
        assert extract_hotkey_event_payload({"hotkey_event": None}) is None
        assert extract_hotkey_event_payload({"hotkey_event": {"seq": 5}}) == {"seq": 5}
        assert extract_hotkey_event_payload(SimpleNamespace(hotkey_event={"seq": 6})) == {"seq": 6}


class TestInlineEsmJsRuntime:
    """Syntax-check and functionally execute HOTKEY_ROUTER_JS in Node.js."""

    def test_js_contains_required_guards_and_within_loc_budget(self):
        non_empty = [line for line in HOTKEY_ROUTER_JS.splitlines() if line.strip()]
        assert 150 <= len(non_empty) <= 230
        for token in (
            'addEventListener("keydown"',
            'addEventListener("keyup"',
            "MutationObserver",
            "qcstudio:input",
            'setTriggerValue("hotkey_event"',
            '[role="dialog"], [data-testid="stDialog"]',
            "contenteditable",
            "textbox",
            "combobox",
            "page_dwell_ms",
            "e.repeat",
        ):
            assert token in HOTKEY_ROUTER_JS

    @pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
    def test_js_runtime_behavior_in_node_dom_harness(self):
        """Exercise capture listeners, guards, iframe bridge, Tier 1/2, focus, and cleanup."""
        core_payload = build_client_keymap_payload(None)
        fps_payload = build_client_keymap_payload("cortex_range")

        harness = f"""
import assert from "node:assert/strict";

const routerSource = {json.dumps(HOTKEY_ROUTER_JS)};
const dataUrl = "data:text/javascript;base64," + Buffer.from(routerSource, "utf8").toString("base64");

function makeEventTarget() {{
  const map = new Map();
  return {{
    addEventListener(type, fn, capture = false) {{
      const key = `${{type}}:${{Boolean(capture)}}`;
      if (!map.has(key)) map.set(key, new Set());
      map.get(key).add(fn);
    }},
    removeEventListener(type, fn, capture = false) {{
      const key = `${{type}}:${{Boolean(capture)}}`;
      map.get(key)?.delete(fn);
    }},
    dispatch(type, event, capture = true) {{
      const key = `${{type}}:${{Boolean(capture)}}`;
      for (const fn of [...(map.get(key) || [])]) fn(event);
    }},
    listenerCount(type, capture = true) {{
      return map.get(`${{type}}:${{Boolean(capture)}}`)?.size || 0;
    }},
  }};
}}

function makeElement(tagName, opts = {{}}) {{
  const attrs = new Map(Object.entries(opts.attrs || {{}}));
  return {{
    nodeType: 1,
    tagName: tagName.toUpperCase(),
    type: opts.type || "",
    isContentEditable: Boolean(opts.isContentEditable),
    hidden: Boolean(opts.hidden),
    blurred: false,
    focused: false,
    getAttribute(name) {{ return attrs.has(name) ? attrs.get(name) : null; }},
    closest(sel) {{ return opts.closestMatch && sel.includes(opts.closestMatch) ? this : null; }},
    blur() {{ this.blurred = true; if (globalThis.document.activeElement === this) globalThis.document.activeElement = globalThis.document.body; }},
    focus() {{ this.focused = true; globalThis.document.activeElement = this; }},
    querySelectorAll() {{ return opts.nestedIframes || []; }},
  }};
}}

const winTarget = makeEventTarget();
const tier1Events = [];
let windowFocused = 0;
const dialogs = [];
const iframes = [];
const notesTextarea = makeElement("TEXTAREA", {{ attrs: {{ "aria-label": "Notes (optional):" }} }});
let activeObserverCallback = null;
let observerDisconnected = false;

globalThis.CustomEvent = class CustomEvent {{
  constructor(type, init = {{}}) {{ this.type = type; this.detail = init.detail; }}
}};

globalThis.MutationObserver = class MutationObserver {{
  constructor(cb) {{ activeObserverCallback = cb; }}
  observe() {{}}
  disconnect() {{ observerDisconnected = true; }}
}};

const bodyEl = makeElement("BODY");
globalThis.document = {{
  body: bodyEl,
  activeElement: bodyEl,
  querySelectorAll(sel) {{
    if (sel.includes("stDialog")) return dialogs;
    if (sel === "iframe") return iframes;
    return [];
  }},
  querySelector(sel) {{
    if (sel.includes("textarea")) return notesTextarea;
    return null;
  }},
}};

globalThis.window = {{
  addEventListener: winTarget.addEventListener.bind(winTarget),
  removeEventListener: winTarget.removeEventListener.bind(winTarget),
  dispatchEvent(ev) {{ tier1Events.push(ev); }},
  focus() {{ windowFocused += 1; }},
  getComputedStyle() {{ return {{ display: "block", visibility: "visible" }}; }},
}};

const {{ default: mountRouter }} = await import(dataUrl);

const tier2Events = [];
const setTriggerValue = (name, val) => tier2Events.push({{ name, val }});

function makeKeyEvent(overrides = {{}}) {{
  const ev = {{
    key: "",
    code: "",
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    shiftKey: false,
    repeat: false,
    defaultPrevented: false,
    isComposing: false,
    target: bodyEl,
    preventDefault() {{ this.defaultPrevented = true; }},
    stopPropagation() {{}},
    ...overrides,
  }};
  return ev;
}}

// 1. Mount Core QC mode
let cleanup = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(core_payload)} }},
  setTriggerValue,
}});
assert.equal(winTarget.listenerCount("keydown", true), 1);
assert.equal(winTarget.listenerCount("keyup", true), 1);

// Core '1' -> Tier 2 rate_pass
const ev1 = makeKeyEvent({{ key: "1", code: "Digit1" }});
winTarget.dispatch("keydown", ev1);
assert.equal(ev1.defaultPrevented, true);
assert.equal(tier2Events.length, 1);
assert.equal(tier2Events[0].val.action, "rate_pass");
assert.equal(tier2Events[0].val.seq, 1);
assert.equal(tier2Events[0].val.page_token, "page-1");

// Repeat blocked on Tier 2
winTarget.dispatch("keydown", makeKeyEvent({{ key: "1", code: "Digit1", repeat: true }}));
assert.equal(tier2Events.length, 1);

// Shift+1 with US keyboard e.key="!" + e.code="Digit1" -> bulk_rate_pass
winTarget.dispatch("keydown", makeKeyEvent({{ key: "!", code: "Digit1", shiftKey: true }}));
assert.equal(tier2Events.length, 2);
assert.equal(tier2Events[1].val.action, "bulk_rate_pass");

// macOS Alt+G with e.key="©" + e.code="KeyG" -> toggle_gamification_keys
winTarget.dispatch("keydown", makeKeyEvent({{ key: "©", code: "KeyG", altKey: true }}));
assert.equal(tier2Events.length, 3);
assert.equal(tier2Events[2].val.action, "toggle_gamification_keys");

// Tier 1 Walkie-Talkie 't' keydown + keyup dispatches qcstudio:input, never Tier 2
winTarget.dispatch("keydown", makeKeyEvent({{ key: "t", code: "KeyT" }}));
winTarget.dispatch("keyup", makeKeyEvent({{ key: "t", code: "KeyT" }}));
assert.equal(tier2Events.length, 3);
assert.equal(tier1Events.length, 2);
assert.equal(tier1Events[0].type, "qcstudio:input");
assert.equal(tier1Events[0].detail.action, "walkie_talkie_ptt");
assert.equal(tier1Events[0].detail.phase, "keydown");
assert.equal(tier1Events[1].detail.phase, "keyup");

// Editable guard: INPUT/TEXTAREA/SELECT/contenteditable/textbox/combobox block '1', allow Esc and Mod+Enter
for (const editableEl of [
  makeElement("INPUT", {{ type: "text" }}),
  makeElement("TEXTAREA"),
  makeElement("SELECT"),
  makeElement("DIV", {{ isContentEditable: true }}),
  makeElement("DIV", {{ attrs: {{ role: "textbox" }} }}),
  makeElement("DIV", {{ attrs: {{ role: "combobox" }} }}),
]) {{
  const countBefore = tier2Events.length;
  const blockedEv = makeKeyEvent({{ key: "1", target: editableEl }});
  winTarget.dispatch("keydown", blockedEv);
  assert.equal(blockedEv.defaultPrevented, false);
  assert.equal(tier2Events.length, countBefore);
}}
document.activeElement = notesTextarea;
winTarget.dispatch("keydown", makeKeyEvent({{ key: "Enter", metaKey: true, target: notesTextarea }}));
assert.equal(tier2Events.at(-1).val.action, "commit_and_next");
assert.equal(tier2Events.at(-1).val.input_mode, "BLOCKED_EDITABLE");
assert.equal(notesTextarea.blurred, true);

// Modal guard blocks '1' and allows 'Escape'
dialogs.push(makeElement("DIV", {{ attrs: {{ "data-testid": "stDialog" }} }}));
const modalCountBefore = tier2Events.length;
winTarget.dispatch("keydown", makeKeyEvent({{ key: "1" }}));
assert.equal(tier2Events.length, modalCountBefore);
winTarget.dispatch("keydown", makeKeyEvent({{ key: "Escape" }}));
assert.equal(tier2Events.at(-1).val.action, "escape_or_blur");
assert.equal(tier2Events.at(-1).val.input_mode, "MODAL_OVERLAY");
dialogs.length = 0;

// Same-origin iframe MutationObserver bridge + cross-origin safety + NiiVue preservation
const frameWin = makeEventTarget();
const frameActive = makeElement("CANVAS");
const sameOriginIframe = {{
  ...makeElement("IFRAME"),
  contentWindow: frameWin,
  contentDocument: {{ activeElement: frameActive }},
  addEventListener() {{}},
  removeEventListener() {{}},
}};
const crossOriginIframe = {{
  ...makeElement("IFRAME"),
  get contentWindow() {{ throw new Error("SecurityError: cross-origin"); }},
  get contentDocument() {{ throw new Error("SecurityError: cross-origin"); }},
  addEventListener() {{}},
  removeEventListener() {{}},
}};
activeObserverCallback([{{ addedNodes: [sameOriginIframe, crossOriginIframe], removedNodes: [] }}]);
assert.equal(frameWin.listenerCount("keydown", true), 1);

// NiiVue keys v/c/h/j/k/l preserved inside iframe
for (const nvKey of ["v", "c", "h", "j", "k", "l"]) {{
  const nvEv = makeKeyEvent({{ key: nvKey }});
  const before = tier2Events.length;
  frameWin.dispatch("keydown", nvEv);
  assert.equal(nvEv.defaultPrevented, false);
  assert.equal(tier2Events.length, before);
}}
// Forwarded 1, Alt+ArrowLeft, Esc from iframe
frameWin.dispatch("keydown", makeKeyEvent({{ key: "1" }}));
assert.equal(tier2Events.at(-1).val.action, "rate_pass");
assert.equal(tier2Events.at(-1).val.source, "iframe");
assert.equal(tier2Events.at(-1).val.input_mode, "VIEWER_3D_FOCUSED");
frameWin.dispatch("keydown", makeKeyEvent({{ key: "ArrowLeft", altKey: true }}));
assert.equal(tier2Events.at(-1).val.action, "prev_subject");
frameWin.dispatch("keydown", makeKeyEvent({{ key: "Escape" }}));
assert.equal(tier2Events.at(-1).val.action, "escape_or_blur");
assert.equal(frameActive.blurred, true);
assert.ok(windowFocused > 0);

// Unmount cleanup removes all listeners and disconnects MutationObserver
cleanup();
assert.equal(winTarget.listenerCount("keydown", true), 0);
assert.equal(winTarget.listenerCount("keyup", true), 0);
assert.equal(frameWin.listenerCount("keydown", true), 0);
assert.equal(observerDisconnected, true);

// 2. Remount in FPS mode with page_token change + focus directive
notesTextarea.focused = false;
document.activeElement = sameOriginIframe;
const cleanupFps = mountRouter({{
  data: {{
    page_token: "page-2",
    keymap: {json.dumps(fps_payload)},
    focus_directive: {{ seq: 1, target: "notes" }},
  }},
  setTriggerValue,
}});
assert.equal(sameOriginIframe.blurred, true);
assert.equal(notesTextarea.focused, true);
document.activeElement = bodyEl;

// FPS '1' and 'W' (repeat allowed) route to Tier 1 qcstudio:input
const t1Before = tier1Events.length;
const t2Before = tier2Events.length;
winTarget.dispatch("keydown", makeKeyEvent({{ key: "1" }}));
winTarget.dispatch("keydown", makeKeyEvent({{ key: "w", repeat: true }}));
assert.equal(tier2Events.length, t2Before);
assert.equal(tier1Events.length, t1Before + 2);
assert.equal(tier1Events[t1Before].detail.action, "fps_equip_pistol");
assert.equal(tier1Events[t1Before + 1].detail.action, "fps_aim_up");
// FPS 'Z' routes to Tier 2 undo_last_action
winTarget.dispatch("keydown", makeKeyEvent({{ key: "z" }}));
assert.equal(tier2Events.length, t2Before + 1);
assert.equal(tier2Events.at(-1).val.action, "undo_last_action");
assert.equal(tier2Events.at(-1).val.page_token, "page-2");
assert.ok(tier2Events.at(-1).val.seq > tier2Events[t2Before - 1].val.seq);

cleanupFps();
console.log("NODE_HARNESS_OK");
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", harness],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert "NODE_HARNESS_OK" in proc.stdout
