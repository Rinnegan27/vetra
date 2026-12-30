"""Report schemas.

These models define the JSON report structure for Vetra.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


Severity = Literal["critical", "high", "medium", "low", "info"]
FindingSource = Literal["deterministic", "llm_confirmed", "llm_only"]
Category = Literal["security", "reliability", "maintainability", "architecture", "ai_slop", "hygiene"]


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


class CategoryScore(BaseModel):
    """Score data for one category."""

    category: Category
    score: int = Field(ge=0, le=100)
    findings: int = Field(ge=0)


class Hotspot(BaseModel):
    """Hotspot data for one file."""

    file_path: str
    churn: int = Field(ge=0)
    complexity: float = Field(ge=0)
    score: float = Field(ge=0)


class ScanMeta(BaseModel):
    """Scan metadata shown in the report."""

    scan_id: str
    source_type: str
    repository: str | None = None
    commit_sha: str | None = None
    scanned_at: datetime
    duration_seconds: int = Field(ge=0)


class Scores(BaseModel):
    """Score summary for the report."""

    health: int = Field(ge=0, le=100)
    slop: int = Field(ge=0, le=100)
    categories: list[CategoryScore]


class ReportSummary(BaseModel):
    """Short report summary."""

    executive_summary: str
    key_risks: list[str]
    fix_first: list[str]


class Report(BaseModel):
    """Full report payload."""

    report_schema_version: str = "1.0"
    scan: ScanMeta
    scores: Scores
    summary: ReportSummary
    findings: list[Finding]
    hotspots: list[Hotspot]
    methodology: dict[str, list[str]]
