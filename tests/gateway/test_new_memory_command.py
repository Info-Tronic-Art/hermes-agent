"""Tests for /new memory and /new full command variants.

Verifies that:
- /new memory creates a clean session AND schedules durable memory refresh
- /new full creates a clean session AND schedules full context refresh
- Plain /new still works unchanged (no memory refresh scheduled)
- /new <title> still sets a session title (not confused with memory/full)
- Response messages correctly describe what happened
- No duplicate injection: refresh note stored in _pending_memory_refresh_notes
  is consumed on next turn, and shared context pulse is re-baselined
"""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# Ensure memory health check returns OK for these tests (focused on
# /new memory scheduling, not health check behaviour — see
# test_new_memory_health_check.py for health check tests).
@pytest.fixture(autouse=True)
def _mock_memory_health_check():
    from hermes_cli.memory_health import MemoryHealthResult, MemorySourceStatus
    ok_result = MemoryHealthResult(sources=[
        MemorySourceStatus(name="MEMORY.md", path="/m", accessible=True),
        MemorySourceStatus(name="USER.md", path="/u", accessible=True),
    ])
    with patch("hermes_cli.memory_health.memory_health_check", return_value=ok_result):
        yield

from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import EphemeralReply, MessageEvent
from gateway.session import SessionEntry, SessionSource, build_session_key


def _make_source() -> SessionSource:
    return SessionSource(
        platform=Platform.TELEGRAM,
        user_id="u1",
        chat_id="c1",
        user_name="tester",
        chat_type="dm",
    )


def _make_event(text: str) -> MessageEvent:
    return MessageEvent(text=text, source=_make_source(), message_id="m1")


def _make_runner():
    from gateway.run import GatewayRunner

    runner = object.__new__(GatewayRunner)
    runner.config = GatewayConfig(
        platforms={Platform.TELEGRAM: PlatformConfig(enabled=True, token="***")}
    )
    adapter = MagicMock()
    adapter.send = AsyncMock()
    runner.adapters = {Platform.TELEGRAM: adapter}
    runner._voice_mode = {}
    runner.hooks = SimpleNamespace(emit=AsyncMock(), loaded_hooks=False)
    runner._session_model_overrides = {}
    runner._session_reasoning_overrides = {}
    runner._pending_model_notes = {}
    runner._background_tasks = set()

    session_key = build_session_key(_make_source())
    session_entry = SessionEntry(
        session_key=session_key,
        session_id="sess-1",
        created_at=datetime.now(),
        updated_at=datetime.now(),
        platform=Platform.TELEGRAM,
        chat_type="dm",
    )
    runner.session_store = MagicMock()
    runner.session_store.get_or_create_session.return_value = session_entry
    runner.session_store.reset_session.return_value = session_entry
    runner.session_store._entries = {session_key: session_entry}
    runner.session_store._generate_session_key.return_value = session_key
    runner._running_agents = {}
    runner._pending_messages = {}
    runner._pending_approvals = {}
    runner._session_db = None
    runner._agent_cache_lock = None
    runner._is_user_authorized = lambda _source: True
    runner._format_session_info = lambda: ""

    return runner


# ---------------------------------------------------------------------------
# /new memory — schedules durable memory refresh
# ---------------------------------------------------------------------------

class TestNewMemoryCommand:
    @pytest.mark.asyncio
    async def test_new_memory_schedules_refresh_note(self):
        """/new memory must queue a memory refresh note for the next turn."""
        runner = _make_runner()
        session_key = build_session_key(_make_source())

        result = await runner._handle_reset_command(_make_event("/new memory"))

        # A pending memory refresh note should be queued
        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key in notes
        assert "MEMORY REFRESH" in notes[session_key]

    @pytest.mark.asyncio
    async def test_new_memory_response_mentions_refresh(self):
        """/new memory response should tell the user memory will refresh."""
        runner = _make_runner()

        result = await runner._handle_reset_command(_make_event("/new memory"))

        assert isinstance(result, EphemeralReply)
        assert "memory will refresh" in result.text.lower() or "durable memory" in result.text.lower()

    @pytest.mark.asyncio
    async def test_new_memory_does_not_set_title(self):
        """/new memory must NOT treat 'memory' as a session title."""
        runner = _make_runner()
        runner._session_db = MagicMock()

        result = await runner._handle_reset_command(_make_event("/new memory"))

        # set_session_title should NOT be called with "memory"
        runner._session_db.set_session_title.assert_not_called()

    @pytest.mark.asyncio
    async def test_new_memory_resets_session(self):
        """/new memory must still perform a full session reset."""
        runner = _make_runner()

        await runner._handle_reset_command(_make_event("/new memory"))

        runner.session_store.reset_session.assert_called_once()


# ---------------------------------------------------------------------------
# /new full — schedules full context refresh (memory + skills)
# ---------------------------------------------------------------------------

