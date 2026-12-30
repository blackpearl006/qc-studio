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
from gamification.audio_foley import SHARED_AUDIO_FOLEY_JS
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
    FRAG_SHADER_SRC,
    PREPROC_DRONE_LAYOUT,
    SUBCORTICAL_NUCLEI_LAYOUT,
    VERT_SHADER_SRC,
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
    assert plugin.embeds_panel_controls is True
    assert CortexRangePlugin.embeds_panel_controls is True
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


def test_scans_rated_and_shots_by_weapon_never_double_count_on_paired_events():
    plugin = CortexRangePlugin()
    plugin.handle_event(SessionStartedEvent(session_id="s1", rater_id="r1", pipeline="fsqc", qc_tasks=("FS_surface_workflow",)))

    # Simulate two rifle shots on the same item where qc_viewer emits both RegionFlaggedEvent and RatingSubmittedEvent.
    for target_id in ("L temp pole", "L banks sts"):
        plugin.handle_event(
            RegionFlaggedEvent(
                session_id="s1",
                item_token="itm_1",
                qc_task="FS_surface_workflow",
                target_id=target_id,
                rating="FAIL",
                weapon_class="rifle",
            )
        )
        plugin.handle_event(
            RatingSubmittedEvent(
                session_id="s1",
                item_token="itm_1",
                qc_task="FS_surface_workflow",
                final_qc="Mixed",
                weapon_class="rifle",
                target_scope="region_or_facet",
            )
        )

    assert plugin.state.scans_rated == 1
    assert plugin.state.shots_by_weapon == {"rifle": 2}

    # Heavy bulk shot on same item adds heavy_bulk once and keeps scans_rated at 1 unique item.
    plugin.handle_event(
        RatingSubmittedEvent(
            session_id="s1",
            item_token="itm_1",
            qc_task="FS_surface_workflow",
            final_qc="FAIL",
            weapon_class="heavy_bulk",
            target_scope="whole_brain_bulk",
        )
    )
    assert plugin.state.scans_rated == 1
    assert plugin.state.shots_by_weapon == {"rifle": 2, "heavy_bulk": 1}

    # Committing a second unique scan via explicit All-Clear navigation increments scans_rated to 2.
    plugin.handle_event(NavigationEvent(session_id="s1", from_item_token="itm_2", to_item_token="itm_3", direction="next", committed=True))
    assert plugin.state.scans_rated == 2


