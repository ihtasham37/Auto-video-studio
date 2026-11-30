"""Phase 10 YouTube Content & Publishing Agent package exports."""

from agents.youtube_agent.agent import YouTubeUploaderAgent
from agents.youtube_agent.category_selector import select_youtube_category
from agents.youtube_agent.chapter_generator import format_chapter_timestamp, generate_chapter_markers
from agents.youtube_agent.description_generator import build_youtube_description
from agents.youtube_agent.metadata_validator import compute_tags_total_length, validate_youtube_metadata
from agents.youtube_agent.oauth_service import OAuthTokenBundle, YouTubeOAuthService
from agents.youtube_agent.publishing_service import YouTubePublishingService
from agents.youtube_agent.schemas import (
    YOUTUBE_CATEGORIES,
    YOUTUBE_DESCRIPTION_MAX_CHARS,
    YOUTUBE_REQUIRED_SCOPES,
    YOUTUBE_TAGS_TOTAL_MAX_CHARS,
    YOUTUBE_TITLE_MAX_CHARS,
    ChapterMarker,
    MetadataValidationResult,
    OAuthNotConfiguredError,
    YouTubeApiError,
    YouTubeChannelInfo,
    YouTubeError,
    YouTubeMetadataDraft,
    YouTubeMetadataValidationError,
    YouTubePrivacyStatus,
)
from agents.youtube_agent.tag_generator import generate_tags_and_hashtags
from agents.youtube_agent.title_generator import generate_title_suggestions
from agents.youtube_agent.upload_manager import (
    PublishRequestSpec,
    UploadExecutionResult,
    YouTubeUploadManager,
    compute_confirmation_digest,
)
from agents.youtube_agent.video_metadata_analyzer import generate_grounded_metadata_draft
from agents.youtube_agent.youtube_client import YouTubeDataApiClient

__all__ = [
    "ChapterMarker",
    "MetadataValidationResult",
    "OAuthNotConfiguredError",
    "OAuthTokenBundle",
    "PublishRequestSpec",
    "UploadExecutionResult",
    "YOUTUBE_CATEGORIES",
    "YOUTUBE_DESCRIPTION_MAX_CHARS",
    "YOUTUBE_REQUIRED_SCOPES",
    "YOUTUBE_TAGS_TOTAL_MAX_CHARS",
    "YOUTUBE_TITLE_MAX_CHARS",
    "YouTubeApiError",
    "YouTubeChannelInfo",
    "YouTubeDataApiClient",
    "YouTubeError",
    "YouTubeMetadataDraft",
    "YouTubeMetadataValidationError",
    "YouTubeOAuthService",
    "YouTubePrivacyStatus",
    "YouTubePublishingService",
    "YouTubeUploadManager",
    "YouTubeUploaderAgent",
    "build_youtube_description",
    "compute_confirmation_digest",
    "compute_tags_total_length",
    "format_chapter_timestamp",
    "generate_chapter_markers",
    "generate_grounded_metadata_draft",
    "generate_tags_and_hashtags",
    "generate_title_suggestions",
    "select_youtube_category",
    "validate_youtube_metadata",
]
