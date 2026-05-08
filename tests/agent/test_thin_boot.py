"""Tests for thin boot prompt assembly (Phase 3).

Covers: names_only skills mode, shared state summary, thin prompt sizing,
and backward compatibility of full boot mode.
"""

import os
import textwrap
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from agent.prompt_builder import (
    build_skills_system_prompt,
    build_thin_system_prompt,
    load_shared_state_summary,
    load_soul_thin_md,
    HARMONY_DISPATCHER_STUB,
)


# =========================================================================
# names_only skills prompt
# =========================================================================


class TestNamesOnlySkillsPrompt:
    """build_skills_system_prompt(names_only=True) returns a flat name list."""

    def _skill_patches(self, tmp_path, skills_dir):
        """Common patch context for skills tests."""
        from contextlib import ExitStack
        stack = ExitStack()
        stack.enter_context(patch("agent.prompt_builder.get_skills_dir", return_value=skills_dir))
        stack.enter_context(patch("agent.prompt_builder.get_all_skills_dirs", return_value=[skills_dir]))
        stack.enter_context(patch("agent.prompt_builder.get_disabled_skill_names", return_value=set()))
        stack.enter_context(patch("agent.prompt_builder._load_skills_snapshot", return_value=None))
        stack.enter_context(patch("agent.prompt_builder._write_skills_snapshot"))
        stack.enter_context(patch("agent.prompt_builder._skills_prompt_snapshot_path", return_value=tmp_path / "snap.json"))
        stack.enter_context(patch("gateway.session_context.get_session_env", return_value=""))
        stack.enter_context(patch.dict("agent.prompt_builder._SKILLS_PROMPT_CACHE", {}, clear=True))
        return stack

    def test_names_only_returns_flat_list(self, tmp_path):
        """When skills exist, names_only mode returns 'Available skills: ...'."""
        skills_dir = tmp_path / "skills"
        for skill_name in ("git-helper", "code-review"):
            skill_dir = skills_dir / skill_name
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                f"---\nname: {skill_name}\ndescription: A test skill\n---\nContent"
            )

        with self._skill_patches(tmp_path, skills_dir):
            result = build_skills_system_prompt(names_only=True)

        assert result.startswith("Available skills:")
        assert "code-review" in result
        assert "git-helper" in result
        # Should NOT contain the full description block
        assert "## Skills (mandatory)" not in result
        assert "<available_skills>" not in result

    def test_names_only_empty_when_no_skills(self, tmp_path):
        """When no skills exist, names_only returns empty string."""
        empty_dir = tmp_path / "skills"
        empty_dir.mkdir()

        with self._skill_patches(tmp_path, empty_dir):
            result = build_skills_system_prompt(names_only=True)

        assert result == ""

    def test_names_only_false_returns_full_prompt(self, tmp_path):
        """names_only=False (default) still produces the full categorized prompt."""
        skills_dir = tmp_path / "skills"
        skill_dir = skills_dir / "test-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: test-skill\ndescription: A test skill\n---\nContent"
        )

        with self._skill_patches(tmp_path, skills_dir):
            result = build_skills_system_prompt(names_only=False)

        assert "## Skills (mandatory)" in result
        assert "<available_skills>" in result
        assert "test-skill" in result


# =========================================================================
# Shared state summary
# =========================================================================


class TestSharedStateSummary:
    def test_missing_file_returns_empty(self, tmp_path):
        """Returns empty string when SHARED_STATE.md doesn't exist."""
        result = load_shared_state_summary(str(tmp_path / "nonexistent.md"))
        assert result == ""

    def test_extracts_active_tasks(self, tmp_path):
        """Extracts the Active Tasks section."""
        state_file = tmp_path / "SHARED_STATE.md"
        state_file.write_text(textwrap.dedent("""\
            # SHARED STATE
            ## Active Tasks
            | Task | Status |
            |------|--------|
            | Port API | in-progress |
            ## Completed Today
            Nothing yet.
            ## Blocked Items
            - Waiting on API key
        """))
        result = load_shared_state_summary(str(state_file))
        assert "Active Tasks" in result
        assert "Port API" in result
        assert "Blocked Items" in result
        assert "Waiting on API key" in result
        # Should NOT include Completed Today
        assert "Nothing yet" not in result

    def test_truncation_to_500_chars(self, tmp_path):
        """Summary is truncated to 500 characters."""
        state_file = tmp_path / "SHARED_STATE.md"
        # Create a very long Active Tasks section
        long_tasks = "| Task-{i} | status |\n" * 100
        state_file.write_text(f"## Active Tasks\n{long_tasks}\n## Other\nstuff")
        result = load_shared_state_summary(str(state_file))
        # The summary part (inside "## Current State\n") should be <= 500 chars
        # but the full result includes the header
        summary_start = result.find("## Current State\n") + len("## Current State\n")
        summary_body = result[summary_start:]
        assert len(summary_body) <= 500

    def test_empty_sections_return_empty(self, tmp_path):
        """Returns empty when no Active Tasks or Blocked Items sections exist."""
        state_file = tmp_path / "SHARED_STATE.md"
        state_file.write_text("# State\n## Other Section\nsome content")
        result = load_shared_state_summary(str(state_file))
        assert result == ""


