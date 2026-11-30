"""High-level YouTube publishing workflow preserving video IDs on partial thumbnail/playlist failure."""

from __future__ import annotations

import threading
from typing import Callable

from agents.youtube_agent.schemas import YouTubeApiError, YouTubeError
from agents.youtube_agent.upload_manager import (
    PublishRequestSpec,
    UploadExecutionResult,
    YouTubeUploadManager,
)
from agents.youtube_agent.youtube_client import YouTubeDataApiClient


class YouTubePublishingService:
    """Executes confirmed YouTube uploads with recoverable thumbnail/playlist attachment."""

    def __init__(self, client: YouTubeDataApiClient | None = None) -> None:
        self.client = client or YouTubeDataApiClient()
        self.uploader = YouTubeUploadManager(self.client)

    def execute_publish(
        self,
        access_token: str,
        spec: PublishRequestSpec,
        *,
        confirmed_by_user: bool,
        existing_video_id: str | None = None,
        existing_upload_uri: str | None = None,
        progress_callback: Callable[[int, int, float], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> UploadExecutionResult:
        if not confirmed_by_user:
            raise YouTubeError(
                "Explicit user confirmation is required before publishing to YouTube.",
                code="YOUTUBE_CONFIRMATION_REQUIRED",
            )

        warnings = self.uploader.validate_publish_inputs(spec)
        video_id = existing_video_id
        upload_uri = existing_upload_uri

        if not video_id:
            try:
                video_id, upload_uri = self.uploader.upload_video_only(
                    access_token,
                    spec,
                    existing_upload_uri=existing_upload_uri,
                    progress_callback=progress_callback,
                    cancel_event=cancel_event,
                )
            except YouTubeApiError as exc:
                return UploadExecutionResult(
                    video_uploaded=False,
                    resumable_upload_uri=upload_uri,
                    warnings=warnings,
                    error_code=exc.code,
                    error_message=str(exc),
                )

        video_url = f"https://www.youtube.com/watch?v={video_id}"
        thumbnail_uploaded = False
        playlist_added = False
        step_errors: list[str] = []
        last_code: str | None = None

        if spec.thumbnail_path is not None:
            try:
                self.uploader.upload_thumbnail_only(
                    access_token,
                    video_id=video_id,
                    thumbnail_path=spec.thumbnail_path,
                    api_max_bytes=spec.thumbnail_api_max_bytes,
                )
                thumbnail_uploaded = True
            except (YouTubeApiError, YouTubeError) as exc:
                last_code = exc.code
                step_errors.append(f"Thumbnail upload failed (video saved as {video_id}): {exc}")

        if spec.playlist_id:
            try:
                self.client.add_video_to_playlist(
                    access_token,
                    playlist_id=spec.playlist_id,
                    video_id=video_id,
                )
                playlist_added = True
            except YouTubeApiError as exc:
                last_code = last_code or exc.code
                warnings.append(f"Video {video_id} uploaded, but playlist assignment failed: {exc}")

        return UploadExecutionResult(
            video_uploaded=True,
            youtube_video_id=video_id,
            youtube_video_url=video_url,
            resumable_upload_uri=upload_uri,
            thumbnail_uploaded=thumbnail_uploaded,
            playlist_added=playlist_added,
            warnings=warnings,
            error_code=last_code,
            error_message="; ".join(step_errors) if step_errors else None,
        )
