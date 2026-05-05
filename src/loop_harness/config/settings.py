"""Global and per-project configuration."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field


class LoopHarnessConfig(BaseModel):
    """Configuration for loop-harness."""

    # Paths
    data_dir: Path = Field(default_factory=lambda: Path.home() / ".loop-harness")
    openbrain_db_path: str = "~/.openbrain/memory-db"

    # AdaL CLI
    adal_binary: str = "adal"
    adal_model: str | None = None
    adal_timeout: int = 300

    # Workflow defaults
    default_workflow: str = "bug_fix"
    max_retries_per_phase: int = 3
    max_turns_per_phase: int = 20

    # Recovery
    auto_rollback: bool = True
    escalate_after_failures: int = 3

    @classmethod
    def load(cls, project_dir: Path | None = None) -> "LoopHarnessConfig":
        """Load config from project dir or defaults."""
        import json

        # Check project-level config
        if project_dir:
            config_file = project_dir / ".loop-harness.json"
            if config_file.exists():
                data = json.loads(config_file.read_text())
                return cls.model_validate(data)

        # Check global config
        global_config = Path.home() / ".loop-harness" / "config.json"
        if global_config.exists():
            data = json.loads(global_config.read_text())
            return cls.model_validate(data)

        return cls()
