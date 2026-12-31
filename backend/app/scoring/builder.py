"""Report scoring and assembly.

This module converts deterministic and LLM-validated findings into scores,
ratings, quality gate conditions, a deal-readiness view, and a schema 1.2 Report.
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timezone

from app.analyzers.base import AnalysisBundle
from app.analyzers.runner import hotspots_from_bundle, recompute_file_health, report_graph_for
from app.ingestion.profile import RepoProfile, is_test_path
from app.schemas.report import (
    CategoryScore,
    CostEstimate,
    DealReadiness,
    Evidence,
    Finding,
    Hotspot,
    PlanPhase,
    QualityGateCondition,
    Rating,
    RedFlag,
    Report,
    ReportSummary,
    ScanMeta,
    Scores,
)


CATEGORIES = ("security", "reliability", "maintainability", "architecture", "ai_slop", "hygiene")
SEV_PENALTY = {"critical": 26.0, "high": 12.0, "medium": 4.0, "low": 0.4, "info": 0.1}
SLOP_WEIGHT = {"critical": 16.0, "high": 10.0, "medium": 5.0, "low": 1.4, "info": 0.3}
DEBT_HOURS = {"critical": 8.0, "high": 3.5, "medium": 1.2, "low": 0.15, "info": 0.05}
GRADE_ORDER = {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1}


def _score_to_grade(score: int) -> str:
    """Convert a 0-100 score to an A-E letter grade."""
    if score >= 85:
        return "A"
    if score >= 70:
        return "B"
    if score >= 55:
        return "C"
    if score >= 40:
        return "D"
    return "E"


def _context_multiplier(f, is_test: bool) -> float:
    """Scale a finding's weight by confidence, test context, and LLM-only source."""
    conf_mult = 0.4 + 0.6 * min(1.0, max(0.0, f.confidence))
    test_mult = 0.3 if is_test else 1.0
    src_mult = 0.9 if getattr(f, "source", "deterministic") == "llm_only" else 1.0
    return conf_mult * test_mult * src_mult


