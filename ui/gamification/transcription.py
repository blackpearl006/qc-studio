"""Pluggable speech-to-text transcription backends for Walkie-Talkie voice notes.

Supports three built-in backends behind a common :class:`TranscriptionBackend`
protocol:

1. ``"deferred"`` (:class:`DeferredTranscriptionBackend`, default): Zero new
   dependencies and zero UI lag. Marks voice-note manifest entries as
   ``"pending"`` for offline batch transcription via
   ``scripts/transcribe_voice_notes.py``.
2. ``"faster_whisper"`` (:class:`FasterWhisperTranscriptionBackend`): Optional
   local/offline PHI-safe backend using lazy-imported ``faster_whisper``.
3. ``"api"`` (:class:`OpenAICompatibleAPIBackend`): OpenAI-compatible
   ``/v1/audio/transcriptions`` HTTP client built on already-pinned
   ``requests``, with explicit PHI warnings when posting to non-localhost URLs.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time
import warnings
from pathlib import Path
from typing import Any, Optional, Protocol, runtime_checkable
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

SUPPORTED_TRANSCRIPTION_BACKENDS: tuple[str, ...] = ("deferred", "faster_whisper", "api")

_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class TranscriptionError(RuntimeError):
    """Raised when a transcription backend fails to transcribe an audio file."""


class TranscriptionResult(BaseModel):
    """Structured result returned by any :class:`TranscriptionBackend`."""

    model_config = ConfigDict(frozen=True)

    text: str = Field(description="Transcribed note text (empty string for deferred backend).")
    language: Optional[str] = Field(default=None, description="Detected or requested ISO language code.")
    confidence: Optional[float] = Field(default=None, description="Optional backend confidence or language probability.")
    backend: str = Field(description="Canonical identifier of the backend that produced this result.")
    latency_ms: int = Field(default=0, ge=0, description="End-to-end transcription wall-clock latency in milliseconds.")


@runtime_checkable
class TranscriptionBackend(Protocol):
    """Protocol implemented by all QC Studio voice-note transcription backends."""

    backend_id: str

    def is_available(self) -> bool:
        """Return ``True`` when the backend's dependencies and configuration are ready."""
        ...

    def transcribe(self, audio_path: Path, *, sample_rate: int = 16000) -> TranscriptionResult:
        """Transcribe ``audio_path`` into a :class:`TranscriptionResult`.

        Args:
            audio_path: Path to a recorded audio file (typically 16 kHz mono WAV).
            sample_rate: Expected sample rate in Hz.

        Returns:
            Populated :class:`TranscriptionResult`.
        """
        ...


def is_localhost_url(url: str) -> bool:
    """Return ``True`` if ``url`` targets a local loopback interface.

    Used to decide whether to emit a PHI transmission warning before uploading
    recorded neuroimaging QC audio over the network.

    Args:
        url: HTTP or HTTPS endpoint URL.

    Returns:
        ``True`` when the parsed hostname is ``localhost`` or a loopback IP
        address (IPv4 ``127.0.0.0/8`` or IPv6 ``::1``), else ``False``.
    """
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if host in _LOCALHOST_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class DeferredTranscriptionBackend:
    """Default zero-dependency backend that defers STT to offline batch runs.

    Marks recorded voice notes as ``"pending"`` in ``voice_manifest.jsonl``
    without blocking the QC UI or requiring local GPU/STT packages.
    """

    backend_id: str = "deferred"

    def is_available(self) -> bool:
        """Return ``True`` unconditionally (zero external dependencies)."""
        return True

    def transcribe(self, audio_path: Path, *, sample_rate: int = 16000) -> TranscriptionResult:
        """Return an empty placeholder result without performing speech-to-text.

        Args:
            audio_path: Path to the saved audio file (not read or modified).
            sample_rate: Ignored; kept for protocol compatibility.

        Returns:
            Empty :class:`TranscriptionResult` with ``backend="deferred"`` and
            ``latency_ms=0``.
        """
        _ = (audio_path, sample_rate)
        return TranscriptionResult(
            text="",
            language=None,
            confidence=None,
            backend=self.backend_id,
            latency_ms=0,
        )


