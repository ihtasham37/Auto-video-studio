"""Provider-independent project asset & checkpoint filesystem storage layer."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import tempfile
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from storage.base import StorageAdapter
from utils.paths import sanitize_project_slug

PROJECT_SUBDIRECTORIES: tuple[str, ...] = (
    "scripts",
    "audio",
    "images",
    "videos",
    "thumbnails",
    "subtitles",
    "exports",
    "checkpoints",
    "logs",
)

ASSET_TYPE_SUBDIR_MAP: dict[str, str] = {
    "script": "scripts",
    "audio": "audio",
    "image": "images",
    "video": "videos",
    "thumbnail": "thumbnails",
    "subtitle": "subtitles",
    "export": "exports",
    "log": "logs",
}

ALLOWED_ASSET_EXTENSIONS: dict[str, set[str]] = {
    "script": {".txt", ".md", ".json"},
    "audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "image": {".png", ".jpg", ".jpeg", ".webp"},
    "video": {".mp4", ".mov", ".mkv", ".webm"},
    "thumbnail": {".png", ".jpg", ".jpeg", ".webp"},
    "subtitle": {".srt", ".vtt", ".ass"},
    "export": {".mp4", ".mov", ".mkv", ".webm", ".zip", ".json"},
    "log": {".log", ".txt", ".json"},
}

DEFAULT_MIME_BY_EXT: dict[str, str] = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".json": "application/json",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".srt": "application/x-subrip",
    ".vtt": "text/vtt",
    ".ass": "text/plain",
    ".zip": "application/zip",
    ".log": "text/plain",
}


class StorageSecurityError(ValueError):
    """Raised when a path traversal or disallowed file operation is attempted."""


class UnsupportedStorageProviderError(NotImplementedError):
    """Raised when selecting a future cloud storage provider not yet enabled."""


@dataclass(frozen=True, slots=True)
class StoredAssetFile:
    """Metadata produced when an asset is written or scanned in project storage."""

    filename: str
    asset_type: str
    storage_path: str  # Relative to project root (e.g. "scripts/ab12cd34_narration.txt")
    file_size: int
    mime_type: str
    checksum: str


@dataclass(frozen=True, slots=True)
class AssetIntegrityResult:
    """Result of inspecting and checksum-validating a stored asset on disk."""

    exists: bool
    checksum_valid: bool
    file_size: int | None
    actual_checksum: str | None
    mime_type: str | None


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target_path.parent),
        prefix=f".{target_path.name}_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target_path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def sanitize_asset_filename(raw_filename: str, asset_type: str) -> tuple[str, str]:
    """Validate extension and return (safe_original_name, unique_filename)."""
    if asset_type not in ASSET_TYPE_SUBDIR_MAP:
        raise StorageSecurityError(f"Unsupported asset_type '{asset_type}'.")

    if "\x00" in raw_filename or "/" in raw_filename or "\\" in raw_filename or ".." in raw_filename:
        raise StorageSecurityError("Invalid filename: path separators and traversal tokens are forbidden.")

    basename = Path(raw_filename).name.strip()
    if not basename or basename in {".", ".."}:
        raise StorageSecurityError("Asset filename must not be empty.")

    stem = Path(basename).stem
    ext = Path(basename).suffix.lower()
    allowed_exts = ALLOWED_ASSET_EXTENSIONS[asset_type]
    if ext not in allowed_exts:
        raise StorageSecurityError(
            f"File extension '{ext or '(none)'}' is not allowed for asset type '{asset_type}'."
        )

    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "asset"
    safe_stem = safe_stem[:80]
    unique_name = f"{uuid.uuid4().hex[:8]}_{safe_stem}{ext}"
    return f"{safe_stem}{ext}", unique_name


def compute_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


class ProjectStorageProvider(StorageAdapter, ABC):
    """Future-compatible storage contract for local, Google Drive, and S3 asset providers."""

    @abstractmethod
    def initialize_project_workspace(
        self, project_id: str, manifest: dict[str, Any]
    ) -> Path:
        """Create the canonical project directory tree and write project.json."""

    @abstractmethod
    def write_project_manifest(self, project_id: str, manifest: dict[str, Any]) -> Path:
        """Atomically persist project.json inside the project directory."""

    @abstractmethod
    def read_project_manifest(self, project_id: str) -> dict[str, Any] | None:
        """Read project.json if present and valid."""

    @abstractmethod
    def save_asset(
        self,
        project_id: str,
        asset_type: str,
        original_filename: str,
        content: bytes,
        mime_type: str | None = None,
    ) -> StoredAssetFile:
        """Validate, write atomically, checksum, and store an asset under its type directory."""

    @abstractmethod
    def get_asset_metadata(
        self, project_id: str, relative_storage_path: str
    ) -> AssetIntegrityResult:
        """Inspect file existence, byte size, MIME type, and SHA-256 digest."""

    @abstractmethod
    def verify_asset_checksum(
        self,
        project_id: str,
        relative_storage_path: str,
        expected_checksum: str,
    ) -> AssetIntegrityResult:
        """Verify stored asset exists and matches expected SHA-256 checksum."""

    @abstractmethod
    def delete_asset(self, project_id: str, relative_storage_path: str) -> bool:
        """Safely delete an asset file confined within the project workspace."""

    @abstractmethod
    def list_project_assets(self, project_id: str) -> list[StoredAssetFile]:
        """Scan and return asset files stored across asset subdirectories."""

    @abstractmethod
    def write_checkpoint(
        self, project_id: str, checkpoint_id: str, state_data: dict[str, Any]
    ) -> str:
        """Atomically write an immutable checkpoint JSON file under checkpoints/."""

    @abstractmethod
    def read_checkpoint(self, project_id: str, checkpoint_id: str) -> dict[str, Any] | None:
        """Read and parse a checkpoint JSON file if valid."""

    @abstractmethod
    def list_checkpoint_files(self, project_id: str) -> list[str]:
        """Return stored checkpoint IDs from checkpoints/."""

    @abstractmethod
    def get_project_usage_bytes(self, project_id: str) -> int:
        """Return total disk bytes consumed by a single project directory."""

    @abstractmethod
    def get_total_usage_bytes(self) -> int:
        """Return total disk bytes consumed across all stored projects."""

    @abstractmethod
    def delete_project_workspace(self, project_id: str) -> bool:
        """Safely delete a project's entire local directory tree."""


