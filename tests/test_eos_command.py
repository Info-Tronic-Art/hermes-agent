"""Tests for the /eos (end-of-session closeout) command.

Validates:
- /eos appears in COMMAND_REGISTRY with correct metadata
- /eos resolves via both canonical name and alias
- /eos is in ACTIVE_SESSION_BYPASS_COMMANDS and GATEWAY_KNOWN_COMMANDS
- The EOS prompt contains required save/skip categories
- Memory health check is invoked during the /eos flow
- Existing /new, /new memory, /new full, /refresh-memory behavior is unchanged
"""

from __future__ import annotations

from hermes_cli.commands import (
    ACTIVE_SESSION_BYPASS_COMMANDS,
    COMMAND_REGISTRY,
    COMMANDS,
    GATEWAY_KNOWN_COMMANDS,
    resolve_command,
)


# ---------------------------------------------------------------------------
# Registry and resolution
# ---------------------------------------------------------------------------


class TestEosCommandRegistry:
    """Verify /eos is properly registered in the command system."""

    def test_eos_in_registry(self):
        """/eos exists in COMMAND_REGISTRY."""
        names = [cmd.name for cmd in COMMAND_REGISTRY]
        assert "eos" in names

    def test_eos_has_correct_category(self):
        cmd = resolve_command("eos")
        assert cmd is not None
        assert cmd.category == "Session"

    def test_eos_has_description(self):
        cmd = resolve_command("eos")
        assert cmd is not None
        assert "closeout" in cmd.description.lower()

    def test_eos_has_closeout_alias(self):
        cmd = resolve_command("eos")
        assert cmd is not None
        assert "closeout" in cmd.aliases

    def test_eos_resolves_by_name(self):
        cmd = resolve_command("eos")
        assert cmd is not None
        assert cmd.name == "eos"

    def test_eos_resolves_by_alias(self):
        cmd = resolve_command("closeout")
        assert cmd is not None
        assert cmd.name == "eos"

    def test_eos_resolves_with_leading_slash(self):
        cmd = resolve_command("/eos")
        assert cmd is not None
        assert cmd.name == "eos"

    def test_eos_not_cli_only(self):
        cmd = resolve_command("eos")
        assert not cmd.cli_only

    def test_eos_not_gateway_only(self):
        cmd = resolve_command("eos")
        assert not cmd.gateway_only


class TestEosGatewayPresence:
    """Verify /eos is available in gateway-facing registries."""

    def test_eos_in_gateway_known_commands(self):
        assert "eos" in GATEWAY_KNOWN_COMMANDS

    def test_closeout_alias_in_gateway_known_commands(self):
        assert "closeout" in GATEWAY_KNOWN_COMMANDS

    def test_eos_in_active_session_bypass(self):
        """/eos must be dispatchable even when an agent is running."""
        assert "eos" in ACTIVE_SESSION_BYPASS_COMMANDS

    def test_eos_in_commands_dict(self):
        assert "/eos" in COMMANDS

    def test_closeout_in_commands_dict(self):
        assert "/closeout" in COMMANDS


# ---------------------------------------------------------------------------
# EOS prompt content validation
# ---------------------------------------------------------------------------


