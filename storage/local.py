"""Local filesystem storage adapter skeleton for development and recovery testing."""

from pathlib import Path

from storage.base import StorageAdapter
from utils.paths import sanitize_project_slug


class LocalStorageAdapter(StorageAdapter):
    """Stores project manifests and checkpoints under a configurable local directory."""

    def __init__(self, base_dir: Path | str) -> None:
        self._base_dir = Path(base_dir).resolve()

    @property
    def adapter_name(self) -> str:
        return "local"

    def resolve_project_root(self, project_id: str) -> Path:
        slug = sanitize_project_slug(project_id)
        return self._base_dir / slug

    def is_available(self) -> bool:
        return self._base_dir.exists() and self._base_dir.is_dir()
