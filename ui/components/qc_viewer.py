"""QC viewer component for displaying MRI, montage, and metrics panels."""

import base64
import binascii
import glob
import inspect
import math
import re
from typing import Any
import pandas as pd
import streamlit as st
import time
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from constants import (
    DEFAULT_GAMIFICATION_PANEL_RATIO,
    MONTAGE_HEIGHT,
    MESSAGES,
    ERROR_MESSAGES,
    SUCCESS_MESSAGES,
    INFO_MESSAGES,
    QC_RATINGS,
    SCREEN_SIZE_DEFAULT_PANEL_RATIOS,
    SESSION_KEYS,
    VIEW_MODES,
    OVERLAY_COLORMAPS,
    RATING_FACET_COLUMNS,
    DEFAULT_QC_RATING_NONE,
)
from utils.data_loaders import load_montage_data as _load_montage_data_uncached
from utils.config import parse_qc_config
from utils.navigation import request_navigation_rerun
from utils.path_helpers import sanitize_qc_task_slug
from utils.export import build_qc_results_dataframe, save_qc_results_to_csv, normalize_note_value
from managers.niivue_viewer_manager import NiivueViewerManager, NiivueViewerConfig
from managers.session_manager import SessionManager
from models import QCRecord
from components.interactive_image_viewer import prepare_image_data_uri, render_interactive_image
from components.iqm_viewer import _display_iqm_panel as display_iqm_distribution_panel
from components.qc_sentinel_gamification import (
    QC_UNDO_STACK_KEY,
    _apply_hotkey_rating,
    _apply_routed_voice_note,
    _apply_shot_or_flag,
    _award_real_scan_coins_and_persist,
    _build_active_voice_slot_context,
    _build_privacy_safe_sentinel_summary,
    _build_render_context,
    _clear_page_undo_stack,
    _collect_flagged_regions_for_tasks,
    _commit_active_sentinel_probe,
    _commit_explicit_all_clear_if_needed,
    _commit_real_scan_sentinel_and_coins,
    _compute_dwell_seconds,
    _display_sanitized_iqm_panel,
    _display_sanitized_montage_panel,
    _emit_gamification_event,
    _fill_pending_unshot_facets_for_commit,
    _get_active_gamification_host,
    _get_active_sentinel_probe,
    _get_or_load_rater_profile,
    _get_page_undo_stack,
    _get_sentinel_controller,
    _get_sentinel_manifest,
    _is_minimal_chrome_active,
    _normalize_sentinel_final_qc,
    _persist_rater_profile,
    _pop_page_undo_entry_matching,
    _push_page_undo_entry,
    _record_sentinel_probe_draft_for_task,
    _render_gamification_side_panel_body,
    _render_gamification_side_panel_column,
    _render_gamification_side_panel_fragment,
    _render_hotkey_cheatsheet_dialog,
    _render_primary_gamification_hud,
    _render_reference_guide_and_teaching_modals,
    _render_task_core_voice_note,
    _resolve_effective_out_dir,
    _trigger_undo_last_action,
    apply_plugin_action,
    build_gamification_action_handlers,
    build_hotkey_action_handlers,
    handle_voice_note_blob,
    poll_pending_voice_transcriptions,
)
from gamification.events import (
    NavigationEvent,
    NoteEditedEvent,
    RatingSubmittedEvent,
)
from gamification.protocol import SlotId
from models.sentinel_models import ActiveSentinelProbe
from sentinel.reference_viewer import render_reference_rule_drawer, render_teaching_dialog
from sentinel.telemetry import filter_out_sentinels

AUTOPLAY_RUN_CTX_KEY = "_autoplay_run_ctx"
PENDING_QC_SAVE_MSG_KEY = "pending_qc_save_msg"
MINIMAL_CHROME_DEFAULT_PANEL_RATIO = 0.50
_MINIMAL_CHROME_PANEL_RATIO_SEEDED_KEY = "_minimal_chrome_panel_ratio_seeded"

# Extra wait past the configured autoplay duration before advancing, so a rating click
# made right at the boundary has time to reach the server and self-save via on_change
# before the poll treats the interval as elapsed.
AUTOPLAY_ADVANCE_GRACE_SECONDS = 0.3


def _clean_filename(filename: str) -> str:
    """Return a compact tab label from an internal image key."""
    # Functional-style names: ses/task/run are the most informative tokens.
    pattern = r"((?:ses-[^_]+_)?(?:task-[^_]+_?)?(?:run-[^_]+)?)"
    match = re.search(pattern, filename)
    if match and match.group(1):
        clean_label = match.group(1).strip("_")
        if clean_label:
            return clean_label

    # Remove extension suffix added during key construction.
    clean = re.sub(r"_(svg|png|jpeg)$", "", filename)
    # For anatomy-like keys, strip subject-prefixed path fragments.
    if "sub-" in clean:
        clean = re.sub(r"^.*sub-[^_]+_", "", clean)
    return clean or filename


def _pause_autoplay_for_notes_edit() -> None:
    """Stop autoplay when the user explicitly starts editing notes."""
    SessionManager.set_autoplay_enabled(False)
    SessionManager.set_autoplay_start_time(0.0)


def _notes_edit_mode_key(qc_task: str) -> str:
    return f"_notes_edit_mode_{qc_task}"


def _toggle_notes_editing_for_task(qc_task: str) -> None:
    """Reveal the notes box and pause autoplay until the user is done."""
    st.session_state[_notes_edit_mode_key(qc_task)] = True
    _pause_autoplay_for_notes_edit()


def _save_and_toggle_notes_editing_for_task(
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_task: str,
    rver: int,
    nver: int,
    rating_config: dict[str, Any] | None = None,
) -> None:
    """Persist the current task state before enabling note editing."""
    _on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, rating_config)
    _toggle_notes_editing_for_task(qc_task)


def _save_and_start_autoplay(
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_tasks: list,
) -> None:
    """Persist the current page before enabling autoplay."""
    _save_current_page_qc_state(participant_id, session_id, qc_pipeline, qc_tasks)
    SessionManager.set_autoplay_enabled(True)
    SessionManager.set_autoplay_start_time(time.time())


def _is_real_streamlit_widget(widget: Any) -> bool:
    """True when ``widget`` belongs to the real Streamlit module rather than a test MagicMock."""
    return callable(widget) and "streamlit" in str(getattr(widget, "__module__", ""))


def _iframe_supports_tab_index() -> bool:
    """True when ``st.iframe`` explicitly declares a ``tab_index`` keyword parameter."""
    try:
        sig = inspect.signature(st.iframe)
    except (TypeError, ValueError):
        return False
    return "tab_index" in sig.parameters


def _save_current_page_qc_state(
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_tasks: list,
) -> None:
    """Flush the current page widgets into session records without changing navigation.

    Seam 5 firewall: never flush while a blind Sentinel probe is active.
    Under active gamification (Two-Stage Default-PASS Commit), never flush
    unconfirmed defaults before the rater has explicitly confirmed or shot.
    """
    if _get_active_sentinel_probe() is not None:
        return
    if SessionManager.is_gamification_active() is True and SessionManager.is_page_confirmed() is not True:
        return
    _record_all_qc_tasks(participant_id, session_id, qc_pipeline, qc_tasks)


def _extract_montage_parent_context(key: str, base_label: str) -> str:
    """Extract a concise parent-directory label from an internal montage key for collision disambiguation."""
    key_str = str(key or "").strip()
    if not key_str:
        return ""
    if "/" in key_str or "\\" in key_str:
        parts = [part for part in Path(key_str).parent.parts if part and part not in {"/", "\\", "."}]
        meaningful = [part for part in parts if not part.startswith("sub-") and part != base_label]
        if meaningful:
            return meaningful[-1]
        return parts[-1] if parts else ""

    stem = re.sub(r"_(svg|png|jpeg)$", "", key_str)
    prefix = ""
    if base_label:
        suffix_token = f"_{base_label}"
        if stem.endswith(suffix_token):
            prefix = stem[: -len(suffix_token)]
        elif base_label in stem:
            prefix = stem.split(base_label, 1)[0].rstrip("_")
    if not prefix:
        return ""

    tokens = [tok for tok in prefix.split("_") if tok]
    meaningful = [tok for tok in tokens if not tok.startswith("sub-") and tok != base_label]
    if meaningful:
        return meaningful[-1]
    return tokens[-1] if tokens else ""


def _unique_montage_tab_names(image_keys: list[str]) -> list[str]:
    """Ensure each montage tab label is unique, disambiguating collisions via parent directory."""
    base_labels = [_clean_filename(key) for key in image_keys]
    base_totals: dict[str, int] = {}
    for label in base_labels:
        base_totals[label] = base_totals.get(label, 0) + 1

    candidates: list[str] = []
    for key, base_label in zip(image_keys, base_labels):
        if base_totals[base_label] > 1:
            parent_ctx = _extract_montage_parent_context(key, base_label)
            if parent_ctx:
                candidates.append(f"{parent_ctx} / {base_label}")
                continue
        candidates.append(base_label)

    labels: list[str] = []
    counts: dict[str, int] = {}
    for candidate in candidates:
        count = counts.get(candidate, 0)
        counts[candidate] = count + 1
        if count == 0:
            labels.append(candidate)
        else:
            labels.append(f"{candidate} ({count + 1})")
    return labels


def try_autoplay_advance_if_due(
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_task: str | None,
    qc_tasks: list | None,
    total_participants: int | None,
    qc_cohort: list | None = None,
    participant_ids: list | None = None,
    out_dir: str | None = None,
) -> None:
    """If autoplay interval elapsed, save ratings and go to next page (or stop at end).

    Called from the autoplay sidebar fragment. Uses ``st.rerun()`` when it advances or
    stops so the full app reloads on a new cohort row.
    """
    if participant_id is None or not total_participants:
        return
    if not SessionManager.is_autoplay_enabled():
        return
    start_time = SessionManager.get_autoplay_start_time()
    if start_time <= 0:
        return
    elapsed = time.time() - start_time
    duration = SessionManager.get_autoplay_duration()
    if elapsed < duration + AUTOPLAY_ADVANCE_GRACE_SECONDS:
        return
    tasks = list(qc_tasks or [])
    if not tasks:
        tasks = [qc_task] if qc_task else ["anat_wf_qc"]

    # Seam 4: If an interstitial Sentinel probe is active, grade it cleanly without
    # touching qc_records or advancing the real cohort page.
    if _get_active_sentinel_probe() is not None:
        committed, eval_bundle = _commit_active_sentinel_probe(
            qc_tasks=tasks,
            out_dir=out_dir,
            explicit_confirm=False,
        )
        if committed:
            if eval_bundle is not None and eval_bundle.teaching_payload is not None:
                SessionManager.set_autoplay_enabled(False)
                SessionManager.set_autoplay_start_time(0.0)
            elif SessionManager.is_autoplay_enabled():
                SessionManager.set_autoplay_start_time(time.time())
            request_navigation_rerun(st)
        return

    current_page = SessionManager.get_current_page()
    _, next_page = _filtered_adjacent_pages(
        current_page=current_page, total_participants=total_participants, participant_ids=participant_ids, qc_cohort=qc_cohort, session_id=session_id
    )

    dest_page = next_page
    if next_page is not None:
        _record_all_qc_tasks(participant_id, session_id, qc_pipeline, tasks)
        SessionManager.set_current_page(next_page)
        SessionManager.set_autoplay_start_time(time.time())
    else:
        _record_all_qc_tasks(participant_id, session_id, qc_pipeline, tasks)
        if _has_active_subject_filter() and not _filtered_cohort_complete_for_tasks(
            tasks, qc_cohort, participant_ids, session_id, total_participants
        ):
            msg = "⚠️ Some subjects remain unrated. Remove the filter to continue autoplay through the remaining subjects."
            st.info(msg)
            st.session_state["_pending_incomplete_cohort_msg"] = msg
        elif not _has_active_subject_filter() and (
            qc_cohort
            and SessionManager.all_qc_cohort_pages_complete_for_tasks(tasks, qc_cohort)
            or not qc_cohort
            and participant_ids
            and session_id
            and _cohort_entries_for_filter(qc_cohort, participant_ids, session_id, total_participants)
            and SessionManager.all_qc_cohort_pages_complete_for_tasks(
                tasks, _cohort_entries_for_filter(qc_cohort, participant_ids, session_id, total_participants)
            )
        ):
            dest_page = total_participants + 1
            SessionManager.set_current_page(dest_page)
        SessionManager.set_autoplay_enabled(False)
        SessionManager.set_autoplay_start_time(0.0)

    _commit_real_scan_sentinel_and_coins(
        qc_pipeline=str(qc_pipeline or ""),
        qc_tasks=[str(t) for t in tasks],
        participant_id=participant_id,
        session_id=session_id,
        dwell_time_sec=elapsed,
        dest_page=dest_page,
        out_dir=out_dir,
        award_without_controller=False,
    )

    request_navigation_rerun(st)


