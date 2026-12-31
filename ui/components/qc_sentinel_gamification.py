"""Sentinel, gamification, voice-note, undo-stack, and hotkey/plugin action helpers for QC Viewer.

Extracted from ``ui/components/qc_viewer.py`` to keep core image/rating/pagination
rendering cleanly decoupled from Sentinel calibration probes, gamification slots,
Walkie-Talkie voice routing, and Tier-2 action/hotkey dispatch.

All runtime Streamlit / viewer collaborator lookups resolve through ``components.qc_viewer``
so existing monkeypatches and ``patch("components.qc_viewer....")`` targets continue
to intercept calls transparently.
"""

from __future__ import annotations

import base64
import inspect
import re
import time
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from constants import ERROR_MESSAGES, MESSAGES, SESSION_KEYS
from gamification.actions import (
    CommitAndNavigateAction,
    FlagRegionAction,
    OpenReferenceRuleAction,
    PluginAction,
    SetBulkFacetsAction,
    SetRatingAction,
    UpdatePluginPrefAction,
)
from gamification.events import (
    ItemLoadedEvent,
    NavigationEvent,
    NoteEditedEvent,
    RatingSubmittedEvent,
    RegionFlaggedEvent,
    RuleReferenceRequestedEvent,
)
from gamification.profile_store import RaterProfileStore
from gamification.protocol import PluginEffect, RenderContext, SlotId
from gamification.targets import build_targets_for_task
from gamification.transcription import DeferredTranscriptionBackend, TranscriptionBackend
from gamification.voice_notes import (
    PendingTranscriptionManager,
    VoiceNoteRouteResult,
    VoiceNoteRouter,
    VoiceNoteValidationError,
    VoiceSlotContext,
    make_real_target_key,
    merge_transcript_into_notes,
    patch_qc_record_notes,
    render_core_voice_note_input,
)
from input.dispatcher import ActionHandlers, HotkeyEvent
from input.keymap import KeymapRegistry
from managers.session_manager import SessionManager
from models.sentinel_models import ActiveSentinelProbe, SentinelManifest
from sentinel.engine import SentinelEngine
from sentinel.stream_controller import ReviewStreamController

QC_UNDO_STACK_KEY = "_qc_page_undo_stack"


def _viewer():
    """Return the sibling ``components.qc_viewer`` module at call time (preserves test patches)."""
    from components import qc_viewer as _qv

    return _qv


def _st():
    """Return the active Streamlit reference bound on ``components.qc_viewer``."""
    return _viewer().st


# ---------------------------------------------------------------------------
# Runtime, Sentinel & Rater Profile Accessors
# ---------------------------------------------------------------------------


def _get_active_gamification_host():
    """Return the active ``GamificationHost`` when a non-null plugin is mounted, else ``None``."""
    host = SessionManager.get_gamification_runtime()
    if host is not None and getattr(host, "is_active", False) is True:
        return host
    return None


def _is_minimal_chrome_active(host: Any = None) -> bool:
    """Return ``True`` when the active gamification plugin opts into ultra-minimal page chrome."""
    active_host = host if host is not None else _get_active_gamification_host()
    plugin = getattr(active_host, "plugin", None) if active_host is not None else None
    return getattr(plugin, "minimal_chrome", False) is True


def _get_active_sentinel_probe() -> ActiveSentinelProbe | None:
    """Return the active ``ActiveSentinelProbe`` safely (immune to mocked ``SessionManager``)."""
    probe = SessionManager.get_active_sentinel_probe()
    return probe if isinstance(probe, ActiveSentinelProbe) else None


def _get_sentinel_controller() -> ReviewStreamController | None:
    """Return the active ``ReviewStreamController`` safely."""
    ctrl = SessionManager.get_sentinel_controller()
    return ctrl if isinstance(ctrl, ReviewStreamController) else None


def _get_sentinel_manifest() -> SentinelManifest | None:
    """Return the active ``SentinelManifest`` safely."""
    manifest = SessionManager.get_sentinel_manifest()
    return manifest if isinstance(manifest, SentinelManifest) else None


def _resolve_effective_out_dir(out_dir: str | None = None) -> str | None:
    """Return explicit ``out_dir`` or the runtime output directory stored by ``main.py``."""
    if out_dir and str(out_dir).strip():
        return str(out_dir).strip()
    runtime_dir = SessionManager.get_runtime_out_dir()
    return runtime_dir if isinstance(runtime_dir, str) and runtime_dir.strip() else None


def _get_or_load_rater_profile(out_dir: str | None = None) -> Any:
    """Return the session's ``RaterProfile``, loading from ``RaterProfileStore`` when available."""
    profile = SessionManager.get_gamification_profile()
    if profile is not None:
        return profile
    rater_id = SessionManager.get_rater_id()
    if not rater_id:
        return None
    profile_dir = SessionManager.get_gamification_profile_dir()
    eff_out_dir = _resolve_effective_out_dir(out_dir)
    if profile_dir:
        store = RaterProfileStore(profile_dir)
    elif eff_out_dir:
        store = RaterProfileStore.for_output_dir(eff_out_dir)
    else:
        return None
    try:
        loaded = store.load(rater_id, rater_id_display=SessionManager.get_rater_id_display() or rater_id)
        SessionManager.set_gamification_profile(loaded)
        return loaded
    except Exception:
        return None


def _persist_rater_profile(profile: Any, out_dir: str | None = None) -> Any:
    """Atomically persist ``profile`` to ``RaterProfileStore`` when an output/profile dir is configured."""
    if profile is None:
        return None
    profile_dir = SessionManager.get_gamification_profile_dir()
    eff_out_dir = _resolve_effective_out_dir(out_dir)
    if profile_dir:
        store = RaterProfileStore(profile_dir)
    elif eff_out_dir:
        store = RaterProfileStore.for_output_dir(eff_out_dir)
    else:
        SessionManager.set_gamification_profile(profile)
        return profile
    try:
        persisted = store.save(profile)
        SessionManager.set_gamification_profile(persisted)
        return persisted
    except Exception:
        SessionManager.set_gamification_profile(profile)
        return profile


def _emit_gamification_event(event) -> PluginEffect | None:
    """Safely dispatch a lifecycle event to the active gamification host, if any."""
    host = _get_active_gamification_host()
    if host is None:
        return None
    effect = host.dispatch_event(event)
    qv = _viewer()
    ui = qv.st
    if effect and effect.toast and qv._is_real_streamlit_widget(getattr(ui, "toast", None)):
        try:
            ui.toast(effect.toast)
        except Exception:
            pass
    return effect


def _compute_dwell_seconds(page_dwell_ms: int | None = None) -> float:
    """Compute elapsed dwell time on the current page in seconds."""
    if page_dwell_ms is not None and page_dwell_ms > 0:
        return float(page_dwell_ms) / 1000.0
    entered_at = SessionManager.get_gamification_page_entered_at()
    if entered_at > 0:
        return max(0.0, time.time() - entered_at)
    return 0.0


# ---------------------------------------------------------------------------
# Lightweight Per-Page Undo Stack (auto-invalidated on reset_for_new_participant)
# ---------------------------------------------------------------------------


def _current_undo_scope() -> tuple[int, str]:
    """Scope tuple tying undo entries to the current widget generation and slot token."""
    return (int(SessionManager.get_rating_version()), str(SessionManager.get_active_slot_token()))


def _get_page_undo_stack() -> list[dict[str, Any]]:
    """Return the active page's undo stack, auto-clearing whenever ``rating_version`` or slot changes."""
    ui = _st()
    rver, slot_token = _current_undo_scope()
    bucket = ui.session_state.get(QC_UNDO_STACK_KEY)
    if (
        not isinstance(bucket, dict)
        or bucket.get("rver") != rver
        or bucket.get("slot_token") != slot_token
        or not isinstance(bucket.get("entries"), list)
    ):
        entries: list[dict[str, Any]] = []
        ui.session_state[QC_UNDO_STACK_KEY] = {
            "rver": rver,
            "slot_token": slot_token,
            "entries": entries,
        }
        return entries
    return bucket["entries"]


def _clear_page_undo_stack() -> None:
    """Explicitly clear the per-page undo stack."""
    _st().session_state.pop(QC_UNDO_STACK_KEY, None)


def _push_page_undo_entry(
    qc_task: str,
    *,
    target_id: str | None = None,
    is_bulk: bool = False,
    previous_rating: str | None = None,
    previous_ratings: dict[str, str | None] | None = None,
) -> None:
    """Push one reversible rating/flag mutation onto the current page's undo stack."""
    stack = _get_page_undo_stack()
    stack.append(
        {
            "qc_task": str(qc_task),
            "target_id": str(target_id) if target_id is not None else None,
            "is_bulk": bool(is_bulk),
            "previous_rating": previous_rating,
            "previous_ratings": dict(previous_ratings) if isinstance(previous_ratings, dict) else None,
        }
    )


def _pop_page_undo_entry_matching(
    qc_task: str,
    target_id: str | None = None,
    *,
    is_bulk: bool = False,
) -> dict[str, Any] | None:
    """Remove the newest matching entry from the fallback undo stack when already undone elsewhere."""
    stack = _get_page_undo_stack()
    for idx in range(len(stack) - 1, -1, -1):
        entry = stack[idx]
        if entry.get("qc_task") != str(qc_task):
            continue
        if is_bulk and entry.get("is_bulk"):
            return stack.pop(idx)
        if not is_bulk and entry.get("target_id") == (str(target_id) if target_id is not None else None):
            return stack.pop(idx)
    return None


# ---------------------------------------------------------------------------
# Sentinel Probe Draft, Real-Scan Coins & Evaluation Glue
# ---------------------------------------------------------------------------


def _normalize_sentinel_final_qc(rating: str | None, ratings: dict[str, str | None] | None) -> str | None:
    """Normalize single or multi-facet verdict to canonical ``PASS``/``FAIL``/``UNCERTAIN`` for grading."""
    if isinstance(ratings, dict) and ratings:
        values = [str(v).strip().upper() for v in ratings.values() if v is not None and str(v).strip().lower() not in {"", "none", "nan"}]
        if not values:
            return None
        if "FAIL" in values:
            return "FAIL"
        if "UNCERTAIN" in values:
            return "UNCERTAIN"
        if all(v == "PASS" for v in values):
            return "PASS"
        return values[0]
    if rating is None:
        return None
    txt = str(rating).strip().upper()
    if txt in {"", "NONE", "NAN"}:
        return None
    if txt == "ALL-PASS":
        return "PASS"
    if txt in {"ALL-FAIL", "MIXED"}:
        return "FAIL"
    if txt == "ALL-UNCERTAIN":
        return "UNCERTAIN"
    return txt