def test_weapon_pref_sync_updates_state_and_hud_top_label(monkeypatch):
    plugin = CortexRangePlugin()
    emitted_pref = {
        "action_type": "update_plugin_pref",
        "action_id": "act_weapon_sync_1",
        "source": "cortex_range",
        "page_token": "itm_1",
        "key": "equipped_weapon_id",
        "value": "sniper",
    }
    fake_renderer = MagicMock(return_value={"plugin_action": emitted_pref, "voice_note_blob": None})
    fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value=fake_renderer))))
    monkeypatch.setattr("gamification.plugins.cortex_range._import_streamlit", lambda st_module=None: fake_st)

    side_ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", pipeline="fsqc")
    eff = plugin.render_slot(side_ctx, container=MagicMock())
    assert len(eff.actions) == 1
    assert isinstance(eff.actions[0], UpdatePluginPrefAction)
    assert plugin.state.equipped_weapon_id == "sniper"

    hud_ui = MagicMock()
    hud_ctx = RenderContext(slot=SlotId.HUD_TOP, session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", pipeline="fsqc")
    plugin.render_slot(hud_ctx, container=hud_ui)
    hud_markdown = hud_ui.markdown.call_args.args[0]
    assert "Optical Sniper Rifle" in hud_markdown

    # Heavy weapon selection also updates heavy_weapon_id cleanly.
    plugin._apply_local_pref_update(
        UpdatePluginPrefAction(action_id="act_w_f35", source="cortex_range", page_token="itm_1", key="equipped_weapon_id", value="f35")
    )
    assert plugin.state.equipped_weapon_id == "f35"
    assert plugin.state.heavy_weapon_id == "f35"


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


# ---------- 8. Node.js ESM Syntax, 3D Math & Runtime Verification ----------


def _run_node_esm(script: str) -> str:
    """Execute an ES module verification script under Node.js and return stdout."""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"Node check failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    return proc.stdout


def _node_dom_harness_prelude() -> str:
    """Shared lightweight Node.js DOM + 2D canvas harness for mounting CORTEX_RANGE_JS."""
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

function makeEl(tag = "div", { webgl = false } = {}) {
  const attrs = new Map();
  const listeners = new Map();
  const children = [];
  const gradStub = { addColorStop() {} };
  const drawnTexts = [];
  const fillAlphas = [];
  const ctx2d = new Proxy({
    globalAlpha: 1.0,
    drawnTexts,
    fillAlphas,
    fillText(t) { drawnTexts.push(String(t)); },
    fill() { fillAlphas.push(ctx2d.globalAlpha); },
    save() {},
    restore() { ctx2d.globalAlpha = 1.0; },
    measureText: (t) => ({ width: String(t || "").length * 6 }),
    createRadialGradient: () => gradStub,
    createLinearGradient: () => gradStub,
  }, { get(t, p) { return p in t ? t[p] : () => {}; } });
  const el = {
    tagName: tag.toUpperCase(),
    hidden: false,
    disabled: false,
    value: "all",
    title: "",
    width: 420,
    height: 375,
    clientWidth: 420,
    clientHeight: 375,
    textContent: "",
    innerHTML: "",
    className: "",
    isConnected: true,
    children,
    classList: makeClassList(),
    style: { setProperty() {} },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    appendChild(child) { children.push(child); return child; },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { listeners.get(type)?.delete(fn); },
    dispatch(type, ev = {}) { for (const fn of listeners.get(type) || []) fn(ev); },
    getBoundingClientRect: () => ({ left: 0, top: 0, width: el.clientWidth, height: el.clientHeight }),
    getContext: (kind) => (kind === "2d" ? ctx2d : (webgl && kind === "webgl2" ? null : null)),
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

function setupDomEnv() {
  const winListeners = new Map();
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
  globalThis.document = { createElement: (tag) => makeEl(tag) };

  const els = new Map();
  for (const name of [
    "shell", "stage", "gl-canvas", "fb-canvas", "hud-canvas", "status-pill", "status-text",
    "coins-pill", "calib-pill", "streak-pill", "mute-btn", "cam-group", "hemi-group",
    "lobe-group", "lobe-select", "mode-tag", "atlas-btn", "xray-btn", "rifle-btn", "scope-btn",
    "engine-badge", "sentinel-banner", "mic-toast", "stage-hint", "weapon-row",
    "heavy-row", "chips", "dwell-fill", "dwell-label", "ptt-btn", "undo-btn", "confirm-btn"
  ]) {
    els.set(name, makeEl(name.includes("canvas") ? "canvas" : "div"));
  }

  const parentElement = makeEl("div");
  parentElement.querySelector = (sel) => {
    const m = sel.match(/data-el="([^"]+)"/);
    return m ? els.get(m[1]) || null : null;
  };
  parentElement.querySelectorAll = () => [];
  return { winListeners, els, parentElement };
}
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_embedded_js_passes_node_esm_syntax_and_exports_default():
    script = (
        f"const src = {json.dumps(CORTEX_RANGE_JS)};\n"
        'const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");\n'
        "const mod = await import(url);\n"
        'if (typeof mod.default !== "function") throw new Error("Missing default export function");\n'
        'if (typeof mod.createWalkieTalkieRecorder !== "function") throw new Error("Missing Walkie-Talkie helper export");\n'
        'if (typeof mod.buildHemisphereGeometry !== "function") throw new Error("Missing buildHemisphereGeometry export");\n'
        'if (typeof mod.buildEllipsoidGeometry !== "function") throw new Error("Missing buildEllipsoidGeometry export");\n'
        'if (typeof mod.computeShatterEnvelope !== "function") throw new Error("Missing computeShatterEnvelope export");\n'
        'console.log("ESM_OK");\n'
    )
    assert "ESM_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_webgl2_geometry_has_outward_ccw_winding_and_normals_in_node(fsqc_schema):
    targets = build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"])
    rendered_targets = build_renderer_targets(targets, "surface_68")
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
const targets = {json.dumps(rendered_targets)};

function checkOutwardMesh(geom, label) {{
  const v = geom.vertices;
  const idx = geom.indices;
  const [cx, cy, cz] = geom.center;
  const stride = 16;
  const nVerts = v.length / stride;
  assert.equal(Number.isInteger(nVerts), true, `${{label}} vertex stride must be 16`);

  let posVertDots = 0;
  let sumVertDot = 0;
  for (let i = 0; i < nVerts; i += 1) {{
    const o = i * stride;
    const dx = v[o] - cx, dy = v[o + 1] - cy, dz = v[o + 2] - cz;
    const dLen = Math.hypot(dx, dy, dz) || 1;
    const dot = (dx * v[o + 3] + dy * v[o + 4] + dz * v[o + 5]) / dLen;
    if (dot > 0) posVertDots += 1;
    sumVertDot += dot;
  }}
  assert.ok(posVertDots / nVerts > 0.96, `${{label}} outward vertex normal ratio too low: ${{posVertDots / nVerts}}`);
  assert.ok(sumVertDot / nVerts > 0.72, `${{label}} mean outward normal dot too low: ${{sumVertDot / nVerts}}`);

  let posFaceDots = 0;
  let nonDegenerate = 0;
  for (let t = 0; t < idx.length; t += 3) {{
    const oa = idx[t] * stride, ob = idx[t + 1] * stride, oc = idx[t + 2] * stride;
    const abx = v[ob] - v[oa], aby = v[ob + 1] - v[oa + 1], abz = v[ob + 2] - v[oa + 2];
    const acx = v[oc] - v[oa], acy = v[oc + 1] - v[oa + 1], acz = v[oc + 2] - v[oa + 2];
    const nx = aby * acz - abz * acy;
    const ny = abz * acx - abx * acz;
    const nz = abx * acy - aby * acx;
    const nLen = Math.hypot(nx, ny, nz);
    if (nLen < 1e-8) continue;
    nonDegenerate += 1;
    const mx = (v[oa] + v[ob] + v[oc]) / 3 - cx;
    const my = (v[oa + 1] + v[ob + 1] + v[oc + 1]) / 3 - cy;
    const mz = (v[oa + 2] + v[ob + 2] + v[oc + 2]) / 3 - cz;
    if (mx * nx + my * ny + mz * nz > 0) posFaceDots += 1;
  }}
  assert.ok(posFaceDots / nonDegenerate > 0.96, `${{label}} outward CCW face winding ratio too low: ${{posFaceDots / nonDegenerate}}`);
}}

checkOutwardMesh(mod.buildHemisphereGeometry(-1, targets, "surface_68", 24, 32), "LH");
checkOutwardMesh(mod.buildHemisphereGeometry(1, targets, "surface_68", 24, 32), "RH");
for (const shape of ["oval", "arch", "seahorse", "stem", "cerebellum"]) {{
  checkOutwardMesh(mod.buildEllipsoidGeometry([0.2, -0.1, 0.0], [0.15, 0.14, 0.22], shape, "#38bdf8", 0, 1), shape);
}}
console.log("WINDING_OK");
"""
    assert "WINDING_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_surface_68_lateral_picking_never_selects_medial_wall_in_node(fsqc_schema):
    targets = build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"])
    payload = build_renderer_payload(
        page_token="itm_pick_1",
        slot_token="slot_pick_1",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=targets,
        policy="standard",
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}
const {{ els, parentElement }} = setupDomEnv();
const emitted = [];
const cleanup = mod.default({{
  data: {json.dumps(payload)},
  parentElement,
  setTriggerValue: (name, value) => emitted.push({{ name, value }}),
}});

const stage = els.get("stage");
// Simulate pointer click directly on lateral cortical center (width=420, height=375).
stage.dispatch("pointerdown", {{ button: 0, clientX: 210, clientY: 190, pointerId: 1 }});
stage.dispatch("pointerup", {{ button: 0, clientX: 210, clientY: 190, pointerId: 1 }});

const flagEvent = emitted.find((e) => e.value && e.value.action_type === "flag_region");
assert.ok(flagEvent, "Expected lateral surface click to emit flag_region");
const targetMeta = {json.dumps(payload["targets"])}.find((t) => t.target_id === flagEvent.value.target_id);
assert.ok(targetMeta, "Matched target metadata must exist");
assert.notEqual(targetMeta.wall, "medial", `Lateral click must never hit back-wall medial parcel, got ${{targetMeta.target_id}}`);

parentElement.isConnected = false;
cleanup();
console.log("PICK_LATERAL_OK");
"""
    assert "PICK_LATERAL_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_aspect_adaptive_camera_frames_brain_and_drones_at_35_and_50_pct_in_node(fsqc_schema):
    drone_targets = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    rendered_drones = build_renderer_targets(drone_targets, "preproc_drones")
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
const drones = {json.dumps(rendered_drones)};
const cam = {{ yaw: -1.35, pitch: 0.10, zoom: 1.0, panX: 0, panY: 0 }};

for (const [w, h] of [[340, 375], [540, 375]]) {{
  // Dual-hemisphere brain extremes in surface_68 must stay strictly within viewport bounds.
  const brainMats = mod.buildCameraMatrices(cam, w, h, "surface_68");
  for (const pt of [[-0.82, 0, 0], [0.82, 0, 0], [0, 0.84, 0], [0, -0.78, 0], [0, 0, 1.18], [0, 0, -1.18]]) {{
    const pr = mod.projectPoint3D(pt, brainMats, w, h);
    assert.ok(pr.sx >= 10 && pr.sx <= w - 10, `Brain clipped X at ${{w}}x${{h}}: ${{pr.sx}}`);
    assert.ok(pr.sy >= 10 && pr.sy <= h - 10, `Brain clipped Y at ${{w}}x${{h}}: ${{pr.sy}}`);
  }}
  // All 6 orbiting preproc_drones across full orbit must stay strictly within viewport bounds.
  const droneMats = mod.buildCameraMatrices(cam, w, h, "preproc_drones");
  for (const d of drones) {{
    for (let k = 0; k < 8; k += 1) {{
      const ang = (k / 8) * Math.PI * 2;
      const pos3 = [Math.cos(ang) * d.orbit_r, d.orbit_y, Math.sin(ang) * d.orbit_r];
      const pr = mod.projectPoint3D(pos3, droneMats, w, h);
      assert.ok(pr.sx >= 8 && pr.sx <= w - 8, `Drone ${{d.target_id}} clipped X at ${{w}}x${{h}}: ${{pr.sx}}`);
      assert.ok(pr.sy >= 8 && pr.sy <= h - 8, `Drone ${{d.target_id}} clipped Y at ${{w}}x${{h}}: ${{pr.sy}}`);
    }}
  }}
}}
console.log("FRAMING_OK");
"""
    assert "FRAMING_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_heavy_shatter_envelope_peaks_and_reassembles_to_zero_in_node():
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);

assert.equal(mod.computeShatterEnvelope(0.0), 0.0);
const peak = mod.computeShatterEnvelope(0.45);
assert.ok(peak > 0.95 && peak <= 1.0, `Expected peak near 1.0 at 0.45s, got ${{peak}}`);
const midReturn = mod.computeShatterEnvelope(0.80);
assert.ok(midReturn > 0.05 && midReturn < peak, `Expected magnetic return at 0.80s, got ${{midReturn}}`);
assert.equal(mod.computeShatterEnvelope(1.12), 0.0);
assert.equal(mod.computeShatterEnvelope(2.0), 0.0);
console.log("SHATTER_OK");
"""
    assert "SHATTER_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_embedded_js_mounts_fallback_2d_and_hides_preproc_brain_controls(fsqc_schema):
    targets = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    payload = build_renderer_payload(
        page_token="itm_node_fb",
        slot_token="slot_node_fb",
        qc_task="FS_preproc_workflow",
        pipeline="fsqc",
        targets=targets,
        policy="standard",
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}
const {{ els, parentElement }} = setupDomEnv();
const cleanup = mod.default({{
  data: {json.dumps(payload)},
  parentElement,
  setTriggerValue: () => {{}},
}});

assert.equal(els.get("engine-badge").textContent, "Canvas 2D PBR");
assert.equal(els.get("cam-group").hidden, true);
assert.equal(els.get("hemi-group").hidden, true);
assert.equal(els.get("lobe-group").hidden, true);
assert.equal(els.get("mode-tag").hidden, false);

const weaponNames = els.get("weapon-row").children.map((b) => b.querySelector(".cr-weapon-name").textContent);
assert.deepEqual(weaponNames, ["Pistol", "M15/AK", "Sniper", "Heavy"]);
const heavyNames = els.get("heavy-row").children.map((b) => b.textContent);
assert.deepEqual(heavyNames, ["Bazooka", "Tank", "Torpedo", "F-35"]);

parentElement.isConnected = false;
cleanup();
console.log("FALLBACK_MOUNT_OK");
"""
    assert "FALLBACK_MOUNT_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_embedded_js_weapon_switch_syncs_pref_and_heavy_fire_emits_bulk_action(fsqc_schema):
    targets = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    payload = build_renderer_payload(
        page_token="itm_node_1",
        slot_token="slot_node_1",
        qc_task="FS_preproc_workflow",
        pipeline="fsqc",
        targets=targets,
        policy="non_violent",
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}
const {{ winListeners, parentElement }} = setupDomEnv();
const emitted = [];
const cleanup = mod.default({{
  data: {json.dumps(payload)},
  parentElement,
  setTriggerValue: (name, value) => emitted.push({{ name, value }}),
}});

for (const fn of winListeners.get("qcstudio:input") || []) {{
  fn({{ detail: {{ action: "fps_cycle_heavy", phase: "keydown" }} }});
  fn({{ detail: {{ action: "fps_fire", phase: "keydown" }} }});
}}

assert.equal(emitted.length, 2);
assert.equal(emitted[0].value.action_type, "update_plugin_pref");
assert.equal(emitted[0].value.key, "equipped_weapon_id");
assert.equal(emitted[0].value.value, "bazooka");
assert.equal(emitted[1].name, "plugin_action");
assert.equal(emitted[1].value.action_type, "set_bulk_facets");
assert.equal(emitted[1].value.weapon_class, "heavy_bulk");
assert.equal(emitted[1].value.target_scope, "whole_brain_bulk");
assert.equal(emitted[1].value.rating, "FAIL");

parentElement.isConnected = false;
cleanup();
console.log("HEAVY_EMIT_OK");
"""
    assert "HEAVY_EMIT_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_embedded_js_walkie_talkie_shows_inline_mic_blocked_status(fsqc_schema):
    targets = build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"])
    payload = build_renderer_payload(
        page_token="itm_mic_1",
        slot_token="slot_mic_1",
        qc_task="FS_preproc_workflow",
        pipeline="fsqc",
        targets=targets,
        policy="standard",
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}
const {{ els, parentElement }} = setupDomEnv();
const cleanup = mod.default({{
  data: {json.dumps(payload)},
  parentElement,
  setTriggerValue: () => {{}},
}});

// Trigger PTT click via shell click event with no browser microphone API available.
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-act]" ? {{ getAttribute: () => "toggle-ptt" }} : null) }},
}});
await new Promise((r) => setTimeout(r, 20));

