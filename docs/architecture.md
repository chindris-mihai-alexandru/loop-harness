# loop-harness — Architecture Plan

**Date**: 2025-05-05  
**POC**: Mihai Chindris  
**TL;DR**: A workflow-memory-first orchestration harness for long-running AI coding tasks. Differentiates from proprietary/OSS harnesses by treating the *job* as the primary unit of state — not the conversation.

---

## 1. Core Thesis

Proprietary harnesses (Claude Code, Codex CLI, Cursor) optimize for **single-turn tool calling**. They excel at short interactions but degrade on:
- Multi-step tasks spanning 50–500 tool calls
- Recovery after bad model moves
- Tasks requiring organizational context/rules
- Long-running workflows where earlier decisions constrain later ones

**loop-harness** inverts the priority: the harness is a **workflow executor with an LLM brain**, not a chat interface with tools bolted on.

---

## 2. Key Differentiators

| Dimension | Proprietary Harnesses | loop-harness |
|-----------|----------------------|--------------|
| Primary unit | Conversation/message | Workflow/job |
| State | Chat history + compaction | Structured workflow state machine |
| Memory | Token window + summary | Persistent workflow journal + decisions log |
| Recovery | Retry or restart | Checkpoint + rollback + alternative strategy |
| Human interaction | Approval prompts | Defined handoff points with context |
| Orchestration | Single while-loop | Stacked loops (plan → execute → verify → report) |
| Learning | Per-session | Cross-session ratchet (codified failure rules) |

---

## 3. Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│                    OUTER LOOP (Job)                       │
│  ┌─────────────────────────────────────────────────┐    │
│  │              MIDDLE LOOP (Phase)                  │    │
│  │  ┌─────────────────────────────────────────┐    │    │
│  │  │         INNER LOOP (Turn)                │    │    │
│  │  │                                          │    │    │
│  │  │  Context → LLM → Tool Call → Observe     │    │    │
│  │  │         ↑________________________↓       │    │    │
│  │  └─────────────────────────────────────────┘    │    │
│  │                                                  │    │
│  │  Phases: Plan → Execute → Verify → Report       │    │
│  └─────────────────────────────────────────────────┘    │
│                                                          │
│  Job: decompose → assign phases → checkpoint → complete  │
└─────────────────────────────────────────────────────────┘
         │                    │                    │
    ┌────▼────┐        ┌─────▼─────┐       ┌─────▼─────┐
    │ Workflow │        │   Tool    │       │ Provider  │
    │ Memory   │        │ Registry  │       │  Layer    │
    └────┬────┘        └───────────┘       └───────────┘
         │
    ┌────▼────┐
    │ Journal │  (append-only event log)
    └─────────┘
```

---

## 4. Component Design

### 4.1 Workflow Memory (the key differentiator)

NOT chat history. Structured state that answers:
- What is the goal?
- What has been tried?
- What worked / what failed and why?
- What constraints/rules apply?
- What decisions were made and their rationale?
- What's the next safest action?
- Where does a human need to weigh in?

```python
@dataclass
class WorkflowMemory:
    goal: str                          # What we're trying to accomplish
    constraints: list[str]             # Rules that must not be violated
    decisions: list[Decision]          # Choices made + rationale
    hypotheses: list[Hypothesis]       # Things we're testing
    failures: list[Failure]            # What went wrong + why
    artifacts: dict[str, str]          # Files created/modified
    checkpoints: list[Checkpoint]      # Rollback points
    handoff_queue: list[HandoffItem]   # Items needing human review
    phase: WorkflowPhase              # Current execution phase
    context_refs: list[str]           # Key files/resources for this job
```

### 4.2 Journal (Event Sourcing)

Every action is recorded as an immutable event. This enables:
- Full replay of any workflow
- Post-hoc analysis of what went wrong
- Cross-session learning (ratchet)
- Audit trail for compliance

```python
@dataclass
class JournalEntry:
    timestamp: datetime
    event_type: EventType  # TOOL_CALL, DECISION, FAILURE, CHECKPOINT, HANDOFF, PHASE_CHANGE
    phase: WorkflowPhase
    data: dict[str, Any]
    outcome: Outcome | None  # SUCCESS, FAILURE, PENDING
    tokens_used: int