def _render_autoplay_countdown_main_banner() -> None:
    """Large, visible countdown above the QC viewer (client-side ticks; no fragment redraw)."""
    if SessionManager.is_gamification_active():
        return
    if not SessionManager.is_autoplay_enabled():
        return
    t0 = SessionManager.get_autoplay_start_time()
    if t0 <= 0:
        return
    duration = float(SessionManager.get_autoplay_duration())
    deadline_ms = int((t0 + duration) * 1000)
    secs_now = max(0, int(math.ceil(duration - (time.time() - t0) - 1e-9)))
    banner_html = f"""
		<div style="font-family:system-ui,sans-serif;padding:10px 14px;background:#153448;
		  color:#f8fafc;border-radius:10px;margin:0 0 12px 0;display:flex;align-items:center;
		  gap:10px;flex-wrap:wrap;">
		  <span style="font-size:1.35rem;">⏱️</span>
		  <span style="opacity:0.95;">Next page in</span>
		  <span id="qc_autoplay_sec" style="font-size:1.75rem;font-weight:700;min-width:2ch;
		    text-align:center;">{secs_now}</span>
		  <span style="opacity:0.95;">s</span>
		</div>
		<script>
		(function() {{
		  const deadline = {deadline_ms};
		  const el = document.getElementById("qc_autoplay_sec");
		  function tick() {{
		    if (!el) return;
		    const sec = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
		    el.textContent = sec;
		  }}
		  tick();
		  setInterval(tick, 150);
		}})();
		</script>
		"""
    if _iframe_supports_tab_index():
        st.iframe(banner_html, height=76, tab_index=-1)
    else:
        st.iframe(banner_html, height=76)


@st.fragment(run_every=timedelta(milliseconds=400))
def _autoplay_fragment_advance_only() -> None:
    """Periodic server check to advance when the interval elapses (sidebar; no countdown UI here)."""
    ctx = st.session_state.get(AUTOPLAY_RUN_CTX_KEY)
    if not ctx or not SessionManager.is_autoplay_enabled():
        return
    try_autoplay_advance_if_due(
        participant_id=ctx.get("participant_id"),
        session_id=ctx.get("session_id"),
        qc_pipeline=ctx.get("qc_pipeline"),
        qc_task=ctx.get("qc_task"),
        qc_tasks=ctx.get("qc_tasks"),
        total_participants=ctx.get("total_participants"),
        qc_cohort=ctx.get("qc_cohort"),
        participant_ids=ctx.get("participant_ids"),
        out_dir=ctx.get("out_dir"),
    )


