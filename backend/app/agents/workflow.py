"""Agentic audit workflow built on LlamaIndex Workflows.

Specialist personas retrieve relevant code through the hybrid LlamaIndex index,
review candidate deterministic findings, and propose grounded new findings.
Every LLM output passes deterministic grounding checks before it enters the report.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import defaultdict
from typing import Any

from llama_index.core.workflow import Context, Event, StartEvent, StopEvent, Workflow, step

from app.analyzers.base import RawFinding
from app.analyzers.architecture import build_reverse_dependents
from app.core.config import settings


VALID_CATEGORIES = {"security", "reliability", "maintainability", "architecture", "ai_slop", "hygiene"}
VALID_SEVERITIES = {"critical", "high", "medium", "low", "info"}

SPECIALIST_SPECS = [
    {
        "key": "security_ai",
        "label": "Security & AI Slop Specialist",
        "categories": ["security", "ai_slop"],
        "query": "authentication token secret credential password hash compare eval exec subprocess sql injection unsafe pickle random",
        "checklist": [
            "SQL or shell commands built with string concatenation or f-strings",
            "eval/exec on input, unsafe pickle.loads, weak hash/md5 or truncated hash comparison",
            "hardcoded secrets, disabled TLS verification, predictable random tokens",
            "authentication or authorization checks with inverted logic or missing checks",
            "type casts or suppressions that hide a real type mismatch causing wrong behavior",
        ],
        "lens": (
            "You are a senior application security engineer and AI-code reviewer. "
            "Look for exploitable security flaws, exposed secrets, unsafe deserialization, command or SQL injection, "
            "and concrete AI-generated code defects: invented packages or APIs, placeholder logic, stub functions, "
            "fake tests, unsafe type bypasses that hide bugs, and copy-paste scaffolding without real behavior."
        ),
    },
    {
        "key": "reliability",
        "label": "Reliability Specialist",
        "categories": ["reliability"],
        "query": "try except catch while for loop retry timeout null undefined await promise resource close connection return",
        "checklist": [
            "loops whose counter or exit condition is never updated on some path (infinite loop)",
            "off-by-one errors in slicing, range bounds, indexes, or comparisons (< vs <=)",
            "inverted or wrong boolean/arithmetic operators that give wrong results for normal inputs",
            "swallowed exceptions that return None or success where the caller expects a result",
            "unclosed files/sockets/connections, unawaited coroutines, missing null checks before attribute access",
        ],
        "lens": (
            "You are a reliability and backend correctness engineer. "
            "Look for swallowed exceptions, missing error propagation, unchecked null or undefined values, "
            "resource leaks (unclosed files, sockets, transactions), race conditions, broken async/await handling, "
            "off-by-one or boundary bugs, and error paths that return misleading success values."
        ),
    },
    {
        "key": "architecture",
        "label": "Architecture & Maintainability Specialist",
        "categories": ["architecture", "maintainability"],
        "query": "module import dependency service interface coupling layer cycle god function complexity duplicate copy",
        "checklist": [
            "large functions doing many unrelated jobs with deep branching and duplicated logic",
            "near-identical blocks or functions that can be factored without changing behavior",
            "tight coupling where a module reaches into another module's internal state",
            "dead code paths, unused parameters that indicate unfinished logic, or misleading function names",
            "layering violations (low-level storage importing API/UI handlers)",
        ],
        "lens": (
            "You are a software architect. "
            "Look for layering violations, hidden circular coupling, god modules with unrelated responsibilities, "
            "dead or redundant abstractions, duplicated business logic, leaky interfaces, and tight coupling that creates high change risk. "
            "Ignore cosmetic style and formatting issues."
        ),
    },
]

# Heuristic rules where an LLM rejection can remove a false positive.
# Keep this to low-signal/noisy rules; never auto-drop syntax/security-high findings.
REJECTABLE_RULE_PREFIXES = (
    "SLOP-PLACEHOLDER-FUNCTION",
    "SLOP-UNDECLARED-IMPORT",
    "SLOP-NARRATING-COMMENTS",
    "SLOP-BLANKET-TRY",
    "SLOP-AS-ANY",
    "SLOP-DOUBLE-ASSERTION",
    "SLOP-NO-ASSERT-TEST",
    "SLOP-TS-SUPPRESSION",
    "REL-CATCH-NULL",
    "REL-SWALLOWED-EXCEPTION",
    "REL-EMPTY-CATCH",
    "SEC-SECRET-GENERIC",
    "MAINT-LONG-FUNCTION",
)


def extract_json_object(text: str) -> dict | None:
    """Parse the first complete JSON object from an LLM reply."""
    if not text:
        return None
    cleaned = text.strip()
    # Strip markdown code fences when present.
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass

    start = cleaned.find("{")
    while start != -1:
        depth = 0
        in_str = False
        escape = False
        for idx in range(start, len(cleaned)):
            ch = cleaned[idx]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = cleaned[start : idx + 1]
                    try:
                        parsed = json.loads(candidate)
                        if isinstance(parsed, dict):
                            return parsed
                    except ValueError:
                        pass
                    break
        start = cleaned.find("{", start + 1)
    return None


def _clean_str(value: Any, max_len: int = 500) -> str:
    """Coerce a string safely and trim it to a bound."""
    if not isinstance(value, str):
        return ""
    s = " ".join(value.strip().split())
    if "as an ai" in s.lower():
        return ""
    return s[:max_len]


def _clamp_confidence(value: Any, lo: float = 0.35, hi: float = 0.78) -> float:
    """Convert LLM confidence to a bounded float."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.6
    if v > 1.0:
        v = v / 100.0
    return round(max(lo, min(hi, v)), 2)


