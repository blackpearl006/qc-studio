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
    poll_pending_voice_transcriptions,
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
from gamification.transcription import create_transcription_backend
from gamification.voice_notes import PendingTranscriptionManager, VoiceNoteRouter
from input.dispatcher import HotkeyDispatcher, should_mount_hotkey_router
from input.hotkey_router import mount_hotkey_router
from input.keymap import InputMode
from models.sentinel_models import SentinelManifest
from sentinel.engine import SentinelEngine
from sentinel.stream_controller import ReviewStreamController
from sentinel.telemetry import SentinelTelemetryWriter, hydrate_state_from_log, reconcile_profile_with_log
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


def _resolve_qc_json_path(raw_qc_json: str, ui_dir: str) -> str:
    """Resolve ``--qc_json`` checking CWD/absolute path first, then ``ui_dir`` fallback."""
    direct_candidate = Path(raw_qc_json).expanduser()
    if direct_candidate.is_file():
        return str(direct_candidate.resolve())
    return os.path.join(ui_dir, raw_qc_json)


def _discover_sessions_from_filesystem(dataset_dir: str | Path | None) -> list[str] | None:
    """Lightweight fallback to discover BIDS ``ses-*`` subdirectories without ``pybids``."""
    if not dataset_dir:
        return None
    root = Path(dataset_dir).expanduser()
    if not root.is_dir():
        return None

    found: set[str] = set()

    for candidate_root in (root, root / "bids"):
        if not candidate_root.is_dir():
            continue
        try:
            for entry in candidate_root.iterdir():
                if not entry.is_dir() or entry.is_symlink() or entry.name.startswith("."):
                    continue
                if entry.name.startswith("ses-") and len(entry.name) > 4:
                    found.add(normalize_session_id_bids(entry.name))
                elif entry.name.startswith("sub-"):
                    for child in entry.iterdir():
                        if child.is_dir() and not child.is_symlink() and child.name.startswith("ses-") and len(child.name) > 4:
                            found.add(normalize_session_id_bids(child.name))
        except OSError:
            continue

    if not found:

        def _scan_bounded(base: Path, depth: int, max_depth: int) -> None:
            if depth > max_depth:
                return
            try:
                entries = list(base.iterdir())
            except OSError:
                return
            for entry in entries:
                if not entry.is_dir() or entry.is_symlink() or entry.name.startswith("."):
                    continue
                if entry.name.startswith("ses-") and len(entry.name) > 4:
                    found.add(normalize_session_id_bids(entry.name))
                    continue
                if depth < max_depth:
                    _scan_bounded(entry, depth + 1, max_depth)

        _scan_bounded(root, 0, max_depth=4)

    return sorted(found) if found else None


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
    qc_config_path = _resolve_qc_json_path(args.qc_json, ui_dir)
    session_ids = parse_session_list(args.session_list)
    if session_ids is None:
        bids_sessions: list[str] | None = None
        try:
            from bids import BIDSLayout

            layout = BIDSLayout(args.dataset_dir, validate=False)
            raw_sessions = layout.get_sessions()
            if raw_sessions:
                bids_sessions = [normalize_session_id_bids(s) for s in raw_sessions]
        except ImportError:
            bids_sessions = _discover_sessions_from_filesystem(args.dataset_dir)
        if bids_sessions:
            session_ids = bids_sessions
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
        active_plugin_id = host.plugin.metadata.plugin_id if host.is_active else "none"
        if current_profile is None or st.session_state.get(hydrated_rater_key) != rater_id:
            try:
                store = RaterProfileStore(profile_dir) if profile_dir else RaterProfileStore.for_output_dir(out_dir)
                profile = store.load(rater_id, rater_id_display=SessionManager.get_rater_id_display())
                if host.is_active and active_plugin_id and active_plugin_id != "none" and profile.preferences.plugin_id != active_plugin_id:
                    profile.preferences.plugin_id = active_plugin_id
                    profile = store.save(profile)
                SessionManager.set_gamification_profile(profile)
                SessionManager.set_gamification_panel_ratio(profile.preferences.panel_ratio)
                SessionManager.set_montage_auto_crop(profile.preferences.auto_crop)
                SessionManager.set_gamification_muted(profile.preferences.muted)
                st.session_state[hydrated_rater_key] = rater_id
            except Exception as exc:  # noqa: BLE001
                host.record_warning(f"Failed to hydrate rater profile for {rater_id!r}: {exc}")
        elif host.is_active and active_plugin_id and active_plugin_id != "none" and current_profile.preferences.plugin_id != active_plugin_id:
            try:
                store = RaterProfileStore(profile_dir) if profile_dir else RaterProfileStore.for_output_dir(out_dir)
                current_profile.preferences.plugin_id = active_plugin_id
                persisted = store.save(current_profile)
                SessionManager.set_gamification_profile(persisted)
            except Exception as exc:  # noqa: BLE001
                host.record_warning(f"Failed to persist plugin_id for {rater_id!r}: {exc}")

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


