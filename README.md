# Vetra

Vetra is a read-only repository auditor for Python, JavaScript, and TypeScript.

## What Vetra does

- Presents a public landing page for the C-suite and keeps the workspace and reports behind a login.
- Audits one repository per scan from GitHub, GitLab, or a ZIP upload.
- Combines deterministic static analysis with an optional LlamaIndex multi-agent LLM review.
- Detects security defects, exposed secrets, reliability bugs, maintainability debt, circular dependencies, duplication, and AI-generated code slop.
- Reports a quality gate, A–E ratings, health and AI-risk scores, hotspots, evidence-backed findings with blast radius, and a file-level dependency graph (`report_schema_version: "1.2"`).
- Adds a deal-readiness view for founders, investors, and acquirers: verdict, risk score, remediation cost range, red flags with deal treatment, a 100-day plan, and what the scan did not verify.
- Adds a board risk view in the workspace and report: findings by category, a severity × blast-radius risk matrix, remediation hours by category, and blast-radius exposure. These answer the four C-suite questions: where is risk concentrated, how far can it spread, what will remediation cost, and what is the combined picture.
- Adds a read-only codebase mergeability KPI between a source scan and a target scan: a 0–100 score with an A–E grade, five weighted dimensions, shared stack and dependencies, path collisions, a planning range in engineer-weeks, strengths, risks, and recommendations.
- Grounds every LLM finding against a real file path and line number. Unverified LLM claims are discarded.

## Services

The landing page lists four services. Only Code Scan runs now.

- **Code Scan** (available now): static analysis plus the local LLM review. Produces the live report.
- **Executive Assessment** (by request): pre-deal report for readers without a technical team.
- **M&A Merge Assessment** (by request): codebase interoperability and integration friction review. The workspace includes a live mergeability comparison for two completed Code Scans.
- **Plan of Action** (by request): priority, owner, effort, and re-scan plan.

Each by-request engagement starts from a Code Scan.

## Workspace login

The landing page is public. The Workspace and Report views, print layout, and all `/api/scans` endpoints require a signed-in session.

- `POST /api/auth/login` with `{"email": "...", "password": "..."}` sets an HttpOnly, HMAC-signed session cookie for 7 days.
- `GET /api/auth/me` returns the signed-in email. `POST /api/auth/logout` clears the cookie.
- `GET /api/auth/config` tells the login page whether the default local demo password is active.
- `GET /api/health` and `GET /api/auth/config` are the only public API routes.

Default local login: any valid work email and password `vetra-demo`. Change these values in `backend/.env` before any shared or public deployment:

```bash
VETRA_ACCESS_EMAIL=you@company.com   # optional: leave empty to accept any work email
VETRA_ACCESS_PASSWORD=change-me
VETRA_AUTH_SECRET=replace-with-a-long-random-string
```

The session cookie is not marked `Secure` in development. Set `VETRA_ENVIRONMENT=production` behind HTTPS to enable it.

## Safety model

Vetra never executes target code and never installs target dependencies. Git clones use HTTPS only, block private IP targets, disable hooks, and pass tokens through environment variables rather than command-line arguments. Coverage is a static estimate of modules referenced by tests.

## Project layout

- `backend/` — FastAPI API, ingestion, deterministic analyzers, LlamaIndex workflow, scoring, SQLite storage.
- `frontend/` — React, Vite, and TypeScript dashboard.
- `docs/` — Requirements, implementation plan, and STE style rules.

## Frontend design

The interface uses the opencode.ai visual system:

- Off-white canvas, near-black text, one blue accent, and square corners.
- OpenMono for all text: headings, body copy, controls, labels, data, reports, and PDF exports.
- Self-hosted font in `frontend/public/fonts/`. OpenMono uses the SIL Open Font License 1.1. See `OpenMono-OFL.txt` in that folder.
- The hero is centered and shows the six preview cards in an infinite horizontal slider. The slider pauses on hover and keyboard focus, keeps the 3D tilt and hover lift, and stops motion and becomes scrollable with `prefers-reduced-motion`.
- Landing sections use icon-led cards. Blue highlights mark key phrases, and each of the four services has its own card with an honest availability badge.

## Prerequisites

- Python 3.11 or later.
- Node.js 20 or later.
- Git.
- Ollama (optional, for the default local LLM review). Without Ollama, scans run the deterministic pipeline only.

## Ollama setup (recommended local LLM)

1. Install Ollama from <https://ollama.com> or with Homebrew: `brew install ollama`.
2. Start the Ollama service: `ollama serve` (or `brew services start ollama`).
3. Pull the default model: `ollama pull qwen2.5-coder:3b`.
4. Optional: pull the larger model for deeper reasoning: `ollama pull qwen2.5-coder:7b`.

Code retrieval uses LlamaIndex `VectorStoreIndex` with offline hash embeddings plus `SimpleKeywordTableIndex`. Ollama only runs chat completions. No separate embedding model is required.

