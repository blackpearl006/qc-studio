# %%
import json
import os
import sys
from argparse import ArgumentParser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

# Reference-data host (REFERENCE_DATA_URL) is read from the environment or a
# .env file; load it before anything else needs it.
load_dotenv()

from app import app, resolve_qc_tasks
from components.qc_viewer import (
    AUTOPLAY_RUN_CTX_KEY,
    build_gamification_action_handlers,
    build_hotkey_action_handlers,
)
from managers.session_manager import SessionManager
from constants import (
    SESSION_KEYS,
    DEFAULT_QC_RATING,
    DEFAULT_QC_RATING_OPTIONS,
    GAMIFICATION_POLICIES,
    TRANSCRIPTION_BACKENDS,
)
from gamification.events import SessionStartedEvent
from gamification.host import GamificationHost
from gamification.plugins.null_plugin import NullGamificationPlugin
from gamification.profile_store import RaterProfileStore
from input.dispatcher import HotkeyDispatcher, should_mount_hotkey_router
from input.hotkey_router import mount_hotkey_router
from input.keymap import InputMode
from views.sidebar_cohort_nav import render_sidebar_cohort_subjects
from utils.path_helpers import sanitize_qc_task_slug
from utils.cohort import (
    build_qc_cohort,
    normalize_session_id_bids,
    parse_session_list,
    participant_ids_in_cohort_order,
)


def _parse_gamification_config(raw: str | None) -> dict[str, Any]:
    """Parse ``--gamification_config`` from a JSON string or JSON file path."""
    if not raw or not str(raw).strip():
        return {}
    text = str(raw).strip()
    try:
        candidate_path = Path(text).expanduser()
        if candidate_path.is_file():
            data = json.loads(candidate_path.read_text(encoding="utf-8"))
        else:
            data = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        print(f"QC-Studio: ignoring invalid --gamification_config ({exc})", file=sys.stderr)
        return {}
    return dict(data) if isinstance(data, dict) else {}


def parse_args(args=None):
    parser = ArgumentParser("QC-Studio")

    parser.add_argument(
        "--dataset_dir",
        dest="dataset_dir",
        help=("Path to dataset dir"),
        required=False,
        default=None,
    )
    parser.add_argument(
        "--participant_list",
        dest="participant_list",
        help=("List of participants to QC"),
        required=False,
        default=None,
    )
    parser.add_argument(
        "--session_list",
        dest="session_list",
        help=(
            "Comma-separated BIDS session labels to QC (e.g. ses-01,ses-02). "
            "Each participant is combined with each session into one review page. "
            "If the participant TSV has a session_id column, that table defines "
            "(participant, session) rows instead. Legacy default Baseline maps to ses-01."
        ),
        default=None,
        required=False,
    )
    parser.add_argument(
        "--qc_pipeline",
        help=("Pipeline output to QC"),
        dest="qc_pipeline",
        required=False,
        default=None,
    )
    parser.add_argument(
        "--qc_task",
        help=("QC task key from qc.json (e.g. anat_wf_qc), or **all** to show every task " "on one scrollable page with a rating per task."),
        dest="qc_task",
        required=False,
        default=None,
    )
    parser.add_argument(
        "--output_dir",
        dest="out_dir",
        help="Directory to save session state and QC results",
        required=False,
        default=None,
    )
    parser.add_argument(
        "--qc_json",
        dest="qc_json",
        help=("Path to a JSON containing a list of image file paths to be displayed."),
        required=False,
        default=None,
    )
    parser.add_argument(
        "--rater_id",
        dest="rater_id",
        help=("Optional rater name or ID to pre-populate the landing-page form and greeting."),
        required=False,
        default=None,
    )
    parser.add_argument(
        "--default_qc_rating",
        dest="default_qc_rating",
        help=("Default preselected QC rating for unrated forms."),
        required=False,
        default=DEFAULT_QC_RATING,
        choices=DEFAULT_QC_RATING_OPTIONS,
    )
    parser.add_argument(
        "--gamification",
        dest="gamification",
        help=(
            "Opt-in gamification plugin ID, entry-point name, or 'module:ClassName'. "
            "Defaults to QC_STUDIO_GAMIFICATION env var or 'none' (zero core impact)."
        ),
        required=False,
        default=os.environ.get("QC_STUDIO_GAMIFICATION", "none"),
    )
    parser.add_argument(
        "--gamification_config",
        dest="gamification_config",
        help=("Optional JSON string or path to a JSON file with plugin-specific configuration."),
        required=False,
        default=None,
    )
    parser.add_argument(
        "--gamification_policy",
        dest="gamification_policy",
        help=("Visual/naming policy for gamification plugins ('standard' or 'non_violent')."),
        required=False,
        default="standard",
        choices=GAMIFICATION_POLICIES,
    )
    parser.add_argument(
        "--gamification_profile_dir",
        dest="gamification_profile_dir",
        help=("Optional shared cross-study directory for per-rater gamification profiles."),
        required=False,
        default=None,
    )
    parser.add_argument(
        "--sentinel_config",
        dest="sentinel_config",
        help=("Optional path to a Sentinel calibration manifest JSON file."),
        required=False,
        default=None,
    )
    parser.add_argument(
        "--transcription_backend",
        dest="transcription_backend",
        help=("Voice-note transcription backend ('deferred', 'faster_whisper', or 'api')."),
        required=False,
        default="deferred",
        choices=TRANSCRIPTION_BACKENDS,
    )
    parser.add_argument(
        "--arcade_only",
        dest="arcade_only",
        action="store_true",
        default=False,
        help=("Launch directly into Standalone Arcade mode. Relaxes --dataset_dir, " "--participant_list, --qc_pipeline, --qc_task, and --qc_json."),
    )

    parsed = parser.parse_args(args)
    if parsed.arcade_only:
        if not parsed.out_dir and not parsed.gamification_profile_dir:
            parser.error("--arcade_only requires --output_dir or --gamification_profile_dir.")
    else:
        required_pairs = [
            ("--dataset_dir", parsed.dataset_dir),
            ("--participant_list", parsed.participant_list),
            ("--qc_pipeline", parsed.qc_pipeline),
            ("--qc_task", parsed.qc_task),
            ("--output_dir", parsed.out_dir),
            ("--qc_json", parsed.qc_json),
        ]
        missing = [flag for flag, val in required_pairs if not val]
        if missing:
            parser.error(f"the following arguments are required: {', '.join(missing)}")

    return parsed