def compute_scores(profile: RepoProfile, bundle: AnalysisBundle) -> Scores:
    """Compute overall health, AI risk, debt, duplication, coverage, and category scores.

    Scores are size-normalized per KLOC with sublinear scaling and discount test-file
    and low-severity hygiene findings, so mature codebases score well while repos with
    real defects, security issues, or dense AI slop still score poorly.
    """
    findings = bundle.findings
    kloc = max(0.5, profile.code_lines / 1000.0)
    size_norm = kloc ** 0.55

    # Overall health: KLOC-normalized weighted deduction plus duplication and critical caps.
    penalty_pts = sum(
        SEV_PENALTY.get(f.severity, 1.0) * _context_multiplier(f, is_test_path(f.file_path))
        for f in findings
    )
    deduction = (penalty_pts / size_norm) * 1.25
    dup_penalty = min(14.0, max(0.0, bundle.duplication_pct - 4.0) * 0.55)
    health_raw = 100.0 - deduction - dup_penalty

    crit_total = sum(1 for f in findings if f.severity == "critical")
    if crit_total:
        health_raw = min(health_raw, max(10.0, 62.0 - 12.0 * min(crit_total, 4)))
    prod_high = sum(1 for f in findings if f.severity == "high" and not is_test_path(f.file_path))
    if prod_high >= 8:
        health_raw = min(health_raw, max(15.0, 68.0 - prod_high * 2.0))
    health = int(round(max(3.0, min(100.0, health_raw))))

    # AI code risk: curated slop signals per KLOC mapped through a sublinear saturation curve.
    slop_findings = [
        f for f in findings
        if f.slop_signal or (f.category == "ai_slop" and f.severity in ("critical", "high"))
    ]
    slop_points = sum(
        SLOP_WEIGHT.get(f.severity, 1.0)
        * (0.5 + 0.5 * f.confidence)
        * (0.35 if is_test_path(f.file_path) else 1.0)
        for f in slop_findings
    )
    distinct_prod_slop_rules = {f.rule_id for f in slop_findings if not is_test_path(f.file_path)}
    slop_points += min(12.0, max(0, len(distinct_prod_slop_rules) - 1) * 2.0)
    per_kloc = slop_points / kloc
    slop = int(round(min(100.0, 100.0 * (1.0 - math.exp(-(per_kloc ** 0.8) / 3.0)))))

    # Technical debt estimate in hours.
    debt = sum(
        DEBT_HOURS.get(f.severity, 0.1)
        * min(1.0, 0.5 + f.confidence * 0.6)
        * (0.35 if is_test_path(f.file_path) and f.severity in ("low", "medium") else 1.0)
        for f in findings
    )
    debt += max(0, sum(1 for _, rel in profile.source_files if bundle.file_health.get(rel, 100) < 50)) * 1.0
    debt_hours = round(debt, 1)

    # Category scores: KLOC-normalized weighted deduction plus severity guardrails.
    categories: list[CategoryScore] = []
    for cat in CATEGORIES:
        cat_findings = [f for f in findings if f.category == cat]
        if cat == "ai_slop":
            score = max(3, 100 - slop)
            categories.append(CategoryScore(category=cat, score=score, findings=len(cat_findings)))
            continue
        w_sum = sum(
            SEV_PENALTY.get(f.severity, 1.0) * _context_multiplier(f, is_test_path(f.file_path))
            for f in cat_findings
        )
        cat_deduction = (w_sum / size_norm) * 1.45
        if cat == "maintainability":
            cat_deduction += dup_penalty * 1.2
        elif cat == "hygiene":
            cat_deduction *= 0.5
        score = int(round(max(3.0, 100.0 - min(97.0, cat_deduction))))

        if cat == "security":
            sec_crit = sum(1 for f in cat_findings if f.severity == "critical")
            sec_high = sum(1 for f in cat_findings if f.severity == "high" and not is_test_path(f.file_path))
            if sec_crit:
                score = min(score, 20)
            elif sec_high >= 3:
                score = min(score, 45)
            elif sec_high >= 1:
                score = min(score, 62)
        elif cat == "reliability":
            rel_high = sum(1 for f in cat_findings if f.severity == "high" and not is_test_path(f.file_path))
            undef = sum(1 for f in cat_findings if f.rule_id in ("PY-UNDEFINED-NAME", "PY-SYNTAX-ERROR") and not is_test_path(f.file_path))
            if undef >= 3 or rel_high >= 4:
                score = min(score, 48)
        categories.append(CategoryScore(category=cat, score=score, findings=len(cat_findings)))

    return Scores(
        health=health,
        slop=slop,
        technical_debt_hours=debt_hours,
        duplication_pct=round(bundle.duplication_pct, 2),
        coverage_pct=round(profile.coverage_pct, 1),
        categories=categories,
    )


def build_ratings(profile: RepoProfile, bundle: AnalysisBundle, scores: Scores) -> list[Rating]:
    """Build the four A-E area ratings shown in the dashboard and report."""
    cat_scores = {c.category: c.score for c in scores.categories}
    sec_findings = [f for f in bundle.findings if f.category == "security"]
    sec_crit_high = sum(1 for f in sec_findings if f.severity in ("critical", "high"))
    rel_findings = [f for f in bundle.findings if f.category == "reliability"]
    ai_findings = [f for f in bundle.findings if f.category == "ai_slop" or f.slop_signal]

    sec_val = f"{sec_crit_high} critical/high" if sec_crit_high else f"{len(sec_findings)} findings"
    slop_grade = _score_to_grade(100 - scores.slop)

    return [
        Rating(area="Security", grade=_score_to_grade(cat_scores.get("security", 100)), value=sec_val),
        Rating(area="Reliability", grade=_score_to_grade(cat_scores.get("reliability", 100)), value=f"{len(rel_findings)} bug risks"),
        Rating(area="Maintainability", grade=_score_to_grade(cat_scores.get("maintainability", 100)), value=f"{scores.technical_debt_hours:.1f}h debt"),
        Rating(area="AI code", grade=slop_grade, value=f"{scores.slop}/100 risk ({len(ai_findings)} signals)"),
    ]