const toast = els.get("mic-toast");
assert.equal(toast.hidden, false);
assert.ok(toast.textContent.includes("Mic blocked"), `Expected inline mic blocked message, got: ${{toast.textContent}}`);

parentElement.isConnected = false;
cleanup();
console.log("MIC_TOAST_OK");
"""
    assert "MIC_TOAST_OK" in _run_node_esm(script)


# ---------- 9. Loop 2 Realism, Aim-Angle, CSS [hidden], Shared Foley & Smoke Tests ----------


def test_css_enforces_hidden_override_toolbar_wrap_and_narrow_badge_hide():
    assert ".cr-shell [hidden]" in CORTEX_RANGE_CSS
    assert "display: none !important;" in CORTEX_RANGE_CSS
    assert "flex-wrap: wrap;" in CORTEX_RANGE_CSS
    assert "@container crshell (max-width: 360px)" in CORTEX_RANGE_CSS
    assert ".cr-engine-badge" in CORTEX_RANGE_CSS


def test_frag_shader_contains_voronoi_parcel_centers_and_per_fragment_gyral_normals():
    assert "uniform vec3 uParcelCenters[34];" in FRAG_SHADER_SRC
    assert "uniform mat3 uNormalMat;" in FRAG_SHADER_SRC
    assert "corticalFoldField(vLocalPos)" in FRAG_SHADER_SRC
    assert "smoothstep(0.002, 0.010 + borderAA * 1.25, borderGap)" in FRAG_SHADER_SRC
    assert "vec3(0.95, 0.78, 0.72)" in FRAG_SHADER_SRC
    assert "vec3(0.46, 0.22, 0.24)" in FRAG_SHADER_SRC
    assert "out vec3 vLocalPos;" in VERT_SHADER_SRC


def test_shared_audio_foley_js_imported_cleanly_and_exports_both_factories():
    assert "function createFoleySynth(" in SHARED_AUDIO_FOLEY_JS
    assert "function createFoleyEngine(" in SHARED_AUDIO_FOLEY_JS
    assert "createFoleySynth" in CORTEX_RANGE_JS
    assert "createFoleyEngine" in CORTEX_RANGE_JS


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_positive_aim_yaw_points_weapon_barrel_up_left_into_view_in_node():
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);

const width = 420;
const height = 375;
const pose = mod.computeWeaponAimPose(width, height, width * 0.5, height * 0.5, 0, 0, true, 0);
assert.ok(pose.aimYaw > 0.35, `aimYaw must be positive so -X rotates up-left, got ${{pose.aimYaw}}`);
assert.ok(pose.baseX > width * 0.80 && pose.baseX < width * 0.90, `Unexpected baseX: ${{pose.baseX}}`);
assert.ok(pose.baseY > height * 0.85 && pose.baseY < height * 0.95, `Unexpected baseY: ${{pose.baseY}}`);

for (const tip of [[-98, -10], [-194, -5], [-224, -6], [-186, -9], [-216, -4], [-172, -7], [-80, -58]]) {{
  const [mx, my] = mod.transformWeaponLocalPoint(tip, pose);
  assert.ok(mx < pose.baseX, `Barrel tip ${{tip}} must point LEFT of anchor (mx=${{mx}}, baseX=${{pose.baseX}})`);
  assert.ok(my < pose.baseY, `Barrel tip ${{tip}} must point UP (negative Y) toward crosshair (my=${{my}}, baseY=${{pose.baseY}})`);
  assert.ok(my > 0 && my < height, `Barrel tip ${{tip}} must stay visible inside canvas (my=${{my}})`);
}}
console.log("AIM_YAW_OK");
"""
    assert "AIM_YAW_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_voronoi_parcel_table_matches_picking_and_hides_lobe_in_volume_21_in_node(fsqc_schema):
    surf_targets = build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"])
    vol_targets = build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"])
    surf_payload = build_renderer_payload(
        page_token="itm_vor_1",
        slot_token="slot_vor_1",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=surf_targets,
        panel_ratio=0.35,
        dwell_required_sec=0.0,
    )
    vol_payload = build_renderer_payload(
        page_token="itm_vol_1",
        slot_token="slot_vol_1",
        qc_task="FS_volume_workflow",
        pipeline="fsqc",
        targets=vol_targets,
        panel_ratio=0.35,
        dwell_required_sec=0.0,
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}
const {{ els, parentElement }} = setupDomEnv();
els.get("stage").clientWidth = 340;
els.get("shell").clientWidth = 340;

