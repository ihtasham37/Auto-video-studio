"""Phase 10 YouTube Content & Publishing Service: encrypted OAuth 2.0, metadata versioning, and confirmed uploads."""

from __future__ import annotations

import threading
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.youtube_agent import (
    YOUTUBE_CATEGORIES,
    YOUTUBE_REQUIRED_SCOPES,
    ChapterMarker,
    OAuthNotConfiguredError,
    PublishRequestSpec,
    YouTubeApiError,
    YouTubeDataApiClient,
    YouTubeError,
    YouTubeOAuthService,
    YouTubePublishingService,
    YouTubeUploaderAgent,
    compute_confirmation_digest,
    generate_grounded_metadata_draft,
    validate_youtube_metadata,
)
from agents.youtube_agent.oauth_service import OAuthHttpTransport
from agents.youtube_agent.youtube_client import YouTubeHttpTransport
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.core.security import decrypt_secret_token, encrypt_secret_token
from app.db.base import get_session_factory
from app.db.models import (
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
    RenderAssetModel,
    ScriptModel,
    ThumbnailAssetModel,
    ThumbnailDesignModel,
    YouTubeAccountConnectionModel,
    YouTubeMetadataModel,
    YouTubeMetadataVersionModel,
    YouTubeOAuthStateModel,
    YouTubePublishingRecordModel,
    YouTubeUploadJobModel,
)
from app.schemas.project import StageStatus
from app.schemas.youtube import (
    ChapterMarkerSchema,
    MetadataValidationResponse,
    YouTubeAccountConnectionResponse,
    YouTubeMetadataGenerateRequest,
    YouTubeMetadataResponse,
    YouTubeMetadataUpdateRequest,
    YouTubeMetadataVersionResponse,
    YouTubeOAuthStartRequest,
    YouTubeOAuthStartResponse,
    YouTubeOAuthStatusResponse,
    YouTubePlaylistItemResponse,
    YouTubePublishConfirmRequest,
    YouTubePublishingRecordResponse,
    YouTubePublishPrepareRequest,
    YouTubePublishPrepareResponse,
    YouTubeUploadJobResponse,
)
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from storage.project_storage import ProjectStorageProvider, StorageSecurityError

logger = get_logger("docustudio.youtube")

