"""YouTube video metadata validation enforcing official API field limits without silent edits."""

from __future__ import annotations

from agents.youtube_agent.schemas import (
    YOUTUBE_CATEGORIES,
    YOUTUBE_DESCRIPTION_MAX_CHARS,
    YOUTUBE_MAX_RECOMMENDED_HASHTAGS,
    YOUTUBE_TAGS_TOTAL_MAX_CHARS,
    YOUTUBE_TITLE_MAX_CHARS,
    ChapterMarker,
    MetadataValidationResult,
    YouTubePrivacyStatus,
)


def compute_tags_total_length(tags: list[str]) -> int:
    total = 0
    for tag in tags:
        clean = tag.strip()
        if not clean:
            continue
        # YouTube quotes multi-word tags containing spaces when calculating total length
        total += len(clean) + (2 if " " in clean else 0)
    if len(tags) > 1:
        total += len(tags) - 1  # comma separators
    return total


def validate_youtube_metadata(
    *,
    title: str,
    description: str,
    tags: list[str],
    hashtags: list[str] | None = None,
    category_id: str = "27",
    chapters: list[ChapterMarker] | None = None,
    video_duration_seconds: float | None = None,
    privacy_status: str = YouTubePrivacyStatus.PRIVATE.value,
) -> MetadataValidationResult:
    """Validate YouTube fields and return explicit errors & warnings without modifying user input."""
    errors: list[str] = []
    warnings: list[str] = []

    raw_title = (title or "").strip()
    raw_desc = description or ""
    tag_list = [t.strip() for t in (tags or []) if t and t.strip()]
    hashtag_list = [h.strip() for h in (hashtags or []) if h and h.strip()]
    chapter_list = list(chapters or [])

    if not raw_title:
        errors.append("Video title must not be empty.")
    if len(raw_title) > YOUTUBE_TITLE_MAX_CHARS:
        errors.append(
            f"Video title length ({len(raw_title)}) exceeds YouTube's {YOUTUBE_TITLE_MAX_CHARS}-character limit."
        )
    if "<" in raw_title or ">" in raw_title:
        errors.append("YouTube video titles cannot contain '<' or '>' characters.")

    if len(raw_desc) > YOUTUBE_DESCRIPTION_MAX_CHARS:
        errors.append(
            f"Description length ({len(raw_desc)}) exceeds YouTube's {YOUTUBE_DESCRIPTION_MAX_CHARS}-character limit."
        )
    if "<" in raw_desc or ">" in raw_desc:
        errors.append("YouTube descriptions cannot contain '<' or '>' characters.")

    tags_len = compute_tags_total_length(tag_list)
    if tags_len > YOUTUBE_TAGS_TOTAL_MAX_CHARS:
        errors.append(
            f"Combined tags length ({tags_len} chars) exceeds YouTube's {YOUTUBE_TAGS_TOTAL_MAX_CHARS}-character ceiling."
        )
    if any("<" in t or ">" in t for t in tag_list):
        errors.append("YouTube tags cannot contain '<' or '>' characters.")

    if len(hashtag_list) > YOUTUBE_MAX_RECOMMENDED_HASHTAGS:
        warnings.append(
            f"{len(hashtag_list)} hashtags specified; YouTube ignores all hashtags on a video if more than 60 are used "
            "and highlights up to 3–15."
        )

    if category_id not in YOUTUBE_CATEGORIES:
        warnings.append(
            f"Category ID '{category_id}' is outside the standard curated documentary preset map; verify it is valid in YouTube."
        )

    if privacy_status not in {p.value for p in YouTubePrivacyStatus}:
        errors.append(
            f"Invalid privacy_status '{privacy_status}'. Must be one of: private, unlisted, public."
        )

    chapters_valid = True
    if chapter_list:
        if chapter_list[0].timestamp_seconds != 0:
            chapters_valid = False
            warnings.append(
                "YouTube Chapters require the first chapter timestamp to start at 00:00 (0 seconds)."
            )
        if len(chapter_list) < 3:
            warnings.append("YouTube requires at least 3 chapter timestamps for Video Chapters to activate.")
        prev_sec = -1
        for idx, ch in enumerate(chapter_list):
            if not ch.title.strip():
                chapters_valid = False
                errors.append(f"Chapter #{idx + 1} has an empty title.")
            if ch.timestamp_seconds < prev_sec or (idx > 0 and ch.timestamp_seconds <= prev_sec):
                chapters_valid = False
                errors.append(
                    f"Chapter timestamps must increase strictly monotonically (issue near '{ch.timestamp_label}')."
                )
            elif idx > 0 and (ch.timestamp_seconds - prev_sec) < 10:
                warnings.append(
                    f"Chapter '{ch.title}' starts within 10 seconds of the previous chapter; YouTube requires >= 10s per chapter."
                )
            if video_duration_seconds and video_duration_seconds > 0 and ch.timestamp_seconds >= video_duration_seconds:
                chapters_valid = False
                errors.append(
                    f"Chapter '{ch.title}' timestamp ({ch.timestamp_seconds}s) exceeds video duration ({video_duration_seconds:.1f}s)."
                )
            prev_sec = ch.timestamp_seconds

    return MetadataValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        title_length=len(raw_title),
        description_length=len(raw_desc),
        tags_total_length=tags_len,
        chapters_valid=chapters_valid,
    )
