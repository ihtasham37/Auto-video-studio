"""Pydantic v2 request and response schemas for Phase 6 GPU & AI Model Management."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from model_manager.schemas import (
    GPUAllocationStrategy,
    ModelCategory,
    ModelCompatibilityStatus,
    ModelLoadStatus,
    ModelOperationStatus,
    ModelOperationType,
    PrecisionMode,
    StoragePersistenceType,
    validate_huggingface_repo_id,
    validate_model_id,
)


class ModelDefinitionResponse(BaseModel):
    """Public metadata for a built-in or custom AI model (never includes credentials)."""

    model_id: str
    display_name: str
    category: ModelCategory
    huggingface_repo: str
    description: str
    version: str
    disk_size_gb: float
    min_vram_gb: float
    recommended_vram_gb: float
    min_system_ram_gb: float
    supported_precisions: list[PrecisionMode]
    default_precision: PrecisionMode
    optimized_vram_gb: dict[str, float] = Field(default_factory=dict)
    compute_capability_min: str | None = None
    supports_cpu_offload: bool = False
    supports_multi_gpu: bool = False
    requires_cuda: bool = True
    requires_hf_token: bool = False
    license_name: str
    license_url: str | None = None
    required_dependencies: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    specs_verified: bool = False
    estimated_specs: bool = True
    verification_note: str = ""
    is_builtin: bool = True
    created_at: str


class ModelCompatibilityResponse(BaseModel):
    """Per-GPU compatibility analysis for a model against the active runtime hardware."""

    model_id: str
    status: ModelCompatibilityStatus
    compatible: bool
    recommended_gpu_indices: list[int] = Field(default_factory=list)
    recommended_precision: PrecisionMode | None = None
    recommended_strategy: GPUAllocationStrategy = GPUAllocationStrategy.SINGLE_GPU
    estimated_vram_required_gb: float = 0.0
    max_single_gpu_available_gb: float | None = None
    available_ram_gb: float | None = None
    available_disk_gb: float | None = None
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    optimization_options: list[str] = Field(default_factory=list)
    missing_dependencies: list[str] = Field(default_factory=list)
    specs_verified: bool = False
    verification_note: str = ""


class ModelCacheEntryResponse(BaseModel):
    """Cached model artifact record."""

    model_id: str
    runtime_session_id: str
    category: ModelCategory
    huggingface_repo: str
    version: str
    local_path: str
    size_bytes: int
    file_count: int = 0
    checksum_sha256: str | None = None
    checksum_verified: bool = False
    is_complete: bool = False
    storage_persistence_type: StoragePersistenceType
    partial_files: list[str] = Field(default_factory=list)
    error_message: str | None = None
    downloaded_at: datetime
    last_used_at: datetime


class LoadedModelInstanceResponse(BaseModel):
    """Runtime residency metadata for a loaded model."""

    instance_id: str
    model_id: str
    runtime_session_id: str
    load_status: ModelLoadStatus
    gpu_indices: list[int] = Field(default_factory=list)
    precision: PrecisionMode
    strategy: GPUAllocationStrategy
    vram_consumed_mb: int = 0
    load_time_seconds: float | None = None
    health_status: str = "unknown"
    error_message: str | None = None
    loaded_at: datetime
    last_health_check: datetime | None = None


class ModelCatalogItemResponse(BaseModel):
    """Unified catalog row combining definition, compatibility, cache, and residency."""

    model: ModelDefinitionResponse
    compatibility: ModelCompatibilityResponse
    cache_entry: ModelCacheEntryResponse | None = None
    loaded_instance: LoadedModelInstanceResponse | None = None


class ModelListResponse(BaseModel):
    """Catalog response with aggregate summary counts."""

    items: list[ModelCatalogItemResponse]
    total: int
    downloaded_count: int
    loaded_count: int
    active_runtime_session_id: str | None = None
    runtime_connected: bool = False
    provider: str = "none"


class ModelRegisterRequest(BaseModel):
    """Request to register a custom Hugging Face model in the studio registry."""

    model_id: str = Field(..., min_length=2, max_length=128)
    display_name: str = Field(..., min_length=2, max_length=160)
    category: ModelCategory
    huggingface_repo: str = Field(..., min_length=3, max_length=255)
    description: str = Field(default="", max_length=1000)
    version: str = Field(default="main", min_length=1, max_length=64)
    disk_size_gb: float = Field(default=4.0, ge=0.0, le=2000.0)
    min_vram_gb: float = Field(default=4.0, ge=0.0, le=512.0)
    recommended_vram_gb: float = Field(default=8.0, ge=0.0, le=512.0)
    min_system_ram_gb: float = Field(default=8.0, ge=1.0, le=1024.0)
    supported_precisions: list[PrecisionMode] = Field(
        default_factory=lambda: [PrecisionMode.FP16]
    )
    default_precision: PrecisionMode = PrecisionMode.FP16
    compute_capability_min: str | None = Field(default="7.0", max_length=16)
    supports_cpu_offload: bool = False
    supports_multi_gpu: bool = False
    requires_cuda: bool = True
    requires_hf_token: bool = False
    license_name: str = Field(default="Custom / See Hugging Face Model Card", max_length=160)
    required_dependencies: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    verification_note: str = Field(
        default="User-registered custom model; hardware requirements are user-supplied estimates.",
        max_length=500,
    )

    @field_validator("model_id")
    @classmethod
    def check_model_id(cls, value: str) -> str:
        return validate_model_id(value)

    @field_validator("huggingface_repo")
    @classmethod
    def check_repo(cls, value: str) -> str:
        return validate_huggingface_repo_id(value)


class ModelDownloadRequest(BaseModel):
    """Request to download model weights onto the active GPU runtime or local cache."""

    version: str | None = Field(default=None, max_length=64)


class ModelLoadRequest(BaseModel):
    """Request to load a downloaded model onto a target GPU or balanced strategy."""

    gpu_index: int | None = Field(default=None, ge=0)
    precision: PrecisionMode | None = None
    strategy: GPUAllocationStrategy | None = None
    allow_cpu_offload: bool = True


class ModelOperationResponse(BaseModel):
    """Operation tracking record for downloads, loads, unloads, validation, and cache deletions."""

    operation_id: str
    model_id: str
    operation_type: ModelOperationType
    runtime_session_id: str | None = None
    execution_target: str
    status: ModelOperationStatus
    progress_percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed_mbps: float | None = None
    cancel_requested: bool = False
    parameters: dict[str, Any] = Field(default_factory=dict)
    result_payload: dict[str, Any] = Field(default_factory=dict)
    message: str = ""
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class ModelOperationListResponse(BaseModel):
    """List of recent/active model operations."""

    operations: list[ModelOperationResponse]
    active_count: int


class ModelHealthResponse(BaseModel):
    """Health report for a model instance."""

    model_id: str
    instance_id: str | None = None
    healthy: bool
    status: str
    checked_at: str
    gpu_indices: list[int] = Field(default_factory=list)
    vram_consumed_mb: int = 0
    cache_present: bool = False
    runtime_connected: bool = False
    issues: list[str] = Field(default_factory=list)


class GPUReservationResponse(BaseModel):
    """Independent per-GPU VRAM reservation."""

    reservation_id: str
    model_id: str
    runtime_session_id: str
    gpu_index: int
    gpu_uuid: str | None = None
    reserved_vram_mb: int
    strategy: GPUAllocationStrategy
    precision: PrecisionMode
    created_at: datetime


class GPUDeviceMonitorItem(BaseModel):
    """Detailed per-GPU device status including reservations and loaded models."""

    index: int
    name: str
    uuid: str | None = None
    compute_capability: str | None = None
    utilization_percent: float | None = None
    total_vram_mb: int | None = None
    used_vram_mb: int | None = None
    available_vram_mb: int | None = None
    reserved_vram_mb: int = 0
    unreserved_available_vram_mb: int | None = None
    loaded_models: list[LoadedModelInstanceResponse] = Field(default_factory=list)


class GPUDevicesResponse(BaseModel):
    """Detected GPU hardware across the active runtime session or local host."""

    runtime_connected: bool
    provider: str
    active_session_id: str | None = None
    cuda_available: bool
    cuda_version: str | None = None
    pytorch_version: str | None = None
    system_ram_total_mb: int | None = None
    system_ram_available_mb: int | None = None
    disk_total_mb: int | None = None
    disk_available_mb: int | None = None
    devices: list[GPUDeviceMonitorItem]


class GPUResourcesResponse(BaseModel):
    """Live per-GPU allocations, reservations, and loaded model instances."""

    active_session_id: str | None = None
    runtime_connected: bool
    provider: str
    devices: list[GPUDeviceMonitorItem]
    reservations: list[GPUReservationResponse]
    loaded_models: list[LoadedModelInstanceResponse]


class ModelCacheSummaryResponse(BaseModel):
    """Cache directory summary and tracked cached model entries."""

    cache_dir: str
    persistence_type: StoragePersistenceType
    runtime_session_id: str
    runtime_connected: bool
    cached_models_count: int
    complete_models_count: int
    incomplete_models_count: int
    total_cached_bytes: int
    disk_total_mb: int | None = None
    disk_available_mb: int | None = None
    entries: list[ModelCacheEntryResponse]


class ModelCacheDeleteResponse(BaseModel):
    """Outcome of deleting or scheduling cache removal for a model."""

    model_id: str
    deleted: bool
    operation: ModelOperationResponse | None = None
    message: str


class FallbackConfigItem(BaseModel):
    """Ordered fallback configuration for a task/category."""

    task_key: str = Field(..., min_length=2, max_length=64)
    category: ModelCategory
    primary_model_id: str = Field(..., min_length=2, max_length=128)
    fallback_model_ids: list[str] = Field(default_factory=list)
    auto_fallback_enabled: bool = True
    updated_at: str | None = None


class FallbackCandidateEvaluationResponse(BaseModel):
    model_id: str
    role: str
    compatible: bool
    compatibility_status: ModelCompatibilityStatus
    cached: bool
    reason: str


class FallbackResolutionResponse(BaseModel):
    task_key: str
    category: ModelCategory
    selected_model_id: str | None = None
    used_fallback: bool = False
    fallback_reason: str | None = None
    evaluations: list[FallbackCandidateEvaluationResponse] = Field(default_factory=list)


class FallbackListResponse(BaseModel):
    configs: list[FallbackConfigItem]
    resolutions: list[FallbackResolutionResponse] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Worker-Authenticated Internal Endpoints (Bearer session_token)
# ---------------------------------------------------------------------------


class WorkerPendingOperationItem(BaseModel):
    operation_id: str
    model_id: str
    operation_type: ModelOperationType
    runtime_session_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    model_definition: dict[str, Any] | None = None


class WorkerPendingOperationsResponse(BaseModel):
    session_id: str
    operations: list[WorkerPendingOperationItem] = Field(default_factory=list)
    cancel_operation_ids: list[str] = Field(default_factory=list)


class WorkerOperationReportRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=64)
    status: ModelOperationStatus
    progress_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    downloaded_bytes: int = Field(default=0, ge=0)
    total_bytes: int | None = Field(default=None, ge=0)
    speed_mbps: float | None = Field(default=None, ge=0.0)
    message: str = Field(default="", max_length=1000)
    error_message: str | None = Field(default=None, max_length=2000)
    result: dict[str, Any] = Field(default_factory=dict)


class WorkerStateSyncRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=64)
    cache_dir: str | None = Field(default=None, max_length=512)
    persistence_type: StoragePersistenceType = StoragePersistenceType.TEMPORARY_SESSION
    cache_entries: list[dict[str, Any]] = Field(default_factory=list)
    loaded_models: list[dict[str, Any]] = Field(default_factory=list)
    reservations: list[dict[str, Any]] = Field(default_factory=list)
    hardware: dict[str, Any] | None = None