_ACTIVE_UPLOAD_LOCK = threading.Lock()
_UPLOAD_CANCEL_EVENTS: dict[str, threading.Event] = {}
_UPLOAD_THREADS: dict[str, threading.Thread] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class YouTubeService:
    """Manages YouTube metadata versions, encrypted OAuth connections, explicit confirmation, and uploads."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        oauth_transport: OAuthHttpTransport | None = None,
        api_transport: YouTubeHttpTransport | None = None,
        storage: ProjectStorageProvider | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or resolve_project_storage(settings)
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._agent = YouTubeUploaderAgent()
        self._oauth = YouTubeOAuthService(
            client_id=settings.youtube_client_id,
            client_secret=settings.youtube_client_secret,
            redirect_uri=settings.youtube_redirect_uri,
            scopes=tuple(settings.youtube_oauth_scopes) or YOUTUBE_REQUIRED_SCOPES,
            transport=oauth_transport,
        )
        self._api = YouTubeDataApiClient(transport=api_transport)
        self._publisher = YouTubePublishingService(self._api)

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _require_project(self, project_id: str) -> ProjectModel:
        project = self._db.get(ProjectModel, project_id)
        if project is None:
            raise AppException(
                message=f"Project '{project_id}' not found.",
                code="PROJECT_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return project

    def _get_stage(self, project_id: str, stage_name: str) -> ProjectStageModel | None:
        return self._db.scalar(
            select(ProjectStageModel).where(
                ProjectStageModel.project_id == project_id,
                ProjectStageModel.stage_name == stage_name,
            )
        )

    def _recalculate_project_progress(self, project: ProjectModel) -> None:
        stages = list(
            self._db.scalars(
                select(ProjectStageModel).where(ProjectStageModel.project_id == project.project_id)
            ).all()
        )
        if not stages:
            return
        total = sum(int(st.progress or 0) for st in stages)
        project.progress = max(0, min(100, round(total / len(stages))))

    def _resolve_asset_disk_path(self, project_id: str, asset_id: str) -> Path:
        asset = self._db.get(ProjectAssetModel, asset_id)
        if asset is None or asset.project_id != project_id:
            raise AppException(
                message=f"Project asset '{asset_id}' not found.",
                code="ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        try:
            resolved = self._storage._resolve_within_project(project_id, asset.storage_path)
        except StorageSecurityError as exc:
            raise AppException(
                message=str(exc),
                code="INVALID_ASSET_PATH",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            ) from exc
        if not resolved.is_file():
            raise AppException(
                message=f"Asset file '{asset.filename}' is missing on disk.",
                code="ASSET_MISSING_ON_DISK",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return resolved

    def _serialize_account(self, row: YouTubeAccountConnectionModel) -> YouTubeAccountConnectionResponse:
        return YouTubeAccountConnectionResponse(
            connection_id=row.connection_id,
            channel_id=row.channel_id,
            channel_title=row.channel_title,
            custom_url=row.custom_url,
            thumbnail_url=row.thumbnail_url,
            subscriber_count=row.subscriber_count,
            scopes=list(row.scopes or []),
            status=row.status,
            has_refresh_token=bool(row.encrypted_refresh_token),
            token_expires_at=row.token_expires_at,
            last_error=row.last_error,
            connected_at=row.connected_at,
            updated_at=row.updated_at,
        )

    def _get_valid_access_token(self, conn: YouTubeAccountConnectionModel) -> str:
        exp = _as_utc(conn.token_expires_at)
        now = _utcnow()
        if exp is None or exp > now + timedelta(seconds=90):
            try:
                return decrypt_secret_token(conn.encrypted_access_token, settings=self._settings)
            except Exception as exc:
                conn.status = "expired"
                conn.last_error = f"Stored access token could not be decrypted: {exc}"
                self._db.commit()
                raise AppException(
                    message="Stored OAuth credentials are invalid or expired. Please reconnect your YouTube channel.",
                    code="YOUTUBE_TOKEN_DECRYPT_FAILED",
                    status_code=http_status.HTTP_401_UNAUTHORIZED,
                ) from exc

        if not conn.encrypted_refresh_token:
            conn.status = "expired"
            conn.last_error = "Access token expired and no refresh token is stored."
            self._db.commit()
            raise AppException(
                message="YouTube OAuth session expired. Reconnect your channel to continue.",
                code="YOUTUBE_OAUTH_EXPIRED",
                status_code=http_status.HTTP_401_UNAUTHORIZED,
            )

        try:
            refresh_tok = decrypt_secret_token(conn.encrypted_refresh_token, settings=self._settings)
            bundle = self._oauth.refresh_access_token(refresh_tok)
        except (OAuthNotConfiguredError, YouTubeApiError, ValueError) as exc:
            conn.status = "expired"
            conn.last_error = str(exc)
            self._db.commit()
            raise AppException(
                message=f"Failed to refresh YouTube OAuth token: {exc}",
                code="YOUTUBE_OAUTH_REFRESH_FAILED",
                status_code=http_status.HTTP_401_UNAUTHORIZED,
            ) from exc

        conn.encrypted_access_token = encrypt_secret_token(bundle.access_token, settings=self._settings)
        if bundle.refresh_token:
            conn.encrypted_refresh_token = encrypt_secret_token(bundle.refresh_token, settings=self._settings)
        conn.token_expires_at = bundle.expires_at
        conn.scopes = list(bundle.scopes)
        conn.status = "connected"
        conn.last_error = None
        conn.updated_at = now
        self._db.commit()
        return bundle.access_token

    def _serialize_metadata(self, meta: YouTubeMetadataModel) -> YouTubeMetadataResponse:
        chapters = [
            ChapterMarker.from_dict(c) for c in (meta.chapters or []) if isinstance(c, dict)
        ]
        ra = self._db.scalar(
            select(RenderAssetModel)
            .where(RenderAssetModel.project_id == meta.project_id)
            .order_by(RenderAssetModel.is_latest.desc(), RenderAssetModel.created_at.desc())
            .limit(1)
        )
        duration_sec = float(ra.duration_ms) / 1000.0 if ra else None
        val = validate_youtube_metadata(
            title=meta.title,
            description=meta.description,
            tags=list(meta.tags or []),
            hashtags=list(meta.hashtags or []),
            category_id=meta.category_id,
            chapters=chapters,
            video_duration_seconds=duration_sec,
            privacy_status=meta.privacy_status,
        )
        checklist = [
            {"id": "title", "label": "Title <= 100 chars", "passed": 0 < len(meta.title) <= 100},
            {"id": "thumbnail", "label": "Custom thumbnail selected", "passed": bool(meta.selected_thumbnail_id)},
            {
                "id": "chapters",
                "label": "Starts at 00:00 with >= 3 chapters",
                "passed": len(chapters) >= 3 and chapters[0].timestamp_seconds == 0,
            },
            {
                "id": "privacy",
                "label": "Explicit privacy configured",
                "passed": meta.privacy_status in {"private", "unlisted", "public"},
            },
        ]
        versions = [
            YouTubeMetadataVersionResponse(
                version_id=v.version_id,
                version_number=v.version_number,
                change_note=v.change_note,
                created_at=v.created_at,
            )
            for v in sorted(meta.versions, key=lambda x: x.version_number, reverse=True)
        ]
        return YouTubeMetadataResponse(
            metadata_id=meta.metadata_id,
            project_id=meta.project_id,
            title=meta.title,
            title_suggestions=list(meta.title_suggestions or []),
            description=meta.description,
            tags=list(meta.tags or []),
            hashtags=list(meta.hashtags or []),
            category_id=meta.category_id,
            category_name=YOUTUBE_CATEGORIES.get(meta.category_id, meta.category_name),
            chapters=[ChapterMarkerSchema(**c.to_dict()) for c in chapters],
            pinned_comment=meta.pinned_comment,
            call_to_action=meta.call_to_action,
            default_language=meta.default_language,
            privacy_status=meta.privacy_status,
            made_for_kids=bool(meta.made_for_kids),
            selected_thumbnail_id=meta.selected_thumbnail_id,
            selected_playlist_id=meta.selected_playlist_id,
            timing_estimated=bool(meta.timing_estimated),
            disclosure=meta.disclosure,
            current_version=int(meta.current_version),
            validation=MetadataValidationResponse(**val.to_dict()),
            checklist=checklist,
            versions=versions,
            created_at=meta.created_at,
            updated_at=meta.updated_at,
        )

    def _serialize_upload_job(self, job: YouTubeUploadJobModel) -> YouTubeUploadJobResponse:
        return YouTubeUploadJobResponse(
            upload_job_id=job.upload_job_id,
            project_id=job.project_id,
            render_asset_id=job.render_asset_id,
            thumbnail_id=job.thumbnail_id,
            connection_id=job.connection_id,
            channel_id=job.channel_id,
            playlist_id=job.playlist_id,
            privacy_status=job.privacy_status,
            publish_at=job.publish_at,
            title_snapshot=job.title_snapshot,
            confirmed_by_user=bool(job.confirmed_by_user),
            status=job.status,
            progress_percent=float(job.progress_percent),
            uploaded_bytes=int(job.uploaded_bytes),
            total_bytes=int(job.total_bytes),
            youtube_video_id=job.youtube_video_id,
            youtube_video_url=job.youtube_video_url,
            thumbnail_uploaded=bool(job.thumbnail_uploaded),
            playlist_added=bool(job.playlist_added),
            retry_count=int(job.retry_count),
            warnings=list(job.warnings or []),
            attempt_history=list(job.attempt_history or []),
            error_code=job.error_code,
            error_message=job.error_message,
            created_at=job.created_at,
            updated_at=job.updated_at,
            completed_at=job.completed_at,
        )

    # ------------------------------------------------------------------
    # OAuth 2.0 Channel Connection Endpoints
    # ------------------------------------------------------------------

    def get_oauth_status(self) -> YouTubeOAuthStatusResponse:
        configured = self._oauth.is_configured
        accounts = list(
            self._db.scalars(
                select(YouTubeAccountConnectionModel).order_by(YouTubeAccountConnectionModel.updated_at.desc())
            ).all()
        )
        active = [a for a in accounts if a.status == "connected"]
        expired = [a for a in accounts if a.status == "expired"]

        if not configured:
            status_str = "setup_required"
            setup_msg = (
                "YouTube OAuth 2.0 credentials are not configured on the backend. "
                "Set YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, and YOUTUBE_REDIRECT_URI "
                "in your environment (using Google Cloud OAuth 2.0 Web Client credentials) to connect a channel."
            )
        elif active:
            status_str = "connected"
            setup_msg = None
        elif expired:
            status_str = "expired"
            setup_msg = "Previously connected YouTube OAuth token expired. Reconnect your channel."
        else:
            status_str = "disconnected"
            setup_msg = None

        return YouTubeOAuthStatusResponse(
            configured=configured,
            connected=bool(active),
            status=status_str,
            setup_instructions=setup_msg,
            redirect_uri=self._settings.youtube_redirect_uri if configured else None,
            required_scopes=list(self._oauth.scopes),
            accounts=[self._serialize_account(a) for a in accounts if a.status != "disconnected"],
        )

    def _validate_redirect_url(self, redirect_after: str | None) -> str | None:
        from app.core.security import validate_frontend_redirect_url

        return validate_frontend_redirect_url(
            redirect_after,
            allowed_frontend_origins=list(self._settings.cors_origins),
            fallback_base_url=self._settings.youtube_frontend_callback_url,
        )

    def start_oauth_flow(self, payload: YouTubeOAuthStartRequest) -> YouTubeOAuthStartResponse:
        try:
            self._oauth.require_configured()
        except OAuthNotConfiguredError as exc:
            raise AppException(
                message=str(exc),
                code=exc.code,
                status_code=http_status.HTTP_400_BAD_REQUEST,
            ) from exc

        safe_redirect = self._validate_redirect_url(payload.redirect_after)
        now = _utcnow()
        expires_at = now + timedelta(seconds=max(120, int(self._settings.youtube_oauth_state_ttl_seconds)))
        state_tok = self._oauth.generate_state_token()
        row = YouTubeOAuthStateModel(
            state=state_tok,
            project_id=payload.project_id,
            redirect_after=safe_redirect,
            consumed=False,
            expires_at=expires_at,
            created_at=now,
        )
        self._db.add(row)
        self._db.commit()

        auth_url = self._oauth.build_authorization_url(state=state_tok)
        return YouTubeOAuthStartResponse(
            authorization_url=auth_url,
            state=state_tok,
            expires_at=expires_at,
        )

    def handle_oauth_callback(
        self,
        *,
        code: str | None,
        state: str | None,
        error: str | None = None,
    ) -> tuple[YouTubeAccountConnectionResponse, str | None]:
        if error:
            raise AppException(
                message=f"Google OAuth authorization denied: {error}",
                code="YOUTUBE_OAUTH_DENIED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        if not state or not code:
            raise AppException(
                message="Both 'code' and CSRF 'state' parameters are required for YouTube OAuth callback.",
                code="YOUTUBE_OAUTH_INVALID_CALLBACK",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        state_row = self._db.get(YouTubeOAuthStateModel, state)
        if state_row is None:
            raise AppException(
                message="Invalid or unknown YouTube OAuth state token (possible CSRF mismatch).",
                code="YOUTUBE_OAUTH_STATE_INVALID",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        if state_row.consumed:
            raise AppException(
                message="This YouTube OAuth state token has already been used.",
                code="YOUTUBE_OAUTH_STATE_REPLAYED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        exp = _as_utc(state_row.expires_at)
        if exp is not None and exp < _utcnow():
            raise AppException(
                message="YouTube OAuth state token expired. Please start connection again.",
                code="YOUTUBE_OAUTH_STATE_EXPIRED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        state_row.consumed = True
        self._db.flush()

        try:
            bundle = self._oauth.exchange_code(code)
            channels = self._api.list_my_channels(bundle.access_token)
        except (OAuthNotConfiguredError, YouTubeApiError) as exc:
            self._db.commit()
            raise AppException(
                message=str(exc),
                code=exc.code,
                status_code=http_status.HTTP_502_BAD_GATEWAY if not isinstance(exc, OAuthNotConfiguredError) else 400,
            ) from exc

        if not channels:
            self._db.commit()
            raise AppException(
                message="The authenticated Google account has no YouTube channel.",
                code="YOUTUBE_NO_CHANNEL_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        primary = channels[0]
        now = _utcnow()
        existing = self._db.scalar(
            select(YouTubeAccountConnectionModel).where(
                YouTubeAccountConnectionModel.channel_id == primary.channel_id
            )
        )
        enc_access = encrypt_secret_token(bundle.access_token, settings=self._settings)
        enc_refresh = (
            encrypt_secret_token(bundle.refresh_token, settings=self._settings)
            if bundle.refresh_token
            else None
        )

        if existing is not None:
            existing.channel_title = primary.channel_title
            existing.custom_url = primary.custom_url
            existing.thumbnail_url = primary.thumbnail_url
            existing.subscriber_count = primary.subscriber_count
            existing.scopes = list(bundle.scopes)
            existing.status = "connected"
            existing.encrypted_access_token = enc_access
            if enc_refresh:
                existing.encrypted_refresh_token = enc_refresh
            existing.token_expires_at = bundle.expires_at
            existing.last_error = None
            existing.updated_at = now
            conn_row = existing
        else:
            conn_row = YouTubeAccountConnectionModel(
                connection_id=f"ytconn_{uuid.uuid4().hex[:12]}",
                channel_id=primary.channel_id,
                channel_title=primary.channel_title,
                custom_url=primary.custom_url,
                thumbnail_url=primary.thumbnail_url,
                subscriber_count=primary.subscriber_count,
                scopes=list(bundle.scopes),
                status="connected",
                encrypted_access_token=enc_access,
                encrypted_refresh_token=enc_refresh,
                token_expires_at=bundle.expires_at,
                connected_at=now,
                updated_at=now,
            )
            self._db.add(conn_row)

        self._db.commit()
        logger.info("Connected YouTube channel '%s' (%s)", conn_row.channel_title, conn_row.channel_id)
        return self._serialize_account(conn_row), state_row.redirect_after

    def disconnect_account(self, connection_id: str) -> YouTubeOAuthStatusResponse:
        conn = self._db.get(YouTubeAccountConnectionModel, connection_id)
        if conn is None:
            raise AppException(
                message=f"YouTube connection '{connection_id}' not found.",
                code="YOUTUBE_CONNECTION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        try:
            tok = decrypt_secret_token(
                conn.encrypted_refresh_token or conn.encrypted_access_token,
                settings=self._settings,
            )
            self._oauth.revoke_token(tok)
        except Exception:
            pass

        self._db.delete(conn)
        self._db.commit()
        return self.get_oauth_status()

    def list_playlists(self, connection_id: str | None = None) -> list[YouTubePlaylistItemResponse]:
        conn = self._resolve_connected_account(connection_id)
        access_token = self._get_valid_access_token(conn)
        try:
            rows = self._api.list_my_playlists(access_token)
        except YouTubeApiError as exc:
            raise AppException(
                message=str(exc),
                code=exc.code,
                status_code=exc.status_code if 400 <= exc.status_code < 600 else 502,
            ) from exc
        return [YouTubePlaylistItemResponse(**r) for r in rows]

    def _resolve_connected_account(self, connection_id: str | None) -> YouTubeAccountConnectionModel:
        if connection_id:
            conn = self._db.get(YouTubeAccountConnectionModel, connection_id)
            if conn is None or conn.status == "disconnected":
                raise AppException(
                    message=f"YouTube connection '{connection_id}' is not connected.",
                    code="YOUTUBE_NOT_CONNECTED",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )
            return conn
        conn = self._db.scalar(
            select(YouTubeAccountConnectionModel)
            .where(YouTubeAccountConnectionModel.status == "connected")
            .order_by(YouTubeAccountConnectionModel.updated_at.desc())
            .limit(1)
        )
        if conn is None:
            raise AppException(
                message="No connected YouTube channel found. Connect your channel via OAuth 2.0 first.",
                code="YOUTUBE_NOT_CONNECTED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        return conn

    # ------------------------------------------------------------------
    # YouTube Metadata Generator & Editor
    # ------------------------------------------------------------------

    def generate_metadata(
        self, project_id: str, payload: YouTubeMetadataGenerateRequest
    ) -> YouTubeMetadataResponse:
        project = self._require_project(project_id)
        script = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project_id)
            .order_by(ScriptModel.current_version.desc(), ScriptModel.updated_at.desc())
            .limit(1)
        )
        ra = (
            self._db.get(RenderAssetModel, payload.render_asset_id)
            if payload.render_asset_id
            else self._db.scalar(
                select(RenderAssetModel)
                .where(RenderAssetModel.project_id == project_id)
                .order_by(RenderAssetModel.is_latest.desc(), RenderAssetModel.created_at.desc())
                .limit(1)
            )
        )
        approved_thumb = self._db.scalar(
            select(ThumbnailDesignModel)
            .where(ThumbnailDesignModel.project_id == project_id)
            .order_by(ThumbnailDesignModel.is_approved.desc(), ThumbnailDesignModel.updated_at.desc())
            .limit(1)
        )

        sections_raw = (
            [
                {
                    "section_id": s.section_id,
                    "section_order": s.section_order,
                    "section_title": s.section_title,
                    "narration_text": s.narration_text,
                }
                for s in (script.sections or [])
            ]
            if script
            else []
        )
        handoff_chapters = (
            list((ra.phase10_handoff or {}).get("chapter_candidates") or []) if ra else []
        )
        duration_sec = float(ra.duration_ms) / 1000.0 if ra else 0.0

        draft = generate_grounded_metadata_draft(
            project_name=project.project_name,
            project_description=project.description or "",
            video_type=project.video_type or "Documentary",
            video_style=project.video_style or "",
            script_title=script.title if script else None,
            script_intro=script.introduction if script else "",
            sections=sections_raw,
            handoff_chapters=handoff_chapters,
            duration_seconds=duration_sec,
            suggested_thumbnail_id=approved_thumb.thumbnail_id if approved_thumb else None,
            custom_instructions=payload.custom_instructions,
        )

        existing = self._db.scalar(
            select(YouTubeMetadataModel).where(YouTubeMetadataModel.project_id == project_id)
        )
        now = _utcnow()
        chapters_json = [c.to_dict() for c in draft.chapters]
        if existing is None:
            meta = YouTubeMetadataModel(
                metadata_id=f"ytmeta_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                title=draft.title,
                title_suggestions=draft.title_suggestions,
                description=draft.description,
                tags=draft.tags,
                hashtags=draft.hashtags,
                category_id=draft.category_id,
                category_name=draft.category_name,
                chapters=chapters_json,
                pinned_comment=draft.pinned_comment,
                call_to_action=draft.call_to_action,
                default_language=(
                    script.language
                    if script and getattr(script, "language", None)
                    else str((project.voice_settings or {}).get("language") or "en")
                ),
                privacy_status=payload.privacy_status or "private",
                selected_thumbnail_id=draft.suggested_thumbnail_id,
                timing_estimated=draft.timing_estimated,
                disclosure=draft.disclosure,
                current_version=1,
                created_at=now,
                updated_at=now,
            )
            self._db.add(meta)
            self._db.flush()
        else:
            meta = existing
            meta.title = draft.title
            meta.title_suggestions = draft.title_suggestions
            meta.description = draft.description
            meta.tags = draft.tags
            meta.hashtags = draft.hashtags
            meta.category_id = draft.category_id
            meta.category_name = draft.category_name
            meta.chapters = chapters_json
            meta.pinned_comment = draft.pinned_comment
            meta.call_to_action = draft.call_to_action
            meta.selected_thumbnail_id = meta.selected_thumbnail_id or draft.suggested_thumbnail_id
            meta.timing_estimated = draft.timing_estimated
            meta.disclosure = draft.disclosure
            meta.current_version = int(meta.current_version) + 1
            meta.updated_at = now
            self._db.flush()

        ver = YouTubeMetadataVersionModel(
            version_id=f"ytmver_{uuid.uuid4().hex[:12]}",
            metadata_id=meta.metadata_id,
            project_id=project_id,
            version_number=meta.current_version,
            change_note="Generated metadata from project script & render handoff",
            snapshot_data={
                "title": meta.title,
                "title_suggestions": meta.title_suggestions,
                "description": meta.description,
                "tags": meta.tags,
                "hashtags": meta.hashtags,
                "category_id": meta.category_id,
                "chapters": meta.chapters,
                "pinned_comment": meta.pinned_comment,
                "call_to_action": meta.call_to_action,
                "privacy_status": meta.privacy_status,
                "made_for_kids": meta.made_for_kids,
                "selected_thumbnail_id": meta.selected_thumbnail_id,
                "selected_playlist_id": meta.selected_playlist_id,
            },
        )
        self._db.add(ver)
        self._db.commit()
        return self._serialize_metadata(meta)

    def get_metadata(self, project_id: str) -> YouTubeMetadataResponse:
        self._require_project(project_id)
        meta = self._db.scalar(
            select(YouTubeMetadataModel).where(YouTubeMetadataModel.project_id == project_id)
        )
        if meta is None:
            return self.generate_metadata(project_id, YouTubeMetadataGenerateRequest())
        return self._serialize_metadata(meta)

    def update_metadata(
        self, project_id: str, payload: YouTubeMetadataUpdateRequest
    ) -> YouTubeMetadataResponse:
        self._require_project(project_id)
        meta = self._db.scalar(
            select(YouTubeMetadataModel).where(YouTubeMetadataModel.project_id == project_id)
        )
        if meta is None:
            self.generate_metadata(project_id, YouTubeMetadataGenerateRequest())
            meta = self._db.scalar(
                select(YouTubeMetadataModel).where(YouTubeMetadataModel.project_id == project_id)
            )
            assert meta is not None

        chapters_objs = [ChapterMarker(**c.model_dump()) for c in payload.chapters]
        ra = self._db.scalar(
            select(RenderAssetModel)
            .where(RenderAssetModel.project_id == project_id)
            .order_by(RenderAssetModel.is_latest.desc(), RenderAssetModel.created_at.desc())
            .limit(1)
        )
        val = validate_youtube_metadata(
            title=payload.title,
            description=payload.description,
            tags=payload.tags,
            hashtags=payload.hashtags,
            category_id=payload.category_id,
            chapters=chapters_objs,
            video_duration_seconds=(float(ra.duration_ms) / 1000.0) if ra else None,
            privacy_status=payload.privacy_status,
        )
        if not val.valid:
            raise AppException(
                message="YouTube metadata validation failed: " + "; ".join(val.errors),
                code="YOUTUBE_METADATA_INVALID",
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        meta.title = payload.title.strip()
        if payload.title_suggestions is not None:
            meta.title_suggestions = payload.title_suggestions
        meta.description = payload.description
        meta.tags = [t.strip() for t in payload.tags if t.strip()]
        meta.hashtags = [h.strip() for h in payload.hashtags if h.strip()]
        meta.category_id = payload.category_id
        meta.category_name = YOUTUBE_CATEGORIES.get(payload.category_id, "Custom")
        meta.chapters = [c.model_dump() for c in payload.chapters]
        meta.pinned_comment = payload.pinned_comment
        meta.call_to_action = payload.call_to_action
        meta.default_language = payload.default_language
        meta.privacy_status = payload.privacy_status
        meta.made_for_kids = payload.made_for_kids
        meta.selected_thumbnail_id = payload.selected_thumbnail_id
        meta.selected_playlist_id = payload.selected_playlist_id
        meta.timing_estimated = any(c.timing_source == "script_estimated" for c in payload.chapters)
        meta.current_version = int(meta.current_version) + 1
        meta.updated_at = _utcnow()

        ver = YouTubeMetadataVersionModel(
            version_id=f"ytmver_{uuid.uuid4().hex[:12]}",
            metadata_id=meta.metadata_id,
            project_id=project_id,
            version_number=meta.current_version,
            change_note=payload.change_note[:255],
            snapshot_data={
                "title": meta.title,
                "title_suggestions": meta.title_suggestions,
                "description": meta.description,
                "tags": meta.tags,
                "hashtags": meta.hashtags,
                "category_id": meta.category_id,
                "chapters": meta.chapters,
                "pinned_comment": meta.pinned_comment,
                "call_to_action": meta.call_to_action,
                "privacy_status": meta.privacy_status,
                "made_for_kids": meta.made_for_kids,
                "selected_thumbnail_id": meta.selected_thumbnail_id,
                "selected_playlist_id": meta.selected_playlist_id,
            },
        )
        self._db.add(ver)
        self._db.commit()
        return self._serialize_metadata(meta)

    def restore_metadata_version(
        self, project_id: str, version_number: int
    ) -> YouTubeMetadataResponse:
        self._require_project(project_id)
        meta = self._db.scalar(
            select(YouTubeMetadataModel).where(YouTubeMetadataModel.project_id == project_id)
        )
        if meta is None:
            raise AppException(
                message="YouTube metadata not found for project.",
                code="YOUTUBE_METADATA_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        ver = self._db.scalar(
            select(YouTubeMetadataVersionModel).where(
                YouTubeMetadataVersionModel.metadata_id == meta.metadata_id,
                YouTubeMetadataVersionModel.version_number == version_number,
            )
        )
        if ver is None:
            raise AppException(
                message=f"Metadata version v{version_number} not found.",
                code="YOUTUBE_METADATA_VERSION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        snap = dict(ver.snapshot_data or {})
        meta.title = str(snap.get("title") or meta.title)
        meta.title_suggestions = list(snap.get("title_suggestions") or [])
        meta.description = str(snap.get("description") or "")
        meta.tags = list(snap.get("tags") or [])
        meta.hashtags = list(snap.get("hashtags") or [])
        meta.category_id = str(snap.get("category_id") or "27")
        meta.category_name = YOUTUBE_CATEGORIES.get(meta.category_id, "Education")
        meta.chapters = list(snap.get("chapters") or [])
        meta.pinned_comment = str(snap.get("pinned_comment") or "")
        meta.call_to_action = str(snap.get("call_to_action") or "")
        meta.privacy_status = str(snap.get("privacy_status") or "private")
        meta.made_for_kids = bool(snap.get("made_for_kids", False))
        meta.selected_thumbnail_id = snap.get("selected_thumbnail_id")
        meta.selected_playlist_id = snap.get("selected_playlist_id")
        meta.current_version = int(meta.current_version) + 1
        meta.updated_at = _utcnow()

        self._db.add(
            YouTubeMetadataVersionModel(
                version_id=f"ytmver_{uuid.uuid4().hex[:12]}",
                metadata_id=meta.metadata_id,
                project_id=project_id,
                version_number=meta.current_version,
                change_note=f"Restored metadata from v{version_number}",
                snapshot_data=snap,
            )
        )
        self._db.commit()
        return self._serialize_metadata(meta)

    # ------------------------------------------------------------------
    # Publishing Prepare, Confirmation, Execution & Retry
    # ------------------------------------------------------------------

    def prepare_publish(
        self, project_id: str, payload: YouTubePublishPrepareRequest
    ) -> YouTubePublishPrepareResponse:
        self._require_project(project_id)
        conn = self._resolve_connected_account(payload.connection_id)

        ra = (
            self._db.get(RenderAssetModel, payload.render_asset_id)
            if payload.render_asset_id
            else self._db.scalar(
                select(RenderAssetModel)
                .where(RenderAssetModel.project_id == project_id)
                .order_by(RenderAssetModel.is_latest.desc(), RenderAssetModel.created_at.desc())
                .limit(1)
            )
        )
        if ra is None or ra.project_id != project_id:
            raise AppException(
                message="No exported MP4 render asset found for this project. Render final video in Video Editor first.",
                code="RENDER_ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        video_disk = self._resolve_asset_disk_path(project_id, ra.asset_id)
        video_pa = self._db.get(ProjectAssetModel, ra.asset_id)

        meta = self._db.scalar(
            select(YouTubeMetadataModel).where(YouTubeMetadataModel.project_id == project_id)
        )
        if meta is None:
            self.generate_metadata(project_id, YouTubeMetadataGenerateRequest(render_asset_id=ra.render_asset_id))
            meta = self._db.scalar(
                select(YouTubeMetadataModel).where(YouTubeMetadataModel.project_id == project_id)
            )
            assert meta is not None

        thumb_id = payload.thumbnail_id or meta.selected_thumbnail_id
        thumb: ThumbnailDesignModel | None = None
        thumb_ta: ThumbnailAssetModel | None = None
        if thumb_id:
            thumb = self._db.get(ThumbnailDesignModel, thumb_id)
            if thumb is None or thumb.project_id != project_id:
                raise AppException(
                    message=f"Selected thumbnail '{thumb_id}' not found.",
                    code="THUMBNAIL_NOT_FOUND",
                    status_code=http_status.HTTP_404_NOT_FOUND,
                )
            if thumb.exported_thumbnail_asset_id:
                thumb_ta = self._db.get(ThumbnailAssetModel, thumb.exported_thumbnail_asset_id)
                if thumb_ta:
                    self._resolve_asset_disk_path(project_id, thumb_ta.asset_id)

        chapters = [ChapterMarker.from_dict(c) for c in (meta.chapters or []) if isinstance(c, dict)]
        val = validate_youtube_metadata(
            title=meta.title,
            description=meta.description,
            tags=list(meta.tags or []),
            hashtags=list(meta.hashtags or []),
            category_id=meta.category_id,
            chapters=chapters,
            video_duration_seconds=float(ra.duration_ms) / 1000.0,
            privacy_status=payload.privacy_status,
        )
        if not val.valid:
            raise AppException(
                message="Fix metadata validation errors before preparing publish: " + "; ".join(val.errors),
                code="YOUTUBE_METADATA_INVALID",
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        warnings = list(val.warnings)
        if thumb and thumb_ta and thumb_ta.exceeds_recommended_2mb:
            warnings.append("Selected thumbnail exceeds Creator Studio 2 MB recommended threshold (within 50 MB API max).")
        if thumb is None:
            warnings.append("No custom thumbnail selected; YouTube will auto-generate frames unless you select a thumbnail.")
        if payload.privacy_status == "public":
            warnings.append("Privacy is set to PUBLIC: the video will be immediately visible on YouTube after upload.")

        digest = compute_confirmation_digest(
            {
                "project_id": project_id,
                "render_asset_id": ra.render_asset_id,
                "thumbnail_id": thumb.thumbnail_id if thumb else None,
                "connection_id": conn.connection_id,
                "channel_id": conn.channel_id,
                "privacy_status": payload.privacy_status,
                "playlist_id": payload.playlist_id,
                "title": meta.title,
                "category_id": meta.category_id,
            }
        )

        # Prevent silent duplicate uploads while a job for the same project & render is actively uploading
        active_dup = self._db.scalar(
            select(YouTubeUploadJobModel).where(
                YouTubeUploadJobModel.project_id == project_id,
                YouTubeUploadJobModel.render_asset_id == ra.render_asset_id,
                YouTubeUploadJobModel.status.in_(["queued", "uploading", "processing_thumbnail"]),
            )
        )
        if active_dup is not None:
            raise AppException(
                message=f"An active YouTube upload ({active_dup.upload_job_id}) is already in progress for this rendered video.",
                code="YOUTUBE_UPLOAD_ALREADY_ACTIVE",
                status_code=http_status.HTTP_409_CONFLICT,
            )

        job = YouTubeUploadJobModel(
            upload_job_id=f"ytjob_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            render_asset_id=ra.render_asset_id,
            thumbnail_id=thumb.thumbnail_id if thumb else None,
            connection_id=conn.connection_id,
            channel_id=conn.channel_id,
            playlist_id=payload.playlist_id,
            privacy_status=payload.privacy_status,
            publish_at=payload.publish_at,
            title_snapshot=meta.title,
            metadata_snapshot={
                "title": meta.title,
                "description": meta.description,
                "tags": list(meta.tags or []),
                "category_id": meta.category_id,
                "default_language": meta.default_language,
                "made_for_kids": bool(payload.made_for_kids or meta.made_for_kids),
            },
            confirmation_digest=digest,
            confirmed_by_user=False,
            status="pending_confirmation",
            progress_percent=0.0,
            uploaded_bytes=0,
            total_bytes=video_disk.stat().st_size,
            warnings=warnings,
        )
        self._db.add(job)
        self._db.commit()

        return YouTubePublishPrepareResponse(
            upload_job_id=job.upload_job_id,
            confirmation_digest=digest,
            project_id=project_id,
            render_asset_id=ra.render_asset_id,
            video_filename=video_pa.filename if video_pa else video_disk.name,
            video_file_size_bytes=video_disk.stat().st_size,
            thumbnail_id=thumb.thumbnail_id if thumb else None,
            thumbnail_title=thumb.title if thumb else None,
            thumbnail_download_url=(
                f"/api/v1/projects/{project_id}/assets/{thumb_ta.asset_id}/download"
                if thumb_ta
                else None
            ),
            channel_id=conn.channel_id,
            channel_title=conn.channel_title,
            playlist_id=payload.playlist_id,
            privacy_status=payload.privacy_status,
            publish_at=payload.publish_at,
            title=meta.title,
            description_preview=meta.description[:320],
            tags_count=len(meta.tags or []),
            category_id=meta.category_id,
            category_name=YOUTUBE_CATEGORIES.get(meta.category_id, "Education"),
            chapters_count=len(chapters),
            validation=MetadataValidationResponse(**val.to_dict()),
            warnings=warnings,
            confirmation_prompt=(
                f"Confirm upload of '{meta.title}' to channel '{conn.channel_title}' "
                f"with privacy '{payload.privacy_status}'."
            ),
        )

    def confirm_publish(
        self, project_id: str, payload: YouTubePublishConfirmRequest
    ) -> YouTubeUploadJobResponse:
        self._require_project(project_id)
        if not payload.confirmed_by_user:
            raise AppException(
                message="YouTube publishing requires explicit user confirmation (confirmed_by_user=true).",
                code="YOUTUBE_CONFIRMATION_REQUIRED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        job = self._db.get(YouTubeUploadJobModel, payload.upload_job_id)
        if job is None or job.project_id != project_id:
            raise AppException(
                message=f"YouTube upload job '{payload.upload_job_id}' not found.",
                code="YOUTUBE_UPLOAD_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        if job.confirmation_digest != payload.confirmation_digest:
            raise AppException(
                message="Confirmation digest mismatch; re-prepare the publish review before uploading.",
                code="YOUTUBE_CONFIRMATION_MISMATCH",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        if job.status in {"uploading", "processing_thumbnail"}:
            raise AppException(
                message="This YouTube upload job is already running.",
                code="YOUTUBE_UPLOAD_ALREADY_ACTIVE",
                status_code=http_status.HTTP_409_CONFLICT,
            )
        if job.status == "completed" and job.youtube_video_id:
            return self._serialize_upload_job(job)

        job.confirmed_by_user = True
        job.confirmed_at = _utcnow()
        job.status = "queued"
        job.error_code = None
        job.error_message = None
        self._db.commit()

        if payload.execute_sync:
            self._execute_upload_job(job.upload_job_id)
            self._db.refresh(job)
            return self._serialize_upload_job(job)

        t = threading.Thread(
            target=self._run_upload_job_background,
            args=(job.upload_job_id, self._settings.database_url),
            daemon=True,
        )
        with _ACTIVE_UPLOAD_LOCK:
            _UPLOAD_THREADS[job.upload_job_id] = t
        t.start()
        return self._serialize_upload_job(job)

    def _run_upload_job_background(self, upload_job_id: str, database_url: str) -> None:
        factory = get_session_factory(database_url)
        with factory() as bg_db:
            svc = YouTubeService(bg_db, self._settings)
            svc._execute_upload_job(upload_job_id)

    def _execute_upload_job(self, upload_job_id: str) -> None:
        cancel_ev = threading.Event()
        with _ACTIVE_UPLOAD_LOCK:
            _UPLOAD_CANCEL_EVENTS[upload_job_id] = cancel_ev

        try:
            job = self._db.get(YouTubeUploadJobModel, upload_job_id)
            if job is None:
                return
            project = self._require_project(job.project_id)
            conn = self._resolve_connected_account(job.connection_id)
            access_token = self._get_valid_access_token(conn)

            ra = self._db.get(RenderAssetModel, job.render_asset_id)
            if ra is None:
                raise AppException(
                    message="Target render video asset not found.",
                    code="RENDER_ASSET_NOT_FOUND",
                    status_code=404,
                )
            video_path = self._resolve_asset_disk_path(job.project_id, ra.asset_id)

            thumb_path: Path | None = None
            if job.thumbnail_id:
                td = self._db.get(ThumbnailDesignModel, job.thumbnail_id)
                if td and td.exported_thumbnail_asset_id:
                    ta = self._db.get(ThumbnailAssetModel, td.exported_thumbnail_asset_id)
                    if ta:
                        thumb_path = self._resolve_asset_disk_path(job.project_id, ta.asset_id)

            snap = dict(job.metadata_snapshot or {})
            spec = PublishRequestSpec(
                project_id=job.project_id,
                video_path=video_path,
                title=str(snap.get("title") or job.title_snapshot),
                description=str(snap.get("description") or ""),
                tags=list(snap.get("tags") or []),
                category_id=str(snap.get("category_id") or "27"),
                privacy_status=job.privacy_status,
                default_language=str(snap.get("default_language") or "en"),
                made_for_kids=bool(snap.get("made_for_kids", False)),
                publish_at=job.publish_at,
                thumbnail_path=thumb_path,
                playlist_id=job.playlist_id,
                chunk_size_bytes=self._settings.youtube_upload_chunk_size_bytes,
                thumbnail_api_max_bytes=self._settings.youtube_thumbnail_api_max_bytes,
            )

            job.status = "uploading"
            job.updated_at = _utcnow()
            self._db.commit()

            def _on_progress(uploaded: int, total: int, pct: float) -> None:
                row = self._db.get(YouTubeUploadJobModel, upload_job_id)
                if row is not None:
                    row.uploaded_bytes = uploaded
                    row.total_bytes = total
                    row.progress_percent = pct
                    row.updated_at = _utcnow()
                    self._db.commit()

            result = self._publisher.execute_publish(
                access_token,
                spec,
                confirmed_by_user=bool(job.confirmed_by_user),
                existing_video_id=job.youtube_video_id,
                existing_upload_uri=job.resumable_upload_uri,
                progress_callback=_on_progress,
                cancel_event=cancel_ev,
            )

            now = _utcnow()
            job.resumable_upload_uri = result.resumable_upload_uri
            job.warnings = result.warnings
            job.youtube_video_id = result.youtube_video_id
            job.youtube_video_url = result.youtube_video_url
            job.thumbnail_uploaded = result.thumbnail_uploaded
            job.playlist_added = result.playlist_added

            history = list(job.attempt_history or [])
            history.append(
                {
                    "attempt": len(history) + 1,
                    "timestamp": now.isoformat(),
                    "video_uploaded": result.video_uploaded,
                    "youtube_video_id": result.youtube_video_id,
                    "thumbnail_uploaded": result.thumbnail_uploaded,
                    "error_code": result.error_code,
                    "error_message": result.error_message,
                }
            )
            job.attempt_history = history

            if result.video_uploaded and result.youtube_video_id:
                if result.error_message:
                    job.status = "partial_failure"
                    job.error_code = result.error_code
                    job.error_message = result.error_message
                else:
                    job.status = "completed"
                    job.progress_percent = 100.0
                    job.error_code = None
                    job.error_message = None
                    job.completed_at = now

                existing_rec = self._db.scalar(
                    select(YouTubePublishingRecordModel).where(
                        YouTubePublishingRecordModel.upload_job_id == job.upload_job_id
                    )
                )
                if existing_rec is None:
                    self._db.add(
                        YouTubePublishingRecordModel(
                            record_id=f"ytpub_{uuid.uuid4().hex[:12]}",
                            project_id=job.project_id,
                            upload_job_id=job.upload_job_id,
                            render_asset_id=job.render_asset_id,
                            thumbnail_id=job.thumbnail_id,
                            channel_id=conn.channel_id,
                            channel_title=conn.channel_title,
                            youtube_video_id=result.youtube_video_id,
                            youtube_video_url=result.youtube_video_url or f"https://www.youtube.com/watch?v={result.youtube_video_id}",
                            title=job.title_snapshot,
                            privacy_status=job.privacy_status,
                            category_id=str(snap.get("category_id") or "27"),
                            thumbnail_uploaded=result.thumbnail_uploaded,
                            playlist_id=job.playlist_id,
                            status="partial_failure" if result.error_message else "published",
                            published_at=now,
                        )
                    )
                else:
                    existing_rec.thumbnail_uploaded = result.thumbnail_uploaded
                    existing_rec.status = "partial_failure" if result.error_message else "published"

                export_stage = self._get_stage(job.project_id, "Export")
                if export_stage is not None:
                    export_stage.stage_status = StageStatus.COMPLETED.value
                    export_stage.progress = 100
                self._recalculate_project_progress(project)
                project.updated_at = now
                if project.auto_checkpoint_recovery:
                    self._checkpoints.create_checkpoint(
                        project,
                        checkpoint_name=f"YouTube Upload · {result.youtube_video_id}",
                        stage_name="Export",
                        progress_override=int(project.progress),
                        automatic=True,
                    )
            else:
                job.status = "cancelled" if result.error_code == "YOUTUBE_UPLOAD_CANCELLED" else "failed"
                job.error_code = result.error_code
                job.error_message = result.error_message
                job.completed_at = now

            job.updated_at = now
            self._db.commit()
        except Exception as exc:
            row = self._db.get(YouTubeUploadJobModel, upload_job_id)
            if row is not None:
                row.status = "failed"
                row.error_code = getattr(exc, "code", "YOUTUBE_UPLOAD_ERROR")
                row.error_message = str(exc)
                row.completed_at = _utcnow()
                row.updated_at = _utcnow()
                self._db.commit()
        finally:
            with _ACTIVE_UPLOAD_LOCK:
                _UPLOAD_CANCEL_EVENTS.pop(upload_job_id, None)
                _UPLOAD_THREADS.pop(upload_job_id, None)

    def get_upload_job(self, upload_job_id: str) -> YouTubeUploadJobResponse:
        job = self._db.get(YouTubeUploadJobModel, upload_job_id)
        if job is None:
            raise AppException(
                message=f"YouTube upload job '{upload_job_id}' not found.",
                code="YOUTUBE_UPLOAD_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return self._serialize_upload_job(job)

    def retry_upload_job(
        self, upload_job_id: str, *, execute_sync: bool = False
    ) -> YouTubeUploadJobResponse:
        job = self._db.get(YouTubeUploadJobModel, upload_job_id)
        if job is None:
            raise AppException(
                message=f"YouTube upload job '{upload_job_id}' not found.",
                code="YOUTUBE_UPLOAD_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        if not job.confirmed_by_user:
            raise AppException(
                message="Upload job was never confirmed by user; confirm before retrying.",
                code="YOUTUBE_CONFIRMATION_REQUIRED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        if job.status in {"uploading", "processing_thumbnail"}:
            raise AppException(
                message="Upload job is currently active.",
                code="YOUTUBE_UPLOAD_ALREADY_ACTIVE",
                status_code=http_status.HTTP_409_CONFLICT,
            )
        job.retry_count = int(job.retry_count) + 1
        job.status = "queued"
        job.error_code = None
        job.error_message = None
        job.completed_at = None
        self._db.commit()

        if execute_sync:
            self._execute_upload_job(job.upload_job_id)
            self._db.refresh(job)
            return self._serialize_upload_job(job)

        t = threading.Thread(
            target=self._run_upload_job_background,
            args=(job.upload_job_id, self._settings.database_url),
            daemon=True,
        )
        with _ACTIVE_UPLOAD_LOCK:
            _UPLOAD_THREADS[job.upload_job_id] = t
        t.start()
        return self._serialize_upload_job(job)

    def retry_thumbnail_upload(self, upload_job_id: str) -> YouTubeUploadJobResponse:
        job = self._db.get(YouTubeUploadJobModel, upload_job_id)
        if job is None:
            raise AppException(
                message=f"YouTube upload job '{upload_job_id}' not found.",
                code="YOUTUBE_UPLOAD_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        if not job.youtube_video_id:
            raise AppException(
                message="Cannot retry thumbnail upload before a YouTube video ID exists.",
                code="YOUTUBE_VIDEO_ID_MISSING",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        if not job.thumbnail_id:
            raise AppException(
                message="No thumbnail is attached to this upload job.",
                code="THUMBNAIL_NOT_SELECTED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        td = self._db.get(ThumbnailDesignModel, job.thumbnail_id)
        if td is None or not td.exported_thumbnail_asset_id:
            raise AppException(
                message="Exported thumbnail asset is missing.",
                code="THUMBNAIL_EXPORT_MISSING",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        ta = self._db.get(ThumbnailAssetModel, td.exported_thumbnail_asset_id)
        if ta is None:
            raise AppException(
                message="Thumbnail asset metadata missing.",
                code="THUMBNAIL_EXPORT_MISSING",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        thumb_path = self._resolve_asset_disk_path(job.project_id, ta.asset_id)
        conn = self._resolve_connected_account(job.connection_id)
        access_token = self._get_valid_access_token(conn)

        try:
            self._publisher.uploader.upload_thumbnail_only(
                access_token,
                video_id=job.youtube_video_id,
                thumbnail_path=thumb_path,
                api_max_bytes=self._settings.youtube_thumbnail_api_max_bytes,
            )
        except (YouTubeApiError, YouTubeError) as exc:
            job.error_code = exc.code
            job.error_message = str(exc)
            job.updated_at = _utcnow()
            self._db.commit()
            raise AppException(
                message=str(exc),
                code=exc.code,
                status_code=getattr(exc, "status_code", 502) if 400 <= getattr(exc, "status_code", 502) < 600 else 502,
            ) from exc

        now = _utcnow()
        job.thumbnail_uploaded = True
        job.status = "completed"
        job.error_code = None
        job.error_message = None
        job.completed_at = now
        job.updated_at = now

        rec = self._db.scalar(
            select(YouTubePublishingRecordModel).where(
                YouTubePublishingRecordModel.upload_job_id == job.upload_job_id
            )
        )
        if rec is not None:
            rec.thumbnail_uploaded = True
            rec.status = "published"
        self._db.commit()
        return self._serialize_upload_job(job)

    def get_publish_history(
        self, project_id: str
    ) -> tuple[list[YouTubePublishingRecordResponse], list[YouTubeUploadJobResponse]]:
        self._require_project(project_id)
        records = list(
            self._db.scalars(
                select(YouTubePublishingRecordModel)
                .where(YouTubePublishingRecordModel.project_id == project_id)
                .order_by(YouTubePublishingRecordModel.published_at.desc())
            ).all()
        )
        jobs = list(
            self._db.scalars(
                select(YouTubeUploadJobModel)
                .where(YouTubeUploadJobModel.project_id == project_id)
                .order_by(YouTubeUploadJobModel.created_at.desc())
            ).all()
        )
        return (
            [
                YouTubePublishingRecordResponse(
                    record_id=r.record_id,
                    project_id=r.project_id,
                    upload_job_id=r.upload_job_id,
                    render_asset_id=r.render_asset_id,
                    thumbnail_id=r.thumbnail_id,
                    channel_id=r.channel_id,
                    channel_title=r.channel_title,
                    youtube_video_id=r.youtube_video_id,
                    youtube_video_url=r.youtube_video_url,
                    title=r.title,
                    privacy_status=r.privacy_status,
                    category_id=r.category_id,
                    thumbnail_uploaded=bool(r.thumbnail_uploaded),
                    playlist_id=r.playlist_id,
                    status=r.status,
                    published_at=r.published_at,
                )
                for r in records
            ],
            [self._serialize_upload_job(j) for j in jobs],
        )
