"""Phase 10 YouTube Content & Publishing REST API endpoints."""

from __future__ import annotations

import urllib.parse
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.youtube import (
    YouTubeAccountConnectionResponse,
    YouTubeMetadataGenerateRequest,
    YouTubeMetadataResponse,
    YouTubeMetadataUpdateRequest,
    YouTubeOAuthStartRequest,
    YouTubeOAuthStartResponse,
    YouTubeOAuthStatusResponse,
    YouTubePlaylistItemResponse,
    YouTubePublishConfirmRequest,
    YouTubePublishPrepareRequest,
    YouTubePublishPrepareResponse,
    YouTubeUploadJobResponse,
)
from app.services.youtube_service import YouTubeService

router = APIRouter(tags=["YouTube Content & Publishing Agent"])


def _svc(db: Session, settings: Settings) -> YouTubeService:
    return YouTubeService(db, settings)


@router.get(
    "/youtube/oauth/status",
    response_model=ApiResponse[YouTubeOAuthStatusResponse],
    summary="Check YouTube OAuth 2.0 configuration state and connected channel accounts",
)
def get_youtube_oauth_status(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeOAuthStatusResponse]:
    data = _svc(db, settings).get_oauth_status()
    return ApiResponse(message="YouTube OAuth status retrieved.", data=data)


@router.post(
    "/youtube/oauth/start",
    response_model=ApiResponse[YouTubeOAuthStartResponse],
    summary="Generate Google OAuth 2.0 authorization URL with backend CSRF state",
)
def start_youtube_oauth(
    payload: YouTubeOAuthStartRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeOAuthStartResponse]:
    data = _svc(db, settings).start_oauth_flow(payload)
    return ApiResponse(message="YouTube OAuth authorization URL created.", data=data)