def build_quality_gate(bundle: AnalysisBundle, scores: Scores, ratings: list[Rating], profile: RepoProfile) -> list[QualityGateCondition]:
    """Evaluate release quality gate conditions."""
    crit_sec = sum(1 for f in bundle.findings if f.category == "security" and f.severity == "critical")
    undefined = sum(1 for f in bundle.findings if f.rule_id in ("PY-UNDEFINED-NAME", "PY-SYNTAX-ERROR"))
    maint_grade = next((r.grade for r in ratings if r.area == "Maintainability"), "C")

    cov_target_met = scores.coverage_pct >= 60.0 and bool(profile.test_files)
    cov_actual = f"{scores.coverage_pct:.0f}%" if profile.test_files else "0% (no tests)"

    return [
        QualityGateCondition(
            name="No critical security issue",
            status="pass" if crit_sec == 0 else "fail",
            actual=f"{crit_sec} critical" if crit_sec else "0 critical",
            target="0",
        ),
        QualityGateCondition(
            name="No undefined names or syntax errors",
            status="pass" if undefined == 0 else "fail",
            actual=f"{undefined} defects",
            target="0",
        ),
        QualityGateCondition(
            name="Maintainability rating >= B",
            status="pass" if GRADE_ORDER.get(maint_grade, 0) >= GRADE_ORDER["B"] else "fail",
            actual=maint_grade,
            target="B",
        ),
        QualityGateCondition(
            name="Duplication < 5%",
            status="pass" if scores.duplication_pct < 5.0 else "fail",
            actual=f"{scores.duplication_pct:.2f}%",
            target="< 5%",
        ),
        QualityGateCondition(
            name="Module test coverage estimate >= 60%",
            status="pass" if cov_target_met else "fail",
            actual=cov_actual,
            target=">= 60%",
        ),
    ]


def build_deterministic_summary(
    profile: RepoProfile,
    bundle: AnalysisBundle,
    scores: Scores,
    gate: list[QualityGateCondition],
) -> dict:
    """Build a grounded summary without an LLM. Also used as fallback."""
    findings = bundle.findings
    sev = Counter(f.severity for f in findings)
    sev_ord = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    top = sorted(findings, key=lambda f: (sev_ord.get(f.severity, 4), -f.confidence))[:10]

    langs = ", ".join(f"{lang.upper() if lang != 'python' else 'Python'} ({cnt} files)" for lang, cnt in sorted(profile.languages.items()))
    gate_failed = sum(1 for g in gate if g.status == "fail")

    exec_parts = [
        f"Vetra scanned {profile.files_scanned} source files ({profile.code_lines:,} code lines; {langs}).",
    ]
    if profile.frameworks:
        exec_parts.append(f"Detected stack: {', '.join(profile.frameworks[:6])}.")
    if not findings:
        exec_parts.append("No issues met reporting thresholds. Quality gate passed all checks." if gate_failed == 0 else "Quality gate failed on coverage or maintainability checks.")
    else:
        exec_parts.append(
            f"Found {len(findings)} reportable issues ({sev['critical']} critical, {sev['high']} high, "
            f"{sev['medium']} medium, {sev['low']} low). Code health is {scores.health}/100 and AI code risk is {scores.slop}/100."
        )
        if top and top[0].severity in ("critical", "high"):
            t = top[0]
            exec_parts.append(f"The most urgent issue is '{t.title}' in {t.file_path}:{t.line_start}.")
        exec_parts.append(f"Duplication is {scores.duplication_pct}% and estimated remediation effort is {scores.technical_debt_hours}h.")

    key_risks: list[str] = []
    seen_rules: set[str] = set()
    for f in top:
        key = f.rule_id
        if key in seen_rules and f.severity == "low":
            continue
        seen_rules.add(key)
        if f.severity in ("critical", "high", "medium"):
            key_risks.append(f"{f.title} ({f.file_path}:{f.line_start}). Impact: {f.impact}")
        if len(key_risks) >= 4:
            break
    if not key_risks and gate_failed:
        failed_names = ", ".join(g.name for g in gate if g.status == "fail")
        key_risks.append(f"Release quality gate failed on: {failed_names}.")

    fix_first: list[str] = []
    for f in top[:5]:
        if f.severity in ("critical", "high") or len(fix_first) < 3:
            fix_first.append(f"{f.remediation} ({f.file_path}:{f.line_start})")
        if len(fix_first) >= 5:
            break
    if not fix_first:
        fix_first.append("Add automated tests for core modules to raise test reference coverage above 60%.")
        fix_first.append("Run Vetra scans in CI to track duplication and AI code risk over time.")

    return {"executive_summary": " ".join(exec_parts), "key_risks": key_risks, "fix_first": fix_first, "by_llm": False}


