# Vetra — Requirements Document

## 1. Overview

Documentation note: This document uses ASD-STE100 Simplified Technical English.

**Product name (working):** Vetra  
**Version:** v0.1 (prototype)  
**Date:** 2026-12-29  
**Status:** Draft

### 1.1 Problem
Modern codebases accumulate two classes of problems:
1. **Traditional software health issues** — security vulnerabilities, bugs, complexity, duplication, architectural decay, dependency risk, poor test hygiene, and technical debt (the kind of issues surfaced by tools like CAST).
2. **AI-generated code "slop"** — patterns common in LLM-written code: hallucinated imports/APIs, swallowed exceptions, placeholder/stub logic, redundant comments, unsafe type casts (`any`/double assertions), fake/trivial tests, copy-paste duplication, over-defensive boilerplate, and inconsistent naming/structure.

Teams lack a single, evidence-based view that detects both, explains impact, and prioritizes fixes.

### 1.2 Goal
Build a web-app/dashboard that performs a **deep check of a single code repository** and produces a **structured, actionable audit report**. The system uses an **agentic architecture (LlamaIndex)** to ingest the repository and run specialized agents that research the codebase **with the end report schema in mind**, combining deterministic static analysis with LLM reasoning (hybrid).

### 1.3 Non-goals (v1 prototype)
- Portfolio management across many repos (single-repo deep scan only).
- Auto-fixing code or opening PRs automatically.
- Real-time IDE plugin.
- Full CAST-parity (ISO scoring certification, proprietary benchmark datasets).
- Support for languages beyond Python and JavaScript/TypeScript (design should be extensible).

---

## 2. Users & Use Cases

### 2.1 Primary users
- **Tech lead / engineering manager** — wants a health report and prioritized remediation plan.
- **Senior developer / reviewer** — wants evidence (file:line) and concrete fix guidance, especially for AI-generated PRs.
- **Founder / CTO (small team)** — wants a quick “how bad is it?” assessment before a release or acquisition.

### 2.2 Core use cases
1. **Scan a repo** by connecting GitHub/GitLab or uploading a zipped repository.
2. **Run a deep audit** covering security, reliability, maintainability, architecture, AI-slop, and repo hygiene.
3. **View a dashboard** summarizing health scores, top risks, and hotspots.
4. **Read a detailed report** with evidence, severity, impact, and remediation for each finding.
5. **Export the report** (HTML/PDF/JSON) for sharing and CI records.
6. **Re-scan** and compare against a previous run (basic trend; stretch).

---

## 3. Scope

### 3.1 In scope (v1)
| Area | In scope |
|---|---|
| Languages | Python, JavaScript, TypeScript (including JSX/TSX) |
| Input sources | GitHub repo URL, GitLab repo URL, ZIP upload |
| Analysis mode | Hybrid: deterministic rules/static tools + LLM agent reasoning |
| Depth | Single repository, deep (file + symbol + dependency + git history) |
| Output | Web dashboard + downloadable report (HTML + JSON) |
| Architecture | Agentic, built on LlamaIndex for ingestion/indexing and agent orchestration |

### 3.2 Out of scope (v1)
- Languages other than Python/JS/TS.
- Org-wide portfolio dashboards.
- Automatic code modification.
- On-prem enterprise SSO/RBAC (basic single-user/local auth is enough for prototype).
- Guaranteed detection of “AI-generated” provenance (we detect *slop patterns*, not authorship).

---

## 4. Functional Requirements

### 4.1 Repository Ingestion
- **FR-ING-1:** User can start a scan by providing (a) a GitHub repository URL, (b) a GitLab repository URL, or (c) a ZIP file upload.
- **FR-ING-2:** System clones/fetches or extracts the source into an isolated workspace per scan.
- **FR-ING-3:** System respects ignore rules (`.gitignore`, common vendor/build dirs: `node_modules`, `venv`, `dist`, `build`, `.git` objects) and enforces size/file-count limits (configurable).
- **FR-ING-4:** System detects languages, frameworks, and project layout (monorepo/packages, entry points).
- **FR-ING-5:** System captures repo metadata: default branch, commit SHA, file count, LOC by language, scan timestamp.
- **FR-ING-6:** Private repos supported via user-supplied token (PAT) for GitHub/GitLab; token is used only for the scan and not logged.
- **FR-ING-7:** ZIP ingestion validates archive safety (path traversal/zip-slip protection, max uncompressed size).

