"""SQLite scan storage.

This module stores scan records and progress events in SQLite.
Scan tokens are never written to the database.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.core.config import settings
from app.schemas.scan import ScanCreateRequest, ScanEvent, ScanRecord


def _utcnow() -> datetime:
    """Return the current UTC time."""
    return datetime.now(timezone.utc)


class ScanStore:
    """Store scan records and progress events in SQLite."""

    def __init__(self) -> None:
        """Create the database file and tables."""
        data_dir = Path(settings.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = data_dir / "vetra.db"
        self._lock = threading.RLock()
        self._init_db()
        # Mark scans from an older process as interrupted.
        now = _utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE scans SET status = 'failed', message = ?, updated_at = ? "
                "WHERE status IN ('queued', 'running')",
                ("Scan interrupted by a server restart. Start a new scan.", now),
            )

    @contextmanager
    def _connect(self):
        """Open a short-lived database connection and close it on exit."""
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        """Create tables when they do not exist."""
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scans (
                    id TEXT PRIMARY KEY,
                    source_type TEXT NOT NULL,
                    repository_url TEXT,
                    branch TEXT,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'queued',
                    progress INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    report_path TEXT,
                    commit_sha TEXT,
                    files_scanned INTEGER NOT NULL DEFAULT 0,
                    lines_scanned INTEGER NOT NULL DEFAULT 0,
                    duration_seconds INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            # Add columns for databases created before this schema version.
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(scans)").fetchall()}
            for name, ddl in [
                ("stage", "TEXT NOT NULL DEFAULT 'queued'"),
                ("commit_sha", "TEXT"),
                ("files_scanned", "INTEGER NOT NULL DEFAULT 0"),
                ("lines_scanned", "INTEGER NOT NULL DEFAULT 0"),
                ("duration_seconds", "INTEGER NOT NULL DEFAULT 0"),
            ]:
                if name not in columns:
                    conn.execute(f"ALTER TABLE scans ADD COLUMN {name} {ddl}")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scan_id TEXT NOT NULL,
                    ts TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress INTEGER NOT NULL,
                    message TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_scan ON events(scan_id, id)")

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ScanRecord:
        """Convert a database row to a ScanRecord."""
        return ScanRecord(
            id=row["id"],
            source_type=row["source_type"],
            repository_url=row["repository_url"],
            branch=row["branch"],
            status=row["status"],
            stage=row["stage"] or "queued",
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            progress=row["progress"],
            message=row["message"],
            report_path=row["report_path"],
            commit_sha=row["commit_sha"],
            files_scanned=row["files_scanned"],
            lines_scanned=row["lines_scanned"],
            duration_seconds=row["duration_seconds"],
        )

    def create(self, request: ScanCreateRequest) -> ScanRecord:
        """Create and store one scan record."""
        now = _utcnow()
        scan = ScanRecord(
            id=str(uuid4()),
            source_type=request.source_type,
            repository_url=str(request.repository_url) if request.repository_url else None,
            branch=request.branch,
            status="queued",
            stage="queued",
            created_at=now,
            updated_at=now,
            progress=2,
            message="Scan queued.",
        )
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO scans (id, source_type, repository_url, branch, status, stage, progress, "
                "message, created_at, updated_at, report_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    scan.id, scan.source_type, scan.repository_url, scan.branch, scan.status,
                    scan.stage, scan.progress, scan.message, now.isoformat(), now.isoformat(), None,
                ),
            )
        self.add_event(scan.id, "queued", 2, "Scan queued.")
        return scan

    def get(self, scan_id: str) -> ScanRecord | None:
        """Return one scan record by ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
        return self._row_to_record(row) if row else None

    def list(self, limit: int = 50) -> list[ScanRecord]:
        """Return recent scan records, newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scans ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def update(self, scan_id: str, **changes: object) -> ScanRecord | None:
        """Update one scan record and return the new value."""
        allowed = {
            "status", "stage", "progress", "message", "report_path",
            "commit_sha", "files_scanned", "lines_scanned", "duration_seconds",
        }
        clean = {key: value for key, value in changes.items() if key in allowed}
        if not clean:
            return self.get(scan_id)
        clean["updated_at"] = _utcnow().isoformat()
        assignments = ", ".join(f"{key} = ?" for key in clean)
        values = list(clean.values()) + [scan_id]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE scans SET {assignments} WHERE id = ?", values)
        updated = self.get(scan_id)
        if updated and ("progress" in clean or "message" in clean or "status" in clean):
            self.add_event(scan_id, updated.stage, updated.progress, updated.message)
        return updated

    def add_event(self, scan_id: str, stage: str, progress: int, message: str) -> None:
        """Append one progress event."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO events (scan_id, ts, stage, progress, message) VALUES (?, ?, ?, ?, ?)",
                (scan_id, _utcnow().isoformat(), stage, progress, message),
            )

    def events(self, scan_id: str, limit: int = 100) -> list[ScanEvent]:
        """Return progress events for one scan in time order."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT scan_id, ts, stage, progress, message FROM events "
                "WHERE scan_id = ? ORDER BY id ASC LIMIT ?",
                (scan_id, limit),
            ).fetchall()
        return [
            ScanEvent(
                scan_id=row["scan_id"],
                timestamp=datetime.fromisoformat(row["ts"]),
                stage=row["stage"],
                progress=row["progress"],
                message=row["message"],
            )
            for row in rows
        ]


scan_store = ScanStore()
