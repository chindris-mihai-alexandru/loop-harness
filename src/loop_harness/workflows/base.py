"""Base workflow protocol."""

from __future__ import annotations

from typing import Protocol

from loop_harness.core.phases import PhaseSpec
from loop_harness.core.state import WorkflowPhase


class Workflow(Protocol):
    """Protocol for workflow templates."""

    name: str
    description: str

    def get_phases(self) -> dict[WorkflowPhase, PhaseSpec]:
        """Return phase specifications for this workflow."""
        ...
