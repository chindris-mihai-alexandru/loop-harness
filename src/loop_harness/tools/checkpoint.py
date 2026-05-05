"""Checkpoint and rollback logic using git."""

from __future__ import annotations

import subprocess
from pathlib import Path


class CheckpointManager:
    """Manages git-based checkpoints for workflow rollback."""

    def __init__(self, cwd: str | None = None) -> None:
        self.cwd = cwd or "."

    def create_branch(self, job_id: str) -> str | None:
        """Create a working branch for this job."""
        branch_name = f"loop/{job_id}"
        result = self._git("checkout", "-b", branch_name)
        return branch_name if result.returncode == 0 else None

    def save_checkpoint(self, label: str) -> str | None:
        """Create a git tag as a checkpoint."""
        tag = f"loop-checkpoint/{label}"
        # Stage and commit any changes
        self._git("add", "-A")
        commit_result = self._git("commit", "-m", f"checkpoint: {label}", "--allow-empty")
        if commit_result.returncode != 0:
            return None
        # Tag the commit
        self._git("tag", "-f", tag)
        return self._get_head()

    def rollback_to(self, git_ref: str) -> bool:
        """Rollback to a previous checkpoint."""
        result = self._git("reset", "--hard", git_ref)
        return result.returncode == 0

    def rollback_to_label(self, label: str) -> bool:
        """Rollback to a named checkpoint."""
        tag = f"loop-checkpoint/{label}"
        return self.rollback_to(tag)

    def get_diff_since(self, git_ref: str) -> str:
        """Get the diff since a checkpoint."""
        result = self._git("diff", "--stat", git_ref)
        return result.stdout if result.returncode == 0 else ""

    def _get_head(self) -> str | None:
        """Get current HEAD ref."""
        result = self._git("rev-parse", "HEAD")
        return result.stdout.strip() if result.returncode == 0 else None

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run a git command."""
        return subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            cwd=self.cwd,
            timeout=30,
        )
