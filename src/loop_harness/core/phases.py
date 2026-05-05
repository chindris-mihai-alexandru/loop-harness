"""Phase definitions and transition logic."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loop_harness.core.state import WorkflowPhase


@dataclass(frozen=True)
class PhaseSpec:
    """Specification for a workflow phase."""

    phase: WorkflowPhase
    goal: str
    instructions: str
    exit_criteria: list[str]
    max_turns: int = 20
    allows_retry: bool = True

    def format_for_agents_md(self, context: dict[str, Any] | None = None) -> str:
        """Format this phase's instructions for AGENTS.md injection."""
        ctx = context or {}
        lines = [
            f"## Current Phase: {self.phase.value.upper()}",
            "",
            f"### Goal",
            self.goal,
            "",
            f"### Instructions",
            self.instructions,
            "",
            f"### Exit Criteria",
        ]
        for criterion in self.exit_criteria:
            lines.append(f"- {criterion}")

        if ctx.get("constraints"):
            lines.append("")
            lines.append("### Constraints")
            for c in ctx["constraints"]:
                lines.append(f"- {c}")

        if ctx.get("past_failures"):
            lines.append("")
            lines.append("### Past Failures (DO NOT REPEAT)")
            for f in ctx["past_failures"]:
                lines.append(f"- {f}")

        if ctx.get("decisions"):
            lines.append("")
            lines.append("### Decisions Already Made")
            for d in ctx["decisions"]:
                lines.append(f"- {d}")

        return "\n".join(lines)


# Valid phase transitions
VALID_TRANSITIONS: dict[WorkflowPhase, list[WorkflowPhase]] = {
    WorkflowPhase.INIT: [WorkflowPhase.PLAN],
    WorkflowPhase.PLAN: [WorkflowPhase.EXECUTE, WorkflowPhase.FAILED],
    WorkflowPhase.EXECUTE: [WorkflowPhase.VERIFY, WorkflowPhase.PLAN, WorkflowPhase.FAILED],
    WorkflowPhase.VERIFY: [
        WorkflowPhase.REPORT,
        WorkflowPhase.EXECUTE,
        WorkflowPhase.PLAN,
        WorkflowPhase.FAILED,
    ],
    WorkflowPhase.REPORT: [WorkflowPhase.COMPLETE, WorkflowPhase.FAILED],
    WorkflowPhase.COMPLETE: [],
    WorkflowPhase.FAILED: [],
}


def can_transition(from_phase: WorkflowPhase, to_phase: WorkflowPhase) -> bool:
    """Check if a phase transition is valid."""
    return to_phase in VALID_TRANSITIONS.get(from_phase, [])
