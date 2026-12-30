"""Simple, single-logic unit tests for Cortex Range FPS plugin and 3D renderer."""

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


# ---------- 1. Plugin Metadata, Protocol & Slots ----------


def test_plugin_satisfies_protocol_and_declares_all_slots():
    plugin = CortexRangePlugin()
    assert isinstance(plugin, GamificationPlugin)
    assert plugin.metadata.plugin_id == "cortex_range"
    assert plugin.metadata.supports_standalone_arcade is True
    assert plugin.metadata.supports_non_violent_policy is True
    assert set(plugin.metadata.supported_slots) == {
        SlotId.LANDING_CONFIG,
        SlotId.SIDEBAR_COMPACT,
        SlotId.HUD_TOP,
        SlotId.SIDE_PANEL_RIGHT,
        SlotId.SUMMARY_RECAP,
    }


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


# ---------- 2. Workflow Target-Mode Auto-Detection & Exact Atlas Coverage ----------


def test_detect_target_mode_preproc_drones(fsqc_schema):
    targets = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    assert detect_target_mode("FS_preproc_workflow", targets) == "preproc_drones"
    assert set(t.target_id for t in targets) == set(PREPROC_DRONE_LAYOUT.keys())


def test_detect_target_mode_surface_68_covers_all_dk_facets(fsqc_schema):
    targets = build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"])
    assert len(targets) == 68
    assert detect_target_mode("FS_surface_workflow", targets) == "surface_68"
    rendered = build_renderer_targets(targets, "surface_68")
    assert len(rendered) == 68
    for target in targets:
        base = target.target_id[2:]
        assert base in DK_PARCEL_LAYOUT


def test_detect_target_mode_volume_21_covers_all_nuclei(fsqc_schema):
    targets = build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"])
    assert len(targets) == 21
    assert detect_target_mode("FS_volume_workflow", targets) == "volume_21"
    assert set(t.target_id for t in targets) == set(SUBCORTICAL_NUCLEI_LAYOUT.keys())


def test_detect_target_mode_single_core_for_single_rating_pipelines():
    targets = build_targets_for_task("anat_wf_qc", None)
    assert detect_target_mode("anat_wf_qc", targets) == "single_core"


def test_detect_target_mode_generic_multi_for_custom_facets():
    custom_cfg = {"type": "multi", "scale": ["PASS", "FAIL"], "facets": ["Coreg", "Mask", "Signal"]}
    targets = build_targets_for_task("custom_qc", custom_cfg)
    assert detect_target_mode("custom_qc", targets) == "generic_multi"
    rendered = build_renderer_targets(targets, "generic_multi")
    assert [item["target_id"] for item in rendered] == ["Coreg", "Mask", "Signal"]
    assert all(len(item["pos"]) == 3 for item in rendered)


# ---------- 3. Weapon -> Action Mapping (All 7 Weapons, Standard & Non-Violent) ----------


@pytest.mark.parametrize("policy", ["standard", "non_violent"])
def test_real_qc_weapons_all_seven_unlocked_with_policy_skins(policy):
    weapons = build_renderer_weapons(policy=policy, mode="qc")
    assert len(weapons) == 7
    assert all(w["unlocked"] is True for w in weapons)
    for spec, rendered in zip(ARSENAL_TIERS, weapons):
        assert rendered["weapon_id"] == spec.weapon_id
        assert rendered["display_name"] == spec.display_name_for_policy(policy)


def test_pistol_maps_to_uncertain_low_confidence_flag():
    action = build_weapon_action(
        "pistol",
        qc_task="FS_surface_workflow",
        target_mode="surface_68",
        target_id="L temp pole",
        page_token="itm_1",
    )
    assert isinstance(action, FlagRegionAction)
    assert action.rating == "UNCERTAIN"
    assert action.weapon_class == "pistol"
    assert action.confidence == "low"
    assert action.precision == "standard"
    assert action.target_scope == "region_or_facet"


