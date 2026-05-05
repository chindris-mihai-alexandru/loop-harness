"""AdaL CLI subprocess driver — invokes AdaL for individual turns."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TurnResult:
    """Result of a single AdaL CLI invocation."""

    success: bool
    output: str
    exit_code: int
    files_modified: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0


class AdalDriver:
    """Drives AdaL CLI as a subprocess for workflow turns.

    Invokes `adal` in headless/print mode to execute prompts
    and parses the output for workflow state updates.
    """

    def __init__(
        self,
        cwd: str | None = None,
        model: str | None = None,
        timeout: int = 300,
    ) -> None:
        self.cwd = cwd or os.getcwd()
        self.model = model
        self.timeout = timeout
        self._adal_path: str | None = None

    @property
    def adal_path(self) -> str:
        """Locate the adal binary."""
        if self._adal_path is None:
            result = subprocess.run(
                ["which", "adal"], capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                self._adal_path = result.stdout.strip()
            else:
                self._adal_path = "adal"  # Hope it's on PATH at runtime
        return self._adal_path

    async def execute_turn(self, prompt: str, agents_md_content: str | None = None) -> TurnResult:
        """Execute a single turn by invoking AdaL CLI.

        Args:
            prompt: The task/instruction for this turn.
            agents_md_content: If provided, writes a temporary AGENTS.md before invocation.

        Returns:
            TurnResult with parsed output.
        """
        import time

        start = time.monotonic()

        # Inject dynamic AGENTS.md if provided
        agents_md_path = Path(self.cwd) / "AGENTS.md"
        original_agents_md: str | None = None

        if agents_md_content is not None:
            if agents_md_path.exists():
                original_agents_md = agents_md_path.read_text()
            agents_md_path.write_text(agents_md_content)

        try:
            result = await self._run_adal(prompt)
        finally:
            # Restore original AGENTS.md
            if agents_md_content is not None:
                if original_agents_md is not None:
                    agents_md_path.write_text(original_agents_md)
                elif agents_md_path.exists():
                    agents_md_path.unlink()

        duration = time.monotonic() - start

        return TurnResult(
            success=result["exit_code"] == 0,
            output=result["stdout"],
            exit_code=result["exit_code"],
            files_modified=self._parse_modified_files(result["stdout"]),
            errors=self._parse_errors(result["stderr"]),
            duration_seconds=duration,
        )

    async def _run_adal(self, prompt: str) -> dict[str, Any]:
        """Run the adal CLI subprocess."""
        cmd = [self.adal_path, "--print", "-p", prompt]

        if self.model:
            cmd.extend(["--model", self.model])

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.cwd,
                env={**os.environ, "NO_COLOR": "1", "TERM": "dumb"},
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.timeout
            )
            return {
                "stdout": stdout.decode("utf-8", errors="replace"),
                "stderr": stderr.decode("utf-8", errors="replace"),
                "exit_code": proc.returncode or 0,
            }
        except asyncio.TimeoutError:
            proc.kill()  # type: ignore[union-attr]
            return {
                "stdout": "",
                "stderr": "TIMEOUT: AdaL CLI did not complete within timeout",
                "exit_code": -1,
            }
        except FileNotFoundError:
            return {
                "stdout": "",
                "stderr": "ERROR: adal CLI not found. Install with: npm install -g @sylphai/adal-cli",
                "exit_code": -2,
            }

    def _parse_modified_files(self, output: str) -> list[str]:
        """Extract file paths that were modified from AdaL output."""
        files = []
        # Look for common patterns in AdaL output
        for line in output.splitlines():
            line_stripped = line.strip()
            # Pattern: "Created: path" or "Modified: path" or "Wrote: path"
            for prefix in ("Created:", "Modified:", "Wrote:", "Edited:"):
                if line_stripped.startswith(prefix):
                    path = line_stripped[len(prefix):].strip()
                    if path:
                        files.append(path)
        return files

    def _parse_errors(self, stderr: str) -> list[str]:
        """Extract error messages from AdaL stderr."""
        errors = []
        for line in stderr.splitlines():
            line_stripped = line.strip()
            if line_stripped and not line_stripped.startswith("Warning:"):
                errors.append(line_stripped)
        return errors
