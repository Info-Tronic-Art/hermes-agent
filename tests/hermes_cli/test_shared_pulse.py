"""Tests for hermes_cli.shared_pulse — SharedStatePulse change detection."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hermes_cli.shared_pulse import SharedStatePulse


class TestSharedStatePulse:
    def test_first_check_returns_none(self, tmp_path: Path) -> None:
        """First call with existing file returns None (baseline init)."""
        f = tmp_path / "SHARED_STATE.md"
        f.write_text("initial content", encoding="utf-8")
        pulse = SharedStatePulse(path=f)
        assert pulse.check() is None

    def test_unchanged_file_returns_none(self, tmp_path: Path) -> None:
        """Two consecutive calls with no modification return None on second."""
        f = tmp_path / "SHARED_STATE.md"
        f.write_text("stable content", encoding="utf-8")
        pulse = SharedStatePulse(path=f)
        pulse.check()  # baseline
        assert pulse.check() is None

    def test_changed_file_returns_note(self, tmp_path: Path) -> None:
        """After modifying file, check() returns a string containing the marker."""
        f = tmp_path / "SHARED_STATE.md"
        f.write_text("v1", encoding="utf-8")
        pulse = SharedStatePulse(path=f)
        pulse.check()  # baseline

        f.write_text("v2 — updated", encoding="utf-8")
        result = pulse.check()
        assert result is not None
        assert "SHARED STATE UPDATE" in result

    def test_missing_file_returns_none(self, tmp_path: Path) -> None:
        """File doesn't exist -> returns None."""
        f = tmp_path / "nonexistent.md"
        pulse = SharedStatePulse(path=f)
        assert pulse.check() is None

    def test_file_created_after_init_returns_note(self, tmp_path: Path) -> None:
        """File missing on first check, created before second -> returns note."""
        f = tmp_path / "SHARED_STATE.md"
        pulse = SharedStatePulse(path=f)
        pulse.check()  # file missing — returns None

        f.write_text("brand new content", encoding="utf-8")
        result = pulse.check()
        assert result is not None
        assert "SHARED STATE UPDATE" in result

    def test_note_contains_content(self, tmp_path: Path) -> None:
        """Returned note includes file content."""
        f = tmp_path / "SHARED_STATE.md"
        f.write_text("initial", encoding="utf-8")
        pulse = SharedStatePulse(path=f)
        pulse.check()  # baseline

        f.write_text("the canary content xyz123", encoding="utf-8")
        result = pulse.check()
        assert result is not None
        assert "the canary content xyz123" in result

    def test_note_truncates_large_content(self, tmp_path: Path) -> None:
        """Files >2000 chars truncated with marker."""
        f = tmp_path / "SHARED_STATE.md"
        f.write_text("setup", encoding="utf-8")
        pulse = SharedStatePulse(path=f)
        pulse.check()  # baseline

        big = "x" * 3000
        f.write_text(big, encoding="utf-8")
        result = pulse.check()
        assert result is not None
        assert "truncated" in result
        assert "1,000 chars" in result

    def test_custom_path(self, tmp_path: Path) -> None:
        """SharedStatePulse accepts custom path parameter."""
        custom = tmp_path / "custom" / "state.md"
        custom.parent.mkdir(parents=True)
        custom.write_text("custom content", encoding="utf-8")
        pulse = SharedStatePulse(path=custom)
        assert pulse._path == custom
        assert pulse.check() is None  # baseline

    def test_re_baseline_prevents_duplicate_note(self, tmp_path: Path) -> None:
        """After re_baseline(), a previously-changed file does not trigger a note."""
        f = tmp_path / "SHARED_STATE.md"
        f.write_text("v1", encoding="utf-8")
        pulse = SharedStatePulse(path=f)
        pulse.check()  # baseline

        f.write_text("v2 — updated by /refresh", encoding="utf-8")
        # Simulate /refresh having already injected the content:
        pulse.re_baseline()
        # Pulse should NOT fire — content was already injected
        assert pulse.check() is None

    def test_re_baseline_missing_file(self, tmp_path: Path) -> None:
        """re_baseline() on a missing file does not crash."""
        f = tmp_path / "nonexistent.md"
        pulse = SharedStatePulse(path=f)
        pulse.re_baseline()  # should not raise
        assert pulse.check() is None

    def test_re_baseline_allows_subsequent_changes(self, tmp_path: Path) -> None:
        """After re_baseline(), a NEW change still triggers a note."""
        f = tmp_path / "SHARED_STATE.md"
        f.write_text("v1", encoding="utf-8")
        pulse = SharedStatePulse(path=f)
        pulse.check()  # baseline

        f.write_text("v2 — injected by /refresh", encoding="utf-8")
        pulse.re_baseline()  # suppress this change

        f.write_text("v3 — genuinely new change", encoding="utf-8")
        result = pulse.check()
        assert result is not None
        assert "v3" in result

    def test_config_default_is_false(self) -> None:
        """Verify DEFAULT_CONFIG['agent']['shared_context_pulse'] is False."""
        from hermes_cli.config import DEFAULT_CONFIG
        assert DEFAULT_CONFIG["agent"]["shared_context_pulse"] is False