def _render_tasks_in_viewer(
    *,
    tasks: list[str],
    multi_task: bool,
    dataset_dir,
    qc_config_path: str,
    substitution_values: dict,
    selected_panels: dict,
    show_niivue: bool,
    show_montage: bool,
    show_iqm: bool,
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    compact_split_ratio: float = 0.0,
    side_panel_active: bool = False,
    minimal_chrome: bool = False,
    active_probe: ActiveSentinelProbe | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Render all QC tasks and their rating forms, returning parsed configs and rating configs."""
    parsed_cfgs: dict[str, dict[str, Any]] = {}
    rating_cfgs: dict[str, dict[str, Any]] = {}
    probe = active_probe if isinstance(active_probe, ActiveSentinelProbe) else _get_active_sentinel_probe()

    for i, tname in enumerate(tasks):
        qc_config = parse_qc_config(qc_config_path, tname, substitution_values)
        parsed_cfgs[tname] = qc_config
        display_label = qc_config.get("display_name") or tname
        rating_cfg = _task_rating_config(qc_config.get("rating"))
        rating_cfgs[tname] = rating_cfg
        st.session_state.setdefault("_qc_rating_cfg_by_task", {})[tname] = rating_cfg
        if multi_task and i > 0:
            st.divider()

        probe_assets = (
            probe.sanitized_assets.get(tname)
            if (probe is not None and isinstance(probe.sanitized_assets, dict) and tname in probe.sanitized_assets)
            else None
        )
        if probe_assets is not None:
            probe_mri = probe_assets.get("mri_data") or {}
            probe_montage = probe_assets.get("montage_data") or {}
            probe_captions = probe_assets.get("virtual_captions") or {}
            probe_iqm = probe_assets.get("iqm_data") or {}
            task_has_data_sources = bool(probe_mri or probe_montage or probe_iqm.get("metrics"))
            task_has_niivue = show_niivue and ("base_mri_image_bytes" in probe_mri)
            if task_has_niivue and (show_montage or show_iqm):
                _display_niivue_with_secondary_panel(
                    dataset_dir,
                    selected_panels,
                    qc_config,
                    participant_id,
                    session_id,
                    tname,
                    qc_config_path=qc_config_path,
                    compact_split_ratio=compact_split_ratio,
                    probe_assets=probe_assets,
                    probe_slot_token=probe.slot_token,
                )
            elif task_has_niivue:
                _display_niivue_full_width(
                    dataset_dir,
                    qc_config,
                    participant_id,
                    session_id,
                    tname,
                    probe_mri_data=probe_mri,
                    probe_slot_token=probe.slot_token,
                )
            elif show_montage and show_iqm:
                _display_sanitized_montage_panel(probe_montage, probe_captions, display_label=display_label)
                st.divider()
                _display_sanitized_iqm_panel(probe_iqm)
            elif show_montage:
                _display_sanitized_montage_panel(probe_montage, probe_captions, display_label=display_label)
            elif show_iqm:
                _display_sanitized_iqm_panel(probe_iqm)
        else:
            task_has_data_sources = _task_has_data_sources(qc_config, dataset_dir)
            task_has_niivue = (
                show_niivue
                and bool(qc_config.get("base_mri_image_path"))
                and _path_spec_has_existing_file(qc_config.get("base_mri_image_path"), dataset_dir)
            )
            if task_has_niivue and show_montage and show_iqm:
                _display_niivue_with_secondary_panel(
                    dataset_dir,
                    selected_panels,
                    qc_config,
                    participant_id,
                    session_id,
                    tname,
                    qc_config_path=qc_config_path,
                    compact_split_ratio=compact_split_ratio,
                )
            elif task_has_niivue and show_montage:
                _display_niivue_with_secondary_panel(
                    dataset_dir,
                    selected_panels,
                    qc_config,
                    participant_id,
                    session_id,
                    tname,
                    qc_config_path=qc_config_path,
                    compact_split_ratio=compact_split_ratio,
                )
            elif task_has_niivue and show_iqm:
                _display_niivue_with_secondary_panel(
                    dataset_dir,
                    selected_panels,
                    qc_config,
                    participant_id,
                    session_id,
                    tname,
                    qc_config_path=qc_config_path,
                    compact_split_ratio=compact_split_ratio,
                )
            elif task_has_niivue:
                _display_niivue_full_width(dataset_dir, qc_config, participant_id, session_id, tname)
            elif show_montage and show_iqm:
                _display_montage_panel(dataset_dir, qc_config)
                st.divider()
                display_iqm_distribution_panel(
                    qc_config,
                    qc_config_path,
                    participant_id,
                    session_id,
                    dataset_dir,
                )
            elif show_montage:
                _display_montage_panel(dataset_dir, qc_config)
            elif show_iqm:
                display_iqm_distribution_panel(
                    qc_config,
                    qc_config_path,
                    participant_id,
                    session_id,
                    dataset_dir,
                )

        _display_qc_rating_for_task(
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_task=tname,
            display_label=display_label,
            notes_height=88 if multi_task else 120,
            rating_config=rating_cfg,
            task_has_data_sources=task_has_data_sources,
            side_panel_active=side_panel_active,
            side_panel_ratio=compact_split_ratio,
            minimal_chrome=minimal_chrome,
        )

    return parsed_cfgs, rating_cfgs


def _resolve_gamification_panel_ratio(host: Any, minimal_chrome: bool) -> float:
    """Resolve the right-hand gamification split ratio.

    Minimal-chrome 3D plugins default to a balanced 50/50 split on first render
    when no explicit user override has been chosen (e.g., fresh session or
    landing-page screen-size preset such as ``"14 or less"`` -> 0.35), while
    preserving any explicit user choice (35% / 45% / 50%) from the in-range menu
    or caller session state.
    """
    if not minimal_chrome:
        return SessionManager.get_gamification_panel_ratio()

    state = getattr(st, "session_state", None)
    already_seeded = bool(state.get(_MINIMAL_CHROME_PANEL_RATIO_SEEDED_KEY) is True) if hasattr(state, "get") else False
    if not already_seeded:
        raw_ratio = state.get(SESSION_KEYS["gamification_panel_ratio"]) if hasattr(state, "get") else None
        is_numeric = isinstance(raw_ratio, (int, float)) and not isinstance(raw_ratio, bool)
        screen_size = str(SessionManager.get_rater_screen_size() or "").strip()
        screen_seeded_ratio = SCREEN_SIZE_DEFAULT_PANEL_RATIOS.get(screen_size) if screen_size else None
        plugin_meta = getattr(getattr(host, "plugin", None), "metadata", None)
        plugin_default_ratio = getattr(plugin_meta, "default_panel_ratio", None)
        auto_seeded_default = bool(state.get("_gamification_panel_ratio_seeded") is True) if hasattr(state, "get") else False

        should_upgrade_to_balanced = (
            (not is_numeric)
            or abs(float(raw_ratio) - DEFAULT_GAMIFICATION_PANEL_RATIO) < 1e-6
            or (screen_seeded_ratio is not None and abs(float(raw_ratio) - float(screen_seeded_ratio)) < 1e-6)
            or (auto_seeded_default and isinstance(plugin_default_ratio, (int, float)) and abs(float(raw_ratio) - float(plugin_default_ratio)) < 1e-6)
        )
        if should_upgrade_to_balanced:
            SessionManager.set_gamification_panel_ratio(MINIMAL_CHROME_DEFAULT_PANEL_RATIO)
        if state is not None:
            try:
                state[_MINIMAL_CHROME_PANEL_RATIO_SEEDED_KEY] = True
            except Exception:  # noqa: BLE001
                pass
    return SessionManager.get_gamification_panel_ratio()


def display_qc_viewers(
    dataset_dir,
    qc_config_path: str,
    substitution_values: dict,
    participant_id: str = None,
    session_id: str = None,
    qc_pipeline: str = None,
    qc_task: str = None,
    qc_tasks: list | None = None,
    total_participants: int = None,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
) -> None:
    """Display QC viewers (Niivue, MONTAGE, IQM) for one or more tasks from ``qc.json``."""
    cohort_eff = qc_cohort
    if cohort_eff is None and participant_ids:
        sid = session_id or "ses-01"
        cohort_eff = []
        for p in participant_ids:
            ps = str(p).strip()
            if not ps.startswith("sub-"):
                ps = f"sub-{ps}"
            cohort_eff.append({"participant_id": ps, "session_id": sid})

    tasks = list(qc_tasks or [])
    if not tasks:
        tasks = [qc_task] if qc_task else ["anat_wf_qc"]

    multi_task = len(tasks) > 1

    selected_panels = SessionManager.get_selected_panels()
    selected_panels = {
        "niivue": selected_panels.get("niivue_col", selected_panels.get("niivue", True)),
        "montage": selected_panels.get("montage_col", selected_panels.get("montage", True)),
        "iqm": selected_panels.get("iqm_col", selected_panels.get("iqm", False)),
    }

    show_niivue = selected_panels.get("niivue", True)
    show_montage = selected_panels.get("montage", True)
    show_iqm = selected_panels.get("iqm", False)

    host = _get_active_gamification_host()
    gamification_active = host is not None
    minimal_chrome = _is_minimal_chrome_active(host)
    has_side_panel = bool(gamification_active and SlotId.SIDE_PANEL_RIGHT in host.plugin.metadata.supported_slots)
    side_panel_ratio = _resolve_gamification_panel_ratio(host, minimal_chrome=minimal_chrome) if has_side_panel else 0.0
    active_probe = _get_active_sentinel_probe()
    SessionManager.set_active_real_slot_context(
        participant_id=None if active_probe is not None else participant_id,
        session_id=None if active_probe is not None else session_id,
        qc_pipeline=qc_pipeline,
        qc_task=tasks[0] if tasks else qc_task,
    )

    if SessionManager.get_pending_transcription_manager() is not None:
        poll_pending_voice_transcriptions(
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_task=tasks[0] if tasks else qc_task,
        )

    _render_autoplay_countdown_main_banner()

    if pending_toast := SessionManager.pop_sentinel_pending_toast():
        if _is_real_streamlit_widget(getattr(st, "toast", None)):
            try:
                st.toast(pending_toast)
            except Exception:
                pass

    if pending_dwell := st.session_state.pop("_pending_dwell_gate_msg", None):
        st.warning(pending_dwell)

    primary_task = tasks[0]
    primary_targets: list = []
    if gamification_active:
        primary_targets = _render_primary_gamification_hud(
            host=host,
            qc_config_path=qc_config_path,
            substitution_values=substitution_values,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            primary_task=primary_task,
            tasks=tasks,
            total_participants=total_participants,
            active_probe=active_probe,
        )

    if has_side_panel:
        ratio = side_panel_ratio
        main_col, side_col = st.columns([round(1.0 - ratio, 4), round(ratio, 4)], gap="medium")
        with main_col:
            _render_tasks_in_viewer(
                tasks=tasks,
                multi_task=multi_task,
                dataset_dir=dataset_dir,
                qc_config_path=qc_config_path,
                substitution_values=substitution_values,
                selected_panels=selected_panels,
                show_niivue=show_niivue,
                show_montage=show_montage,
                show_iqm=show_iqm,
                participant_id=participant_id,
                session_id=session_id,
                qc_pipeline=qc_pipeline,
                compact_split_ratio=ratio,
                side_panel_active=True,
                minimal_chrome=minimal_chrome,
            )
        with side_col:
            _render_gamification_side_panel_column(
                host=host,
                participant_id=participant_id,
                session_id=session_id,
                qc_pipeline=qc_pipeline,
                primary_task=primary_task,
                tasks=tasks,
                total_participants=total_participants,
                participant_ids=participant_ids,
                qc_cohort=cohort_eff,
                primary_targets=primary_targets,
                active_probe=active_probe,
            )
    else:
        _render_tasks_in_viewer(
            tasks=tasks,
            multi_task=multi_task,
            dataset_dir=dataset_dir,
            qc_config_path=qc_config_path,
            substitution_values=substitution_values,
            selected_panels=selected_panels,
            show_niivue=show_niivue,
            show_montage=show_montage,
            show_iqm=show_iqm,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            compact_split_ratio=0.0,
            side_panel_active=False,
            minimal_chrome=minimal_chrome,
        )

    _render_reference_guide_and_teaching_modals(
        host=host,
        gamification_active=gamification_active,
        qc_pipeline=qc_pipeline,
        primary_task=primary_task,
        tasks=tasks,
        total_participants=total_participants,
        primary_targets=primary_targets,
    )


def _display_niivue_with_secondary_panel(
    dataset_dir,
    selected_panels: dict,
    qc_config,
    participant_id: str = None,
    session_id: str = None,
    task_suffix: str = "",
    qc_config_path: str = None,
    *,
    compact_split_ratio: float = 0.0,
    probe_assets: dict[str, Any] | None = None,
    probe_slot_token: str | None = None,
) -> None:
    """Display Niivue with secondary panel(s), switching to full-width tabs under >=30% split.

    Niivue controls are hidden in an expander attached to the Niivue viewer.
    Used when Niivue is selected with either montage or IQM panel.

    Args:
        dataset_dir: Root dataset directory
        selected_panels: Dictionary of selected panels
        qc_config: QC configuration object
        participant_id: Current participant ID
        session_id: Current session ID
        task_suffix: Task key suffix for per-task state isolation
        qc_config_path: Path to the QC configuration file (needed to resolve IQM source paths)
        compact_split_ratio: Right-side panel width ratio; when >= 0.30, switches from
            nested ``st.columns([0.3, 0.7])`` to full-width ``st.tabs`` so NiiVue is never crushed.
        probe_assets: Optional pre-sanitized Sentinel asset payload for blind probe rendering.
        probe_slot_token: Optional opaque slot token for blind NiiVue stealth keys.
    """
    probe_mri = probe_assets.get("mri_data") if isinstance(probe_assets, dict) else None
    probe_montage = probe_assets.get("montage_data") if isinstance(probe_assets, dict) else None
    probe_captions = probe_assets.get("virtual_captions") if isinstance(probe_assets, dict) else None
    probe_iqm = probe_assets.get("iqm_data") if isinstance(probe_assets, dict) else None
    has_overlay = bool(probe_mri.get("overlay_mri_image_bytes")) if isinstance(probe_mri, dict) else bool(qc_config.get("overlay_mri_image_path"))

    def _call_render_viewer(niivue_config) -> None:
        if probe_mri is not None:
            NiivueViewerManager.render_viewer(
                dataset_dir,
                qc_config,
                niivue_config,
                participant_id,
                session_id,
                task_suffix=task_suffix,
                preloaded_mri_data=probe_mri,
                slot_token=probe_slot_token,
                filename_override=probe_mri.get("base_mri_virtual_name"),
            )
        else:
            NiivueViewerManager.render_viewer(dataset_dir, qc_config, niivue_config, participant_id, session_id, task_suffix=task_suffix)

    def _call_montage() -> None:
        if probe_assets is not None:
            _display_sanitized_montage_panel(probe_montage or {}, probe_captions, display_label=task_suffix or "montage")
        else:
            _display_montage_panel(dataset_dir, qc_config)

    def _call_iqm() -> None:
        if probe_assets is not None:
            _display_sanitized_iqm_panel(probe_iqm)
        else:
            display_iqm_distribution_panel(
                qc_config,
                qc_config_path,
                participant_id,
                session_id,
                dataset_dir,
            )

    if compact_split_ratio >= 0.30:
        tab_labels = [MESSAGES["niivue_header"]]
        has_montage = bool(selected_panels.get("montage", False))
        has_iqm = bool(selected_panels.get("iqm", False))
        if has_montage:
            tab_labels.append(MESSAGES["montage_header"])
        if has_iqm:
            tab_labels.append(MESSAGES["metrics_header"])

        tabs = st.tabs(tab_labels)
        tab_idx = 0
        with tabs[tab_idx]:
            st.caption(MESSAGES["niivue_header"])
            niivue_config = _get_or_render_niivue_config(
                task_suffix,
                has_overlay=has_overlay,
            )
            _call_render_viewer(niivue_config)
            with st.expander("🎮 Niivue Controls", expanded=False):
                NiivueViewerManager.render_controls_panel(state_suffix=task_suffix)
        tab_idx += 1

        if has_montage:
            with tabs[tab_idx]:
                _call_montage()
            tab_idx += 1

        if has_iqm:
            with tabs[tab_idx]:
                _call_iqm()
        return

    viewer_col, panel_col = st.columns([0.3, 0.7], gap="small")

    # Left column: Niivue viewer with hidden controls at bottom
    with viewer_col:
        st.caption(MESSAGES["niivue_header"])
        # Get niivue config from session state or render_controls_panel
        niivue_config = _get_or_render_niivue_config(
            task_suffix,
            has_overlay=has_overlay,
        )

        # Render viewer at top
        _call_render_viewer(niivue_config)

        # Render controls in expander at bottom
        with st.expander("🎮 Niivue Controls", expanded=False):
            NiivueViewerManager.render_controls_panel(state_suffix=task_suffix)

    # Right column: Montage or IQM panel
    with panel_col:
        if selected_panels.get("montage", False):
            _call_montage()
        if selected_panels.get("iqm", False):
            if selected_panels.get("montage", False):
                st.divider()
            _call_iqm()


def _display_niivue_full_width(
    dataset_dir,
    qc_config,
    participant_id: str = None,
    session_id: str = None,
    task_suffix: str = "",
    *,
    probe_mri_data: dict[str, Any] | None = None,
    probe_slot_token: str | None = None,
) -> None:
    """Display Niivue in full width with hidden controls in an expander at bottom.

    Args:
            dataset_dir: Root dataset directory
            qc_config: QC configuration object
            participant_id: Current participant ID
            session_id: Current session ID
    """
    has_overlay = (
        bool(probe_mri_data.get("overlay_mri_image_bytes")) if isinstance(probe_mri_data, dict) else bool(qc_config.get("overlay_mri_image_path"))
    )
    # Get niivue config from session state or render_controls_panel
    niivue_config = _get_or_render_niivue_config(
        task_suffix,
        has_overlay=has_overlay,
    )

    st.subheader(MESSAGES["niivue_header"])

    # Render viewer at top
    if probe_mri_data is not None:
        NiivueViewerManager.render_viewer(
            dataset_dir,
            qc_config,
            niivue_config,
            participant_id,
            session_id,
            task_suffix=task_suffix,
            preloaded_mri_data=probe_mri_data,
            slot_token=probe_slot_token,
            filename_override=probe_mri_data.get("base_mri_virtual_name"),
        )
    else:
        NiivueViewerManager.render_viewer(dataset_dir, qc_config, niivue_config, participant_id, session_id, task_suffix=task_suffix)

    # Render controls in expander at bottom
    with st.expander("🎮 Niivue Controls", expanded=False):
        NiivueViewerManager.render_controls_panel(state_suffix=task_suffix)


def _get_or_render_niivue_config(state_suffix: str = "", has_overlay: bool = False):
    """Return NiivueViewerConfig; use per-task session state when ``state_suffix`` is set."""
    state_key = "niivue_config" if not state_suffix else f"niivue_config_{state_suffix}"
    if state_key not in st.session_state:
        default_config = NiivueViewerConfig(
            view_mode=VIEW_MODES[0],
            overlay_colormap=OVERLAY_COLORMAPS[0],
            show_crosshair=False,
            radiological=False,
            show_colorbar=True,
            interpolation=True,
            show_overlay=has_overlay,
        )
        st.session_state[state_key] = default_config

    return st.session_state[state_key]


@st.cache_data(show_spinner=False, max_entries=128)
def _load_montage_data_cached(dataset_dir, qc_config, max_montage_rows, max_montage_cols, auto_crop: bool = False):
    """Cached wrapper around ``data_loaders.load_montage_data``."""
    return _load_montage_data_uncached(dataset_dir, qc_config, max_montage_rows, max_montage_cols, auto_crop=auto_crop)


def _render_interactive_zoom_toggle(toggle_key: str = "qc_interactive_zoom_toggle") -> bool:
    """Render an optional interactive pan/zoom/box-crop toggle safely under mocked ``st``."""
    if not _is_real_streamlit_widget(getattr(st, "checkbox", None)):
        return SessionManager.is_interactive_zoom_enabled()
    try:
        enabled = st.checkbox(
            "🔍 Interactive Zoom/Crop",
            value=SessionManager.is_interactive_zoom_enabled(),
            key=toggle_key,
            help="Scroll to zoom (1x-8x), drag to pan, Shift+drag to box-zoom, 0 to reset.",
        )
        SessionManager.set_interactive_zoom_enabled(bool(enabled))
        return bool(enabled)
    except Exception:
        return SessionManager.is_interactive_zoom_enabled()


def _display_montage_panel(dataset_dir, qc_config) -> None:
    """Display SVG/PNG/JPEG montage panel with tabs for multiple images.

    If multiple image files are available, renders them as separate tabs.
    If only one image file is available, displays it directly.

    Supports:
    - SVG: Rendered safely as base64 ``<img src="data:image/svg+xml;base64,...">`` (or interactive viewer)
    - PNG/JPEG: Displayed using ``st.image()`` (or interactive viewer when zoom is toggled on)

    Args:
            dataset_dir: Root dataset directory
            qc_config: QC configuration object
    """
    st.caption(MESSAGES["montage_header"])

    # Get montage grid settings from session manager
    max_montage_rows = SessionManager.get_montage_max_rows()
    max_montage_cols = SessionManager.get_montage_max_cols()
    auto_crop = SessionManager.get_montage_auto_crop()

    image_data = _load_montage_data_cached(dataset_dir, qc_config, max_montage_rows, max_montage_cols, auto_crop=auto_crop)

    if image_data:
        display_name = str(qc_config.get("display_name", "montage") if isinstance(qc_config, dict) else "montage")
        toggle_slug = re.sub(r"[^A-Za-z0-9_]+", "_", display_name).strip("_") or "montage"
        _render_interactive_zoom_toggle(toggle_key=f"qc_interactive_zoom_{toggle_slug}")

        ordered_items = list(image_data.items())
        if len(image_data) > 1 and "montage" in image_data:
            overview_entry = ("montage", image_data["montage"])
            individual_entries = [(key, value) for key, value in ordered_items if key != "montage"]
            ordered_items = [overview_entry, *individual_entries]

        if len(ordered_items) > 1:
            tab_names = []
            iter_items = ordered_items
            if "montage" in image_data:
                tab_names.append("Overview")
                iter_items = [("montage", image_data["montage"])] + [item for item in ordered_items if item[0] != "montage"]
                remaining_keys = [key for key, _ in iter_items[1:]]
            else:
                remaining_keys = [key for key, _ in ordered_items]
            tab_names.extend(_unique_montage_tab_names(remaining_keys))
            tabs = st.tabs(tab_names)
            for tab, (filename, data) in zip(tabs, iter_items):
                with tab:
                    _render_image(data, filename)
        else:
            # Single image - display directly
            filename, data = ordered_items[0]
            _render_image(data, filename)
    else:
        st.info(ERROR_MESSAGES["montage_not_found"])


def _render_image(image_data: dict, filename: str, *, viewer_key: str | None = None) -> None:
    """Render a single image (SVG, PNG, or JPEG) in Streamlit.

    SVGs are rendered via base64 ``<img src="data:image/svg+xml;base64,...">``
    (never ``st.iframe``) to eliminate iframe keyboard focus traps while
    preserving CSS ``@keyframes`` animations and preventing XSS. When
    interactive zoom/crop mode is enabled, delegates to
    :func:`render_interactive_image`.

    Args:
            image_data: Dict with keys 'type' and 'content'
            filename: Name of the image file for display
            viewer_key: Optional explicit Streamlit key for the interactive viewer
    """
    image_type = image_data.get("type")
    content = image_data.get("content")

    if SessionManager.is_interactive_zoom_enabled() and image_type in ("svg", "png", "jpeg") and content is not None:
        safe_slug = re.sub(r"[^A-Za-z0-9_]+", "_", str(filename or "img")).strip("_") or "img"
        render_interactive_image(
            image_data,
            key=viewer_key or f"qc_iv_{safe_slug}",
            caption=filename,
            allow_lock_roi=True,
        )
        return

    if image_type == "svg":
        # Render SVG via base64 <img> to eliminate iframe focus traps while preserving @keyframes
        data_uri = prepare_image_data_uri(content)
        safe_alt = escape(str(filename or "SVG montage"))
        st.markdown(
            f'<img src="{data_uri}" alt="{safe_alt}" style="width:100%;height:auto;display:block;" />',
            unsafe_allow_html=True,
        )
    elif image_type in ["png", "jpeg"]:
        # Display PNG/JPEG as image
        st.image(content, width="stretch", caption=filename)
    else:
        st.warning(f"Unsupported image type: {image_type}")


def _rating_widget_key(qc_task: str, rver: int) -> str:
    return f"qc_rating_{qc_task}_{rver}"


def _facet_rating_widget_key(qc_task: str, facet: str, rver: int) -> str:
    facet_raw = str(facet).strip()
    facet_token = base64.urlsafe_b64encode(facet_raw.encode("utf-8")).decode("ascii").rstrip("=") or "ZmFjZXQ"
    return f"qc_rating_{qc_task}_facetb64_{facet_token}_{rver}"


def _multifacet_bulk_widget_key(qc_task: str, rver: int) -> str:
    return f"qc_rating_{qc_task}_allfacets_{rver}"


def _multifacet_bulk_index_and_sync(bulk_key: str, uniform_value: str | None, options: list[str]) -> int | None:
    """Return the bulk radio default index while keeping mixed facet state unselected.

    Streamlit warns when a widget gets both an explicit default and a Session State
    value in the same run. For the bulk control, only provide an explicit default
    when no Session State value exists; if facets are mixed, force the bulk widget
    value to ``None`` so stale selections cannot be reapplied.
    """
    if uniform_value in options:
        return None if bulk_key in st.session_state else options.index(uniform_value)

    st.session_state[bulk_key] = None
    return None


def _decode_facet_token(token: str) -> str | None:
    """Decode a base64 facet token used in widget keys."""
    if not token:
        return None
    padded = token + ("=" * ((4 - (len(token) % 4)) % 4))
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").strip()
    except (binascii.Error, UnicodeDecodeError):
        return None
    return decoded or None


def _notes_widget_key(qc_task: str, nver: int) -> str:
    return f"qc_notes_{qc_task}_{nver}"


def _task_rating_config(rating_config: dict[str, Any] | None) -> dict[str, Any]:
    cfg = rating_config if isinstance(rating_config, dict) else {}
    mode = str(cfg.get("type") or "single").strip().lower()
    mode = mode if mode in {"single", "multi"} else "single"

    raw_scale = cfg.get("scale")
    if isinstance(raw_scale, (list, tuple)):
        scale = [str(v).strip() for v in raw_scale if str(v).strip()]
    else:
        raw_single = str(raw_scale).strip() if raw_scale is not None else ""
        scale = [raw_single] if raw_single else []
    if not scale:
        scale = list(QC_RATINGS)

    raw_facets = cfg.get("facets")
    if isinstance(raw_facets, (list, tuple)):
        facets = [str(v).strip() for v in raw_facets if str(v).strip()]
    else:
        facets = []

    if mode == "multi" and not facets:
        # Fallback to single mode if facets are not defined.
        mode = "single"

    return {"type": mode, "scale": scale, "facets": facets}


def _path_spec_has_existing_file(path_spec: Any, dataset_dir: str | Path | None = None) -> bool:
    """Return True when a configured source resolves to at least one existing file."""
    if path_spec in (None, ""):
        return False

    specs = path_spec if isinstance(path_spec, (list, tuple)) else [path_spec]
    base_root = Path(dataset_dir) if dataset_dir else Path()

    for spec in specs:
        if spec in (None, ""):
            continue
        candidate = Path(spec)
        if not candidate.is_absolute():
            candidate = base_root / candidate
        if candidate.is_file():
            return True
        if "*" in str(spec):
            # Path.glob rejects absolute patterns, so use glob.glob on a fully resolved pattern.
            pattern = str(spec) if Path(spec).is_absolute() else str(Path(glob.escape(str(base_root))) / str(spec))
            if any(Path(p).is_file() for p in glob.glob(pattern)):
                return True
    return False


def _task_has_data_sources(qc_config: dict[str, Any] | None, dataset_dir: str | Path | None = None) -> bool:
    """True when at least one configured QC source resolves to an actual file."""
    if not isinstance(qc_config, dict):
        return False
    return any(
        _path_spec_has_existing_file(spec, dataset_dir)
        for spec in (
            qc_config.get("base_mri_image_path"),
            qc_config.get("overlay_mri_image_path"),
            qc_config.get("montage_path"),
            qc_config.get("iqm_path"),
        )
    )


def _latest_widget_version_for_task(qc_task: str, prefix: str, fallback: int | None = 0) -> int:
    """Prefer the newest versioned widget key still resident in session state."""
    latest = int(fallback or 0)
    task_prefix = f"{prefix}{qc_task}_"
    for key in list(st.session_state.keys()):
        if not isinstance(key, str) or not key.startswith(task_prefix):
            continue
        suffix = key[len(task_prefix) :]
        if not suffix:
            continue
        last_token = suffix.rsplit("_", 1)[-1]
        if last_token.isdigit():
            latest = max(latest, int(last_token))
    return latest


def _collect_task_rating_payload(qc_task: str, rver: int, rating_config: dict[str, Any] | None) -> tuple[str | None, dict[str, str | None] | None]:
    cfg = _task_rating_config(rating_config)
    effective_rver = _latest_widget_version_for_task(qc_task, "qc_rating_", rver)
    if cfg["type"] == "single":
        return st.session_state.get(_rating_widget_key(qc_task, effective_rver)), None

    ratings: dict[str, str | None] = {}
    for facet in cfg["facets"]:
        ratings[facet] = st.session_state.get(_facet_rating_widget_key(qc_task, facet, effective_rver))
    return None, ratings


def _is_stale_widget_callback(rver: int, nver: int) -> bool:
    """True when a callback belongs to an older participant/page widget generation."""
    return int(rver) != SessionManager.get_rating_version() or int(nver) != SessionManager.get_notes_version()


def _fallback_rating_config_for_task(
    participant_id: str,
    session_id: str,
    qc_task: str,
    rver: int,
) -> dict[str, Any] | None:
    """Best-effort config inference for save paths invoked before viewer render.

    Sidebar actions (Play/Checkpoint) run before the main viewer on each rerun.
    If ``_qc_rating_cfg_by_task`` is not populated yet, infer multi-facet shape
    from the latest saved record or from reversible facet names in live widget keys
    so current page edits are not dropped.
    """
    existing = SessionManager.get_qc_record_for_participant(participant_id, session_id, qc_task)
    if existing is not None:
        existing_ratings = existing.ratings if hasattr(existing, "ratings") else existing.get("ratings")
        if isinstance(existing_ratings, dict) and existing_ratings:
            facets = [str(f).strip() for f in existing_ratings.keys() if str(f).strip()]
            if facets:
                return {"type": "multi", "scale": list(QC_RATINGS), "facets": facets}

    effective_rver = _latest_widget_version_for_task(qc_task, "qc_rating_", rver)
    prefix = f"qc_rating_{qc_task}_"
    facets: list[str] = []
    for key in list(st.session_state.keys()):
        if not isinstance(key, str) or not key.startswith(prefix):
            continue
        suffix = key[len(prefix) :]
        if suffix == str(effective_rver):
            # Single-scale key: qc_rating_<task>_<version>
            continue
        tail = f"_{effective_rver}"
        if suffix.endswith(tail):
            token = suffix[: -len(tail)].strip()
            if not token.startswith("facetb64_"):
                continue
            facet_name = _decode_facet_token(token[len("facetb64_") :])
            if facet_name and facet_name not in facets:
                facets.append(facet_name)

    if facets:
        return {"type": "multi", "scale": list(QC_RATINGS), "facets": facets}
    return None


def _remove_qc_record_for_task(participant_id: str, session_id: str, qc_pipeline: str, qc_task: str) -> None:
    """Remove any stored QCRecord matching ``(participant, session, pipeline, task)``."""
    target_key = SessionManager._qc_record_dedup_tuple(
        {
            "participant_id": participant_id,
            "session_id": session_id,
            "pipeline": qc_pipeline,
            "qc_task": qc_task,
        }
    )
    kept = [r for r in SessionManager.get_qc_records() if SessionManager._qc_record_dedup_tuple(r) != target_key]
    SessionManager.set_qc_records(kept)


def _on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, rating_config=None, *, emit_event: bool = True):
    """Save rating and notes as soon as either widget changes.

    Used by both the rating radio and the notes box so a later forced page jump
    (sidebar search, autoplay, subject-list click) cannot drop unsaved notes.
    Seam 3 firewall: diverts strictly to ``_sentinel_state['draft']`` while a
    blind Sentinel probe is active.
    """
    if _is_stale_widget_callback(rver, nver):
        return
    if _get_active_sentinel_probe() is not None:
        _record_sentinel_probe_draft_for_task(qc_task, rver, nver, rating_config, emit_event=emit_event)
        return
    rating, ratings = _collect_task_rating_payload(qc_task, rver, rating_config)
    notes = st.session_state.get(_notes_widget_key(qc_task, nver), "")
    _record_qc_for_current_participant(participant_id, session_id, qc_pipeline, qc_task, rating, notes, ratings=ratings)

    if SessionManager.is_gamification_active():
        has_single = rating is not None and str(rating).strip().lower() not in {"", "none", "nan"}
        has_multi = isinstance(ratings, dict) and any(str(v).strip().lower() not in {"", "none", "nan"} for v in ratings.values())
        if has_single or has_multi:
            SessionManager.set_page_confirmed(True)
            if emit_event:
                final_val = rating if rating is not None else SessionManager.derive_multifacet_final_qc(ratings)
                entered_at = SessionManager.get_gamification_page_entered_at()
                dwell_ms = int(max(0.0, time.time() - entered_at) * 1000) if entered_at > 0 else 0
                _emit_gamification_event(
                    RatingSubmittedEvent(
                        session_id=SessionManager.get_qc_session_id() or "qc_session",
                        item_token=SessionManager.get_active_slot_token(),
                        qc_task=str(qc_task),
                        final_qc=final_val,
                        ratings=dict(ratings) if isinstance(ratings, dict) else {},
                        dwell_ms=dwell_ms,
                        source="core_ui",
                    )
                )


def _on_notes_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, rating_config=None):
    """Same save path as ``_on_rating_change``; named for the notes widget callback."""
    if _is_stale_widget_callback(rver, nver):
        return
    if SessionManager.is_autoplay_enabled():
        _pause_autoplay_for_notes_edit()
    if _get_active_sentinel_probe() is not None:
        _record_sentinel_probe_draft_for_task(qc_task, rver, nver, rating_config, emit_event=False)
        if SessionManager.is_gamification_active():
            notes_text = str(st.session_state.get(_notes_widget_key(qc_task, nver), "") or "")
            _emit_gamification_event(
                NoteEditedEvent(
                    session_id=SessionManager.get_qc_session_id() or "qc_session",
                    item_token=SessionManager.get_active_slot_token(),
                    qc_task=str(qc_task),
                    note_length=len(notes_text),
                    has_text=bool(notes_text.strip()),
                    via_voice=False,
                )
            )
        return
    _on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, rating_config)
    if SessionManager.is_gamification_active():
        notes_text = str(st.session_state.get(_notes_widget_key(qc_task, nver), "") or "")
        _emit_gamification_event(
            NoteEditedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                item_token=SessionManager.get_active_slot_token(),
                qc_task=str(qc_task),
                note_length=len(notes_text),
                has_text=bool(notes_text.strip()),
                via_voice=False,
            )
        )


def _on_multifacet_bulk_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, rating_config=None):
    """Apply one selected value to every facet, then persist immediately."""
    if _is_stale_widget_callback(rver, nver):
        return

    cfg = _task_rating_config(rating_config)
    if cfg["type"] != "multi":
        return

    selected = st.session_state.get(_multifacet_bulk_widget_key(qc_task, rver))
    if selected not in cfg["scale"]:
        return

    for facet in cfg["facets"]:
        st.session_state[_facet_rating_widget_key(qc_task, facet, rver)] = selected

    if _get_active_sentinel_probe() is not None:
        _record_sentinel_probe_draft_for_task(
            qc_task,
            rver,
            nver,
            cfg,
            target_scope="whole_brain_bulk",
            emit_event=True,
        )
        return

    _on_rating_change(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg)


def _display_qc_rating_for_task(
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_task: str,
    *,
    display_label: str | None = None,
    notes_height: int = 120,
    rating_config: dict[str, Any] | None = None,
    task_has_data_sources: bool = True,
    side_panel_active: bool = False,
    side_panel_ratio: float = 0.0,
    minimal_chrome: bool = False,
) -> None:
    """PASS/FAIL/UNCERTAIN and notes for one task (shown under that task's viewers)."""
    label = (display_label or qc_task).strip()
    cfg = _task_rating_config(rating_config)
    if not minimal_chrome:
        st.markdown(f"#### 📊 Rate **{label}**")
    rver = SessionManager.get_rating_version()
    nver = SessionManager.get_notes_version()
    default_rating = SessionManager.get_default_qc_rating()
    gamification_active = SessionManager.is_gamification_active()
    # Two-Stage Default-PASS Commit: under active gamification, unrated widgets
    # stay None so forced jumps/checkpoints can never silently flush All-Pass.
    default_is_unrated = gamification_active or (str(default_rating).strip().lower() == str(DEFAULT_QC_RATING_NONE).lower())
    active_probe = _get_active_sentinel_probe()
    if active_probe is not None:
        probe_draft_entry = ((SessionManager.get_sentinel_state() or {}).get("draft") or {}).get(qc_task, {})
        existing_record = None
        draft_fq = probe_draft_entry.get("final_qc") if isinstance(probe_draft_entry, dict) else None
        existing_ratings = (
            dict(probe_draft_entry.get("ratings") or {})
            if isinstance(probe_draft_entry, dict) and isinstance(probe_draft_entry.get("ratings"), dict)
            else {}
        )
        initial_notes = str(probe_draft_entry.get("notes", "") or "") if isinstance(probe_draft_entry, dict) else ""
        if draft_fq in cfg["scale"]:
            initial_rating = draft_fq
        elif not task_has_data_sources or default_is_unrated:
            initial_rating = None
        else:
            initial_rating = default_rating if default_rating in cfg["scale"] else cfg["scale"][0]
    else:
        existing_record = SessionManager.get_qc_record_for_participant(participant_id, session_id, qc_task)
        if existing_record:
            existing_rating = existing_record.final_qc if hasattr(existing_record, "final_qc") else existing_record.get("final_qc")
            initial_rating = existing_rating if existing_rating in cfg["scale"] else None
            existing_ratings = existing_record.ratings if hasattr(existing_record, "ratings") else existing_record.get("ratings")
            existing_ratings = existing_ratings if isinstance(existing_ratings, dict) else {}
            initial_notes = existing_record.notes if hasattr(existing_record, "notes") else existing_record.get("notes", "")
            initial_notes = initial_notes or ""
        else:
            if not task_has_data_sources:
                initial_rating = None
            elif default_is_unrated:
                initial_rating = None
            else:
                initial_rating = default_rating if default_rating in cfg["scale"] else cfg["scale"][0]
            existing_ratings = {}
            initial_notes = ""

    def _render_rating_controls(*, allow_nested_expander: bool) -> None:
        if cfg["type"] == "single":
            options = cfg["scale"]
            single_key = _rating_widget_key(qc_task, rver)
            st.radio(
                " ",
                options=options,
                index=None if single_key in st.session_state else (options.index(initial_rating) if initial_rating in options else None),
                key=single_key,
                label_visibility="collapsed",
                on_change=_on_rating_change,
                args=(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg),
            )
            return

        options = cfg["scale"]
        facet_initial_values: dict[str, str | None] = {}
        for facet in cfg["facets"]:
            facet_key = _facet_rating_widget_key(qc_task, facet, rver)
            state_value = st.session_state.get(facet_key)
            if state_value in options:
                facet_initial_values[facet] = state_value
                continue

            if not existing_ratings:
                if not task_has_data_sources or default_is_unrated:
                    facet_initial_values[facet] = None
                else:
                    facet_initial_values[facet] = default_rating if default_rating in options else options[0]
                continue

            facet_initial = existing_ratings.get(facet)
            if facet_initial not in options:
                if not task_has_data_sources or default_is_unrated:
                    facet_initial = None
                else:
                    facet_initial = default_rating if default_rating in options else options[0]
            facet_initial_values[facet] = facet_initial

        facet_values = [facet_initial_values.get(facet) for facet in cfg["facets"]]
        uniform_value = None
        if facet_values and all(v in options for v in facet_values) and len(set(facet_values)) == 1:
            uniform_value = facet_values[0]

        bulk_key = _multifacet_bulk_widget_key(qc_task, rver)
        bulk_index = _multifacet_bulk_index_and_sync(bulk_key, uniform_value, options)

        num_facets = len(cfg["facets"])
        collapse_facets = bool(side_panel_active and num_facets >= 4)
        if collapse_facets:
            facet_columns = 2 if side_panel_ratio >= 0.45 else 3
        elif side_panel_active:
            facet_columns = max(1, min(num_facets, 3))
        else:
            facet_columns = RATING_FACET_COLUMNS

        def _render_multifacet_widgets() -> None:
            st.radio(
                "Apply same rating to all facets",
                options=options,
                index=bulk_index,
                key=bulk_key,
                horizontal=True,
                on_change=_on_multifacet_bulk_change,
                args=(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg),
            )

            for i in range(0, num_facets, facet_columns):
                cols = st.columns(facet_columns)
                for j in range(facet_columns):
                    if i + j < num_facets:
                        facet = cfg["facets"][i + j]
                        facet_key = _facet_rating_widget_key(qc_task, facet, rver)
                        facet_initial = facet_initial_values.get(facet)

                        with cols[j]:
                            st.radio(
                                facet,
                                options=options,
                                index=None if facet_key in st.session_state else (options.index(facet_initial) if facet_initial in options else None),
                                key=facet_key,
                                on_change=_on_rating_change,
                                args=(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg),
                            )

        if collapse_facets and allow_nested_expander:
            with st.expander("📋 All Facet Ratings (manual override)", expanded=False):
                _render_multifacet_widgets()
        else:
            _render_multifacet_widgets()

    def _render_notes_controls(*, compact: bool) -> None:
        notes_editable = st.session_state.get(_notes_edit_mode_key(qc_task), False)
        action_col, notes_col = st.columns([2, 6])
        with action_col:
            if not compact:
                st.caption("Autoplay will be paused when you add notes. Notes are saved when you continue with rating or navigation.")
            if st.button("Add notes" if not notes_editable else "Edit notes", key=f"_toggle_notes_{qc_task}_{nver}", use_container_width=True):
                _save_and_toggle_notes_editing_for_task(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg)
                st.rerun()
            if SessionManager.is_voice_notes_enabled() is True and _is_real_streamlit_widget(getattr(st, "audio_input", None)):
                _render_task_core_voice_note(
                    participant_id=participant_id,
                    session_id=session_id,
                    qc_pipeline=qc_pipeline,
                    qc_task=qc_task,
                    nver=nver,
                )

        with notes_col:
            st.text_area(
                MESSAGES["qc_notes_prompt"],
                value=initial_notes,
                key=_notes_widget_key(qc_task, nver),
                height=notes_height,
                disabled=not notes_editable,
                on_change=_on_notes_change,
                args=(participant_id, session_id, qc_pipeline, qc_task, rver, nver, cfg),
            )

    if minimal_chrome:
        with st.expander("Manual Rating & Notes", expanded=False):
            _render_rating_controls(allow_nested_expander=False)
            _render_notes_controls(compact=True)
    else:
        _render_rating_controls(allow_nested_expander=True)
        _render_notes_controls(compact=False)


def _record_all_qc_tasks(participant_id: str, session_id: str, qc_pipeline: str, qc_tasks: list) -> None:
    rver = SessionManager.get_rating_version()
    nver = SessionManager.get_notes_version()
    rating_cfg_by_task = st.session_state.get("_qc_rating_cfg_by_task", {})
    for t in qc_tasks:
        rating_cfg = rating_cfg_by_task.get(t)
        if rating_cfg is None:
            rating_cfg = _fallback_rating_config_for_task(participant_id, session_id, t, rver)
        rating, ratings = _collect_task_rating_payload(t, rver, rating_cfg)
        latest_nver = _latest_widget_version_for_task(t, "qc_notes_", nver)
        notes = st.session_state.get(_notes_widget_key(t, latest_nver), "")
        _record_qc_for_current_participant(participant_id, session_id, qc_pipeline, t, rating, notes, ratings=ratings)


def _cohort_entries_for_filter(
    qc_cohort: list | None,
    participant_ids: list | None,
    session_id: str,
    total_participants: int,
) -> list:
    limit = max(int(total_participants), 0)
    if qc_cohort is not None:
        return list(qc_cohort)[:limit]
    return [{"participant_id": str(pid), "session_id": session_id} for pid in list(participant_ids or [])][:limit]


def _cohort_entries_for_active_filter(
    qc_cohort: list | None,
    participant_ids: list | None,
    session_id: str,
    total_participants: int,
) -> list:
    """Return the currently visible cohort subset under the active sidebar filter, if any."""
    from views.sidebar_cohort_nav import _matching_subject_entries, get_subject_search_query

    entries = _cohort_entries_for_filter(qc_cohort, participant_ids, session_id, total_participants)
    query = get_subject_search_query()
    if not query:
        return entries
    return [entry for _, entry in _matching_subject_entries(entries, query, session_id)]


def _has_active_subject_filter() -> bool:
    """True when a sidebar subject filter is currently active."""
    from views.sidebar_cohort_nav import get_subject_search_query

    return bool(get_subject_search_query())


def _filtered_cohort_complete_for_tasks(
    qc_tasks: list,
    qc_cohort: list | None,
    participant_ids: list | None,
    session_id: str,
    total_participants: int,
) -> bool:
    """True when the visible subset under the active filter is finished for all tasks."""
    active_entries = _cohort_entries_for_active_filter(qc_cohort, participant_ids, session_id, total_participants)
    if not active_entries:
        return False
    return SessionManager.all_qc_cohort_pages_complete_for_tasks(qc_tasks, active_entries)


def _filtered_adjacent_pages(
    current_page: int,
    total_participants: int,
    participant_ids: list | None,
    qc_cohort: list | None,
    session_id: str,
) -> tuple[int | None, int | None]:
    """Previous/next pages that match the subject filter. Empty filter → full cohort order."""
    from views.sidebar_cohort_nav import get_subject_search_query, next_visible_subject_page, prev_visible_subject_page

    entries = _cohort_entries_for_filter(qc_cohort, participant_ids, session_id, total_participants)
    # Fallback for direct calls (e.g., tests) where cohort data is not provided.
    # In that case, use simple contiguous pagination bounds.
    if not entries:
        prev_page = current_page - 1 if current_page > 1 else None
        next_page = current_page + 1 if current_page < total_participants else None
        return prev_page, next_page
    query = get_subject_search_query()
    return (
        prev_visible_subject_page(entries, query, session_id, current_page),
        next_visible_subject_page(entries, query, session_id, current_page),
    )


def _sanitize_qc_task_slug(qc_task: str | None) -> str:
    """Build a filepath-safe QC task slug; ``all`` stays explicit in the filename."""
    return sanitize_qc_task_slug(qc_task)


def _sanitize_pipeline_slug(qc_pipeline: str | None) -> str:
    pipe = str(qc_pipeline or "").strip()
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", pipe).strip("_").lower() or "qc"


def _default_qc_status_filename(rater_id: str | None, qc_pipeline: str | None, qc_task: str | None) -> str:
    """Stable status filename grouped by rater, pipeline, and task."""
    rid = str(rater_id or "rater").strip().lower() or "rater"
    pipe_slug = _sanitize_pipeline_slug(qc_pipeline)
    task_slug = _sanitize_qc_task_slug(qc_task)
    return f"{rid}_{pipe_slug}_{task_slug}_qc_status.tsv"


def _build_qc_session_label(
    rater_id: str,
    qc_pipeline: str | None,
    qc_task: str | None,
    qc_session_id: str | None = None,
) -> str:
    """Human-readable QC session label for file naming and UI state."""
    rid = str(rater_id or "rater").strip().lower() or "rater"
    pipe = str(qc_pipeline or "qc").strip().lower() or "qc"
    task_slug = _sanitize_qc_task_slug(qc_task)
    if qc_session_id and str(qc_session_id).strip():
        return f"{rid}_{pipe}_{task_slug}_{str(qc_session_id).strip()}"
    return f"{rid}_{pipe}_{task_slug}"


def _resolve_output_base_dir(out_dir: str | None) -> Path:
    """Resolve the CLI output directory to a stable absolute path regardless of cwd."""
    base_dir = Path(str(out_dir).strip()).expanduser() if out_dir and str(out_dir).strip() else Path(".").expanduser()
    return base_dir.resolve() if base_dir.is_absolute() else (Path.cwd() / base_dir).resolve()


def _default_qc_save_path(
    out_dir: str | None,
    qc_pipeline: str | None = None,
    qc_task: str | None = None,
    qc_session_id: str | None = None,
) -> str:
    """Default save path shown to users in the sidebar."""
    base_dir = _resolve_output_base_dir(out_dir)
    filename = _default_qc_status_filename(SessionManager.get_rater_id(), qc_pipeline, qc_task)
    return str((base_dir / filename).resolve())


def _checkpoint_dir_for_session(out_dir: str | None) -> Path:
    """Directory for timestamped checkpoint snapshots associated with a QC session."""
    if out_dir and str(out_dir).strip():
        base_dir = _resolve_output_base_dir(out_dir)
        checkpoint_dir = base_dir / "checkpoints"
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        return checkpoint_dir.resolve()

    session_dir = SessionManager.get_qc_session_checkpoint_dir()
    if session_dir:
        checkpoint_dir = Path(session_dir).expanduser().resolve()
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        return checkpoint_dir

    base_dir = _resolve_output_base_dir(None)
    checkpoint_dir = base_dir / "checkpoints"
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    return checkpoint_dir.resolve()


def _default_qc_checkpoint_path(
    out_dir: str | None,
    qc_pipeline: str | None = None,
    qc_task: str | None = None,
    timestamp: str | None = None,
) -> str:
    """Single-timestamp checkpoint snapshot filename for the current QC session."""
    stamp = str(timestamp or datetime.now().strftime("%Y%m%dT%H%M%SZ"))
    rater_id = str(SessionManager.get_rater_id() or "rater").strip().lower() or "rater"
    pipe_slug = _sanitize_pipeline_slug(qc_pipeline)
    task_slug = _sanitize_qc_task_slug(qc_task)
    checkpoint_dir = _checkpoint_dir_for_session(out_dir)
    return str((checkpoint_dir / f"{rater_id}_{pipe_slug}_{task_slug}_checkpoint_{stamp}.tsv").resolve())


def _checkpoint_frame_for_records(records: list) -> pd.DataFrame:
    """Normalize QC records to the checkpoint TSV schema before comparison or export."""
    return build_qc_results_dataframe(records)


def _latest_checkpoint_path_for_session(
    out_dir: str | None,
    qc_pipeline: str | None = None,
    qc_task: str | None = None,
) -> Path | None:
    """Latest checkpoint file for the active session, optionally filtered by pipeline/task."""
    checkpoint_dir = _checkpoint_dir_for_session(out_dir)
    checkpoint_files = [p for p in checkpoint_dir.glob("*.tsv") if p.is_file()]
    if qc_pipeline is not None and qc_task is not None:
        rid = str(SessionManager.get_rater_id() or "rater").strip().lower() or "rater"
        prefix = f"{rid}_{_sanitize_pipeline_slug(qc_pipeline)}_{_sanitize_qc_task_slug(qc_task)}_checkpoint_"
        checkpoint_files = [p for p in checkpoint_files if p.name.startswith(prefix)]
    if not checkpoint_files:
        return None
    checkpoint_files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
    return checkpoint_files[0]


def _checkpoint_contents_match_records(
    records: list,
    out_dir: str | None,
    qc_pipeline: str | None = None,
    qc_task: str | None = None,
) -> bool:
    """True when the current QC records are unchanged from the most recent checkpoint.

    Pass ``qc_pipeline``/``qc_task`` with the same values given to ``_create_qc_checkpoint``
    so the lookup matches the checkpoint file name; otherwise they are inferred from records.
    """
    pipelines = {str((r.pipeline if hasattr(r, "pipeline") else r.get("pipeline", "")) or "").strip() for r in records or []}
    tasks = {str((r.qc_task if hasattr(r, "qc_task") else r.get("qc_task", "")) or "").strip() for r in records or []}
    pipelines = {p for p in pipelines if p}
    tasks = {t for t in tasks if t}
    if qc_pipeline is not None and qc_task is not None:
        filter_pipeline = qc_pipeline
        filter_task = qc_task
    elif SessionManager.is_all_tasks_mode_locked():
        filter_pipeline = _sanitize_pipeline_slug(next(iter(pipelines)) if len(pipelines) == 1 else "qc")
        filter_task = "all"
    else:
        filter_pipeline = next(iter(pipelines)) if len(pipelines) == 1 else None
        filter_task = next(iter(tasks)) if len(tasks) == 1 else None

    latest_path = _latest_checkpoint_path_for_session(
        out_dir,
        qc_pipeline=filter_pipeline,
        qc_task=filter_task,
    )
    if latest_path is None:
        return False
    try:
        latest_df = pd.read_csv(latest_path, sep="\t", dtype=str)
    except Exception:
        return False
    comparison_columns = [
        "pipeline",
        "qc_task",
        "participant_id",
        "session_id",
        "task_id",
        "run_id",
        "rater_id",
        "rater_experience",
        "rater_fatigue",
        "rater_screen_size",
        "final_qc",
        "facet",
        "rating_value",
        "notes",
    ]
    current_df = _checkpoint_frame_for_records(records).reindex(columns=comparison_columns, fill_value="")
    latest_df = latest_df.reindex(columns=comparison_columns, fill_value="")
    for col in comparison_columns:
        if col == "notes":
            current_df[col] = current_df[col].map(normalize_note_value)
            latest_df[col] = latest_df[col].map(normalize_note_value)
        else:
            current_df[col] = current_df[col].fillna("").astype(str)
            latest_df[col] = latest_df[col].fillna("").astype(str)
    current_df = current_df.sort_values(by=["pipeline", "participant_id", "session_id", "qc_task", "facet"], kind="mergesort").reset_index(drop=True)
    latest_df = latest_df.sort_values(by=["pipeline", "participant_id", "session_id", "qc_task", "facet"], kind="mergesort").reset_index(drop=True)
    return current_df.equals(latest_df)


def _create_qc_checkpoint(
    records: list,
    out_dir: str | None,
    qc_pipeline: str | None,
    qc_task: str | None,
    *,
    timestamp: str | None = None,
) -> Path:
    """Create a time-stamped checkpoint file for the current QC session; does not overwrite prior checkpoints."""
    checkpoint_path = Path(
        _default_qc_checkpoint_path(
            out_dir,
            qc_pipeline=qc_pipeline,
            qc_task=qc_task,
            timestamp=timestamp,
        )
    )
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

    df = _checkpoint_frame_for_records(records)
    df.to_csv(checkpoint_path, sep="\t", index=False)
    return checkpoint_path


def _require_overwrite_confirmation(file_path: str | Path, label: str) -> bool:
    """Require a second explicit click before overwriting an existing export file."""
    target = Path(str(file_path)).expanduser()
    if not target.exists():
        st.session_state.pop("_pending_overwrite_path", None)
        return True
    current = st.session_state.get("_pending_overwrite_path")
    if current == str(target):
        st.session_state.pop("_pending_overwrite_path", None)
        return True
    st.session_state["_pending_overwrite_path"] = str(target)
    st.warning(f"⚠️ {label} will overwrite the existing file: {target}")
    return False


def _resolve_qc_save_file_path(out_dir: str | None, save_file_path: str | None, qc_pipeline: str | None = None, qc_task: str | None = None) -> Path:
    """Resolve the final export path from optional user input.

    If the user provides a directory-like path (no suffix), append the default file name.
    """
    if save_file_path and str(save_file_path).strip():
        candidate = Path(str(save_file_path).strip()).expanduser()
        if candidate.suffix:
            return candidate
        task_name = qc_task or "all_tasks"
        return candidate / _default_qc_status_filename(SessionManager.get_rater_id(), qc_pipeline, task_name)
    return Path(_default_qc_save_path(out_dir, qc_pipeline=qc_pipeline, qc_task=qc_task, qc_session_id=SessionManager.get_qc_session_id()))


def _render_sidebar_status_banner(kind: str, msg: str) -> None:
    """Render a full-width sidebar status banner for save/checkpoint feedback."""
    palette = {
        "success": ("rgba(34, 197, 94, 0.12)", "#16a34a", "#166534"),
        "info": ("rgba(59, 130, 246, 0.10)", "#3b82f6", "#1d4ed8"),
    }
    bg, accent, text = palette.get(kind, palette["info"])
    safe_text = escape(str(msg)).replace("\n", "<br>")
    st.markdown(
        f"""
        <div style="width:100%; box-sizing:border-box; display:block; background:{bg};
        border:1px solid {accent}; border-left:4px solid {accent}; border-radius:8px;
        color:{text}; padding:0.75rem 0.9rem; margin:0.5rem 0; line-height:1.4; white-space:normal;">
            {safe_text}
        </div>
        """,
        unsafe_allow_html=True,
    )


def _resolve_rating_cfg_for_task(
    participant_id: str,
    session_id: str,
    qc_task: str,
    rver: int,
) -> dict[str, Any]:
    """Return normalized rating config for ``qc_task`` from cache, fallback, or single default."""
    cfg_by_task = st.session_state.get("_qc_rating_cfg_by_task", {})
    cfg = cfg_by_task.get(qc_task)
    if cfg is None:
        cfg = _fallback_rating_config_for_task(participant_id, session_id, qc_task, rver)
    return _task_rating_config(cfg)


def _trigger_previous_page(
    target_page: int | None,
    *,
    from_hotkey: bool = False,
    trigger_rerun: bool = True,
) -> bool:
    """Shared handler for navigating to the previous QC page (button or hotkey)."""
    if target_page is None:
        return False
    probe = _get_active_sentinel_probe()
    if probe is not None:
        controller = _get_sentinel_controller()
        if controller is not None:
            controller.abandon_active_probe(reason="previous_navigation")
            SessionManager.sync_sentinel_state_from_controller()
        else:
            state = SessionManager.get_sentinel_state()
            if isinstance(state, dict):
                state["active_probe"] = None
                state["draft"] = {}
    prev_token = SessionManager.get_active_slot_token() if SessionManager.is_gamification_active() else None
    if from_hotkey:
        SessionManager.set_hotkey_nav_triggered(True)
    _clear_page_undo_stack()
    SessionManager.set_current_page(target_page)
    if SessionManager.is_autoplay_enabled():
        SessionManager.set_autoplay_start_time(time.time())
    if SessionManager.is_gamification_active():
        _emit_gamification_event(
            NavigationEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                from_item_token=prev_token,
                to_item_token=SessionManager.get_or_create_page_item_token(target_page),
                direction="previous",
                committed=False,
                dwell_ms=int(_compute_dwell_seconds() * 1000),
            )
        )
    if trigger_rerun:
        request_navigation_rerun(st)
    return True


def _trigger_next_page(
    target_page: int | None,
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    total_participants: int | None = None,
    from_hotkey: bool = False,
    page_dwell_ms: int | None = None,
    explicit_confirm: bool = False,
    trigger_rerun: bool = True,
    out_dir: str | None = None,
) -> bool:
    """Shared handler for saving and advancing to the next QC page (button, hotkey, or plugin)."""
    gamification_active = SessionManager.is_gamification_active() is True
    active_probe = _get_active_sentinel_probe()

    # Seam 4: Evaluate active blind Sentinel probe without writing to qc_records or advancing real page.
    if active_probe is not None:
        from_token = active_probe.slot_token
        dwell_sec = _compute_dwell_seconds(page_dwell_ms)
        committed, _ = _commit_active_sentinel_probe(
            qc_tasks=list(qc_tasks or []),
            out_dir=out_dir,
            page_dwell_ms=page_dwell_ms,
            explicit_confirm=explicit_confirm,
        )
        if not committed:
            return False
        if from_hotkey:
            SessionManager.set_hotkey_nav_triggered(True)
        if SessionManager.is_autoplay_enabled():
            SessionManager.set_autoplay_start_time(time.time())
        if gamification_active:
            _emit_gamification_event(
                NavigationEvent(
                    session_id=SessionManager.get_qc_session_id() or "qc_session",
                    from_item_token=from_token,
                    to_item_token=SessionManager.get_active_slot_token(),
                    direction="next",
                    committed=True,
                    dwell_ms=int(dwell_sec * 1000),
                )
            )
        if trigger_rerun:
            request_navigation_rerun(st)
        return True

    from_token = SessionManager.get_or_create_page_item_token(SessionManager.get_current_page()) if gamification_active else None
    dwell_sec = _compute_dwell_seconds(page_dwell_ms)

    if gamification_active:
        if not SessionManager.is_page_confirmed():
            ok, warn_msg = _commit_explicit_all_clear_if_needed(
                participant_id=participant_id,
                session_id=session_id,
                qc_pipeline=qc_pipeline,
                qc_tasks=list(qc_tasks or []),
                page_dwell_ms=page_dwell_ms,
                source="hotkey" if from_hotkey else ("confirm_button" if explicit_confirm else "next_button"),
            )
            if not ok:
                if warn_msg:
                    st.session_state["_pending_dwell_gate_msg"] = warn_msg
                return False
        else:
            _fill_pending_unshot_facets_for_commit(
                participant_id,
                session_id,
                list(qc_tasks or []),
                SessionManager.get_rating_version(),
            )
            _record_all_qc_tasks(participant_id, session_id, qc_pipeline, qc_tasks)
    else:
        _record_all_qc_tasks(participant_id, session_id, qc_pipeline, qc_tasks)

    if from_hotkey:
        SessionManager.set_hotkey_nav_triggered(True)

    dest_page = target_page
    if target_page is not None:
        _clear_page_undo_stack()
        SessionManager.set_current_page(target_page)
    elif (
        qc_cohort
        and SessionManager.all_qc_cohort_pages_complete_for_tasks(qc_tasks, qc_cohort)
        or not qc_cohort
        and participant_ids
        and session_id
        and _cohort_entries_for_filter(qc_cohort, participant_ids, session_id, total_participants or 0)
        and SessionManager.all_qc_cohort_pages_complete_for_tasks(
            qc_tasks, _cohort_entries_for_filter(qc_cohort, participant_ids, session_id, total_participants or 0)
        )
    ):
        dest_page = (total_participants or 0) + 1
        _clear_page_undo_stack()
        SessionManager.set_current_page(dest_page)
    elif _has_active_subject_filter() and _filtered_cohort_complete_for_tasks(
        qc_tasks, qc_cohort, participant_ids, session_id, total_participants or 0
    ):
        msg = "✅ The active filtered subject list is fully rated. Remove the filter to continue rating any remaining unrated subjects."
        st.info(msg)
        st.session_state["_pending_filtered_subject_msg"] = msg
    else:
        msg = "⚠️ Some subjects remain unrated. Complete all required ratings before moving to the final page."
        st.session_state["_pending_incomplete_cohort_msg"] = msg

    # Seam 4 (Real scan commit): Award verdict-neutral coins, persist RaterProfileStore,
    # and check adaptive Sentinel injection cadence.
    _commit_real_scan_sentinel_and_coins(
        qc_pipeline=qc_pipeline,
        qc_tasks=[str(t) for t in (qc_tasks or [])],
        participant_id=participant_id,
        session_id=session_id,
        dwell_time_sec=dwell_sec,
        dest_page=dest_page,
        out_dir=out_dir,
        award_without_controller=gamification_active,
    )

    if SessionManager.is_autoplay_enabled():
        SessionManager.set_autoplay_start_time(time.time())

    if gamification_active:
        to_token = SessionManager.get_active_slot_token(dest_page) if (dest_page is not None or _get_active_sentinel_probe() is not None) else None
        _emit_gamification_event(
            NavigationEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                from_item_token=from_token,
                to_item_token=to_token,
                direction="next",
                committed=True,
                dwell_ms=int(dwell_sec * 1000),
            )
        )

    if trigger_rerun:
        request_navigation_rerun(st)
    return True