class AuditStartEvent(StartEvent):
    """Start event carrying scan context for the workflow."""

    model_config = {"arbitrary_types_allowed": True}

    code_index: Any
    profile: Any
    bundle: Any
    llm: Any
    llm_info: dict
    deadline: float
    progress_cb: Any
    dependents: dict
    candidates_by_agent: dict[str, list[int]]


class SpecialistTask(Event):
    """Task event dispatched to one specialist persona."""

    model_config = {"arbitrary_types_allowed": True}

    spec: dict


class SpecialistDone(Event):
    """Result event returned by one specialist persona."""

    model_config = {"arbitrary_types_allowed": True}

    key: str
    label: str
    result: dict


class SynthesisEvent(Event):
    """Aggregation trigger after all specialist tasks complete."""

    results: list[SpecialistDone]


def _emit_progress(cb: Any, progress: int, stage: str, message: str) -> None:
    """Call progress callback safely."""
    if cb is None:
        return
    try:
        cb(progress=progress, stage=stage, message=message)
    except Exception:
        pass


async def _llm_json(llm: Any, prompt: str, timeout: float) -> dict | None:
    """Run one async LLM completion with timeout and JSON extraction."""
    try:
        coro = llm.acomplete(prompt)
        resp = await asyncio.wait_for(coro, timeout=max(5.0, timeout))
        text = str(resp.text if hasattr(resp, "text") else resp)
        return extract_json_object(text)
    except asyncio.TimeoutError:
        return None
    except Exception:
        return None


