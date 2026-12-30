"""Offline batch transcription and 15-column TSV backfill for QC Studio voice notes.

Usage:
    python scripts/transcribe_voice_notes.py \\
        --output_dir /path/to/qc_output \\
        --backend faster_whisper \\
        --backfill_tsv

Reads ``<output_dir>/voice_notes/voice_manifest.jsonl``, transcribes ``"pending"``
WAV entries using :func:`gamification.transcription.create_transcription_backend`,
updates ``voice_manifest.jsonl`` atomically, and optionally backfills matching
``(participant_id, session_id, pipeline, qc_task)`` rows' ``notes`` column in
``*_qc_status.tsv`` files while strictly preserving QC Studio's 15-column schema.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd

# Ensure flat imports relative to ui/ work when executed directly as a script.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_UI_DIR = _REPO_ROOT / "ui"
if str(_UI_DIR) not in sys.path:
    sys.path.insert(0, str(_UI_DIR))

from gamification.transcription import TranscriptionBackend, create_transcription_backend
from gamification.voice_notes import (
    VOICE_MANIFEST_FILENAME,
    VOICE_NOTES_DIRNAME,
    VoiceNoteRecord,
    merge_transcript_into_notes,
    read_voice_manifest,
    write_voice_manifest_atomic,
)

logger = logging.getLogger("transcribe_voice_notes")

# Strict 15-column canonical QC Studio TSV schema (matches ui/utils/export.py).
EXPECTED_TSV_COLUMNS: list[str] = [
    "pipeline",
    "qc_task",
    "participant_id",
    "session_id",
    "task_id",
    "run_id",
    "timestamp",
    "rater_id",
    "rater_experience",
    "rater_fatigue",
    "rater_screen_size",
    "final_qc",
    "facet",
    "rating_value",
    "notes",
]


@dataclass
class BackfillSummary:
    """Summary of TSV backfill operations across ``*_qc_status.tsv`` files."""

    tsv_files_scanned: int = 0
    tsv_files_updated: int = 0
    rows_updated: int = 0
    backfilled_note_ids: set[str] = field(default_factory=set)


@dataclass
class BatchTranscriptionSummary:
    """Summary of one batch voice-note transcription run."""

    manifest_path: Path
    total_records: int = 0
    pending_found: int = 0
    transcribed: int = 0
    failed: int = 0
    skipped: int = 0
    dry_run: bool = False
    backfill: BackfillSummary = field(default_factory=BackfillSummary)


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _fsync_directory(directory: Path) -> None:
    """Best-effort POSIX directory fsync after ``os.replace``."""
    try:
        dir_fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def _write_tsv_atomic(tsv_path: Path, df: pd.DataFrame) -> None:
    """Write a DataFrame to ``tsv_path`` atomically with tab separator and exact 15 columns."""
    tsv_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=tsv_path.parent,
            prefix=f".{tsv_path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            df.to_csv(tmp_file, sep="\t", index=False)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, tsv_path)
        _fsync_directory(tsv_path.parent)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _enforce_strict_15_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Align ``df`` strictly to QC Studio's canonical 15-column TSV schema."""
    out = df.copy()
    for col in EXPECTED_TSV_COLUMNS:
        if col not in out.columns:
            out[col] = ""
    extra = [c for c in out.columns if c not in EXPECTED_TSV_COLUMNS]
    if extra:
        out = out.drop(columns=extra)
    out = out[EXPECTED_TSV_COLUMNS]
    out = out.fillna("")
    out = out.replace({pd.NA: ""})
    return out


def _row_match_key(participant_id: Any, session_id: Any, pipeline: Any, qc_task: Any) -> tuple[str, str, str, str]:
    """Build normalized 4-tuple matching key ``(participant_id, session_id, pipeline, qc_task)``."""
    return (
        str(participant_id or "").strip(),
        str(session_id or "").strip(),
        str(pipeline or "").strip(),
        str(qc_task or "").strip(),
    )