def _resolve_sentinel_config_path(ctx: dict[str, Any], qc_tasks: list[str]) -> Path | None:
    """Resolve optional Sentinel manifest path from ``--sentinel_config`` or ``QCTask.sentinel_manifest``."""
    raw_cli = ctx.get("sentinel_config")
    if raw_cli and str(raw_cli).strip():
        return Path(str(raw_cli).strip()).expanduser().resolve()

    qc_config_path = ctx.get("qc_config_path")
    if not qc_config_path:
        return None
    cfg_path = Path(str(qc_config_path))
    if not cfg_path.is_file():
        return None
    try:
        raw_json = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw_json, dict):
        return None

    for task_key in qc_tasks:
        task_obj = raw_json.get(task_key)
        if not isinstance(task_obj, dict):
            continue
        manifest_val = task_obj.get("sentinel_manifest")
        if manifest_val and str(manifest_val).strip():
            cand = Path(str(manifest_val).strip()).expanduser()
            if not cand.is_absolute():
                rel_to_cfg = (cfg_path.parent / cand).resolve()
                if rel_to_cfg.is_file():
                    return rel_to_cfg
            return cand.resolve()
    return None


def _find_latest_sentinel_log_for_rater(out_dir: str, rater_id: str, qc_pipeline: str = "") -> Path | None:
    """Locate the most recent ``*_sentinel_log.tsv`` under ``<out_dir>/sentinel_telemetry/`` for ``rater_id``."""
    if not out_dir or not rater_id:
        return None
    telemetry_dir = Path(out_dir).expanduser().resolve() / "sentinel_telemetry"
    if not telemetry_dir.is_dir():
        return None
    from models.gamification_models import sanitize_rater_id

    try:
        safe_rater = sanitize_rater_id(rater_id)
    except ValueError:
        return None

    candidates = [p for p in telemetry_dir.glob("*_sentinel_log.tsv") if p.is_file()]
    if not candidates:
        return None
    pipe_prefix = str(qc_pipeline or "").strip().lower()
    ordered = sorted(
        candidates,
        key=lambda p: (
            0 if (pipe_prefix and p.name.startswith(f"{safe_rater}_{pipe_prefix}_")) else 1,
            0 if p.name.startswith(f"{safe_rater}_") else 1,
            -(p.stat().st_mtime if p.exists() else 0.0),
        ),
    )
    for cand in ordered:
        if cand.name.startswith(f"{safe_rater}_"):
            return cand
        hydrated = hydrate_state_from_log(cand)
        if any(a.rater_id == safe_rater for a in hydrated.attempts):
            return cand
    return None


