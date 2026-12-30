"""Scan API schemas.

These models define scan input and scan status data.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


SourceType = Literal["github", "gitlab", "zip"]
ScanStatus = Literal["queued", "running", "completed", "failed", "canceled"]


class ScanCreateRequest(BaseModel):
    """Input data for a new scan request."""

    source_type: SourceType
    repository_url: HttpUrl | None = Field(default=None, description="Repository URL for GitHub or GitLab.")
    branch: str | None = Field(default=None, description="Branch name. Use the default branch when empty.")
    token: str | None = Field(default=None, description="Access token for a private repository.")


class ScanRecord(BaseModel):
    """Stored scan data returned by the API."""

    id: str
    source_type: SourceType
    repository_url: str | None = None
    branch: str | None = None
    status: ScanStatus
    created_at: datetime
    updated_at: datetime
    progress: int = Field(default=0, ge=0, le=100)
    message: str = "Scan queued."
    report_path: str | None = None
