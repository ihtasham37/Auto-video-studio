"""Abstract storage adapter contract for project checkpoints and recovery."""

from abc import ABC, abstractmethod
from pathlib import Path


class StorageAdapter(ABC):
    """Defines a unified persistence contract for Google Drive and local storage backends."""

    @property
    @abstractmethod
    def adapter_name(self) -> str:
        """Identifier of the active storage adapter (e.g. 'local', 'google_drive')."""

    @abstractmethod
    def resolve_project_root(self, project_id: str) -> Path:
        """Return the base directory path for a given project's checkpoints and assets."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if the underlying storage medium is mounted and accessible."""
