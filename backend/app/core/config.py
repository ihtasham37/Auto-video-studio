"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed runtime settings for the DocuStudio_AI FastAPI backend."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(REPO_ROOT / "backend" / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="DocuStudio_AI Backend")
    app_version: str = Field(default="1.0.0")
    phase: str = Field(default="Phase 12 — Production Integration, Packaging & Deployment")
    environment: Literal["development", "staging", "production"] = Field(default="development")
    api_v1_prefix: str = Field(default="/api/v1")

    backend_host: str = Field(default="0.0.0.0")
    backend_port: int = Field(default=8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(default="INFO")

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    cors_allow_origin_regex: str = Field(
        default=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
    )

    runtime_provider: Literal["none", "colab", "kaggle", "local"] = Field(default="none")
    runtime_probe_timeout_seconds: float = Field(default=4.0, ge=0.5, le=15.0)
    runtime_state_dir: str = Field(default="./data/runtime")
    pairing_token_ttl_seconds: int = Field(default=300, ge=30, le=1800)
    runtime_session_ttl_seconds: int = Field(default=3600, ge=120, le=86400)
    runtime_heartbeat_interval_seconds: int = Field(default=15, ge=5, le=120)
    runtime_heartbeat_stale_seconds: int = Field(default=45, ge=15, le=600)
    runtime_heartbeat_disconnect_seconds: int = Field(default=120, ge=30, le=1800)
    pairing_rate_limit_max_requests: int = Field(default=20, ge=1, le=1000)
    connect_rate_limit_max_requests: int = Field(default=30, ge=1, le=1000)
    rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)
    token_pepper: str = Field(default="")

    database_url: str = Field(default="sqlite:///./data/docustudio.db")
    storage_backend: Literal["local", "google_drive", "s3"] = Field(default="local")
    storage_local_path: str = Field(default="./data/projects")
    checkpoint_retention_count: int = Field(default=10, ge=1, le=100)
    model_cache_dir: str = Field(default="./model_cache")
    model_cache_persistence: Literal["persistent", "temporary_session"] = Field(
        default="persistent"
    )

    # Phase 10 — YouTube OAuth 2.0, Token Encryption & Official Upload Limits
    youtube_client_id: str = Field(default="")
    youtube_client_secret: str = Field(default="")
    youtube_redirect_uri: str = Field(default="http://localhost:8000/api/v1/youtube/oauth/callback")
    youtube_frontend_callback_url: str = Field(default="http://localhost:3000")
    youtube_token_encryption_key: str = Field(default="")
    youtube_oauth_state_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    youtube_oauth_scopes: list[str] = Field(
        default_factory=lambda: [
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        ]
    )
    youtube_thumbnail_recommended_max_bytes: int = Field(default=2 * 1024 * 1024, ge=65536)
    youtube_thumbnail_api_max_bytes: int = Field(default=50 * 1024 * 1024, ge=65536)
    youtube_thumbnail_min_width: int = Field(default=640, ge=320)
    youtube_upload_chunk_size_bytes: int = Field(default=4 * 1024 * 1024, ge=262144)

    @field_validator("cors_origins", "youtube_oauth_scopes", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
