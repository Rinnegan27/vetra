"""Token-based clone and duplication detection.

This module detects duplicated line blocks of 8 or more normalized lines across
Python, JavaScript, and TypeScript files. It does not execute project code.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from app.analyzers.base import RawFinding, snippet_from_lines
from app.ingestion.profile import RepoProfile


WINDOW = 8
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|[^\sA-Za-z0-9_]")


def _normalize_line(line: str, lang: str) -> str:
    """Normalize one line for token comparison."""
    s = line.strip()
    if lang == "python":
        if not s or s.startswith("#"):
            return ""
        # Remove trailing inline comment outside quotes (simple heuristic).
        if "#" in s and not any(q in s.split("#", 1)[0] for q in ("'", '"')):
            s = s.split("#", 1)[0].rstrip()
    else:
        if not s or s.startswith("//") or s.startswith("*") or s.startswith("/*"):
            return ""
    if not s:
        return ""
    tokens = _TOKEN_RE.findall(s)
    if len(tokens) < 2:
        return ""
    # Normalize identifier names except keywords so renamed copy-paste is caught partially?
    # Keep identifiers so distinct domain logic is not falsely flagged as clones.
    return " ".join(tokens)


def _norm_hash(text: str) -> str:
    """Short stable hash for a token string."""
    return hashlib.blake2b(text.encode("utf-8"), digest_size=8).hexdigest()


def detect_duplication(profile: RepoProfile) -> tuple[float, list[RawFinding]]:
    """Compute duplication percentage and emit top clone findings."""
    # file_lines[(rel, line_number)] = normalized token text
    file_norms: dict[str, list[tuple[int, str]]] = {}
    file_raw: dict[str, list[str]] = {}
    total_code_lines = 0

    for full_path, rel in profile.source_files:
        try:
            raw_lines = full_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        file_raw[rel] = raw_lines
        is_py = rel.endswith(".py")
        norms: list[tuple[int, str]] = []
        for idx, line in enumerate(raw_lines, start=1):
            n = _normalize_line(line, "python" if is_py else "js")
            if n:
                norms.append((idx, n))
        file_norms[rel] = norms
        # Duplication percentage is measured on non-test production code, matching
        # standard quality-gate practice (test boilerplate is repetitive by design).
        if not is_test_file(rel):
            total_code_lines += len(norms)

    if total_code_lines == 0:
        return 0.0, []

    # Build rolling shingle hashes over consecutive normalized lines in the same file.
    # Require that the source line span is contiguous (no big gaps between tokens) to avoid false matches.
    window_map: dict[str, list[tuple[str, int, int, int]]] = defaultdict(list)
    # (rel, norm_index, start_line, end_line)

    for rel, norms in file_norms.items():
        if len(norms) < WINDOW:
            continue
        for i in range(0, len(norms) - WINDOW + 1):
            slice_ = norms[i : i + WINDOW]
            # Contiguity: window must span no more than 14 real lines (allows comments/blank lines).
            if slice_[-1][0] - slice_[0][0] > WINDOW + 6:
                continue
            key = _norm_hash("\n".join(s for _, s in slice_))
            window_map[key].append((rel, i, slice_[0][0], slice_[-1][0]))

    # Build maximal matched pairs, then merge overlapping diagonal runs.
    # Build maximal matched pairs first.
    clone_pairs: dict[tuple[str, str], list[tuple[int, int, int, int]]] = defaultdict(list)
    for key, occs in window_map.items():
        if len(occs) < 2 or len(occs) > 40:
            continue
        for i in range(len(occs)):
            for j in range(i + 1, len(occs)):
                r1, i1, s1, e1 = occs[i]
                r2, i2, s2, e2 = occs[j]
                if r1 == r2 and abs(i1 - i2) < WINDOW:
                    continue  # Overlapping self-overlap
                a, b = (r1, r2) if r1 <= r2 else (r2, r1)
                if a == r1:
                    clone_pairs[(a, b)].append((i1, s1, i2, s2))
                else:
                    clone_pairs[(a, b)].append((i2, s2, i1, s1))

    # Merge overlapping (norm_idx, norm_idx) diagonal runs per file pair.
    duplicated_line_ranges: dict[str, list[tuple[int, int]]] = defaultdict(list)
    merged_blocks: list[tuple[str, str, int, int, int, int]] = []  # rel_a, rel_b, start_a, end_a, start_b, end_b

    for (fa, fb), runs in clone_pairs.items():
        runs.sort()
        groups: list[list[tuple[int, int, int, int]]] = []
        for run in runs:
            if groups and run[0] <= groups[-1][-1][0] + 1 and run[2] <= groups[-1][-1][2] + 1:
                # Check same diagonal (offset consistency within 2 lines to allow tiny comment variance).
                last = groups[-1][-1]
                off_old = last[2] - last[0]
                off_new = run[2] - run[0]
                if abs(off_new - off_old) <= 2:
                    groups[-1].append(run)
                    continue
            groups.append([run])

        for grp in groups:
            start_idx_a = grp[0][0]
            last_idx_a = grp[-1][0] + WINDOW - 1
            start_idx_b = grp[0][2]
            last_idx_b = grp[-1][2] + WINDOW - 1
            norms_a = file_norms[fa]
            norms_b = file_norms[fb]
            if last_idx_a >= len(norms_a) or last_idx_b >= len(norms_b):
                continue
            line_start_a = norms_a[start_idx_a][0]
            line_end_a = norms_a[last_idx_a][0]
            line_start_b = norms_b[start_idx_b][0]
            line_end_b = norms_b[last_idx_b][0]
            merged_blocks.append((fa, fb, line_start_a, line_end_a, line_start_b, line_end_b))

    # Populate ranges from merged blocks (mark both copies; clones exist wherever a duplicate occurs).
    for fa, fb, sa, ea, sb, eb in merged_blocks:
        duplicated_line_ranges[fa].append((sa, ea))
        duplicated_line_ranges[fb].append((sb, eb))

    total_dup_lines = 0
    for rel, ranges in duplicated_line_ranges.items():
        if is_test_file(rel):
            continue
        ranges.sort()
        merged: list[list[int]] = []
        for s, e in ranges:
            if merged and s <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        for s, e in merged:
            # Count non-blank, non-comment lines inside range.
            raw = file_raw.get(rel, [])
            for ln in range(max(1, s), min(len(raw), e) + 1):
                t = raw[ln - 1].strip()
                if t and not t.startswith(("#", "//", "*", "/*")):
                    total_dup_lines += 1

    duplication_pct = round(min(100.0, 100.0 * total_dup_lines / max(1, total_code_lines)), 2)

    # Build one summary finding per file (largest representative block) to avoid flooding
    # a report with many overlapping blocks from the same file (e.g. sync/async mirrors).
    seen_covered: dict[str, list[tuple[int, int]]] = defaultdict(list)
    per_file_blocks: dict[str, list[tuple[str, int, int, int, int]]] = defaultdict(list)
    ranked = sorted(
        merged_blocks,
        key=lambda b: (is_test_file(b[0]) or is_test_file(b[1]), -(min(b[3] - b[2], b[5] - b[4]) + 1), b[0] == b[1], b[0]),
    )
    for fa, fb, sa, ea, sb, eb in ranked:
        if is_test_file(fa) and is_test_file(fb):
            continue
        span_a = ea - sa + 1
        if span_a < WINDOW:
            continue
        if any(s <= sa and ea <= e for s, e in seen_covered[fa]):
            continue
        seen_covered[fa].append((sa, ea))
        seen_covered[fb].append((sb, eb))
        per_file_blocks[fa].append((fb, sa, ea, sb, eb))

    file_order = sorted(
        per_file_blocks.keys(),
        key=lambda fa: (is_test_file(fa), -len(per_file_blocks[fa]), -max(b[2] - b[1] for b in per_file_blocks[fa]), fa),
    )
    findings: list[RawFinding] = []
    for fa in file_order[:12]:
        blocks = per_file_blocks[fa]
        fb, sa, ea, sb, eb = max(blocks, key=lambda b: b[2] - b[1])
        span_a = ea - sa + 1
        raw_a = file_raw.get(fa, [])
        non_blank = sum(1 for l in raw_a if l.strip() and not l.lstrip().startswith(("#", "//"))) or 1
        ratio = len(seen_covered[fa]) * span_a / max(1, non_blank)
        severity = "medium" if (not is_test_file(fa) and ratio >= 0.15 and span_a >= 20) else "low"
        title = (
            f"Duplicated code ({len(blocks)} repeated block{'s' if len(blocks) != 1 else ''} in file)"
            if len(blocks) > 1
            else f"Duplicated code block ({span_a} lines repeated)"
        )
        desc = (
            f"This module contains {len(blocks)} duplicated blocks (largest {span_a} lines repeated at {fb}:{sb}-{eb})."
            if len(blocks) > 1
            else f"This {span_a}-line block is duplicated at {fb}:{sb}-{eb}."
        )
        findings.append(
            RawFinding(
                rule_id="MAINT-DUPLICATION",
                category="maintainability",
                severity=severity,
                confidence=0.92,
                title=title,
                description=desc,
                impact="Copy-pasted blocks diverge over time. A bug fixed in one copy often remains in the other.",
                remediation="Extract the shared logic into a reusable function or module and call it from both locations.",
                file_path=fa,
                line_start=sa,
                line_end=ea,
                snippet=snippet_from_lines(raw_a, sa, ea, 8),
            )
        )

    return duplication_pct, findings


def is_test_file(rel: str) -> bool:
    """Inline test path check to avoid circular import."""
    from app.ingestion.profile import is_test_path
    return is_test_path(rel)