def _init_sentinel_runtime(
    ctx: dict[str, Any],
    *,
    host: GamificationHost,
    qc_pipeline: str,
    qc_task: str,
    qc_tasks: list[str],
    qc_cohort: list[dict[str, Any]],
    out_dir: str,
) -> ReviewStreamController | None:
    """Initialize Sentinel manifest, engine, and ``ReviewStreamController`` when configured (Seam 1).

    When neither ``--sentinel_config`` nor ``QCTask.sentinel_manifest`` is configured,
    leaves Sentinel 100% inert with zero overhead or UI change.
    """
    manifest_path = _resolve_sentinel_config_path(ctx, qc_tasks)
    if manifest_path is None:
        return SessionManager.get_sentinel_controller()

    if not manifest_path.is_file():
        print(f"QC-Studio: sentinel manifest not found at {manifest_path}", file=sys.stderr)
        return None

    rater_id = SessionManager.get_rater_id() or "rater"
    qc_session_id = SessionManager.get_qc_session_id() or "qc_session"
    task_slug = "all" if len(qc_tasks) > 1 else (qc_tasks[0] if qc_tasks else qc_task or "qc")
    init_sig = (str(manifest_path), rater_id, qc_session_id, str(qc_pipeline or ""), task_slug)

    existing_state = SessionManager.get_sentinel_state()
    if (
        isinstance(existing_state, dict)
        and existing_state.get("init_signature") == init_sig
        and isinstance(existing_state.get("controller"), ReviewStreamController)
    ):
        controller = existing_state["controller"]
        controller._gamification_host = host
        controller._auto_crop = SessionManager.get_montage_auto_crop()
        SessionManager.sync_sentinel_state_from_controller()
        return controller

    try:
        manifest = SentinelManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"QC-Studio: failed to parse sentinel manifest {manifest_path}: {exc}", file=sys.stderr)
        host.record_warning(f"Failed to load sentinel manifest {manifest_path}: {exc}")
        return None

    engine = SentinelEngine(
        manifest,
        rater_id=rater_id,
        qc_session_id=qc_session_id,
        pipeline=str(qc_pipeline or manifest.pipeline or ""),
    )
    telemetry_writer = SentinelTelemetryWriter(
        out_dir,
        rater_id=rater_id,
        pipeline=str(qc_pipeline or manifest.pipeline or "qc"),
        qc_task=task_slug,
        qc_session_id=qc_session_id,
    )

    # Hydrate durable profile and any persisted sentinel telemetry logs on reload/resume.
    profile_dir = ctx.get("gamification_profile_dir") or SessionManager.get_gamification_profile_dir()
    profile = SessionManager.get_gamification_profile()
    if SessionManager.get_rater_id():
        store = RaterProfileStore(profile_dir) if profile_dir else RaterProfileStore.for_output_dir(out_dir)
        if profile is None:
            try:
                profile = store.load(rater_id, rater_id_display=SessionManager.get_rater_id_display() or rater_id)
            except Exception:
                profile = None

        resume_log_raw = st.session_state.get("_sentinel_resume_log_path")
        log_path = Path(resume_log_raw) if isinstance(resume_log_raw, str) and resume_log_raw.strip() else None
        if log_path is None or not log_path.is_file():
            log_path = _find_latest_sentinel_log_for_rater(out_dir, rater_id, qc_pipeline)
        if log_path is not None and log_path.is_file():
            engine.hydrate_from_log(log_path)
            if profile is not None:
                profile = reconcile_profile_with_log(profile, log_path)
                try:
                    profile = store.save(profile)
                except Exception:
                    pass
        if profile is not None:
            engine.sync_from_profile(profile)
            SessionManager.set_gamification_profile(profile)

    controller = ReviewStreamController(
        engine,
        manifest,
        qc_cohort=qc_cohort,
        out_dir=out_dir,
        asset_root=manifest_path.parent,
        gamification_host=host,
        telemetry_writer=telemetry_writer,
        auto_crop=SessionManager.get_montage_auto_crop(),
    )

    SessionManager.set_sentinel_state(
        {
            "init_signature": init_sig,
            "manifest": manifest,
            "manifest_path": str(manifest_path),
            "asset_root": str(manifest_path.parent),
            "engine": engine,
            "controller": controller,
            "telemetry_writer": telemetry_writer,
            "active_probe": controller.active_probe,
            "draft": controller.draft,
            "issued_aliases": list(controller.issued_aliases),
        }
    )
    return controller


def _init_voice_runtime(
    ctx: dict[str, Any],
    *,
    out_dir: str,
    sentinel_active: bool,
    gamification_enabled: bool,
) -> None:
    """Initialize ``VoiceNoteRouter``, ``PendingTranscriptionManager``, and ``TranscriptionBackend`` when active."""
    backend_id = str(ctx.get("transcription_backend") or "deferred").strip().lower() or "deferred"
    voice_enabled = bool(sentinel_active or gamification_enabled or backend_id != "deferred" or SessionManager.is_voice_notes_enabled())
    if not voice_enabled:
        return

    SessionManager.set_voice_notes_enabled(True)
    voice_sig = (str(out_dir), backend_id)
    if (
        st.session_state.get("_voice_runtime_signature") == voice_sig
        and SessionManager.get_voice_note_router() is not None
        and SessionManager.get_pending_transcription_manager() is not None
    ):
        return

    try:
        backend = create_transcription_backend(backend_id)
    except Exception as exc:  # noqa: BLE001
        print(f"QC-Studio: falling back to 'deferred' transcription backend ({exc})", file=sys.stderr)
        backend = create_transcription_backend("deferred")

    router = VoiceNoteRouter(out_dir, default_backend=backend)
    pending_mgr = SessionManager.get_pending_transcription_manager() or PendingTranscriptionManager()
    SessionManager.set_transcription_backend(backend)
    SessionManager.set_voice_note_router(router)
    SessionManager.set_pending_transcription_manager(pending_mgr)
    st.session_state["_voice_runtime_signature"] = voice_sig


