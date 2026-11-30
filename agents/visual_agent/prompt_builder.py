"""Visual prompt construction grounded in scene elements and verified model capabilities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.visual_agent.schemas import (
    CAMERA_MOVEMENT_PRESETS,
    VISUAL_STYLE_PRESETS,
    VisualModelCapabilities,
    VisualValidationError,
)

DEFAULT_NEGATIVE_PROMPT = (
    "blurry, distorted, low quality, deformed hands, watermark, text overlay, "
    "subtitle text, UI elements, flicker, jpeg artifacts"
)

_CAMERA_PHRASES: dict[str, str] = {
    "static": "locked tripod framing, steady composition",
    "slow_zoom_in": "smooth slow push-in toward the focal subject",
    "slow_zoom_out": "gradual reveal pull-back widening the scene",
    "pan_left": "steady horizontal pan moving left across the environment",
    "pan_right": "steady horizontal pan moving right across the environment",
    "tilt_up": "controlled vertical tilt rising upward",
    "tilt_down": "controlled vertical tilt descending downward",
    "tracking": "smooth tracking shot following the primary subject motion",
    "dolly": "cinematic dolly glide with subtle foreground parallax",
    "orbit": "measured orbital arc around the central subject",
    "aerial": "sweeping elevated aerial establishing pass",
}

_SUBJECT_MOTION_PHRASES: dict[str, str] = {
    "environmental_motion": "subtle natural environmental movement in air, light, water, or background elements",
    "subject_walking": "subject walking steadily with realistic stride and weight",
    "subject_running": "subject moving briskly with dynamic motion and depth blur",
    "subtle_atmospheric": "gentle atmospheric drift, dust motes, or soft ambient light shifts",
    "camera_drift": "minimal subject shift with calm organic ambient motion",
    "static": "still poised subject with crisp micro-detail",
}


@dataclass(frozen=True, slots=True)
class SceneVisualElements:
    """Extracted grounded visual attributes derived from a narration segment."""

    main_subject: str
    subject_appearance: str
    environment: str
    background: str
    action: str
    camera_framing: str
    camera_movement: str
    subject_movement: str
    lighting: str
    atmosphere: str
    time_of_day: str
    composition: str
    visual_style: str


def infer_visual_elements_from_narration(
    *,
    section_title: str,
    narration_text: str,
    visual_style: str = "Cinematic",
    motion_style: str = "cinematic",
    topic_context: str = "",
) -> SceneVisualElements:
    """Analyze narration meaning to derive grounded visual elements without unrelated fluff."""
    combined = f"{section_title} {narration_text} {topic_context}".lower()

    # Environment & time-of-day grounding
    if any(k in combined for k in ("ocean", "sea", "subsea", "submarine", "abyss", "deep water", "trench")):
        environment = "deep ocean floor and submerged underwater terrain"
        background = "dark pelagic water column with distant marine ridges"
        lighting = "cool bioluminescent and focused submersible floodlight beams"
        atmosphere = "suspended marine snow and volumetric underwater haze"
        time_of_day = "perpetual deep-sea twilight"
        main_subject = "subsea cable vessel or deep-water engineering assembly"
    elif any(k in combined for k in ("space", "orbit", "satellite", "planet", "star", "galaxy", "telescope")):
        environment = "orbital expanse above Earth's curved horizon"
        background = "deep starfield and sunlit atmospheric limb"
        lighting = "crisp directional solar key light with deep space shadows"
        atmosphere = "high-contrast orbital clarity"
        time_of_day = "orbital daylight"
        main_subject = "precision spacecraft hardware or celestial observation system"
    elif any(k in combined for k in ("server", "data", "fiber", "laser", "network", "circuit", "chip", "ai", "computer")):
        environment = "clean high-tech engineering facility and optical hardware bay"
        background = "precision equipment racks, glass conduits, and calibrated instrumentation"
        lighting = "cool architectural studio lighting with subtle optical highlights"
        atmosphere = "clean controlled laboratory ambiance"
        time_of_day = "controlled interior lighting"
        main_subject = f"high-precision technical machinery illustrating {section_title.strip()}"
    elif any(k in combined for k in ("ancient", "century", "empire", "historical", "1858", "war", "king", "archaeolog")):
        environment = "authentic period-accurate historical setting with weathered stone and timber"
        background = "historic architecture and period tools in atmospheric depth"
        lighting = "warm directional natural daylight and period lantern glow"
        atmosphere = "muted filmic dust and archival realism"
        time_of_day = "late afternoon golden light"
        main_subject = f"historical scene depicting {section_title.strip()}"
    elif any(k in combined for k in ("forest", "mountain", "river", "wildlife", "climate", "glacier", "desert")):
        environment = "expansive natural landscape shaped by weather and terrain"
        background = "layered distant ridges, atmospheric mist, and natural horizon"
        lighting = "natural golden-hour sunlight filtering across terrain"
        atmosphere = "crisp outdoor air with gentle wind motion"
        time_of_day = "golden hour"
        main_subject = f"natural phenomenon or habitat centered on {section_title.strip()}"
    elif any(k in combined for k in ("city", "bridge", "tower", "architecture", "urban", "street", "station")):
        environment = "architectural urban vista and engineered structural geometry"
        background = "layered skyline, transit lines, and structural silhouettes"
        lighting = "balanced dusk architectural illumination"
        atmosphere = "crisp twilight air with subtle ambient depth"
        time_of_day = "blue hour"
        main_subject = f"architectural focal structure representing {section_title.strip()}"
    else:
        environment = f"contextual setting grounded in {section_title.strip() or 'documentary narrative'}"
        background = "detailed environmental depth matching the narration subject"
        lighting = "cinematic soft key lighting with natural contrast"
        atmosphere = "immersive documentary realism with clean depth of field"
        time_of_day = "natural daylight"
        main_subject = section_title.strip() or "documentary focal subject"

    # Subject action & camera inference
    if any(k in combined for k in ("walk", "march", "explorer", "person", "worker", "scientist", "engineer")):
        subject_appearance = "realistic documentary subject dressed appropriately for the setting"
        action = "focused purposeful activity directly reflecting the narration"
        subject_movement = "subject_walking"
        camera_framing = "medium wide shot at eye level"
    elif any(k in combined for k in ("run", "chase", "sprint", "rush", "rapid")):
        subject_appearance = "dynamic moving subject in authentic attire"
        action = "brisk forward motion through the environment"
        subject_movement = "subject_running"
        camera_framing = "dynamic tracking medium shot"
    else:
        subject_appearance = "detailed realistic textures, authentic materials, physically plausible form"
        excerpt = " ".join(narration_text.strip().split()[:18])
        action = f"visually demonstrating: {excerpt}"
        subject_movement = "environmental_motion"
        camera_framing = "wide cinematic establishing shot"

    if motion_style in {"realistic", "smooth"}:
        camera_movement = "slow_zoom_in"
    elif motion_style == "animated":
        camera_movement = "tracking"
    else:
        camera_movement = "dolly" if "ship" in combined or "corridor" in combined else "slow_zoom_in"

    style_clean = visual_style if visual_style in VISUAL_STYLE_PRESETS else (visual_style.strip() or "Cinematic")
    composition = "rule-of-thirds documentary framing, balanced foreground and deep background separation, 35mm lens"

    return SceneVisualElements(
        main_subject=main_subject,
        subject_appearance=subject_appearance,
        environment=environment,
        background=background,
        action=action,
        camera_framing=camera_framing,
        camera_movement=camera_movement if camera_movement in CAMERA_MOVEMENT_PRESETS else "slow_zoom_in",
        subject_movement=subject_movement,
        lighting=lighting,
        atmosphere=atmosphere,
        time_of_day=time_of_day,
        composition=composition,
        visual_style=style_clean,
    )


def build_scene_prompts(
    elements: SceneVisualElements,
    *,
    capabilities: VisualModelCapabilities | None = None,
    supported_camera_controls: list[str] | None = None,
    custom_guidance: str = "",
) -> dict[str, str]:
    """Build detailed image and video prompts honoring model capabilities.

    Only describes camera/motion controls when appropriate and never implies unsupported
    hardware controls are active when a model does not expose them.
    """
    style_desc = f"{elements.visual_style} documentary visual style"
    extra = custom_guidance.strip()

    visual_description = (
        f"{elements.visual_style} view of {elements.main_subject} in {elements.environment}. "
        f"{elements.action}. Framing: {elements.camera_framing}."
    )

    image_parts = [
        f"{style_desc} of {elements.main_subject}",
        elements.subject_appearance,
        f"set in {elements.environment}",
        f"background featuring {elements.background}",
        f"scene action: {elements.action}",
        f"lighting: {elements.lighting} during {elements.time_of_day}",
        f"atmosphere: {elements.atmosphere}",
        f"framing and composition: {elements.camera_framing}, {elements.composition}",
    ]
    if extra:
        image_parts.append(f"art direction: {extra}")
    image_prompt = ", ".join(p.strip().rstrip(".") for p in image_parts if p and p.strip()) + "."

    cam_phrase = _CAMERA_PHRASES.get(elements.camera_movement, "steady gentle camera movement")
    motion_phrase = _SUBJECT_MOTION_PHRASES.get(
        elements.subject_movement,
        "natural realistic subject and environmental motion",
    )

    controls = (
        list(supported_camera_controls)
        if supported_camera_controls is not None
        else (list(capabilities.supports_camera_controls) if capabilities is not None else [])
    )
    if controls:
        if elements.camera_movement in controls:
            cam_text = cam_phrase
        else:
            cam_text = _CAMERA_PHRASES.get(controls[0], "steady camera")
    else:
        cam_text = cam_phrase

    video_parts = [
        f"{style_desc} shot of {elements.main_subject}",
        f"in {elements.environment} ({elements.background})",
        f"action and motion direction: {elements.action}; {motion_phrase}",
        f"camera framing and movement: {elements.camera_framing}, {cam_text}",
        f"lighting and mood: {elements.lighting}, {elements.atmosphere}, {elements.time_of_day}",
        f"composition: {elements.composition}",
    ]
    if extra:
        video_parts.append(f"direction: {extra}")
    video_prompt = ". ".join(p.strip().rstrip(".") for p in video_parts if p and p.strip()) + "."

    neg_prompt = DEFAULT_NEGATIVE_PROMPT
    if capabilities is not None and not capabilities.supports_negative_prompt:
        neg_prompt = ""

    return {
        "visual_description": visual_description,
        "image_prompt": image_prompt,
        "video_prompt": video_prompt,
        "negative_prompt": neg_prompt,
    }


def validate_scene_prompts(
    *,
    image_prompt: str | None = None,
    video_prompt: str | None = None,
    require_image_prompt: bool = False,
    require_video_prompt: bool = False,
) -> None:
    if require_image_prompt and len((image_prompt or "").strip()) < 5:
        raise VisualValidationError(
            "Image prompt must not be empty (minimum 5 characters).",
            code="EMPTY_IMAGE_PROMPT",
        )
    if require_video_prompt and len((video_prompt or "").strip()) < 5:
        raise VisualValidationError(
            "Video prompt must not be empty (minimum 5 characters).",
            code="EMPTY_VIDEO_PROMPT",
        )
