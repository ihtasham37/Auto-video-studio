"""Pydantic v2 API contracts for Phase 8 Visual Agent & AI Video Generation Engine."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from agents.visual_agent.schemas import VisualGenerationMode


class ResolutionOptionResponse(BaseModel):
    label: str
    width: int
    height: int
    aspect_ratio: str
    min_quality_tier: str = "480p"


class VisualModelCapabilitiesResponse(BaseModel):
    model_id: str
    display_name: str
    huggingface_repo: str
    category: str
    supported_modes: list[str] = Field(default_factory=list)
    required_dependencies: list[str] = Field(default_factory=list)
    min_vram_gb: float = 0.0
    recommended_vram_gb: float = 0.0
    min_system_ram_gb: float = 8.0
    disk_size_gb: float = 0.0
    supported_resolutions: list[ResolutionOptionResponse] = Field(default_factory=list)
    supported_aspect_ratios: list[str] = Field(default_factory=list)
    supported_fps: list[int] = Field(default_factory=list)
    min_duration_seconds: float = 2.0
    max_duration_seconds: float = 5.0
    supported_precisions: list[str] = Field(default_factory=list)
    supports_quantization: bool = False
    supports_cpu_offload: bool = False
    supports_multi_gpu: bool = False
    supported_input_formats: list[str] = Field(default_factory=list)
    supported_output_formats: list[str] = Field(default_factory=list)
    supports_seed: bool = True
    supports_negative_prompt: bool = False
    supports_steps: bool = True
    default_steps: int = 20
    min_steps: int = 1
    max_steps: int = 50
    supports_guidance_scale: bool = False
    default_guidance_scale: float = 3.5
    supports_motion_intensity: bool = False
    supports_camera_controls: list[str] = Field(default_factory=list)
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
    optimization_options: list[str] = Field(default_factory=list)
    missing_dependencies: list[str] = Field(default_factory=list)

    def supports_mode(self, mode: str) -> bool:
        return mode in self.supported_modes


class VisualModelsDiscoveryResponse(BaseModel):
    models: list[VisualModelCapabilitiesResponse] = Field(default_factory=list)
    runtime_connected: bool = False
    provider: str = "none"
    ffmpeg_available: bool = False
    ffprobe_available: bool = False
    style_presets: list[str] = Field(default_factory=list)
    camera_movement_presets: list[str] = Field(default_factory=list)
    motion_direction_presets: list[str] = Field(default_factory=list)
    aspect_ratios: list[str] = Field(default_factory=list)


class ScenePromptVersionResponse(BaseModel):
    prompt_version_id: str
    scene_id: str
    version_number: int
    visual_description: str
    image_prompt: str
    video_prompt: str
    negative_prompt: str
    camera_movement: str
    subject_movement: str
    visual_style: str
    change_note: str
    created_at: datetime


class SceneAssetResponse(BaseModel):
    scene_asset_id: str
    asset_id: str
    project_id: str
    scene_id: str
    attempt_id: str | None = None
    asset_role: str
    is_user_upload: bool = False
    is_preferred: bool = False
    model_id: str | None = None
    generation_mode: str | None = None
    prompt_used: str = ""
    seed_used: int | None = None
    container_format: str
    video_codec: str | None = None
    width: int
    height: int
    fps: float | None = None
    frame_count: int | None = None
    duration_seconds: float | None = None
    has_audio: bool = False
    file_size_bytes: int = 0
    checksum: str
    validated: bool = False
    validation_diagnostics: dict[str, Any] = Field(default_factory=dict)
    download_url: str
    created_at: datetime


class VisualSceneResponse(BaseModel):
    scene_id: str
    project_id: str
    script_id: str
    source_section_id: str
    source_section_title: str
    scene_number: int
    scene_title: str
    narration_text: str
    estimated_duration_seconds: float
    target_clip_duration_seconds: float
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
    generation_mode: str
    selected_model_id: str | None = None
    generation_status: str
    plan_approved: bool = False
    active_reference_asset_id: str | None = None
    active_reference_asset: SceneAssetResponse | None = None
    active_video_asset_id: str | None = None
    active_video_asset: SceneAssetResponse | None = None
    current_prompt_version: int = 1
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class VisualScenesListResponse(BaseModel):
    project_id: str
    script_id: str | None = None
    script_approved: bool = False
    plan_approved: bool = False
    total_scenes: int = 0
    completed_scenes: int = 0
    pending_scenes: int = 0
    failed_scenes: int = 0
    scenes: list[VisualSceneResponse] = Field(default_factory=list)


class VisualSceneDetailResponse(BaseModel):
    scene: VisualSceneResponse
    prompt_versions: list[ScenePromptVersionResponse] = Field(default_factory=list)
    reference_images: list[SceneAssetResponse] = Field(default_factory=list)
    video_clips: list[SceneAssetResponse] = Field(default_factory=list)


class VisualScenePlanRequest(BaseModel):
    script_id: str | None = Field(default=None, max_length=64)
    aspect_ratio: str = Field(default="16:9", max_length=16)
    target_resolution: str = Field(default="480p", max_length=24)
    visual_style: str = Field(default="Cinematic", min_length=2, max_length=80)
    motion_style: str = Field(default="cinematic", min_length=2, max_length=64)
    generation_mode: VisualGenerationMode = VisualGenerationMode.IMAGE_TO_VIDEO
    model_id: str | None = Field(default=None, max_length=128)
    target_scene_duration_seconds: float = Field(default=12.0, ge=3.0, le=60.0)
    allow_unapproved: bool = False
    replace_existing: bool = True


class VisualSceneUpdateRequest(BaseModel):
    scene_title: str | None = Field(default=None, min_length=1, max_length=255)
    narration_text: str | None = Field(default=None, min_length=1)
    estimated_duration_seconds: float | None = Field(default=None, ge=1.0, le=120.0)
    target_clip_duration_seconds: float | None = Field(default=None, ge=1.0, le=30.0)
    visual_description: str | None = None
    image_prompt: str | None = None
    video_prompt: str | None = None
    negative_prompt: str | None = None
    camera_movement: str | None = Field(default=None, max_length=64)
    subject_movement: str | None = Field(default=None, max_length=64)
    environment_description: str | None = None
    lighting: str | None = Field(default=None, max_length=160)
    atmosphere: str | None = Field(default=None, max_length=160)
    time_of_day: str | None = Field(default=None, max_length=64)
    composition: str | None = Field(default=None, max_length=160)
    visual_style: str | None = Field(default=None, max_length=80)
    aspect_ratio: str | None = Field(default=None, max_length=16)
    target_resolution: str | None = Field(default=None, max_length=24)
    generation_mode: VisualGenerationMode | None = None
    selected_model_id: str | None = Field(default=None, max_length=128)
    change_note: str = Field(default="Manual scene edit", max_length=255)


class VisualSceneSplitRequest(BaseModel):
    split_index: int | None = Field(default=None, ge=1)
    change_note: str = Field(default="Split scene", max_length=255)


class VisualSceneMergeRequest(BaseModel):
    target_scene_id: str = Field(..., min_length=1, max_length=64)
    change_note: str = Field(default="Merged adjacent scenes", max_length=255)


class VisualSceneReorderRequest(BaseModel):
    ordered_scene_ids: list[str] = Field(..., min_length=1, max_length=500)


class VisualRegeneratePromptRequest(BaseModel):
    instructions: str = Field(default="", max_length=2000)
    model_id: str | None = Field(default=None, max_length=128)
    change_note: str = Field(default="Regenerated scene prompt", max_length=255)


class VisualPlanApproveRequest(BaseModel):
    script_id: str | None = Field(default=None, max_length=64)
    change_note: str = Field(default="Scene plan approved", max_length=255)


class SceneImageGenerateRequest(BaseModel):
    model_id: str | None = Field(default=None, max_length=128)
    fallback_model_ids: list[str] = Field(default_factory=list, max_length=5)
    prompt: str | None = None
    negative_prompt: str | None = None
    aspect_ratio: str | None = Field(default=None, max_length=16)
    target_resolution: str | None = Field(default=None, max_length=24)
    width: int | None = Field(default=None, ge=256, le=2048)
    height: int | None = Field(default=None, ge=256, le=2048)
    seed: int | None = Field(default=None, ge=0, le=2147483647)
    steps: int | None = Field(default=None, ge=1, le=100)
    guidance_scale: float | None = Field(default=None, ge=0.0, le=30.0)
    image_format: Literal["png", "jpg", "webp"] = "png"
    unload_after: bool = False


class SceneVideoGenerateRequest(BaseModel):
    model_id: str | None = Field(default=None, max_length=128)
    fallback_model_ids: list[str] = Field(default_factory=list, max_length=5)
    allow_fallback: bool = True
    allow_mode_fallback: bool = False
    video_prompt: str | None = None
    negative_prompt: str | None = None
    reference_asset_id: str | None = Field(default=None, max_length=64)
    aspect_ratio: str | None = Field(default=None, max_length=16)
    target_resolution: str | None = Field(default=None, max_length=24)
    duration_seconds: float | None = Field(default=None, ge=1.0, le=15.0)
    fps: int | None = Field(default=None, ge=6, le=60)
    motion_intensity: float | None = Field(default=None, ge=0.0, le=2.0)
    camera_movement: str | None = Field(default=None, max_length=64)
    seed: int | None = Field(default=None, ge=0, le=2147483647)
    steps: int | None = Field(default=None, ge=1, le=100)
    guidance_scale: float | None = Field(default=None, ge=0.0, le=30.0)
    unload_after: bool = False


class VisualBatchGenerateRequest(BaseModel):
    generation_mode: VisualGenerationMode = VisualGenerationMode.IMAGE_TO_VIDEO
    execution_mode: Literal["sequential", "batch"] = "sequential"
    model_id: str | None = Field(default=None, max_length=128)
    fallback_model_ids: list[str] = Field(default_factory=list, max_length=5)
    allow_fallback: bool = True
    allow_mode_fallback: bool = False
    scene_ids: list[str] | None = None
    aspect_ratio: str | None = Field(default=None, max_length=16)
    target_resolution: str | None = Field(default=None, max_length=24)
    duration_seconds: float | None = Field(default=None, ge=1.0, le=15.0)
    fps: int | None = Field(default=None, ge=6, le=60)
    motion_intensity: float | None = Field(default=None, ge=0.0, le=2.0)
    seed: int | None = Field(default=None, ge=0, le=2147483647)
    steps: int | None = Field(default=None, ge=1, le=100)
    guidance_scale: float | None = Field(default=None, ge=0.0, le=30.0)
    unload_after: bool = False


class VisualModelExecutionResponse(BaseModel):
    execution_id: str
    attempt_id: str
    scene_id: str
    model_id: str
    generation_mode: str
    runtime_session_id: str | None = None
    precision: str | None = None
    strategy: str | None = None
    gpu_indices: list[int] = Field(default_factory=list)
    vram_reserved_mb: int = 0
    load_time_seconds: float | None = None
    inference_time_seconds: float | None = None
    status: str
    used_as_fallback: bool = False
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class VisualGenerationAttemptResponse(BaseModel):
    attempt_id: str
    visual_job_id: str
    scene_id: str
    project_id: str
    worker_task_id: str | None = None
    stage: str
    generation_mode: str
    requested_model_id: str | None = None
    actual_model_id: str | None = None
    used_fallback: bool = False
    fallback_reason: str | None = None
    fallback_history: list[dict[str, Any]] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    status: str
    progress_percent: float = 0.0
    output_scene_asset_id: str | None = None
    output_asset: SceneAssetResponse | None = None
    error_code: str | None = None
    error_message: str | None = None
    executions: list[VisualModelExecutionResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class VisualGenerationJobResponse(BaseModel):
    visual_job_id: str
    project_id: str
    script_id: str
    production_job_id: str | None = None
    runtime_session_id: str | None = None
    job_scope: str
    generation_mode: str
    execution_mode: str
    model_id: str | None = None
    fallback_model_ids: list[str] = Field(default_factory=list)
    allow_fallback: bool = True
    allow_mode_fallback: bool = False
    generation_settings: dict[str, Any] = Field(default_factory=dict)
    status: str
    progress: float = 0.0
    total_scenes: int = 0
    completed_scenes: int = 0
    failed_scenes: int = 0
    cancel_requested: bool = False
    error_message: str | None = None
    attempts: list[VisualGenerationAttemptResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class VisualSceneAttemptsResponse(BaseModel):
    project_id: str
    scene_id: str
    attempts: list[VisualGenerationAttemptResponse] = Field(default_factory=list)


class VisualAssetsListResponse(BaseModel):
    project_id: str
    reference_images: list[SceneAssetResponse] = Field(default_factory=list)
    video_clips: list[SceneAssetResponse] = Field(default_factory=list)


class SelectClipRequest(BaseModel):
    scene_asset_id: str = Field(..., min_length=1, max_length=64)


class VisualFallbackConfigUpdateRequest(BaseModel):
    task_key: Literal["image_generation", "image_to_video", "text_to_video"]
    primary_model_id: str = Field(..., min_length=1, max_length=128)
    fallback_model_ids: list[str] = Field(default_factory=list, max_length=5)
    auto_fallback_enabled: bool = True


class VisualFallbackHistoryResponse(BaseModel):
    project_id: str
    configs: list[dict[str, Any]] = Field(default_factory=list)
    fallback_events: list[VisualGenerationAttemptResponse] = Field(default_factory=list)


class VisualManifestResponse(BaseModel):
    project_id: str
    script_id: str | None = None
    manifest_version: str
    generated_at: str
    total_scenes: int
    completed_video_scenes: int
    scenes: list[dict[str, Any]] = Field(default_factory=list)