def _trigger_toggle_autoplay(
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_tasks: list,
    *,
    trigger_rerun: bool = True,
) -> bool:
    """Shared handler to toggle Autoplay Play/Pause (disabled under gamification)."""
    if SessionManager.is_gamification_active():
        SessionManager.set_autoplay_enabled(False)
        SessionManager.set_autoplay_start_time(0.0)
        return False

    if SessionManager.is_autoplay_enabled():
        SessionManager.set_autoplay_enabled(False)
        SessionManager.set_autoplay_start_time(0.0)
    else:
        _save_and_start_autoplay(participant_id, session_id, qc_pipeline, qc_tasks)
    if trigger_rerun:
        request_navigation_rerun(st)
    return True


def _trigger_create_checkpoint(
    participant_id: str | None,
    session_id: str | None,
    qc_pipeline: str | None,
    qc_tasks: list,
    out_dir: str | None,
) -> bool:
    """Shared handler to create a timestamped QC checkpoint snapshot.

    Seam 5 firewall: skips ``_save_current_page_qc_state()`` while a Sentinel
    probe is active so checkpoint snapshots contain real ``qc_records`` only.
    """
    active_task_label = "all" if len(qc_tasks) > 1 else (qc_tasks[0] if qc_tasks else qc_pipeline)
    if _get_active_sentinel_probe() is None:
        _save_current_page_qc_state(participant_id, session_id, qc_pipeline, qc_tasks)
    records = filter_out_sentinels(
        SessionManager.get_latest_qc_records_for_task_set(qc_tasks),
        sentinel_aliases=SessionManager.get_sentinel_issued_aliases() or None,
    )
    if not records:
        st.session_state["_pending_checkpoint_msg"] = ("info", INFO_MESSAGES["no_export_records"])
    elif _checkpoint_contents_match_records(records, out_dir, qc_pipeline=qc_pipeline, qc_task=active_task_label):
        st.session_state["_pending_checkpoint_msg"] = ("info", INFO_MESSAGES["checkpoint_unchanged"])
    else:
        checkpoint_path = _create_qc_checkpoint(
            records=records,
            out_dir=out_dir,
            qc_pipeline=qc_pipeline,
            qc_task=active_task_label,
        )
        st.session_state["_pending_checkpoint_msg"] = ("success", SUCCESS_MESSAGES["checkpoint_saved"].format(path=checkpoint_path))
    return True


