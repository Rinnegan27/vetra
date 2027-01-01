"""Application configuration.

This module reads environment values for the Vetra backend.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Store runtime settings for the backend."""

    model_config = SettingsConfigDict(env_prefix="VETRA_", env_file=".env", extra="ignore")

    app_name: str = "Vetra API"
    app_version: str = "0.1.0"
    environment: str = "development"

    # LLM settings. Default to local Ollama for private on-device inference.
    llm_provider: str = "ollama"
    llm_model: str = "qwen2.5-coder:3b"
    llm_api_key: str = ""
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_timeout_seconds: float = 75.0
    llm_max_tokens: int = 2600
    llm_budget_seconds: float = 240.0
    # Off by default: small local models (3B) produce false positives on open-ended discovery.
    # Enable for larger models (7B+, GPT-4o) where grounded llm_only findings are reliable enough.
    llm_discovery_enabled: bool = False

    # Upload and repository limits for v1.
    max_upload_mb: int = 50
    max_uncompressed_mb: int = 250
    max_zip_entries: int = 20000
    max_files: int = 6000
    max_source_file_kb: int = 1024
    git_clone_timeout_seconds: int = 240
    max_clone_mb: int = 500

    # Agent budgets. These caps keep scan duration predictable.
    llm_findings_per_specialist_cap: int = 4
    specialist_finding_budget: int = 14
    max_report_findings: int = 300

    # Local storage path for scan data.
    data_dir: str = "./data"

    # Workspace login. Change the password and signing secret before any shared deployment.
    access_email: str = ""  # Leave empty to accept any valid work email.
    access_password: str = "vetra-demo"
    auth_secret: str = ""
    session_max_age_seconds: int = 7 * 24 * 60 * 60

    @property
    def session_secret(self) -> str:
        """Return the HMAC key used to sign session cookies."""
        return self.auth_secret or f"vetra-session:{self.access_password}:{self.app_name}"


settings = Settings()