# =========================================================================
# Thin boot prompt assembly
# =========================================================================


class TestThinBootPrompt:
    def test_thin_prompt_under_5k_tokens(self, tmp_path):
        """Thin boot prompt should be under ~5K tokens (estimated at chars/4)."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text(
            "# Hermes — Lightweight Intent Router\n\n"
            "You are Hermes in thin mode.\n\n"
            "## Available Skills\n{skill_names}"
        )

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value="Available skills: git-helper, code-review"), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(model="test-model", platform="cli")

        assert result is not None
        estimated_tokens = len(result) / 4
        assert estimated_tokens < 5000, f"Thin prompt is {estimated_tokens:.0f} estimated tokens (over 5K)"

    def test_thin_prompt_returns_none_without_soul_thin(self, tmp_path):
        """Returns None when SOUL-thin.md is missing (triggers full boot fallback)."""
        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path):
            result = build_thin_system_prompt(model="test-model")

        assert result is None

    def test_thin_prompt_interpolates_skill_names(self, tmp_path):
        """The {skill_names} placeholder in SOUL-thin.md is replaced with actual names."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text("Identity\n\n{skill_names}")

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value="Available skills: my-skill, other-skill"), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(model="test-model", platform="cli")

        assert result is not None
        assert "my-skill" in result
        assert "other-skill" in result
        assert "{skill_names}" not in result

    def test_thin_prompt_includes_harmony_dispatcher(self, tmp_path):
        """Thin boot prompt includes the Harmony dispatcher stub."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text("Identity\n\n{skill_names}")

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value="Available skills: harmony"), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(model="test-model", platform="cli")

        assert result is not None
        assert "Harmony Dispatch" in result
        assert "harmony ask" in result
        assert "harmony task" in result

    def test_thin_prompt_dispatcher_has_all_commands(self):
        """HARMONY_DISPATCHER_STUB contains all five harmony commands."""
        assert 'harmony ask' in HARMONY_DISPATCHER_STUB
        assert 'harmony task' in HARMONY_DISPATCHER_STUB
        assert 'harmony status' in HARMONY_DISPATCHER_STUB
        assert 'harmony eod' in HARMONY_DISPATCHER_STUB
        assert '--spec' in HARMONY_DISPATCHER_STUB

    def test_thin_prompt_still_under_5k_with_dispatcher(self, tmp_path):
        """Thin boot prompt with dispatcher stub stays under 5K estimated tokens."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text(
            "# Hermes — Lightweight Intent Router\n\n"
            "You are Hermes in thin mode. Classify user intent and route work.\n\n"
            "| Intent | Action |\n"
            "|--------|--------|\n"
            "| ROUTE_TO_HARMONY | Technical work — dispatch to Harmony |\n"
            "| SCHEDULE | Create, modify, or check scheduled tasks |\n"
            "| STATUS | Report on current task status |\n"
            "| QUESTION | Answer questions using available context |\n"
            "| CHAT | Casual conversation |\n"
            "| ADMIN | System configuration, setup |\n\n"
            "## Available Skills\n{skill_names}"
        )

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value="Available skills: git-helper, code-review, harmony"), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(model="test-model", platform="cli")

        assert result is not None
        estimated_tokens = len(result) / 4
        assert estimated_tokens < 5000, f"Thin prompt is {estimated_tokens:.0f} estimated tokens (over 5K)"

    def test_thin_prompt_includes_metadata(self, tmp_path):
        """Thin prompt includes model name and timestamp."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text("Identity")

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value=""), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(model="claude-sonnet-4", platform="cli")

        assert result is not None
        assert "claude-sonnet-4" in result
        assert "Conversation started:" in result


# =========================================================================
# Dispatcher proxy toggle
# =========================================================================


class TestDispatcherProxy:
    """Tests for the include_dispatcher_proxy parameter."""

    def test_dispatcher_proxy_included_by_default(self, tmp_path):
        """build_thin_system_prompt() includes the dispatcher stub by default."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text("Identity\n\n{skill_names}")

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value="Available skills: harmony"), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(model="test-model", platform="cli")

        assert result is not None
        assert "Harmony Dispatch" in result
        assert "harmony ask" in result
        assert "harmony task" in result

    def test_dispatcher_proxy_excluded_when_disabled(self, tmp_path):
        """build_thin_system_prompt(include_dispatcher_proxy=False) omits the stub."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text("Identity\n\n{skill_names}")

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value="Available skills: harmony"), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(
                model="test-model", platform="cli",
                include_dispatcher_proxy=False,
            )

        assert result is not None
        assert "Harmony Dispatch" not in result
        assert "harmony ask" not in result

    def test_dispatcher_proxy_contains_key_commands(self):
        """HARMONY_DISPATCHER_STUB contains harmony ask and harmony task commands."""
        assert 'harmony ask "question"' in HARMONY_DISPATCHER_STUB
        assert 'harmony task "description"' in HARMONY_DISPATCHER_STUB

    def test_thin_prompt_still_under_5k_with_proxy(self, tmp_path):
        """Thin boot prompt with proxy enabled stays under 5K estimated tokens."""
        soul_thin = tmp_path / "SOUL-thin.md"
        soul_thin.write_text(
            "# Hermes — Lightweight Intent Router\n\n"
            "You are Hermes in thin mode. Classify user intent and route work.\n\n"
            "| Intent | Action |\n"
            "|--------|--------|\n"
            "| ROUTE_TO_HARMONY | Technical work — dispatch to Harmony |\n"
            "| SCHEDULE | Create, modify, or check scheduled tasks |\n"
            "| STATUS | Report on current task status |\n"
            "| QUESTION | Answer questions using available context |\n"
            "| CHAT | Casual conversation |\n"
            "| ADMIN | System configuration, setup |\n\n"
            "## Available Skills\n{skill_names}"
        )

        with patch("agent.prompt_builder.get_hermes_home", return_value=tmp_path), \
             patch("agent.prompt_builder.build_skills_system_prompt", return_value="Available skills: git-helper, code-review, harmony"), \
             patch("agent.prompt_builder.load_shared_state_summary", return_value=""), \
             patch("agent.prompt_builder.build_environment_hints", return_value=""):
            result = build_thin_system_prompt(
                model="test-model", platform="cli",
                include_dispatcher_proxy=True,
            )

        assert result is not None
        estimated_tokens = len(result) / 4
        assert estimated_tokens < 5000, f"Thin prompt is {estimated_tokens:.0f} estimated tokens (over 5K)"

    def test_config_has_include_dispatcher_proxy(self):
        """DEFAULT_CONFIG has include_dispatcher_proxy=True."""
        from hermes_cli.config import DEFAULT_CONFIG
        assert DEFAULT_CONFIG["agent"]["include_dispatcher_proxy"] is True


# =========================================================================
# Full boot unchanged
# =========================================================================


class TestFullBootUnchanged:
    """Verify that boot_mode='full' (default) does not alter existing behavior."""

    def test_default_config_is_full_boot(self):
        """DEFAULT_CONFIG has boot_mode='full'."""
        from hermes_cli.config import DEFAULT_CONFIG
        assert DEFAULT_CONFIG["agent"]["boot_mode"] == "full"

    def test_config_has_defer_context_files(self):
        """DEFAULT_CONFIG has defer_context_files=False."""
        from hermes_cli.config import DEFAULT_CONFIG
        assert DEFAULT_CONFIG["agent"]["defer_context_files"] is False

    def test_config_has_context_budget_warn(self):
        """DEFAULT_CONFIG has context_budget_warn=50000."""
        from hermes_cli.config import DEFAULT_CONFIG
        assert DEFAULT_CONFIG["agent"]["context_budget_warn"] == 50000

    def test_config_has_memory_defer_to_first_turn(self):
        """DEFAULT_CONFIG has memory.defer_to_first_turn=False."""
        from hermes_cli.config import DEFAULT_CONFIG
        assert DEFAULT_CONFIG["memory"]["defer_to_first_turn"] is False