class AuditAgentWorkflow(Workflow):
    """LlamaIndex multi-specialist audit workflow."""

    @step
    async def dispatch_specialists(self, ev: AuditStartEvent, ctx: Context) -> SpecialistTask | None:
        """Fan out specialist tasks in parallel."""
        _emit_progress(ev.progress_cb, 64, "agents", "LlamaIndex specialists reviewing retrieved code.")
        for spec in SPECIALIST_SPECS:
            ctx.send_event(SpecialistTask(spec=spec))
        return None

    @step
    async def run_specialist(self, ev: SpecialistTask, ctx: Context) -> SpecialistDone:
        """Execute one specialist persona with retrieval, confirmation, and discovery."""
        spec = ev.spec
        shared = await ctx.store.get("shared_audit_context")
        code_index = shared["code_index"]
        bundle = shared["bundle"]
        llm = shared["llm"]
        llm_info = shared["llm_info"]
        deadline = shared["deadline"]
        progress_cb = shared["progress_cb"]

        result = {
            "confirmed": [],
            "rejected": [],
            "enriched": {},
            "new_findings": [],
            "notes": [],
            "calls": 0,
        }
        remaining = deadline - time.monotonic()
        if remaining < 12.0:
            result["notes"].append(f"{spec['label']}: skipped LLM review because the time budget was exhausted.")
            return SpecialistDone(key=spec["key"], label=spec["label"], result=result)

        # 1. Select candidate deterministic findings for this specialist to confirm.
        all_findings: list[RawFinding] = bundle.findings
        cand_indices = shared["candidates_by_agent"].get(spec["key"], [])[:10]

        candidate_lines: list[str] = []
        candidate_lookup: dict[str, int] = {}
        for pos, idx in enumerate(cand_indices, start=1):
            f = all_findings[idx]
            ref = f"C{pos}"
            candidate_lookup[ref] = idx
            snippet_lines = f.snippet.splitlines()[:3]
            snip = "\n".join(f"    {ln[:180]}" for ln in snippet_lines)
            candidate_lines.append(
                f"{ref} | {f.severity} | {f.rule_id} | {f.file_path}:{f.line_start}-{f.line_end} | {f.title}\n{snip}"
            )
        candidates_digest = "\n\n".join(candidate_lines) if candidate_lines else "None for your category."

        # 2. Retrieve relevant code through the LlamaIndex hybrid index.
        retrieved = code_index.retrieve(spec["query"], top_k=6)
        seen_ranges: list[tuple[str, int, int]] = []
        context_blocks: list[str] = []
        budget_chars = 0

        # Include windows from candidate findings first for relevant grounding.
        initial_windows: list[tuple[str, int, int]] = []
        for idx in cand_indices:
            f = all_findings[idx]
            initial_windows.append((f.file_path, max(1, f.line_start - 10), f.line_start + 18))

        # Also include a small set of core non-test source files for discovery (helps avoid "no issues" on good repos).
        core_windows: list[tuple[str, int, int]] = []
        core_files = [rel for _, rel in code_index.profile.source_files if not rel.lower().endswith(".d.ts")]
        from app.ingestion.profile import is_test_path as _is_test_path
        core_files = [rel for rel in core_files if not _is_test_path(rel)]
        core_files = sorted(core_files, key=lambda r: (0 if any(k in r.lower() for k in ("main", "app", "api", "cli", "server", "client", "core", "service")) else 1, r.count("/"), len(r)))
        for rel in core_files[:2]:
            if rel in code_index.file_set and not any(fp == rel for fp, _, _ in initial_windows):
                core_windows.append((rel, 1, 28))

        merged_windows = initial_windows + [(r[0], r[1], r[2]) for r in retrieved] + core_windows

        raw_cache: dict[str, list[str]] = {}
        for fp, ws, we in merged_windows:
            if fp not in code_index.file_set:
                continue
            overlap = False
            for i, (ofp, os_, oe) in enumerate(seen_ranges):
                if ofp == fp and ws <= oe + 4 and we >= os_ - 4:
                    seen_ranges[i] = (ofp, min(os_, ws), max(oe, we))
                    overlap = True
                    break
            if overlap:
                continue
            s, e, _ = code_index.read_window(fp, max(1, ws), we, pad=0)
            if s == 0:
                continue
            seen_ranges.append((fp, s, e))

        # Render merged windows.
        for fp, s, e in seen_ranges:
            if fp not in raw_cache:
                try:
                    raw_cache[fp] = (code_index.profile.root / fp).read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    raw_cache[fp] = []
            raw_lines = raw_cache[fp]
            if not raw_lines:
                continue
            e = min(e, s + 33, len(raw_lines))
            numbered = "\n".join(f"L{ln}: {raw_lines[ln - 1][:160]}" for ln in range(s, e + 1))
            block = f"=== FILE: {fp} | LINES {s}-{e} ===\n{numbered}"
            if budget_chars + len(block) > 12000 and context_blocks:
                continue
            context_blocks.append(block)
            budget_chars += len(block)
            if len(context_blocks) >= 8:
                break

        code_context = "\n\n".join(context_blocks) if context_blocks else "No code retrieved."

        # 3. Call A: validate candidate findings.
        if cand_indices and remaining > 10.0:
            prompt_a = (
                f"{spec['lens']}\n\n"
                "Task 1: Review candidate static-analysis findings from this repository. "
                "For each candidate, decide confirm (real defect worth reporting) or reject (false positive / harmless / intentional pattern). "
                "Use only the code context shown.\n\n"
                "CANDIDATES:\n" + candidates_digest + "\n\n"
                "CODE CONTEXT (file paths and L{n} line labels are authoritative):\n" + code_context[:7200] + "\n\n"
                "Return ONLY valid JSON (no markdown):\n"
                '{"reviews":[{"id":"C1","verdict":"confirm|reject","reason":"<=12 words","impact":"","remediation":""}]}\n'
                "Rules: include every candidate ID once. Keep reason short. "
                "Only include impact/remediation for confirmed findings where you can be specific (<=20 words each)."
            )
            timeout_a = min(55.0, max(12.0, deadline - time.monotonic() - 8.0))
            res_a = await _llm_json(llm, prompt_a, timeout_a)
            result["calls"] += 1
            remaining = deadline - time.monotonic()
            if res_a and isinstance(res_a.get("reviews"), list):
                for item in res_a["reviews"]:
                    if not isinstance(item, dict):
                        continue
                    ref = str(item.get("id", "")).strip().upper()
                    if not ref or ref not in candidate_lookup:
                        continue
                    idx = candidate_lookup[ref]
                    verdict = str(item.get("verdict", "")).lower().strip()
                    reason = _clean_str(item.get("reason", ""), 160)
                    if verdict.startswith("confirm"):
                        result["confirmed"].append(idx)
                        impact = _clean_str(item.get("impact", ""), 260)
                        fix = _clean_str(item.get("remediation", ""), 260)
                        if (impact and len(impact) > 20) or (fix and len(fix) > 20):
                            result["enriched"][idx] = {
                                "impact": impact if len(impact) > 20 else "",
                                "remediation": fix if len(fix) > 20 else "",
                            }
                    elif verdict.startswith("reject") and reason:
                        result["rejected"].append({"index": idx, "reason": reason})
            else:
                result["notes"].append(f"{spec['label']}: candidate validation response timed out or was not valid JSON.")

        # 4. Call B: discover new evidence-backed issues in retrieved code (opt-in for larger models).
        remaining = deadline - time.monotonic()
        if settings.llm_discovery_enabled and context_blocks and remaining > 12.0:
            short_lens = spec["lens"].split("Look for")[-1].strip() if "Look for" in spec["lens"] else spec["lens"]
            examples_map = {
                "security_ai": "comparing only a few characters of a password hash, SQL or shell string concatenation, eval on input, pickle.loads on untrusted data, hardcoded passwords or keys, inverted auth checks (like returning False for admin)",
                "reliability": "wrong operators (+ instead of -), infinite loops where a counter never increments, off-by-one slices (like items[:n+1]), inverted boolean conditions, missing None checks before dereferencing, unclosed resources",
                "architecture": "duplicated blocks that can diverge, very long functions with unrelated responsibilities, circular imports, low-level modules importing API/UI layers, functions whose body ignores their main parameter",
            }
            examples = examples_map.get(spec["key"], short_lens[:220])
            prompt_b = (
                f"Review the following code for {spec['label']} defects. For each function, mentally run it with sample inputs.\n"
                f"Check for: {examples}.\n"
                "Use exact file_path values from the === FILE: <path> === headers and line_start numbers from the L<n> labels. "
                "Only report clear functional bugs you can explain with a concrete failing input or trigger condition. "
                "Never claim an import, assignment, or function call exists unless its exact line is visible below. "
                "Do not report style, naming, formatting, or missing-comment issues.\n\n"
                + code_context[:8500]
                + "\n\nReport each real bug you find (up to 3, most severe first) as JSON: "
                '{"findings":[{"file_path":"example.py","line_start":6,"category":"'
                + spec["categories"][0]
                + '","severity":"medium","title":"short specific bug name","description":"one sentence explaining what goes wrong and which input triggers it"}]}'
            )
            timeout_b = min(45.0, max(10.0, deadline - time.monotonic()))
            res_b = await _llm_json(llm, prompt_b, timeout_b)
            result["calls"] += 1
            if res_b and isinstance(res_b.get("findings"), list):
                cap_b = max(1, min(8, settings.llm_findings_per_specialist_cap))
                for item in res_b["findings"][:cap_b]:
                    if not isinstance(item, dict):
                        continue
                    grounded = self._ground_new_finding(item, code_index, raw_cache, llm_info.get("model", "llm"))
                    if grounded is not None:
                        # Attach specialist label for later dedupe/traceability.
                        grounded["specialist"] = spec["key"]
                        result["new_findings"].append(grounded)
            else:
                result["notes"].append(f"{spec['label']}: discovery response timed out or was not valid JSON.")

        _emit_progress(
            progress_cb,
            68,
            "agents",
            f"{spec['label']} finished ({len(result['confirmed'])} confirmed, {len(result['new_findings'])} proposed).",
        )
        return SpecialistDone(key=spec["key"], label=spec["label"], result=result)

    @staticmethod
    def _ground_new_finding(item: dict, code_index: Any, raw_cache: dict[str, list[str]], model_name: str) -> dict | None:
        """Validate and ground one LLM finding against actual repository files."""
        raw_fp = str(item.get("file_path", "") or item.get("file", "")).strip()
        rel = code_index.resolve_file_path(raw_fp)
        if not rel:
            return None
        try:
            line_start = int(item.get("line_start", item.get("line", 1)))
        except (TypeError, ValueError):
            return None

        if rel not in raw_cache:
            try:
                raw_cache[rel] = (code_index.profile.root / rel).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                raw_cache[rel] = []
        lines = raw_cache[rel]
        if not lines or line_start < 1 or line_start > len(lines):
            return None

        # Snap blank/comment anchor lines to the nearest code line within 4 lines so evidence is concrete.
        def _is_code_line(txt: str) -> bool:
            t = txt.strip()
            return bool(t) and not t.startswith(("#", "//", "*", "/*"))

        if not _is_code_line(lines[line_start - 1]):
            for delta in range(1, 5):
                snapped = next(
                    (cand for cand in (line_start - delta, line_start + delta) if 1 <= cand <= len(lines) and _is_code_line(lines[cand - 1])),
                    None,
                )
                if snapped is not None:
                    line_start = snapped
                    break

        try:
            line_end = int(item.get("line_end", line_start))
        except (TypeError, ValueError):
            line_end = line_start
        line_end = max(line_start, min(len(lines), line_end, line_start + 12))

        title = _clean_str(item.get("title", ""), 130)
        if len(title) < 12:
            return None
        low_title = title.lower()
        if any(bad in low_title for bad in ("potential issue", "code smell", "improvement needed", "lorem")):
            return None

        category = str(item.get("category", "reliability")).strip().lower()
        if category not in VALID_CATEGORIES:
            category = "reliability"
        severity = str(item.get("severity", "medium")).strip().lower()
        if severity not in VALID_SEVERITIES:
            severity = "medium"
        if severity == "info":
            severity = "low"

        description = _clean_str(item.get("description", ""), 400)
        if len(description) < 20:
            description = f"{title} at {rel}:{line_start}. Review the surrounding code path to confirm impact."
        impact = _clean_str(item.get("impact", ""), 320)
        remediation = _clean_str(item.get("remediation", ""), 320)
        boilerplate = {"production impact", "impact", "real consequence", "what breaks in production", "specific fix", "concrete fix", "remediation", "fix"}
        if impact.lower() in boilerplate or len(impact) < 15:
            impact = "This defect can cause incorrect behavior or maintenance failures in affected flows."
        if remediation.lower() in boilerplate or len(remediation) < 15:
            remediation = "Review this line and apply a targeted fix with a regression test."

        snippet = "\n".join(ln.rstrip()[:200] for ln in lines[line_start - 1 : line_end])[:800]
        return {
            "rule_id": f"LLM-{category.upper()[:4]}-{re.sub(r'[^A-Z0-9]+', '-', title.upper())[:24]}",
            "category": category,
            "severity": severity,
            "confidence": _clamp_confidence(item.get("confidence", 0.6)),
            "title": title,
            "description": description,
            "impact": impact,
            "remediation": remediation,
            "file_path": rel,
            "line_start": line_start,
            "line_end": line_end,
            "snippet": snippet,
            "model": model_name,
        }

    @step
    async def synthesize(self, ev: SpecialistDone, ctx: Context) -> StopEvent | None:
        """Collect specialist results, merge findings, and synthesize executive summary."""
        gathered = ctx.collect_events(ev, [SpecialistDone, SpecialistDone, SpecialistDone])
        if gathered is None:
            return None

        shared = await ctx.store.get("shared_audit_context")
        bundle = shared["bundle"]
        profile = shared["profile"]
        code_index = shared["code_index"]
        llm = shared["llm"]
        llm_info = shared["llm_info"]
        deadline = shared["deadline"]
        dependents = shared["dependents"]
        progress_cb = shared["progress_cb"]
        scores_snapshot = shared.get("scores_snapshot", {})

        _emit_progress(progress_cb, 80, "synthesis", "Validating and merging agent findings into report.")

        results = [g.result for g in gathered]
        all_findings: list[RawFinding] = list(bundle.findings)

        confirmed_set: set[int] = set()
        rejected_map: dict[int, list[str]] = defaultdict(list)
        enriched_map: dict[int, dict[str, str]] = {}
        raw_new: list[dict] = []
        agent_notes: list[str] = []
        total_calls = 0

        for res in results:
            confirmed_set.update(res.get("confirmed", []))
            for rej in res.get("rejected", []):
                rejected_map[rej["index"]].append(rej["reason"])
            for k, v in res.get("enriched", {}).items():
                key = int(k)
                merged = enriched_map.setdefault(key, {"impact": "", "remediation": ""})
                if v.get("impact") and not merged["impact"]:
                    merged["impact"] = v["impact"]
                if v.get("remediation") and not merged["remediation"]:
                    merged["remediation"] = v["remediation"]
            raw_new.extend(res.get("new_findings", []))
            agent_notes.extend(res.get("notes", []))
            total_calls += int(res.get("calls", 0))

        merged_findings: list[RawFinding] = []
        confirmed_count = 0
        rejected_count = 0
        rejectable_prefixes = tuple(REJECTABLE_RULE_PREFIXES)

        for idx, f in enumerate(all_findings):
            if idx in rejected_map and (
                f.rule_id.startswith(rejectable_prefixes)
                and f.severity in ("low", "medium")
                and len(" ".join(rejected_map[idx])) >= 20
            ):
                # Drop clear heuristic false positives confirmed by specialist review.
                rejected_count += 1
                continue
            if idx in confirmed_set:
                f.source = "llm_confirmed"
                f.confidence = round(min(0.99, f.confidence + 0.05), 3)
                enriched = enriched_map.get(idx)
                if enriched:
                    if enriched.get("impact"):
                        f.impact = enriched["impact"]
                    if enriched.get("remediation"):
                        f.remediation = enriched["remediation"]
                confirmed_count += 1
            elif idx in rejected_map:
                # Do not drop high-severity issues, but slightly reduce confidence.
                f.confidence = round(max(0.4, f.confidence - 0.12), 3)
                f.description = f"{f.description} Specialist note: {rejected_map[idx][0][:140]}"
            merged_findings.append(f)

        # Merge LLM-only findings and de-duplicate against existing evidence.
        new_added: list[RawFinding] = []
        for item in raw_new:
            rel = item["file_path"]
            ls = item["line_start"]
            # Check overlap with already accepted findings on the same file.
            duplicate = False
            title_tokens = set(re.findall(r"[a-z]{4,}", item["title"].lower()))
            for existing in merged_findings:
                if existing.file_path != rel:
                    continue
                line_close = abs(existing.line_start - ls) <= 4 or (existing.line_start <= ls <= existing.line_end)
                if not line_close:
                    continue
                ex_tokens = set(re.findall(r"[a-z]{4,}", existing.title.lower()))
                overlap = len(title_tokens & ex_tokens) / max(1, min(len(title_tokens), len(ex_tokens)))
                # Merge into llm_confirmed only when it is plausibly the same defect: shared title
                # terms or the same category within one line. Distinct issues on nearby lines stay separate.
                if overlap >= 0.4 or (existing.category == item["category"] and abs(existing.line_start - ls) <= 1):
                    if existing.source != "llm_confirmed":
                        existing.source = "llm_confirmed"
                        existing.confidence = round(min(0.99, existing.confidence + 0.05), 3)
                        confirmed_count += 1
                    duplicate = True
                    break
            if duplicate:
                continue

            title_tokens = set(re.findall(r"[a-z]{4,}", item["title"].lower()))
            for existing in new_added:
                if existing.file_path == rel and abs(existing.line_start - ls) <= 8:
                    ex_tokens = set(re.findall(r"[a-z]{4,}", existing.title.lower()))
                    overlap = len(title_tokens & ex_tokens) / max(1, min(len(title_tokens), len(ex_tokens)))
                    if overlap >= 0.5:
                        duplicate = True
                        break
            if duplicate:
                continue

            blast = min(len(profile.source_files), len(dependents.get(rel, set())) or 1)
            rf = RawFinding(
                rule_id=item["rule_id"],
                category=item["category"],
                severity=item["severity"],
                confidence=item["confidence"],
                title=item["title"],
                description=item["description"],
                impact=item["impact"],
                remediation=item["remediation"],
                file_path=rel,
                line_start=ls,
                line_end=item["line_end"],
                snippet=item["snippet"],
                source="llm_only",
                blast_radius=blast,
                slop_signal=False,
                owner=profile.file_owner.get(rel, "unowned"),
            )
            new_added.append(rf)
            merged_findings.append(rf)

        # Cap LLM-only findings at 45 and prioritize high/medium severity.
        llm_only_items = [f for f in merged_findings if f.source == "llm_only"]
        sev_ord = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
        llm_only_items.sort(key=lambda f: (sev_ord.get(f.severity, 4), -f.confidence))
        keep_llm_ids = {id(f) for f in llm_only_items[:45]}
        merged_findings = [f for f in merged_findings if f.source != "llm_only" or id(f) in keep_llm_ids]

        bundle.findings = merged_findings
        from app.scoring.builder import compute_scores as _compute_scores

        final_scores = _compute_scores(profile, bundle)
        scores_snapshot = {
            "health": final_scores.health,
            "slop": final_scores.slop,
            "technical_debt_hours": final_scores.technical_debt_hours,
        }

        # Re-sort file findings and return context for report builder.
        llm_stats = {
            "llm_calls": total_calls,
            "confirmed_count": confirmed_count,
            "rejected_count": rejected_count,
            "new_llm_count": sum(1 for f in merged_findings if f.source == "llm_only"),
            "llm_enriched": True,
            "model": llm_info.get("model"),
            "provider": llm_info.get("provider"),
        }

        # 5. Executive summary synthesis via LLM with grounded inputs.
        _emit_progress(progress_cb, 88, "summary", "Synthesizing executive report summary.")
        summary_data = await self._write_summary(llm, llm_info, profile, bundle, scores_snapshot, llm_stats, deadline, merged_findings)
        return StopEvent(
            result={
                "findings": merged_findings,
                "llm_stats": llm_stats,
                "agent_notes": agent_notes,
                "summary": summary_data,
                "agents_run": [s["label"] for s in SPECIALIST_SPECS],
            }
        )

    @staticmethod
    async def _write_summary(llm: Any, llm_info: dict, profile: Any, bundle: Any, scores_snapshot: dict, llm_stats: dict, deadline: float, findings: list[RawFinding]) -> dict | None:
        """Ask LLM for a concise executive summary grounded in verified findings."""
        remaining = deadline - time.monotonic()
        if remaining < 12.0:
            return None

        sev_counts: dict[str, int] = defaultdict(int)
        cat_counts: dict[str, int] = defaultdict(int)
        for f in findings:
            sev_counts[f.severity] += 1
            cat_counts[f.category] += 1

        sev_ord = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
        top = sorted(findings, key=lambda f: (sev_ord.get(f.severity, 4), -f.confidence))[:14]
        top_lines = "\n".join(
            f"- [{f.severity}] ({f.category}) {f.title} at {f.file_path}:{f.line_start}" for f in top
        )
        langs = ", ".join(f"{k}: {v} files" for k, v in sorted(profile.languages.items())) or "none"
        frameworks = ", ".join(profile.frameworks[:10]) or "not identified"

        prompt = (
            "You are writing the executive summary of a software repository audit report. "
            "Use ONLY the facts and findings provided below. Be specific, concise, and practical. "
            "Do not invent vulnerabilities that are not listed. "
            "If AI code risk is below 25/100, do not list AI risk in key_risks. "
            "In that case, mention AI code risk only briefly as low or negligible. "
            "Quote the exact Health score and AI code risk numbers from REPOSITORY FACTS.\n\n"
            f"REPOSITORY FACTS:\n"
            f"- Files scanned: {profile.files_scanned}, lines of code: {profile.code_lines}, languages: {langs}\n"
            f"- Frameworks: {frameworks}\n"
            f"- Health score: {scores_snapshot.get('health')}/100, AI code risk: {scores_snapshot.get('slop')}/100\n"
            f"- Duplication: {bundle.duplication_pct}%, static test reference coverage: {profile.coverage_pct}%\n"
            f"- Findings by severity: {dict(sev_counts)}, by category: {dict(cat_counts)}\n\n"
            f"TOP VERIFIED FINDINGS:\n{top_lines or 'No significant findings detected.'}\n\n"
            "Return ONLY valid JSON with this exact shape:\n"
            '{"executive_summary": "3-4 sentence executive summary naming the main risks and overall code health", '
            '"key_risks": ["risk 1", "risk 2", "risk 3"], '
            '"fix_first": ["first concrete action", "second concrete action", "third concrete action"]}'
        )
        timeout = min(40.0, max(10.0, remaining))
        data = await _llm_json(llm, prompt, timeout)
        if not data:
            return None
        exec_sum = _clean_str(data.get("executive_summary", ""), 1100)
        if len(exec_sum) < 60:
            return None
        slop_val = scores_snapshot.get("slop") or 0
        health_val = scores_snapshot.get("health") or 0
        is_low_slop = isinstance(slop_val, (int, float)) and slop_val < 25
        if is_low_slop and re.search(r"\b(ai|slop)\b", exec_sum, re.I):
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", exec_sum) if s.strip()]
            kept = [s for s in sents if not re.search(r"\b(ai|slop)\b", s, re.I)]
            kept.append(f"Overall health is {health_val}/100, and AI code risk is low at {slop_val}/100.")
            exec_sum = " ".join(kept)
        if len(exec_sum) < 60:
            return None
        key_risks = [_clean_str(r, 220) for r in (data.get("key_risks") or []) if isinstance(r, str) and _clean_str(r, 220)]
        if is_low_slop:
            key_risks = [r for r in key_risks if not re.search(r"\b(ai|slop)\b", r, re.I)]
        if len(key_risks) < 3:
            cat_labels = {
                "maintainability": "Long functions and duplicated code",
                "security": "Security weaknesses",
                "reliability": "Error-handling and bug risks",
                "architecture": "Dependency and coupling risks",
                "hygiene": "Code hygiene backlog",
            }
            present = {f.category for f in findings if f.category != "ai_slop"}
            for cat_key, label in cat_labels.items():
                if len(key_risks) >= 3:
                    break
                if cat_key in present and not any(label.split(" and ")[0].lower() in k.lower() or k.lower() in label.lower() for k in key_risks):
                    key_risks.append(label)
        fix_first = [_clean_str(r, 240) for r in (data.get("fix_first") or []) if isinstance(r, str) and _clean_str(r, 240)]
        return {
            "executive_summary": exec_sum,
            "key_risks": key_risks[:4],
            "fix_first": fix_first[:5],
            "by_llm": True,
            "model": llm_info.get("model"),
        }


