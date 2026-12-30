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


def _run_router_node_scenario(scenario_js: str) -> str:
    """Run an isolated JS assertion snippet against HOTKEY_ROUTER_JS in a minimal mock DOM."""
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
    blur() {{
      this.blurred = true;
      if (globalThis.document.activeElement === this) globalThis.document.activeElement = globalThis.document.body;
    }},
    focus() {{
      this.focused = true;
      globalThis.document.activeElement = this;
    }},
    querySelectorAll() {{ return opts.nestedIframes || []; }},
  }};
}}

const winTarget = makeEventTarget();
const tier1Events = [];
const tier2Events = [];
const dialogs = [];
const iframes = [];
const bodyEl = makeElement("BODY");
const notesTextarea = makeElement("TEXTAREA", {{ attrs: {{ "aria-label": "Notes (optional):" }} }});
let windowFocused = 0;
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

function makeKeyEvent(overrides = {{}}) {{
  return {{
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
}}

function makeSameOriginIframe() {{
  const frameWin = makeEventTarget();
  const frameActive = makeElement("CANVAS");
  const el = {{
    ...makeElement("IFRAME"),
    contentWindow: frameWin,
    contentDocument: {{ activeElement: frameActive }},
    addEventListener() {{}},
    removeEventListener() {{}},
  }};
  return {{ el, frameWin, frameActive }};
}}

function makeCrossOriginIframe() {{
  return {{
    ...makeElement("IFRAME"),
    get contentWindow() {{ throw new Error("SecurityError: cross-origin"); }},
    get contentDocument() {{ throw new Error("SecurityError: cross-origin"); }},
    addEventListener() {{}},
    removeEventListener() {{}},
  }};
}}

const {{ default: mountRouter }} = await import(dataUrl);
const setTriggerValue = (name, val) => tier2Events.push({{ name, val }});

{scenario_js}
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
    return proc.stdout


_REQUIRES_NODE = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")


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

    @_REQUIRES_NODE
    def test_js_core_qc_keys_emit_tier2_triggers(self):
        """Core QC keys emit Tier-2 triggers, block repeats, and normalize Shift+Digit."""
        core_payload = build_client_keymap_payload(None)
        _run_router_node_scenario(
            f"""
const cleanup = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(core_payload)} }},
  setTriggerValue,
}});

const ev1 = makeKeyEvent({{ key: "1", code: "Digit1" }});
winTarget.dispatch("keydown", ev1);
assert.equal(ev1.defaultPrevented, true);
assert.equal(tier2Events.length, 1);
assert.equal(tier2Events[0].name, "hotkey_event");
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
assert.equal(tier1Events.length, 0);

cleanup();
"""
        )

    @_REQUIRES_NODE
    def test_js_gamification_keys_emit_tier1_custom_event(self):
        """Walkie-Talkie PTT and FPS combat keys dispatch Tier-1 CustomEvent while Z stays Tier-2."""
        core_payload = build_client_keymap_payload(None)
        fps_payload = build_client_keymap_payload("cortex_range")
        _run_router_node_scenario(
            f"""
// Walkie-Talkie 't' keydown + keyup emits Tier-1 qcstudio:input, never Tier-2
const cleanupCore = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(core_payload)} }},
  setTriggerValue,
}});
winTarget.dispatch("keydown", makeKeyEvent({{ key: "t", code: "KeyT" }}));
winTarget.dispatch("keyup", makeKeyEvent({{ key: "t", code: "KeyT" }}));
assert.equal(tier2Events.length, 0);
assert.equal(tier1Events.length, 2);
assert.equal(tier1Events[0].type, "qcstudio:input");
assert.equal(tier1Events[0].detail.action, "walkie_talkie_ptt");
assert.equal(tier1Events[0].detail.phase, "keydown");
assert.equal(tier1Events[1].detail.phase, "keyup");
cleanupCore();

// Remount in FPS mode with page transition + focus directive
const {{ el: iframeEl }} = makeSameOriginIframe();
document.activeElement = iframeEl;
notesTextarea.focused = false;
const cleanupFps = mountRouter({{
  data: {{
    page_token: "page-2",
    keymap: {json.dumps(fps_payload)},
    focus_directive: {{ seq: 1, target: "notes" }},
  }},
  setTriggerValue,
}});
assert.equal(iframeEl.blurred, true);
assert.equal(notesTextarea.focused, true);
document.activeElement = bodyEl;

// FPS '1' and repeating 'w' emit Tier-1 qcstudio:input
const t1Before = tier1Events.length;
winTarget.dispatch("keydown", makeKeyEvent({{ key: "1" }}));
winTarget.dispatch("keydown", makeKeyEvent({{ key: "w", repeat: true }}));
assert.equal(tier2Events.length, 0);
assert.equal(tier1Events.length, t1Before + 2);
assert.equal(tier1Events[t1Before].detail.action, "fps_equip_pistol");
assert.equal(tier1Events[t1Before + 1].detail.action, "fps_aim_up");

// FPS 'z' routes to Tier-2 undo_last_action with monotonic seq
winTarget.dispatch("keydown", makeKeyEvent({{ key: "z" }}));
assert.equal(tier2Events.length, 1);
assert.equal(tier2Events[0].val.action, "undo_last_action");
assert.equal(tier2Events[0].val.page_token, "page-2");
assert.ok(tier2Events[0].val.seq > tier1Events.at(-1).detail.seq);

cleanupFps();
"""
        )

    @_REQUIRES_NODE
    def test_js_editable_inputs_suppress_shortcuts_except_escape(self):
        """Editable controls suppress normal shortcuts while permitting Escape and Mod+Enter."""
        core_payload = build_client_keymap_payload(None)
        _run_router_node_scenario(
            f"""
const cleanup = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(core_payload)} }},
  setTriggerValue,
}});

for (const editableEl of [
  makeElement("INPUT", {{ type: "text" }}),
  makeElement("TEXTAREA"),
  makeElement("SELECT"),
  makeElement("DIV", {{ isContentEditable: true }}),
  makeElement("DIV", {{ attrs: {{ role: "textbox" }} }}),
  makeElement("DIV", {{ attrs: {{ role: "combobox" }} }}),
]) {{
  const blockedEv = makeKeyEvent({{ key: "1", target: editableEl }});
  winTarget.dispatch("keydown", blockedEv);
  assert.equal(blockedEv.defaultPrevented, false);
  assert.equal(tier2Events.length, 0);
}}

document.activeElement = notesTextarea;
winTarget.dispatch("keydown", makeKeyEvent({{ key: "Escape", target: notesTextarea }}));
assert.equal(tier2Events.at(-1).val.action, "escape_or_blur");
assert.equal(tier2Events.at(-1).val.input_mode, "BLOCKED_EDITABLE");
assert.equal(notesTextarea.blurred, true);

notesTextarea.blurred = false;
document.activeElement = notesTextarea;
winTarget.dispatch("keydown", makeKeyEvent({{ key: "Enter", metaKey: true, target: notesTextarea }}));
assert.equal(tier2Events.at(-1).val.action, "commit_and_next");
assert.equal(tier2Events.at(-1).val.input_mode, "BLOCKED_EDITABLE");
assert.equal(notesTextarea.blurred, true);

cleanup();
"""
        )

    @_REQUIRES_NODE
    def test_js_modal_dialog_blocks_qc_and_game_keys(self):
        """An open Streamlit modal blocks both Core QC and FPS game keys, allowing only Escape."""
        core_payload = build_client_keymap_payload(None)
        fps_payload = build_client_keymap_payload("cortex_range")
        _run_router_node_scenario(
            f"""
dialogs.push(makeElement("DIV", {{ attrs: {{ "data-testid": "stDialog" }} }}));

const cleanupCore = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(core_payload)} }},
  setTriggerValue,
}});
winTarget.dispatch("keydown", makeKeyEvent({{ key: "1" }}));
assert.equal(tier2Events.length, 0);
winTarget.dispatch("keydown", makeKeyEvent({{ key: "Escape" }}));
assert.equal(tier2Events.length, 1);
assert.equal(tier2Events[0].val.action, "escape_or_blur");
assert.equal(tier2Events[0].val.input_mode, "MODAL_OVERLAY");
cleanupCore();

const cleanupFps = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(fps_payload)} }},
  setTriggerValue,
}});
winTarget.dispatch("keydown", makeKeyEvent({{ key: "1" }}));
winTarget.dispatch("keydown", makeKeyEvent({{ key: "w" }}));
assert.equal(tier1Events.length, 0);
assert.equal(tier2Events.length, 1);
winTarget.dispatch("keydown", makeKeyEvent({{ key: "Escape" }}));
assert.equal(tier2Events.length, 2);
assert.equal(tier2Events[1].val.action, "escape_or_blur");
assert.equal(tier2Events[1].val.input_mode, "MODAL_OVERLAY");
cleanupFps();
"""
        )

    @_REQUIRES_NODE
    def test_js_alt_g_toggles_game_mode_and_niivue_iframe_bridge(self):
        """Alt+G emits mode toggle (including macOS Option+G) and iframe bridge preserves NiiVue keys."""
        fps_enabled_payload = build_client_keymap_payload("cortex_range", gamification_keys_enabled=True)
        fps_disabled_payload = build_client_keymap_payload("cortex_range", gamification_keys_enabled=False)
        _run_router_node_scenario(
            f"""
// macOS Alt+G with e.key="©" + e.code="KeyG" emits toggle_gamification_keys
let cleanup = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(fps_enabled_payload)} }},
  setTriggerValue,
}});
winTarget.dispatch("keydown", makeKeyEvent({{ key: "©", code: "KeyG", altKey: true }}));
assert.equal(tier2Events.length, 1);
assert.equal(tier2Events[0].val.action, "toggle_gamification_keys");
cleanup();

// Remount with gamification_keys_enabled=false -> '1' routes back to Core QC rate_pass
cleanup = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(fps_disabled_payload)} }},
  setTriggerValue,
}});
winTarget.dispatch("keydown", makeKeyEvent({{ key: "1", code: "Digit1" }}));
assert.equal(tier1Events.length, 0);
assert.equal(tier2Events.at(-1).val.action, "rate_pass");

// Same-origin iframe MutationObserver bridge + cross-origin safety
const {{ el: sameOriginIframe, frameWin, frameActive }} = makeSameOriginIframe();
const crossOriginIframe = makeCrossOriginIframe();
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

// Forwarded 1, Alt+ArrowLeft, and Escape from iframe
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

cleanup();
"""
        )

    @_REQUIRES_NODE
    def test_js_unmount_cleanup_removes_listeners(self):
        """Unmount cleanup removes window/iframe capture listeners and disconnects MutationObserver."""
        core_payload = build_client_keymap_payload(None)
        _run_router_node_scenario(
            f"""
const cleanup = mountRouter({{
  data: {{ page_token: "page-1", keymap: {json.dumps(core_payload)} }},
  setTriggerValue,
}});
assert.equal(winTarget.listenerCount("keydown", true), 1);
assert.equal(winTarget.listenerCount("keyup", true), 1);

const {{ el: sameOriginIframe, frameWin }} = makeSameOriginIframe();
activeObserverCallback([{{ addedNodes: [sameOriginIframe], removedNodes: [] }}]);
assert.equal(frameWin.listenerCount("keydown", true), 1);

cleanup();
assert.equal(winTarget.listenerCount("keydown", true), 0);
assert.equal(winTarget.listenerCount("keyup", true), 0);
assert.equal(frameWin.listenerCount("keydown", true), 0);
assert.equal(observerDisconnected, true);
"""
        )
