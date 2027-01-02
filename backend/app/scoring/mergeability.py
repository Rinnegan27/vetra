"""Read-only mergeability analysis for two audited codebases.

This module compares a source codebase and a target codebase (for example, an
acquirer and an acquisition target). It uses repository fingerprints that are
saved during each scan plus the two completed reports. It never reads, merges,
or modifies either repository.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


SEVERITY_HOURS: dict[str, float] = {
    "critical": 8.0,
    "high": 4.0,
    "medium": 2.0,
    "low": 0.5,
    "info": 0.25,
}

WEIGHTS: dict[str, float] = {
    "path_safety": 0.30,
    "stack_alignment": 0.25,
    "dependency_fit": 0.20,
    "architecture_fit": 0.15,
    "combined_quality": 0.10,
}

DIMENSION_LABELS: dict[str, str] = {
    "path_safety": "Path conflict safety",
    "stack_alignment": "Shared tech stack",
    "dependency_fit": "Shared dependencies",
    "architecture_fit": "Layout alignment",
    "combined_quality": "Combined code quality",
}


def build_fingerprint(
    *,
    scan_id: str,
    repository: str | None,
    source_type: str,
    commit_sha: str | None,
    files_scanned: int,
    lines_scanned: int,
    source_files: list[str],
    languages: dict[str, int],
    frameworks: list[str],
    python_deps: set[str],
    js_deps: set[str],
    test_files: list[str],
    entry_points: list[str],
) -> dict[str, Any]:
    """Build the small repository fingerprint stored next to a scan."""
    return {
        "fingerprint_version": "1.0",
        "scan_id": scan_id,
        "repository": repository,
        "source_type": source_type,
        "commit_sha": commit_sha,
        "files_scanned": files_scanned,
        "lines_scanned": lines_scanned,
        "source_files": sorted(set(source_files)),
        "languages": dict(sorted(languages.items())),
        "frameworks": sorted(set(frameworks)),
        "python_deps": sorted(set(python_deps)),
        "js_deps": sorted(set(js_deps)),
        "test_files": sorted(set(test_files)),
        "entry_points": sorted(set(entry_points)),
    }


def save_fingerprint(fingerprint_dir: Path, scan_id: str, fingerprint: dict[str, Any]) -> Path:
    """Write one fingerprint JSON file atomically."""
    import json
    import os

    fingerprint_dir.mkdir(parents=True, exist_ok=True)
    path = fingerprint_dir / f"{scan_id}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(fingerprint, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def fingerprint_from_report(report: dict[str, Any]) -> dict[str, Any]:
    """Build a reduced fingerprint from a report when the saved one is missing."""
    files: set[str] = set()
    for finding in report.get("findings", []):
        for evidence in finding.get("evidence", []):
            if evidence.get("file_path"):
                files.add(str(evidence["file_path"]))
    for hotspot in report.get("hotspots", []):
        if hotspot.get("file_path"):
            files.add(str(hotspot["file_path"]))
    for node in report.get("graph", {}).get("nodes", []):
        if node.get("id"):
            files.add(str(node["id"]))

    languages: dict[str, int] = {"python": 0, "javascript": 0, "typescript": 0}
    for path in files:
        lower = path.lower()
        if lower.endswith(".py"):
            languages["python"] += 1
        elif lower.endswith((".ts", ".tsx")):
            languages["typescript"] += 1
        elif lower.endswith((".js", ".jsx", ".mjs", ".cjs")):
            languages["javascript"] += 1
    languages = {k: v for k, v in languages.items() if v > 0}
    scan = report.get("scan", {})
    return {
        "fingerprint_version": "report-fallback",
        "scan_id": scan.get("scan_id"),
        "repository": scan.get("repository"),
        "source_type": scan.get("source_type"),
        "commit_sha": scan.get("commit_sha"),
        "files_scanned": scan.get("files_scanned", len(files)),
        "lines_scanned": scan.get("lines_scanned", 0),
        "source_files": sorted(files),
        "languages": languages,
        "frameworks": [],
        "python_deps": [],
        "js_deps": [],
        "test_files": [],
        "entry_points": [],
    }


def _overlap_coefficient(a: set[str], b: set[str]) -> float:
    """Return shared / smaller set, between 0 and 1."""
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, min(len(a), len(b)))


def _language_similarity(a: dict[str, int], b: dict[str, int]) -> float:
    """Compare language mixes by file counts (weighted Jaccard-style overlap)."""
    keys = set(a) | set(b)
    if not keys:
        return 0.0
    shared = sum(min(a.get(k, 0), b.get(k, 0)) for k in keys)
    total = sum(max(a.get(k, 0), b.get(k, 0)) for k in keys)
    return shared / total if total else 0.0


LANG_LABELS = {"python": "Python", "javascript": "JavaScript", "typescript": "TypeScript", "other": "Other"}


def _lang_label(name: str) -> str:
    """Return a display label for a language key."""
    return LANG_LABELS.get(name, name.capitalize())


def _top_dirs(files: list[str]) -> set[str]:
    """Return the first path segment for each file."""
    out: set[str] = set()
    for path in files:
        parts = path.split("/")
        out.add(parts[0] if len(parts) > 1 else ".")
    return out


def _grade(score: int) -> str:
    if score >= 80:
        return "A"
    if score >= 65:
        return "B"
    if score >= 50:
        return "C"
    if score >= 35:
        return "D"
    return "E"


def _verdict(score: int) -> tuple[str, str]:
    if score >= 75:
        return "merge_with_light_plan", "Merge with a light plan"
    if score >= 55:
        return "staged_merge", "Stage the merge behind a clear boundary"
    if score >= 35:
        return "integration_program", "Run a joint integration program"
    return "high_friction", "High integration friction"


def _side(report: dict[str, Any], fingerprint: dict[str, Any]) -> dict[str, Any]:
    scan = report.get("scan", {})
    scores = report.get("scores", {})
    return {
        "scan_id": scan.get("scan_id"),
        "repository": scan.get("repository"),
        "commit_sha": scan.get("commit_sha"),
        "files_scanned": scan.get("files_scanned", fingerprint.get("files_scanned", 0)),
        "lines_scanned": scan.get("lines_scanned", fingerprint.get("lines_scanned", 0)),
        "health": scores.get("health", 0),
        "slop": scores.get("slop", 0),
        "technical_debt_hours": scores.get("technical_debt_hours", 0),
        "findings": len(report.get("findings", [])),
        "languages": fingerprint.get("languages", {}),
        "frameworks": fingerprint.get("frameworks", []),
        "dependencies_count": len(fingerprint.get("python_deps", [])) + len(fingerprint.get("js_deps", [])),
        "fingerprint_version": fingerprint.get("fingerprint_version", "unknown"),
    }


def compute_mergeability(
    source_report: dict[str, Any],
    target_report: dict[str, Any],
    source_fp: dict[str, Any],
    target_fp: dict[str, Any],
) -> dict[str, Any]:
    """Compare two codebases and return a mergeability KPI plus analysis."""
    src_files = set(source_fp.get("source_files", []))
    tgt_files = set(target_fp.get("source_files", []))
    collisions = sorted(src_files & tgt_files)
    smaller = max(1, min(len(src_files), len(tgt_files)))
    collision_ratio = len(collisions) / smaller

    src_langs = {k: int(v) for k, v in source_fp.get("languages", {}).items() if v}
    tgt_langs = {k: int(v) for k, v in target_fp.get("languages", {}).items() if v}
    shared_langs = sorted(set(src_langs) & set(tgt_langs))
    lang_sim = _language_similarity(src_langs, tgt_langs)

    src_fw = set(source_fp.get("frameworks", []))
    tgt_fw = set(target_fp.get("frameworks", []))
    shared_fw = sorted(src_fw & tgt_fw)
    fw_sim = len(src_fw & tgt_fw) / max(1, len(src_fw | tgt_fw))

    src_py = set(source_fp.get("python_deps", []))
    tgt_py = set(target_fp.get("python_deps", []))
    src_js = set(source_fp.get("js_deps", []))
    tgt_js = set(target_fp.get("js_deps", []))
    shared_py = sorted(src_py & tgt_py)
    shared_js = sorted(src_js & tgt_js)
    shared_deps = sorted(set(shared_py) | set(shared_js))
    src_all_deps = src_py | src_js
    tgt_all_deps = tgt_py | tgt_js
    dep_overlap = _overlap_coefficient(src_all_deps, tgt_all_deps)

    src_dirs = _top_dirs(list(src_files))
    tgt_dirs = _top_dirs(list(tgt_files))
    shared_dirs = sorted(d for d in (src_dirs & tgt_dirs) if d != ".")
    arch_overlap = _overlap_coefficient(src_dirs, tgt_dirs)

    src_scores = source_report.get("scores", {})
    tgt_scores = target_report.get("scores", {})
    health_avg = (float(src_scores.get("health", 0)) + float(tgt_scores.get("health", 0))) / 2.0
    slop_avg = (float(src_scores.get("slop", 0)) + float(tgt_scores.get("slop", 0))) / 2.0
    combined_quality = round(0.6 * health_avg + 0.4 * (100.0 - slop_avg))

    path_safety = round(100.0 * (1.0 - min(1.0, collision_ratio)))
    stack_alignment = round(100.0 * (0.7 * lang_sim + 0.3 * fw_sim))
    dependency_fit = round(100.0 * dep_overlap)
    architecture_fit = round(100.0 * arch_overlap)

    raw_scores = {
        "path_safety": path_safety,
        "stack_alignment": stack_alignment,
        "dependency_fit": dependency_fit,
        "architecture_fit": architecture_fit,
        "combined_quality": int(max(0, min(100, combined_quality))),
    }
    merged_score = int(round(sum(raw_scores[key] * WEIGHTS[key] for key in WEIGHTS)))
    merged_score = max(0, min(100, merged_score))

    details = {
        "path_safety": (
            f"{len(collisions)} of {smaller} compared source paths collide"
            if collisions
            else f"No exact source path collisions across {min(len(src_files), len(tgt_files))} compared paths"
        ),
        "stack_alignment": (
            f"Shared languages: {', '.join(_lang_label(lang) for lang in shared_langs) or 'none'}; "
            f"shared frameworks: {', '.join(shared_fw) or 'none'}"
        ),
        "dependency_fit": (
            f"{len(shared_deps)} shared dependencies of {len(src_all_deps)} source and "
            f"{len(tgt_all_deps)} target dependencies"
        ),
        "architecture_fit": (
            f"Shared top-level folders: {', '.join(shared_dirs) or 'none'} "
            f"of {len(src_dirs)} source and {len(tgt_dirs)} target folders"
        ),
        "combined_quality": (
            f"Combined health {round(health_avg)}/100 and AI code risk {round(slop_avg)}/100"
        ),
    }

    dimensions = [
        {
            "key": key,
            "label": DIMENSION_LABELS[key],
            "score": raw_scores[key],
            "weight": WEIGHTS[key],
            "weighted": round(raw_scores[key] * WEIGHTS[key], 1),
            "detail": details[key],
        }
        for key in WEIGHTS
    ]

    verdict, verdict_label = _verdict(merged_score)
    grade = _grade(merged_score)

    friction = 100 - merged_score
    base_weeks = max(0.0, friction / 100.0 * 14.0)
    collision_weeks = len(collisions) * 0.25
    low_weeks = max(1.0, round((base_weeks * 0.6 + collision_weeks) * 2) / 2)
    high_weeks = max(low_weeks + 1.0, round((base_weeks + collision_weeks) * 2) / 2)

    src_side = _side(source_report, source_fp)
    tgt_side = _side(target_report, target_fp)

    strengths: list[str] = []
    risks: list[str] = []
    recommendations: list[str] = []

    if not collisions:
        strengths.append("No source file path collisions were found, so a mechanical code merge has little direct conflict.")
    else:
        risks.append(f"{len(collisions)} source paths exist in both repositories. Resolve them file by file.")

    if shared_langs:
        strengths.append(f"Shared languages: {', '.join(_lang_label(lang) for lang in shared_langs)}. The combined team can share tooling and review standards where both stacks meet.")
    else:
        risks.append("The codebases use different languages, so shared libraries, tooling, and test harnesses must be built or bridged.")

    if shared_deps:
        strengths.append(f"{len(shared_deps)} dependencies are already shared, which lowers dependency consolidation work.")
    else:
        risks.append("No dependency names are shared, so package governance and security scanning stay separate at first.")

    if shared_fw:
        strengths.append(f"Shared frameworks: {', '.join(shared_fw)}.")
    else:
        risks.append("No frameworks are shared. The combined platform needs a defined integration boundary.")

    if min(src_scores.get("slop", 0), tgt_scores.get("slop", 0)) is not None:
        high_slop = [name for name, rep in (("source", source_report), ("target", target_report)) if rep.get("scores", {}).get("slop", 0) >= 35]
        if high_slop:
            risks.append(f"High AI code risk in the {' and '.join(high_slop)} codebase raises review cost before integration.")

    # Recommendations driven by the weakest dimensions.
    weakest = sorted(dimensions, key=lambda d: d["score"])[:2]
    for dim in weakest:
        if dim["key"] == "path_safety" and collisions:
            recommendations.append(f"Resolve the {len(collisions)} colliding paths first and record ownership for each file.")
        elif dim["key"] == "stack_alignment":
            recommendations.append("Define one integration boundary and one shared build, lint, and test baseline for the combined stack.")
        elif dim["key"] == "dependency_fit":
            recommendations.append("Create a combined dependency inventory and pin one approved version per shared package.")
        elif dim["key"] == "architecture_fit":
            recommendations.append("Map both folder layouts to one target architecture before moving modules.")
        elif dim["key"] == "combined_quality":
            recommendations.append("Fix critical and high findings in the weaker codebase before the code merge starts.")

    if not recommendations:
        recommendations.append("Proceed with a joint integration plan and verify both test suites in one CI pipeline.")

    complete = (
        source_fp.get("fingerprint_version") == "1.0"
        and target_fp.get("fingerprint_version") == "1.0"
    )

    limitations = [
        "This analysis compares saved repository fingerprints and audit reports. It does not clone, merge, or change either repository.",
        "Dependency checks compare package names only. Version pins and license terms are not verified.",
        "A high score means low merge friction. It is not a valuation, legal opinion, or investment advice.",
    ]
    if not complete:
        limitations.append(
            "One or both fingerprints were rebuilt from report evidence because the original scan did not save one. "
            "File counts, languages, frameworks, and dependencies are incomplete for those scans."
        )

    headline = f"Mergeability is {merged_score}/100 (grade {grade}). {verdict_label}."

    return {
        "mergeability_score": merged_score,
        "grade": grade,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "headline": headline,
        "source": src_side,
        "target": tgt_side,
        "dimensions": dimensions,
        "shared": {
            "languages": shared_langs,
            "frameworks": shared_fw,
            "dependencies": shared_deps,
            "python_dependencies": shared_py,
            "js_dependencies": shared_js,
            "top_level_dirs": shared_dirs,
        },
        "conflicts": {
            "path_collisions": collisions,
            "collision_count": len(collisions),
            "compared_paths": smaller,
            "collision_ratio_pct": round(100.0 * collision_ratio, 2),
        },
        "effort": {
            "engineer_weeks_low": low_weeks,
            "engineer_weeks_high": high_weeks,
            "basis": (
                "Planning range derived from the mergeability score and path collisions. "
                "It covers layout, stack, dependency, and CI alignment. It is not a vendor quote."
            ),
        },
        "strengths": strengths,
        "risks": risks,
        "recommendations": recommendations,
        "dimension_weights": WEIGHTS,
        "methodology": [
            "Path conflict safety (30%): exact relative source path collisions.",
            "Shared tech stack (25%): language mix similarity plus shared frameworks.",
            "Shared dependencies (20%): overlap of Python and JavaScript package names.",
            "Layout alignment (15%): overlap of top-level folders.",
            "Combined code quality (10%): average health and AI code risk from both reports.",
        ],
        "limitations": limitations,
        "fingerprints_complete": complete,
    }