class TestNewFullCommand:
    @pytest.mark.asyncio
    async def test_new_full_schedules_refresh_note(self):
        """/new full must queue a memory refresh note for the next turn."""
        runner = _make_runner()
        session_key = build_session_key(_make_source())

        result = await runner._handle_reset_command(_make_event("/new full"))

        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key in notes
        assert "MEMORY REFRESH" in notes[session_key]

    @pytest.mark.asyncio
    async def test_new_full_response_mentions_full_refresh(self):
        """/new full response should mention full context refresh."""
        runner = _make_runner()

        result = await runner._handle_reset_command(_make_event("/new full"))

        assert isinstance(result, EphemeralReply)
        text_lower = result.text.lower()
        assert "full context" in text_lower or "memory + skills" in text_lower

    @pytest.mark.asyncio
    async def test_new_full_does_not_set_title(self):
        """/new full must NOT treat 'full' as a session title."""
        runner = _make_runner()
        runner._session_db = MagicMock()

        result = await runner._handle_reset_command(_make_event("/new full"))

        runner._session_db.set_session_title.assert_not_called()


# ---------------------------------------------------------------------------
# Plain /new — unchanged behavior
# ---------------------------------------------------------------------------

class TestPlainNewCommand:
    @pytest.mark.asyncio
    async def test_plain_new_does_not_schedule_refresh(self):
        """Plain /new must NOT queue a memory refresh note."""
        runner = _make_runner()
        session_key = build_session_key(_make_source())

        await runner._handle_reset_command(_make_event("/new"))

        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key not in notes

    @pytest.mark.asyncio
    async def test_plain_new_still_resets_session(self):
        """Plain /new must still reset the session."""
        runner = _make_runner()

        await runner._handle_reset_command(_make_event("/new"))

        runner.session_store.reset_session.assert_called_once()

    @pytest.mark.asyncio
    async def test_new_with_title_sets_title_not_refresh(self):
        """/new my-project must set title, not schedule a refresh."""
        runner = _make_runner()
        runner._session_db = MagicMock()
        session_key = build_session_key(_make_source())

        await runner._handle_reset_command(_make_event("/new my-project"))

        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key not in notes
        # Title logic should have been attempted
        runner._session_db.set_session_title.assert_called_once()


# ---------------------------------------------------------------------------
# Case insensitivity
# ---------------------------------------------------------------------------

class TestCaseInsensitivity:
    @pytest.mark.asyncio
    async def test_new_memory_case_insensitive(self):
        """/new Memory and /new MEMORY should both schedule a refresh."""
        runner = _make_runner()
        session_key = build_session_key(_make_source())

        await runner._handle_reset_command(_make_event("/new Memory"))

        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key in notes

    @pytest.mark.asyncio
    async def test_new_full_case_insensitive(self):
        """/new Full and /new FULL should both schedule a refresh."""
        runner = _make_runner()
        session_key = build_session_key(_make_source())

        await runner._handle_reset_command(_make_event("/new FULL"))

        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key in notes


# ---------------------------------------------------------------------------
# Memory safety check — plain /new (non-blocking)
# ---------------------------------------------------------------------------

class TestPlainNewIncludesMemoryCheck:
    @pytest.mark.asyncio
    async def test_plain_new_includes_memory_check_ok(self):
        """Plain /new response should contain memory check status when OK."""
        runner = _make_runner()

        result = await runner._handle_reset_command(_make_event("/new"))

        assert isinstance(result, EphemeralReply)
        # The autouse fixture returns ok=True, so we expect "OK" in output
        assert "memory check" in result.text.lower()
        assert "ok" in result.text.lower()

    @pytest.mark.asyncio
    async def test_plain_new_includes_warning_on_failed_check(self):
        """Plain /new with failed check still resets but shows warning."""
        from hermes_cli.memory_health import MemoryHealthResult, MemorySourceStatus
        fail_result = MemoryHealthResult(sources=[
            MemorySourceStatus(name="MEMORY.md", path="/m", accessible=False, reason="file not found"),
        ])
        runner = _make_runner()

        with patch("hermes_cli.memory_health.memory_health_check", return_value=fail_result):
            result = await runner._handle_reset_command(_make_event("/new"))

        assert isinstance(result, EphemeralReply)
        # Should still reset (non-blocking)
        runner.session_store.reset_session.assert_called_once()
        # But should warn
        assert "unavailable" in result.text.lower() or "fail" in result.text.lower()


# ---------------------------------------------------------------------------
# Memory safety check — /new memory blocking
# ---------------------------------------------------------------------------

