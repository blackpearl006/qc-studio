"""Walkie-Talkie voice-note routing, stealth firewall, async staleness guard, and JS recorder.

Design invariants:
- Real QC slots write 16 kHz WAV audio atomically under
  ``<out_dir>/voice_notes/<rater>/<pipeline>/<qc_task>/<pid>_<sid>_<YYYYMMDDTHHMMSSZ>.wav``
  and append a JSONL record to ``<out_dir>/voice_notes/voice_manifest.jsonl``.
- Deferred transcription NEVER injects machine placeholder tags like
  ``[voice_note: ...]`` into ``QCRecord.notes`` by default.
- Sentinel slots NEVER touch ``<out_dir>/voice_notes/`` or ``voice_manifest.jsonl``,
  and NEVER embed ``sentinel_id`` or ``participant_id`` in filenames. Under
  ``"segregate_telemetry"``, audio writes atomically to
  ``<out_dir>/sentinel_telemetry/voice_notes/<rater>/<qc_session_id>/<slot_token>.wav``.
  Under ``"discard_after_eval"``, zero audio files are written to disk.
- :class:`PendingTranscriptionManager` enforces a strict ``slot_token`` staleness
  guard so late transcripts arriving after navigation patch ONLY the historical
  ``target_key`` callback and NEVER overwrite the active page's notes widget.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import tempfile
import threading
import time
import uuid
import wave
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from gamification.profile_store import sanitize_rater_id
from gamification.transcription import (
    DeferredTranscriptionBackend,
    TranscriptionBackend,
    TranscriptionResult,
)

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

SentinelVoicePolicy = Literal["segregate_telemetry", "discard_after_eval"]
VoiceNoteStatus = Literal["pending", "transcribed", "discarded", "failed"]

TARGET_SAMPLE_RATE = 16000
MAX_VOICE_NOTE_DURATION_SEC = 60.0
MAX_VOICE_NOTE_BYTES = int(2.5 * 1024 * 1024)  # 2.5 MiB hard cap (~1.92 MB for 60s 16 kHz mono PCM-16)

VOICE_NOTES_DIRNAME = "voice_notes"
VOICE_MANIFEST_FILENAME = "voice_manifest.jsonl"
SENTINEL_TELEMETRY_DIRNAME = "sentinel_telemetry"

SUPPORTED_AUDIO_MIME_EXTENSIONS: dict[str, str] = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/webm": ".webm",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/ogg": ".ogg",
}

_PROCESSED_VOICE_DIGESTS_STATE_KEY = "_qc_processed_voice_note_digests"


class VoiceNoteValidationError(ValueError):
    """Raised when an audio payload or routing context fails validation."""


def _utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return _utc_now().isoformat()


def _utc_filename_timestamp(dt: Optional[datetime] = None) -> str:
    """Format a UTC timestamp as ``YYYYMMDDTHHMMSSZ`` for voice-note filenames."""
    ts = (dt or _utc_now()).astimezone(timezone.utc)
    return ts.strftime("%Y%m%dT%H%M%SZ")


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


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    """Write ``data`` atomically to ``target_path`` via ``.tmp -> fsync -> os.replace``."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target_path.parent,
            prefix=f".{target_path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(data)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target_path)
        _fsync_directory(target_path.parent)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _atomic_write_text(target_path: Path, text: str) -> None:
    """Write UTF-8 ``text`` atomically to ``target_path`` via ``.tmp -> fsync -> os.replace``."""
    _atomic_write_bytes(target_path, text.encode("utf-8"))


