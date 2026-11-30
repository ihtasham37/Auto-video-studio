"""Phase 6 Model Management, GPU Resource Allocation, Cache, and Worker Dispatch Service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import status as http_status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT, Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.models import (
    CustomModelModel,
    GPUResourceReservationModel,
    LoadedModelInstanceModel,
    ModelCacheEntryModel,
    ModelFallbackConfigModel,
    ModelOperationModel,
)
from app.schemas.models import (
    FallbackCandidateEvaluationResponse,
    FallbackConfigItem,
    FallbackListResponse,
    FallbackResolutionResponse,
    GPUDeviceMonitorItem,
    GPUDevicesResponse,
    GPUReservationResponse,
    GPUResourcesResponse,
    LoadedModelInstanceResponse,
    ModelCacheDeleteResponse,
    ModelCacheEntryResponse,
    ModelCacheSummaryResponse,
    ModelCatalogItemResponse,
    ModelCompatibilityResponse,
    ModelDefinitionResponse,
    ModelDownloadRequest,
    ModelHealthResponse,
    ModelListResponse,
    ModelLoadRequest,
    ModelOperationListResponse,
    ModelOperationResponse,
    ModelRegisterRequest,
    WorkerOperationReportRequest,
    WorkerPendingOperationItem,
    WorkerPendingOperationsResponse,
    WorkerStateSyncRequest,
)
from app.schemas.runtime import RuntimeProvider, RuntimeStatus
from app.services.runtime_service import RuntimeService
from model_manager import (
    DEFAULT_FALLBACK_CONFIGS,
    FallbackConfigRecord,
    GPUAllocationStrategy,
    GPUDeviceSnapshotInfo,
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelDefinition,
    ModelDownloadManager,
    ModelFallbackManager,
    ModelLifecycleManager,
    ModelLoadStatus,
    ModelOperationStatus,
    ModelOperationType,
    ModelRegistry,
    PrecisionMode,
    StoragePersistenceType,
)
from model_manager.resource_manager import GPUResourceManager
from runtime_worker.hardware import inspect_hardware

logger = get_logger("docustudio.model_service")

LOCAL_SESSION_ID = "local"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(value: Any, fallback: datetime | None = None) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return fallback or _utcnow()


def _resolve_cache_dir(settings: Settings) -> Path:
    raw = Path(settings.model_cache_dir)
    return raw if raw.is_absolute() else (REPO_ROOT / raw).resolve()


class ModelManagementService:
    """Coordinates SQLite persistence, hardware compatibility, GPU reservations, and worker ops."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        runtime_service: RuntimeService | None = None,
        download_fetcher: Any | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._runtime_service = runtime_service or RuntimeService(settings)
        self._compat = ModelCompatibilityAnalyzer()
        self._cache_mgr = ModelCacheManager(
            _resolve_cache_dir(settings),
            persistence_type=settings.model_cache_persistence,
        )
        self._registry = self._build_registry()
        self._downloader = ModelDownloadManager(self._cache_mgr, fetcher=download_fetcher)
        self._resources = GPUResourceManager()
        self._lifecycle = ModelLifecycleManager(
            registry=self._registry,
            cache_manager=self._cache_mgr,
            resource_manager=self._resources,
            compatibility_analyzer=self._compat,
        )
        self._fallback = self._build_fallback_manager()

    def _build_registry(self) -> ModelRegistry:
        custom_rows = list(self._db.scalars(select(CustomModelModel)).all())
        custom_defs: list[ModelDefinition] = []
        for row in custom_rows:
            custom_defs.append(
                ModelDefinition(
                    model_id=row.model_id,
                    display_name=row.display_name,
                    category=ModelCategory(row.category),
                    huggingface_repo=row.huggingface_repo,
                    description=row.description,
                    version=row.version,
                    disk_size_gb=row.disk_size_gb,
                    min_vram_gb=row.min_vram_gb,
                    recommended_vram_gb=row.recommended_vram_gb,
                    min_system_ram_gb=row.min_system_ram_gb,
                    supported_precisions=[PrecisionMode(p) for p in (row.supported_precisions or ["fp16"])],
                    default_precision=PrecisionMode(row.default_precision),
                    optimized_vram_gb=dict(row.optimized_vram_gb or {}),
                    compute_capability_min=row.compute_capability_min,
                    supports_cpu_offload=row.supports_cpu_offload,
                    supports_multi_gpu=row.supports_multi_gpu,
                    requires_cuda=row.requires_cuda,
                    requires_hf_token=row.requires_hf_token,
                    license_name=row.license_name,
                    license_url=row.license_url,
                    required_dependencies=list(row.required_dependencies or []),
                    tags=list(row.tags or []),
                    specs_verified=row.specs_verified,
                    estimated_specs=row.estimated_specs,
                    verification_note=row.verification_note,
                    is_builtin=False,
                    created_at=row.created_at.isoformat(),
                )
            )
        return ModelRegistry(custom_models=custom_defs)

    def _build_fallback_manager(self) -> ModelFallbackManager:
        mgr = ModelFallbackManager(self._registry, self._cache_mgr, self._compat)
        rows = list(self._db.scalars(select(ModelFallbackConfigModel)).all())
        if not rows:
            for default_cfg in DEFAULT_FALLBACK_CONFIGS:
                self._db.add(
                    ModelFallbackConfigModel(
                        task_key=default_cfg.task_key,
                        category=default_cfg.category.value,
                        primary_model_id=default_cfg.primary_model_id,
                        fallback_model_ids=list(default_cfg.fallback_model_ids),
                        auto_fallback_enabled=default_cfg.auto_fallback_enabled,
                    )
                )
            self._db.flush()
            rows = list(self._db.scalars(select(ModelFallbackConfigModel)).all())

        for row in rows:
            if self._registry.get(row.primary_model_id) is None:
                continue
            valid_fallbacks = [
                fid for fid in (row.fallback_model_ids or []) if self._registry.get(fid) is not None
            ]
            mgr.set_config(
                FallbackConfigRecord(
                    task_key=row.task_key,
                    category=ModelCategory(row.category),
                    primary_model_id=row.primary_model_id,
                    fallback_model_ids=valid_fallbacks,
                    auto_fallback_enabled=row.auto_fallback_enabled,
                    updated_at=row.updated_at.isoformat(),
                )
            )
        return mgr

    def _active_runtime_context(self) -> tuple[RuntimeStatus, str, bool]:
        """Return (RuntimeStatus, session_key, is_remote_worker)."""
        rt = self._runtime_service.get_runtime_status()
        if rt.connected and rt.active_session_id:
            return rt, rt.active_session_id, True
        if rt.provider == RuntimeProvider.LOCAL:
            return rt, LOCAL_SESSION_ID, False
        return rt, rt.active_session_id or LOCAL_SESSION_ID, False

    def _reserved_map_for_session(self, session_id: str) -> dict[int, int]:
        rows = list(
            self._db.scalars(
                select(GPUResourceReservationModel).where(
                    GPUResourceReservationModel.runtime_session_id == session_id
                )
            ).all()
        )
        totals: dict[int, int] = {}
        for row in rows:
            totals[row.gpu_index] = totals.get(row.gpu_index, 0) + int(row.reserved_vram_mb)
        return totals

    def _hardware_profile_from_runtime(
        self, rt: RuntimeStatus, session_id: str
    ) -> HardwareProfile:
        reserved_map = self._reserved_map_for_session(session_id)
        if not rt.connected and rt.provider == RuntimeProvider.LOCAL:
            local_snap = inspect_hardware(disk_path=_resolve_cache_dir(self._settings))
            devices = [
                GPUDeviceSnapshotInfo(
                    index=g.index,
                    name=g.name,
                    total_vram_mb=g.total_vram_mb,
                    used_vram_mb=g.used_vram_mb,
                    available_vram_mb=g.available_vram_mb,
                    uuid=g.uuid,
                    compute_capability=g.compute_capability,
                    utilization_percent=g.utilization_percent,
                    reserved_vram_mb=reserved_map.get(g.index, 0),
                )
                for g in local_snap.gpus
            ]
            return HardwareProfile(
                gpus=devices,
                cuda_available=local_snap.cuda_available,
                cuda_version=local_snap.cuda_version,
                pytorch_version=local_snap.pytorch_version,
                system_ram_total_mb=local_snap.system_ram_total_mb,
                system_ram_available_mb=local_snap.system_ram_available_mb,
                disk_total_mb=local_snap.disk_total_mb,
                disk_available_mb=local_snap.disk_available_mb,
                runtime_connected=True,
                provider="local",
            )

        devices = [
            GPUDeviceSnapshotInfo(
                index=g.index,
                name=g.name,
                total_vram_mb=g.total_vram_mb,
                used_vram_mb=g.used_vram_mb,
                available_vram_mb=g.available_vram_mb,
                uuid=g.uuid,
                compute_capability=g.compute_capability,
                utilization_percent=g.utilization_percent,
                reserved_vram_mb=reserved_map.get(g.index, 0),
            )
            for g in rt.gpus
        ]
        return HardwareProfile(
            gpus=devices,
            cuda_available=rt.cuda_available,
            cuda_version=rt.cuda_version,
            pytorch_version=rt.pytorch_version,
            system_ram_total_mb=rt.system_ram_total_mb,
            system_ram_available_mb=rt.system_ram_available_mb,
            disk_total_mb=rt.disk_total_mb,
            disk_available_mb=rt.disk_available_mb,
            runtime_connected=rt.connected,
            provider=rt.provider.value,
        )

    def _sync_local_cache_to_db(self) -> None:
        """Index local cache entries into SQLite when running in local provider mode."""
        entries = self._cache_mgr.list_entries(verify_integrity=False)
        existing_rows = {
            r.model_id: r
            for r in self._db.scalars(
                select(ModelCacheEntryModel).where(
                    ModelCacheEntryModel.runtime_session_id == LOCAL_SESSION_ID
                )
            ).all()
        }
        seen_ids: set[str] = set()
        for entry in entries:
            seen_ids.add(entry.model_id)
            row = existing_rows.get(entry.model_id)
            if row is None:
                row = ModelCacheEntryModel(
                    entry_id=f"{LOCAL_SESSION_ID}:{entry.model_id}",
                    model_id=entry.model_id,
                    runtime_session_id=LOCAL_SESSION_ID,
                    category=entry.category.value,
                    huggingface_repo=entry.huggingface_repo,
                    version=entry.version,
                    local_path=entry.local_path,
                    size_bytes=entry.size_bytes,
                    file_count=entry.file_count,
                    checksum_sha256=entry.checksum_sha256,
                    checksum_verified=entry.checksum_verified,
                    is_complete=entry.is_complete,
                    storage_persistence_type=entry.storage_persistence_type.value,
                    partial_files=list(entry.partial_files),
                    error_message=entry.error_message,
                    downloaded_at=_parse_dt(entry.downloaded_at),
                    last_used_at=_parse_dt(entry.last_used_at),
                )
                self._db.add(row)
            else:
                row.size_bytes = entry.size_bytes
                row.file_count = entry.file_count
                row.checksum_sha256 = entry.checksum_sha256
                row.checksum_verified = entry.checksum_verified
                row.is_complete = entry.is_complete
                row.partial_files = list(entry.partial_files)
                row.error_message = entry.error_message
                row.last_used_at = _parse_dt(entry.last_used_at)
        for mid, stale_row in existing_rows.items():
            if mid not in seen_ids:
                self._db.delete(stale_row)
        self._db.flush()

    @staticmethod
    def _to_def_dto(defn: ModelDefinition) -> ModelDefinitionResponse:
        return ModelDefinitionResponse.model_validate(defn.to_dict())

    @staticmethod
    def _to_compat_dto(report: Any) -> ModelCompatibilityResponse:
        return ModelCompatibilityResponse.model_validate(report.to_dict())

    @staticmethod
    def _to_cache_dto(row: ModelCacheEntryModel) -> ModelCacheEntryResponse:
        return ModelCacheEntryResponse(
            model_id=row.model_id,
            runtime_session_id=row.runtime_session_id,
            category=ModelCategory(row.category),
            huggingface_repo=row.huggingface_repo,
            version=row.version,
            local_path=row.local_path,
            size_bytes=row.size_bytes,
            file_count=row.file_count,
            checksum_sha256=row.checksum_sha256,
            checksum_verified=row.checksum_verified,
            is_complete=row.is_complete,
            storage_persistence_type=StoragePersistenceType(row.storage_persistence_type),
            partial_files=list(row.partial_files or []),
            error_message=row.error_message,
            downloaded_at=row.downloaded_at,
            last_used_at=row.last_used_at,
        )

    @staticmethod
    def _to_loaded_dto(row: LoadedModelInstanceModel) -> LoadedModelInstanceResponse:
        return LoadedModelInstanceResponse(
            instance_id=row.instance_id,
            model_id=row.model_id,
            runtime_session_id=row.runtime_session_id,
            load_status=ModelLoadStatus(row.load_status),
            gpu_indices=list(row.gpu_indices or []),
            precision=PrecisionMode(row.precision),
            strategy=GPUAllocationStrategy(row.strategy),
            vram_consumed_mb=row.vram_consumed_mb,
            load_time_seconds=row.load_time_seconds,
            health_status=row.health_status,
            error_message=row.error_message,
            loaded_at=row.loaded_at,
            last_health_check=row.last_health_check,
        )

    @staticmethod
    def _to_op_dto(row: ModelOperationModel) -> ModelOperationResponse:
        return ModelOperationResponse(
            operation_id=row.operation_id,
            model_id=row.model_id,
            operation_type=ModelOperationType(row.operation_type),
            runtime_session_id=row.runtime_session_id,
            execution_target=row.execution_target,
            status=ModelOperationStatus(row.status),
            progress_percent=row.progress_percent,
            downloaded_bytes=row.downloaded_bytes,
            total_bytes=row.total_bytes,
            speed_mbps=row.speed_mbps,
            cancel_requested=row.cancel_requested,
            parameters=dict(row.parameters or {}),
            result_payload=dict(row.result_payload or {}),
            message=row.message,
            error_message=row.error_message,
            created_at=row.created_at,
            updated_at=row.updated_at,
            completed_at=row.completed_at,
        )

    def _require_model(self, model_id: str) -> ModelDefinition:
        model = self._registry.get(model_id)
        if model is None:
            raise AppException(
                message=f"Model '{model_id}' was not found in the registry.",
                code="MODEL_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return model

    def list_models(
        self,
        *,
        category: ModelCategory | None = None,
        search: str | None = None,
    ) -> ModelListResponse:
        rt, session_key, is_remote = self._active_runtime_context()
        if not is_remote and rt.provider == RuntimeProvider.LOCAL:
            self._sync_local_cache_to_db()
            self._db.commit()

        hw = self._hardware_profile_from_runtime(rt, session_key)
        cache_rows = {
            r.model_id: r
            for r in self._db.scalars(
                select(ModelCacheEntryModel).where(
                    ModelCacheEntryModel.runtime_session_id == session_key
                )
            ).all()
        }
        loaded_rows = {
            r.model_id: r
            for r in self._db.scalars(
                select(LoadedModelInstanceModel).where(
                    LoadedModelInstanceModel.runtime_session_id == session_key,
                    LoadedModelInstanceModel.load_status == ModelLoadStatus.LOADED.value,
                )
            ).all()
        }

        models = self._registry.list_models(category=category, search=search)
        items: list[ModelCatalogItemResponse] = []
        downloaded_count = 0
        loaded_count = 0

        for model in models:
            cache_row = cache_rows.get(model.model_id)
            loaded_row = loaded_rows.get(model.model_id)
            if cache_row and cache_row.is_complete:
                downloaded_count += 1
            if loaded_row and loaded_row.load_status == ModelLoadStatus.LOADED.value:
                loaded_count += 1
            compat = self._compat.analyze(
                model,
                hw,
                already_cached=bool(cache_row and cache_row.is_complete),
            )
            items.append(
                ModelCatalogItemResponse(
                    model=self._to_def_dto(model),
                    compatibility=self._to_compat_dto(compat),
                    cache_entry=self._to_cache_dto(cache_row) if cache_row else None,
                    loaded_instance=self._to_loaded_dto(loaded_row) if loaded_row else None,
                )
            )

        return ModelListResponse(
            items=items,
            total=len(items),
            downloaded_count=downloaded_count,
            loaded_count=loaded_count,
            active_runtime_session_id=rt.active_session_id,
            runtime_connected=rt.connected or rt.provider == RuntimeProvider.LOCAL,
            provider=rt.provider.value,
        )

    def get_model_detail(self, model_id: str) -> ModelCatalogItemResponse:
        model = self._require_model(model_id)
        rt, session_key, _ = self._active_runtime_context()
        hw = self._hardware_profile_from_runtime(rt, session_key)
        cache_row = self._db.scalar(
            select(ModelCacheEntryModel).where(
                ModelCacheEntryModel.runtime_session_id == session_key,
                ModelCacheEntryModel.model_id == model_id,
            )
        )
        loaded_row = self._db.scalar(
            select(LoadedModelInstanceModel).where(
                LoadedModelInstanceModel.runtime_session_id == session_key,
                LoadedModelInstanceModel.model_id == model_id,
                LoadedModelInstanceModel.load_status == ModelLoadStatus.LOADED.value,
            )
        )
        compat = self._compat.analyze(
            model,
            hw,
            already_cached=bool(cache_row and cache_row.is_complete),
        )
        return ModelCatalogItemResponse(
            model=self._to_def_dto(model),
            compatibility=self._to_compat_dto(compat),
            cache_entry=self._to_cache_dto(cache_row) if cache_row else None,
            loaded_instance=self._to_loaded_dto(loaded_row) if loaded_row else None,
        )

    def register_custom_model(self, payload: ModelRegisterRequest) -> ModelDefinitionResponse:
        if self._registry.get(payload.model_id) is not None:
            raise AppException(
                message=f"Model '{payload.model_id}' already exists in the registry.",
                code="MODEL_ALREADY_EXISTS",
                status_code=http_status.HTTP_409_CONFLICT,
                field="model_id",
            )
        defn = ModelDefinition(
            model_id=payload.model_id,
            display_name=payload.display_name,
            category=payload.category,
            huggingface_repo=payload.huggingface_repo,
            description=payload.description,
            version=payload.version,
            disk_size_gb=payload.disk_size_gb,
            min_vram_gb=payload.min_vram_gb,
            recommended_vram_gb=payload.recommended_vram_gb,
            min_system_ram_gb=payload.min_system_ram_gb,
            supported_precisions=payload.supported_precisions or [payload.default_precision],
            default_precision=payload.default_precision,
            compute_capability_min=payload.compute_capability_min,
            supports_cpu_offload=payload.supports_cpu_offload,
            supports_multi_gpu=payload.supports_multi_gpu,
            requires_cuda=payload.requires_cuda,
            requires_hf_token=payload.requires_hf_token,
            license_name=payload.license_name,
            required_dependencies=list(payload.required_dependencies),
            tags=list(payload.tags),
            specs_verified=False,
            estimated_specs=True,
            verification_note=payload.verification_note,
            is_builtin=False,
        )
        self._registry.register_custom(defn)
        row = CustomModelModel(
            model_id=defn.model_id,
            display_name=defn.display_name,
            category=defn.category.value,
            huggingface_repo=defn.huggingface_repo,
            description=defn.description,
            version=defn.version,
            disk_size_gb=defn.disk_size_gb,
            min_vram_gb=defn.min_vram_gb,
            recommended_vram_gb=defn.recommended_vram_gb,
            min_system_ram_gb=defn.min_system_ram_gb,
            supported_precisions=[p.value for p in defn.supported_precisions],
            default_precision=defn.default_precision.value,
            optimized_vram_gb=defn.optimized_vram_gb,
            compute_capability_min=defn.compute_capability_min,
            supports_cpu_offload=defn.supports_cpu_offload,
            supports_multi_gpu=defn.supports_multi_gpu,
            requires_cuda=defn.requires_cuda,
            requires_hf_token=defn.requires_hf_token,
            license_name=defn.license_name,
            license_url=defn.license_url,
            required_dependencies=list(defn.required_dependencies),
            tags=list(defn.tags),
            specs_verified=False,
            estimated_specs=True,
            verification_note=defn.verification_note,
        )
        self._db.add(row)
        self._db.commit()
        return self._to_def_dto(defn)

    def delete_custom_model(self, model_id: str) -> dict[str, Any]:
        model = self._require_model(model_id)
        if model.is_builtin:
            raise AppException(
                message="Built-in catalog models cannot be removed.",
                code="BUILTIN_MODEL_PROTECTED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        self._registry.remove_custom(model_id)
        self._db.execute(delete(CustomModelModel).where(CustomModelModel.model_id == model_id))
        self._db.commit()
        return {"model_id": model_id, "deleted": True}

    def check_compatibility(
        self,
        model_id: str,
        *,
        precision: PrecisionMode | None = None,
        gpu_index: int | None = None,
        require_disk_for_download: bool = False,
    ) -> ModelCompatibilityResponse:
        model = self._require_model(model_id)
        rt, session_key, _ = self._active_runtime_context()
        hw = self._hardware_profile_from_runtime(rt, session_key)
        cache_row = self._db.scalar(
            select(ModelCacheEntryModel).where(
                ModelCacheEntryModel.runtime_session_id == session_key,
                ModelCacheEntryModel.model_id == model_id,
            )
        )
        report = self._compat.analyze(
            model,
            hw,
            requested_precision=precision,
            requested_gpu_index=gpu_index,
            require_disk_for_download=require_disk_for_download,
            already_cached=bool(cache_row and cache_row.is_complete),
        )
        return self._to_compat_dto(report)

    def _require_executable_runtime(self) -> tuple[RuntimeStatus, str, bool]:
        rt, session_key, is_remote = self._active_runtime_context()
        if is_remote:
            return rt, session_key, True
        if rt.provider == RuntimeProvider.LOCAL:
            return rt, LOCAL_SESSION_ID, False
        raise AppException(
            message=(
                "No active GPU runtime worker is connected. Connect a Google Colab, Kaggle, "
                "or Local runtime before downloading or loading AI models."
            ),
            code="RUNTIME_NOT_CONNECTED",
            status_code=http_status.HTTP_409_CONFLICT,
        )

    def _assert_no_duplicate_active_op(
        self, model_id: str, op_type: ModelOperationType, session_key: str
    ) -> None:
        existing = self._db.scalar(
            select(ModelOperationModel).where(
                ModelOperationModel.model_id == model_id,
                ModelOperationModel.operation_type == op_type.value,
                ModelOperationModel.runtime_session_id == session_key,
                ModelOperationModel.status.in_(
                    [ModelOperationStatus.QUEUED.value, ModelOperationStatus.RUNNING.value]
                ),
            )
        )
        if existing is not None:
            raise AppException(
                message=f"Operation '{op_type.value}' for '{model_id}' is already active ({existing.operation_id}).",
                code="DUPLICATE_OPERATION",
                status_code=http_status.HTTP_409_CONFLICT,
            )

    def start_download(
        self, model_id: str, payload: ModelDownloadRequest | None = None
    ) -> ModelOperationResponse:
        model = self._require_model(model_id)
        rt, session_key, is_remote = self._require_executable_runtime()
        self._assert_no_duplicate_active_op(model_id, ModelOperationType.DOWNLOAD_MODEL, session_key)

        version = (payload.version if payload and payload.version else model.version).strip()
        op = ModelOperationModel(
            operation_id=f"op_{uuid.uuid4().hex[:12]}",
            model_id=model_id,
            operation_type=ModelOperationType.DOWNLOAD_MODEL.value,
            runtime_session_id=session_key,
            execution_target="worker" if is_remote else "local",
            status=ModelOperationStatus.QUEUED.value,
            progress_percent=0.0,
            parameters={"version": version},
            message=(
                f"Queued download of {model.huggingface_repo} for {rt.provider.value} GPU worker."
                if is_remote
                else f"Starting local download of {model.huggingface_repo}."
            ),
        )
        self._db.add(op)
        self._db.flush()

        if not is_remote:
            self._execute_local_operation(op, model)

        self._db.commit()
        self._db.refresh(op)
        return self._to_op_dto(op)

    def load_model(
        self, model_id: str, payload: ModelLoadRequest | None = None
    ) -> ModelOperationResponse:
        model = self._require_model(model_id)
        rt, session_key, is_remote = self._require_executable_runtime()
        self._assert_no_duplicate_active_op(model_id, ModelOperationType.LOAD_MODEL, session_key)

        params = {
            "gpu_index": payload.gpu_index if payload else None,
            "precision": payload.precision.value if payload and payload.precision else None,
            "strategy": payload.strategy.value if payload and payload.strategy else None,
            "allow_cpu_offload": payload.allow_cpu_offload if payload else True,
        }

        # Pre-check compatibility honestly on current hardware before dispatching
        hw = self._hardware_profile_from_runtime(rt, session_key)
        cache_row = self._db.scalar(
            select(ModelCacheEntryModel).where(
                ModelCacheEntryModel.runtime_session_id == session_key,
                ModelCacheEntryModel.model_id == model_id,
            )
        )
        if cache_row is None or not cache_row.is_complete:
            raise AppException(
                message=f"Model '{model.display_name}' is not downloaded in the active runtime cache. Download it first.",
                code="MODEL_NOT_DOWNLOADED",
                status_code=http_status.HTTP_409_CONFLICT,
            )

        compat = self._compat.analyze(
            model,
            hw,
            requested_precision=payload.precision if payload else None,
            requested_gpu_index=payload.gpu_index if payload else None,
            allow_cpu_offload=payload.allow_cpu_offload if payload else True,
            already_cached=True,
        )
        if not compat.compatible:
            raise AppException(
                message="; ".join(compat.reasons) or f"Model '{model_id}' is incompatible with current hardware.",
                code="MODEL_HARDWARE_INCOMPATIBLE",
                status_code=http_status.HTTP_409_CONFLICT,
            )

        op = ModelOperationModel(
            operation_id=f"op_{uuid.uuid4().hex[:12]}",
            model_id=model_id,
            operation_type=ModelOperationType.LOAD_MODEL.value,
            runtime_session_id=session_key,
            execution_target="worker" if is_remote else "local",
            status=ModelOperationStatus.QUEUED.value,
            progress_percent=0.0,
            parameters=params,
            message=f"Queued model load on {rt.provider.value} worker." if is_remote else "Loading model locally.",
        )
        self._db.add(op)
        self._db.flush()

        if not is_remote:
            self._execute_local_operation(op, model)

        self._db.commit()
        self._db.refresh(op)
        return self._to_op_dto(op)

    def unload_model(self, model_id: str) -> ModelOperationResponse:
        model = self._require_model(model_id)
        rt, session_key, is_remote = self._require_executable_runtime()

        op = ModelOperationModel(
            operation_id=f"op_{uuid.uuid4().hex[:12]}",
            model_id=model_id,
            operation_type=ModelOperationType.UNLOAD_MODEL.value,
            runtime_session_id=session_key,
            execution_target="worker" if is_remote else "local",
            status=ModelOperationStatus.QUEUED.value,
            progress_percent=0.0,
            parameters={},
            message=f"Queued model unload on {rt.provider.value} worker." if is_remote else "Unloading model locally.",
        )
        self._db.add(op)
        self._db.flush()

        if not is_remote:
            self._execute_local_operation(op, model)

        self._db.commit()
        self._db.refresh(op)
        return self._to_op_dto(op)

    def reload_model(
        self, model_id: str, payload: ModelLoadRequest | None = None
    ) -> ModelOperationResponse:
        model = self._require_model(model_id)
        rt, session_key, is_remote = self._require_executable_runtime()

        params = {
            "gpu_index": payload.gpu_index if payload else None,
            "precision": payload.precision.value if payload and payload.precision else None,
            "strategy": payload.strategy.value if payload and payload.strategy else None,
        }
        op = ModelOperationModel(
            operation_id=f"op_{uuid.uuid4().hex[:12]}",
            model_id=model_id,
            operation_type=ModelOperationType.RELOAD_MODEL.value,
            runtime_session_id=session_key,
            execution_target="worker" if is_remote else "local",
            status=ModelOperationStatus.QUEUED.value,
            progress_percent=0.0,
            parameters=params,
            message=f"Queued model reload on {rt.provider.value} worker." if is_remote else "Reloading model locally.",
        )
        self._db.add(op)
        self._db.flush()

        if not is_remote:
            self._execute_local_operation(op, model)

        self._db.commit()
        self._db.refresh(op)
        return self._to_op_dto(op)

    def check_model_health(self, model_id: str) -> ModelHealthResponse:
        self._require_model(model_id)
        rt, session_key, is_remote = self._active_runtime_context()
        hw = self._hardware_profile_from_runtime(rt, session_key)

        loaded_row = self._db.scalar(
            select(LoadedModelInstanceModel).where(
                LoadedModelInstanceModel.runtime_session_id == session_key,
                LoadedModelInstanceModel.model_id == model_id,
            )
        )
        cache_row = self._db.scalar(
            select(ModelCacheEntryModel).where(
                ModelCacheEntryModel.runtime_session_id == session_key,
                ModelCacheEntryModel.model_id == model_id,
            )
        )

        issues: list[str] = []
        if loaded_row is None or loaded_row.load_status != ModelLoadStatus.LOADED.value:
            return ModelHealthResponse(
                model_id=model_id,
                instance_id=loaded_row.instance_id if loaded_row else None,
                healthy=False,
                status="not_loaded",
                checked_at=_utcnow().isoformat(),
                gpu_indices=[],
                vram_consumed_mb=0,
                cache_present=bool(cache_row and cache_row.is_complete),
                runtime_connected=rt.connected or (not is_remote and rt.provider == RuntimeProvider.LOCAL),
                issues=["Model is not currently loaded in GPU memory."],
            )

        if not (rt.connected or rt.provider == RuntimeProvider.LOCAL):
            issues.append("Target GPU runtime is disconnected.")
        if cache_row is None or not cache_row.is_complete:
            issues.append("Model cache weights are missing or incomplete.")
        gpu_map = {g.index: g for g in hw.gpus}
        for idx in loaded_row.gpu_indices or []:
            if idx not in gpu_map:
                issues.append(f"Assigned GPU index {idx} is unavailable.")

        healthy = len(issues) == 0
        health_status = "healthy" if healthy else "degraded"
        loaded_row.last_health_check = _utcnow()
        loaded_row.health_status = health_status
        self._db.commit()

        return ModelHealthResponse(
            model_id=model_id,
            instance_id=loaded_row.instance_id,
            healthy=healthy,
            status=health_status,
            checked_at=_utcnow().isoformat(),
            gpu_indices=list(loaded_row.gpu_indices or []),
            vram_consumed_mb=loaded_row.vram_consumed_mb,
            cache_present=bool(cache_row and cache_row.is_complete),
            runtime_connected=rt.connected or rt.provider == RuntimeProvider.LOCAL,
            issues=issues,
        )

    def _execute_local_operation(self, op: ModelOperationModel, model: ModelDefinition) -> None:
        """Execute an allowlisted operation synchronously on localhost when provider == local."""
        now = _utcnow()
        op.status = ModelOperationStatus.RUNNING.value
        op.progress_percent = 10.0
        self._db.flush()

        hw = self._hardware_profile_from_runtime(
            self._runtime_service.get_runtime_status(), LOCAL_SESSION_ID
        )
        try:
            op_type = ModelOperationType(op.operation_type)
            if op_type == ModelOperationType.DOWNLOAD_MODEL:
                entry = self._downloader.download_model(
                    model,
                    operation_id=op.operation_id,
                    version=op.parameters.get("version"),
                )
                self._upsert_cache_row(LOCAL_SESSION_ID, entry.to_dict())
                op.downloaded_bytes = entry.size_bytes
                op.total_bytes = entry.size_bytes
                op.result_payload = {"cache_entry": entry.to_dict()}
                op.message = f"Downloaded and verified {model.display_name} locally."

            elif op_type in {ModelOperationType.LOAD_MODEL, ModelOperationType.RELOAD_MODEL}:
                precision = (
                    PrecisionMode(op.parameters["precision"])
                    if op.parameters.get("precision")
                    else None
                )
                strategy = (
                    GPUAllocationStrategy(op.parameters["strategy"])
                    if op.parameters.get("strategy")
                    else None
                )
                gpu_index = op.parameters.get("gpu_index")
                if op_type == ModelOperationType.RELOAD_MODEL:
                    instance = self._lifecycle.reload_model(
                        model.model_id,
                        hardware=hw,
                        runtime_session_id=LOCAL_SESSION_ID,
                        precision=precision,
                        target_gpu_index=gpu_index,
                        strategy=strategy,
                    )
                else:
                    instance = self._lifecycle.load_model(
                        model.model_id,
                        hardware=hw,
                        runtime_session_id=LOCAL_SESSION_ID,
                        precision=precision,
                        target_gpu_index=gpu_index,
                        strategy=strategy,
                        allow_cpu_offload=bool(op.parameters.get("allow_cpu_offload", True)),
                    )
                self._sync_loaded_and_reservations_for_session(
                    LOCAL_SESSION_ID,
                    [inst.to_dict() for inst in self._lifecycle.list_loaded(session_id=LOCAL_SESSION_ID)],
                    [res.to_dict() for res in self._resources.list_reservations(session_id=LOCAL_SESSION_ID)],
                )
                op.result_payload = {"loaded_instance": instance.to_dict()}
                op.message = f"Loaded {model.display_name} locally."

            elif op_type == ModelOperationType.UNLOAD_MODEL:
                unloaded = self._lifecycle.unload_model(
                    model.model_id, runtime_session_id=LOCAL_SESSION_ID
                )
                self._sync_loaded_and_reservations_for_session(
                    LOCAL_SESSION_ID,
                    [inst.to_dict() for inst in self._lifecycle.list_loaded(session_id=LOCAL_SESSION_ID)],
                    [res.to_dict() for res in self._resources.list_reservations(session_id=LOCAL_SESSION_ID)],
                )
                op.result_payload = {"unloaded": unloaded}
                op.message = f"Unloaded {model.display_name} locally."

            elif op_type == ModelOperationType.DELETE_CACHE:
                self._lifecycle.unload_model(model.model_id, runtime_session_id=LOCAL_SESSION_ID)
                removed = self._cache_mgr.delete_model_cache(model.model_id, category=model.category)
                self._db.execute(
                    delete(ModelCacheEntryModel).where(
                        ModelCacheEntryModel.runtime_session_id == LOCAL_SESSION_ID,
                        ModelCacheEntryModel.model_id == model.model_id,
                    )
                )
                self._sync_loaded_and_reservations_for_session(
                    LOCAL_SESSION_ID,
                    [inst.to_dict() for inst in self._lifecycle.list_loaded(session_id=LOCAL_SESSION_ID)],
                    [res.to_dict() for res in self._resources.list_reservations(session_id=LOCAL_SESSION_ID)],
                )
                op.result_payload = {"deleted": removed}
                op.message = f"Deleted local cache for {model.display_name}."

            op.status = ModelOperationStatus.COMPLETED.value
            op.progress_percent = 100.0
            op.completed_at = _utcnow()
            op.updated_at = op.completed_at
        except Exception as exc:
            op.status = ModelOperationStatus.FAILED.value
            op.progress_percent = 0.0
            op.error_message = str(exc)
            op.message = f"Local operation failed: {exc}"
            op.completed_at = _utcnow()
            op.updated_at = op.completed_at
        self._db.flush()

    def list_operations(self, *, limit: int = 40) -> ModelOperationListResponse:
        rows = list(
            self._db.scalars(
                select(ModelOperationModel)
                .order_by(ModelOperationModel.created_at.desc())
                .limit(limit)
            ).all()
        )
        active_count = sum(
            1
            for r in rows
            if r.status in {ModelOperationStatus.QUEUED.value, ModelOperationStatus.RUNNING.value}
        )
        return ModelOperationListResponse(
            operations=[self._to_op_dto(r) for r in rows],
            active_count=active_count,
        )

    def get_operation(self, operation_id: str) -> ModelOperationResponse:
        row = self._db.get(ModelOperationModel, operation_id)
        if row is None:
            raise AppException(
                message=f"Operation '{operation_id}' not found.",
                code="OPERATION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return self._to_op_dto(row)

    def cancel_operation(self, operation_id: str) -> ModelOperationResponse:
        row = self._db.get(ModelOperationModel, operation_id)
        if row is None:
            raise AppException(
                message=f"Operation '{operation_id}' not found.",
                code="OPERATION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        if row.status in {
            ModelOperationStatus.COMPLETED.value,
            ModelOperationStatus.FAILED.value,
            ModelOperationStatus.CANCELLED.value,
        }:
            return self._to_op_dto(row)

        row.cancel_requested = True
        if row.status == ModelOperationStatus.QUEUED.value:
            row.status = ModelOperationStatus.CANCELLED.value
            row.message = "Cancelled before worker claimed operation."
            row.completed_at = _utcnow()
        else:
            row.message = "Cancellation requested; waiting for worker acknowledgement."
            if row.execution_target == "local":
                self._downloader.cancel_download(operation_id)
                row.status = ModelOperationStatus.CANCELLED.value
                row.completed_at = _utcnow()
        row.updated_at = _utcnow()
        self._db.commit()
        self._db.refresh(row)
        return self._to_op_dto(row)

    def get_gpu_devices(self) -> GPUDevicesResponse:
        rt, session_key, is_remote = self._active_runtime_context()
        hw = self._hardware_profile_from_runtime(rt, session_key)
        loaded_rows = list(
            self._db.scalars(
                select(LoadedModelInstanceModel).where(
                    LoadedModelInstanceModel.runtime_session_id == session_key,
                    LoadedModelInstanceModel.load_status == ModelLoadStatus.LOADED.value,
                )
            ).all()
        )
        loaded_dtos = [self._to_loaded_dto(r) for r in loaded_rows]

        device_items: list[GPUDeviceMonitorItem] = []
        for gpu in hw.gpus:
            gpu_loaded = [inst for inst in loaded_dtos if gpu.index in inst.gpu_indices]
            device_items.append(
                GPUDeviceMonitorItem(
                    index=gpu.index,
                    name=gpu.name,
                    uuid=gpu.uuid,
                    compute_capability=gpu.compute_capability,
                    utilization_percent=gpu.utilization_percent,
                    total_vram_mb=gpu.total_vram_mb,
                    used_vram_mb=gpu.used_vram_mb,
                    available_vram_mb=gpu.available_vram_mb,
                    reserved_vram_mb=gpu.reserved_vram_mb,
                    unreserved_available_vram_mb=gpu.unreserved_available_vram_mb,
                    loaded_models=gpu_loaded,
                )
            )

        return GPUDevicesResponse(
            runtime_connected=rt.connected or (not is_remote and rt.provider == RuntimeProvider.LOCAL),
            provider=rt.provider.value,
            active_session_id=rt.active_session_id,
            cuda_available=hw.cuda_available,
            cuda_version=hw.cuda_version,
            pytorch_version=hw.pytorch_version,
            system_ram_total_mb=hw.system_ram_total_mb,
            system_ram_available_mb=hw.system_ram_available_mb,
            disk_total_mb=hw.disk_total_mb,
            disk_available_mb=hw.disk_available_mb,
            devices=device_items,
        )

    def get_gpu_resources(self) -> GPUResourcesResponse:
        devices_resp = self.get_gpu_devices()
        _, session_key, _ = self._active_runtime_context()
        res_rows = list(
            self._db.scalars(
                select(GPUResourceReservationModel).where(
                    GPUResourceReservationModel.runtime_session_id == session_key
                )
            ).all()
        )
        loaded_rows = list(
            self._db.scalars(
                select(LoadedModelInstanceModel).where(
                    LoadedModelInstanceModel.runtime_session_id == session_key,
                    LoadedModelInstanceModel.load_status == ModelLoadStatus.LOADED.value,
                )
            ).all()
        )
        return GPUResourcesResponse(
            active_session_id=devices_resp.active_session_id,
            runtime_connected=devices_resp.runtime_connected,
            provider=devices_resp.provider,
            devices=devices_resp.devices,
            reservations=[
                GPUReservationResponse(
                    reservation_id=r.reservation_id,
                    model_id=r.model_id,
                    runtime_session_id=r.runtime_session_id,
                    gpu_index=r.gpu_index,
                    gpu_uuid=r.gpu_uuid,
                    reserved_vram_mb=r.reserved_vram_mb,
                    strategy=GPUAllocationStrategy(r.strategy),
                    precision=PrecisionMode(r.precision),
                    created_at=r.created_at,
                )
                for r in res_rows
            ],
            loaded_models=[self._to_loaded_dto(r) for r in loaded_rows],
        )

    def refresh_gpu_hardware(self) -> GPUDevicesResponse:
        rt, session_key, is_remote = self._active_runtime_context()
        if is_remote:
            op = ModelOperationModel(
                operation_id=f"op_{uuid.uuid4().hex[:12]}",
                model_id="system",
                operation_type=ModelOperationType.HARDWARE_REFRESH.value,
                runtime_session_id=session_key,
                execution_target="worker",
                status=ModelOperationStatus.QUEUED.value,
                message="Queued hardware telemetry refresh on worker.",
            )
            self._db.add(op)
            self._db.commit()
        return self.get_gpu_devices()

    def get_cache_summary(self) -> ModelCacheSummaryResponse:
        rt, session_key, is_remote = self._active_runtime_context()
        if not is_remote and rt.provider == RuntimeProvider.LOCAL:
            self._sync_local_cache_to_db()
            self._db.commit()

        rows = list(
            self._db.scalars(
                select(ModelCacheEntryModel)
                .where(ModelCacheEntryModel.runtime_session_id == session_key)
                .order_by(ModelCacheEntryModel.last_used_at.desc())
            ).all()
        )
        total_cached = sum(int(r.size_bytes) for r in rows)
        persistence = (
            StoragePersistenceType.TEMPORARY_SESSION
            if rt.provider in {RuntimeProvider.COLAB, RuntimeProvider.KAGGLE}
            else self._cache_mgr.persistence_type
        )
        return ModelCacheSummaryResponse(
            cache_dir=str(self._cache_mgr.cache_dir) if not is_remote else "worker:/model_cache",
            persistence_type=persistence,
            runtime_session_id=session_key,
            runtime_connected=rt.connected or (not is_remote and rt.provider == RuntimeProvider.LOCAL),
            cached_models_count=len(rows),
            complete_models_count=sum(1 for r in rows if r.is_complete),
            incomplete_models_count=sum(1 for r in rows if not r.is_complete),
            total_cached_bytes=total_cached,
            disk_total_mb=rt.disk_total_mb,
            disk_available_mb=rt.disk_available_mb,
            entries=[self._to_cache_dto(r) for r in rows],
        )

    def delete_cache_entry(self, model_id: str) -> ModelCacheDeleteResponse:
        model = self._require_model(model_id)
        rt, session_key, is_remote = self._active_runtime_context()

        if is_remote:
            op = ModelOperationModel(
                operation_id=f"op_{uuid.uuid4().hex[:12]}",
                model_id=model_id,
                operation_type=ModelOperationType.DELETE_CACHE.value,
                runtime_session_id=session_key,
                execution_target="worker",
                status=ModelOperationStatus.QUEUED.value,
                message=f"Queued cache removal for {model.display_name} on GPU worker.",
            )
            self._db.add(op)
            self._db.commit()
            self._db.refresh(op)
            return ModelCacheDeleteResponse(
                model_id=model_id,
                deleted=False,
                operation=self._to_op_dto(op),
                message="Queued cache deletion on active GPU worker.",
            )

        self._lifecycle.unload_model(model_id, runtime_session_id=LOCAL_SESSION_ID)
        removed = self._cache_mgr.delete_model_cache(model_id, category=model.category)
        self._db.execute(
            delete(ModelCacheEntryModel).where(
                ModelCacheEntryModel.runtime_session_id == session_key,
                ModelCacheEntryModel.model_id == model_id,
            )
        )
        self._db.execute(
            delete(LoadedModelInstanceModel).where(
                LoadedModelInstanceModel.runtime_session_id == session_key,
                LoadedModelInstanceModel.model_id == model_id,
            )
        )
        self._db.execute(
            delete(GPUResourceReservationModel).where(
                GPUResourceReservationModel.runtime_session_id == session_key,
                GPUResourceReservationModel.model_id == model_id,
            )
        )
        self._db.commit()
        return ModelCacheDeleteResponse(
            model_id=model_id,
            deleted=removed,
            operation=None,
            message=(
                f"Deleted cached weights for {model.display_name}."
                if removed
                else "No cached files existed for this model."
            ),
        )

    def list_fallbacks(self) -> FallbackListResponse:
        rt, session_key, _ = self._active_runtime_context()
        hw = self._hardware_profile_from_runtime(rt, session_key)
        configs: list[FallbackConfigItem] = []
        resolutions: list[FallbackResolutionResponse] = []

        for cfg in self._fallback.list_configs():
            configs.append(
                FallbackConfigItem(
                    task_key=cfg.task_key,
                    category=cfg.category,
                    primary_model_id=cfg.primary_model_id,
                    fallback_model_ids=list(cfg.fallback_model_ids),
                    auto_fallback_enabled=cfg.auto_fallback_enabled,
                    updated_at=cfg.updated_at,
                )
            )
            res = self._fallback.resolve(cfg.task_key, hw, require_cached=False)
            resolutions.append(
                FallbackResolutionResponse(
                    task_key=res.task_key,
                    category=res.category,
                    selected_model_id=res.selected_model_id,
                    used_fallback=res.used_fallback,
                    fallback_reason=res.fallback_reason,
                    evaluations=[
                        FallbackCandidateEvaluationResponse.model_validate(e.to_dict())
                        for e in res.evaluations
                    ],
                )
            )
        return FallbackListResponse(configs=configs, resolutions=resolutions)

    def update_fallback(self, payload: FallbackConfigItem) -> FallbackConfigItem:
        self._require_model(payload.primary_model_id)
        for fid in payload.fallback_model_ids:
            self._require_model(fid)

        cfg = FallbackConfigRecord(
            task_key=payload.task_key,
            category=payload.category,
            primary_model_id=payload.primary_model_id,
            fallback_model_ids=list(payload.fallback_model_ids),
            auto_fallback_enabled=payload.auto_fallback_enabled,
        )
        self._fallback.set_config(cfg)

        row = self._db.get(ModelFallbackConfigModel, payload.task_key)
        if row is None:
            row = ModelFallbackConfigModel(
                task_key=payload.task_key,
                category=payload.category.value,
                primary_model_id=payload.primary_model_id,
                fallback_model_ids=list(payload.fallback_model_ids),
                auto_fallback_enabled=payload.auto_fallback_enabled,
            )
            self._db.add(row)
        else:
            row.category = payload.category.value
            row.primary_model_id = payload.primary_model_id
            row.fallback_model_ids = list(payload.fallback_model_ids)
            row.auto_fallback_enabled = payload.auto_fallback_enabled
        self._db.commit()
        self._db.refresh(row)
        return FallbackConfigItem(
            task_key=row.task_key,
            category=ModelCategory(row.category),
            primary_model_id=row.primary_model_id,
            fallback_model_ids=list(row.fallback_model_ids or []),
            auto_fallback_enabled=row.auto_fallback_enabled,
            updated_at=row.updated_at.isoformat(),
        )

    def resolve_fallback(
        self, task_key: str, *, require_cached: bool = False
    ) -> FallbackResolutionResponse:
        if self._fallback.get_config(task_key) is None:
            raise AppException(
                message=f"Fallback configuration '{task_key}' was not found.",
                code="FALLBACK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        rt, session_key, _ = self._active_runtime_context()
        hw = self._hardware_profile_from_runtime(rt, session_key)
        # Also align cache awareness with SQLite entries for remote sessions
        res = self._fallback.resolve(task_key, hw, require_cached=require_cached)
        if require_cached:
            cached_ids = {
                r.model_id
                for r in self._db.scalars(
                    select(ModelCacheEntryModel).where(
                        ModelCacheEntryModel.runtime_session_id == session_key,
                        ModelCacheEntryModel.is_complete.is_(True),
                    )
                ).all()
            }
            for ev in res.evaluations:
                if ev.model_id in cached_ids:
                    ev.cached = True
        return FallbackResolutionResponse(
            task_key=res.task_key,
            category=res.category,
            selected_model_id=res.selected_model_id,
            used_fallback=res.used_fallback,
            fallback_reason=res.fallback_reason,
            evaluations=[
                FallbackCandidateEvaluationResponse.model_validate(e.to_dict())
                for e in res.evaluations
            ],
        )

    # -----------------------------------------------------------------------
    # Worker-Authenticated Poll / Report / State Sync
    # -----------------------------------------------------------------------

    def worker_poll_operations(self, session_id: str) -> WorkerPendingOperationsResponse:
        queued_rows = list(
            self._db.scalars(
                select(ModelOperationModel)
                .where(
                    ModelOperationModel.runtime_session_id == session_id,
                    ModelOperationModel.status == ModelOperationStatus.QUEUED.value,
                )
                .order_by(ModelOperationModel.created_at.asc())
                .limit(5)
            ).all()
        )
        cancel_rows = list(
            self._db.scalars(
                select(ModelOperationModel).where(
                    ModelOperationModel.runtime_session_id == session_id,
                    ModelOperationModel.cancel_requested.is_(True),
                    ModelOperationModel.status == ModelOperationStatus.RUNNING.value,
                )
            ).all()
        )
        items: list[WorkerPendingOperationItem] = []
        for row in queued_rows:
            defn = self._registry.get(row.model_id)
            row.status = ModelOperationStatus.RUNNING.value
            row.updated_at = _utcnow()
            items.append(
                WorkerPendingOperationItem(
                    operation_id=row.operation_id,
                    model_id=row.model_id,
                    operation_type=ModelOperationType(row.operation_type),
                    runtime_session_id=session_id,
                    parameters=dict(row.parameters or {}),
                    model_definition=defn.to_dict() if defn else None,
                )
            )
        self._db.commit()
        return WorkerPendingOperationsResponse(
            session_id=session_id,
            operations=items,
            cancel_operation_ids=[r.operation_id for r in cancel_rows],
        )

    def worker_report_operation(
        self, session_id: str, operation_id: str, payload: WorkerOperationReportRequest
    ) -> ModelOperationResponse:
        row = self._db.get(ModelOperationModel, operation_id)
        if row is None or row.runtime_session_id != session_id:
            raise AppException(
                message=f"Operation '{operation_id}' not found for active worker session.",
                code="OPERATION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        now = _utcnow()
        row.status = payload.status.value
        row.progress_percent = payload.progress_percent
        row.downloaded_bytes = payload.downloaded_bytes
        if payload.total_bytes is not None:
            row.total_bytes = payload.total_bytes
        if payload.speed_mbps is not None:
            row.speed_mbps = payload.speed_mbps
        if payload.message:
            row.message = payload.message
        if payload.error_message is not None:
            row.error_message = payload.error_message
        if payload.result:
            row.result_payload = payload.result
            if isinstance(payload.result.get("cache_entry"), dict):
                self._upsert_cache_row(session_id, payload.result["cache_entry"])
            if row.operation_type == ModelOperationType.DELETE_CACHE.value:
                self._db.execute(
                    delete(ModelCacheEntryModel).where(
                        ModelCacheEntryModel.runtime_session_id == session_id,
                        ModelCacheEntryModel.model_id == row.model_id,
                    )
                )
        row.updated_at = now
        if payload.status in {
            ModelOperationStatus.COMPLETED,
            ModelOperationStatus.FAILED,
            ModelOperationStatus.CANCELLED,
        }:
            row.completed_at = now

        self._db.commit()
        self._db.refresh(row)
        return self._to_op_dto(row)

    def worker_sync_state(self, session_id: str, payload: WorkerStateSyncRequest) -> dict[str, Any]:
        # Sync cache entries for session
        incoming_cache = {
            str(item["model_id"]): item
            for item in payload.cache_entries
            if isinstance(item, dict) and item.get("model_id")
        }
        existing_cache = {
            r.model_id: r
            for r in self._db.scalars(
                select(ModelCacheEntryModel).where(
                    ModelCacheEntryModel.runtime_session_id == session_id
                )
            ).all()
        }
        for mid, raw_item in incoming_cache.items():
            self._upsert_cache_row(session_id, raw_item)
        for mid, stale_row in existing_cache.items():
            if mid not in incoming_cache:
                self._db.delete(stale_row)

        self._sync_loaded_and_reservations_for_session(
            session_id,
            payload.loaded_models,
            payload.reservations,
        )
        self._db.commit()
        return {
            "session_id": session_id,
            "cache_entries": len(incoming_cache),
            "loaded_models": len(payload.loaded_models),
            "reservations": len(payload.reservations),
        }

    def _upsert_cache_row(self, session_id: str, raw: dict[str, Any]) -> None:
        model_id = str(raw["model_id"])
        row = self._db.scalar(
            select(ModelCacheEntryModel).where(
                ModelCacheEntryModel.runtime_session_id == session_id,
                ModelCacheEntryModel.model_id == model_id,
            )
        )
        if row is None:
            row = ModelCacheEntryModel(
                entry_id=f"{session_id}:{model_id}",
                model_id=model_id,
                runtime_session_id=session_id,
                category=str(raw.get("category") or "text_llm"),
                huggingface_repo=str(raw.get("huggingface_repo") or ""),
                version=str(raw.get("version") or "main"),
                local_path=str(raw.get("local_path") or ""),
                size_bytes=int(raw.get("size_bytes") or 0),
                file_count=int(raw.get("file_count") or 0),
                checksum_sha256=raw.get("checksum_sha256"),
                checksum_verified=bool(raw.get("checksum_verified", False)),
                is_complete=bool(raw.get("is_complete", False)),
                storage_persistence_type=str(raw.get("storage_persistence_type") or "temporary_session"),
                partial_files=list(raw.get("partial_files") or []),
                error_message=raw.get("error_message"),
                downloaded_at=_parse_dt(raw.get("downloaded_at")),
                last_used_at=_parse_dt(raw.get("last_used_at")),
            )
            self._db.add(row)
        else:
            row.version = str(raw.get("version") or row.version)
            row.local_path = str(raw.get("local_path") or row.local_path)
            row.size_bytes = int(raw.get("size_bytes") or 0)
            row.file_count = int(raw.get("file_count") or 0)
            row.checksum_sha256 = raw.get("checksum_sha256")
            row.checksum_verified = bool(raw.get("checksum_verified", False))
            row.is_complete = bool(raw.get("is_complete", False))
            row.storage_persistence_type = str(
                raw.get("storage_persistence_type") or row.storage_persistence_type
            )
            row.partial_files = list(raw.get("partial_files") or [])
            row.error_message = raw.get("error_message")
            row.last_used_at = _parse_dt(raw.get("last_used_at"))

    def _sync_loaded_and_reservations_for_session(
        self,
        session_id: str,
        loaded_items: list[dict[str, Any]],
        reservation_items: list[dict[str, Any]],
    ) -> None:
        self._db.execute(
            delete(LoadedModelInstanceModel).where(
                LoadedModelInstanceModel.runtime_session_id == session_id
            )
        )
        for item in loaded_items:
            if not isinstance(item, dict) or not item.get("model_id"):
                continue
            self._db.add(
                LoadedModelInstanceModel(
                    instance_id=str(item.get("instance_id") or f"inst_{uuid.uuid4().hex[:12]}"),
                    model_id=str(item["model_id"]),
                    runtime_session_id=session_id,
                    load_status=str(item.get("load_status") or ModelLoadStatus.LOADED.value),
                    gpu_indices=[int(i) for i in (item.get("gpu_indices") or [])],
                    precision=str(item.get("precision") or PrecisionMode.FP16.value),
                    strategy=str(item.get("strategy") or GPUAllocationStrategy.SINGLE_GPU.value),
                    vram_consumed_mb=int(item.get("vram_consumed_mb") or 0),
                    load_time_seconds=item.get("load_time_seconds"),
                    health_status=str(item.get("health_status") or "healthy"),
                    error_message=item.get("error_message"),
                    loaded_at=_parse_dt(item.get("loaded_at")),
                    last_health_check=_parse_dt(item.get("last_health_check"))
                    if item.get("last_health_check")
                    else None,
                )
            )

        self._db.execute(
            delete(GPUResourceReservationModel).where(
                GPUResourceReservationModel.runtime_session_id == session_id
            )
        )
        for res in reservation_items:
            if not isinstance(res, dict) or not res.get("model_id"):
                continue
            self._db.add(
                GPUResourceReservationModel(
                    reservation_id=str(res.get("reservation_id") or f"res_{uuid.uuid4().hex[:12]}"),
                    model_id=str(res["model_id"]),
                    runtime_session_id=session_id,
                    gpu_index=int(res.get("gpu_index") or 0),
                    gpu_uuid=res.get("gpu_uuid"),
                    reserved_vram_mb=int(res.get("reserved_vram_mb") or 0),
                    strategy=str(res.get("strategy") or GPUAllocationStrategy.SINGLE_GPU.value),
                    precision=str(res.get("precision") or PrecisionMode.FP16.value),
                    created_at=_parse_dt(res.get("created_at")),
                )
            )
        self._db.flush()


def reconcile_model_sessions(
    db: Session,
    *,
    session_ids: list[str] | None = None,
    reason: str = "GPU runtime disconnected; GPU reservations released.",
) -> int:
    """Release GPU reservations and mark active loaded models/operations after disconnect or restart."""
    now = _utcnow()
    count = 0

    res_stmt = delete(GPUResourceReservationModel)
    if session_ids is not None:
        if not session_ids:
            return 0
        res_stmt = res_stmt.where(GPUResourceReservationModel.runtime_session_id.in_(session_ids))
    res_result = db.execute(res_stmt)
    count += int(res_result.rowcount or 0)

    inst_stmt = select(LoadedModelInstanceModel).where(
        LoadedModelInstanceModel.load_status == ModelLoadStatus.LOADED.value
    )
    if session_ids is not None:
        inst_stmt = inst_stmt.where(LoadedModelInstanceModel.runtime_session_id.in_(session_ids))
    for inst in db.scalars(inst_stmt).all():
        inst.load_status = ModelLoadStatus.DISCONNECTED.value
        inst.health_status = "disconnected"
        inst.vram_consumed_mb = 0
        inst.error_message = reason
        count += 1

    op_stmt = select(ModelOperationModel).where(
        ModelOperationModel.status.in_(
            [ModelOperationStatus.QUEUED.value, ModelOperationStatus.RUNNING.value]
        )
    )
    if session_ids is not None:
        op_stmt = op_stmt.where(ModelOperationModel.runtime_session_id.in_(session_ids))
    for op in db.scalars(op_stmt).all():
        op.status = ModelOperationStatus.INTERRUPTED.value
        op.error_message = reason
        op.message = reason
        op.completed_at = now
        op.updated_at = now
        count += 1

    db.flush()
    return count
