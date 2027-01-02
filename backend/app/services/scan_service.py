"""Scan orchestration service.

This module manages the end-to-end repository scan lifecycle:
ingestion, profiling, deterministic analysis, LlamaIndex agent review,
report assembly, persistence, and workspace cleanup.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import UploadFile

from app.analyzers.runner import run_deterministic_analysis
from app.agents.llm_client import build_llm, get_ollama_status
from app.agents.workflow import run_agentic_review
from app.core.config import settings
from app.ingestion.profile import profile_repository
from app.ingestion.source import IngestionError, clone_repository, extract_zip_safe, validate_repo_url
from app.schemas.scan import ScanCreateRequest, ScanRecord
from app.scoring.builder import build_full_report, compute_scores
from app.scoring.mergeability import build_fingerprint, save_fingerprint
from app.storage.db import scan_store


class ScanService:
    """Manage scan requests and execute real read-only audits."""

    def __init__(self) -> None:
        """Create directories for scan artifacts and ephemeral state."""
        self.data_dir = Path(settings.data_dir).resolve()
        self.upload_dir = self.data_dir / "uploads"
        self.report_dir = self.data_dir / "reports"
        self.workspace_dir = self.data_dir / "workspaces"
        self.fingerprint_dir = self.data_dir / "fingerprints"
        for d in (self.upload_dir, self.report_dir, self.workspace_dir, self.fingerprint_dir):
            d.mkdir(parents=True, exist_ok=True)
        # Secrets and per-scan options stay in process memory only.
        self._options: dict[str, dict] = {}
        self._opts_lock = threading.Lock()

    def create_scan(self, request: ScanCreateRequest) -> ScanRecord:
        """Validate request data and create a scan record."""
        if request.source_type in ("github", "gitlab"):
            # Validates host allowlist, SSRF safety, and URL path.
            validate_repo_url(str(request.repository_url or ""), request.source_type)
        record = scan_store.create(request)
        with self._opts_lock:
            self._options[record.id] = {
                "token": request.token,
                "llm_enabled": request.llm_enabled,
                "llm_model": request.llm_model,
            }
        return record

    async def save_upload(self, scan_id: str, upload: UploadFile) -> Path:
        """Stream an uploaded ZIP to disk while enforcing the 50 MB limit."""
        filename = upload.filename or "upload.zip"
        if not filename.lower().endswith(".zip"):
            raise ValueError("Upload must be a .zip file.")

        max_bytes = settings.max_upload_mb * 1024 * 1024
        target = self.upload_dir / f"{scan_id}.zip"
        size = 0

        with target.open("wb") as output:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    output.close()
                    target.unlink(missing_ok=True)
                    raise ValueError(f"Upload is larger than {settings.max_upload_mb} MB.")
                output.write(chunk)

        if size == 0:
            target.unlink(missing_ok=True)
            raise ValueError("Upload is empty.")
        return target

    def get_scan(self, scan_id: str) -> ScanRecord | None:
        """Return one scan record by ID."""
        return scan_store.get(scan_id)

    def list_scans(self) -> list[ScanRecord]:
        """Return recent scan records."""
        return scan_store.list(limit=50)

    def get_report_path(self, scan_id: str) -> Path | None:
        """Return the report JSON path if it exists."""
        scan = scan_store.get(scan_id)
        if scan is None or scan.report_path is None:
            return None
        path = Path(scan.report_path)
        return path if path.exists() else None

    def save_merge_fingerprint(self, scan_id: str, scan: ScanRecord, commit_sha: str | None, profile) -> None:
        """Persist a read-only repository fingerprint for mergeability analysis."""
        try:
            fingerprint = build_fingerprint(
                scan_id=scan_id,
                repository=scan.repository_url,
                source_type=scan.source_type,
                commit_sha=commit_sha,
                files_scanned=profile.files_scanned,
                lines_scanned=profile.lines_scanned,
                source_files=[rel for _, rel in profile.source_files],
                languages=profile.languages,
                frameworks=profile.frameworks,
                python_deps=profile.python_deps,
                js_deps=profile.js_deps,
                test_files=profile.test_files,
                entry_points=profile.entry_points,
            )
            save_fingerprint(self.fingerprint_dir, scan_id, fingerprint)
        except OSError:
            # A fingerprint failure must not fail an otherwise complete audit.
            pass

    def load_merge_fingerprint(self, scan_id: str) -> dict | None:
        """Return a saved repository fingerprint, or None when unavailable."""
        path = self.fingerprint_dir / f"{scan_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _set_progress(self, scan_id: str, progress: int, stage: str, message: str) -> None:
        """Persist scan progress and stage."""
        scan_store.update(scan_id, status="running", progress=max(0, min(99, int(progress))), stage=stage, message=message)

    def run_scan(self, scan_id: str) -> None:
        """Run the real audit pipeline for one scan ID."""
        start_wall = time.monotonic()
        started_at = datetime.now(timezone.utc)
        scan = scan_store.get(scan_id)
        if scan is None:
            return

        with self._opts_lock:
            opts = self._options.get(scan_id, {})

        token = opts.get("token")
        work_root = self.workspace_dir / scan_id
        repo_root: Path | None = None
        commit_sha: str | None = None

        try:
            scan_store.update(
                scan_id, status="running", stage="ingest", progress=5,
                message="Preparing isolated read-only workspace.", commit_sha=None,
                files_scanned=0, lines_scanned=0, duration_seconds=0, report_path=None,
            )

            # Stage 1: Ingestion (clone or safe ZIP extraction).
            if scan.source_type in ("github", "gitlab"):
                self._set_progress(scan_id, 8, "ingest", f"Cloning {scan.repository_url} (shallow clone, depth 100)...")
                work_root.mkdir(parents=True, exist_ok=True)
                commit_sha = clone_repository(
                    repository_url=str(scan.repository_url or ""),
                    source_type=scan.source_type,
                    branch=scan.branch,
                    token=token,
                    target_dir=work_root / "repo",
                )
                repo_root = work_root / "repo"
            else:
                zip_path = self.upload_dir / f"{scan_id}.zip"
                if not zip_path.exists():
                    raise IngestionError("Uploaded ZIP file is missing from disk.")
                self._set_progress(scan_id, 10, "ingest", "Validating and safely extracting ZIP archive.")
                repo_root = extract_zip_safe(zip_path, work_root / "repo")

            # Token is no longer needed after clone; remove it from memory.
            with self._opts_lock:
                if scan_id in self._options:
                    self._options[scan_id]["token"] = None
            token = None

            # Stage 2: Profile repository.
            self._set_progress(scan_id, 18, "profiling", "Profiling languages, manifests, tests, and git history.")
            profile = profile_repository(repo_root, commit_sha=commit_sha)
            commit_sha = profile.commit_sha or commit_sha

            if profile.files_scanned == 0:
                scan_store.update(
                    scan_id, status="failed", stage="profiling", progress=100,
                    message="No Python, JavaScript, or TypeScript source files were found. Ignored folders such as node_modules are skipped.",
                    duration_seconds=int(time.monotonic() - start_wall),
                )
                return

            # Save a read-only fingerprint for the mergeability comparison.
            self.save_merge_fingerprint(scan_id, scan, commit_sha, profile)

            self._set_progress(
                scan_id, 24, "profiling",
                f"Found {profile.files_scanned} source files ({profile.code_lines:,} code lines).",
            )

            # Stage 3: Deterministic analysis.
            self._set_progress(scan_id, 30, "analyzing", "Running AST, tree-sitter, ruff, radon, secrets, and clone analyzers.")
            bundle = run_deterministic_analysis(profile)
            self._set_progress(
                scan_id, 55, "analyzing",
                f"Static analysis complete: {len(bundle.findings)} findings, {len(bundle.cycles)} import cycles.",
            )

            # Stage 4: Optional LLM agentic review via LlamaIndex + local Ollama.
            agents_run: list[str] = []
            tools_extra: list[str] = []
            extra_limitations: list[str] = list(bundle.coverage_notes)
            summary_override = None
            llm_stats = None

            llm_enabled = bool(opts.get("llm_enabled", True))
            llm_override = opts.get("llm_model")

            if llm_enabled:
                self._set_progress(scan_id, 58, "indexing", "Connecting to local LLM and building code index...")
                provider = settings.llm_provider or "ollama"
                if provider == "ollama":
                    llm, llm_info = build_llm("ollama", llm_override)
                else:
                    llm, llm_info = build_llm(provider, llm_override)

                if llm is not None:
                    scores_pre = compute_scores(profile, bundle)
                    snapshot = {
                        "health": scores_pre.health,
                        "slop": scores_pre.slop,
                        "technical_debt_hours": scores_pre.technical_debt_hours,
                    }

                    def on_progress(progress: int, stage: str, message: str) -> None:
                        self._set_progress(scan_id, progress, stage, message)

                    try:
                        agent_res = asyncio.run(
                            asyncio.wait_for(
                                run_agentic_review(
                                    profile=profile,
                                    bundle=bundle,
                                    llm=llm,
                                    llm_info=llm_info,
                                    scores_snapshot=snapshot,
                                    progress_cb=on_progress,
                                ),
                                timeout=settings.llm_budget_seconds + 60.0,
                            )
                        )
                        llm_stats = agent_res["llm_stats"]
                        summary_override = agent_res.get("summary")
                        agents_run = agent_res.get("agents_run", [])
                        extra_limitations.extend(agent_res.get("agent_notes", []))
                        if not settings.llm_discovery_enabled:
                            extra_limitations.append(
                                "LLM agents confirmed static findings and wrote the summary. "
                                "Open-ended LLM discovery is off by default to avoid false positives on small local models. "
                                "Set VETRA_LLM_DISCOVERY_ENABLED=true to enable it for larger models."
                            )
                        tools_extra.append(
                            f"LlamaIndex VectorStoreIndex + SimpleKeywordTableIndex ({agent_res.get('indexed_nodes', 0)} code chunks)"
                        )
                    except asyncio.TimeoutError:
                        extra_limitations.append(
                            f"LLM specialist review exceeded the {settings.llm_budget_seconds}s budget and was stopped. Deterministic findings are complete."
                        )
                    except Exception as error:
                        extra_limitations.append(
                            f"LLM specialist review stopped early ({type(error).__name__}: {str(error)[:140]}). Deterministic report is complete."
                        )
                else:
                    extra_limitations.append(
                        f"LLM review skipped: {llm_info.get('reason', 'LLM provider unavailable')}"
                    )
            else:
                extra_limitations.append("LLM review was disabled for this scan. Results are deterministic only.")

            # Stage 5: Scoring and report assembly.
            self._set_progress(scan_id, 92, "scoring", "Computing scores, ratings, quality gate, and blast radius.")
            duration = int(round(time.monotonic() - start_wall))
            report = build_full_report(
                scan_id=scan_id,
                source_type=scan.source_type,
                repository=scan.repository_url,
                commit_sha=commit_sha[:12] if commit_sha else None,
                scanned_at=started_at,
                duration_seconds=duration,
                profile=profile,
                bundle=bundle,
                summary_override=summary_override,
                agents_run=agents_run,
                tools_extra=tools_extra,
                extra_limitations=extra_limitations,
                llm_stats=llm_stats,
            )

            self.report_dir.mkdir(parents=True, exist_ok=True)
            report_path = self.report_dir / f"{scan_id}.json"
            tmp_path = report_path.with_suffix(".json.tmp")
            tmp_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
            os.replace(tmp_path, report_path)

            final_msg = (
                f"Scan complete: {profile.files_scanned} files, {len(report.findings)} findings, "
                f"health {report.scores.health}/100, AI risk {report.scores.slop}/100."
            )
            scan_store.update(
                scan_id,
                status="completed",
                stage="completed",
                progress=100,
                message=final_msg,
                report_path=str(report_path),
                commit_sha=commit_sha,
                files_scanned=profile.files_scanned,
                lines_scanned=profile.lines_scanned,
                duration_seconds=duration,
            )
        except IngestionError as error:
            scan_store.update(
                scan_id, status="failed", stage="ingest", progress=100,
                message=str(error), duration_seconds=int(time.monotonic() - start_wall),
            )
        except Exception as error:
            scan_store.update(
                scan_id, status="failed", stage="error", progress=100,
                message=f"Scan failed: {type(error).__name__}: {str(error)[:240]}",
                duration_seconds=int(time.monotonic() - start_wall),
            )
        finally:
            # Clean up secrets, uploaded archive, and cloned/extracted source on disk.
            with self._opts_lock:
                self._options.pop(scan_id, None)
            if os.environ.get("VETRA_KEEP_WORKSPACES") != "1":
                shutil.rmtree(work_root, ignore_errors=True)
                (self.upload_dir / f"{scan_id}.zip").unlink(missing_ok=True)


scan_service = ScanService()
