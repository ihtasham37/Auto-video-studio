"""Phase 7 Script Generation, Editing, Versioning, and Approval API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.script_voice import (
    ScriptApproveRequest,
    ScriptGenerateRequest,
    ScriptListResponse,
    ScriptRegenerateSectionRequest,
    ScriptResponse,
    ScriptRestoreVersionRequest,
    ScriptTaskDispatchResponse,
    ScriptUpdateRequest,
    ScriptVersionHistoryResponse,
)
from app.services.script_service import ScriptService

router = APIRouter(prefix="/projects/{project_id}/scripts", tags=["Script Generation"])


def _svc(db: Session, settings: Settings) -> ScriptService:
    return ScriptService(db, settings)


@router.post(
    "/generate",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiResponse[ScriptTaskDispatchResponse],
    summary="Generate a structured script for a project using the active runtime and compatible text model",
)
def generate_script(
    project_id: str,
    payload: ScriptGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptTaskDispatchResponse]:
    data = _svc(db, settings).generate_script(project_id, payload)
    return ApiResponse(message=data.message, data=data)


@router.get(
    "",
    response_model=ApiResponse[ScriptListResponse],
    summary="List scripts generated for a project along with extensible format/tone/style presets",
)
def list_project_scripts(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptListResponse]:
    data = _svc(db, settings).list_project_scripts(project_id)
    return ApiResponse(message="Project scripts retrieved.", data=data)


@router.get(
    "/{script_id}",
    response_model=ApiResponse[ScriptResponse],
    summary="Get full structured script details including ordered sections",
)
def get_script_detail(
    project_id: str,
    script_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptResponse]:
    data = _svc(db, settings).get_script(project_id, script_id)
    return ApiResponse(message="Script retrieved.", data=data)


@router.patch(
    "/{script_id}",
    response_model=ApiResponse[ScriptResponse],
    summary="Edit title, introduction, conclusion, or sections while preserving version history",
)
def update_script(
    project_id: str,
    script_id: str,
    payload: ScriptUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptResponse]:
    data = _svc(db, settings).update_script(project_id, script_id, payload)
    return ApiResponse(message="Script updated and new version snapshot recorded.", data=data)


@router.post(
    "/{script_id}/regenerate",
    response_model=ApiResponse[ScriptTaskDispatchResponse],
    summary="Regenerate the complete script while preserving earlier versions in history",
)
def regenerate_full_script(
    project_id: str,
    script_id: str,
    payload: ScriptGenerateRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptTaskDispatchResponse]:
    data = _svc(db, settings).regenerate_full_script(project_id, script_id, payload)
    return ApiResponse(message=data.message, data=data)


@router.post(
    "/{script_id}/sections/{section_id}/regenerate",
    response_model=ApiResponse[ScriptTaskDispatchResponse],
    summary="Regenerate a single script section while preserving version history",
)
def regenerate_script_section(
    project_id: str,
    script_id: str,
    section_id: str,
    payload: ScriptRegenerateSectionRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptTaskDispatchResponse]:
    req = payload or ScriptRegenerateSectionRequest()
    data = _svc(db, settings).regenerate_section(project_id, script_id, section_id, req)
    return ApiResponse(message=data.message, data=data)


@router.post(
    "/{script_id}/approve",
    response_model=ApiResponse[ScriptResponse],
    summary="Approve a validated script for voice generation and record a project checkpoint",
)
def approve_script(
    project_id: str,
    script_id: str,
    payload: ScriptApproveRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptResponse]:
    data = _svc(db, settings).approve_script(project_id, script_id, payload)
    return ApiResponse(message="Script approved for voice generation.", data=data)


@router.get(
    "/{script_id}/versions",
    response_model=ApiResponse[ScriptVersionHistoryResponse],
    summary="Get immutable version history for a script",
)
def get_script_versions(
    project_id: str,
    script_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptVersionHistoryResponse]:
    data = _svc(db, settings).get_version_history(project_id, script_id)
    return ApiResponse(message="Script version history retrieved.", data=data)


@router.post(
    "/{script_id}/versions/{version_number}/restore",
    response_model=ApiResponse[ScriptResponse],
    summary="Restore an earlier saved script version without overwriting version history",
)
def restore_script_version(
    project_id: str,
    script_id: str,
    version_number: int,
    payload: ScriptRestoreVersionRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ScriptResponse]:
    data = _svc(db, settings).restore_version(project_id, script_id, version_number, payload)
    return ApiResponse(message=f"Restored script version v{version_number}.", data=data)
