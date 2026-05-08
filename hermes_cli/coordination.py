"""
Multi-Hermes concurrency coordination.

Filesystem-based coordination for multiple concurrent Hermes instances
(CLI, Gateway/Telegram, TUI).  Provides:

  - SessionRegistry: register/deregister/list/sweep active instances
  - ClaimManager: atomic claim files for Harmony dispatch deduplication
  - PendingQueue: timestamped pending updates for shared file writes

All coordination state lives under HERMES_HOME/coordination/.  PID-based
liveness checking follows the pattern from gateway/status.py.
"""

import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


class SessionRegistry:
    """Manages active Hermes instance registry via session files."""

    def __init__(self, sessions_dir: str):
        self.sessions_dir = Path(sessions_dir)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    def register(
        self,
        platform: str,
        profile: str = "default",
        session_id: str = None,
        hermes_home: str = None,
    ) -> Path:
        """Create a session file for this instance.  Returns the file path."""
        pid = os.getpid()
        filename = f"{platform}-{pid}.json"
        data = {
            "pid": pid,
            "start_time": time.time(),
            "platform": platform,
            "profile": profile,
            "session_id": session_id or str(uuid.uuid4())[:8],
            "last_active": datetime.now(timezone.utc).isoformat(),
            "last_refreshed": None,
            "hermes_home": hermes_home or str(Path.home() / ".hermes"),
        }
        filepath = self.sessions_dir / filename
        filepath.write_text(json.dumps(data, indent=2))
        return filepath

    def deregister(self, filepath: Path):
        """Remove this instance's session file."""
        try:
            filepath.unlink(missing_ok=True)
        except OSError:
            pass

    def list_sessions(self) -> list[dict]:
        """List all active sessions, sweeping stale ones first."""
        self.sweep_stale()
        sessions = []
        for f in self.sessions_dir.glob("*.json"):
            try:
                data = json.loads(f.read_text())
                sessions.append(data)
            except (json.JSONDecodeError, OSError):
                pass
        return sessions

    def sweep_stale(self):
        """Remove session files whose PIDs are no longer alive."""
        for f in self.sessions_dir.glob("*.json"):
            try:
                data = json.loads(f.read_text())
                pid = data.get("pid")
                if pid and not self._is_process_alive(pid):
                    f.unlink(missing_ok=True)
            except (json.JSONDecodeError, OSError):
                # Corrupted files are stale
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def _is_process_alive(pid: int) -> bool:
        """Check if a process is alive via signal 0 (pattern from gateway/status.py)."""
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False

    def update_last_active(self, filepath: Path):
        """Update the last_active timestamp in a session file."""
        try:
            data = json.loads(filepath.read_text())
            data["last_active"] = datetime.now(timezone.utc).isoformat()
            filepath.write_text(json.dumps(data, indent=2))
        except (json.JSONDecodeError, OSError):
            pass


class ClaimManager:
    """Manages atomic claim files for Harmony dispatch deduplication."""

    def __init__(self, claims_dir: str):
        self.claims_dir = Path(claims_dir)
        self.claims_dir.mkdir(parents=True, exist_ok=True)

    def acquire_claim(
        self, project: str, task_summary: str, claimed_by: str
    ) -> tuple[bool, dict | None]:
        """Try to atomically create a claim file.

        Returns (success, claim_data_or_existing_claim).
        """
        task_hash = hashlib.sha256(
            f"{project}:{task_summary}".encode()
        ).hexdigest()[:12]
        claim_path = self.claims_dir / f"{task_hash}.claim"

        claim_data = {
            "task_hash": task_hash,
            "claimed_by": claimed_by,
            "claimed_at": datetime.now(timezone.utc).isoformat(),
            "project": project,
            "task_summary": task_summary,
            "status": "dispatched",
            "pid": os.getpid(),
        }

        try:
            # Atomic file creation -- fails if file already exists
            fd = os.open(str(claim_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, json.dumps(claim_data, indent=2).encode())
            finally:
                os.close(fd)
            return True, claim_data
        except FileExistsError:
            # Claim exists -- check if owner is alive
            existing = self._read_claim(claim_path)
            if existing and not self._is_owner_alive(existing):
                # Stale claim -- reclaim
                try:
                    claim_path.unlink(missing_ok=True)
                except OSError:
                    return False, existing
                return self.acquire_claim(project, task_summary, claimed_by)
            return False, existing

    def release_claim(self, project: str, task_summary: str):
        """Release a claim file after task completion."""
        task_hash = hashlib.sha256(
            f"{project}:{task_summary}".encode()
        ).hexdigest()[:12]
        claim_path = self.claims_dir / f"{task_hash}.claim"
        try:
            claim_path.unlink(missing_ok=True)
        except OSError:
            pass

    def list_claims(self) -> list[dict]:
        """List all active claims."""
        claims = []
        for f in self.claims_dir.glob("*.claim"):
            claim = self._read_claim(f)
            if claim:
                claims.append(claim)
        return claims

    def _read_claim(self, path: Path) -> dict | None:
        try:
            return json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            return None

    @staticmethod
    def _is_owner_alive(claim: dict) -> bool:
        pid = claim.get("pid")
        if not pid:
            return False
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False


class PendingQueue:
    """Manages timestamped pending updates for shared files."""

    def __init__(self, pending_dir: str):
        self.pending_dir = Path(pending_dir)
        self.pending_dir.mkdir(parents=True, exist_ok=True)

    def write_pending(
        self,
        target_file: str,
        operation: str,
        content: str,
        source: str = None,
    ) -> Path:
        """Create a pending update file.

        operation: 'append' or 'replace_section'
        """
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        source_id = source or f"pid-{os.getpid()}"
        filename = f"{timestamp}-{source_id}.md"

        pending_data = (
            f"---\n"
            f"target: {target_file}\n"
            f"operation: {operation}\n"
            f"source: {source_id}\n"
            f"timestamp: {timestamp}\n"
            f"---\n"
            f"{content}"
        )

        filepath = self.pending_dir / filename
        filepath.write_text(pending_data)
        return filepath

    def process_pending(self, target_file: str) -> int:
        """Process all pending updates for a target file.

        Returns count of files processed.
        """
        pending_files = sorted(self.pending_dir.glob("*.md"))
        processed = 0

        for pf in pending_files:
            try:
                raw = pf.read_text()
                # Parse frontmatter
                if not raw.startswith("---"):
                    continue
                end = raw.index("---", 3)
                meta_block = raw[3:end].strip()
                content = raw[end + 3:].strip()

                meta = {}
                for line in meta_block.split("\n"):
                    if ":" in line:
                        k, v = line.split(":", 1)
                        meta[k.strip()] = v.strip()

                if meta.get("target") != target_file:
                    continue

                operation = meta.get("operation", "append")
                target_path = Path(target_file).expanduser()

                if not target_path.exists():
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_text(content)
                elif operation == "append":
                    existing = target_path.read_text()
                    target_path.write_text(existing + "\n" + content)
                # replace_section could be added later

                pf.unlink()
                processed += 1
            except (ValueError, OSError):
                continue

        return processed

    def list_pending(self, target_file: str = None) -> list[Path]:
        """List pending files, optionally filtered by target."""
        files = sorted(self.pending_dir.glob("*.md"))
        if target_file is None:
            return files
        result = []
        for f in files:
            try:
                raw = f.read_text(encoding="utf-8")
                if f"target: {target_file}" in raw:
                    result.append(f)
            except OSError:
                pass
        return result