def test_pistol_respects_optional_fail_override():
    action = build_weapon_action(
        "pistol",
        qc_task="FS_preproc_workflow",
        target_mode="preproc_drones",
        target_id="Motion",
        pistol_maps_to="FAIL",
    )
    assert isinstance(action, FlagRegionAction)
    assert action.rating == "FAIL"
    assert action.confidence == "low"


def test_rifle_maps_to_high_confidence_fail_flag():
    action = build_weapon_action(
        "rifle",
        qc_task="FS_surface_workflow",
        target_mode="surface_68",
        target_id="R precuneus",
    )
    assert isinstance(action, FlagRegionAction)
    assert action.rating == "FAIL"
    assert action.weapon_class == "rifle"
    assert action.confidence == "high"
    assert action.precision == "standard"


def test_sniper_maps_to_pinpoint_fail_flag():
    action = build_weapon_action(
        "sniper",
        qc_task="FS_volume_workflow",
        target_mode="volume_21",
        target_id="L hippocamp",
        scoped=True,
    )
    assert isinstance(action, FlagRegionAction)
    assert action.rating == "FAIL"
    assert action.weapon_class == "sniper"
    assert action.confidence == "high"
    assert action.precision == "pinpoint"
    assert action.target_scope == "pinpoint_facet"


@pytest.mark.parametrize("heavy_id", ["bazooka", "tank", "torpedo", "f35"])
def test_all_four_heavy_weapons_map_to_whole_brain_bulk_fail(heavy_id):
    action = build_weapon_action(
        heavy_id,
        qc_task="FS_surface_workflow",
        target_mode="surface_68",
        page_token="itm_heavy",
    )
    assert isinstance(action, SetBulkFacetsAction)
    assert action.rating == "FAIL"
    assert action.facet_ids == ()
    assert action.weapon_class == "heavy_bulk"
    assert action.target_scope == "whole_brain_bulk"


def test_single_core_shot_maps_to_set_rating_action():
    action = build_weapon_action(
        "rifle",
        qc_task="anat_wf_qc",
        target_mode="single_core",
        page_token="itm_single",
    )
    assert isinstance(action, SetRatingAction)
    assert action.qc_task == "anat_wf_qc"
    assert action.rating == "FAIL"
    assert action.target_scope == "single_task"


# ---------- 4. Z Undo & Explicit All-Clear Confirm Actions ----------


def test_undo_single_shot_emits_flag_region_undo():
    shot = ShotHistoryEntry(
        item_token="itm_1",
        qc_task="FS_surface_workflow",
        target_id="L banks sts",
        target_mode="surface_68",
        weapon_id="sniper",
        weapon_class="sniper",
        rating="FAIL",
    )
    undo_action = build_undo_action(shot)
    assert isinstance(undo_action, FlagRegionAction)
    assert undo_action.undo is True
    assert undo_action.rating is None
    assert undo_action.target_id == "L banks sts"


def test_undo_bulk_shot_restores_bulk_pass_on_multifacet():
    shot = ShotHistoryEntry(
        item_token="itm_2",
        qc_task="FS_preproc_workflow",
        target_id="FS_preproc_workflow",
        target_mode="preproc_drones",
        weapon_id="f35",
        weapon_class="heavy_bulk",
        rating="FAIL",
        is_bulk=True,
    )
    undo_action = build_undo_action(shot)
    assert isinstance(undo_action, SetBulkFacetsAction)
    assert undo_action.rating == "PASS"
    assert undo_action.target_scope == "whole_brain_bulk"


def test_confirm_action_sets_explicit_all_clear_only_when_unflagged():
    clear_act = build_confirm_action(has_flagged=False, page_token="itm_clear")
    flagged_act = build_confirm_action(has_flagged=True, page_token="itm_flag")
    assert isinstance(clear_act, CommitAndNavigateAction)
    assert clear_act.explicit_all_clear is True
    assert clear_act.confidence == "explicit_pass"
    assert flagged_act.explicit_all_clear is False
    assert flagged_act.confidence == "high"