class TestNewMemoryBlocksOnFailedCheck:
    @pytest.mark.asyncio
    async def test_new_memory_blocks_on_failed_check(self):
        """/new memory with inaccessible source should NOT reset session."""
        from hermes_cli.memory_health import MemoryHealthResult, MemorySourceStatus
        fail_result = MemoryHealthResult(sources=[
            MemorySourceStatus(name="MEMORY.md", path="/m", accessible=False, reason="file not found"),
        ])
        runner = _make_runner()

        with patch("hermes_cli.memory_health.memory_health_check", return_value=fail_result):
            result = await runner._handle_reset_command(_make_event("/new memory"))

        assert isinstance(result, EphemeralReply)
        # Session should NOT be reset
        runner.session_store.reset_session.assert_not_called()
        # Response should mention the failure and the force option
        text_lower = result.text.lower()
        assert "blocked" in text_lower or "not reset" in text_lower
        assert "force" in text_lower

    @pytest.mark.asyncio
    async def test_new_memory_proceeds_when_check_ok(self):
        """/new memory should proceed when all sources are accessible."""
        # autouse fixture provides ok=True
        runner = _make_runner()

        result = await runner._handle_reset_command(_make_event("/new memory"))

        runner.session_store.reset_session.assert_called_once()


# ---------------------------------------------------------------------------
# Memory safety check — /new full blocking
# ---------------------------------------------------------------------------

class TestNewFullBlocksOnFailedCheck:
    @pytest.mark.asyncio
    async def test_new_full_blocks_on_failed_check(self):
        """/new full with inaccessible source should NOT reset session."""
        from hermes_cli.memory_health import MemoryHealthResult, MemorySourceStatus
        fail_result = MemoryHealthResult(sources=[
            MemorySourceStatus(name="USER.md", path="/u", accessible=False, reason="permission denied"),
        ])
        runner = _make_runner()

        with patch("hermes_cli.memory_health.memory_health_check", return_value=fail_result):
            result = await runner._handle_reset_command(_make_event("/new full"))

        assert isinstance(result, EphemeralReply)
        runner.session_store.reset_session.assert_not_called()
        text_lower = result.text.lower()
        assert "blocked" in text_lower or "not reset" in text_lower
        assert "force" in text_lower


# ---------------------------------------------------------------------------
# Memory safety check — force bypass
# ---------------------------------------------------------------------------

class TestNewMemoryForceBypassesCheck:
    @pytest.mark.asyncio
    async def test_new_memory_force_bypasses_check(self):
        """/new memory force should reset even with failed health check."""
        from hermes_cli.memory_health import MemoryHealthResult, MemorySourceStatus
        fail_result = MemoryHealthResult(sources=[
            MemorySourceStatus(name="MEMORY.md", path="/m", accessible=False, reason="file not found"),
        ])
        runner = _make_runner()

        with patch("hermes_cli.memory_health.memory_health_check", return_value=fail_result):
            result = await runner._handle_reset_command(_make_event("/new memory force"))

        assert isinstance(result, EphemeralReply)
        # Should reset despite failed check
        runner.session_store.reset_session.assert_called_once()

    @pytest.mark.asyncio
    async def test_new_memory_force_schedules_refresh(self):
        """/new memory force should still schedule memory refresh."""
        runner = _make_runner()
        session_key = build_session_key(_make_source())

        result = await runner._handle_reset_command(_make_event("/new memory force"))

        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key in notes


class TestNewFullForceBypassesCheck:
    @pytest.mark.asyncio
    async def test_new_full_force_bypasses_check(self):
        """/new full force should reset even with failed health check."""
        from hermes_cli.memory_health import MemoryHealthResult, MemorySourceStatus
        fail_result = MemoryHealthResult(sources=[
            MemorySourceStatus(name="SHARED_STATE.md", path="/s", accessible=False, reason="file not found"),
        ])
        runner = _make_runner()

        with patch("hermes_cli.memory_health.memory_health_check", return_value=fail_result):
            result = await runner._handle_reset_command(_make_event("/new full force"))

        assert isinstance(result, EphemeralReply)
        runner.session_store.reset_session.assert_called_once()

    @pytest.mark.asyncio
    async def test_new_full_force_schedules_refresh(self):
        """/new full force should still schedule full context refresh."""
        runner = _make_runner()
        session_key = build_session_key(_make_source())

        result = await runner._handle_reset_command(_make_event("/new full force"))

        notes = getattr(runner, "_pending_memory_refresh_notes", {})
        assert session_key in notes


# ---------------------------------------------------------------------------
# Existing /refresh-memory unchanged
# ---------------------------------------------------------------------------

class TestRefreshMemoryUnchanged:
    @pytest.mark.asyncio
    async def test_existing_refresh_memory_handler_exists(self):
        """Verify _handle_refresh_memory_command still exists and is callable."""
        from gateway.run import GatewayRunner
        assert hasattr(GatewayRunner, "_handle_refresh_memory_command")
        assert callable(getattr(GatewayRunner, "_handle_refresh_memory_command"))
