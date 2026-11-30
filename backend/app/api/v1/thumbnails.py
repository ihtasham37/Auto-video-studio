"""Phase 10 Thumbnail Designer Studio REST API endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.thumbnail import (
    ThumbnailDesignResponse,
    ThumbnailExportRequest,
    ThumbnailGenerateRequest,
    ThumbnailUpdateRequest,
    ThumbnailWorkspaceResponse,
    VideoAnalysisRequest,
    VideoAnalysisResponse,
)
from app.services.thumbnail_service import ThumbnailService

router = APIRouter(tags=["Thumbnail Designer Agent"])


def _svc(db: Session, settings: Settings) -> ThumbnailService:
    return ThumbnailService(db, settings)


@router.get(
    "/projects/{project_id}/thumbnails/workspace",
    response_model=ApiResponse[ThumbnailWorkspaceResponse],
    summary="Get complete Thumbnail Designer Studio workspace (presets, fonts, concepts, assets)",
)
def get_thumbnail_workspace(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailWorkspaceResponse]:
    data = _svc(db, settings).get_workspace(project_id)
    return ApiResponse(message="Thumbnail workspace retrieved.", data=data)


@router.post(
    "/projects/{project_id}/thumbnails/analyze-video",
    response_model=ApiResponse[VideoAnalysisResponse],
    summary="Analyze rendered video metadata and extract candidate keyframes for thumbnails",
)
def analyze_video_for_thumbnails_endpoint(
    project_id: str,
    payload: VideoAnalysisRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VideoAnalysisResponse]:
    data = _svc(db, settings).analyze_video(project_id, payload)
    return ApiResponse(message="Video analyzed and candidate keyframes extracted.", data=data)


@router.post(
    "/projects/{project_id}/thumbnails/generate",
    response_model=ApiResponse[list[ThumbnailDesignResponse]],
    summary="Generate 1-5 editable multi-concept thumbnail variations",
)
def generate_thumbnails(
    project_id: str,
    payload: ThumbnailGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[ThumbnailDesignResponse]]:
    data = _svc(db, settings).generate_thumbnails(project_id, payload)
    return ApiResponse(message=f"Generated {len(data)} thumbnail concept(s).", data=data)


@router.get(
    "/projects/{project_id}/thumbnails",
    response_model=ApiResponse[list[ThumbnailDesignResponse]],
    summary="List all thumbnail designs and variants for a project",
)
def list_thumbnails(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[ThumbnailDesignResponse]]:
    ws = _svc(db, settings).get_workspace(project_id)
    return ApiResponse(message="Thumbnails retrieved.", data=ws.designs)


@router.get(
    "/projects/{project_id}/thumbnails/{thumbnail_id}",
    response_model=ApiResponse[ThumbnailDesignResponse],
    summary="Get single editable thumbnail design and version history",
)
def get_thumbnail(
    project_id: str,
    thumbnail_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailDesignResponse]:
    data = _svc(db, settings).get_thumbnail(project_id, thumbnail_id)
    return ApiResponse(message="Thumbnail design retrieved.", data=data)


@router.put(
    "/projects/{project_id}/thumbnails/{thumbnail_id}",
    response_model=ApiResponse[ThumbnailDesignResponse],
    summary="Update thumbnail layers (text, fonts, colors, logo, crop/scrim) without regenerating AI base",
)
def update_thumbnail(
    project_id: str,
    thumbnail_id: str,
    payload: ThumbnailUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailDesignResponse]:
    data = _svc(db, settings).update_thumbnail(project_id, thumbnail_id, payload)
    return ApiResponse(message="Thumbnail layers updated and re-rendered.", data=data)


@router.post(
    "/projects/{project_id}/thumbnails/upload",
    response_model=ApiResponse[ThumbnailDesignResponse],
    summary="Upload custom thumbnail background image or channel logo",
)
async def upload_thumbnail_image(
    project_id: str,
    file: Annotated[UploadFile, File(...)],
    role: Annotated[str, Form()] = "user_upload",
    target_thumbnail_id: Annotated[str | None, Form()] = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailDesignResponse]:
    max_bytes = settings.youtube_thumbnail_api_max_bytes
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise AppException(
            message=f"Uploaded image exceeds max limit ({max_bytes} bytes).",
            code="THUMBNAIL_TOO_LARGE",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    data = _svc(db, settings).upload_thumbnail_image(
        project_id,
        filename=file.filename or "thumbnail.png",
        content=content,
        role=role,
        target_thumbnail_id=target_thumbnail_id or None,
    )
    return ApiResponse(message="Thumbnail image uploaded and validated.", data=data)


@router.post(
    "/projects/{project_id}/thumbnails/{thumbnail_id}/duplicate",
    response_model=ApiResponse[ThumbnailDesignResponse],
    summary="Duplicate an existing thumbnail design as an independent editable variant",
)
def duplicate_thumbnail(
    project_id: str,
    thumbnail_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailDesignResponse]:
    data = _svc(db, settings).duplicate_thumbnail(project_id, thumbnail_id)
    return ApiResponse(message="Thumbnail design duplicated.", data=data)


@router.post(
    "/projects/{project_id}/thumbnails/{thumbnail_id}/versions/{version_number}/restore",
    response_model=ApiResponse[ThumbnailDesignResponse],
    summary="Restore a previous saved version of a thumbnail design",
)
def restore_thumbnail_version(
    project_id: str,
    thumbnail_id: str,
    version_number: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailDesignResponse]:
    data = _svc(db, settings).restore_version(project_id, thumbnail_id, version_number)
    return ApiResponse(message=f"Restored thumbnail to v{version_number}.", data=data)


@router.post(
    "/projects/{project_id}/thumbnails/{thumbnail_id}/export",
    response_model=ApiResponse[ThumbnailDesignResponse],
    summary="Export flattened YouTube-validated PNG or JPEG thumbnail master",
)
def export_thumbnail(
    project_id: str,
    thumbnail_id: str,
    payload: ThumbnailExportRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailDesignResponse]:
    data = _svc(db, settings).export_thumbnail(project_id, thumbnail_id, payload)
    return ApiResponse(message="Thumbnail exported and validated.", data=data)


@router.post(
    "/projects/{project_id}/thumbnails/{thumbnail_id}/approve",
    response_model=ApiResponse[ThumbnailDesignResponse],
    summary="Approve a thumbnail design as the active thumbnail for YouTube publishing",
)
def approve_thumbnail(
    project_id: str,
    thumbnail_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ThumbnailDesignResponse]:
    data = _svc(db, settings).approve_thumbnail(project_id, thumbnail_id)
    return ApiResponse(message="Thumbnail approved for publishing.", data=data)


@router.get(
    "/projects/{project_id}/thumbnails/{thumbnail_id}/download",
    summary="Download the exported thumbnail PNG/JPEG image",
)
def download_thumbnail(
    project_id: str,
    thumbnail_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    path, filename, mime_type = _svc(db, settings).get_download_path(project_id, thumbnail_id)
    return FileResponse(path=str(path), media_type=mime_type, filename=filename)


@router.delete(
    "/projects/{project_id}/thumbnails/{thumbnail_id}",
    response_model=ApiResponse[dict[str, str]],
    summary="Delete a thumbnail design",
)
def delete_thumbnail(
    project_id: str,
    thumbnail_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, str]]:
    _svc(db, settings).delete_thumbnail(project_id, thumbnail_id)
    return ApiResponse(message="Thumbnail design deleted.", data={"deleted": thumbnail_id})