def _render_previous_page_button(target_page: int) -> None:
    """Sidebar Previous control; no-ops visually when omitted by the caller."""
    if st.button(
        MESSAGES["previous_button"],
        width="stretch",
        key="pag_prev",
        help=MESSAGES["nav_tooltip_previous"],
    ):
        _trigger_previous_page(target_page, from_hotkey=False, trigger_rerun=True)


def _render_next_page_button(
    target_page: int | None,
    *,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    total_participants: int | None = None,
    out_dir: str | None = None,
) -> None:
    """Sidebar Next control: save current page, then advance only when the page transition is allowed."""
    if st.button(
        MESSAGES["next_button"],
        width="stretch",
        key="pag_next",
        help=MESSAGES["nav_tooltip_next"],
    ):
        _trigger_next_page(
            target_page,
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_tasks=qc_tasks,
            participant_ids=participant_ids,
            qc_cohort=qc_cohort,
            total_participants=total_participants,
            from_hotkey=False,
            explicit_confirm=True,
            trigger_rerun=True,
            out_dir=out_dir,
        )


def _count_reviewed_real_cases(total_participants: int) -> int:
    """Count unique decided real (participant, session) cases, clamped to ``[0, total_participants]``."""
    reviewed_pages: set[tuple[str, str]] = set()
    for rec in SessionManager.get_qc_records():
        if not SessionManager._final_qc_is_decided(rec):
            continue
        pid, sid, _, _ = SessionManager._qc_record_dedup_tuple(rec)
        reviewed_pages.add((pid, sid))
    count = len(reviewed_pages)
    return min(count, total_participants) if total_participants > 0 else count


