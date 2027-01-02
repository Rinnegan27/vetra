"""Scan API routes.

This module exposes scan creation, progress, LLM status, and report endpoints.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError

from app.agents.llm_client import get_ollama_status
from app.core.auth import require_user
from app.core.config import settings
from app.ingestion.source import IngestionError
from app.schemas.scan import ScanCreateRequest, ScanEvent, ScanRecord
from app.scoring.mergeability import compute_mergeability, fingerprint_from_report
from app.services.scan_service import scan_service
from app.storage.db import scan_store

router = APIRouter(prefix="/api/scans", tags=["scans"], dependencies=[Depends(require_user)])


@router.get("", response_model=list[ScanRecord])
def list_scans() -> list[ScanRecord]:
    """Return recent scans, newest first."""
    return scan_service.list_scans()


# Static routes must be declared before /{scan_id} so they are not matched as IDs.
@router.get("/llm/status")
def llm_status() -> dict:
    """Return local LLM availability and installed models."""
    status = get_ollama_status()
    return {
        **status,
        "provider": settings.llm_provider,
        "configured_model": settings.llm_model,
        "budget_seconds": settings.llm_budget_seconds,
    }


@router.get("/mergeability/compare")
def compare_mergeability(source: str, target: str) -> dict:
    """Compare two completed scans and return a mergeability score and analysis."""
    if source == target:
        raise HTTPException(status_code=400, detail="Select two different completed scans.")

    sides: list[tuple[dict, dict]] = []
    for scan_id in (source, target):
        scan = scan_service.get_scan(scan_id)
        if scan is None:
            raise HTTPException(status_code=404, detail=f"Scan not found: {scan_id}")
        if scan.status != "completed":
            raise HTTPException(status_code=409, detail=f"Scan {scan_id} is not complete (status {scan.status}).")
        path = scan_service.get_report_path(scan_id)
        if path is None:
            raise HTTPException(status_code=404, detail=f"Report file not found for scan {scan_id}.")
        report = json.loads(path.read_text(encoding="utf-8"))
        fingerprint = scan_service.load_merge_fingerprint(scan_id) or fingerprint_from_report(report)
        sides.append((report, fingerprint))

    return compute_mergeability(sides[0][0], sides[1][0], sides[0][1], sides[1][1])


@router.post("", response_model=ScanRecord)
async def create_scan(
    background_tasks: BackgroundTasks,
    source_type: str = Form(...),
    repository_url: str | None = Form(default=None),
    branch: str | None = Form(default=None),
    token: str | None = Form(default=None),
    llm_enabled: bool = Form(default=True),
    llm_model: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
) -> ScanRecord:
    """Create and enqueue one repository audit scan."""
    try:
        request = ScanCreateRequest(
            source_type=source_type,  # type: ignore[arg-type]
            repository_url=repository_url or None,  # type: ignore[arg-type]
            branch=branch or None,
            token=token or None,
            llm_enabled=llm_enabled,
            llm_model=llm_model or None,
        )
    except ValidationError as error:
        messages = [err.get("msg", "Invalid input") for err in error.errors()]
        raise HTTPException(status_code=400, detail=" ".join(messages) or "Invalid scan parameters.") from error

    if request.source_type in {"github", "gitlab"} and request.repository_url is None:
        raise HTTPException(status_code=400, detail="Repository URL is required for GitHub and GitLab scans.")

    if request.source_type == "zip" and file is None:
        raise HTTPException(status_code=400, detail="A ZIP file is required for ZIP scans.")

    if request.source_type == "zip" and file is not None:
        max_bytes = settings.max_upload_mb * 1024 * 1024
        if file.size is not None and file.size > max_bytes:
            raise HTTPException(status_code=400, detail=f"Upload is larger than {settings.max_upload_mb} MB.")

    try:
        scan = scan_service.create_scan(request)
    except IngestionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    if request.source_type == "zip" and file is not None:
        try:
            await scan_service.save_upload(scan.id, file)
        except ValueError as error:
            scan_store.update(scan.id, status="failed", message=str(error), progress=100)
            raise HTTPException(status_code=400, detail=str(error)) from error

    background_tasks.add_task(scan_service.run_scan, scan.id)
    return scan


@router.get("/{scan_id}", response_model=ScanRecord)
def get_scan(scan_id: str) -> ScanRecord:
    """Return one scan by ID."""
    scan = scan_service.get_scan(scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    return scan


@router.get("/{scan_id}/events", response_model=list[ScanEvent])
def get_scan_events(scan_id: str) -> list[ScanEvent]:
    """Return progress events for one scan."""
    scan = scan_service.get_scan(scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    return scan_store.events(scan_id, limit=200)


@router.get("/{scan_id}/report")
def get_scan_report(scan_id: str) -> dict:
    """Return the JSON report for a completed scan."""
    scan = scan_service.get_scan(scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    if scan.status != "completed":
        raise HTTPException(status_code=409, detail=f"Report is not ready. Scan status is {scan.status}: {scan.message}")
    path = scan_service.get_report_path(scan_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Report file not found on disk.")
    return json.loads(path.read_text(encoding="utf-8"))
