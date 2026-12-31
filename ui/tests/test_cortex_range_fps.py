"""Concise, single-logic unit tests for the AAA CS2/Nolan Cortex Range FPS overhaul."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from gamification.actions import (
    CommitAndNavigateAction,
    FlagRegionAction,
    SetBulkFacetsAction,
    SetRatingAction,
    UpdatePluginPrefAction,
)
from gamification.arsenal import ARSENAL_TIERS
from gamification.audio_foley import SHARED_AUDIO_FOLEY_JS
from gamification.brain_atlas_map import ATLAS_GLB_ORIENTATION, STATIC_ASSET_FILES, STATIC_ASSET_URLS, build_atlas_mapping_payload
from gamification.events import (
    ItemLoadedEvent,
    NavigationEvent,
    NoteEditedEvent,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    RemediationStateChangedEvent,
    SentinelEvaluatedEvent,
    SessionCompletedEvent,
    SessionStartedEvent,
)
from gamification.plugins.cortex_range import (
    CortexRangePlugin,
    ShotHistoryEntry,
    build_confirm_action,
    build_undo_action,
    build_weapon_action,
    compute_required_dwell_sec,
)
from gamification.plugins.cortex_range_renderer import (
    CORTEX_RANGE_COMPONENT_KEY,
    CORTEX_RANGE_COMPONENT_NAME,
    CORTEX_RANGE_CSS,
    CORTEX_RANGE_HTML,
    CORTEX_RANGE_JS,
    DK_PARCEL_LAYOUT,
    PREPROC_DRONE_LAYOUT,
    SUBCORTICAL_NUCLEI_LAYOUT,
    build_renderer_payload,
    build_renderer_targets,
    build_renderer_weapons,
    detect_target_mode,
    extract_cortex_range_triggers,
    get_cortex_range_component,
    mount_cortex_range_viewport,
    reset_cortex_range_component_cache,
)
from gamification.protocol import GamificationPlugin, RenderContext, SlotId, TargetDescriptor
from gamification.targets import build_targets_for_task

pytestmark = pytest.mark.unit

_FSQC_JSON_PATH = Path(__file__).resolve().parents[2] / "pipelines" / "fsqc" / "qc.json"


@pytest.fixture(autouse=True)
def _reset_component_cache():
    reset_cortex_range_component_cache()
    yield
    reset_cortex_range_component_cache()


@pytest.fixture(scope="module")
def fsqc_schema() -> dict:
    return json.loads(_FSQC_JSON_PATH.read_text(encoding="utf-8"))


# ---------- 1. Plugin Protocol, Minimal Chrome & Configuration ----------


def test_plugin_protocol_minimal_chrome_and_empty_hud_top():
    plugin = CortexRangePlugin()
    assert isinstance(plugin, GamificationPlugin)
    assert plugin.metadata.plugin_id == "cortex_range"
    assert plugin.embeds_panel_controls is True
    assert plugin.minimal_chrome is True
    assert CortexRangePlugin.minimal_chrome is True
    assert plugin.metadata.supports_standalone_arcade is True
    assert plugin.metadata.supports_non_violent_policy is True

    hud_ui = MagicMock()
    hud_ctx = RenderContext(slot=SlotId.HUD_TOP, session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", pipeline="fsqc")
    eff = plugin.render_slot(hud_ctx, container=hud_ui)
    assert eff.actions == ()
    hud_ui.markdown.assert_not_called()


def test_configure_applies_loadout_and_policy_options():
    plugin = CortexRangePlugin()
    plugin.configure(
        {
            "policy": "non_violent",
            "pistol_maps_to": "FAIL",
            "rifle_variant": "ak47",
            "default_weapon": "sniper",
            "muted": True,
            "reduced_motion": True,
        }
    )
    assert plugin.state.policy == "non_violent"
    assert plugin.state.pistol_maps_to == "FAIL"
    assert plugin.state.rifle_variant == "ak47"
    assert plugin.state.equipped_weapon_id == "sniper"
    assert plugin.state.muted is True
    assert plugin.state.reduced_motion is True


# ---------- 2. Workflow Mode Detection & Brain Atlas Map Integration ----------


def test_workflow_target_mode_detection_and_atlas_coverage(fsqc_schema):
    preproc = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    surface = build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"])
    volume = build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"])
    single = build_targets_for_task("anat_wf_qc", None)
    custom = build_targets_for_task("custom_qc", {"type": "multi", "scale": ["PASS", "FAIL"], "facets": ["Coreg", "Mask", "Signal"]})

    assert detect_target_mode("FS_preproc_workflow", preproc) == "preproc_drones"
    assert set(t.target_id for t in preproc) == set(PREPROC_DRONE_LAYOUT.keys())
    assert detect_target_mode("FS_surface_workflow", surface) == "surface_68"
    assert len(build_renderer_targets(surface, "surface_68")) == 68
    assert all(t.target_id[2:] in DK_PARCEL_LAYOUT for t in surface)
    assert detect_target_mode("FS_volume_workflow", volume) == "volume_21"
    assert set(t.target_id for t in volume) == set(SUBCORTICAL_NUCLEI_LAYOUT.keys())
    assert detect_target_mode("anat_wf_qc", single) == "single_core"
    assert detect_target_mode("custom_qc", custom) == "generic_multi"


def test_renderer_payload_bundles_brain_atlas_map_and_never_leaks_sentinel_fields(fsqc_schema):
    plugin = CortexRangePlugin()
    targets = tuple(build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]))
    ctx = RenderContext(
        slot=SlotId.SIDE_PANEL_RIGHT,
        session_id="s1",
        item_token="itm_opaque_99",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=targets,
        extra={"is_sentinel": True, "participant_id": "sub-SECRET999", "file_path": "/secret/path.nii.gz"},
    )
    payload = plugin.build_viewport_payload(ctx)
    assert payload["static_asset_urls"] == STATIC_ASSET_URLS
    assert payload["atlas"]["atlas"] == "desikan_killiany_aparc"
    assert payload["atlas"]["roi_count"] == 104
    assert len(payload["atlas"]["dk68_to_rois"]) == 68
    assert len(payload["atlas"]["vol21_to_rois"]) == 21
    assert len(payload["atlas"]["dk_aparc_colors"]) >= 68
    assert set(payload["atlas"]["orientation"]["camera_views"].keys()) == set(ATLAS_GLB_ORIENTATION["camera_views"].keys())

    serialized = json.dumps(payload)
    assert "is_sentinel" not in serialized
    assert "sub-SECRET999" not in serialized
    assert "/secret/path.nii.gz" not in serialized
    assert payload["sentinel_feedback"] is None


# ---------- 3. Canonical Weapon -> Action Mapping, Dwell Gate & Prev/Next Actions ----------


@pytest.mark.parametrize("policy", ["standard", "non_violent"])
def test_real_qc_weapons_all_seven_unlocked_with_policy_skins(policy):
    weapons = build_renderer_weapons(policy=policy, mode="qc")
    assert len(weapons) == 7
    assert all(w["unlocked"] is True for w in weapons)
    for spec, rendered in zip(ARSENAL_TIERS, weapons):
        assert rendered["weapon_id"] == spec.weapon_id
        assert rendered["display_name"] == spec.display_name_for_policy(policy)


def test_weapon_actions_cover_pistol_rifle_sniper_heavy_and_single_core():
    pistol = build_weapon_action("pistol", qc_task="FS_surface_workflow", target_mode="surface_68", target_id="L temp pole")
    rifle = build_weapon_action("rifle", qc_task="FS_surface_workflow", target_mode="surface_68", target_id="R precuneus")
    sniper = build_weapon_action("sniper", qc_task="FS_volume_workflow", target_mode="volume_21", target_id="L hippocamp", scoped=True)
    heavy = build_weapon_action("f35", qc_task="FS_surface_workflow", target_mode="surface_68")
    single = build_weapon_action("rifle", qc_task="anat_wf_qc", target_mode="single_core")

    assert isinstance(pistol, FlagRegionAction) and pistol.rating == "UNCERTAIN" and pistol.confidence == "low"
    assert isinstance(rifle, FlagRegionAction) and rifle.rating == "FAIL" and rifle.confidence == "high"
    assert isinstance(sniper, FlagRegionAction) and sniper.precision == "pinpoint" and sniper.target_scope == "pinpoint_facet"
    assert isinstance(heavy, SetBulkFacetsAction) and heavy.rating == "FAIL" and heavy.target_scope == "whole_brain_bulk"
    assert isinstance(single, SetRatingAction) and single.rating == "FAIL" and single.target_scope == "single_task"


def test_confirm_and_prev_navigation_actions():
    clear_next = build_confirm_action(has_flagged=False, direction="next", page_token="itm_1")
    flagged_next = build_confirm_action(has_flagged=True, direction="next", page_token="itm_1")
    prev_action = build_confirm_action(has_flagged=False, direction="prev", commit=False, page_token="itm_1")

    assert isinstance(clear_next, CommitAndNavigateAction)
    assert clear_next.direction == "next" and clear_next.explicit_all_clear is True and clear_next.confidence == "explicit_pass"
    assert flagged_next.direction == "next" and flagged_next.explicit_all_clear is False
    assert prev_action.direction == "previous" and prev_action.explicit_all_clear is False


def test_undo_actions_and_dwell_gate_by_workflow(fsqc_schema):
    single_shot = ShotHistoryEntry(
        item_token="itm_1",
        qc_task="FS_surface_workflow",
        target_id="L banks sts",
        target_mode="surface_68",
        weapon_id="sniper",
        weapon_class="sniper",
        rating="FAIL",
    )
    bulk_shot = ShotHistoryEntry(
        item_token="itm_2",
        qc_task="FS_preproc_workflow",
        target_id="FS_preproc_workflow",
        target_mode="preproc_drones",
        weapon_id="f35",
        weapon_class="heavy_bulk",
        rating="FAIL",
        is_bulk=True,
    )
    assert isinstance(build_undo_action(single_shot), FlagRegionAction) and build_undo_action(single_shot).undo is True
    assert isinstance(build_undo_action(bulk_shot), SetBulkFacetsAction) and build_undo_action(bulk_shot).rating == "PASS"

    preproc = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    vol = build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"])
    surf = build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"])
    assert compute_required_dwell_sec("FS_preproc_workflow", preproc) == 1.5
    assert compute_required_dwell_sec("FS_volume_workflow", vol) == 2.5
    assert compute_required_dwell_sec("FS_surface_workflow", surf) == 3.0
    assert compute_required_dwell_sec("FS_surface_workflow", surf, has_existing_rating=True) == 0.0


# ---------- 4. Pure-Python Event Machine, Undo Rollback & Mock-Safe v2 Registration ----------


def test_handle_event_tracks_sentinel_scoring_voice_and_undo_rollback():
    plugin = CortexRangePlugin()
    plugin.handle_event(SessionStartedEvent(session_id="s1", rater_id="r1", pipeline="fsqc", qc_tasks=("FS_surface_workflow",)))
    plugin.handle_event(
        ItemLoadedEvent(
            session_id="s1", item_token="itm_1", page_index=1, total_items=5, qc_task="FS_surface_workflow", rating_type="multi", target_count=68
        )
    )
    plugin.handle_event(
        RegionFlaggedEvent(
            session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", target_id="L temp pole", rating="FAIL", weapon_class="rifle"
        )
    )
    plugin.handle_event(
        RatingSubmittedEvent(
            session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", final_qc="Mixed", weapon_class="rifle", target_scope="region_or_facet"
        )
    )
    assert plugin.state.scans_rated == 1 and plugin.state.shots_by_weapon == {"rifle": 1}

    # Undoing sole uncommitted shot restores scans_rated to 0.
    undo_act = plugin.build_undo_last_shot_action(plugin.state, qc_task="FS_surface_workflow", page_token="itm_1")
    assert isinstance(undo_act, FlagRegionAction) and undo_act.target_id == "L temp pole"
    assert plugin.state.scans_rated == 0

    # Committed scan + Sentinel evaluation + voice note + remediation + completion.
    plugin.handle_event(NavigationEvent(session_id="s1", from_item_token="itm_2", to_item_token="itm_3", direction="next", committed=True))
    plugin.handle_event(
        NoteEditedEvent(session_id="s1", item_token="itm_2", qc_task="FS_surface_workflow", note_length=14, has_text=True, via_voice=True)
    )
    pass_eff = plugin.handle_event(
        SentinelEvaluatedEvent(
            session_id="s1",
            item_token="itm_p",
            qc_task="FS_surface_workflow",
            outcome="EXACT_PASS",
            score_delta=65,
            coins_delta=50,
            new_calibration_score=65,
            sniper_pinpoint_bonus=10,
        )
    )
    assert pass_eff.sound_cue == "sentinel_verified" and plugin.state.coins == 50 and plugin.state.streak == 1
    plugin.handle_event(
        RemediationStateChangedEvent(session_id="s1", previous_state="WATCH", new_state="REMEDIATION", calibration_score=-50, active_arcade_tier=2)
    )
    plugin.handle_event(
        SessionCompletedEvent(
            session_id="s1",
            total_real_scans_rated=3,
            total_sentinels_seen=1,
            total_sentinels_passed=1,
            final_calibration_score=-50,
            final_fsm_state="REMEDIATION",
        )
    )
    snap = plugin.get_telemetry_snapshot()
    assert snap["scans_rated"] == 3 and snap["voice_notes_recorded"] == 1 and snap["fsm_state"] == "REMEDIATION"


def test_offline_assets_minimal_menu_markup_and_v2_component_safety(monkeypatch):
    combined = f"{CORTEX_RANGE_HTML}\n{CORTEX_RANGE_CSS}\n{CORTEX_RANGE_JS}"
    assert "cdn." not in combined.lower()
    assert "<script src=" not in combined.lower()
    assert "@import url(" not in combined.lower()
    assert "https://" not in combined or "walkie-talkie requires a secure context" in combined.lower()

    # Minimal HUD + single [ ☰ MENU ] drawer markup + 1-tap view switcher strip.
    assert 'data-el="menu-btn"' in CORTEX_RANGE_HTML
    assert 'data-el="menu-drawer"' in CORTEX_RANGE_HTML
    assert 'data-el="view-strip"' in CORTEX_RANGE_HTML
    assert 'data-el="view-pills"' in CORTEX_RANGE_HTML
    assert 'data-renderer="niivue"' in CORTEX_RANGE_HTML
    assert 'data-act="toggle-pointer-lock"' in CORTEX_RANGE_HTML
    assert 'data-act="open-arcade"' in CORTEX_RANGE_HTML
    assert 'data-act="open-reference"' in CORTEX_RANGE_HTML
    assert 'data-act="open-controls"' in CORTEX_RANGE_HTML
    assert "Q/E VIEW · LMB FIRE · RMB ADS · TAB MENU" in CORTEX_RANGE_HTML
    assert ".cr-shell [hidden]" in CORTEX_RANGE_CSS and "display: none !important;" in CORTEX_RANGE_CSS
    assert ".cr-stage.is-scoped .cr-target-lock" in CORTEX_RANGE_CSS
    assert "white-space: nowrap;" in CORTEX_RANGE_CSS
    assert "clamp(8px, 1.95cqw, 10px)" in CORTEX_RANGE_CSS
    assert "PMREMGenerator" in CORTEX_RANGE_JS
    assert "mat.roughness = 0.64;" in CORTEX_RANGE_JS
    assert "mat.clearcoat = 0.06;" in CORTEX_RANGE_JS
    assert "mat.envMapIntensity = 0.22;" in CORTEX_RANGE_JS
    assert "new THREE.CircleGeometry(gongRadius" in CORTEX_RANGE_JS
    assert "if (!isVol || !hemiOk || !showBrainVisual)" in CORTEX_RANGE_JS
    assert "syncMouseLook" in CORTEX_RANGE_JS
    assert "createFoleySynth" in SHARED_AUDIO_FOLEY_JS and "createFoleySynth" in CORTEX_RANGE_JS

    # Lazy mock-safe registration + prev direction normalization + dedup.
    emitted_prev = {
        "action_type": "commit_and_navigate",
        "action_id": "act_prev_1",
        "source": "cortex_range",
        "page_token": "itm_1",
        "direction": "prev",
    }
    fake_renderer = MagicMock(return_value={"plugin_action": emitted_prev, "voice_note_blob": None})
    fake_factory = MagicMock(return_value=fake_renderer)
    fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=fake_factory)))

    assert get_cortex_range_component(st_module=fake_st) is fake_renderer
    fake_factory.assert_called_once_with(
        CORTEX_RANGE_COMPONENT_NAME, html=CORTEX_RANGE_HTML, css=CORTEX_RANGE_CSS, js=CORTEX_RANGE_JS, isolate_styles=True
    )
    assert extract_cortex_range_triggers(MagicMock()).plugin_action is None
    assert mount_cortex_range_viewport({}, st_module=SimpleNamespace()) is None

    plugin = CortexRangePlugin()
    monkeypatch.setattr("gamification.plugins.cortex_range._import_streamlit", lambda st_module=None: fake_st)
    ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", pipeline="fmriprep")
    eff1 = plugin.render_slot(ctx, container=MagicMock())
    assert len(eff1.actions) == 1 and isinstance(eff1.actions[0], CommitAndNavigateAction) and eff1.actions[0].direction == "previous"
    assert plugin.render_slot(ctx, container=MagicMock()).actions == ()
    assert fake_renderer.call_args.kwargs["key"] == CORTEX_RANGE_COMPONENT_KEY


# ---------- 5. Node.js ESM Syntax, Left-Tab Sync, Diegetic Steel Targets, ADS & Menu ----------


def _run_node_esm(script: str) -> str:
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15, check=False)
    assert proc.returncode == 0, f"Node check failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    return proc.stdout


def _node_dom_harness_prelude() -> str:
    return """
