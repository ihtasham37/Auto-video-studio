"""Core schemas, enums, and validation helpers for the Phase 6 GPU & AI Model Manager."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ModelCategory(str, Enum):
    """Supported AI model functional categories."""

    TEXT_LLM = "text_llm"
    IMAGE_GENERATION = "image_generation"
    IMAGE_TO_VIDEO = "image_to_video"
    TEXT_TO_VIDEO = "text_to_video"
    AUDIO_GENERATION = "audio_generation"
    TEXT_TO_SPEECH = "text_to_speech"
    VIDEO_UPSCALING = "video_upscaling"
    VIDEO_ENHANCEMENT = "video_enhancement"


CATEGORY_CACHE_DIR_MAP: dict[ModelCategory, str] = {
    ModelCategory.TEXT_LLM: "text",
    ModelCategory.IMAGE_GENERATION: "image",
    ModelCategory.IMAGE_TO_VIDEO: "video",
    ModelCategory.TEXT_TO_VIDEO: "video",
    ModelCategory.AUDIO_GENERATION: "audio",
    ModelCategory.TEXT_TO_SPEECH: "speech",
    ModelCategory.VIDEO_UPSCALING: "upscaling",
    ModelCategory.VIDEO_ENHANCEMENT: "enhancement",
}


class PrecisionMode(str, Enum):
    """Supported numeric precision / quantization modes."""

    FP32 = "fp32"
    FP16 = "fp16"
    BF16 = "bf16"
    FP8 = "fp8"
    INT8 = "int8"
    INT4 = "int4"


class ModelCompatibilityStatus(str, Enum):
    """Granular hardware and software compatibility verdict."""

    COMPATIBLE = "compatible"
    COMPATIBLE_WITH_OPTIMIZATION = "compatible_with_optimization"
    INSUFFICIENT_VRAM = "insufficient_vram"
    INSUFFICIENT_RAM = "insufficient_ram"
    INSUFFICIENT_DISK = "insufficient_disk"
    UNSUPPORTED_GPU = "unsupported_gpu"
    MISSING_DEPENDENCIES = "missing_dependencies"
    UNKNOWN_COMPATIBILITY = "unknown_compatibility"


class ModelOperationType(str, Enum):
    """Strictly allowlisted operations executable by backend local mode or remote worker."""

    DOWNLOAD_MODEL = "download_model"
    INSTALL_DEPENDENCIES = "install_dependencies"
    VALIDATE_MODEL = "validate_model"
    LOAD_MODEL = "load_model"
    UNLOAD_MODEL = "unload_model"
    RELOAD_MODEL = "reload_model"
    DELETE_CACHE = "delete_cache"
    HEALTH_CHECK = "health_check"
    HARDWARE_REFRESH = "hardware_refresh"


class ModelOperationStatus(str, Enum):
    """Lifecycle states for asynchronous model operations."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class ModelLoadStatus(str, Enum):
    """Runtime memory residency state for a model instance."""

    NOT_LOADED = "not_loaded"
    LOADING = "loading"
    LOADED = "loaded"
    UNLOADING = "unloading"
    ERROR = "error"
    DISCONNECTED = "disconnected"


class GPUAllocationStrategy(str, Enum):
    """Explicit strategy for assigning a model across GPU devices."""

    SINGLE_GPU = "single_gpu"
    MULTI_GPU_BALANCED = "multi_gpu_balanced"
    CPU_OFFLOAD = "cpu_offload"


class StoragePersistenceType(str, Enum):
    """Persistence classification for cached model weights."""

    PERSISTENT = "persistent"
    TEMPORARY_SESSION = "temporary_session"


_HF_REPO_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SAFE_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}$")


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_huggingface_repo_id(repo_id: str) -> str:
    """Validate and normalize a strict Hugging Face 'owner/repo' identifier.

    Rejects URLs (http/https/file), traversal sequences ('..'), backslashes, and whitespace.
    """
    cleaned = (repo_id or "").strip()
    if not cleaned:
        raise ValueError("Hugging Face repository ID must not be empty.")
    lowered = cleaned.lower()
    if (
        "://" in cleaned
        or lowered.startswith(("http:", "https:", "file:", "ftp:", "ssh:"))
        or "\\" in cleaned
        or ".." in cleaned
        or any(ch.isspace() for ch in cleaned)
    ):
        raise ValueError(
            "Invalid Hugging Face repository ID. Provide 'owner/model-name' without URLs or path traversal."
        )
    if not _HF_REPO_PATTERN.match(cleaned):
        raise ValueError(
            "Hugging Face repository ID must match 'owner/model-name' using alphanumeric, '.', '_', or '-' characters."
        )
    owner, name = cleaned.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValueError("Invalid Hugging Face repository owner or model name.")
    return cleaned


