"""Safe workspace and project path resolution utilities."""

from pathlib import Path


def get_repo_root() -> Path:
    """Resolve the DocuStudio_AI monorepo root directory."""
    return Path(__file__).resolve().parent.parent


def sanitize_project_slug(project_id: str) -> str:
    """Sanitize a project identifier to prevent path traversal."""
    cleaned = "".join(ch for ch in project_id if ch.isalnum() or ch in ("-", "_"))
    if not cleaned:
        raise ValueError("Invalid project identifier: must contain alphanumeric characters.")
    return cleaned