def _display_qc_pagination_header(current_page: int, total_participants: int) -> None:
    """Sidebar: compact page/progress counter blinded during Sentinel sessions."""
    active_probe = _get_active_sentinel_probe()
    sentinel_configured = _get_sentinel_manifest() is not None
    total = max(0, int(total_participants))
    if active_probe is not None or sentinel_configured or (total > 0 and int(current_page) > total):
        if total <= 0:
            st.write("**Reviewing case**")
            return
        reviewed = _count_reviewed_real_cases(total)
        st.write(f"**Reviewed: {reviewed} / {total}**")
        return
    st.write(f"**Page {current_page} of {total_participants}**")


def _display_qc_pagination_controls(
    current_page: int,
    total_participants: int,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    out_dir: str | None = None,
    drop_duplicates: bool = True,
) -> None:
    """Sidebar: autoplay, page buttons, save CSV (call inside ``with st.sidebar:``)."""
    gamification_active = SessionManager.is_gamification_active()
    if gamification_active:
        # Autoplay is disabled under active gamification to uphold Two-Stage Commit.
        if SessionManager.is_autoplay_enabled():
            SessionManager.set_autoplay_enabled(False)
            SessionManager.set_autoplay_start_time(0.0)
    else:
        autoplay_col1, autoplay_col2 = st.columns([1, 1])
        with autoplay_col1:
            if st.button(MESSAGES["play_button"], width="stretch", key="autoplay_play"):
                _save_and_start_autoplay(participant_id, session_id, qc_pipeline, qc_tasks)
                request_navigation_rerun(st)

        with autoplay_col2:
            if st.button(MESSAGES["pause_button"], width="stretch", key="autoplay_pause"):
                SessionManager.set_autoplay_enabled(False)
                SessionManager.set_autoplay_start_time(0.0)
                request_navigation_rerun(st)

        if SessionManager.is_autoplay_enabled():
            if SessionManager.get_autoplay_start_time() > 0:
                _autoplay_fragment_advance_only()
            else:
                st.caption("Autoplay on — countdown starts on **Play**.")

    if pending := st.session_state.pop("_pending_filtered_subject_msg", None):
        st.info(pending)

    if pending := st.session_state.pop("_pending_incomplete_cohort_msg", None):
        st.warning(pending)

    prev_page, next_page = _filtered_adjacent_pages(
        current_page=current_page,
        total_participants=total_participants,
        participant_ids=participant_ids,
        qc_cohort=qc_cohort,
        session_id=session_id,
    )

    _render_next_page_button(
        next_page,
        participant_id=participant_id,
        session_id=session_id,
        qc_pipeline=qc_pipeline,
        qc_tasks=qc_tasks,
        participant_ids=participant_ids,
        qc_cohort=qc_cohort,
        total_participants=total_participants,
        out_dir=out_dir,
    )

    if prev_page is not None:
        _render_previous_page_button(prev_page)

    resolved_out_dir = Path(out_dir).expanduser().resolve() if out_dir else Path.cwd().resolve()
    st.caption(f"Output dir: {resolved_out_dir}")

    if st.button(
        MESSAGES["create_checkpoint_button"],
        width="stretch",
        key="create_checkpoint",
        help=MESSAGES["create_checkpoint_help"],
    ):
        _trigger_create_checkpoint(participant_id, session_id, qc_pipeline, qc_tasks, out_dir)

    if pending := st.session_state.pop("_pending_checkpoint_msg", None):
        kind, msg = pending
        _render_sidebar_status_banner(kind, msg)


