"""Sample report builder.

This module creates a realistic demo report for the Vetra dashboard.
"""

from datetime import datetime, timezone

from app.schemas.report import (
    CategoryScore,
    Evidence,
    Finding,
    GraphEdge,
    GraphNode,
    Hotspot,
    QualityGateCondition,
    Rating,
    Report,
    ReportSummary,
    ScanMeta,
    Scores,
)


def build_sample_report(scan_id: str, repository: str | None = None) -> Report:
    """Build a demo report for one scan."""
    now = datetime.now(timezone.utc)
    findings = [
        Finding(
            id="VETRA-SEC-001",
            category="security",
            severity="critical",
            confidence=0.99,
            source="deterministic",
            title="Hardcoded API key in source",
            description="A production API key is stored in a source file.",
            impact="An attacker can read the key and call protected services.",
            remediation="Move the key to a secret store. Rotate the exposed key.",
            evidence=[Evidence(file_path="backend/app/core/config.py", line_start=18, line_end=18, snippet='API_KEY = "sk-live-example"', rule_id="SEC-SECRET-001")],
            blast_radius=12,
        ),
        Finding(
            id="VETRA-REL-002",
            category="reliability",
            severity="high",
            confidence=0.96,
            source="deterministic",
            title="Exception is swallowed",
            description="The code catches an exception and does not handle it.",
            impact="The scan can fail silently. The operator loses error context.",
            remediation="Log the error. Return a typed failure result.",
            evidence=[Evidence(file_path="backend/app/services/scan_service.py", line_start=72, line_end=75, snippet="except Exception:\n    pass", rule_id="REL-EMPTY-EXCEPT")],
            blast_radius=7,
        ),
        Finding(
            id="VETRA-SLOP-003",
            category="ai_slop",
            severity="high",
            confidence=0.88,
            source="llm_confirmed",
            title="Hallucinated import",
            description="The code imports a package that does not exist in project manifests.",
            impact="The application can fail at runtime.",
            remediation="Replace the import with a valid dependency or remove the dead code.",
            evidence=[Evidence(file_path="backend/app/agents/report_agent.py", line_start=3, line_end=3, snippet="from acme_magic import summarize_repo", rule_id="SLOP-HALLUCINATED-IMPORT")],
            blast_radius=5,
        ),
        Finding(
            id="VETRA-ARCH-004",
            category="architecture",
            severity="medium",
            confidence=0.91,
            source="deterministic",
            title="Circular dependency between modules",
            description="Two modules import each other through service and analyzer layers.",
            impact="The change risk increases. Tests become harder to isolate.",
            remediation="Move shared types to a small common module.",
            evidence=[Evidence(file_path="backend/app/services/scan_service.py", line_start=11, line_end=11, snippet="from app.analyzers.runner import run_all_checks", rule_id="ARCH-CYCLE-001")],
            blast_radius=9,
        ),
        Finding(
            id="VETRA-SLOP-005",
            category="ai_slop",
            severity="medium",
            confidence=0.82,
            source="llm_confirmed",
            title="Fake test assertion",
            description="The test asserts a mocked value and does not verify behavior.",
            impact="The test suite can pass when the code is broken.",
            remediation="Assert the function result and the side effect.",
            evidence=[Evidence(file_path="backend/tests/test_scan.py", line_start=14, line_end=18, snippet="mock.return_value = True\nassert run() is True", rule_id="SLOP-FAKE-TEST")],
            blast_radius=4,
        ),
        Finding(
            id="VETRA-MAINT-006",
            category="maintainability",
            severity="medium",
            confidence=0.94,
            source="deterministic",
            title="Complex function",
            description="The function has cognitive complexity 24 and 8 branches.",
            impact="The code is hard to change and easy to break.",
            remediation="Split the function into smaller functions with one task each.",
            evidence=[Evidence(file_path="backend/app/analyzers/runner.py", line_start=40, line_end=120, snippet="def run_all_checks(...):  # complexity 24", rule_id="MAINT-COMPLEXITY")],
            blast_radius=8,
        ),
    ]

    nodes = [
        GraphNode(id="api", label="API", kind="api", risk="low", x=-2.2, y=0.8),
        GraphNode(id="scan", label="scan_service", kind="service", risk="high", x=-0.6, y=0.8),
        GraphNode(id="ingest", label="ingestion", kind="module", risk="medium", x=1.0, y=1.2),
        GraphNode(id="analyzers", label="analyzers", kind="module", risk="high", x=1.2, y=0.1),
        GraphNode(id="agents", label="agents", kind="module", risk="medium", x=-0.4, y=-0.5),
        GraphNode(id="report", label="report", kind="module", risk="low", x=-2.0, y=-0.6),
        GraphNode(id="db", label="scan_store", kind="database", risk="medium", x=1.2, y=-1.0),
        GraphNode(id="config", label="config", kind="file", risk="critical", x=-2.4, y=1.6),
    ]
    edges = [
        GraphEdge(source="api", target="scan", kind="calls"),
        GraphEdge(source="scan", target="ingest", kind="calls"),
        GraphEdge(source="scan", target="analyzers", kind="calls"),
        GraphEdge(source="scan", target="agents", kind="calls"),
        GraphEdge(source="scan", target="db", kind="writes"),
        GraphEdge(source="analyzers", target="db", kind="reads"),
        GraphEdge(source="agents", target="report", kind="calls"),
        GraphEdge(source="scan", target="config", kind="reads"),
        GraphEdge(source="analyzers", target="scan", kind="imports"),
    ]

    return Report(
        scan=ScanMeta(
            scan_id=scan_id,
            source_type="github",
            repository=repository or "https://github.com/example/repo",
            commit_sha="demo-seed",
            scanned_at=now,
            duration_seconds=42,
            files_scanned=128,
            lines_scanned=18420,
        ),
        scores=Scores(
            health=74,
            slop=31,
            technical_debt_hours=18.5,
            duplication_pct=4.2,
            coverage_pct=62.0,
            categories=[
                CategoryScore(category="security", score=61, findings=1),
                CategoryScore(category="reliability", score=72, findings=1),
                CategoryScore(category="maintainability", score=70, findings=1),
                CategoryScore(category="architecture", score=76, findings=1),
                CategoryScore(category="ai_slop", score=69, findings=2),
                CategoryScore(category="hygiene", score=85, findings=0),
            ],
        ),
        ratings=[
            Rating(area="Reliability", grade="C", value="1 bug risk"),
            Rating(area="Security", grade="D", value="1 critical exposure"),
            Rating(area="Maintainability", grade="B", value="18.5h debt"),
            Rating(area="AI slop", grade="C", value="31/100"),
        ],
        quality_gate=[
            QualityGateCondition(name="No critical security issue", status="fail", actual="1 critical", target="0"),
            QualityGateCondition(name="Maintainability rating >= B", status="pass", actual="B", target="B"),
            QualityGateCondition(name="Duplication < 5%", status="pass", actual="4.2%", target="< 5%"),
            QualityGateCondition(name="Coverage on new code >= 80%", status="fail", actual="62%", target=">= 80%"),
        ],
        summary=ReportSummary(
            executive_summary="Vetra found issues that can affect security and runtime behavior. Fix the exposed secret and the swallowed error first. Then remove AI-slop patterns and break the module cycle.",
            key_risks=[
                "An exposed key can allow unauthorized access.",
                "Silent failures can hide broken scans.",
                "A hallucinated import can break runtime execution.",
            ],
            fix_first=[
                "Remove the hardcoded key and rotate the secret.",
                "Replace the empty exception handler with explicit error handling.",
                "Remove the hallucinated import and add an import check.",
            ],
        ),
        findings=findings,
        hotspots=[
            Hotspot(file_path="backend/app/services/scan_service.py", churn=14, complexity=18.0, health=58, owner="backend"),
            Hotspot(file_path="backend/app/analyzers/runner.py", churn=11, complexity=24.0, health=52, owner="analysis"),
            Hotspot(file_path="backend/app/agents/report_agent.py", churn=8, complexity=12.0, health=71, owner="agents"),
            Hotspot(file_path="backend/app/core/config.py", churn=6, complexity=4.0, health=64, owner="platform"),
        ],
        graph={
            "nodes": [node.model_dump() for node in nodes],
            "edges": [edge.model_dump() for edge in edges],
        },
        methodology={
            "tools": ["ruff", "bandit", "semgrep", "radon", "jscpd"],
            "agents": ["orchestrator", "security", "reliability_slop", "architecture", "report"],
            "coverage": ["Python scanned", "JS/TS rules prepared", "Git metadata optional"],
            "limitations": ["This seed report uses demo data. The real pipeline will replace demo values."],
        },
    )