function makeClassList() {
  const s = new Set();
  return {
    add(...items) { for (const x of items) s.add(x); },
    remove(...items) { for (const x of items) s.delete(x); },
    toggle(x, f) { if (f === undefined) { s.has(x) ? s.delete(x) : s.add(x); } else { f ? s.add(x) : s.delete(x); } },
    contains(x) { return s.has(x); },
  };
}

function makeEl(tag = "div") {
  const attrs = new Map();
  const listeners = new Map();
  const children = [];
  const gradStub = { addColorStop() {} };
  const drawnTexts = [];
  const ctx2d = new Proxy({
    globalAlpha: 1.0,
    drawnTexts,
    fillText(t) { drawnTexts.push(String(t)); },
    save() {},
    restore() { ctx2d.globalAlpha = 1.0; },
    measureText: (t) => ({ width: String(t || "").length * 6 }),
    createRadialGradient: () => gradStub,
    createLinearGradient: () => gradStub,
  }, { get(t, p) { return p in t ? t[p] : () => {}; } });
  let _innerHTML = "";
  const el = {
    tagName: tag.toUpperCase(),
    hidden: false,
    disabled: false,
    value: "1.0",
    title: "",
    width: 440,
    height: 600,
    clientWidth: 440,
    clientHeight: 600,
    textContent: "",
    get innerHTML() { return _innerHTML; },
    set innerHTML(v) { _innerHTML = String(v || ""); if (_innerHTML === "") children.length = 0; },
    className: "",
    isConnected: true,
    children,
    classList: makeClassList(),
    style: { setProperty() {} },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    appendChild(child) { children.push(child); return child; },
    contains(node) { return node === el || children.some((c) => c === node || (c.contains && c.contains(node))); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { listeners.get(type)?.delete(fn); },
    dispatch(type, ev = {}) { for (const fn of listeners.get(type) || []) fn(ev); },
    getBoundingClientRect: () => ({ left: 0, top: 0, width: el.clientWidth, height: el.clientHeight }),
    getContext: (kind) => (kind === "2d" ? ctx2d : null),
    querySelector(sel) {
      if (sel === ".cr-weapon-name") {
        if (!el._nameSpan) el._nameSpan = makeEl("span");
        return el._nameSpan;
      }
      return makeEl("span");
    },
    querySelectorAll: () => [],
  };
  return el;
}

function setupDomEnv({ initialTabs = [] } = {}) {
  const winListeners = new Map();
  const docListeners = new Map();
  let activeTabs = initialTabs.slice();
  const mutationCbs = [];

  globalThis.MutationObserver = class {
    constructor(cb) { this._cb = cb; mutationCbs.push(cb); }
    observe() {}
    disconnect() {}
  };
  globalThis.window = {
    isSecureContext: true,
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { winListeners.get(type)?.delete(fn); },
  };
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.document = {
    body: {},
    pointerLockElement: null,
    createElement: (tag) => makeEl(tag),
    querySelectorAll: (sel) => (sel.includes('role="tab"') ? activeTabs : []),
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, new Set());
      docListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { docListeners.get(type)?.delete(fn); },
  };

  const els = new Map();
  for (const name of [
    "shell", "stage", "nv-canvas", "gl-canvas", "fb-canvas", "hud-canvas",
    "status-pill", "status-text", "coins-pill", "view-tag", "view-strip", "view-pills", "calib-pill",
    "menu-btn", "menu-drawer", "target-lock", "sentinel-banner", "mic-toast",
    "aim-cue", "weapon-row", "heavy-row", "ptt-btn", "mute-btn", "undo-btn",
    "lock-btn", "xray-btn", "chips", "sens-slider", "sens-val", "engine-badge"
  ]) {
    els.set(name, makeEl(name.includes("canvas") ? "canvas" : "div"));
  }
  els.get("menu-drawer").hidden = true;
  els.get("view-strip").hidden = true;
  els.get("mic-toast").hidden = true;

  const parentElement = makeEl("div");
  parentElement.querySelector = (sel) => {
    const m = sel.match(/data-el="([^"]+)"/);
    return m ? els.get(m[1]) || null : null;
  };
  parentElement.querySelectorAll = () => [];
  return {
    winListeners,
    docListeners,
    els,
    parentElement,
    setActiveTabs: (tabs) => { activeTabs = tabs; for (const cb of mutationCbs) cb(); },
  };
}
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_embedded_js_passes_node_esm_syntax_and_exports_key_primitives():
    script = (
        f"const src = {json.dumps(CORTEX_RANGE_JS)};\n"
        'const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");\n'
        "const mod = await import(url);\n"
        'for (const name of ["default", "resolveMontageTabView", "discoverLeftMontageTabs", "formatMontageTabChipLabel", "resolveBilateralMirrorView", "stepBrainRotation", "computeBrainRotationForView", "computeResponsiveRangeLayout", "createThreeRangeEngine", "createThreeViewmodelSystem", "createNiiVueBridge", "raycastCenterFallback2D", "createWalkieTalkieRecorder"]) {\n'
        '  if (typeof mod[name] !== "function") throw new Error("Missing export: " + name);\n'
        "}\n"
        'console.log("ESM_OK");\n'
    )
    assert "ESM_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_left_tab_view_sync_math_and_mutation_observer_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_sync",
        slot_token="slot_sync",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

