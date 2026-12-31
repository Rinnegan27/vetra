"""Report schemas.

These models define the JSON report structure for Vetra.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


Severity = Literal["critical", "high", "medium", "low", "info"]
FindingSource = Literal["deterministic", "llm_confirmed", "llm_only"]
Category = Literal["security", "reliability", "maintainability", "architecture", "ai_slop", "hygiene"]
NodeKind = Literal["service", "module", "file", "database", "api"]


class Evidence(BaseModel):
    """Evidence for one finding."""

    file_path: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    snippet: str
    rule_id: str | None = None


class Finding(BaseModel):
    """One audit finding."""

    id: str
    category: Category
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    source: FindingSource
    title: str
    description: str
    impact: str
    remediation: str
    evidence: list[Evidence] = Field(default_factory=list)
    blast_radius: int = Field(default=0, ge=0)


class CategoryScore(BaseModel):
    """Score data for one category."""

    category: Category
    score: int = Field(ge=0, le=100)
    findings: int = Field(ge=0)


class Rating(BaseModel):
    """Letter rating for one area."""

    area: str
    grade: Literal["A", "B", "C", "D", "E"]
    value: str


class QualityGateCondition(BaseModel):
    """One quality gate condition."""

    name: str
    status: Literal["pass", "fail"]
    actual: str
    target: str


class Hotspot(BaseModel):
    """Hotspot data for one file."""

    file_path: str
    churn: int = Field(ge=0)
    complexity: float = Field(ge=0)
    health: int = Field(ge=0, le=100)
    owner: str = "unowned"


class GraphNode(BaseModel):
    """One node in the knowledge graph."""

    id: str
    label: str
    kind: NodeKind
    risk: Literal["low", "medium", "high", "critical"]
    x: float
    y: float


class GraphEdge(BaseModel):
    """One directed edge in the knowledge graph."""

    source: str
    target: str
    kind: Literal["imports", "calls", "reads", "writes"] = "calls"


class ScanMeta(BaseModel):
    """Scan metadata shown in the report."""

    scan_id: str
    source_type: str
    repository: str | None = None
    commit_sha: str | None = None
    scanned_at: datetime
    duration_seconds: int = Field(ge=0)
    files_scanned: int = Field(default=0, ge=0)
    lines_scanned: int = Field(default=0, ge=0)


class Scores(BaseModel):
    """Score summary for the report."""

    health: int = Field(ge=0, le=100)
    slop: int = Field(ge=0, le=100)
    technical_debt_hours: float = Field(ge=0)
    duplication_pct: float = Field(ge=0)
    coverage_pct: float = Field(ge=0)
    categories: list[CategoryScore]


class ReportSummary(BaseModel):
    """Short report summary."""

    executive_summary: str
    key_risks: list[str]
    fix_first: list[str]


class CostEstimate(BaseModel):
    """Planning estimate for remediation effort and cost."""

    effort_hours_low: float = Field(ge=0)
    effort_hours_high: float = Field(ge=0)
    cost_low_usd: int = Field(ge=0)
    cost_high_usd: int = Field(ge=0)
    timeline_weeks_low: int = Field(ge=1)
    timeline_weeks_high: int = Field(ge=1)
    rate_low_usd_per_hour: int = Field(ge=0)
    rate_high_usd_per_hour: int = Field(ge=0)
    basis: str


class RedFlag(BaseModel):
    """Issue that can change price, terms, or the post-close plan."""

    title: str
    severity: Severity
    category: Category
    treatment: str
    reference: str
    why: str


class PlanPhase(BaseModel):
    """One phase of the first-100-days plan."""

    phase: str
    focus: str
    actions: list[str]


class DealReadiness(BaseModel):
    """Deal-oriented view of the scan for founders, investors, and acquirers."""

    verdict: Literal["proceed", "proceed_with_conditions", "remediate_before_close", "high_risk"]
    risk_level: Literal["low", "moderate", "elevated", "high"]
    risk_score: int = Field(ge=0, le=100)
    headline: str
    cost_estimate: CostEstimate
    red_flags: list[RedFlag]
    plan_100_days: list[PlanPhase]
    verified: list[str]
    not_verified: list[str]
    evidence: dict[str, int]
    disclaimer: str


class Report(BaseModel):
    """Full report payload."""

    report_schema_version: str = "1.2"
    scan: ScanMeta
    scores: Scores
    ratings: list[Rating]
    quality_gate: list[QualityGateCondition]
    summary: ReportSummary
    deal_readiness: DealReadiness | None = None
    findings: list[Finding]
    hotspots: list[Hotspot]
    graph: dict[str, list[dict]]
    methodology: dict[str, list[str]]