### 4.2 Indexing & Code Understanding (LlamaIndex)
- **FR-IDX-1:** Repository is ingested into a LlamaIndex-backed index for agent retrieval.
- **FR-IDX-2:** Parsing is structure-aware: files are split into meaningful nodes (module/file, function/class/method) using code-aware splitting (e.g., tree-sitter/CodeSplitter) with metadata (path, language, symbol name, line range).
- **FR-IDX-3:** Index supports both semantic retrieval (embeddings) and exact/keyword lookup (symbol/name/path) to ground agent claims in real code.
- **FR-IDX-4:** A repository summary (tree, key modules, entry points, dependencies) is produced and available to all agents.
- **FR-IDX-5:** Indexing is incremental-friendly in design (v1 may reindex per scan).

### 4.3 Deterministic Analysis (Tools)
The system runs deterministic analyzers to produce evidence. Agents consume, dedupe, and interpret these results.

- **FR-DET-1: Security**
  - Secrets/hardcoded credentials patterns.
  - Dangerous APIs (`eval/exec`, unsafe deserialization, SQL string concat, command injection sinks, path traversal).
  - Dependency vulnerability signals (manifest/lockfile inspection; optional OSV/advisory lookup).
- **FR-DET-2: Reliability & Bug Patterns**
  - Swallowed exceptions / bare `except` / empty `catch`.
  - Unused imports/variables (where detectable), unreachable/dead code candidates.
  - Error-handling gaps in async flows (JS/TS) and risky defaults (mutable defaults in Python).
- **FR-DET-3: Maintainability & Complexity**
  - Cyclomatic/cognitive complexity per function; large functions/files.
  - Duplication (copy-paste blocks).
  - Comment/code ratio anomalies and redundant/obvious comments.
- **FR-DET-4: Architecture & Structure**
  - Import/dependency graph; circular dependencies.
  - Layering/modularity smells (god modules, high fan-in/fan-out hotspots).
  - Git hotspots: `churn * complexity` (when git history available).
- **FR-DET-5: AI-Slop Detection (rule-based)**
  - Hallucinated/non-resolvable imports or API usage (best-effort).
  - Placeholder/stub code (`TODO`, `pass`-only stubs, `return None`/dummy values), “for now”/hedging comments.
  - Overuse of `any` / double-casts / type-suppression.
  - Fake/tautological tests (asserts mock, no meaningful assertion, snapshot-only triviality) — best-effort heuristics.
  - Repetitive boilerplate / near-duplicate blocks.
- **FR-DET-6: Repo Hygiene**
  - Missing tests/CI/config, outdated or unpinned critical deps (surface-level), large generated files committed, missing lint/format config.
- **FR-DET-7:** Each deterministic finding includes: `id`, `category`, `severity`, `confidence`, `file`, `line_start/end`, `snippet`, `rule`, `message`, `remediation`.
- **FR-DET-8:** Tooling integrates via adapters (e.g., `ruff`/`bandit`/`semgrep`/`eslint`/custom tree-sitter rules) normalized into a common schema.

### 4.4 Agentic Audit (LLM, report-driven)
- **FR-AG-1:** The audit is executed by specialized agents orchestrated through LlamaIndex. Agents share a common workspace (repo index + deterministic findings + metadata).
- **FR-AG-2:** Agents are **report-driven**: they receive the target report schema and must produce evidence-backed sections/findings that fill it (not free-form chat).
- **FR-AG-3:** Minimum agent roles (v1):
  - **Orchestrator/Planner Agent** — builds the scan plan based on repo profile; dispatches work; ensures report completeness.
  - **Security Agent** — reviews security/SAST findings, validates true/false positives, adds context and exploitability/impact.
  - **Reliability & AI-Slop Agent** — reviews slop/bug patterns, detects semantic slop (nonsensical logic, hallucinated usage) by inspecting referenced code.
  - **Architecture & Maintainability Agent** — interprets complexity/duplication/graph/hotspots; identifies structural debt and refactor priorities.
  - **Report Agent (Synthesizer)** — dedupes/merges findings, scores, ranks, and writes the final report narrative and remediation plan.
