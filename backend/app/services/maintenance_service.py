"""Phase 12 storage monitoring, orphan-safe cleanup, and verified SQLite/workspace backup & restore."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT, Settings
from app.core.exceptions import AppException
from app.db.base import dispose_database_engines, get_engine, resolve_database_url
from app.db.migrations import get_migration_status, run_migrations
from app.db.models import (
    AudioAssetModel,
    CheckpointModel,
    ProjectAssetModel,
    ProjectModel,
    RenderAssetModel,
    SceneAssetModel,
    ScriptModel,
    ThumbnailAssetModel,
)
from storage.project_storage import ASSET_TYPE_SUBDIR_MAP, LocalStorageProvider


def _resolve_dir(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


class MaintenanceService:
    """Operational storage health, orphan-safe cleanup, backup, and restore operations."""

    def __init__(self, db: Session | None, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self._storage_root = _resolve_dir(settings.storage_local_path)
        self._runtime_dir = _resolve_dir(settings.runtime_state_dir)
        self._model_cache_dir = _resolve_dir(settings.model_cache_dir)
        self._backup_dir = (self._storage_root.parent / "backups").resolve()

    def _sqlite_db_path(self) -> Path | None:
        resolved_url = resolve_database_url(self._settings.database_url)
        if not resolved_url.startswith("sqlite:///") or ":memory:" in resolved_url:
            return None
        return Path(resolved_url.removeprefix("sqlite:///")).resolve()

    def get_storage_health(self) -> dict[str, Any]:
        """Return disk capacity, DB file size, project storage usage, and model cache size."""
        self._storage_root.mkdir(parents=True, exist_ok=True)
        disk = shutil.disk_usage(self._storage_root)

        db_path = self._sqlite_db_path()
        db_bytes = 0
        if db_path is not None:
            for suffix in ("", "-wal", "-shm"):
                cand = Path(f"{db_path}{suffix}")
                if cand.is_file():
                    db_bytes += cand.stat().st_size

        storage_provider = LocalStorageProvider(self._storage_root)
        projects_breakdown: list[dict[str, Any]] = []
        if self._storage_root.exists():
            for child in sorted(self._storage_root.iterdir()):
                if child.is_dir() and not child.name.startswith("."):
                    projects_breakdown.append(
                        {
                            "project_id": child.name,
                            "bytes": _dir_size_bytes(child),
                        }
                    )

        total_project_bytes = storage_provider.get_total_usage_bytes()
        model_cache_bytes = _dir_size_bytes(self._model_cache_dir)
        runtime_bytes = _dir_size_bytes(self._runtime_dir)
        backups_bytes = _dir_size_bytes(self._backup_dir)

        return {
            "disk": {
                "path": str(self._storage_root),
                "total_bytes": disk.total,
                "used_bytes": disk.used,
                "free_bytes": disk.free,
                "free_percent": round((disk.free / disk.total) * 100.0, 2) if disk.total > 0 else 0.0,
            },
            "database_bytes": db_bytes,
            "projects_total_bytes": total_project_bytes,
            "model_cache_bytes": model_cache_bytes,
            "runtime_state_bytes": runtime_bytes,
            "backups_bytes": backups_bytes,
            "project_count_on_disk": len(projects_breakdown),
            "projects": projects_breakdown,
        }

    def _collect_referenced_storage_paths(self) -> set[str]:
        """Collect every relative storage path referenced across all DB asset tables.

        Returned items take the form '<project_id>/<relative_path>'.
        """
        if self._db is None:
            raise RuntimeError("Database session is required for referenced-asset verification.")

        referenced: set[str] = set()
        for row in self._db.scalars(select(ProjectAssetModel)).all():
            rel = str(row.storage_path).replace("\\", "/").lstrip("/")
            referenced.add(f"{row.project_id}/{rel}")

        # Audio/Scene/Render/Thumbnail assets link to ProjectAssetModel via asset_id; resolve extra direct paths if any
        for aud in self._db.scalars(select(AudioAssetModel)).all():
            if aud.asset_id:
                pa = self._db.get(ProjectAssetModel, aud.asset_id)
                if pa is not None:
                    referenced.add(f"{pa.project_id}/{pa.storage_path.replace(chr(92), '/').lstrip('/')}")

        for sa in self._db.scalars(select(SceneAssetModel)).all():
            if sa.asset_id:
                pa = self._db.get(ProjectAssetModel, sa.asset_id)
                if pa is not None:
                    referenced.add(f"{pa.project_id}/{pa.storage_path.replace(chr(92), '/').lstrip('/')}")

        for ra in self._db.scalars(select(RenderAssetModel)).all():
            if ra.asset_id:
                pa = self._db.get(ProjectAssetModel, ra.asset_id)
                if pa is not None:
                    referenced.add(f"{pa.project_id}/{pa.storage_path.replace(chr(92), '/').lstrip('/')}")

        for ta in self._db.scalars(select(ThumbnailAssetModel)).all():
            if ta.asset_id:
                pa = self._db.get(ProjectAssetModel, ta.asset_id)
                if pa is not None:
                    referenced.add(f"{pa.project_id}/{pa.storage_path.replace(chr(92), '/').lstrip('/')}")

        for chk in self._db.scalars(select(CheckpointModel)).all():
            referenced.add(f"{chk.project_id}/checkpoints/{chk.checkpoint_id}.json")

        return referenced

    def scan_and_cleanup(
        self,
        *,
        dry_run: bool = True,
        clean_temp: bool = True,
        clean_orphans: bool = False,
    ) -> dict[str, Any]:
        """Detect temp files and unreferenced orphan files without ever touching referenced assets."""
        referenced = self._collect_referenced_storage_paths()
        asset_subdirs = set(ASSET_TYPE_SUBDIR_MAP.values()) | {"checkpoints"}

        temp_files: list[dict[str, Any]] = []
        orphan_files: list[dict[str, Any]] = []
        deleted_files: list[str] = []
        reclaimed_bytes = 0

        if self._storage_root.exists():
            for proj_dir in sorted(self._storage_root.iterdir()):
                if not proj_dir.is_dir() or proj_dir.name.startswith("."):
                    continue
                pid = proj_dir.name
                for item in proj_dir.rglob("*"):
                    if not item.is_file():
                        continue
                    rel_to_proj = item.relative_to(proj_dir).as_posix()
                    full_key = f"{pid}/{rel_to_proj}"
                    top_dir = rel_to_proj.split("/", 1)[0]

                    # Temp files created during interrupted atomic writes or FFmpeg staging
                    if item.name.endswith(".tmp") or item.name.startswith(".tmp"):
                        size = item.stat().st_size
                        temp_files.append({"path": full_key, "bytes": size})
                        if not dry_run and clean_temp:
                            item.unlink(missing_ok=True)
                            deleted_files.append(full_key)
                            reclaimed_bytes += size
                        continue

                    if rel_to_proj == "project.json" or top_dir not in asset_subdirs:
                        continue

                    if full_key not in referenced:
                        size = item.stat().st_size
                        orphan_files.append({"path": full_key, "bytes": size})
                        if not dry_run and clean_orphans:
                            item.unlink(missing_ok=True)
                            deleted_files.append(full_key)
                            reclaimed_bytes += size

        return {
            "dry_run": dry_run,
            "referenced_count": len(referenced),
            "temp_files": temp_files,
            "orphan_files": orphan_files,
            "deleted_count": len(deleted_files),
            "deleted_files": deleted_files,
            "reclaimed_bytes": reclaimed_bytes,
        }

    def list_backups(self) -> list[dict[str, Any]]:
        """List verified backup archives stored in the backups directory."""
        if not self._backup_dir.exists():
            return []
        entries: list[dict[str, Any]] = []
        for path in sorted(self._backup_dir.glob("docustudio_backup_*.tar.gz"), reverse=True):
            stat = path.stat()
            entries.append(
                {
                    "filename": path.name,
                    "path": str(path),
                    "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    "sha256": _sha256_file(path),
                }
            )
        return entries

    def create_backup(self, *, backup_dir: Path | str | None = None) -> dict[str, Any]:
        """Create a consistent SQLite + project workspace backup archive with SHA-256 manifest."""
        db_path = self._sqlite_db_path()
        if db_path is None or not db_path.exists():
            raise AppException(
                message="File-backed SQLite database is required to create a snapshot backup.",
                code="BACKUP_UNSUPPORTED_DATABASE",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        out_dir = Path(backup_dir).resolve() if backup_dir else self._backup_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        archive_name = f"docustudio_backup_{stamp}.tar.gz"
        archive_path = (out_dir / archive_name).resolve()

        with tempfile.TemporaryDirectory(prefix="ds_backup_") as tmp:
            tmp_root = Path(tmp)
            db_snapshot = tmp_root / "docustudio.db"

            # Native SQLite Online Backup API (safe under concurrent WAL reads/writes)
            src_conn = sqlite3.connect(str(db_path))
            dst_conn = sqlite3.connect(str(db_snapshot))
            try:
                src_conn.backup(dst_conn)
                integrity_row = dst_conn.execute("PRAGMA integrity_check").fetchone()
                if not integrity_row or str(integrity_row[0]).lower() != "ok":
                    raise RuntimeError(f"Backup SQLite integrity_check failed: {integrity_row}")
            finally:
                dst_conn.close()
                src_conn.close()

            staged_projects = tmp_root / "projects"
            staged_projects.mkdir(parents=True, exist_ok=True)
            file_hashes: dict[str, str] = {"database/docustudio.db": _sha256_file(db_snapshot)}

            if self._storage_root.exists():
                for item in sorted(self._storage_root.rglob("*")):
                    if not item.is_file() or item.name.endswith(".tmp"):
                        continue
                    rel = item.relative_to(self._storage_root).as_posix()
                    dest = staged_projects / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dest)
                    file_hashes[f"projects/{rel}"] = _sha256_file(dest)

            engine = get_engine(self._settings.database_url)
            migrations_info = get_migration_status(engine)
            manifest = {
                "format_version": "1.0",
                "app_version": self._settings.app_version,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "schema_version": migrations_info["current_version"],
                "file_count": len(file_hashes),
                "files": file_hashes,
            }
            manifest_path = tmp_root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")

            fd, tmp_tar = tempfile.mkstemp(dir=str(out_dir), prefix=".backup_", suffix=".tar.gz.tmp")
            os.close(fd)
            try:
                with tarfile.open(tmp_tar, "w:gz") as tf:
                    tf.add(manifest_path, arcname="manifest.json")
                    tf.add(db_snapshot, arcname="database/docustudio.db")
                    for item in sorted(staged_projects.rglob("*")):
                        if item.is_file():
                            rel = item.relative_to(staged_projects).as_posix()
                            tf.add(item, arcname=f"projects/{rel}")
                os.replace(tmp_tar, archive_path)
            finally:
                if os.path.exists(tmp_tar):
                    try:
                        os.unlink(tmp_tar)
                    except OSError:
                        pass

        return {
            "filename": archive_path.name,
            "path": str(archive_path),
            "size_bytes": archive_path.stat().st_size,
            "sha256": _sha256_file(archive_path),
            "file_count": len(file_hashes),
            "schema_version": manifest["schema_version"],
            "created_at": manifest["created_at"],
        }

    def restore_backup(
        self,
        archive_filename_or_path: str,
        *,
        target_database_url: str | None = None,
        target_storage_dir: Path | str | None = None,
    ) -> dict[str, Any]:
        """Verify SHA-256 manifest, unpack safely, and restore SQLite DB + project workspaces."""
        candidate = Path(archive_filename_or_path)
        if not candidate.is_absolute():
            candidate = (self._backup_dir / archive_filename_or_path).resolve()
            if not str(candidate).startswith(str(self._backup_dir) + os.sep):
                raise AppException(
                    message="Backup filename escapes configured backup directory.",
                    code="INVALID_BACKUP_PATH",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
        if not candidate.is_file():
            raise AppException(
                message="Backup archive not found.",
                code="BACKUP_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        dest_db_url = resolve_database_url(target_database_url or self._settings.database_url)
        if not dest_db_url.startswith("sqlite:///") or ":memory:" in dest_db_url:
            raise AppException(
                message="Target restore database must be a file-backed SQLite database.",
                code="BACKUP_UNSUPPORTED_DATABASE",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        dest_db_path = Path(dest_db_url.removeprefix("sqlite:///")).resolve()
        dest_storage_dir = (
            Path(target_storage_dir).resolve() if target_storage_dir else self._storage_root
        )

        with tempfile.TemporaryDirectory(prefix="ds_restore_") as tmp:
            extract_root = Path(tmp)
            with tarfile.open(candidate, "r:gz") as tf:
                for member in tf.getmembers():
                    if member.issym() or member.islnk():
                        raise AppException(
                            message="Backup archive contains disallowed symbolic links.",
                            code="INVALID_BACKUP_ARCHIVE",
                            status_code=status.HTTP_400_BAD_REQUEST,
                        )
                    member_path = Path(member.name)
                    if member_path.is_absolute() or ".." in member_path.parts:
                        raise AppException(
                            message="Backup archive contains unsafe path traversal entries.",
                            code="INVALID_BACKUP_ARCHIVE",
                            status_code=status.HTTP_400_BAD_REQUEST,
                        )
                    target = (extract_root / member_path).resolve()
                    if target != extract_root and not str(target).startswith(str(extract_root) + os.sep):
                        raise AppException(
                            message="Backup archive entry escapes extraction directory.",
                            code="INVALID_BACKUP_ARCHIVE",
                            status_code=status.HTTP_400_BAD_REQUEST,
                        )
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                    elif member.isfile():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        src_file = tf.extractfile(member)
                        if src_file is None:
                            raise AppException(
                                message=f"Failed to read archive member {member.name}.",
                                code="INVALID_BACKUP_ARCHIVE",
                                status_code=status.HTTP_400_BAD_REQUEST,
                            )
                        with src_file, target.open("wb") as dst_file:
                            shutil.copyfileobj(src_file, dst_file)

            manifest_file = extract_root / "manifest.json"
            if not manifest_file.is_file():
                raise AppException(
                    message="Backup archive is missing manifest.json.",
                    code="INVALID_BACKUP_ARCHIVE",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            expected_files: dict[str, str] = manifest.get("files") or {}
            if "database/docustudio.db" not in expected_files:
                raise AppException(
                    message="Backup manifest missing database snapshot.",
                    code="INVALID_BACKUP_ARCHIVE",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

            # Verify every archived file SHA-256 BEFORE modifying live state
            for rel_path, expected_sha in expected_files.items():
                extracted_item = (extract_root / rel_path).resolve()
                if not str(extracted_item).startswith(str(extract_root) + os.sep) or not extracted_item.is_file():
                    raise AppException(
                        message=f"Archived file missing from backup: {rel_path}",
                        code="CORRUPT_BACKUP_ARCHIVE",
                        status_code=status.HTTP_400_BAD_REQUEST,
                    )
                actual_sha = _sha256_file(extracted_item)
                if actual_sha.lower() != str(expected_sha).lower():
                    raise AppException(
                        message=f"Checksum mismatch during restore verification for {rel_path}.",
                        code="CORRUPT_BACKUP_ARCHIVE",
                        status_code=status.HTTP_400_BAD_REQUEST,
                    )

            # Verify extracted SQLite integrity before swapping
            extracted_db = extract_root / "database" / "docustudio.db"
            check_conn = sqlite3.connect(str(extracted_db))
            try:
                integrity_row = check_conn.execute("PRAGMA integrity_check").fetchone()
                if not integrity_row or str(integrity_row[0]).lower() != "ok":
                    raise AppException(
                        message="Restored SQLite snapshot failed integrity_check.",
                        code="CORRUPT_BACKUP_ARCHIVE",
                        status_code=status.HTTP_400_BAD_REQUEST,
                    )
            finally:
                check_conn.close()

            # Close cached SQLAlchemy engines if restoring DB
            dispose_database_engines()

            dest_db_path.parent.mkdir(parents=True, exist_ok=True)
            for wal_suffix in ("-wal", "-shm"):
                sidecar = Path(f"{dest_db_path}{wal_suffix}")
                if sidecar.exists():
                    sidecar.unlink(missing_ok=True)
            shutil.copy2(extracted_db, dest_db_path)

            # Replace project files safely
            dest_storage_dir.mkdir(parents=True, exist_ok=True)
            extracted_projects = extract_root / "projects"
            if extracted_projects.exists():
                for child in list(dest_storage_dir.iterdir()):
                    if child.is_dir() and not child.name.startswith("."):
                        shutil.rmtree(child)
                for item in sorted(extracted_projects.rglob("*")):
                    if item.is_file():
                        rel = item.relative_to(extracted_projects)
                        target_file = (dest_storage_dir / rel).resolve()
                        target_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(item, target_file)

            # Re-verify & bring restored DB schema up to current version
            restored_engine = get_engine(dest_db_url)
            run_migrations(restored_engine)

        return {
            "restored_from": candidate.name,
            "database_path": str(dest_db_path),
            "storage_dir": str(dest_storage_dir),
            "verified_files": len(expected_files),
            "integrity_check": "ok",
            "schema_version": manifest.get("schema_version"),
        }

    def get_backup_archive_path(self, filename: str) -> Path:
        """Resolve and strictly confine a backup archive path inside self._backup_dir."""
        safe_name = os.path.basename((filename or "").strip())
        if (
            not safe_name
            or safe_name != (filename or "").strip()
            or not safe_name.endswith(".tar.gz")
            or ".." in safe_name
            or "/" in safe_name
            or "\\" in safe_name
        ):
            raise AppException(
                message="Invalid backup archive filename.",
                code="INVALID_BACKUP_FILENAME",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        candidate = (self._backup_dir / safe_name).resolve()
        if not str(candidate).startswith(str(self._backup_dir) + os.sep):
            raise AppException(
                message="Backup filename escapes configured backup directory.",
                code="INVALID_BACKUP_PATH",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        if not candidate.is_file():
            raise AppException(
                message="Backup archive not found.",
                code="BACKUP_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return candidate

    def restore_uploaded_backup_stream(
        self,
        source_stream: Any,
        *,
        original_filename: str,
        max_bytes: int = 2 * 1024 * 1024 * 1024,
    ) -> dict[str, Any]:
        """Stream an uploaded .tar.gz backup to disk, verify SHA-256 + integrity, and restore."""
        cleaned_name = os.path.basename((original_filename or "").strip())
        if not cleaned_name.lower().endswith(".tar.gz"):
            raise AppException(
                message="Only verified .tar.gz DocuStudio backup archives are supported.",
                code="INVALID_BACKUP_FORMAT",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        self._backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest_name = f"docustudio_uploaded_{stamp}.tar.gz"
        dest_path = (self._backup_dir / dest_name).resolve()
        if not str(dest_path).startswith(str(self._backup_dir) + os.sep):
            raise AppException(
                message="Resolved upload path escapes backup directory.",
                code="INVALID_BACKUP_PATH",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        fd, tmp_tar = tempfile.mkstemp(dir=str(self._backup_dir), prefix=".upload_", suffix=".tar.gz.tmp")
        os.close(fd)
        total_written = 0
        try:
            with open(tmp_tar, "wb") as out:
                while True:
                    chunk = source_stream.read(65536)
                    if not chunk:
                        break
                    total_written += len(chunk)
                    if total_written > max_bytes:
                        raise AppException(
                            message="Uploaded backup exceeds maximum allowed archive size (2 GB).",
                            code="BACKUP_TOO_LARGE",
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        )
                    out.write(chunk)
            os.replace(tmp_tar, dest_path)
            return self.restore_backup(dest_name)
        except Exception:
            if dest_path.exists():
                dest_path.unlink(missing_ok=True)
            raise
        finally:
            if os.path.exists(tmp_tar):
                try:
                    os.unlink(tmp_tar)
                except OSError:
                    pass

    def get_vault_index(self) -> list[dict[str, Any]]:
        """Return lightweight sync index across all projects for Desktop Local Vault Sync."""
        if self._db is None:
            return []
        projects = self._db.scalars(
            select(ProjectModel).order_by(ProjectModel.updated_at.desc())
        ).all()
        index: list[dict[str, Any]] = []
        for proj in projects:
            latest_script = self._db.scalar(
                select(ScriptModel)
                .where(ScriptModel.project_id == proj.project_id)
                .order_by(ScriptModel.current_version.desc(), ScriptModel.updated_at.desc())
                .limit(1)
            )
            latest_render = self._db.scalar(
                select(RenderAssetModel)
                .where(RenderAssetModel.project_id == proj.project_id)
                .order_by(RenderAssetModel.is_latest.desc(), RenderAssetModel.created_at.desc())
                .limit(1)
            )
            master_audio = self._db.scalar(
                select(AudioAssetModel)
                .where(
                    AudioAssetModel.project_id == proj.project_id,
                    AudioAssetModel.role == "master",
                )
                .order_by(AudioAssetModel.created_at.desc())
                .limit(1)
            )
            exported_thumb = self._db.scalar(
                select(ThumbnailAssetModel)
                .where(
                    ThumbnailAssetModel.project_id == proj.project_id,
                    ThumbnailAssetModel.role == "export",
                )
                .order_by(ThumbnailAssetModel.created_at.desc())
                .limit(1)
            )
            index.append(
                {
                    "project_id": proj.project_id,
                    "project_name": proj.project_name,
                    "project_status": proj.project_status,
                    "production_mode": proj.production_mode,
                    "updated_at": proj.updated_at.isoformat() if proj.updated_at else None,
                    "has_script": latest_script is not None,
                    "has_master_audio": master_audio is not None,
                    "has_final_render": latest_render is not None,
                    "has_thumbnail": exported_thumb is not None,
                }
            )
        return index

    def get_project_vault_manifest(self, project_id: str) -> dict[str, Any]:
        """Return categorized deliverable manifest (script, audio, video MP4, thumbnails) for laptop sync."""
        if self._db is None:
            raise AppException(
                message="Database session unavailable.",
                code="DB_UNAVAILABLE",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        proj = self._db.get(ProjectModel, project_id)
        if proj is None:
            raise AppException(
                message=f"Project '{project_id}' was not found.",
                code="PROJECT_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        assets_by_id = {
            pa.asset_id: pa
            for pa in self._db.scalars(
                select(ProjectAssetModel).where(ProjectAssetModel.project_id == project_id)
            ).all()
        }

        latest_script = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project_id)
            .order_by(ScriptModel.current_version.desc(), ScriptModel.updated_at.desc())
            .limit(1)
        )
        script_payload: dict[str, Any] | None = None
        if latest_script is not None:
            script_payload = {
                "script_id": latest_script.script_id,
                "title": latest_script.title,
                "topic": latest_script.topic,
                "language": latest_script.language,
                "is_approved": bool(latest_script.is_approved),
                "current_version": int(latest_script.current_version),
                "full_narration_text": latest_script.full_narration_text or "",
                "introduction": latest_script.introduction or "",
                "conclusion": latest_script.conclusion or "",
                "sections": [
                    {
                        "section_id": s.section_id,
                        "section_order": s.section_order,
                        "section_title": s.section_title,
                        "narration_text": s.narration_text,
                    }
                    for s in (latest_script.sections or [])
                ],
                "updated_at": latest_script.updated_at.isoformat() if latest_script.updated_at else None,
            }

        deliverables: list[dict[str, Any]] = []
        seen_asset_ids: set[str] = set()

        def _append_deliverable(category: str, asset_id: str | None, extra: dict[str, Any] | None = None) -> None:
            if not asset_id or asset_id in seen_asset_ids:
                return
            pa = assets_by_id.get(asset_id)
            if pa is None:
                return
            seen_asset_ids.add(asset_id)
            entry: dict[str, Any] = {
                "category": category,
                "asset_id": pa.asset_id,
                "filename": pa.filename,
                "mime_type": pa.mime_type,
                "size_bytes": int(pa.file_size),
                "sha256": pa.checksum,
                "download_path": f"{self._settings.api_v1_prefix}/projects/{project_id}/assets/{pa.asset_id}/download",
                "created_at": pa.created_at.isoformat() if pa.created_at else None,
            }
            if extra:
                entry.update(extra)
            deliverables.append(entry)

        for ra in self._db.scalars(
            select(RenderAssetModel)
            .where(RenderAssetModel.project_id == project_id)
            .order_by(RenderAssetModel.is_latest.desc(), RenderAssetModel.created_at.desc())
        ).all():
            _append_deliverable(
                "renders",
                ra.asset_id,
                {"is_latest": bool(ra.is_latest), "width": ra.width, "height": ra.height, "duration_ms": ra.duration_ms},
            )

        for ta in self._db.scalars(
            select(ThumbnailAssetModel)
            .where(ThumbnailAssetModel.project_id == project_id)
            .order_by(ThumbnailAssetModel.created_at.desc())
        ).all():
            if ta.role in ("export", "background", "logo"):
                _append_deliverable("thumbnails", ta.asset_id, {"role": ta.role, "width": ta.width, "height": ta.height})

        for aa in self._db.scalars(
            select(AudioAssetModel)
            .where(AudioAssetModel.project_id == project_id)
            .order_by(AudioAssetModel.created_at.desc())
        ).all():
            _append_deliverable(
                "audio",
                aa.asset_id,
                {"role": aa.role, "duration_seconds": aa.duration_seconds},
            )

        return {
            "project_id": proj.project_id,
            "project_name": proj.project_name,
            "project_status": proj.project_status,
            "production_mode": proj.production_mode,
            "updated_at": proj.updated_at.isoformat() if proj.updated_at else None,
            "script": script_payload,
            "deliverables": deliverables,
        }