const surfPayload = {json.dumps(surf_payload)};
const table = mod.buildParcelVoronoiTable(surfPayload.targets, "surface_68");
assert.equal(table.count, 34, "Expected exactly 34 bilateral DK Voronoi centroids");
const lhTemp = mod.evaluateCorticalVoronoi([-0.74, -0.08, 0.08], 0.0, table);
const rhTemp = mod.evaluateCorticalVoronoi([0.74, -0.08, 0.08], 0.0, table);
assert.equal(surfPayload.targets[lhTemp.targetIdx].target_id, "L supr temp");
assert.equal(surfPayload.targets[rhTemp.targetIdx].target_id, "R supr temp");

const cleanup = mod.default({{ data: surfPayload, parentElement, setTriggerValue: () => {{}} }});
assert.equal(els.get("lobe-group").hidden, false);
assert.equal(els.get("confirm-btn").textContent, "✅ CONFIRM CLEAR ↵");
assert.equal(els.get("shell").classList.contains("is-compact"), true);

mod.default({{ data: {json.dumps(vol_payload)}, parentElement, setTriggerValue: () => {{}} }});
assert.equal(els.get("lobe-group").hidden, true, "Lobe selector must be hidden in volume_21");
assert.equal(els.get("xray-btn").hidden, false);

parentElement.isConnected = false;
cleanup();
console.log("VORONOI_AND_COMPACT_OK");
"""
    assert "VORONOI_AND_COMPACT_OK" in _run_node_esm(script)


def _build_all_mode_payloads(fsqc_schema: dict) -> list[dict]:
    """Build representative renderer payloads across all 5 workflow staging modes."""
    return [
        build_renderer_payload(
            page_token="itm_s",
            slot_token="s",
            qc_task="FS_surface_workflow",
            pipeline="fsqc",
            targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
            policy="standard",
        ),
        build_renderer_payload(
            page_token="itm_v",
            slot_token="v",
            qc_task="FS_volume_workflow",
            pipeline="fsqc",
            targets=build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"]),
            policy="standard",
        ),
        build_renderer_payload(
            page_token="itm_p",
            slot_token="p",
            qc_task="FS_preproc_workflow",
            pipeline="fsqc",
            targets=build_targets_for_task("FS_preproc_workflow", fsqc_schema["FS_preproc_workflow"]["rating"]),
            policy="non_violent",
        ),
        build_renderer_payload(
            page_token="itm_c",
            slot_token="c",
            qc_task="anat_wf_qc",
            pipeline="fmriprep",
            targets=build_targets_for_task("anat_wf_qc", None),
            policy="standard",
        ),
        build_renderer_payload(
            page_token="itm_g",
            slot_token="g",
            qc_task="custom_qc",
            pipeline="custom",
            targets=build_targets_for_task("custom_qc", {"type": "multi", "scale": ["PASS", "FAIL"], "facets": ["Coreg", "Mask", "Signal"]}),
            policy="non_violent",
        ),
    ]


def _node_fake_webgl2_prelude() -> str:
    """Shared lightweight WebGL2 context stub capturing uniforms and draw counts in Node."""
    return """
