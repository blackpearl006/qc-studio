"""Unit tests for Standalone Arcade Mode ("Artifact Outbreak") and placeholder plugins."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from gamification.actions import CommitAndNavigateAction, FlagRegionAction, SetRatingAction
from gamification.arsenal import ARSENAL_TIERS, get_arcade_weapons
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
    build_demotion_notice,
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
