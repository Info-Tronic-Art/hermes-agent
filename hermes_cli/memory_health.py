"""Memory health check — preflight validation of durable memory sources.

Verifies that configured durable memory sources (MEMORY.md, USER.md,
SHARED_STATE.md) are accessible and readable before session operations
that depend on them.

Reusable by ``/new``, ``/new memory``, ``/new full``, ``/refresh-memory``,
and future commands that need to confirm memory availability.

Design:
    - Checks only sources that are enabled in config.
    - Returns structured results (per-source status + overall pass/fail).
    - Never reads or logs file *contents* — only paths, classes, and status.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass(frozen=True)
class MemorySourceStatus:
    """Status of a single durable memory source."""

    name: str          # e.g. "MEMORY.md", "USER.md", "SHARED_STATE.md"
    path: str          # absolute path checked
    accessible: bool   # file exists and is readable
    reason: str = ""   # human-readable reason when not accessible


@dataclass
class MemoryHealthResult:
    """Aggregate result of a memory health check."""

    sources: List[MemorySourceStatus] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when every checked source is accessible."""
        return all(s.accessible for s in self.sources)

    @property
    def failed_sources(self) -> List[MemorySourceStatus]:
        return [s for s in self.sources if not s.accessible]

    def summary_line(self) -> str:
        """One-line summary suitable for command responses.

        Returns status text only — no file contents.
        """
        if not self.sources:
            return "Memory check: OK (no durable sources configured)"
        if self.ok:
            return f"Memory check: OK ({len(self.sources)} source(s) accessible)"
        failed = self.failed_sources
        names = ", ".join(s.name for s in failed)
        return (
            f"Memory check: FAIL — {len(failed)} source(s) inaccessible: {names}"
        )

    def detail_lines(self) -> List[str]:
        """Per-source status lines for verbose output. No file contents."""
        lines = []
        for s in self.sources:
            mark = "OK" if s.accessible else "FAIL"
            line = f"  {s.name}: {mark}"
            if not s.accessible and s.reason:
                line += f" ({s.reason})"
            lines.append(line)
        return lines


def memory_health_check(
    *,
    memory_enabled: bool = True,
    user_profile_enabled: bool = True,
    shared_context_pulse: bool = False,
    memory_dir: Optional[Path] = None,
    shared_state_path: Optional[Path] = None,
) -> MemoryHealthResult:
    """Check accessibility of configured durable memory sources.

    Parameters mirror the config keys that enable each source.  Callers
    should pass the live config values so the check only covers sources
    that are actually in use.

    Returns a :class:`MemoryHealthResult` with per-source status.
    Never reads file contents — only checks existence and read permission.
    """
    result = MemoryHealthResult()

    if memory_enabled:
        if memory_dir is None:
            try:
                from tools.memory_tool import get_memory_dir
                memory_dir = get_memory_dir()
            except Exception:
                memory_dir = Path.home() / ".hermes" / "memories"

        mem_path = memory_dir / "MEMORY.md"
        result.sources.append(_check_source("MEMORY.md", mem_path))

    if user_profile_enabled:
        if memory_dir is None:
            try:
                from tools.memory_tool import get_memory_dir
                memory_dir = get_memory_dir()
            except Exception:
                memory_dir = Path.home() / ".hermes" / "memories"

        user_path = memory_dir / "USER.md"
        result.sources.append(_check_source("USER.md", user_path))

    if shared_context_pulse:
        if shared_state_path is None:
            shared_state_path = (
                Path.home() / "Vaults" / "Company_HQ" / "SHARED_STATE.md"
            )
        result.sources.append(
            _check_source("SHARED_STATE.md", shared_state_path)
        )

    return result


def _check_source(name: str, path: Path) -> MemorySourceStatus:
    """Check a single file for existence and read access."""
    str_path = str(path)
    try:
        if not path.exists():
            return MemorySourceStatus(
                name=name, path=str_path, accessible=False,
                reason="file not found",
            )
        if not os.access(path, os.R_OK):
            return MemorySourceStatus(
                name=name, path=str_path, accessible=False,
                reason="permission denied",
            )
        return MemorySourceStatus(name=name, path=str_path, accessible=True)
    except OSError as e:
        return MemorySourceStatus(
            name=name, path=str_path, accessible=False,
            reason=str(e),
        )
