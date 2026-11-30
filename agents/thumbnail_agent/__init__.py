"""Phase 10 Thumbnail Designer Agent package."""

from agents.thumbnail_agent.agent import ThumbnailAgent
from agents.thumbnail_agent.image_compositor import compose_thumbnail_image
from agents.thumbnail_agent.image_generator import (
    BackgroundRemovalBackend,
    discover_thumbnail_image_models,
    generate_ai_thumbnail_background,
    remove_background_if_supported,
)
from agents.thumbnail_agent.prompt_builder import build_thumbnail_prompt, plan_thumbnail_concepts
from agents.thumbnail_agent.schemas import (
    BackgroundRemovalUnavailableError,
    ThumbnailCompositionSpec,
    ThumbnailConcept,
    ThumbnailCropConfig,
    ThumbnailError,
    ThumbnailLogoLayer,
    ThumbnailOverlayConfig,
    ThumbnailSourceType,
    ThumbnailStyle,
    ThumbnailTextLayer,
    ThumbnailValidationError,
    ThumbnailValidationReport,
    VideoAnalysisMoment,
    VideoAnalysisReport,
)
from agents.thumbnail_agent.template_manager import (
    STYLE_PRESETS,
    build_default_composition,
    get_style_preset,
    list_thumbnail_styles,
)
from agents.thumbnail_agent.text_renderer import (
    build_thumbnail_drawtext_filter,
    list_available_fonts,
    resolve_font_path,
)
from agents.thumbnail_agent.validators import (
    DEFAULT_YOUTUBE_API_MAX_BYTES,
    DEFAULT_YOUTUBE_MIN_WIDTH,
    DEFAULT_YOUTUBE_RECOMMENDED_MAX_BYTES,
    detect_image_signature,
    inspect_image_dimensions,
    validate_thumbnail_file,
)
from agents.thumbnail_agent.variant_manager import apply_layer_updates, clone_composition_spec
from agents.thumbnail_agent.video_analyzer import VisionUnderstandingBackend, analyze_video_for_thumbnails

__all__ = [
    "BackgroundRemovalBackend",
    "BackgroundRemovalUnavailableError",
    "DEFAULT_YOUTUBE_API_MAX_BYTES",
    "DEFAULT_YOUTUBE_MIN_WIDTH",
    "DEFAULT_YOUTUBE_RECOMMENDED_MAX_BYTES",
    "STYLE_PRESETS",
    "ThumbnailAgent",
    "ThumbnailCompositionSpec",
    "ThumbnailConcept",
    "ThumbnailCropConfig",
    "ThumbnailError",
    "ThumbnailLogoLayer",
    "ThumbnailOverlayConfig",
    "ThumbnailSourceType",
    "ThumbnailStyle",
    "ThumbnailTextLayer",
    "ThumbnailValidationError",
    "ThumbnailValidationReport",
    "VideoAnalysisMoment",
    "VideoAnalysisReport",
    "VisionUnderstandingBackend",
    "analyze_video_for_thumbnails",
    "apply_layer_updates",
    "build_default_composition",
    "build_thumbnail_drawtext_filter",
    "build_thumbnail_prompt",
    "clone_composition_spec",
    "compose_thumbnail_image",
    "detect_image_signature",
    "discover_thumbnail_image_models",
    "generate_ai_thumbnail_background",
    "get_style_preset",
    "inspect_image_dimensions",
    "list_available_fonts",
    "list_thumbnail_styles",
    "plan_thumbnail_concepts",
    "remove_background_if_supported",
    "resolve_font_path",
    "validate_thumbnail_file",
]