function makeFakeWebGL2() {
  const uniformCalls = new Map();
  let drawCalls = 0;
  const fakeGl = {
    VERTEX_SHADER: 1, FRAGMENT_SHADER: 2, COMPILE_STATUS: 3, LINK_STATUS: 4,
    ARRAY_BUFFER: 5, ELEMENT_ARRAY_BUFFER: 6, STATIC_DRAW: 7, FLOAT: 8,
    COLOR_BUFFER_BIT: 16, DEPTH_BUFFER_BIT: 32, DEPTH_TEST: 64, CULL_FACE: 128,
    BACK: 256, CCW: 512, BLEND: 1024, SRC_ALPHA: 2048, ONE_MINUS_SRC_ALPHA: 4096,
    TRIANGLES: 4, UNSIGNED_SHORT: 5123,
    createShader: () => ({}),
    shaderSource: () => {},
    compileShader: () => {},
    getShaderParameter: () => true,
    deleteShader: () => {},
    createProgram: () => ({}),
    attachShader: () => {},
    linkProgram: () => {},
    getProgramParameter: () => true,
    deleteProgram: () => {},
    getUniformLocation: (_p, name) => name,
    createVertexArray: () => ({}),
    bindVertexArray: () => {},
    deleteVertexArray: () => {},
    createBuffer: () => ({}),
    bindBuffer: () => {},
    bufferData: () => {},
    deleteBuffer: () => {},
    enableVertexAttribArray: () => {},
    vertexAttribPointer: () => {},
    isContextLost: () => false,
    viewport: () => {},
    clearColor: () => {},
    clear: () => {},
    enable: () => {},
    cullFace: () => {},
    frontFace: () => {},
    blendFunc: () => {},
    useProgram: () => {},
    depthMask: () => {},
    uniformMatrix4fv: (loc, _t, v) => uniformCalls.set(loc, v.length),
    uniformMatrix3fv: (loc, _t, v) => uniformCalls.set(loc, v.length),
    uniform1f: (loc, v) => uniformCalls.set(loc, v),
    uniform1i: (loc, v) => uniformCalls.set(loc, v),
    uniform3fv: (loc, v) => uniformCalls.set(loc, v.length),
    uniform4fv: (loc, v) => uniformCalls.set(loc, v.length),
    drawElements: () => { drawCalls += 1; },
    getExtension: () => ({ loseContext() {} }),
  };
  return { fakeGl, uniformCalls, getDrawCalls: () => drawCalls };
}
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_node_render_frame_smoke_across_workflow_modes(fsqc_schema):
    mode_payloads = _build_all_mode_payloads(fsqc_schema)
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

