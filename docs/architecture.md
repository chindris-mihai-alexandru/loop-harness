# loop-harness — Architecture Plan v2

**Date**: 2025-05-05  
**POC**: Mihai Chindris  
**TL;DR**: A workflow-memory-first orchestration harness that wraps AdaL CLI to enable long-running, recoverable, multi-phase coding workflows. Works with OpenBrain (MCP memory server) as the persistence layer.

---

## 1. Ecosystem Overview

```
┌──────────────────────────────────────────────────────────────┐
│                     Developer (You)                            │
└──────────────────────┬───────────────────────────────────────┘
                       │ invokes
                       ▼
┌──────────────────────────────────────────────────────────────┐
│              loop-harness (Orchestration Layer)                │
│                                                               │
│  • Decomposes jobs into phases                                │
│  • Manages checkpoints, rollback, recovery                    │
│  • Tracks workflow state (goal, decisions, failures)           │
│  • Stacked loops: Job → Phase → Turn                          │
│  • Codifies failure rules (ratchet)                           │
│                                                               │
│  Does NOT contain an LLM — delegates to AdaL CLI              │
└────────────────┬──────────────────────┬──────────────────────┘
                 │ delegates turns      │ reads/writes memory
                 ▼                      ▼
┌────────────────────────────┐  ┌─────────────────────────────┐
│        AdaL CLI             │  │     OpenBrain (MCP)          │
│                             │  │                              │
│  • The LLM brain            │  │  • Persistent memory store   │
│  • Tool calling (file,bash) │  │  • Hybrid BM25 + vector      │
│  • MCP server integration   │◄─│  • Cross-session recall      │
│  • Skills & plugins          │  │  • Workflow journal storage  │
│  • Multi-model support       │  │  • Decision/failure history  │
│  • AGENTS.md context         │  │  • Local-first (LanceDB)    │
└────────────────────────────┘  └─────────────────────────────┘
```

### Roles:

| Component | Role | Analogy |
|-----------|------|---------|
| **loop-harness** | The **foreman** — plans the work, tracks progress, handles recovery | Project manager |
| **AdaL CLI** | The **skilled worker** — does the actual coding/tool-calling | Engineer |
| **OpenBrain** | The **institutional memory** — remembers everything across sessions | Team wiki/knowledge base |

### Integration Model (CRITICAL):

- **loop-harness** is EXTERNAL to AdaL CLI — it invokes AdaL, doesn't fork it
- **OpenBrain** is an MCP server that AdaL CLI connects to natively (via `.mcp.json`)
- Neither tool modifies AdaL CLI internals — they are additive enhancement layers
- This means: upstream AdaL updates won't break our integration
- We ride the AdaL CLI upgrade train for free

---

## 2. Why This Architecture

### Problem with current AdaL CLI (and all coding agents):
- Great at single turns and short tasks
- Degrades on 50-500 tool call workflows
- No memory of what failed and why
- No structured recovery when things go wrong
- Compaction loses critical decision context
- No cross-session learning

### What loop-harness adds (the outer loops):
- **Job decomposition** into phases with clear entry/exit criteria
- **Workflow state tracking** that survives compaction (stored in OpenBrain)
- **Checkpoint + rollback** when a strategy fails
- **Recovery logic** that tries alternatives before giving up
- **Ratchet rules** that prevent repeating mistakes
- **Human handoff points** with structured context

### What OpenBrain adds (the memory moat):
- **Persistent recall** across sessions (not just chat history)
- **Hybrid search** (BM25 + vector) for finding relevant past decisions
- **Workflow journal** — every action, decision, failure stored durably
- **Context injection** — loop-harness queries OpenBrain before each phase
- **Learning accumulation** — the system gets better over time

---

## 3. How loop-harness Drives AdaL CLI

loop-harness doesn't contain its own LLM. It uses AdaL CLI as the execution engine.

### Invocation Model:

```python
# Option A: CLI invocation (simplest, most decoupled)
async def execute_turn(self, prompt: str, cwd: str) -> TurnResult:
    """Invoke AdaL CLI for a single turn with a crafted prompt."""
    result = await run_adal_cli(
        prompt=prompt,
        cwd=cwd,
        agents_md=self.generate_phase_agents_md(),  # Dynamic AGENTS.md per phase
        timeout=300,
    )
    return self.parse_turn_result(result)

# Option B: Headless/API mode (if AdaL supports it)
async def execute_turn(self, prompt: str, cwd: str) -> TurnResult:
    """Use AdaL's headless mode for programmatic invocation."""
    result = await adal_headless(
        prompt=prompt,
        cwd=cwd,
        model="claude-sonnet-4",
        max_turns=10,
    )
    return self.parse_turn_result(result)
```

### Phase-specific AGENTS.md:

loop-harness generates a **dynamic AGENTS.md** for each phase, injecting:
- Current goal and constraints
- What's been tried so far
- What failed and why (from OpenBrain)
- Specific instructions for this phase
- Rules from the ratchet