RATE_LOW_USD_PER_HOUR = 95
RATE_HIGH_USD_PER_HOUR = 160
HOURS_PER_WEEK = 30.0
_SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _short(text: str, limit: int = 180) -> str:
    """Collapse whitespace and trim text to a readable length."""
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _red_flag_treatment(severity: str, category: str) -> str:
    """Return the typical deal treatment for a finding."""
    if severity == "critical":
        return "Pre-close condition"
    if severity == "high":
        if category in ("security", "reliability"):
            return "Price adjustment or pre-close fix"
        return "Price adjustment"
    if severity == "medium":
        return {
            "security": "Pre-close verification",
            "reliability": "Escrow or holdback",
            "ai_slop": "Reps and warranties / escrow",
            "architecture": "Price adjustment or 100-day plan",
            "maintainability": "Price adjustment or 100-day plan",
            "hygiene": "100-day plan",
        }.get(category, "100-day plan")
    return "100-day plan"


def _finding_action(f: Finding, limit: int = 150) -> str:
    """Build one concrete plan action from a finding."""
    ref = ""
    if f.evidence:
        ev = f.evidence[0]
        ref = f" ({ev.file_path}:{ev.line_start})"
    return f"{_short(f.remediation or f.title, limit)}{ref}"


def _gate_red_flags(gate: list[QualityGateCondition], scores: Scores) -> list[RedFlag]:
    """Convert failed quality-gate checks into red flags."""
    flags: list[RedFlag] = []
    for g in gate:
        if g.status != "fail":
            continue
        name = g.name.lower()
        if "duplication" in name:
            sev = "high" if scores.duplication_pct >= 20 else "medium"
            flags.append(
                RedFlag(
                    title=f"Code duplication is {g.actual} (target {g.target})",
                    severity=sev,
                    category="maintainability",
                    treatment="Price adjustment or 100-day plan",
                    reference=f"Quality gate: {g.name}",
                    why="Duplicated logic raises the cost and risk of every change and usually points to copy-paste development.",
                )
            )
        elif "coverage" in name:
            sev = "high" if scores.coverage_pct < 5 else "medium"
            flags.append(
                RedFlag(
                    title=f"Static test coverage estimate is {g.actual} (target {g.target})",
                    severity=sev,
                    category="reliability",
                    treatment="Price adjustment or 100-day plan",
                    reference=f"Quality gate: {g.name}",
                    why="Low test coverage makes refactoring and integration risky because regressions are hard to detect.",
                )
            )
        elif "security" in name:
            flags.append(
                RedFlag(
                    title=f"Security gate failed: {g.actual} (target {g.target})",
                    severity="high",
                    category="security",
                    treatment="Pre-close condition",
                    reference=f"Quality gate: {g.name}",
                    why="Open critical security exposures can block closing or require a pre-close fix.",
                )
            )
        elif "maintainability" in name:
            sev = "high" if str(g.actual).upper() in ("D", "E") else "medium"
            flags.append(
                RedFlag(
                    title=f"Maintainability rating is {g.actual} (target {g.target})",
                    severity=sev,
                    category="maintainability",
                    treatment="Price adjustment or 100-day plan",
                    reference=f"Quality gate: {g.name}",
                    why="A low maintainability grade slows down integration and raises the cost of every future change.",
                )
            )
        else:
            flags.append(
                RedFlag(
                    title=f"Quality gate failed: {g.name} ({g.actual})",
                    severity="medium",
                    category="hygiene",
                    treatment="100-day plan",
                    reference=f"Quality gate: {g.name}",
                    why=f"Measured {g.actual} against target {g.target}.",
                )
            )
    return flags


