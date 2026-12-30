"""Atomic, lockfile-protected persistent storage for per-rater gamification profiles."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pydantic import ValidationError

from models.gamification_models import RaterProfile, sanitize_rater_id

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _corrupt_timestamp_slug() -> str:
    """Return a filesystem-safe UTC timestamp slug with microsecond precision."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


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


class RaterProfileStore:
    """Atomic JSON profile store backed by ``tmp -> fsync -> os.replace`` and ``fcntl.flock``.

    Profiles are stored at ``<base_dir>/<sanitized_rater_id>.json``. Corrupt or
    unreadable JSON files are moved aside to
    ``<sanitized_rater_id>.json.corrupt.<timestamp>`` and replaced with a fresh
    default :class:`RaterProfile`.
    """

    def __init__(self, base_dir: Path | str) -> None:
        """Initialize the store rooted at ``base_dir``.

        Args:
            base_dir: Directory where per-rater JSON profiles are persisted.
        """
        self._base_dir = Path(base_dir).expanduser().resolve()
        self.last_corrupt_backup: Optional[Path] = None

    @classmethod
    def for_output_dir(cls, out_dir: Path | str) -> RaterProfileStore:
        """Create a store rooted at ``<out_dir>/gamification/profiles``."""
        return cls(Path(out_dir).expanduser() / "gamification" / "profiles")

    @property
    def base_dir(self) -> Path:
        """Resolved profile storage directory."""
        return self._base_dir

    def profile_path(self, rater_id: str) -> Path:
        """Return the safe, resolved profile JSON path for ``rater_id``.

        Args:
            rater_id: Raw or sanitized rater identifier.

        Returns:
            Path to ``<base_dir>/<sanitized_rater_id>.json``.

        Raises:
            ValueError: If ``rater_id`` fails sanitization or escapes
                ``self.base_dir``.
        """
        safe_id = sanitize_rater_id(rater_id)
        candidate = (self._base_dir / f"{safe_id}.json").resolve()
        if candidate.parent != self._base_dir:
            raise ValueError(f"Resolved profile path escapes storage directory for rater_id={rater_id!r}.")
        return candidate

    def _lock_path(self, safe_id: str) -> Path:
        """Return lockfile path for a sanitized rater identifier."""
        return self._base_dir / f".{safe_id}.lock"

    @contextmanager
    def _locked(self, safe_id: str) -> Iterator[None]:
        """Acquire an exclusive POSIX ``fcntl.flock`` lock for ``safe_id``."""
        self._base_dir.mkdir(parents=True, exist_ok=True)
        lock_file = self._lock_path(safe_id)
        with open(lock_file, "a+", encoding="utf-8") as lock_handle:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)

    def _backup_corrupt_file(self, path: Path) -> Path:
        """Move a corrupt profile file aside to ``<name>.corrupt.<ts>``."""
        ts = _corrupt_timestamp_slug()
        backup = path.with_name(f"{path.name}.corrupt.{ts}")
        counter = 1
        while backup.exists():
            backup = path.with_name(f"{path.name}.corrupt.{ts}.{counter}")
            counter += 1
        os.replace(path, backup)
        _fsync_directory(self._base_dir)
        self.last_corrupt_backup = backup
        logger.warning("Backed up corrupt rater profile %s -> %s", path, backup)
        return backup

    def _read_unlocked(self, safe_id: str, path: Path, *, rater_id_display: Optional[str] = None) -> tuple[RaterProfile, bool]:
        """Read a profile while holding its lock.

        Returns:
            Tuple ``(profile, existed_valid)`` where ``existed_valid`` is
            ``True`` if a valid profile was read from disk.
        """
        display = (rater_id_display or safe_id).strip() or safe_id
        if not path.exists():
            return RaterProfile(rater_id=safe_id, rater_id_display=display), False

        try:
            raw_text = path.read_text(encoding="utf-8")
            profile = RaterProfile.model_validate_json(raw_text)
            return profile, True
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            logger.warning("Failed to parse rater profile %s (%s); recovering with clean fallback.", path, exc)
            if path.exists():
                self._backup_corrupt_file(path)
            return RaterProfile(rater_id=safe_id, rater_id_display=display), False

    def _write_atomic_unlocked(self, safe_id: str, path: Path, profile: RaterProfile) -> None:
        """Persist ``profile`` atomically using ``tmp -> fsync -> os.replace``."""
        self._base_dir.mkdir(parents=True, exist_ok=True)
        payload = profile.model_dump_json(indent=2) + "\n"
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._base_dir,
                prefix=f".{safe_id}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            os.replace(tmp_path, path)
            _fsync_directory(self._base_dir)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    def exists(self, rater_id: str) -> bool:
        """Return ``True`` if a profile file currently exists for ``rater_id``."""
        return self.profile_path(rater_id).exists()

    def list_profiles(self) -> list[str]:
        """Return sorted sanitized rater IDs for all stored ``.json`` profiles."""
        if not self._base_dir.exists():
            return []
        rater_ids: list[str] = []
        for entry in self._base_dir.iterdir():
            if not entry.is_file():
                continue
            name = entry.name
            if name.startswith(".") or not name.endswith(".json"):
                continue
            rater_ids.append(entry.stem)
        return sorted(rater_ids)

    def load(self, rater_id: str, *, rater_id_display: Optional[str] = None) -> RaterProfile:
        """Load the profile for ``rater_id``, recovering cleanly on missing or corrupt JSON.

        Args:
            rater_id: Raw or sanitized rater identifier.
            rater_id_display: Optional human-readable display name used when
                creating a fresh fallback profile.

        Returns:
            Validated :class:`RaterProfile`.
        """
        safe_id = sanitize_rater_id(rater_id)
        path = self.profile_path(safe_id)
        with self._locked(safe_id):
            profile, _ = self._read_unlocked(safe_id, path, rater_id_display=rater_id_display or rater_id)
            return profile

    def save(self, profile: RaterProfile) -> RaterProfile:
        """Atomically persist ``profile``, bumping ``revision`` and ``updated_at``.

        Args:
            profile: Validated :class:`RaterProfile` to write.

        Returns:
            Persisted :class:`RaterProfile` copy with incremented ``revision``
            and refreshed ``updated_at``.
        """
        safe_id = sanitize_rater_id(profile.rater_id)
        path = self.profile_path(safe_id)
        with self._locked(safe_id):
            existing_rev = 0
            if path.exists():
                existing, existed_valid = self._read_unlocked(safe_id, path, rater_id_display=profile.rater_id_display)
                if existed_valid:
                    existing_rev = existing.revision

            next_revision = max(profile.revision, existing_rev) + 1
            persisted = profile.model_copy(
                update={
                    "rater_id": safe_id,
                    "revision": next_revision,
                    "updated_at": _utc_now_iso(),
                }
            )
            self._write_atomic_unlocked(safe_id, path, persisted)
            return persisted

    def update(
        self,
        rater_id: str,
        mutator: Callable[[RaterProfile], Optional[RaterProfile]],
        *,
        rater_id_display: Optional[str] = None,
    ) -> RaterProfile:
        """Perform an atomic, lock-protected read-modify-write update on a profile.

        Args:
            rater_id: Raw or sanitized rater identifier.
            mutator: Callback receiving the current :class:`RaterProfile`. May
                mutate it in place (returning ``None``) or return a replacement
                :class:`RaterProfile`.
            rater_id_display: Optional display name when initializing a new
                profile.

        Returns:
            Persisted :class:`RaterProfile` after bumping ``revision`` and
            ``updated_at``.
        """
        safe_id = sanitize_rater_id(rater_id)
        path = self.profile_path(safe_id)
        with self._locked(safe_id):
            current, existed_valid = self._read_unlocked(safe_id, path, rater_id_display=rater_id_display or rater_id)
            base_revision = current.revision if existed_valid else max(1, current.revision)
            mutated = mutator(current)
            updated = current if mutated is None else mutated

            next_revision = max(updated.revision, base_revision) + 1
            persisted = updated.model_copy(
                update={
                    "rater_id": safe_id,
                    "revision": next_revision,
                    "updated_at": _utc_now_iso(),
                }
            )
            self._write_atomic_unlocked(safe_id, path, persisted)
            return persisted


__all__ = ["RaterProfileStore", "sanitize_rater_id"]