def _record_sentinel_probe_draft_for_task(
    qc_task: str,
    rver: int,
    nver: int,
    rating_config: dict[str, Any] | None = None,
    *,
    weapon_class: str | None = None,
    confidence: str | None = None,
    target_scope: str | None = None,
    flagged_regions: list[str] | None = None,
    increment_shots: int = 0,
    emit_event: bool = False,
    clear_rating: bool = False,
) -> dict[str, Any] | None:
    """Divert in-flight Sentinel probe edits strictly to ``_sentinel_state['draft']`` (Seam 3)."""
    probe = _get_active_sentinel_probe()
    if probe is None:
        return None

    qv = _viewer()
    ui = qv.st
    rating, ratings = qv._collect_task_rating_payload(qc_task, rver, rating_config)
    latest_nver = qv._latest_widget_version_for_task(qc_task, "qc_notes_", nver)
    notes = str(ui.session_state.get(qv._notes_widget_key(qc_task, latest_nver), "") or "")
    norm_final_qc = None if clear_rating else _normalize_sentinel_final_qc(rating, ratings)

    controller = _get_sentinel_controller()
    if controller is not None and controller.has_active_probe:
        entry = controller.record_probe_draft(
            qc_task,
            final_qc=norm_final_qc,
            ratings={} if clear_rating else (ratings if isinstance(ratings, dict) else {}),
            notes=notes,
            weapon_class=weapon_class,
            confidence=confidence,
            target_scope=target_scope,
            flagged_regions=[] if clear_rating else flagged_regions,
            increment_shots=increment_shots,
        )
        if clear_rating:
            entry["final_qc"] = None
            entry["ratings"] = {}
            entry["flagged_regions"] = []
        SessionManager.sync_sentinel_state_from_controller()
    else:
        state = SessionManager.get_sentinel_state()
        if not isinstance(state, dict):
            return None
        draft = state.setdefault("draft", {})
        entry = draft.setdefault(
            qc_task,
            {
                "final_qc": None,
                "ratings": {},
                "notes": "",
                "weapon_classes_used": [],
                "submitted_confidence": "high",
                "target_scope": "single_task",
                "flagged_regions": [],
                "shot_count": 0,
                "voice_note_attached": False,
                "voice_note_relpath": None,
                "voice_note_transcript": None,
            },
        )
        if clear_rating:
            entry["final_qc"] = None
            entry["ratings"] = {}
            entry["flagged_regions"] = []
        else:
            if norm_final_qc is not None:
                entry["final_qc"] = norm_final_qc
            if isinstance(ratings, dict):
                entry["ratings"] = dict(ratings)
            if flagged_regions is not None:
                entry["flagged_regions"] = list(flagged_regions)
        entry["notes"] = notes
        if weapon_class is not None and weapon_class not in entry["weapon_classes_used"]:
            entry["weapon_classes_used"].append(weapon_class)
        if confidence is not None:
            entry["submitted_confidence"] = confidence
        if target_scope is not None:
            entry["target_scope"] = target_scope
        if increment_shots > 0:
            entry["shot_count"] = int(entry.get("shot_count", 0)) + int(increment_shots)

    if SessionManager.is_gamification_active() is True and not clear_rating:
        has_single = norm_final_qc is not None
        has_multi = isinstance(ratings, dict) and any(str(v).strip().lower() not in {"", "none", "nan"} for v in ratings.values())
        if has_single or has_multi:
            SessionManager.set_page_confirmed(True)
            if emit_event:
                entered_at = SessionManager.get_gamification_page_entered_at()
                dwell_ms = int(max(0.0, time.time() - entered_at) * 1000) if entered_at > 0 else 0
                _emit_gamification_event(
                    RatingSubmittedEvent(
                        session_id=SessionManager.get_qc_session_id() or "qc_session",
                        item_token=probe.slot_token,
                        qc_task=str(qc_task),
                        final_qc=norm_final_qc,
                        ratings=dict(ratings) if isinstance(ratings, dict) else {},
                        dwell_ms=dwell_ms,
                        source="core_ui",
                    )
                )
    return entry


def _award_real_scan_coins_and_persist(
    *,
    qc_pipeline: str,
    qc_tasks: list[str],
    participant_id: str | None,
    session_id: str | None,
    dwell_time_sec: float,
    out_dir: str | None = None,
) -> int:
    """Credit verdict-neutral real-scan coins and persist ``RaterProfileStore``."""
    if not participant_id or not qc_tasks:
        return 0
    profile = _get_or_load_rater_profile(out_dir)
    if profile is None:
        return 0

    engine = SessionManager.get_sentinel_engine()
    if not isinstance(engine, SentinelEngine):
        engine = SentinelEngine(
            SentinelManifest(pipeline=str(qc_pipeline or "")),
            rater_id=SessionManager.get_rater_id() or "rater",
            qc_session_id=SessionManager.get_qc_session_id() or "qc_session",
            pipeline=str(qc_pipeline or ""),
        )

    total_awarded = 0
    for task_name in qc_tasks:
        total_awarded += engine.award_real_scan_coins(
            profile=profile,
            pipeline=str(qc_pipeline or ""),
            qc_task=str(task_name),
            participant_id=str(participant_id),
            session_id=session_id,
            dwell_time_sec=dwell_time_sec,
        )
    _persist_rater_profile(profile, out_dir)
    return total_awarded


def _commit_real_scan_sentinel_and_coins(
    *,
    qc_pipeline: str,
    qc_tasks: list[str],
    participant_id: str | None,
    session_id: str | None,
    dwell_time_sec: float,
    dest_page: int | None,
    out_dir: str | None = None,
    award_without_controller: bool = False,
) -> ActiveSentinelProbe | None:
    """Award verdict-neutral coins, persist profile, and check adaptive Sentinel injection."""
    if not qc_tasks:
        return None
    eff_out_dir = _resolve_effective_out_dir(out_dir)
    controller = _get_sentinel_controller()
    if controller is not None:
        profile = _get_or_load_rater_profile(eff_out_dir)
        primary_task = str(qc_tasks[0])
        primary_rec = SessionManager.get_qc_record_for_participant(participant_id or "", session_id or "", primary_task)
        primary_fq = (primary_rec.final_qc if hasattr(primary_rec, "final_qc") else primary_rec.get("final_qc")) if primary_rec is not None else None
        probe, _ = controller.on_real_scan_committed(
            qc_task=primary_task,
            qc_tasks=[str(t) for t in qc_tasks],
            final_qc=_normalize_sentinel_final_qc(primary_fq, None),
            dwell_time_sec=dwell_time_sec,
            current_page=dest_page if dest_page is not None else SessionManager.get_current_page(),
            participant_id=participant_id,
            session_id=session_id,
            profile=profile,
        )
        if len(qc_tasks) > 1 and profile is not None:
            for extra_task in qc_tasks[1:]:
                controller.engine.award_real_scan_coins(
                    profile=profile,
                    pipeline=str(qc_pipeline or ""),
                    qc_task=str(extra_task),
                    participant_id=participant_id,
                    session_id=session_id,
                    dwell_time_sec=dwell_time_sec,
                )
        SessionManager.sync_sentinel_state_from_controller()
        if probe is not None and dest_page is None:
            _clear_page_undo_stack()
            SessionManager.reset_for_new_participant()
        _persist_rater_profile(profile, eff_out_dir)
        return probe

    if award_without_controller:
        _award_real_scan_coins_and_persist(
            qc_pipeline=qc_pipeline,
            qc_tasks=[str(t) for t in qc_tasks],
            participant_id=participant_id,
            session_id=session_id,
            dwell_time_sec=dwell_time_sec,
            out_dir=eff_out_dir,
        )
    return None


def _commit_active_sentinel_probe(
    *,
    qc_tasks: list[str],
    out_dir: str | None = None,
    page_dwell_ms: int | None = None,
    explicit_confirm: bool = False,
) -> tuple[bool, Any]:
    """Evaluate active Sentinel probe, log segregated telemetry, update profile, and reset widgets (Seam 4).

    Returns ``(committed, eval_bundle_or_none)``. Returns ``(False, None)`` if blocked by the
    gamification dwell gate on an unconfirmed explicit All-Clear.
    """
    _ = explicit_confirm
    probe = _get_active_sentinel_probe()
    controller = _get_sentinel_controller()
    if probe is None:
        return (False, None)

    qv = _viewer()
    ui = qv.st
    gamification_active = SessionManager.is_gamification_active() is True
    dwell_sec = _compute_dwell_seconds(page_dwell_ms)
    if dwell_sec <= 0.0:
        dwell_sec = max(0.0, time.monotonic() - probe.started_at_monotonic)

    probe_tasks = list(probe.qc_tasks) if probe.qc_tasks else list(qc_tasks)
    rver = SessionManager.get_rating_version()
    nver = SessionManager.get_notes_version()

    if gamification_active and SessionManager.is_page_confirmed() is not True:
        has_any_draft_rating = False
        draft_map = controller.draft if controller is not None else (SessionManager.get_sentinel_state() or {}).get("draft", {})
        for tname in probe_tasks:
            entry = draft_map.get(tname, {}) if isinstance(draft_map, dict) else {}
            if entry.get("final_qc") or any(v for v in (entry.get("ratings") or {}).values()):
                has_any_draft_rating = True
                break
        if not has_any_draft_rating:
            min_dwell = SessionManager.get_gamification_min_dwell_sec()
            if dwell_sec < min_dwell:
                ui.session_state["_pending_dwell_gate_msg"] = (
                    f"⏳ Inspect scan for at least {min_dwell:.1f}s before confirming All-Clear ({dwell_sec:.1f}s elapsed)."
                )
                return (False, None)
            # Explicit All-Clear on clean probe
            for tname in probe_tasks:
                cfg = qv._resolve_rating_cfg_for_task(probe.presentation_alias, probe.presentation_session_id or "", tname, rver)
                pass_val = "PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]
                pass_ratings = {f: pass_val for f in cfg["facets"]} if cfg["type"] == "multi" else {}
                if controller is not None:
                    controller.record_probe_draft(
                        tname,
                        final_qc=pass_val,
                        ratings=pass_ratings,
                        confidence="explicit_pass",
                        target_scope="single_task",
                    )

    # Flush any live widget edits / notes into controller.draft before grading.
    for tname in probe_tasks:
        cfg = qv._resolve_rating_cfg_for_task(probe.presentation_alias, probe.presentation_session_id or "", tname, rver)
        rating, ratings = qv._collect_task_rating_payload(tname, rver, cfg)
        latest_nver = qv._latest_widget_version_for_task(tname, "qc_notes_", nver)
        notes = str(ui.session_state.get(qv._notes_widget_key(tname, latest_nver), "") or "")
        norm_final = _normalize_sentinel_final_qc(rating, ratings)
        if controller is not None and controller.has_active_probe:
            existing_entry = controller.draft.get(tname, {})
            merged_ratings = dict(existing_entry.get("ratings", {}))
            if isinstance(ratings, dict):
                for facet_name, facet_val in ratings.items():
                    if facet_val is not None and str(facet_val).strip().lower() not in {"", "none", "nan"}:
                        merged_ratings[facet_name] = facet_val
            if cfg["type"] == "multi" and merged_ratings:
                pass_val = "PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]
                for facet_name in cfg["facets"]:
                    if merged_ratings.get(facet_name) not in cfg["scale"]:
                        merged_ratings[facet_name] = pass_val
            effective_final = norm_final if norm_final is not None else existing_entry.get("final_qc")
            if effective_final is None and merged_ratings:
                effective_final = _normalize_sentinel_final_qc(None, merged_ratings)
            effective_notes = notes if notes else str(existing_entry.get("notes", ""))
            controller.record_probe_draft(
                tname,
                final_qc=effective_final,
                ratings=merged_ratings,
                notes=effective_notes,
            )

    if controller is None:
        state = SessionManager.get_sentinel_state()
        if isinstance(state, dict):
            state["active_probe"] = None
            state["draft"] = {}
        _clear_page_undo_stack()
        SessionManager.reset_for_new_participant()
        return (True, None)

    eff_out_dir = _resolve_effective_out_dir(out_dir)
    profile = _get_or_load_rater_profile(eff_out_dir)
    submissions = controller.build_submissions_from_draft(
        dwell_time_sec=dwell_sec,
        weapon_skin_policy=SessionManager.get_gamification_policy(),
    )
    eval_bundle = controller.submit_active_probe(
        submissions,
        profile=profile,
        telemetry_writer=SessionManager.get_sentinel_telemetry_writer(),
    )
    _persist_rater_profile(profile, eff_out_dir)
    SessionManager.sync_sentinel_state_from_controller()

    if eval_bundle.attempts or eval_bundle.teaching_payload is not None or eval_bundle.toast_message:
        primary_attempt = (
            eval_bundle.teaching_payload.get("attempt")
            if isinstance(eval_bundle.teaching_payload, dict) and eval_bundle.teaching_payload.get("attempt") is not None
            else (eval_bundle.attempts[0] if eval_bundle.attempts else None)
        )
        primary_sentinel = eval_bundle.teaching_payload.get("sentinel") if isinstance(eval_bundle.teaching_payload, dict) else None
        ui.session_state["_sentinel_last_feedback"] = {
            "attempt": primary_attempt,
            "sentinel": primary_sentinel,
            "toast_message": eval_bundle.toast_message,
            "teaching_payload": eval_bundle.teaching_payload,
        }

    if eval_bundle.teaching_payload is not None:
        SessionManager.set_sentinel_pending_teaching(eval_bundle.teaching_payload)
        if SessionManager.is_autoplay_enabled():
            SessionManager.set_autoplay_enabled(False)
            SessionManager.set_autoplay_start_time(0.0)
    elif eval_bundle.toast_message:
        SessionManager.set_sentinel_pending_toast(eval_bundle.toast_message)

    # Preserve unchanged real cohort page and bump rating/notes widget versions so
    # probe widgets and Walkie-Talkie audio never bleed onto the next real scan.
    ui.session_state[SESSION_KEYS["current_page"]] = eval_bundle.preserved_real_page
    _clear_page_undo_stack()
    SessionManager.reset_for_new_participant()
    return (True, eval_bundle)


