"""Scan API schemas.

These models define scan input and scan status data.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator


SourceType = Literal["github", "gitlab", "zip"]
ScanStatus = Literal["queued", "running", "completed", "failed", "canceled"]


class ScanCreateRequest(BaseModel):
    """Input data for a new scan request."""

    source_type: SourceType
    repository_url: HttpUrl | None = Field(default=None, description="Repository URL for GitHub or GitLab.")
    branch: str | None = Field(default=None, max_length=200, description="Branch name. Use the default branch when empty.")
    token: str | None = Field(default=None, max_length=300, description="Access token for a private repository.")
    llm_enabled: bool = Field(default=True, description="Enable LlamaIndex specialist agent review when an LLM is available.")
    llm_model: str | None = Field(default=None, max_length=80, description="Optional Ollama model override.")

    @field_validator("llm_model")
    @classmethod
    def validate_model_name(cls, value: str | None) -> str | None:
        """Reject model names with unsafe characters."""
        if value is None or not value.strip():
            return None
        import re
        cleaned = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9_.:/-]+", cleaned):
            raise ValueError("Model name contains invalid characters.")
        return cleaned

    @field_validator("branch")
    @classmethod
    def validate_branch(cls, value: str | None) -> str | None:
        """Reject branch names that git can read as options or shell syntax."""
        if value is None or value.strip() == "":
            return None
        cleaned = value.strip()
        if cleaned.startswith("-") or any(c in cleaned for c in " \t\n;|&$`"):
            raise ValueError("Branch name contains invalid characters.")
        return cleaned


class ScanRecord(BaseModel):
    """Stored scan data returned by the API."""

    id: str
    source_type: SourceType
    repository_url: str | None = None
    branch: str | None = None
    status: ScanStatus
    stage: str = "queued"
    created_at: datetime
    updated_at: datetime
    progress: int = Field(default=0, ge=0, le=100)
    message: str = "Scan queued."
    report_path: str | None = None
    commit_sha: str | None = None
    files_scanned: int = 0
    lines_scanned: int = 0
    duration_seconds: int = 0


class ScanEvent(BaseModel):
    """One progress event for a scan."""

    scan_id: str
    timestamp: datetime
    stage: str
    progress: int
    message: str
