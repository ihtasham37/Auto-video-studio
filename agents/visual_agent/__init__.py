"""Phase 8 Visual Generation Agent package."""

from agents.visual_agent.agent import VisualGenerationAgent
from agents.visual_agent.asset_manager import build_phase9_scene_manifest
from agents.visual_agent.fallback_manager import ResolvedVisualCandidate, VisualFallbackResolver
from agents.visual_agent.image_generator import DiffusersImageBackend, ImageGeneratorBackend
from agents.visual_agent.model_selector import build_visual_model_capabilities, discover_visual_models
from agents.visual_agent.prompt_builder import (
    DEFAULT_NEGATIVE_PROMPT,
    SceneVisualElements,
    build_scene_prompts,
    infer_visual_elements_from_narration,
    validate_scene_prompts,
)
from agents.visual_agent.scene_planner import (
    estimate_scene_duration_seconds,
    plan_scenes_from_script,
    split_scene_narration,
)
from agents.visual_agent.schemas import (
    ASPECT_RATIO_LABELS,
    CAMERA_MOVEMENT_PRESETS,
    MOTION_DIRECTION_PRESETS,
    VISUAL_STYLE_PRESETS,
    ImageGenerationRequest,
    ImageValidationReport,
    ResolutionOption,
    SceneExecutionOutcome,
    VideoGenerationRequest,
    VideoValidationReport,
    VisualAgentError,
    VisualCancelledError,
    VisualFallbackCandidateLog,
    VisualFallbackDecision,
    VisualFallbackExhaustedError,
    VisualGenerationMode,
    VisualMediaValidationError,
    VisualModelCapabilities,
    VisualModelUnavailableError,
    VisualScenePlanItem,
    VisualValidationError,
    VisualWorkflowStage,
)
from agents.visual_agent.validators import (
    is_ffmpeg_available,
    is_ffprobe_available,
    validate_image_file,
    validate_video_file,
)
from agents.visual_agent.video_generator import DiffusersVideoBackend, VideoGeneratorBackend

__all__ = [
    "ASPECT_RATIO_LABELS",
    "CAMERA_MOVEMENT_PRESETS",
    "DEFAULT_NEGATIVE_PROMPT",
    "DiffusersImageBackend",
    "DiffusersVideoBackend",
    "ImageGenerationRequest",
    "ImageGeneratorBackend",
    "ImageValidationReport",
    "MOTION_DIRECTION_PRESETS",
    "ResolutionOption",
    "ResolvedVisualCandidate",
    "SceneExecutionOutcome",
    "SceneVisualElements",
    "VISUAL_STYLE_PRESETS",
    "VideoGenerationRequest",
    "VideoGeneratorBackend",
    "VideoValidationReport",
    "VisualAgentError",
    "VisualCancelledError",
    "VisualFallbackCandidateLog",
    "VisualFallbackDecision",
    "VisualFallbackExhaustedError",
    "VisualFallbackResolver",
    "VisualGenerationAgent",
    "VisualGenerationMode",
    "VisualMediaValidationError",
    "VisualModelCapabilities",
    "VisualModelUnavailableError",
    "VisualScenePlanItem",
    "VisualValidationError",
    "VisualWorkflowStage",
    "build_phase9_scene_manifest",
    "build_scene_prompts",
    "build_visual_model_capabilities",
    "discover_visual_models",
    "estimate_scene_duration_seconds",
    "infer_visual_elements_from_narration",
    "is_ffmpeg_available",
    "is_ffprobe_available",
    "plan_scenes_from_script",
    "split_scene_narration",
    "validate_image_file",
    "validate_scene_prompts",
    "validate_video_file",
]
