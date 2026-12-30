"""Scan service.

This module contains scan creation and demo execution logic.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import UploadFile

from app.core.config import settings
from app.report.sample_report import build_sample_report
from app.schemas.scan import ScanCreateRequest, ScanRecord
from app.storage.db import scan_store


class ScanService:
    """Manage scan requests."""

    def __init__(self) -> None:
        """Create the scan service."""
        self.data_dir = Path(settings.data_dir)
        self.upload_dir = self.data_dir / "uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    def create_scan(self, request: ScanCreateRequest) -> ScanRecord:
        """Create a scan record."""
        return scan_store.create(request)

    async def save_upload(self, scan_id: str, upload: UploadFile) -> Path:
        """Save an uploaded ZIP file to disk.

        The method checks the file extension and size limit.
        """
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

    def run_demo_scan(self, scan_id: str) -> None:
        """Run a demo scan and store a sample report.

        This function gives the frontend a working end-to-end flow.
        """
        scan = scan_store.get(scan_id)
        if scan is None:
            return

        scan_store.update(scan_id, status="running", progress=35, message="Indexing repository.")
        scan_store.update(scan_id, progress=70, message="Running analyzers and agents.")

        report = build_sample_report(scan_id=scan_id, repository=scan.repository_url)
        report_dir = self.data_dir / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / f"{scan_id}.json"
        report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

        scan_store.update(
            scan_id,
            status="completed",
            progress=100,
            message="Scan complete. Report is ready.",
            report_path=str(report_path),
        )

    def get_scan(self, scan_id: str) -> ScanRecord | None:
        """Get one scan record."""
        return scan_store.get(scan_id)

    def list_scans(self) -> list[ScanRecord]:
        """List all scans."""
        return scan_store.list()

    def get_report_path(self, scan_id: str) -> Path | None:
        """Get the report path for one scan."""
        scan = scan_store.get(scan_id)
        if scan is None or scan.report_path is None:
            return None
        path = Path(scan.report_path)
        return path if path.exists() else None


scan_service = ScanService()
