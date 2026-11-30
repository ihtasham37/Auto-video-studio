"""Environment helper utilities for DocuStudio_AI."""

import os


def get_env_str(key: str, default: str = "") -> str:
    """Read an environment variable as a stripped string."""
    return os.getenv(key, default).strip()


def get_env_list(key: str, default: list[str] | None = None, sep: str = ",") -> list[str]:
    """Parse a delimiter-separated environment variable into a clean list."""
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return list(default) if default else []
    return [item.strip() for item in raw.split(sep) if item.strip()]