let queuedRaf = null;
const {{ parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

const foley = mod.createFoleyEngine(false);
for (const cue of ["pistol", "rifle", "sniper", "bazooka", "tank", "torpedo", "f35", "scope", "walkieStart", "walkieStop", "allClear", "sentinelPass", "sentinelMiss"]) {{
  foley.play(cue, false);
  foley.play(cue, true);
}}
foley.destroy();

const bust = mod.buildCerebellumBrainstemParts();
assert.ok(bust.lhPart.indices.length > 0 && bust.rhPart.indices.length > 0 && bust.midPart.indices.length > 0);

let frameCount = 0;
let cleanup = null;
for (const payload of {json.dumps(mode_payloads)}) {{
  cleanup = mod.default({{ data: payload, parentElement, setTriggerValue: () => {{}} }});
  if (typeof queuedRaf === "function") {{
    const cb = queuedRaf;
    queuedRaf = null;
    cb(performance.now() + 32);
    frameCount += 1;
  }}
}}
assert.equal(frameCount, 5);
parentElement.isConnected = false;
if (cleanup) cleanup();
console.log("SMOKE_MODES_OK");
"""
    assert "SMOKE_MODES_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_node_render_frame_smoke_across_weapons_and_shatter(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_weap_smoke",
        slot_token="s_weap",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
        policy="standard",
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

let queuedRaf = null;
const {{ winListeners, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

let frameCount = 0;
let cleanup = null;
for (const weaponId of ["pistol", "rifle", "sniper", "bazooka", "tank", "torpedo", "f35"]) {{
  cleanup = mod.default({{
    data: {{ ...{json.dumps(surf_payload)}, equipped_weapon_id: weaponId, rifle_variant: weaponId === "rifle" ? "ak47" : "m15" }},
    parentElement,
    setTriggerValue: () => {{}},
  }});
  for (const fn of winListeners.get("qcstudio:input") || []) {{
    if (weaponId === "sniper") fn({{ detail: {{ action: "fps_scope_fire", phase: "keydown" }} }});
    if (weaponId === "f35") fn({{ detail: {{ action: "fps_fire", phase: "keydown" }} }});
  }}
  for (let step = 0; step < 2; step += 1) {{
    if (typeof queuedRaf === "function") {{
      const cb = queuedRaf;
      queuedRaf = null;
      cb(performance.now() + 32 * (step + 1));
      frameCount += 1;
    }}
  }}
}}
assert.ok(frameCount >= 7, `Expected renderFrame across all 7 weapons & shatter, ran ${{frameCount}}`);
parentElement.isConnected = false;
if (cleanup) cleanup();
console.log("SMOKE_WEAPONS_OK");
"""
    assert "SMOKE_WEAPONS_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_webgl2_renderer_uploads_voronoi_uniforms_and_draws_cerebellum_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_gl_1",
        slot_token="slot_gl_1",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
        policy="standard",
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}
{_node_fake_webgl2_prelude()}

let queuedRaf = null;
const {{ els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

const {{ fakeGl, uniformCalls, getDrawCalls }} = makeFakeWebGL2();
els.get("gl-canvas").getContext = (kind) => (kind === "webgl2" ? fakeGl : null);
const cleanup = mod.default({{ data: {json.dumps(surf_payload)}, parentElement, setTriggerValue: () => {{}} }});
assert.equal(els.get("engine-badge").textContent, "WebGL2 PBR");
assert.equal(typeof queuedRaf, "function");
queuedRaf(performance.now() + 16);

assert.equal(uniformCalls.get("uParcelCount"), 34);
assert.equal(uniformCalls.get("uParcelCenters"), 34 * 3);
assert.equal(uniformCalls.get("uParcelMeta"), 34 * 4);
assert.equal(uniformCalls.get("uParcelStates"), 72);
assert.equal(uniformCalls.get("uNormalMat"), 9);
assert.equal(uniformCalls.get("uUseVoronoi"), 1.0);
assert.equal(uniformCalls.get("uAtlasTint"), 0.38);
// 2 cerebral hemispheres + 2 cerebellar lobes + midline vermis/brainstem = 5 drawElements calls!
assert.equal(getDrawCalls(), 5);

parentElement.isConnected = false;
cleanup();
console.log("WEBGL2_CONTRACT_OK");
"""
    assert "WEBGL2_CONTRACT_OK" in _run_node_esm(script)


# ---------- 10. Loop 3 Medial Fillet, Key Lighting, Atlas Vivid Toggle & Keyboard Z Undo ----------


def test_frag_shader_key_light_boost_and_atlas_toggle_markup():
    assert "diff1 * 0.88" in FRAG_SHADER_SRC
    assert "0.70 * (0.18 + curvAO * 0.82)" in FRAG_SHADER_SRC
    assert 'data-el="atlas-btn"' in CORTEX_RANGE_HTML
    assert 'data-act="toggle-atlas"' in CORTEX_RANGE_HTML
    assert ".cr-atlas-btn.is-active" in CORTEX_RANGE_CSS


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_cortical_medial_fillet_smooths_anterior_and_posterior_silhouettes_in_node():
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);

for (const sideSign of [-1, 1]) {{
  for (const syVal of [-0.35, 0.0, 0.35]) {{
    const r = Math.sqrt(1 - syVal * syVal);
    const pts = [];
    for (let i = 0; i < 72; i += 1) {{
      const th = (i / 72) * Math.PI * 2;
      const d = mod.deformCorticalPoint(r * Math.cos(th), syVal, r * Math.sin(th), sideSign);
      assert.ok(d.pos[0] * sideSign >= 0.032, `Hemisphere crossed midline: ${{d.pos[0]}}`);
      pts.push({{ deg: i * 5, x: d.pos[0], z: d.pos[2] }});
    }}
    let maxPoleTurn = 0;
    for (let i = 0; i < pts.length; i += 1) {{
      const p0 = pts[(i - 1 + pts.length) % pts.length];
      const p1 = pts[i];
      const p2 = pts[(i + 1) % pts.length];
      const inPoleZone = (p1.deg >= 75 && p1.deg <= 125) || (p1.deg >= 235 && p1.deg <= 285);
      if (!inPoleZone) continue;
      const v1x = p1.x - p0.x, v1z = p1.z - p0.z;
      const v2x = p2.x - p1.x, v2z = p2.z - p1.z;
      const denom = (Math.hypot(v1x, v1z) || 1) * (Math.hypot(v2x, v2z) || 1);
      const turnDeg = Math.acos(Math.min(1, Math.max(-1, (v1x * v2x + v1z * v2z) / denom))) * (180 / Math.PI);
      if (turnDeg > maxPoleTurn) maxPoleTurn = turnDeg;
    }}
    assert.ok(maxPoleTurn < 28.0, `Sharp medial pole corner (${{maxPoleTurn.toFixed(1)}} deg) at side=${{sideSign}}, sy=${{syVal}}`);
  }}
  // Medial mid-wall stays closer to midline than rounded anterior frontal pole.
  const midWall = mod.deformCorticalPoint(-sideSign * 0.92, 0.0, 0.15, sideSign);
  const antPole = mod.deformCorticalPoint(0.0, 0.0, 1.0, sideSign);
  assert.ok(midWall.pos[0] * sideSign < antPole.pos[0] * sideSign - 0.08);
}}
console.log("MEDIAL_FILLET_OK");
"""
    assert "MEDIAL_FILLET_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_atlas_vivid_tint_toggle_switches_u_atlas_tint_and_hides_outside_surface_68_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_at_s",
        slot_token="s",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
    )
    vol_payload = build_renderer_payload(
        page_token="itm_at_v",
        slot_token="v",
        qc_task="FS_volume_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_volume_workflow", fsqc_schema["FS_volume_workflow"]["rating"]),
    )
    preproc_payload = build_renderer_payload(
        page_token="itm_at_p",
        slot_token="p",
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
{_node_fake_webgl2_prelude()}

let queuedRaf = null;
const {{ els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

const {{ fakeGl, uniformCalls }} = makeFakeWebGL2();
els.get("gl-canvas").getContext = (kind) => (kind === "webgl2" ? fakeGl : null);

const cleanup = mod.default({{ data: {json.dumps(surf_payload)}, parentElement, setTriggerValue: () => {{}} }});
const atlasBtn = els.get("atlas-btn");
assert.equal(atlasBtn.hidden, false);
assert.equal(atlasBtn.classList.contains("is-active"), false);
queuedRaf(performance.now() + 16);
assert.equal(uniformCalls.get("uAtlasTint"), 0.38);

// Toggle Atlas pill ON -> live switch to vivid FreeSurfer DK colors (0.78).
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-act]" ? {{ getAttribute: () => "toggle-atlas" }} : null) }},
}});
assert.equal(atlasBtn.classList.contains("is-active"), true);
assert.equal(atlasBtn.getAttribute("aria-pressed"), "true");
queuedRaf(performance.now() + 32);
assert.equal(uniformCalls.get("uAtlasTint"), 0.78);

// Hidden in volume_21 and preproc_drones.
mod.default({{ data: {json.dumps(vol_payload)}, parentElement, setTriggerValue: () => {{}} }});
assert.equal(atlasBtn.hidden, true);
mod.default({{ data: {json.dumps(preproc_payload)}, parentElement, setTriggerValue: () => {{}} }});
assert.equal(atlasBtn.hidden, true);

parentElement.isConnected = false;
cleanup();
console.log("ATLAS_TOGGLE_WEBGL_OK");
"""
    assert "ATLAS_TOGGLE_WEBGL_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_atlas_vivid_tint_toggle_updates_canvas_2d_fallback_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_at_2d",
        slot_token="s2d",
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

let queuedRaf = null;
const {{ els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

const cleanup = mod.default({{ data: {json.dumps(surf_payload)}, parentElement, setTriggerValue: () => {{}} }});
const fbCtx = els.get("fb-canvas").getContext("2d");
queuedRaf(performance.now() + 16);
assert.ok(fbCtx.fillAlphas.includes(0.38), "Default Canvas 2D fallback should tint parcels at 0.38");

fbCtx.fillAlphas.length = 0;
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-act]" ? {{ getAttribute: () => "toggle-atlas" }} : null) }},
}});
queuedRaf(performance.now() + 32);
assert.ok(fbCtx.fillAlphas.includes(0.82), "Vivid Atlas Canvas 2D fallback should tint parcels at 0.82");

parentElement.isConnected = false;
cleanup();
console.log("ATLAS_TOGGLE_2D_OK");
"""
    assert "ATLAS_TOGGLE_2D_OK" in _run_node_esm(script)