def validate_model_id(model_id: str) -> str:
    """Validate an internal stable model identifier."""
    cleaned = (model_id or "").strip()
    if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError("Invalid model identifier.")
    if not _SAFE_MODEL_ID_PATTERN.match(cleaned):
        raise ValueError(
            "Model ID must be 2-128 characters using letters, numbers, '.', '_', ':', or '-'."
        )
    return cleaned


@dataclass(slots=True)
class ModelDefinition:
    """Canonical specification for a built-in or user-registered AI model."""

    model_id: str
    display_name: str
    category: ModelCategory
    huggingface_repo: str
    description: str
    version: str = "main"
    disk_size_gb: float = 0.0
    min_vram_gb: float = 0.0
    recommended_vram_gb: float = 0.0
    min_system_ram_gb: float = 8.0
    supported_precisions: list[PrecisionMode] = field(
        default_factory=lambda: [PrecisionMode.FP16]
    )
    default_precision: PrecisionMode = PrecisionMode.FP16
    optimized_vram_gb: dict[str, float] = field(default_factory=dict)
    compute_capability_min: str | None = "7.0"
    supports_cpu_offload: bool = False
    supports_multi_gpu: bool = False
    requires_cuda: bool = True
    requires_hf_token: bool = False
    license_name: str = "See Hugging Face Model Card"
    license_url: str | None = None
    required_dependencies: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    specs_verified: bool = False
    estimated_specs: bool = True
    verification_note: str = ""
    is_builtin: bool = True
    created_at: str = field(default_factory=utcnow_iso)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["category"] = self.category.value
        payload["supported_precisions"] = [p.value for p in self.supported_precisions]
        payload["default_precision"] = self.default_precision.value
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModelDefinition":
        return cls(
            model_id=validate_model_id(str(data["model_id"])),
            display_name=str(data["display_name"]).strip(),
            category=ModelCategory(str(data["category"])),
            huggingface_repo=validate_huggingface_repo_id(str(data["huggingface_repo"])),
            description=str(data.get("description") or "").strip(),
            version=str(data.get("version") or "main").strip(),
            disk_size_gb=float(data.get("disk_size_gb") or 0.0),
            min_vram_gb=float(data.get("min_vram_gb") or 0.0),
            recommended_vram_gb=float(data.get("recommended_vram_gb") or 0.0),
            min_system_ram_gb=float(data.get("min_system_ram_gb") or 8.0),
            supported_precisions=[
                PrecisionMode(str(p))
                for p in (data.get("supported_precisions") or [PrecisionMode.FP16.value])
            ],
            default_precision=PrecisionMode(
                str(data.get("default_precision") or PrecisionMode.FP16.value)
            ),
            optimized_vram_gb={
                str(k): float(v) for k, v in (data.get("optimized_vram_gb") or {}).items()
            },
            compute_capability_min=(
                str(data["compute_capability_min"])
                if data.get("compute_capability_min") is not None
                else None
            ),
            supports_cpu_offload=bool(data.get("supports_cpu_offload", False)),
            supports_multi_gpu=bool(data.get("supports_multi_gpu", False)),
            requires_cuda=bool(data.get("requires_cuda", True)),
            requires_hf_token=bool(data.get("requires_hf_token", False)),
            license_name=str(data.get("license_name") or "See Hugging Face Model Card"),
            license_url=(str(data["license_url"]) if data.get("license_url") else None),
            required_dependencies=[str(d) for d in (data.get("required_dependencies") or [])],
            tags=[str(t) for t in (data.get("tags") or [])],
            specs_verified=bool(data.get("specs_verified", False)),
            estimated_specs=bool(data.get("estimated_specs", True)),
            verification_note=str(data.get("verification_note") or ""),
            is_builtin=bool(data.get("is_builtin", False)),
            created_at=str(data.get("created_at") or utcnow_iso()),
        )


