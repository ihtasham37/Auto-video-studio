"""Phase 7 Agent Registry status and authenticated remote GPU worker task routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.script_voice import (
    AgentsListResponse,
    AgentTaskStatusResponse,
    AudioAssetResponse,
    WorkerAgentTaskReportRequest,
    WorkerPendingAgentTasksResponse,
)
from app.schemas.editor import RenderAssetResponse
from app.schemas.visual import SceneAssetResponse
from app.services.agent_worker_service import AgentWorkerService
from app.services.runtime_service import RuntimeService

router = APIRouter(prefix="/agents", tags=["Agents & Worker Tasks"])

MAX_AUDIO_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_IMAGE_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_VIDEO_UPLOAD_BYTES = 500 * 1024 * 1024
MAX_RENDER_UPLOAD_BYTES = 2048 * 1024 * 1024


def _svc(db: Session, settings: Settings) -> AgentWorkerService:
    return AgentWorkerService(db, settings)


@router.get(
    "",
    response_model=ApiResponse[AgentsListResponse],
    summary="List all six registered DocuStudio_AI agents with live availability and execution status",
)
def list_agents(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AgentsListResponse]:
    data = _svc(db, settings).list_agents_status()
    return ApiResponse(message="Registered pipeline agents retrieved.", data=data)


@router.get(
    "/tasks/{task_id}",
    response_model=ApiResponse[AgentTaskStatusResponse],
    summary="Get status and progress of a dispatched Phase 7 agent worker task",
)
def get_agent_task_status(
    task_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AgentTaskStatusResponse]:
    data = _svc(db, settings).get_task_status(task_id)
    return ApiResponse(message="Agent task status retrieved.", data=data)


@router.post(
    "/tasks/{task_id}/cancel",
    response_model=ApiResponse[AgentTaskStatusResponse],
    summary="Request cancellation of a queued or running agent worker task",
)
def cancel_agent_task(
    task_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AgentTaskStatusResponse]:
    data = _svc(db, settings).cancel_task(task_id)
    return ApiResponse(message="Agent task cancellation requested.", data=data)


@router.get(
    "/worker/tasks/pending",
    response_model=ApiResponse[WorkerPendingAgentTasksResponse],
    summary="Worker-authenticated endpoint returning pending allowlisted Script & Voice tasks",
)
def worker_poll_pending_tasks(
    session_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkerPendingAgentTasksResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=session_id
    )
    data = _svc(db, settings).worker_poll_tasks(str(session["session_id"]))
    return ApiResponse(message="Pending worker agent tasks retrieved.", data=data)


@router.post(
    "/worker/tasks/{task_id}/upload-audio",
    response_model=ApiResponse[AudioAssetResponse],
    summary="Worker-authenticated endpoint uploading and validating generated audio assets",
)
async def worker_upload_audio_asset(
    task_id: str,
    file: Annotated[UploadFile, File(...)],
    session_id: Annotated[str, Form(...)],
    role: Annotated[str, Form()] = "section",
    audio_format: Annotated[str, Form()] = "wav",
    sample_rate: Annotated[int, Form()] = 24000,
    channels: Annotated[int, Form()] = 1,
    duration_seconds: Annotated[float, Form()] = 0.0,
    section_id: Annotated[str | None, Form()] = None,
    model_id: Annotated[str | None, Form()] = None,
    voice_id: Annotated[str | None, Form()] = None,
    language: Annotated[str | None, Form()] = None,
    source_audio_asset_id: Annotated[str | None, Form()] = None,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioAssetResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=session_id
    )
    raw_bytes = await file.read(MAX_AUDIO_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_AUDIO_UPLOAD_BYTES:
        raise AppException(
            message="Uploaded audio exceeds the 100 MB per-file limit.",
            code="ASSET_TOO_LARGE",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    if len(raw_bytes) == 0:
        raise AppException(
            message="Uploaded audio file must not be empty.",
            code="EMPTY_ASSET_FILE",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    data = _svc(db, settings).worker_upload_audio(
        str(session["session_id"]),
        task_id,
        filename=file.filename or f"audio.{audio_format}",
        content=raw_bytes,
        role=role,
        audio_format=audio_format,
        sample_rate=sample_rate,
        channels=channels,
        duration_seconds=duration_seconds,
        section_id=section_id,
        model_id=model_id,
        voice_id=voice_id,
        language=language,
        source_audio_asset_id=source_audio_asset_id,
    )
    return ApiResponse(message="Worker audio validated and persisted.", data=data)


@router.post(
    "/worker/tasks/{task_id}/report",
    response_model=ApiResponse[AgentTaskStatusResponse],
    summary="Worker-authenticated endpoint reporting task progress, results, or errors",
)
def worker_report_agent_task(
    task_id: str,
    payload: WorkerAgentTaskReportRequest,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AgentTaskStatusResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=payload.session_id
    )
    data = _svc(db, settings).worker_report_task(
        str(session["session_id"]),
        task_id,
        payload,
    )
    return ApiResponse(message="Worker agent task status recorded.", data=data)


@router.post(
    "/worker/tasks/{task_id}/upload-image",
    response_model=ApiResponse[SceneAssetResponse],
    summary="Worker-authenticated endpoint uploading and validating generated scene reference images",
)
async def worker_upload_image_asset(
    task_id: str,
    file: Annotated[UploadFile, File(...)],
    session_id: Annotated[str, Form(...)],
    scene_id: Annotated[str, Form(...)],
    image_format: Annotated[str, Form()] = "png",
    model_id: Annotated[str | None, Form()] = None,
    prompt_used: Annotated[str, Form()] = "",
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[SceneAssetResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=session_id
    )
    raw_bytes = await file.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_IMAGE_UPLOAD_BYTES:
        raise AppException(
            message="Uploaded image exceeds the 25 MB per-file limit.",
            code="ASSET_TOO_LARGE",
            status_code=413,
        )
    if len(raw_bytes) == 0:
        raise AppException(
            message="Uploaded image file must not be empty.",
            code="EMPTY_ASSET_FILE",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    data = _svc(db, settings).worker_upload_image(
        str(session["session_id"]),
        task_id,
        filename=file.filename or f"scene_{scene_id}.{image_format}",
        content=raw_bytes,
        scene_id=scene_id,
        model_id=model_id,
        prompt_used=prompt_used,
    )
    return ApiResponse(message="Worker reference image validated and persisted.", data=data)


@router.post(
    "/worker/tasks/{task_id}/upload-video",
    response_model=ApiResponse[SceneAssetResponse],
    summary="Worker-authenticated endpoint uploading and validating generated scene video clips",
)
async def worker_upload_video_asset(
    task_id: str,
    file: Annotated[UploadFile, File(...)],
    session_id: Annotated[str, Form(...)],
    scene_id: Annotated[str, Form(...)],
    generation_mode: Annotated[str, Form()] = "image_to_video",
    container_format: Annotated[str, Form()] = "mp4",
    model_id: Annotated[str | None, Form()] = None,
    prompt_used: Annotated[str, Form()] = "",
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[SceneAssetResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=session_id
    )
    raw_bytes = await file.read(MAX_VIDEO_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_VIDEO_UPLOAD_BYTES:
        raise AppException(
            message="Uploaded video exceeds the 500 MB per-file limit.",
            code="ASSET_TOO_LARGE",
            status_code=413,
        )
    if len(raw_bytes) == 0:
        raise AppException(
            message="Uploaded video file must not be empty.",
            code="EMPTY_ASSET_FILE",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    data = _svc(db, settings).worker_upload_video(
        str(session["session_id"]),
        task_id,
        filename=file.filename or f"scene_{scene_id}.{container_format}",
        content=raw_bytes,
        scene_id=scene_id,
        generation_mode=generation_mode,
        model_id=model_id,
        prompt_used=prompt_used,
    )
    return ApiResponse(message="Worker video clip validated and persisted.", data=data)


@router.post(
    "/worker/tasks/{task_id}/upload-render",
    response_model=ApiResponse[RenderAssetResponse],
    summary="Worker-authenticated endpoint uploading and validating final rendered master videos",
)
async def worker_upload_render_asset(
    task_id: str,
    file: Annotated[UploadFile, File(...)],
    session_id: Annotated[str, Form(...)],
    render_job_id: Annotated[str, Form(...)],
    upscaled: Annotated[str, Form()] = "false",
    font_fallback_used: Annotated[str, Form()] = "false",
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RenderAssetResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=session_id
    )
    raw_bytes = await file.read(MAX_RENDER_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_RENDER_UPLOAD_BYTES:
        raise AppException(
            message="Uploaded render exceeds the 2 GB per-file limit.",
            code="ASSET_TOO_LARGE",
            status_code=413,
        )
    if len(raw_bytes) == 0:
        raise AppException(
            message="Uploaded render file must not be empty.",
            code="EMPTY_ASSET_FILE",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    data = _svc(db, settings).worker_upload_render(
        str(session["session_id"]),
        task_id,
        filename=file.filename or f"render_{render_job_id}.mp4",
        content=raw_bytes,
        render_job_id=render_job_id,
        upscaled=upscaled.lower() == "true",
        font_fallback_used=font_fallback_used.lower() == "true",
    )
    return ApiResponse(message="Worker final render validated and persisted.", data=data)