This is how we steer AdaL without modifying its internals — we control its context.

---

## 4. Stacked Loop Architecture

```
OUTER LOOP (Job Level)
│
├── Decompose job into phases
├── For each phase:
│   │
│   ├── MIDDLE LOOP (Phase Level)
│   │   │
│   │   ├── Build phase prompt (goal + context from OpenBrain)
│   │   ├── Generate phase-specific AGENTS.md
│   │   ├── For each turn:
│   │   │   │
│   │   │   ├── INNER LOOP (Turn Level — runs inside AdaL CLI)
│   │   │   │   └── AdaL does: context → LLM → tool call → observe
│   │   │   │
│   │   │   ├── Parse AdaL output
│   │   │   ├── Log to OpenBrain journal
│   │   │   └── Check exit criteria
│   │   │
│   │   ├── Validate phase completion
│   │   ├── If failed: assess → rollback? retry? escalate?
│   │   └── Checkpoint state
│   │
│   └── Phase transition
│
├── Job complete → report
└── Codify learnings (ratchet)
```

---

## 5. OpenBrain Integration

### Current OpenBrain capabilities (from existing repo):
- MCP server via `agent-memory-mcp`
- LanceDB with hybrid BM25 + vector search
- Hardcopy JSON mirror
- Local-first, no API keys needed

### What we add for loop-harness support:

```
OpenBrain MCP Tools (exposed to AdaL via MCP):
├── store_memory(content, tags, metadata)     # Existing
├── search_memory(query, filters)             # Existing
├── store_decision(decision, rationale, context)  # NEW
├── store_failure(action, error, analysis)        # NEW
├── get_workflow_state(job_id)                    # NEW
├── update_workflow_state(job_id, state)          # NEW
├── search_similar_failures(description)         # NEW
├── get_ratchet_rules(context)                   # NEW
```

### Memory Schema for Workflows:

```python
# Stored in OpenBrain (queryable via MCP)
WorkflowEntry:
  job_id: str
  phase: str
  event_type: "decision" | "failure" | "checkpoint" | "tool_call" | "phase_change"
  content: str           # Human-readable description
  metadata: dict         # Structured data (files changed, errors, etc.)
  embedding: vector      # For semantic search
  timestamp: datetime
  tags: list[str]        # For BM25 filtering
```

---

## 6. Concrete Workflow Example

### "Fix issue #123: API returns 500 on empty payload"

```
loop-harness receives: "Fix issue #123"

1. OUTER LOOP starts job
   └── Queries OpenBrain: "Any similar past failures for this API?"
   └── Gets back: "Last time, issue was in validation middleware"

2. PHASE: PLAN
   └── Generates AGENTS.md with: goal, past context, constraints
   └── Invokes AdaL: "Read issue #123, identify affected files, form hypothesis"
   └── AdaL returns: hypothesis + affected files list
   └── Logs to OpenBrain: decision("hypothesis: missing null check in validator")
   └── Checkpoint: plan_complete

3. PHASE: EXECUTE
   └── Generates AGENTS.md: "Write failing test, implement minimal fix, run tests"
   └── Invokes AdaL: crafted prompt with phase instructions
   └── AdaL does the actual coding work (multiple turns)
   └── Logs each turn result to OpenBrain
   └── Checkpoint: fix_implemented

4. PHASE: VERIFY
   └── Invokes AdaL: "Run full test suite, check for regressions"
   └── If tests fail:
       └── Assess: is this a minor issue (fix forward) or wrong approach (rollback)?
       └── Logs failure to OpenBrain
       └── Either: retry with fix, or rollback to plan_complete and re-plan
   └── Checkpoint: verified

5. PHASE: REPORT
   └── Invokes AdaL: "Generate PR description, summarize changes"
   └── Human handoff: "PR ready for review"
   └── Logs completion to OpenBrain
   └── Ratchet: if anything went wrong, codify the rule
```

---

## 7. Technology Decisions (Final)

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Language | Python 3.12+ | Matches AdaL ecosystem, rapid iteration |
| Async | asyncio | Native, no framework lock-in |
| AdaL invocation | CLI subprocess + headless mode | Maximum decoupling |
| Memory storage | OpenBrain MCP server | Already built, local-first, hybrid search |
| Workflow state | OpenBrain + local JSON checkpoint files | Durable + fast |
| Serialization | Pydantic v2 | Validation, good DX, industry standard |
| CLI | typer | Clean, typed, modern |
| Testing | pytest + pytest-asyncio | Standard |
| Packaging | uv + pyproject.toml | Fast, modern |

### Decisions made:
- **Pydantic v2 over msgspec**: Better ecosystem compatibility, more validation features
- **typer over click**: Less boilerplate, type hints as the API
- **OpenBrain over SQLite for memory**: Already exists, MCP-native, hybrid search included
- **Subprocess over SDK for AdaL**: Maximum decoupling, survives upstream changes
- **Single-threaded for MVP**: Add parallelism in v0.2 when patterns are proven

