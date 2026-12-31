"""External static analyzer integration.

This module runs ruff and radon in read-only mode on target source files.
It passes --no-cache and --isolated so target config files do not change results
and no cache files are written into target repositories.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from app.analyzers.base import RawFinding, snippet_from_lines
from app.ingestion.profile import RepoProfile, is_test_path


# High-signal ruff rules selected explicitly to avoid style/formatting noise.
RUFF_SELECT = [
    # Pyflakes: undefined names (F821), unused imports (F401), redefinitions (F811), etc.
    "F",
    # Bugbear: real bug patterns (B006, B008, B023, B904, etc.), skip noisy B008 variants via ignores.
    "B",
    # Bare except.
    "E722",
    # McCabe complexity (threshold set via config override).
    "C901",
    # Selected bandit security rules with high precision.
    "S102", "S301", "S302", "S307", "S310", "S311", "S313", "S314", "S315", "S316",
    "S324", "S502", "S503", "S504", "S505", "S506", "S507", "S602", "S605",
    "S606", "S608", "S609", "S701", "S704",
]

# Rules to skip after selection because of high false-positive rates in normal code.
RUFF_IGNORE = [
    "B008",   # Function call in default (common in FastAPI Depends/Query).
    "B905",   # zip() without strict= (Python <3.10 compatibility).
    "B009",   # getattr with constant (common pattern).
    "B010",   # setattr with constant.
    "S311",   # Pseudo-random (too noisy; only flag if crypto context).
    "F401",   # Handled by our AST unused-import analyzer to allow local dedupe rules.
    "F405",   # Star-import re-export noise (73+ hits on __all__ in __init__.py); F403 covers the star import.
    "F841",   # Unused local variable handled below.
]

# Remove F841 from ignore list; keep F841 at low severity for hygiene.
RUFF_IGNORE = [r for r in RUFF_IGNORE if r != "F841"]

RUFF_TO_CATEGORY = {
    "F": "hygiene",
    "E722": "reliability",
    "C901": "maintainability",
}


def _find_binary(name: str) -> str | None:
    """Locate a tool binary inside the active virtualenv first.

    Do not resolve symlinks on sys.executable because virtualenv python points
    to the base interpreter outside the virtualenv bin directory.
    """
    venv_bin = Path(sys.executable).absolute().parent / name
    if venv_bin.exists():
        return str(venv_bin)
    found = shutil.which(name)
    return found


def run_ruff(profile: RepoProfile) -> tuple[list[RawFinding], dict[str, float] | None, str | None]:
    """Run ruff on all Python files and return normalized findings."""
    ruff_bin = _find_binary("ruff")
    if not ruff_bin:
        return [], None, "ruff binary not found. Ruff rules were skipped."

    py_files = [rel for _, rel in profile.source_files if rel.endswith(".py")]
    if not py_files:
        return [], None, None

    select_arg = ",".join(RUFF_SELECT)
    ignore_arg = ",".join(RUFF_IGNORE)
    findings: list[RawFinding] = []
    cc_max: dict[str, int] = {}

    # Batch file paths to keep argv length safe.
    batch_size = 150
    for start in range(0, len(py_files), batch_size):
        batch = py_files[start : start + batch_size]
        cmd = [
            ruff_bin, "check",
            "--no-cache", "--isolated",
            "--output-format", "json",
            "--target-version", "py310",
            "--select", select_arg,
            "--ignore", ignore_arg,
            "--config", "lint.mccabe.max-complexity = 15",
            "--stdin-filename", "check.py",  # placeholder; replaced below
        ]
        # Remove the stdin-filename argument so ruff checks files directly.
        cmd = cmd[:-2] + batch
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(profile.root),
                capture_output=True,
                text=True,
                timeout=90,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return findings, None, f"ruff execution failed: {error}"

        # ruff exits 1 when violations are found and 0 when clean.
        if proc.returncode not in (0, 1):
            return findings, None, f"ruff exited with code {proc.returncode}: {proc.stderr[:200]}"

        try:
            items = json.loads(proc.stdout or "[]")
        except ValueError:
            return findings, None, "ruff returned invalid JSON output."

        line_cache: dict[str, list[str]] = {}

        def lines_for(rel_path: str) -> list[str]:
            if rel_path not in line_cache:
                try:
                    line_cache[rel_path] = (profile.root / rel_path).read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    line_cache[rel_path] = []
            return line_cache[rel_path]

        for item in items:
            code = str(item.get("code", ""))
            filename = str(item.get("filename", ""))
            # ruff resolves symlinks (e.g. macOS /tmp -> /private/tmp), so compare resolved paths.
            try:
                rel_path = Path(filename).resolve().relative_to(Path(profile.root).resolve()).as_posix()
            except ValueError:
                rel_path = Path(filename).as_posix()
                root_posix = profile.root.resolve().as_posix()
                if rel_path.startswith(root_posix + "/"):
                    rel_path = rel_path[len(root_posix) + 1:]
            is_test = is_test_path(rel_path)
            if code == "F403" and rel_path.endswith("__init__.py"):
                continue
            msg = str(item.get("message", ""))
            loc = item.get("location") or {}
            end_loc = item.get("end_location") or {}
            line_start = max(1, int(loc.get("row", 1)))
            line_end = max(line_start, min(int(end_loc.get("row", line_start)), line_start + 8))
            lns = lines_for(rel_path)

            severity = "low"
            category = "hygiene"
            rule_id = f"RUFF-{code}"
            impact = ""
            remediation = ""
            title = msg.split("(")[0].strip() or msg[:80]
            slop = False

            if code.startswith("F821") or code.startswith("F822"):
                severity = "high" if not is_test else "medium"
                category = "reliability"
                rule_id = "PY-UNDEFINED-NAME"
                title = f"Undefined name used: {msg}"
                impact = "The name is not bound in scope. Execution raises NameError when this line runs, a frequent defect in AI-generated code."
                remediation = "Define or import the missing symbol, or fix the identifier spelling."
                slop = not is_test
            elif code == "F811":
                severity = "medium" if not is_test else "low"
                category = "reliability"
                rule_id = "PY-REDEFINED-SYMBOL"
                impact = "The earlier definition is silently replaced, which can disable functions or routes."
                remediation = "Rename one of the duplicate definitions or remove the earlier definition."
            elif code == "F841":
                severity = "low"
                category = "hygiene"
                rule_id = "MAINT-UNUSED-VARIABLE"
            elif code.startswith("F") and code not in ("F401", "F841"):
                # F821 handled above; F403/F405 handled by wildcard rule; keep others low.
                severity = "low" if is_test else "low"
                category = "hygiene"
                rule_id = f"RUFF-{code}"
                if code in ("F821",):
                    pass
            elif code.startswith("B"):
                category = "reliability"
                rule_id = f"REL-{code}"
                severity = "medium" if code in ("B023", "B006", "B017", "B020", "B021", "B022") else "low"
                if is_test:
                    severity = "low"
                impact = "This pattern causes subtle runtime bugs that only surface for specific inputs or loop iterations."
                remediation = "Apply the ruff-suggested pattern fix and add a regression test."
                if code == "B023" and not is_test:
                    slop = True
            elif code == "E722":
                severity = "medium" if not is_test else "low"
                category = "reliability"
                rule_id = "REL-BARE-EXCEPT"
                impact = "Bare except catches SystemExit and KeyboardInterrupt and hides all error details."
                remediation = "Catch a specific exception class."
            elif code == "C901":
                category = "maintainability"
                rule_id = "MAINT-COMPLEXITY"
                severity = "medium" if not is_test else "low"
                # Parse complexity number out of message like "is too complex (18 > 15)".
                import re
                m = re.search(r"\((\d+)\s*>", msg)
                cc_val = int(m.group(1)) if m else 16
                cc_max[rel_path] = max(cc_max.get(rel_path, 0), cc_val)
                title = f"Function exceeds complexity threshold ({cc_val})"
                impact = "Functions above cyclomatic complexity 15 contain too many independent branches to verify by inspection."
                remediation = "Break the function into smaller helpers that each handle one branch or responsibility."
            elif code.startswith("S"):
                category = "security"
                rule_id = f"SEC-{code}"
                if code in ("S102", "S307", "S301", "S302", "S602", "S605", "S506"):
                    severity = "high" if not is_test else "low"
                elif code in ("S608", "S324", "S701", "S704", "S113", "S610", "S611"):
                    # S324 (sha1/md5) and S113 (no timeout) are context-dependent.
                    if code == "S324":
                        severity = "low"
                    else:
                        severity = "medium" if not is_test else "low"
                else:
                    # S606 (Popen without shell is the safe form), S603, S607, S310 -> low hygiene.
                    severity = "low"
                slop = False

            findings.append(
                RawFinding(
                    rule_id=rule_id,
                    category=category,  # type: ignore[arg-type]
                    severity=severity,  # type: ignore[arg-type]
                    confidence=0.96 if code.startswith(("F", "E", "C")) else 0.86,
                    title=title[:140],
                    description=f"{msg} (ruff {code}).",
                    impact=impact or "Static analysis flagged this construct as a source of defects or maintenance cost.",
                    remediation=remediation or "Review the flagged line and apply the static analyzer recommendation.",
                    file_path=rel_path,
                    line_start=line_start,
                    line_end=line_end,
                    snippet=snippet_from_lines(lns, line_start, line_end, 5),
                    slop_signal=slop,
                )
            )

    # Cap pure F-hygiene noise per rule across the repo.
    return findings, None, None


def run_radon(profile: RepoProfile) -> tuple[dict[str, float], dict[str, int], dict[str, float], str | None]:
    """Run radon complexity metrics for Python files.

    Returns (avg_cc, max_cc, maintainability_index, error_note).
    """
    radon_bin = _find_binary("radon")
    if not radon_bin:
        return {}, {}, {}, "radon binary not found. Using AST complexity metrics."
    py_files = [rel for _, rel in profile.source_files if rel.endswith(".py")]
    if not py_files:
        return {}, {}, {}, None

    avg_cc: dict[str, float] = {}
    max_cc: dict[str, int] = {}
    mi: dict[str, float] = {}
    err_note: str | None = None

    batch_size = 120
    for start in range(0, len(py_files), batch_size):
        batch = py_files[start : start + batch_size]
        try:
            proc = subprocess.run(
                [radon_bin, "cc", "-j", "-a", "-s", *batch],
                cwd=str(profile.root),
                capture_output=True,
                text=True,
                timeout=60,
            )
            data = json.loads(proc.stdout or "{}")
            for rel_key, blocks in data.items():
                rel_path = rel_key.replace("\\", "/")
                if not blocks or not isinstance(blocks, list):
                    continue
                ccs = [b.get("complexity", 0) for b in blocks if isinstance(b, dict)]
                module_block = next((b for b in blocks if isinstance(b, dict) and b.get("type") == "module"), None)
                if module_block and module_block.get("complexity"):
                    avg_cc[rel_path] = round(float(module_block["complexity"]), 1)
                if ccs:
                    max_cc[rel_path] = int(max(ccs))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            err_note = f"radon cc failed: {error}"
            break

    # Maintainability index in batches.
    for start in range(0, len(py_files), batch_size):
        batch = py_files[start : start + batch_size]
        try:
            proc = subprocess.run(
                [radon_bin, "mi", "-j", *batch],
                cwd=str(profile.root),
                capture_output=True,
                text=True,
                timeout=60,
            )
            data = json.loads(proc.stdout or "{}")
            for rel_key, val in data.items():
                if isinstance(val, dict):
                    score = val.get("mi")
                else:
                    score = val
                if isinstance(score, (int, float)):
                    mi[rel_key.replace("\\", "/")] = round(float(score), 1)
        except (OSError, ValueError, subprocess.SubprocessError):
            break

    return avg_cc, max_cc, mi, err_note


def run_external_tools(profile: RepoProfile) -> tuple[list[RawFinding], dict[str, float], dict[str, int], dict[str, float], list[str]]:
    """Run ruff and radon and return combined results and tool notes."""
    notes: list[str] = []
    tools_ok: list[str] = []

    ruff_findings, _, ruff_err = run_ruff(profile)
    if ruff_err:
        notes.append(ruff_err)
    else:
        tools_ok.append("ruff (F, B, E722, C901, security S rules)")

    radon_avg, radon_max, mi, radon_err = run_radon(profile)
    if radon_err:
        notes.append(radon_err)
    elif radon_avg or mi:
        tools_ok.append("radon (cyclomatic complexity, maintainability index)")

    # Combine ruff C901 and radon max CC.
    max_cc = dict(radon_max)
    for f in ruff_findings:
        if f.rule_id == "MAINT-COMPLEXITY":
            pass

    # Emit maintainability-index findings as low-severity context notes (MI scales down with file size).
    for rel_path, score in mi.items():
        if score < 10 and not is_test_path(rel_path):
            lines = []
            try:
                lines = (profile.root / rel_path).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                pass
            ruff_findings.append(
                RawFinding(
                    rule_id="MAINT-LOW-MI",
                    category="maintainability",
                    severity="low",
                    confidence=0.6,
                    title=f"Very low maintainability index ({score:.0f}/100)",
                    description=f"Radon maintainability index for this module is {score:.1f}. Vetra flags modules below 10.",
                    impact="Modules with very low maintainability indexes are dominated by complex code and resist safe change.",
                    remediation="Split complex functions and reduce nesting and branch density in this module.",
                    file_path=rel_path,
                    line_start=1,
                    line_end=min(len(lines), 12) if lines else 1,
                    snippet=snippet_from_lines(lines, 1, 12, 12) if lines else rel_path,
                )
            )

    return ruff_findings, radon_avg, max_cc, mi, tools_ok + notes