def _build_plan_100_days(findings: list[Finding], gate: list[QualityGateCondition], scores: Scores) -> list[PlanPhase]:
    """Build a deterministic 100-day plan from findings and gate failures."""
    phase1: list[str] = []
    seen: set[str] = set()
    for f in findings:
        if f.severity in ("critical", "high") or (
            f.severity == "medium" and f.category in ("security", "reliability")
        ):
            key = str(f.evidence[0].rule_id) if f.evidence and f.evidence[0].rule_id else f.title
            if key in seen:
                continue
            seen.add(key)
            phase1.append(_finding_action(f))
        if len(phase1) >= 3:
            break
    if not phase1:
        phase1.append("Confirm the top medium findings with the engineering team and assign owners.")
    if any(f.category in ("security", "reliability") and f.severity in ("critical", "high", "medium") for f in findings):
        phase1.append("Add regression tests that reproduce each fixed error or security path.")

    phase2: list[str] = []
    seen = set()
    for f in sorted(findings, key=lambda x: (_SEV_ORDER.get(x.severity, 4), -x.confidence)):
        if f.severity not in ("critical", "high", "medium"):
            continue
        if f.category not in ("maintainability", "architecture", "ai_slop", "hygiene"):
            continue
        key = str(f.evidence[0].rule_id) if f.evidence and f.evidence[0].rule_id else f.title
        if key in seen:
            continue
        seen.add(key)
        phase2.append(_finding_action(f))
        if len(phase2) >= 3:
            break
    if not phase2:
        phase2.append("Split the largest hotspot files listed in this report.")
        phase2.append("Remove duplicated blocks and centralize shared helpers.")

    phase3: list[str] = []
    for g in gate:
        if g.status != "fail":
            continue
        name = g.name.lower()
        if "coverage" in name:
            phase3.append(f"Raise test reference coverage from {g.actual} to at least 60% on the highest-risk modules.")
        elif "duplication" in name:
            phase3.append(f"Bring code duplication from {g.actual} below the 5% gate.")
        else:
            phase3.append(f"Clear the quality gate check '{g.name}' (current: {g.actual}, target: {g.target}).")
    if not phase3:
        phase3.append("Keep the quality gate green as the baseline for the next release.")
    phase3.append("Add the quality gate to CI so new critical or high findings cannot merge unnoticed.")
    phase3.append("Re-run Vetra after remediation and compare health, AI code risk, and gate results with this baseline.")

    return [
        PlanPhase(phase="Days 0–30", focus="Stabilize security and reliability", actions=phase1[:4]),
        PlanPhase(phase="Days 31–60", focus="Reduce structural and maintainability risk", actions=phase2[:4]),
        PlanPhase(phase="Days 61–100", focus="Raise coverage and prevent regressions", actions=phase3[:5]),
    ]


