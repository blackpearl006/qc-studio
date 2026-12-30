"""Session state management for QC-Studio UI."""

import secrets
import time
from typing import Any

import streamlit as st
from constants import (
    DEFAULT_GAMIFICATION_MIN_DWELL_SEC,
    DEFAULT_GAMIFICATION_PANEL_RATIO,
    DEFAULT_PANELS,
    GAMIFICATION_POLICIES,
    MAX_GAMIFICATION_PANEL_RATIO,
    MIN_GAMIFICATION_PANEL_RATIO,
    SCREEN_SIZE_DEFAULT_PANEL_RATIOS,
    SESSION_KEYS,
    DEFAULT_MONTAGE_MAX_ROWS,
    DEFAULT_MONTAGE_MAX_COLS,
    QC_RATINGS,
    DEFAULT_QC_RATING,
    DEFAULT_QC_RATING_NONE,
    DEFAULT_QC_RATING_OPTIONS,
)
from utils.cohort import bare_bids_id as _bare_bids_id

_SENTINEL_STATE_KEY = "_sentinel_state"
_SENTINEL_PENDING_TEACHING_KEY = "_sentinel_pending_teaching"
_SENTINEL_PENDING_TOAST_KEY = "_sentinel_pending_toast"
_SENTINEL_REF_RULE_ID_KEY = "_sentinel_reference_rule_id"
_SENTINEL_REF_QUERY_KEY = "_sentinel_reference_query"
_VOICE_ROUTER_KEY = "_voice_note_router"
_VOICE_PENDING_MGR_KEY = "_voice_pending_transcription_manager"
_VOICE_BACKEND_KEY = "_voice_transcription_backend"
_VOICE_ENABLED_KEY = "_voice_notes_enabled"
_RUNTIME_OUT_DIR_KEY = "_qc_runtime_out_dir"
_ACTIVE_REAL_SLOT_CTX_KEY = "_qc_active_real_slot_ctx"