// 1. Exact resolution of all 5 canonical FreeSurfer montage tab names (and null for unrelated tabs).
assert.equal(mod.resolveMontageTabView("Overview"), "Overview");
assert.equal(mod.resolveMontageTabView("surfaces / lh.pial.left"), "lh.pial.left");
assert.equal(mod.resolveMontageTabView("lh.pial.right"), "lh.pial.right");
assert.equal(mod.resolveMontageTabView("rh.pial.left"), "rh.pial.left");
assert.equal(mod.resolveMontageTabView("rh.pial.right"), "rh.pial.right");
assert.equal(mod.resolveMontageTabView("🧠 3D MRI Viewer"), null);

// 2. Verify Euler angles match ATLAS_GLB_ORIENTATION camera_views cleanly.
const orient = {json.dumps(ATLAS_GLB_ORIENTATION)};
const lhLat = mod.computeBrainRotationForView("lh.pial.left", orient);
assert.deepEqual(lhLat.visibleHemispheres, ["L"]);
assert.ok(Math.abs(lhLat.ry - Math.PI / 2) < 1e-4);
const rhLat = mod.computeBrainRotationForView("rh.pial.right", orient);
assert.deepEqual(rhLat.visibleHemispheres, ["R"]);
assert.ok(Math.abs(rhLat.ry + Math.PI / 2) < 1e-4);

