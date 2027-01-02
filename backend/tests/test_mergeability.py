"""Tests for read-only codebase mergeability analysis."""

from app.scoring.mergeability import build_fingerprint, compute_mergeability, fingerprint_from_report


def _report(scan_id: str, health: int, slop: int, files: list[str]) -> dict:
    return {
        "scan": {"scan_id": scan_id, "repository": f"github.com/acme/{scan_id}", "source_type": "github", "commit_sha": "abc123", "files_scanned": len(files), "lines_scanned": 100},
        "scores": {"health": health, "slop": slop, "technical_debt_hours": 10.0},
        "findings": [],
        "hotspots": [{"file_path": f} for f in files],
        "graph": {"nodes": [], "edges": []},
    }


def _fingerprint(scan_id: str, files: list[str], languages: dict[str, int], deps: set[str]) -> dict:
    return build_fingerprint(
        scan_id=scan_id,
        repository=f"github.com/acme/{scan_id}",
        source_type="github",
        commit_sha="abc123",
        files_scanned=len(files),
        lines_scanned=100,
        source_files=files,
        languages=languages,
        frameworks=["React"],
        python_deps=deps,
        js_deps=set(),
        test_files=[],
        entry_points=[],
    )


def test_identical_stacks_score_high_and_list_collisions():
    files = ["app/main.py", "app/service.py", "tests/test_main.py"]
    fp_a = _fingerprint("source", files, {"python": 3}, {"fastapi", "pydantic"})
    fp_b = _fingerprint("target", files, {"python": 3}, {"fastapi", "pydantic"})
    result = compute_mergeability(_report("source", 80, 10, files), _report("target", 80, 10, files), fp_a, fp_b)
    assert result["mergeability_score"] >= 65
    assert result["grade"] in {"B", "C"}
    assert result["conflicts"]["collision_count"] == 3
    assert result["dimensions"][0]["score"] == 0  # Every path collides, so path safety is zero.
    assert result["shared"]["languages"] == ["python"]
    assert result["shared"]["dependencies"] == ["fastapi", "pydantic"]
    assert result["fingerprints_complete"] is True


def test_different_stacks_score_lower_without_collisions():
    fp_a = _fingerprint("source", ["web/page.tsx", "web/api.ts"], {"typescript": 2}, set())
    fp_b = _fingerprint("target", ["svc/main.py", "svc/jobs.py"], {"python": 2}, {"fastapi"})
    result = compute_mergeability(
        _report("source", 85, 5, ["web/page.tsx", "web/api.ts"]),
        _report("target", 85, 5, ["svc/main.py", "svc/jobs.py"]),
        fp_a,
        fp_b,
    )
    assert result["conflicts"]["collision_count"] == 0
    assert result["dimensions"][0]["score"] == 100
    assert result["mergeability_score"] < 65
    assert result["effort"]["engineer_weeks_high"] >= result["effort"]["engineer_weeks_low"]
    assert result["verdict"] in {"staged_merge", "integration_program", "high_friction", "merge_with_light_plan"}


def test_report_fallback_marks_fingerprints_incomplete():
    report_a = _report("source", 80, 10, ["app/main.py"])
    report_b = _report("target", 80, 10, ["svc/main.py"])
    result = compute_mergeability(report_a, report_b, fingerprint_from_report(report_a), fingerprint_from_report(report_b))
    assert result["fingerprints_complete"] is False
    assert any("rebuilt from report evidence" in note for note in result["limitations"])