- **FR-AG-4:** Every agent claim must cite evidence (file path + line range + snippet or tool finding ID). Claims without evidence are marked “unverified” or discarded.
- **FR-AG-5:** Agents may call tools: repo search/retrieval, read file/symbol, run a deterministic check, query dependency manifest, fetch OSV advisory (optional).
- **FR-AG-6:** Hybrid confidence: findings are labeled `deterministic`, `llm-confirmed`, or `llm-only` with a confidence score.
- **FR-AG-7:** The agent run produces a trace (steps/tool calls) stored for debugging/transparency (internal; optionally visible in UI).

### 4.5 Scoring & Prioritization
- **FR-SCR-1:** Produce an overall **Health Score (0–100, higher = better)** and a **Slop Score (0–100, higher = more slop / worse)**.
- **FR-SCR-2:** Category subscores: Security, Reliability, Maintainability, Architecture, AI-Slop, Hygiene.
- **FR-SCR-3:** Severity levels: `critical`, `high`, `medium`, `low`, `info`.
- **FR-SCR-4:** Prioritization ranks findings by `severity × confidence × reach/impact × hotspot(churn*complexity)` to produce a “Fix first” list.
- **FR-SCR-5:** Scoring is deterministic and transparent (formula/weights versioned in the report).

### 4.6 Report (the primary deliverable)
- **FR-REP-1:** The scan outputs a structured report with the following sections:
  1. **Executive Summary** — overall scores, key risks, repo profile.
  2. **Repo Profile** — languages, LOC, files, frameworks, commit, scan time.
  3. **Scorecard** — category scores and finding counts by severity.
  4. **Top Priorities (Fix First)** — ranked list with rationale.
  5. **Findings** — detailed, filterable by category/severity/file; each with evidence, impact, and fix.
  6. **Architecture & Hotspots** — dependency/cycle summary, complexity hotspots, churn hotspots.
  7. **AI-Slop Assessment** — slop patterns found, examples, prevalence.
  8. **Remediation Plan** — quick wins / short-term / long-term actions.
  9. **Methodology & Coverage** — tools run, agents used, what was/wasn’t analyzed, limitations.
- **FR-REP-2:** Report is viewable in the web dashboard.
- **FR-REP-3:** Report is exportable as **HTML** and **JSON** (machine-readable). PDF is a stretch goal.
- **FR-REP-4:** JSON report follows a versioned schema (`report_schema_version`).

### 4.7 Dashboard (Web App)
- **FR-UI-1:** New-scan form: GitHub URL / GitLab URL / ZIP upload (+ optional token).
- **FR-UI-2:** Scan progress view: current stage (ingest → index → deterministic analysis → agent analysis → report) with live status/log.
- **FR-UI-3:** Dashboard overview: scores, category breakdown, severity distribution, top priorities.
- **FR-UI-4:** Findings explorer: filter/search by category, severity, file, confidence, source (deterministic/llm).
- **FR-UI-5:** Finding detail: evidence snippet, explanation, impact, remediation, related findings.
- **FR-UI-6:** Hotspot/architecture view: table/visual of hotspots and cycles (graph visualization is a stretch goal).
- **FR-UI-7:** Export buttons (HTML/JSON).
- **FR-UI-8:** Scan history list for the local instance.

### 4.8 Persistence & Jobs
- **FR-JOB-1:** Scans run as background jobs (ingest+analysis can take minutes).
- **FR-JOB-2:** Scan state persisted: `queued | running | completed | failed | canceled`.
- **FR-JOB-3:** Artifacts stored per scan: cloned source (temp), index, tool outputs, agent trace, final report JSON/HTML.
- **FR-JOB-4:** User can cancel a running scan.

---

## 5. Non-Functional Requirements

