"""Common types for deterministic analyzers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


Severity = Literal["critical", "high", "medium", "low", "info"]
Category = Literal["security", "reliability", "maintainability", "architecture", "ai_slop", "hygiene"]


@dataclass
class RawFinding:
    """One normalized deterministic finding before report formatting."""

    rule_id: str
    category: Category
    severity: Severity
    confidence: float
    title: str
    description: str
    impact: str
    remediation: str
    file_path: str
    line_start: int
    line_end: int
    snippet: str
    source: str = "deterministic"
    blast_radius: int = 0
    slop_signal: bool = False
    owner: str = "unowned"

    def dedupe_key(self) -> tuple[str, int, str]:
        """Return a stable key for near-duplicate findings."""
        # Group by file and rule family so bandit and ruff overlaps collapse.
        family = self.rule_id
        return (self.file_path, self.line_start, family)


@dataclass
class AnalysisBundle:
    """Aggregate output from all deterministic analyzers."""

    findings: list[RawFinding] = field(default_factory=list)
    tools_run: list[str] = field(default_factory=list)
    coverage_notes: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    # Per-file metrics keyed by repository-relative path.
    file_complexity: dict[str, float] = field(default_factory=dict)
    file_max_cc: dict[str, int] = field(default_factory=dict)
    file_churn: dict[str, int] = field(default_factory=dict)
    file_owner: dict[str, str] = field(default_factory=dict)
    file_health: dict[str, int] = field(default_factory=dict)
    file_fan_in: dict[str, int] = field(default_factory=dict)
    file_fan_out: dict[str, int] = field(default_factory=dict)
    import_edges: list[tuple[str, str]] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)
    duplication_pct: float = 0.0
    coverage_pct: float = 0.0
    # Maps finding IDs to dependents for graph focus.
    module_symbols: dict[str, list[str]] = field(default_factory=dict)


def snippet_from_lines(lines: list[str], start: int, end: int, max_lines: int = 8, max_chars: int = 900) -> str:
    """Extract a bounded code snippet from 1-based line numbers."""
    if not lines:
        return ""
    s = max(1, min(start, len(lines)))
    e = max(s, min(end, len(lines), s + max_lines - 1))
    chunk = lines[s - 1 : e]
    text = "\n".join(line.rstrip()[:200] for line in chunk)
    if end > e:
        text += f"\n... ({end - e + 1} more lines)"
    return text[:max_chars]