```

### 4.3 Stacked Loops

**Inner Loop** (Turn-level): Classic tool-calling loop. LLM sees context, calls tools, observes results.
- Responsible for: single coherent action sequences
- Terminates on: tool result, error, or token budget

**Middle Loop** (Phase-level): Manages workflow phases.
- Phases: `PLAN → EXECUTE → VERIFY → REPORT`
- Each phase has entry/exit criteria
- Can loop back (VERIFY fails → re-EXECUTE with new strategy)
- Responsible for: coherent multi-step progress toward a sub-goal

**Outer Loop** (Job-level): Orchestrates the full workflow.
- Decomposes the job into phases
- Manages checkpoints and rollback
- Triggers human handoffs
- Applies cross-session learning rules
- Responsible for: completing the job or failing gracefully

### 4.4 Tool System

Minimal, composable, filesystem-first:

```python
class Tool(Protocol):
    name: str
    description: str
    
    async def execute(self, params: dict, context: WorkflowContext) -> ToolResult: ...
    async def validate(self, params: dict) -> ValidationResult: ...
    async def rollback(self, execution_id: str) -> RollbackResult: ...  # NEW: tools can undo
```

Key design choices:
- **Rollback support**: Tools can declare undo operations (file edits → revert, git operations → reset)
- **Context-aware**: Tools receive workflow context, not just parameters
- **Validation first**: Tools validate before executing (catch bad model moves early)
- **Filesystem as state**: All intermediate work written to disk, not held in memory

Built-in tools:
- `file_read`, `file_edit`, `file_create` — with git-aware rollback
- `bash` — sandboxed, output-limited, with timeout
- `search` — codebase search (grep, glob, semantic)
- `checkpoint` — explicit workflow checkpoint
- `handoff` — request human input
- `memory_update` — update workflow memory explicitly

### 4.5 Provider Layer

Thin adapter over LLM APIs. Key features:
- Provider-agnostic tool schema translation
- Token budget management per phase
- Automatic model selection based on task complexity
- Streaming support for long generations

### 4.6 Recovery & Rollback

When things go wrong (and they will):

1. **Detection**: Verify phase catches inconsistencies, test failures, or constraint violations
2. **Assessment**: Outer loop evaluates severity (minor fixable vs. strategy failure)
3. **Rollback**: Restore to last checkpoint if needed
4. **Re-plan**: Generate alternative strategy using failure context
5. **Ratchet**: Codify the failure pattern as a rule for future runs

```python
class RecoveryStrategy(Enum):
    RETRY_SAME = "retry"           # Transient error, try again
    FIX_FORWARD = "fix_forward"    # Minor issue, patch and continue
    ROLLBACK_REATTEMPT = "rollback" # Bad path, go back and try differently
    ESCALATE = "escalate"          # Need human help
    ABORT = "abort"                # Unrecoverable
```

### 4.7 Human Handoff Points

Not just "approve Y/N" but structured handoff:

```python
@dataclass
class HandoffItem:
    reason: str                    # Why human input is needed
    context: str                   # What the agent knows so far
    options: list[str] | None      # Suggested choices (if any)
    blocking: bool                 # Can workflow continue without this?
    deadline: datetime | None      # When does this need resolution?
```

---

## 5. Directory Structure

```
loop-harness/
├── docs/
│   ├── architecture.md           # This document
│   └── workflows/                # Example workflow definitions
├── src/
│   └── loop_harness/
│       ├── __init__.py
│       ├── cli.py                # CLI entry point
│       ├── core/
│       │   ├── __init__.py
│       │   ├── engine.py         # Main orchestration (outer + middle loops)
│       │   ├── turn.py           # Inner loop (single turn execution)
│       │   ├── state.py          # Workflow state machine
│       │   └── memory.py         # WorkflowMemory implementation
│       ├── tools/
│       │   ├── __init__.py
│       │   ├── registry.py       # Tool registration and dispatch
│       │   ├── base.py           # Tool protocol + base classes
│       │   └── builtin/
│       │       ├── __init__.py
│       │       ├── file_ops.py
│       │       ├── bash.py
│       │       ├── search.py
│       │       ├── checkpoint.py
│       │       ├── handoff.py
│       │       └── memory_ops.py
│       ├── workflows/
│       │   ├── __init__.py
│       │   ├── definition.py     # Workflow DSL / schema
│       │   ├── phases.py         # Phase definitions + transitions
│       │   └── templates/        # Pre-built workflow templates
│       │       ├── bug_fix.py
│       │       ├── feature.py
│       │       └── refactor.py
│       ├── providers/
│       │   ├── __init__.py
│       │   ├── base.py           # LLM provider protocol
│       │   ├── anthropic.py
│       │   └── openai.py
│       ├── persistence/
│       │   ├── __init__.py
│       │   ├── store.py          # Workflow state persistence
│       │   └── journal.py        # Append-only event journal
│       └── ratchet/
│           ├── __init__.py
│           ├── rules.py          # Failure → rule codification
│           └── loader.py         # Load rules from AGENTS.md / config
├── tests/
│   ├── unit/
│   └── integration/
├── examples/
│   ├── bug_to_patch.py           # "Bug report → validated patch" workflow
│   └── dep_upgrade.py            # "Upgrade dep across monorepo" workflow
├── pyproject.toml
├── README.md
└── AGENTS.md                     # Ratchet rules file
```

---

## 6. Example Workflow: Bug Report → Validated Patch

```
JOB: "Fix issue #123: API returns 500 on empty payload"

