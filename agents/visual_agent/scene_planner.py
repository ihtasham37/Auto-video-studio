"""Script-to-scene breakdown, duration estimation, split, merge, and reordering."""

from __future__ import annotations

import re
import uuid
from typing import Any

from agents.visual_agent.prompt_builder import (
    build_scene_prompts,
    infer_visual_elements_from_narration,
)
from agents.visual_agent.schemas import (
    VisualGenerationMode,
    VisualModelCapabilities,
    VisualScenePlanItem,
    VisualValidationError,
)


def estimate_scene_duration_seconds(
    narration_text: str,
    *,
    words_per_minute: float = 145.0,
    min_seconds: float = 4.0,
    max_seconds: float = 25.0,
) -> float:
    words = len(re.findall(r"\S+", (narration_text or "").strip()))
    if words == 0:
        return round(min_seconds, 1)
    raw_seconds = (words / max(60.0, words_per_minute)) * 60.0
    clamped = max(min_seconds, min(max_seconds, raw_seconds))
    return round(clamped, 1)


def _split_narration_into_chunks(
    narration_text: str,
    *,
    target_scene_duration_seconds: float,
    words_per_minute: float = 145.0,
) -> list[str]:
    text = (narration_text or "").strip()
    if not text:
        return []

    max_words_per_scene = max(14, int(round((target_scene_duration_seconds / 60.0) * words_per_minute)))
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", text)
        if s.strip()
    ]
    if not sentences:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_words = 0

    for sentence in sentences:
        w = len(sentence.split())
        if current and (current_words + w) > max_words_per_scene:
            chunks.append(" ".join(current).strip())
            current = [sentence]
            current_words = w
        else:
            current.append(sentence)
            current_words += w

    if current:
        chunks.append(" ".join(current).strip())

    return chunks or [text]


def plan_scenes_from_script(
    *,
    script_payload: dict[str, Any],
    aspect_ratio: str = "16:9",
    target_resolution: str = "480p",
    visual_style: str = "Cinematic",
    motion_style: str = "cinematic",
    generation_mode: str = VisualGenerationMode.IMAGE_TO_VIDEO.value,
    selected_model_id: str | None = None,
    target_scene_duration_seconds: float = 12.0,
    allow_unapproved: bool = False,
    capabilities: VisualModelCapabilities | None = None,
    supported_camera_controls: list[str] | None = None,
) -> list[VisualScenePlanItem]:
    """Break an approved Phase 7 script into ordered visual scenes honoring narration meaning."""
    is_approved = bool(script_payload.get("is_approved", False))
    if not is_approved and not allow_unapproved:
        raise VisualValidationError(
            "An approved script is required before planning scenes. Approve the script in Script Studio or explicitly enable draft workflow override.",
            code="SCRIPT_NOT_APPROVED",
        )

    topic = str(script_payload.get("topic") or script_payload.get("title") or "").strip()
    ordered_segments: list[tuple[str, str, str]] = []

    intro = str(script_payload.get("introduction") or "").strip()
    if intro:
        ordered_segments.append(("intro", "Opening Hook", intro))

    raw_sections = list(script_payload.get("sections") or [])
    raw_sections.sort(key=lambda item: int(item.get("section_order") or 0))
    for idx, sec in enumerate(raw_sections, start=1):
        sec_id = str(sec.get("section_id") or f"sec_{idx}")
        sec_title = str(sec.get("section_title") or f"Section {idx}").strip()
        narration = str(sec.get("narration_text") or "").strip()
        if narration:
            ordered_segments.append((sec_id, sec_title, narration))

    conclusion = str(script_payload.get("conclusion") or "").strip()
    if conclusion:
        ordered_segments.append(("conclusion", "Conclusion & Outro", conclusion))

    if not ordered_segments:
        raise VisualValidationError(
            "Selected script contains no narration sections to plan scenes from.",
            code="EMPTY_SCRIPT_NARRATION",
        )

    scenes: list[VisualScenePlanItem] = []
    scene_counter = 1
    clamped_target = max(4.0, min(30.0, float(target_scene_duration_seconds)))

    for source_id, source_title, narration in ordered_segments:
        chunks = _split_narration_into_chunks(
            narration,
            target_scene_duration_seconds=clamped_target,
        )
        total_chunks = len(chunks)
        for chunk_idx, chunk_text in enumerate(chunks, start=1):
            elements = infer_visual_elements_from_narration(
                section_title=source_title,
                narration_text=chunk_text,
                visual_style=visual_style,
                motion_style=motion_style,
                topic_context=topic,
            )
            prompts = build_scene_prompts(
                elements,
                capabilities=capabilities,
                supported_camera_controls=supported_camera_controls,
            )
            scene_title = (
                source_title
                if total_chunks == 1
                else f"{source_title} ({chunk_idx}/{total_chunks})"
            )
            visual_desc = (
                f"{elements.visual_style} view of {elements.main_subject} in {elements.environment}. "
                f"{elements.action}. Framing: {elements.camera_framing}."
            )
            scenes.append(
                VisualScenePlanItem(
                    scene_id=f"scn_{uuid.uuid4().hex[:12]}",
                    scene_number=scene_counter,
                    scene_title=scene_title[:250],
                    source_section_id=source_id,
                    source_section_title=source_title[:250],
                    narration_text=chunk_text,
                    estimated_duration_seconds=estimate_scene_duration_seconds(chunk_text),
                    visual_description=visual_desc,
                    image_prompt=prompts["image_prompt"],
                    video_prompt=prompts["video_prompt"],
                    negative_prompt=prompts["negative_prompt"],
                    camera_movement=elements.camera_movement,
                    subject_movement=elements.subject_movement,
                    environment_description=elements.environment,
                    lighting=elements.lighting,
                    atmosphere=elements.atmosphere,
                    time_of_day=elements.time_of_day,
                    composition=elements.composition,
                    visual_style=elements.visual_style,
                    aspect_ratio=aspect_ratio,
                    target_resolution=target_resolution,
                    generation_mode=generation_mode,
                    selected_model_id=selected_model_id,
                    generation_status="prompt_ready",
                )
            )
            scene_counter += 1

    return scenes


def split_scene_narration(
    narration_text: str,
    *,
    split_index: int | None = None,
) -> tuple[str, str]:
    """Split a scene's narration cleanly into two non-empty parts at a sentence/word boundary."""
    cleaned = (narration_text or "").strip()
    if len(cleaned.split()) < 4:
        raise VisualValidationError(
            "Scene narration is too short to split into two distinct scenes.",
            code="SCENE_TOO_SHORT_TO_SPLIT",
        )

    if split_index is not None and 2 <= split_index < len(cleaned) - 2:
        left = cleaned[:split_index].strip()
        right = cleaned[split_index:].strip()
        if left and right:
            return left, right

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    if len(sentences) >= 2:
        mid = len(sentences) // 2
        return " ".join(sentences[:mid]).strip(), " ".join(sentences[mid:]).strip()

    words = cleaned.split()
    mid_w = len(words) // 2
    return " ".join(words[:mid_w]).strip(), " ".join(words[mid_w:]).strip()
