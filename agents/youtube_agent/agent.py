"""Phase 10 YouTube Content & Publishing Agent registered with DocuStudio_AI AgentRegistry."""

from __future__ import annotations

from typing import Any

from agents.base import AgentMetadata, BaseAgent
from agents.youtube_agent.metadata_validator import validate_youtube_metadata
from agents.youtube_agent.publishing_service import YouTubePublishingService
from agents.youtube_agent.schemas import YOUTUBE_CATEGORIES, YouTubeMetadataDraft
from agents.youtube_agent.video_metadata_analyzer import generate_grounded_metadata_draft


class YouTubeUploaderAgent(BaseAgent):
    """Generates YouTube metadata, manages OAuth 2.0, and executes confirmed YouTube uploads."""

    implemented = True

    metadata = AgentMetadata(
        agent_id="youtube_uploader_agent",
        name="YouTube Content & Publishing Agent",
        stage_order=6,
        description=(
            "Generates video-grounded YouTube titles, descriptions, tags, categories, and "
            "timestamps; validates metadata; and publishes videos & thumbnails via YouTube Data API v3."
        ),
        requires_gpu=False,
        planned_phase="Phase 10",
        capabilities=(
            "youtube_metadata_generation",
            "youtube_chapter_timestamps",
            "youtube_metadata_validation",
            "youtube_oauth2",
            "youtube_resumable_upload",
            "youtube_thumbnail_upload",
        ),
    )

    def __init__(self) -> None:
        super().__init__()
        self.publishing_service = YouTubePublishingService()

    def describe(self) -> AgentMetadata:
        return self.metadata

    def health_check(self) -> dict[str, Any]:
        return {
            **super().health_check(),
            "categories_supported": len(YOUTUBE_CATEGORIES),
            "default_privacy": "private",
        }

    def generate_metadata(self, **kwargs: Any) -> YouTubeMetadataDraft:
        return generate_grounded_metadata_draft(**kwargs)

    def validate_metadata(self, **kwargs: Any):
        return validate_youtube_metadata(**kwargs)
