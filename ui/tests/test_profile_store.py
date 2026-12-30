"""Unit tests for ``sanitize_rater_id`` and atomic ``RaterProfileStore``."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from gamification.profile_store import RaterProfileStore, sanitize_rater_id
from models.gamification_models import RaterProfile

pytestmark = pytest.mark.unit


class TestSanitizeRaterId:
    """Tests for rater ID path-safety validation and normalization."""

    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("alice", "alice"),
            ("rater_01", "rater_01"),
            ("sub-A1.b", "sub-A1.b"),
            ("  Alice Smith  ", "Alice_Smith"),
            ("Dr. Jane Doe", "Dr._Jane_Doe"),
            (".hidden_name", "hidden_name"),
            ("a" * 100, "a" * 64),
        ],
    )
    def test_valid_rater_ids_sanitized(self, raw: str, expected: str):
        assert sanitize_rater_id(raw) == expected

    @pytest.mark.parametrize(
        "bad_id",
        [
            "",
            "   ",
            ".",
            "..",
            "../etc/passwd",
            "..\\windows\\system32",
            "foo/bar",
            "foo\\bar",
            "a..b",
            "alice\x00bob",
            "!!!",
            "___",
            None,
            123,
        ],
    )
    def test_forbidden_and_empty_rater_ids_rejected(self, bad_id):
        with pytest.raises(ValueError):
            sanitize_rater_id(bad_id)  # type: ignore[arg-type]


class TestRaterProfileStore:
    """Tests for atomic persistence, locking, revision bumping, and corrupt-JSON recovery."""

    def test_for_output_dir_path_layout(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)
        assert store.base_dir == (tmp_path / "gamification" / "profiles").resolve()
        assert store.profile_path("alice") == store.base_dir / "alice.json"

    def test_load_missing_returns_clean_default_without_writing(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)
        profile = store.load("Alice Smith")

        assert profile.rater_id == "Alice_Smith"
        assert profile.rater_id_display == "Alice Smith"
        assert profile.revision == 1
        assert profile.arcade.active_arcade_tier == 0
        assert not store.exists("Alice Smith")
        assert store.list_profiles() == []

    def test_save_and_reload_bumps_revision_atomically(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)
        profile = store.load("alice")
        profile.preferences.panel_ratio = 0.45
        profile.preferences.policy = "non_violent"
        profile.calibration.calibration_score = 120
        profile.arcade.coins = 450
        profile.arcade.max_unlocked_tier = 2
        profile.arcade.demotion_steps = 1

        saved1 = store.save(profile)
        assert saved1.revision == 2
        assert store.exists("alice")
        assert store.list_profiles() == ["alice"]

        # Verify no leftover .tmp files exist after atomic replace
        tmp_files = [p for p in store.base_dir.iterdir() if p.name.endswith(".tmp")]
        assert tmp_files == []

        reloaded = store.load("alice")
        assert reloaded.revision == 2
        assert reloaded.preferences.panel_ratio == pytest.approx(0.45)
        assert reloaded.preferences.policy == "non_violent"
        assert reloaded.calibration.calibration_score == 120
        assert reloaded.arcade.coins == 450
        assert reloaded.arcade.active_arcade_tier == 1

        saved2 = store.save(reloaded)
        assert saved2.revision == 3
        assert store.load("alice").revision == 3

    def test_atomic_write_invokes_fsync_and_os_replace_and_cleans_tmp_on_failure(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)
        initial = store.save(RaterProfile(rater_id="alice", total_real_scans_rated=5))
        assert initial.revision == 2

        fsync_calls: list[int] = []
        replace_calls: list[tuple[Path, Path]] = []
        real_fsync = os.fsync
        real_replace = os.replace

        def _tracking_fsync(fd: int) -> None:
            fsync_calls.append(fd)
            real_fsync(fd)

        def _tracking_replace(src, dst) -> None:
            replace_calls.append((Path(src), Path(dst)))
            real_replace(src, dst)

        with (
            patch("gamification.profile_store.os.fsync", side_effect=_tracking_fsync),
            patch("gamification.profile_store.os.replace", side_effect=_tracking_replace),
        ):
            updated = store.save(initial.model_copy(update={"total_real_scans_rated": 6}))

        assert updated.revision == 3
        assert len(fsync_calls) >= 1
        assert len(replace_calls) == 1
        assert replace_calls[0][0].name.endswith(".tmp")
        assert replace_calls[0][1] == store.profile_path("alice")

        # Simulated os.replace failure cleans up temp file and preserves prior valid JSON
        with patch("gamification.profile_store.os.replace", side_effect=OSError("disk full")):
            with pytest.raises(OSError, match="disk full"):
                store.save(updated.model_copy(update={"total_real_scans_rated": 99}))

        assert [p for p in store.base_dir.iterdir() if p.name.endswith(".tmp")] == []
        persisted = store.load("alice")
        assert persisted.revision == 3
        assert persisted.total_real_scans_rated == 6

    def test_posix_flock_acquired_and_released(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)
        flock_ops: list[int] = []

        import fcntl as real_fcntl

        real_flock = real_fcntl.flock

        def _tracking_flock(fd: int, op: int) -> None:
            flock_ops.append(op)
            real_flock(fd, op)

        with patch("gamification.profile_store.fcntl.flock", side_effect=_tracking_flock):
            store.save(RaterProfile(rater_id="alice"))
            store.load("alice")

        assert flock_ops == [
            real_fcntl.LOCK_EX,
            real_fcntl.LOCK_UN,
            real_fcntl.LOCK_EX,
            real_fcntl.LOCK_UN,
        ]

    def test_corrupt_json_backed_up_and_recovered_cleanly(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)
        store.base_dir.mkdir(parents=True, exist_ok=True)
        path = store.profile_path("alice")
        corrupt_payload = '{"schema_version": "1.0", "rater_id": "alice", broken'
        path.write_text(corrupt_payload, encoding="utf-8")

        recovered = store.load("alice", rater_id_display="Alice")
        assert recovered.rater_id == "alice"
        assert recovered.rater_id_display == "Alice"
        assert recovered.revision == 1
        assert recovered.arcade.coins == 0
        assert not path.exists()

        backup = store.last_corrupt_backup
        assert backup is not None
        assert backup.exists()
        assert backup.name.startswith("alice.json.corrupt.")
        assert backup.read_text(encoding="utf-8") == corrupt_payload

        # Schema-invalid JSON also triggers backup + clean recovery
        schema_bad = json.dumps({"schema_version": "1.0", "rater_id": "../evil", "revision": "bad"})
        path.write_text(schema_bad, encoding="utf-8")
        recovered2 = store.load("alice")
        assert recovered2.rater_id == "alice"
        assert store.last_corrupt_backup is not None
        assert store.last_corrupt_backup != backup
        assert store.last_corrupt_backup.read_text(encoding="utf-8") == schema_bad

        # Backups are ignored by list_profiles
        assert store.list_profiles() == []

        # Saving after recovery produces a valid profile again
        saved = store.save(recovered2)
        assert saved.revision == 2
        assert store.list_profiles() == ["alice"]

    def test_update_atomic_read_modify_write_and_concurrency(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)

        # In-place mutator
        p1 = store.update("alice", lambda p: setattr(p.arcade, "coins", p.arcade.coins + 25))
        assert p1.arcade.coins == 25
        assert p1.revision == 2

        # Replacement mutator
        p2 = store.update("alice", lambda p: p.model_copy(update={"total_sessions": p.total_sessions + 1}))
        assert p2.total_sessions == 1
        assert p2.revision == 3

        # Concurrent updates under flock must never lose increments
        def _add_coin(_idx: int) -> None:
            def _mut(prof: RaterProfile) -> None:
                prof.arcade.coins += 10
                prof.total_real_scans_rated += 1

            store.update("bob", _mut)

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(_add_coin, range(24)))

        final_bob = store.load("bob")
        assert final_bob.total_real_scans_rated == 24
        assert final_bob.arcade.coins == 240
        assert final_bob.revision == 25

    def test_path_traversal_blocked_on_all_store_methods(self, tmp_path: Path):
        store = RaterProfileStore.for_output_dir(tmp_path)
        for bad in ("../outside", "a/b", "a\\b", "..", ""):
            with pytest.raises(ValueError):
                store.profile_path(bad)
            with pytest.raises(ValueError):
                store.load(bad)
            with pytest.raises(ValueError):
                store.update(bad, lambda p: p)