async def run_agentic_review(
    profile: Any,
    bundle: Any,
    llm: Any,
    llm_info: dict,
    scores_snapshot: dict,
    progress_cb: Any = None,
) -> dict[str, Any]:
    """Run the LlamaIndex agentic workflow and return updated findings and summary."""
    from app.analyzers.architecture import build_reverse_dependents

    files = [rel for _, rel in profile.source_files]
    dependents = build_reverse_dependents(files, bundle.import_edges)

    raw_files: dict[str, list[str]] = {}
    for full_path, rel in profile.source_files:
        try:
            raw_files[rel] = full_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            raw_files[rel] = []

    # Pre-select deterministic candidates per specialist for fast prompt construction.
    sev_ord = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    candidates_by_agent: dict[str, list[int]] = {}
    for spec in SPECIALIST_SPECS:
        pool = [
            (idx, f)
            for idx, f in enumerate(bundle.findings)
            if f.category in spec["categories"]
        ]
        # Prefer findings with lower baseline certainty or high signal for validation.
        pool.sort(
            key=lambda pair: (
                0 if pair[1].rule_id.startswith(("SLOP", "REL-", "MAINT-", "SEC-S")) else 1,
                0 if pair[1].severity in ("critical", "high", "medium") else 1,
                sev_ord.get(pair[1].severity, 4),
                -pair[1].confidence,
            )
        )
        candidates_by_agent[spec["key"]] = [idx for idx, _ in pool[:12]]

    # Build LlamaIndex retrieval index (runs quickly offline).
    _emit_progress(progress_cb, 60, "indexing", "Building LlamaIndex vector and keyword code index.")
    code_index = _build_code_index(profile, bundle, llm)

    deadline = time.monotonic() + settings.llm_budget_seconds
    workflow = AuditAgentWorkflow(timeout=settings.llm_budget_seconds + 60, verbose=False)
    ctx = Context(workflow)
    await ctx.store.set("shared_audit_context", {
        "code_index": code_index,
        "profile": profile,
        "bundle": bundle,
        "llm": llm,
        "llm_info": llm_info,
        "deadline": deadline,
        "progress_cb": progress_cb,
        "dependents": dependents,
        "candidates_by_agent": candidates_by_agent,
        "raw_files": raw_files,
        "scores_snapshot": scores_snapshot,
    })

    start_ev = AuditStartEvent(
        code_index=code_index,
        profile=profile,
        bundle=bundle,
        llm=llm,
        llm_info=llm_info,
        deadline=deadline,
        progress_cb=progress_cb,
        dependents=dependents,
        candidates_by_agent=candidates_by_agent,
    )
    handler = workflow.run(start_event=start_ev, ctx=ctx)
    result = await asyncio.wait_for(handler, timeout=settings.llm_budget_seconds + 45)
    result["indexed_nodes"] = len(code_index.nodes)
    result["indexed_files"] = code_index.indexed_file_count
    return result


def _build_code_index(profile: Any, bundle: Any, llm: Any) -> Any:
    """Instantiate RepoCodeIndex with fallback if keyword index build fails."""
    from app.agents.retrieval import RepoCodeIndex

    try:
        return RepoCodeIndex(profile, bundle, llm=llm)
    except Exception:
        # Retry with MockLLM if any Settings.llm issue occurred.
        from llama_index.core.llms import MockLLM
        from llama_index.core import Settings
        Settings.llm = MockLLM()
        return RepoCodeIndex(profile, bundle, llm=None)