// 3. Live MutationObserver sync updates view-tag immediately on tab switch (0ms, zero rerun).
const {{ els, parentElement, setActiveTabs }} = setupDomEnv({{ initialTabs: [{{ textContent: "Overview" }}] }});
const cleanup = mod.default({{ data: {json.dumps(surf_payload)}, parentElement, setTriggerValue: () => {{}} }});
assert.equal(els.get("view-tag").textContent, "DUAL 3D");

setActiveTabs([{{ textContent: "lh.pial.left" }}]);
assert.equal(els.get("view-tag").textContent, "LH LATERAL");

setActiveTabs([{{ textContent: "rh.pial.left" }}]);
assert.equal(els.get("view-tag").textContent, "RH MEDIAL");

parentElement.isConnected = false;
cleanup();
console.log("TAB_SYNC_OK");
"""
    assert "TAB_SYNC_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_diegetic_steel_prev_next_undo_targets_and_center_reticle_shooting_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_range_1",
        slot_token="slot_range_1",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
        dwell_required_sec=0.0,
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

const {{ winListeners, docListeners, els, parentElement }} = setupDomEnv();
const emitted = [];
const stage = els.get("stage");
const shadowHost = {{ tagName: "DIV" }};
const shadowRoot = {{ pointerLockElement: null }};
let lockRequests = 0;
let exitLockCalls = 0;
stage.getRootNode = () => shadowRoot;
stage.requestPointerLock = () => {{
  lockRequests += 1;
  shadowRoot.pointerLockElement = stage;
  globalThis.document.pointerLockElement = shadowHost; // W3C Shadow DOM retargeting!
  for (const fn of docListeners.get("pointerlockchange") || []) fn();
}};
globalThis.document.exitPointerLock = () => {{
  exitLockCalls += 1;
  shadowRoot.pointerLockElement = null;
  globalThis.document.pointerLockElement = null;
  for (const fn of docListeners.get("pointerlockchange") || []) fn();
}};

const cleanup = mod.default({{
  data: {json.dumps(surf_payload)},
  parentElement,
  setTriggerValue: (name, value) => emitted.push({{ name, value }}),
}});

// 0. Responsive framing keeps ◀ PREV, NEXT ▶, and ↺ UNDO 100% visible on first load at 35%, 45%, 50%, and wide!
const zeroState = {{ fpsYaw: 0, fpsPitch: 0, adsBlend: 0, equippedWeaponId: "rifle" }};
for (const [w, h] of [[321, 660], [420, 660], [622, 660], [825, 660]]) {{
  const layout = mod.computeResponsiveRangeLayout(w / h);
  assert.ok(layout.droneOrbitBase >= 0.72 && layout.droneOrbitBase <= 1.22);
  for (const key of ["prev", "next", "undo"]) {{
    const spec = mod.STEEL_TARGETS_SPEC[key];
    const pr = mod.projectFpsWorldPoint2D(layout.steelPos[key], zeroState, w, h);
    const hw = spec.size[0] * 0.5 * pr.scalePx;
    const hh = spec.size[1] * 0.5 * pr.scalePx;
    assert.ok(pr.visible, `${{key}} must be visible at ${{w}}x${{h}}`);
    assert.ok(pr.sx - hw >= 2 && pr.sx + hw <= w - 2, `${{key}} clipped horizontally at ${{w}}x${{h}}`);
    assert.ok(pr.sy - hh >= 64 && pr.sy + hh <= h - 60, `${{key}} clipped vertically or overlaps top view strip at ${{w}}x${{h}}`);
  }}
}}

// 1. LMB fires IMMEDIATELY without being swallowed by requestPointerLock; aim-cue is concise!
assert.equal(els.get("aim-cue").textContent, "Q/E VIEW · LMB FIRE · RMB ADS · TAB MENU");
stage.dispatch("pointerdown", {{ button: 0, clientX: 220, clientY: 300 }});
assert.equal(lockRequests, 0, "LMB must NEVER swallow clicks to requestPointerLock");
const brainShot = emitted.find((e) => e.value && e.value.action_type === "flag_region");
assert.ok(brainShot, "Center reticle shot at (0,0) must flag a brain region immediately");
assert.equal(els.get("status-text").textContent, "1 FLAGGED");

// 1b. Opt-in Pointer Lock via key L works cleanly through Shadow DOM retargeting and exits on Esc!
for (const fn of winListeners.get("keydown") || []) fn({{ key: "l", repeat: false }});
assert.equal(lockRequests, 1);
assert.equal(stage.classList.contains("is-locked"), true);
assert.ok(els.get("lock-btn").textContent.includes("ON"));
for (const fn of winListeners.get("keydown") || []) fn({{ key: "Escape" }});
assert.equal(exitLockCalls, 1);
assert.equal(stage.classList.contains("is-locked"), false);

// 1c. Direct heavy ordnance hotkeys 5 (Tank), 6 (Torpedo), 7 (F-35) work and respect editable fields!
for (const [key, expected] of [["5", "tank"], ["6", "torpedo"], ["7", "f35"]]) {{
  for (const fn of winListeners.get("keydown") || []) fn({{ key, target: stage }});
  const pref = emitted[emitted.length - 1];
  assert.equal(pref.value.action_type, "update_plugin_pref");
  assert.equal(pref.value.value, expected);
}}
const beforeEditable = emitted.length;
for (const fn of winListeners.get("keydown") || []) fn({{ key: "5", target: {{ tagName: "TEXTAREA" }} }});
assert.equal(emitted.length, beforeEditable, "Keys 5-7 must not fire while typing in notes");
for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_equip_rifle", phase: "keydown" }} }});

// 2. Aim UP at overhead ↺ UNDO steel disc -> shooting undoes last shot!
for (let k = 0; k < 4; k += 1) {{
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_aim_up", phase: "keydown" }} }});
}}
stage.dispatch("pointerdown", {{ button: 0, clientX: 220, clientY: 300 }});
const undoShot = emitted[emitted.length - 1];
assert.equal(undoShot.value.action_type, "flag_region");
assert.equal(undoShot.value.undo, true);
assert.equal(els.get("status-text").textContent, "ALL CLEAR");

// 3. Reset aim -> pan DOWN & LEFT to ◀ PREV steel plate -> shooting emits CommitAndNavigateAction(direction="previous")!
for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "reset_zoom", phase: "keydown" }} }});
for (let k = 0; k < 2; k += 1) {{
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_aim_down", phase: "keydown" }} }});
}}
for (let k = 0; k < 4; k += 1) {{
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_aim_left", phase: "keydown" }} }});
}}
stage.dispatch("pointerdown", {{ button: 0, clientX: 220, clientY: 300 }});
const prevShot = emitted[emitted.length - 1];
assert.equal(prevShot.value.action_type, "commit_and_navigate");
assert.equal(prevShot.value.direction, "previous");
assert.equal(prevShot.value.explicit_all_clear, false);

// 4. Reset aim -> pan DOWN & RIGHT to NEXT ▶ steel plate -> shooting emits CommitAndNavigateAction(direction="next", explicit_all_clear=true)!
for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "reset_zoom", phase: "keydown" }} }});
for (let k = 0; k < 2; k += 1) {{
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_aim_down", phase: "keydown" }} }});
}}
for (let k = 0; k < 4; k += 1) {{
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_aim_right", phase: "keydown" }} }});
}}
stage.dispatch("pointerdown", {{ button: 0, clientX: 220, clientY: 300 }});
const nextShot = emitted[emitted.length - 1];
assert.equal(nextShot.value.action_type, "commit_and_navigate");
assert.equal(nextShot.value.direction, "next");
assert.equal(nextShot.value.explicit_all_clear, true);

parentElement.isConnected = false;
cleanup();
console.log("STEEL_TARGETS_OK");
"""
    assert "STEEL_TARGETS_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_sniper_ads_auto_xray_and_menu_drawer_actions_in_node(fsqc_schema):
    vol_payload = build_renderer_payload(
        page_token="itm_vol_ads",
        slot_token="slot_vol_ads",
        qc_task="FS_volume_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"]),
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

