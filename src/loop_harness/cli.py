"""CLI entry point for loop-harness."""

from __future__ import annotations

from typing import Optional

import typer
from rich.console import Console

app = typer.Typer(
    name="loop",
    help="Workflow orchestration harness for long-running AI coding tasks.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def run(
    task: str = typer.Argument(help="Task description (e.g. 'Fix issue #123')"),
    workflow: str = typer.Option("bug_fix", "--workflow", "-w", help="Workflow template to use"),
    cwd: Optional[str] = typer.Option(None, "--cwd", "-C", help="Working directory"),
    max_retries: int = typer.Option(3, "--max-retries", help="Max retries per phase"),
) -> None:
    """Run a workflow job."""
    from loop_harness.core.engine import Engine

    console.print(f"[bold green]loop-harness[/] Starting job: {task}")
    console.print(f"  Workflow: {workflow}")
    console.print(f"  CWD: {cwd or '.'}")

    engine = Engine(cwd=cwd, max_retries=max_retries)
    engine.run_job(task=task, workflow_name=workflow)


@app.command()
def resume(
    job_id: str = typer.Argument(help="Job ID to resume"),
) -> None:
    """Resume a previously checkpointed job."""
    from loop_harness.core.engine import Engine

    console.print(f"[bold yellow]loop-harness[/] Resuming job: {job_id}")

    engine = Engine()
    engine.resume_job(job_id=job_id)


@app.command()
def status(
    job_id: Optional[str] = typer.Argument(None, help="Job ID (omit for all jobs)"),
) -> None:
    """Show status of running/completed jobs."""
    from loop_harness.core.state import WorkflowStateStore

    store = WorkflowStateStore()
    if job_id:
        state = store.get(job_id)
        if state:
            console.print(state.model_dump_json(indent=2))
        else:
            console.print(f"[red]Job {job_id} not found[/]")
    else:
        jobs = store.list_all()
        for job in jobs:
            console.print(f"  {job.job_id} | {job.phase} | {job.status}")


if __name__ == "__main__":
    app()
