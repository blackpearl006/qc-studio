"""Unit, firewall, concurrency, JS runtime, and CLI tests for Walkie-Talkie voice notes."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import logging
import math
import shutil
import struct
import subprocess
import sys
import threading
import wave
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from gamification.transcription import (
    DeferredTranscriptionBackend,
    FasterWhisperTranscriptionBackend,
    OpenAICompatibleAPIBackend,
    TranscriptionBackend,
    TranscriptionError,
    TranscriptionResult,
    create_transcription_backend,
    is_localhost_url,
)
from gamification.voice_notes import (
    MAX_VOICE_NOTE_BYTES,
    TARGET_SAMPLE_RATE,
    WALKIE_TALKIE_RECORDER_JS,
    PendingTranscriptionManager,
    VoiceNoteRouter,
    VoiceNoteValidationError,
    VoiceSlotContext,
    make_real_target_key,
    merge_transcript_into_notes,
    patch_qc_record_notes,
    read_voice_manifest,
    render_core_voice_note_input,
    validate_audio_payload,
)
from models.qc_models import QCRecord
from utils.export import save_qc_results_to_csv

pytestmark = pytest.mark.unit

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_BATCH_SCRIPT_PATH = _REPO_ROOT / "scripts" / "transcribe_voice_notes.py"


def _make_wav_bytes(
    *,
    duration_sec: float = 0.5,
    sample_rate: int = TARGET_SAMPLE_RATE,
    channels: int = 1,
    freq_hz: float = 440.0,
) -> bytes:
    """Generate a valid in-memory PCM-16 RIFF/WAVE audio clip."""
    num_frames = max(1, int(round(duration_sec * sample_rate)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_frames):
            val = int(16000 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
            for _ in range(channels):
                frames.extend(struct.pack("<h", val))
        wav.writeframes(bytes(frames))
    return buf.getvalue()


def _load_batch_script_module():
    """Import ``scripts/transcribe_voice_notes.py`` directly by file path."""
    spec = importlib.util.spec_from_file_location("transcribe_voice_notes_script", _BATCH_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _GatedFakeBackend:
    """Deterministic fake backend that blocks until ``release_event`` is set."""

    backend_id = "fake_stt"

    def __init__(
        self,
        transcript: str,
        *,
        release_event: threading.Event | None = None,
        started_event: threading.Event | None = None,
        error: Exception | None = None,
    ) -> None:
        self.transcript = transcript
        self.release_event = release_event
        self.started_event = started_event
        self.error = error
        self.calls: list[Path] = []

    def is_available(self) -> bool:
        return True

    def transcribe(self, audio_path: Path, *, sample_rate: int = 16000) -> TranscriptionResult:
        _ = sample_rate
        self.calls.append(Path(audio_path))
        if self.started_event is not None:
            self.started_event.set()
        if self.release_event is not None:
            self.release_event.wait(timeout=5.0)
        if self.error is not None:
            raise self.error
        return TranscriptionResult(
            text=self.transcript,
            language="en",
            confidence=0.96,
            backend=self.backend_id,
            latency_ms=42,
        )


class TestTranscriptionBackends:
    """Tests for deferred, faster_whisper, OpenAI-compatible API backends, and factory."""

    def test_deferred_backend_protocol_and_zero_latency(self, tmp_path: Path):
        backend = create_transcription_backend("deferred")
        assert isinstance(backend, DeferredTranscriptionBackend)
        assert isinstance(backend, TranscriptionBackend)
        assert backend.backend_id == "deferred"
        assert backend.is_available() is True

        dummy_wav = tmp_path / "note.wav"
        dummy_wav.write_bytes(_make_wav_bytes(duration_sec=0.1))
        res = backend.transcribe(dummy_wav)
        assert res == TranscriptionResult(text="", language=None, confidence=None, backend="deferred", latency_ms=0)

    def test_factory_rejects_unknown_backend(self):
        with pytest.raises(ValueError, match="Unknown transcription backend"):
            create_transcription_backend("nonexistent_engine")

    def test_faster_whisper_unavailable_when_package_missing(self, monkeypatch, tmp_path: Path):
        monkeypatch.setitem(sys.modules, "faster_whisper", None)
        backend = create_transcription_backend("faster_whisper", model_size="tiny")
        assert isinstance(backend, FasterWhisperTranscriptionBackend)
        assert backend.is_available() is False

        wav_path = tmp_path / "sample.wav"
        wav_path.write_bytes(_make_wav_bytes(duration_sec=0.2))
        with pytest.raises(TranscriptionError, match="faster_whisper is not installed"):
            backend.transcribe(wav_path)

    def test_faster_whisper_mocked_transcribe_and_model_caching(self, monkeypatch, tmp_path: Path):
        fake_model = MagicMock()
        fake_model.transcribe.return_value = (
            [SimpleNamespace(text=" Severe ringing "), SimpleNamespace(text="in frontal pole.")],
            SimpleNamespace(language="en", language_probability=0.98),
        )
        fake_ctor = MagicMock(return_value=fake_model)
        monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=fake_ctor))

        backend = FasterWhisperTranscriptionBackend(model_size="small", device="cpu", compute_type="int8")
        assert backend.is_available() is True

        wav_path = tmp_path / "clip.wav"
        wav_path.write_bytes(_make_wav_bytes(duration_sec=0.2))
        res1 = backend.transcribe(wav_path)
        res2 = backend.transcribe(wav_path)

        assert res1.text == "Severe ringing in frontal pole."
        assert res1.language == "en"
        assert res1.confidence == pytest.approx(0.98)
        assert res1.backend == "faster_whisper"
        assert res1.latency_ms >= 0
        assert res2.text == res1.text
        fake_ctor.assert_called_once_with("small", device="cpu", compute_type="int8")

    def test_faster_whisper_missing_audio_raises_file_not_found(self, tmp_path: Path):
        backend = FasterWhisperTranscriptionBackend()
        with pytest.raises(FileNotFoundError):
            backend.transcribe(tmp_path / "does_not_exist.wav")

    @pytest.mark.parametrize(
        "url, expected",
        [
            ("http://localhost:8000/v1/audio/transcriptions", True),
            ("https://127.0.0.1:9000/v1/audio/transcriptions", True),
            ("http://[::1]:8000/v1/audio/transcriptions", True),
            ("https://api.openai.com/v1/audio/transcriptions", False),
            ("http://192.168.1.50:8000/v1/audio/transcriptions", False),
            ("", False),
            ("ftp://localhost/file", False),
        ],
    )
    def test_is_localhost_url(self, url: str, expected: bool):
        assert is_localhost_url(url) is expected

    def test_openai_api_backend_localhost_no_phi_warning_and_env_config(self, monkeypatch, tmp_path: Path, caplog):
        monkeypatch.setenv("WHISPER_API_URL", "http://localhost:8080/v1/audio/transcriptions")
        monkeypatch.setenv("WHISPER_API_KEY", "local-secret-key")
        monkeypatch.setenv("WHISPER_MODEL", "whisper-large-v3")

        backend = create_transcription_backend("api")
        assert isinstance(backend, OpenAICompatibleAPIBackend)
        assert backend.is_available() is True
        assert backend.is_localhost is True
        assert backend.phi_warning_message is None

        wav_path = tmp_path / "local.wav"
        wav_path.write_bytes(_make_wav_bytes(duration_sec=0.2))

        fake_resp = MagicMock()
        fake_resp.headers = {"content-type": "application/json"}
        fake_resp.json.return_value = {"text": "Mild occipital motion.", "language": "en", "confidence": 0.91}
        fake_resp.raise_for_status.return_value = None

        with caplog.at_level(logging.WARNING):
            with patch("requests.post", return_value=fake_resp) as mock_post:
                res = backend.transcribe(wav_path)

        assert res.text == "Mild occipital motion."
        assert res.language == "en"
        assert res.confidence == pytest.approx(0.91)
        assert res.backend == "api"
        assert not any("PHI NOTICE" in rec.message for rec in caplog.records)
        call_kwargs = mock_post.call_args.kwargs
        assert call_kwargs["headers"] == {"Authorization": "Bearer local-secret-key"}
        assert call_kwargs["data"]["model"] == "whisper-large-v3"

    def test_openai_api_backend_non_localhost_emits_phi_warning_and_handles_plain_text(self, tmp_path: Path, caplog):
        backend = OpenAICompatibleAPIBackend(
            api_url="https://api.openai.com/v1/audio/transcriptions",
            api_key="sk-test",
            model="whisper-1",
            response_format="text",
        )
        assert backend.is_available() is True
        assert backend.is_localhost is False
        assert backend.phi_warning_message is not None and "PHI NOTICE" in backend.phi_warning_message

        wav_path = tmp_path / "remote.wav"
        wav_path.write_bytes(_make_wav_bytes(duration_sec=0.2))

        fake_resp = MagicMock()
        fake_resp.headers = {"content-type": "text/plain"}
        fake_resp.json.side_effect = ValueError("not json")
        fake_resp.text = "  Borderline pial surface underestimate. \n"
        fake_resp.raise_for_status.return_value = None

        with caplog.at_level(logging.WARNING):
            with pytest.warns(UserWarning, match="PHI NOTICE"):
                with patch("requests.post", return_value=fake_resp):
                    res = backend.transcribe(wav_path)

        assert res.text == "Borderline pial surface underestimate."
        assert any("PHI NOTICE" in rec.message for rec in caplog.records)

    def test_openai_api_backend_wraps_http_and_html_errors(self, tmp_path: Path):
        backend = OpenAICompatibleAPIBackend(api_url="http://127.0.0.1:8000/v1/audio/transcriptions")
        wav_path = tmp_path / "err.wav"
        wav_path.write_bytes(_make_wav_bytes(duration_sec=0.1))

        with patch("requests.post", side_effect=requests.ConnectionError("refused")):
            with pytest.raises(TranscriptionError, match="failed"):
                backend.transcribe(wav_path)

        html_resp = MagicMock()
        html_resp.headers = {"content-type": "text/html; charset=utf-8"}
        html_resp.json.side_effect = ValueError("html")
        html_resp.text = "<html><body>502 Bad Gateway</body></html>"
        html_resp.raise_for_status.return_value = None
        with patch("requests.post", return_value=html_resp):
            with pytest.raises(TranscriptionError, match="HTML document"):
                backend.transcribe(wav_path)


class TestAudioValidation:
    """Verify WAV header, size, duration, MIME, and path-sanitization guards."""

    def test_valid_wav_extracts_header_metadata(self):
        wav_bytes = _make_wav_bytes(duration_sec=1.0, sample_rate=16000)
        info = validate_audio_payload(wav_bytes, mime_type="audio/wav")
        assert info.mime_type == "audio/wav"
        assert info.extension == ".wav"
        assert info.sample_rate == 16000
        assert info.duration_sec == pytest.approx(1.0, abs=0.01)
        assert info.size_bytes == len(wav_bytes)
        assert len(info.sha256) == 64

    def test_rejects_empty_oversize_overduration_and_corrupt_payloads(self):
        with pytest.raises(VoiceNoteValidationError, match="non-empty"):
            validate_audio_payload(b"")

        oversize = b"RIFF" + b"\x00" * (MAX_VOICE_NOTE_BYTES + 10)
        with pytest.raises(VoiceNoteValidationError, match="exceeds maximum limit"):
            validate_audio_payload(oversize)

        # 61 seconds at 8 kHz mono is ~976 KB (< 2.5 MB) but MUST fail the 60 s duration cap.
        too_long_wav = _make_wav_bytes(duration_sec=61.0, sample_rate=8000)
        assert len(too_long_wav) < MAX_VOICE_NOTE_BYTES
        with pytest.raises(VoiceNoteValidationError, match="duration"):
            validate_audio_payload(too_long_wav)

        with pytest.raises(VoiceNoteValidationError, match="RIFF/WAVE"):
            validate_audio_payload(b"not-a-wav-at-all" * 10, mime_type="audio/wav")

        with pytest.raises(VoiceNoteValidationError, match="Unsupported audio MIME"):
            validate_audio_payload(b"hello world", mime_type="text/plain")

    def test_supported_non_wav_containers_validated_by_magic_bytes(self):
        webm_info = validate_audio_payload(b"\x1a\x45\xdf\xa3" + b"\x00" * 32, mime_type="audio/webm;codecs=opus", duration_sec=3.5)
        assert webm_info.mime_type == "audio/webm"
        assert webm_info.extension == ".webm"

        mp4_info = validate_audio_payload(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 32, mime_type="audio/mp4", duration_sec=2.0)
        assert mp4_info.extension == ".m4a"

        with pytest.raises(VoiceNoteValidationError, match="EBML"):
            validate_audio_payload(b"BADHEADER" * 4, mime_type="audio/webm")

    def test_rejects_path_traversal_components(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.2)

        with pytest.raises(ValueError):
            VoiceSlotContext(
                slot_token="../escape",
                is_sentinel=False,
                rater_id="alice",
                qc_session_id="sess1",
                pipeline="fsqc",
                qc_task="FS_surface_workflow",
                participant_id="sub-01",
                session_id="ses-01",
            )

        bad_rater_ctx = VoiceSlotContext(
            slot_token="slot-ok",
            is_sentinel=False,
            rater_id="../evil",
            qc_session_id="sess1",
            pipeline="fsqc",
            qc_task="FS_surface_workflow",
            participant_id="sub-01",
            session_id="ses-01",
        )
        with pytest.raises(VoiceNoteValidationError, match="Invalid rater_id"):
            router.route_audio(wav_bytes, context=bad_rater_ctx)


class TestVoiceNoteRouterRealSlot:
    """Tests for real-scan atomic WAV archival, manifest logging, and zero note pollution."""

    def test_real_slot_atomic_save_manifest_and_zero_placeholder_pollution(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.5)
        fixed_dt = datetime(2026, 5, 14, 15, 30, 45, tzinfo=timezone.utc)
        ctx = VoiceSlotContext(
            slot_token="slot-real-01",
            is_sentinel=False,
            rater_id="Alice Smith",
            qc_session_id="qc_sess_01",
            pipeline="fsqc",
            qc_task="FS_surface_workflow",
            participant_id="sub-CMH0001",
            session_id="ses-01",
        )

        res = router.route_audio(wav_bytes, context=ctx, recorded_at=fixed_dt)

        expected_path = (
            tmp_path / "voice_notes" / "Alice_Smith" / "fsqc" / "FS_surface_workflow" / "sub-CMH0001_ses-01_20260514T153045Z.wav"
        ).resolve()
        assert res.is_sentinel is False
        assert res.policy_applied == "real_archive"
        assert res.audio_path == expected_path
        assert expected_path.is_file()
        assert expected_path.read_bytes() == wav_bytes
        assert res.status == "pending"
        assert res.transcript is None
        # CRITICAL: Never inject "[voice_note: ...]" machine tags into QCRecord.notes by default.
        assert res.notes_addition == ""
        assert "[voice_note:" not in res.notes_addition

        # No leftover .tmp files in audio directory
        assert [p for p in expected_path.parent.iterdir() if p.name.endswith(".tmp")] == []

        # Verify voice_manifest.jsonl entry
        assert res.manifest_path == (tmp_path / "voice_notes" / "voice_manifest.jsonl").resolve()
        manifest_rows = read_voice_manifest(res.manifest_path)
        assert len(manifest_rows) == 1
        row = manifest_rows[0]
        assert row.slot_token == "slot-real-01"
        assert row.rater_id == "Alice_Smith"
        assert row.participant_id == "sub-CMH0001"
        assert row.session_id == "ses-01"
        assert row.pipeline == "fsqc"
        assert row.qc_task == "FS_surface_workflow"
        assert row.status == "pending"
        assert row.transcript is None
        assert row.resolve_audio_path(tmp_path) == expected_path

    def test_explicit_placeholder_opt_in_and_base64_slot_guard(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path, insert_deferred_placeholder=True)
        wav_bytes = _make_wav_bytes(duration_sec=0.3)
        ctx = VoiceSlotContext(
            slot_token="slot-b64",
            is_sentinel=False,
            rater_id="rater1",
            qc_session_id="sess1",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            participant_id="sub-02",
            session_id="ses-01",
        )
        payload = {
            "slot_token": "slot-b64",
            "audio_b64": base64.b64encode(wav_bytes).decode("ascii"),
            "mime_type": "audio/wav",
            "sample_rate": 16000,
            "duration_sec": 0.3,
        }
        res = router.route_base64_payload(payload, context=ctx)
        assert res.notes_addition.startswith("[voice_note: voice_notes/")

        # Mismatched slot token rejected
        stale_payload = dict(payload, slot_token="slot-old")
        with pytest.raises(VoiceNoteValidationError, match="Stale voice_note_blob"):
            router.route_base64_payload(stale_payload, context=ctx)


class TestVoiceNoteRouterSentinelFirewall:
    """Verify strict 4-layer Sentinel voice stealth firewall across both policies."""

    def test_sentinel_segregate_telemetry_never_writes_voice_notes_or_leaks_id(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.4)
        ctx = VoiceSlotContext(
            slot_token="opaque-tok-7f3a",
            is_sentinel=True,
            rater_id="rater_01",
            qc_session_id="session_99",
            pipeline="fsqc",
            qc_task="FS_surface_workflow",
            participant_id="SECRET_SENTINEL_ID_007",
            session_id="ses-sentinel",
            sentinel_voice_policy="segregate_telemetry",
        )

        res = router.route_audio(wav_bytes, context=ctx)

        expected_sentinel_path = (tmp_path / "sentinel_telemetry" / "voice_notes" / "rater_01" / "session_99" / "opaque-tok-7f3a.wav").resolve()
        assert res.is_sentinel is True
        assert res.policy_applied == "segregate_telemetry"
        assert res.audio_path == expected_sentinel_path
        assert expected_sentinel_path.is_file()
        assert "SECRET_SENTINEL" not in expected_sentinel_path.name
        assert res.manifest_path is None
        assert res.record is None
        # Hard firewall: <out_dir>/voice_notes/ MUST NOT EVEN EXIST.
        assert not (tmp_path / "voice_notes").exists()

    def test_sentinel_discard_after_eval_writes_zero_files_to_disk(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.3)
        ctx = VoiceSlotContext(
            slot_token="opaque-discard-99",
            is_sentinel=True,
            rater_id="rater_01",
            qc_session_id="session_99",
            pipeline="fsqc",
            qc_task="FS_volume_workflow",
            sentinel_voice_policy="discard_after_eval",
        )

        # Deferred discard: zero files written anywhere
        res_deferred = router.route_audio(wav_bytes, context=ctx)
        assert res_deferred.is_sentinel is True
        assert res_deferred.policy_applied == "discard_after_eval"
        assert res_deferred.audio_path is None
        assert res_deferred.manifest_path is None
        assert res_deferred.record is None
        assert res_deferred.status == "discarded"
        assert list(tmp_path.rglob("*")) == []

        # Synchronous live backend under discard_after_eval: returns in-memory draft, zero files left in out_dir
        fake_backend = _GatedFakeBackend("Hippocampus boundary is clipped.")
        res_live = router.route_audio(wav_bytes, context=ctx, backend=fake_backend, transcribe_now=True)
        assert res_live.audio_path is None
        assert res_live.transcript == "Hippocampus boundary is clipped."
        assert res_live.notes_addition == "Hippocampus boundary is clipped."
        assert res_live.status == "transcribed"
        assert list(tmp_path.rglob("*")) == []


class TestPendingTranscriptionManager:
    """Verify slot_token async staleness guard for real scans and blind Sentinels."""

    def test_late_real_transcript_patches_historical_qc_record_without_overwriting_active_notes(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.2)
        ctx_page1 = VoiceSlotContext(
            slot_token="slot-page-1",
            is_sentinel=False,
            rater_id="rater1",
            qc_session_id="sess1",
            pipeline="fsqc",
            qc_task="FS_surface_workflow",
            participant_id="sub-01",
            session_id="ses-01",
        )
        saved = router.route_audio(wav_bytes, context=ctx_page1)
        assert saved.audio_path is not None and saved.record is not None and saved.manifest_path is not None

        qc_records = [
            QCRecord(
                participant_id="sub-01",
                session_id="ses-01",
                pipeline="fsqc",
                qc_task="FS_surface_workflow",
                rater_id="rater1",
                final_qc="FAIL",
                notes="Manual check",
            ),
            QCRecord(
                participant_id="sub-02",
                session_id="ses-01",
                pipeline="fsqc",
                qc_task="FS_surface_workflow",
                rater_id="rater1",
                final_qc="PASS",
                notes="Active page note",
            ),
        ]
        active_notes_widget = {"text": "Active page note"}

        started = threading.Event()
        release = threading.Event()
        backend = _GatedFakeBackend("Pial leak in left temporal pole.", release_event=release, started_event=started)
        manager = PendingTranscriptionManager(max_workers=2)

        target_key_p1 = make_real_target_key("sub-01", "ses-01", "fsqc", "FS_surface_workflow")
        job = manager.submit(
            slot_token="slot-page-1",
            is_sentinel=False,
            target_key=target_key_p1,
            audio_path=saved.audio_path,
            backend=backend,
            manifest_path=saved.manifest_path,
            note_id=saved.record.note_id,
        )
        assert started.wait(timeout=3.0)

        # Rater navigates from slot-page-1 to slot-page-2 BEFORE transcription completes.
        current_slot_token = "slot-page-2"
        release.set()
        assert manager.wait_for_job(job.job_id, timeout=3.0)

        active_calls: list[tuple[str, str]] = []
        sentinel_calls: list[tuple[str, str]] = []

        polled = manager.poll_completed(
            current_slot_token=current_slot_token,
            on_active_notes_update=lambda k, r: (active_calls.append((k, r.text)), active_notes_widget.update(text=r.text)),
            on_real_record_patch=lambda k, r: patch_qc_record_notes(qc_records, k, r.text),
            on_sentinel_log_patch=lambda k, r: sentinel_calls.append((k, r.text)),
        )

        assert len(polled) == 1
        assert polled[0].routed_to == "historical_real_record"
        # Active page notes MUST NOT be overwritten!
        assert active_calls == []
        assert active_notes_widget["text"] == "Active page note"
        # Historical page-1 QCRecord IS patched; page-2 QCRecord untouched!
        assert qc_records[0].notes == "Manual check | Pial leak in left temporal pole."
        assert qc_records[1].notes == "Active page note"
        assert sentinel_calls == []

        # Manifest row was also synced atomically to "transcribed"
        manifest_rows = read_voice_manifest(saved.manifest_path)
        assert manifest_rows[0].status == "transcribed"
        assert manifest_rows[0].transcript == "Pial leak in left temporal pole."

    def test_late_sentinel_transcript_never_touches_qc_records_or_active_notes(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.2)
        sentinel_ctx = VoiceSlotContext(
            slot_token="slot-sentinel-alpha",
            is_sentinel=True,
            rater_id="rater1",
            qc_session_id="sess1",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
        )
        saved = router.route_audio(wav_bytes, context=sentinel_ctx)
        assert saved.audio_path is not None

        qc_records = [
            QCRecord(
                participant_id="sub-01",
                session_id="ses-01",
                pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                rater_id="rater1",
                final_qc="PASS",
                notes="Clean real scan",
            )
        ]
        sentinel_log: dict[str, str] = {}
        active_notes_updates: list[str] = []
        real_patch_calls: list[str] = []

        release = threading.Event()
        backend = _GatedFakeBackend("Strong motion ringing across slices.", release_event=release)
        manager = PendingTranscriptionManager()

        job = manager.submit(
            slot_token="slot-sentinel-alpha",
            is_sentinel=True,
            target_key="sentinel:slot-sentinel-alpha",
            audio_path=saved.audio_path,
            backend=backend,
            # Even if mis-wired with a real patcher, manager must strip it for Sentinels!
            on_real_record_patch=lambda k, r: real_patch_calls.append(k),
        )
        release.set()
        assert manager.wait_for_job(job.job_id, timeout=3.0)

        polled = manager.poll_completed(
            current_slot_token="slot-real-next",
            on_active_notes_update=lambda k, r: active_notes_updates.append(r.text),
            on_real_record_patch=lambda k, r: real_patch_calls.append(k),
            on_sentinel_log_patch=lambda k, r: sentinel_log.__setitem__(k, r.text),
        )

        assert len(polled) == 1
        assert polled[0].routed_to == "historical_sentinel_log"
        assert sentinel_log == {"sentinel:slot-sentinel-alpha": "Strong motion ringing across slices."}
        assert real_patch_calls == []
        assert active_notes_updates == []
        assert qc_records[0].notes == "Clean real scan"
        assert not (tmp_path / "voice_notes").exists()

    def test_same_slot_updates_active_notes_and_error_is_isolated(self, tmp_path: Path):
        wav_path = tmp_path / "clip.wav"
        wav_path.write_bytes(_make_wav_bytes(duration_sec=0.1))

        manager = PendingTranscriptionManager()
        ok_backend = _GatedFakeBackend("Looks clean overall.")
        err_backend = _GatedFakeBackend("", error=TranscriptionError("GPU OOM"))

        job_ok = manager.submit(
            slot_token="slot-active",
            is_sentinel=False,
            target_key="sub-01|ses-01|fsqc|FS_preproc_workflow",
            audio_path=wav_path,
            backend=ok_backend,
        )
        job_err = manager.submit(
            slot_token="slot-active",
            is_sentinel=False,
            target_key="sub-01|ses-01|fsqc|FS_preproc_workflow",
            audio_path=wav_path,
            backend=err_backend,
        )
        assert manager.wait_all(timeout=3.0)

        active_received: list[str] = []
        polled = manager.poll_completed(
            current_slot_token="slot-active",
            on_active_notes_update=lambda _k, r: active_received.append(r.text),
        )
        by_id = {j.job_id: j for j in polled}
        assert by_id[job_ok.job_id].routed_to == "active_notes"
        assert by_id[job_err.job_id].status == "failed"
        assert by_id[job_err.job_id].routed_to == "dropped"
        assert active_received == ["Looks clean overall."]


class TestRenderCoreVoiceNoteInput:
    """Tests for the mock-safe native st.audio_input fallback wrapper."""

    def test_routes_recorded_bytes_and_deduplicates_reruns(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.25)
        fake_uploaded = SimpleNamespace(getvalue=lambda: wav_bytes, type="audio/wav")
        fake_st = SimpleNamespace(
            audio_input=MagicMock(return_value=fake_uploaded),
            session_state={},
        )
        ctx = VoiceSlotContext(
            slot_token="core-slot-1",
            is_sentinel=False,
            rater_id="rater1",
            qc_session_id="sess1",
            pipeline="fmriprep",
            qc_task="anat_wf_qc",
            participant_id="sub-01",
            session_id="ses-01",
        )

        first = render_core_voice_note_input(context=ctx, router=router, st_module=fake_st)
        second = render_core_voice_note_input(context=ctx, router=router, st_module=fake_st)

        assert first is not None
        assert first.audio_path is not None and first.audio_path.is_file()
        assert second is None  # Deduplicated across Streamlit rerun
        fake_st.audio_input.assert_called_with(
            "🎙️ Voice note (16 kHz WAV)",
            sample_rate=16000,
            key="qc_voice_note_core-slot-1",
            help=None,
            disabled=False,
        )

    def test_mock_safe_on_missing_or_magicmock_streamlit(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        ctx = VoiceSlotContext(
            slot_token="core-slot-2",
            is_sentinel=False,
            rater_id="rater1",
            qc_session_id="sess1",
            pipeline="fmriprep",
            qc_task="anat_wf_qc",
            participant_id="sub-01",
            session_id="ses-01",
        )
        assert render_core_voice_note_input(context=ctx, router=router, st_module=SimpleNamespace()) is None
        assert render_core_voice_note_input(context=ctx, router=router, st_module=MagicMock()) is None


def _run_walkie_talkie_node_scenario(scenario_js: str) -> str:
    """Execute an isolated Node.js ESM test snippet against WALKIE_TALKIE_RECORDER_JS."""
    harness = f"""
