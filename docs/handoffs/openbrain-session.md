# OpenBrain Session Handoff

## Context

You're working on **OpenBrain** — a local-first MCP memory server at `/Volumes/990Pro2TB/MyProjects/OpenBrain` (GitHub: `Mihai-Codes/OpenBrain`).

OpenBrain is part of a three-piece ecosystem:

```
loop-harness (orchestrator) → AdaL CLI (LLM brain) ← OpenBrain (MCP memory)
```

### Current state:
- Repo has basic scaffold: MCP config templates, macOS LaunchAgent, shell scripts
- Uses `agent-memory-mcp` (npm package) as the MCP server backend
- LanceDB + hybrid BM25/vector search + local ONNX embeddings
- Originally targeted OpenCode, now **primary target is AdaL CLI**

### What needs to happen:

1. **Retarget to AdaL CLI**: Update README, configs, and examples to target AdaL CLI as the primary consumer. OpenCode/Claude Desktop are secondary.

2. **Add workflow memory tools**: The `agent-memory-mcp` package provides `store_memory` and `search_memory`. We need to either:
   - Extend it with custom tools (fork or wrapper), OR
   - Build a thin wrapper MCP server that adds workflow-specific tools on top
   
   New tools needed:
   - `store_decision(decision, rationale, context, job_id)`
   - `store_failure(action, error, analysis, job_id)`
   - `get_workflow_state(job_id)`
   - `update_workflow_state(job_id, state)`
   - `search_similar_failures(description)`
   - `get_ratchet_rules(context)`

3. **AdaL MCP config**: Create `.mcp.json` template specifically for AdaL CLI projects that connects to OpenBrain.

4. **Memory schema**: Define the structured schema for workflow entries (job_id, phase, event_type, content, metadata, tags, timestamp).

5. **Test end-to-end**: Verify AdaL CLI can connect to OpenBrain MCP, store a memory, and retrieve it via hybrid search.

### Architecture reference:
- Full ecosystem plan: `/Volumes/990Pro2TB/MyProjects/loop-harness/docs/architecture.md`
- loop-harness repo: `github.com/chindris-mihai-alexandru/loop-harness`

### Key decisions already made:
- Local-first, no cloud dependency
- Hybrid BM25 + vector search (proven better recall than either alone)
- MCP as the integration protocol (AdaL supports it natively)
- OpenBrain should work standalone (useful even without loop-harness)
- Hardcopy (JSON mirror) stays enabled for debugging/portability

### Priority order:
1. Retarget README/configs to AdaL CLI
2. Define workflow memory schema
3. Decide: extend agent-memory-mcp vs. build wrapper MCP server
4. Implement workflow-specific tools
5. Create AdaL-specific .mcp.json template
6. Test with AdaL CLI
