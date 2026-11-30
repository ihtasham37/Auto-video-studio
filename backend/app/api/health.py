"""Root health-check endpoint."""

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.common import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Backend Health Check")
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Confirm FastAPI service responsiveness and return application metadata."""
    return HealthResponse(
        status="healthy",
        application_name=settings.app_name,
        application_version=settings.app_version,
        phase=settings.phase,
        environment=settings.environment,
    )
