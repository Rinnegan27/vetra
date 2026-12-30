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

    # LLM settings. The provider can use OpenAI-compatible APIs or local Ollama.
    llm_provider: str = "openai_compatible"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str = ""
    llm_base_url: str = ""

    # Upload limits for v1.
    max_upload_mb: int = 50
    max_files: int = 4000

    # Local storage path for scan data.
    data_dir: str = "./data"


settings = Settings()
