"""In-memory scan storage.

This module stores scan records for the v1 prototype.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from app.schemas.scan import ScanCreateRequest, ScanRecord


class ScanStore:
    """Store scan records in memory."""

    def __init__(self) -> None:
        """Create an empty scan store."""
        self._scans: dict[str, ScanRecord] = {}

    def create(self, request: ScanCreateRequest) -> ScanRecord:
        """Create and store one scan record."""
        now = datetime.now(timezone.utc)
        scan = ScanRecord(
            id=str(uuid4()),
            source_type=request.source_type,
            repository_url=str(request.repository_url) if request.repository_url else None,
            branch=request.branch,
            status="queued",
            created_at=now,
            updated_at=now,
            progress=5,
            message="Scan queued.",
        )
        self._scans[scan.id] = scan
        return scan

    def get(self, scan_id: str) -> ScanRecord | None:
        """Return one scan record by ID."""
        return self._scans.get(scan_id)

    def list(self) -> list[ScanRecord]:
        """Return all scan records, newest first."""
        return sorted(self._scans.values(), key=lambda item: item.created_at, reverse=True)

    def update(self, scan_id: str, **changes: object) -> ScanRecord | None:
        """Update one scan record."""
        scan = self._scans.get(scan_id)
        if scan is None:
            return None
        data = scan.model_dump()
        data.update(changes)
        data["updated_at"] = datetime.now(timezone.utc)
        updated = ScanRecord(**data)
        self._scans[scan_id] = updated
        return updated


scan_store = ScanStore()