let queuedRaf = null;
const {{ winListeners, els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
const emitted = [];
const cleanup = mod.default({{
  data: {json.dumps(vol_payload)},
  parentElement,
  setTriggerValue: (name, value) => emitted.push({{ name, value }}),
}});

// 1. Equip AWP Sniper + engage ADS scope -> auto-enables Glass-Cortex X-Ray on volume_21!
assert.equal(els.get("xray-btn").hidden, false);
assert.ok(els.get("xray-btn").textContent.includes("OFF"));
for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_scope_fire", phase: "keydown" }} }});
assert.ok(els.get("xray-btn").textContent.includes("ON"));
assert.equal(els.get("stage").classList.contains("is-scoped"), true);
if (queuedRaf) queuedRaf(performance.now() + 30);

// 2. Open [ ☰ MENU ] drawer -> test Rifle AK-47, Split 50%, Reference, Controls, and Standalone Arcade actions!
const clickAttr = (attr, val) => parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === `[${{attr}}]` ? {{ getAttribute: () => val }} : null) }},
}});

assert.equal(els.get("menu-drawer").hidden, true);
clickAttr("data-act", "toggle-menu");
assert.equal(els.get("menu-drawer").hidden, false);

clickAttr("data-rifle", "ak47");
clickAttr("data-ratio", "0.50");
clickAttr("data-act", "open-reference");
clickAttr("data-act", "open-controls");
clickAttr("data-act", "open-arcade");

const prefKeys = emitted.filter((e) => e.value.action_type === "update_plugin_pref").map((e) => [e.value.key, e.value.value]);
assert.deepEqual(prefKeys.slice(-5), [
  ["rifle_variant", "ak47"],
  ["panel_ratio", 0.5],
  ["toggle_reference_guide", true],
  ["toggle_hotkey_help", true],
  ["open_arcade", true],
]);

