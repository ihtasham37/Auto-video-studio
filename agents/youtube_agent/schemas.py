"""Typed domain schemas, constants, and exceptions for the Phase 10 YouTube Agent."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


YOUTUBE_TITLE_MAX_CHARS = 100
YOUTUBE_DESCRIPTION_MAX_CHARS = 5000
YOUTUBE_TAGS_TOTAL_MAX_CHARS = 500
YOUTUBE_MAX_RECOMMENDED_HASHTAGS = 15

YOUTUBE_REQUIRED_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)

YOUTUBE_CATEGORIES: dict[str, str] = {
    "27": "Education",
    "28": "Science & Technology",
    "22": "People & Blogs",
    "24": "Entertainment",
    "25": "News & Politics",
    "20": "Gaming",
    "1": "Film & Animation",
    "26": "Howto & Style",
    "19": "Travel & Events",
    "29": "Nonprofits & Activism",
}


class YouTubePrivacyStatus(str, Enum):
    PRIVATE = "private"
    UNLISTED = "unlisted"
    PUBLIC = "public"


class YouTubeError(RuntimeError):
    """Base domain error for YouTube Content & Publishing operations."""

    def __init__(self, message: str, *, code: str = "YOUTUBE_ERROR") -> None:
        super().__init__(message)
        self.code = code


class OAuthNotConfiguredError(YouTubeError):
    def __init__(
        self,
        message: str = (
            "YouTube OAuth 2.0 is not configured. Set YOUTUBE_CLIENT_ID and "
            "YOUTUBE_CLIENT_SECRET in backend environment variables to enable channel connection."
        ),
    ) -> None:
        super().__init__(message, code="YOUTUBE_OAUTH_NOT_CONFIGURED")


class YouTubeApiError(YouTubeError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "YOUTUBE_API_ERROR",
        status_code: int = 502,
        retryable: bool = False,
        quota_exceeded: bool = False,
    ) -> None:
        super().__init__(message, code=code)
        self.status_code = status_code
        self.retryable = retryable
        self.quota_exceeded = quota_exceeded


class YouTubeMetadataValidationError(YouTubeError):
    def __init__(self, message: str, *, code: str = "YOUTUBE_METADATA_INVALID") -> None:
        super().__init__(message, code=code)


@dataclass(slots=True)
class ChapterMarker:
    timestamp_seconds: int
    timestamp_label: str
    title: str
    timing_source: str = "rendered_timeline"  # "rendered_timeline" | "script_estimated"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ChapterMarker":
        secs = max(0, int(raw.get("timestamp_seconds", 0)))
        mins, rem = divmod(secs, 60)
        hrs, mins = divmod(mins, 60)
        default_lbl = f"{hrs:02d}:{mins:02d}:{rem:02d}" if hrs > 0 else f"{mins:02d}:{rem:02d}"
        return cls(
            timestamp_seconds=secs,
            timestamp_label=str(raw.get("timestamp_label") or default_lbl),
            title=str(raw.get("title") or "Chapter").strip(),
            timing_source=str(raw.get("timing_source") or "script_estimated"),
        )


@dataclass(slots=True)
class MetadataValidationResult:
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    title_length: int = 0
    description_length: int = 0
    tags_total_length: int = 0
    chapters_valid: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YouTubeMetadataDraft:
    title: str
    title_suggestions: list[str]
    description: str
    tags: list[str]
    hashtags: list[str]
    category_id: str
    category_name: str
    chapters: list[ChapterMarker]
    pinned_comment: str
    call_to_action: str
    suggested_thumbnail_id: str | None = None
    checklist: list[dict[str, Any]] = field(default_factory=list)
    timing_estimated: bool = False
    disclosure: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "title_suggestions": list(self.title_suggestions),
            "description": self.description,
            "tags": list(self.tags),
            "hashtags": list(self.hashtags),
            "category_id": self.category_id,
            "category_name": self.category_name,
            "chapters": [c.to_dict() for c in self.chapters],
            "pinned_comment": self.pinned_comment,
            "call_to_action": self.call_to_action,
            "suggested_thumbnail_id": self.suggested_thumbnail_id,
            "checklist": list(self.checklist),
            "timing_estimated": self.timing_estimated,
            "disclosure": self.disclosure,
        }


@dataclass(slots=True)
class YouTubeChannelInfo:
    channel_id: str
    channel_title: str
    custom_url: str | None = None
    thumbnail_url: str | None = None
    subscriber_count: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