def _fill_pending_unshot_facets_for_commit(
    participant_id: str,
    session_id: str,
    qc_tasks: list[str],
    rver: int,
) -> None:
    """Fill unshot facets on confirmed gamified pages with PASS (preserving existing saved ratings)."""
    qv = _viewer()
    ui = qv.st
    for tname in qc_tasks:
        cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, tname, rver)
        pass_val = "PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]
        existing = SessionManager.get_qc_record_for_participant(participant_id, session_id, tname)
        if cfg["type"] == "multi":
            ex_ratings = (existing.ratings if hasattr(existing, "ratings") else existing.get("ratings")) if existing is not None else None
            for facet in cfg["facets"]:
                fkey = qv._facet_rating_widget_key(tname, facet, rver)
                if ui.session_state.get(fkey) not in cfg["scale"]:
                    if isinstance(ex_ratings, dict) and ex_ratings.get(facet) in cfg["scale"]:
                        ui.session_state[fkey] = ex_ratings[facet]
                    else:
                        ui.session_state[fkey] = pass_val
            vals = [ui.session_state.get(qv._facet_rating_widget_key(tname, f, rver)) for f in cfg["facets"]]
            if vals and all(v == pass_val for v in vals):
                ui.session_state[qv._multifacet_bulk_widget_key(tname, rver)] = pass_val
        else:
            skey = qv._rating_widget_key(tname, rver)
            if ui.session_state.get(skey) not in cfg["scale"]:
                ex_fq = (existing.final_qc if hasattr(existing, "final_qc") else existing.get("final_qc")) if existing is not None else None
                ui.session_state[skey] = ex_fq if ex_fq in cfg["scale"] else pass_val


def _commit_explicit_all_clear_if_needed(
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list[str],
    page_dwell_ms: int | None = None,
    source: str = "confirm_button",
) -> tuple[bool, str | None]:
    """Dwell-gated Two-Stage Default-PASS Commit when gamification is active.

    If any task on the page is unconfirmed and unrated, enforces
    ``dwell_sec >= min_dwell_sec`` before writing ``PASS`` / ``All-Pass``.
    Returns ``(True, None)`` on success or when already confirmed; returns
    ``(False, warning_message)`` if blocked by the dwell gate.
    """
    if not SessionManager.is_gamification_active() or SessionManager.is_page_confirmed():
        return True, None

    if qc_tasks and all(SessionManager.participant_has_decided_qc(participant_id, session_id, t) for t in qc_tasks):
        SessionManager.set_page_confirmed(True)
        return True, None

    dwell_sec = _compute_dwell_seconds(page_dwell_ms)
    min_dwell = SessionManager.get_gamification_min_dwell_sec()
    if dwell_sec < min_dwell:
        return (
            False,
            f"⏳ Inspect scan for at least {min_dwell:.1f}s before confirming All-Clear ({dwell_sec:.1f}s elapsed).",
        )

    qv = _viewer()
    ui = qv.st
    rver = SessionManager.get_rating_version()
    nver = SessionManager.get_notes_version()
    for tname in qc_tasks:
        cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, tname, rver)
        pass_val = "PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]
        if cfg["type"] == "multi":
            for facet in cfg["facets"]:
                fkey = qv._facet_rating_widget_key(tname, facet, rver)
                if ui.session_state.get(fkey) not in cfg["scale"]:
                    ui.session_state[fkey] = pass_val
            vals = [ui.session_state.get(qv._facet_rating_widget_key(tname, f, rver)) for f in cfg["facets"]]
            if vals and all(v == pass_val for v in vals):
                ui.session_state[qv._multifacet_bulk_widget_key(tname, rver)] = pass_val
            qv._on_rating_change(participant_id, session_id, qc_pipeline, tname, rver, nver, cfg, emit_event=False)
            ratings_map = {f: ui.session_state.get(qv._facet_rating_widget_key(tname, f, rver)) for f in cfg["facets"]}
            final_val = SessionManager.derive_multifacet_final_qc(ratings_map)
        else:
            skey = qv._rating_widget_key(tname, rver)
            if ui.session_state.get(skey) not in cfg["scale"]:
                ui.session_state[skey] = pass_val
            qv._on_rating_change(participant_id, session_id, qc_pipeline, tname, rver, nver, cfg, emit_event=False)
            ratings_map = {}
            final_val = ui.session_state.get(skey)

        _emit_gamification_event(
            RatingSubmittedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                item_token=SessionManager.get_or_create_page_item_token(SessionManager.get_current_page()),
                qc_task=str(tname),
                final_qc=final_val,
                ratings=ratings_map,
                confidence="explicit_pass",
                target_scope="single_task",
                dwell_ms=int(dwell_sec * 1000),
                source=source,
            )
        )

    SessionManager.set_page_confirmed(True)
    return True, None


# ---------------------------------------------------------------------------
# Voice Note Routing, Async Transcription Poller & Core Audio Input
# ---------------------------------------------------------------------------


def _build_active_voice_slot_context(
    *,
    participant_id: str | None = None,
    session_id: str | None = None,
    qc_pipeline: str | None = None,
    qc_task: str | None = None,
) -> VoiceSlotContext:
    """Build a server-side ``VoiceSlotContext`` strictly distinguishing real vs. Sentinel slots."""
    probe = _get_active_sentinel_probe()
    manifest = _get_sentinel_manifest()
    rater_id = SessionManager.get_rater_id() or "rater"
    qc_session_id = SessionManager.get_qc_session_id() or "qc_session"
    voice_policy = manifest.sentinel_voice_policy if manifest is not None else "segregate_telemetry"

    if probe is not None:
        effective_task = str(qc_task or (probe.qc_tasks[0] if probe.qc_tasks else "qc"))
        return VoiceSlotContext(
            slot_token=probe.slot_token,
            is_sentinel=True,
            rater_id=rater_id,
            qc_session_id=qc_session_id,
            pipeline=str(qc_pipeline or (manifest.pipeline if manifest is not None else "qc") or "qc"),
            qc_task=effective_task,
            participant_id=None,
            session_id=None,
            sentinel_voice_policy=voice_policy,
        )

    real_ctx = SessionManager.get_active_real_slot_context()
    eff_pid = participant_id if participant_id is not None else real_ctx.get("participant_id")
    eff_sid = session_id if session_id is not None else real_ctx.get("session_id")
    eff_pipe = qc_pipeline if qc_pipeline is not None else real_ctx.get("qc_pipeline")
    eff_task = qc_task if qc_task is not None else (real_ctx.get("qc_task") or SessionManager.get_active_qc_task())
    return VoiceSlotContext(
        slot_token=SessionManager.get_active_slot_token(),
        is_sentinel=False,
        rater_id=rater_id,
        qc_session_id=qc_session_id,
        pipeline=str(eff_pipe or "qc"),
        qc_task=str(eff_task or "qc"),
        participant_id=str(eff_pid or ""),
        session_id=str(eff_sid or ""),
        sentinel_voice_policy=voice_policy,
    )


def _apply_routed_voice_note(
    route_result: VoiceNoteRouteResult,
    *,
    context: VoiceSlotContext,
    raw_audio_bytes: bytes | None = None,
    backend: TranscriptionBackend | None = None,
    pending_manager: PendingTranscriptionManager | None = None,
    nver: int | None = None,
) -> None:
    """Apply routed voice-note metadata, submit async STT if needed, and emit event."""
    qv = _viewer()
    ui = qv.st
    active_backend = backend or SessionManager.get_transcription_backend() or DeferredTranscriptionBackend()
    active_pending = pending_manager or SessionManager.get_pending_transcription_manager()
    eff_nver = SessionManager.get_notes_version() if nver is None else int(nver)

    if route_result.is_sentinel:
        controller = _get_sentinel_controller()
        relpath: str | None = None
        if route_result.audio_path is not None:
            eff_out_dir = _resolve_effective_out_dir(None)
            try:
                relpath = route_result.audio_path.relative_to(Path(eff_out_dir).resolve()).as_posix() if eff_out_dir else route_result.audio_path.name
            except Exception:
                relpath = route_result.audio_path.name
        if controller is not None and controller.has_active_probe:
            controller.record_probe_draft(
                context.qc_task,
                voice_note_attached=True,
                voice_note_relpath=relpath,
                voice_note_transcript=route_result.transcript,
            )
            SessionManager.sync_sentinel_state_from_controller()
        else:
            state = SessionManager.get_sentinel_state()
            if isinstance(state, dict):
                draft_entry = state.setdefault("draft", {}).setdefault(context.qc_task, {})
                draft_entry["voice_note_attached"] = True
                if relpath is not None:
                    draft_entry["voice_note_relpath"] = relpath
                if route_result.transcript:
                    draft_entry["voice_note_transcript"] = route_result.transcript
        if route_result.transcript:
            notes_key = qv._notes_widget_key(context.qc_task, eff_nver)
            ui.session_state[notes_key] = merge_transcript_into_notes(ui.session_state.get(notes_key, ""), route_result.transcript)
    else:
        if route_result.notes_addition:
            notes_key = qv._notes_widget_key(context.qc_task, eff_nver)
            merged = merge_transcript_into_notes(ui.session_state.get(notes_key, ""), route_result.notes_addition)
            ui.session_state[notes_key] = merged
            target_key = make_real_target_key(
                context.participant_id or "",
                context.session_id,
                context.pipeline,
                context.qc_task,
            )
            patch_qc_record_notes(SessionManager.get_qc_records(), target_key, route_result.notes_addition)

    is_deferred = active_backend.backend_id == "deferred" or isinstance(active_backend, DeferredTranscriptionBackend)
    if not is_deferred and active_pending is not None and route_result.status != "transcribed":
        target_key = (
            context.slot_token
            if route_result.is_sentinel
            else make_real_target_key(
                context.participant_id or "",
                context.session_id,
                context.pipeline,
                context.qc_task,
            )
        )
        telemetry_writer = SessionManager.get_sentinel_telemetry_writer()
        on_sentinel_patch = (
            (lambda tok, res: telemetry_writer.update_attempt_transcript(tok, res.text))
            if (route_result.is_sentinel and telemetry_writer is not None)
            else None
        )
        active_pending.submit(
            slot_token=context.slot_token,
            is_sentinel=route_result.is_sentinel,
            target_key=target_key,
            audio_path=route_result.audio_path,
            backend=active_backend,
            audio_bytes=raw_audio_bytes if route_result.audio_path is None else None,
            manifest_path=route_result.manifest_path,
            note_id=route_result.record.note_id if route_result.record is not None else None,
            on_sentinel_log_patch=on_sentinel_patch,
        )

    if SessionManager.is_gamification_active() is True:
        notes_text = str(route_result.transcript or route_result.notes_addition or "")
        _emit_gamification_event(
            NoteEditedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                item_token=context.slot_token,
                qc_task=str(context.qc_task),
                note_length=len(notes_text),
                has_text=bool(notes_text.strip()),
                via_voice=True,
            )
        )