@dataclass(frozen=True, slots=True)
class GPUDeviceSnapshotInfo:
    """Normalized per-GPU hardware capability view used by compatibility and allocation."""

    index: int
    name: str
    total_vram_mb: int | None = None
    used_vram_mb: int | None = None
    available_vram_mb: int | None = None
    uuid: str | None = None
    compute_capability: str | None = None
    utilization_percent: float | None = None
    reserved_vram_mb: int = 0

    @property
    def unreserved_available_vram_mb(self) -> int | None:
        base = self.available_vram_mb
        if base is None and self.total_vram_mb is not None:
            base = max(0, self.total_vram_mb - (self.used_vram_mb or 0))
        if base is None:
            return None
        return max(0, base - self.reserved_vram_mb)


@dataclass(frozen=True, slots=True)
class HardwareProfile:
    """Complete worker or local host hardware view for compatibility analysis."""

    gpus: list[GPUDeviceSnapshotInfo] = field(default_factory=list)
    cuda_available: bool = False
    cuda_version: str | None = None
    pytorch_version: str | None = None
    system_ram_total_mb: int | None = None
    system_ram_available_mb: int | None = None
    disk_total_mb: int | None = None
    disk_available_mb: int | None = None
    installed_packages: set[str] | None = None
    runtime_connected: bool = False
    provider: str = "none"


@dataclass(slots=True)
class CompatibilityReport:
    """Detailed compatibility outcome for a model against an active hardware profile."""

    model_id: str
    status: ModelCompatibilityStatus
    compatible: bool
    recommended_gpu_indices: list[int] = field(default_factory=list)
    recommended_precision: PrecisionMode | None = None
    recommended_strategy: GPUAllocationStrategy = GPUAllocationStrategy.SINGLE_GPU
    estimated_vram_required_gb: float = 0.0
    max_single_gpu_available_gb: float | None = None
    available_ram_gb: float | None = None
    available_disk_gb: float | None = None
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    optimization_options: list[str] = field(default_factory=list)
    missing_dependencies: list[str] = field(default_factory=list)
    specs_verified: bool = False
    verification_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["status"] = self.status.value
        payload["recommended_precision"] = (
            self.recommended_precision.value if self.recommended_precision else None
        )
        payload["recommended_strategy"] = self.recommended_strategy.value
        return payload


@dataclass(slots=True)
class CacheEntryInfo:
    """Tracked local/worker cached model artifact entry."""

    model_id: str
    category: ModelCategory
    huggingface_repo: str
    version: str
    local_path: str
    size_bytes: int
    checksum_sha256: str | None
    checksum_verified: bool
    is_complete: bool
    storage_persistence_type: StoragePersistenceType
    downloaded_at: str
    last_used_at: str
    file_count: int = 0
    partial_files: list[str] = field(default_factory=list)
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["category"] = self.category.value
        payload["storage_persistence_type"] = self.storage_persistence_type.value
        return payload


@dataclass(slots=True)
class GPUReservation:
    """Independent per-GPU VRAM reservation held while a model is loading or loaded."""

    reservation_id: str
    model_id: str
    gpu_index: int
    gpu_uuid: str | None
    reserved_vram_mb: int
    runtime_session_id: str | None
    strategy: GPUAllocationStrategy
    precision: PrecisionMode
    created_at: str = field(default_factory=utcnow_iso)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["strategy"] = self.strategy.value
        payload["precision"] = self.precision.value
        return payload


@dataclass(slots=True)
class LoadedModelRecord:
    """Lifecycle record for a model actively loaded in GPU/host memory."""

    instance_id: str
    model_id: str
    runtime_session_id: str | None
    load_status: ModelLoadStatus
    gpu_indices: list[int]
    precision: PrecisionMode
    strategy: GPUAllocationStrategy
    vram_consumed_mb: int
    load_time_seconds: float | None = None
    loaded_at: str = field(default_factory=utcnow_iso)
    last_health_check: str | None = None
    health_status: str = "unknown"
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["load_status"] = self.load_status.value
        payload["precision"] = self.precision.value
        payload["strategy"] = self.strategy.value
        return payload


@dataclass(slots=True)
class ModelHealthReport:
    """Health inspection snapshot for a loaded model instance."""

    model_id: str
    instance_id: str | None
    healthy: bool
    status: str
    checked_at: str
    gpu_indices: list[int] = field(default_factory=list)
    vram_consumed_mb: int = 0
    cache_present: bool = False
    runtime_connected: bool = False
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DownloadProgress:
    """Progress snapshot reported during model downloads."""

    model_id: str
    operation_id: str
    status: ModelOperationStatus
    progress_percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed_mbps: float | None = None
    current_file: str | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["status"] = self.status.value
        return payload
