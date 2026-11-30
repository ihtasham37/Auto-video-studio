"""Prompt construction and multi-concept variation planning for YouTube thumbnails."""

from __future__ import annotations

import uuid
from typing import Any

from agents.thumbnail_agent.schemas import ThumbnailConcept, ThumbnailStyle, VideoAnalysisReport
from agents.thumbnail_agent.template_manager import get_style_preset


def _extract_short_hook(text: str, *, max_words: int = 4) -> str:
    words = [w.strip(".,:;!?\"'()[]{}") for w in (text or "").split()]
    clean = [w for w in words if w]
    if not clean:
        return "INSIDE THE STORY"
    return " ".join(clean[:max_words]).upper()


def build_thumbnail_prompt(
    *,
    topic_or_title: str,
    visual_focus: str,
    style: str,
    custom_instructions: str = "",
) -> tuple[str, str]:
    """Construct clean image-generation prompt and negative prompt without baking uneditable text."""
    preset = get_style_preset(style)
    parts = [
        f"YouTube thumbnail focal composition depicting {visual_focus or topic_or_title}",
        preset.prompt_suffix,
    ]
    if custom_instructions.strip():
        parts.append(custom_instructions.strip())
    prompt = ", ".join(p for p in parts if p)
    negative = (
        "text, watermark, letters, typography, logo overlay, blurry, low resolution, distorted faces, cluttered borders"
    )
    return prompt, negative


def plan_thumbnail_concepts(
    *,
    project_name: str,
    script_title: str | None = None,
    script_summary: str = "",
    scenes: list[dict[str, Any]] | None = None,
    video_analysis: VideoAnalysisReport | None = None,
    requested_style: str = ThumbnailStyle.PROFESSIONAL_DOCUMENTARY.value,
    variant_count: int = 3,
    custom_prompt: str = "",
    brand_accent_color: str | None = None,
) -> list[ThumbnailConcept]:
    """Plan 1..5 distinct thumbnail concepts grounded in real project script/scene/video context."""
    count = max(1, min(5, int(variant_count)))
    base_title = (script_title or project_name or "Documentary Feature").strip()
    hook_primary = _extract_short_hook(base_title, max_words=4)

    styles_rotation = [
        requested_style,
        ThumbnailStyle.CINEMATIC.value,
        ThumbnailStyle.TECHNOLOGY_AI.value,
        ThumbnailStyle.EDUCATIONAL.value,
        ThumbnailStyle.MINIMALIST.value,
    ]
    # Keep requested_style first, then diverse secondary styles without duplicates
    ordered_styles: list[str] = []
    for st in styles_rotation:
        if st not in ordered_styles:
            ordered_styles.append(st)

    scene_list = list(scenes or [])
    moments = video_analysis.suggested_moments if video_analysis else []

    concepts: list[ThumbnailConcept] = []
    for idx in range(count):
        style_id = ordered_styles[idx % len(ordered_styles)]
        preset = get_style_preset(style_id)
        scene_item = scene_list[idx % len(scene_list)] if scene_list else None
        moment_item = moments[idx % len(moments)] if moments else None

        if scene_item:
            visual_focus = str(
                scene_item.get("visual_description")
                or scene_item.get("scene_title")
                or base_title
            ).strip()
            headline = _extract_short_hook(
                str(scene_item.get("scene_title") or base_title),
                max_words=4,
            )
            subtitle = str(scene_item.get("scene_title") or base_title)[:64]
        else:
            visual_focus = custom_prompt.strip() or script_summary.strip() or base_title
            headline = hook_primary if idx == 0 else _extract_short_hook(visual_focus, max_words=4)
            subtitle = base_title[:64]

        if custom_prompt.strip() and idx == 0:
            visual_focus = custom_prompt.strip()

        prompt, neg = build_thumbnail_prompt(
            topic_or_title=base_title,
            visual_focus=visual_focus,
            style=style_id,
            custom_instructions=custom_prompt if idx == 0 else "",
        )

        concepts.append(
            ThumbnailConcept(
                concept_id=f"cnc_{uuid.uuid4().hex[:10]}",
                variant_index=idx + 1,
                style=style_id,
                headline=headline,
                subtitle=subtitle if idx % 2 == 0 else "",
                visual_focus=visual_focus[:240],
                image_prompt=prompt,
                negative_prompt=neg,
                background_color=preset.background_color,
                accent_color=(brand_accent_color or "").strip() or preset.accent_color,
                suggested_moment_seconds=(
                    moment_item.timestamp_seconds if moment_item is not None else None
                ),
            )
        )
    return concepts