To use an OpenAI-compatible endpoint instead, copy `.env.example` to `backend/.env` and set `VETRA_LLM_PROVIDER`, `VETRA_LLM_MODEL`, `VETRA_LLM_API_KEY`, and `VETRA_LLM_BASE_URL`.

## Backend quick start

Run these commands from the repository root:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp ../.env.example .env
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The API listens on `http://127.0.0.1:8000`. Check health at `http://127.0.0.1:8000/api/health`. Check Ollama status at `http://127.0.0.1:8000/api/scans/llm/status` after sign-in.

## Frontend quick start

Open a second terminal and run:

```bash
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. Vite proxies `/api` requests to `http://localhost:8000`. Select **Sign in** to open the workspace; the landing page stays public.

To build the production bundle:

```bash
npm run build
```

## Run a scan

In the dashboard, paste a GitHub or GitLab HTTPS repository URL, or upload a ZIP archive. Use the LLM toggle to enable or disable the agent review.

To start a scan with curl, sign in first and reuse the session cookie:

```bash
COOKIE_JAR=$(mktemp)
curl -s -c "$COOKIE_JAR" -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"analyst@example.com","password":"vetra-demo"}'

curl -s -b "$COOKIE_JAR" -X POST http://127.0.0.1:8000/api/scans \
  -F "source_type=github" \
  -F "repository_url=https://github.com/pallets/click" \
  -F "llm_enabled=true" \
  -F "llm_model=qwen2.5-coder:3b"
```

Poll `GET /api/scans/{scan_id}` with the cookie until `status` is `completed`. Then fetch `GET /api/scans/{scan_id}/report`.

## Export a report

Open the **Report** view after a scan completes.

- Click **Export JSON** to download the raw schema `1.2` report.
- Click **Export PDF** to open the browser print dialog. Select **Save as PDF** to save an A4 report that contains all findings.

To open the latest completed report in print layout directly, visit `http://127.0.0.1:5173/?print=1`.

To open a specific completed scan, add its scan ID: `http://127.0.0.1:5173/?scan=<scan_id>` opens the workspace for that scan, and `http://127.0.0.1:5173/?print=1&scan=<scan_id>` opens its full print layout.

## Saved reports in this repository

`reports/` keeps one PDF and one JSON report for each audited repository, plus the mergeability analysis for the ClearLedger → acme-invoice-system example. See `reports/README.md` for the scan IDs, commit SHAs, key scores, and mergeability results.

## Mergeability comparison

Open the workspace and scroll to **Codebase mergeability**. Select a source scan and a target scan from completed scans. The panel shows the KPI, grade, five dimension scores, shared dependencies, path collisions, planning estimate, strengths, risks, and recommendations.

The same result comes from the authenticated API:

```bash
curl -b cookies.txt "http://127.0.0.1:8000/api/scans/mergeability/compare?source=<source_scan_id>&target=<target_scan_id>"
```

Each scan saves a read-only repository fingerprint in `backend/data/fingerprints/`. The comparison uses these fingerprints and the two saved reports. It never clones, merges, or edits either repository. Dependency checks compare package names only, not version pins.

## Tests

Run backend tests with:

```bash
cd backend
.venv/bin/python -m pytest tests/ -W ignore
```

The LLM end-to-end test runs automatically if local Ollama with `qwen2.5-coder:3b` is available. Otherwise, it skips. Tests use a temporary data directory and test credentials, so they never write to the real scan database or report folder.

## V1 limits and known behavior

- Maximum ZIP upload size: 50 MB (maximum uncompressed size: 250 MB).
- Supported source languages: Python, JavaScript, and TypeScript. Ruff and radon run on Python; tree-sitter AST rules run on JS/TS. A TypeScript type-checker (`tsc`) is not run.
- One repository per scan. Clones use `--depth 100`, so churn and owner history cover recent commits only. ZIP uploads report `unowned` owners and zero churn.
- Scans are read-only. Coverage percentages are static test-reference estimates, not executed line coverage.
- Duplication and `MAINT-DUPLICATION` findings measure non-test production code. Repositories that intentionally mirror sync and async clients (for example `httpx`) can exceed the 5% duplication gate.
- Default LLM timeout is 75 seconds per call, with a 240-second total agent budget and deterministic fallback. Small models on CPU can be slow; disable the LLM toggle for fast static-only audits.
- By default, LLM agents confirm or reject deterministic candidates, enrich confirmed findings, and write the executive summary. Open-ended LLM-only discovery is off by default because small local models (for example `qwen2.5-coder:3b`) hallucinate findings in free-form review. Set `VETRA_LLM_DISCOVERY_ENABLED=true` in `backend/.env` to enable LLM-only discovery with a larger model (for example `qwen2.5-coder:7b` or an OpenAI-compatible model). Vetra checks every LLM-only finding for a real file path, a valid code line, a specific title, and a description.