def poll_pending_voice_transcriptions(
    *,
    participant_id: str | None = None,
    session_id: str | None = None,
    qc_pipeline: str | None = None,
    qc_task: str | None = None,
    pending_manager: PendingTranscriptionManager | None = None,
) -> list[Any]:
    """Drain completed background voice transcriptions with ``slot_token`` staleness protection."""
    _ = (participant_id, session_id, qc_pipeline)
    active_pending = pending_manager or SessionManager.get_pending_transcription_manager()
    if active_pending is None:
        return []

    qv = _viewer()
    ui = qv.st
    current_slot_token = SessionManager.get_active_slot_token()
    nver = SessionManager.get_notes_version()
    probe = _get_active_sentinel_probe()
    active_task = str(qc_task or (probe.qc_tasks[0] if (probe is not None and probe.qc_tasks) else SessionManager.get_active_qc_task()) or "qc")
    telemetry_writer = SessionManager.get_sentinel_telemetry_writer()

    def _on_active_notes_update(target_key: str, result: Any) -> None:
        text = str(getattr(result, "text", "") or "").strip()
        if not text:
            return
        notes_key = qv._notes_widget_key(active_task, nver)
        merged = merge_transcript_into_notes(ui.session_state.get(notes_key, ""), text)
        ui.session_state[notes_key] = merged

        if probe is not None:
            controller = _get_sentinel_controller()
            if controller is not None and controller.has_active_probe:
                controller.record_probe_draft(active_task, notes=merged, voice_note_transcript=text)
                SessionManager.sync_sentinel_state_from_controller()
            else:
                state = SessionManager.get_sentinel_state()
                if isinstance(state, dict):
                    entry = state.setdefault("draft", {}).setdefault(active_task, {})
                    entry["notes"] = merged
                    entry["voice_note_transcript"] = text
                    entry["voice_note_attached"] = True
        else:
            patch_qc_record_notes(SessionManager.get_qc_records(), target_key, text)

    def _on_real_record_patch(target_key: str, result: Any) -> None:
        text = str(getattr(result, "text", "") or "").strip()
        if text:
            patch_qc_record_notes(SessionManager.get_qc_records(), target_key, text)

    def _on_sentinel_log_patch(target_key: str, result: Any) -> None:
        text = str(getattr(result, "text", "") or "").strip()
        if text and telemetry_writer is not None:
            telemetry_writer.update_attempt_transcript(target_key, text)

    return active_pending.poll_completed(
        current_slot_token=current_slot_token,
        on_active_notes_update=_on_active_notes_update,
        on_real_record_patch=_on_real_record_patch,
        on_sentinel_log_patch=_on_sentinel_log_patch,
    )


def handle_voice_note_blob(
    payload: dict[str, Any],
    *,
    participant_id: str | None = None,
    session_id: str | None = None,
    qc_pipeline: str | None = None,
    qc_task: str | None = None,
    out_dir: str | None = None,
    router: VoiceNoteRouter | None = None,
    pending_manager: PendingTranscriptionManager | None = None,
    backend: TranscriptionBackend | None = None,
) -> VoiceNoteRouteResult | None:
    """Route a Walkie-Talkie ``voice_note_blob`` trigger payload with strict real vs. Sentinel isolation.

    Callable directly by FPS plugins (such as Cortex Range Walkie-Talkie) or pre-widget
    dispatch hooks. Validates ``slot_token``, segregates Sentinel audio into
    ``<out_dir>/sentinel_telemetry/voice_notes/`` (or discards under ``discard_after_eval``),
    submits non-deferred audio to :class:`PendingTranscriptionManager`, and polls completed
    transcripts safely.
    """
    if not isinstance(payload, dict):
        return None

    active_backend = backend or SessionManager.get_transcription_backend() or DeferredTranscriptionBackend()
    active_router = router or SessionManager.get_voice_note_router()
    if active_router is None:
        eff_out_dir = _resolve_effective_out_dir(out_dir)
        if not eff_out_dir:
            return None
        active_router = VoiceNoteRouter(eff_out_dir, default_backend=active_backend)
        SessionManager.set_voice_note_router(active_router)

    active_pending = pending_manager or SessionManager.get_pending_transcription_manager()
    if active_pending is None:
        active_pending = PendingTranscriptionManager()
        SessionManager.set_pending_transcription_manager(active_pending)

    context = _build_active_voice_slot_context(
        participant_id=participant_id,
        session_id=session_id,
        qc_pipeline=qc_pipeline,
        qc_task=qc_task,
    )
    try:
        route_result = active_router.route_base64_payload(
            payload,
            context=context,
            backend=active_backend,
            transcribe_now=False,
        )
    except VoiceNoteValidationError:
        return None
    raw_bytes: bytes | None = None
    if route_result.audio_path is None and isinstance(payload.get("audio_b64"), str):
        try:
            raw_bytes = base64.b64decode(payload["audio_b64"].strip(), validate=True)
        except Exception:
            raw_bytes = None

    _apply_routed_voice_note(
        route_result,
        context=context,
        raw_audio_bytes=raw_bytes,
        backend=active_backend,
        pending_manager=active_pending,
    )
    poll_pending_voice_transcriptions(
        participant_id=participant_id,
        session_id=session_id,
        qc_pipeline=qc_pipeline,
        qc_task=context.qc_task,
        pending_manager=active_pending,
    )
    return route_result


def _render_task_core_voice_note(
    *,
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_task: str,
    nver: int,
    out_dir: str | None = None,
    st_module: Any = None,
) -> VoiceNoteRouteResult | None:
    """Render the non-blocking ``st.audio_input`` fallback beside 'Add notes'."""
    active_backend = SessionManager.get_transcription_backend() or DeferredTranscriptionBackend()
    active_router = SessionManager.get_voice_note_router()
    if active_router is None:
        eff_out_dir = _resolve_effective_out_dir(out_dir)
        if not eff_out_dir:
            return None
        active_router = VoiceNoteRouter(eff_out_dir, default_backend=active_backend)
        SessionManager.set_voice_note_router(active_router)

    context = _build_active_voice_slot_context(
        participant_id=participant_id,
        session_id=session_id,
        qc_pipeline=qc_pipeline,
        qc_task=qc_task,
    )
    route_result = render_core_voice_note_input(
        context=context,
        router=active_router,
        backend=active_backend,
        key=f"qc_voice_note_{qc_task}_{nver}_{context.slot_token}",
        transcribe_now=False,
        st_module=st_module,
    )
    if route_result is not None:
        _apply_routed_voice_note(
            route_result,
            context=context,
            backend=active_backend,
            pending_manager=SessionManager.get_pending_transcription_manager(),
            nver=nver,
        )
    return route_result


# ---------------------------------------------------------------------------
# Gamification Slots, Side Panel, Reference/Teaching Modals & Sanitized Panels
# ---------------------------------------------------------------------------


def _build_privacy_safe_sentinel_summary() -> dict[str, Any] | None:
    """Return non-sensitive calibration standing metrics (never exposes active probe status)."""
    engine = SessionManager.get_sentinel_engine()
    if engine is None:
        return None
    return {
        "fsm_state": engine.fsm_state,
        "calibration_score": int(engine.calibration_score),
        "remediation_debt": float(engine.remediation_debt),
        "demotion_steps": int(engine.demotion_steps),
    }


def _build_render_context(
    slot: SlotId,
    *,
    qc_pipeline: str | None,
    qc_task: str,
    qc_tasks: list[str],
    total_participants: int | None,
    targets: list | None = None,
    extra: dict[str, Any] | None = None,
) -> RenderContext:
    """Build a privacy-safe ``RenderContext`` (never containing participant_id, disk paths, or sentinel flags)."""
    current_page = SessionManager.get_current_page()
    item_token = SessionManager.get_active_slot_token(current_page)
    profile = SessionManager.get_gamification_profile()
    if profile is None:
        profile = _get_or_load_rater_profile()

    merged_extra: dict[str, Any] = {
        "slot_token": item_token,
        "gamification_keys_enabled": SessionManager.is_gamification_keys_enabled(),
        "muted": SessionManager.is_gamification_muted(),
    }
    sentinel_summary = _build_privacy_safe_sentinel_summary()
    if sentinel_summary is not None:
        merged_extra["sentinel_state"] = sentinel_summary
    if extra:
        merged_extra.update(extra)

    return RenderContext(
        slot=slot,
        session_id=SessionManager.get_qc_session_id() or "qc_session",
        item_token=item_token,
        qc_task=str(qc_task or ""),
        qc_tasks=tuple(str(t) for t in qc_tasks),
        pipeline=str(qc_pipeline or ""),
        page_index=max(0, int(current_page)),
        total_items=max(0, int(total_participants or 0)),
        targets=tuple(targets or ()),
        policy=SessionManager.get_gamification_policy(),
        panel_ratio=SessionManager.get_gamification_panel_ratio(),
        mode="standalone_arcade" if SessionManager.get_gamification_view_mode() == "arcade" else "qc",
        profile=profile,
        plugin_config=SessionManager.get_gamification_config(),
        extra=merged_extra,
    )


def _has_populated_ratings(ratings_map: Any) -> bool:
    """Return ``True`` when ``ratings_map`` is a dict containing at least one non-``None`` value."""
    return isinstance(ratings_map, dict) and any(v is not None for v in ratings_map.values())


def _collect_flagged_regions_for_tasks(
    participant_id: str | None,
    session_id: str | None,
    qc_tasks: list[str],
) -> list[tuple[str, str, str]]:
    """Collect ``(task, target_label, rating)`` entries currently flagged as FAIL/UNCERTAIN."""
    qv = _viewer()
    ui = qv.st
    rver = SessionManager.get_rating_version()
    cfg_by_task = ui.session_state.get("_qc_rating_cfg_by_task", {})
    probe = _get_active_sentinel_probe()
    probe_draft = (SessionManager.get_sentinel_state() or {}).get("draft", {}) if probe is not None else {}
    flagged: list[tuple[str, str, str]] = []
    for tname in qc_tasks:
        cfg = cfg_by_task.get(tname)
        rating, ratings_map = qv._collect_task_rating_payload(tname, rver, cfg)
        if _has_populated_ratings(ratings_map):
            for facet, val in ratings_map.items():
                if isinstance(val, str) and val.upper() in {"FAIL", "UNCERTAIN"}:
                    flagged.append((tname, facet, val.upper()))
        elif isinstance(rating, str) and rating.upper() in {"FAIL", "UNCERTAIN"}:
            flagged.append((tname, tname, rating.upper()))
        elif probe is not None:
            draft_entry = probe_draft.get(tname, {}) if isinstance(probe_draft, dict) else {}
            draft_ratings = draft_entry.get("ratings")
            if _has_populated_ratings(draft_ratings):
                for facet, val in draft_ratings.items():
                    if isinstance(val, str) and val.upper() in {"FAIL", "UNCERTAIN"}:
                        flagged.append((tname, facet, val.upper()))
            else:
                draft_fq = draft_entry.get("final_qc")
                if isinstance(draft_fq, str) and draft_fq.upper() in {"FAIL", "UNCERTAIN"}:
                    flagged.append((tname, tname, draft_fq.upper()))
        else:
            existing = SessionManager.get_qc_record_for_participant(participant_id or "", session_id or "", tname)
            if existing is not None:
                ex_ratings = existing.ratings if hasattr(existing, "ratings") else existing.get("ratings")
                if _has_populated_ratings(ex_ratings):
                    for facet, val in ex_ratings.items():
                        if isinstance(val, str) and val.upper() in {"FAIL", "UNCERTAIN"}:
                            flagged.append((tname, facet, val.upper()))
                else:
                    ex_fq = existing.final_qc if hasattr(existing, "final_qc") else existing.get("final_qc")
                    if isinstance(ex_fq, str) and ex_fq.upper() in {"FAIL", "UNCERTAIN"}:
                        flagged.append((tname, tname, ex_fq.upper()))
    return flagged


