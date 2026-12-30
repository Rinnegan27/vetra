"""Scan API routes.

This module exposes scan creation and report endpoints.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from pydantic import ValidationError

from app.core.config import settings
from app.schemas.scan import ScanCreateRequest, ScanRecord
from app.services.scan_service import scan_service

router = APIRouter(prefix="/api/scans", tags=["scans"])


@router.get("", response_model=list[ScanRecord])
def list_scans() -> list[ScanRecord]:
    """Return all scans."""
    return scan_service.list_scans()


@router.post("", response_model=ScanRecord)
async def create_scan(
    background_tasks: BackgroundTasks,
    source_type: str = Form(...),
    repository_url: str | None = Form(default=None),
    branch: str | None = Form(default=None),
    token: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
) -> ScanRecord:
    """Create one scan.

    The endpoint accepts a GitHub URL, a GitLab URL, or a ZIP file.
    """
    try:
        request = ScanCreateRequest(
            source_type=source_type,  # type: ignore[arg-type]
            repository_url=repository_url,  # type: ignore[arg-type]
            branch=branch,
            token=token,
        )
    except ValidationError as error:
        raise HTTPException(status_code=400, detail=json.loads(error.json())) from error

    if request.source_type in {"github", "gitlab"} and request.repository_url is None:
        raise HTTPException(status_code=400, detail="Repository URL is required for GitHub and GitLab scans.")

    if request.source_type == "zip" and file is None:
        raise HTTPException(status_code=400, detail="A ZIP file is required for ZIP scans.")

    if request.source_type == "zip" and file is not None:
        max_bytes = settings.max_upload_mb * 1024 * 1024
        # The service also checks size while writing the file.
        if file.size is not None and file.size > max_bytes:
            raise HTTPException(status_code=400, detail=f"Upload is larger than {settings.max_upload_mb} MB.")

    scan = scan_service.create_scan(request)

    if request.source_type == "zip" and file is not None:
        try:
            await scan_service.save_upload(scan.id, file)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    # The demo pipeline runs in the background so the UI can show progress.
    background_tasks.add_task(scan_service.run_demo_scan, scan.id)
    return scan


@router.get("/{scan_id}", response_model=ScanRecord)
def get_scan(scan_id: str) -> ScanRecord:
    """Return one scan by ID."""
    scan = scan_service.get_scan(scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    return scan


@router.get("/{scan_id}/report")
def get_scan_report(scan_id: str) -> dict:
    """Return the JSON report for one scan."""
    path = scan_service.get_report_path(scan_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    return json.loads(path.read_text(encoding="utf-8"))