def get_cli_run_context():
    """Paths and counts from CLI args.

    Used by ``main()`` and by multipage ``pages/*.py`` entrypoints so sidebar
    navigation matches the same run configuration.
    """
    args = parse_args()
    arcade_only = bool(getattr(args, "arcade_only", False))
    profile_dir_raw = getattr(args, "gamification_profile_dir", None)
    gamification_profile_dir = str(Path(profile_dir_raw).expanduser().resolve()) if profile_dir_raw else None
    if args.out_dir:
        args.out_dir = str(Path(args.out_dir).expanduser().resolve())
    elif gamification_profile_dir:
        args.out_dir = gamification_profile_dir
    else:
        args.out_dir = str(Path(".").expanduser().resolve())

    gamification_spec = str(getattr(args, "gamification", "none") or "none").strip() or "none"
    gamification_config = _parse_gamification_config(getattr(args, "gamification_config", None))
    gamification_policy = str(getattr(args, "gamification_policy", "standard") or "standard").strip() or "standard"
    sentinel_config = getattr(args, "sentinel_config", None)
    transcription_backend = str(getattr(args, "transcription_backend", "deferred") or "deferred").strip() or "deferred"

    if arcade_only:
        return {
            "dataset_dir": args.dataset_dir or "",
            "participant_list": args.participant_list or "",
            "session_list": args.session_list,
            "session_ids": None,
            "qc_pipeline": args.qc_pipeline or "arcade",
            "qc_task": args.qc_task or "arcade",
            "qc_tasks": [args.qc_task] if args.qc_task else [],
            "qc_config_path": "",
            "out_dir": args.out_dir,
            "total_participants": 0,
            "drop_duplicates": True,
            "participant_ids": [],
            "qc_cohort": [],
            "rater_id": getattr(args, "rater_id", None),
            "default_qc_rating": getattr(args, "default_qc_rating", DEFAULT_QC_RATING),
            "gamification": gamification_spec,
            "gamification_config": gamification_config,
            "gamification_policy": gamification_policy,
            "gamification_profile_dir": gamification_profile_dir,
            "sentinel_config": sentinel_config,
            "transcription_backend": transcription_backend,
            "arcade_only": True,
        }

    ui_dir = os.path.dirname(os.path.abspath(__file__))
    qc_config_path = os.path.join(ui_dir, args.qc_json)
    session_ids = parse_session_list(args.session_list)
    if session_ids is None:
        from bids import BIDSLayout

        layout = BIDSLayout(args.dataset_dir, validate=False)
        bids_sessions = layout.get_sessions()
        if bids_sessions:
            session_ids = [normalize_session_id_bids(s) for s in bids_sessions]
            print(
                f"No --session_list given, using sessions found in dataset: {session_ids}",
                file=sys.stderr,
            )
    participants_df = pd.read_csv(args.participant_list, delimiter="\t", dtype=str, keep_default_na=False)
    stored_cohort = SessionManager.get_qc_cohort_order()
    if stored_cohort:
        qc_cohort = stored_cohort
    else:
        qc_cohort = build_qc_cohort(participants_df, session_ids)
    total_participants = len(qc_cohort)
    participant_ids = participant_ids_in_cohort_order(qc_cohort)
    qc_tasks = resolve_qc_tasks(args.qc_task, qc_config_path)
    if str(args.qc_task).strip().lower() == "all" and not qc_tasks:
        print(
            "QC-Studio: --qc_task all requires a readable qc.json (JSON object with task keys). " f"No tasks found at {qc_config_path!r}.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    qc_task = args.qc_task
    if str(qc_task).strip().lower() == "all" and len(qc_tasks) == 1:
        # "all" with a single task is that task; avoid all-tasks mode file naming.
        qc_task = qc_tasks[0]
    return {
        "dataset_dir": args.dataset_dir,
        "participant_list": args.participant_list,
        "session_list": args.session_list,
        "session_ids": session_ids,
        "qc_pipeline": args.qc_pipeline,
        "qc_task": qc_task,
        "qc_tasks": qc_tasks,
        "qc_config_path": qc_config_path,
        "out_dir": args.out_dir,
        "total_participants": total_participants,
        "drop_duplicates": True,
        "participant_ids": participant_ids,
        "qc_cohort": qc_cohort,
        "rater_id": getattr(args, "rater_id", None),
        "default_qc_rating": getattr(args, "default_qc_rating", DEFAULT_QC_RATING),
        "gamification": gamification_spec,
        "gamification_config": gamification_config,
        "gamification_policy": gamification_policy,
        "gamification_profile_dir": gamification_profile_dir,
        "sentinel_config": sentinel_config,
        "transcription_backend": transcription_backend,
        "arcade_only": False,
    }


def _init_gamification_runtime(
    ctx: dict[str, Any],
    *,
    qc_pipeline: str,
    qc_tasks: list[str],
    total_participants: int,
    out_dir: str,
) -> GamificationHost:
    """Initialize or retrieve the session's ``GamificationHost`` and hydrate ``RaterProfile``."""
    raw_spec = str(ctx.get("gamification") or "none").strip() or "none"
    policy = str(ctx.get("gamification_policy") or "standard").strip() or "standard"
    cfg = ctx.get("gamification_config") or {}
    profile_dir = ctx.get("gamification_profile_dir") or ""
    arcade_only = bool(ctx.get("arcade_only", False))

    if raw_spec == "none" and not arcade_only:
        existing = SessionManager.get_gamification_runtime()
        if existing is not None and not existing.is_active:
            return existing
        null_host = GamificationHost(NullGamificationPlugin())
        SessionManager.set_gamification_plugin_id("none")
        SessionManager.set_gamification_runtime(null_host)
        return null_host

    SessionManager.set_gamification_policy(policy)
    SessionManager.set_gamification_config(cfg if isinstance(cfg, dict) else {})
    if profile_dir:
        SessionManager.set_gamification_profile_dir(profile_dir)

    existing_host = SessionManager.get_gamification_runtime()
    loaded_spec_key = "_gamification_loaded_spec"
    if existing_host is not None and st.session_state.get(loaded_spec_key) == raw_spec:
        host = existing_host
    else:
        host = GamificationHost.from_spec(raw_spec, config=cfg if isinstance(cfg, dict) else {})
        SessionManager.set_gamification_runtime(host)
        SessionManager.set_gamification_plugin_id(host.plugin.metadata.plugin_id)
        st.session_state[loaded_spec_key] = raw_spec

    if host.is_active:
        if not st.session_state.get("_montage_auto_crop_seeded"):
            SessionManager.set_montage_auto_crop(True)
            st.session_state["_montage_auto_crop_seeded"] = True
        if not st.session_state.get("_gamification_panel_ratio_seeded"):
            SessionManager.set_gamification_panel_ratio(host.plugin.metadata.default_panel_ratio)
            st.session_state["_gamification_panel_ratio_seeded"] = True

    if arcade_only:
        st.session_state["_arcade_only_mode"] = True
        SessionManager.set_gamification_view_mode("arcade")
        SessionManager.set_landing_page_complete(True)

    # Hydrate persistent per-rater profile when rater_id is known
    rater_id = SessionManager.get_rater_id()
    if rater_id and (host.is_active or arcade_only):
        current_profile = SessionManager.get_gamification_profile()
        hydrated_rater_key = "_gamification_profile_hydrated_rater"
        if current_profile is None or st.session_state.get(hydrated_rater_key) != rater_id:
            try:
                store = RaterProfileStore(profile_dir) if profile_dir else RaterProfileStore.for_output_dir(out_dir)
                profile = store.load(rater_id, rater_id_display=SessionManager.get_rater_id_display())
                SessionManager.set_gamification_profile(profile)
                SessionManager.set_gamification_panel_ratio(profile.preferences.panel_ratio)
                SessionManager.set_montage_auto_crop(profile.preferences.auto_crop)
                SessionManager.set_gamification_muted(profile.preferences.muted)
                st.session_state[hydrated_rater_key] = rater_id
            except Exception as exc:  # noqa: BLE001
                host.record_warning(f"Failed to hydrate rater profile for {rater_id!r}: {exc}")

    # Emit SessionStartedEvent once per session when active
    if host.is_active and SessionManager.is_landing_page_complete() and not st.session_state.get(SESSION_KEYS["gamification_session_started"]):
        host.dispatch_event(
            SessionStartedEvent(
                session_id=SessionManager.get_qc_session_id() or "qc_session",
                rater_id=rater_id or "rater",
                pipeline=str(qc_pipeline or ""),
                qc_tasks=tuple(str(t) for t in qc_tasks),
                total_items=max(0, int(total_participants)),
                policy=SessionManager.get_gamification_policy(),
                plugin_id=host.plugin.metadata.plugin_id,
            )
        )
        st.session_state[SESSION_KEYS["gamification_session_started"]] = True

    return host


def main():
    """Main entry point for the Streamlit app."""
    ctx = get_cli_run_context()
    dataset_dir = ctx["dataset_dir"]
    participant_list = ctx["participant_list"]
    qc_pipeline = ctx["qc_pipeline"]
    qc_task = ctx["qc_task"]
    qc_config_path = ctx["qc_config_path"]
    out_dir = ctx["out_dir"]
    total_participants = ctx["total_participants"]
    drop_duplicates = ctx["drop_duplicates"]
    qc_cohort = ctx["qc_cohort"]
    participant_ids = ctx["participant_ids"]

    # Initialize session state
    SessionManager.init_session_state()
    if ctx.get("rater_id"):
        SessionManager.set_rater_id(ctx["rater_id"])
    # Seed default rating from CLI only before landing is completed.
    # After onboarding, keep any user override selected in the landing sidebar.
    if not SessionManager.is_landing_page_complete():
        SessionManager.set_default_qc_rating(ctx.get("default_qc_rating", DEFAULT_QC_RATING))
    cli_all_tasks_mode = str(ctx.get("qc_task", "")).strip().lower() == "all"
    SessionManager.set_all_tasks_mode_locked(cli_all_tasks_mode)
    selected_qc_task = SessionManager.get_selected_qc_task()
    if cli_all_tasks_mode:
        qc_task = "all"
        qc_tasks = ctx["qc_tasks"]
        SessionManager.set_selected_qc_task("all")
    elif selected_qc_task:
        qc_task = selected_qc_task
        qc_tasks = resolve_qc_tasks(selected_qc_task, qc_config_path)
    if not SessionManager.get_qc_session_id():
        SessionManager.set_qc_session_id(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    task_slug = sanitize_qc_task_slug(qc_task)
    qc_session_label = f"{SessionManager.get_rater_id() or 'rater'}_{qc_pipeline.lower()}_{task_slug}_{SessionManager.get_qc_session_id()}"
    SessionManager.set_qc_session_label(qc_session_label)
    SessionManager.set_qc_session_checkpoint_dir(str((Path(out_dir).expanduser() / "checkpoints").resolve()))
    pipeline_slug = str(qc_pipeline or "").strip().lower() or "qc"
    SessionManager.set_qc_session_active_path(
        str((Path(out_dir).expanduser() / f"{(SessionManager.get_rater_id() or 'rater')}_{pipeline_slug}_{task_slug}_qc_status.tsv").resolve())
    )
    SessionManager.compact_duplicate_qc_records_if_needed()

    session_id_for_sidebar = qc_cohort[0]["session_id"] if qc_cohort else None
    if cli_all_tasks_mode:
        qc_tasks = ctx["qc_tasks"]
    elif selected_qc_task:
        qc_tasks = resolve_qc_tasks(selected_qc_task, qc_config_path)
    else:
        qc_tasks = ctx["qc_tasks"]

    current_page = st.session_state.get(SESSION_KEYS["current_page"], 1)
    if current_page < 1:
        st.session_state[SESSION_KEYS["current_page"]] = 1
        current_page = 1

    def _participant_for_page(page: int):
        if page > total_participants or not qc_cohort:
            return None, session_id_for_sidebar
        entry = qc_cohort[page - 1]
        return entry["participant_id"], entry["session_id"]

    participant_id, session_id = _participant_for_page(current_page)

    host = _init_gamification_runtime(
        ctx,
        qc_pipeline=qc_pipeline,
        qc_tasks=qc_tasks,
        total_participants=total_participants,
        out_dir=out_dir,
    )
    gamification_enabled = bool(host.is_active) or bool(ctx.get("arcade_only", False))
    if host.is_active:
        # Disable Autoplay when gamification is active to uphold Two-Stage Commit.
        SessionManager.set_autoplay_enabled(False)
        SessionManager.set_autoplay_start_time(0.0)

    in_arcade_mode = bool(gamification_enabled and SessionManager.get_gamification_view_mode() == "arcade")
    on_qc_viewer_page = bool(not in_arcade_mode and participant_id is not None and qc_cohort and current_page <= total_participants)

    # Flush queued Tier-2 gamification plugin actions BEFORE rendering sidebar/viewer widgets.
    if host.is_active and on_qc_viewer_page and SessionManager.is_landing_page_complete():
        pending_actions = SessionManager.get_gamification_pending_actions()
        if pending_actions:
            SessionManager.set_gamification_pending_actions([])
            host.bridge.enqueue_many(pending_actions)
        if host.bridge.pending_count > 0:
            page_token = SessionManager.get_or_create_page_item_token(current_page)
            action_handlers = build_gamification_action_handlers(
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
            host.bridge.flush_pending(active_page_token=page_token, handlers=action_handlers)
            current_page = SessionManager.get_current_page()
            if current_page < 1:
                SessionManager.set_current_page(1)
                current_page = 1
            participant_id, session_id = _participant_for_page(current_page)
            on_qc_viewer_page = bool(not in_arcade_mode and participant_id is not None and qc_cohort and current_page <= total_participants)

    # Mount frameless hotkey router & dispatch Tier-2 keyboard events BEFORE sidebar/viewer widgets.
    if should_mount_hotkey_router(
        SessionManager.is_landing_page_complete(),
        on_qc_viewer_page,
        in_arcade_mode,
    ):
        page_token = SessionManager.get_or_create_page_item_token(current_page)
        active_game_id = host.plugin.metadata.plugin_id if host.is_active else None
        raw_hotkey_event = mount_hotkey_router(
            page_token=page_token,
            active_game_spec=active_game_id,
            hotkeys_enabled=SessionManager.is_hotkeys_enabled(),
            gamification_keys_enabled=SessionManager.is_gamification_keys_enabled(),
            focus_directive=SessionManager.get_hotkey_focus_directive(),
            st_module=st,
        )
        if raw_hotkey_event is not None:
            dispatcher = HotkeyDispatcher(
                handlers=build_hotkey_action_handlers(
                    participant_id=participant_id,
                    session_id=session_id,
                    qc_pipeline=qc_pipeline,
                    qc_tasks=qc_tasks,
                    current_page=current_page,
                    total_participants=total_participants,
                    participant_ids=participant_ids,
                    qc_cohort=qc_cohort,
                    out_dir=out_dir,
                ),
                enabled=SessionManager.is_hotkeys_enabled(),
                gamification_keys_enabled=SessionManager.is_gamification_keys_enabled(),
                last_seq=SessionManager.get_hotkey_last_seq(),
                focus_directive_seq=SessionManager.get_hotkey_focus_directive_seq(),
            )
            server_mode = InputMode.MODAL_OVERLAY if (SessionManager.get_show_hotkey_help() or SessionManager.get_show_reference_guide()) else None
            dispatch_result = dispatcher.dispatch(
                raw_hotkey_event,
                expected_page_token=page_token,
                current_mode=server_mode,
                active_game_id=active_game_id,
            )
            SessionManager.set_hotkey_last_seq(dispatcher.last_seq)
            SessionManager.set_hotkeys_enabled(dispatcher.enabled)
            SessionManager.set_gamification_keys_enabled(dispatcher.gamification_keys_enabled)
            SessionManager.set_hotkey_focus_directive_seq(dispatcher.focus_directive_seq)
            if dispatch_result.effective_mode is not None:
                SessionManager.set_hotkey_mode(dispatch_result.effective_mode.name)
            if dispatch_result.focus_directive is not None:
                SessionManager.set_hotkey_focus_directive(dispatch_result.focus_directive)

            current_page = SessionManager.get_current_page()
            if current_page < 1:
                SessionManager.set_current_page(1)
                current_page = 1
            participant_id, session_id = _participant_for_page(current_page)
            on_qc_viewer_page = bool(not in_arcade_mode and participant_id is not None and qc_cohort and current_page <= total_participants)

    if in_arcade_mode:
        st.sidebar.empty()
        st.session_state.pop(AUTOPLAY_RUN_CTX_KEY, None)
    else:
        if not on_qc_viewer_page:
            st.sidebar.empty()
        render_sidebar_cohort_subjects(
            qc_cohort=qc_cohort,
            total_participants=total_participants,
            qc_task=qc_task,
            qc_tasks=qc_tasks,
            entrypoint_rel_path=None,
            prepend_navigation=on_qc_viewer_page,
            navigation_kwargs=(
                {
                    "current_page": current_page,
                    "total_participants": total_participants,
                    "participant_id": participant_id,
                    "session_id": session_id,
                    "qc_pipeline": qc_pipeline,
                    "qc_tasks": qc_tasks,
                    "participant_ids": participant_ids,
                    "qc_cohort": qc_cohort,
                    "out_dir": out_dir,
                }
                if on_qc_viewer_page
                else None
            ),
            show_subject_filter=on_qc_viewer_page,
            show_subject_list=on_qc_viewer_page,
        )

        # Sidebar filter may have moved the page; use that for the viewer.
        current_page = SessionManager.get_current_page()
        if current_page < 1:
            SessionManager.set_current_page(1)
            current_page = 1
        participant_id, session_id = _participant_for_page(current_page)

        if not host.is_active and participant_id is not None and qc_cohort and current_page <= total_participants:
            st.session_state[AUTOPLAY_RUN_CTX_KEY] = {
                "participant_id": participant_id,
                "session_id": session_id,
                "qc_pipeline": qc_pipeline,
                "qc_task": qc_task,
                "qc_tasks": qc_tasks,
                "total_participants": total_participants,
                "qc_cohort": qc_cohort,
                "participant_ids": participant_ids,
            }
        else:
            st.session_state.pop(AUTOPLAY_RUN_CTX_KEY, None)

    app(
        dataset_dir=dataset_dir,
        participant_id=participant_id,
        session_id=session_id,
        qc_pipeline=qc_pipeline,
        qc_task=qc_task,
        qc_config_path=qc_config_path,
        out_dir=out_dir,
        total_participants=total_participants,
        drop_duplicates=drop_duplicates,
        participant_list=participant_list,
        participant_ids=participant_ids,
        qc_cohort=qc_cohort,
        qc_tasks=qc_tasks,
    )


if __name__ == "__main__":
    main()


# %%
