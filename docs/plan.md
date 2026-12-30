# Vetra — Implementation Plan

## 1. Objective

Deliver a working prototype web-app that ingests a Python/JS/TS repository (GitHub, GitLab, or ZIP), runs a **hybrid, report-driven agentic audit** built on **LlamaIndex**, and presents a structured **health + AI-slop report** in a dashboard.

This plan prioritizes: **end-to-end report quality > breadth of rules > UI polish**.

---

## 2. Guiding Principles

1. **Report-driven agents.** Agents do not “chat about code”; they fill a predefined report schema with evidence.
2. **Deterministic-first, LLM-second.** Static tools produce grounded evidence; LLM agents validate, correlate, explain, and prioritize.
3. **Evidence or it doesn’t count.** Every finding carries file/line/snippet or a tool-finding reference.
4. **Never execute target code.** Static analysis only, in an isolated workspace.
5. **Graceful degradation.** Missing git history / a failed tool / LLM timeout → partial report with coverage notes, not a failed scan.

---

## 3. Proposed Tech Stack (prototype)

| Layer | Choice | Rationale |
|---|---|---|
| Backend API | Python + FastAPI | Matches Python/JS analysis ecosystem; easy LlamaIndex integration |
| Job execution | Background worker (FastAPI BackgroundTasks for v1; pluggable to Celery/RQ) | Scans are long-running |
| Agent/orchestration | LlamaIndex (Workflows / agent primitives) | Required; supports tool use, multi-step workflows, retrieval |
| Code parsing/indexing | LlamaIndex readers + tree-sitter CodeSplitter; local vector store (Chroma or simple in-memory/FAISS) | Structure-aware code nodes + semantic retrieval |
| Embeddings/LLM | Configurable via LlamaIndex (OpenAI-compatible / Ollama local) | Hybrid + privacy option |
| Deterministic analysis | Python: `ruff`, `bandit`, `radon`/`lizard`, `jscpd`/custom; JS/TS: `eslint` (rules), `semgrep`; custom tree-sitter rules for AI-slop | Fast, credible signals |
| Git/history | `gitpython` / git CLI | Churn/hotspots, metadata |
| Dependency signals | Parse `requirements.txt/pyproject/package.json/lockfiles`; optional OSV API lookup | Vulnerability/hygiene hints |
| Frontend | React + Vite + TypeScript (or Next.js) + Tailwind; charts via Recharts | Simple dashboard |
| Storage (v1) | SQLite + filesystem artifact dir per scan | No infra dependency |
| Report render | Jinja2 HTML template + JSON schema | Exportable, deterministic |

> Note: final package choices confirmed during milestone 0 (spike).

---

## 4. High-Level Architecture

```text
                        +----------------------+
                        |   Web Dashboard      |
                        | (scan form/progress/ |
                        |  report/findings)    |
                        +----------+-----------+
                                   | REST / SSE
+----------------------------------v-----------------------------------+
|                         FastAPI Backend                              |
|  /scans  /scans/{id}  /scans/{id}/report  /scans/{id}/events        |
+----------------------------------+-----------------------------------+
                                   | enqueue
                        +----------v-----------+
                        |   Scan Job Runner    |
                        +----------+-----------+
                                   |
        +--------------------------+---------------------------+
        |                          |                           |
+-------v--------+      +----------v-----------+     +---------v--------+
|  Ingestion     |      | Deterministic Engine |     |  LlamaIndex      |
|  - github      |      | - python analyzers   |     |  Indexing Layer  |
|  - gitlab      |      | - js/ts analyzers    |     |  - code splitter |
|  - zip         |      | - slop rules         |     |  - metadata      |
|  - workspace   |      | - dep/hygiene/git    |     |  - vector+keyword|
+-------+--------+      +----------+-----------+     +---------+--------+
        |                          |                           |
        +--------------------------+---------------------------+
                                   |
                        +----------v-----------+
                        |  Agentic Audit       |
                        |  (LlamaIndex         |
                        |   Workflow)          |
                        |                      |
                        |  Orchestrator        |
                        |    -> Security       |
                        |    -> Reliability/   |
                        |       AI-Slop        |
                        |    -> Architecture   |
                        |    -> Report Synth   |
                        +----------+-----------+
                                   |
                        +----------v-----------+
                        |  Scoring + Report    |
                        |  Builder (JSON/HTML) |
                        +----------+-----------+
                                   |
                        +----------v-----------+
                        |  SQLite + Artifacts  |
                        +----------------------+
```

