"""Unit tests for Standalone Arcade Mode ("Artifact Outbreak") and placeholder plugins."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from gamification.actions import CommitAndNavigateAction, FlagRegionAction, SetRatingAction
from gamification.arsenal import ARSENAL_TIERS, get_arcade_weapons
from gamification.brain_atlas_map import STATIC_ASSET_URLS
from gamification.events import (
    ItemLoadedEvent,
    NavigationEvent,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    SentinelEvaluatedEvent,
)
from gamification.host import GamificationHost
from gamification.plugins.cortex_recon import CortexReconPlugin, PLACEHOLDER_NOTE as RECON_NOTE
from gamification.plugins.neuro_runner import (
    FREESURFER_LOBE_LANES,
    HIGHWAY_3_LANES,
    NeuroRunnerPlugin,
    PLACEHOLDER_NOTE as RUNNER_NOTE,
)
from gamification.plugins.synapse_deck import PLACEHOLDER_NOTE as DECK_NOTE, SynapseDeckPlugin
from gamification.profile_store import RaterProfileStore
from gamification.protocol import GamificationPlugin, RenderContext, SlotId, TargetDescriptor
from gamification.registry import PluginRegistry
from managers.session_manager import SessionManager
from models.gamification_models import ArcadeProgression, CalibrationSummary, RaterProfile
from views.arcade_assets import (
    ARCADE_CSS as ASSETS_ARCADE_CSS,
    ARCADE_HTML as ASSETS_ARCADE_HTML,
    ARCADE_JS as ASSETS_ARCADE_JS,
    _resolve_arcade_foley_js,
    build_arcade_js,
)
from views.arcade_page import (
    ARCADE_CSS,
    ARCADE_HTML,
    ARCADE_JS,
    STANDALONE_ARCADE_COMPONENT_NAME,
    STANDALONE_ARCADE_CSS,
    STANDALONE_ARCADE_HTML,
    STANDALONE_ARCADE_JS,
    build_arcade_progression_snapshot,
    build_arcade_roi_waves,
    build_demotion_notice,
    extract_arcade_action_payload,
    get_arcade_dock_label,
    get_standalone_arcade_component,
    mount_standalone_arcade,
    record_arcade_round_complete,
    reset_standalone_arcade_component_cache,
    return_to_qc,
    show_arcade_page,
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _reset_arcade_cache():
    reset_standalone_arcade_component_cache()
    yield
    reset_standalone_arcade_component_cache()


class _FakeUI:
    """Minimal headless Streamlit container stub recording rendered widgets."""

    def __init__(self, *, clicked_labels: set[str] | None = None) -> None:
        self.clicked_labels = set(clicked_labels or set())
        self.buttons: list[str] = []
        self.warnings: list[str] = []
        self.captions: list[str] = []
        self.metrics: list[tuple[str, str]] = []
        self.progress_calls: list[float] = []
        self.session_state: dict = {}
        self.components = SimpleNamespace(v2=None)
        self.rerun_called = False

    def title(self, text: str) -> None:
        pass

    def subheader(self, text: str) -> None:
        pass

    def markdown(self, text: str) -> None:
        pass

    def caption(self, text: str) -> None:
        self.captions.append(text)

    def info(self, text: str) -> None:
        pass

    def success(self, text: str) -> None:
        pass

    def warning(self, text: str) -> None:
        self.warnings.append(text)

    def metric(self, label: str, value: str) -> None:
        self.metrics.append((label, value))

    def progress(self, value: float, text: str | None = None) -> None:
        self.progress_calls.append(value)

    def button(self, label: str, **_kwargs) -> bool:
        self.buttons.append(label)
        return label in self.clicked_labels

    def columns(self, spec):
        count = spec if isinstance(spec, int) else len(spec)
        return [self for _ in range(count)]

    def rerun(self) -> None:
        self.rerun_called = True


class TestArcadeProgressionAndDemotion:
    """Single-logic tests for earned-arsenal gating and calibration demotion."""

    def test_starter_profile_gating_allows_tier0_pistol_only(self):
        profile = RaterProfile(rater_id="rookie")
        snap = build_arcade_progression_snapshot(profile, policy="standard")

        assert snap.active_arcade_tier == 0
        assert snap.rank_title == "Trainee"
        assert [w.weapon_id for w in snap.playable_weapons] == ["pistol"]
        assert snap.playable_weapons[0].display_name == "Small Pistol"
        assert snap.demotion_notice is None

    def test_unlocked_tier_exposes_earned_weapons_and_non_violent_policy(self):
        profile = RaterProfile(
            rater_id="veteran",
            arcade=ArcadeProgression(coins=900, max_unlocked_tier=3, demotion_steps=0),
            calibration=CalibrationSummary(total_sentinels_passed=6),
        )
        snap = build_arcade_progression_snapshot(profile, policy="non_violent")

        assert snap.active_arcade_tier == 3
        assert [w.weapon_id for w in snap.playable_weapons] == ["pistol", "rifle", "sniper", "bazooka"]
        assert snap.playable_weapons[0].display_name == "Amber Caution Probe"
        assert snap.playable_weapons[3].display_name == "Magnetic Containment Pod"

    def test_demotion_steps_reduce_active_tier_and_build_notice(self):
        profile = RaterProfile(
            rater_id="demoted_rater",
            arcade=ArcadeProgression(coins=1500, max_unlocked_tier=4, demotion_steps=2),
        )
        snap = build_arcade_progression_snapshot(profile, policy="standard")
        notice = build_demotion_notice(profile)

        assert snap.active_arcade_tier == 2
        assert snap.grounded_tiers == 2
        assert [w.weapon_id for w in snap.playable_weapons] == ["pistol", "rifle", "sniper"]
        assert notice is not None
        assert "2 tier(s) temporarily grounded due to QC Calibration" in notice
        assert "pass 2 consecutive clean Calibration Checks in QC to restore +1 tier" in notice
        assert "return to Calibrated to restore your full arsenal" in notice

    def test_demotion_steps_floor_at_starter_pistol(self):
        profile = RaterProfile(
            rater_id="grounded_rater",
            arcade=ArcadeProgression(max_unlocked_tier=2, demotion_steps=5),
        )
        snap = build_arcade_progression_snapshot(profile)

        assert snap.active_arcade_tier == 0
        assert [w.weapon_id for w in snap.playable_weapons] == ["pistol"]

    def test_next_tier_progress_tracks_coins_and_sentinels(self):
        profile = RaterProfile(
            rater_id="climber",
            arcade=ArcadeProgression(coins=75, max_unlocked_tier=0),
            calibration=CalibrationSummary(total_sentinels_passed=1),
        )
        snap = build_arcade_progression_snapshot(profile)

        assert snap.next_tier_spec is not None
        assert snap.next_tier_spec.weapon_id == "rifle"
        assert snap.coins_progress == pytest.approx(0.5)
        assert snap.sentinels_progress == pytest.approx(1.0)


class TestArcadeRoundComplete:
    """Single-logic tests for atomic high-score persistence and zero coin inflation."""

    def test_arcade_round_complete_updates_high_score_without_inflating_coins(self, tmp_path):
        store = RaterProfileStore(tmp_path / "profiles")
        store.save(
            RaterProfile(
                rater_id="alice",
                arcade=ArcadeProgression(coins=250, lifetime_coins_earned=250, high_score=400, arcade_rounds_played=1),
            )
        )
        seen: list[str] = []
        payload = {
            "round_id": "arc_001",
            "score": 1950,
            "wave_reached": 5,
            "accuracy_pct": 84.5,
            "weapon_used": "pistol",
        }

        updated, recorded = record_arcade_round_complete(payload, profile_store=store, rater_id="alice", seen_round_ids=seen)

        assert recorded is True
        assert updated.arcade.high_score == 1950
        assert updated.arcade.arcade_rounds_played == 2
        assert updated.arcade.coins == 250
        assert updated.arcade.lifetime_coins_earned == 250
        reloaded = store.load("alice")
        assert reloaded.arcade.high_score == 1950
        assert reloaded.arcade.coins == 250

    def test_arcade_round_complete_deduplicates_by_round_id(self, tmp_path):
        store = RaterProfileStore(tmp_path / "profiles")
        seen: list[str] = []
        payload = {"round_id": "arc_dup", "score": 900, "wave_reached": 3, "accuracy_pct": 75.0, "weapon_used": "pistol"}

        first, rec1 = record_arcade_round_complete(payload, profile_store=store, rater_id="bob", seen_round_ids=seen)
        second, rec2 = record_arcade_round_complete(payload, profile_store=store, rater_id="bob", seen_round_ids=seen)

        assert rec1 is True
        assert rec2 is False
        assert first.arcade.arcade_rounds_played == 1
        assert second.arcade.arcade_rounds_played == 1

    def test_arcade_round_complete_never_lowers_existing_high_score(self, tmp_path):
        store = RaterProfileStore(tmp_path / "profiles")
        store.save(RaterProfile(rater_id="carol", arcade=ArcadeProgression(high_score=2400)))
        payload = {"round_id": "arc_low", "score": 600, "wave_reached": 2, "accuracy_pct": 60.0, "weapon_used": "pistol"}

        updated, recorded = record_arcade_round_complete(payload, profile_store=store, rater_id="carol", seen_round_ids=[])

        assert recorded is True
        assert updated.arcade.high_score == 2400
        assert updated.arcade.arcade_rounds_played == 1


class TestReturnToQCAndComponentRegistration:
    """Single-logic tests for Return-to-QC state toggle, hooks, and v2 component safety."""

    def test_return_to_qc_flips_view_mode_without_losing_current_page(self, monkeypatch):
        fake_state = {
            "gamification_view_mode": "arcade",
            "current_page": 7,
            "qc_records": [{"participant_id": "sub-01"}],
        }
        monkeypatch.setattr("managers.session_manager.st.session_state", fake_state)
        callback = MagicMock()

        return_to_qc(on_return_to_qc=callback, rerun=False)

        assert SessionManager.get_gamification_view_mode() == "qc"
        assert fake_state["current_page"] == 7
        assert fake_state["qc_records"] == [{"participant_id": "sub-01"}]
        callback.assert_called_once()

    def test_show_arcade_page_hides_return_button_when_arcade_only(self, tmp_path, monkeypatch):
        fake_st = _FakeUI()
        monkeypatch.setattr("managers.session_manager.st.session_state", fake_st.session_state)
        store = RaterProfileStore(tmp_path / "profiles")

        show_arcade_page(profile_store=store, rater_id="solo", arcade_only=True, st_module=fake_st)

        assert "⬅️ Return to QC" not in fake_st.buttons

    def test_show_arcade_page_supports_app_py_dynamic_hook_kwargs(self, tmp_path, monkeypatch):
        fake_st = _FakeUI()
        monkeypatch.setattr("managers.session_manager.st.session_state", fake_st.session_state)

        profile = show_arcade_page(out_dir=tmp_path, qc_pipeline="fmriprep", qc_task="anat_wf_qc", st_module=fake_st)

        assert profile.rater_id == "rater"
        assert "⬅️ Return to QC" in fake_st.buttons

    def test_show_arcade_page_displays_demotion_banner_when_grounded(self, tmp_path, monkeypatch):
        fake_st = _FakeUI()
        monkeypatch.setattr("managers.session_manager.st.session_state", fake_st.session_state)
        store = RaterProfileStore(tmp_path / "profiles")
        store.save(RaterProfile(rater_id="grounded_ui", arcade=ArcadeProgression(max_unlocked_tier=3, demotion_steps=1)))

        show_arcade_page(profile_store=store, rater_id="grounded_ui", st_module=fake_st)

        assert any("1 tier(s) temporarily grounded due to QC Calibration" in w for w in fake_st.warnings)

    def test_standalone_arcade_component_registers_lazily_with_isolate_styles(self):
        fake_renderer = MagicMock(return_value={"arcade_round_complete": None})
        fake_factory = MagicMock(return_value=fake_renderer)
        fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=fake_factory)))

        comp1 = get_standalone_arcade_component(st_module=fake_st)
        comp2 = get_standalone_arcade_component(st_module=fake_st)

        assert comp1 is fake_renderer
        assert comp2 is fake_renderer
        fake_factory.assert_called_once_with(
            STANDALONE_ARCADE_COMPONENT_NAME,
            html=STANDALONE_ARCADE_HTML,
            css=STANDALONE_ARCADE_CSS,
            js=STANDALONE_ARCADE_JS,
            isolate_styles=True,
        )

    def test_mount_standalone_arcade_handles_missing_v2_gracefully(self):
        snap = build_arcade_progression_snapshot(RaterProfile(rater_id="test_user"))
        fake_st = SimpleNamespace(components=SimpleNamespace(v2=None))

        assert mount_standalone_arcade(snap, st_module=fake_st) is None

    @pytest.mark.parametrize("policy", ["standard", "non_violent"])
    def test_dock_short_labels_avoid_truncation_for_all_tiers_and_policies(self, policy):
        profile = RaterProfile(rater_id="ace", arcade=ArcadeProgression(max_unlocked_tier=6))
        snap = build_arcade_progression_snapshot(profile, policy=policy)
        captured: dict = {}

        def _fake_renderer(*, data, **_kwargs):
            captured["data"] = data
            return {"arcade_round_complete": None}

        fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value=_fake_renderer))))
        mount_standalone_arcade(snap, st_module=fake_st)

        assert len(captured["data"]["locker_weapons"]) == len(ARSENAL_TIERS)
        for entry in captured["data"]["locker_weapons"]:
            label = get_arcade_dock_label(entry["weapon_id"], policy)
            assert entry["short_label"] == label
            assert 1 <= len(label) <= 16

    def test_mount_standalone_arcade_wires_offline_brain_atlas_glb_and_roi_waves(self):
        snap = build_arcade_progression_snapshot(RaterProfile(rater_id="ace", arcade=ArcadeProgression(max_unlocked_tier=6)))
        captured: dict = {}

        def _fake_renderer(*, data, **_kwargs):
            captured["data"] = data
            return {"arcade_round_complete": None, "arcade_action": None}

        fake_st = SimpleNamespace(components=SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value=_fake_renderer))))
        mount_standalone_arcade(snap, st_module=fake_st)

        urls = captured["data"]["asset_urls"]
        assert urls["brain_atlas_glb"] == "/app/static/gamification/brain_atlas.glb"
        assert urls["three_js"] == STATIC_ASSET_URLS["three_js"]
        assert urls["gltf_loader_js"] == STATIC_ASSET_URLS["gltf_loader_js"]
        assert len(captured["data"]["atlas_orientation"]["rotation_euler_xyz_rad"]) == 3
        waves = captured["data"]["arcade_roi_waves"]
        assert set(waves.keys()) == {"wave_1", "wave_2", "wave_3"}
        for wave_entries in waves.values():
            assert len(wave_entries) >= 6
            assert all(entry["rois"] and all(r.startswith(("roi_", "dk_")) for r in entry["rois"]) for entry in wave_entries)

    def test_show_arcade_page_handles_menu_return_to_qc_action_trigger(self, tmp_path, monkeypatch):
        fake_st = _FakeUI()
        fake_st.session_state.update({"gamification_view_mode": "arcade", "current_page": 4, "qc_records": [{"id": 1}]})
        monkeypatch.setattr("managers.session_manager.st.session_state", fake_st.session_state)
        action_payload = {"action": "return_to_qc", "action_id": "act_menu_ret_1"}
        fake_renderer = MagicMock(return_value={"arcade_round_complete": None, "arcade_action": action_payload})
        fake_st.components = SimpleNamespace(v2=SimpleNamespace(component=MagicMock(return_value=fake_renderer)))
        callback = MagicMock()

        show_arcade_page(
            profile_store=RaterProfileStore(tmp_path / "profiles"),
            rater_id="alice",
            on_return_to_qc=callback,
            st_module=fake_st,
        )

        assert extract_arcade_action_payload({"arcade_action": action_payload}) == action_payload
        assert SessionManager.get_gamification_view_mode() == "qc"
        assert fake_st.session_state["current_page"] == 4
        assert fake_st.session_state["qc_records"] == [{"id": 1}]
        callback.assert_called_once()
        assert fake_st.rerun_called is True


def _run_arcade_node_scenario(data: dict, scenario_js: str, *, js_src: str = STANDALONE_ARCADE_JS) -> dict:
    """Execute Standalone Arcade ESM JS in Node with a stepped 2D canvas harness and return JSON result."""
    if shutil.which("node") is None:
        pytest.skip("node is not installed in PATH")

    harness = (
        f"const src = {json.dumps(js_src)};\n"
        "const mod = await import('data:text/javascript;base64,' + Buffer.from(src).toString('base64'));\n"
        "function mkEl() {\n"
        "  const listeners = new Map();\n"
        "  return {\n"
        "    hidden: false, textContent: '', innerHTML: '', style: {}, dataset: {}, className: '', disabled: false, title: '',\n"
        "    addEventListener(k, fn) { listeners.set(k, fn); },\n"
        "    removeEventListener(k) { listeners.delete(k); },\n"
        "    dispatch(k, e = {}) { const fn = listeners.get(k); if (fn) fn(e); },\n"
        "    appendChild() {}, focus() {}, querySelectorAll() { return []; },\n"
        "    getBoundingClientRect() { return { left: 0, top: 0, width: 1120, height: 540 }; },\n"
        "  };\n"
        "}\n"
        "const grad = { addColorStop() {} };\n"
        "const ctx2d = new Proxy({}, {\n"
        "  get(_t, prop) {\n"
        "    if (prop === 'createLinearGradient' || prop === 'createRadialGradient') return () => grad;\n"
        "    if (prop === 'measureText') return (s) => ({ width: String(s).length * 7 });\n"
        "    return () => {};\n"
        "  },\n"
        "});\n"
        "let simNow = 1000; let rafCb = null;\n"
        "globalThis.performance = { now: () => simNow };\n"
        "globalThis.document = { createElement: () => mkEl() };\n"
        "const winListeners = new Map();\n"
        "globalThis.window = {\n"
        "  devicePixelRatio: 1,\n"
        "  addEventListener(k, fn) { winListeners.set(k, fn); },\n"
        "  removeEventListener(k) { winListeners.delete(k); },\n"
        "  requestAnimationFrame(cb) { rafCb = cb; return 1; },\n"
        "  cancelAnimationFrame() { rafCb = null; },\n"
        "};\n"
        "function step(frames = 1, ms = 33) {\n"
        "  for (let i = 0; i < frames; i += 1) { simNow += ms; if (rafCb) { const fn = rafCb; rafCb = null; fn(simNow); } }\n"
        "}\n"
        "const startBtn = mkEl(); const finishBtn = mkEl(); const dock = mkEl(); const rifleVarBtn = mkEl();\n"
        "const canvas = { ...mkEl(), width: 1120, height: 540, getContext: () => ctx2d };\n"
        "const els = { '[data-action=\"start\"]': startBtn, '[data-action=\"finish\"]': finishBtn, '[data-role=\"weapon-dock\"]': dock, '[data-action=\"rifle-variant\"]': rifleVarBtn };\n"
        "const shell = { ...mkEl(), querySelector: (sel) => els[sel] || mkEl() };\n"
        "const parentElement = { querySelector: (sel) => (sel === '.qa-shell' ? shell : sel === '.qa-canvas' ? canvas : null) };\n"
        "const emitted = [];\n"
        f"const cleanup = mod.default({{ data: {json.dumps(data)}, parentElement, setTriggerValue(name, val) {{ emitted.push({{ name, val }}); }} }});\n"
        "startBtn.dispatch('click');\n"
        "step(2);\n"
        f"{scenario_js}\n"
        "cleanup();\n"
        "console.log(JSON.stringify({ state: parentElement.__qcArcadeState, emitted }));\n"
    )
    proc = subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Node scenario failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _full_arsenal_payload(policy: str = "standard") -> dict:
    weapons = [w.model_dump(mode="json") for w in get_arcade_weapons(6, policy)]
    for entry in weapons:
        entry["short_label"] = get_arcade_dock_label(entry["weapon_id"], policy)
    return {
        "policy": policy,
        "rank_title": "Ace Auditor",
        "active_arcade_tier": 6,
        "max_unlocked_tier": 6,
        "high_score": 0,
        "muted": True,
        "reduced_motion": False,
        "weapons": weapons,
        "locker_weapons": weapons,
    }


class TestStandaloneArcadeJavaScript:
    """Syntax, zero-CDN hygiene, viewmodel, ADS-scope, and combat-juice checks for Arcade ESM JS."""

    def test_standalone_arcade_js_has_no_external_cdn_urls(self):
        assert "http://" not in STANDALONE_ARCADE_JS
        assert "https://" not in STANDALONE_ARCADE_JS

    def test_standalone_arcade_js_passes_node_esm_syntax_check(self):
        if shutil.which("node") is None:
            pytest.skip("node is not installed in PATH")

        script = (
            f"const src = {json.dumps(STANDALONE_ARCADE_JS)};\n"
            "const mod = await import('data:text/javascript;base64,' + Buffer.from(src).toString('base64'));\n"
            "if (typeof mod.default !== 'function') throw new Error('Missing default export');\n"
            "const cleanup = mod.default({ data: {}, parentElement: {}, setTriggerValue() {} });\n"
            "if (typeof cleanup !== 'function') throw new Error('Cleanup function not returned');\n"
            "cleanup();\n"
            "console.log('ARCADE_JS_OK');\n"
        )
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)

        assert proc.returncode == 0, f"Node ESM check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert "ARCADE_JS_OK" in proc.stdout

    def test_standalone_arcade_js_emits_round_complete_trigger_in_node(self):
        if shutil.which("node") is None:
            pytest.skip("node is not installed in PATH")

        harness = (
            f"const src = {json.dumps(STANDALONE_ARCADE_JS)};\n"
            "const mod = await import('data:text/javascript;base64,' + Buffer.from(src).toString('base64'));\n"
            "function mkEl() {\n"
            "  const listeners = new Map();\n"
            "  return {\n"
            "    hidden: false, textContent: '', innerHTML: '', style: {}, dataset: {}, className: '', disabled: false,\n"
            "    addEventListener(k, fn) { listeners.set(k, fn); },\n"
            "    removeEventListener(k) { listeners.delete(k); },\n"
            "    dispatch(k, e = {}) { const fn = listeners.get(k); if (fn) fn(e); },\n"
            "    appendChild() {}, focus() {}, querySelectorAll() { return []; },\n"
            "    getBoundingClientRect() { return { left: 0, top: 0, width: 880, height: 540 }; },\n"
            "  };\n"
            "}\n"
            "const startBtn = mkEl(); const finishBtn = mkEl(); const dock = mkEl();\n"
            "const canvas = { ...mkEl(), width: 880, height: 540, getContext: () => ({ setTransform() {} }) };\n"
            "const shell = { ...mkEl(), querySelector: (sel) => ({ '[data-action=\"start\"]': startBtn, '[data-action=\"finish\"]': finishBtn, '[data-role=\"weapon-dock\"]': dock }[sel] || mkEl()) };\n"
            "globalThis.document = { createElement: () => mkEl() };\n"
            "globalThis.window = { devicePixelRatio: 1, addEventListener() {}, removeEventListener() {} };\n"
            "const emitted = [];\n"
            "const parentElement = { querySelector: (sel) => (sel === '.qa-shell' ? shell : sel === '.qa-canvas' ? canvas : null) };\n"
            "const cleanup = mod.default({\n"
            "  data: { policy: 'standard', active_arcade_tier: 0, max_unlocked_tier: 0, high_score: 0, weapons: [{ tier: 0, weapon_id: 'pistol', display_name: 'Small Pistol', rank_title: 'Trainee' }] },\n"
            "  parentElement,\n"
            "  setTriggerValue(name, val) { emitted.push({ name, val }); },\n"
            "});\n"
            "startBtn.dispatch('click');\n"
            "finishBtn.dispatch('click');\n"
            "cleanup();\n"
            "if (emitted.length !== 1 || emitted[0].name !== 'arcade_round_complete') throw new Error('Expected arcade_round_complete trigger');\n"
            "const v = emitted[0].val;\n"
            "if (!v.round_id || v.wave_reached !== 1 || v.weapon_used !== 'pistol') throw new Error('Unexpected payload: ' + JSON.stringify(v));\n"
            "console.log('ARCADE_TRIGGER_OK');\n"
        )
        proc = subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True, check=False)

        assert proc.returncode == 0, f"Node runtime check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert "ARCADE_TRIGGER_OK" in proc.stdout

    def test_sniper_ads_scope_hides_hip_fire_weapon_completely_in_node(self):
        result = _run_arcade_node_scenario(
            _full_arsenal_payload("standard"),
            (
                "shell.dispatch('keydown', { key: '3' });\n"
                "step(1);\n"
                "const hipDrawn = parentElement.__qcArcadeState.hipWeaponDrawnLastFrame;\n"
                "canvas.dispatch('pointerdown', { clientX: 560, clientY: 220, button: 2 });\n"
                "step(1);\n"
                "parentElement.__qcArcadeState.hipDrawnBeforeScope = hipDrawn;\n"
            ),
        )
        st_snap = result["state"]

        assert st_snap["weaponId"] == "sniper"
        assert st_snap["hipDrawnBeforeScope"] is True
        assert st_snap["scoped"] is True
        assert st_snap["hipWeaponDrawnLastFrame"] is False

    @pytest.mark.parametrize("policy", ["standard", "non_violent"])
    def test_all_seven_weapons_and_rifle_variants_render_and_fire_cleanly_in_node(self, policy):
        result = _run_arcade_node_scenario(
            _full_arsenal_payload(policy),
            (
                "for (const slot of ['1', '2', '3', '4', '5', '6', '7']) {\n"
                "  shell.dispatch('keydown', { key: slot });\n"
                "  if (slot === '2') shell.dispatch('keydown', { key: 'v' });\n"
                "  step(1);\n"
                "  canvas.dispatch('pointerdown', { clientX: 560, clientY: 220, button: 0 });\n"
                "  canvas.dispatch('pointerup', { button: 0 });\n"
                "  step(4, 50);\n"
                "}\n"
            ),
        )
        st_snap = result["state"]

        assert st_snap["policy"] == policy
        assert st_snap["weaponId"] == "f35"
        assert st_snap["vfxCount"] >= 1
        assert st_snap["score"] > 0

    def test_combat_juice_emits_shake_tracer_casings_and_crit_popup_in_node(self):
        result = _run_arcade_node_scenario(
            _full_arsenal_payload("standard"),
            (
                "shell.dispatch('keydown', { key: '1' });\n"
                "step(1);\n"
                "const t1 = parentElement.__qcArcadeState.targets.find((t) => t.corrupted);\n"
                "canvas.dispatch('pointerdown', { clientX: t1.x, clientY: t1.y, button: 0 });\n"
                "canvas.dispatch('pointerup', { button: 0 });\n"
                "const afterPistol = { ...parentElement.__qcArcadeState };\n"
                "shell.dispatch('keydown', { key: '3' });\n"
                "step(18, 33);\n"
                "const t2 = parentElement.__qcArcadeState.targets.find((t) => t.corrupted);\n"
                "canvas.dispatch('pointerdown', { clientX: t2.x, clientY: t2.y, button: 2 });\n"
                "canvas.dispatch('pointerdown', { clientX: t2.x, clientY: t2.y, button: 0 });\n"
                "parentElement.__qcArcadeState.afterPistol = afterPistol;\n"
            ),
        )
        after_pistol = result["state"]["afterPistol"]

        assert after_pistol["shake"] > 0
        assert after_pistol["vfxCount"] >= 1
        assert after_pistol["casingCount"] >= 1
        assert "WAVE 1/5" in after_pistol["waveBannerText"]
        assert any(txt.startswith("+") for txt in after_pistol["floatTexts"])
        assert any("CRIT ×2!" in txt for txt in result["state"]["floatTexts"])

    def test_healthy_tissue_hit_emits_penalty_popup_and_resets_combo_in_node(self):
        result = _run_arcade_node_scenario(
            _full_arsenal_payload("standard"),
            (
                "const bad = parentElement.__qcArcadeState.targets.find((t) => t.corrupted);\n"
                "canvas.dispatch('pointerdown', { clientX: bad.x, clientY: bad.y, button: 0 });\n"
                "canvas.dispatch('pointerup', { button: 0 });\n"
                "const comboAfterCorrupted = parentElement.__qcArcadeState.combo;\n"
                "step(10, 33);\n"
                "const good = parentElement.__qcArcadeState.targets.find((t) => !t.corrupted);\n"
                "canvas.dispatch('pointerdown', { clientX: good.x, clientY: good.y, button: 0 });\n"
                "parentElement.__qcArcadeState.comboAfterCorrupted = comboAfterCorrupted;\n"
            ),
        )

        assert result["state"]["comboAfterCorrupted"] > 1
        assert result["state"]["combo"] == 1
        assert any("HEALTHY PENALTY!" in txt for txt in result["state"]["floatTexts"])

    def test_arcade_page_reexports_modular_arcade_assets(self):
        assert ARCADE_HTML is ASSETS_ARCADE_HTML
        assert ARCADE_CSS is ASSETS_ARCADE_CSS
        assert ARCADE_JS is ASSETS_ARCADE_JS
        assert STANDALONE_ARCADE_HTML is ARCADE_HTML
        assert STANDALONE_ARCADE_CSS is ARCADE_CSS
        assert STANDALONE_ARCADE_JS is ARCADE_JS

    def test_resolve_arcade_foley_uses_shared_audio_module_and_runs_in_node(self, monkeypatch):
        shared_stub = ModuleType("gamification.audio_foley")
        shared_stub.SHARED_AUDIO_FOLEY_JS = (
            "function createFoleySynth() {\n"
            "  let muted = false;\n"
            "  return { play() {}, setMuted(v) { muted = Boolean(v); }, isMuted: () => muted, destroy() {} };\n"
            "}\n"
        )
        monkeypatch.setitem(sys.modules, "gamification.audio_foley", shared_stub)

        resolved = _resolve_arcade_foley_js()
        built_js = build_arcade_js()

        assert "function createFoleySynth()" in resolved
        assert "function createFoleyEngine(initialMuted)" not in built_js
        result = _run_arcade_node_scenario(
            _full_arsenal_payload("standard"),
            "canvas.dispatch('pointerdown', { clientX: 560, clientY: 220, button: 0 }); step(2);\n",
            js_src=built_js,
        )
        assert result["state"]["phase"] == "playing"

    def test_resolve_arcade_foley_falls_back_when_shared_module_absent(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "gamification.audio_foley", None)

        resolved = _resolve_arcade_foley_js()
        built_js = build_arcade_js()

        assert "function createFoleyEngine(initialMuted)" in resolved
        assert "AudioContext" not in resolved
        payload = {**_full_arsenal_payload("standard"), "muted": False}
        result = _run_arcade_node_scenario(
            payload,
            (
                "shell.dispatch('keydown', { key: 'm' });\n"
                "shell.dispatch('keydown', { key: 'm' });\n"
                "shell.dispatch('keydown', { key: '3' });\n"
                "const bad = parentElement.__qcArcadeState.targets.find((t) => t.corrupted);\n"
                "canvas.dispatch('pointerdown', { clientX: bad.x, clientY: bad.y, button: 2 });\n"
                "canvas.dispatch('pointerdown', { clientX: bad.x, clientY: bad.y, button: 0 });\n"
                "canvas.dispatch('pointerup', { button: 0 });\n"
                "step(2);\n"
            ),
            js_src=built_js,
        )
        assert result["state"]["phase"] == "playing"
        assert result["state"]["score"] > 0

    def test_wave1_l_frontal_and_l_parietal_label_anchors_stay_well_separated_in_node(self):
        result = _run_arcade_node_scenario(
            _full_arsenal_payload("standard"),
            (
                "let minFrontalParietal = Infinity;\n"
                "let minAnyLabelPair = Infinity;\n"
                "for (let k = 0; k < 180; k += 1) {\n"
                "  step(2, 33);\n"
                "  const targets = parentElement.__qcArcadeState.targets;\n"
                "  const lf = targets.find((t) => t.label === 'L Frontal');\n"
                "  const lp = targets.find((t) => t.label === 'L Parietal');\n"
                "  const dFp = Math.hypot(lf.labelX - lp.labelX, lf.labelY - lp.labelY);\n"
                "  if (dFp < minFrontalParietal) minFrontalParietal = dFp;\n"
                "  for (let i = 0; i < targets.length; i += 1) {\n"
                "    for (let j = i + 1; j < targets.length; j += 1) {\n"
                "      const d = Math.hypot(targets[i].labelX - targets[j].labelX, targets[i].labelY - targets[j].labelY);\n"
                "      if (d < minAnyLabelPair) minAnyLabelPair = d;\n"
                "    }\n"
                "  }\n"
                "}\n"
                "parentElement.__qcArcadeState.minFrontalParietal = minFrontalParietal;\n"
                "parentElement.__qcArcadeState.minAnyLabelPair = minAnyLabelPair;\n"
            ),
        )

        assert result["state"]["minFrontalParietal"] >= 110.0
        assert result["state"]["minAnyLabelPair"] >= 105.0

    def test_all_five_waves_progress_and_render_frames_cleanly_in_node(self):
        result = _run_arcade_node_scenario(
            _full_arsenal_payload("standard"),
            (
                "const wavesSeen = new Set([parentElement.__qcArcadeState.wave]);\n"
                "shell.dispatch('keydown', { key: '7' });\n"
                "for (let guard = 0; guard < 12 && parentElement.__qcArcadeState.wave < 5; guard += 1) {\n"
                "  step(1, 33);\n"
                "  const t = parentElement.__qcArcadeState.targets.find((x) => x.corrupted);\n"
                "  if (t) {\n"
                "    canvas.dispatch('pointerdown', { clientX: t.x, clientY: t.y, button: 0 });\n"
                "    canvas.dispatch('pointerup', { button: 0 });\n"
                "  }\n"
                "  step(60, 40);\n"
                "  step(260, 50);\n"
                "  wavesSeen.add(parentElement.__qcArcadeState.wave);\n"
                "}\n"
                "step(5, 33);\n"
                "parentElement.__qcArcadeState.wavesSeen = Array.from(wavesSeen);\n"
            ),
        )

        assert result["state"]["wavesSeen"] == [1, 2, 3, 4, 5]
        assert result["state"]["bossHp"] is not None
        assert result["state"]["bossHp"] > 0

    def test_arcade_js_wires_threejs_glb_ads_pointer_lock_and_tactical_menu(self):
        assert "GLTFLoader" in STANDALONE_ARCADE_JS
        assert "brain_atlas_glb" in STANDALONE_ARCADE_JS
        assert "requestPointerLock" in STANDALONE_ARCADE_JS
        assert "adsBlend" in STANDALONE_ARCADE_JS
        assert "sniperZoom" in STANDALONE_ARCADE_JS
        assert "return_to_qc" in STANDALONE_ARCADE_JS
        assert 'data-role="menu-drawer"' in STANDALONE_ARCADE_HTML
        assert 'data-role="gl-canvas"' in STANDALONE_ARCADE_HTML

    def test_threejs_3d_arcade_path_boots_and_runs_with_real_three_module_in_node(self, tmp_path):
        if shutil.which("node") is None:
            pytest.skip("node is not installed in PATH")

        three_bundle = Path(__file__).resolve().parents[1] / "static" / "gamification" / "three.module.min.js"
        three_uri = three_bundle.resolve().as_uri()
        arcade_mjs = tmp_path / "arcade.mjs"
        three_wrap = tmp_path / "three_wrap.mjs"
        gltf_wrap = tmp_path / "gltf_wrap.mjs"

        arcade_mjs.write_text(STANDALONE_ARCADE_JS, encoding="utf-8")
        three_wrap.write_text(
            f"export * from {json.dumps(three_uri)};\n"
            "export class WebGLRenderer {\n"
            "  constructor() { this.toneMapping = 0; this.toneMappingExposure = 1; this.outputColorSpace = ''; }\n"
            "  setPixelRatio() {} setSize() {} render() {} dispose() {}\n"
            "}\n",
            encoding="utf-8",
        )
        gltf_wrap.write_text(
            f"import * as THREE from {json.dumps(three_uri)};\n"
            "export class GLTFLoader {\n"
            "  load(_url, onLoad) {\n"
            "    const root = new THREE.Group();\n"
            "    ['roi_003', 'roi_005', 'roi_125', 'roi_215', 'roi_231'].forEach((name, idx) => {\n"
            "      const m = new THREE.Mesh(new THREE.SphereGeometry(12, 8, 6), new THREE.MeshStandardMaterial());\n"
            "      m.name = name;\n"
            "      m.position.set((idx - 2) * 20, 0, 0);\n"
            "      root.add(m);\n"
            "    });\n"
            "    onLoad({ scene: root });\n"
            "  }\n"
            "}\n",
            encoding="utf-8",
        )

        payload = _full_arsenal_payload("standard")
        payload["asset_urls"] = {
            "three_js": three_wrap.resolve().as_uri(),
            "gltf_loader_js": gltf_wrap.resolve().as_uri(),
            "brain_atlas_glb": "/app/static/gamification/brain_atlas.glb",
        }
        payload["atlas_orientation"] = {"rotation_euler_xyz_rad": [-1.5707963267948966, 0.0, 0.0]}
        payload["subcortical_rois"] = ["roi_215", "roi_231"]
        payload["arcade_roi_waves"] = build_arcade_roi_waves()

        harness = (
            f"import initArcade from {json.dumps(arcade_mjs.resolve().as_uri())};\n"
            f"const data = {json.dumps(payload)};\n"
            "const docListeners = new Map();\n"
            "function mkEl() {\n"
            "  const listeners = new Map();\n"
            "  return {\n"
            "    hidden: false, textContent: '', innerHTML: '', style: {}, dataset: {}, className: '', disabled: false, title: '', value: '1.0',\n"
            "    addEventListener(k, fn) { listeners.set(k, fn); },\n"
            "    removeEventListener(k) { listeners.delete(k); },\n"
            "    dispatch(k, e = {}) { const fn = listeners.get(k); if (fn) fn(e); },\n"
            "    appendChild() {}, focus() {}, querySelectorAll() { return []; },\n"
            "    requestPointerLock() { globalThis.document.pointerLockElement = this; docListeners.get('pointerlockchange')?.(); },\n"
            "    getBoundingClientRect() { return { left: 0, top: 0, width: 1120, height: 580 }; },\n"
            "  };\n"
            "}\n"
            "const grad = { addColorStop() {} };\n"
            "const ctx2d = new Proxy({}, {\n"
            "  get(_t, prop) {\n"
            "    if (prop === 'createLinearGradient' || prop === 'createRadialGradient') return () => grad;\n"
            "    if (prop === 'measureText') return (s) => ({ width: String(s).length * 7 });\n"
            "    return () => {};\n"
            "  },\n"
            "});\n"
            "let simNow = 1000; let rafCb = null;\n"
            "globalThis.performance = { now: () => simNow };\n"
            "globalThis.document = {\n"
            "  pointerLockElement: null, createElement: () => mkEl(),\n"
            "  addEventListener(k, fn) { docListeners.set(k, fn); },\n"
            "  removeEventListener(k) { docListeners.delete(k); },\n"
            "  exitPointerLock() { this.pointerLockElement = null; docListeners.get('pointerlockchange')?.(); },\n"
            "};\n"
            "globalThis.window = {\n"
            "  devicePixelRatio: 1, WebGL2RenderingContext: function WebGL2RenderingContext() {},\n"
            "  location: { origin: 'http://localhost:8501', href: 'http://localhost:8501/' },\n"
            "  addEventListener() {}, removeEventListener() {},\n"
            "  requestAnimationFrame(cb) { rafCb = cb; return 1; }, cancelAnimationFrame() { rafCb = null; },\n"
            "};\n"
            "function step(n = 1, ms = 33) { for (let i = 0; i < n; i += 1) { simNow += ms; if (rafCb) { const fn = rafCb; rafCb = null; fn(simNow); } } }\n"
            "const startBtn = mkEl(), glCanvas = mkEl(), stageEl = mkEl(), lockBtn = mkEl(), menuBtn = mkEl(), sens = mkEl(), retBtn = mkEl();\n"
            "const canvas = { ...mkEl(), width: 1120, height: 580, getContext: () => ctx2d };\n"
            "const els = { '[data-role=\"stage\"]': stageEl, '[data-role=\"gl-canvas\"]': glCanvas, '[data-action=\"start\"]': startBtn,\n"
            "  '[data-action=\"pointer-lock\"]': lockBtn, '[data-action=\"menu-toggle\"]': menuBtn,\n"
            "  '[data-role=\"sensitivity-slider\"]': sens, '[data-action=\"return-to-qc\"]': retBtn };\n"
            "const shell = { ...mkEl(), querySelector: (sel) => els[sel] || mkEl() };\n"
            "const parentElement = { querySelector: (sel) => (sel === '.qa-shell' ? shell : sel === '.qa-canvas' ? canvas : null) };\n"
            "const emitted = [];\n"
            "const cleanup = initArcade({ data, parentElement, setTriggerValue(name, val) { emitted.push({ name, val }); } });\n"
            "await new Promise((r) => setTimeout(r, 80));\n"
            "startBtn.dispatch('click');\n"
            "lockBtn.dispatch('click');\n"
            "shell.dispatch('keydown', { key: '3' });\n"
            "shell.dispatch('keydown', { key: 'f' });\n"
            "canvas.dispatch('pointerdown', { clientX: 560, clientY: 290, button: 2 });\n"
            "step(4, 40);\n"
            "const scopedSnap = { ...parentElement.__qcArcadeState };\n"
            "menuBtn.dispatch('click');\n"
            "sens.dispatch('input', { target: { value: '1.6' } });\n"
            "retBtn.dispatch('click');\n"
            "const finalSnap = { ...parentElement.__qcArcadeState };\n"
            "cleanup();\n"
            "console.log(JSON.stringify({ scopedSnap, finalSnap, emitted }));\n"
        )
        proc = subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"3D Node check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        assert out["scopedSnap"]["rendererMode"] == "three_3d"
        assert out["scopedSnap"]["scoped"] is True
        assert out["scopedSnap"]["sniperZoom"] == 8.0
        assert out["scopedSnap"]["adsBlend"] > 0.5
        assert out["scopedSnap"]["hipWeaponDrawnLastFrame"] is False
        assert out["finalSnap"]["sensitivity"] == pytest.approx(1.6)
        assert any(e["name"] == "arcade_action" and e["val"]["action"] == "return_to_qc" for e in out["emitted"])

    def test_shadow_dom_pointer_lock_instant_lmb_fire_pmrem_env_and_glb_normals_in_node(self, tmp_path):
        if shutil.which("node") is None:
            pytest.skip("node is not installed in PATH")

        three_bundle = Path(__file__).resolve().parents[1] / "static" / "gamification" / "three.module.min.js"
        three_uri = three_bundle.resolve().as_uri()
        arcade_mjs = tmp_path / "arcade_shadow.mjs"
        three_wrap = tmp_path / "three_env_wrap.mjs"
        gltf_wrap = tmp_path / "gltf_nonorm_wrap.mjs"

        arcade_mjs.write_text(STANDALONE_ARCADE_JS, encoding="utf-8")
        three_wrap.write_text(
            f"export * from {json.dumps(three_uri)};\n"
            "export class PMREMGenerator {\n"
            "  constructor() { globalThis.__pmremCreated = true; }\n"
            "  compileEquirectangularShader() {}\n"
            "  fromScene(scn) { globalThis.__envPanelCount = scn.children.length; return { texture: { isStudioEnv: true }, dispose() {} }; }\n"
            "  dispose() {}\n"
            "}\n"
            "export class WebGLRenderer {\n"
            "  constructor() { this.toneMapping = 0; this.toneMappingExposure = 1; this.outputColorSpace = ''; this.autoClear = true; }\n"
            "  setPixelRatio() {} setSize() {} clear() {} clearDepth() {} render() {} dispose() {}\n"
            "  getRenderTarget() { return null; } setRenderTarget() {}\n"
            "}\n",
            encoding="utf-8",
        )
        gltf_wrap.write_text(
            f"import * as THREE from {json.dumps(three_uri)};\n"
            "export class GLTFLoader {\n"
            "  load(_url, onLoad) {\n"
            "    const root = new THREE.Group();\n"
            "    const geo = new THREE.SphereGeometry(12, 8, 6);\n"
            "    geo.deleteAttribute('normal');\n"
            "    const m = new THREE.Mesh(geo, new THREE.MeshStandardMaterial());\n"
            "    m.name = 'roi_003';\n"
            "    globalThis.__roiMesh = m;\n"
            "    root.add(m);\n"
            "    onLoad({ scene: root });\n"
            "  }\n"
            "}\n",
            encoding="utf-8",
        )

        payload = _full_arsenal_payload("standard")
        payload["asset_urls"] = {
            "three_js": three_wrap.resolve().as_uri(),
            "gltf_loader_js": gltf_wrap.resolve().as_uri(),
            "brain_atlas_glb": "/app/static/gamification/brain_atlas.glb",
        }
        payload["atlas_orientation"] = {"rotation_euler_xyz_rad": [-1.5707963267948966, 0.0, 0.0]}
        payload["subcortical_rois"] = ["roi_215", "roi_231"]
        payload["arcade_roi_waves"] = build_arcade_roi_waves()

        harness = (
            f"import initArcade from {json.dumps(arcade_mjs.resolve().as_uri())};\n"
            f"const data = {json.dumps(payload)};\n"
            "const docListeners = new Map();\n"
            "const shadowListeners = new Map();\n"
            "const shadowHost = { tagName: 'DIV' };\n"
            "const shadowRoot = {\n"
            "  pointerLockElement: null,\n"
            "  addEventListener(k, fn) { shadowListeners.set(k, fn); },\n"
            "  removeEventListener(k) { shadowListeners.delete(k); },\n"
            "};\n"
            "function mkEl() {\n"
            "  const listeners = new Map();\n"
            "  return {\n"
            "    hidden: false, textContent: '', innerHTML: '', style: {}, dataset: {}, className: '', disabled: false, title: '', value: '1.0',\n"
            "    addEventListener(k, fn) { listeners.set(k, fn); },\n"
            "    removeEventListener(k) { listeners.delete(k); },\n"
            "    dispatch(k, e = {}) { const fn = listeners.get(k); if (fn) fn(e); },\n"
            "    appendChild() {}, focus() {}, querySelectorAll() { return []; },\n"
            "    getRootNode() { return shadowRoot; },\n"
            "    requestPointerLock() {\n"
            "      // W3C Shadow DOM retargeting: document sees shadowHost, shadowRoot sees stage\n"
            "      globalThis.document.pointerLockElement = shadowHost;\n"
            "      shadowRoot.pointerLockElement = this;\n"
            "      docListeners.get('pointerlockchange')?.();\n"
            "    },\n"
            "    getBoundingClientRect() { return { left: 0, top: 0, width: 1120, height: 580 }; },\n"
            "  };\n"
            "}\n"
            "const grad = { addColorStop() {} };\n"
            "const ctx2d = new Proxy({}, {\n"
            "  get(_t, prop) {\n"
            "    if (prop === 'createLinearGradient' || prop === 'createRadialGradient') return () => grad;\n"
            "    if (prop === 'measureText') return (s) => ({ width: String(s).length * 7 });\n"
            "    return () => {};\n"
            "  },\n"
            "});\n"
            "let simNow = 1000; let rafCb = null;\n"
            "globalThis.performance = { now: () => simNow };\n"
            "globalThis.document = {\n"
            "  pointerLockElement: null, createElement: () => mkEl(),\n"
            "  addEventListener(k, fn) { docListeners.set(k, fn); },\n"
            "  removeEventListener(k) { docListeners.delete(k); },\n"
            "  exitPointerLock() {\n"
            "    this.pointerLockElement = null;\n"
            "    shadowRoot.pointerLockElement = null;\n"
            "    docListeners.get('pointerlockchange')?.();\n"
            "  },\n"
            "};\n"
            "globalThis.window = {\n"
            "  devicePixelRatio: 1, WebGL2RenderingContext: function WebGL2RenderingContext() {},\n"
            "  location: { origin: 'http://localhost:8501', href: 'http://localhost:8501/' },\n"
            "  addEventListener() {}, removeEventListener() {},\n"
            "  requestAnimationFrame(cb) { rafCb = cb; return 1; }, cancelAnimationFrame() { rafCb = null; },\n"
            "};\n"
            "function step(n = 1, ms = 33) { for (let i = 0; i < n; i += 1) { simNow += ms; if (rafCb) { const fn = rafCb; rafCb = null; fn(simNow); } } }\n"
            "const startBtn = mkEl(), glCanvas = mkEl(), stageEl = mkEl(), lockBtn = mkEl();\n"
            "const canvas = { ...mkEl(), width: 1120, height: 580, getContext: () => ctx2d };\n"
            "const els = { '[data-role=\"stage\"]': stageEl, '[data-role=\"gl-canvas\"]': glCanvas, '[data-action=\"start\"]': startBtn, '[data-action=\"pointer-lock\"]': lockBtn };\n"
            "const shell = { ...mkEl(), querySelector: (sel) => els[sel] || mkEl() };\n"
            "const parentElement = { querySelector: (sel) => (sel === '.qa-shell' ? shell : sel === '.qa-canvas' ? canvas : null) };\n"
            "const cleanup = initArcade({ data, parentElement, setTriggerValue() {} });\n"
            "await new Promise((r) => setTimeout(r, 80));\n"
            "startBtn.dispatch('click');\n"
            "step(2, 33);\n"
            "// 1. Hovering mouse aims FPS camera without Pointer Lock, and LMB fires immediately (never swallowed!)\n"
            "canvas.dispatch('pointermove', { clientX: 760, clientY: 220, target: canvas });\n"
            "step(1, 16);\n"
            "const yawAfterHover = parentElement.__qcArcadeState.camYaw;\n"
            "canvas.dispatch('pointerdown', { clientX: 760, clientY: 220, button: 0, target: canvas });\n"
            "canvas.dispatch('pointerup', { button: 0 });\n"
            "const shotsUnlocked = parentElement.__qcArcadeState.shotsFired;\n"
            "// 2. Press L key to toggle Shadow DOM Pointer Lock on & verify Shadow DOM detection\n"
            "shell.dispatch('keydown', { key: 'l' });\n"
            "const lockedViaShadowDom = parentElement.__qcArcadeState.pointerLocked;\n"
            "// 3. Locked mouse-look & LMB shot routed directly to stageEl (W3C Pointer Lock behavior)\n"
            "simNow += 300;\n"
            "stageEl.dispatch('pointermove', { movementX: 40, movementY: -20, target: stageEl });\n"
            "step(1, 16);\n"
            "const yawAfterLockedMove = parentElement.__qcArcadeState.camYaw;\n"
            "stageEl.dispatch('pointerdown', { button: 0, target: stageEl });\n"
            "const shotsLocked = parentElement.__qcArcadeState.shotsFired;\n"
            "// 4. Press L key again to release Pointer Lock cleanly\n"
            "shell.dispatch('keydown', { key: 'L' });\n"
            "const lockedAfterRelease = parentElement.__qcArcadeState.pointerLocked;\n"
            "const envActive = parentElement.__qcArcadeState.envMapActive;\n"
            "const hasComputedNormals = Boolean(globalThis.__roiMesh?.geometry?.attributes?.normal);\n"
            "cleanup();\n"
            "console.log(JSON.stringify({ yawAfterHover, yawAfterLockedMove, shotsUnlocked, lockedViaShadowDom, shotsLocked, lockedAfterRelease, envActive, pmrem: Boolean(globalThis.__pmremCreated), envPanels: globalThis.__envPanelCount || 0, hasComputedNormals }));\n"
        )
        proc = subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"Shadow DOM / PMREM Node check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        assert out["yawAfterHover"] < 0
        assert out["yawAfterLockedMove"] < out["yawAfterHover"]
        assert out["shotsUnlocked"] == 1
        assert out["lockedViaShadowDom"] is True
        assert out["shotsLocked"] == 2
        assert out["lockedAfterRelease"] is False
        assert out["pmrem"] is True
        assert out["envPanels"] >= 7
        assert out["envActive"] is True
        assert out["hasComputedNormals"] is True

    def test_hero_brain_scale_visible_3d_gloved_hands_and_single_line_hud_in_node(self, tmp_path):
        if shutil.which("node") is None:
            pytest.skip("node is not installed in PATH")

        # Single-line lock-hint CSS contract
        assert ".qa-lock-hint" in STANDALONE_ARCADE_CSS
        assert "white-space: nowrap;" in STANDALONE_ARCADE_CSS

        three_bundle = Path(__file__).resolve().parents[1] / "static" / "gamification" / "three.module.min.js"
        three_uri = three_bundle.resolve().as_uri()
        arcade_mjs = tmp_path / "arcade_hands.mjs"
        three_wrap = tmp_path / "three_hands_wrap.mjs"
        gltf_wrap = tmp_path / "gltf_hands_wrap.mjs"

        arcade_mjs.write_text(STANDALONE_ARCADE_JS, encoding="utf-8")
        three_wrap.write_text(
            f"export * from {json.dumps(three_uri)};\n"
            "export class WebGLRenderer {\n"
            "  constructor() { this.toneMapping = 0; this.toneMappingExposure = 1; this.outputColorSpace = ''; this.autoClear = true; }\n"
            "  setPixelRatio() {} setSize() {} clear() {} clearDepth() {} render() {} dispose() {}\n"
            "}\n",
            encoding="utf-8",
        )
        gltf_wrap.write_text(
            f"import * as THREE from {json.dumps(three_uri)};\n"
            "export class GLTFLoader {\n"
            "  load(_url, onLoad) {\n"
            "    const root = new THREE.Group();\n"
            "    const m = new THREE.Mesh(new THREE.BoxGeometry(138.64, 173.85, 127.6), new THREE.MeshStandardMaterial());\n"
            "    m.name = 'dk_lh_superiorparietal';\n"
            "    root.add(m);\n"
            "    globalThis.__glbRoot = root;\n"
            "    onLoad({ scene: root });\n"
            "  }\n"
            "}\n",
            encoding="utf-8",
        )

        payload = _full_arsenal_payload("standard")
        payload["asset_urls"] = {
            "three_js": three_wrap.resolve().as_uri(),
            "gltf_loader_js": gltf_wrap.resolve().as_uri(),
            "brain_atlas_glb": "/app/static/gamification/brain_atlas.glb",
        }
        payload["atlas_orientation"] = {"rotation_euler_xyz_rad": [-1.5707963267948966, 0.0, 0.0]}
        payload["subcortical_rois"] = ["roi_215", "roi_231"]
        payload["arcade_roi_waves"] = build_arcade_roi_waves()

        harness = (
            f"import initArcade from {json.dumps(arcade_mjs.resolve().as_uri())};\n"
            f"const data = {json.dumps(payload)};\n"
            "function mkEl() {\n"
            "  const listeners = new Map();\n"
            "  return {\n"
            "    hidden: false, textContent: '', innerHTML: '', style: {}, dataset: {}, className: '', disabled: false, title: '', value: '1.0',\n"
            "    addEventListener(k, fn) { listeners.set(k, fn); },\n"
            "    removeEventListener(k) { listeners.delete(k); },\n"
            "    dispatch(k, e = {}) { const fn = listeners.get(k); if (fn) fn(e); },\n"
            "    appendChild() {}, focus() {}, querySelectorAll() { return []; },\n"
            "    getBoundingClientRect() { return { left: 0, top: 0, width: 978, height: 580 }; },\n"
            "  };\n"
            "}\n"
            "const bannerDraws = [];\n"
            "const grad = { addColorStop() {} };\n"
            "const ctx2d = new Proxy({}, {\n"
            "  get(_t, prop) {\n"
            "    if (prop === 'createLinearGradient' || prop === 'createRadialGradient') return () => grad;\n"
            "    if (prop === 'measureText') return (s) => ({ width: String(s).length * 7 });\n"
            "    if (prop === 'fillText') return (txt, x, y) => { bannerDraws.push({ txt: String(txt), x, y }); };\n"
            "    return () => {};\n"
            "  },\n"
            "});\n"
            "let simNow = 1000; let rafCb = null;\n"
            "const winListeners = new Map();\n"
            "globalThis.performance = { now: () => simNow };\n"
            "globalThis.document = { pointerLockElement: null, createElement: () => mkEl(), addEventListener() {}, removeEventListener() {} };\n"
            "globalThis.window = {\n"
            "  devicePixelRatio: 1, WebGL2RenderingContext: function WebGL2RenderingContext() {},\n"
            "  location: { origin: 'http://localhost:8501', href: 'http://localhost:8501/' },\n"
            "  addEventListener(k, fn) { winListeners.set(k, fn); }, removeEventListener(k) { winListeners.delete(k); },\n"
            "  requestAnimationFrame(cb) { rafCb = cb; return 1; }, cancelAnimationFrame() { rafCb = null; },\n"
            "};\n"
            "function step(n = 1, ms = 33) { for (let i = 0; i < n; i += 1) { simNow += ms; if (rafCb) { const fn = rafCb; rafCb = null; fn(simNow); } } }\n"
            "const startBtn = mkEl(), glCanvas = mkEl(), stageEl = mkEl();\n"
            "const canvas = { ...mkEl(), width: 978, height: 580, getContext: () => ctx2d };\n"
            "const els = { '[data-role=\"stage\"]': stageEl, '[data-role=\"gl-canvas\"]': glCanvas, '[data-action=\"start\"]': startBtn };\n"
            "const shell = { ...mkEl(), querySelector: (sel) => els[sel] || mkEl() };\n"
            "const parentElement = { querySelector: (sel) => (sel === '.qa-shell' ? shell : sel === '.qa-canvas' ? canvas : null) };\n"
            "const cleanup = initArcade({ data, parentElement, setTriggerValue() {} });\n"
            "await new Promise((r) => setTimeout(r, 80));\n"
            "startBtn.dispatch('click');\n"
            "step(2, 33);\n"
            "const hipHands = {};\n"
            "const adsHands = {};\n"
            "const checks = [\n"
            "  ['pistol', ['1']], ['rifle_m15', ['2']], ['rifle_ak47', ['2', 'v']],\n"
            "  ['sniper', ['3']], ['bazooka', ['4']], ['tank', ['5']], ['torpedo', ['6']], ['f35', ['7']],\n"
            "];\n"
            "for (const [label, keys] of checks) {\n"
            "  for (const k of keys) shell.dispatch('keydown', { key: k });\n"
            "  step(2, 33);\n"
            "  hipHands[label] = parentElement.__qcArcadeState.vmHands;\n"
            "  canvas.dispatch('pointerdown', { clientX: 489, clientY: 290, button: 2 });\n"
            "  step(12, 40);\n"
            "  adsHands[label] = { hands: parentElement.__qcArcadeState.vmHands, hipDrawn: parentElement.__qcArcadeState.hipWeaponDrawnLastFrame };\n"
            "  winListeners.get('pointerup')?.({ button: 2 });\n"
            "  step(12, 40);\n"
            "}\n"
            "bannerDraws.length = 0;\n"
            "shell.dispatch('keydown', { key: '1' });\n"
            "step(1, 33);\n"
            "const out = {\n"
            "  brainNormRadius: parentElement.__qcArcadeState.brainNormRadius,\n"
            "  brainWorldY: parentElement.__qcArcadeState.brainWorldY,\n"
            "  glbScale: globalThis.__glbRoot ? globalThis.__glbRoot.scale.x : 0,\n"
            "  hipHands,\n"
            "  adsHands,\n"
            "  bannerDraws,\n"
            "};\n"
            "cleanup();\n"
            "console.log(JSON.stringify(out));\n"
        )
        proc = subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"Hero brain & 3D hands check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        out = json.loads(proc.stdout.strip().splitlines()[-1])

        # 1. Heroic ~1.28x 3D brain scale (1.90 vs old 1.48) with generous pedestal elevation
        assert out["brainNormRadius"] == pytest.approx(1.90)
        assert out["glbScale"] > 0.0145  # 1.90 / 128.18 ~= 0.01482 (vs old 1.48 / 128.18 ~= 0.01155)
        assert out["brainWorldY"] >= 0.16

        # 2. Every weapon shows both sculpted gloved hands strictly inside 978x580 in hip-fire
        for wname, hands in out["hipHands"].items():
            assert len(hands) == 2, f"{wname} should have 2 gloved hands"
            for h in hands:
                assert h["visible"] is True, f"{wname} hand not visible in hip-fire"
                assert 500.0 <= h["x"] <= 950.0, f"{wname} hand x={h['x']} outside lower-right bay"
                assert 360.0 <= h["y"] <= 565.0, f"{wname} hand y={h['y']} cropped or blocking crosshair"

        # 3. In ADS, AWP hides weapon+hands cleanly behind scope; other weapons keep hands clear below sightline (y=290)
        assert out["adsHands"]["sniper"]["hipDrawn"] is False
        for wname in ("pistol", "rifle_m15", "rifle_ak47", "bazooka", "tank", "torpedo", "f35"):
            for h in out["adsHands"][wname]["hands"]:
                assert h["y"] >= 390.0, f"{wname} ADS hand y={h['y']} intrudes into sightline"

        # 4. Toast banner stacks cleanly below Wave banner without colliding with hero brain
        wave_texts = [d for d in out["bannerDraws"] if "WAVE 1/5" in d["txt"]]
        toast_texts = [d for d in out["bannerDraws"] if "EQUIPPED:" in d["txt"]]
        assert toast_texts, "Expected upper-center feedback toast banner draw"
        assert toast_texts[0]["y"] < 140.0
        if wave_texts:
            assert toast_texts[0]["y"] > wave_texts[0]["y"] + 40.0


class TestPlaceholderPlugins:
    """Single-logic tests verifying the 3 clean placeholder plugins on the Plugin API."""

    @pytest.mark.parametrize(
        ("plugin_cls", "expected_id", "module_spec"),
        [
            (NeuroRunnerPlugin, "neuro_runner", "gamification.plugins.neuro_runner:NeuroRunnerPlugin"),
            (SynapseDeckPlugin, "synapse_deck", "gamification.plugins.synapse_deck:SynapseDeckPlugin"),
            (CortexReconPlugin, "cortex_recon", "gamification.plugins.cortex_recon:CortexReconPlugin"),
        ],
    )
    def test_placeholder_plugin_satisfies_protocol_and_dynamic_registry_load(self, plugin_cls, expected_id, module_spec):
        loaded = PluginRegistry().load(module_spec)

        assert isinstance(loaded, plugin_cls)
        assert isinstance(loaded, GamificationPlugin)
        assert loaded.metadata.plugin_id == expected_id
        assert SlotId.SIDE_PANEL_RIGHT in loaded.metadata.supported_slots

    def test_neuro_runner_freesurfer_lobe_lanes_and_single_highway_actions(self):
        plugin = NeuroRunnerPlugin()
        fs_ctx = RenderContext(
            slot=SlotId.SIDE_PANEL_RIGHT,
            session_id="s1",
            item_token="itm_fs",
            qc_task="FS_surface_workflow",
            targets=(TargetDescriptor(target_id="L temp pole", label="Left Temporal Pole", kind="cortical", hemisphere="L", lobe="temporal"),),
        )
        assert len(FREESURFER_LOBE_LANES) == 6
        assert len(HIGHWAY_3_LANES) == 3

        lobe_effect = plugin.select_lobe_lane(fs_ctx, "temporal")
        assert len(lobe_effect.actions) == 1
        assert isinstance(lobe_effect.actions[0], FlagRegionAction)
        assert lobe_effect.actions[0].target_id == "L temp pole"

        clear_effect = plugin.select_lobe_lane(fs_ctx, "all_clear")
        assert isinstance(clear_effect.actions[0], CommitAndNavigateAction)
        assert clear_effect.actions[0].explicit_all_clear is True

        single_ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1", item_token="itm_raw", qc_task="anat_wf_qc")
        fail_effect = plugin.select_highway_lane(single_ctx, "FAIL")
        assert isinstance(fail_effect.actions[0], SetRatingAction)
        assert fail_effect.actions[0].rating == "FAIL"

    def test_synapse_deck_verdict_cards_and_combo_event_handling(self):
        plugin = SynapseDeckPlugin()
        ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1", item_token="itm_1", qc_task="anat_wf_qc")

        uncertain_effect = plugin.play_verdict_card(ctx, "UNCERTAIN")
        assert isinstance(uncertain_effect.actions[0], SetRatingAction)
        assert uncertain_effect.actions[0].rating == "UNCERTAIN"

        pass_effect = plugin.play_verdict_card(ctx, "PASS")
        assert isinstance(pass_effect.actions[0], SetRatingAction)
        assert isinstance(pass_effect.actions[1], CommitAndNavigateAction)

        plugin.on_rating_submitted(RatingSubmittedEvent(session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", final_qc="PASS"))
        plugin.on_sentinel_evaluated(SentinelEvaluatedEvent(session_id="s1", item_token="itm_2", qc_task="anat_wf_qc", outcome="EXACT_PASS"))
        snap = plugin.get_telemetry_snapshot()
        assert snap["combo"] == 3
        assert snap["score"] == 60

        plugin.on_sentinel_evaluated(SentinelEvaluatedEvent(session_id="s1", item_token="itm_3", qc_task="anat_wf_qc", outcome="MISS"))
        assert plugin.get_telemetry_snapshot()["combo"] == 0

    def test_cortex_recon_stamps_and_connectome_progress(self):
        plugin = CortexReconPlugin()
        ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", total_items=10)

        quarantine_effect = plugin.apply_stamp(ctx, "QUARANTINE")
        assert isinstance(quarantine_effect.actions[0], SetRatingAction)
        assert quarantine_effect.actions[0].rating == "FAIL"

        approved_effect = plugin.apply_stamp(ctx, "APPROVED")
        assert isinstance(approved_effect.actions[0], SetRatingAction)
        assert approved_effect.actions[0].rating == "PASS"
        assert isinstance(approved_effect.actions[1], CommitAndNavigateAction)

        plugin.on_rating_submitted(RatingSubmittedEvent(session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", final_qc="PASS"))
        plugin.on_rating_submitted(RatingSubmittedEvent(session_id="s1", item_token="itm_2", qc_task="anat_wf_qc", final_qc="FAIL"))
        snap = plugin.get_telemetry_snapshot()
        assert snap["nodes_mapped"] == 2
        assert snap["stamps_applied"] == 2

    @pytest.mark.parametrize(
        ("plugin_cls", "expected_note"),
        [
            (NeuroRunnerPlugin, RUNNER_NOTE),
            (SynapseDeckPlugin, DECK_NOTE),
            (CortexReconPlugin, RECON_NOTE),
        ],
    )
    def test_placeholder_plugins_render_side_panel_and_handle_host_events_cleanly(self, plugin_cls, expected_note):
        host = GamificationHost(plugin_cls())
        ui = _FakeUI()
        ctx = RenderContext(slot=SlotId.SIDE_PANEL_RIGHT, session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", total_items=5)

        host.dispatch_event(ItemLoadedEvent(session_id="s1", item_token="itm_1", qc_task="anat_wf_qc"))
        host.dispatch_event(RegionFlaggedEvent(session_id="s1", item_token="itm_1", qc_task="anat_wf_qc", target_id="Motion"))
        host.dispatch_event(NavigationEvent(session_id="s1", from_item_token="itm_1", to_item_token="itm_2", direction="next"))
        host.render_slot(ctx, container=ui)

        assert host.warnings == ()
        assert expected_note in ui.captions