@contextmanager
def _exclusive_lock(lock_path: Path) -> Iterator[None]:
    """Acquire an exclusive POSIX ``fcntl.flock`` lock on ``lock_path``."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as lock_handle:
        if fcntl is not None:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


def _sanitize_component(value: str, field_name: str) -> str:
    """Sanitize a path component using :func:`sanitize_rater_id`."""
    try:
        return sanitize_rater_id(value)
    except ValueError as exc:
        raise VoiceNoteValidationError(f"Invalid {field_name}: {exc}") from exc


def _normalize_mime_type(mime_type: Optional[str]) -> str:
    """Return lowercase base MIME type without codec parameters."""
    raw = str(mime_type or "audio/wav").strip().lower()
    base = raw.split(";", 1)[0].strip()
    return base or "audio/wav"


def _is_path_within(candidate: Path, root: Path) -> bool:
    """Return ``True`` when resolved ``candidate`` resides under resolved ``root``."""
    resolved_candidate = candidate.resolve()
    resolved_root = root.resolve()
    try:
        resolved_candidate.relative_to(resolved_root)
        return True
    except ValueError:
        return False


class ValidatedAudioInfo(BaseModel):
    """Metadata extracted during audio payload validation."""

    model_config = ConfigDict(frozen=True)

    mime_type: str = Field(description="Normalized base audio MIME type.")
    extension: str = Field(description="Canonical file extension including leading dot.")
    sample_rate: int = Field(default=TARGET_SAMPLE_RATE, gt=0, description="Audio sample rate in Hz.")
    duration_sec: Optional[float] = Field(default=None, ge=0.0, description="Verified or reported duration in seconds.")
    size_bytes: int = Field(gt=0, description="Payload size in bytes.")
    sha256: str = Field(description="SHA-256 hex digest of the raw audio bytes.")


def validate_audio_payload(
    audio_bytes: bytes,
    *,
    mime_type: str = "audio/wav",
    duration_sec: Optional[float] = None,
    sample_rate: int = TARGET_SAMPLE_RATE,
    max_duration_sec: float = MAX_VOICE_NOTE_DURATION_SEC,
    max_bytes: int = MAX_VOICE_NOTE_BYTES,
) -> ValidatedAudioInfo:
    """Validate audio size, MIME type, container magic/WAV header, and duration cap.

    Enforces a hard 60-second duration limit and ~2.5 MB size limit, verifies
    RIFF/WAVE headers via Python's stdlib ``wave`` module for WAV payloads, and
    verifies container signatures for supported non-WAV fallback MIME types.

    Args:
        audio_bytes: Raw recorded audio bytes.
        mime_type: Reported MIME type (e.g., ``"audio/wav"``, ``"audio/webm;codecs=opus"``).
        duration_sec: Optional client-reported duration in seconds.
        sample_rate: Reported sample rate in Hz (overridden by WAV header when WAV).
        max_duration_sec: Maximum allowed recording duration in seconds.
        max_bytes: Maximum allowed payload size in bytes.

    Returns:
        :class:`ValidatedAudioInfo` describing the verified audio payload.

    Raises:
        VoiceNoteValidationError: If any validation check fails.
    """
    if not isinstance(audio_bytes, (bytes, bytearray)) or len(audio_bytes) == 0:
        raise VoiceNoteValidationError("Audio payload must be non-empty bytes.")

    raw = bytes(audio_bytes)
    size_bytes = len(raw)
    if size_bytes > max_bytes:
        raise VoiceNoteValidationError(f"Audio payload size ({size_bytes} bytes) exceeds maximum limit ({max_bytes} bytes).")

    base_mime = _normalize_mime_type(mime_type)
    if base_mime not in SUPPORTED_AUDIO_MIME_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_AUDIO_MIME_EXTENSIONS))
        raise VoiceNoteValidationError(f"Unsupported audio MIME type {mime_type!r}. Supported: {supported}.")

    if duration_sec is not None:
        if not isinstance(duration_sec, (int, float)) or duration_sec <= 0:
            raise VoiceNoteValidationError(f"Invalid audio duration_sec={duration_sec!r}; must be > 0.")
        if float(duration_sec) > max_duration_sec:
            raise VoiceNoteValidationError(f"Audio duration ({duration_sec:.2f}s) exceeds maximum limit ({max_duration_sec:.1f}s).")

    verified_sample_rate = max(1, int(sample_rate))
    verified_duration: Optional[float] = float(duration_sec) if duration_sec is not None else None

    if base_mime in ("audio/wav", "audio/x-wav", "audio/wave"):
        if size_bytes < 44 or raw[0:4] != b"RIFF" or raw[8:12] != b"WAVE":
            raise VoiceNoteValidationError("WAV audio payload is missing a valid RIFF/WAVE header.")
        try:
            with wave.open(io.BytesIO(raw), "rb") as wav_file:
                n_channels = wav_file.getnchannels()
                samp_width = wav_file.getsampwidth()
                frame_rate = wav_file.getframerate()
                n_frames = wav_file.getnframes()
        except (wave.Error, EOFError, OSError) as exc:
            raise VoiceNoteValidationError(f"Malformed WAV audio header: {exc}") from exc

        if n_channels < 1 or samp_width < 1 or frame_rate <= 0 or n_frames <= 0:
            raise VoiceNoteValidationError(
                f"WAV audio contains invalid parameters (channels={n_channels}, sampwidth={samp_width}, "
                f"framerate={frame_rate}, frames={n_frames})."
            )
        header_duration = n_frames / float(frame_rate)
        if header_duration > max_duration_sec:
            raise VoiceNoteValidationError(f"WAV duration ({header_duration:.2f}s) exceeds maximum limit ({max_duration_sec:.1f}s).")
        verified_sample_rate = frame_rate
        verified_duration = round(header_duration, 3)
    elif base_mime == "audio/webm":
        if not raw.startswith(b"\x1a\x45\xdf\xa3"):
            raise VoiceNoteValidationError("WebM audio payload is missing the EBML header signature.")
    elif base_mime == "audio/mp4":
        if len(raw) < 12 or raw[4:8] != b"ftyp":
            raise VoiceNoteValidationError("MP4 audio payload is missing the 'ftyp' box header.")
    elif base_mime == "audio/aac":
        is_adts = len(raw) >= 2 and raw[0] == 0xFF and (raw[1] & 0xF0) == 0xF0
        is_adif = raw.startswith(b"ADIF")
        if not (is_adts or is_adif):
            raise VoiceNoteValidationError("AAC audio payload is missing a valid ADTS or ADIF header.")
    elif base_mime == "audio/ogg":
        if not raw.startswith(b"OggS"):
            raise VoiceNoteValidationError("Ogg audio payload is missing the 'OggS' capture pattern.")

    return ValidatedAudioInfo(
        mime_type=base_mime,
        extension=SUPPORTED_AUDIO_MIME_EXTENSIONS[base_mime],
        sample_rate=verified_sample_rate,
        duration_sec=verified_duration,
        size_bytes=size_bytes,
        sha256=hashlib.sha256(raw).hexdigest(),
    )


class VoiceSlotContext(BaseModel):
    """Server-side routing context for the active QC or blind Sentinel slot."""

    model_config = ConfigDict(frozen=True)

    slot_token: str = Field(description="Opaque per-slot UUID/token exposed to the browser client.")
    is_sentinel: bool = Field(description="True when the active slot is a blind Sentinel calibration probe.")
    rater_id: str = Field(description="Raw or sanitized rater identifier.")
    qc_session_id: str = Field(description="Active QC session identifier.")
    pipeline: str = Field(description="Active QC pipeline identifier (e.g., fsqc, fmriprep).")
    qc_task: str = Field(description="Active QC task identifier (e.g., FS_surface_workflow).")
    participant_id: Optional[str] = Field(default=None, description="BIDS participant ID for real slots only.")
    session_id: Optional[str] = Field(default=None, description="BIDS session ID for real slots only.")
    sentinel_voice_policy: SentinelVoicePolicy = Field(
        default="segregate_telemetry",
        description="Routing policy for Sentinel voice notes ('segregate_telemetry' or 'discard_after_eval').",
    )

    @field_validator("slot_token", mode="before")
    @classmethod
    def _validate_slot_token(cls, value: object) -> str:
        """Ensure ``slot_token`` is a non-empty filesystem-safe identifier."""
        if not isinstance(value, str) or not value.strip():
            raise ValueError("slot_token must be a non-empty string.")
        return sanitize_rater_id(value)


class VoiceNoteRecord(BaseModel):
    """One JSONL row stored in ``<out_dir>/voice_notes/voice_manifest.jsonl`` for real QC scans."""

    schema_version: str = Field(default="1.0", description="Manifest schema version.")
    note_id: str = Field(default_factory=lambda: uuid.uuid4().hex, description="Unique voice-note record identifier.")
    slot_token: str = Field(description="Opaque slot token active when the note was recorded.")
    created_at: str = Field(default_factory=_utc_now_iso, description="UTC ISO-8601 creation timestamp.")
    rater_id: str = Field(description="Sanitized rater identifier.")
    qc_session_id: str = Field(description="QC session identifier.")
    pipeline: str = Field(description="QC pipeline identifier.")
    qc_task: str = Field(description="QC task identifier.")
    participant_id: str = Field(description="BIDS participant identifier.")
    session_id: str = Field(default="", description="BIDS session identifier (empty if single-session).")
    audio_path: str = Field(description="POSIX path to the audio file relative to output_dir (or absolute path).")
    mime_type: str = Field(default="audio/wav", description="Normalized audio MIME type.")
    sample_rate: int = Field(default=TARGET_SAMPLE_RATE, gt=0, description="Audio sample rate in Hz.")
    duration_sec: Optional[float] = Field(default=None, ge=0.0, description="Audio duration in seconds.")
    size_bytes: int = Field(ge=0, description="Audio file size in bytes.")
    sha256: str = Field(default="", description="SHA-256 hex digest of the stored audio bytes.")
    transcription_backend: str = Field(default="deferred", description="Backend ID used or scheduled for transcription.")
    status: Literal["pending", "transcribed", "failed"] = Field(
        default="pending",
        description="Transcription lifecycle status.",
    )
    transcript: Optional[str] = Field(default=None, description="Transcribed text once available.")
    language: Optional[str] = Field(default=None, description="Detected or configured language code.")
    confidence: Optional[float] = Field(default=None, description="Optional transcription confidence.")
    latency_ms: Optional[int] = Field(default=None, ge=0, description="Transcription latency in milliseconds.")
    transcribed_at: Optional[str] = Field(default=None, description="UTC ISO-8601 timestamp of transcription.")
    error: Optional[str] = Field(default=None, description="Error string if transcription failed.")
    backfilled: bool = Field(default=False, description="True after offline backfill has written transcript to TSV.")

    def resolve_audio_path(self, output_dir: Path | str) -> Path:
        """Resolve :attr:`audio_path` against ``output_dir`` when relative."""
        candidate = Path(self.audio_path)
        if candidate.is_absolute():
            return candidate
        return (Path(output_dir).expanduser().resolve() / candidate).resolve()


class VoiceNoteRouteResult(BaseModel):
    """Result returned by :class:`VoiceNoteRouter` after routing a voice recording."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    slot_token: str = Field(description="Opaque slot token for this recording.")
    is_sentinel: bool = Field(description="True when routed through the Sentinel stealth firewall.")
    policy_applied: Literal["real_archive", "segregate_telemetry", "discard_after_eval"] = Field(
        description="Concrete storage policy applied by the router.",
    )
    audio_path: Optional[Path] = Field(default=None, description="Absolute path written on disk, or None if discarded.")
    manifest_path: Optional[Path] = Field(
        default=None,
        description="Path to voice_manifest.jsonl for real slots; always None for Sentinel slots.",
    )
    record: Optional[VoiceNoteRecord] = Field(
        default=None,
        description="Manifest record appended for real slots; always None for Sentinel slots.",
    )
    status: VoiceNoteStatus = Field(description="Resulting voice-note status.")
    transcript: Optional[str] = Field(default=None, description="Immediate transcript text, if produced synchronously.")
    notes_addition: str = Field(
        default="",
        description="Text to merge into QCRecord.notes (empty by default for deferred notes).",
    )
    duration_sec: Optional[float] = Field(default=None, description="Audio duration in seconds.")
    size_bytes: int = Field(default=0, ge=0, description="Audio payload size in bytes.")
    backend: str = Field(default="deferred", description="Backend identifier applied.")
    error: Optional[str] = Field(default=None, description="Non-fatal transcription error message, if any.")