import assert from "node:assert/strict";

const source = {json.dumps(WALKIE_TALKIE_RECORDER_JS)};
const dataUrl = "data:text/javascript;base64," + Buffer.from(source, "utf8").toString("base64");
const mod = await import(dataUrl);

function setNavigator(value) {{
  Object.defineProperty(globalThis, "navigator", {{ value, configurable: true, writable: true }});
}}

{scenario_js}
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", harness],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return proc.stdout


class TestWalkieTalkieRecorderJs:
    """Syntax and Node.js runtime verification for WALKIE_TALKIE_RECORDER_JS."""

    def test_js_snippet_contains_required_contracts_and_no_script_processor(self):
        assert "ScriptProcessorNode" not in WALKIE_TALKIE_RECORDER_JS
        for token in (
            "export function createWalkieTalkieRecorder",
            "DEFAULT_MIC_TIMEOUT_MS",
            "micTimeoutMs",
            "Promise.race",
            "isSecureContext",
            "mediaDevices",
            "getUserMedia",
            "MediaRecorder",
            "isTypeSupported",
            "audio/webm;codecs=opus",
            "audio/webm",
            "audio/mp4",
            "audio/aac",
            "decodeAudioData",
            "RIFF",
            "WAVE",
            'setTriggerValue("voice_note_blob"',
        ):
            assert token in WALKIE_TALKIE_RECORDER_JS

    @pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
    def test_walkie_talkie_js_exports_valid_esm_and_secure_context_guard(self):
        """Verify ESM exports, default timeout constant, and insecure HTTP LAN rejection."""
        stdout = _run_walkie_talkie_node_scenario(
            """
assert.equal(typeof mod.createWalkieTalkieRecorder, "function");
assert.equal(typeof mod.checkMicrophoneSupport, "function");
assert.equal(typeof mod.selectSupportedMimeType, "function");
assert.equal(typeof mod.resampleToMono16k, "function");
assert.equal(typeof mod.encodeMonoPcm16Wav, "function");
assert.equal(mod.DEFAULT_MIC_TIMEOUT_MS, 2500);

globalThis.window = { isSecureContext: false };
setNavigator({ mediaDevices: { getUserMedia: async () => ({ getTracks: () => [] }) } });
const errors = [];
const blockedRec = mod.createWalkieTalkieRecorder({
  maxDurationSec: 60,
  slotToken: "slot-insecure",
  onError: (err) => errors.push(err),
});
assert.equal(blockedRec.isSupported().supported, false);
assert.equal(await blockedRec.start(), false);
assert.equal(errors.length, 1);
assert.equal(errors[0].code, "insecure_context");
assert.match(errors[0].message, /https|localhost|SSH/i);

assert.equal(mod.checkMicrophoneSupport({ isSecureContext: true }, {}).reason, "unsupported_browser");
console.log("ESM_GUARD_OK");
"""
        )
        assert "ESM_GUARD_OK" in stdout

    @pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
    def test_walkie_talkie_js_resamples_48khz_to_valid_16khz_wav(self, tmp_path: Path):
        """Verify 48 kHz stereo -> 16 kHz mono PCM-16 WAV encoding and Python roundtrip."""
        stdout = _run_walkie_talkie_node_scenario(
            """
globalThis.window = { isSecureContext: true };
let stoppedTracks = 0;
setNavigator({
  mediaDevices: {
    getUserMedia: async () => ({
      getTracks: () => [{ stop() { stoppedTracks += 1; } }],
    }),
  },
});

class FakeMediaRecorder {
  static isTypeSupported(mime) {
    return mime === "audio/mp4";
  }
  constructor(_stream, opts = {}) {
    this.mimeType = opts.mimeType || "";
    this.state = "inactive";
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob([new Uint8Array([1, 2, 3, 4])], { type: this.mimeType }) });
    this.onstop?.();
  }
}
globalThis.MediaRecorder = FakeMediaRecorder;

// 0.25s stereo 48 kHz sine wave -> resamples cleanly to 4000 mono samples at 16 kHz.
const srcRate = 48000;
const srcFrames = 12000;
const left = new Float32Array(srcFrames);
const right = new Float32Array(srcFrames);
for (let i = 0; i < srcFrames; i += 1) {
  const s = 0.5 * Math.sin((2 * Math.PI * 440 * i) / srcRate);
  left[i] = s;
  right[i] = s;
}

let audioCtxClosed = false;
globalThis.AudioContext = class FakeAudioContext {
  createMediaStreamSource() { return { connect() {} }; }
  createAnalyser() {
    return {
      fftSize: 64,
      getByteTimeDomainData(arr) { arr.fill(160); },
    };
  }
  async decodeAudioData() {
    return {
      numberOfChannels: 2,
      sampleRate: srcRate,
      length: srcFrames,
      getChannelData(ch) { return ch === 0 ? left : right; },
    };
  }
  close() { audioCtxClosed = true; }
};

const levels = [];
const completed = [];
const triggers = [];
const rec = mod.createWalkieTalkieRecorder({
  maxDurationSec: 60,
  slotToken: "slot-js-roundtrip",
  setTriggerValue: (name, val) => triggers.push({ name, val }),
  onLevel: (lvl) => levels.push(lvl),
  onComplete: (payload) => completed.push(payload),
  onError: (err) => { throw new Error("Unexpected error: " + JSON.stringify(err)); },
});

assert.equal(mod.selectSupportedMimeType(FakeMediaRecorder), "audio/mp4");
assert.equal(await rec.start(), true);
assert.ok(levels.length >= 1 && levels[0].rms > 0);
assert.equal(rec.stop(), true);

await new Promise((resolve) => setTimeout(resolve, 20));

assert.equal(stoppedTracks, 1);
assert.equal(audioCtxClosed, true);
assert.equal(completed.length, 1);
assert.equal(triggers.length, 1);
assert.equal(triggers[0].name, "voice_note_blob");
assert.equal(triggers[0].val.mime_type, "audio/wav");
assert.equal(triggers[0].val.sample_rate, 16000);
assert.equal(triggers[0].val.duration_sec, 0.25);

console.log("PAYLOAD_JSON:" + JSON.stringify(triggers[0].val));
"""
        )
        payload_line = next(line for line in stdout.splitlines() if line.startswith("PAYLOAD_JSON:"))
        payload = json.loads(payload_line.removeprefix("PAYLOAD_JSON:"))

        router = VoiceNoteRouter(tmp_path)
        ctx = VoiceSlotContext(
            slot_token="slot-js-roundtrip",
            is_sentinel=False,
            rater_id="rater_js",
            qc_session_id="sess_js",
            pipeline="fsqc",
            qc_task="FS_surface_workflow",
            participant_id="sub-JS01",
            session_id="ses-01",
        )
        routed = router.route_base64_payload(payload, context=ctx)
        assert routed.audio_path is not None and routed.audio_path.is_file()
        with wave.open(str(routed.audio_path), "rb") as wav_file:
            assert wav_file.getnchannels() == 1
            assert wav_file.getsampwidth() == 2
            assert wav_file.getframerate() == 16000
            assert wav_file.getnframes() == 4000

    @pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
    def test_walkie_talkie_js_get_user_media_timeout_guard(self):
        """A hanging getUserMedia call fails cleanly on timeout and releases late tracks."""
        stdout = _run_walkie_talkie_node_scenario(
            """
globalThis.window = { isSecureContext: true };
let resolveLateStream = null;
let lateTracksStopped = 0;
setNavigator({
  mediaDevices: {
    getUserMedia: () => new Promise((resolve) => { resolveLateStream = resolve; }),
  },
});

const errors = [];
const rec = mod.createWalkieTalkieRecorder({
  micTimeoutMs: 60,
  slotToken: "slot-timeout",
  onError: (err) => errors.push(err),
});

const t0 = Date.now();
const started = await rec.start();
const elapsedMs = Date.now() - t0;

assert.equal(started, false);
assert.equal(rec.isRecording(), false);
assert.ok(elapsedMs < 1000, `Expected timeout quickly, took ${elapsedMs}ms`);
assert.equal(errors.length, 1);
assert.equal(errors[0].code, "mic_timeout");
assert.equal(errors[0].message, "Mic unavailable — use Voice Note box");

// If the hung permission prompt resolves later, tracks must still be torn down cleanly.
resolveLateStream({ getTracks: () => [{ stop() { lateTracksStopped += 1; } }] });
await new Promise((resolve) => setTimeout(resolve, 10));
assert.equal(lateTracksStopped, 1);
console.log("TIMEOUT_GUARD_OK");
"""
        )
        assert "TIMEOUT_GUARD_OK" in stdout


