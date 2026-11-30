"""AI Model Registry, Compatibility, Lifecycle, Operations, Fallback, and Worker Sync API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.models import (
    FallbackConfigItem,
    FallbackListResponse,
    FallbackResolutionResponse,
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
    WorkerPendingOperationsResponse,
    WorkerStateSyncRequest,
)
from app.services.model_service import ModelManagementService
from app.services.runtime_service import RuntimeService
from model_manager.schemas import ModelCategory, PrecisionMode

router = APIRouter(prefix="/models", tags=["models"])


def _svc(db: Session, settings: Settings) -> ModelManagementService:
    return ModelManagementService(db, settings)


@router.get("", response_model=ApiResponse[ModelListResponse])
def list_models(
    category: ModelCategory | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelListResponse]:
    data = _svc(db, settings).list_models(category=category, search=search)
    return ApiResponse(message="AI model catalog retrieved.", data=data)


@router.post("/register", response_model=ApiResponse[ModelDefinitionResponse])
def register_custom_model(
    payload: ModelRegisterRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelDefinitionResponse]:
    data = _svc(db, settings).register_custom_model(payload)
    return ApiResponse(message="Custom AI model registered.", data=data)


@router.get("/operations", response_model=ApiResponse[ModelOperationListResponse])
def list_model_operations(
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationListResponse]:
    data = _svc(db, settings).list_operations(limit=limit)
    return ApiResponse(message="Model operations retrieved.", data=data)


@router.get("/operations/{operation_id}", response_model=ApiResponse[ModelOperationResponse])
def get_model_operation(
    operation_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationResponse]:
    data = _svc(db, settings).get_operation(operation_id)
    return ApiResponse(message="Model operation retrieved.", data=data)


@router.post(
    "/operations/{operation_id}/cancel",
    response_model=ApiResponse[ModelOperationResponse],
)
def cancel_model_operation(
    operation_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationResponse]:
    data = _svc(db, settings).cancel_operation(operation_id)
    return ApiResponse(message="Model operation cancellation processed.", data=data)


@router.get("/fallback", response_model=ApiResponse[FallbackListResponse])
def list_fallback_configs(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[FallbackListResponse]:
    data = _svc(db, settings).list_fallbacks()
    return ApiResponse(message="Fallback configurations retrieved.", data=data)


@router.post("/fallback", response_model=ApiResponse[FallbackConfigItem])
def upsert_fallback_config(
    payload: FallbackConfigItem,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[FallbackConfigItem]:
    data = _svc(db, settings).update_fallback(payload)
    return ApiResponse(message="Fallback configuration saved.", data=data)


@router.post(
    "/fallback/{task_key}/resolve",
    response_model=ApiResponse[FallbackResolutionResponse],
)
def resolve_fallback_chain(
    task_key: str,
    require_cached: bool = Query(default=False),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[FallbackResolutionResponse]:
    data = _svc(db, settings).resolve_fallback(task_key, require_cached=require_cached)
    return ApiResponse(message="Fallback chain evaluated.", data=data)


@router.get(
    "/worker/operations/pending",
    response_model=ApiResponse[WorkerPendingOperationsResponse],
)
def worker_poll_pending_operations(
    session_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkerPendingOperationsResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=session_id
    )
    data = _svc(db, settings).worker_poll_operations(str(session["session_id"]))
    return ApiResponse(message="Pending worker model operations retrieved.", data=data)


@router.post(
    "/worker/operations/{operation_id}/report",
    response_model=ApiResponse[ModelOperationResponse],
)
def worker_report_operation(
    operation_id: str,
    payload: WorkerOperationReportRequest,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationResponse]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=payload.session_id
    )
    data = _svc(db, settings).worker_report_operation(
        str(session["session_id"]), operation_id, payload
    )
    return ApiResponse(message="Worker operation status recorded.", data=data)


@router.post("/worker/state", response_model=ApiResponse[dict])
def worker_sync_state(
    payload: WorkerStateSyncRequest,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict]:
    session = RuntimeService(settings).authenticate_worker_bearer(
        authorization, expected_session_id=payload.session_id
    )
    data = _svc(db, settings).worker_sync_state(str(session["session_id"]), payload)
    return ApiResponse(message="Worker model and cache state synchronized.", data=data)


@router.get("/{model_id}", response_model=ApiResponse[ModelCatalogItemResponse])
def get_model_detail(
    model_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelCatalogItemResponse]:
    data = _svc(db, settings).get_model_detail(model_id)
    return ApiResponse(message="Model detail retrieved.", data=data)


@router.delete("/{model_id}", response_model=ApiResponse[dict])
def delete_custom_model(
    model_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict]:
    data = _svc(db, settings).delete_custom_model(model_id)
    return ApiResponse(message="Custom model removed from registry.", data=data)


@router.get(
    "/{model_id}/compatibility",
    response_model=ApiResponse[ModelCompatibilityResponse],
)
def check_model_compatibility(
    model_id: str,
    precision: PrecisionMode | None = Query(default=None),
    gpu_index: int | None = Query(default=None, ge=0),
    require_disk_for_download: bool = Query(default=False),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelCompatibilityResponse]:
    data = _svc(db, settings).check_compatibility(
        model_id,
        precision=precision,
        gpu_index=gpu_index,
        require_disk_for_download=require_disk_for_download,
    )
    return ApiResponse(message="Model compatibility evaluated.", data=data)


@router.post("/{model_id}/download", response_model=ApiResponse[ModelOperationResponse])
def download_model(
    model_id: str,
    payload: ModelDownloadRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationResponse]:
    data = _svc(db, settings).start_download(model_id, payload)
    return ApiResponse(message="Model download initiated.", data=data)


@router.post("/{model_id}/load", response_model=ApiResponse[ModelOperationResponse])
def load_model(
    model_id: str,
    payload: ModelLoadRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationResponse]:
    data = _svc(db, settings).load_model(model_id, payload)
    return ApiResponse(message="Model load initiated.", data=data)


@router.post("/{model_id}/unload", response_model=ApiResponse[ModelOperationResponse])
def unload_model(
    model_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationResponse]:
    data = _svc(db, settings).unload_model(model_id)
    return ApiResponse(message="Model unload initiated.", data=data)


@router.post("/{model_id}/reload", response_model=ApiResponse[ModelOperationResponse])
def reload_model(
    model_id: str,
    payload: ModelLoadRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelOperationResponse]:
    data = _svc(db, settings).reload_model(model_id, payload)
    return ApiResponse(message="Model reload initiated.", data=data)


@router.get("/{model_id}/health", response_model=ApiResponse[ModelHealthResponse])
def check_model_health(
    model_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelHealthResponse]:
    data = _svc(db, settings).check_model_health(model_id)
    return ApiResponse(message="Model health evaluated.", data=data)
