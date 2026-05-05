"""Core orchestration engine — outer loop (job) + middle loop (phase)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from rich.console import Console

from loop_harness.core.memory import OpenBrainClient
from loop_harness.core.phases import PhaseSpec, can_transition
from loop_harness.core.state import (
    JobStatus,
    WorkflowPhase,
    WorkflowState,
    WorkflowStateStore,
)
from loop_harness.tools.adal_driver import AdalDriver, TurnResult
from loop_harness.tools.agents_md import generate_agents_md

console = Console()


class Engine:
    """Main orchestration engine implementing the stacked loop architecture.

    Outer loop: manages the full job lifecycle (decompose → phases → complete)
    Middle loop: manages individual phases (turns → validate → checkpoint)
    Inner loop: delegated to AdaL CLI (context → LLM → tool call → observe)
    """

    def __init__(
        self,
        cwd: str | None = None,
        max_retries: int = 3,
        model: str | None = None,
    ) -> None:
        self.cwd = cwd or os.getcwd()
        self.max_retries = max_retries
        self.store = WorkflowStateStore()
        self.memory = OpenBrainClient()
        self.driver = AdalDriver(cwd=self.cwd, model=model)

    def run_job(self, task: str, workflow_name: str = "bug_fix") -> WorkflowState:
        """Run a complete workflow job (outer loop)."""
        return asyncio.run(self._run_job_async(task, workflow_name))

    def resume_job(self, job_id: str) -> WorkflowState:
        """Resume a previously checkpointed job."""
        state = self.store.get(job_id)
        if state is None:
            console.print(f"[red]Job {job_id} not found[/]")
            raise SystemExit(1)

        console.print(f"[yellow]Resuming from phase: {state.phase.value}[/]")
        return asyncio.run(self._execute_from_current_phase(state))

    async def _run_job_async(self, task: str, workflow_name: str) -> WorkflowState:
        """Async implementation of the outer loop."""
        # Initialize job state
        state = WorkflowState(task=task, workflow_name=workflow_name, goal=task)
        self.store.save(state)

        console.print(f"[green]Job created: {state.job_id}[/]")

        # Query memory for relevant past context
        past_context = await self.memory.search_similar_failures(task)
        if past_context:
            console.print(f"[dim]Found {len(past_context)} relevant past entries[/]")

        # Start execution from INIT → PLAN
        state.advance_phase(WorkflowPhase.PLAN)
        self.store.save(state)

        return await self._execute_from_current_phase(state)

    async def _execute_from_current_phase(self, state: WorkflowState) -> WorkflowState:
        """Execute the workflow from its current phase (middle loop)."""
        workflow = self._get_workflow_phases(state.workflow_name)

        while state.phase not in (WorkflowPhase.COMPLETE, WorkflowPhase.FAILED):
            phase_spec = workflow.get(state.phase)
            if phase_spec is None:
                console.print(f"[red]No spec for phase: {state.phase}[/]")
                state.status = JobStatus.FAILED
                break

            console.print(f"\n[bold cyan]━━━ Phase: {state.phase.value.upper()} ━━━[/]")

            # Execute the phase
            success = await self._execute_phase(state, phase_spec)

            if success:
                next_phase = self._determine_next_phase(state)
                if can_transition(state.phase, next_phase):
                    state.create_checkpoint(
                        label=f"{state.phase.value}_complete",
                        git_ref=self._get_git_ref(),
                    )
                    state.advance_phase(next_phase)
                else:
                    console.print(
                        f"[red]Invalid transition: {state.phase} → {next_phase}[/]"
                    )
                    state.advance_phase(WorkflowPhase.FAILED)
            else:
                # Recovery logic
                attempts = state.increment_phase_attempts()
                if attempts >= self.max_retries:
                    console.print(
                        f"[red]Phase {state.phase.value} failed after {attempts} attempts. Escalating.[/]"
                    )
                    state.advance_phase(WorkflowPhase.FAILED)
                else:
                    console.print(
                        f"[yellow]Phase {state.phase.value} failed (attempt {attempts}/{self.max_retries}). Retrying...[/]"
                    )
                    # Log the failure to memory
                    await self.memory.store_failure(
                        job_id=state.job_id,
                        action=f"phase:{state.phase.value}",
                        error="Phase did not meet exit criteria",
                        phase=state.phase.value,
                    )

            self.store.save(state)

        # Final status
        if state.phase == WorkflowPhase.COMPLETE:
            state.status = JobStatus.COMPLETE
            console.print("\n[bold green]✓ Job completed successfully![/]")
        else:
            state.status = JobStatus.FAILED
            console.print("\n[bold red]✗ Job failed.[/]")

        self.store.save(state)
        return state

    async def _execute_phase(self, state: WorkflowState, phase_spec: PhaseSpec) -> bool:
        """Execute a single phase (middle loop body).

        Returns True if phase exit criteria are met.
        """
        # Generate dynamic AGENTS.md
        agents_md = generate_agents_md(state=state, phase_spec=phase_spec)

        # Build the phase prompt
        prompt = self._build_phase_prompt(state, phase_spec)

        console.print(f"[dim]Invoking AdaL CLI...[/]")

        # Execute turn via AdaL
        result = await self.driver.execute_turn(prompt=prompt, agents_md_content=agents_md)

        # Process result
        if result.success:
            console.print(f"[green]Turn completed ({result.duration_seconds:.1f}s)[/]")
            if result.files_modified:
                for f in result.files_modified:
                    state.artifacts[f] = "modified"
                    console.print(f"  [dim]Modified: {f}[/]")

            # Log decision to memory
            await self.memory.store_decision(
                job_id=state.job_id,
                decision=f"Completed phase {state.phase.value}",
                rationale=result.output[:200] if result.output else "No output",
                phase=state.phase.value,
            )
            return True
        else:
            console.print(f"[red]Turn failed (exit code: {result.exit_code})[/]")
            for err in result.errors[:3]:
                console.print(f"  [red]{err}[/]")

            state.record_failure(
                action=f"adal_turn:{state.phase.value}",
                error="\n".join(result.errors[:3]) or "Unknown error",
            )
            return False

    def _build_phase_prompt(self, state: WorkflowState, phase_spec: PhaseSpec) -> str:
        """Build the prompt for AdaL based on phase and state."""
        parts = [
            f"You are working on: {state.task}",
            f"Current phase: {phase_spec.phase.value.upper()}",
            f"Goal: {phase_spec.goal}",
            "",
            "Instructions:",
            phase_spec.instructions,
        ]

        if state.current_hypothesis:
            parts.extend(["", f"Current hypothesis: {state.current_hypothesis}"])

        if state.failures:
            parts.extend(["", "Previous failures (avoid repeating):"])
            for f in state.failures[-3:]:
                parts.append(f"- {f.action}: {f.error}")

        return "\n".join(parts)

    def _determine_next_phase(self, state: WorkflowState) -> WorkflowPhase:
        """Determine the next phase based on current state."""
        progression = {
            WorkflowPhase.PLAN: WorkflowPhase.EXECUTE,
            WorkflowPhase.EXECUTE: WorkflowPhase.VERIFY,
            WorkflowPhase.VERIFY: WorkflowPhase.REPORT,
            WorkflowPhase.REPORT: WorkflowPhase.COMPLETE,
        }
        return progression.get(state.phase, WorkflowPhase.FAILED)

    def _get_workflow_phases(self, workflow_name: str) -> dict[WorkflowPhase, PhaseSpec]:
        """Get phase specifications for a workflow template."""
        # MVP: only bug_fix workflow
        if workflow_name == "bug_fix":
            return self._bug_fix_phases()
        # Default to bug_fix
        return self._bug_fix_phases()

    def _bug_fix_phases(self) -> dict[WorkflowPhase, PhaseSpec]:
        """Phase specs for the bug_fix workflow."""
        return {
            WorkflowPhase.PLAN: PhaseSpec(
                phase=WorkflowPhase.PLAN,
                goal="Understand the bug and form a hypothesis about the root cause",
                instructions=(
                    "1. Read the bug description/issue\n"
                    "2. Identify likely affected files\n"
                    "3. Form a hypothesis about the root cause\n"
                    "4. Define what a successful fix looks like (test criteria)\n"
                    "5. Summarize your plan"
                ),
                exit_criteria=[
                    "Hypothesis formed about root cause",
                    "Affected files identified",
                    "Success criteria defined",
                ],
            ),
            WorkflowPhase.EXECUTE: PhaseSpec(
                phase=WorkflowPhase.EXECUTE,
                goal="Implement the fix with minimal changes",
                instructions=(
                    "1. Write a failing test that reproduces the bug\n"
                    "2. Run the test to confirm it fails\n"
                    "3. Implement the smallest fix that makes the test pass\n"
                    "4. Run the full test suite to check for regressions\n"
                    "5. If tests pass, commit the changes"
                ),
                exit_criteria=[
                    "Failing test written and confirmed to fail",
                    "Fix implemented",
                    "All tests pass",
                    "Changes committed",
                ],
            ),
            WorkflowPhase.VERIFY: PhaseSpec(
                phase=WorkflowPhase.VERIFY,
                goal="Verify the fix is correct and complete",
                instructions=(
                    "1. Run the full test suite\n"
                    "2. Review the diff for unrelated changes\n"
                    "3. Check that the fix is minimal\n"
                    "4. Verify no secrets or debug artifacts remain\n"
                    "5. Confirm the original bug is resolved"
                ),
                exit_criteria=[
                    "All tests pass",
                    "Diff is minimal and focused",
                    "No unrelated changes",
                    "No secrets or debug code",
                ],
            ),
            WorkflowPhase.REPORT: PhaseSpec(
                phase=WorkflowPhase.REPORT,
                goal="Generate a summary and prepare for human review",
                instructions=(
                    "1. Generate a PR description\n"
                    "2. Summarize what was changed and why\n"
                    "3. Note any risks or follow-up items\n"
                    "4. Create the PR (or prepare the commit for review)"
                ),
                exit_criteria=[
                    "PR description written",
                    "Changes summarized",
                    "Ready for human review",
                ],
            ),
        }

    def _get_git_ref(self) -> str | None:
        """Get current git HEAD ref for checkpointing."""
        import subprocess

        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                cwd=self.cwd,
                timeout=5,
            )
            return result.stdout.strip() if result.returncode == 0 else None
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None
