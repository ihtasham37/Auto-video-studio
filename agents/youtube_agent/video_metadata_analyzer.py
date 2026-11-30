"""Deterministic & LLM-grounded YouTube title, description, tags, categories, and chapters generators."""

from __future__ import annotations

import re
from typing import Any

from agents.youtube_agent.schemas import (
    YOUTUBE_CATEGORIES,
    YOUTUBE_TAGS_TOTAL_MAX_CHARS,
    YOUTUBE_TITLE_MAX_CHARS,
    ChapterMarker,
    YouTubeMetadataDraft,
)


def format_chapter_timestamp(seconds: int) -> str:
    secs = max(0, int(seconds))
    mins, rem = divmod(secs, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs:d}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


def select_youtube_category(*, video_type: str = "", topic: str = "", description: str = "") -> tuple[str, str]:
    blob = f"{video_type} {topic} {description}".lower()
    if any(k in blob for k in ("ai", "algorithm", "software", "chip", "robot", "quantum", "engineering", "technology", "rocket", "space")):
        return "28", YOUTUBE_CATEGORIES["28"]
    if any(k in blob for k in ("news", "policy", "geopolitics", "economy", "crisis", "current")):
        return "25", YOUTUBE_CATEGORIES["25"]
    if any(k in blob for k in ("game", "gaming", "esports")):
        return "20", YOUTUBE_CATEGORIES["20"]
    if any(k in blob for k in ("explain", "history", "science", "ocean", "climate", "biology", "documentary", "study")):
        return "27", YOUTUBE_CATEGORIES["27"]
    return "27", YOUTUBE_CATEGORIES["27"]


def generate_chapter_markers(
    *,
    sections: list[dict[str, Any]],
    handoff_chapters: list[dict[str, Any]] | None = None,
    duration_seconds: float = 0.0,
) -> tuple[list[ChapterMarker], bool]:
    """Generate chapters anchored to actual Phase 9 timeline markers or clearly labelled script estimates."""
    markers: list[ChapterMarker] = []
    if handoff_chapters:
        for idx, item in enumerate(handoff_chapters):
            raw_sec = item.get("start_ms")
            sec = int(raw_sec) // 1000 if raw_sec is not None else int(item.get("timestamp_seconds") or 0)
            if idx == 0:
                sec = 0
            elif sec <= markers[-1].timestamp_seconds:
                sec = markers[-1].timestamp_seconds + 10
            if duration_seconds > 1 and sec >= int(duration_seconds):
                break
            markers.append(
                ChapterMarker(
                    timestamp_seconds=sec,
                    timestamp_label=format_chapter_timestamp(sec),
                    title=str(item.get("title") or f"Section {idx + 1}")[:80],
                    timing_source="rendered_timeline",
                )
            )
        if markers:
            return markers, False

    # Fallback: estimate timing from script word counts or evenly spaced section shares
    total_dur = max(30, int(round(duration_seconds))) if duration_seconds > 0 else max(60, len(sections) * 45)
    if not sections:
        return [
            ChapterMarker(0, "00:00", "Introduction", timing_source="script_estimated"),
        ], True

    weights = [max(20, len(str(s.get("narration_text") or s.get("text") or "").split())) for s in sections]
    weight_sum = max(1, sum(weights))
    cursor = 0
    for idx, sec_data in enumerate(sections):
        if idx > 0 and cursor >= total_dur - 5:
            break
        start_s = 0 if idx == 0 else max(markers[-1].timestamp_seconds + 10, cursor)
        if start_s >= total_dur:
            break
        markers.append(
            ChapterMarker(
                timestamp_seconds=start_s,
                timestamp_label=format_chapter_timestamp(start_s),
                title=str(sec_data.get("section_title") or sec_data.get("title") or f"Part {idx + 1}")[:80],
                timing_source="script_estimated",
            )
        )
        slice_sec = max(10, int(round((weights[idx] / weight_sum) * total_dur)))
        cursor = start_s + slice_sec

    return markers, True


def generate_title_suggestions(
    *,
    project_name: str,
    script_title: str | None = None,
    video_type: str = "Documentary",
) -> list[str]:
    base = (script_title or project_name or "Untitled Documentary").strip()
    candidates = [
        base[:YOUTUBE_TITLE_MAX_CHARS],
        f"{base}: The Full Story"[:YOUTUBE_TITLE_MAX_CHARS],
        f"How {base} Works"[:YOUTUBE_TITLE_MAX_CHARS] if not base.lower().startswith("how ") else f"Inside {base}"[:YOUTUBE_TITLE_MAX_CHARS],
        f"{base} | {video_type}"[:YOUTUBE_TITLE_MAX_CHARS],
        f"Inside {base}"[:YOUTUBE_TITLE_MAX_CHARS],
    ]
    deduped: list[str] = []
    for c in candidates:
        clean = re.sub(r"[<>]+", "", c).strip()
        if clean and clean not in deduped:
            deduped.append(clean)
    return deduped[:5]


