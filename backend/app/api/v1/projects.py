"""Phase 5 Project Management, Asset Storage, Checkpoint, and Recovery API routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.project import (
    AssetType,
    CheckpointCreateRequest,
    CheckpointResponse,
    ProductionMode,
    Project,
    ProjectAssetResponse,
    ProjectAssetsListResponse,
    ProjectCreateRequest,
    ProjectDeleteResponse,
    ProjectDetailResponse,
    ProjectHistoryResponse,
    ProjectLifecycleState,
    ProjectListResponse,
    ProjectProgressResponse,
    ProjectResumeRequest,
    ProjectResumeResponse,
    ProjectUpdateRequest,
    StorageSummaryResponse,
)
from app.services.project_service import ProjectService

router = APIRouter(prefix="/projects", tags=["Projects & Persistence"])

MAX_ASSET_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB safety ceiling per single upload


def get_project_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectService:
    return ProjectService(db=db, settings=settings)


@router.get(
    "/storage/summary",
    response_model=ApiResponse[StorageSummaryResponse],
    summary="Get aggregate project storage usage summary",
)
def get_storage_summary(
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[StorageSummaryResponse]:
    summary = service.get_storage_summary()
    return ApiResponse(
        message="Project storage summary retrieved.",
        data=summary,
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiResponse[Project],
    summary="Create a persistent project and initialize its asset workspace",
)
def create_project(
    payload: ProjectCreateRequest,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[Project]:
    created = service.create_project(payload)
    return ApiResponse(
        message="Project created and persisted.",
        data=created,
    )


@router.get(
    "",
    response_model=ApiResponse[ProjectListResponse],
    summary="List projects with pagination, search, status, and production mode filters",
)
def list_projects(
    search: str | None = Query(default=None, max_length=120),
    status_filter: ProjectLifecycleState | None = Query(default=None, alias="status"),
    production_mode: ProductionMode | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectListResponse]:
    result = service.list_projects(
        search=search,
        status_filter=status_filter,
        production_mode=production_mode,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        message="Projects retrieved.",
        data=result,
    )


@router.get(
    "/{project_id}",
    response_model=ApiResponse[ProjectDetailResponse],
    summary="Get full project metadata, 8 stages, assets, execution history, checkpoints, and recovery plan",
)
def get_project_detail(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectDetailResponse]:
    detail = service.get_project_detail(project_id)
    return ApiResponse(
        message="Project details retrieved.",
        data=detail,
    )


@router.patch(
    "/{project_id}",
    response_model=ApiResponse[Project],
    summary="Update editable project metadata while enforcing locked production_mode",
)
def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[Project]:
    updated = service.update_project(project_id, payload)
    return ApiResponse(
        message="Project updated.",
        data=updated,
    )


@router.delete(
    "/{project_id}",
    response_model=ApiResponse[ProjectDeleteResponse],
    summary="Delete a project from SQLite and remove its local workspace safely",
)
def delete_project(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectDeleteResponse]:
    deleted = service.delete_project(project_id)
    return ApiResponse(
        message="Project and workspace deleted.",
        data=deleted,
    )


@router.get(
    "/{project_id}/assets",
    response_model=ApiResponse[ProjectAssetsListResponse],
    summary="List project assets and verify SHA-256 checksums on disk",
)
def list_project_assets(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectAssetsListResponse]:
    assets = service.list_assets(project_id)
    return ApiResponse(
        message="Project assets retrieved.",
        data=assets,
    )


@router.post(
    "/{project_id}/assets",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiResponse[ProjectAssetResponse],
    summary="Upload and verify a project asset into structured storage",
)
async def upload_project_asset(
    project_id: str,
    file: Annotated[UploadFile, File(...)],
    asset_type: Annotated[AssetType, Form(...)],
    stage_id: Annotated[str | None, Form()] = None,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectAssetResponse]:
    raw_bytes = await file.read(MAX_ASSET_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_ASSET_UPLOAD_BYTES:
        raise AppException(
            message="Uploaded asset exceeds the 100 MB single-file limit.",
            code="ASSET_TOO_LARGE",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    if len(raw_bytes) == 0:
        raise AppException(
            message="Uploaded asset file must not be empty.",
            code="EMPTY_ASSET_FILE",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    saved = service.store_asset(
        project_id,
        asset_type=asset_type,
        filename=file.filename or "asset.bin",
        content=raw_bytes,
        stage_id=stage_id,
        mime_type=file.content_type,
    )
    return ApiResponse(
        message="Project asset persisted and checksum verified.",
        data=saved,
    )


@router.get(
    "/{project_id}/assets/{asset_id}/download",
    summary="Download or stream a checksum-verified project asset from structured storage",
)
def download_project_asset(
    project_id: str,
    asset_id: str,
    service: ProjectService = Depends(get_project_service),
) -> FileResponse:
    resolved_path, asset = service.resolve_asset_download(project_id, asset_id)
    return FileResponse(
        path=str(resolved_path),
        media_type=asset.mime_type,
        filename=asset.filename,
    )


@router.delete(
    "/{project_id}/assets/{asset_id}",
    response_model=ApiResponse[dict[str, object]],
    summary="Remove a persisted project asset from SQLite and storage",
)
def delete_project_asset(
    project_id: str,
    asset_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[dict[str, object]]:
    removed = service.delete_asset(project_id, asset_id)
    return ApiResponse(
        message="Project asset deleted.",
        data={"project_id": project_id, "asset_id": asset_id, "removed_from_disk": removed},
    )


@router.get(
    "/{project_id}/history",
    response_model=ApiResponse[ProjectHistoryResponse],
    summary="Get production job execution history and stage records",
)
def get_project_history(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectHistoryResponse]:
    history = service.get_history(project_id)
    return ApiResponse(
        message="Project execution history retrieved.",
        data=history,
    )


@router.get(
    "/{project_id}/progress",
    response_model=ApiResponse[ProjectProgressResponse],
    summary="Get real-time stage completion, latest checkpoint, and recovery readiness",
)
def get_project_progress(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectProgressResponse]:
    progress = service.get_progress(project_id)
    return ApiResponse(
        message="Project progress retrieved.",
        data=progress,
    )


@router.get(
    "/{project_id}/checkpoints",
    response_model=ApiResponse[list[CheckpointResponse]],
    summary="List persisted recovery checkpoints for a project",
)
def list_project_checkpoints(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[list[CheckpointResponse]]:
    checkpoints = service.list_checkpoints(project_id)
    return ApiResponse(
        message="Project checkpoints retrieved.",
        data=checkpoints,
    )


@router.post(
    "/{project_id}/checkpoints",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiResponse[CheckpointResponse],
    summary="Create a manual recovery checkpoint for a project",
)
def create_project_checkpoint(
    project_id: str,
    payload: CheckpointCreateRequest | None = None,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[CheckpointResponse]:
    req = payload or CheckpointCreateRequest()
    checkpoint = service.create_checkpoint(project_id, req)
    return ApiResponse(
        message="Recovery checkpoint created.",
        data=checkpoint,
    )


@router.post(
    "/{project_id}/checkpoints/{checkpoint_id}/restore",
    response_model=ApiResponse[ProjectDetailResponse],
    summary="Restore project configuration and completed stages from a specific checkpoint",
)
def restore_project_checkpoint(
    project_id: str,
    checkpoint_id: str,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectDetailResponse]:
    detail = service.restore_checkpoint(project_id, checkpoint_id=checkpoint_id)
    return ApiResponse(
        message="Checkpoint restored successfully.",
        data=detail,
    )


@router.post(
    "/{project_id}/resume",
    response_model=ApiResponse[ProjectResumeResponse],
    summary="Restore latest valid checkpoint and queue resumption from the next incomplete stage",
)
def resume_project(
    project_id: str,
    payload: ProjectResumeRequest | None = None,
    service: ProjectService = Depends(get_project_service),
) -> ApiResponse[ProjectResumeResponse]:
    req = payload or ProjectResumeRequest()
    resumed = service.resume_project(project_id, req)
    return ApiResponse(
        message="Project prepared to resume from next incomplete stage.",
        data=resumed,
    )