### 4.1 Data flow
1. User submits source (GitHub/GitLab/ZIP).
2. Ingestion creates isolated workspace + repo metadata.
3. Deterministic engine runs analyzers in parallel → normalized findings.
4. LlamaIndex indexes code (structure-aware nodes + metadata).
5. Orchestrator builds a **scan plan** from repo profile + deterministic summary.
6. Specialist agents query the index + tools, validate/enrich findings, add semantic findings (evidence-required).
7. Report synthesizer dedupes, scores, ranks, and generates the report JSON.
8. HTML report/dashboard views rendered from report JSON.

---

## 5. Core Design Details

### 5.1 Workspace & ingestion
```text
data/
  scans/<scan_id>/
    source/           # cloned/extracted repo (read-only)
    artifacts/
      repo_profile.json
      deterministic_findings.json
      agent_trace.jsonl
      report.json
      report.html
    index/            # vector/index persistence (optional)
```
- GitHub: clone via `git` (HTTPS; token injected as header/URL safely, never logged). Support `owner/repo` + optional branch.
- GitLab: same, GitLab URL + token.
- ZIP: safe extract (reject absolute paths/`..`, cap total size/file count).
- Ignore: `.gitignore` + default denylist (`node_modules`, `.venv`, `venv`, `dist`, `build`, `.next`, `__pycache__`, minified bundles).

### 5.2 Repo profiling
Collected before agents run (feeds planner + report):
- languages/LOC (e.g., `pygount`/`cloc`/simple counter), file count.
- manifests/framework hints (`package.json`, `pyproject`, `requirements`, `next.config`, `django`, etc.).
- entry points, test presence, CI presence.
- git metadata (commit SHA, churn per file if available).

### 5.3 LlamaIndex ingestion strategy
- **Load:** file-system reader over workspace (filtered).
- **Split:** code-aware splitting by language (tree-sitter / CodeSplitter) into nodes at function/class/module granularity. Fallback: line-based chunking with overlap.
- **Metadata per node:** `path`, `lang`, `symbol`, `kind`, `line_start`, `line_end`, `loc`, `is_test`, `module`.
- **Indexes:**
  - Vector index for semantic retrieval ("where is auth handled?", "find error handling around DB").
  - Keyword/symbol lookup (simple grep/SQLite FTS or metadata filters) for exact evidence.
- **Repo summary index:** small index over README/manifests/tree summary for high-level questions.

This gives agents two retrieval modes: *semantic* (find relevant code) and *exact* (verify evidence).

### 5.4 Deterministic analyzer layer
Common finding schema (normalized):
```json
{
  "id": "det-uuid",
  "source": "deterministic",
  "tool": "ruff|bandit|semgrep|eslint|slop-rules|radon|jscpd|git",
  "rule_id": "...",
  "category": "security|reliability|maintainability|architecture|ai_slop|hygiene",
  "severity": "critical|high|medium|low|info",
  "confidence": 0.0,
  "title": "...",
  "message": "...",
  "file": "path",
  "line_start": 1,
  "line_end": 1,
  "snippet": "...",
  "remediation": "..."
}
```
Adapters (v1):
- **Python:** ruff (bugs/style), bandit (security), radon/lizard (complexity), detect-secrets/regex (secrets).
- **JS/TS:** eslint with selected rules (or semgrep rulesets) for security/bugs; complexity via lizard/eslint.
- **Shared:** semgrep (cross-lang security patterns), jscpd (duplication), custom tree-sitter rules for AI-slop patterns.
- **Git:** churn hotspots (last N commits) joined with complexity.
- **Fallback:** if a tool is missing, skip it and record in coverage/limitations.

### 5.5 AI-slop rule catalog (v1, deterministic seed)
Rules are tagged `ai_slop` (some overlap with reliability/maintainability):

| ID | Pattern | Signal |
|---|---|---|
| SLOP-001 | Hardcoded secrets/tokens | security/slop |
| SLOP-002 | Swallowed exception / empty catch / bare except-pass | reliability/slop |
| SLOP-003 | `eval`/`exec`/`new Function` | security |
| SLOP-004 | `any` / `as any` / double-cast / type-ignore abuse | maintainability/slop |
| SLOP-005 | Hallucinated/unresolvable import (best-effort) | slop/reliability |
| SLOP-006 | Placeholder TODO/FIXME/"implement later"/stub return | slop |
| SLOP-007 | Redundant/obvious comments (heuristic) | slop/maintainability |
| SLOP-008 | Duplicate code blocks | maintainability |
| SLOP-009 | Fake/tautological test (heuristic) | slop/reliability |
| SLOP-010 | Dead/unused symbol (heuristic) | maintainability |
| SLOP-011 | Over-broad try/except or catch-all returning null | reliability |
| SLOP-012 | Copy-pasted boilerplate / identical handlers | slop/maintainability |

(Implemented incrementally; each rule emits evidence + confidence.)