class TestTranscribeVoiceNotesScript:
    """Tests for scripts/transcribe_voice_notes.py batch STT and strict 15-col TSV backfill."""

    @staticmethod
    def _seed_batch_workspace(tmp_path: Path) -> tuple[Path, VoiceNoteRouter]:
        """Create canonical 15-col TSV + 1 real pending voice note + 1 Sentinel voice note."""
        tsv_path = tmp_path / "rater1_fsqc_all_tasks_qc_status.tsv"
        records = [
            QCRecord(
                participant_id="sub-01",
                session_id="ses-01",
                pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                rater_id="rater1",
                timestamp="2026-05-14 10:00:00",
                final_qc="FAIL",
                ratings={"Motion": "FAIL", "Ringing": "PASS"},
                notes="Existing manual note",
            ),
            QCRecord(
                participant_id="sub-02",
                session_id="ses-01",
                pipeline="fsqc",
                qc_task="FS_preproc_workflow",
                rater_id="rater1",
                timestamp="2026-05-14 10:05:00",
                final_qc="PASS",
                ratings={"Motion": "PASS", "Ringing": "PASS"},
                notes="",
            ),
        ]
        save_qc_results_to_csv(tsv_path, records)

        router = VoiceNoteRouter(tmp_path)
        wav_bytes = _make_wav_bytes(duration_sec=0.3)
        real_ctx = VoiceSlotContext(
            slot_token="slot-batch-1",
            is_sentinel=False,
            rater_id="rater1",
            qc_session_id="sess_batch",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            participant_id="sub-01",
            session_id="ses-01",
        )
        sentinel_ctx = VoiceSlotContext(
            slot_token="slot-batch-sentinel",
            is_sentinel=True,
            rater_id="rater1",
            qc_session_id="sess_batch",
            pipeline="fsqc",
            qc_task="FS_preproc_workflow",
            participant_id="sub-02",
            session_id="ses-01",
        )
        router.route_audio(wav_bytes, context=real_ctx)
        router.route_audio(wav_bytes, context=sentinel_ctx)
        return tsv_path, router

    def test_batch_transcription_dry_run_leaves_manifest_and_tsv_unchanged(self, tmp_path: Path):
        script_mod = _load_batch_script_module()
        tsv_path, router = self._seed_batch_workspace(tmp_path)
        fake_backend = _GatedFakeBackend("Severe head motion during acquisition.")
        tsv_before = tsv_path.read_text(encoding="utf-8")

        dry_summary = script_mod.run_batch_transcription(
            tmp_path,
            backend=fake_backend,
            backfill_tsv=True,
            dry_run=True,
        )

        assert dry_summary.pending_found == 1
        assert dry_summary.transcribed == 0
        assert fake_backend.calls == []
        assert tsv_path.read_text(encoding="utf-8") == tsv_before
        assert read_voice_manifest(router.manifest_path)[0].status == "pending"

    def test_batch_transcription_updates_manifest_and_backfills_15_col_tsv(self, tmp_path: Path):
        script_mod = _load_batch_script_module()
        tsv_path, router = self._seed_batch_workspace(tmp_path)
        fake_backend = _GatedFakeBackend("Severe head motion during acquisition.")

        summary = script_mod.run_batch_transcription(
            tmp_path,
            backend=fake_backend,
            backfill_tsv=True,
            dry_run=False,
        )
        assert summary.pending_found == 1
        assert summary.transcribed == 1
        assert summary.failed == 0
        assert summary.backfill.tsv_files_updated == 1
        assert summary.backfill.rows_updated == 2  # Both facet rows of sub-01 updated

        # Verify manifest atomically updated and no leftover .tmp files
        manifest_rows = read_voice_manifest(router.manifest_path)
        assert len(manifest_rows) == 1
        assert manifest_rows[0].status == "transcribed"
        assert manifest_rows[0].transcript == "Severe head motion during acquisition."
        assert manifest_rows[0].backfilled is True
        assert [p for p in router.voice_notes_dir.iterdir() if p.name.endswith(".tmp")] == []

        # Verify strict 15-column TSV schema preserved and Sentinel-only sub-02 untouched
        df_after = pd.read_csv(tsv_path, sep="\t", dtype=str, keep_default_na=False)
        assert list(df_after.columns) == script_mod.EXPECTED_TSV_COLUMNS
        assert len(df_after.columns) == 15

        sub01_notes = df_after.loc[df_after["participant_id"] == "sub-01", "notes"].tolist()
        sub02_notes = df_after.loc[df_after["participant_id"] == "sub-02", "notes"].tolist()
        assert sub01_notes == [
            "Existing manual note | Severe head motion during acquisition.",
            "Existing manual note | Severe head motion during acquisition.",
        ]
        assert sub02_notes == ["", ""]

        # Idempotent re-run must not duplicate notes or re-transcribe
        rerun_summary = script_mod.run_batch_transcription(
            tmp_path,
            backend=fake_backend,
            backfill_tsv=True,
            dry_run=False,
        )
        assert rerun_summary.pending_found == 0
        assert rerun_summary.transcribed == 0
        assert rerun_summary.backfill.rows_updated == 0
        df_rerun = pd.read_csv(tsv_path, sep="\t", dtype=str, keep_default_na=False)
        assert df_rerun.loc[df_rerun["participant_id"] == "sub-01", "notes"].tolist() == sub01_notes

    def test_cli_subprocess_dry_run_exits_cleanly(self, tmp_path: Path):
        router = VoiceNoteRouter(tmp_path)
        ctx = VoiceSlotContext(
            slot_token="slot-cli-1",
            is_sentinel=False,
            rater_id="rater_cli",
            qc_session_id="sess_cli",
            pipeline="fmriprep",
            qc_task="anat_wf_qc",
            participant_id="sub-CLI1",
            session_id="ses-01",
        )
        router.route_audio(_make_wav_bytes(duration_sec=0.2), context=ctx)

        proc = subprocess.run(
            [
                sys.executable,
                str(_BATCH_SCRIPT_PATH),
                "--output_dir",
                str(tmp_path),
                "--backend",
                "api",
                "--backfill_tsv",
                "--dry_run",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"CLI failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert "pending=1" in proc.stderr or "pending=1" in proc.stdout

    def test_merge_transcript_sanitizes_tabs_and_deduplicates(self):
        merged = merge_transcript_into_notes("Manual\tnote", "Voice\ttranscript\r\nline2")
        assert "\t" not in merged
        assert merged == "Manual note | Voice transcript line2"
        assert merge_transcript_into_notes(merged, "Voice transcript line2") == merged
