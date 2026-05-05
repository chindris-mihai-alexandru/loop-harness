"""OpenBrain MCP client — interface to persistent workflow memory."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class MemoryEntry:
    """A single entry stored in OpenBrain."""

    content: str
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class OpenBrainClient:
    """Client for interacting with OpenBrain MCP memory server.

    For MVP, this communicates with the agent-memory-mcp server via its CLI interface.
    In production, this would use the MCP protocol directly over stdio/SSE.
    """

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or "~/.openbrain/memory-db"
        self._available: bool | None = None

    @property
    def available(self) -> bool:
        """Check if OpenBrain MCP server is reachable."""
        if self._available is None:
            try:
                result = subprocess.run(
                    ["which", "agent-memory-mcp"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self._available = result.returncode == 0
            except (subprocess.TimeoutExpired, FileNotFoundError):
                self._available = False
        return self._available

    async def store_decision(
        self,
        job_id: str,
        decision: str,
        rationale: str,
        phase: str,
        context: str = "",
    ) -> bool:
        """Store a workflow decision in OpenBrain."""
        entry = MemoryEntry(
            content=f"[DECISION] {decision}\nRationale: {rationale}\nContext: {context}",
            tags=["workflow", "decision", f"job:{job_id}", f"phase:{phase}"],
            metadata={"job_id": job_id, "phase": phase, "type": "decision"},
        )
        return await self._store(entry)

    async def store_failure(
        self,
        job_id: str,
        action: str,
        error: str,
        analysis: str = "",
        phase: str = "",
    ) -> bool:
        """Store a workflow failure in OpenBrain."""
        entry = MemoryEntry(
            content=f"[FAILURE] Action: {action}\nError: {error}\nAnalysis: {analysis}",
            tags=["workflow", "failure", f"job:{job_id}", f"phase:{phase}"],
            metadata={"job_id": job_id, "phase": phase, "type": "failure"},
        )
        return await self._store(entry)

    async def search_similar_failures(self, description: str, limit: int = 5) -> list[dict]:
        """Search for similar past failures."""
        return await self._search(
            query=f"failure {description}",
            tags=["failure"],
            limit=limit,
        )

    async def get_context_for_phase(self, job_id: str, phase: str) -> dict[str, Any]:
        """Get relevant context for a workflow phase from memory."""
        results = await self._search(
            query=f"job:{job_id} phase decisions failures",
            tags=[f"job:{job_id}"],
            limit=20,
        )
        return {
            "entries": results,
            "job_id": job_id,
            "phase": phase,
        }

    async def _store(self, entry: MemoryEntry) -> bool:
        """Store an entry via OpenBrain. Returns True on success."""
        if not self.available:
            # Fallback: write to local JSON file
            return self._store_local_fallback(entry)
        # TODO: Implement MCP protocol communication
        # For now, use local fallback
        return self._store_local_fallback(entry)

    async def _search(
        self, query: str, tags: list[str] | None = None, limit: int = 5
    ) -> list[dict]:
        """Search OpenBrain memory. Returns matching entries."""
        if not self.available:
            return self._search_local_fallback(query, tags, limit)
        # TODO: Implement MCP protocol communication
        return self._search_local_fallback(query, tags, limit)

    def _store_local_fallback(self, entry: MemoryEntry) -> bool:
        """Fallback: store to local JSON journal when OpenBrain is unavailable."""
        from pathlib import Path

        journal_dir = Path.home() / ".loop-harness" / "journal"
        journal_dir.mkdir(parents=True, exist_ok=True)
        journal_file = journal_dir / "entries.jsonl"

        with open(journal_file, "a") as f:
            f.write(json.dumps(entry.__dict__) + "\n")
        return True

    def _search_local_fallback(
        self, query: str, tags: list[str] | None = None, limit: int = 5
    ) -> list[dict]:
        """Fallback: search local JSON journal."""
        from pathlib import Path

        journal_file = Path.home() / ".loop-harness" / "journal" / "entries.jsonl"
        if not journal_file.exists():
            return []

        results = []
        query_lower = query.lower()
        with open(journal_file) as f:
            for line in f:
                try:
                    entry = json.loads(line.strip())
                except json.JSONDecodeError:
                    continue

                # Simple text match (BM25/vector search comes from OpenBrain)
                if query_lower in entry.get("content", "").lower():
                    if tags and not any(t in entry.get("tags", []) for t in tags):
                        continue
                    results.append(entry)
                    if len(results) >= limit:
                        break

        return results