parentElement.isConnected = false;
cleanup();
console.log("ADS_AND_MENU_OK");
"""
    assert "ADS_AND_MENU_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_heavy_ordnance_undo_sync_and_mic_blocked_toast_in_node(fsqc_schema):
    preproc_payload = build_renderer_payload(
        page_token="itm_heavy_mic",
        slot_token="slot_heavy_mic",
        qc_task="FS_preproc_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"]),
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

let queuedRaf = null;
const {{ winListeners, els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
const emitted = [];
const cleanup = mod.default({{
  data: {json.dumps(preproc_payload)},
  parentElement,
  setTriggerValue: (name, value) => emitted.push({{ name, value }}),
}});

// 1. Cycle Heavy Ordnance + fire -> SetBulkFacetsAction(FAIL); keyboard Z undo does not double-emit.
for (const fn of winListeners.get("qcstudio:input") || []) {{
  fn({{ detail: {{ action: "fps_cycle_heavy", phase: "keydown" }} }});
  fn({{ detail: {{ action: "fps_fire", phase: "keydown" }} }});
}}
const bulkAct = emitted.find((e) => e.value && e.value.action_type === "set_bulk_facets");
assert.ok(bulkAct && bulkAct.value.rating === "FAIL" && bulkAct.value.weapon_class === "heavy_bulk");
const beforeKeyUndo = emitted.length;
for (const fn of winListeners.get("qcstudio:input") || []) {{
  fn({{ detail: {{ action: "undo_last_action", phase: "keydown" }} }});
}}
assert.equal(emitted.length, beforeKeyUndo);
assert.equal(els.get("status-text").textContent, "ALL CLEAR");

// 2. Walkie-Talkie click without browser mic shows inline toast cleanly.
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-act]" ? {{ getAttribute: () => "toggle-ptt" }} : null) }},
}});
await new Promise((r) => setTimeout(r, 20));
assert.equal(els.get("mic-toast").hidden, false);
assert.ok(els.get("mic-toast").textContent.includes("Mic blocked"));

if (queuedRaf) queuedRaf(performance.now() + 25);
parentElement.isConnected = false;
cleanup();
console.log("HEAVY_UNDO_MIC_OK");
"""
    assert "HEAVY_UNDO_MIC_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_threejs_down_the_barrel_weapons_and_real_brain_atlas_glb_raycast_in_node():
    atlas_payload = build_atlas_mapping_payload()
    script = f"""
import assert from "node:assert/strict";
import fs from "node:fs";
import * as THREE from {json.dumps(str(STATIC_ASSET_FILES["three_js"].resolve()))};
import {{ GLTFLoader }} from {json.dumps(str(STATIC_ASSET_FILES["gltf_loader_js"].resolve()))};

const crMod = await import("data:text/javascript;base64," + Buffer.from({json.dumps(CORTEX_RANGE_JS)}, "utf8").toString("base64"));

// 1. All 7 down-the-barrel PBR weapons build cleanly, keep NEXT ▶ 100% unobstructed, and show both gloved hands in hip-fire.
function projBoxNdc(obj, cam) {{
  obj.updateWorldMatrix(true, true);
  cam.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(obj);
  const pts = [];
  for (const x of [box.min.x, box.max.x])
    for (const y of [box.min.y, box.max.y])
      for (const z of [box.min.z, box.max.z])
        pts.push(new THREE.Vector3(x, y, z).project(cam));
  return {{
    minX: Math.min(...pts.map((p) => p.x)),
    maxX: Math.max(...pts.map((p) => p.x)),
    minY: Math.min(...pts.map((p) => p.y)),
    maxY: Math.max(...pts.map((p) => p.y)),
  }};
}}

const vm = crMod.createThreeViewmodelSystem(THREE);
for (const aspect of [0.486, 0.72, 0.94, 1.25]) {{
  for (const policy of ["standard", "non_violent"]) {{
    for (const [wid, variant] of [["pistol","m15"],["rifle","m15"],["rifle","ak47"],["sniper","m15"],["bazooka","m15"],["tank","m15"],["torpedo","m15"],["f35","m15"]]) {{
      vm.update(0.016, {{ policy, equippedWeaponId: wid, rifleVariant: variant, adsBlend: 0.0, recoil: 0.0, muzzleFlash: 0.0, timeSec: 0.5 }}, aspect);
      const pos = vm.getActiveRootPosition();
      const halfW = Math.abs(pos.z) * Math.tan((vm.cameraVM.fov * Math.PI) / 360.0) * aspect;
      assert.ok(pos.x < halfW * 0.85, `Expected ${{wid}}/${{variant}} hipPos.x inside frustum at aspect ${{aspect}}`);
      const rig = vm.getActiveRig();
      const fh = projBoxNdc(rig.root.getObjectByName("firing_hand").getObjectByName("hand_knuckles"), vm.cameraVM);
      const sh = projBoxNdc(rig.root.getObjectByName("support_hand").getObjectByName("hand_knuckles"), vm.cameraVM);
      assert.ok(fh.maxY > -0.78 && fh.maxY < -0.25, `Expected visible firing hand knuckles for ${{wid}}/${{variant}} at aspect ${{aspect}}`);
      assert.ok(sh.maxY > -0.72 && sh.maxY < -0.20, `Expected visible support hand knuckles for ${{wid}}/${{variant}} at aspect ${{aspect}}`);
      if (wid === "rifle" && variant === "m15" && policy === "standard") {{
        const eo = projBoxNdc(rig.root.getObjectByName("eotech_optic"), vm.cameraVM);
        const layout = crMod.computeResponsiveRangeLayout(aspect);
        const w = Math.round(660 * aspect), h = 660;
        const spec = crMod.STEEL_TARGETS_SPEC.next;
        const pr = crMod.projectFpsWorldPoint2D(layout.steelPos.next, {{ fpsYaw: 0, fpsPitch: 0, adsBlend: 0, equippedWeaponId: "rifle" }}, w, h);
        const nextMinX = ((pr.sx - spec.size[0] * 0.5 * pr.scalePx) / w) * 2 - 1;
        const nextMaxX = ((pr.sx + spec.size[0] * 0.5 * pr.scalePx) / w) * 2 - 1;
        const nextMinY = 1 - ((pr.sy + spec.size[1] * 0.5 * pr.scalePx) / h) * 2;
        const nextMaxY = 1 - ((pr.sy - spec.size[1] * 0.5 * pr.scalePx) / h) * 2;
        const overlap = Math.min(eo.maxX, nextMaxX) > Math.max(eo.minX, nextMinX) && Math.min(eo.maxY, nextMaxY) > Math.max(eo.minY, nextMinY);
        assert.equal(overlap, false, `M4A1-S EOTech must not overlap NEXT ▶ at aspect ${{aspect}}`);
      }}
      vm.update(0.016, {{ policy, equippedWeaponId: wid, rifleVariant: variant, adsBlend: 1.0, recoil: 0.4, muzzleFlash: 0.6, timeSec: 0.5 }}, aspect);
      assert.ok(vm.getMuzzleOffsetLocal().z < -0.2, `Expected barrel along -Z for ${{wid}}/${{variant}}`);
      const fhAds = projBoxNdc(rig.root.getObjectByName("firing_hand").getObjectByName("hand_knuckles"), vm.cameraVM);
      const shAds = projBoxNdc(rig.root.getObjectByName("support_hand").getObjectByName("hand_knuckles"), vm.cameraVM);
      assert.ok(fhAds.maxY < -0.05 && shAds.maxY < -0.05, `Expected hands clear of sightline in ADS for ${{wid}}/${{variant}}`);
    }}
  }}
}}
vm.dispose();

// 2. Real brain_atlas.glb parses cleanly via GLTFLoader and center-reticle raycasts valid DK68 facets across all 5 views.
const buf = fs.readFileSync({json.dumps(str(STATIC_ASSET_FILES["brain_atlas_glb"].resolve()))});
const gltf = await new Promise((res, rej) => new GLTFLoader().parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), "", res, rej));
const atlas = {json.dumps(atlas_payload)};
const [cx, cy, cz] = atlas.orientation.center;
const brainRot = new THREE.Group();
brainRot.rotation.order = "XYZ";
const mni = new THREE.Group();
mni.rotation.x = -Math.PI / 2;
mni.scale.setScalar(0.92 / atlas.orientation.bounding_radius);
const wrap = new THREE.Group();
wrap.position.set(-cx, -cy, -cz);
wrap.add(gltf.scene);
mni.add(wrap);
brainRot.add(mni);

const medialWalls = new Set(atlas.medial_wall_rois || []);
const cortical = [];
gltf.scene.traverse((o) => {{ if (o.isMesh && !atlas.subcortical_rois.includes(o.name) && !medialWalls.has(o.name)) cortical.push(o); }});
assert.equal(cortical.length, 68);

const cam = new THREE.PerspectiveCamera(50, 0.75, 0.08, 40);
cam.position.set(0, 0.08, 4.10);
cam.updateMatrixWorld(true);
const rc = new THREE.Raycaster();
const viewRayNdc = {{
  Overview: [0, 0],
  "lh.pial.left": [0, 0],
  "lh.pial.right": [0, 0.14],
  "rh.pial.left": [0, 0.14],
  "rh.pial.right": [0, 0],
}};
for (const viewKey of ["Overview", "lh.pial.left", "lh.pial.right", "rh.pial.left", "rh.pial.right"]) {{
  const rot = crMod.computeBrainRotationForView(viewKey, atlas.orientation);
  brainRot.rotation.set(rot.rx, rot.ry, 0);
  brainRot.updateMatrixWorld(true);
  const vis = cortical.filter((m) => rot.visibleHemispheres.includes(atlas.roi_hemi[m.name]));
  const [nx, ny] = viewRayNdc[viewKey];
  rc.setFromCamera(new THREE.Vector2(nx, ny), cam);
  const hits = rc.intersectObjects(vis, false);
  assert.ok(hits.length > 0 && atlas.roi_to_dk68[hits[0].object.name], `Expected DK68 hit for ${{viewKey}}`);
}}
console.log("THREE_GLB_OK");
"""
    assert "THREE_GLB_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_view_switcher_tab_discovery_pill_click_and_menu_sync_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_vswitch",
        slot_token="slot_vswitch",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