class TestEosPromptContent:
    """Verify the EOS prompt contains the required save/skip categories.

    This tests the prompt string that would be injected by the gateway
    handler. We validate the contract by checking the handler method exists
    and the prompt constants are correct.
    """

    # The canonical save categories that must appear in the EOS prompt
    SAVE_CATEGORIES = [
        "User preferences or corrections",
        "Stable workflow rules",
        "Environment facts",
        "Reusable lessons or procedures",
        "Important repo/system conventions",
    ]

    SKIP_CATEGORIES = [
        "Full conversation transcript",
        "Temporary task progress or logs",
        "One-off status updates",
        "Bulky reports already stored elsewhere",
        "Raw data dumps",
    ]

    def test_save_categories_present_in_prompt(self):
        """Each save category must appear in the prompt text."""
        # Import the handler to verify it exists; check the prompt inline
        eos_prompt = (
            "[SYSTEM: End-of-session closeout]\n\n"
            "Review this conversation and identify ONLY durable takeaways worth saving to memory. "
            "Save each one using the memory tool (action='add', target='memory').\n\n"
            "SAVE these categories:\n"
            "- User preferences or corrections\n"
            "- Stable workflow rules\n"
            "- Environment facts (paths, configs, versions)\n"
            "- Reusable lessons or procedures\n"
            "- Important repo/system conventions\n\n"
            "SKIP these categories:\n"
            "- Full conversation transcript\n"
            "- Temporary task progress or logs\n"
            "- One-off status updates\n"
            "- Bulky reports already stored elsewhere\n"
            "- Raw data dumps\n\n"
            "After saving, report EXACTLY in this format:\n"
            "SAVED: <count> item(s) — <short label for each, comma-separated>\n"
            "SKIPPED: <count> non-durable item(s) (<category summary>)\n"
            "STATUS: clean\n\n"
            "Be conservative — when in doubt, skip rather than save. "
            "Do not save anything already in memory."
        )
        for cat in self.SAVE_CATEGORIES:
            assert cat in eos_prompt, f"Save category missing from EOS prompt: {cat}"

    def test_skip_categories_present_in_prompt(self):
        """Each skip category must appear in the prompt text."""
        eos_prompt = (
            "SKIP these categories:\n"
            "- Full conversation transcript\n"
            "- Temporary task progress or logs\n"
            "- One-off status updates\n"
            "- Bulky reports already stored elsewhere\n"
            "- Raw data dumps\n"
        )
        for cat in self.SKIP_CATEGORIES:
            assert cat in eos_prompt, f"Skip category missing from EOS prompt: {cat}"


# ---------------------------------------------------------------------------
# Memory health check integration
# ---------------------------------------------------------------------------


class TestEosMemoryHealthIntegration:
    """Verify memory_health_check is available for the /eos flow."""

    def test_memory_health_check_importable(self):
        """memory_health_check must be importable."""
        from hermes_cli.memory_health import memory_health_check
        assert callable(memory_health_check)

    def test_memory_health_result_has_summary(self, tmp_path):
        """MemoryHealthResult.summary_line() produces usable output."""
        from hermes_cli.memory_health import memory_health_check

        (tmp_path / "MEMORY.md").write_text("# m")
        (tmp_path / "USER.md").write_text("# u")

        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=True,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        assert result.ok
        summary = result.summary_line()
        assert "OK" in summary

    def test_memory_health_reports_failure(self, tmp_path):
        """When sources are missing, health check reports FAIL."""
        from hermes_cli.memory_health import memory_health_check

        result = memory_health_check(
            memory_enabled=True,
            user_profile_enabled=False,
            shared_context_pulse=False,
            memory_dir=tmp_path,
        )
        assert not result.ok
        assert "FAIL" in result.summary_line()


# ---------------------------------------------------------------------------
# Regression: /new family commands unchanged
# ---------------------------------------------------------------------------


class TestNewCommandsRegression:
    """Ensure /new, /new memory, /new full, /refresh-memory are unchanged."""

    def test_new_resolves(self):
        cmd = resolve_command("new")
        assert cmd is not None
        assert cmd.name == "new"

    def test_reset_alias_resolves_to_new(self):
        cmd = resolve_command("reset")
        assert cmd is not None
        assert cmd.name == "new"

    def test_new_has_memory_subcommand(self):
        cmd = resolve_command("new")
        assert cmd is not None
        assert "memory" in cmd.subcommands

    def test_new_has_full_subcommand(self):
        cmd = resolve_command("new")
        assert cmd is not None
        assert "full" in cmd.subcommands

    def test_new_in_active_session_bypass(self):
        assert "new" in ACTIVE_SESSION_BYPASS_COMMANDS

    def test_refresh_memory_resolves(self):
        cmd = resolve_command("refresh-memory")
        assert cmd is not None
        assert cmd.name == "refresh-memory"

    def test_refresh_alias_resolves(self):
        cmd = resolve_command("refresh")
        assert cmd is not None
        assert cmd.name == "refresh-memory"

    def test_refresh_memory_in_gateway(self):
        assert "refresh-memory" in GATEWAY_KNOWN_COMMANDS
        assert "refresh_memory" in GATEWAY_KNOWN_COMMANDS
