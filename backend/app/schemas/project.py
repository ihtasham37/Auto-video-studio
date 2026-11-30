"""Project, production stage, asset, job history, checkpoint, and recovery Pydantic schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

CANONICAL_PRODUCTION_STAGES: tuple[tuple[int, str], ...] = (
    (1, "Research"),
    (2, "Script"),
    (3, "Voice"),
    (4, "Scene planning"),
    (5, "Visual generation"),
    (6, "Video editing"),
    (7, "Thumbnail"),
    (8, "Export"),
)


class ProductionMode(str, Enum):
    """Locked production modes for DocuStudio_AI projects.

    Once a project is created, its production mode is permanently locked and
    agents must never automatically switch modes.
    """

    AI_VIDEO = "ai_video"
    AI_CINEMATIC = "ai_cinematic"
    STOCK_VIDEO = "stock_video"
    HYBRID = "hybrid"


class AspectRatio(str, Enum):
    """Supported video aspect ratios."""

    LANDSCAPE_16_9 = "16:9"
    VERTICAL_9_16 = "9:16"


class ProjectLifecycleState(str, Enum):
    """High-level project lifecycle states."""

    DRAFT = "draft"
    CONFIGURED = "configured"
    IN_PROGRESS = "in_progress"
    RECOVERABLE = "recoverable"
    COMPLETED = "completed"
    FAILED = "failed"


class StageStatus(str, Enum):
    """Lifecycle states for individual production stages."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    FAILED = "failed"
    SKIPPED = "skipped"


class JobStatus(str, Enum):
    """Lifecycle states for production jobs."""

    QUEUED = "queued"
    RUNNING = "running"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AssetType(str, Enum):
    """Allowed documentary project asset categories."""

    SCRIPT = "script"
    AUDIO = "audio"
    IMAGE = "image"
    VIDEO = "video"
    THUMBNAIL = "thumbnail"
    SUBTITLE = "subtitle"
    EXPORT = "export"
    LOG = "log"


class ProjectConfig(BaseModel):
    """Configuration parameters bound to a DocuStudio_AI project."""

    production_mode: ProductionMode
    mode_locked: bool = Field(
        default=True,
        description="Production mode is permanently locked after project creation.",
    )
    aspect_ratio: AspectRatio = AspectRatio.LANDSCAPE_16_9
    target_duration_minutes: int = Field(default=8, ge=1, le=120)
    language: str = Field(default="en", min_length=2, max_length=12)
    voice_profile: str = Field(default="documentary_neutral", min_length=1, max_length=64)
    auto_checkpoint_recovery: bool = True

    @model_validator(mode="after")
    def enforce_mode_lock(self) -> "ProjectConfig":
        if not self.mode_locked:
            raise ValueError("production_mode must remain locked (mode_locked=True).")
        return self


