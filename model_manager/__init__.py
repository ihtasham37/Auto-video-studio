"""DocuStudio_AI Phase 6 GPU & AI Model Management package."""

from model_manager.cache import ModelCacheManager
from model_manager.catalog import get_builtin_model_definitions
from model_manager.compatibility import ModelCompatibilityAnalyzer
from model_manager.downloader import (
    DownloadCancelledError,
    DuplicateDownloadError,
    InsufficientDiskSpaceError,
    ModelDownloadManager,
)
from model_manager.fallback import (
    DEFAULT_FALLBACK_CONFIGS,
    FallbackCandidateEvaluation,
    FallbackConfigRecord,
    FallbackResolutionResult,
    ModelFallbackManager,
)
from model_manager.health import ModelHealthMonitor
from model_manager.lifecycle import ModelLifecycleManager
from model_manager.registry import ModelRegistry
from model_manager.resource_manager import GPUAllocationError, GPUResourceManager
from model_manager.schemas import (
    CacheEntryInfo,
    CompatibilityReport,
    DownloadProgress,
    GPUAllocationStrategy,
    GPUDeviceSnapshotInfo,
    GPUReservation,
    HardwareProfile,
    LoadedModelRecord,
    ModelCategory,
    ModelCompatibilityStatus,
    ModelDefinition,
    ModelHealthReport,
    ModelLoadStatus,
    ModelOperationStatus,
    ModelOperationType,
    PrecisionMode,
    StoragePersistenceType,
    validate_huggingface_repo_id,
    validate_model_id,
)

__all__ = [
    "CacheEntryInfo",
    "CompatibilityReport",
    "DEFAULT_FALLBACK_CONFIGS",
    "DownloadCancelledError",
    "DownloadProgress",
    "DuplicateDownloadError",
    "FallbackCandidateEvaluation",
    "FallbackConfigRecord",
    "FallbackResolutionResult",
    "GPUAllocationError",
    "GPUAllocationStrategy",
    "GPUDeviceSnapshotInfo",
    "GPUReservation",
    "GPUResourceManager",
    "HardwareProfile",
    "InsufficientDiskSpaceError",
    "LoadedModelRecord",
    "ModelCacheManager",
    "ModelCategory",
    "ModelCompatibilityAnalyzer",
    "ModelCompatibilityStatus",
    "ModelDefinition",
    "ModelDownloadManager",
    "ModelFallbackManager",
    "ModelHealthMonitor",
    "ModelHealthReport",
    "ModelLifecycleManager",
    "ModelLoadStatus",
    "ModelOperationStatus",
    "ModelOperationType",
    "ModelRegistry",
    "PrecisionMode",
    "StoragePersistenceType",
    "get_builtin_model_definitions",
    "validate_huggingface_repo_id",
    "validate_model_id",
]