def _render_primary_gamification_hud(
    *,
    host,
    qc_config_path: str,
    substitution_values: dict,
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    primary_task: str,
    tasks: list[str],
    total_participants: int | None,
    active_probe: ActiveSentinelProbe | None,
) -> list:
    """Build targets for ``primary_task``, emit ``ItemLoadedEvent``, and render ``SlotId.HUD_TOP``."""
    qv = _viewer()
    ui = qv.st
    primary_cfg_raw = qv.parse_qc_config(qc_config_path, primary_task, substitution_values)
    primary_rating_cfg = qv._task_rating_config(primary_cfg_raw.get("rating"))
    rver = SessionManager.get_rating_version()
    cur_single, cur_multi = qv._collect_task_rating_payload(primary_task, rver, primary_rating_cfg)
    if primary_rating_cfg["type"] == "multi":
        current_ratings_arg: Any = cur_multi
        if not _has_populated_ratings(current_ratings_arg):
            if active_probe is not None:
                probe_draft_entry = ((SessionManager.get_sentinel_state() or {}).get("draft") or {}).get(primary_task, {})
                if isinstance(probe_draft_entry, dict) and _has_populated_ratings(probe_draft_entry.get("ratings")):
                    current_ratings_arg = dict(probe_draft_entry["ratings"])
            else:
                existing_primary = SessionManager.get_qc_record_for_participant(participant_id or "", session_id or "", primary_task)
                if existing_primary is not None:
                    ex_ratings = existing_primary.ratings if hasattr(existing_primary, "ratings") else existing_primary.get("ratings")
                    if _has_populated_ratings(ex_ratings):
                        current_ratings_arg = dict(ex_ratings)
    else:
        current_ratings_arg = cur_single
        if current_ratings_arg is None:
            if active_probe is not None:
                probe_draft_entry = ((SessionManager.get_sentinel_state() or {}).get("draft") or {}).get(primary_task, {})
                if isinstance(probe_draft_entry, dict):
                    current_ratings_arg = probe_draft_entry.get("final_qc")
            else:
                existing_primary = SessionManager.get_qc_record_for_participant(participant_id or "", session_id or "", primary_task)
                if existing_primary is not None:
                    current_ratings_arg = existing_primary.final_qc if hasattr(existing_primary, "final_qc") else existing_primary.get("final_qc")
    primary_targets = build_targets_for_task(primary_task, primary_rating_cfg, current_ratings_arg)

    current_page = SessionManager.get_current_page()
    item_token = SessionManager.get_active_slot_token(current_page)
    if item_token != SessionManager.get_gamification_last_loaded_token():
        SessionManager.set_gamification_last_loaded_token(item_token)
        SessionManager.set_gamification_page_entered_at(time.time())
        existing_rec = (
            None if active_probe is not None else SessionManager.get_qc_record_for_participant(participant_id or "", session_id or "", primary_task)
        )
        _emit_gamification_event(
            ItemLoadedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                item_token=item_token,
                page_index=max(0, int(current_page)),
                total_items=max(0, int(total_participants or 0)),
                qc_task=primary_task,
                rating_type=primary_rating_cfg["type"],
                scale=tuple(primary_rating_cfg["scale"]),
                target_count=len(primary_targets),
                has_existing_rating=existing_rec is not None,
            )
        )

    if not _is_minimal_chrome_active(host) and SlotId.HUD_TOP in host.plugin.metadata.supported_slots:
        hud_ctx = _build_render_context(
            SlotId.HUD_TOP,
            qc_pipeline=qc_pipeline,
            qc_task=primary_task,
            qc_tasks=tasks,
            total_participants=total_participants,
            targets=primary_targets,
            extra={"gamification_keys_enabled": SessionManager.is_gamification_keys_enabled()},
        )
        hud_effect = host.render_slot(hud_ctx)
        if hud_effect and hud_effect.toast and qv._is_real_streamlit_widget(getattr(ui, "toast", None)):
            try:
                ui.toast(hud_effect.toast)
            except Exception:
                pass
    return primary_targets


def _render_gamification_side_panel_body(
    *,
    host,
    side_ctx: RenderContext,
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_tasks: list[str],
    total_participants: int | None,
    participant_ids: list | None,
    qc_cohort: list | None,
) -> None:
    """Render the right-side gamification arena, panel ratio controls, and synced Flagged Regions strip."""
    qv = _viewer()
    ui = qv.st
    effect = host.render_slot(side_ctx)
    if effect and effect.toast and qv._is_real_streamlit_widget(getattr(ui, "toast", None)):
        try:
            ui.toast(effect.toast)
        except Exception:
            pass

    active_plugin = getattr(host, "plugin", None)
    minimal_chrome = getattr(active_plugin, "minimal_chrome", False) is True
    embeds_controls = minimal_chrome or (getattr(active_plugin, "embeds_panel_controls", False) is True)

    if not minimal_chrome:
        # Live synced Flagged Regions chip tray + Two-Stage Confirm status
        flagged = _collect_flagged_regions_for_tasks(participant_id, session_id, qc_tasks)
        if flagged:
            chips = " ".join(f"`{target} ({val})`" for _, target, val in flagged[:16])
            more = f" +{len(flagged) - 16} more" if len(flagged) > 16 else ""
            ui.markdown(f"**Flagged Regions ({len(flagged)}):** {chips}{more}")
        elif not embeds_controls:
            if SessionManager.is_page_confirmed():
                ui.success("✅ CONFIRMED ALL CLEAR (PASS)")
            else:
                ui.info("🟢 STATUS: ALL CLEAR (PASS) — Pending Confirm")

        if not embeds_controls:
            current_page = SessionManager.get_current_page()
            _, next_page = qv._filtered_adjacent_pages(
                current_page=current_page,
                total_participants=total_participants or 0,
                participant_ids=participant_ids,
                qc_cohort=qc_cohort,
                session_id=session_id or "ses-01",
            )
            confirm_label = "✅ Confirm & Next ↵" if flagged or SessionManager.is_page_confirmed() else "✅ Confirm All-Clear & Next ↵"
            if ui.button(confirm_label, key=f"gamification_confirm_next_{current_page}", width="stretch"):
                ok = qv._trigger_next_page(
                    next_page,
                    participant_id=participant_id or "",
                    session_id=session_id or "ses-01",
                    qc_pipeline=qc_pipeline or "",
                    qc_tasks=qc_tasks,
                    participant_ids=participant_ids,
                    qc_cohort=qc_cohort,
                    total_participants=total_participants,
                    explicit_confirm=True,
                )
                if not ok and (pending_dwell := ui.session_state.pop("_pending_dwell_gate_msg", None)):
                    ui.warning(pending_dwell)

            ratio_presets = [0.35, 0.42, 0.50]
            current_ratio = SessionManager.get_gamification_panel_ratio()
            ratio_cols = ui.columns(len(ratio_presets))
            for col, preset in zip(ratio_cols, ratio_presets):
                with col:
                    pct = int(round(preset * 100))
                    marker = f"● {pct}%" if abs(current_ratio - preset) < 0.025 else f"{pct}%"
                    if ui.button(marker, key=f"gamification_panel_ratio_{pct}", width="stretch"):
                        SessionManager.set_gamification_panel_ratio(preset)
                        ui.rerun()

    if effect and (effect.request_rerun or effect.actions):
        ui.rerun()


@st.fragment
def _render_gamification_side_panel_fragment(
    *,
    host,
    side_ctx: RenderContext,
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_tasks: list[str],
    total_participants: int | None,
    participant_ids: list | None,
    qc_cohort: list | None,
) -> None:
    """Shared ``@st.fragment`` hosting ``SlotId.SIDE_PANEL_RIGHT`` + synced Flagged Regions strip."""
    _render_gamification_side_panel_body(
        host=host,
        side_ctx=side_ctx,
        participant_id=participant_id,
        session_id=session_id,
        qc_pipeline=qc_pipeline,
        qc_tasks=qc_tasks,
        total_participants=total_participants,
        participant_ids=participant_ids,
        qc_cohort=qc_cohort,
    )


def _render_gamification_side_panel_column(
    *,
    host,
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    primary_task: str,
    tasks: list[str],
    total_participants: int | None,
    participant_ids: list | None,
    qc_cohort: list | None,
    primary_targets: list,
    active_probe: ActiveSentinelProbe | None,
) -> None:
    """Build ``SIDE_PANEL_RIGHT`` context with voice callback and mount fragment or direct body."""
    qv = _viewer()
    ui = qv.st

    def _on_side_panel_voice_note_blob(blob: dict[str, Any]) -> VoiceNoteRouteResult | None:
        return handle_voice_note_blob(
            blob,
            participant_id=None if active_probe is not None else participant_id,
            session_id=None if active_probe is not None else session_id,
            qc_pipeline=qc_pipeline,
            qc_task=primary_task,
        )

    active_slot_token = SessionManager.get_active_slot_token(SessionManager.get_current_page())
    side_ctx = _build_render_context(
        SlotId.SIDE_PANEL_RIGHT,
        qc_pipeline=qc_pipeline,
        qc_task=primary_task,
        qc_tasks=tasks,
        total_participants=total_participants,
        targets=primary_targets,
        extra={
            "slot_token": active_slot_token,
            "page_confirmed": SessionManager.is_page_confirmed(),
            "gamification_keys_enabled": SessionManager.is_gamification_keys_enabled(),
            "voice_enabled": True,
            "on_voice_note_blob": _on_side_panel_voice_note_blob,
            "voice_note_handler": _on_side_panel_voice_note_blob,
        },
    )
    if qv._is_real_streamlit_widget(getattr(ui, "fragment", None)):
        _render_gamification_side_panel_fragment(
            host=host,
            side_ctx=side_ctx,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=tasks,
            total_participants=total_participants,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
        )
    else:
        _render_gamification_side_panel_body(
            host=host,
            side_ctx=side_ctx,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=tasks,
            total_participants=total_participants,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
        )


def _render_hotkey_cheatsheet_dialog(active_game_id: str | None = None) -> None:
    """Display the ``?`` keyboard shortcuts cheat-sheet dialog."""
    ui = _st()
    registry = KeymapRegistry.default()

    def _body() -> None:
        ui.markdown("#### Global Shortcuts")
        global_rows = [{"Key": b.combo, "Action": b.description or b.action} for b in registry.global_bindings]
        ui.table(pd.DataFrame(global_rows))

        ui.markdown("#### Core QC Shortcuts")
        qc_rows = [{"Key": b.combo, "Action": b.description or b.action} for b in registry.qc_bindings]
        ui.table(pd.DataFrame(qc_rows))

        game_spec = registry.get_game_spec(active_game_id)
        if game_spec is not None:
            ui.markdown(f"#### {game_spec.display_name} Shortcuts")
            game_rows = [{"Key": b.combo, "Action": b.description or b.action} for b in game_spec.bindings]
            ui.table(pd.DataFrame(game_rows))

        if ui.button("Close", key="close_hotkey_cheatsheet_dialog", width="stretch"):
            SessionManager.set_show_hotkey_help(False)
            ui.rerun()

    dialog_fn = getattr(ui, "dialog", None)
    can_use_dialog = callable(dialog_fn) and "streamlit" in str(getattr(dialog_fn, "__module__", ""))
    if can_use_dialog:

        @ui.dialog("⌨️ Keyboard Shortcuts", width="large")
        def _hotkey_dialog() -> None:
            _body()

        _hotkey_dialog()
    else:
        _body()


def _render_reference_guide_and_teaching_modals(
    *,
    host,
    gamification_active: bool,
    qc_pipeline: str | None,
    primary_task: str,
    tasks: list[str],
    total_participants: int | None,
    primary_targets: list,
) -> None:
    """Render plugin overlay modal, Reference Guidelines drawer (g), Teaching dialog, and hotkey help."""
    qv = _viewer()
    ui = qv.st

    if gamification_active and SlotId.OVERLAY_MODAL in host.plugin.metadata.supported_slots:
        overlay_ctx = _build_render_context(
            SlotId.OVERLAY_MODAL,
            qc_pipeline=qc_pipeline,
            qc_task=primary_task,
            qc_tasks=tasks,
            total_participants=total_participants,
            targets=primary_targets,
        )
        overlay_effect = host.render_slot(overlay_ctx)
        if overlay_effect and (overlay_effect.request_rerun or overlay_effect.actions):
            ui.rerun()

    if SessionManager.get_show_reference_guide() is True:
        manifest = _get_sentinel_manifest()
        if manifest is not None:
            asset_root = SessionManager.get_sentinel_asset_root()
            with ui.expander("📖 QC Reference Guidelines & Rulebook (g)", expanded=True):
                qv.render_reference_rule_drawer(
                    manifest,
                    qc_task=primary_task,
                    selected_rule_id=SessionManager.get_sentinel_reference_rule_id(),
                    search_query=SessionManager.get_sentinel_reference_query(),
                    asset_root=asset_root,
                )
                if qv._is_real_streamlit_widget(getattr(ui, "button", None)):
                    if ui.button("Close Reference Guide", key="close_sentinel_reference_guide_btn"):
                        SessionManager.set_show_reference_guide(False)
                        SessionManager.set_sentinel_reference_rule_id(None)
                        ui.rerun()
        else:
            ui.info("No Sentinel reference guidelines manifest configured for this session (`--sentinel_config`).")

    pending_teaching = SessionManager.get_sentinel_pending_teaching()
    if isinstance(pending_teaching, dict):
        manifest = _get_sentinel_manifest()
        attempt = pending_teaching.get("attempt")
        sentinel_item = pending_teaching.get("sentinel")
        if manifest is not None and attempt is not None and sentinel_item is not None:
            qv.render_teaching_dialog(
                attempt,
                sentinel_item,
                manifest,
                asset_root=SessionManager.get_sentinel_asset_root(),
                dismiss_state_key="_sentinel_pending_teaching",
            )

    if SessionManager.get_show_hotkey_help() is True:
        _render_hotkey_cheatsheet_dialog(active_game_id=host.plugin.metadata.plugin_id if gamification_active else None)


