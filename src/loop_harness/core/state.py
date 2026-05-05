"""Workflow state machine and persistence."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class WorkflowPhase(str, Enum):
    """Phases a workflow job progresses through."""

    INIT = "init"
    PLAN = "plan"
    EXECUTE = "execute"
    VERIFY = "verify"
    REPORT = "report"
    COMPLETE = "complete"
    FAILED = "failed"


class JobStatus(str, Enum):
    """Overall job status."""

    RUNNING = "running"
    PAUSED = "paused"
    COMPLETE = "complete"
    FAILED = "failed"


class Decision(BaseModel):
    """A decision made during the workflow."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    phase: WorkflowPhase
    description: str
    rationale: str
    alternatives_considered: list[str] = Field(default_factory=list)


class Failure(BaseModel):
    """A failure that occurred during the workflow."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    phase: WorkflowPhase
    action: str
    error: str
    analysis: str = ""
    recovery_strategy: str = ""


class Checkpoint(BaseModel):
    """A rollback point in the workflow."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    phase: WorkflowPhase
    label: str
    git_ref: str | None = None
    state_snapshot: dict[str, Any] = Field(default_factory=dict)


class WorkflowState(BaseModel):
    """Complete state of a workflow job."""

    job_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    task: str
    workflow_name: str = "bug_fix"
    status: JobStatus = JobStatus.RUNNING
    phase: WorkflowPhase = WorkflowPhase.INIT
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Workflow memory
    goal: str = ""
    constraints: list[str] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    failures: list[Failure] = Field(default_factory=list)
    checkpoints: list[Checkpoint] = Field(default_factory=list)
    artifacts: dict[str, str] = Field(default_factory=dict)
    context_refs: list[str] = Field(default_factory=list)

    # Phase tracking
    phase_attempts: dict[str, int] = Field(default_factory=dict)
    current_hypothesis: str = ""

    def advance_phase(self, to: WorkflowPhase) -> None:
        """Move to the next phase."""
        self.phase = to
        self.updated_at = datetime.now(timezone.utc)

    def record_decision(self, description: str, rationale: str, **kwargs: Any) -> None:
        """Record a decision made during the workflow."""
        self.decisions.append(
            Decision(phase=self.phase, description=description, rationale=rationale, **kwargs)
        )
        self.updated_at = datetime.now(timezone.utc)

    def record_failure(self, action: str, error: str, **kwargs: Any) -> None:
        """Record a failure that occurred."""
        self.failures.append(Failure(phase=self.phase, action=action, error=error, **kwargs))
        self.updated_at = datetime.now(timezone.utc)

    def create_checkpoint(self, label: str, git_ref: str | None = None) -> Checkpoint:
        """Create a checkpoint for potential rollback."""
        cp = Checkpoint(phase=self.phase, label=label, git_ref=git_ref)
        self.checkpoints.append(cp)
        self.updated_at = datetime.now(timezone.utc)
        return cp

    def increment_phase_attempts(self) -> int:
        """Increment and return the attempt count for the current phase."""
        key = self.phase.value
        self.phase_attempts[key] = self.phase_attempts.get(key, 0) + 1
        return self.phase_attempts[key]


class WorkflowStateStore:
    """Persist and retrieve workflow states from disk."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or Path.home() / ".loop-harness" / "jobs"
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, job_id: str) -> Path:
        return self.base_dir / f"{job_id}.json"

    def save(self, state: WorkflowState) -> Path:
        """Persist workflow state to disk."""
        path = self._path(state.job_id)
        path.write_text(state.model_dump_json(indent=2))
        return path

    def get(self, job_id: str) -> WorkflowState | None:
        """Load workflow state from disk."""
        path = self._path(job_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text())
        return WorkflowState.model_validate(data)

    def list_all(self) -> list[WorkflowState]:
        """List all known workflow states."""
        states = []
        for path in sorted(self.base_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text())
                states.append(WorkflowState.model_validate(data))
            except (json.JSONDecodeError, ValueError):
                continue
        return states

    def delete(self, job_id: str) -> bool:
        """Delete a workflow state."""
        path = self._path(job_id)
        if path.exists():
            path.unlink()
            return True
        return False