def test_build_undo_last_shot_action_pops_active_task_and_falls_back_to_current_ratings():
    plugin = CortexRangePlugin()
    plugin.handle_event(SessionStartedEvent(session_id="s1", rater_id="r1", pipeline="fsqc", qc_tasks=("FS_surface_workflow", "FS_volume_workflow")))
    plugin.handle_event(
        RegionFlaggedEvent(
            session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", target_id="L temp pole", rating="FAIL", weapon_class="rifle"
        )
    )
    plugin.handle_event(
        RegionFlaggedEvent(
            session_id="s1", item_token="itm_1", qc_task="FS_volume_workflow", target_id="L hippocamp", rating="FAIL", weapon_class="sniper"
        )
    )
    plugin.handle_event(
        RegionFlaggedEvent(
            session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", target_id="R precuneus", rating="UNCERTAIN", weapon_class="pistol"
        )
    )

    # Pops only the active task's latest shot and leaves other task history intact.
    act1 = plugin.build_undo_last_shot_action(plugin.state, qc_task="FS_surface_workflow", page_token="itm_1")
    assert isinstance(act1, FlagRegionAction)
    assert act1.target_id == "R precuneus"
    assert act1.undo is True
    assert act1.rating is None

    # Subsequent RegionFlaggedEvent(rating=None) echo for R precuneus must NOT double-pop L temp pole.
    plugin.handle_event(RegionFlaggedEvent(session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", target_id="R precuneus", rating=None))
    act2 = plugin.build_undo_last_shot_action(plugin.state, qc_task="FS_surface_workflow", page_token="itm_1")
    assert isinstance(act2, FlagRegionAction)
    assert act2.target_id == "L temp pole"
    assert len(plugin.state.shot_history) == 1
    assert plugin.state.shot_history[0].qc_task == "FS_volume_workflow"

    # When task shot history is empty, falls back cleanly to current_ratings most recently flagged target.
    fallback = plugin.build_undo_last_shot_action(
        plugin.state,
        qc_task="FS_surface_workflow",
        page_token="itm_1",
        current_ratings={"L temp pole": "PASS", "R supr temp": "FAIL", "L banks sts": "UNCERTAIN"},
    )
    assert isinstance(fallback, FlagRegionAction)
    assert fallback.target_id == "L banks sts"
    assert fallback.undo is True
    assert fallback.rating is None

    # Clean PASS ratings return None.
    assert (
        plugin.build_undo_last_shot_action(plugin.state, qc_task="FS_surface_workflow", page_token="itm_1", current_ratings={"L temp pole": "PASS"})
        is None
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_qcstudio_input_undo_last_action_mirrors_button_without_double_emit_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_undo_z",
        slot_token="slot_undo_z",
        qc_task="FS_surface_workflow",
        pipeline="fsqc",
        targets=build_targets_for_task("FS_surface_workflow", fsqc_schema["FS_surface_workflow"]["rating"]),
        policy="standard",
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
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

const emitted = [];
const cleanup = mod.default({{
  data: {json.dumps(surf_payload)},
  parentElement,
  setTriggerValue: (name, value) => emitted.push({{ name, value }}),
}});
const hudCtx = els.get("hud-canvas").getContext("2d");

// 1. Fire heavy strike -> dispatch Tier-1 qcstudio:input undo_last_action -> visual feedback without duplicate emit!
for (const fn of winListeners.get("qcstudio:input") || []) {{
  fn({{ detail: {{ action: "fps_cycle_heavy", phase: "keydown" }} }});
  fn({{ detail: {{ action: "fps_fire", phase: "keydown" }} }});
}}
const emitCountBeforeKeyUndo = emitted.length;
assert.equal(els.get("status-text").textContent.startsWith("FAIL"), true);

for (const fn of winListeners.get("qcstudio:input") || []) {{
  fn({{ detail: {{ action: "undo_last_action", phase: "keydown" }} }});
}}
assert.equal(emitted.length, emitCountBeforeKeyUndo, "Keyboard Z qcstudio:input must not double-emit plugin_action");
assert.equal(els.get("status-text").textContent, "ALL CLEAR");
queuedRaf(performance.now() + 24);
assert.ok(hudCtx.drawnTexts.some((t) => t.includes("UNDO_LAST_SHOT")), "Expected UNDO_LAST_SHOT HUD feedback");

// 2. Fire again -> click Undo button -> same feedback PLUS emits exactly one undo plugin_action!
hudCtx.drawnTexts.length = 0;
for (const fn of winListeners.get("qcstudio:input") || []) {{
  fn({{ detail: {{ action: "fps_fire", phase: "keydown" }} }});
}}
const emitCountBeforeBtnUndo = emitted.length;
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-act]" ? {{ getAttribute: () => "undo" }} : null) }},
}});
assert.equal(emitted.length, emitCountBeforeBtnUndo + 1);
assert.equal(emitted[emitted.length - 1].value.action_type, "set_bulk_facets");
assert.equal(emitted[emitted.length - 1].value.rating, "PASS");
queuedRaf(performance.now() + 48);
assert.ok(hudCtx.drawnTexts.some((t) => t.includes("UNDO_LAST_SHOT")));