def _display_sanitized_montage_panel(
    montage_data: dict[str, dict[str, Any]],
    virtual_captions: dict[str, str] | None = None,
    *,
    display_label: str = "montage",
) -> None:
    """Render pre-sanitized Sentinel montage assets using virtual alias captions only."""
    qv = _viewer()
    ui = qv.st
    ui.caption(MESSAGES["montage_header"])
    if not montage_data:
        ui.info(ERROR_MESSAGES["montage_not_found"])
        return

    captions = virtual_captions or {}
    toggle_slug = re.sub(r"[^A-Za-z0-9_]+", "_", str(display_label or "montage")).strip("_") or "montage"
    qv._render_interactive_zoom_toggle(toggle_key=f"qc_interactive_zoom_{toggle_slug}")

    ordered_items = list(montage_data.items())
    if len(montage_data) > 1 and "montage" in montage_data:
        ordered_items = [("montage", montage_data["montage"])] + [(k, v) for k, v in ordered_items if k != "montage"]

    if len(ordered_items) > 1:
        tab_names: list[str] = []
        for idx, (key, _) in enumerate(ordered_items):
            if key == "montage":
                tab_names.append("Overview")
            else:
                tab_names.append(captions.get(key) or f"View {idx + 1}")
        tabs = ui.tabs(tab_names)
        for tab, (key, data) in zip(tabs, ordered_items):
            with tab:
                qv._render_image(data, captions.get(key) or key)
    else:
        key, data = ordered_items[0]
        qv._render_image(data, captions.get(key) or key)


def _display_sanitized_iqm_panel(iqm_data: dict[str, Any] | None) -> None:
    """Render pre-sanitized Sentinel IQM override metrics keyed by blind alias."""
    ui = _st()
    ui.caption(MESSAGES["metrics_header"])
    if not isinstance(iqm_data, dict):
        ui.info(ERROR_MESSAGES["iqm_no_sources_configured"])
        return
    metrics = iqm_data.get("metrics") or {}
    subject_alias = str(iqm_data.get("subject_alias") or "").strip()
    if metrics:
        if subject_alias:
            ui.caption(f"Subject: {subject_alias}")
        rows = [{"Metric": str(k), "Value": v} for k, v in metrics.items()]
        ui.dataframe(pd.DataFrame(rows), width="stretch")
    else:
        ui.info(ERROR_MESSAGES["iqm_no_sources_configured"])


# ---------------------------------------------------------------------------
# Shot/Flag Execution, Keyboard Z Undo, Plugin Actions & Hotkey Handlers
# ---------------------------------------------------------------------------


def _apply_shot_or_flag(
    qc_task: str,
    target_id: str,
    rating: str | None,
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    undo: bool = False,
    weapon_class: str | None = None,
    confidence: str | None = None,
    precision: str | None = None,
    target_scope: str | None = None,
    page_dwell_ms: int = 0,
    source: str = "plugin",
    emit_event: bool = True,
) -> bool:
    """Apply a shot/flag (or undo) on a single-rating or multi-facet task.

    On multi-facet tasks, flagging ``>= 1`` facet fills all remaining unshot
    facets with ``PASS`` and persists via ``_on_rating_change`` so
    ``derive_multifacet_final_qc`` cleanly yields ``Mixed`` or ``All-Fail``.
    """
    qv = _viewer()
    ui = qv.st
    rver = SessionManager.get_rating_version()
    nver = SessionManager.get_notes_version()
    cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, qc_task, rver)
    pass_val = "PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]
    probe = _get_active_sentinel_probe()
    item_token = SessionManager.get_active_slot_token()
    qc_session_id = SessionManager.get_qc_session_id() or "qc_session"

    if cfg["type"] == "multi":
        if target_id not in cfg["facets"]:
            return False
        fkey = qv._facet_rating_widget_key(qc_task, target_id, rver)
        if undo or rating is None:
            _pop_page_undo_entry_matching(qc_task, target_id)
            ui.session_state[fkey] = pass_val
            remaining_flagged = [
                f for f in cfg["facets"] if ui.session_state.get(qv._facet_rating_widget_key(qc_task, f, rver)) not in (None, "", pass_val)
            ]
            if not remaining_flagged:
                for facet in cfg["facets"]:
                    ui.session_state[qv._facet_rating_widget_key(qc_task, facet, rver)] = None
                ui.session_state[qv._multifacet_bulk_widget_key(qc_task, rver)] = None
                SessionManager.set_page_confirmed(False)
                if probe is not None:
                    _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False, clear_rating=True)
                else:
                    qv._remove_qc_record_for_task(participant_id, session_id, qc_pipeline, qc_task)
            else:
                if probe is not None:
                    _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False)
                else:
                    qv._on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg, emit_event=False)
            if emit_event:
                _emit_gamification_event(
                    RegionFlaggedEvent(
                        session_id=qc_session_id,
                        item_token=item_token,
                        qc_task=str(qc_task),
                        target_id=str(target_id),
                        rating=None,
                        weapon_class=weapon_class,
                        confidence=confidence,
                        precision=precision,
                        source=source,
                    )
                )
            return True

        if rating not in cfg["scale"]:
            return False

        prev_val = ui.session_state.get(fkey)
        _push_page_undo_entry(qc_task, target_id=target_id, is_bulk=False, previous_rating=prev_val)
        ui.session_state[fkey] = rating
        # Fill remaining unshot facets on this task with PASS so derive_multifacet_final_qc
        # produces "Mixed" (or "All-Fail" if all facets are FAIL) cleanly.
        for facet in cfg["facets"]:
            other_key = qv._facet_rating_widget_key(qc_task, facet, rver)
            if ui.session_state.get(other_key) not in cfg["scale"]:
                ui.session_state[other_key] = pass_val

        SessionManager.set_page_confirmed(True)
        if probe is not None:
            _record_sentinel_probe_draft_for_task(
                qc_task,
                rver,
                nver,
                cfg,
                weapon_class=weapon_class,
                confidence=confidence,
                target_scope=target_scope or "region_or_facet",
                increment_shots=1,
                emit_event=False,
            )
        else:
            qv._on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg, emit_event=False)
        ratings_map = {f: ui.session_state.get(qv._facet_rating_widget_key(qc_task, f, rver)) for f in cfg["facets"]}
        if emit_event:
            _emit_gamification_event(
                RegionFlaggedEvent(
                    session_id=qc_session_id,
                    item_token=item_token,
                    qc_task=str(qc_task),
                    target_id=str(target_id),
                    rating=rating,
                    weapon_class=weapon_class,
                    confidence=confidence,
                    precision=precision,
                    source=source,
                )
            )
            _emit_gamification_event(
                RatingSubmittedEvent(
                    session_id=qc_session_id,
                    item_token=item_token,
                    qc_task=str(qc_task),
                    final_qc=SessionManager.derive_multifacet_final_qc(ratings_map),
                    ratings=ratings_map,
                    weapon_class=weapon_class,
                    confidence=confidence,
                    precision=precision,
                    target_scope=target_scope or "region_or_facet",
                    dwell_ms=max(0, int(page_dwell_ms)),
                    source=source,
                )
            )
        return True

    # Single-rating task
    skey = qv._rating_widget_key(qc_task, rver)
    if undo or rating is None:
        _pop_page_undo_entry_matching(qc_task, None)
        ui.session_state[skey] = None
        SessionManager.set_page_confirmed(False)
        if probe is not None:
            _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False, clear_rating=True)
        else:
            qv._remove_qc_record_for_task(participant_id, session_id, qc_pipeline, qc_task)
        if emit_event:
            _emit_gamification_event(
                RegionFlaggedEvent(
                    session_id=qc_session_id,
                    item_token=item_token,
                    qc_task=str(qc_task),
                    target_id=str(target_id or qc_task),
                    rating=None,
                    weapon_class=weapon_class,
                    confidence=confidence,
                    precision=precision,
                    source=source,
                )
            )
        return True

    if rating not in cfg["scale"]:
        return False

    prev_val = ui.session_state.get(skey)
    _push_page_undo_entry(qc_task, target_id=None, is_bulk=False, previous_rating=prev_val)
    ui.session_state[skey] = rating
    SessionManager.set_page_confirmed(True)
    if probe is not None:
        flagged_list = [target_id] if target_id and target_id != qc_task else None
        _record_sentinel_probe_draft_for_task(
            qc_task,
            rver,
            nver,
            cfg,
            weapon_class=weapon_class,
            confidence=confidence,
            target_scope=target_scope or "single_task",
            flagged_regions=flagged_list,
            increment_shots=1,
            emit_event=False,
        )
    else:
        qv._on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg, emit_event=False)
    if emit_event:
        _emit_gamification_event(
            RatingSubmittedEvent(
                session_id=qc_session_id,
                item_token=item_token,
                qc_task=str(qc_task),
                final_qc=rating,
                ratings={},
                weapon_class=weapon_class,
                confidence=confidence,
                precision=precision,
                target_scope=target_scope or "single_task",
                dwell_ms=max(0, int(page_dwell_ms)),
                source=source,
            )
        )
    return True