PHASE 1: PLAN
  - Read issue description
  - Identify likely affected files
  - Form hypothesis about root cause
  - Define success criteria (test that reproduces → test that passes)
  → Checkpoint: plan_complete

PHASE 2: EXECUTE  
  - Write failing test that reproduces the bug
  - Run test → confirm it fails (validates understanding)
  - Implement fix (smallest change that passes)
  - Run full test suite
  → Checkpoint: fix_implemented

PHASE 3: VERIFY
  - All tests pass?
  - Fix is minimal? (no unrelated changes)
  - No regressions in related areas?
  - Constraints satisfied? (code style, no secrets, etc.)
  → If FAIL: rollback to fix_implemented, re-execute with alternative

PHASE 4: REPORT
  - Generate PR description
  - Summarize what was done and why
  - Note any risks or follow-up items
  - Handoff to human for review
```

---

## 7. Technology Choices

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Language | Python 3.12+ | Ecosystem, async, typing, rapid iteration |
| Async | asyncio | Native, no framework lock-in |
| Persistence | SQLite + JSON files | Local-first, no external deps, portable |
| Serialization | msgspec or pydantic | Fast, typed, validation built-in |
| CLI | click or typer | Simple, well-tested |
| LLM SDK | litellm | Provider-agnostic, handles routing |
| Testing | pytest + pytest-asyncio | Standard |
| Packaging | uv + pyproject.toml | Modern, fast |

---

## 8. Design Principles

1. **Job-first, not chat-first**: The workflow is the primary abstraction, not the conversation
2. **Filesystem is truth**: All state lives on disk, memory is just a view
3. **Fail forward with rollback**: Every action is undoable, every state is recoverable
4. **Compound learning**: Every failure becomes a rule (ratchet never goes backward)
5. **Human-in-the-loop by design**: Handoffs are first-class, not afterthoughts
6. **Minimal inner loop**: Keep the tool-calling loop simple; complexity lives in outer loops
7. **Observable everything**: Journal captures all events for replay and debugging
8. **Opinionated workflows**: Ship with real workflow templates, not just primitives

---

## 9. MVP Scope (v0.1)

For the first working version:

- [ ] Core engine with 3-loop architecture (inner/middle/outer)
- [ ] WorkflowMemory with basic state tracking
- [ ] Journal with append-only event log
- [ ] Tool system: file_ops, bash, search, checkpoint
- [ ] Single provider: Anthropic Claude
- [ ] Single workflow template: bug_fix
- [ ] CLI: `loop run "Fix issue #123"` / `loop resume <job-id>`
- [ ] Persistence: SQLite for state, JSON for journal
- [ ] Basic recovery: retry + rollback to checkpoint

**Not in MVP**:
- Multi-provider routing
- Ratchet/learning system
- Human handoff UI (CLI-only for now)
- Workflow DSL (hardcoded templates)
- Parallel execution
- Remote/cloud execution

---

## 10. Open Questions

1. **Workflow definition format**: YAML DSL? Python decorators? Dataclass-based?
2. **Context window management**: How aggressively to compact vs. offload to memory?
3. **Token budget allocation**: How to distribute budget across phases?
4. **Checkpoint granularity**: Every tool call? Phase boundaries only? Configurable?
5. **Cross-session learning**: File-based rules? SQLite? Both?
6. **Concurrency model**: Single-threaded first, or design for parallelism from day 1?

---

## 11. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Over-engineering the state machine | Delays MVP | Start with 4 fixed phases, make configurable later |
| Journal grows too large | Performance | Rotation + archival, summary views |
| Models don't follow phase boundaries | Broken workflows | Strong system prompts per phase + validation |
| Recovery loops infinitely | Token waste | Max retry budget per phase + escalation |
| Tool rollback is incomplete | Corrupted state | Git as ultimate rollback (all work on branch) |

---

## Next Steps

1. ✅ Create repo + push to GitHub
2. 📋 **Review this architecture** ← YOU ARE HERE
3. Set up project scaffolding (pyproject.toml, src layout, CI)
4. Implement core engine (3-loop architecture)
5. Implement WorkflowMemory + Journal
6. Implement tool system (file, bash, search)
7. Implement bug_fix workflow template
8. Wire up Anthropic provider
9. Build CLI
10. Integration test with a real bug fix