def _display_qc_pagination(
    current_page: int,
    total_participants: int,
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
) -> None:
    """Full navigation block (header + playback / page controls)."""
    _display_qc_pagination_header(current_page, total_participants)
    st.divider()
    _display_qc_pagination_controls(
        current_page=current_page,
        total_participants=total_participants,
        participant_id=participant_id,
        session_id=session_id,
        qc_pipeline=qc_pipeline,
        qc_tasks=qc_tasks,
        participant_ids=participant_ids,
        qc_cohort=qc_cohort,
    )


def _save_qc_record(
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_tasks: list,
    total_participants: int,
    participant_ids: list | None = None,
    qc_cohort: list | None = None,
    out_dir: str | None = None,
    drop_duplicates: bool = True,
    save_file_path: str | None = None,
    allow_overwrite: bool = False,
    trigger_rerun: bool = True,
    allow_completion_navigation: bool = True,
) -> str | None:
    _record_all_qc_tasks(participant_id, session_id, qc_pipeline, qc_tasks)

    export_rows = SessionManager.get_latest_qc_records_for_task_set(qc_tasks)
    if export_rows:
        saved_paths: list[Path] = []
        if SessionManager.is_all_tasks_mode_locked() and len(qc_tasks or []) > 1:
            out_file = _resolve_qc_save_file_path(out_dir, save_file_path, qc_pipeline=qc_pipeline, qc_task="all")
            saved_path, dropped, _ = save_qc_results_to_csv(out_file, export_rows, drop_duplicates)
            _ = dropped
            saved_paths.append(Path(saved_path))
        else:
            rows_by_task: dict[str, list] = {}
            for row in export_rows:
                task_name = str((row.qc_task if hasattr(row, "qc_task") else row.get("qc_task", "")) or "").strip() or "unknown_task"
                rows_by_task.setdefault(task_name, []).append(row)

            for task_name in sorted(rows_by_task.keys()):
                task_rows = rows_by_task[task_name]
                if save_file_path and len(rows_by_task) == 1:
                    out_file = _resolve_qc_save_file_path(out_dir, save_file_path, qc_pipeline=qc_pipeline, qc_task=task_name)
                elif save_file_path and len(rows_by_task) > 1:
                    user_target = Path(str(save_file_path).strip()).expanduser()
                    user_dir = user_target.parent if user_target.suffix else user_target
                    out_file = _resolve_qc_save_file_path(str(user_dir), None, qc_pipeline=qc_pipeline, qc_task=task_name)
                else:
                    out_file = _resolve_qc_save_file_path(out_dir, None, qc_pipeline=qc_pipeline, qc_task=task_name)
                saved_path, dropped, _ = save_qc_results_to_csv(out_file, task_rows, drop_duplicates)
                _ = dropped
                saved_paths.append(Path(saved_path))

        record_count = len(export_rows)
        unique_participants = len({str(r.participant_id if hasattr(r, "participant_id") else r.get("participant_id", "")) for r in export_rows})
        if len(saved_paths) == 1:
            path_label = saved_paths[0].name
        else:
            path_label = ", ".join(p.name for p in saved_paths)
        msg = SUCCESS_MESSAGES["records_saved"].format(path=path_label)
        msg += f"\n\nSaved {record_count} record(s) across {unique_participants} unique participant(s)."
        kind = "success"
    else:
        msg = INFO_MESSAGES["no_export_records"]
        kind = "info"

    st.session_state[PENDING_QC_SAVE_MSG_KEY] = (kind, msg)

    cohort_is_complete = False
    if qc_cohort:
        cohort_is_complete = SessionManager.all_qc_cohort_pages_complete_for_tasks(qc_tasks, qc_cohort)
    elif participant_ids and session_id:
        temp_cohort = []
        for pid in participant_ids:
            p = str(pid).strip()
            if not p.startswith("sub-"):
                p = f"sub-{p}"
            temp_cohort.append({"participant_id": p, "session_id": session_id})
        cohort_is_complete = SessionManager.all_qc_cohort_pages_complete_for_tasks(qc_tasks, temp_cohort)

    if cohort_is_complete and allow_completion_navigation:
        SessionManager.set_current_page(total_participants + 1)
        if trigger_rerun:
            request_navigation_rerun(st)
        return msg

    if trigger_rerun:
        request_navigation_rerun(st)
    return msg