class FasterWhisperTranscriptionBackend:
    """Optional offline, PHI-safe speech-to-text backend using ``faster_whisper``.

    ``faster_whisper`` is lazy-imported inside :meth:`is_available` and
    :meth:`transcribe` so core QC Studio has zero hard dependency on CTranslate2
    or Whisper weights.
    """

    backend_id: str = "faster_whisper"

    def __init__(
        self,
        *,
        model_size: Optional[str] = None,
        device: Optional[str] = None,
        compute_type: Optional[str] = None,
        language: Optional[str] = None,
        beam_size: int = 5,
        vad_filter: bool = True,
        download_root: Optional[str] = None,
        local_files_only: bool = False,
    ) -> None:
        """Configure the local ``faster_whisper`` backend.

        Args:
            model_size: Whisper model name or local path (falls back to
                ``FASTER_WHISPER_MODEL`` env var, then ``"base"``).
            device: CTranslate2 device (``"auto"``, ``"cpu"``, ``"cuda"``).
            compute_type: CTranslate2 quantization/compute type.
            language: Optional ISO-639-1 language hint (``None`` auto-detects).
            beam_size: Beam search width passed to ``WhisperModel.transcribe``.
            vad_filter: Enable Silero VAD filtering when supported.
            download_root: Optional directory for cached Whisper model files.
            local_files_only: Require pre-downloaded local model files only.
        """
        self.model_size = (model_size or os.environ.get("FASTER_WHISPER_MODEL") or "base").strip()
        self.device = (device or os.environ.get("FASTER_WHISPER_DEVICE") or "auto").strip()
        self.compute_type = (compute_type or os.environ.get("FASTER_WHISPER_COMPUTE_TYPE") or "default").strip()
        self.language = language.strip() if isinstance(language, str) and language.strip() else None
        self.beam_size = max(1, int(beam_size))
        self.vad_filter = bool(vad_filter)
        self.download_root = download_root
        self.local_files_only = bool(local_files_only)
        self._model: Any = None
        self._model_lock = threading.Lock()

    def is_available(self) -> bool:
        """Return ``True`` if ``faster_whisper.WhisperModel`` can be imported."""
        try:
            import faster_whisper
        except Exception:
            return False
        return getattr(faster_whisper, "WhisperModel", None) is not None

    def _get_or_load_model(self) -> Any:
        """Lazily import and cache the ``faster_whisper.WhisperModel`` instance."""
        with self._model_lock:
            if self._model is not None:
                return self._model
            try:
                import faster_whisper
            except Exception as exc:
                raise TranscriptionError(
                    "faster_whisper is not installed. Install optional dependency 'faster-whisper' " "to use the local offline transcription backend."
                ) from exc

            whisper_model_cls = getattr(faster_whisper, "WhisperModel", None)
            if whisper_model_cls is None:
                raise TranscriptionError("Imported faster_whisper module does not expose WhisperModel.")

            init_kwargs: dict[str, Any] = {
                "device": self.device,
                "compute_type": self.compute_type,
            }
            if self.download_root is not None:
                init_kwargs["download_root"] = self.download_root
            if self.local_files_only:
                init_kwargs["local_files_only"] = True

            self._model = whisper_model_cls(self.model_size, **init_kwargs)
            return self._model

    def transcribe(self, audio_path: Path, *, sample_rate: int = 16000) -> TranscriptionResult:
        """Transcribe ``audio_path`` locally via ``faster_whisper``.

        Args:
            audio_path: Path to the WAV or audio file to transcribe.
            sample_rate: Expected sample rate in Hz (for protocol parity).

        Returns:
            Populated :class:`TranscriptionResult`.

        Raises:
            FileNotFoundError: If ``audio_path`` does not exist.
            TranscriptionError: If ``faster_whisper`` is unavailable or fails.
        """
        _ = sample_rate
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found for transcription: {path}")

        model = self._get_or_load_model()
        start = time.perf_counter()
        try:
            segments, info = model.transcribe(
                str(path),
                language=self.language,
                beam_size=self.beam_size,
                vad_filter=self.vad_filter,
            )
            pieces: list[str] = []
            for seg in segments:
                seg_text = getattr(seg, "text", None)
                if seg_text is None and isinstance(seg, dict):
                    seg_text = seg.get("text")
                if seg_text:
                    cleaned = str(seg_text).strip()
                    if cleaned:
                        pieces.append(cleaned)
        except TranscriptionError:
            raise
        except Exception as exc:
            raise TranscriptionError(f"faster_whisper failed to transcribe {path.name}: {exc}") from exc

        latency_ms = max(0, int((time.perf_counter() - start) * 1000))
        detected_language = getattr(info, "language", None)
        if detected_language is None and isinstance(info, dict):
            detected_language = info.get("language")
        raw_prob = getattr(info, "language_probability", None)
        if raw_prob is None and isinstance(info, dict):
            raw_prob = info.get("language_probability")
        confidence = float(raw_prob) if isinstance(raw_prob, (int, float)) else None

        return TranscriptionResult(
            text=" ".join(pieces).strip(),
            language=str(detected_language) if detected_language else self.language,
            confidence=confidence,
            backend=self.backend_id,
            latency_ms=latency_ms,
        )