def merge_transcript_into_notes(existing_notes: Optional[str], transcript: str, *, separator: str = " | ") -> str:
    """Cleanly merge ``transcript`` into ``existing_notes`` without duplicating content.

    Sanitizes tabs and carriage returns so resulting notes never corrupt TSV exports.

    Args:
        existing_notes: Current notes value (may be ``None`` or empty).
        transcript: Newly transcribed text to append.
        separator: Joiner inserted between existing notes and new transcript.

    Returns:
        Normalized merged notes string.
    """
    clean_transcript = " ".join(str(transcript or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").split()).strip()
    clean_existing = str(existing_notes or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").strip()
    if not clean_transcript:
        return clean_existing
    if not clean_existing:
        return clean_transcript
    if clean_transcript in clean_existing:
        return clean_existing
    return f"{clean_existing}{separator}{clean_transcript}"


def make_real_target_key(participant_id: str, session_id: Optional[str], pipeline: str, qc_task: str) -> str:
    """Build a canonical lookup key for matching a real ``QCRecord``."""
    return "|".join(
        [
            str(participant_id or "").strip(),
            str(session_id or "").strip(),
            str(pipeline or "").strip(),
            str(qc_task or "").strip(),
        ]
    )


def patch_qc_record_notes(qc_records: list[Any], target_key: str, transcript: str) -> bool:
    """Patch ``notes`` on a historical real ``QCRecord`` (or dict) matching ``target_key``.

    Args:
        qc_records: Session list of ``QCRecord`` instances or plain dicts.
        target_key: Key built via :func:`make_real_target_key`.
        transcript: Transcript text to merge into the matching record's notes.

    Returns:
        ``True`` if at least one matching record was updated, else ``False``.
    """
    if not transcript or not transcript.strip():
        return False

    updated = False
    for record in qc_records:
        if isinstance(record, dict):
            key = make_real_target_key(
                record.get("participant_id", ""),
                record.get("session_id", ""),
                record.get("pipeline", ""),
                record.get("qc_task", ""),
            )
            if key == target_key:
                record["notes"] = merge_transcript_into_notes(record.get("notes"), transcript)
                updated = True
        else:
            key = make_real_target_key(
                getattr(record, "participant_id", ""),
                getattr(record, "session_id", ""),
                getattr(record, "pipeline", ""),
                getattr(record, "qc_task", ""),
            )
            if key == target_key:
                record.notes = merge_transcript_into_notes(getattr(record, "notes", ""), transcript)
                updated = True
    return updated


def read_voice_manifest(manifest_path: Path | str) -> list[VoiceNoteRecord]:
    """Read all valid :class:`VoiceNoteRecord` rows from a JSONL manifest file.

    Args:
        manifest_path: Path to ``voice_manifest.jsonl``.

    Returns:
        List of parsed :class:`VoiceNoteRecord` objects (empty if file is absent).
    """
    path = Path(manifest_path)
    if not path.exists():
        return []
    records: list[VoiceNoteRecord] = []
    with open(path, "r", encoding="utf-8") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                records.append(VoiceNoteRecord.model_validate_json(stripped))
            except Exception as exc:
                logger.warning("Skipping invalid voice manifest line %d in %s: %s", line_no, path, exc)
    return records


def write_voice_manifest_atomic(manifest_path: Path | str, records: list[VoiceNoteRecord]) -> Path:
    """Atomically rewrite ``voice_manifest.jsonl`` under an exclusive lock.

    Args:
        manifest_path: Target path for ``voice_manifest.jsonl``.
        records: Complete ordered list of :class:`VoiceNoteRecord` rows to persist.

    Returns:
        Resolved path to the written manifest file.
    """
    path = Path(manifest_path).expanduser().resolve()
    lock_path = path.parent / f".{path.name}.lock"
    serialized = "".join(f"{rec.model_dump_json()}\n" for rec in records)
    with _exclusive_lock(lock_path):
        _atomic_write_text(path, serialized)
    return path


def update_voice_manifest_record(
    manifest_path: Path | str,
    note_id: str,
    mutator: Callable[[VoiceNoteRecord], VoiceNoteRecord],
) -> bool:
    """Atomically update a single ``VoiceNoteRecord`` row in ``voice_manifest.jsonl``.

    Args:
        manifest_path: Path to ``voice_manifest.jsonl``.
        note_id: Unique ``note_id`` of the row to update.
        mutator: Callback returning the updated :class:`VoiceNoteRecord`.

    Returns:
        ``True`` if the target record was found and updated, else ``False``.
    """
    path = Path(manifest_path).expanduser().resolve()
    if not path.exists():
        return False
    lock_path = path.parent / f".{path.name}.lock"
    with _exclusive_lock(lock_path):
        records = read_voice_manifest(path)
        found = False
        updated_records: list[VoiceNoteRecord] = []
        for rec in records:
            if rec.note_id == note_id:
                updated_records.append(mutator(rec))
                found = True
            else:
                updated_records.append(rec)
        if found:
            serialized = "".join(f"{rec.model_dump_json()}\n" for rec in updated_records)
            _atomic_write_text(path, serialized)
        return found


class VoiceNoteRouter:
    """Validates and routes recorded voice notes with a strict Sentinel stealth firewall."""

    def __init__(
        self,
        out_dir: Path | str,
        *,
        default_backend: Optional[TranscriptionBackend] = None,
        insert_deferred_placeholder: bool = False,
        max_duration_sec: float = MAX_VOICE_NOTE_DURATION_SEC,
        max_bytes: int = MAX_VOICE_NOTE_BYTES,
    ) -> None:
        """Initialize the router rooted at ``out_dir``.

        Args:
            out_dir: Root QC Studio output directory.
            default_backend: Default :class:`TranscriptionBackend` (defaults to
                :class:`DeferredTranscriptionBackend`).
            insert_deferred_placeholder: Whether to emit ``[voice_note: ...]``
                machine tags into ``notes_addition`` for deferred recordings.
                Strictly ``False`` by default to keep ``QCRecord.notes`` clean.
            max_duration_sec: Hard duration cap in seconds (default ``60.0``).
            max_bytes: Hard payload size cap in bytes (default 2.5 MiB).
        """
        self._out_dir = Path(out_dir).expanduser().resolve()
        self._default_backend: TranscriptionBackend = default_backend if default_backend is not None else DeferredTranscriptionBackend()
        self._insert_deferred_placeholder = bool(insert_deferred_placeholder)
        self._max_duration_sec = float(max_duration_sec)
        self._max_bytes = int(max_bytes)

    @property
    def out_dir(self) -> Path:
        """Resolved QC Studio root output directory."""
        return self._out_dir

    @property
    def voice_notes_dir(self) -> Path:
        """Root directory for real-scan voice notes (``<out_dir>/voice_notes``)."""
        return self._out_dir / VOICE_NOTES_DIRNAME

    @property
    def manifest_path(self) -> Path:
        """Path to real-scan voice manifest (``<out_dir>/voice_notes/voice_manifest.jsonl``)."""
        return self.voice_notes_dir / VOICE_MANIFEST_FILENAME

    @property
    def sentinel_voice_dir(self) -> Path:
        """Root directory for segregated Sentinel voice audio."""
        return self._out_dir / SENTINEL_TELEMETRY_DIRNAME / VOICE_NOTES_DIRNAME

    def _build_real_audio_path(
        self,
        context: VoiceSlotContext,
        *,
        extension: str,
        recorded_at: Optional[datetime] = None,
    ) -> Path:
        """Construct a sanitized, collision-safe audio path for a real QC scan."""
        if not context.participant_id or not str(context.participant_id).strip():
            raise VoiceNoteValidationError("Real voice-note slot requires a non-empty participant_id.")

        safe_rater = _sanitize_component(context.rater_id, "rater_id")
        safe_pipeline = _sanitize_component(context.pipeline, "pipeline")
        safe_task = _sanitize_component(context.qc_task, "qc_task")
        safe_pid = _sanitize_component(context.participant_id, "participant_id")
        safe_sid = _sanitize_component(context.session_id, "session_id") if (context.session_id and context.session_id.strip()) else "noses"
        ts_slug = _utc_filename_timestamp(recorded_at)

        target_dir = self.voice_notes_dir / safe_rater / safe_pipeline / safe_task
        stem = f"{safe_pid}_{safe_sid}_{ts_slug}"
        candidate = (target_dir / f"{stem}{extension}").resolve()
        counter = 1
        while candidate.exists():
            candidate = (target_dir / f"{stem}_{counter}{extension}").resolve()
            counter += 1

        if not _is_path_within(candidate, self.voice_notes_dir):
            raise VoiceNoteValidationError("Resolved real voice-note path escapes voice_notes directory.")
        return candidate

    def _build_sentinel_audio_path(self, context: VoiceSlotContext, *, extension: str) -> Path:
        """Construct an opaque Sentinel audio path without leaking ``sentinel_id`` or ``participant_id``."""
        safe_rater = _sanitize_component(context.rater_id, "rater_id")
        safe_session = _sanitize_component(context.qc_session_id, "qc_session_id")
        safe_token = _sanitize_component(context.slot_token, "slot_token")

        target_dir = self.sentinel_voice_dir / safe_rater / safe_session
        candidate = (target_dir / f"{safe_token}{extension}").resolve()
        if not _is_path_within(candidate, self.sentinel_voice_dir):
            raise VoiceNoteValidationError("Resolved Sentinel voice-note path escapes sentinel_telemetry/voice_notes directory.")
        return candidate

    def _append_manifest_record(self, record: VoiceNoteRecord) -> Path:
        """Append one JSONL record to ``voice_manifest.jsonl`` under an exclusive lock."""
        manifest = self.manifest_path
        lock_path = manifest.parent / f".{manifest.name}.lock"
        line = f"{record.model_dump_json()}\n"
        with _exclusive_lock(lock_path):
            manifest.parent.mkdir(parents=True, exist_ok=True)
            with open(manifest, "a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        return manifest

    def route_audio(
        self,
        audio_bytes: bytes,
        *,
        context: VoiceSlotContext,
        mime_type: str = "audio/wav",
        duration_sec: Optional[float] = None,
        sample_rate: int = TARGET_SAMPLE_RATE,
        backend: Optional[TranscriptionBackend] = None,
        transcribe_now: bool = False,
        insert_deferred_placeholder: Optional[bool] = None,
        recorded_at: Optional[datetime] = None,
    ) -> VoiceNoteRouteResult:
        """Validate and route recorded audio bytes according to real vs. Sentinel context.

        Args:
            audio_bytes: Raw recorded audio bytes (typically 16 kHz mono WAV).
            context: Server-side :class:`VoiceSlotContext` for the active slot.
            mime_type: Audio MIME type (default ``"audio/wav"``).
            duration_sec: Optional client-reported duration in seconds.
            sample_rate: Reported sample rate in Hz.
            backend: Optional :class:`TranscriptionBackend` override.
            transcribe_now: If ``True`` and ``backend`` is non-deferred, run
                synchronous transcription immediately. If ``False`` (default),
                defer transcription or leave it to :class:`PendingTranscriptionManager`.
            insert_deferred_placeholder: Override whether deferred real notes
                emit a ``[voice_note: ...]`` string in ``notes_addition``.
            recorded_at: Optional UTC datetime override (primarily for tests).

        Returns:
            :class:`VoiceNoteRouteResult` detailing where (if anywhere) audio was
            stored and any immediate note addition.
        """
        validated = validate_audio_payload(
            audio_bytes,
            mime_type=mime_type,
            duration_sec=duration_sec,
            sample_rate=sample_rate,
            max_duration_sec=self._max_duration_sec,
            max_bytes=self._max_bytes,
        )
        active_backend = backend if backend is not None else self._default_backend
        is_deferred = active_backend.backend_id == "deferred" or isinstance(active_backend, DeferredTranscriptionBackend)
        emit_placeholder = self._insert_deferred_placeholder if insert_deferred_placeholder is None else bool(insert_deferred_placeholder)

        # ---- SENTINEL STEALTH FIREWALL --------------------------------------
        if context.is_sentinel:
            if context.sentinel_voice_policy == "discard_after_eval":
                transcript_text: Optional[str] = None
                status: VoiceNoteStatus = "discarded"
                err_msg: Optional[str] = None
                if transcribe_now and not is_deferred:
                    try:
                        with tempfile.TemporaryDirectory(prefix="qc_sentinel_ephemeral_") as tmp_dir:
                            ephemeral = Path(tmp_dir) / f"{context.slot_token}{validated.extension}"
                            ephemeral.write_bytes(audio_bytes)
                            res = active_backend.transcribe(ephemeral, sample_rate=validated.sample_rate)
                            transcript_text = res.text.strip() or None
                            status = "transcribed" if transcript_text else "discarded"
                    except Exception as exc:
                        err_msg = str(exc)
                        status = "failed"
                return VoiceNoteRouteResult(
                    slot_token=context.slot_token,
                    is_sentinel=True,
                    policy_applied="discard_after_eval",
                    audio_path=None,
                    manifest_path=None,
                    record=None,
                    status=status,
                    transcript=transcript_text,
                    notes_addition=transcript_text or "",
                    duration_sec=validated.duration_sec,
                    size_bytes=validated.size_bytes,
                    backend=active_backend.backend_id,
                    error=err_msg,
                )

            # Policy: segregate_telemetry (default for Sentinel slots)
            sentinel_path = self._build_sentinel_audio_path(context, extension=validated.extension)
            _atomic_write_bytes(sentinel_path, bytes(audio_bytes))

            transcript_text = None
            status = "pending"
            err_msg = None
            if transcribe_now and not is_deferred:
                try:
                    res = active_backend.transcribe(sentinel_path, sample_rate=validated.sample_rate)
                    transcript_text = res.text.strip() or None
                    status = "transcribed"
                except Exception as exc:
                    err_msg = str(exc)
                    status = "failed"

            return VoiceNoteRouteResult(
                slot_token=context.slot_token,
                is_sentinel=True,
                policy_applied="segregate_telemetry",
                audio_path=sentinel_path,
                manifest_path=None,
                record=None,
                status=status,
                transcript=transcript_text,
                notes_addition=transcript_text or "",
                duration_sec=validated.duration_sec,
                size_bytes=validated.size_bytes,
                backend=active_backend.backend_id,
                error=err_msg,
            )

        # ---- REAL QC SLOT ARCHIVAL ------------------------------------------
        real_path = self._build_real_audio_path(context, extension=validated.extension, recorded_at=recorded_at)
        _atomic_write_bytes(real_path, bytes(audio_bytes))
        rel_posix_path = real_path.relative_to(self._out_dir).as_posix()

        safe_rater = _sanitize_component(context.rater_id, "rater_id")
        rec_status: Literal["pending", "transcribed", "failed"] = "pending"
        transcript_text = None
        detected_lang: Optional[str] = None
        confidence: Optional[float] = None
        latency_ms: Optional[int] = None
        transcribed_at: Optional[str] = None
        err_msg = None

        if transcribe_now and not is_deferred:
            try:
                res = active_backend.transcribe(real_path, sample_rate=validated.sample_rate)
                transcript_text = res.text.strip()
                detected_lang = res.language
                confidence = res.confidence
                latency_ms = res.latency_ms
                transcribed_at = _utc_now_iso()
                rec_status = "transcribed"
            except Exception as exc:
                err_msg = str(exc)
                rec_status = "failed"

        record = VoiceNoteRecord(
            slot_token=context.slot_token,
            created_at=(recorded_at or _utc_now()).astimezone(timezone.utc).isoformat(),
            rater_id=safe_rater,
            qc_session_id=context.qc_session_id,
            pipeline=context.pipeline,
            qc_task=context.qc_task,
            participant_id=str(context.participant_id),
            session_id=str(context.session_id or ""),
            audio_path=rel_posix_path,
            mime_type=validated.mime_type,
            sample_rate=validated.sample_rate,
            duration_sec=validated.duration_sec,
            size_bytes=validated.size_bytes,
            sha256=validated.sha256,
            transcription_backend=active_backend.backend_id,
            status=rec_status,
            transcript=transcript_text,
            language=detected_lang,
            confidence=confidence,
            latency_ms=latency_ms,
            transcribed_at=transcribed_at,
            error=err_msg,
        )
        manifest_path = self._append_manifest_record(record)

        if rec_status == "transcribed" and transcript_text:
            notes_addition = transcript_text
        elif rec_status == "pending" and emit_placeholder:
            notes_addition = f"[voice_note: {rel_posix_path}]"
        else:
            notes_addition = ""

        return VoiceNoteRouteResult(
            slot_token=context.slot_token,
            is_sentinel=False,
            policy_applied="real_archive",
            audio_path=real_path,
            manifest_path=manifest_path,
            record=record,
            status=rec_status,
            transcript=transcript_text,
            notes_addition=notes_addition,
            duration_sec=validated.duration_sec,
            size_bytes=validated.size_bytes,
            backend=active_backend.backend_id,
            error=err_msg,
        )

    def route_base64_payload(
        self,
        payload: dict[str, Any],
        *,
        context: VoiceSlotContext,
        backend: Optional[TranscriptionBackend] = None,
        transcribe_now: bool = False,
        insert_deferred_placeholder: Optional[bool] = None,
    ) -> VoiceNoteRouteResult:
        """Decode a ``voice_note_blob`` trigger dict from JS and route via :meth:`route_audio`.

        Rejects stale payloads whose ``slot_token`` does not match ``context.slot_token``.

        Args:
            payload: Dictionary emitted by ``WALKIE_TALKIE_RECORDER_JS`` via
                ``setTriggerValue("voice_note_blob", ...)``.
            context: Active server-side :class:`VoiceSlotContext`.
            backend: Optional :class:`TranscriptionBackend` override.
            transcribe_now: Run synchronous transcription if ``True``.
            insert_deferred_placeholder: Override deferred placeholder tag behavior.

        Returns:
            :class:`VoiceNoteRouteResult`.

        Raises:
            VoiceNoteValidationError: If the payload is malformed, stale, or invalid base64.
        """
        if not isinstance(payload, dict):
            raise VoiceNoteValidationError("voice_note_blob payload must be a dictionary.")

        payload_slot = payload.get("slot_token")
        if payload_slot is not None and str(payload_slot).strip() and str(payload_slot).strip() != context.slot_token:
            raise VoiceNoteValidationError(
                f"Stale voice_note_blob payload rejected: payload slot_token={payload_slot!r} "
                f"does not match active context slot_token={context.slot_token!r}."
            )

        audio_b64 = payload.get("audio_b64")
        if not isinstance(audio_b64, str) or not audio_b64.strip():
            raise VoiceNoteValidationError("voice_note_blob payload is missing non-empty 'audio_b64'.")

        try:
            raw_bytes = base64.b64decode(audio_b64.strip(), validate=True)
        except Exception as exc:
            raise VoiceNoteValidationError(f"Invalid base64 audio payload: {exc}") from exc

        return self.route_audio(
            raw_bytes,
            context=context,
            mime_type=str(payload.get("mime_type") or "audio/wav"),
            duration_sec=payload.get("duration_sec"),
            sample_rate=int(payload.get("sample_rate") or TARGET_SAMPLE_RATE),
            backend=backend,
            transcribe_now=transcribe_now,
            insert_deferred_placeholder=insert_deferred_placeholder,
        )


class TranscriptionJob(BaseModel):
    """Tracked asynchronous transcription job guarded by ``slot_token``."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    job_id: str = Field(default_factory=lambda: uuid.uuid4().hex, description="Unique job identifier.")
    slot_token: str = Field(description="Opaque slot token active when the recording started.")
    is_sentinel: bool = Field(description="True if the originating slot was a blind Sentinel probe.")
    target_key: str = Field(description="Historical record key (real QCRecord key or Sentinel log key).")
    audio_path: Optional[Path] = Field(default=None, description="Path to audio file being transcribed.")
    backend_id: str = Field(description="Transcription backend identifier.")
    status: Literal["queued", "running", "completed", "failed", "cancelled"] = Field(default="queued")
    result: Optional[TranscriptionResult] = Field(default=None)
    error: Optional[str] = Field(default=None)
    routed_to: Optional[Literal["active_notes", "historical_real_record", "historical_sentinel_log", "dropped"]] = Field(
        default=None,
        description="Destination chosen by PendingTranscriptionManager.poll_completed.",
    )
    manifest_path: Optional[Path] = Field(default=None, description="Optional voice_manifest.jsonl path for real scans.")
    note_id: Optional[str] = Field(default=None, description="Optional manifest note_id for real scans.")


class _JobRuntime:
    """Internal synchronization wrapper for one background transcription job."""

    def __init__(
        self,
        job: TranscriptionJob,
        *,
        on_real_record_patch: Optional[Callable[[str, TranscriptionResult], None]] = None,
        on_sentinel_log_patch: Optional[Callable[[str, TranscriptionResult], None]] = None,
    ) -> None:
        self.job = job
        self.done_event = threading.Event()
        self.on_real_record_patch = on_real_record_patch
        self.on_sentinel_log_patch = on_sentinel_log_patch
        self.dispatched = False


class PendingTranscriptionManager:
    """Manages daemon-thread voice transcription with a ``slot_token`` staleness guard.

    Each submitted job tracks ``(slot_token, is_sentinel, target_key)``. When a
    job completes:
    - If ``current_slot_token == job.slot_token``, routes the transcript to
      ``on_active_notes_update`` (live UI update) and, for Sentinel jobs, NEVER
      invokes ``on_real_record_patch``.
    - If ``current_slot_token != job.slot_token`` (the rater navigated away
      while transcription was in flight), NEVER invokes ``on_active_notes_update``.
      Instead routes strictly to ``on_real_record_patch(job.target_key, result)``
      for real scans or ``on_sentinel_log_patch(job.target_key, result)`` for
      Sentinel probes.
    """

    def __init__(self, *, max_workers: int = 2) -> None:
        """Initialize the manager with bounded concurrent daemon worker threads.

        Args:
            max_workers: Maximum concurrent background transcription threads.
        """
        self._semaphore = threading.Semaphore(max(1, int(max_workers)))
        self._lock = threading.Lock()
        self._runtimes: dict[str, _JobRuntime] = {}
        self._completed_queue: list[str] = []

    @property
    def pending_count(self) -> int:
        """Return count of jobs not yet finished."""
        with self._lock:
            return sum(1 for rt in self._runtimes.values() if not rt.done_event.is_set())

    def get_job(self, job_id: str) -> Optional[TranscriptionJob]:
        """Return a snapshot of ``TranscriptionJob`` by ``job_id``, if known."""
        with self._lock:
            rt = self._runtimes.get(job_id)
            return rt.job.model_copy() if rt is not None else None

    def submit(
        self,
        *,
        slot_token: str,
        is_sentinel: bool,
        target_key: str,
        audio_path: Optional[Path],
        backend: TranscriptionBackend,
        sample_rate: int = TARGET_SAMPLE_RATE,
        audio_bytes: Optional[bytes] = None,
        audio_extension: str = ".wav",
        manifest_path: Optional[Path] = None,
        note_id: Optional[str] = None,
        on_real_record_patch: Optional[Callable[[str, TranscriptionResult], None]] = None,
        on_sentinel_log_patch: Optional[Callable[[str, TranscriptionResult], None]] = None,
    ) -> TranscriptionJob:
        """Submit a background transcription job bound to ``(slot_token, is_sentinel, target_key)``.

        Args:
            slot_token: Opaque token of the slot where the audio was recorded.
            is_sentinel: ``True`` if recorded on a blind Sentinel probe.
            target_key: Historical identifier for patching the originating real
                ``QCRecord`` or Sentinel telemetry log row.
            audio_path: Path to saved audio file on disk, or ``None`` if
                ``audio_bytes`` is provided for ephemeral in-memory transcription.
            backend: :class:`TranscriptionBackend` instance to run.
            sample_rate: Audio sample rate in Hz.
            audio_bytes: Optional raw audio bytes used when ``audio_path`` is
                ``None`` (e.g., Sentinel ``discard_after_eval`` policy).
            audio_extension: File extension for ephemeral temp file if
                ``audio_bytes`` is supplied.
            manifest_path: Optional real-scan ``voice_manifest.jsonl`` path to
                update atomically once transcription finishes (ignored when
                ``is_sentinel=True``).
            note_id: Optional ``VoiceNoteRecord.note_id`` paired with ``manifest_path``.
            on_real_record_patch: Optional job-specific historical real-record patcher.
            on_sentinel_log_patch: Optional job-specific historical Sentinel log updater.

        Returns:
            Initial :class:`TranscriptionJob` descriptor.
        """
        job = TranscriptionJob(
            slot_token=slot_token,
            is_sentinel=bool(is_sentinel),
            target_key=str(target_key),
            audio_path=Path(audio_path) if audio_path is not None else None,
            backend_id=backend.backend_id,
            manifest_path=None if is_sentinel else (Path(manifest_path) if manifest_path is not None else None),
            note_id=None if is_sentinel else note_id,
        )
        runtime = _JobRuntime(
            job,
            on_real_record_patch=None if is_sentinel else on_real_record_patch,
            on_sentinel_log_patch=on_sentinel_log_patch,
        )

        # Deferred backend completes synchronously as a no-op without spawning threads.
        if backend.backend_id == "deferred" or isinstance(backend, DeferredTranscriptionBackend):
            job.status = "completed"
            job.result = TranscriptionResult(text="", backend=backend.backend_id, latency_ms=0)
            job.routed_to = "dropped"
            runtime.dispatched = True
            runtime.done_event.set()
            with self._lock:
                self._runtimes[job.job_id] = runtime
            return job.model_copy()

        with self._lock:
            self._runtimes[job.job_id] = runtime

        def _worker() -> None:
            with self._semaphore:
                with self._lock:
                    runtime.job.status = "running"
                try:
                    if runtime.job.audio_path is not None:
                        res = backend.transcribe(runtime.job.audio_path, sample_rate=sample_rate)
                    elif audio_bytes is not None:
                        with tempfile.TemporaryDirectory(prefix="qc_voice_ephemeral_") as tmp_dir:
                            tmp_file = Path(tmp_dir) / f"{slot_token}{audio_extension}"
                            tmp_file.write_bytes(audio_bytes)
                            res = backend.transcribe(tmp_file, sample_rate=sample_rate)
                    else:
                        raise VoiceNoteValidationError("Either audio_path or audio_bytes must be provided to submit().")

                    with self._lock:
                        runtime.job.result = res
                        runtime.job.status = "completed"

                    if not runtime.job.is_sentinel and runtime.job.manifest_path and runtime.job.note_id:
                        self._sync_manifest_after_job(runtime.job.manifest_path, runtime.job.note_id, result=res, error=None)
                except Exception as exc:
                    logger.warning("Background voice transcription job %s failed: %s", runtime.job.job_id, exc)
                    with self._lock:
                        runtime.job.error = str(exc)
                        runtime.job.status = "failed"
                    if not runtime.job.is_sentinel and runtime.job.manifest_path and runtime.job.note_id:
                        self._sync_manifest_after_job(runtime.job.manifest_path, runtime.job.note_id, result=None, error=str(exc))
                finally:
                    with self._lock:
                        self._completed_queue.append(runtime.job.job_id)
                        runtime.done_event.set()

        thread = threading.Thread(target=_worker, name=f"qc_voice_stt_{job.job_id[:8]}", daemon=True)
        thread.start()
        return job.model_copy()

    @staticmethod
    def _sync_manifest_after_job(
        manifest_path: Path,
        note_id: str,
        *,
        result: Optional[TranscriptionResult],
        error: Optional[str],
    ) -> None:
        """Update the corresponding real-scan manifest row after async transcription finishes."""
        try:
            if result is not None:
                update_voice_manifest_record(
                    manifest_path,
                    note_id,
                    lambda rec: rec.model_copy(
                        update={
                            "status": "transcribed",
                            "transcript": result.text.strip(),
                            "language": result.language,
                            "confidence": result.confidence,
                            "latency_ms": result.latency_ms,
                            "transcription_backend": result.backend,
                            "transcribed_at": _utc_now_iso(),
                            "error": None,
                        }
                    ),
                )
            else:
                update_voice_manifest_record(
                    manifest_path,
                    note_id,
                    lambda rec: rec.model_copy(
                        update={
                            "status": "failed",
                            "error": error or "Transcription failed.",
                        }
                    ),
                )
        except Exception as exc:
            logger.warning("Failed to update voice manifest %s for note_id=%s: %s", manifest_path, note_id, exc)

    def wait_for_job(self, job_id: str, timeout: float = 5.0) -> bool:
        """Block until ``job_id`` finishes or ``timeout`` seconds elapse."""
        with self._lock:
            rt = self._runtimes.get(job_id)
        if rt is None:
            return False
        return rt.done_event.wait(timeout=timeout)

    def wait_all(self, timeout: float = 5.0) -> bool:
        """Block until all currently submitted jobs complete or ``timeout`` elapses."""
        with self._lock:
            events = [rt.done_event for rt in self._runtimes.values()]
        end_time = time.monotonic() + max(0.0, float(timeout))
        for ev in events:
            remaining = max(0.0, end_time - time.monotonic())
            if not ev.wait(timeout=remaining):
                return False
        return True

    def poll_completed(
        self,
        *,
        current_slot_token: str,
        on_active_notes_update: Optional[Callable[[str, TranscriptionResult], None]] = None,
        on_real_record_patch: Optional[Callable[[str, TranscriptionResult], None]] = None,
        on_sentinel_log_patch: Optional[Callable[[str, TranscriptionResult], None]] = None,
    ) -> list[TranscriptionJob]:
        """Drain completed jobs and dispatch transcripts while enforcing the ``slot_token`` staleness guard.

        Args:
            current_slot_token: Opaque ``slot_token`` of the page currently
                displayed to the rater.
            on_active_notes_update: Callback ``(target_key, result)`` invoked
                ONLY when ``job.slot_token == current_slot_token``.
            on_real_record_patch: Fallback historical real-``QCRecord`` patcher
                ``(target_key, result)`` invoked ONLY for non-Sentinel jobs when
                ``job.slot_token != current_slot_token``.
            on_sentinel_log_patch: Fallback historical Sentinel log updater
                ``(target_key, result)`` invoked ONLY for Sentinel jobs when
                ``job.slot_token != current_slot_token``.

        Returns:
            List of completed :class:`TranscriptionJob` snapshots processed in
            this poll cycle.
        """
        with self._lock:
            ready_ids = list(self._completed_queue)
            self._completed_queue.clear()
            ready_runtimes = [self._runtimes[jid] for jid in ready_ids if jid in self._runtimes and not self._runtimes[jid].dispatched]
            for rt in ready_runtimes:
                rt.dispatched = True

        processed: list[TranscriptionJob] = []
        for rt in ready_runtimes:
            job = rt.job
            result = job.result
            if job.status != "completed" or result is None or not result.text.strip():
                job.routed_to = "dropped"
                processed.append(job.model_copy())
                continue

            if job.slot_token == current_slot_token:
                # Active slot matches: update live active notes widget.
                if on_active_notes_update is not None:
                    on_active_notes_update(job.target_key, result)
                job.routed_to = "active_notes"
            else:
                # Staleness guard: NEVER touch active page notes!
                if job.is_sentinel:
                    sentinel_cb = rt.on_sentinel_log_patch or on_sentinel_log_patch
                    if sentinel_cb is not None:
                        sentinel_cb(job.target_key, result)
                    job.routed_to = "historical_sentinel_log"
                else:
                    real_cb = rt.on_real_record_patch or on_real_record_patch
                    if real_cb is not None:
                        real_cb(job.target_key, result)
                    job.routed_to = "historical_real_record"

            processed.append(job.model_copy())

        return processed


# Reusable, self-contained ESM JS helper for st.components.v2 (Cortex Range FPS & NeuroRunner).
# Zero external dependencies, zero ffmpeg, zero deprecated audio nodes:
# uses MediaRecorder.isTypeSupported + post-stop AudioContext.decodeAudioData() -> 16 kHz mono 16-bit RIFF WAV.
WALKIE_TALKIE_RECORDER_JS = """\
export const TARGET_SAMPLE_RATE = 16000;
export const DEFAULT_MAX_DURATION_SEC = 60;
export const DEFAULT_MIC_TIMEOUT_MS = 2500;
export const PREFERRED_MIME_TYPES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/mp4",
  "audio/aac",
];

export function checkMicrophoneSupport(win = globalThis.window, nav = globalThis.navigator) {
  if (!win || !win.isSecureContext) {
    return {
      supported: false,
      reason: "insecure_context",
      message:
        "Walkie-Talkie requires a secure context (https://, http://localhost, or an SSH tunnel such as ssh -L 8501:localhost:8501). Text notes remain available.",
    };
  }
  if (!nav || !nav.mediaDevices || typeof nav.mediaDevices.getUserMedia !== "function") {
    return {
      supported: false,
      reason: "unsupported_browser",
      message: "Microphone capture is unavailable in this browser. Text notes remain available.",
    };
  }
  return { supported: true, reason: null, message: "" };
}

export function selectSupportedMimeType(MediaRecorderCtor = globalThis.MediaRecorder) {
  if (!MediaRecorderCtor || typeof MediaRecorderCtor.isTypeSupported !== "function") {
    return "";
  }
  for (const mime of PREFERRED_MIME_TYPES) {
    try {
      if (MediaRecorderCtor.isTypeSupported(mime)) return mime;
    } catch (_err) {
      // Continue trying fallback container MIME types.
    }
  }
  return "";
}

export function resampleToMono16k(audioBuffer, targetSampleRate = TARGET_SAMPLE_RATE) {
  const numChannels = Math.max(1, audioBuffer.numberOfChannels || 1);
  const srcLength = audioBuffer.length || 0;
  const srcRate = audioBuffer.sampleRate || targetSampleRate;

  const mono = new Float32Array(srcLength);
  for (let ch = 0; ch < numChannels; ch += 1) {
    const channelData = audioBuffer.getChannelData(ch);
    for (let i = 0; i < srcLength; i += 1) {
      mono[i] += channelData[i] / numChannels;
    }
  }

  if (srcLength === 0 || srcRate === targetSampleRate) {
    return mono;
  }

  const ratio = srcRate / targetSampleRate;
  const outLength = Math.max(1, Math.round(srcLength / ratio));
  const out = new Float32Array(outLength);
  for (let i = 0; i < outLength; i += 1) {
    const pos = i * ratio;
    const idx0 = Math.min(srcLength - 1, Math.floor(pos));
    const idx1 = Math.min(srcLength - 1, idx0 + 1);
    const frac = pos - idx0;
    out[i] = mono[idx0] * (1 - frac) + mono[idx1] * frac;
  }
  return out;
}

export function encodeMonoPcm16Wav(samples, sampleRate = TARGET_SAMPLE_RATE) {
  const dataByteLength = samples.length * 2;
  const buffer = new ArrayBuffer(44 + dataByteLength);
  const view = new DataView(buffer);

  const writeAscii = (offset, str) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeAscii(0, "RIFF");
  view.setUint32(4, 36 + dataByteLength, true);
  writeAscii(8, "WAVE");
  writeAscii(12, "fmt ");
  view.setUint32(16, 16, true); // PCM fmt chunk size
  view.setUint16(20, 1, true); // AudioFormat = 1 (PCM)
  view.setUint16(22, 1, true); // NumChannels = 1 (mono)
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // ByteRate = SampleRate * 1 * 2
  view.setUint16(32, 2, true); // BlockAlign = 1 * 2
  view.setUint16(34, 16, true); // BitsPerSample = 16
  writeAscii(36, "data");
  view.setUint32(40, dataByteLength, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    const int16 = clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
    view.setInt16(offset, int16, true);
    offset += 2;
  }

  return new Uint8Array(buffer);
}

export function bytesToBase64(bytes) {
  if (typeof globalThis.btoa === "function") {
    const chunkSize = 0x8000;
    const parts = [];
    for (let i = 0; i < bytes.length; i += chunkSize) {
      const slice = bytes.subarray(i, i + chunkSize);
      parts.push(String.fromCharCode(...slice));
    }
    return globalThis.btoa(parts.join(""));
  }
  if (typeof globalThis.Buffer === "function") {
    return globalThis.Buffer.from(bytes).toString("base64");
  }
  throw new Error("Base64 encoder unavailable in this JavaScript runtime.");
}

export function createWalkieTalkieRecorder({
  maxDurationSec = DEFAULT_MAX_DURATION_SEC,
  targetSampleRate = TARGET_SAMPLE_RATE,
  micTimeoutMs = DEFAULT_MIC_TIMEOUT_MS,
  slotToken = "",
  setTriggerValue = null,
  onLevel = null,
  onComplete = null,
  onError = null,
} = {}) {
  const safeMaxDurationSec = Math.max(1, Math.min(DEFAULT_MAX_DURATION_SEC, Number(maxDurationSec) || DEFAULT_MAX_DURATION_SEC));
  const parsedMicTimeoutMs = Number(micTimeoutMs);
  const safeMicTimeoutMs = Number.isFinite(parsedMicTimeoutMs) && parsedMicTimeoutMs > 0 ? parsedMicTimeoutMs : DEFAULT_MIC_TIMEOUT_MS;
  let activeSlotToken = String(slotToken || "");
  let isRecording = false;
  let isStarting = false;
  let cancelled = false;
  let mediaRecorder = null;
  let mediaStream = null;
  let audioCtx = null;
  let analyser = null;
  let rafId = null;
  let stopTimer = null;
  let chunks = [];
  let startedAtMs = 0;

  function emitError(code, message, cause = null) {
    if (typeof onError === "function") {
      onError({ code, message, cause });
    }
  }

  function cleanupAudioGraph() {
    if (stopTimer !== null) {
      clearTimeout(stopTimer);
      stopTimer = null;
    }
    if (rafId !== null && typeof globalThis.cancelAnimationFrame === "function") {
      globalThis.cancelAnimationFrame(rafId);
      rafId = null;
    }
    if (mediaStream && typeof mediaStream.getTracks === "function") {
      for (const track of mediaStream.getTracks()) {
        try {
          track.stop();
        } catch (_err) {
          // Ignore track teardown errors.
        }
      }
    }
    mediaStream = null;
    analyser = null;
  }

  function closeAudioContext() {
    if (audioCtx && typeof audioCtx.close === "function") {
      try {
        audioCtx.close();
      } catch (_err) {
        // Ignore AudioContext close errors.
      }
    }
    audioCtx = null;
  }

  function startMeterLoop() {
    if (!analyser || typeof onLevel !== "function") return;
    const data = new Uint8Array(analyser.fftSize || 256);
    const tick = () => {
      if (!isRecording || !analyser) return;
      analyser.getByteTimeDomainData(data);
      let sumSquares = 0;
      let peak = 0;
      for (let i = 0; i < data.length; i += 1) {
        const centered = (data[i] - 128) / 128;
        sumSquares += centered * centered;
        const abs = Math.abs(centered);
        if (abs > peak) peak = abs;
      }
      const rms = Math.sqrt(sumSquares / Math.max(1, data.length));
      const elapsedSec = Math.max(0, (Date.now() - startedAtMs) / 1000);
      onLevel({ rms, peak, elapsedSec });
      if (typeof globalThis.requestAnimationFrame === "function") {
        rafId = globalThis.requestAnimationFrame(tick);
      }
    };
    tick();
  }

  async function start(overrideSlotToken) {
    if (isRecording || isStarting) return false;
    const support = checkMicrophoneSupport();
    if (!support.supported) {
      emitError(support.reason, support.message);
      return false;
    }

    const capturedSlotToken = overrideSlotToken !== undefined ? String(overrideSlotToken || "") : activeSlotToken;
    isStarting = true;
    cancelled = false;
    chunks = [];

    let micTimedOut = false;
    let micTimeoutTimer = null;
    try {
      const gumPromise = Promise.resolve().then(() =>
        globalThis.navigator.mediaDevices.getUserMedia({
          audio: {
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        })
      );
      gumPromise.then(
        (lateStream) => {
          if ((micTimedOut || cancelled) && lateStream && typeof lateStream.getTracks === "function") {
            for (const track of lateStream.getTracks()) {
              try {
                track.stop();
              } catch (_err) {
                // Ignore late track teardown errors.
              }
            }
          }
        },
        () => {}
      );
      const timeoutPromise = new Promise((_resolve, reject) => {
        micTimeoutTimer = setTimeout(() => {
          micTimedOut = true;
          const timeoutErr = new Error("Microphone permission request timed out.");
          timeoutErr.name = "TimeoutError";
          reject(timeoutErr);
        }, safeMicTimeoutMs);
      });
      mediaStream = await Promise.race([gumPromise, timeoutPromise]);
    } catch (err) {
      isStarting = false;
      if (micTimedOut) {
        emitError("mic_timeout", "Mic unavailable — use Voice Note box", err);
      } else {
        emitError("permission_denied", "Microphone access was denied or unavailable. Text notes remain available.", err);
      }
      return false;
    } finally {
      if (micTimeoutTimer !== null) {
        clearTimeout(micTimeoutTimer);
        micTimeoutTimer = null;
      }
    }

    if (cancelled) {
      isStarting = false;
      cleanupAudioGraph();
      return false;
    }

    const AudioCtxCtor = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!AudioCtxCtor) {
      isStarting = false;
      cleanupAudioGraph();
      emitError("unsupported_audio_context", "Web Audio API AudioContext is unavailable in this browser.");
      return false;
    }

    try {
      audioCtx = new AudioCtxCtor();
      if (typeof audioCtx.createMediaStreamSource === "function" && typeof audioCtx.createAnalyser === "function") {
        const source = audioCtx.createMediaStreamSource(mediaStream);
        analyser = audioCtx.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
      }
    } catch (err) {
      isStarting = false;
      cleanupAudioGraph();
      closeAudioContext();
      emitError("audio_context_error", "Could not initialize audio capture graph.", err);
      return false;
    }

    const MediaRecorderCtor = globalThis.MediaRecorder;
    if (!MediaRecorderCtor) {
      isStarting = false;
      cleanupAudioGraph();
      closeAudioContext();
      emitError("unsupported_media_recorder", "MediaRecorder is unavailable in this browser.");
      return false;
    }

    const mimeType = selectSupportedMimeType(MediaRecorderCtor);
    try {
      mediaRecorder = mimeType ? new MediaRecorderCtor(mediaStream, { mimeType }) : new MediaRecorderCtor(mediaStream);
    } catch (err) {
      isStarting = false;
      cleanupAudioGraph();
      closeAudioContext();
      emitError("recorder_init_failed", "Could not initialize MediaRecorder.", err);
      return false;
    }

    mediaRecorder.ondataavailable = (ev) => {
      if (ev && ev.data && ev.data.size > 0) {
        chunks.push(ev.data);
      }
    };

    mediaRecorder.onerror = (ev) => {
      isRecording = false;
      cleanupAudioGraph();
      closeAudioContext();
      emitError("recorder_error", "Voice recording encountered an error.", ev?.error || ev);
    };

    mediaRecorder.onstop = async () => {
      isRecording = false;
      cleanupAudioGraph();
      if (cancelled) {
        chunks = [];
        closeAudioContext();
        return;
      }

      try {
        const blobType = mimeType || (chunks[0] && chunks[0].type) || "audio/webm";
        const recordedBlob = new Blob(chunks, { type: blobType });
        chunks = [];
        const rawBuffer = await recordedBlob.arrayBuffer();
        const decoded = await audioCtx.decodeAudioData(rawBuffer.slice(0));
        const mono16k = resampleToMono16k(decoded, targetSampleRate);
        const maxSamples = Math.floor(safeMaxDurationSec * targetSampleRate);
        const trimmed = mono16k.length > maxSamples ? mono16k.subarray(0, maxSamples) : mono16k;
        const wavBytes = encodeMonoPcm16Wav(trimmed, targetSampleRate);
        const audioB64 = bytesToBase64(wavBytes);
        const durationSec = Number((trimmed.length / targetSampleRate).toFixed(3));

        const payload = {
          slot_token: capturedSlotToken,
          audio_b64: audioB64,
          mime_type: "audio/wav",
          sample_rate: targetSampleRate,
          duration_sec: durationSec,
          size_bytes: wavBytes.byteLength,
          recorded_at_ms: Date.now(),
        };

        if (typeof onComplete === "function") {
          onComplete(payload);
        }
        if (typeof setTriggerValue === "function") {
          setTriggerValue("voice_note_blob", payload);
        }
      } catch (err) {
        emitError("encode_failed", "Failed to decode and encode 16 kHz WAV voice note.", err);
      } finally {
        closeAudioContext();
      }
    };

    startedAtMs = Date.now();
    isStarting = false;
    isRecording = true;
    mediaRecorder.start();
    startMeterLoop();
    stopTimer = setTimeout(() => {
      stop();
    }, safeMaxDurationSec * 1000);
    return true;
  }

  function stop() {
    if (!isRecording || !mediaRecorder) return false;
    if (stopTimer !== null) {
      clearTimeout(stopTimer);
      stopTimer = null;
    }
    if (mediaRecorder.state !== "inactive") {
      mediaRecorder.stop();
    }
    return true;
  }

  function cancel() {
    cancelled = true;
    if (isRecording && mediaRecorder && mediaRecorder.state !== "inactive") {
      mediaRecorder.stop();
    } else {
      isRecording = false;
      chunks = [];
      cleanupAudioGraph();
      closeAudioContext();
    }
  }

  return {
    start,
    stop,
    cancel,
    destroy: cancel,
    isSupported: () => checkMicrophoneSupport(),
    isRecording: () => isRecording,
    setSlotToken: (nextToken) => {
      activeSlotToken = String(nextToken || "");
    },
  };
}

export default createWalkieTalkieRecorder;
"""


def _import_streamlit(st_module: Any | None = None) -> Any | None:
    """Safely return an explicit or imported ``streamlit`` module."""
    if st_module is not None:
        return st_module
    try:
        import streamlit as st
    except Exception:
        return None
    return st


def _extract_uploaded_audio_bytes(uploaded: Any) -> Optional[bytes]:
    """Safely extract raw bytes from a Streamlit ``UploadedFile`` or test stub."""
    if uploaded is None:
        return None
    if isinstance(uploaded, (bytes, bytearray)):
        return bytes(uploaded)

    getvalue = getattr(uploaded, "getvalue", None)
    if callable(getvalue):
        try:
            raw = getvalue()
            if isinstance(raw, (bytes, bytearray)):
                return bytes(raw)
        except Exception:
            pass

    read_fn = getattr(uploaded, "read", None)
    if callable(read_fn):
        try:
            raw = read_fn()
            if isinstance(raw, (bytes, bytearray)):
                return bytes(raw)
        except Exception:
            pass

    return None


def _resolve_processed_digest_store(st_module: Any, explicit_store: Optional[set[str]]) -> Optional[set[str]]:
    """Resolve a set used to deduplicate identical ``st.audio_input`` payloads across reruns."""
    if explicit_store is not None:
        return explicit_store
    session_state = getattr(st_module, "session_state", None)
    if session_state is None:
        return None
    try:
        existing = session_state.get(_PROCESSED_VOICE_DIGESTS_STATE_KEY)
        if isinstance(existing, set):
            return existing
        if isinstance(session_state, dict):
            store: set[str] = set()
            session_state[_PROCESSED_VOICE_DIGESTS_STATE_KEY] = store
            return store
        if hasattr(session_state, "__setitem__"):
            store = set()
            session_state[_PROCESSED_VOICE_DIGESTS_STATE_KEY] = store
            # Verify persistence (bare MagicMock may not retain values cleanly).
            if session_state.get(_PROCESSED_VOICE_DIGESTS_STATE_KEY) is store:
                return store
    except Exception:
        return None
    return None


def render_core_voice_note_input(
    *,
    context: VoiceSlotContext,
    router: VoiceNoteRouter,
    backend: Optional[TranscriptionBackend] = None,
    label: str = "🎙️ Voice note (16 kHz WAV)",
    key: Optional[str] = None,
    help_text: Optional[str] = None,
    disabled: bool = False,
    transcribe_now: bool = False,
    insert_deferred_placeholder: Optional[bool] = None,
    processed_digests: Optional[set[str]] = None,
    st_module: Any | None = None,
) -> Optional[VoiceNoteRouteResult]:
    """Mock-safe wrapper around ``st.audio_input(..., sample_rate=16000)`` fed into :class:`VoiceNoteRouter`.

    Designed for Core QC fallback (when gamification is off or in non-FPS modes).
    Handles missing ``st.audio_input`` attributes and ``MagicMock`` test doubles
    cleanly without raising.

    Args:
        context: Active server-side :class:`VoiceSlotContext`.
        router: Configured :class:`VoiceNoteRouter` instance.
        backend: Optional :class:`TranscriptionBackend` override.
        label: Widget label passed to ``st.audio_input``.
        key: Optional Streamlit widget key (defaults to ``qc_voice_note_<slot_token>``).
        help_text: Optional tooltip help text.
        disabled: Disable the audio input widget when ``True``.
        transcribe_now: Run synchronous transcription immediately if non-deferred.
        insert_deferred_placeholder: Override deferred placeholder tag behavior.
        processed_digests: Optional set for deduplicating identical reruns.
        st_module: Optional Streamlit module override for dependency injection in tests.

    Returns:
        :class:`VoiceNoteRouteResult` if a new valid audio clip was captured and
        routed, else ``None``.
    """
    st_mod = _import_streamlit(st_module)
    if st_mod is None:
        return None
    audio_input_fn = getattr(st_mod, "audio_input", None)
    if not callable(audio_input_fn):
        return None

    widget_key = key or f"qc_voice_note_{context.slot_token}"
    try:
        uploaded = audio_input_fn(
            label,
            sample_rate=TARGET_SAMPLE_RATE,
            key=widget_key,
            help=help_text,
            disabled=disabled,
        )
    except TypeError:
        try:
            uploaded = audio_input_fn(label, key=widget_key)
        except Exception:
            return None
    except Exception:
        return None

    raw_bytes = _extract_uploaded_audio_bytes(uploaded)
    if not raw_bytes:
        return None

    digest_key = f"{context.slot_token}:{hashlib.sha256(raw_bytes).hexdigest()}"
    digest_store = _resolve_processed_digest_store(st_mod, processed_digests)
    if digest_store is not None and digest_key in digest_store:
        return None

    raw_mime = getattr(uploaded, "type", None)
    mime_type = raw_mime if isinstance(raw_mime, str) and raw_mime.strip() else "audio/wav"

    result = router.route_audio(
        raw_bytes,
        context=context,
        mime_type=mime_type,
        sample_rate=TARGET_SAMPLE_RATE,
        backend=backend,
        transcribe_now=transcribe_now,
        insert_deferred_placeholder=insert_deferred_placeholder,
    )
    if digest_store is not None:
        digest_store.add(digest_key)
    return result


__all__ = [
    "MAX_VOICE_NOTE_BYTES",
    "MAX_VOICE_NOTE_DURATION_SEC",
    "PendingTranscriptionManager",
    "SENTINEL_TELEMETRY_DIRNAME",
    "SUPPORTED_AUDIO_MIME_EXTENSIONS",
    "SentinelVoicePolicy",
    "TARGET_SAMPLE_RATE",
    "TranscriptionJob",
    "VOICE_MANIFEST_FILENAME",
    "VOICE_NOTES_DIRNAME",
    "ValidatedAudioInfo",
    "VoiceNoteRecord",
    "VoiceNoteRouteResult",
    "VoiceNoteRouter",
    "VoiceNoteStatus",
    "VoiceNoteValidationError",
    "VoiceSlotContext",
    "WALKIE_TALKIE_RECORDER_JS",
    "make_real_target_key",
    "merge_transcript_into_notes",
    "patch_qc_record_notes",
    "read_voice_manifest",
    "render_core_voice_note_input",
    "update_voice_manifest_record",
    "validate_audio_payload",
    "write_voice_manifest_atomic",
]
