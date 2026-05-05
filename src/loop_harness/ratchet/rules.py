"""Ratchet rules — failure patterns codified as constraints."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import json


@dataclass
class RatchetRule:
    """A rule derived from a past failure."""

    pattern: str       # What went wrong (e.g., "modified unrelated files")
    rule: str          # What to do instead (e.g., "Only modify files identified in PLAN phase")
    source_job: str    # Job ID that generated this rule
    severity: str = "warning"  # "warning" | "block"


class RatchetStore:
    """Manages ratchet rules — the system only accumulates, never forgets."""

    def __init__(self, rules_file: Path | None = None) -> None:
        self.rules_file = rules_file or Path.home() / ".loop-harness" / "ratchet_rules.json"
        self.rules_file.parent.mkdir(parents=True, exist_ok=True)

    def load_rules(self) -> list[RatchetRule]:
        """Load all ratchet rules."""
        if not self.rules_file.exists():
            return []
        try:
            data = json.loads(self.rules_file.read_text())
            return [RatchetRule(**r) for r in data]
        except (json.JSONDecodeError, TypeError):
            return []

    def add_rule(self, rule: RatchetRule) -> None:
        """Add a new ratchet rule (append-only)."""
        rules = self.load_rules()
        rules.append(rule)
        self.rules_file.write_text(
            json.dumps([r.__dict__ for r in rules], indent=2)
        )

    def get_rules_as_text(self) -> list[str]:
        """Get rules formatted for AGENTS.md injection."""
        return [f"[{r.severity.upper()}] {r.rule} (from: {r.pattern})" for r in self.load_rules()]