class OpenAICompatibleAPIBackend:
    """HTTP transcription backend for OpenAI-compatible ``/v1/audio/transcriptions`` APIs.

    Uses already-pinned ``requests`` and reads ``WHISPER_API_URL``,
    ``WHISPER_API_KEY``, and ``WHISPER_MODEL`` from kwargs or environment
    variables. Emits an explicit PHI warning whenever posting audio to a
    non-localhost endpoint.
    """

    backend_id: str = "api"

    def __init__(
        self,
        *,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        language: Optional[str] = None,
        response_format: str = "json",
        timeout_sec: float = 60.0,
    ) -> None:
        """Configure the OpenAI-compatible transcription API backend.

        Args:
            api_url: Transcription endpoint URL (defaults to ``WHISPER_API_URL``).
            api_key: Optional bearer token (defaults to ``WHISPER_API_KEY``).
            model: Model identifier (defaults to ``WHISPER_MODEL`` or ``"whisper-1"``).
            language: Optional ISO-639-1 language hint (defaults to ``WHISPER_LANGUAGE``).
            response_format: Response format field sent to the endpoint (default ``"json"``).
            timeout_sec: HTTP request timeout in seconds.
        """
        resolved_url = api_url if api_url is not None else os.environ.get("WHISPER_API_URL", "")
        resolved_key = api_key if api_key is not None else os.environ.get("WHISPER_API_KEY", "")
        resolved_model = model if model is not None else os.environ.get("WHISPER_MODEL", "whisper-1")
        resolved_lang = language if language is not None else os.environ.get("WHISPER_LANGUAGE")

        self.api_url = str(resolved_url).strip()
        self.api_key = str(resolved_key).strip()
        self.model = str(resolved_model).strip() or "whisper-1"
        self.language = str(resolved_lang).strip() if isinstance(resolved_lang, str) and resolved_lang.strip() else None
        self.response_format = str(response_format).strip() or "json"
        self.timeout_sec = max(1.0, float(timeout_sec))

    @property
    def is_localhost(self) -> bool:
        """Return ``True`` when :attr:`api_url` points to a local loopback host."""
        return is_localhost_url(self.api_url)

    @property
    def phi_warning_message(self) -> Optional[str]:
        """Return a PHI notice message when posting to a non-localhost endpoint."""
        if not self.api_url or self.is_localhost:
            return None
        parsed = urlparse(self.api_url)
        host = parsed.hostname or self.api_url
        return (
            f"PHI NOTICE: Posting voice-note audio to non-localhost transcription endpoint '{host}'. "
            "Ensure no Protected Health Information (PHI) is spoken or use a local/self-hosted endpoint."
        )

    def is_available(self) -> bool:
        """Return ``True`` when ``requests`` is importable and ``api_url`` is a valid HTTP(S) URL."""
        if not self.api_url:
            return False
        parsed = urlparse(self.api_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        try:
            import requests
        except Exception:
            return False
        return callable(getattr(requests, "post", None))

    @staticmethod
    def _parse_response_payload(response: Any) -> tuple[str, Optional[str], Optional[float]]:
        """Safely extract ``(text, language, confidence)`` from a JSON or plain-text HTTP response."""
        raw_text = getattr(response, "text", "")
        content_type = ""
        headers = getattr(response, "headers", None)
        if hasattr(headers, "get"):
            content_type = str(headers.get("content-type") or headers.get("Content-Type") or "").lower()

        parsed_json: Any = None
        json_parsed = False
        if hasattr(response, "json") and callable(response.json):
            try:
                parsed_json = response.json()
                json_parsed = True
            except Exception:
                json_parsed = False

        if json_parsed:
            if isinstance(parsed_json, dict):
                text_val = parsed_json.get("text")
                if text_val is None and "transcript" in parsed_json:
                    text_val = parsed_json.get("transcript")
                if text_val is None:
                    raise TranscriptionError("Transcription API JSON response did not contain a 'text' field.")
                lang_val = parsed_json.get("language")
                language = str(lang_val).strip() if isinstance(lang_val, str) and lang_val.strip() else None
                conf_raw = parsed_json.get("confidence")
                confidence = float(conf_raw) if isinstance(conf_raw, (int, float)) else None
                return str(text_val).strip(), language, confidence
            if isinstance(parsed_json, str):
                return parsed_json.strip(), None, None
            raise TranscriptionError(f"Unsupported JSON transcription payload type: {type(parsed_json).__name__}")

        if "text/html" in content_type:
            raise TranscriptionError("Transcription API returned an HTML document instead of JSON or plain text.")

        if isinstance(raw_text, str):
            return raw_text.strip(), None, None

        raise TranscriptionError("Transcription API returned an unreadable response body.")

    def transcribe(self, audio_path: Path, *, sample_rate: int = 16000) -> TranscriptionResult:
        """Upload ``audio_path`` to the configured OpenAI-compatible transcription endpoint.

        Emits a PHI warning via both :mod:`logging` and :mod:`warnings` when
        :attr:`api_url` is not a localhost URL.

        Args:
            audio_path: Path to the recorded WAV/audio file.
            sample_rate: Expected sample rate in Hz (for protocol parity).

        Returns:
            Populated :class:`TranscriptionResult`.

        Raises:
            FileNotFoundError: If ``audio_path`` does not exist.
            TranscriptionError: If the endpoint is unconfigured, the HTTP call
                fails, or the response cannot be parsed.
        """
        _ = sample_rate
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found for transcription: {path}")

        if not self.is_available():
            raise TranscriptionError(
                "OpenAI-compatible API backend is not configured. Set WHISPER_API_URL (or pass api_url=...) "
                "to a valid http:// or https:// endpoint."
            )

        phi_notice = self.phi_warning_message
        if phi_notice:
            logger.warning(phi_notice)
            warnings.warn(phi_notice, UserWarning, stacklevel=2)

        import requests

        headers: dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        form_data: dict[str, Any] = {
            "model": self.model,
            "response_format": self.response_format,
        }
        if self.language:
            form_data["language"] = self.language

        mime = "audio/wav" if path.suffix.lower() == ".wav" else "application/octet-stream"
        start = time.perf_counter()
        try:
            with open(path, "rb") as audio_handle:
                response = requests.post(
                    self.api_url,
                    headers=headers,
                    files={"file": (path.name, audio_handle, mime)},
                    data=form_data,
                    timeout=self.timeout_sec,
                )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise TranscriptionError(f"Transcription API request to {self.api_url} failed: {exc}") from exc
        except OSError as exc:
            raise TranscriptionError(f"Failed to read audio file {path}: {exc}") from exc

        text, detected_language, confidence = self._parse_response_payload(response)
        latency_ms = max(0, int((time.perf_counter() - start) * 1000))

        return TranscriptionResult(
            text=text,
            language=detected_language or self.language,
            confidence=confidence,
            backend=self.backend_id,
            latency_ms=latency_ms,
        )


def create_transcription_backend(backend_id: str = "deferred", **kwargs: Any) -> TranscriptionBackend:
    """Instantiate a configured :class:`TranscriptionBackend` by identifier.

    Args:
        backend_id: One of ``"deferred"``, ``"faster_whisper"``, or ``"api"``.
        **kwargs: Backend-specific keyword arguments forwarded to the concrete
            backend constructor.

    Returns:
        Concrete :class:`TranscriptionBackend` instance.

    Raises:
        ValueError: If ``backend_id`` is unknown.
    """
    normalized = str(backend_id or "deferred").strip().lower()
    if normalized == "deferred":
        if kwargs:
            raise TypeError(f"DeferredTranscriptionBackend does not accept extra keyword arguments: {sorted(kwargs)}")
        return DeferredTranscriptionBackend()
    if normalized in ("faster_whisper", "faster-whisper"):
        return FasterWhisperTranscriptionBackend(**kwargs)
    if normalized in ("api", "openai_api", "openai-compatible"):
        return OpenAICompatibleAPIBackend(**kwargs)

    supported = ", ".join(SUPPORTED_TRANSCRIPTION_BACKENDS)
    raise ValueError(f"Unknown transcription backend {backend_id!r}. Supported backends: {supported}.")


__all__ = [
    "DeferredTranscriptionBackend",
    "FasterWhisperTranscriptionBackend",
    "OpenAICompatibleAPIBackend",
    "SUPPORTED_TRANSCRIPTION_BACKENDS",
    "TranscriptionBackend",
    "TranscriptionError",
    "TranscriptionResult",
    "create_transcription_backend",
    "is_localhost_url",
]