class LocalStorageProvider(ProjectStorageProvider):
    """Local filesystem storage provider implementing atomic writes and strict path confinement."""

    def __init__(self, base_dir: Path | str) -> None:
        self._base_dir = Path(base_dir).resolve()
        self._base_dir.mkdir(parents=True, exist_ok=True)

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    @property
    def adapter_name(self) -> str:
        return "local"

    def resolve_project_root(self, project_id: str) -> Path:
        if (
            not project_id
            or "\x00" in project_id
            or "/" in project_id
            or "\\" in project_id
            or ".." in project_id
        ):
            raise StorageSecurityError("Invalid project identifier: path traversal characters are forbidden.")
        try:
            slug = sanitize_project_slug(project_id)
        except ValueError as exc:
            raise StorageSecurityError(str(exc)) from exc
        if slug != project_id:
            raise StorageSecurityError("Invalid project identifier characters.")
        candidate = (self._base_dir / slug).resolve()
        if not self._is_strictly_within(candidate, self._base_dir):
            raise StorageSecurityError("Project path escapes configured storage root.")
        return candidate

    def is_available(self) -> bool:
        return self._base_dir.exists() and self._base_dir.is_dir()

    @staticmethod
    def _is_strictly_within(candidate: Path, parent: Path) -> bool:
        try:
            candidate.relative_to(parent)
        except ValueError:
            return False
        candidate_str = str(candidate)
        parent_str = str(parent)
        return candidate_str != parent_str and candidate_str.startswith(parent_str + os.sep)

    def _resolve_within_project(self, project_id: str, relative_path: str) -> Path:
        if not relative_path or "\x00" in relative_path:
            raise StorageSecurityError("Storage path must not be empty or contain null bytes.")
        normalized_rel = relative_path.replace("\\", "/").lstrip("/")
        if Path(relative_path).is_absolute() or ".." in Path(normalized_rel).parts:
            raise StorageSecurityError("Path traversal outside project directory is forbidden.")

        project_root = self.resolve_project_root(project_id)
        resolved = (project_root / normalized_rel).resolve()
        if not self._is_strictly_within(resolved, project_root):
            raise StorageSecurityError("Resolved asset path escapes project workspace.")
        return resolved

    def initialize_project_workspace(
        self, project_id: str, manifest: dict[str, Any]
    ) -> Path:
        project_root = self.resolve_project_root(project_id)
        project_root.mkdir(parents=True, exist_ok=True)
        for subdir in PROJECT_SUBDIRECTORIES:
            (project_root / subdir).mkdir(parents=True, exist_ok=True)
        self.write_project_manifest(project_id, manifest)
        return project_root

    def write_project_manifest(self, project_id: str, manifest: dict[str, Any]) -> Path:
        project_root = self.resolve_project_root(project_id)
        project_root.mkdir(parents=True, exist_ok=True)
        manifest_path = self._resolve_within_project(project_id, "project.json")
        payload = json.dumps(manifest, indent=2, sort_keys=True, default=str).encode("utf-8")
        _atomic_write_bytes(manifest_path, payload)
        return manifest_path

    def read_project_manifest(self, project_id: str) -> dict[str, Any] | None:
        manifest_path = self._resolve_within_project(project_id, "project.json")
        if not manifest_path.exists():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def save_asset(
        self,
        project_id: str,
        asset_type: str,
        original_filename: str,
        content: bytes,
        mime_type: str | None = None,
    ) -> StoredAssetFile:
        if not content:
            raise StorageSecurityError("Asset file content must not be empty.")
        _, unique_name = sanitize_asset_filename(original_filename, asset_type)
        subdir = ASSET_TYPE_SUBDIR_MAP[asset_type]
        relative_path = f"{subdir}/{unique_name}"
        target_path = self._resolve_within_project(project_id, relative_path)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        _atomic_write_bytes(target_path, content)
        checksum = compute_sha256_bytes(content)
        ext = Path(unique_name).suffix.lower()
        guessed_mime, _ = mimetypes.guess_type(unique_name)
        resolved_mime = mime_type or DEFAULT_MIME_BY_EXT.get(ext) or guessed_mime or "application/octet-stream"

        return StoredAssetFile(
            filename=unique_name,
            asset_type=asset_type,
            storage_path=relative_path,
            file_size=len(content),
            mime_type=resolved_mime,
            checksum=checksum,
        )

    def get_asset_metadata(
        self, project_id: str, relative_storage_path: str
    ) -> AssetIntegrityResult:
        target = self._resolve_within_project(project_id, relative_storage_path)
        if not target.exists() or not target.is_file():
            return AssetIntegrityResult(
                exists=False,
                checksum_valid=False,
                file_size=None,
                actual_checksum=None,
                mime_type=None,
            )
        size = target.stat().st_size
        checksum = compute_sha256_file(target)
        ext = target.suffix.lower()
        guessed_mime, _ = mimetypes.guess_type(target.name)
        resolved_mime = DEFAULT_MIME_BY_EXT.get(ext) or guessed_mime or "application/octet-stream"
        return AssetIntegrityResult(
            exists=True,
            checksum_valid=True,
            file_size=size,
            actual_checksum=checksum,
            mime_type=resolved_mime,
        )

    def verify_asset_checksum(
        self,
        project_id: str,
        relative_storage_path: str,
        expected_checksum: str,
    ) -> AssetIntegrityResult:
        meta = self.get_asset_metadata(project_id, relative_storage_path)
        if not meta.exists or meta.actual_checksum is None:
            return meta
        matches = meta.actual_checksum.lower() == expected_checksum.strip().lower()
        return AssetIntegrityResult(
            exists=True,
            checksum_valid=matches,
            file_size=meta.file_size,
            actual_checksum=meta.actual_checksum,
            mime_type=meta.mime_type,
        )

    def delete_asset(self, project_id: str, relative_storage_path: str) -> bool:
        target = self._resolve_within_project(project_id, relative_storage_path)
        if not target.exists() or not target.is_file():
            return False
        target.unlink()
        return True

    def list_project_assets(self, project_id: str) -> list[StoredAssetFile]:
        project_root = self.resolve_project_root(project_id)
        if not project_root.exists():
            return []
        found: list[StoredAssetFile] = []
        for asset_type, subdir in ASSET_TYPE_SUBDIR_MAP.items():
            folder = project_root / subdir
            if not folder.exists() or not folder.is_dir():
                continue
            for entry in sorted(folder.iterdir()):
                if not entry.is_file() or entry.name.startswith("."):
                    continue
                rel = f"{subdir}/{entry.name}"
                ext = entry.suffix.lower()
                guessed_mime, _ = mimetypes.guess_type(entry.name)
                resolved_mime = DEFAULT_MIME_BY_EXT.get(ext) or guessed_mime or "application/octet-stream"
                found.append(
                    StoredAssetFile(
                        filename=entry.name,
                        asset_type=asset_type,
                        storage_path=rel,
                        file_size=entry.stat().st_size,
                        mime_type=resolved_mime,
                        checksum=compute_sha256_file(entry),
                    )
                )
        return found

    def write_checkpoint(
        self, project_id: str, checkpoint_id: str, state_data: dict[str, Any]
    ) -> str:
        safe_chk = sanitize_project_slug(checkpoint_id)
        rel_path = f"checkpoints/{safe_chk}.json"
        target = self._resolve_within_project(project_id, rel_path)
        payload = json.dumps(state_data, indent=2, sort_keys=True, default=str).encode("utf-8")
        _atomic_write_bytes(target, payload)
        return rel_path

    def read_checkpoint(self, project_id: str, checkpoint_id: str) -> dict[str, Any] | None:
        safe_chk = sanitize_project_slug(checkpoint_id)
        target = self._resolve_within_project(project_id, f"checkpoints/{safe_chk}.json")
        if not target.exists() or not target.is_file():
            return None
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def list_checkpoint_files(self, project_id: str) -> list[str]:
        chk_dir = self.resolve_project_root(project_id) / "checkpoints"
        if not chk_dir.exists() or not chk_dir.is_dir():
            return []
        return sorted(
            p.stem
            for p in chk_dir.iterdir()
            if p.is_file() and p.suffix == ".json" and not p.name.startswith(".")
        )

    def get_project_usage_bytes(self, project_id: str) -> int:
        project_root = self.resolve_project_root(project_id)
        if not project_root.exists():
            return 0
        total = 0
        for item in project_root.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
        return total

    def get_total_usage_bytes(self) -> int:
        if not self._base_dir.exists():
            return 0
        total = 0
        for item in self._base_dir.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
        return total

    def delete_project_workspace(self, project_id: str) -> bool:
        project_root = self.resolve_project_root(project_id)
        if not project_root.exists():
            return False
        if not self._is_strictly_within(project_root, self._base_dir):
            raise StorageSecurityError("Refusing to delete path outside configured storage root.")
        shutil.rmtree(project_root)
        return True


def get_project_storage_provider(
    backend: str,
    base_dir: Path | str,
) -> ProjectStorageProvider:
    """Factory resolving configured storage provider (future cloud providers plug in here)."""
    normalized = backend.strip().lower()
    if normalized == "local":
        return LocalStorageProvider(base_dir)
    if normalized in {"google_drive", "s3"}:
        raise UnsupportedStorageProviderError(
            f"Storage provider '{normalized}' is reserved for a future phase. Use 'local' for Phase 5."
        )
    raise ValueError(f"Unknown storage backend '{backend}'.")
