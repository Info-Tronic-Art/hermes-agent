"""Shared context pulse — automatic per-turn change detection for SHARED_STATE.md.

Detects changes to ~/Vaults/Company_HQ/SHARED_STATE.md via mtime+size and
returns a concise note string when the file has changed since the last check.
Returns None when unchanged (zero context overhead).

Relationship to /refresh-memory: that command does a full re-read of all
memory sources on demand.  The pulse is a lightweight automatic version
scoped to SHARED_STATE.md only, firing every turn when enabled via
``agent.shared_context_pulse`` in config.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

_DEFAULT_PATH = Path.home() / "Vaults" / "Company_HQ" / "SHARED_STATE.md"


_SENTINEL = object()


class SharedStatePulse:
    """Detect changes to SHARED_STATE.md between agent turns."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path: Path = path or _DEFAULT_PATH
        self._last_mtime_ns: object = _SENTINEL
        self._last_size: Optional[int] = None

    def re_baseline(self) -> None:
        """Update the stored mtime/size baseline without returning content.

        Call this after ``/refresh`` or thin boot has already injected
        SHARED_STATE.md content, so the next ``check()`` does not
        re-inject the same content.
        """
        try:
            st = os.stat(self._path)
        except (FileNotFoundError, OSError):
            self._last_mtime_ns = None
            self._last_size = None
            return
        self._last_mtime_ns = st.st_mtime_ns
        self._last_size = st.st_size

    def check(self) -> Optional[str]:
        """Return a note string if the file changed since last check, else None.

        On the first call (baseline init), stores the current mtime/size and
        returns None to avoid duplicating content the system prompt already
        loaded.
        """
        try:
            st = os.stat(self._path)
        except (FileNotFoundError, OSError):
            if self._last_mtime_ns is _SENTINEL:
                self._last_mtime_ns = None
            return None

        mtime_ns = st.st_mtime_ns
        size = st.st_size

        first_check = self._last_mtime_ns is _SENTINEL
        file_was_absent = self._last_mtime_ns is None and not first_check

        if first_check:
            self._last_mtime_ns = mtime_ns
            self._last_size = size
            return None

        if not file_was_absent and mtime_ns == self._last_mtime_ns and size == self._last_size:
            return None

        self._last_mtime_ns = mtime_ns
        self._last_size = size

        try:
            content = self._path.read_text(encoding="utf-8").strip()
        except (FileNotFoundError, OSError):
            return None

        truncated = content[:2000]
        if len(content) > 2000:
            truncated += f"\n[...truncated {len(content) - 2000:,} chars]"

        return (
            "[SHARED STATE UPDATE — SHARED_STATE.md changed since last turn\n"
            "\n"
            "--- SHARED_STATE.md (shared operational state) ---\n"
            f"{truncated}\n"
            "\n"
            "This is a live update detected by the shared context pulse. "
            "Use this content for subsequent responses.]"
        )