# ---------- 5. Inspection Dwell Gate Computation ----------


def test_dwell_gate_by_workflow_and_zero_on_revisit(fsqc_schema):
    preproc_targets = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    vol_targets = build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"])
    surf_targets = build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"])

    assert compute_required_dwell_sec("FS_preproc_workflow", preproc_targets) == 1.5
    assert compute_required_dwell_sec("FS_volume_workflow", vol_targets) == 2.5
    assert compute_required_dwell_sec("FS_surface_workflow", surf_targets) == 3.0
    assert compute_required_dwell_sec("FS_surface_workflow", surf_targets, has_existing_rating=True) == 0.0


# ---------- 6. Pure-Python handle_event State Transitions & Zero Pre-Commit Sentinel Leak ----------


def test_handle_event_updates_item_dwell_and_shot_history():
    plugin = CortexRangePlugin()
    plugin.handle_event(SessionStartedEvent(session_id="s1", rater_id="r1", pipeline="fsqc", qc_tasks=("FS_surface_workflow",)))
    plugin.handle_event(
        ItemLoadedEvent(
            session_id="s1",
            item_token="itm_a",
            page_index=1,
            total_items=10,
            qc_task="FS_surface_workflow",
            rating_type="multi",
            target_count=68,
            has_existing_rating=False,
        )
    )
    assert plugin.state.active_dwell_required_sec == 3.0
    assert plugin.state.shot_history == []

    effect = plugin.handle_event(
        RegionFlaggedEvent(
            session_id="s1",
            item_token="itm_a",
            qc_task="FS_surface_workflow",
            target_id="L temp pole",
            rating="FAIL",
            weapon_class="sniper",
        )
    )
    assert effect.sound_cue == "sniper"
    assert len(plugin.state.shot_history) == 1
    assert plugin.state.shots_by_weapon["sniper"] == 1

    undo_act = plugin.build_undo_last_shot_action()
    assert isinstance(undo_act, FlagRegionAction)
    assert undo_act.undo is True
    assert plugin.state.shot_history == []


def test_handle_event_sentinel_pass_and_miss_updates_score_coins_streak_and_overlay():
    plugin = CortexRangePlugin()
    pass_eff = plugin.handle_event(
        SentinelEvaluatedEvent(
            session_id="s1",
            item_token="itm_probe_1",
            qc_task="FS_surface_workflow",
            outcome="EXACT_PASS",
            difficulty="moderate",
            score_delta=65,
            coins_delta=50,
            new_calibration_score=65,
            new_remediation_debt=0.0,
            fsm_state="CALIBRATED",
            sniper_pinpoint_bonus=10,
        )
    )
    assert pass_eff.sound_cue == "sentinel_verified"
    assert plugin.state.score == 65
    assert plugin.state.coins == 50
    assert plugin.state.streak == 1
    assert plugin.state.sniper_pinpoint_bonuses == 10
    assert plugin.state.last_sentinel_feedback is not None
    assert plugin.state.last_sentinel_feedback.is_positive is True

    miss_eff = plugin.handle_event(
        SentinelEvaluatedEvent(
            session_id="s1",
            item_token="itm_probe_2",
            qc_task="FS_surface_workflow",
            outcome="MISS",
            difficulty="obvious",
            score_delta=-85,
            coins_delta=-70,
            new_calibration_score=-20,
            new_remediation_debt=3.0,
            fsm_state="WATCH",
        )
    )
    assert miss_eff.sound_cue == "sentinel_missed"
    assert plugin.state.score == -20
    assert plugin.state.coins == 0
    assert plugin.state.streak == 0
    assert plugin.state.best_streak == 1
    assert plugin.state.last_sentinel_feedback is not None
    assert plugin.state.last_sentinel_feedback.is_positive is False