def _apply_hotkey_rating(
    rating: str,
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list[str],
    bulk: bool = False,
    page_dwell_ms: int = 0,
    source: str = "hotkey",
) -> bool:
    """Apply a keyboard rating (``1/2/3`` or ``Shift+1/2/3``) to the active task/facet."""
    if not qc_tasks:
        return False
    qv = _viewer()
    ui = qv.st
    active_task = SessionManager.get_active_qc_task()
    if active_task not in qc_tasks:
        active_task = qc_tasks[0]
        SessionManager.set_active_qc_task(active_task)

    rver = SessionManager.get_rating_version()
    nver = SessionManager.get_notes_version()
    cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, active_task, rver)
    if rating not in cfg["scale"]:
        return False

    if cfg["type"] == "single":
        skey = qv._rating_widget_key(active_task, rver)
        prev_val = ui.session_state.get(skey)
        _push_page_undo_entry(active_task, target_id=None, is_bulk=False, previous_rating=prev_val)
        ui.session_state[skey] = rating
        if SessionManager.is_gamification_active():
            SessionManager.set_page_confirmed(True)
        qv._on_rating_change(participant_id, session_id, qc_pipeline, active_task, rver, nver, cfg)
        return True

    if bulk:
        prev_ratings = {f: ui.session_state.get(qv._facet_rating_widget_key(active_task, f, rver)) for f in cfg["facets"]}
        _push_page_undo_entry(active_task, target_id=None, is_bulk=True, previous_ratings=prev_ratings)
        ui.session_state[qv._multifacet_bulk_widget_key(active_task, rver)] = rating
        if SessionManager.is_gamification_active():
            SessionManager.set_page_confirmed(True)
        qv._on_multifacet_bulk_change(participant_id, session_id, qc_pipeline, active_task, rver, nver, cfg)
        return True

    facets = cfg["facets"]
    if not facets:
        return False
    facet_idx = SessionManager.get_active_qc_facet() % len(facets)
    facet = facets[facet_idx]
    if SessionManager.is_gamification_active() and rating != ("PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]):
        return _apply_shot_or_flag(
            active_task,
            facet,
            rating,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            page_dwell_ms=page_dwell_ms,
            source=source,
        )

    fkey = qv._facet_rating_widget_key(active_task, facet, rver)
    prev_val = ui.session_state.get(fkey)
    _push_page_undo_entry(active_task, target_id=facet, is_bulk=False, previous_rating=prev_val)
    ui.session_state[fkey] = rating
    if SessionManager.is_gamification_active():
        SessionManager.set_page_confirmed(True)
    qv._on_rating_change(participant_id, session_id, qc_pipeline, active_task, rver, nver, cfg)
    return True


def _invoke_plugin_undo_builder(
    plugin: Any,
    *,
    page_token: str | None,
    scale: list[str] | tuple[str, ...],
) -> PluginAction | None:
    """Call ``plugin.build_undo_last_shot_action`` safely with only the kwargs it accepts."""
    undo_fn = getattr(plugin, "build_undo_last_shot_action", None)
    if not callable(undo_fn):
        return None
    try:
        sig = inspect.signature(undo_fn)
    except (TypeError, ValueError):
        return undo_fn()

    params = sig.parameters
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {}
    if accepts_var_kw or "page_token" in params:
        kwargs["page_token"] = page_token
    if accepts_var_kw or "scale" in params:
        kwargs["scale"] = tuple(scale)
    return undo_fn(**kwargs)


def _revert_fallback_undo_entry(
    *,
    qc_task: str,
    target_id: str | None,
    is_bulk: bool,
    previous_ratings: dict[str, str | None] | None,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
) -> bool:
    """Revert a single facet, bulk rating, or single-task rating on real scans or Sentinel probes."""
    qv = _viewer()
    ui = qv.st
    rver = SessionManager.get_rating_version()
    nver = SessionManager.get_notes_version()
    cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, qc_task, rver)
    pass_val = "PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]
    probe = _get_active_sentinel_probe()
    gamified = SessionManager.is_gamification_active() is True

    if cfg["type"] == "multi":
        if is_bulk:
            prev_flagged = (
                {f: v for f, v in previous_ratings.items() if f in cfg["facets"] and v in cfg["scale"] and v != pass_val}
                if isinstance(previous_ratings, dict)
                else {}
            )
            if prev_flagged:
                for facet in cfg["facets"]:
                    restored = previous_ratings.get(facet) if isinstance(previous_ratings, dict) else None
                    ui.session_state[qv._facet_rating_widget_key(qc_task, facet, rver)] = restored if restored in cfg["scale"] else pass_val
                ui.session_state[qv._multifacet_bulk_widget_key(qc_task, rver)] = None
                if probe is not None:
                    _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False)
                else:
                    qv._on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg, emit_event=False)
                return True

            if gamified:
                for facet in cfg["facets"]:
                    ui.session_state[qv._facet_rating_widget_key(qc_task, facet, rver)] = None
                ui.session_state[qv._multifacet_bulk_widget_key(qc_task, rver)] = None
                SessionManager.set_page_confirmed(False)
                if probe is not None:
                    _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False, clear_rating=True)
                else:
                    qv._remove_qc_record_for_task(participant_id, session_id, qc_pipeline, qc_task)
                _emit_gamification_event(
                    RegionFlaggedEvent(
                        session_id=SessionManager.get_qc_session_id() or "qc_session",
                        item_token=SessionManager.get_active_slot_token(),
                        qc_task=str(qc_task),
                        target_id=str(qc_task),
                        rating=None,
                        source="undo_fallback",
                    )
                )
            else:
                for facet in cfg["facets"]:
                    ui.session_state[qv._facet_rating_widget_key(qc_task, facet, rver)] = pass_val
                ui.session_state[qv._multifacet_bulk_widget_key(qc_task, rver)] = pass_val
                if probe is not None:
                    _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False)
                else:
                    qv._on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg, emit_event=False)
            return True

        if target_id not in cfg["facets"]:
            return False
        fkey = qv._facet_rating_widget_key(qc_task, target_id, rver)
        ui.session_state[fkey] = pass_val
        remaining_flagged = [
            f for f in cfg["facets"] if ui.session_state.get(qv._facet_rating_widget_key(qc_task, f, rver)) not in (None, "", pass_val)
        ]
        if not remaining_flagged and gamified:
            for facet in cfg["facets"]:
                ui.session_state[qv._facet_rating_widget_key(qc_task, facet, rver)] = None
            ui.session_state[qv._multifacet_bulk_widget_key(qc_task, rver)] = None
            SessionManager.set_page_confirmed(False)
            if probe is not None:
                _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False, clear_rating=True)
            else:
                qv._remove_qc_record_for_task(participant_id, session_id, qc_pipeline, qc_task)
            _emit_gamification_event(
                RegionFlaggedEvent(
                    session_id=SessionManager.get_qc_session_id() or "qc_session",
                    item_token=SessionManager.get_active_slot_token(),
                    qc_task=str(qc_task),
                    target_id=str(target_id),
                    rating=None,
                    source="undo_fallback",
                )
            )
        else:
            if not remaining_flagged:
                all_vals = [ui.session_state.get(qv._facet_rating_widget_key(qc_task, f, rver)) for f in cfg["facets"]]
                if all_vals and all(v == pass_val for v in all_vals):
                    ui.session_state[qv._multifacet_bulk_widget_key(qc_task, rver)] = pass_val
            if probe is not None:
                _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False)
            else:
                qv._on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg, emit_event=False)
        return True

    # Single-rating task
    skey = qv._rating_widget_key(qc_task, rver)
    if gamified:
        ui.session_state[skey] = None
        SessionManager.set_page_confirmed(False)
        if probe is not None:
            _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False, clear_rating=True)
        else:
            qv._remove_qc_record_for_task(participant_id, session_id, qc_pipeline, qc_task)
        _emit_gamification_event(
            RegionFlaggedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                item_token=SessionManager.get_active_slot_token(),
                qc_task=str(qc_task),
                target_id=str(target_id or qc_task),
                rating=None,
                source="undo_fallback",
            )
        )
    else:
        ui.session_state[skey] = pass_val
        if probe is not None:
            _record_sentinel_probe_draft_for_task(qc_task, rver, nver, cfg, emit_event=False)
        else:
            qv._on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg, emit_event=False)
    return True


def _trigger_undo_last_action(
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list[str],
    current_page: int,
    total_participants: int,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    out_dir: str | None = None,
    page_token: str | None = None,
    page_dwell_ms: int = 0,
) -> bool:
    """Undo the most recent shot/flag via active plugin or fallback per-page undo stack (keyboard ``Z``)."""
    _ = page_dwell_ms
    qv = _viewer()
    active_task = SessionManager.get_active_qc_task()
    if active_task not in qc_tasks and qc_tasks:
        active_task = qc_tasks[0]
    rver = SessionManager.get_rating_version()
    scale = qv._resolve_rating_cfg_for_task(participant_id, session_id, active_task, rver)["scale"] if active_task else ["PASS", "FAIL", "UNCERTAIN"]
    eff_token = page_token or SessionManager.get_active_slot_token(current_page)

    # 1. Prefer the active plugin's canonical build_undo_last_shot_action(...) when available.
    host = _get_active_gamification_host()
    plugin = getattr(host, "plugin", None) if host is not None else None
    if plugin is not None:
        undo_action = _invoke_plugin_undo_builder(plugin, page_token=eff_token, scale=scale)
        if undo_action is not None:
            if isinstance(undo_action, FlagRegionAction):
                _pop_page_undo_entry_matching(undo_action.qc_task, undo_action.target_id)
            elif isinstance(undo_action, SetBulkFacetsAction):
                _pop_page_undo_entry_matching(undo_action.qc_task, is_bulk=True)
            return apply_plugin_action(
                undo_action,
                participant_id=participant_id,
                session_id=session_id,
                qc_pipeline=qc_pipeline,
                qc_tasks=qc_tasks,
                current_page=current_page,
                total_participants=total_participants,
                participant_ids=participant_ids,
                qc_cohort=qc_cohort,
                out_dir=out_dir,
                emit_undo_event=False,
            )

    # 2. Fall back to the lightweight per-page undo stack tracked in st.session_state.
    stack = _get_page_undo_stack()
    if stack:
        entry = stack.pop()
        return _revert_fallback_undo_entry(
            qc_task=str(entry.get("qc_task") or active_task or ""),
            target_id=entry.get("target_id"),
            is_bulk=bool(entry.get("is_bulk")),
            previous_ratings=entry.get("previous_ratings"),
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
        )

    # 3. Last-resort fallback for manual widget edits not pushed to the stack: revert newest active flag.
    flagged = _collect_flagged_regions_for_tasks(participant_id, session_id, qc_tasks)
    if flagged:
        tname, target_label, _ = flagged[-1]
        cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, tname, rver)
        return _revert_fallback_undo_entry(
            qc_task=tname,
            target_id=target_label if cfg["type"] == "multi" else None,
            is_bulk=False,
            previous_ratings=None,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
        )

    return False


