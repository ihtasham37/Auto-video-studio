"""System information, configuration status, migrations, storage cleanup, and backup endpoints."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.config_validation import validate_runtime_configuration
from app.db.base import get_db, get_engine
from app.db.migrations import get_migration_status
from app.schemas.common import ApiResponse, SystemInfoResponse
from app.services.maintenance_service import MaintenanceService
from app.services.system_service import SystemService

router = APIRouter(prefix="/system", tags=["System"])


class StorageCleanupRequest(BaseModel):
    dry_run: bool = Field(default=True)
    clean_temp: bool = Field(default=True)
    clean_orphans: bool = Field(default=False)


class BackupRestoreRequest(BaseModel):
    filename: str = Field(..., min_length=5, max_length=160)


@router.get(
    "/info",
    response_model=ApiResponse[SystemInfoResponse],
    summary="Get System Information",
)
async def get_system_info(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[SystemInfoResponse]:
    """Return backend metadata, real OS/CPU/memory metrics, uptime, and registered agents."""
    started_at: datetime | None = getattr(request.app.state, "started_at", None)
    service = SystemService(settings, started_at=started_at)
    return ApiResponse[SystemInfoResponse](
        message="System information retrieved.",
        data=service.get_system_info(),
    )


@router.get(
    "/config-status",
    response_model=ApiResponse[dict[str, Any]],
    summary="Validate Configuration Without Exposing Secrets",
)
async def get_config_status(
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    """Return non-secret validation status across required, optional, and feature-specific settings."""
    report = validate_runtime_configuration(settings)
    return ApiResponse(message="Configuration validation report generated.", data=report)


@router.get(
    "/migrations",
    response_model=ApiResponse[dict[str, Any]],
    summary="Get Ordered Schema Migration Status",
)
async def get_migrations_status(
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    """Return sequential schema migration history and current schema version status."""
    engine = get_engine(settings.database_url)
    return ApiResponse(message="Schema migration status retrieved.", data=get_migration_status(engine))


@router.get(
    "/storage-health",
    response_model=ApiResponse[dict[str, Any]],
    summary="Inspect Disk Capacity, Database Size, and Storage Usage",
)
async def get_storage_health(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    """Return disk capacity and per-project storage breakdown."""
    data = MaintenanceService(db, settings).get_storage_health()
    return ApiResponse(message="Storage health summary retrieved.", data=data)


@router.post(
    "/cleanup",
    response_model=ApiResponse[dict[str, Any]],
    summary="Scan or Clean Temp & Unreferenced Orphan Files Safely",
)
async def cleanup_storage(
    payload: StorageCleanupRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    """Detect and optionally prune temp or unreferenced orphan files (never deletes referenced assets)."""
    data = MaintenanceService(db, settings).scan_and_cleanup(
        dry_run=payload.dry_run,
        clean_temp=payload.clean_temp,
        clean_orphans=payload.clean_orphans,
    )
    return ApiResponse(
        message="Storage cleanup scan completed." if payload.dry_run else "Storage cleanup executed.",
        data=data,
    )


@router.get(
    "/backups",
    response_model=ApiResponse[list[dict[str, Any]]],
    summary="List Snapshot Backup Archives",
)
async def list_backups(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[dict[str, Any]]]:
    data = MaintenanceService(db, settings).list_backups()
    return ApiResponse(message="Backup archives retrieved.", data=data)


@router.post(
    "/backups",
    response_model=ApiResponse[dict[str, Any]],
    summary="Create Verified SQLite & Project Storage Snapshot Backup",
)
async def create_backup(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    data = MaintenanceService(db, settings).create_backup()
    return ApiResponse(message="Verified backup archive created.", data=data)


@router.post(
    "/backups/restore",
    response_model=ApiResponse[dict[str, Any]],
    summary="Restore SQLite Database & Project Storage From Verified Backup Archive",
)
async def restore_backup(
    payload: BackupRestoreRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    data = MaintenanceService(db, settings).restore_backup(payload.filename)
    return ApiResponse(message="Backup archive verified and restored.", data=data)


@router.get(
    "/backups/{filename}/download",
    summary="Download Verified Snapshot Backup Archive (.tar.gz)",
)
async def download_backup(
    filename: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    archive_path = MaintenanceService(db, settings).get_backup_archive_path(filename)
    return FileResponse(
        path=archive_path,
        filename=archive_path.name,
        media_type="application/gzip",
    )


@router.post(
    "/backups/upload-restore",
    response_model=ApiResponse[dict[str, Any]],
    summary="Upload and Restore Verified Backup Archive (.tar.gz) From Laptop Vault",
)
async def upload_and_restore_backup(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    try:
        data = MaintenanceService(db, settings).restore_uploaded_backup_stream(
            file.file,
            original_filename=file.filename or "backup.tar.gz",
        )
    finally:
        await file.close()
    return ApiResponse(message="Uploaded backup archive verified and restored.", data=data)


@router.get(
    "/vault-index",
    response_model=ApiResponse[list[dict[str, Any]]],
    summary="List Projects Sync Summary for Desktop Local Vault",
)
async def get_vault_index(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[dict[str, Any]]]:
    data = MaintenanceService(db, settings).get_vault_index()
    return ApiResponse(message="Project vault index retrieved.", data=data)


@router.get(
    "/projects/{project_id}/vault-manifest",
    response_model=ApiResponse[dict[str, Any]],
    summary="Get Deliverable Sync Manifest (Script, Audio, Renders, Thumbnails) for Laptop Vault",
)
async def get_project_vault_manifest(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    data = MaintenanceService(db, settings).get_project_vault_manifest(project_id)
    return ApiResponse(message="Project vault deliverable manifest retrieved.", data=data)

