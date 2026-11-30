"""Phase 8 Visual Agent schemas, model capability descriptors, and typed exceptions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class VisualGenerationMode(str, Enum):
    """Supported per-scene visual synthesis modes."""

    IMAGE_TO_VIDEO = "image_to_video"
    TEXT_TO_VIDEO = "text_to_video"
    REFERENCE_IMAGE_ONLY = "reference_image_only"


class VisualWorkflowStage(str, Enum):
    """Explicit internal execution stages of the Phase 8 Visual Agent."""

    SCRIPT_ANALYSIS = "script_analysis"
    SCENE_BREAKDOWN = "scene_breakdown"
    PROMPT_CREATION = "prompt_creation"
    REFERENCE_IMAGE = "reference_image"
    VIDEO_GENERATION = "video_generation"
    VIDEO_VALIDATION = "video_validation"
    ASSET_PERSISTENCE = "asset_persistence"
    MANIFEST_CREATION = "manifest_creation"


VISUAL_STYLE_PRESETS: tuple[str, ...] = (
    "Cinematic",
    "Documentary",
    "Photorealistic",
    "Realistic",
    "3D Animation",
    "Stylized Animation",
    "Historical Reconstruction",
    "Educational",
    "Science & Technology",
    "Nature",
    "Architecture",
    "Abstract Visuals",
)

CAMERA_MOVEMENT_PRESETS: tuple[str, ...] = (
    "static",
    "slow_zoom_in",
    "slow_zoom_out",
    "pan_left",
    "pan_right",
    "tilt_up",
    "tilt_down",
    "tracking",
    "dolly",
    "orbit",
    "aerial",
)

MOTION_DIRECTION_PRESETS: tuple[str, ...] = (
    "environmental_motion",
    "subject_walking",
    "subject_running",
    "subtle_atmospheric",
    "camera_drift",
    "static",
)

ASPECT_RATIO_LABELS: tuple[str, ...] = ("16:9", "9:16", "1:1")


class VisualAgentError(Exception):
    """Base error for Phase 8 Visual Agent failures."""

    code: str = "VISUAL_AGENT_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class VisualValidationError(VisualAgentError):
    code = "VISUAL_VALIDATION_ERROR"


class VisualCancelledError(VisualAgentError):
    code = "VISUAL_CANCELLED"

    def __init__(self, message: str = "Visual generation cancelled by user.") -> None:
        super().__init__(message, code=self.code)


class VisualModelUnavailableError(VisualAgentError):
    code = "VISUAL_MODEL_UNAVAILABLE"


class VisualFallbackExhaustedError(VisualAgentError):
    code = "VISUAL_FALLBACK_EXHAUSTED"


class VisualMediaValidationError(VisualAgentError):
    code = "VISUAL_MEDIA_INVALID"


@dataclass(frozen=True, slots=True)
class ResolutionOption:
    """Concrete width/height preset tied to an aspect ratio and minimum quality tier."""

    label: str
    width: int
    height: int
    aspect_ratio: str
    min_quality_tier: str = "480p"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class VisualModelCapabilities:
    """Verified capabilities and runtime readiness for an image, I2V, or T2V model."""

    model_id: str
    display_name: str
    huggingface_repo: str
    category: str
    supported_modes: list[str]
    required_dependencies: list[str]
    min_vram_gb: float
    recommended_vram_gb: float
    min_system_ram_gb: float
    disk_size_gb: float
    supported_resolutions: list[ResolutionOption]
    supported_aspect_ratios: list[str]
    supported_fps: list[int]
    min_duration_seconds: float
    max_duration_seconds: float
    supported_precisions: list[str]
    supports_quantization: bool
    supports_cpu_offload: bool
    supports_multi_gpu: bool
    supported_input_formats: list[str]
    supported_output_formats: list[str]
    supports_seed: bool = True
    supports_negative_prompt: bool = False
    supports_steps: bool = True
    default_steps: int = 20
    min_steps: int = 1
    max_steps: int = 50
    supports_guidance_scale: bool = False
    default_guidance_scale: float = 3.5
    supports_motion_intensity: bool = False
    supports_camera_controls: list[str] = field(default_factory=list)
    camera_control_via_prompt_only: bool = True
    requires_gpu: bool = True
    requires_hf_token: bool = False
    specs_verified: bool = False
    verification_note: str = ""
    cached: bool = False
    loaded: bool = False
    compatible: bool = False
    compatibility_status: str = "unknown_compatibility"
    compatibility_reason: str = ""
    optimization_options: list[str] = field(default_factory=list)
    missing_dependencies: list[str] = field(default_factory=list)

    def supports_mode(self, mode: str) -> bool:
        return mode in self.supported_modes

    def resolve_dimensions(
        self,
        *,
        aspect_ratio: str = "16:9",
        target_resolution: str | None = None,
    ) -> tuple[int, int, str]:
        matching_ar = [r for r in self.supported_resolutions if r.aspect_ratio == aspect_ratio]
        pool = matching_ar or self.supported_resolutions
        if not pool:
            if aspect_ratio == "9:16":
                return 480, 832, "480p"
            if aspect_ratio == "1:1":
                return 640, 640, "640p"
            return 832, 480, "480p"

        if target_resolution:
            norm = target_resolution.strip().lower()
            for r in pool:
                if (
                    r.label.lower() == norm
                    or f"{r.width}x{r.height}".lower() == norm
                    or r.min_quality_tier.lower() == norm
                ):
                    return r.width, r.height, r.label

        chosen = pool[0]
        return chosen.width, chosen.height, chosen.label

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["supported_resolutions"] = [r.to_dict() for r in self.supported_resolutions]
        return payload


@dataclass(slots=True)
class VisualScenePlanItem:
    """Structured scene planned from an approved script section."""

    scene_id: str
    scene_number: int
    scene_title: str
    source_section_id: str
    source_section_title: str
    narration_text: str
    estimated_duration_seconds: float
    visual_description: str
    image_prompt: str
    video_prompt: str
    negative_prompt: str
    camera_movement: str
    subject_movement: str
    environment_description: str
    lighting: str
    atmosphere: str
    time_of_day: str
    composition: str
    visual_style: str
    aspect_ratio: str
    target_resolution: str
    generation_mode: str = VisualGenerationMode.IMAGE_TO_VIDEO.value
    selected_model_id: str | None = None
    generation_status: str = "prompt_ready"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ImageValidationReport:
    """Result of validating a reference/generated image on disk."""

    valid: bool
    file_path: str
    image_format: str
    width: int
    height: int
    file_size_bytes: int
    checksum: str
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class VideoValidationReport:
    """Result of probing and validating a generated video clip via ffprobe/ffmpeg."""

    valid: bool
    file_path: str
    container_format: str
    video_codec: str
    width: int
    height: int
    fps: float
    frame_count: int
    duration_seconds: float
    has_audio: bool
    file_size_bytes: int
    checksum: str
    diagnostics: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class VisualFallbackCandidateLog:
    """Diagnostic record for one candidate evaluated/attempted in a fallback chain."""

    model_id: str
    role: str
    attempted: bool
    compatible: bool
    cached: bool
    succeeded: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class VisualFallbackDecision:
    """Resolved model + full fallback evaluation/failure provenance."""

    selected_model_id: str | None
    generation_mode: str
    used_fallback: bool
    fallback_reason: str | None
    candidates: list[VisualFallbackCandidateLog] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "selected_model_id": self.selected_model_id,
            "generation_mode": self.generation_mode,
            "used_fallback": self.used_fallback,
            "fallback_reason": self.fallback_reason,
            "candidates": [c.to_dict() for c in self.candidates],
        }


@dataclass(slots=True)
class ImageGenerationRequest:
    """Validated parameters for generating a scene reference image."""

    project_id: str
    scene_id: str
    prompt: str
    negative_prompt: str = ""
    model_id: str | None = None
    fallback_model_ids: list[str] = field(default_factory=list)
    aspect_ratio: str = "16:9"
    target_resolution: str = "720p"
    width: int | None = None
    height: int | None = None
    seed: int | None = None
    steps: int | None = None
    guidance_scale: float | None = None
    image_format: str = "png"
    unload_after: bool = False


@dataclass(slots=True)
class VideoGenerationRequest:
    """Validated parameters for generating an I2V or T2V video clip for one scene."""

    project_id: str
    scene_id: str
    generation_mode: str = VisualGenerationMode.IMAGE_TO_VIDEO.value
    video_prompt: str = ""
    negative_prompt: str = ""
    reference_image_path: str | None = None
    model_id: str | None = None
    fallback_model_ids: list[str] = field(default_factory=list)
    allow_fallback: bool = True
    allow_mode_fallback: bool = False
    aspect_ratio: str = "16:9"
    target_resolution: str = "480p"
    duration_seconds: float = 3.0
    fps: int | None = None
    motion_intensity: float | None = None
    camera_movement: str = "slow_zoom_in"
    seed: int | None = None
    steps: int | None = None
    guidance_scale: float | None = None
    output_format: str = "mp4"
    unload_after: bool = False


@dataclass(slots=True)
class SceneExecutionOutcome:
    """Completed or failed outcome returned by VisualGenerationAgent for a scene task."""

    scene_id: str
    stage: str
    success: bool
    generation_mode: str
    requested_model_id: str | None
    actual_model_id: str | None
    used_fallback: bool
    fallback_reason: str | None
    fallback_history: list[dict[str, Any]] = field(default_factory=list)
    output_file_path: str | None = None
    image_validation: ImageValidationReport | None = None
    video_validation: VideoValidationReport | None = None
    execution_telemetry: dict[str, Any] = field(default_factory=dict)
    stage_history: list[dict[str, Any]] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "stage": self.stage,
            "success": self.success,
            "generation_mode": self.generation_mode,
            "requested_model_id": self.requested_model_id,
            "actual_model_id": self.actual_model_id,
            "used_fallback": self.used_fallback,
            "fallback_reason": self.fallback_reason,
            "fallback_history": list(self.fallback_history),
            "output_file_path": self.output_file_path,
            "image_validation": self.image_validation.to_dict() if self.image_validation else None,
            "video_validation": self.video_validation.to_dict() if self.video_validation else None,
            "execution_telemetry": dict(self.execution_telemetry),
            "stage_history": list(self.stage_history),
            "error_code": self.error_code,
            "error_message": self.error_message,
        }