- **NFR-1 (Isolation):** Each scan runs in an isolated workspace; untrusted repo code is NEVER executed, only read/analyzed.
- **NFR-2 (Security):** Tokens/secrets are not logged; uploaded zips are validated (zip-slip, size bomb). No outbound data except configured LLM/provider and optional advisory lookups.
- **NFR-3 (Privacy):** Code is sent to the LLM only in minimal, relevant snippets; report states what was sent. Support local/self-hosted LLM endpoint configuration.
- **NFR-4 (Performance):** Prototype target: handle repos up to ~50k LOC within ~10 minutes on a developer machine (best-effort; depends on LLM). Deterministic pass completes within 2 minutes for 50k LOC.
- **NFR-5 (Reliability):** A failing analyzer/agent does not fail the whole scan; partial results are reported with coverage notes.
- **NFR-6 (Determinism):** Deterministic findings are reproducible given same commit; LLM findings are labeled non-deterministic and carry confidence.
- **NFR-7 (Extensibility):** New languages/rules/agents can be added via adapters/plugins without changing the report schema.
- **NFR-8 (Observability):** Structured logs per scan; agent/tool trace stored.
- **NFR-9 (Maintainability):** Clear module boundaries: ingestion, indexing, analyzers, agents, scoring, report, web.

---

## 6. System Constraints & Assumptions

- **C-1:** Prototype runs locally (developer machine) or a single server; no multi-tenant SaaS requirements.
- **C-2:** LLM access is available via a configurable provider (OpenAI-compatible / local Ollama / other) through LlamaIndex LLM abstractions.
- **C-3:** GitHub/GitLab access for public repos works without token; private repos require PAT.
- **C-4:** Analysis is static (no build, no execution of target repo). Some issues requiring runtime/build context will be marked “needs runtime confirmation”.
- **C-5:** Git history may be unavailable for ZIP uploads; hotspot analysis degrades gracefully.

---

## 7. Report Schema (v1, summary)

```json
{
  "report_schema_version": "1.0",
  "scan": {"id", "source", "repo", "commit", "timestamp", "duration_sec"},
  "profile": {"languages", "loc", "files", "frameworks"},
  "scores": {"health": 0-100, "slop": 0-100, "categories": {"security","reliability","maintainability","architecture","ai_slop","hygiene"}},
  "summary": {"executive_summary", "key_risks": [], "fix_first": []},
  "findings": [
    {
      "id", "category", "severity", "confidence", "source": "deterministic|llm-confirmed|llm-only",
      "title", "description", "impact", "remediation",
      "evidence": [{"file", "line_start", "line_end", "snippet", "tool", "rule_id"}],
      "tags": []
    }
  ],
  "architecture": {"hotspots": [], "cycles": [], "dependency_summary": {}},
  "methodology": {"tools": [], "agents": [], "coverage": [], "limitations": []}
}
```

---

## 8. Success Metrics (prototype)

- Produces a complete report for a real Python/JS/TS repo end-to-end via all three input modes.
- >= 80% of reported findings include valid file+line evidence.
- Deterministic analyzers catch seeded issues (secrets, bare except, eval, high complexity, duplicate block, hallucinated import) in a test fixture repo.
- Agent layer adds value: dedupes noise, explains impact, and produces a coherent prioritized fix-first list.
- Scan of a ~20k LOC repo completes with usable report.

---

## 9. Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| LLM hallucinates findings | False positives, trust loss | Evidence-required rule; label confidence; deterministic-first |
| Large repos exceed context/cost | Slow/expensive/incomplete | Chunking, map-reduce per module, cap file/LOC, prioritize hotspots |
| Tool noise overwhelms report | Unusable output | Dedupe/normalize, severity thresholds, baseline |
| Untrusted code execution | Security incident | Never execute target code; static read-only analysis; sandbox workspace |
| Private token leakage | Credential exposure | In-memory only, no logs, redact |
| Language parsing gaps | Missed issues | tree-sitter + graceful fallback; report coverage |

---

## 10. Open Questions

1. Which LLM/provider default for prototype (OpenAI-compatible, local Ollama, or configurable)?
2. Auth: single-user local only, or basic login?
3. Should dependency vulnerability lookup call external advisory APIs (OSV) or stay offline?
4. Graph visualization library preference for architecture view (or table-only for v1)?
5. Do we need a “baseline”/ignore mechanism in v1 to suppress known findings?
6. Target max repo size for the demo (LOC / MB)?