def apply_plugin_action(
    action: PluginAction,
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list[str],
    current_page: int,
    total_participants: int,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    out_dir: str | None = None,
    emit_undo_event: bool = True,
) -> bool:
    """Execute one validated Tier-2 ``PluginAction`` prior to widget rendering."""
    qv = _viewer()
    ui = qv.st

    if isinstance(action, SetRatingAction):
        return _apply_shot_or_flag(
            action.qc_task,
            action.qc_task,
            action.rating,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            weapon_class=action.weapon_class,
            confidence=action.confidence,
            precision=action.precision,
            target_scope=action.target_scope,
            page_dwell_ms=action.page_dwell_ms,
            source=action.source,
        )

    if isinstance(action, FlagRegionAction):
        return _apply_shot_or_flag(
            action.qc_task,
            action.target_id,
            action.rating,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            undo=action.undo,
            weapon_class=action.weapon_class,
            confidence=action.confidence,
            precision=action.precision,
            target_scope=action.target_scope,
            page_dwell_ms=action.page_dwell_ms,
            source=action.source,
            emit_event=emit_undo_event if (action.undo or action.rating is None) else True,
        )

    if isinstance(action, SetBulkFacetsAction):
        rver = SessionManager.get_rating_version()
        nver = SessionManager.get_notes_version()
        cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, action.qc_task, rver)
        if action.rating not in cfg["scale"]:
            return False
        if cfg["type"] == "single":
            return _apply_shot_or_flag(
                action.qc_task,
                action.qc_task,
                action.rating,
                participant_id=participant_id,
                session_id=session_id,
                qc_pipeline=qc_pipeline,
                weapon_class=action.weapon_class,
                confidence=action.confidence,
                precision=action.precision,
                target_scope=action.target_scope,
                page_dwell_ms=action.page_dwell_ms,
                source=action.source,
            )

        pass_val = "PASS" if "PASS" in cfg["scale"] else cfg["scale"][0]
        target_facets = [f for f in action.facet_ids if f in cfg["facets"]] if action.facet_ids else list(cfg["facets"])
        if not target_facets:
            return False
        prev_ratings = {f: ui.session_state.get(qv._facet_rating_widget_key(action.qc_task, f, rver)) for f in cfg["facets"]}
        if action.rating != pass_val or action.weapon_class is not None:
            _push_page_undo_entry(action.qc_task, target_id=None, is_bulk=True, previous_ratings=prev_ratings)
        for facet in target_facets:
            ui.session_state[qv._facet_rating_widget_key(action.qc_task, facet, rver)] = action.rating
        if action.facet_ids:
            for facet in cfg["facets"]:
                fkey = qv._facet_rating_widget_key(action.qc_task, facet, rver)
                if ui.session_state.get(fkey) not in cfg["scale"]:
                    ui.session_state[fkey] = pass_val
        else:
            ui.session_state[qv._multifacet_bulk_widget_key(action.qc_task, rver)] = action.rating

        SessionManager.set_page_confirmed(True)
        if _get_active_sentinel_probe() is not None:
            _record_sentinel_probe_draft_for_task(
                action.qc_task,
                rver,
                nver,
                cfg,
                weapon_class=action.weapon_class,
                confidence=action.confidence,
                target_scope=action.target_scope or ("whole_brain_bulk" if not action.facet_ids else "region_or_facet"),
                increment_shots=1 if action.weapon_class else 0,
                emit_event=False,
            )
        else:
            qv._on_rating_change(participant_id, session_id, qc_pipeline, action.qc_task, rver, nver, cfg, emit_event=False)
        ratings_map = {f: ui.session_state.get(qv._facet_rating_widget_key(action.qc_task, f, rver)) for f in cfg["facets"]}
        _emit_gamification_event(
            RatingSubmittedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                item_token=SessionManager.get_active_slot_token(current_page),
                qc_task=str(action.qc_task),
                final_qc=SessionManager.derive_multifacet_final_qc(ratings_map),
                ratings=ratings_map,
                weapon_class=action.weapon_class,
                confidence=action.confidence,
                precision=action.precision,
                target_scope=action.target_scope,
                dwell_ms=max(0, int(action.page_dwell_ms)),
                source=action.source,
            )
        )
        return True

    if isinstance(action, CommitAndNavigateAction):
        prev_page, next_page = qv._filtered_adjacent_pages(
            current_page=current_page,
            total_participants=total_participants,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
            session_id=session_id,
        )
        if action.direction in ("previous", "prev"):
            return qv._trigger_previous_page(prev_page, from_hotkey=True, trigger_rerun=False)
        return qv._trigger_next_page(
            next_page,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
            total_participants=total_participants,
            from_hotkey=True,
            page_dwell_ms=action.page_dwell_ms,
            explicit_confirm=action.explicit_all_clear,
            trigger_rerun=False,
            out_dir=out_dir,
        )

    if isinstance(action, OpenReferenceRuleAction):
        SessionManager.set_show_reference_guide(True)
        SessionManager.set_sentinel_reference_rule_id(action.rule_id)
        SessionManager.set_sentinel_reference_query(action.query or "")
        _emit_gamification_event(
            RuleReferenceRequestedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                item_token=SessionManager.get_active_slot_token(current_page),
                qc_task=action.qc_task or (qc_tasks[0] if qc_tasks else ""),
                rule_id=action.rule_id,
                query=action.query,
                source=action.source,
            )
        )
        return True

    def _enter_standalone_arcade() -> bool:
        probe = _get_active_sentinel_probe()
        from_token = probe.slot_token if probe is not None else SessionManager.get_active_slot_token(current_page)
        if probe is not None:
            controller = _get_sentinel_controller()
            if controller is not None:
                controller.abandon_active_probe(reason="open_arcade")
                SessionManager.sync_sentinel_state_from_controller()
            else:
                state = SessionManager.get_sentinel_state()
                if isinstance(state, dict):
                    state["active_probe"] = None
                    state["draft"] = {}
        else:
            qv._save_current_page_qc_state(participant_id, session_id, qc_pipeline, qc_tasks)
        SessionManager.set_gamification_view_mode("arcade")
        _emit_gamification_event(
            NavigationEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                from_item_token=from_token,
                to_item_token=None,
                direction="arcade_enter",
                committed=SessionManager.is_page_confirmed(),
                dwell_ms=int(_compute_dwell_seconds(getattr(action, "page_dwell_ms", None)) * 1000),
            )
        )
        return True

    if getattr(action, "action_type", None) == "open_standalone_arcade":
        return _enter_standalone_arcade()

    if isinstance(action, UpdatePluginPrefAction):
        key = str(action.key or "").strip()
        profile = SessionManager.get_gamification_profile()
        pref_updates: dict[str, Any] = {}
        if key == "open_arcade":
            if bool(action.value):
                return _enter_standalone_arcade()
            SessionManager.set_gamification_view_mode("qc")
            return True
        if key == "toggle_reference_guide":
            next_show = False if action.value is False else (not SessionManager.get_show_reference_guide())
            SessionManager.set_show_reference_guide(next_show)
            if next_show:
                _emit_gamification_event(
                    RuleReferenceRequestedEvent(
                        session_id=SessionManager.get_qc_session_id() or "qc_session",
                        item_token=SessionManager.get_active_slot_token(current_page),
                        qc_task=qc_tasks[0] if qc_tasks else "",
                        source=action.source,
                    )
                )
            return True
        if key == "toggle_hotkey_help":
            next_show = False if action.value is False else (not SessionManager.get_show_hotkey_help())
            SessionManager.set_show_hotkey_help(next_show)
            return True
        if key == "panel_ratio" and isinstance(action.value, (int, float)):
            SessionManager.set_gamification_panel_ratio(float(action.value))
            pref_updates["panel_ratio"] = SessionManager.get_gamification_panel_ratio()
        elif key == "muted":
            SessionManager.set_gamification_muted(bool(action.value))
            pref_updates["muted"] = bool(action.value)
        elif key == "auto_crop":
            SessionManager.set_montage_auto_crop(bool(action.value))
            pref_updates["auto_crop"] = bool(action.value)
        elif key == "reduced_motion":
            gstate = SessionManager.get_gamification_state()
            gstate["reduced_motion"] = bool(action.value)
            pref_updates["reduced_motion"] = bool(action.value)
        elif key == "policy" and isinstance(action.value, str):
            SessionManager.set_gamification_policy(action.value)
        else:
            gstate = SessionManager.get_gamification_state()
            gstate[key] = action.value
        if pref_updates and profile is not None and hasattr(profile, "preferences") and hasattr(profile, "model_copy"):
            updated_prefs = profile.preferences.model_copy(update=pref_updates)
            updated_profile = profile.model_copy(update={"preferences": updated_prefs})
            _persist_rater_profile(updated_profile, out_dir)
        return True

    return False


def build_gamification_action_handlers(
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list[str],
    current_page: int,
    total_participants: int,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    out_dir: str | None = None,
) -> dict[str, Any]:
    """Build ``action_type -> handler`` map for ``QCActionBridge.flush_pending``."""

    def _handle(action: PluginAction) -> bool:
        return apply_plugin_action(
            action,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            current_page=current_page,
            total_participants=total_participants,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
            out_dir=out_dir,
        )

    return {
        "set_rating": _handle,
        "flag_region": _handle,
        "set_bulk_facets": _handle,
        "commit_and_navigate": _handle,
        "open_reference_rule": _handle,
        "update_plugin_pref": _handle,
    }


def build_hotkey_action_handlers(
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list[str],
    current_page: int,
    total_participants: int,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    out_dir: str | None = None,
) -> ActionHandlers:
    """Build ``ActionHandlers`` wired to QC Studio's shared pre-widget viewer actions."""
    qv = _viewer()
    prev_page, next_page = qv._filtered_adjacent_pages(
        current_page=current_page,
        total_participants=total_participants,
        participant_ids=participant_ids,
        qc_cohort=qc_cohort,
        session_id=session_id,
    )

    def _on_rate(rating: str, event: HotkeyEvent) -> None:
        _apply_hotkey_rating(
            rating,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            bulk=False,
            page_dwell_ms=event.page_dwell_ms,
        )

    def _on_bulk_rate(rating: str, event: HotkeyEvent) -> None:
        _apply_hotkey_rating(
            rating,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            bulk=True,
            page_dwell_ms=event.page_dwell_ms,
        )

    def _on_prev_subject(_event: HotkeyEvent) -> None:
        qv._trigger_previous_page(prev_page, from_hotkey=True, trigger_rerun=False)

    def _on_next_subject(event: HotkeyEvent) -> None:
        qv._trigger_next_page(
            next_page,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
            total_participants=total_participants,
            from_hotkey=True,
            page_dwell_ms=event.page_dwell_ms,
            explicit_confirm=False,
            trigger_rerun=False,
            out_dir=out_dir,
        )

    def _on_commit_and_next(event: HotkeyEvent) -> None:
        qv._trigger_next_page(
            next_page,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
            total_participants=total_participants,
            from_hotkey=True,
            page_dwell_ms=event.page_dwell_ms,
            explicit_confirm=True,
            trigger_rerun=False,
            out_dir=out_dir,
        )

    def _on_facet_step(delta: int, _event: HotkeyEvent) -> None:
        active_task = SessionManager.get_active_qc_task()
        if active_task not in qc_tasks and qc_tasks:
            active_task = qc_tasks[0]
            SessionManager.set_active_qc_task(active_task)
        rver = SessionManager.get_rating_version()
        cfg = qv._resolve_rating_cfg_for_task(participant_id, session_id, active_task, rver)
        if cfg["facets"]:
            next_idx = (SessionManager.get_active_qc_facet() + delta) % len(cfg["facets"])
            SessionManager.set_active_qc_facet(next_idx)

    def _on_task_step(delta: int, _event: HotkeyEvent) -> None:
        if not qc_tasks:
            return
        active_task = SessionManager.get_active_qc_task()
        cur_idx = qc_tasks.index(active_task) if active_task in qc_tasks else 0
        next_task = qc_tasks[(cur_idx + delta) % len(qc_tasks)]
        SessionManager.set_active_qc_task(next_task)
        SessionManager.set_active_qc_facet(0)

    def _on_toggle_autoplay(_event: HotkeyEvent) -> None:
        qv._trigger_toggle_autoplay(participant_id, session_id, qc_pipeline, qc_tasks, trigger_rerun=False)

    def _on_focus_notes(_event: HotkeyEvent) -> None:
        active_task = SessionManager.get_active_qc_task()
        if active_task not in qc_tasks and qc_tasks:
            active_task = qc_tasks[0]
        if active_task:
            qv._toggle_notes_editing_for_task(active_task)

    def _on_toggle_reference_guide(_event: HotkeyEvent) -> None:
        next_show = not SessionManager.get_show_reference_guide()
        SessionManager.set_show_reference_guide(next_show)
        if next_show and SessionManager.is_gamification_active():
            _emit_gamification_event(
                RuleReferenceRequestedEvent(
                    session_id=SessionManager.get_qc_session_id() or "qc_session",
                    item_token=SessionManager.get_or_create_page_item_token(current_page),
                    qc_task=qc_tasks[0] if qc_tasks else "",
                    source="hotkey",
                )
            )

    def _on_toggle_mute(_event: HotkeyEvent) -> None:
        SessionManager.set_gamification_muted(not SessionManager.is_gamification_muted())

    def _on_create_checkpoint(_event: HotkeyEvent) -> None:
        qv._trigger_create_checkpoint(participant_id, session_id, qc_pipeline, qc_tasks, out_dir)

    def _on_toggle_cheatsheet(_event: HotkeyEvent) -> None:
        SessionManager.set_show_hotkey_help(not SessionManager.get_show_hotkey_help())

    def _on_undo_last_action(event: HotkeyEvent) -> None:
        _trigger_undo_last_action(
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            current_page=current_page,
            total_participants=total_participants,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
            out_dir=out_dir,
            page_token=event.page_token or None,
            page_dwell_ms=event.page_dwell_ms,
        )

    def _on_escape_or_blur(_event: HotkeyEvent) -> None:
        if SessionManager.get_show_hotkey_help():
            SessionManager.set_show_hotkey_help(False)
        if SessionManager.get_show_reference_guide():
            SessionManager.set_show_reference_guide(False)

    def _on_toggle_hotkeys_enabled(_event: HotkeyEvent) -> None:
        SessionManager.set_hotkeys_enabled(not SessionManager.is_hotkeys_enabled())

    def _on_toggle_gamification_keys(_event: HotkeyEvent) -> None:
        SessionManager.set_gamification_keys_enabled(not SessionManager.is_gamification_keys_enabled())

    return ActionHandlers(
        on_rate=_on_rate,
        on_bulk_rate=_on_bulk_rate,
        on_prev_subject=_on_prev_subject,
        on_next_subject=_on_next_subject,
        on_commit_and_next=_on_commit_and_next,
        on_facet_step=_on_facet_step,
        on_task_step=_on_task_step,
        on_toggle_autoplay=_on_toggle_autoplay,
        on_focus_notes=_on_focus_notes,
        on_toggle_reference_guide=_on_toggle_reference_guide,
        on_toggle_mute=_on_toggle_mute,
        on_create_checkpoint=_on_create_checkpoint,
        on_toggle_cheatsheet=_on_toggle_cheatsheet,
        on_undo_last_action=_on_undo_last_action,
        on_escape_or_blur=_on_escape_or_blur,
        on_toggle_hotkeys_enabled=_on_toggle_hotkeys_enabled,
        on_toggle_gamification_keys=_on_toggle_gamification_keys,
    )