@router.get(
    "/youtube/oauth/callback",
    summary="Handle Google OAuth 2.0 callback, verify CSRF state, and encrypt stored tokens",
)
def youtube_oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    response_format: str = Query(default="html"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    account, redirect_after = _svc(db, settings).handle_oauth_callback(
        code=code, state=state, error=error
    )
    if response_format == "json":
        return ApiResponse(message="YouTube channel connected.", data=account)

    from app.core.security import validate_frontend_redirect_url

    safe_base = (
        validate_frontend_redirect_url(
            redirect_after,
            allowed_frontend_origins=list(settings.cors_origins),
            fallback_base_url=settings.youtube_frontend_callback_url,
        )
        or settings.youtube_frontend_callback_url
    )
    sep = "&" if "?" in safe_base else "?"
    target = (
        f"{safe_base}{sep}youtube_oauth=connected&channel_id={urllib.parse.quote(account.channel_id)}"
    )
    return RedirectResponse(url=target, status_code=302)


@router.get(
    "/youtube/accounts",
    response_model=ApiResponse[list[YouTubeAccountConnectionResponse]],
    summary="List connected YouTube channels (tokens never exposed)",
)
def list_youtube_accounts(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[YouTubeAccountConnectionResponse]]:
    status_resp = _svc(db, settings).get_oauth_status()
    return ApiResponse(message="Connected YouTube accounts retrieved.", data=status_resp.accounts)


@router.delete(
    "/youtube/accounts/{connection_id}",
    response_model=ApiResponse[YouTubeOAuthStatusResponse],
    summary="Revoke and disconnect a linked YouTube channel",
)
def disconnect_youtube_account(
    connection_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeOAuthStatusResponse]:
    data = _svc(db, settings).disconnect_account(connection_id)
    return ApiResponse(message="YouTube account disconnected.", data=data)


@router.get(
    "/youtube/playlists",
    response_model=ApiResponse[list[YouTubePlaylistItemResponse]],
    summary="List playlists from connected YouTube channel",
)
def list_youtube_playlists(
    connection_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[YouTubePlaylistItemResponse]]:
    data = _svc(db, settings).list_playlists(connection_id)
    return ApiResponse(message="YouTube playlists retrieved.", data=data)


@router.post(
    "/projects/{project_id}/youtube/metadata/generate",
    response_model=ApiResponse[YouTubeMetadataResponse],
    summary="Generate YouTube title, description, tags, category, and timestamps from project data",
)
def generate_youtube_metadata(
    project_id: str,
    payload: YouTubeMetadataGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeMetadataResponse]:
    data = _svc(db, settings).generate_metadata(project_id, payload)
    return ApiResponse(message="YouTube metadata generated.", data=data)


@router.get(
    "/projects/{project_id}/youtube/metadata",
    response_model=ApiResponse[YouTubeMetadataResponse],
    summary="Get or initialize editable YouTube metadata for project",
)
def get_youtube_metadata(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeMetadataResponse]:
    data = _svc(db, settings).get_metadata(project_id)
    return ApiResponse(message="YouTube metadata retrieved.", data=data)


@router.put(
    "/projects/{project_id}/youtube/metadata",
    response_model=ApiResponse[YouTubeMetadataResponse],
    summary="Save and validate edited YouTube metadata with immutable version history",
)
def update_youtube_metadata(
    project_id: str,
    payload: YouTubeMetadataUpdateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeMetadataResponse]:
    data = _svc(db, settings).update_metadata(project_id, payload)
    return ApiResponse(message="YouTube metadata saved.", data=data)


@router.post(
    "/projects/{project_id}/youtube/metadata/versions/{version_number}/restore",
    response_model=ApiResponse[YouTubeMetadataResponse],
    summary="Restore a prior saved version of YouTube metadata",
)
def restore_youtube_metadata_version(
    project_id: str,
    version_number: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeMetadataResponse]:
    data = _svc(db, settings).restore_metadata_version(project_id, version_number)
    return ApiResponse(message=f"Restored YouTube metadata to v{version_number}.", data=data)


@router.post(
    "/projects/{project_id}/youtube/publish/prepare",
    response_model=ApiResponse[YouTubePublishPrepareResponse],
    summary="Prepare publishing review summary and single-use confirmation token (no upload started yet)",
)
def prepare_youtube_publish(
    project_id: str,
    payload: YouTubePublishPrepareRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubePublishPrepareResponse]:
    data = _svc(db, settings).prepare_publish(project_id, payload)
    return ApiResponse(message="Publish review prepared. Explicit confirmation required.", data=data)


@router.post(
    "/projects/{project_id}/youtube/publish/confirm",
    response_model=ApiResponse[YouTubeUploadJobResponse],
    summary="Confirm and execute chunked resumable YouTube video and thumbnail upload",
)
def confirm_youtube_publish(
    project_id: str,
    payload: YouTubePublishConfirmRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeUploadJobResponse]:
    data = _svc(db, settings).confirm_publish(project_id, payload)
    return ApiResponse(message="YouTube publish upload initiated.", data=data)


@router.get(
    "/youtube/publish/jobs/{upload_job_id}",
    response_model=ApiResponse[YouTubeUploadJobResponse],
    summary="Poll YouTube upload job progress, video ID, and thumbnail status",
)
def get_youtube_upload_job(
    upload_job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeUploadJobResponse]:
    data = _svc(db, settings).get_upload_job(upload_job_id)
    return ApiResponse(message="YouTube upload job status retrieved.", data=data)


@router.post(
    "/youtube/publish/jobs/{upload_job_id}/retry",
    response_model=ApiResponse[YouTubeUploadJobResponse],
    summary="Retry a failed or interrupted YouTube upload job safely",
)
def retry_youtube_upload_job(
    upload_job_id: str,
    execute_sync: bool = Query(default=False),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeUploadJobResponse]:
    data = _svc(db, settings).retry_upload_job(upload_job_id, execute_sync=execute_sync)
    return ApiResponse(message="YouTube upload retry triggered.", data=data)


@router.post(
    "/youtube/publish/jobs/{upload_job_id}/thumbnail/retry",
    response_model=ApiResponse[YouTubeUploadJobResponse],
    summary="Retry attaching custom thumbnail to an already-uploaded YouTube video",
)
def retry_youtube_thumbnail_upload(
    upload_job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[YouTubeUploadJobResponse]:
    data = _svc(db, settings).retry_thumbnail_upload(upload_job_id)
    return ApiResponse(message="YouTube custom thumbnail uploaded.", data=data)


@router.get(
    "/projects/{project_id}/youtube/publish/history",
    response_model=ApiResponse[dict[str, Any]],
    summary="Get project YouTube publishing history and upload job log",
)
def get_youtube_publish_history(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    records, jobs = _svc(db, settings).get_publish_history(project_id)
    return ApiResponse(
        message="YouTube publishing history retrieved.",
        data={
            "records": [r.model_dump(mode="json") for r in records],
            "jobs": [j.model_dump(mode="json") for j in jobs],
        },
    )
