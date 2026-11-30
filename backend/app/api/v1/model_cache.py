"""Model cache inspection and deletion API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.models import ModelCacheDeleteResponse, ModelCacheSummaryResponse
from app.services.model_service import ModelManagementService

router = APIRouter(prefix="/model-cache", tags=["model-cache"])


@router.get("", response_model=ApiResponse[ModelCacheSummaryResponse])
def get_model_cache_summary(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelCacheSummaryResponse]:
    data = ModelManagementService(db, settings).get_cache_summary()
    return ApiResponse(message="Model cache summary retrieved.", data=data)


@router.delete("/{model_id}", response_model=ApiResponse[ModelCacheDeleteResponse])
def delete_cached_model(
    model_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ModelCacheDeleteResponse]:
    data = ModelManagementService(db, settings).delete_cache_entry(model_id)
    return ApiResponse(message=data.message, data=data)