def generate_tags_and_hashtags(
    *,
    title: str,
    project_name: str,
    video_type: str,
    style: str,
    sections: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    raw_terms: list[str] = []
    for source in (title, project_name, video_type, style):
        raw_terms.extend(re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{2,}", source or ""))
    for sec in sections[:6]:
        raw_terms.extend(re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{3,}", str(sec.get("section_title") or "")))

    stop = {"with", "from", "that", "this", "into", "about", "your", "full", "story", "part", "inside", "section"}
    tags: list[str] = []
    if project_name.strip():
        tags.append(project_name.strip()[:40])
    if video_type.strip() and video_type.strip().lower() not in {t.lower() for t in tags}:
        tags.append(video_type.strip()[:40])

    total_len = sum(len(t) for t in tags)
    for term in raw_terms:
        low = term.lower()
        if low in stop or any(t.lower() == low for t in tags):
            continue
        added = len(term) + 3
        if total_len + added > YOUTUBE_TAGS_TOTAL_MAX_CHARS - 20:
            break
        tags.append(term)
        total_len += added
        if len(tags) >= 15:
            break

    hashtags: list[str] = []
    for t in tags[:4]:
        slug = re.sub(r"[^A-Za-z0-9]+", "", t.title())
        if slug:
            tag_h = f"#{slug}"
            if tag_h not in hashtags:
                hashtags.append(tag_h)
    return tags, hashtags


def build_youtube_description(
    *,
    summary: str,
    chapters: list[ChapterMarker],
    hashtags: list[str],
    call_to_action: str,
    timing_estimated: bool,
) -> str:
    blocks: list[str] = []
    clean_summary = re.sub(r"[<>]+", "", (summary or "").strip())
    if clean_summary:
        blocks.append(clean_summary[:2400])

    if chapters:
        chapter_lines = ["Chapters:" if not timing_estimated else "Chapters (Estimated Timings):"]
        for ch in chapters:
            chapter_lines.append(f"{ch.timestamp_label} {ch.title}")
        blocks.append("\n".join(chapter_lines))

    if call_to_action.strip():
        blocks.append(re.sub(r"[<>]+", "", call_to_action.strip()))

    if hashtags:
        blocks.append(" ".join(hashtags[:5]))

    return "\n\n".join(blocks)[:5000]


def generate_grounded_metadata_draft(
    *,
    project_name: str,
    project_description: str,
    video_type: str = "Documentary",
    video_style: str = "",
    script_title: str | None = None,
    script_intro: str = "",
    sections: list[dict[str, Any]] | None = None,
    handoff_chapters: list[dict[str, Any]] | None = None,
    duration_seconds: float = 0.0,
    suggested_thumbnail_id: str | None = None,
    custom_instructions: str = "",
) -> YouTubeMetadataDraft:
    """Synthesize editable metadata grounded strictly in actual project data (no fabricated stats/links)."""
    sec_list = list(sections or [])
    titles = generate_title_suggestions(
        project_name=project_name,
        script_title=script_title,
        video_type=video_type,
    )
    primary_title = titles[0] if titles else project_name[:YOUTUBE_TITLE_MAX_CHARS]
    cat_id, cat_name = select_youtube_category(
        video_type=video_type,
        topic=primary_title,
        description=project_description,
    )
    chapters, timing_estimated = generate_chapter_markers(
        sections=sec_list,
        handoff_chapters=handoff_chapters,
        duration_seconds=duration_seconds,
    )
    tags, hashtags = generate_tags_and_hashtags(
        title=primary_title,
        project_name=project_name,
        video_type=video_type,
        style=video_style,
        sections=sec_list,
    )
    cta = (
        custom_instructions.strip()
        if custom_instructions.strip()
        else "Subscribe for upcoming deep-dive documentaries and share your questions in the comments."
    )
    summary = (script_intro or project_description or project_name).strip()
    description = build_youtube_description(
        summary=summary,
        chapters=chapters,
        hashtags=hashtags,
        call_to_action=cta,
        timing_estimated=timing_estimated,
    )
    pinned_comment = f"Which part of '{primary_title}' stood out most to you? Let us know below."
    checklist = [
        {"id": "title", "label": "Title <= 100 chars", "passed": 0 < len(primary_title) <= YOUTUBE_TITLE_MAX_CHARS},
        {"id": "thumbnail", "label": "Approved custom thumbnail selected", "passed": bool(suggested_thumbnail_id)},
        {"id": "chapters", "label": "Starts at 00:00 with >= 3 chapters", "passed": len(chapters) >= 3 and chapters[0].timestamp_seconds == 0},
        {"id": "privacy", "label": "Safe initial privacy selected (Private default)", "passed": True},
    ]
    disclosure = (
        "Metadata generated from actual project script, scene plan, and Phase 9 render handoff. "
        + (
            "Chapter timestamps are estimated from script section length because rendered clip chapter markers were not present."
            if timing_estimated
            else "Chapter timestamps match Phase 9 rendered timeline timing."
        )
    )

    return YouTubeMetadataDraft(
        title=primary_title,
        title_suggestions=titles,
        description=description,
        tags=tags,
        hashtags=hashtags,
        category_id=cat_id,
        category_name=cat_name,
        chapters=chapters,
        pinned_comment=pinned_comment,
        call_to_action=cta,
        suggested_thumbnail_id=suggested_thumbnail_id,
        checklist=checklist,
        timing_estimated=timing_estimated,
        disclosure=disclosure,
    )
