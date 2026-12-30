"""Unit tests for the opt-in gamification plugin API, arsenal registry, targets, bridge, registry, and host."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any, Optional

import pytest
from pydantic import ValidationError

from gamification import (
    ARSENAL_BY_ID,
    ARSENAL_TIERS,
    ENTRY_POINT_GROUP,
    EVENT_HOOK_MAP,
    BaseGamificationPlugin,
    CommitAndNavigateAction,
    FlagRegionAction,
    GamificationHost,
    GamificationPlugin,
    ItemLoadedEvent,
    NavigationEvent,
    NoteEditedEvent,
    NullGamificationPlugin,
    OpenReferenceRuleAction,
    PluginEffect,
    PluginLoadError,
    PluginMetadata,
    PluginRegistry,
    QCActionBridge,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    RemediationStateChangedEvent,
    RenderContext,
    RuleReferenceRequestedEvent,
    SentinelEvaluatedEvent,
    SessionCompletedEvent,
    SessionStartedEvent,
    SetBulkFacetsAction,
    SetRatingAction,
    SlotId,
    UpdatePluginPrefAction,
    build_targets_for_task,
    compute_eligible_tier,
    get_arcade_weapons,
    get_qc_weapons,
    get_rank_title_for_tier,
    get_weapon_by_tier,
    get_weapon_spec,
    make_opaque_item_token,
    parse_plugin_action,
)
from models.gamification_models import (
    ArcadeProgression,
    CalibrationSummary,
    RaterPreferences,
    RaterProfile,
)
from models.qc_models import QCConfig, RatingConfig

pytestmark = pytest.mark.unit


class _RecordingPlugin(BaseGamificationPlugin):
    """Test plugin that records every event, slot render, and config."""

    _metadata = PluginMetadata(
        plugin_id="recording_test",
        display_name="Recording Test Plugin",
        version="1.2.3",
        supported_slots=(SlotId.SIDE_PANEL_RIGHT, SlotId.HUD_TOP),
        supports_standalone_arcade=True,
    )

    def __init__(self) -> None:
        super().__init__()
        self.events: list[Any] = []
        self.rendered_slots: list[SlotId] = []
        self.configured_with: Optional[dict[str, Any]] = None

    def configure(self, config: dict[str, Any]) -> None:
        super().configure(config)
        self.configured_with = dict(config)

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        self.rendered_slots.append(ctx.slot)
        action = FlagRegionAction(
            action_id=f"act-{ctx.slot.value}-1",
            source=self.metadata.plugin_id,
            page_token=ctx.item_token or "",
            qc_task=ctx.qc_task or "FS_surface_workflow",
            target_id="L temp pole",
            rating="FAIL",
            weapon_class="sniper",
            confidence="high",
            precision="pinpoint",
            target_scope="pinpoint_facet",
            client_ts_ms=1000,
            page_dwell_ms=2500,
        )
        return PluginEffect(actions=(action,), sound_cue="sniper_shot", telemetry_patch={"last_slot": ctx.slot.value})

    def on_session_start(self, event: SessionStartedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_item_loaded(self, event: ItemLoadedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_rating_submitted(self, event: RatingSubmittedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_region_flagged(self, event: RegionFlaggedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_sentinel_evaluated(self, event: SentinelEvaluatedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return PluginEffect(toast=f"Sentinel: {event.outcome}", telemetry_patch={"last_outcome": event.outcome})

    def on_remediation_state_changed(self, event: RemediationStateChangedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_rule_reference_requested(self, event: RuleReferenceRequestedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_note_edited(self, event: NoteEditedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_navigation(self, event: NavigationEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def on_session_complete(self, event: SessionCompletedEvent) -> Optional[PluginEffect]:
        self.events.append(event)
        return None

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        return {"events_seen": len(self.events), "slots_rendered": [s.value for s in self.rendered_slots]}


class _ExplodingPlugin(BaseGamificationPlugin):
    """Test plugin that raises exceptions in every hook and renderer."""

    _metadata = PluginMetadata(
        plugin_id="exploding_test",
        display_name="Exploding Plugin",
        supported_slots=(SlotId.SIDE_PANEL_RIGHT,),
    )

    def render_slot(self, ctx: RenderContext, container: Any = None) -> PluginEffect:
        raise RuntimeError("boom in render_slot")

    def on_item_loaded(self, event: ItemLoadedEvent) -> Optional[PluginEffect]:
        raise ValueError("boom in on_item_loaded")

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        raise RuntimeError("boom in get_telemetry_snapshot")


class TestGamificationModels:
    """Tests for Pydantic models in ``ui/models/gamification_models.py``."""

    def test_rater_preferences_defaults_and_panel_ratio_clamping(self):
        prefs = RaterPreferences()
        assert prefs.plugin_id == "none"
        assert 0.33 <= prefs.panel_ratio <= 0.50
        assert prefs.policy == "standard"
        assert prefs.auto_crop is True
        assert prefs.muted is False
        assert prefs.reduced_motion is False

        assert RaterPreferences(panel_ratio=0.10).panel_ratio == pytest.approx(0.33)
        assert RaterPreferences(panel_ratio=0.33).panel_ratio == pytest.approx(0.33)
        assert RaterPreferences(panel_ratio=0.45).panel_ratio == pytest.approx(0.45)
        assert RaterPreferences(panel_ratio=0.50).panel_ratio == pytest.approx(0.50)
        assert RaterPreferences(panel_ratio=0.95).panel_ratio == pytest.approx(0.50)
        prefs.panel_ratio = 0.99
        assert prefs.panel_ratio == pytest.approx(0.50)
        prefs.panel_ratio = 0.12
        assert prefs.panel_ratio == pytest.approx(0.33)
        assert RaterPreferences(plugin_id="   ").plugin_id == "none"

        with pytest.raises(ValidationError):
            RaterPreferences(panel_ratio=float("nan"))

        with pytest.raises(ValidationError):
            RaterPreferences(policy="unsupported")  # type: ignore[arg-type]

    def test_calibration_summary_defaults_and_validation(self):
        cal = CalibrationSummary()
        assert cal.calibration_score == 0
        assert cal.remediation_debt == 0.0
        assert cal.fsm_state == "CALIBRATED"
        assert cal.consecutive_exact_passes == 0
        assert cal.consecutive_misses == 0
        assert cal.total_sentinels_seen == 0
        assert cal.total_sentinels_passed == 0
        assert cal.weak_rule_ids == []

        with pytest.raises(ValidationError):
            CalibrationSummary(fsm_state="INVALID")  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "max_tier, demotion, expected_active",
        [
            (0, 0, 0),
            (3, 0, 3),
            (3, 1, 2),
            (3, 5, 0),
            (6, 2, 4),
            (9, 0, 6),
            (9, 2, 4),
            (4, -3, 4),
            (-2, 0, 0),
        ],
    )
    def test_arcade_progression_active_tier_formula(self, max_tier: int, demotion: int, expected_active: int):
        prog = ArcadeProgression(max_unlocked_tier=max_tier, demotion_steps=demotion)
        assert prog.active_arcade_tier == expected_active

        # Ensure computed field round-trips through JSON cleanly
        dumped = prog.model_dump_json()
        reloaded = ArcadeProgression.model_validate_json(dumped)
        assert reloaded.active_arcade_tier == expected_active

    def test_rater_profile_defaults_sanitization_and_roundtrip(self):
        profile = RaterProfile(rater_id="Alice Smith", rater_id_display="Alice Smith")
        assert profile.schema_version == "1.0"
        assert profile.rater_id == "Alice_Smith"
        assert profile.rater_id_display == "Alice Smith"
        assert profile.revision == 1
        assert profile.total_real_scans_rated == 0
        assert profile.total_sessions == 0

        default_display = RaterProfile(rater_id="rater_42")
        assert default_display.rater_id_display == "rater_42"

        reloaded = RaterProfile.model_validate_json(profile.model_dump_json())
        assert reloaded == profile

        with pytest.raises(ValidationError):
            RaterProfile(rater_id="../escape")


class TestCanonicalArsenalRegistry:
    """Tests for the canonical 7-tier weapon registry in ``ui/gamification/arsenal.py``."""

    def test_canonical_seven_tier_table_matches_spec(self):
        expected = [
            (0, "pistol", "pistol", "Small Pistol", "Amber Caution Probe", "Trainee", 0, 0),
            (1, "rifle", "rifle", "AK-47 / M15 Tactical Rifle", "Crimson Precision Beam", "Scout", 150, 1),
            (2, "sniper", "sniper", "Optical Sniper Rifle", "Micro-Focus Laser Loupe", "Marksman", 400, 3),
            (3, "bazooka", "heavy_bulk", "Bazooka / Missile Launcher", "Magnetic Containment Pod", "Specialist", 800, 5),
            (4, "tank", "heavy_bulk", "Tank Cannon", "Cryo-Freeze Chamber", "Commander", 1400, 8),
            (5, "torpedo", "heavy_bulk", "Torpedo Strike", "Ultrasonic Wash Wave", "Vanguard", 2200, 12),
            (6, "f35", "heavy_bulk", "F-35 Fighter Jet Airstrike", "Orbital Clean-Sweep Beam", "Ace Auditor", 3200, 16),
        ]
        assert len(ARSENAL_TIERS) == 7
        assert len(ARSENAL_BY_ID) == 7

        for spec, row in zip(ARSENAL_TIERS, expected):
            tier, wid, wclass, std_name, nv_name, rank, coins_req, min_sent = row
            assert spec.tier == tier
            assert spec.weapon_id == wid
            assert spec.weapon_class == wclass
            assert spec.standard_name == std_name
            assert spec.non_violent_name == nv_name
            assert spec.rank_title == rank
            assert spec.coins_req == coins_req
            assert spec.min_sentinels == min_sent
            assert get_weapon_spec(wid) == spec
            assert get_weapon_by_tier(tier) == spec
            assert get_rank_title_for_tier(tier) == rank

        with pytest.raises(KeyError):
            get_weapon_spec("plasma_cannon")
        with pytest.raises(ValueError):
            get_weapon_by_tier(7)

    def test_qc_weapons_always_return_all_seven_tiers_for_both_policies(self):
        std_weapons = get_qc_weapons("standard")
        nv_weapons = get_qc_weapons("non_violent")

        assert len(std_weapons) == 7
        assert len(nv_weapons) == 7
        assert all(w.unlocked for w in std_weapons)
        assert all(w.unlocked for w in nv_weapons)
        assert [w.display_name for w in std_weapons] == [s.standard_name for s in ARSENAL_TIERS]
        assert [w.display_name for w in nv_weapons] == [s.non_violent_name for s in ARSENAL_TIERS]

        with pytest.raises(ValueError):
            get_qc_weapons("unknown_policy")  # type: ignore[arg-type]

    def test_arcade_weapons_strictly_gated_to_active_tier(self):
        starter = get_arcade_weapons(0, "standard")
        assert [w.weapon_id for w in starter] == ["pistol"]
        assert starter[0].display_name == "Small Pistol"

        tier2_nv = get_arcade_weapons(2, "non_violent")
        assert [w.weapon_id for w in tier2_nv] == ["pistol", "rifle", "sniper"]
        assert [w.display_name for w in tier2_nv] == [
            "Amber Caution Probe",
            "Crimson Precision Beam",
            "Micro-Focus Laser Loupe",
        ]

        full = get_arcade_weapons(6, "standard")
        assert len(full) == 7
        assert full[-1].weapon_id == "f35"

        # Clamping out-of-range active tiers
        assert [w.weapon_id for w in get_arcade_weapons(-5, "standard")] == ["pistol"]
        assert len(get_arcade_weapons(99, "standard")) == 7

    @pytest.mark.parametrize(
        "coins, sentinels, fsm_state, mult, expected_tier",
        [
            (0, 0, "CALIBRATED", 1.0, 0),
            (5000, 0, "CALIBRATED", 1.0, 0),
            (149, 10, "CALIBRATED", 1.0, 0),
            (150, 1, "CALIBRATED", 1.0, 1),
            (400, 2, "CALIBRATED", 1.0, 1),
            (400, 3, "CALIBRATED", 1.0, 2),
            (800, 5, "CALIBRATED", 1.0, 3),
            (1400, 8, "CALIBRATED", 1.0, 4),
            (2200, 12, "CALIBRATED", 1.0, 5),
            (3200, 16, "CALIBRATED", 1.0, 6),
            (3200, 16, "WATCH", 1.0, 6),
            (3200, 16, "REMEDIATION", 1.0, 0),
            (3200, 16, "ESCALATED_ALERT", 1.0, 0),
            (60, 1, "CALIBRATED", 0.4, 1),
            (160, 2, "CALIBRATED", 0.4, 2),
            (1280, 7, "CALIBRATED", 0.4, 6),
        ],
    )
    def test_compute_eligible_tier(self, coins: int, sentinels: int, fsm_state: Any, mult: float, expected_tier: int):
        assert compute_eligible_tier(coins, sentinels, fsm_state, bootcamp_multiplier=mult) == expected_tier

    def test_compute_eligible_tier_rejects_invalid_inputs(self):
        with pytest.raises(ValueError):
            compute_eligible_tier(100, 1, "BAD_STATE")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            compute_eligible_tier(100, 1, "CALIBRATED", bootcamp_multiplier=0.0)
        with pytest.raises(ValueError):
            compute_eligible_tier(100, 1, "CALIBRATED", bootcamp_multiplier=-0.5)


class TestEventsAndActions:
    """Tests for opaque tokens, 10 frozen lifecycle events, and 6 Tier-2 PluginActions."""

    def test_opaque_item_token_is_deterministic_and_privacy_safe(self):
        token_a = make_opaque_item_token("sess-2026", "secret-salt-1", 0)
        token_b = make_opaque_item_token("sess-2026", "secret-salt-1", 0)
        token_c = make_opaque_item_token("sess-2026", "secret-salt-1", 1)
        token_d = make_opaque_item_token("sess-2026", "secret-salt-2", 0)

        assert token_a == token_b
        assert token_a != token_c
        assert token_a != token_d
        assert token_a.startswith("itm_")
        assert "sess-2026" not in token_a
        assert "sentinel" not in token_a

        with pytest.raises(ValueError):
            make_opaque_item_token("", "salt", 0)
        with pytest.raises(ValueError):
            make_opaque_item_token("sess", "", 0)
        with pytest.raises(ValueError):
            make_opaque_item_token("sess", "salt", -1)

    def test_all_ten_events_are_frozen_and_never_expose_participant_or_sentinel_flags(self):
        tok = make_opaque_item_token("s1", "salt", 7)
        events = [
            SessionStartedEvent(session_id="s1", rater_id="alice", pipeline="fsqc", qc_tasks=("FS_surface_workflow",), total_items=10),
            ItemLoadedEvent(session_id="s1", item_token=tok, page_index=1, total_items=10, qc_task="FS_surface_workflow", rating_type="multi"),
            RatingSubmittedEvent(session_id="s1", item_token=tok, qc_task="FS_surface_workflow", final_qc="FAIL", weapon_class="sniper"),
            RegionFlaggedEvent(session_id="s1", item_token=tok, qc_task="FS_surface_workflow", target_id="L temp pole", rating="FAIL"),
            SentinelEvaluatedEvent(session_id="s1", item_token=tok, qc_task="FS_surface_workflow", outcome="EXACT_PASS", score_delta=65),
            RemediationStateChangedEvent(session_id="s1", previous_state="CALIBRATED", new_state="WATCH", remediation_debt=2.0),
            RuleReferenceRequestedEvent(session_id="s1", item_token=tok, qc_task="FS_surface_workflow", rule_id="DK-01"),
            NoteEditedEvent(session_id="s1", item_token=tok, qc_task="FS_surface_workflow", note_length=18, has_text=True, via_voice=True),
            NavigationEvent(session_id="s1", from_item_token=tok, to_item_token="itm_next", direction="next", committed=True, dwell_ms=3400),
            SessionCompletedEvent(session_id="s1", total_real_scans_rated=10, total_sentinels_seen=2, total_sentinels_passed=2),
        ]
        assert len(events) == 10
        assert set(EVENT_HOOK_MAP.keys()) == {e.event_type for e in events}

        for event in events:
            field_names = set(type(event).model_fields.keys())
            assert "participant_id" not in field_names
            assert "is_sentinel" not in field_names
            with pytest.raises(ValidationError):
                event.session_id = "mutated"  # type: ignore[misc]

    def test_unified_plugin_actions_parse_and_validate(self):
        tok = make_opaque_item_token("s1", "salt", 3)
        actions = [
            SetRatingAction(action_id="a1", source="fps", page_token=tok, qc_task="anat_wf_qc", rating="FAIL", weapon_class="rifle"),
            FlagRegionAction(
                action_id="a2",
                source="fps",
                page_token=tok,
                qc_task="FS_surface_workflow",
                target_id="L entorhinl",
                rating="FAIL",
                weapon_class="sniper",
                confidence="high",
                precision="pinpoint",
                target_scope="pinpoint_facet",
                client_ts_ms=100,
                page_dwell_ms=2500,
            ),
            SetBulkFacetsAction(
                action_id="a3",
                source="fps",
                page_token=tok,
                qc_task="FS_surface_workflow",
                rating="FAIL",
                weapon_class="heavy_bulk",
                confidence="high",
                precision="standard",
                target_scope="whole_brain_bulk",
            ),
            CommitAndNavigateAction(
                action_id="a4",
                source="fps",
                page_token=tok,
                direction="next",
                explicit_all_clear=True,
                confidence="explicit_pass",
            ),
            OpenReferenceRuleAction(action_id="a5", source="fps", page_token=tok, rule_id="FS-TEMP-01", qc_task="FS_surface_workflow"),
            UpdatePluginPrefAction(action_id="a6", source="fps", page_token=tok, key="panel_ratio", value=0.45),
        ]

        for act in actions:
            reparsed = parse_plugin_action(act.model_dump())
            assert reparsed == act
            with pytest.raises(ValidationError):
                act.action_id = "changed"  # type: ignore[misc]

        with pytest.raises(ValidationError):
            SetRatingAction(action_id="   ", qc_task="anat_wf_qc", rating="PASS")


class TestTargetsMapping:
    """Tests for FreeSurfer and generic task target mapping in ``ui/gamification/targets.py``."""

    @staticmethod
    def _load_fsqc_config() -> QCConfig:
        repo_root = Path(__file__).resolve().parents[2]
        fsqc_json = repo_root / "pipelines" / "fsqc" / "qc.json"
        return QCConfig.model_validate_json(fsqc_json.read_text(encoding="utf-8"))

    def test_fs_surface_workflow_maps_all_68_desikan_killiany_facets(self):
        cfg = self._load_fsqc_config()
        rating_cfg = cfg.root["FS_surface_workflow"].rating
        assert rating_cfg is not None
        assert len(rating_cfg.facets) == 68

        targets = build_targets_for_task(
            "FS_surface_workflow",
            rating_cfg,
            current_ratings={"L temp pole": "FAIL", "R frnt pole": "UNCERTAIN"},
        )
        assert len(targets) == 68
        allowed_lobes = {"frontal", "temporal", "parietal", "occipital", "subcortical", "cerebellum"}

        by_id = {t.target_id: t for t in targets}
        assert len(by_id) == 68
        assert all(t.kind == "cortical" for t in targets)
        assert all(t.hemisphere in ("L", "R") for t in targets)
        assert all(t.lobe in allowed_lobes for t in targets)
        assert sum(1 for t in targets if t.hemisphere == "L") == 34
        assert sum(1 for t in targets if t.hemisphere == "R") == 34

        assert (by_id["L temp pole"].hemisphere, by_id["L temp pole"].lobe) == ("L", "temporal")
        assert by_id["L temp pole"].current_rating == "FAIL"
        assert (by_id["R frnt pole"].hemisphere, by_id["R frnt pole"].lobe) == ("R", "frontal")
        assert by_id["R frnt pole"].current_rating == "UNCERTAIN"
        assert (by_id["L precuneus"].hemisphere, by_id["L precuneus"].lobe) == ("L", "parietal")
        assert (by_id["R cuneus cx"].hemisphere, by_id["R cuneus cx"].lobe) == ("R", "occipital")
        assert (by_id["L entorhinl"].hemisphere, by_id["L entorhinl"].lobe) == ("L", "temporal")
        assert (by_id["R parahippo"].hemisphere, by_id["R parahippo"].lobe) == ("R", "temporal")

    def test_fs_volume_workflow_maps_all_21_volumetric_facets(self):
        cfg = self._load_fsqc_config()
        rating_cfg = cfg.root["FS_volume_workflow"].rating
        assert rating_cfg is not None
        assert len(rating_cfg.facets) == 21

        targets = build_targets_for_task("FS_volume_workflow", rating_cfg, current_ratings={"L hippocamp": "FAIL"})
        assert len(targets) == 21
        assert all(t.kind == "volumetric" for t in targets)

        by_id = {t.target_id: t for t in targets}
        assert (by_id["L hippocamp"].hemisphere, by_id["L hippocamp"].cluster, by_id["L hippocamp"].lobe) == (
            "L",
            "medial_temporal",
            "subcortical",
        )
        assert by_id["L hippocamp"].current_rating == "FAIL"
        assert (by_id["R whol amyg"].hemisphere, by_id["R whol amyg"].cluster) == ("R", "medial_temporal")
        assert (by_id["L caudate n"].hemisphere, by_id["L caudate n"].cluster) == ("L", "striatum")
        assert (by_id["R putamen n"].hemisphere, by_id["R putamen n"].cluster) == ("R", "striatum")
        assert (by_id["L whol thal"].hemisphere, by_id["L whol thal"].cluster) == ("L", "diencephalon")
        assert (by_id["R ventrl DC"].hemisphere, by_id["R ventrl DC"].cluster) == ("R", "diencephalon")
        assert (by_id["M brainstem"].hemisphere, by_id["M brainstem"].cluster, by_id["M brainstem"].lobe) == (
            "M",
            "midline",
            "subcortical",
        )
        assert (by_id["L cerebl WM"].hemisphere, by_id["L cerebl WM"].cluster, by_id["L cerebl WM"].lobe) == (
            "L",
            "cerebellum",
            "cerebellum",
        )
        assert (by_id["R cerebl cx"].hemisphere, by_id["R cerebl cx"].cluster, by_id["R cerebl cx"].lobe) == (
            "R",
            "cerebellum",
            "cerebellum",
        )

    def test_fs_preproc_workflow_maps_all_6_artifacts(self):
        cfg = self._load_fsqc_config()
        rating_cfg = cfg.root["FS_preproc_workflow"].rating
        assert rating_cfg is not None
        assert len(rating_cfg.facets) == 6

        targets = build_targets_for_task("FS_preproc_workflow", rating_cfg.model_dump(), current_ratings={"Motion": "FAIL"})
        assert len(targets) == 6
        assert all(t.kind == "artifact" for t in targets)
        assert {t.target_id for t in targets} == {"Cropped", "Aliasing", "Motion", "Susceptibility", "Ringing", "Inhomogeneity"}
        motion = next(t for t in targets if t.target_id == "Motion")
        assert motion.current_rating == "FAIL"

    def test_single_rating_and_custom_multifacet_tasks(self):
        single_targets = build_targets_for_task("anat_wf_qc", None, current_ratings="PASS")
        assert len(single_targets) == 1
        assert single_targets[0].target_id == "anat_wf_qc"
        assert single_targets[0].kind == "verdict"
        assert single_targets[0].current_rating == "PASS"

        single_cfg = RatingConfig(type="single", scale=["PASS", "FAIL", "UNCERTAIN"])
        single_from_dict = build_targets_for_task("sdc_wf", single_cfg, current_ratings={"sdc_wf": "UNCERTAIN"})
        assert len(single_from_dict) == 1
        assert single_from_dict[0].kind == "verdict"
        assert single_from_dict[0].current_rating == "UNCERTAIN"

        custom = build_targets_for_task(
            "custom_task",
            {"type": "multi", "scale": ["PASS", "FAIL"], "facets": ["L custom_roi", "R custom_roi", "global_check"]},
            current_ratings={"L custom_roi": "FAIL"},
        )
        assert [t.kind for t in custom] == ["facet", "facet", "facet"]
        assert [t.hemisphere for t in custom] == ["L", "R", None]
        assert custom[0].current_rating == "FAIL"


class TestQCActionBridge:
    """Tests for idempotent deduplication, staleness filtering, and pre-widget flush."""

    def test_dedup_bounded_ring_and_pre_widget_flush(self):
        applied: list[str] = []
        bridge = QCActionBridge(max_seen_ids=3, pre_widget_callback=lambda act: applied.append(act.action_id))

        a1 = SetRatingAction(action_id="id-1", page_token="tok-1", qc_task="anat", rating="FAIL")
        a2 = SetRatingAction(action_id="id-2", page_token="tok-1", qc_task="anat", rating="PASS")
        a1_dup = SetRatingAction(action_id="id-1", page_token="tok-1", qc_task="anat", rating="FAIL")

        bridge.enqueue_many([a1, a2, a1_dup])
        assert bridge.pending_count == 3

        results = bridge.flush_pending(active_page_token="tok-1")
        assert bridge.pending_count == 0
        assert [r.status for r in results] == ["applied", "applied", "duplicate"]
        assert applied == ["id-1", "id-2"]
        assert bridge.has_seen("id-1")
        assert bridge.has_seen("id-2")

        # Push 2 more distinct IDs so ring capacity (3) evicts id-1
        r3 = bridge.dispatch(SetRatingAction(action_id="id-3", page_token="tok-1", qc_task="anat", rating="PASS"))
        r4 = bridge.dispatch(SetRatingAction(action_id="id-4", page_token="tok-1", qc_task="anat", rating="PASS"))
        assert r3.status == "applied"
        assert r4.status == "applied"
        assert bridge.seen_count == 3
        assert not bridge.has_seen("id-1")
        assert bridge.has_seen("id-2")
        assert bridge.has_seen("id-4")

    def test_stale_page_token_rejected_while_page_agnostic_allowed(self):
        handled: list[str] = []
        bridge = QCActionBridge(pre_widget_callback=lambda act: handled.append(act.action_id))

        stale_flag = FlagRegionAction(action_id="f-stale", page_token="tok-old", qc_task="FS_surface_workflow", target_id="L temp pole")
        open_rule = OpenReferenceRuleAction(action_id="r-open", page_token="tok-old", rule_id="R1")
        update_pref = UpdatePluginPrefAction(action_id="p-mute", page_token="tok-old", key="muted", value=True)

        bridge.enqueue_many([stale_flag, open_rule, update_pref])
        results = bridge.flush_pending(active_page_token="tok-current")

        assert [r.status for r in results] == ["stale", "applied", "applied"]
        assert handled == ["r-open", "p-mute"]
        assert not bridge.has_seen("f-stale")

    def test_handler_precedence_and_error_isolation(self):
        calls: list[str] = []
        bridge = QCActionBridge(pre_widget_callback=lambda act: calls.append(f"fallback:{act.action_id}"))
        bridge.register_handler("set_rating", lambda act: calls.append(f"specific:{act.action_id}"))

        def _boom(_act: Any) -> None:
            raise RuntimeError("handler crashed")

        bridge.register_handler("flag_region", _boom)

        r1 = bridge.dispatch(SetRatingAction(action_id="s1", qc_task="anat", rating="PASS"))
        r2 = bridge.dispatch(FlagRegionAction(action_id="f1", qc_task="FS_surface_workflow", target_id="L temp pole"))
        r3 = bridge.dispatch(CommitAndNavigateAction(action_id="c1"))

        assert r1.status == "applied"
        assert r2.status == "error"
        assert "handler crashed" in (r2.error or "")
        assert not bridge.has_seen("f1")
        assert r3.status == "applied"
        assert calls == ["specific:s1", "fallback:c1"]


class TestPluginRegistry:
    """Tests for built-ins, entry points, and ``module.path:ClassName`` loading."""

    def test_builtin_none_and_custom_registration(self):
        registry = PluginRegistry()
        assert "none" in registry.list_available()

        for spec in (None, "", "  ", "none"):
            plugin = registry.load(spec)
            assert isinstance(plugin, NullGamificationPlugin)
            assert isinstance(plugin, GamificationPlugin)

        registry.register("recording", _RecordingPlugin)
        loaded = registry.load("recording", config={"difficulty": "normal"})
        assert isinstance(loaded, _RecordingPlugin)
        assert loaded.configured_with == {"difficulty": "normal"}

        with pytest.raises(ValueError):
            registry.register("recording", _RecordingPlugin)

    def test_entry_point_discovery_and_load(self, monkeypatch):
        class _FakeEntryPoint:
            def __init__(self, name: str, target: Any) -> None:
                self.name = name
                self._target = target

            def load(self) -> Any:
                return self._target

        def _fake_entry_points(*, group: str):
            assert group == ENTRY_POINT_GROUP
            return [_FakeEntryPoint("ep_recorder", _RecordingPlugin)]

        monkeypatch.setattr("gamification.registry.importlib.metadata.entry_points", _fake_entry_points)
        registry = PluginRegistry()
        assert "ep_recorder" in registry.list_available()

        loaded = registry.load("ep_recorder", config={"theme": "dark"})
        assert isinstance(loaded, _RecordingPlugin)
        assert loaded.configured_with == {"theme": "dark"}

    def test_dynamic_module_class_import_and_validation(self, monkeypatch):
        mod_name = "_qc_studio_dynamic_test_plugin_mod"
        fake_mod = types.ModuleType(mod_name)
        fake_mod.GoodPlugin = _RecordingPlugin  # type: ignore[attr-defined]
        fake_mod.NotAPlugin = dict  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, mod_name, fake_mod)

        registry = PluginRegistry()
        plugin = registry.load(f"{mod_name}:GoodPlugin", config={"volume": 0.5})
        assert isinstance(plugin, _RecordingPlugin)
        assert plugin.configured_with == {"volume": 0.5}

        with pytest.raises(PluginLoadError, match="GamificationPlugin protocol"):
            registry.load(f"{mod_name}:NotAPlugin")

        with pytest.raises(PluginLoadError, match="Invalid dynamic plugin specification"):
            registry.load("bad::spec:path")

        with pytest.raises(PluginLoadError, match="Unknown gamification plugin"):
            registry.load("does_not_exist")


class TestGamificationHost:
    """Tests for error-isolated dispatch, slot rendering, and sidecar telemetry export."""

    def test_null_host_is_inactive_and_zero_impact(self):
        host = GamificationHost()
        assert not host.is_active
        assert isinstance(host.plugin, NullGamificationPlugin)

        ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1")
        effect = host.render_slot(ctx)
        assert effect == PluginEffect()

        evt = SessionStartedEvent(session_id="s1", rater_id="alice", pipeline="fmriprep")
        assert host.dispatch_event(evt) == PluginEffect()
        assert host.event_log == ()
        assert host.warnings == ()

    def test_from_spec_falls_back_to_null_on_error(self):
        host = GamificationHost.from_spec("nonexistent_plugin_id")
        assert not host.is_active
        assert isinstance(host.plugin, NullGamificationPlugin)
        assert len(host.warnings) == 1
        assert "nonexistent_plugin_id" in host.warnings[0]

    def test_active_plugin_lifecycle_slot_actions_and_telemetry_export(self, tmp_path: Path):
        plugin = _RecordingPlugin()
        dispatched_actions: list[str] = []
        bridge = QCActionBridge(pre_widget_callback=lambda act: dispatched_actions.append(act.action_id))
        host = GamificationHost(plugin=plugin, bridge=bridge)
        assert host.is_active

        tok = make_opaque_item_token("sess-42", "salt-xyz", 1)
        events = [
            SessionStartedEvent(session_id="sess-42", rater_id="alice", pipeline="fsqc", qc_tasks=("FS_surface_workflow",)),
            ItemLoadedEvent(session_id="sess-42", item_token=tok, page_index=1, total_items=5, qc_task="FS_surface_workflow"),
            RatingSubmittedEvent(session_id="sess-42", item_token=tok, qc_task="FS_surface_workflow", final_qc="FAIL"),
            RegionFlaggedEvent(session_id="sess-42", item_token=tok, qc_task="FS_surface_workflow", target_id="L temp pole"),
            SentinelEvaluatedEvent(session_id="sess-42", item_token=tok, qc_task="FS_surface_workflow", outcome="EXACT_PASS"),
            RemediationStateChangedEvent(session_id="sess-42", previous_state="WATCH", new_state="CALIBRATED"),
            RuleReferenceRequestedEvent(session_id="sess-42", item_token=tok, qc_task="FS_surface_workflow", rule_id="R-1"),
            NoteEditedEvent(session_id="sess-42", item_token=tok, qc_task="FS_surface_workflow", note_length=12, has_text=True),
            NavigationEvent(session_id="sess-42", from_item_token=tok, to_item_token="itm_2", direction="next", committed=True),
            SessionCompletedEvent(session_id="sess-42", total_real_scans_rated=5),
        ]
        for ev in events:
            host.dispatch_event(ev)
        assert len(plugin.events) == 10

        # Unsupported slot is skipped cleanly; supported slot enqueues actions on bridge
        host.render_slot(RenderContext(slot=SlotId.SUMMARY_RECAP, session_id="sess-42", item_token=tok))
        assert plugin.rendered_slots == []

        effect = host.render_slot(RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="sess-42", item_token=tok, qc_task="FS_surface_workflow"))
        assert plugin.rendered_slots == [SlotId.SIDE_PANEL_RIGHT]
        assert effect.sound_cue == "sniper_shot"
        assert host.bridge.pending_count == 1

        flush_results = host.flush_actions(active_page_token=tok)
        assert len(flush_results) == 1
        assert flush_results[0].status == "applied"
        assert dispatched_actions == ["act-side_panel_right-1"]

        out_path = host.export_telemetry(
            tmp_path,
            rater_id="Alice Smith",
            pipeline="fsqc",
            qc_task="FS_surface_workflow",
            session_id="sess-42",
        )
        assert out_path is not None
        assert out_path == tmp_path.resolve() / "gamification" / "Alice_Smith_fsqc_FS_surface_workflow_sess-42.json"
        assert out_path.exists()

        exported = json.loads(out_path.read_text(encoding="utf-8"))
        assert exported["rater_id"] == "Alice_Smith"
        assert exported["plugin"]["plugin_id"] == "recording_test"
        assert exported["plugin_telemetry"]["events_seen"] == 10
        assert exported["telemetry_patches"]["last_outcome"] == "EXACT_PASS"
        assert len(exported["events"]) == 10
        assert "participant_id" not in json.dumps(exported)
        assert "is_sentinel" not in json.dumps(exported)

    def test_error_isolation_never_crashes_core_qc(self, tmp_path: Path):
        host = GamificationHost(plugin=_ExplodingPlugin())
        tok = make_opaque_item_token("s1", "salt", 0)

        ev_effect = host.dispatch_event(ItemLoadedEvent(session_id="s1", item_token=tok, qc_task="anat_wf_qc"))
        assert ev_effect == PluginEffect()

        render_effect = host.render_slot(RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1", item_token=tok))
        assert render_effect == PluginEffect()

        out_path = host.export_telemetry(tmp_path, rater_id="alice", pipeline="fmriprep", qc_task="anat_wf_qc", session_id="s1")
        assert out_path is not None
        assert out_path.exists()

        warnings = host.pop_warnings()
        assert len(warnings) == 3
        assert any("on_item_loaded" in w for w in warnings)
        assert any("render_slot" in w for w in warnings)
        assert any("get_telemetry_snapshot" in w for w in warnings)
        assert host.warnings == ()
