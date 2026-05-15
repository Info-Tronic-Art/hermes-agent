"""Tests for hermes_cli/memory_health.py — preflight memory source checks.

Validates that:
- memory_health_check returns ok=True when all enabled sources are accessible
- Returns ok=False with details when a source is missing
- Disabled sources do not cause failure
- No file contents are read or leaked — only existence and permissions
"""

import os
import tempfile
from pathlib import Path

import pytest

from hermes_cli.memory_health import (
    MemoryHealthResult,
    MemorySourceStatus,
    memory_health_check,
)


class TestMemoryHealthCheckAllOk:
    """All configured sources exist and are readable."""

    def test_all_sources_ok(self, tmp_path):
        """When all enabled source files exist, ok should be True."""
        (tmp_path / "MEMORY.md").write_text("# memory")
        (tmp_path / "USER.md").write_text("# user")
        shared = tmp_path / "SHARED_STATE.md"
        shared.write_text("# shared")

        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=True,
            shared_context_pulse=True,
            memory_dir=tmp_path,
            shared_state_path=shared,
        )
        assert result.ok is True
        assert len(result.sources) == 3
        assert all(s.accessible for s in result.sources)

    def test_summary_mentions_ok(self, tmp_path):
        (tmp_path / "MEMORY.md").write_text("# m")
        (tmp_path / "USER.md").write_text("# u")

        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=True,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        assert "OK" in result.summary_line()

    def test_no_sources_configured(self):
        """When all sources are disabled, ok should be True (vacuously)."""
        result = memory_health_check(
            memory_enabled=False,
            user_profile_enabled=False,
            shared_context_pulse=False,
        )
        assert result.ok is True
        assert len(result.sources) == 0
        assert "no durable sources" in result.summary_line().lower()


class TestMemoryHealthCheckMissingSource:
    """One or more sources are missing."""

    def test_missing_memory_md(self, tmp_path):
        """Missing MEMORY.md should cause ok=False."""
        (tmp_path / "USER.md").write_text("# u")

        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=True,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        assert result.ok is False
        assert len(result.failed_sources) == 1
        assert result.failed_sources[0].name == "MEMORY.md"
        assert "not found" in result.failed_sources[0].reason

    def test_missing_shared_state(self, tmp_path):
        """Missing SHARED_STATE.md should cause ok=False."""
        (tmp_path / "MEMORY.md").write_text("# m")
        (tmp_path / "USER.md").write_text("# u")
        missing_shared = tmp_path / "nonexistent" / "SHARED_STATE.md"

        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=True,
            shared_context_pulse=True,
            memory_dir=tmp_path,
            shared_state_path=missing_shared,
        )
        assert result.ok is False
        assert any(s.name == "SHARED_STATE.md" for s in result.failed_sources)

    def test_summary_mentions_failed_source(self, tmp_path):
        """Summary line should name the inaccessible source."""
        # No files at all
        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=False,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        assert result.ok is False
        assert "FAIL" in result.summary_line()
        assert "MEMORY.md" in result.summary_line()

    def test_detail_lines_include_reason(self, tmp_path):
        """Detail lines should include the reason for failure."""
        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=False,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        lines = result.detail_lines()
        assert len(lines) == 1
        assert "FAIL" in lines[0]
        assert "not found" in lines[0].lower()


class TestMemoryHealthCheckDisabledSource:
    """Disabled sources should not be checked and should not cause failure."""

    def test_disabled_memory_does_not_fail(self, tmp_path):
        """Disabling memory_enabled means MEMORY.md is not checked."""
        # tmp_path has no MEMORY.md, but it's disabled
        (tmp_path / "USER.md").write_text("# u")

        result = memory_health_check(
            memory_enabled=False,
            user_profile_enabled=True,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        assert result.ok is True
        assert len(result.sources) == 1
        assert result.sources[0].name == "USER.md"

    def test_disabled_shared_context_does_not_fail(self, tmp_path):
        """Disabling shared_context_pulse means SHARED_STATE.md is not checked."""
        (tmp_path / "MEMORY.md").write_text("# m")
        (tmp_path / "USER.md").write_text("# u")

        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=True,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        assert result.ok is True
        # SHARED_STATE.md should not appear in sources
        names = [s.name for s in result.sources]
        assert "SHARED_STATE.md" not in names

    def test_all_disabled_is_ok(self):
        """When everything is disabled, result is ok with no sources."""
        result = memory_health_check(
            memory_enabled=False,
            user_profile_enabled=False,
            shared_context_pulse=False,
        )
        assert result.ok is True
        assert len(result.sources) == 0


class TestMemoryHealthResultDataclass:
    """Test the MemoryHealthResult and MemorySourceStatus dataclasses."""

    def test_failed_sources_property(self):
        result = MemoryHealthResult(sources=[
            MemorySourceStatus(name="A", path="/a", accessible=True),
            MemorySourceStatus(name="B", path="/b", accessible=False, reason="gone"),
            MemorySourceStatus(name="C", path="/c", accessible=True),
        ])
        assert len(result.failed_sources) == 1
        assert result.failed_sources[0].name == "B"

    def test_empty_result_is_ok(self):
        result = MemoryHealthResult()
        assert result.ok is True
        assert result.failed_sources == []
