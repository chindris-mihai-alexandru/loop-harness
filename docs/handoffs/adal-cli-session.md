# AdaL CLI Integration Session Handoff

## Context

You're working on integrating **loop-harness** and **OpenBrain** with **AdaL CLI** — without modifying AdaL's internals.

AdaL CLI is a proprietary-ish coding agent by SylphAI (repo: `SylphAI-Inc/adal-cli` is docs-only OSS). We use it as-is and enhance it externally.

### The ecosystem:

```
loop-harness (orchestrator) → AdaL CLI (LLM brain) ← OpenBrain (MCP memory)
```

### Integration points (all non-invasive):

1. **MCP server connection** (`.mcp.json`):
   - AdaL natively supports MCP servers
   - OpenBrain connects as `agent-memory` MCP server
   - Zero code changes to AdaL needed
   - Config goes in project-level `.mcp.json`

2. **AGENTS.md injection**:
   - AdaL reads `AGENTS.md` from project root (core feature)
   - loop-harness generates dynamic AGENTS.md per workflow phase
   - Injects: goal, constraints, past context, phase instructions, ratchet rules
   - This is how we steer AdaL's behavior without touching its code

3. **CLI subprocess invocation**:
   - loop-harness calls `adal` as subprocess
   - Needs to discover: headless mode, `--print` flag, pipe-friendly output
   - Parse output to determine what happened (files changed, tests run, etc.)

4. **Skills marketplace (future)**:
   - Could publish a `loop-harness` skill
   - Would let users invoke workflows from within AdaL: "loop fix #123"

### What needs investigation:

1. **AdaL headless mode**: Does `adal` support non-interactive invocation?
   - Check: `adal --help`, `adal --print`, any pipe/batch mode
   - The docs mention "headless mode" in changelog — find specifics

2. **Output format**: What does AdaL output look like when invoked programmatically?
   - Structured JSON? Plain text? TUI escape codes?
   - Need to parse: files modified, commands run, test results, errors

3. **MCP tool discovery**: Confirm AdaL can see and invoke OpenBrain's tools
   - Test: add `.mcp.json` with agent-memory config, run AdaL, check `/mcp` or tool list

4. **AGENTS.md behavior**: How does AdaL use AGENTS.md?
   - Is it injected into system prompt? Context? Per-turn?
   - Can we have both a project AGENTS.md AND a phase-specific one?
   - Nesting? Inheritance?

5. **ACP (Agent Client Protocol)**: AdaL mentions custom ACP support
   - This is the Zed/JetBrains protocol for editor↔agent communication
   - Could be a better integration path than subprocess in the future
   - Spec: `github.com/agentclientprotocol/agent-client-protocol`

### Architecture reference:
- Full ecosystem plan: `/Volumes/990Pro2TB/MyProjects/loop-harness/docs/architecture.md`
- OpenBrain repo: `/Volumes/990Pro2TB/MyProjects/OpenBrain`
- loop-harness repo: `/Volumes/990Pro2TB/MyProjects/loop-harness`

### Key constraints:
- NEVER modify AdaL CLI internals
- All integrations must survive AdaL upstream updates
- Prefer stable protocols (MCP, AGENTS.md, CLI) over internal APIs
- If AdaL changes break us, we adapt our layer — not theirs