def _record_qc_for_current_participant(
    participant_id: str,
    session_id: str,
    qc_pipeline: str,
    qc_task: str,
    rating: str | None,
    notes: str,
    *,
    ratings: dict[str, str | None] | None = None,
) -> None:
    """Save a QC record for the current participant without navigating."""
    # A stale/rotated widget key (e.g. the autoplay poll reading a key from before the
    # page advanced) reads back None; ignore it instead of overwriting a saved rating.
    single_rating_present = str(rating).strip().lower() not in {"", "none", "nan"} if rating is not None else False
    facet_rating_present = False
    if isinstance(ratings, dict):
        facet_rating_present = any(str(v).strip().lower() not in {"", "none", "nan"} for v in ratings.values())

    if not single_rating_present and not facet_rating_present:
        return

    now = datetime.now()
    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
    record = QCRecord(
        participant_id=participant_id,
        session_id=session_id,
        qc_task=qc_task,
        pipeline=qc_pipeline,
        timestamp=timestamp,
        rater_id=SessionManager.get_rater_id(),
        rater_experience=SessionManager.get_rater_experience(),
        rater_fatigue=SessionManager.get_rater_fatigue(),
        rater_screen_size=SessionManager.get_rater_screen_size(),
        final_qc=rating if rating is not None else SessionManager.derive_multifacet_final_qc(ratings),
        ratings=ratings,
        notes=notes,
    )
    SessionManager.add_qc_record(record)
