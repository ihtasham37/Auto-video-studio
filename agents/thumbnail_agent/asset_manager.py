"""Atomic thumbnail asset write & SHA-256 helpers."""

from __future__ import annotations

import hashlib
from pathlib import Path

from storage.project_storage import ProjectStorageProvider, StoredAssetFile


def save_thumbnail_bytes_atomically(
    *,
    storage: ProjectStorageProvider,
    project_id: str,
    filename: str,
    content: bytes,
    mime_type: str,
) -> StoredAssetFile:
    return storage.save_asset(
        project_id=project_id,
        asset_type="thumbnail",
        original_filename=filename,
        content=content,
        mime_type=mime_type,
    )


def compute_bytes_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