parentElement.isConnected = false;
cleanup();
console.log("UNDO_Z_BRIDGE_OK");
"""
    assert "UNDO_Z_BRIDGE_OK" in _run_node_esm(script)


# ---------- 11. Loop 4 Final Polish: Undo Counter Rollback & Tooltip Refinements ----------


def test_shoot_then_z_undo_restores_scans_rated_to_zero_while_committed_scans_persist():
    plugin = CortexRangePlugin()
    plugin.handle_event(SessionStartedEvent(session_id="s1", rater_id="r1", pipeline="fsqc", qc_tasks=("FS_surface_workflow",)))

    # Two shots on uncommitted itm_1 -> scans_rated == 1; undoing only one keeps scans_rated == 1.
    for tid in ("L temp pole", "R pars tria"):
        plugin.handle_event(
            RegionFlaggedEvent(session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", target_id=tid, rating="FAIL", weapon_class="rifle")
        )
        plugin.handle_event(
            RatingSubmittedEvent(
                session_id="s1",
                item_token="itm_1",
                qc_task="FS_surface_workflow",
                final_qc="Mixed",
                weapon_class="rifle",
                target_scope="region_or_facet",
            )
        )
    assert plugin.state.scans_rated == 1

    plugin.handle_event(RegionFlaggedEvent(session_id="s1", item_token="itm_1", qc_task="FS_surface_workflow", target_id="R pars tria", rating=None))
    assert plugin.state.scans_rated == 1

    # Keyboard Z undo pops final shot on uncommitted itm_1 -> restores scans_rated == 0.
    undo_last = plugin.build_undo_last_shot_action(plugin.state, qc_task="FS_surface_workflow", page_token="itm_1")
    assert isinstance(undo_last, FlagRegionAction) and undo_last.target_id == "L temp pole"
    assert plugin.state.scans_rated == 0
    assert plugin.state.rated_item_tokens == []

    # Single-core Pistol -> Rifle -> single Keyboard Z undo also restores scans_rated == 0.
    plugin.handle_event(
        RatingSubmittedEvent(
            session_id="s1", item_token="itm_sc", qc_task="sdc_wf_qc", final_qc="UNCERTAIN", weapon_class="pistol", target_scope="single_task"
        )
    )
    plugin.handle_event(
        RatingSubmittedEvent(
            session_id="s1", item_token="itm_sc", qc_task="sdc_wf_qc", final_qc="FAIL", weapon_class="rifle", target_scope="single_task"
        )
    )
    assert plugin.state.scans_rated == 1
    plugin.build_undo_last_shot_action(plugin.state, qc_task="sdc_wf_qc", page_token="itm_sc")
    assert plugin.state.scans_rated == 0
    assert plugin.state.shot_history == []

    # Once committed via NavigationEvent(committed=True), scans_rated persists permanently.
    plugin.handle_event(NavigationEvent(session_id="s1", from_item_token="itm_2", to_item_token="itm_3", direction="next", committed=True))
    plugin.handle_event(RegionFlaggedEvent(session_id="s1", item_token="itm_2", qc_task="FS_surface_workflow", target_id="L temp pole", rating=None))
    assert plugin.state.scans_rated == 1
    assert "itm_2" in plugin.state.committed_item_tokens


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_hover_tooltip_clears_on_camera_preset_and_pointerleave_in_node(fsqc_schema):
    surf_payload = build_renderer_payload(
        page_token="itm_hover_clr",
        slot_token="slot_hover_clr",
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

let queuedRaf = null;
const {{ els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

const cleanup = mod.default({{ data: {json.dumps(surf_payload)}, parentElement, setTriggerValue: () => {{}} }});
const stage = els.get("stage");
const hudCtx = els.get("hud-canvas").getContext("2d");

stage.dispatch("pointermove", {{ clientX: 210, clientY: 190 }});
hudCtx.drawnTexts.length = 0;
queuedRaf(performance.now() + 16);
assert.ok(hudCtx.drawnTexts.some((t) => t.includes(" — ")), "Expected anatomical hover tooltip before preset switch");

// Clicking Inf camera preset clears lingering hover callout.
parentElement.dispatch("click", {{
  target: {{ closest: (sel) => (sel === "[data-cam]" ? {{ getAttribute: () => "inferior" }} : null) }},
}});
hudCtx.drawnTexts.length = 0;
queuedRaf(performance.now() + 32);
assert.equal(hudCtx.drawnTexts.some((t) => t.includes(" — ")), false, "Camera preset must clear hover tooltip");

// Re-hover then leave stage -> pointerleave clears hover callout.
stage.dispatch("pointermove", {{ clientX: 210, clientY: 190 }});
hudCtx.drawnTexts.length = 0;
queuedRaf(performance.now() + 48);
assert.ok(hudCtx.drawnTexts.some((t) => t.includes(" — ")), "Expected hover tooltip after re-hover");

stage.dispatch("pointerleave", {{}});
hudCtx.drawnTexts.length = 0;
queuedRaf(performance.now() + 64);
assert.equal(hudCtx.drawnTexts.some((t) => t.includes(" — ")), false, "pointerleave must clear hover tooltip");

parentElement.isConnected = false;
cleanup();
console.log("HOVER_CLEAR_OK");
"""
    assert "HOVER_CLEAR_OK" in _run_node_esm(script)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_single_core_callout_title_deduplicates_identical_labels_in_node():
    single_payload = build_renderer_payload(
        page_token="itm_sc_tip",
        slot_token="slot_sc_tip",
        qc_task="sdc_wf_qc",
        pipeline="fmriprep",
        targets=build_targets_for_task("sdc_wf_qc", None),
    )
    script = f"""
import assert from "node:assert/strict";
const src = {json.dumps(CORTEX_RANGE_JS)};
const url = "data:text/javascript;base64," + Buffer.from(src, "utf8").toString("base64");
const mod = await import(url);
{_node_dom_harness_prelude()}

assert.equal(mod.formatTargetCalloutTitle({{ target_id: "sdc_wf_qc", label: "sdc_wf_qc" }}), "sdc_wf_qc");
assert.equal(mod.formatTargetCalloutTitle({{ target_id: "SDC_WF_QC ", label: " sdc_wf_qc" }}), "SDC_WF_QC");
assert.equal(mod.formatTargetCalloutTitle({{ target_id: "L temp pole", label: "Left Temporal Pole" }}), "L temp pole — Left Temporal Pole");

let queuedRaf = null;
const {{ els, parentElement }} = setupDomEnv();
globalThis.requestAnimationFrame = (cb) => {{ queuedRaf = cb; return 1; }};
globalThis.cancelAnimationFrame = () => {{ queuedRaf = null; }};

const cleanup = mod.default({{ data: {json.dumps(single_payload)}, parentElement, setTriggerValue: () => {{}} }});
const stage = els.get("stage");
const hudCtx = els.get("hud-canvas").getContext("2d");

stage.dispatch("pointermove", {{ clientX: 210, clientY: 190 }});
hudCtx.drawnTexts.length = 0;
queuedRaf(performance.now() + 16);
assert.ok(hudCtx.drawnTexts.includes("sdc_wf_qc"), `Expected single clean title, got: ${{JSON.stringify(hudCtx.drawnTexts)}}`);
assert.equal(hudCtx.drawnTexts.some((t) => t.includes("sdc_wf_qc — sdc_wf_qc")), false);

parentElement.isConnected = false;
cleanup();
console.log("SINGLE_CORE_TITLE_OK");
"""
    assert "SINGLE_CORE_TITLE_OK" in _run_node_esm(script)
