"""Deterministic analysis runner.

This module coordinates all static analyzers, deduplicates overlapping rules,
computes blast radius and file health, and returns an AnalysisBundle.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from app.analyzers.architecture import (
    build_report_graph,
    build_reverse_dependents,
    cycle_findings,
    find_cycles,
    runtime_cycle_edges,
)
from app.analyzers.base import AnalysisBundle, RawFinding
from app.analyzers.duplication import detect_duplication
from app.analyzers.external import run_external_tools
from app.analyzers.js_ts import scan_js_ts
from app.analyzers.python_ast import scan_python
from app.analyzers.secrets import scan_secrets
from app.ingestion.profile import RepoProfile, is_test_path


SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
SEVERITY_WEIGHT = {"critical": 40, "high": 18, "medium": 7, "low": 2, "info": 0.5}


def _rule_family(f: RawFinding) -> str:
    """Collapse overlapping rule IDs into families for deduplication."""
    if f.rule_id in ("SEC-SECRET-PREFIX", "SEC-SECRET-GENERIC") or f.rule_id.startswith("SEC-S10"):
        return "secret"
    if f.rule_id in ("SEC-EVAL-EXEC", "SEC-DANGEROUS-EXEC", "SEC-S102", "SEC-S307", "SEC-S605"):
        return "danger-exec"
    if f.rule_id in ("MAINT-UNUSED-IMPORT", "RUFF-F401"):
        return "unused-import"
    if f.rule_id in ("MAINT-WILDCARD-IMPORT", "RUFF-F403", "RUFF-F405"):
        return "wildcard-import"
    if f.rule_id in ("REL-MUTABLE-DEFAULT", "REL-B006"):
        return "mutable-default"
    if f.rule_id in ("REL-BARE-EXCEPT", "REL-SWALLOWED-EXCEPTION"):
        return "broad-except"
    if f.rule_id in ("SEC-UNSAFE-DESERIALIZE", "SEC-S301", "SEC-S302"):
        return "pickle-loads"
    return f.rule_id


def _dedupe_findings(findings: list[RawFinding]) -> list[RawFinding]:
    """Remove overlapping findings and merge multi-location evidence."""
    # Sort best severity/confidence first so survivors are the strongest variant.
    ordered = sorted(
        findings,
        key=lambda f: (SEVERITY_ORDER.get(f.severity, 5), -f.confidence, f.rule_id.startswith("RUFF")),
    )
    groups: dict[tuple[str, int, str], RawFinding] = {}
    line_window_used: dict[tuple[str, str], list[int]] = defaultdict(list)
    seen_undeclared: set[tuple[str, str]] = set()

    for f in ordered:
        fam = _rule_family(f)
        if f.rule_id == "SLOP-UNDECLARED-IMPORT":
            ukey = (f.file_path, f.title)
            if ukey in seen_undeclared:
                continue
            seen_undeclared.add(ukey)
        key = (f.file_path, f.line_start, fam)
        # For secret/danger/unused rules, also collapse within 2 lines.
        if key not in groups and fam in ("secret", "danger-exec", "unused-import", "mutable-default", "pickle-loads"):
            existing_lines = line_window_used[(f.file_path, fam)]
            if any(abs(ln - f.line_start) <= 2 for ln in existing_lines):
                continue
            line_window_used[(f.file_path, fam)].append(f.line_start)
        if key in groups:
            continue
        groups[key] = f
    return list(groups.values())


def _apply_global_caps(findings: list[RawFinding]) -> list[RawFinding]:
    """Keep finding volume useful and prevent low-value rules from flooding reports."""
    # Per-rule global caps apply only to low-severity hygiene patterns so medium/high
    # defects are never silently dropped by a cap.
    caps = {
        "MAINT-UNUSED-IMPORT": 25,
        "MAINT-UNUSED-VARIABLE": 20,
        "SLOP-AS-ANY": 20,
        "SLOP-DOUBLE-ASSERTION": 20,
        "SLOP-NO-ASSERT-TEST": 20,
        "MAINT-MANY-PARAMS": 20,
        "MAINT-DUPLICATION": 12,
        "MAINT-WILDCARD-IMPORT": 10,
        "MAINT-UNUSED-VAR": 20,
    }
    counts: dict[str, int] = defaultdict(int)
    kept: list[RawFinding] = []
    # Sort by importance first so caps keep the most severe files' findings.
    ordered = sorted(findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 5), -f.confidence))
    for f in ordered:
        lim = caps.get(f.rule_id) if f.severity == "low" else None
        if lim is not None:
            if counts[f.rule_id] >= lim:
                continue
            counts[f.rule_id] += 1
        # Skip findings in test fixtures at low severity for slop-placeholder to reduce noise.
        if f.severity == "low" and is_test_path(f.file_path) and f.rule_id in ("SLOP-PLACEHOLDER-FUNCTION", "REL-CATCH-NULL"):
            continue
        kept.append(f)
    return ordered_kept(ordered, kept)


def ordered_kept(ordered: list[RawFinding], kept: list[RawFinding]) -> list[RawFinding]:
    """Keep findings ordered by severity, then confidence, then path."""
    kept_ids = {id(k) for k in kept}
    result = [f for f in ordered if id(f) in kept_ids]
    result.sort(
        key=lambda f: (
            SEVERITY_ORDER.get(f.severity, 5),
            -round(f.confidence, 2),
            f.file_path,
            f.line_start,
        )
    )
    return result


def run_deterministic_analysis(profile: RepoProfile) -> AnalysisBundle:
    """Run all deterministic analyzers and assemble a bundle."""
    bundle = AnalysisBundle()
    bundle.tools_run.extend([
        "python-ast (Vetra rules)",
        "tree-sitter (JS/TS/JSX/TSX Vetra rules)",
        "secrets-entropy (Vetra secret scanner)",
        "token-clone (8-line shingle clone detector)",
        "dependency-graph (Tarjan SCC cycle detector)",
    ])

    findings: list[RawFinding] = []
    edges: list[tuple[str, str]] = []

    def safe_run(label: str, fn, default):
        """Run one analyzer stage and keep partial results if it fails."""
        try:
            return fn()
        except Exception as error:
            bundle.coverage_notes.append(f"{label} analyzer stopped early: {type(error).__name__}: {str(error)[:160]}.")
            return default

    # 1. Secrets.
    secret_findings = safe_run("secrets", lambda: scan_secrets(profile), [])
    findings.extend(secret_findings)

    # 2. Python AST and JS/TS tree-sitter.
    py_findings, py_edges, py_avg, py_max = safe_run("python-ast", lambda: scan_python(profile), ([], [], {}, {}))
    js_findings, js_edges, js_avg, js_max = safe_run("tree-sitter", lambda: scan_js_ts(profile), ([], [], {}, {}))
    findings.extend(py_findings)
    findings.extend(js_findings)
    edges.extend(py_edges)
    edges.extend(js_edges)

    bundle.file_complexity.update(py_avg)
    for k, v in js_avg.items():
        bundle.file_complexity[k] = max(bundle.file_complexity.get(k, 0.0), v)
    bundle.file_max_cc.update(py_max)
    for k, v in js_max.items():
        bundle.file_max_cc[k] = max(bundle.file_max_cc.get(k, 0), v)

    # 3. External tools (ruff, radon).
    ext_findings, radon_avg, radon_max, radon_mi, ext_notes = safe_run(
        "external-tools", lambda: run_external_tools(profile), ([], {}, {}, {}, [])
    )
    findings.extend(ext_findings)
    for k, v in radon_avg.items():
        bundle.file_complexity[k] = max(bundle.file_complexity.get(k, 0.0), v)
    for k, v in radon_max.items():
        bundle.file_max_cc[k] = max(bundle.file_max_cc.get(k, 0), v)

    ext_tool_names = [n for n in ext_notes if n.startswith(("ruff (", "radon ("))]
    ext_err_notes = [n for n in ext_notes if n not in ext_tool_names]
    bundle.tools_run.extend(ext_tool_names)
    bundle.coverage_notes.extend(ext_err_notes)

    # 4. Duplication.
    dup_pct, dup_findings = safe_run("duplication", lambda: detect_duplication(profile), (0.0, []))
    findings.extend(dup_findings)
    bundle.duplication_pct = dup_pct

    # 5. Cycles and graph.
    unique_edges = sorted({(s, t) for s, t in edges if s in profile_py_or_js_set(profile) and t in profile_py_or_js_set(profile)})
    bundle.import_edges = unique_edges
    files = [rel for _, rel in profile.source_files]
    cycle_edges = runtime_cycle_edges(profile, unique_edges)
    cycles = find_cycles(files, cycle_edges)
    bundle.cycles = cycles
    raw_lookup: dict[str, list[str]] = {}
    for full_path, rel in profile.source_files:
        try:
            raw_lookup[rel] = full_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            raw_lookup[rel] = []
    findings.extend(cycle_findings(cycles, raw_lookup))

    # Dedupe and apply caps.
    findings = _apply_global_caps(_dedupe_findings(findings))

    # Blast radius via reverse dependency closure.
    dependents = build_reverse_dependents(files, unique_edges)
    for f in findings:
        dependents_count = len(dependents.get(f.file_path, ()))
        fan_out_cnt = sum(1 for s, _ in unique_edges if s == f.file_path)
        # Severity-aware blast radius: base on module dependents, min sensible for local issues.
        fan_weight = max(dependents_count, 1 if fan_out_cnt else 0)
        if f.rule_id in ("SEC-SECRET-PREFIX", "SEC-SECRET-GENERIC", "PY-UNDEFINED-NAME", "PY-SYNTAX-ERROR"):
            fan_weight = max(fan_weight, min(len(files), dependents_count + 2))
        f.blast_radius = min(len(files), max(0, fan_weight))
        f.owner = profile.file_owner.get(f.file_path, "unowned")

    bundle.findings = findings

    # File-level fan-in/out.
    fan_in_map: dict[str, int] = defaultdict(int)
    fan_out_map: dict[str, int] = defaultdict(int)
    for s, t in unique_edges:
        fan_out_map[s] += 1
        fan_in_map[t] += 1
    bundle.file_fan_in = dict(fan_in_map)
    bundle.file_fan_out = dict(fan_out_map)

    recompute_file_health(profile, bundle, raw_lookup)

    bundle.file_churn = profile.file_churn
    bundle.file_owner = profile.file_owner
    bundle.coverage_pct = profile.coverage_pct
    bundle.limitations.extend(profile.notes)
    return bundle


def recompute_file_health(profile: RepoProfile, bundle: AnalysisBundle, raw_lookup: dict[str, list[str]] | None = None) -> None:
    """Compute per-file health from weighted deductions normalized by file size."""
    if raw_lookup is None:
        raw_lookup = {}
        for full_path, rel in profile.source_files:
            try:
                raw_lookup[rel] = full_path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                raw_lookup[rel] = []
    penalty_points: dict[str, float] = defaultdict(float)
    file_weights = {"critical": 40.0, "high": 16.0, "medium": 5.0, "low": 0.6}
    for f in bundle.findings:
        ctx = 0.4 if is_test_path(f.file_path) and f.severity in ("low", "medium") else 1.0
        penalty_points[f.file_path] += file_weights.get(f.severity, 0.5) * min(1.0, 0.4 + f.confidence * 0.6) * ctx
    bundle.file_health = {}
    for _, rel in profile.source_files:
        loc = max(1, len(raw_lookup.get(rel, [])))
        size_scale = max(0.5, (loc / 150.0) ** 0.85)
        density_penalty = min(70.0, (penalty_points[rel] / size_scale) * 2.0)
        bundle.file_health[rel] = int(round(max(5.0, 100.0 - density_penalty)))


def profile_py_or_js_set(profile: RepoProfile) -> set[str]:
    """Return cached set of repo source file paths."""
    cached = getattr(profile, "_file_set_cache", None)
    if cached is None:
        cached = {rel for _, rel in profile.source_files}
        profile._file_set_cache = cached  # type: ignore[attr-defined]
    return cached


def hotspots_from_bundle(profile: RepoProfile, bundle: AnalysisBundle, limit: int = 12) -> list[dict]:
    """Compute ranked hotspot files from complexity, churn, and health."""
    candidates = []
    for _, rel in profile.source_files:
        if is_test_path(rel):
            continue
        comp = max(bundle.file_complexity.get(rel, 0.0), bundle.file_max_cc.get(rel, 0) / 4.0)
        churn = profile.file_churn.get(rel, 0)
        health = bundle.file_health.get(rel, 90)
        score = (100 - health) * 0.5 + comp * 1.8 + churn * 1.2
        candidates.append((score, rel, churn, comp, health))
    candidates.sort(key=lambda t: (-t[0], t[1]))
    # Include top by health risk when churn is 0 (ZIP uploads).
    out = []
    for _, rel, churn, comp, health in candidates[:limit]:
        out.append(
            {
                "file_path": rel,
                "churn": churn,
                "complexity": round(comp, 1),
                "health": int(health),
                "owner": profile.file_owner.get(rel, "unowned"),
            }
        )
    return out


def report_graph_for(profile: RepoProfile, bundle: AnalysisBundle) -> dict:
    """Build report knowledge graph payload."""
    file_findings: dict[str, list[RawFinding]] = defaultdict(list)
    for f in bundle.findings:
        file_findings[f.file_path].append(f)
    return build_report_graph(profile, bundle.import_edges, bundle.file_health, file_findings)
