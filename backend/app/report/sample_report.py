"""Sample report builder.

This module creates a demo report for the seed dashboard.
"""

from datetime import datetime, timezone

from app.schemas.report import CategoryScore, Evidence, Finding, Hotspot, Report, ReportSummary, ScanMeta, Scores


def build_sample_report(scan_id: str, repository: str | None = None) -> Report:
    """Build a demo report for one scan."""
    now = datetime.now(timezone.utc)
    findings = [
        Finding(
            id="VETRA-SEC-001",
            category="security",
            severity="high",
            confidence=0.98,
            source="deterministic",
            title="Hardcoded secret in source code",
            description="The code stores a secret value in a source file.",
            impact="An attacker can read the secret and access protected systems.",
            remediation="Move the secret to an environment variable and rotate the exposed key.",
            evidence=[
                Evidence(
                    file_path="backend/app/core/config.py",
                    line_start=18,
                    line_end=18,
                    snippet='API_KEY = "sk-live-example"',
                    rule_id="SLOP-001",
                )
            ],
        ),
        Finding(
            id="VETRA-SLOP-002",
            category="ai_slop",
            severity="medium",
            confidence=0.84,
            source="llm_confirmed",
            title="Swallowed exception hides failure",
            description="The code catches an error and does not record or handle the failure.",
            impact="The system can fail silently and make debugging difficult.",
            remediation="Handle the error, record the context, and return a clear failure result.",
            evidence=[
                Evidence(
                    file_path="backend/app/services/scan_service.py",
                    line_start=72,
                    line_end=75,
                    snippet="except Exception:\n    pass",
                    rule_id="SLOP-002",
                )
            ],
        ),
        Finding(
            id="VETRA-MAINT-003",
            category="maintainability",
            severity="medium",
            confidence=0.91,
            source="deterministic",
            title="Complex function needs refactor",
            description="The function has high complexity and many branches.",
            impact="The code is hard to test and easy to break during change.",
            remediation="Split the function into smaller functions with one task each.",
            evidence=[
                Evidence(
                    file_path="backend/app/analyzers/runner.py",
                    line_start=40,
                    line_end=120,
                    snippet="def run_all_checks(...):  # complexity 18",
                    rule_id="MAINT-001",
                )
            ],
        ),
    ]

    return Report(
        scan=ScanMeta(
            scan_id=scan_id,
            source_type="github",
            repository=repository or "https://github.com/example/repo",
            commit_sha="demo-seed",
            scanned_at=now,
            duration_seconds=42,
        ),
        scores=Scores(
            health=74,
            slop=31,
            categories=[
                CategoryScore(category="security", score=68, findings=1),
                CategoryScore(category="reliability", score=72, findings=1),
                CategoryScore(category="maintainability", score=70, findings=1),
                CategoryScore(category="architecture", score=82, findings=0),
                CategoryScore(category="ai_slop", score=69, findings=1),
                CategoryScore(category="hygiene", score=85, findings=0),
            ],
        ),
        summary=ReportSummary(
            executive_summary=(
                "Vetra found a small set of high-impact issues. "
                "Fix the exposed secret first, then improve error handling and reduce complexity."
            ),
            key_risks=[
                "One exposed secret can cause unauthorized access.",
                "Silent error handling can hide production failures.",
                "Complex code increases change risk.",
            ],
            fix_first=[
                "Remove the hardcoded secret and rotate the key.",
                "Replace swallowed exceptions with explicit error handling.",
                "Split the complex analyzer function into smaller units.",
            ],
        ),
        findings=findings,
        hotspots=[
            Hotspot(file_path="backend/app/analyzers/runner.py", churn=14, complexity=18.0, score=252.0),
            Hotspot(file_path="backend/app/services/scan_service.py", churn=9, complexity=11.0, score=99.0),
        ],
        methodology={
            "tools": ["ruff", "bandit", "semgrep", "tree-sitter-rules"],
            "agents": ["orchestrator", "security", "reliability_slop", "architecture", "report"],
            "coverage": ["Python files scanned", "JavaScript and TypeScript rules prepared"],
            "limitations": ["This seed report uses demo data. Full scan pipeline is in progress."],
        },
    )