def build_deal_readiness(
    profile: RepoProfile,
    scores: Scores,
    gate: list[QualityGateCondition],
    findings: list[Finding],
    llm_stats: dict | None,
) -> DealReadiness:
    """Build a deal-oriented readiness view without executing target code."""
    sev = Counter(f.severity for f in findings)
    critical, high, medium, low = sev.get("critical", 0), sev.get("high", 0), sev.get("medium", 0), sev.get("low", 0)
    gate_failed = [g for g in gate if g.status == "fail"]
    crit_sec = any(f.severity == "critical" and f.category in ("security", "reliability") for f in findings)

    risk = 0.0
    risk += min(34.0, critical * 16 + high * 8 + medium * 2.4 + low * 0.25)
    risk += len(gate_failed) * 6.5
    if scores.coverage_pct < 10:
        risk += 10
    elif scores.coverage_pct < 30:
        risk += 6
    elif scores.coverage_pct < 50:
        risk += 3
    if scores.duplication_pct >= 20:
        risk += 8
    elif scores.duplication_pct >= 10:
        risk += 5
    elif scores.duplication_pct >= 8:
        risk += 3
    if scores.slop >= 70:
        risk += 12
    elif scores.slop >= 50:
        risk += 7
    elif scores.slop >= 35:
        risk += 4
    risk += max(0.0, 70 - scores.health) * 0.35
    high_sec = sum(
        1 for f in findings
        if f.severity == "high" and f.category in ("security", "reliability")
    )
    if crit_sec:
        risk = max(risk, 62.0)
    elif high_sec >= 2:
        risk = max(risk, 58.0)
    elif high_sec == 1:
        risk = max(risk, 30.0)
    risk_score = int(round(max(0.0, min(100.0, risk))))

    if crit_sec or risk_score >= 80:
        risk_level, verdict = "high", "high_risk"
    elif risk_score >= 58:
        risk_level, verdict = "elevated", "remediate_before_close"
    elif risk_score >= 28:
        risk_level, verdict = "moderate", "proceed_with_conditions"
    else:
        risk_level, verdict = "low", "proceed"

    hours_low = round(max(0.0, scores.technical_debt_hours), 1)
    hours_high = round(max(hours_low * 2.0, hours_low + 4.0), 1)
    cost_low = int(round(hours_low * RATE_LOW_USD_PER_HOUR, -2)) if hours_low > 0 else 0
    cost_high = int(round(hours_high * RATE_HIGH_USD_PER_HOUR, -2))
    weeks_low = max(1, math.ceil(hours_low / HOURS_PER_WEEK)) if hours_low > 0 else 0
    weeks_high = max(weeks_low, math.ceil(hours_high / HOURS_PER_WEEK))
    basis = (
        f"Planning range: {hours_low:.1f}–{hours_high:.1f} engineering hours at "
        f"${RATE_LOW_USD_PER_HOUR}–${RATE_HIGH_USD_PER_HOUR}/hour blended senior engineering cost. "
        "The high end covers testing, review, and integration overhead. Not a vendor quote."
    )

    if risk_level == "low":
        headline = (
            f"Low code risk. Health is {scores.health}/100; keep about {hours_low:.0f}–{hours_high:.0f} "
            "engineering hours of cleanup in the first 100 days."
        )
    elif risk_level == "moderate":
        headline = (
            f"Proceed with conditions. Health is {scores.health}/100; price {hours_low:.0f}–{hours_high:.0f} "
            "engineering hours of remediation into the plan and track the red flags below."
        )
    elif risk_level == "elevated":
        headline = (
            f"Remediate before close. Health is {scores.health}/100; budget {hours_low:.0f}–{hours_high:.0f} "
            "engineering hours and resolve, price, or escrow the red flags below."
        )
    else:
        headline = (
            f"High risk. Health is {scores.health}/100 with critical or severe findings; resolve the "
            "red flags and re-scan before moving to close."
        )

    red_flags = _gate_red_flags(gate, scores)
    dup_gate_failed = any("duplication" in g.name.lower() and g.status == "fail" for g in gate)
    seen_rules: set[str] = set()
    for f in sorted(findings, key=lambda x: (_SEV_ORDER.get(x.severity, 4), -x.confidence, x.id)):
        if len(red_flags) >= 6:
            break
        if f.severity not in ("critical", "high", "medium"):
            continue
        rule = f.evidence[0].rule_id if f.evidence and f.evidence[0].rule_id else ""
        if dup_gate_failed and rule == "MAINT-DUPLICATION":
            continue
        dedupe_key = rule or f.title
        if dedupe_key in seen_rules:
            continue
        seen_rules.add(dedupe_key)
        ref = f"{f.evidence[0].file_path}:{f.evidence[0].line_start}" if f.evidence else "Repository"
        why = _short(f.impact or f.description, 240)
        if f.severity in ("critical", "high"):
            why = _short(f"{f.impact} {f.remediation}", 260)
        red_flags.append(
            RedFlag(
                title=_short(f.title, 140),
                severity=f.severity,
                category=f.category,
                treatment=_red_flag_treatment(f.severity, f.category),
                reference=ref,
                why=why,
            )
        )

    tools_run = Counter(f.source for f in findings)
    llm_used = bool(llm_stats and llm_stats.get("llm_calls"))
    verified = [
        f"Static AST and rule analysis of {profile.files_scanned} source files ({profile.code_lines:,} code lines).",
        f"{len(findings)} reportable findings ({critical} critical, {high} high, {medium} medium, {low} low) with file and line evidence.",
        "Import usage compared with package manifests; test references counted across test files.",
        (
            "Git churn from up to 100 commits."
            if profile.git_history_available
            else "ZIP snapshot without git history; churn and ownership are unavailable."
        ),
        (
            "AI code risk signals from deterministic rules, with local LLM confirmation."
            if llm_used
            else "AI code risk signals from deterministic rules only; LLM review was disabled or unavailable."
        ),
    ]
    not_verified = [
        "Runtime behavior, build output, and target test execution: target code and tests are never executed and dependencies are never installed.",
        "Cloud infrastructure, CI/CD pipelines, secret managers, and production access.",
        "Team interviews, key-person retention, engineering process, and delivery metrics.",
        "License and IP provenance, SBOM, and third-party vulnerability scanning.",
        "Customer data, contracts, and claims made in the data room.",
    ]
    evidence_counts = {
        "static_rules": int(tools_run.get("deterministic", 0)),
        "llm_confirmed": int(tools_run.get("llm_confirmed", 0)),
        "llm_inferred": int(tools_run.get("llm_only", 0)),
        "high_confidence": int(sum(1 for f in findings if f.confidence >= 0.85)),
    }
    disclaimer = (
        "Automated read-only code review, not legal, financial, or tax advice. Cost and timeline ranges are "
        "planning estimates based on observed code and the stated rate assumptions. Use this report with "
        "management interviews, a data-room review, and legal counsel."
    )

    return DealReadiness(
        verdict=verdict,  # type: ignore[arg-type]
        risk_level=risk_level,  # type: ignore[arg-type]
        risk_score=risk_score,
        headline=headline,
        cost_estimate=CostEstimate(
            effort_hours_low=hours_low,
            effort_hours_high=hours_high,
            cost_low_usd=max(0, cost_low),
            cost_high_usd=max(0, cost_high),
            timeline_weeks_low=weeks_low,
            timeline_weeks_high=weeks_high,
            rate_low_usd_per_hour=RATE_LOW_USD_PER_HOUR,
            rate_high_usd_per_hour=RATE_HIGH_USD_PER_HOUR,
            basis=basis,
        ),
        red_flags=red_flags[:6],
        plan_100_days=_build_plan_100_days(findings, gate, scores),
        verified=verified,
        not_verified=not_verified,
        evidence=evidence_counts,
        disclaimer=disclaimer,
    )