### 5.6 Agentic workflow (LlamaIndex)

#### Report-driven contract
All agents receive:
- `repo_profile`
- `deterministic_findings` (summary + full)
- `report_schema` (the sections/fields to fill)
- access to tools (index query, file read, symbol lookup, grep)

All agents output structured JSON fragments (not prose only), e.g.:
```json
{
  "findings": [...],
  "section_notes": {"security": "..."},
  "coverage": ["scanned auth modules", "could not assess runtime config"],
  "open_questions": []
}
```

#### Workflow (LlamaIndex Workflow / orchestrated agents)
1. **Planner/Orchestrator**
   - Input: repo profile + deterministic summary.
   - Output: scan plan (which modules are high-risk, which agents to run, token/size budget).
   - Heuristic: prioritize entry points, auth, DB, API routes, changed/churned files, files with many deterministic findings.

2. **Security Agent**
   - Reviews security-category deterministic findings.
   - Pulls surrounding code via index for context.
   - Confirms/downgrades false positives; adds impact/exploitability; escalates critical chains.
   - Can add `llm-only` finding only with evidence snippet.

3. **Reliability & AI-Slop Agent**
   - Reviews reliability + ai_slop findings.
   - Looks for semantic slop: nonsensical logic, hallucinated API usage, fake tests, error swallowing with bad fallback.
   - Validates hallucinated-import candidates by checking project manifests/exports.

4. **Architecture & Maintainability Agent**
   - Consumes complexity/duplication/dependency graph/hotspot data.
   - Identifies cycles, god modules, hotspot priorities.
   - Produces refactor recommendations tied to evidence.

5. **Report Synthesizer Agent**
   - Dedupes/merges overlapping findings (same file+line+rule).
   - Assigns final severity/confidence/category.
   - Computes scores (deterministic formula; agent may only adjust within bounded rules or provide narrative).
   - Writes executive summary, fix-first list, remediation plan.
   - Emits final `report.json` conforming to schema.

#### Guardrails
- Evidence required for every finding.
- Max findings per agent / token budget per scan.
- Tool calls logged to `agent_trace.jsonl`.
- LLM-only findings capped in severity unless corroborated (configurable).
- JSON schema validation on agent outputs; retry once on invalid JSON.

### 5.7 Scoring (deterministic, transparent)
- Start at 100 per category; subtract weighted penalties by severity and density (per KLOC / per file) with caps.
- Example weights (tunable, versioned): critical=12, high=6, medium=2, low=0.5, info=0.1 (capped).
- `health = weighted_mean(categories)` (security/reliability weighted higher).
- `slop = normalized(sloppiness signals + ai_slop findings density)` (higher = worse).
- Hotspot boost affects ranking, not base score (to keep score stable/transparent).
- Report includes scoring version + formula summary.

### 5.8 Frontend (dashboard)
Pages:
- **/ (New Scan):** source selector (GitHub/GitLab/ZIP), token field (optional), "Start scan".
- **/scans/:id (Progress):** stage timeline + live log/events (SSE/polling).
- **/scans/:id/report (Dashboard):** score cards, category chart, severity chart, top priorities, AI-slop summary.
- **/scans/:id/findings:** filterable table + detail drawer (snippet, impact, fix).
- **/scans/:id/architecture:** hotspots table, cycles list, dependency summary (graph stretch).
- **/scans:** history.

UI components kept minimal and functional.

### 5.9 API (v1)
- `POST /api/scans` — create scan `{source_type, repo_url|upload, token?, branch?}`.
- `GET /api/scans` — list scans.
- `GET /api/scans/{id}` — status + summary.
- `GET /api/scans/{id}/events` — progress events (SSE) / polling fallback.
- `GET /api/scans/{id}/report` — report JSON.
- `GET /api/scans/{id}/report.html` — export HTML.
- `POST /api/scans/{id}/cancel` — cancel.

---

## 6. Milestones

### Milestone 0 — Spike & foundations (1–2 days)
- Confirm LlamaIndex workflow/agent APIs and code-splitting approach.
- Confirm LLM provider config (env-based, OpenAI-compatible default).
- Create repo skeleton, config, `pyproject`, basic FastAPI app, SQLite model.
- **Exit criteria:** can ingest a local folder and index it with LlamaIndex; can run one LLM call.

### Milestone 1 — Ingestion + deterministic engine (2–3 days)
- Implement GitHub/GitLab clone + ZIP upload + safe workspace.
- Repo profiling (LOC/lang/manifests/git metadata).
- Deterministic adapters: ruff/bandit/radon + semgrep + basic JS/TS rules + duplication + secrets + git churn.
- Normalized finding schema + JSON artifact.
- **Exit criteria:** CLI/internal run produces `deterministic_findings.json` for a sample repo.

