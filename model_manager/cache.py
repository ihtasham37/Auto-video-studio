"""Model weight cache management, integrity verification, and disk accounting."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any

from model_manager.schemas import (
    CATEGORY_CACHE_DIR_MAP,
    CacheEntryInfo,
    ModelCategory,
    ModelDefinition,
    StoragePersistenceType,
    utcnow_iso,
    validate_model_id,
)

CACHE_SUBDIRECTORIES = (
    "text",
    "image",
    "video",
    "audio",
    "speech",
    "upscaling",
    "enhancement",
    "metadata",
)


class ModelCacheManager:
    """Manages structured model weight storage, metadata manifests, checksums, and cleanup."""

    def __init__(
        self,
        cache_dir: str | Path = "./model_cache",
        *,
        persistence_type: StoragePersistenceType | str = StoragePersistenceType.PERSISTENT,
    ) -> None:
        self._root = Path(cache_dir).resolve()
        self._persistence_type = (
            persistence_type
            if isinstance(persistence_type, StoragePersistenceType)
            else StoragePersistenceType(persistence_type)
        )
        self._lock = threading.RLock()
        self._ensure_layout()

    @property
    def cache_dir(self) -> Path:
        return self._root

    @property
    def persistence_type(self) -> StoragePersistenceType:
        return self._persistence_type

    def _ensure_layout(self) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        for sub in CACHE_SUBDIRECTORIES:
            (self._root / sub).mkdir(parents=True, exist_ok=True)

    def _confine(self, candidate: Path) -> Path:
        resolved = candidate.resolve()
        try:
            resolved.relative_to(self._root)
        except ValueError as exc:
            raise ValueError("Unsafe model cache path traversal detected.") from exc
        return resolved

    def model_directory(self, model_id: str, category: ModelCategory) -> Path:
        safe_id = validate_model_id(model_id)
        subdir = CATEGORY_CACHE_DIR_MAP[category]
        return self._confine(self._root / subdir / safe_id)

    def metadata_path(self, model_id: str) -> Path:
        safe_id = validate_model_id(model_id)
        return self._confine(self._root / "metadata" / f"{safe_id}.json")

    def compute_directory_digest(self, directory: Path) -> tuple[str | None, int, int, list[str]]:
        """Compute deterministic SHA-256 manifest digest, total bytes, file count, and partial files."""
        target = self._confine(directory)
        if not target.exists():
            return None, 0, 0, []

        hasher = hashlib.sha256()
        total_bytes = 0
        file_count = 0
        partial_files: list[str] = []

        files = sorted(
            (p for p in target.rglob("*") if p.is_file()),
            key=lambda p: p.relative_to(target).as_posix(),
        )
        for file_path in files:
            rel = file_path.relative_to(target).as_posix()
            if rel.endswith(".incomplete") or rel.endswith(".part") or rel.endswith(".tmp"):
                partial_files.append(rel)
                continue
            size = file_path.stat().st_size
            total_bytes += size
            file_count += 1
            hasher.update(rel.encode("utf-8"))
            hasher.update(str(size).encode("utf-8"))
            with file_path.open("rb") as handle:
                while chunk := handle.read(65536):
                    hasher.update(chunk)

        if file_count == 0:
            return None, total_bytes, 0, partial_files
        return hasher.hexdigest(), total_bytes, file_count, partial_files

    def compute_file_sha256(self, file_path: Path) -> str:
        target = self._confine(file_path)
        hasher = hashlib.sha256()
        with target.open("rb") as handle:
            while chunk := handle.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    def register_cached_model(
        self,
        model: ModelDefinition,
        *,
        version: str | None = None,
        storage_persistence_type: StoragePersistenceType | None = None,
    ) -> CacheEntryInfo:
        """Scan a downloaded model directory, compute SHA-256 digest, and write metadata."""
        with self._lock:
            self._ensure_layout()
            model_dir = self.model_directory(model.model_id, model.category)
            model_dir.mkdir(parents=True, exist_ok=True)
            digest, size_bytes, file_count, partial_files = self.compute_directory_digest(model_dir)
            now = utcnow_iso()
            is_complete = file_count > 0 and len(partial_files) == 0
            entry = CacheEntryInfo(
                model_id=model.model_id,
                category=model.category,
                huggingface_repo=model.huggingface_repo,
                version=version or model.version,
                local_path=str(model_dir),
                size_bytes=size_bytes,
                checksum_sha256=digest,
                checksum_verified=is_complete and digest is not None,
                is_complete=is_complete,
                storage_persistence_type=storage_persistence_type or self._persistence_type,
                downloaded_at=now,
                last_used_at=now,
                file_count=file_count,
                partial_files=partial_files,
                error_message=(
                    f"Partial files found: {', '.join(partial_files)}"
                    if partial_files
                    else ("No weight files found in cache directory." if file_count == 0 else None)
                ),
            )
            self._write_metadata(entry)
            return entry

    def _write_metadata(self, entry: CacheEntryInfo) -> None:
        meta_file = self.metadata_path(entry.model_id)
        tmp_file = meta_file.with_suffix(".json.tmp")
        tmp_file.write_text(json.dumps(entry.to_dict(), indent=2), encoding="utf-8")
        os.replace(tmp_file, meta_file)

    def get_entry(self, model_id: str, *, verify_integrity: bool = False) -> CacheEntryInfo | None:
        safe_id = validate_model_id(model_id)
        with self._lock:
            meta_file = self.metadata_path(safe_id)
            if not meta_file.exists():
                return None
            try:
                raw: dict[str, Any] = json.loads(meta_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None

            entry = CacheEntryInfo(
                model_id=str(raw["model_id"]),
                category=ModelCategory(str(raw["category"])),
                huggingface_repo=str(raw["huggingface_repo"]),
                version=str(raw.get("version") or "main"),
                local_path=str(raw["local_path"]),
                size_bytes=int(raw.get("size_bytes") or 0),
                checksum_sha256=raw.get("checksum_sha256"),
                checksum_verified=bool(raw.get("checksum_verified", False)),
                is_complete=bool(raw.get("is_complete", False)),
                storage_persistence_type=StoragePersistenceType(
                    str(raw.get("storage_persistence_type") or self._persistence_type.value)
                ),
                downloaded_at=str(raw.get("downloaded_at") or utcnow_iso()),
                last_used_at=str(raw.get("last_used_at") or utcnow_iso()),
                file_count=int(raw.get("file_count") or 0),
                partial_files=[str(p) for p in (raw.get("partial_files") or [])],
                error_message=raw.get("error_message"),
            )
            if verify_integrity:
                return self.validate_entry(entry)
            return entry

    def validate_entry(self, entry: CacheEntryInfo) -> CacheEntryInfo:
        with self._lock:
            target = self._confine(Path(entry.local_path))
            if not target.exists():
                entry.is_complete = False
                entry.checksum_verified = False
                entry.size_bytes = 0
                entry.file_count = 0
                entry.error_message = "Model cache directory does not exist on disk."
                self._write_metadata(entry)
                return entry

            digest, size_bytes, file_count, partial_files = self.compute_directory_digest(target)
            entry.size_bytes = size_bytes
            entry.file_count = file_count
            entry.partial_files = partial_files

            if partial_files:
                entry.is_complete = False
                entry.checksum_verified = False
                entry.error_message = f"Incomplete download artifacts detected: {', '.join(partial_files)}"
            elif file_count == 0 or digest is None:
                entry.is_complete = False
                entry.checksum_verified = False
                entry.error_message = "Cache directory contains no completed model files."
            elif entry.checksum_sha256 and digest != entry.checksum_sha256:
                entry.is_complete = False
                entry.checksum_verified = False
                entry.error_message = "Checksum mismatch detected in cached model files."
            else:
                entry.is_complete = True
                entry.checksum_sha256 = digest
                entry.checksum_verified = True
                entry.error_message = None

            self._write_metadata(entry)
            return entry

    def touch_last_used(self, model_id: str) -> CacheEntryInfo | None:
        with self._lock:
            entry = self.get_entry(model_id, verify_integrity=False)
            if entry is None:
                return None
            entry.last_used_at = utcnow_iso()
            self._write_metadata(entry)
            return entry

    def list_entries(self, *, verify_integrity: bool = False) -> list[CacheEntryInfo]:
        with self._lock:
            self._ensure_layout()
            meta_dir = self._root / "metadata"
            entries: list[CacheEntryInfo] = []
            for meta_file in sorted(meta_dir.glob("*.json")):
                entry = self.get_entry(meta_file.stem, verify_integrity=verify_integrity)
                if entry is not None:
                    entries.append(entry)
            entries.sort(key=lambda item: item.last_used_at, reverse=True)
            return entries

    def delete_model_cache(self, model_id: str, category: ModelCategory | None = None) -> bool:
        safe_id = validate_model_id(model_id)
        with self._lock:
            removed = False
            existing = self.get_entry(safe_id)
            if existing is not None:
                target = self._confine(Path(existing.local_path))
                if target.exists():
                    shutil.rmtree(target)
                    removed = True
            elif category is not None:
                target = self.model_directory(safe_id, category)
                if target.exists():
                    shutil.rmtree(target)
                    removed = True
            else:
                for sub in set(CATEGORY_CACHE_DIR_MAP.values()):
                    candidate = self._confine(self._root / sub / safe_id)
                    if candidate.exists():
                        shutil.rmtree(candidate)
                        removed = True

            meta_file = self.metadata_path(safe_id)
            if meta_file.exists():
                meta_file.unlink()
                removed = True
            return removed

    def disk_usage_summary(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_layout()
            entries = self.list_entries(verify_integrity=False)
            total_cached_bytes = sum(e.size_bytes for e in entries)
            usage = shutil.disk_usage(self._root)
            return {
                "cache_dir": str(self._root),
                "persistence_type": self._persistence_type.value,
                "cached_models_count": len(entries),
                "complete_models_count": sum(1 for e in entries if e.is_complete),
                "incomplete_models_count": sum(1 for e in entries if not e.is_complete),
                "total_cached_bytes": total_cached_bytes,
                "disk_total_bytes": int(usage.total),
                "disk_free_bytes": int(usage.free),
            }