function makeTabGroup(labels, activeIdx = 0, {{ containerSel = null }} = {{}}) {{
  const tablist = {{ role: "tablist" }};
  const tabs = labels.map((label, idx) => {{
    const tab = {{
      textContent: label,
      clickCount: 0,
      ariaSelected: idx === activeIdx ? "true" : "false",
      getAttribute(k) {{ return k === "aria-selected" ? this.ariaSelected : null; }},
      closest(sel) {{
        if (sel === '[role="tablist"]') return tablist;
        if (containerSel && sel.includes(containerSel)) return {{}};
        return null;
      }},
      click() {{
        this.clickCount += 1;
        for (const t of tabs) t.ariaSelected = t === this ? "true" : "false";
      }},
    }};
    return tab;
  }});
  return tabs;
}}

// 1. Dynamic tab discovery filters outer panel chrome & sidebar tabs, formats surface & volume chip labels cleanly!
const outerChromeTabs = makeTabGroup(["3D MRI (Niivue)", "Montage", "QC Metrics"], 1);
const sidebarTabs = makeTabGroup(["Sidebar Tab A", "Sidebar Tab B"], 0, {{ containerSel: "stSidebar" }});
const surfaceTabs = makeTabGroup(["Overview", "lh.pial.left", "lh.pial.right", "rh.pial.left", "rh.pial.right"], 0);
const {{ els, parentElement, setActiveTabs }} = setupDomEnv({{
  initialTabs: [...outerChromeTabs, ...sidebarTabs, ...surfaceTabs],
}});

const discovered = mod.discoverLeftMontageTabs(parentElement);
assert.deepEqual(discovered.map((t) => t.chipLabel), ["ALL", "LH-L", "LH-M", "RH-M", "RH-L"]);
assert.equal(mod.formatMontageTabChipLabel("screenshots / sub-ED01"), "SCREEN");
assert.equal(mod.formatMontageTabChipLabel("skullstrip / sub-ED01"), "SKULL");
assert.equal(mod.formatMontageTabChipLabel("hypothalamus"), "HYPO");

// 2. Mounting populates 1-tap view strip pills and clicking a pill switches left [role="tab"] + syncs 3D view!
const cleanup = mod.default({{ data: {json.dumps(surf_payload)}, parentElement, setTriggerValue: () => {{}} }});
assert.equal(els.get("view-strip").hidden, false);
assert.deepEqual(els.get("view-pills").children.map((b) => b.textContent), ["ALL", "LH-L", "LH-M", "RH-M", "RH-L"]);

// Click pill #1 (LH-L) -> triggers exact left tab click + switches view-tag to LH LATERAL!
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-view-tab-idx]" ? {{ getAttribute: () => "1" }} : null) }},
}});
assert.equal(surfaceTabs[1].clickCount, 1);
assert.equal(surfaceTabs[1].ariaSelected, "true");
assert.equal(els.get("view-tag").textContent, "LH LATERAL");

// 3. Clicking a view button inside [ ☰ MENU ] ALSO clicks matching left Streamlit tab so left & right never diverge!
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-view]" ? {{ getAttribute: () => "rh.pial.left" }} : null) }},
}});
assert.equal(surfaceTabs[3].clickCount, 1);
assert.equal(surfaceTabs[3].ariaSelected, "true");
assert.equal(els.get("view-tag").textContent, "RH MEDIAL");

// 4. Generic Volume workflow tabs work cleanly; <= 1 tab hides strip with zero wasted chrome!
const volumeTabs = makeTabGroup(["Overview", "screenshots / sub-ED01", "skullstrip / sub-ED01", "hypothalamus"], 0);
setActiveTabs(volumeTabs);
assert.equal(els.get("view-strip").hidden, false);
assert.deepEqual(els.get("view-pills").children.map((b) => b.textContent), ["ALL", "SCREEN", "SKULL", "HYPO"]);
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-view-tab-idx]" ? {{ getAttribute: () => "2" }} : null) }},
}});
assert.equal(volumeTabs[2].clickCount, 1);
assert.equal(els.get("view-tag").textContent, "SKULL");

setActiveTabs(makeTabGroup(["Overview"], 0));
assert.equal(els.get("view-strip").hidden, true);

