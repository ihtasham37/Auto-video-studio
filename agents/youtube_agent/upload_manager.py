"""Resumable upload execution and explicit confirmation validation."""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from agents.thumbnail_agent.validators import validate_thumbnail_file
from agents.youtube_agent.metadata_validator import validate_youtube_metadata
from agents.youtube_agent.schemas import (
    YouTubeError,
    YouTubeMetadataValidationError,
    YouTubePrivacyStatus,
)
from agents.youtube_agent.youtube_client import YouTubeDataApiClient


def compute_confirmation_digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


@dataclass(slots=True)
class PublishRequestSpec:
    project_id: str
    video_path: Path
    title: str
    description: str
    tags: list[str]
    category_id: str
    privacy_status: str = YouTubePrivacyStatus.PRIVATE.value
    default_language: str = "en"
    made_for_kids: bool = False
    publish_at: str | None = None
    thumbnail_path: Path | None = None
    playlist_id: str | None = None
    chunk_size_bytes: int = 8 * 1024 * 1024
    thumbnail_api_max_bytes: int = 50 * 1024 * 1024


@dataclass(slots=True)
class UploadExecutionResult:
    video_uploaded: bool
    youtube_video_id: str | None = None
    youtube_video_url: str | None = None
    resumable_upload_uri: str | None = None
    thumbnail_uploaded: bool = False
    playlist_added: bool = False
    warnings: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None


class YouTubeUploadManager:
    """Executes verified resumable video uploads with explicit user confirmation guards."""

    def __init__(self, client: YouTubeDataApiClient | None = None) -> None:
        self.client = client or YouTubeDataApiClient()

    def validate_publish_inputs(self, spec: PublishRequestSpec) -> list[str]:
        if not spec.video_path.exists() or spec.video_path.stat().st_size <= 0:
            raise YouTubeError(
                f"Video file '{spec.video_path.name}' is missing or empty.",
                code="YOUTUBE_VIDEO_MISSING",
            )
        val = validate_youtube_metadata(
            title=spec.title,
            description=spec.description,
            tags=spec.tags,
            category_id=spec.category_id,
            privacy_status=spec.privacy_status,
        )
        if not val.valid:
            raise YouTubeMetadataValidationError("; ".join(val.errors))
        warnings = list(val.warnings)

        if spec.thumbnail_path is not None:
            thumb_val = validate_thumbnail_file(
                spec.thumbnail_path,
                api_max_bytes=spec.thumbnail_api_max_bytes,
            )
            if not thumb_val.valid:
                raise YouTubeError(
                    "Selected thumbnail failed YouTube validation: " + "; ".join(thumb_val.errors),
                    code="YOUTUBE_THUMBNAIL_INVALID",
                )
            warnings.extend(thumb_val.warnings)
        return warnings

    def upload_video_only(
        self,
        access_token: str,
        spec: PublishRequestSpec,
        *,
        existing_upload_uri: str | None = None,
        progress_callback: Callable[[int, int, float], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[str, str]:
        upload_uri = existing_upload_uri or self.client.initiate_resumable_upload(
            access_token,
            video_size_bytes=spec.video_path.stat().st_size,
            mime_type="video/mp4",
            title=spec.title,
            description=spec.description,
            tags=spec.tags,
            category_id=spec.category_id,
            privacy_status=spec.privacy_status,
            default_language=spec.default_language,
            made_for_kids=spec.made_for_kids,
            publish_at=spec.publish_at,
        )
        response_json = self.client.upload_video_chunks(
            upload_uri=upload_uri,
            video_path=spec.video_path,
            mime_type="video/mp4",
            chunk_size_bytes=spec.chunk_size_bytes,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        video_id = str(response_json.get("id") or "").strip()
        if not video_id:
            raise YouTubeError(
                "YouTube upload response did not include a video ID.",
                code="YOUTUBE_VIDEO_ID_MISSING",
            )
        return video_id, upload_uri

    def upload_thumbnail_only(
        self,
        access_token: str,
        *,
        video_id: str,
        thumbnail_path: Path,
        api_max_bytes: int = 50 * 1024 * 1024,
    ) -> None:
        thumb_val = validate_thumbnail_file(thumbnail_path, api_max_bytes=api_max_bytes)
        if not thumb_val.valid:
            raise YouTubeError(
                "Thumbnail failed validation: " + "; ".join(thumb_val.errors),
                code="YOUTUBE_THUMBNAIL_INVALID",
            )
        mime_type = "image/jpeg" if thumb_val.image_format in {"jpeg", "jpg"} else "image/png"
        self.client.set_video_thumbnail(
            access_token,
            video_id=video_id,
            thumbnail_path=thumbnail_path,
            mime_type=mime_type,
        )