class SessionManager:
    """Manages session state access with type safety and defaults."""

    @staticmethod
    def init_session_state():
        """Initialize all required session state variables."""
        defaults = {
            SESSION_KEYS["current_page"]: 1,
            SESSION_KEYS["batch_size"]: 1,
            SESSION_KEYS["qc_records"]: [],
            SESSION_KEYS["rater_id"]: "",
            SESSION_KEYS["rater_id_display"]: "",
            SESSION_KEYS["rater_experience"]: None,
            SESSION_KEYS["rater_fatigue"]: None,
            SESSION_KEYS["rater_screen_size"]: None,
            SESSION_KEYS["notes"]: "",
            SESSION_KEYS["notes_version"]: 0,
            SESSION_KEYS["rating_version"]: 0,
            SESSION_KEYS["participant_order"]: [],
            SESSION_KEYS["qc_cohort_order"]: [],
            SESSION_KEYS["landing_page_complete"]: False,
            SESSION_KEYS["selected_qc_task"]: "",
            SESSION_KEYS["all_tasks_mode_locked"]: False,
            SESSION_KEYS["default_qc_rating"]: DEFAULT_QC_RATING,
            SESSION_KEYS["selected_panels"]: DEFAULT_PANELS.copy(),
            SESSION_KEYS["montage_max_rows"]: DEFAULT_MONTAGE_MAX_ROWS,
            SESSION_KEYS["montage_max_cols"]: DEFAULT_MONTAGE_MAX_COLS,
            SESSION_KEYS["sidebar_subject_search"]: "",
            "autoplay_enabled": False,
            "autoplay_start_time": 0.0,
            "autoplay_duration": 10,
            SESSION_KEYS["iqm_view_selection"]: "Overview",
            SESSION_KEYS["iqm_display_mode_selection"]: "Dataset",
            "qc_session_id": "",
            "qc_session_label": "",
            "qc_session_started_at": "",
            "qc_session_active_path": "",
            "qc_session_checkpoint_dir": "",
            # Hotkeys & two-tier input defaults
            SESSION_KEYS["hotkeys_enabled"]: True,
            SESSION_KEYS["hotkey_last_seq"]: 0,
            SESSION_KEYS["hotkey_mode"]: "QC_NORMAL",
            SESSION_KEYS["active_qc_task"]: "",
            SESSION_KEYS["active_qc_facet"]: 0,
            SESSION_KEYS["hotkey_nav_triggered"]: False,
            SESSION_KEYS["show_hotkey_help"]: False,
            SESSION_KEYS["show_reference_guide"]: False,
            SESSION_KEYS["hotkey_focus_directive"]: None,
            SESSION_KEYS["hotkey_focus_directive_seq"]: 0,
            SESSION_KEYS["hotkey_gamification_keys_enabled"]: True,
            # Visualization auto-cropping & interactive viewer defaults
            SESSION_KEYS["montage_auto_crop"]: False,
            SESSION_KEYS["interactive_zoom_enabled"]: False,
            # Opt-in gamification defaults
            SESSION_KEYS["gamification_plugin_id"]: "none",
            SESSION_KEYS["gamification_config"]: {},
            SESSION_KEYS["gamification_policy"]: "standard",
            SESSION_KEYS["gamification_panel_ratio"]: DEFAULT_GAMIFICATION_PANEL_RATIO,
            SESSION_KEYS["gamification_state"]: {},
            SESSION_KEYS["gamification_runtime"]: None,
            SESSION_KEYS["gamification_view_mode"]: "qc",
            SESSION_KEYS["gamification_pending_actions"]: [],
            SESSION_KEYS["gamification_last_loaded_token"]: "",
            SESSION_KEYS["gamification_profile"]: None,
            SESSION_KEYS["page_confirmed"]: False,
            SESSION_KEYS["gamification_item_salt"]: "",
            SESSION_KEYS["gamification_page_entered_at"]: 0.0,
            SESSION_KEYS["gamification_profile_dir"]: "",
            SESSION_KEYS["gamification_session_started"]: False,
            SESSION_KEYS["gamification_session_completed"]: False,
            SESSION_KEYS["gamification_muted"]: False,
            SESSION_KEYS["gamification_min_dwell_sec"]: DEFAULT_GAMIFICATION_MIN_DWELL_SEC,
        }

        for key, value in defaults.items():
            if key not in st.session_state:
                st.session_state[key] = value

    # Rater Information Methods
    @staticmethod
    def get_rater_id() -> str:
        """Get current normalized rater ID for filenames and exports."""
        value = st.session_state.get(SESSION_KEYS["rater_id"], "")
        return value.strip().lower() if isinstance(value, str) else ""

    @staticmethod
    def get_rater_id_display() -> str:
        """Get the user-facing rater ID as originally entered."""
        value = st.session_state.get(SESSION_KEYS["rater_id_display"], "")
        return str(value or SessionManager.get_rater_id()).strip()

    @staticmethod
    def set_rater_id(rater_id: str):
        """Set normalized rater ID for filenames and exports."""
        clean_rater_id = str(rater_id or "").strip().lower()
        st.session_state[SESSION_KEYS["rater_id"]] = clean_rater_id
        st.session_state[SESSION_KEYS["rater_id_display"]] = str(rater_id or "").strip()

    @staticmethod
    def set_rater_id_display(rater_id: str):
        """Set the exact user-facing rater ID shown in the UI."""
        st.session_state[SESSION_KEYS["rater_id_display"]] = str(rater_id or "").strip()

    @staticmethod
    def get_qc_session_id() -> str:
        """Get the active QC rating-session identifier."""
        return str(st.session_state.get("qc_session_id", "")).strip()

    @staticmethod
    def set_qc_session_id(qc_session_id: str):
        """Set the active QC rating-session identifier."""
        st.session_state["qc_session_id"] = str(qc_session_id or "").strip()

    @staticmethod
    def get_qc_session_label() -> str:
        """Get the human-readable QC session label."""
        return str(st.session_state.get("qc_session_label", "")).strip()

    @staticmethod
    def set_qc_session_label(label: str):
        """Set the human-readable QC session label."""
        st.session_state["qc_session_label"] = str(label or "").strip()

    @staticmethod
    def get_qc_session_active_path() -> str:
        """Get the active session export path."""
        return str(st.session_state.get("qc_session_active_path", "")).strip()

    @staticmethod
    def set_qc_session_active_path(path: str):
        """Set the active session export path."""
        st.session_state["qc_session_active_path"] = str(path or "").strip()

    @staticmethod
    def get_qc_session_checkpoint_dir() -> str:
        """Get the checkpoint directory for the current QC session."""
        return str(st.session_state.get("qc_session_checkpoint_dir", "")).strip()

    @staticmethod
    def set_qc_session_checkpoint_dir(path: str):
        """Set the checkpoint directory for the current QC session."""
        st.session_state["qc_session_checkpoint_dir"] = str(path or "").strip()

    @staticmethod
    def get_rater_experience() -> str:
        """Get current rater experience level."""
        return st.session_state.get(SESSION_KEYS["rater_experience"], "")

    @staticmethod
    def set_rater_experience(experience: str):
        """Set rater experience level."""
        st.session_state[SESSION_KEYS["rater_experience"]] = experience

    @staticmethod
    def get_rater_fatigue() -> str:
        """Get current rater fatigue level."""
        return st.session_state.get(SESSION_KEYS["rater_fatigue"], "")

    @staticmethod
    def set_rater_fatigue(fatigue: str):
        """Set rater fatigue level."""
        st.session_state[SESSION_KEYS["rater_fatigue"]] = fatigue

    @staticmethod
    def get_rater_screen_size() -> str:
        """Get current rater monitor screen size."""
        return st.session_state.get(SESSION_KEYS["rater_screen_size"], "")

    @staticmethod
    def set_rater_screen_size(screen_size: str):
        """Set rater monitor screen size."""
        st.session_state[SESSION_KEYS["rater_screen_size"]] = screen_size

    # QC task selection methods
    @staticmethod
    def get_selected_qc_task() -> str:
        """Get the currently selected landing-page QC task."""
        value = st.session_state.get(SESSION_KEYS["selected_qc_task"], "")
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def set_selected_qc_task(qc_task: str):
        """Persist the landing-page QC task selection for the current session."""
        st.session_state[SESSION_KEYS["selected_qc_task"]] = str(qc_task or "").strip()

    @staticmethod
    def is_all_tasks_mode_locked() -> bool:
        """Whether task selection is locked because CLI requested ``--qc_task all``."""
        return bool(st.session_state.get(SESSION_KEYS["all_tasks_mode_locked"], False))

    @staticmethod
    def set_all_tasks_mode_locked(locked: bool):
        """Set whether landing-page task switching is disabled for this run."""
        st.session_state[SESSION_KEYS["all_tasks_mode_locked"]] = bool(locked)

    @staticmethod
    def get_default_qc_rating() -> str:
        """Get the session-level default QC rating used to preselect unrated forms."""
        value = str(st.session_state.get(SESSION_KEYS["default_qc_rating"], DEFAULT_QC_RATING) or "").strip()
        if not value:
            return DEFAULT_QC_RATING
        if value.lower() == DEFAULT_QC_RATING_NONE.lower():
            return DEFAULT_QC_RATING_NONE
        value_u = value.upper()
        return value_u if value_u in QC_RATINGS else DEFAULT_QC_RATING

    @staticmethod
    def set_default_qc_rating(rating: str):
        """Set the session-level default QC rating (falls back to DEFAULT_QC_RATING)."""
        value = str(rating or "").strip()
        if value.lower() == DEFAULT_QC_RATING_NONE.lower():
            st.session_state[SESSION_KEYS["default_qc_rating"]] = DEFAULT_QC_RATING_NONE
            return
        value_u = value.upper()
        st.session_state[SESSION_KEYS["default_qc_rating"]] = value_u if value_u in DEFAULT_QC_RATING_OPTIONS else DEFAULT_QC_RATING

    # Panel Selection Methods
    @staticmethod
    def get_selected_panels() -> dict:
        """Get selected panels configuration."""
        if SESSION_KEYS["selected_panels"] not in st.session_state:
            st.session_state[SESSION_KEYS["selected_panels"]] = DEFAULT_PANELS.copy()
        return st.session_state[SESSION_KEYS["selected_panels"]]

    @staticmethod
    def set_panel_selection(panels_data):
        """Set panel selections.

        Args:
            panels_data: Either a dict of {panel_key: bool} or a single panel name (str) with next param as bool.
                        If dict, replaces all panel selections.
                        For backward compatibility with single panel updates.
        """
        if isinstance(panels_data, dict):
            # Full panel dictionary provided
            st.session_state[SESSION_KEYS["selected_panels"]] = panels_data
        else:
            # Assume it's a panel_key string; this is for single updates (backward compatibility)
            panels = SessionManager.get_selected_panels()
            panels[panels_data] = panels_data  # This shouldn't happen, but keeping for safety
            st.session_state[SESSION_KEYS["selected_panels"]] = panels

    @staticmethod
    def get_panel_count() -> int:
        """Get count of selected panels."""
        panels = SessionManager.get_selected_panels()
        return sum(panels.values())

    @staticmethod
    def is_panel_selected(panel_key: str) -> bool:
        """Check if a specific panel is selected."""
        panels = SessionManager.get_selected_panels()
        return panels.get(panel_key, False)

    # QC Records Management
    @staticmethod
    def get_qc_records() -> list:
        """Get all QC records."""
        if SESSION_KEYS["qc_records"] not in st.session_state:
            st.session_state[SESSION_KEYS["qc_records"]] = []
        return st.session_state[SESSION_KEYS["qc_records"]]

    @staticmethod
    def _qc_record_dedup_tuple(record) -> tuple:
        """Normalize QC_DEDUP_KEYS for duplicate detection (matches CSV merge semantics)."""
        pid = record.participant_id if hasattr(record, "participant_id") else record.get("participant_id", "")
        sid = record.session_id if hasattr(record, "session_id") else record.get("session_id", "")
        pipe = record.pipeline if hasattr(record, "pipeline") else record.get("pipeline", "")
        task = record.qc_task if hasattr(record, "qc_task") else record.get("qc_task", "")
        return (
            _bare_bids_id(pid, "sub-"),
            _bare_bids_id(sid, "ses-"),
            str(pipe),
            str(task),
        )

    @staticmethod
    def _filter_non_sentinel_records(records: list) -> list:
        """Filter out Sentinel records while remaining safe with ``unittest.mock`` test doubles."""
        from unittest.mock import NonCallableMock
        from models.sentinel_models import SentinelAttemptRecord
        from sentinel.telemetry import filter_out_sentinels

        aliases = SessionManager.get_sentinel_issued_aliases()
        alias_set = {a.strip().lower() for a in aliases if a.strip()}
        real_candidates: list = []
        ordered_result: list = []

        for rec in records:
            if isinstance(rec, SentinelAttemptRecord):
                continue
            if isinstance(rec, dict) and rec.get("is_sentinel") is True:
                continue
            if getattr(rec, "is_sentinel", False) is True:
                continue
            if isinstance(rec, NonCallableMock):
                raw_pid = getattr(rec, "participant_id", "")
                if alias_set and isinstance(raw_pid, str) and raw_pid.strip().lower() in alias_set:
                    continue
                ordered_result.append(rec)
                continue
            real_candidates.append((len(ordered_result), rec))
            ordered_result.append(None)

        if real_candidates:
            filtered = filter_out_sentinels([rec for _, rec in real_candidates], sentinel_aliases=aliases or None)
            allowed_ids = {id(r) for r in filtered}
            for idx, rec in real_candidates:
                if id(rec) in allowed_ids:
                    ordered_result[idx] = rec

        return [r for r in ordered_result if r is not None]

    @staticmethod
    def add_qc_record(record):
        """Append a QC record, replacing any existing row with the same deduplication key.

        Keys match ``QC_DEDUP_KEYS`` (participant, session, pipeline, task) with BIDS-style
        normalization so re-saving the same subject does not create duplicate rows.
        Defense-in-depth Layer-4 firewall: unconditionally rejects Sentinel records.
        """
        if not SessionManager._filter_non_sentinel_records([record]):
            return
        new_key = SessionManager._qc_record_dedup_tuple(record)
        kept = [r for r in SessionManager.get_qc_records() if SessionManager._qc_record_dedup_tuple(r) != new_key]
        kept.append(record)
        st.session_state[SESSION_KEYS["qc_records"]] = kept

    @staticmethod
    def get_latest_qc_records_per_dedup(qc_task: str | None = None) -> list:
        """Return the latest record per dedup key; optionally restrict to one ``qc_task``."""
        seen = {}
        for record in reversed(SessionManager.get_qc_records()):
            if qc_task is not None:
                t = record.qc_task if hasattr(record, "qc_task") else record.get("qc_task", "")
                if str(t) != str(qc_task):
                    continue
            key = SessionManager._qc_record_dedup_tuple(record)
            if key not in seen:
                seen[key] = record
        return list(seen.values())

    @staticmethod
    def compact_duplicate_qc_records_if_needed() -> None:
        """Collapse duplicate rows in session state (same dedup key), once per browser session."""
        mkey = "__qc_dedupe_compact_done"
        if st.session_state.get(mkey):
            return
        raw = list(SessionManager.get_qc_records())
        if raw:
            compacted = SessionManager.get_latest_qc_records_per_dedup(None)
            if len(compacted) < len(raw):
                SessionManager.set_qc_records(compacted)
        st.session_state[mkey] = True

    @staticmethod
    def set_qc_records(records: list):
        """Replace all QC records (defense-in-depth filtering out any Sentinel records)."""
        st.session_state[SESSION_KEYS["qc_records"]] = SessionManager._filter_non_sentinel_records(list(records or []))

    @staticmethod
    def get_qc_record_count() -> int:
        """Get number of QC records."""
        return len(SessionManager.get_qc_records())

    # Notes Management
    @staticmethod
    def get_notes() -> str:
        """Get current notes."""
        return st.session_state.get(SESSION_KEYS["notes"], "")

    @staticmethod
    def set_notes(notes: str):
        """Set notes."""
        st.session_state[SESSION_KEYS["notes"]] = notes

    # Landing Page Management
    @staticmethod
    def is_landing_page_complete() -> bool:
        """Check if landing page has been completed."""
        return st.session_state.get(SESSION_KEYS["landing_page_complete"], False)

    @staticmethod
    def set_landing_page_complete(complete: bool):
        """Set landing page completion status."""
        st.session_state[SESSION_KEYS["landing_page_complete"]] = complete

    # Pagination Management
    @staticmethod
    def get_current_page() -> int:
        """Get current page number."""
        return st.session_state.get(SESSION_KEYS["current_page"], 1)

    @staticmethod
    def set_current_page(page: int):
        """Set current page number."""
        st.session_state[SESSION_KEYS["current_page"]] = page
        SessionManager.reset_for_new_participant()

    @staticmethod
    def next_page():
        """Move to next page."""
        st.session_state[SESSION_KEYS["current_page"]] += 1
        SessionManager.reset_for_new_participant()

    @staticmethod
    def previous_page():
        """Move to previous page."""
        st.session_state[SESSION_KEYS["current_page"]] -= 1
        SessionManager.reset_for_new_participant()

    @staticmethod
    def get_batch_size() -> int:
        """Get batch size."""
        return st.session_state.get(SESSION_KEYS["batch_size"], 1)

    @staticmethod
    def set_batch_size(size: int):
        """Set batch size."""
        st.session_state[SESSION_KEYS["batch_size"]] = size

    # Utility Methods
    @staticmethod
    def get_rater_summary() -> dict:
        """Get all rater information as a dict."""
        return {
            "rater_id": SessionManager.get_rater_id(),
            "experience": SessionManager.get_rater_experience(),
            "fatigue": SessionManager.get_rater_fatigue(),
            "screen_size": SessionManager.get_rater_screen_size(),
        }

    @staticmethod
    def get_notes_version() -> int:
        """Get the current notes widget version counter."""
        return st.session_state.get(SESSION_KEYS["notes_version"], 0)

    @staticmethod
    def get_rating_version() -> int:
        """Get the current qc_rating widget version counter."""
        return st.session_state.get(SESSION_KEYS["rating_version"], 0)

    @staticmethod
    def get_participant_ids() -> list:
        """Get the stored (optionally sorted) participant ID list."""
        return st.session_state.get(SESSION_KEYS["participant_order"], [])

    @staticmethod
    def set_participant_ids(ids: list):
        """Store the participant ID list (used to persist sort order after CSV upload)."""
        st.session_state[SESSION_KEYS["participant_order"]] = ids

    @staticmethod
    def get_qc_cohort_order() -> list:
        """Stored (participant, session) page order after CSV upload resume."""
        return st.session_state.get(SESSION_KEYS["qc_cohort_order"], [])

    @staticmethod
    def set_qc_cohort_order(cohort: list):
        """Persist cohort page order so multi-session resume keeps session rows."""
        st.session_state[SESSION_KEYS["qc_cohort_order"]] = list(cohort)

    @staticmethod
    def get_qc_record_for_participant(participant_id: str, session_id: str, qc_task: str = None):
        """Return the most recent QCRecord for a given participant/session/task, or None.

        Normalises sub-/ses- prefixes and leading zeros so that records saved
        during a session (e.g. sub-QPNNC000421 / ses-01) match records loaded
        from a CSV (e.g. QPNNC000421 / 1).
        """
        bare_pid = _bare_bids_id(participant_id, "sub-")
        bare_sid = _bare_bids_id(session_id, "ses-")
        for record in reversed(SessionManager.get_qc_records()):
            rec_pid = record.participant_id if hasattr(record, "participant_id") else record.get("participant_id", "")
            rec_sid = record.session_id if hasattr(record, "session_id") else record.get("session_id", "")
            rec_task = record.qc_task if hasattr(record, "qc_task") else record.get("qc_task", "")
            if qc_task is not None and str(rec_task) != str(qc_task):
                continue
            if _bare_bids_id(str(rec_pid), "sub-") == bare_pid and _bare_bids_id(str(rec_sid), "ses-") == bare_sid:
                return record
        return None

    @staticmethod
    def _final_qc_is_decided(record) -> bool:
        if record is None:
            return False
        ratings = record.ratings if hasattr(record, "ratings") else record.get("ratings", None)
        if isinstance(ratings, dict):
            if not ratings:
                return False
            return all(str(v).strip().lower() not in {"", "none", "nan"} for v in ratings.values())
        fq = record.final_qc if hasattr(record, "final_qc") else record.get("final_qc", "")
        fq_str = str(fq).strip()
        return fq_str.lower() not in {"", "none", "nan"}

    @staticmethod
    def derive_multifacet_final_qc(ratings: dict[str, str | None] | None) -> str | None:
        """Subject-level label for multi-facet ratings.

        Returns:
            - ``All-Pass`` when every facet is PASS
            - ``All-Fail`` when every facet is FAIL
            - ``All-Uncertain`` when every facet is UNCERTAIN
            - ``Mixed`` for any other fully rated combination
            - ``None`` otherwise (including missing/blank facet ratings)
        """
        if not isinstance(ratings, dict) or not ratings:
            return None
        values = [str(v).strip().upper() for v in ratings.values()]
        if not values or any(v in {"", "NONE", "NAN"} for v in values):
            return None
        if all(v == "PASS" for v in values):
            return "All-Pass"
        if all(v == "FAIL" for v in values):
            return "All-Fail"
        if all(v == "UNCERTAIN" for v in values):
            return "All-Uncertain"
        return "Mixed"

    @staticmethod
    def participant_has_decided_qc(participant_id: str, session_id: str, qc_task: str) -> bool:
        """True when the latest stored record for this participant/session/task has PASS/FAIL/UNCERTAIN."""
        rec = SessionManager.get_qc_record_for_participant(participant_id, session_id, qc_task)
        return SessionManager._final_qc_is_decided(rec)

    @staticmethod
    def all_cohort_qc_complete(qc_task: str, session_id: str, participant_ids: list) -> bool:
        """True when every cohort participant has a QC record with a valid ``final_qc`` for this task/session."""
        if not participant_ids:
            return False
        for pid in participant_ids:
            if not SessionManager.participant_has_decided_qc(pid, session_id, qc_task):
                return False
        return True

    @staticmethod
    def all_qc_cohort_pages_complete(qc_task: str, qc_cohort: list) -> bool:
        """True when every (participant, session) page in ``qc_cohort`` has a decided ``final_qc``."""
        return SessionManager.all_qc_cohort_pages_complete_for_tasks([qc_task], qc_cohort)

    @staticmethod
    def all_qc_cohort_pages_complete_for_tasks(qc_tasks: list, qc_cohort: list) -> bool:
        """True when every cohort page has a decided rating for **each** task in ``qc_tasks``."""
        if not qc_cohort or not qc_tasks:
            return False
        for entry in qc_cohort:
            pid = entry.get("participant_id") if isinstance(entry, dict) else entry[0]
            sid = entry.get("session_id") if isinstance(entry, dict) else entry[1]
            for t in qc_tasks:
                if not SessionManager.participant_has_decided_qc(pid, sid, t):
                    return False
        return True

    @staticmethod
    def first_page_missing_qc(qc_task: str, session_id: str, participant_ids: list) -> int:
        """1-based page index of the first participant without a decided ``final_qc``."""
        for i, pid in enumerate(participant_ids):
            if not SessionManager.participant_has_decided_qc(pid, session_id, qc_task):
                return i + 1
        return 1

    @staticmethod
    def first_qc_cohort_page_missing(qc_task: str, qc_cohort: list) -> int:
        """1-based page index of the first (participant, session) cohort row missing a decided ``final_qc``."""
        return SessionManager.first_qc_cohort_page_missing_for_tasks([qc_task], qc_cohort)

    @staticmethod
    def first_qc_cohort_page_missing_for_tasks(qc_tasks: list, qc_cohort: list) -> int:
        """First page index where any task in ``qc_tasks`` lacks a decided ``final_qc``."""
        for i, entry in enumerate(qc_cohort or []):
            pid = entry.get("participant_id") if isinstance(entry, dict) else entry[0]
            sid = entry.get("session_id") if isinstance(entry, dict) else entry[1]
            for t in qc_tasks:
                if not SessionManager.participant_has_decided_qc(pid, sid, t):
                    return i + 1
        return 1

    @staticmethod
    def get_latest_qc_records_for_task_set(qc_tasks: list | None) -> list:
        """Like ``get_latest_qc_records_per_dedup`` but only records whose ``qc_task`` is in ``qc_tasks``."""
        if not qc_tasks:
            return SessionManager.get_latest_qc_records_per_dedup(None)
        allowed = {str(t) for t in qc_tasks}
        seen = {}
        for record in reversed(SessionManager.get_qc_records()):
            t = record.qc_task if hasattr(record, "qc_task") else record.get("qc_task", "")
            if str(t) not in allowed:
                continue
            key = SessionManager._qc_record_dedup_tuple(record)
            if key not in seen:
                seen[key] = record
        return list(seen.values())

    @staticmethod
    def reset_for_new_participant():
        """Reset session state for next participant."""
        for key in list(st.session_state.keys()):
            if key.startswith("_notes_edit_mode_"):
                del st.session_state[key]
        st.session_state[SESSION_KEYS["notes"]] = ""
        st.session_state[SESSION_KEYS["notes_version"]] = SessionManager.get_notes_version() + 1
        st.session_state[SESSION_KEYS["rating_version"]] = SessionManager.get_rating_version() + 1
        st.session_state[SESSION_KEYS["active_qc_facet"]] = 0
        st.session_state[SESSION_KEYS["page_confirmed"]] = False
        st.session_state[SESSION_KEYS["gamification_page_entered_at"]] = time.time()

    # Montage Grid Settings Methods
    @staticmethod
    def get_montage_max_rows() -> int | None:
        """Get maximum rows for montage grid (None means auto-calculate)."""
        return st.session_state.get(SESSION_KEYS["montage_max_rows"], DEFAULT_MONTAGE_MAX_ROWS)

    @staticmethod
    def set_montage_max_rows(rows: int | None):
        """Set maximum rows for montage grid."""
        st.session_state[SESSION_KEYS["montage_max_rows"]] = rows

    @staticmethod
    def get_montage_max_cols() -> int | None:
        """Get maximum columns for montage grid (None means auto-calculate)."""
        return st.session_state.get(SESSION_KEYS["montage_max_cols"], DEFAULT_MONTAGE_MAX_COLS)

    @staticmethod
    def set_montage_max_cols(cols: int | None):
        """Set maximum columns for montage grid."""
        st.session_state[SESSION_KEYS["montage_max_cols"]] = cols

    # Autoplay Methods
    @staticmethod
    def is_autoplay_enabled() -> bool:
        """Check if autoplay is enabled."""
        return st.session_state.get("autoplay_enabled", False)

    @staticmethod
    def set_autoplay_enabled(enabled: bool):
        """Set autoplay state."""
        st.session_state["autoplay_enabled"] = enabled

    @staticmethod
    def get_autoplay_start_time() -> float:
        """Get the timestamp when the autoplay countdown started (0 = not running)."""
        return st.session_state.get("autoplay_start_time", 0.0)

    @staticmethod
    def set_autoplay_start_time(t: float):
        """Set the autoplay countdown start timestamp."""
        st.session_state["autoplay_start_time"] = t

    @staticmethod
    def get_autoplay_duration() -> int:
        """Get the autoplay countdown duration in seconds (2–10)."""
        return st.session_state.get("autoplay_duration", 5)

    @staticmethod
    def set_autoplay_duration(seconds: int):
        """Set the autoplay countdown duration in seconds (2–10)."""
        st.session_state["autoplay_duration"] = max(2, min(10, seconds))

    # IQM Viewer Widget Selection Mirrors
    #
    # The IQM viewer's pipeline-tab selector and Dataset/Dataset+reference
    # widgets live downstream of the sidebar in the script. Sidebar
    # navigation calls st.rerun()/st.switch_page() mid-script, which aborts
    # the run before those widgets are created, so Streamlit garbage-collects
    # their own widget-keyed state. These mirrors are plain session_state
    # entries the widgets are re-seeded from every run, so selections survive
    # a subject/session switch instead of silently resetting.
    @staticmethod
    def get_iqm_view_selection() -> str | None:
        """Get the remembered IQM pipeline-tab selection (e.g. "mriqc", "fmriprep"), or None if never set."""
        return st.session_state.get(SESSION_KEYS["iqm_view_selection"])

    @staticmethod
    def set_iqm_view_selection(view: str):
        """Remember the IQM pipeline-tab selection."""
        st.session_state[SESSION_KEYS["iqm_view_selection"]] = view

    @staticmethod
    def get_iqm_display_mode_selection() -> str:
        """Get the remembered IQM Dataset/Dataset+reference selection."""
        return st.session_state.get(SESSION_KEYS["iqm_display_mode_selection"], "Dataset")

    @staticmethod
    def set_iqm_display_mode_selection(mode: str):
        """Remember the IQM Dataset/Dataset+reference selection."""
        st.session_state[SESSION_KEYS["iqm_display_mode_selection"]] = mode

    # Hotkeys & Two-Tier Input Methods
    @staticmethod
    def is_hotkeys_enabled() -> bool:
        """Whether keyboard hotkeys are globally enabled."""
        value = st.session_state.get(SESSION_KEYS["hotkeys_enabled"], True)
        return value if isinstance(value, bool) else True

    @staticmethod
    def set_hotkeys_enabled(enabled: bool):
        """Enable or disable keyboard hotkeys globally."""
        st.session_state[SESSION_KEYS["hotkeys_enabled"]] = bool(enabled)

    @staticmethod
    def get_hotkey_last_seq() -> int:
        """Return the highest Tier-2 client hotkey sequence number processed."""
        value = st.session_state.get(SESSION_KEYS["hotkey_last_seq"], 0)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    @staticmethod
    def set_hotkey_last_seq(seq: int):
        """Update the highest Tier-2 client hotkey sequence number processed."""
        st.session_state[SESSION_KEYS["hotkey_last_seq"]] = max(0, int(seq))

    @staticmethod
    def get_hotkey_mode() -> str:
        """Return the active hotkey input priority mode name."""
        value = st.session_state.get(SESSION_KEYS["hotkey_mode"], "QC_NORMAL")
        return value.strip() if isinstance(value, str) and value.strip() else "QC_NORMAL"

    @staticmethod
    def set_hotkey_mode(mode: str):
        """Set the active hotkey input priority mode name."""
        st.session_state[SESSION_KEYS["hotkey_mode"]] = str(mode or "QC_NORMAL").strip() or "QC_NORMAL"

    @staticmethod
    def get_active_qc_task() -> str:
        """Return the currently focused QC task key for keyboard rating."""
        value = st.session_state.get(SESSION_KEYS["active_qc_task"], "")
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def set_active_qc_task(qc_task: str):
        """Set the currently focused QC task key for keyboard rating."""
        st.session_state[SESSION_KEYS["active_qc_task"]] = str(qc_task or "").strip()

    @staticmethod
    def get_active_qc_facet() -> int:
        """Return the currently focused 0-based facet index for keyboard rating."""
        value = st.session_state.get(SESSION_KEYS["active_qc_facet"], 0)
        return max(0, value) if isinstance(value, int) and not isinstance(value, bool) else 0

    @staticmethod
    def set_active_qc_facet(facet_idx: int):
        """Set the currently focused 0-based facet index for keyboard rating."""
        st.session_state[SESSION_KEYS["active_qc_facet"]] = max(0, int(facet_idx))

    @staticmethod
    def is_hotkey_nav_triggered() -> bool:
        """Whether a hotkey triggered page navigation on this rerun."""
        value = st.session_state.get(SESSION_KEYS["hotkey_nav_triggered"], False)
        return value if isinstance(value, bool) else False

    @staticmethod
    def set_hotkey_nav_triggered(triggered: bool):
        """Record whether a hotkey triggered page navigation."""
        st.session_state[SESSION_KEYS["hotkey_nav_triggered"]] = bool(triggered)

    @staticmethod
    def get_show_hotkey_help() -> bool:
        """Whether the keyboard shortcut cheat-sheet dialog should be displayed."""
        value = st.session_state.get(SESSION_KEYS["show_hotkey_help"], False)
        return value if isinstance(value, bool) else False

    @staticmethod
    def set_show_hotkey_help(show: bool):
        """Toggle visibility of the keyboard shortcut cheat-sheet dialog."""
        st.session_state[SESSION_KEYS["show_hotkey_help"]] = bool(show)

    @staticmethod
    def get_show_reference_guide() -> bool:
        """Whether the QC reference rule drawer is currently open."""
        value = st.session_state.get(SESSION_KEYS["show_reference_guide"], False)
        return value if isinstance(value, bool) else False

    @staticmethod
    def set_show_reference_guide(show: bool):
        """Toggle visibility of the QC reference rule drawer."""
        st.session_state[SESSION_KEYS["show_reference_guide"]] = bool(show)

    @staticmethod
    def get_hotkey_focus_directive() -> dict[str, Any] | None:
        """Return the latest pending focus directive for the client hotkey router."""
        value = st.session_state.get(SESSION_KEYS["hotkey_focus_directive"])
        return dict(value) if isinstance(value, dict) else None

    @staticmethod
    def set_hotkey_focus_directive(directive: dict[str, Any] | None):
        """Store a one-shot focus directive for the client hotkey router."""
        st.session_state[SESSION_KEYS["hotkey_focus_directive"]] = dict(directive) if isinstance(directive, dict) else None

    @staticmethod
    def get_hotkey_focus_directive_seq() -> int:
        """Return the monotonic focus-directive sequence counter."""
        value = st.session_state.get(SESSION_KEYS["hotkey_focus_directive_seq"], 0)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    @staticmethod
    def set_hotkey_focus_directive_seq(seq: int):
        """Update the monotonic focus-directive sequence counter."""
        st.session_state[SESSION_KEYS["hotkey_focus_directive_seq"]] = max(0, int(seq))

    @staticmethod
    def is_gamification_keys_enabled() -> bool:
        """Whether GAMIFICATION_MODE key bindings are enabled (toggled by Alt+G)."""
        value = st.session_state.get(SESSION_KEYS["hotkey_gamification_keys_enabled"], True)
        return value if isinstance(value, bool) else True

    @staticmethod
    def set_gamification_keys_enabled(enabled: bool):
        """Enable or disable GAMIFICATION_MODE key bindings."""
        st.session_state[SESSION_KEYS["hotkey_gamification_keys_enabled"]] = bool(enabled)

    # Visualization Auto-Cropping & Interactive Viewer Methods
    @staticmethod
    def get_montage_auto_crop() -> bool:
        """Whether visualization-only montage empty-border auto-cropping is enabled."""
        value = st.session_state.get(SESSION_KEYS["montage_auto_crop"], False)
        return value if isinstance(value, bool) else False

    @staticmethod
    def set_montage_auto_crop(enabled: bool):
        """Enable or disable visualization-only montage empty-border auto-cropping."""
        st.session_state[SESSION_KEYS["montage_auto_crop"]] = bool(enabled)

    @staticmethod
    def is_interactive_zoom_enabled() -> bool:
        """Whether the interactive pan/zoom/box-crop montage viewer is active."""
        value = st.session_state.get(SESSION_KEYS["interactive_zoom_enabled"], False)
        return value if isinstance(value, bool) else False

    @staticmethod
    def set_interactive_zoom_enabled(enabled: bool):
        """Enable or disable the interactive pan/zoom/box-crop montage viewer."""
        st.session_state[SESSION_KEYS["interactive_zoom_enabled"]] = bool(enabled)

    # Gamification Runtime & Two-Stage Commit Methods
    @staticmethod
    def get_gamification_plugin_id() -> str:
        """Return the active gamification plugin ID ('none' when disabled)."""
        value = st.session_state.get(SESSION_KEYS["gamification_plugin_id"], "none")
        if isinstance(value, str) and value.strip():
            return value.strip()
        return "none"

    @staticmethod
    def set_gamification_plugin_id(plugin_id: str | None):
        """Set the active gamification plugin ID."""
        cleaned = str(plugin_id or "none").strip() or "none"
        st.session_state[SESSION_KEYS["gamification_plugin_id"]] = cleaned

    @staticmethod
    def get_gamification_runtime() -> Any:
        """Return the active GamificationHost instance, or None when inactive/unset."""
        value = st.session_state.get(SESSION_KEYS["gamification_runtime"], None)
        if value is None:
            return None
        # Guard against MagicMock attribute returns in unit tests that stub st.session_state.
        is_active_attr = getattr(value, "is_active", None)
        if not isinstance(is_active_attr, bool):
            return None
        return value

    @staticmethod
    def set_gamification_runtime(runtime: Any):
        """Store the active GamificationHost runtime instance."""
        st.session_state[SESSION_KEYS["gamification_runtime"]] = runtime

    @staticmethod
    def is_gamification_active() -> bool:
        """True when a non-null gamification plugin is actively mounted."""
        runtime = SessionManager.get_gamification_runtime()
        if runtime is not None:
            return bool(runtime.is_active)
        return SessionManager.get_gamification_plugin_id() != "none"

    @staticmethod
    def get_gamification_config() -> dict[str, Any]:
        """Return the active gamification plugin configuration dict."""
        value = st.session_state.get(SESSION_KEYS["gamification_config"], {})
        return dict(value) if isinstance(value, dict) else {}

    @staticmethod
    def set_gamification_config(config: dict[str, Any] | None):
        """Set the active gamification plugin configuration dict."""
        st.session_state[SESSION_KEYS["gamification_config"]] = dict(config) if isinstance(config, dict) else {}

    @staticmethod
    def get_gamification_policy() -> str:
        """Return the active gamification policy ('standard' or 'non_violent')."""
        value = st.session_state.get(SESSION_KEYS["gamification_policy"], "standard")
        if isinstance(value, str) and value.strip() in GAMIFICATION_POLICIES:
            return value.strip()
        return "standard"

    @staticmethod
    def set_gamification_policy(policy: str | None):
        """Set the active gamification policy ('standard' or 'non_violent')."""
        cleaned = str(policy or "standard").strip()
        st.session_state[SESSION_KEYS["gamification_policy"]] = cleaned if cleaned in GAMIFICATION_POLICIES else "standard"

    @staticmethod
    def get_gamification_panel_ratio() -> float:
        """Return the right-hand gamification panel width fraction clamped to [0.33, 0.50]."""
        value = st.session_state.get(SESSION_KEYS["gamification_panel_ratio"], DEFAULT_GAMIFICATION_PANEL_RATIO)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return max(MIN_GAMIFICATION_PANEL_RATIO, min(MAX_GAMIFICATION_PANEL_RATIO, float(value)))
        return DEFAULT_GAMIFICATION_PANEL_RATIO

    @staticmethod
    def set_gamification_panel_ratio(ratio: float):
        """Set the right-hand gamification panel width fraction clamped to [0.33, 0.50]."""
        clamped = max(MIN_GAMIFICATION_PANEL_RATIO, min(MAX_GAMIFICATION_PANEL_RATIO, float(ratio)))
        st.session_state[SESSION_KEYS["gamification_panel_ratio"]] = clamped

    @staticmethod
    def seed_gamification_panel_ratio_for_screen_size(screen_size: str | None) -> float:
        """Smart-seed right-panel ratio from the rater's reported monitor screen size."""
        key = str(screen_size or "").strip()
        ratio = SCREEN_SIZE_DEFAULT_PANEL_RATIOS.get(key, DEFAULT_GAMIFICATION_PANEL_RATIO)
        SessionManager.set_gamification_panel_ratio(ratio)
        return ratio

    @staticmethod
    def get_gamification_state() -> dict[str, Any]:
        """Return the mutable per-session gamification plugin state dictionary."""
        value = st.session_state.get(SESSION_KEYS["gamification_state"])
        if not isinstance(value, dict):
            value = {}
            st.session_state[SESSION_KEYS["gamification_state"]] = value
        return value

    @staticmethod
    def set_gamification_state(state: dict[str, Any] | None):
        """Replace the per-session gamification plugin state dictionary."""
        st.session_state[SESSION_KEYS["gamification_state"]] = dict(state) if isinstance(state, dict) else {}

    @staticmethod
    def get_gamification_view_mode() -> str:
        """Return the active view mode: 'qc' (default) or 'arcade'."""
        value = st.session_state.get(SESSION_KEYS["gamification_view_mode"], "qc")
        if isinstance(value, str) and value.strip().lower() == "arcade":
            return "arcade"
        return "qc"

    @staticmethod
    def set_gamification_view_mode(mode: str | None):
        """Switch between 'qc' and 'arcade' view modes."""
        normalized = str(mode or "qc").strip().lower()
        st.session_state[SESSION_KEYS["gamification_view_mode"]] = "arcade" if normalized == "arcade" else "qc"

    @staticmethod
    def get_gamification_pending_actions() -> list[Any]:
        """Return queued Tier-2 gamification actions awaiting pre-widget execution."""
        value = st.session_state.get(SESSION_KEYS["gamification_pending_actions"], [])
        return list(value) if isinstance(value, list) else []

    @staticmethod
    def set_gamification_pending_actions(actions: list[Any]):
        """Set queued Tier-2 gamification actions."""
        st.session_state[SESSION_KEYS["gamification_pending_actions"]] = list(actions or [])

    @staticmethod
    def get_gamification_last_loaded_token() -> str:
        """Return the opaque item_token for which ItemLoadedEvent was most recently emitted."""
        value = st.session_state.get(SESSION_KEYS["gamification_last_loaded_token"], "")
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def set_gamification_last_loaded_token(token: str | None):
        """Record the opaque item_token for which ItemLoadedEvent was emitted."""
        st.session_state[SESSION_KEYS["gamification_last_loaded_token"]] = str(token or "").strip()

    @staticmethod
    def get_gamification_profile() -> Any:
        """Return the hydrated RaterProfile instance, or None if not loaded."""
        value = st.session_state.get(SESSION_KEYS["gamification_profile"], None)
        if value is None or not hasattr(value, "rater_id") or not isinstance(getattr(value, "rater_id", None), str):
            return None
        return value

    @staticmethod
    def set_gamification_profile(profile: Any):
        """Store the hydrated RaterProfile instance."""
        st.session_state[SESSION_KEYS["gamification_profile"]] = profile

    @staticmethod
    def is_page_confirmed() -> bool:
        """Whether the current page has been explicitly confirmed or shot under gamification."""
        value = st.session_state.get(SESSION_KEYS["page_confirmed"], False)
        return value if isinstance(value, bool) else False

    @staticmethod
    def set_page_confirmed(confirmed: bool):
        """Mark whether the current page has been explicitly confirmed or shot."""
        st.session_state[SESSION_KEYS["page_confirmed"]] = bool(confirmed)

    @staticmethod
    def get_gamification_page_entered_at() -> float:
        """Return epoch seconds when the current review page was entered."""
        value = st.session_state.get(SESSION_KEYS["gamification_page_entered_at"], 0.0)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0

    @staticmethod
    def set_gamification_page_entered_at(timestamp: float):
        """Set epoch seconds when the current review page was entered."""
        st.session_state[SESSION_KEYS["gamification_page_entered_at"]] = float(timestamp)

    @staticmethod
    def get_gamification_profile_dir() -> str:
        """Return the optional shared cross-study gamification profile directory."""
        value = st.session_state.get(SESSION_KEYS["gamification_profile_dir"], "")
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def set_gamification_profile_dir(path: str | None):
        """Set the optional shared cross-study gamification profile directory."""
        st.session_state[SESSION_KEYS["gamification_profile_dir"]] = str(path or "").strip()

    @staticmethod
    def is_gamification_muted() -> bool:
        """Whether gamification audio cues are muted."""
        value = st.session_state.get(SESSION_KEYS["gamification_muted"], False)
        return value if isinstance(value, bool) else False

    @staticmethod
    def set_gamification_muted(muted: bool):
        """Mute or unmute gamification audio cues."""
        st.session_state[SESSION_KEYS["gamification_muted"]] = bool(muted)

    @staticmethod
    def get_gamification_min_dwell_sec() -> float:
        """Minimum dwell time (seconds) before explicit All-Clear confirmation under gamification."""
        value = st.session_state.get(SESSION_KEYS["gamification_min_dwell_sec"], DEFAULT_GAMIFICATION_MIN_DWELL_SEC)
        return max(0.0, float(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else DEFAULT_GAMIFICATION_MIN_DWELL_SEC

    @staticmethod
    def set_gamification_min_dwell_sec(seconds: float):
        """Set minimum dwell time (seconds) before explicit All-Clear confirmation."""
        st.session_state[SESSION_KEYS["gamification_min_dwell_sec"]] = max(0.0, float(seconds))

    @staticmethod
    def get_or_create_page_item_token(page: int) -> str:
        """Return a stable, opaque HMAC item token for ``page`` within this QC session.

        Never embeds ``participant_id``, ``session_id``, or sentinel flags.
        """
        from gamification.events import make_opaque_item_token

        salt = st.session_state.get(SESSION_KEYS["gamification_item_salt"], "")
        if not isinstance(salt, str) or not salt.strip():
            salt = secrets.token_hex(16)
            st.session_state[SESSION_KEYS["gamification_item_salt"]] = salt
        qc_session_id = SessionManager.get_qc_session_id() or "qc_session"
        return make_opaque_item_token(qc_session_id, salt, max(0, int(page)))

    # Runtime Output Directory & Adaptive Sentinel Engine State (non-widget keys)
    @staticmethod
    def get_runtime_out_dir() -> str:
        """Return the resolved runtime output directory, if configured."""
        value = st.session_state.get(_RUNTIME_OUT_DIR_KEY, "")
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def set_runtime_out_dir(out_dir: str | None) -> None:
        """Store the resolved runtime output directory for downstream components."""
        st.session_state[_RUNTIME_OUT_DIR_KEY] = str(out_dir or "").strip()

    @staticmethod
    def get_sentinel_state() -> dict[str, Any] | None:
        """Return the non-widget ``_sentinel_state`` dictionary, or ``None`` when inert."""
        value = st.session_state.get(_SENTINEL_STATE_KEY, None)
        return value if isinstance(value, dict) else None

    @staticmethod
    def set_sentinel_state(state: dict[str, Any] | None) -> None:
        """Store or clear the non-widget ``_sentinel_state`` dictionary."""
        if state is None:
            st.session_state.pop(_SENTINEL_STATE_KEY, None)
        else:
            st.session_state[_SENTINEL_STATE_KEY] = state

    @staticmethod
    def get_sentinel_manifest() -> Any:
        """Return the active ``SentinelManifest`` instance, or ``None`` when inert."""
        from models.sentinel_models import SentinelManifest

        state = SessionManager.get_sentinel_state()
        if state is None:
            return None
        manifest = state.get("manifest")
        return manifest if isinstance(manifest, SentinelManifest) else None

    @staticmethod
    def get_sentinel_asset_root() -> str | None:
        """Return the base asset directory for the active Sentinel manifest, if set."""
        state = SessionManager.get_sentinel_state()
        if state is None:
            return None
        root = state.get("asset_root")
        return root.strip() if isinstance(root, str) and root.strip() else None

    @staticmethod
    def get_sentinel_engine() -> Any:
        """Return the active ``SentinelEngine`` instance, or ``None`` when inert."""
        from sentinel.engine import SentinelEngine

        state = SessionManager.get_sentinel_state()
        if state is None:
            return None
        engine = state.get("engine")
        return engine if isinstance(engine, SentinelEngine) else None

    @staticmethod
    def get_sentinel_controller() -> Any:
        """Return the active ``ReviewStreamController`` instance, or ``None`` when inert."""
        from sentinel.stream_controller import ReviewStreamController

        state = SessionManager.get_sentinel_state()
        if state is None:
            return None
        controller = state.get("controller")
        return controller if isinstance(controller, ReviewStreamController) else None

    @staticmethod
    def get_sentinel_telemetry_writer() -> Any:
        """Return the active ``SentinelTelemetryWriter`` instance, or ``None`` when unset."""
        from sentinel.telemetry import SentinelTelemetryWriter

        state = SessionManager.get_sentinel_state()
        if state is None:
            return None
        writer = state.get("telemetry_writer")
        return writer if isinstance(writer, SentinelTelemetryWriter) else None

    @staticmethod
    def get_active_sentinel_probe() -> Any:
        """Return the active ``ActiveSentinelProbe`` if one is in flight, else ``None``."""
        from models.sentinel_models import ActiveSentinelProbe

        state = SessionManager.get_sentinel_state()
        if state is None:
            return None
        probe = state.get("active_probe")
        if isinstance(probe, ActiveSentinelProbe):
            return probe
        controller = SessionManager.get_sentinel_controller()
        if controller is not None and isinstance(controller.active_probe, ActiveSentinelProbe):
            state["active_probe"] = controller.active_probe
            return controller.active_probe
        return None

    @staticmethod
    def is_sentinel_probe_active() -> bool:
        """True when an interstitial blind Sentinel probe is currently active."""
        return SessionManager.get_active_sentinel_probe() is not None

    @staticmethod
    def get_sentinel_issued_aliases() -> list[str]:
        """Return all blind Sentinel presentation aliases issued during this session."""
        state = SessionManager.get_sentinel_state()
        if state is None:
            return []
        aliases: list[str] = []
        raw_aliases = state.get("issued_aliases")
        if isinstance(raw_aliases, (list, tuple, set)):
            for alias in raw_aliases:
                if isinstance(alias, str) and alias.strip() and alias not in aliases:
                    aliases.append(alias)
        controller = SessionManager.get_sentinel_controller()
        if controller is not None:
            for alias in getattr(controller, "issued_aliases", ()):
                if isinstance(alias, str) and alias.strip() and alias not in aliases:
                    aliases.append(alias)
        probe = state.get("active_probe")
        probe_alias = getattr(probe, "presentation_alias", None)
        if isinstance(probe_alias, str) and probe_alias.strip() and probe_alias not in aliases:
            aliases.append(probe_alias)
        return aliases

    @staticmethod
    def sync_sentinel_state_from_controller() -> None:
        """Synchronize ``_sentinel_state`` mirror fields from the active ``ReviewStreamController``."""
        state = SessionManager.get_sentinel_state()
        controller = SessionManager.get_sentinel_controller()
        if state is None or controller is None:
            return
        state["active_probe"] = controller.active_probe
        state["draft"] = controller.draft
        state["issued_aliases"] = list(controller.issued_aliases)

    @staticmethod
    def get_sentinel_pending_teaching() -> dict[str, Any] | None:
        """Return pending Sentinel post-miss Teaching dialog payload, or ``None``."""
        value = st.session_state.get(_SENTINEL_PENDING_TEACHING_KEY, None)
        return value if isinstance(value, dict) else None

    @staticmethod
    def set_sentinel_pending_teaching(payload: dict[str, Any] | None) -> None:
        """Store or clear the pending Sentinel post-miss Teaching dialog payload."""
        if payload is None:
            st.session_state.pop(_SENTINEL_PENDING_TEACHING_KEY, None)
        else:
            st.session_state[_SENTINEL_PENDING_TEACHING_KEY] = payload

    @staticmethod
    def get_sentinel_pending_toast() -> str | None:
        """Return and preserve any pending Sentinel EXACT_PASS toast message."""
        value = st.session_state.get(_SENTINEL_PENDING_TOAST_KEY, None)
        return value if isinstance(value, str) and value.strip() else None

    @staticmethod
    def set_sentinel_pending_toast(message: str | None) -> None:
        """Store or clear a pending Sentinel EXACT_PASS toast message."""
        if message is None or not str(message).strip():
            st.session_state.pop(_SENTINEL_PENDING_TOAST_KEY, None)
        else:
            st.session_state[_SENTINEL_PENDING_TOAST_KEY] = str(message).strip()

    @staticmethod
    def pop_sentinel_pending_toast() -> str | None:
        """Return and clear any pending Sentinel toast message."""
        value = st.session_state.pop(_SENTINEL_PENDING_TOAST_KEY, None)
        return value if isinstance(value, str) and value.strip() else None

    @staticmethod
    def get_sentinel_reference_rule_id() -> str | None:
        """Return the optional selected ``rule_id`` for the Reference Rule Drawer."""
        value = st.session_state.get(_SENTINEL_REF_RULE_ID_KEY, None)
        return value.strip() if isinstance(value, str) and value.strip() else None

    @staticmethod
    def set_sentinel_reference_rule_id(rule_id: str | None) -> None:
        """Set or clear the selected ``rule_id`` for the Reference Rule Drawer."""
        if rule_id is None or not str(rule_id).strip():
            st.session_state.pop(_SENTINEL_REF_RULE_ID_KEY, None)
        else:
            st.session_state[_SENTINEL_REF_RULE_ID_KEY] = str(rule_id).strip()

    @staticmethod
    def get_sentinel_reference_query() -> str:
        """Return the optional initial search query for the Reference Rule Drawer."""
        value = st.session_state.get(_SENTINEL_REF_QUERY_KEY, "")
        return value.strip() if isinstance(value, str) else ""

    @staticmethod
    def set_sentinel_reference_query(query: str | None) -> None:
        """Set the optional search query for the Reference Rule Drawer."""
        st.session_state[_SENTINEL_REF_QUERY_KEY] = str(query or "").strip()

    @staticmethod
    def get_active_slot_token(page: int | None = None) -> str:
        """Return the opaque ``slot_token`` for the active probe or current real page."""
        probe = SessionManager.get_active_sentinel_probe()
        if probe is not None:
            return probe.slot_token
        effective_page = SessionManager.get_current_page() if page is None else page
        return SessionManager.get_or_create_page_item_token(effective_page)

    # Walkie-Talkie / Core Voice Notes State (non-widget keys)
    @staticmethod
    def is_voice_notes_enabled() -> bool:
        """Whether core/Walkie-Talkie voice note capture is enabled for this session."""
        value = st.session_state.get(_VOICE_ENABLED_KEY, False)
        return value is True

    @staticmethod
    def set_voice_notes_enabled(enabled: bool) -> None:
        """Enable or disable core/Walkie-Talkie voice note capture."""
        st.session_state[_VOICE_ENABLED_KEY] = bool(enabled)

    @staticmethod
    def get_voice_note_router() -> Any:
        """Return the active ``VoiceNoteRouter`` instance, or ``None`` if unset."""
        from gamification.voice_notes import VoiceNoteRouter

        value = st.session_state.get(_VOICE_ROUTER_KEY, None)
        return value if isinstance(value, VoiceNoteRouter) else None

    @staticmethod
    def set_voice_note_router(router: Any) -> None:
        """Store the active ``VoiceNoteRouter`` instance."""
        st.session_state[_VOICE_ROUTER_KEY] = router

    @staticmethod
    def get_pending_transcription_manager() -> Any:
        """Return the active ``PendingTranscriptionManager`` instance, or ``None``."""
        from gamification.voice_notes import PendingTranscriptionManager

        value = st.session_state.get(_VOICE_PENDING_MGR_KEY, None)
        return value if isinstance(value, PendingTranscriptionManager) else None

    @staticmethod
    def set_pending_transcription_manager(manager: Any) -> None:
        """Store the active ``PendingTranscriptionManager`` instance."""
        st.session_state[_VOICE_PENDING_MGR_KEY] = manager

    @staticmethod
    def get_transcription_backend() -> Any:
        """Return the active ``TranscriptionBackend`` instance, or ``None``."""
        value = st.session_state.get(_VOICE_BACKEND_KEY, None)
        if value is None:
            return None
        backend_id = getattr(value, "backend_id", None)
        return value if isinstance(backend_id, str) and callable(getattr(value, "transcribe", None)) else None

    @staticmethod
    def set_transcription_backend(backend: Any) -> None:
        """Store the active ``TranscriptionBackend`` instance."""
        st.session_state[_VOICE_BACKEND_KEY] = backend

    @staticmethod
    def get_active_real_slot_context() -> dict[str, Any]:
        """Return server-side metadata for the active real QC slot (never exposed to plugins)."""
        value = st.session_state.get(_ACTIVE_REAL_SLOT_CTX_KEY, None)
        return dict(value) if isinstance(value, dict) else {}

    @staticmethod
    def set_active_real_slot_context(
        *,
        participant_id: str | None = None,
        session_id: str | None = None,
        qc_pipeline: str | None = None,
        qc_task: str | None = None,
    ) -> None:
        """Record server-side metadata for the active real QC slot (cleared on Sentinel probes)."""
        st.session_state[_ACTIVE_REAL_SLOT_CTX_KEY] = {
            "participant_id": str(participant_id or "").strip() if participant_id else None,
            "session_id": str(session_id or "").strip() if session_id else None,
            "qc_pipeline": str(qc_pipeline or "").strip() if qc_pipeline else None,
            "qc_task": str(qc_task or "").strip() if qc_task else None,
        }