parentElement.isConnected = false;
cleanup();
console.log("VIEW_STRIP_OK");
"""
    assert "VIEW_STRIP_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_keyboard_qe_wheel_debounce_scoped_zoom_and_x_bilateral_flip_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_qe_wheel",
        slot_token="slot_qe_wheel",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

let fakeNow = 10000;
const origNow = Date.now;
Date.now = () => fakeNow;
try {{
  const tablist = {{ role: "tablist" }};
  const labels = ["Overview", "lh.pial.left", "lh.pial.right", "rh.pial.left", "rh.pial.right"];
  const tabs = labels.map((label, idx) => ({{
    textContent: label,
    clickCount: 0,
    ariaSelected: idx === 0 ? "true" : "false",
    getAttribute(k) {{ return k === "aria-selected" ? this.ariaSelected : null; }},
    closest(sel) {{ return sel === '[role="tablist"]' ? tablist : null; }},
    click() {{
      this.clickCount += 1;
      for (const t of tabs) t.ariaSelected = t === this ? "true" : "false";
    }},
  }}));

  const {{ winListeners, els, parentElement }} = setupDomEnv({{ initialTabs: tabs }});
  let queuedRaf = null;
  globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
  const stage = els.get("stage");
  const cleanup = mod.default({{ data: {json.dumps(surf_payload)}, parentElement, setTriggerValue: () => {{}} }});

  // 1. E via qcstudio:input + immediate keydown("e") within 60ms dedups cleanly (steps ONCE: Overview -> lh.pial.left)!
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_camera_next", phase: "keydown" }} }});
  fakeNow += 5;
  for (const fn of winListeners.get("keydown") || []) fn({{ key: "e", repeat: false, target: stage }});
  assert.equal(tabs[1].ariaSelected, "true");
  assert.equal(tabs[1].clickCount, 1);
  assert.equal(els.get("view-tag").textContent, "LH LATERAL");

  // 2. X bilateral flip jumps lh.pial.left <-> rh.pial.right, clicking matching left Streamlit tab too!
  fakeNow += 100;
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_flip_hemisphere", phase: "keydown" }} }});
  assert.equal(tabs[4].ariaSelected, "true");
  assert.equal(els.get("view-tag").textContent, "RH LATERAL");
  fakeNow += 100;
  for (const fn of winListeners.get("keydown") || []) fn({{ key: "x", repeat: false, target: stage }});
  assert.equal(tabs[1].ariaSelected, "true");
  assert.equal(els.get("view-tag").textContent, "LH LATERAL");

  // Also verify medial bilateral flip lh.pial.right <-> rh.pial.left!
  fakeNow += 100;
  for (const fn of winListeners.get("keydown") || []) fn({{ key: "e", repeat: false, target: stage }});
  assert.equal(tabs[2].ariaSelected, "true"); // lh.pial.right
  fakeNow += 100;
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_flip_hemisphere", phase: "keydown" }} }});
  assert.equal(tabs[3].ariaSelected, "true"); // rh.pial.left
  assert.equal(els.get("view-tag").textContent, "RH MEDIAL");

  // 3. Q wraps backward cleanly (rh.pial.left -> lh.pial.right).
  fakeNow += 100;
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_camera_prev", phase: "keydown" }} }});
  assert.equal(tabs[2].ariaSelected, "true");

  // 4. Non-scoped mouse wheel cycles views with 150ms debounce (inertia burst steps only once!).
  fakeNow += 200;
  stage.dispatch("wheel", {{ deltaY: 120, deltaX: 0, preventDefault() {{}} }});
  fakeNow += 40;
  stage.dispatch("wheel", {{ deltaY: 120, deltaX: 0, preventDefault() {{}} }}); // debounced!
  assert.equal(tabs[3].ariaSelected, "true");
  fakeNow += 160;
  stage.dispatch("wheel", {{ deltaY: -120, deltaX: 0, preventDefault() {{}} }}); // reverse after cooldown!
  assert.equal(tabs[2].ariaSelected, "true");

  // 5. When in AWP sniper optical scope, wheel zooms optics (3.5x -> 4.0x) instead of switching left tabs!
  for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_scope_fire", phase: "keydown" }} }});
  assert.equal(stage.classList.contains("is-scoped"), true);
  fakeNow += 200;
  const clicksBefore = tabs.reduce((acc, t) => acc + t.clickCount, 0);
  stage.dispatch("wheel", {{ deltaY: -120, deltaX: 0, preventDefault() {{}} }});
  assert.equal(tabs.reduce((acc, t) => acc + t.clickCount, 0), clicksBefore, "AWP scoped wheel must NOT switch tabs");
  assert.equal(tabs[2].ariaSelected, "true");

  // Verify sniper optical magnification increased from 3.5x to 4.5x via HUD scope telemetry
  const hudCtx = els.get("hud-canvas").getContext("2d");
  stage.dispatch("wheel", {{ deltaY: -120, deltaX: 0, preventDefault() {{}} }});
  assert.equal(tabs[2].ariaSelected, "true");
  let tNow = performance.now();
  for (let i = 0; i < 20 && queuedRaf; i += 1) {{
    const fn = queuedRaf;
    queuedRaf = null;
    tNow += 40;
    fn(tNow);
  }}
  assert.ok(hudCtx.drawnTexts.some((txt) => txt.includes("OPTIC 4.5×")), "Expected AWP optical scope zoom telemetry to reach 4.5×");

  parentElement.isConnected = false;
  cleanup();
}} finally {{
  Date.now = origNow;
}}
console.log("QE_WHEEL_FLIP_OK");
"""
    assert "QE_WHEEL_FLIP_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_smooth_brain_rotation_interpolation_and_reduced_motion_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_rot_lerp",
        slot_token="slot_rot_lerp",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

// 1. stepBrainRotation interpolates smoothly via shortest-angle wrap and settles within ~400ms (~92% by 180ms).
const orient = {json.dumps(ATLAS_GLB_ORIENTATION)};
const startRot = mod.computeBrainRotationForView("Overview", orient);
const targetRot = mod.computeBrainRotationForView("lh.pial.left", orient);
let cur = {{ rx: startRot.rx, ry: startRot.ry }};
const firstStep = mod.stepBrainRotation(cur, targetRot, 0.016, false);
assert.equal(firstStep.settled, false, "First 16ms frame must interpolate instead of snapping");
assert.ok(Math.abs(firstStep.ry - startRot.ry) > 0.05 && Math.abs(firstStep.ry - targetRot.ry) > 0.1);

cur = {{ rx: startRot.rx, ry: startRot.ry }};
let settledFrame = -1;
for (let f = 1; f <= 40; f += 1) {{
  const res = mod.stepBrainRotation(cur, targetRot, 0.016, false);
  cur = {{ rx: res.rx, ry: res.ry }};
  if (f === 11) {{
    // ~176ms -> >=90% settled!
    assert.ok(Math.abs(cur.ry - targetRot.ry) < 0.12, `Expected >=90% settled by 180ms, got delta ${{Math.abs(cur.ry - targetRot.ry)}}`);
  }}
  if (res.settled && settledFrame < 0) settledFrame = f;
}}
assert.ok(settledFrame > 10 && settledFrame <= 40, `Expected smooth settle within 40 frames, got ${{settledFrame}}`);
assert.equal(cur.rx, targetRot.rx);
assert.equal(cur.ry, targetRot.ry);

// 2. reducedMotion snaps immediately on frame 1!
const instant = mod.stepBrainRotation(startRot, targetRot, 0.016, true);
assert.equal(instant.settled, true);
assert.equal(instant.rx, targetRot.rx);
assert.equal(instant.ry, targetRot.ry);

// 3. Mounted controller keeps rAF animation loop alive after view switch until rotation settles!
let rafCount = 0;
let queuedRaf = null;
const {{ winListeners, els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ rafCount += 1; queuedRaf = cb; return rafCount; }};
const cleanup = mod.default({{
  data: {{ ...{json.dumps(surf_payload)}, dwell_required_sec: 0.0 }},
  parentElement,
  setTriggerValue: () => {{}},
}});
let now = performance.now();
if (queuedRaf) {{ const fn = queuedRaf; queuedRaf = null; now += 16; fn(now); }}
// Switch view via E -> triggers smooth rotation -> queuedRaf must stay scheduled across intermediate frames!
for (const fn of winListeners.get("qcstudio:input") || []) fn({{ detail: {{ action: "fps_camera_next", phase: "keydown" }} }});
assert.ok(queuedRaf, "View change must wake render loop");
const fn1 = queuedRaf; queuedRaf = null; now += 16; fn1(now);
assert.ok(queuedRaf, "Render loop must stay alive while 3D brain rotation is still settling");
for (let i = 0; i < 45 && queuedRaf; i += 1) {{
  const stepFn = queuedRaf; queuedRaf = null; now += 16; stepFn(now);
}}
assert.equal(queuedRaf, null, "Render loop must sleep cleanly once brain rotation settles");

parentElement.isConnected = false;
cleanup();
console.log("SMOOTH_ROT_OK");
"""
    assert "SMOOTH_ROT_OK" in _run_node_esm(script)