def test_renderer_payload_never_leaks_is_sentinel_or_participant_id_pre_commit():
    plugin = CortexRangePlugin()
    ctx = RenderContext(
        slot=SlotId.SIDE_PANEL_RIGHT,
        session_id="s1",
        item_token="itm_opaque_99",
        qc_task="anat_wf_qc",
        pipeline="fmriprep",
        targets=(TargetDescriptor(target_id="anat_wf_qc", label="anat_wf_qc", kind="verdict"),),
        extra={"is_sentinel": True, "participant_id": "sub-SECRET999", "file_path": "/secret/path.nii.gz"},
    )
    payload = plugin.build_viewport_payload(ctx)
    serialized = json.dumps(payload)
    assert "is_sentinel" not in serialized
    assert "sub-SECRET999" not in serialized
    assert "/secret/path.nii.gz" not in serialized
    assert payload["sentinel_feedback"] is None


def test_handle_event_voice_note_remediation_navigation_and_completion():
    plugin = CortexRangePlugin()
    plugin.handle_event(NoteEditedEvent(session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", note_length=12, has_text=True, via_voice=True))
    plugin.handle_event(RatingSubmittedEvent(session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", final_qc="PASS", confidence="explicit_pass"))
    plugin.handle_event(
        RemediationStateChangedEvent(
            session_id="s1",
            previous_state="WATCH",
            new_state="REMEDIATION",
            calibration_score=-110,
            remediation_debt=4.0,
            demotion_steps=1,
            active_arcade_tier=2,
        )
    )
    plugin.handle_event(NavigationEvent(session_id="s1", from_item_token="itm_1", to_item_token="itm_2", direction="next", committed=True))
    plugin.handle_event(
        SessionCompletedEvent(
            session_id="s1",
            total_real_scans_rated=5,
            total_sentinels_seen=2,
            total_sentinels_passed=1,
            final_calibration_score=-110,
            final_fsm_state="REMEDIATION",
        )
    )
    snap = plugin.get_telemetry_snapshot()
    assert snap["voice_notes_recorded"] == 1
    assert snap["scans_rated"] == 5
    assert snap["fsm_state"] == "REMEDIATION"


# ---------- 7. Lazy Mock-Safe v2 Component, Offline Safety & Slot Rendering ----------


def test_offline_assets_contain_zero_external_cdn_or_network_urls():
    combined = f"{CORTEX_RANGE_HTML}\n{CORTEX_RANGE_CSS}\n{CORTEX_RANGE_JS}"
    assert "cdn." not in combined.lower()
    assert "<script src=" not in combined.lower()
    assert "@import url(" not in combined.lower()
    assert "https://" not in combined or "walkie-talkie requires a secure context" in combined.lower()


def test_lazy_v2_component_registration_and_mock_safety():
    fake_renderer = MagicMock(return_value={"plugin_action": None, "voice_note_blob": None})
    fake_factory = MagicMock(return_value=fake_renderer)
    fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=fake_factory)))

    c1 = get_cortex_range_component(st_module=fake_st)
    c2 = get_cortex_range_component(st_module=fake_st)
    assert c1 is fake_renderer and c2 is fake_renderer
    fake_factory.assert_called_once_with(
        CORTEX_RANGE_COMPONENT_NAME,
        html=CORTEX_RANGE_HTML,
        css=CORTEX_RANGE_CSS,
        js=CORTEX_RANGE_JS,
        isolate_styles=True,
    )

    payload = build_renderer_payload(page_token="itm_1", slot_token="slot_1", qc_task="anat_wf_qc", pipeline="fmriprep", targets=())
    triggers = mount_cortex_range_viewport(payload, st_module=fake_st)
    assert triggers is not None
    assert fake_renderer.call_args.kwargs["key"] == CORTEX_RANGE_COMPONENT_KEY

    # MagicMock Streamlit must never crash or leak mock trigger dicts.
    assert extract_cortex_range_triggers(MagicMock()).plugin_action is None
    assert mount_cortex_range_viewport(payload, st_module=SimpleNamespace()) is None


def test_side_panel_slot_deduplicates_plugin_action_and_routes_voice_note(monkeypatch):
    plugin = CortexRangePlugin()
    emitted_action = {
        "action_type": "update_plugin_pref",
        "action_id": "act_pref_1",
        "source": "cortex_range",
        "page_token": "itm_1",
        "key": "panel_ratio",
        "value": 0.5,
    }
    emitted_voice = {
        "slot_token": "slot_1",
        "audio_b64": "UklGRg==",
        "mime_type": "audio/wav",
        "sample_rate": 16000,
        "duration_sec": 1.2,
        "size_bytes": 100,
        "recorded_at_ms": 1700000001000,
    }
    fake_renderer = MagicMock(return_value={"plugin_action": emitted_action, "voice_note_blob": emitted_voice})
    fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value=fake_renderer))))
    monkeypatch.setattr("gamification.plugins.cortex_range._import_streamlit", lambda st_module=None: fake_st)

    captured_voice: list[dict] = []
    ctx = RenderContext(
        slot=SlotId.SIDE_PANEL_RIGHT,
        session_id="s1",
        item_token="itm_1",
        qc_task="anat_wf_qc",
        pipeline="fmriprep",
        extra={"slot_token": "slot_1", "on_voice_note_blob": captured_voice.append},
    )

    eff1 = plugin.render_slot(ctx, container=MagicMock())
    assert len(eff1.actions) == 1
    assert isinstance(eff1.actions[0], UpdatePluginPrefAction)
    assert len(captured_voice) == 1
    assert plugin.state.voice_notes_recorded == 1

    # Re-rendering with the identical trigger payload must deduplicate both action & voice note.
    eff2 = plugin.render_slot(ctx, container=MagicMock())
    assert eff2.actions == ()
    assert len(captured_voice) == 1


