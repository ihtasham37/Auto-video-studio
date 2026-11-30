"""Central configuration validation for DocuStudio_AI startup and diagnostics."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.core.config import REPO_ROOT, Settings


@dataclass(frozen=True, slots=True)
class ConfigItemStatus:
    """Non-secret summary for a single configuration setting."""

    key: str
    category: str  # required | optional | feature_specific | development_only
    configured: bool
    sensitive: bool
    status: str  # ok | warning | error | unconfigured
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "category": self.category,
            "configured": self.configured,
            "sensitive": self.sensitive,
            "status": self.status,
            "detail": self.detail,
        }


def _resolve_repo_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


def validate_runtime_configuration(settings: Settings) -> dict[str, Any]:
    """Validate settings across required, optional, feature-specific, and dev-only categories.

    Never exposes secret values in returned details or logs.
    """
    items: list[ConfigItemStatus] = []
    errors: list[str] = []
    warnings: list[str] = []

    # --- Required Core ---
    db_url = (settings.database_url or "").strip()
    if not db_url:
        errors.append("DATABASE_URL must not be empty.")
        items.append(
            ConfigItemStatus("DATABASE_URL", "required", False, False, "error", "Missing database URL")
        )
    else:
        db_scheme = db_url.split(":", 1)[0]
        items.append(
            ConfigItemStatus(
                "DATABASE_URL",
                "required",
                True,
                False,
                "ok",
                f"Configured ({db_scheme})",
            )
        )

    storage_dir = _resolve_repo_path(settings.storage_local_path)
    try:
        storage_dir.mkdir(parents=True, exist_ok=True)
        items.append(
            ConfigItemStatus(
                "STORAGE_LOCAL_PATH",
                "required",
                True,
                False,
                "ok",
                f"Writable directory: {storage_dir}",
            )
        )
    except OSError as exc:
        errors.append(f"STORAGE_LOCAL_PATH is not writable: {exc}")
        items.append(
            ConfigItemStatus(
                "STORAGE_LOCAL_PATH",
                "required",
                False,
                False,
                "error",
                "Storage directory could not be initialized",
            )
        )

    cors_has_wildcard = any(origin.strip() == "*" for origin in settings.cors_origins)
    if settings.environment == "production" and cors_has_wildcard:
        errors.append("CORS_ORIGINS cannot contain '*' wildcard when ENVIRONMENT=production.")
        items.append(
            ConfigItemStatus(
                "CORS_ORIGINS",
                "required",
                True,
                False,
                "error",
                "Wildcard '*' is forbidden in production",
            )
        )
    elif not settings.cors_origins:
        warnings.append("CORS_ORIGINS is empty; browser clients may be blocked.")
        items.append(
            ConfigItemStatus(
                "CORS_ORIGINS",
                "required",
                False,
                False,
                "warning",
                "No CORS origins configured",
            )
        )
    else:
        items.append(
            ConfigItemStatus(
                "CORS_ORIGINS",
                "required",
                True,
                False,
                "ok",
                f"{len(settings.cors_origins)} origin(s) allowlisted",
            )
        )

    # --- Production Security Recommendations ---
    pepper_set = bool((settings.token_pepper or "").strip())
    if settings.environment == "production" and not pepper_set:
        warnings.append(
            "TOKEN_PEPPER is empty in production; configure a 32+ character secret for HMAC token hashing."
        )
        items.append(
            ConfigItemStatus(
                "TOKEN_PEPPER",
                "optional",
                False,
                True,
                "warning",
                "Unset in production (HMAC falls back to plain SHA-256)",
            )
        )
    else:
        items.append(
            ConfigItemStatus(
                "TOKEN_PEPPER",
                "optional",
                pepper_set,
                True,
                "ok",
                "Configured (redacted)" if pepper_set else "Not set (optional in development)",
            )
        )

    # --- Optional Runtime & Tools ---
    ffmpeg_ok = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
    if not ffmpeg_ok:
        warnings.append("ffmpeg/ffprobe binaries were not found on PATH; audio/video assembly and thumbnail composition require FFmpeg.")
    items.append(
        ConfigItemStatus(
            "FFMPEG_BINARY",
            "optional",
            ffmpeg_ok,
            False,
            "ok" if ffmpeg_ok else "warning",
            "ffmpeg and ffprobe detected on PATH" if ffmpeg_ok else "Missing ffmpeg/ffprobe on PATH",
        )
    )

    model_cache_dir = _resolve_repo_path(settings.model_cache_dir)
    items.append(
        ConfigItemStatus(
            "MODEL_CACHE_DIR",
            "optional",
            True,
            False,
            "ok",
            f"Resolved to {model_cache_dir} ({settings.model_cache_persistence})",
        )
    )

    # --- Feature-Specific: YouTube OAuth 2.0 ---
    yt_id_set = bool((settings.youtube_client_id or "").strip())
    yt_secret_set = bool((settings.youtube_client_secret or "").strip())
    yt_configured = yt_id_set and yt_secret_set
    yt_partial = yt_id_set != yt_secret_set
    if yt_partial:
        warnings.append("YouTube OAuth is partially configured (only one of client_id/client_secret is set).")
    items.append(
        ConfigItemStatus(
            "YOUTUBE_OAUTH_CREDENTIALS",
            "feature_specific",
            yt_configured,
            True,
            "warning" if yt_partial else "ok" if yt_configured else "unconfigured",
            (
                "Configured (redacted)"
                if yt_configured
                else "Partial credentials detected"
                if yt_partial
                else "Setup required for live YouTube channel OAuth & upload"
            ),
        )
    )

    yt_enc_key_set = bool((settings.youtube_token_encryption_key or "").strip())
    if settings.environment == "production" and yt_configured and not yt_enc_key_set:
        warnings.append(
            "YOUTUBE_TOKEN_ENCRYPTION_KEY is empty in production while YouTube OAuth is enabled; set a dedicated 32+ char key."
        )
    items.append(
        ConfigItemStatus(
            "YOUTUBE_TOKEN_ENCRYPTION_KEY",
            "feature_specific",
            yt_enc_key_set,
            True,
            "ok" if yt_enc_key_set else ("warning" if yt_configured and settings.environment == "production" else "unconfigured"),
            "Configured (redacted)" if yt_enc_key_set else "Using instance-local 0600 keyfile or derived pepper",
        )
    )

    parsed_redirect = urlparse((settings.youtube_redirect_uri or "").strip())
    redirect_valid = parsed_redirect.scheme in {"http", "https"} and bool(parsed_redirect.netloc)
    if not redirect_valid:
        errors.append("YOUTUBE_REDIRECT_URI must be a valid http(s) URL.")
    items.append(
        ConfigItemStatus(
            "YOUTUBE_REDIRECT_URI",
            "feature_specific",
            redirect_valid,
            False,
            "ok" if redirect_valid else "error",
            settings.youtube_redirect_uri if redirect_valid else "Invalid redirect URI",
        )
    )

    # --- Development-Only Diagnostics ---
    items.append(
        ConfigItemStatus(
            "ENVIRONMENT",
            "development_only",
            True,
            False,
            "ok",
            f"Running in '{settings.environment}' mode (log_level={settings.log_level})",
        )
    )

    return {
        "valid": len(errors) == 0,
        "environment": settings.environment,
        "errors": errors,
        "warnings": warnings,
        "configured_features": {
            "sqlite_persistence": bool(db_url),
            "local_storage": True,
            "ffmpeg_media_tools": ffmpeg_ok,
            "youtube_oauth": yt_configured,
            "runtime_provider": settings.runtime_provider,
        },
        "items": [item.to_dict() for item in items],
    }
