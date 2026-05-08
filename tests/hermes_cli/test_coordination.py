"""Tests for hermes_cli.coordination — multi-instance concurrency coordination.

Covers SessionRegistry, ClaimManager, and PendingQueue.
"""

import json
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from hermes_cli.coordination import ClaimManager, PendingQueue, SessionRegistry


# =========================================================================
# SessionRegistry
# =========================================================================


class TestSessionRegistry:
    """Session file lifecycle: register, deregister, list, sweep."""

    def test_register_creates_file(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        filepath = reg.register(platform="cli", profile="default")

        assert filepath.exists()
        data = json.loads(filepath.read_text())
        assert data["platform"] == "cli"
        assert data["pid"] == os.getpid()
        assert data["profile"] == "default"

    def test_deregister_removes_file(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        filepath = reg.register(platform="cli")
        assert filepath.exists()

        reg.deregister(filepath)
        assert not filepath.exists()

    def test_deregister_missing_file_is_noop(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        fake_path = tmp_path / "sessions" / "nonexistent.json"
        # Should not raise
        reg.deregister(fake_path)

    def test_list_sessions_returns_registered(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        reg.register(platform="cli")

        sessions = reg.list_sessions()
        assert len(sessions) == 1
        assert sessions[0]["platform"] == "cli"

    def test_sweep_stale_removes_dead_pid(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        # Create a session file with a PID that definitely doesn't exist
        dead_pid = 999999999
        filepath = tmp_path / "sessions" / f"cli-{dead_pid}.json"
        filepath.write_text(json.dumps({
            "pid": dead_pid,
            "start_time": time.time(),
            "platform": "cli",
            "profile": "default",
            "session_id": "test123",
            "last_active": "2026-01-01T00:00:00+00:00",
            "last_refreshed": None,
            "hermes_home": str(tmp_path),
        }))
        assert filepath.exists()

        reg.sweep_stale()
        assert not filepath.exists()

    def test_sweep_stale_keeps_alive_pid(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        # Register current PID — it's alive
        filepath = reg.register(platform="cli")

        reg.sweep_stale()
        assert filepath.exists()

    def test_sweep_stale_removes_corrupted_files(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        bad_file = tmp_path / "sessions" / "corrupt-0.json"
        bad_file.write_text("not valid json {{{")

        reg.sweep_stale()
        assert not bad_file.exists()

    def test_update_last_active(self, tmp_path):
        reg = SessionRegistry(str(tmp_path / "sessions"))
        filepath = reg.register(platform="cli")

        original = json.loads(filepath.read_text())
        original_ts = original["last_active"]

        # Small delay to ensure timestamp differs
        time.sleep(0.01)
        reg.update_last_active(filepath)

        updated = json.loads(filepath.read_text())
        assert updated["last_active"] != original_ts


# =========================================================================
# ClaimManager
# =========================================================================


class TestClaimManager:
    """Atomic claim file creation, release, and stale reclamation."""

    def test_acquire_claim_success(self, tmp_path):
        cm = ClaimManager(str(tmp_path / "claims"))
        success, data = cm.acquire_claim("proj-a", "build the thing", "cli-1")

        assert success is True
        assert data["project"] == "proj-a"
        assert data["task_summary"] == "build the thing"
        assert data["claimed_by"] == "cli-1"
        assert data["pid"] == os.getpid()

    def test_acquire_claim_duplicate_fails(self, tmp_path):
        cm = ClaimManager(str(tmp_path / "claims"))
        success1, _ = cm.acquire_claim("proj-a", "build the thing", "cli-1")
        assert success1 is True

        success2, existing = cm.acquire_claim("proj-a", "build the thing", "cli-2")
        assert success2 is False
        assert existing is not None
        assert existing["claimed_by"] == "cli-1"

    def test_release_claim_removes_file(self, tmp_path):
        cm = ClaimManager(str(tmp_path / "claims"))
        cm.acquire_claim("proj-a", "task-x", "cli-1")

        claim_files = list((tmp_path / "claims").glob("*.claim"))
        assert len(claim_files) == 1

        cm.release_claim("proj-a", "task-x")
        claim_files = list((tmp_path / "claims").glob("*.claim"))
        assert len(claim_files) == 0

    def test_stale_claim_reclaimed(self, tmp_path):
        cm = ClaimManager(str(tmp_path / "claims"))
        # Manually write a claim with a dead PID
        import hashlib
        task_hash = hashlib.sha256("proj-a:stale-task".encode()).hexdigest()[:12]
        claim_path = tmp_path / "claims" / f"{task_hash}.claim"
        claim_path.write_text(json.dumps({
            "task_hash": task_hash,
            "claimed_by": "dead-instance",
            "claimed_at": "2026-01-01T00:00:00+00:00",
            "project": "proj-a",
            "task_summary": "stale-task",
            "status": "dispatched",
            "pid": 999999999,  # Dead PID
        }))

        # Acquire should succeed because the owner PID is dead
        success, data = cm.acquire_claim("proj-a", "stale-task", "cli-new")
        assert success is True
        assert data["claimed_by"] == "cli-new"

    def test_list_claims(self, tmp_path):
        cm = ClaimManager(str(tmp_path / "claims"))
        cm.acquire_claim("proj-a", "task-1", "cli-1")
        cm.acquire_claim("proj-b", "task-2", "cli-1")

        claims = cm.list_claims()
        assert len(claims) == 2
        projects = {c["project"] for c in claims}
        assert projects == {"proj-a", "proj-b"}

    def test_different_tasks_get_different_claims(self, tmp_path):
        cm = ClaimManager(str(tmp_path / "claims"))
        s1, _ = cm.acquire_claim("proj-a", "task-1", "cli-1")
        s2, _ = cm.acquire_claim("proj-a", "task-2", "cli-1")

        assert s1 is True
        assert s2 is True
        assert len(cm.list_claims()) == 2


# =========================================================================
# PendingQueue
# =========================================================================


class TestPendingQueue:
    """Timestamped pending update file writes and processing."""

    def test_write_pending_creates_file(self, tmp_path):
        pq = PendingQueue(str(tmp_path / "pending"))
        filepath = pq.write_pending(
            target_file="/tmp/SHARED_STATE.md",
            operation="append",
            content="New task added",
        )

        assert filepath.exists()
        raw = filepath.read_text()
        assert "target: /tmp/SHARED_STATE.md" in raw
        assert "operation: append" in raw
        assert "New task added" in raw

    def test_process_pending_appends_content(self, tmp_path):
        pq = PendingQueue(str(tmp_path / "pending"))
        target = tmp_path / "target.md"
        target.write_text("# Existing content\n")

        pq.write_pending(
            target_file=str(target),
            operation="append",
            content="Appended line",
        )

        processed = pq.process_pending(str(target))
        assert processed == 1
        assert "Existing content" in target.read_text()
        assert "Appended line" in target.read_text()

    def test_process_pending_creates_target_if_missing(self, tmp_path):
        pq = PendingQueue(str(tmp_path / "pending"))
        target = tmp_path / "new_file.md"

        pq.write_pending(
            target_file=str(target),
            operation="append",
            content="Brand new content",
        )

        processed = pq.process_pending(str(target))
        assert processed == 1
        assert target.exists()
        assert "Brand new content" in target.read_text()

    def test_process_pending_filters_by_target(self, tmp_path):
        pq = PendingQueue(str(tmp_path / "pending"))
        target_a = tmp_path / "a.md"
        target_b = tmp_path / "b.md"
        target_a.write_text("")
        target_b.write_text("")

        pq.write_pending(str(target_a), "append", "for A")
        pq.write_pending(str(target_b), "append", "for B")

        processed = pq.process_pending(str(target_a))
        assert processed == 1
        # B's pending file should still exist
        remaining = list((tmp_path / "pending").glob("*.md"))
        assert len(remaining) == 1

    def test_process_pending_ordering(self, tmp_path):
        """Files are processed in timestamp order (lexicographic sort of filenames)."""
        pq = PendingQueue(str(tmp_path / "pending"))
        target = tmp_path / "ordered.md"
        target.write_text("")

        pq.write_pending(str(target), "append", "first", source="s1")
        time.sleep(0.01)  # Ensure distinct timestamps
        pq.write_pending(str(target), "append", "second", source="s2")
        time.sleep(0.01)
        pq.write_pending(str(target), "append", "third", source="s3")

        processed = pq.process_pending(str(target))
        assert processed == 3
        content = target.read_text()
        # Verify ordering: "first" appears before "second" before "third"
        assert content.index("first") < content.index("second") < content.index("third")

    def test_list_pending_all(self, tmp_path):
        pq = PendingQueue(str(tmp_path / "pending"))
        pq.write_pending("/tmp/a.md", "append", "content a")
        pq.write_pending("/tmp/b.md", "append", "content b")

        all_pending = pq.list_pending()
        assert len(all_pending) == 2

    def test_list_pending_filtered(self, tmp_path):
        pq = PendingQueue(str(tmp_path / "pending"))
        pq.write_pending("/tmp/a.md", "append", "content a")
        pq.write_pending("/tmp/b.md", "append", "content b")

        filtered = pq.list_pending("/tmp/a.md")
        assert len(filtered) == 1

    def test_process_pending_removes_files_after_processing(self, tmp_path):
        pq = PendingQueue(str(tmp_path / "pending"))
        target = tmp_path / "target.md"
        target.write_text("")

        pq.write_pending(str(target), "append", "data")
        assert len(list((tmp_path / "pending").glob("*.md"))) == 1

        pq.process_pending(str(target))
        assert len(list((tmp_path / "pending").glob("*.md"))) == 0