def build_full_report(
    scan_id: str,
    source_type: str,
    repository: str | None,
    commit_sha: str | None,
    scanned_at: datetime,
    duration_seconds: int,
    profile: RepoProfile,
    bundle: AnalysisBundle,
    summary_override: dict | None,
    agents_run: list[str],
    tools_extra: list[str],
    extra_limitations: list[str],
    llm_stats: dict | None,
) -> Report:
    """Assemble the full schema 1.2 Report object."""
    scores = compute_scores(profile, bundle)
    ratings = build_ratings(profile, bundle, scores)
    # Refresh per-file health so hotspots and graph risk include LLM-added findings.
    recompute_file_health(profile, bundle)
    gate = build_quality_gate(bundle, scores, ratings, profile)

    summary_dict = summary_override if summary_override and summary_override.get("executive_summary") else None
    if summary_dict is None:
        summary_dict = build_deterministic_summary(profile, bundle, scores, gate)

    summary = ReportSummary(
        executive_summary=str(summary_dict["executive_summary"]),
        key_risks=[str(x) for x in summary_dict.get("key_risks", [])][:5],
        fix_first=[str(x) for x in summary_dict.get("fix_first", [])][:6],
    )

    # Sort findings and assign stable sequential IDs VETRA-0001...
    sev_ord = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    sorted_findings = sorted(
        bundle.findings,
        key=lambda f: (
            sev_ord.get(f.severity, 5),
            {"llm_only": 0, "llm_confirmed": 1, "deterministic": 2}.get(f.source, 3),
            -f.confidence,
            f.file_path,
            f.line_start,
        ),
    )[: settings_max_findings()]

    report_findings: list[Finding] = []
    for i, f in enumerate(sorted_findings, start=1):
        src = f.source if f.source in ("deterministic", "llm_confirmed", "llm_only") else "deterministic"
        report_findings.append(
            Finding(
                id=f"VETRA-{i:04d}",
                category=f.category,
                severity=f.severity,
                confidence=round(max(0.0, min(1.0, f.confidence)), 3),
                source=src,  # type: ignore[arg-type]
                title=f.title[:160],
                description=f.description,
                impact=f.impact,
                remediation=f.remediation,
                evidence=[
                    Evidence(
                        file_path=f.file_path,
                        line_start=max(1, f.line_start),
                        line_end=max(max(1, f.line_start), f.line_end),
                        snippet=f.snippet,
                        rule_id=f.rule_id,
                    )
                ],
                blast_radius=max(0, f.blast_radius),
            )
        )

    hotspots_raw = hotspots_from_bundle(profile, bundle, limit=12)
    hotspots = [Hotspot(**h) for h in hotspots_raw]
    graph = report_graph_for(profile, bundle)

    base_tools = list(bundle.tools_run) + list(tools_extra)
    if agents_run and not any("LlamaIndex" in t for t in base_tools):
        base_tools.append("LlamaIndex hybrid code index (vector + keyword)")
    tools = list(dict.fromkeys(base_tools))
    if llm_stats and llm_stats.get("llm_enriched"):
        tools.append(f"Ollama / {llm_stats.get('model')} via LlamaIndex")

    limitations = list(dict.fromkeys(bundle.limitations + extra_limitations))
    if not any("coverage" in l.lower() and "static" in l.lower() for l in limitations):
        limitations.append(
            f"Coverage ({scores.coverage_pct}%) is a static estimate of modules referenced by test files. Target tests and code are never executed."
        )
    if profile.languages.get("javascript", 0) + profile.languages.get("typescript", 0) > 0:
        limitations.append("JS/TS analysis uses tree-sitter AST rules and manifests. A type-checker (tsc) is not run to keep scans read-only and dependency-free.")

    coverage_notes = [
        f"Languages: {', '.join(f'{k} ({v} files)' for k, v in sorted(profile.languages.items()))}.",
        f"Git history: {'available (100-commit window)' if profile.git_history_available else 'unavailable (ZIP or no .git)'}",
        f"Files with test references: {len(profile.tested_files)} of {max(1, profile.files_scanned - len(profile.test_files))} non-test files.",
    ]
    if llm_stats:
        coverage_notes.append(
            f"LLM review: {llm_stats.get('llm_calls', 0)} agent calls on {llm_stats.get('model')}; "
            f"{llm_stats.get('confirmed_count', 0)} findings confirmed, {llm_stats.get('new_llm_count', 0)} new LLM findings after grounding."
        )

    methodology = {
        "tools": tools,
        "agents": agents_run if agents_run else ["deterministic-pipeline (LLM review disabled or unavailable)"],
        "coverage": coverage_notes,
        "limitations": limitations[:12],
    }

    repository_label = repository or "Local ZIP upload"
    if repository and "://" in repository:
        repository_label = repository.split("://", 1)[1]

    deal_readiness = build_deal_readiness(profile, scores, gate, report_findings, llm_stats)

    return Report(
        report_schema_version="1.2",
        scan=ScanMeta(
            scan_id=scan_id,
            source_type=source_type,
            repository=repository_label,
            commit_sha=commit_sha,
            scanned_at=scanned_at,
            duration_seconds=duration_seconds,
            files_scanned=profile.files_scanned,
            lines_scanned=profile.lines_scanned,
        ),
        scores=scores,
        ratings=ratings,
        quality_gate=gate,
        summary=summary,
        deal_readiness=deal_readiness,
        findings=report_findings,
        hotspots=hotspots,
        graph=graph,
        methodology=methodology,
    )


def settings_max_findings() -> int:
    """Read max report findings from settings."""
    from app.core.config import settings
    return settings.max_report_findings