def backfill_qc_status_tsvs(
    output_dir: Path | str,
    records: list[VoiceNoteRecord],
    *,
    dry_run: bool = False,
) -> BackfillSummary:
    """Backfill transcribed voice-note text into matching ``*_qc_status.tsv`` rows.

    Matches rows strictly on ``(participant_id, session_id, pipeline, qc_task)``
    and preserves QC Studio's exact 15-column TSV schema. Never touches files
    under ``sentinel_telemetry/`` or ``checkpoints/``.

    Args:
        output_dir: Root QC Studio output directory containing ``*_qc_status.tsv``.
        records: Manifest records loaded from ``voice_manifest.jsonl``.
        dry_run: If ``True``, compute planned updates without modifying any TSV.

    Returns:
        :class:`BackfillSummary` describing scanned files and updated rows.
    """
    out_root = Path(output_dir).expanduser().resolve()
    summary = BackfillSummary()

    # Group transcribed records with non-empty transcripts by 4-tuple key.
    transcripts_by_key: dict[tuple[str, str, str, str], list[VoiceNoteRecord]] = {}
    for rec in records:
        if rec.status == "transcribed" and rec.transcript and rec.transcript.strip():
            key = _row_match_key(rec.participant_id, rec.session_id, rec.pipeline, rec.qc_task)
            transcripts_by_key.setdefault(key, []).append(rec)

    if not transcripts_by_key:
        return summary

    tsv_files = sorted(p for p in out_root.glob("*_qc_status.tsv") if p.is_file())
    summary.tsv_files_scanned = len(tsv_files)

    for tsv_path in tsv_files:
        try:
            df_raw = pd.read_csv(tsv_path, sep="\t", dtype=str, keep_default_na=False)
        except Exception as exc:
            logger.error("Failed to read TSV %s for backfill: %s", tsv_path, exc)
            continue

        df = _enforce_strict_15_columns(df_raw)
        file_modified = False

        for idx in df.index:
            key = _row_match_key(
                df.at[idx, "participant_id"],
                df.at[idx, "session_id"],
                df.at[idx, "pipeline"],
                df.at[idx, "qc_task"],
            )
            matching_notes = transcripts_by_key.get(key)
            if not matching_notes:
                continue

            original_note = str(df.at[idx, "notes"])
            updated_note = original_note
            for rec in matching_notes:
                updated_note = merge_transcript_into_notes(updated_note, rec.transcript or "")
                summary.backfilled_note_ids.add(rec.note_id)

            if updated_note != original_note:
                df.at[idx, "notes"] = updated_note
                summary.rows_updated += 1
                file_modified = True

        if file_modified:
            summary.tsv_files_updated += 1
            if dry_run:
                logger.info("[dry-run] Would update TSV %s", tsv_path)
            else:
                _write_tsv_atomic(tsv_path, _enforce_strict_15_columns(df))
                logger.info("Backfilled voice-note transcripts into %s", tsv_path)

    return summary


