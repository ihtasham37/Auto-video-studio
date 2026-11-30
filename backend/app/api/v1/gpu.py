"""GPU hardware monitoring and per-GPU VRAM reservation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.models import GPUDevicesResponse, GPUResourcesResponse
from app.services.model_service import ModelManagementService

router = APIRouter(prefix="/gpu", tags=["gpu"])


@router.get("/devices", response_model=ApiResponse[GPUDevicesResponse])
def list_gpu_devices(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[GPUDevicesResponse]:
    data = ModelManagementService(db, settings).get_gpu_devices()
    return ApiResponse(message="GPU device inventory retrieved.", data=data)


@router.get("/resources", response_model=ApiResponse[GPUResourcesResponse])
def get_gpu_resources(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[GPUResourcesResponse]:
    data = ModelManagementService(db, settings).get_gpu_resources()
    return ApiResponse(message="GPU resource allocations retrieved.", data=data)


@router.post("/refresh", response_model=ApiResponse[GPUDevicesResponse])
def refresh_gpu_devices(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[GPUDevicesResponse]:
    data = ModelManagementService(db, settings).refresh_gpu_hardware()
    return ApiResponse(message="GPU hardware refresh requested.", data=data)