class ProjectCreateRequest(BaseModel):
    """Input payload for POST /api/v1/projects (supports both Phase 5 fields and Phase 1 config shape)."""

    project_name: str = Field(..., min_length=3, max_length=160)
    description: str = Field(default="", max_length=2000)
    youtube_channel: str = Field(default="Main Channel", min_length=1, max_length=120)
    production_mode: ProductionMode = ProductionMode.AI_CINEMATIC
    mode_locked: bool = True
    video_type: str = Field(default="Documentary", min_length=1, max_length=80)
    video_style: str = Field(default="Atmospheric Realism", min_length=1, max_length=80)
    resolution: str = Field(default="1080p", min_length=2, max_length=24)
    duration: int = Field(default=8, ge=1, le=120)
    aspect_ratio: AspectRatio = AspectRatio.LANDSCAPE_16_9
    motion_style: str = Field(default="cinematic", min_length=1, max_length=32)
    voice_settings: dict[str, Any] = Field(default_factory=lambda: {"voice_profile": "documentary_neutral"})
    subtitle_settings: dict[str, Any] = Field(default_factory=lambda: {"preference": "srt_sidecar"})
    music_settings: dict[str, Any] = Field(default_factory=lambda: {"preference": "ambient_underscore"})
    auto_checkpoint_recovery: bool = True

    @model_validator(mode="before")
    @classmethod
    def adapt_legacy_shape(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        if "project_name" not in normalized and "title" in normalized:
            normalized["project_name"] = normalized["title"]
        if not normalized.get("description") and normalized.get("topic"):
            normalized["description"] = normalized["topic"]
        cfg = normalized.get("config")
        if isinstance(cfg, dict):
            normalized.setdefault("production_mode", cfg.get("production_mode", ProductionMode.AI_CINEMATIC))
            normalized.setdefault("mode_locked", cfg.get("mode_locked", True))
            normalized.setdefault("aspect_ratio", cfg.get("aspect_ratio", AspectRatio.LANDSCAPE_16_9))
            normalized.setdefault("duration", cfg.get("target_duration_minutes", 8))
            normalized.setdefault("auto_checkpoint_recovery", cfg.get("auto_checkpoint_recovery", True))
            if "voice_settings" not in normalized and cfg.get("voice_profile"):
                normalized["voice_settings"] = {"voice_profile": cfg["voice_profile"]}
        return normalized

    @model_validator(mode="after")
    def enforce_mode_lock(self) -> "ProjectCreateRequest":
        if not self.mode_locked:
            raise ValueError("production_mode must remain locked (mode_locked=True).")
        return self


class ProjectUpdateRequest(BaseModel):
    """Partial update payload for PATCH /api/v1/projects/{project_id}."""

    project_name: str | None = Field(default=None, min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    youtube_channel: str | None = Field(default=None, min_length=1, max_length=120)
    production_mode: ProductionMode | None = None
    mode_locked: bool | None = None
    video_type: str | None = Field(default=None, min_length=1, max_length=80)
    video_style: str | None = Field(default=None, min_length=1, max_length=80)
    resolution: str | None = Field(default=None, min_length=2, max_length=24)
    duration: int | None = Field(default=None, ge=1, le=120)
    aspect_ratio: AspectRatio | None = None
    motion_style: str | None = Field(default=None, min_length=1, max_length=32)
    voice_settings: dict[str, Any] | None = None
    subtitle_settings: dict[str, Any] | None = None
    music_settings: dict[str, Any] | None = None
    auto_checkpoint_recovery: bool | None = None
    project_status: ProjectLifecycleState | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    current_stage: str | None = Field(default=None, max_length=64)
    last_error: str | None = Field(default=None, max_length=1000)


class ProjectStageResponse(BaseModel):
    """Single stage progress record within a documentary project."""

    stage_id: str
    project_id: str
    stage_name: str
    stage_status: StageStatus
    stage_order: int
    progress: int = Field(ge=0, le=100)
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ProductionJobResponse(BaseModel):
    """Execution job record within project history."""

    job_id: str
    project_id: str
    job_type: str
    status: JobStatus
    progress: int = Field(ge=0, le=100)
    current_stage: str | None = None
    runtime_session_id: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    error_message: str | None = None


class ProjectAssetResponse(BaseModel):
    """Asset metadata record (exposes relative storage reference, never host disk paths)."""

    asset_id: str
    project_id: str
    stage_id: str | None = None
    filename: str
    asset_type: AssetType
    storage_path: str
    file_size: int = Field(ge=0)
    mime_type: str
    checksum: str
    exists_on_disk: bool = True
    checksum_valid: bool = True
    created_at: datetime


class CheckpointResponse(BaseModel):
    """Persisted checkpoint metadata and validated state snapshot."""

    checkpoint_id: str
    project_id: str
    job_id: str | None = None
    checkpoint_name: str
    stage_name: str
    stage_order: int
    progress: int = Field(ge=0, le=100)
    state_data: dict[str, Any]
    is_valid: bool = True
    created_at: datetime


class RecoveryPlanResponse(BaseModel):
    """Recovery diagnostic report identifying resume point and asset integrity."""

    project_id: str
    recoverable: bool
    latest_checkpoint_id: str | None = None
    latest_checkpoint_name: str | None = None
    latest_checkpoint_at: datetime | None = None
    completed_stages: list[str] = Field(default_factory=list)
    resume_from_stage: str | None = None
    resume_from_stage_order: int | None = None
    verified_asset_count: int = 0
    missing_assets: list[str] = Field(default_factory=list)
    corrupted_assets: list[str] = Field(default_factory=list)
    diagnostic_message: str


class Project(BaseModel):
    """Canonical Project contract preserving Phase 1 fields and adding Phase 5 persistence fields."""

    id: str
    project_id: str
    project_name: str
    title: str
    description: str = ""
    youtube_channel: str = ""
    production_mode: ProductionMode
    mode_locked: bool = True
    video_type: str = "Documentary"
    video_style: str = "Atmospheric Realism"
    resolution: str = "1080p"
    duration: int = 8
    aspect_ratio: AspectRatio = AspectRatio.LANDSCAPE_16_9
    motion_style: str = "cinematic"
    voice_settings: dict[str, Any] = Field(default_factory=dict)
    subtitle_settings: dict[str, Any] = Field(default_factory=dict)
    music_settings: dict[str, Any] = Field(default_factory=dict)
    auto_checkpoint_recovery: bool = True
    status: ProjectLifecycleState = ProjectLifecycleState.CONFIGURED
    project_status: ProjectLifecycleState = ProjectLifecycleState.CONFIGURED
    progress: int = 0
    current_stage: str | None = None
    completed_stages: list[str] = Field(default_factory=list)
    last_error: str | None = None
    asset_count: int = 0
    checkpoint_count: int = 0
    storage_usage_bytes: int = 0
    latest_checkpoint_id: str | None = None
    latest_checkpoint_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_opened_at: datetime | None = None


class ProjectDetailResponse(BaseModel):
    """Complete project workspace detail with stages, assets, execution history, and checkpoints."""

    project: Project
    stages: list[ProjectStageResponse] = Field(default_factory=list)
    assets: list[ProjectAssetResponse] = Field(default_factory=list)
    history: list[ProductionJobResponse] = Field(default_factory=list)
    checkpoints: list[CheckpointResponse] = Field(default_factory=list)
    recovery: RecoveryPlanResponse


class ProjectListResponse(BaseModel):
    """Paginated listing response for GET /api/v1/projects."""

    items: list[Project] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0


class ProjectAssetsListResponse(BaseModel):
    """Asset inventory and integrity status for a project."""

    project_id: str
    assets: list[ProjectAssetResponse] = Field(default_factory=list)
    total_size_bytes: int = 0
    missing_count: int = 0
    corrupted_count: int = 0


class ProjectHistoryResponse(BaseModel):
    """Job execution and stage timeline history for a project."""

    project_id: str
    jobs: list[ProductionJobResponse] = Field(default_factory=list)
    stages: list[ProjectStageResponse] = Field(default_factory=list)


class ProjectProgressResponse(BaseModel):
    """Real-time stage progress and recovery readiness for a project."""

    project_id: str
    project_status: ProjectLifecycleState
    progress: int = Field(ge=0, le=100)
    current_stage: str | None = None
    completed_stages: list[str] = Field(default_factory=list)
    stages: list[ProjectStageResponse] = Field(default_factory=list)
    latest_checkpoint: CheckpointResponse | None = None
    recovery: RecoveryPlanResponse


class CheckpointCreateRequest(BaseModel):
    """Input payload for manual checkpoint creation."""

    checkpoint_name: str | None = Field(default=None, max_length=160)
    stage_name: str | None = Field(default=None, max_length=64)
    progress: int | None = Field(default=None, ge=0, le=100)
    runtime_session_id: str | None = Field(default=None, max_length=64)


class ProjectResumeRequest(BaseModel):
    """Input payload for POST /api/v1/projects/{project_id}/resume."""

    checkpoint_id: str | None = Field(default=None, max_length=64)
    runtime_session_id: str | None = Field(default=None, max_length=64)


class ProjectResumeResponse(BaseModel):
    """Result of restoring a checkpoint and queuing/resuming from the next incomplete stage."""

    project: Project
    job: ProductionJobResponse
    restored_checkpoint: CheckpointResponse | None = None
    recovery: RecoveryPlanResponse
    resumed_from_stage: str | None = None


class ProjectDeleteResponse(BaseModel):
    """Confirmation after transactional DB and filesystem deletion."""

    project_id: str
    deleted: bool
    files_removed: bool


class StorageSummaryResponse(BaseModel):
    """Aggregate project storage usage metrics."""

    storage_backend: str
    storage_available: bool
    project_count: int
    total_assets: int
    total_checkpoints: int
    total_usage_bytes: int