def run_batch_transcription(
    output_dir: Path | str,
    *,
    backend_id: str = "faster_whisper",
    backend: Optional[TranscriptionBackend] = None,
    backend_kwargs: Optional[dict[str, Any]] = None,
    backfill_tsv: bool = False,
    dry_run: bool = False,
) -> BatchTranscriptionSummary:
    """Transcribe all ``"pending"`` voice notes in ``voice_manifest.jsonl``.

    Args:
        output_dir: Root QC Studio output directory.
        backend_id: Backend identifier (``"faster_whisper"`` or ``"api"``).
        backend: Optional pre-instantiated :class:`TranscriptionBackend` (useful
            in tests).
        backend_kwargs: Optional kwargs passed to :func:`create_transcription_backend`.
        backfill_tsv: When ``True``, backfill transcripts into matching
            ``*_qc_status.tsv`` rows while preserving the strict 15-column schema.
        dry_run: When ``True``, inspect pending entries and report planned work
            without calling the backend or writing any files.

    Returns:
        :class:`BatchTranscriptionSummary` with counts of processed entries.
    """
    out_root = Path(output_dir).expanduser().resolve()
    manifest_path = out_root / VOICE_NOTES_DIRNAME / VOICE_MANIFEST_FILENAME
    summary = BatchTranscriptionSummary(manifest_path=manifest_path, dry_run=dry_run)

    if not manifest_path.exists():
        logger.info("No voice manifest found at %s; nothing to transcribe.", manifest_path)
        return summary

    records = read_voice_manifest(manifest_path)
    summary.total_records = len(records)
    pending_indices = [i for i, rec in enumerate(records) if rec.status == "pending"]
    summary.pending_found = len(pending_indices)
    summary.skipped = summary.total_records - summary.pending_found

    if dry_run:
        for idx in pending_indices:
            rec = records[idx]
            audio_path = rec.resolve_audio_path(out_root)
            logger.info(
                "[dry-run] Would transcribe note_id=%s (%s/%s %s) from %s using backend=%s",
                rec.note_id,
                rec.participant_id,
                rec.session_id,
                rec.qc_task,
                audio_path,
                backend.backend_id if backend is not None else backend_id,
            )
        if backfill_tsv:
            summary.backfill = backfill_qc_status_tsvs(out_root, records, dry_run=True)
        return summary

    updated_records = list(records)
    manifest_dirty = False

    if pending_indices:
        active_backend = backend if backend is not None else create_transcription_backend(backend_id, **(backend_kwargs or {}))
        if not active_backend.is_available():
            raise RuntimeError(
                f"Transcription backend {active_backend.backend_id!r} is not available. "
                "Install optional dependencies or check WHISPER_API_URL configuration."
            )

        for idx in pending_indices:
            rec = updated_records[idx]
            audio_path = rec.resolve_audio_path(out_root)
            if not audio_path.is_file():
                err_msg = f"Audio file not found: {audio_path}"
                logger.warning("Skipping note_id=%s: %s", rec.note_id, err_msg)
                updated_records[idx] = rec.model_copy(update={"status": "failed", "error": err_msg})
                summary.failed += 1
                manifest_dirty = True
                continue

            try:
                res = active_backend.transcribe(audio_path, sample_rate=rec.sample_rate)
                updated_records[idx] = rec.model_copy(
                    update={
                        "status": "transcribed",
                        "transcript": res.text.strip(),
                        "language": res.language,
                        "confidence": res.confidence,
                        "latency_ms": res.latency_ms,
                        "transcription_backend": res.backend,
                        "transcribed_at": _utc_now_iso(),
                        "error": None,
                    }
                )
                summary.transcribed += 1
                manifest_dirty = True
                logger.info("Transcribed note_id=%s (%d ms)", rec.note_id, res.latency_ms)
            except Exception as exc:
                logger.error("Failed to transcribe note_id=%s (%s): %s", rec.note_id, audio_path, exc)
                updated_records[idx] = rec.model_copy(update={"status": "failed", "error": str(exc)})
                summary.failed += 1
                manifest_dirty = True

    if manifest_dirty:
        write_voice_manifest_atomic(manifest_path, updated_records)

    if backfill_tsv:
        summary.backfill = backfill_qc_status_tsvs(out_root, updated_records, dry_run=False)
        if summary.backfill.backfilled_note_ids:
            final_records = [
                rec.model_copy(update={"backfilled": True}) if rec.note_id in summary.backfill.backfilled_note_ids else rec for rec in updated_records
            ]
            write_voice_manifest_atomic(manifest_path, final_records)

    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for ``transcribe_voice_notes.py``."""
    parser = argparse.ArgumentParser(
        description="Batch-transcribe pending QC Studio voice notes and optionally backfill *_qc_status.tsv.",
    )
    parser.add_argument(
        "--output_dir",
        "-o",
        type=Path,
        required=True,
        help="QC Studio output directory containing voice_notes/voice_manifest.jsonl.",
    )
    parser.add_argument(
        "--backend",
        choices=["faster_whisper", "api"],
        default="faster_whisper",
        help="Transcription backend to run over pending WAV entries (default: faster_whisper).",
    )
    parser.add_argument(
        "--backfill_tsv",
        action="store_true",
        help="Backfill transcribed notes into matching *_qc_status.tsv rows (preserves 15-column schema).",
    )
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Report pending entries and planned TSV updates without invoking transcription or modifying files.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Optional model name override (model_size for faster_whisper, or model for API backend).",
    )
    parser.add_argument(
        "--api_url",
        type=str,
        default=None,
        help="Optional endpoint URL override for --backend api (falls back to WHISPER_API_URL).",
    )
    parser.add_argument(
        "--language",
        type=str,
        default=None,
        help="Optional ISO-639-1 language hint passed to the transcription backend.",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entrypoint for offline voice-note transcription."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    backend_kwargs: dict[str, Any] = {}
    if args.language:
        backend_kwargs["language"] = args.language
    if args.backend == "faster_whisper" and args.model:
        backend_kwargs["model_size"] = args.model
    elif args.backend == "api":
        if args.model:
            backend_kwargs["model"] = args.model
        if args.api_url:
            backend_kwargs["api_url"] = args.api_url

    try:
        summary = run_batch_transcription(
            args.output_dir,
            backend_id=args.backend,
            backend_kwargs=backend_kwargs,
            backfill_tsv=args.backfill_tsv,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        logger.error("Batch transcription aborted: %s", exc)
        return 1

    logger.info(
        "Voice-note batch complete | total=%d pending=%d transcribed=%d failed=%d tsv_rows_updated=%d dry_run=%s",
        summary.total_records,
        summary.pending_found,
        summary.transcribed,
        summary.failed,
        summary.backfill.rows_updated,
        summary.dry_run,
    )
    return 0 if summary.failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