def _resolve_effective_identity(
    participant_id: str | None,
    session_id: str | None,
) -> tuple[str | None, str | None, Any]:
    """Resolve ``(effective_pid, effective_sid, active_probe)`` prior to sidebar & viewer render (Seam 1)."""
    active_probe = SessionManager.get_active_sentinel_probe()
    controller = SessionManager.get_sentinel_controller()
    if controller is not None and active_probe is not None:
        effective_pid, effective_sid, _ = controller.resolve_display_identity(participant_id, session_id)
        return (effective_pid, effective_sid, active_probe)
    if active_probe is not None:
        return (active_probe.presentation_alias, active_probe.presentation_session_id, active_probe)
    return (participant_id, session_id, None)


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
    SessionManager.set_runtime_out_dir(out_dir)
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

    sentinel_controller = _init_sentinel_runtime(
        ctx,
        host=host,
        qc_pipeline=qc_pipeline,
        qc_task=qc_task,
        qc_tasks=qc_tasks,
        qc_cohort=qc_cohort,
        out_dir=out_dir,
    )
    _init_voice_runtime(
        ctx,
        out_dir=out_dir,
        sentinel_active=sentinel_controller is not None,
        gamification_enabled=gamification_enabled,
    )

    in_arcade_mode = bool(gamification_enabled and SessionManager.get_gamification_view_mode() == "arcade")
    effective_pid, effective_sid, active_probe = _resolve_effective_identity(participant_id, session_id)
    SessionManager.set_active_real_slot_context(
        participant_id=None if active_probe is not None else participant_id,
        session_id=None if active_probe is not None else session_id,
        qc_pipeline=qc_pipeline,
        qc_task=qc_tasks[0] if qc_tasks else qc_task,
    )
    on_qc_viewer_page = bool(
        not in_arcade_mode and (active_probe is not None or (participant_id is not None and qc_cohort and current_page <= total_participants))
    )

    # Drain any completed background voice transcriptions before widgets render.
    if on_qc_viewer_page and SessionManager.is_landing_page_complete() and SessionManager.get_pending_transcription_manager() is not None:
        poll_pending_voice_transcriptions(
            participant_id=participant_id,
            session_id=session_id,
            qc_pipeline=qc_pipeline,
            qc_task=qc_tasks[0] if qc_tasks else qc_task,
        )

    # Flush queued Tier-2 gamification plugin actions BEFORE rendering sidebar/viewer widgets.
    if host.is_active and on_qc_viewer_page and SessionManager.is_landing_page_complete():
        pending_actions = SessionManager.get_gamification_pending_actions()
        if pending_actions:
            SessionManager.set_gamification_pending_actions([])
            host.bridge.enqueue_many(pending_actions)
        if host.bridge.pending_count > 0:
            page_token = SessionManager.get_active_slot_token(current_page)
            action_handlers = build_gamification_action_handlers(
                participant_id=effective_pid,
                session_id=effective_sid,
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
            effective_pid, effective_sid, active_probe = _resolve_effective_identity(participant_id, session_id)
            on_qc_viewer_page = bool(
                not in_arcade_mode and (active_probe is not None or (participant_id is not None and qc_cohort and current_page <= total_participants))
            )

    # Mount frameless hotkey router & dispatch Tier-2 keyboard events BEFORE sidebar/viewer widgets.
    if should_mount_hotkey_router(
        SessionManager.is_landing_page_complete(),
        on_qc_viewer_page,
        in_arcade_mode,
    ):
        page_token = SessionManager.get_active_slot_token(current_page)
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
                    participant_id=effective_pid,
                    session_id=effective_sid,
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
            effective_pid, effective_sid, active_probe = _resolve_effective_identity(participant_id, session_id)
            on_qc_viewer_page = bool(
                not in_arcade_mode and (active_probe is not None or (participant_id is not None and qc_cohort and current_page <= total_participants))
            )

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
                    "participant_id": effective_pid,
                    "session_id": effective_sid,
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

        # Sidebar filter or nav may have moved the page or cleared/injected a Sentinel probe.
        current_page = SessionManager.get_current_page()
        if current_page < 1:
            SessionManager.set_current_page(1)
            current_page = 1
        participant_id, session_id = _participant_for_page(current_page)
        effective_pid, effective_sid, active_probe = _resolve_effective_identity(participant_id, session_id)

        if not host.is_active and effective_pid is not None and qc_cohort and (active_probe is not None or current_page <= total_participants):
            st.session_state[AUTOPLAY_RUN_CTX_KEY] = {
                "participant_id": effective_pid,
                "session_id": effective_sid,
                "qc_pipeline": qc_pipeline,
                "qc_task": qc_task,
                "qc_tasks": qc_tasks,
                "total_participants": total_participants,
                "qc_cohort": qc_cohort,
                "participant_ids": participant_ids,
                "out_dir": out_dir,
            }
        else:
            st.session_state.pop(AUTOPLAY_RUN_CTX_KEY, None)

    app(
        dataset_dir=dataset_dir,
        participant_id=effective_pid,
        session_id=effective_sid,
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