### Milestone 2 — LlamaIndex indexing + retrieval tools (2 days)
- Code-aware splitting + metadata.
- Vector index + keyword/symbol search tool.
- Tool functions for agents: `search_code`, `read_file_span`, `get_repo_profile`, `get_findings`.
- **Exit criteria:** agent/tool can answer grounded code questions with file/line citations.

### Milestone 3 — Agentic audit workflow (2–3 days)
- Implement Orchestrator + 3 specialist agents + Report Synthesizer as LlamaIndex workflow.
- Report-schema-driven prompts/output schemas.
- Evidence guardrails, dedupe, confidence labeling.
- Agent trace logging.
- **Exit criteria:** end-to-end scan produces `report.json` with merged deterministic+agent findings.

### Milestone 4 — Scoring + report rendering (1–2 days)
- Scoring engine (deterministic, versioned).
- Fix-first ranking.
- JSON schema validation.
- HTML report template.
- **Exit criteria:** report is readable, prioritized, and exportable.

### Milestone 5 — Web dashboard (2–3 days)
- Scan form (GitHub/GitLab/ZIP).
- Progress view.
- Dashboard + findings explorer + detail view.
- Export/download.
- **Exit criteria:** user can run a scan from browser and view report.

### Milestone 6 — Hardening & demo (1–2 days)
- Error handling, partial-result behavior, limits.
- Token redaction, zip safety tests.
- Seeded fixture repo with known issues for validation.
- README/setup docs.
- **Exit criteria:** demo-ready on 2–3 real repos.

**Total rough estimate:** ~10–15 working days for prototype.

---

## 7. Project Structure (proposed)

```text
vetra/
  docs/
    requirements.md
    plan.md
  backend/
    pyproject.toml
    app/
      main.py                 # FastAPI app
      api/routes_scans.py
      core/config.py
      core/logging.py
      models/                 # DB models (Scan, Finding, Event)
      schemas/                # Pydantic/report schemas
      services/
        scan_service.py
      ingestion/
        base.py
        github.py
        gitlab.py
        zip_upload.py
        workspace.py
      profiling/
        repo_profile.py
      indexing/
        code_index.py
        splitters.py
      analyzers/
        base.py
        runner.py
        normalize.py
        python_analyzer.py
        js_ts_analyzer.py
        secrets.py
        duplication.py
        git_hotspots.py
        slop_rules.py
      agents/
        workflow.py
        orchestrator.py
        security_agent.py
        reliability_slop_agent.py
        architecture_agent.py
        report_agent.py
        tools.py
        prompts.py
      scoring/
        scorer.py
      report/
        builder.py
        schema.py
        templates/report.html.j2
      storage/
        db.py
        artifacts.py
  frontend/
    package.json
    src/
      pages/
      components/
      api/
  fixtures/
    sample_python_repo/
    sample_ts_repo/
  README.md
```

---

## 8. Testing & Validation Plan

- **Unit tests:** normalizer, scoring, zip-slip protection, slop rules, schema validation.
- **Integration tests:** ingest sample fixture repos -> deterministic findings contain seeded issues.
- **Agent tests:** mock LLM; verify evidence-required guardrail and schema-conformant outputs.
- **E2E smoke:** run scan via API on fixture repo; verify report JSON has required sections.
- **Manual demo repos:** one clean small repo, one intentionally sloppy AI-generated repo, one medium real-world repo.

Seeded issues in fixture:
- hardcoded API key, `eval`, SQL concat;
- bare `except: pass` / empty `catch`;
- hallucinated import;
- `as any` double-cast;
- duplicate function;
- complex function (high cyclomatic complexity);
- fake test with no real assertion.

---

## 9. Risks / Tradeoffs (practical)

- **LlamaIndex API churn:** pin versions; isolate behind `indexing/` and `agents/` interfaces.
- **LLM cost/latency:** cap context (top hotspots/files), map-reduce by module, cache index, allow local model.
- **False positives (slop rules):** mark confidence; prefer “needs review” over hard claims; let agent downgrade.
- **JS/TS analysis tooling variability:** use semgrep + a small custom rule set as baseline; eslint as optional when project config present.
- **Large repos:** enforce limits; sample/prioritize by entry points + churn + deterministic hotspots.

---

## 10. Definition of Done (prototype)

- User can submit a GitHub/GitLab URL or ZIP from the web UI.
- System ingests, indexes (LlamaIndex), runs deterministic + agentic analysis.
- Dashboard shows progress and final report.
- Report JSON/HTML export works.
- Findings include evidence and are categorized/scored/prioritized.
- No target code execution; basic token/zip safety handled.
- Works on at least one Python and one JS/TS sample repo.
