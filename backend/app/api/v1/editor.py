"""Phase 9 Video Editor & Complete Video Assembly REST endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.editor import (
    AudioMixSettingsSchema,
    AudioPreviewResponse,
    ClipAddRequest,
    ClipSplitRequest,
    ClipUpdateRequest,
    EditorCatalogResponse,
    EditorTimelineResponse,
    EditorWorkspaceResponse,
    RenderJobResponse,
    RenderStartRequest,
    SubtitleGenerateRequest,
    SubtitlesUpdateRequest,
    SubtitleUploadTextRequest,
    TextOverlayCreateRequest,
    TextOverlayUpdateRequest,
    TimelineBuildRequest,
    TimelineSaveVersionRequest,
    TimelineUpdateRequest,
    TrackUpdateRequest,
    TransitionSetRequest,
)
from app.services.editor_service import EditorService

router = APIRouter(tags=["Video Editor & Render Engine"])

MAX_AUDIO_UPLOAD_BYTES = 100 * 1024 * 1024


def _svc(db: Session, settings: Settings) -> EditorService:
    return EditorService(db, settings)


@router.get(
    "/editor/catalog",
    response_model=ApiResponse[EditorCatalogResponse],
    summary="Discover FFmpeg capabilities, transitions, and YouTube export profiles",
)
def get_editor_catalog(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorCatalogResponse]:
    data = _svc(db, settings).get_catalog()
    return ApiResponse(message="Editor capabilities and export catalog retrieved.", data=data)


@router.get(
    "/projects/{project_id}/editor/workspace",
    response_model=ApiResponse[EditorWorkspaceResponse],
    summary="Get complete Phase 9 Video Editor workspace (timeline, media library, renders, Phase 10 handoff)",
)
def get_editor_workspace(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorWorkspaceResponse]:
    data = _svc(db, settings).get_workspace(project_id)
    return ApiResponse(message="Editor workspace retrieved.", data=data)


@router.post(
    "/projects/{project_id}/editor/timeline/build",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Build synchronized multi-track timeline from Phase 8 scene clips and Phase 7 narration",
)
def build_editor_timeline(
    project_id: str,
    payload: TimelineBuildRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).build_timeline(project_id, payload)
    return ApiResponse(message="Editor timeline assembled.", data=data)


@router.get(
    "/projects/{project_id}/editor/timeline",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Get persisted project timeline",
)
def get_editor_timeline(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).get_timeline(project_id)
    return ApiResponse(message="Editor timeline retrieved.", data=data)


@router.patch(
    "/projects/{project_id}/editor/timeline",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Update timeline settings (name, resolution, FPS, aspect ratio, subtitle mode)",
)
def update_editor_timeline(
    project_id: str,
    payload: TimelineUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).update_timeline(project_id, payload)
    return ApiResponse(message="Editor timeline updated.", data=data)


@router.post(
    "/projects/{project_id}/editor/timeline/versions",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Save an immutable timeline checkpoint version",
)
def save_timeline_version(
    project_id: str,
    payload: TimelineSaveVersionRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).save_version(project_id, payload.change_note)
    return ApiResponse(message="Timeline version saved.", data=data)


@router.post(
    "/projects/{project_id}/editor/timeline/undo",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Undo to previous saved timeline version",
)
def undo_editor_timeline(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).undo_timeline(project_id)
    return ApiResponse(message="Reverted timeline to previous version.", data=data)


@router.post(
    "/projects/{project_id}/editor/timeline/versions/{version_number}/restore",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Restore a specific saved timeline version",
)
def restore_timeline_version(
    project_id: str,
    version_number: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).restore_version(project_id, version_number)
    return ApiResponse(message=f"Restored timeline version v{version_number}.", data=data)


@router.patch(
    "/projects/{project_id}/editor/tracks/{track_id}",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Update track mute, visibility, lock, volume, or name",
)
def update_editor_track(
    project_id: str,
    track_id: str,
    payload: TrackUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).update_track(project_id, track_id, payload)
    return ApiResponse(message="Track updated.", data=data)


@router.post(
    "/projects/{project_id}/editor/clips",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Add a project media asset onto a timeline track",
)
def add_timeline_clip(
    project_id: str,
    payload: ClipAddRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).add_clip(project_id, payload)
    return ApiResponse(message="Clip added to timeline.", data=data)


@router.patch(
    "/projects/{project_id}/editor/clips/{clip_id}",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Edit clip trim, start position, order, speed, volume, fit mode, or visual effects",
)
def update_timeline_clip(
    project_id: str,
    clip_id: str,
    payload: ClipUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).update_clip(project_id, clip_id, payload)
    return ApiResponse(message="Timeline clip updated.", data=data)


@router.post(
    "/projects/{project_id}/editor/clips/{clip_id}/split",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Split a timeline clip non-destructively at a millisecond offset",
)
def split_timeline_clip(
    project_id: str,
    clip_id: str,
    payload: ClipSplitRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).split_clip(project_id, clip_id, payload)
    return ApiResponse(message="Clip split non-destructively.", data=data)


@router.post(
    "/projects/{project_id}/editor/clips/{clip_id}/duplicate",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Duplicate a timeline clip non-destructively",
)
def duplicate_timeline_clip(
    project_id: str,
    clip_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).duplicate_clip(project_id, clip_id)
    return ApiResponse(message="Clip duplicated.", data=data)


@router.delete(
    "/projects/{project_id}/editor/clips/{clip_id}",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Remove a clip from the timeline",
)
def remove_timeline_clip(
    project_id: str,
    clip_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).remove_clip(project_id, clip_id)
    return ApiResponse(message="Clip removed from timeline.", data=data)


@router.put(
    "/projects/{project_id}/editor/transitions",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Set or update transition between two adjacent video clips",
)
def set_timeline_transition(
    project_id: str,
    payload: TransitionSetRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).set_transition(project_id, payload)
    return ApiResponse(message="Transition updated.", data=data)


@router.put(
    "/projects/{project_id}/editor/audio-mix",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Update audio mix volumes, ducking settings, and loudness normalization",
)
def update_editor_audio_mix(
    project_id: str,
    payload: AudioMixSettingsSchema,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).update_audio_mix(project_id, payload)
    return ApiResponse(message="Audio mix settings updated.", data=data)


@router.post(
    "/projects/{project_id}/editor/audio/upload",
    response_model=ApiResponse[EditorWorkspaceResponse],
    summary="Upload user-provided background music or SFX audio and optionally add to timeline",
)
async def upload_editor_audio_asset(
    project_id: str,
    file: Annotated[UploadFile, File(...)],
    role: Annotated[str, Form()] = "music",
    add_to_timeline: Annotated[str, Form()] = "true",
    loop_enabled: Annotated[str, Form()] = "false",
    volume: Annotated[float, Form()] = 0.35,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorWorkspaceResponse]:
    raw_bytes = await file.read(MAX_AUDIO_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_AUDIO_UPLOAD_BYTES:
        raise AppException(
            message="Uploaded audio exceeds the 100 MB limit.",
            code="ASSET_TOO_LARGE",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    if len(raw_bytes) == 0:
        raise AppException(
            message="Uploaded audio file must not be empty.",
            code="EMPTY_ASSET_FILE",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    data = _svc(db, settings).upload_audio_track_asset(
        project_id,
        filename=file.filename or "audio.wav",
        content=raw_bytes,
        role=role,
        add_to_timeline=add_to_timeline.lower() == "true",
        loop_enabled=loop_enabled.lower() == "true",
        volume=volume,
    )
    return ApiResponse(message="Audio asset uploaded and validated.", data=data)


@router.post(
    "/projects/{project_id}/editor/audio/preview-mix",
    response_model=ApiResponse[AudioPreviewResponse],
    summary="Render a synced mixed stereo audio preview for real browser playback",
)
def preview_editor_audio_mix(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioPreviewResponse]:
    data = _svc(db, settings).generate_audio_mix_preview(project_id)
    return ApiResponse(message="Audio mix preview generated.", data=data)


@router.post(
    "/projects/{project_id}/editor/subtitles/upload",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Upload and parse SRT/VTT subtitle cues onto the timeline",
)
def upload_editor_subtitles(
    project_id: str,
    payload: SubtitleUploadTextRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).upload_subtitles_text(project_id, payload)
    return ApiResponse(message="Subtitles parsed and saved.", data=data)


@router.post(
    "/projects/{project_id}/editor/subtitles/generate",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Generate script-aligned estimated subtitle cues from timeline scenes",
)
def generate_editor_subtitles(
    project_id: str,
    payload: SubtitleGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).generate_subtitles_from_script(project_id, payload)
    return ApiResponse(message="Estimated script subtitles generated.", data=data)


@router.put(
    "/projects/{project_id}/editor/subtitles",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Edit subtitle cues and render mode",
)
def update_editor_subtitles(
    project_id: str,
    payload: SubtitlesUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).update_subtitles(project_id, payload)
    return ApiResponse(message="Subtitles updated.", data=data)


@router.post(
    "/projects/{project_id}/editor/overlays",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Add a timed text/title overlay onto the timeline",
)
def add_text_overlay(
    project_id: str,
    payload: TextOverlayCreateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).add_text_overlay(project_id, payload)
    return ApiResponse(message="Text overlay added.", data=data)


@router.patch(
    "/projects/{project_id}/editor/overlays/{overlay_id}",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Update a timed text/title overlay",
)
def update_text_overlay(
    project_id: str,
    overlay_id: str,
    payload: TextOverlayUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).update_text_overlay(project_id, overlay_id, payload)
    return ApiResponse(message="Text overlay updated.", data=data)


@router.delete(
    "/projects/{project_id}/editor/overlays/{overlay_id}",
    response_model=ApiResponse[EditorTimelineResponse],
    summary="Delete a timed text/title overlay",
)
def delete_text_overlay(
    project_id: str,
    overlay_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[EditorTimelineResponse]:
    data = _svc(db, settings).delete_text_overlay(project_id, overlay_id)
    return ApiResponse(message="Text overlay removed.", data=data)


@router.post(
    "/projects/{project_id}/editor/render",
    response_model=ApiResponse[RenderJobResponse],
    summary="Queue and execute final multi-track MP4 video assembly & render",
)
def start_editor_render(
    project_id: str,
    payload: RenderStartRequest,
    sync: bool = Query(default=False, description="Run render synchronously in current request when true."),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RenderJobResponse]:
    data = _svc(db, settings).start_render(project_id, payload, run_async=not sync)
    return ApiResponse(message="Video render job started.", data=data)


@router.get(
    "/projects/{project_id}/editor/render/{render_job_id}",
    response_model=ApiResponse[RenderJobResponse],
    summary="Poll render job progress, logs, warnings, and output asset metadata",
)
def get_editor_render_job(
    project_id: str,
    render_job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RenderJobResponse]:
    data = _svc(db, settings).get_render_job(project_id, render_job_id)
    return ApiResponse(message="Render job status retrieved.", data=data)


@router.post(
    "/projects/{project_id}/editor/render/{render_job_id}/cancel",
    response_model=ApiResponse[RenderJobResponse],
    summary="Cancel an active or queued video render job safely",
)
def cancel_editor_render(
    project_id: str,
    render_job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RenderJobResponse]:
    data = _svc(db, settings).cancel_render(project_id, render_job_id)
    return ApiResponse(message="Render cancellation requested.", data=data)


@router.post(
    "/projects/{project_id}/editor/render/{render_job_id}/retry",
    response_model=ApiResponse[RenderJobResponse],
    summary="Retry a failed, cancelled, or interrupted render job",
)
def retry_editor_render(
    project_id: str,
    render_job_id: str,
    sync: bool = Query(default=False),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RenderJobResponse]:
    data = _svc(db, settings).retry_render(project_id, render_job_id, run_async=not sync)
    return ApiResponse(message="Render job retry started.", data=data)


@router.post(
    "/projects/{project_id}/editor/renders/{render_asset_id}/extract-frame",
    response_model=ApiResponse[dict[str, Any]],
    summary="Phase 10 hook: extract a representative keyframe image from a rendered video",
)
def extract_render_keyframe(
    project_id: str,
    render_asset_id: str,
    timestamp_seconds: float = Query(default=1.0, ge=0.0),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    data = _svc(db, settings).extract_keyframe(
        project_id, render_asset_id, timestamp_seconds=timestamp_seconds
    )
    return ApiResponse(message="Representative frame extracted.", data=data)