def test_all_five_slots_render_cleanly_with_mock_container():
    plugin = CortexRangePlugin()
    ui = MagicMock()
    ui.selectbox.return_value = "m15"
    ui.checkbox.return_value = False
    ui.button.return_value = False
    ui.columns.return_value = (MagicMock(), MagicMock(), MagicMock())

    for slot in plugin.metadata.supported_slots:
        ctx = RenderContext(
            slot=slot,
            session_id="s1",
            item_token="itm_slot",
            qc_task="anat_wf_qc",
            pipeline="fmriprep",
            targets=(TargetDescriptor(target_id="anat_wf_qc", label="anat_wf_qc", kind="verdict"),),
        )
        eff = plugin.render_slot(ctx, container=ui)
        assert eff is not None


# ---------- 8. Node.js ESM Syntax Verification on Embedded JS ----------


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_embedded_js_passes_node_esm_syntax_and_exports_default():
    script = (
        f"const src = {json.dumps(CORTEX_RANGE_JS)};\n"
        'const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");\n'
        "const mod = await import(url);\n"
        'if (typeof mod.default !== "function") throw new Error("Missing default export function");\n'
        'if (typeof mod.createWalkieTalkieRecorder !== "function") throw new Error("Missing Walkie-Talkie helper export");\n'
        'console.log("ESM_OK");\n'
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"Node ESM check failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert "ESM_OK" in proc.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_embedded_js_mounts_fallback_2d_and_emits_heavy_plugin_action(fsqc_schema):
    targets = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    payload = build_renderer_payload(
        page_token="itm_node_1",
        slot_token="slot_node_1",
        qc_task="FS_preproc_workflow",
        pipeline="fsqc",
        targets=targets,
        policy="non_violent",
    )

    harness = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);

const winListeners = new Map();
globalThis.window = {{
  isSecureContext: true,
  addEventListener(type, fn) {{
    if (!winListeners.has(type)) winListeners.set(type, new Set());
    winListeners.get(type).add(fn);
  }},
  removeEventListener(type, fn) {{
    winListeners.get(type)?.delete(fn);
  }},
}};
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {{}};

