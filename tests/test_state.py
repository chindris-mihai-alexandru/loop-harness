"""Tests for workflow state management."""

from loop_harness.core.state import (
    JobStatus,
    WorkflowPhase,
    WorkflowState,
    WorkflowStateStore,
)


def test_workflow_state_creation():
    state = WorkflowState(task="Fix bug #123")
    assert state.task == "Fix bug #123"
    assert state.phase == WorkflowPhase.INIT
    assert state.status == JobStatus.RUNNING
    assert len(state.job_id) == 12


def test_advance_phase():
    state = WorkflowState(task="Fix bug")
    state.advance_phase(WorkflowPhase.PLAN)
    assert state.phase == WorkflowPhase.PLAN


def test_record_decision():
    state = WorkflowState(task="Fix bug")
    state.advance_phase(WorkflowPhase.PLAN)
    state.record_decision("Use approach A", "It's simpler")
    assert len(state.decisions) == 1
    assert state.decisions[0].description == "Use approach A"
    assert state.decisions[0].phase == WorkflowPhase.PLAN


def test_record_failure():
    state = WorkflowState(task="Fix bug")
    state.advance_phase(WorkflowPhase.EXECUTE)
    state.record_failure("run tests", "ImportError in module X")
    assert len(state.failures) == 1
    assert state.failures[0].action == "run tests"


def test_checkpoint():
    state = WorkflowState(task="Fix bug")
    state.advance_phase(WorkflowPhase.EXECUTE)
    cp = state.create_checkpoint("after_test_write", git_ref="abc123")
    assert cp.label == "after_test_write"
    assert cp.git_ref == "abc123"
    assert len(state.checkpoints) == 1


def test_phase_attempts():
    state = WorkflowState(task="Fix bug")
    state.advance_phase(WorkflowPhase.EXECUTE)
    assert state.increment_phase_attempts() == 1
    assert state.increment_phase_attempts() == 2
    assert state.phase_attempts["execute"] == 2


def test_state_store_roundtrip(tmp_path):
    store = WorkflowStateStore(base_dir=tmp_path)
    state = WorkflowState(task="Fix bug #456")
    state.record_decision("Do X", "Because Y")

    store.save(state)
    loaded = store.get(state.job_id)

    assert loaded is not None
    assert loaded.task == "Fix bug #456"
    assert len(loaded.decisions) == 1


def test_state_store_list_all(tmp_path):
    store = WorkflowStateStore(base_dir=tmp_path)

    state1 = WorkflowState(task="Task 1")
    state2 = WorkflowState(task="Task 2")
    store.save(state1)
    store.save(state2)

    all_states = store.list_all()
    assert len(all_states) == 2
