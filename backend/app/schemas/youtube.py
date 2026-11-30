"""Pydantic request/response schemas for Phase 10 YouTube Content & Publishing APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ChapterMarkerSchema(BaseModel):
    timestamp_seconds: int = Field(ge=0)
    timestamp_label: str = Field(min_length=3, max_length=16)
    title: str = Field(min_length=1, max_length=120)
    timing_source: str = Field(default="script_estimated")


class MetadataValidationResponse(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    title_length: int = 0
    description_length: int = 0
    tags_total_length: int = 0
    chapters_valid: bool = True


class YouTubeMetadataGenerateRequest(BaseModel):
    render_asset_id: str | None = None
    custom_instructions: str = Field(default="", max_length=1000)
    privacy_status: str = Field(default="private", pattern="^(private|unlisted|public)$")


class YouTubeMetadataUpdateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    title_suggestions: list[str] | None = None
    description: str = Field(default="", max_length=6000)
    tags: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    category_id: str = Field(default="27", max_length=16)
    chapters: list[ChapterMarkerSchema] = Field(default_factory=list)
    pinned_comment: str = Field(default="", max_length=1500)
    call_to_action: str = Field(default="", max_length=500)
    default_language: str = Field(default="en", max_length=16)
    privacy_status: str = Field(default="private", pattern="^(private|unlisted|public)$")
    made_for_kids: bool = False
    selected_thumbnail_id: str | None = None
    selected_playlist_id: str | None = None
    change_note: str = Field(default="Edited YouTube metadata", max_length=255)


class YouTubeMetadataVersionResponse(BaseModel):
    version_id: str
    version_number: int
    change_note: str
    created_at: datetime


class YouTubeMetadataResponse(BaseModel):
    metadata_id: str
    project_id: str
    title: str
    title_suggestions: list[str]
    description: str
    tags: list[str]
    hashtags: list[str]
    category_id: str
    category_name: str
    chapters: list[ChapterMarkerSchema]
    pinned_comment: str
    call_to_action: str
    default_language: str
    privacy_status: str
    made_for_kids: bool
    selected_thumbnail_id: str | None = None
    selected_playlist_id: str | None = None
    timing_estimated: bool = False
    disclosure: str = ""
    current_version: int = 1
    validation: MetadataValidationResponse
    checklist: list[dict[str, Any]] = Field(default_factory=list)
    versions: list[YouTubeMetadataVersionResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class YouTubeAccountConnectionResponse(BaseModel):
    connection_id: str
    channel_id: str
    channel_title: str
    custom_url: str | None = None
    thumbnail_url: str | None = None
    subscriber_count: int | None = None
    scopes: list[str]
    status: str
    has_refresh_token: bool
    token_expires_at: datetime | None = None
    last_error: str | None = None
    connected_at: datetime
    updated_at: datetime


class YouTubeOAuthStatusResponse(BaseModel):
    configured: bool
    connected: bool
    status: str  # "setup_required" | "disconnected" | "connected" | "expired"
    setup_instructions: str | None = None
    redirect_uri: str | None = None
    required_scopes: list[str] = Field(default_factory=list)
    accounts: list[YouTubeAccountConnectionResponse] = Field(default_factory=list)


class YouTubeOAuthStartRequest(BaseModel):
    project_id: str | None = None
    redirect_after: str | None = Field(default=None, max_length=512)


class YouTubeOAuthStartResponse(BaseModel):
    authorization_url: str
    state: str
    expires_at: datetime


class YouTubePlaylistItemResponse(BaseModel):
    playlist_id: str
    title: str
    privacy_status: str


class YouTubePublishPrepareRequest(BaseModel):
    render_asset_id: str | None = None
    thumbnail_id: str | None = None
    connection_id: str | None = None
    playlist_id: str | None = None
    privacy_status: str = Field(default="private", pattern="^(private|unlisted|public)$")
    publish_at: str | None = Field(default=None, max_length=64)
    made_for_kids: bool = False


class YouTubePublishPrepareResponse(BaseModel):
    upload_job_id: str
    confirmation_digest: str
    project_id: str
    render_asset_id: str
    video_filename: str
    video_file_size_bytes: int
    thumbnail_id: str | None = None
    thumbnail_title: str | None = None
    thumbnail_download_url: str | None = None
    channel_id: str
    channel_title: str
    playlist_id: str | None = None
    privacy_status: str
    publish_at: str | None = None
    title: str
    description_preview: str
    tags_count: int
    category_id: str
    category_name: str
    chapters_count: int
    validation: MetadataValidationResponse
    warnings: list[str] = Field(default_factory=list)
    confirmation_prompt: str


class YouTubePublishConfirmRequest(BaseModel):
    upload_job_id: str
    confirmation_digest: str
    confirmed_by_user: bool = False
    execute_sync: bool = False


class YouTubeUploadJobResponse(BaseModel):
    upload_job_id: str
    project_id: str
    render_asset_id: str
    thumbnail_id: str | None = None
    connection_id: str | None = None
    channel_id: str | None = None
    playlist_id: str | None = None
    privacy_status: str
    publish_at: str | None = None
    title_snapshot: str
    confirmed_by_user: bool
    status: str
    progress_percent: float
    uploaded_bytes: int
    total_bytes: int
    youtube_video_id: str | None = None
    youtube_video_url: str | None = None
    thumbnail_uploaded: bool = False
    playlist_added: bool = False
    retry_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    attempt_history: list[dict[str, Any]] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class YouTubePublishingRecordResponse(BaseModel):
    record_id: str
    project_id: str
    upload_job_id: str
    render_asset_id: str
    thumbnail_id: str | None = None
    channel_id: str
    channel_title: str
    youtube_video_id: str
    youtube_video_url: str
    title: str
    privacy_status: str
    category_id: str
    thumbnail_uploaded: bool
    playlist_id: str | None = None
    status: str
    published_at: datetime