function makeClassList() {{
  const s = new Set();
  return {{
    add(...items) {{ for (const x of items) s.add(x); }},
    remove(...items) {{ for (const x of items) s.delete(x); }},
    toggle(x, f) {{ if (f === undefined) {{ s.has(x) ? s.delete(x) : s.add(x); }} else {{ f ? s.add(x) : s.delete(x); }} }},
    contains(x) {{ return s.has(x); }},
  }};
}}

function makeEl(tag = "div") {{
  const attrs = new Map();
  const children = [];
  const ctx2d = new Proxy({{
    measureText: () => ({{ width: 40 }}),
    createRadialGradient: () => ({{ addColorStop() {{}} }}),
  }}, {{ get(t, p) {{ return p in t ? t[p] : () => {{}}; }} }});
  const el = {{
    tagName: tag.toUpperCase(),
    hidden: false,
    width: 420,
    height: 410,
    clientWidth: 420,
    clientHeight: 410,
    textContent: "",
    innerHTML: "",
    className: "",
    isConnected: true,
    classList: makeClassList(),
    style: {{ setProperty() {{}} }},
    setAttribute(k, v) {{ attrs.set(k, String(v)); }},
    getAttribute(k) {{ return attrs.get(k) ?? null; }},
    appendChild(child) {{ children.push(child); return child; }},
    addEventListener() {{}},
    removeEventListener() {{}},
    getBoundingClientRect: () => ({{ left: 0, top: 0, width: 420, height: 410 }}),
    getContext: (kind) => (kind === "2d" ? ctx2d : null),
    querySelector: () => makeEl("span"),
    querySelectorAll: () => [],
  }};
  return el;
}}

globalThis.document = {{ createElement: (tag) => makeEl(tag) }};

const els = new Map();
for (const name of [
  "stage", "gl-canvas", "fb-canvas", "hud-canvas", "status-pill", "status-text",
  "coins-pill", "calib-pill", "streak-pill", "mute-btn", "hemi-group", "lobe-group",
  "xray-btn", "rifle-btn", "scope-btn", "engine-badge", "sentinel-banner", "mic-toast",
  "weapon-row", "heavy-row", "chips", "dwell-fill", "dwell-label", "ptt-btn", "undo-btn", "confirm-btn"
]) {{
  els.set(name, makeEl(name.includes("canvas") ? "canvas" : "div"));
}}

const parentElement = makeEl("div");
parentElement.querySelector = (sel) => {{
  const m = sel.match(/data-el="([^"]+)"/);
  return m ? els.get(m[1]) || null : null;
}};
parentElement.querySelectorAll = () => [];

const emitted = [];
const cleanup = mod.default({{
  data: {json.dumps(payload)},
  parentElement,
  setTriggerValue: (name, value) => emitted.push({{ name, value }}),
}});

assert.equal(els.get("engine-badge").textContent, "Canvas 2D PBR");

// Switch to heavy bulk via Tier-1 qcstudio:input and fire!
for (const fn of winListeners.get("qcstudio:input") || []) {{
  fn({{ detail: {{ action: "fps_cycle_heavy", phase: "keydown" }} }});
  fn({{ detail: {{ action: "fps_fire", phase: "keydown" }} }});
}}

assert.equal(emitted.length, 1);
assert.equal(emitted[0].name, "plugin_action");
assert.equal(emitted[0].value.action_type, "set_bulk_facets");
assert.equal(emitted[0].value.weapon_class, "heavy_bulk");
assert.equal(emitted[0].value.target_scope, "whole_brain_bulk");
assert.equal(emitted[0].value.rating, "FAIL");

parentElement.isConnected = false;
cleanup();
console.log("RUNTIME_OK");
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", harness],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"Node runtime harness failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert "RUNTIME_OK" in proc.stdout