---

## 8. Directory Structure

```
loop-harness/
├── docs/
│   ├── architecture.md           # This document
│   ├── workflows/                # Example workflow definitions
│   └── handoffs/                 # Session handoff prompts
├── src/
│   └── loop_harness/
│       ├── __init__.py
│       ├── cli.py                # CLI entry point (typer)
│       ├── core/
│       │   ├── __init__.py
│       │   ├── engine.py         # Outer + middle loop orchestration
│       │   ├── turn.py           # AdaL CLI invocation wrapper
│       │   ├── state.py          # Workflow state machine
│       │   ├── memory.py         # OpenBrain MCP client
│       │   └── phases.py         # Phase definitions + transitions
│       ├── tools/
│       │   ├── __init__.py
│       │   ├── adal_driver.py    # AdaL CLI subprocess driver
│       │   ├── agents_md.py      # Dynamic AGENTS.md generator
│       │   └── checkpoint.py     # Checkpoint/rollback logic
│       ├── workflows/
│       │   ├── __init__.py
│       │   ├── base.py           # Workflow protocol
│       │   └── templates/
│       │       ├── bug_fix.py
│       │       ├── feature.py
│       │       └── refactor.py
│       ├── ratchet/
│       │   ├── __init__.py
│       │   ├── rules.py          # Failure → rule codification
│       │   └── loader.py         # Load rules from config
│       └── config/
│           ├── __init__.py
│           └── settings.py       # Global + per-project config
├── tests/
│   ├── unit/
│   └── integration/
├── examples/
│   └── fix_bug.py               # End-to-end example
├── pyproject.toml
├── README.md
└── AGENTS.md                     # Meta: rules for loop-harness itself
```

---

## 9. MVP Scope (v0.1)

### In scope:
- [ ] Core engine: outer loop (job) + middle loop (phase)
- [ ] AdaL CLI driver (subprocess invocation)
- [ ] Dynamic AGENTS.md generation per phase
- [ ] OpenBrain MCP client (store/query workflow memory)
- [ ] Single workflow: `bug_fix` template
- [ ] Checkpoint/rollback at phase boundaries
- [ ] Basic recovery: retry + rollback + escalate
- [ ] CLI: `loop run "Fix issue #123"` / `loop resume <job-id>`
- [ ] Journal logging to OpenBrain

### Not in MVP:
- Parallel phase execution
- Ratchet/learning system (v0.2)
- Multiple workflow templates (v0.2)
- AdaL headless mode (depends on upstream support)
- Web UI
- Remote execution

---

## 10. Integration with AdaL CLI — Non-Invasive Pattern

### How we enhance AdaL without touching its code:

1. **MCP server (OpenBrain)**: AdaL connects to it natively via `.mcp.json`
   - AdaL can query memory, store findings, recall past decisions
   - Zero code changes to AdaL needed

2. **AGENTS.md injection**: loop-harness writes a dynamic AGENTS.md before each invocation
   - Controls AdaL's behavior per phase
   - Injects constraints, past context, phase-specific instructions
   - AdaL reads AGENTS.md natively — it's a core feature

3. **CLI subprocess**: loop-harness calls `adal` as a subprocess
   - Captures output, parses results
   - Maximum decoupling from AdaL internals

4. **Skills (future)**: Could publish a `loop-harness` skill to the AdaL marketplace
   - Would let AdaL users invoke loop-harness workflows from within AdaL
   - Skill reads: "When user says 'loop fix <issue>', invoke loop-harness"

### What survives AdaL upgrades:
- MCP is a stable protocol → OpenBrain keeps working
- AGENTS.md is a documented feature → context injection keeps working
- CLI interface is stable → subprocess invocation keeps working
- Skills are versioned → marketplace integration keeps working

---

## 11. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| AdaL CLI output format changes | Broken parsing | Version-pinned regex + fallback to raw output |
| AdaL headless mode not available | Can't programmatically invoke cleanly | Use `--print` or pipe mode, or parse TUI output |
| OpenBrain MCP server instability | Memory loss | Local JSON checkpoint as fallback, hardcopy enabled |
| Workflow phases too rigid | Bad results on unusual tasks | Allow "freeform" phase that passes through to AdaL directly |
| Token budget exceeded in one phase | Incomplete work | Phase budget limits + graceful handoff to next phase |
| Recovery loops infinitely | Token/cost waste | Max 3 retries per phase, then escalate to human |

---

## 12. Next Steps

1. ✅ Create repo + push to GitHub
2. ✅ Architecture plan v2 (this document)
3. **→ Scaffold project** (pyproject.toml, src layout, tests)
4. Implement AdaL CLI driver (subprocess invocation + output parsing)
5. Implement OpenBrain MCP client
6. Implement core engine (outer + middle loops)
7. Implement dynamic AGENTS.md generation
8. Implement `bug_fix` workflow template
9. Wire up CLI (`loop run` / `loop resume`)
10. Integration test: fix a real bug end-to-end
