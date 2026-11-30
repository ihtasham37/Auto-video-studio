"""Common Pydantic schemas for API responses, errors, health, and system metadata."""

from datetime import datetime, timezone
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """Standardized envelope for successful API responses."""

    success: bool = True
    message: str = "OK"
    data: T
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ErrorDetail(BaseModel):
    """Structured error descriptor for field-level or domain errors."""

    code: str
    message: str
    field: str | None = None


class ErrorResponse(BaseModel):
    """Standardized error envelope returned by centralized exception handlers."""

    success: bool = False
    error: ErrorDetail
    details: list[ErrorDetail] = Field(default_factory=list)
    path: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    status: str = "healthy"
    application_name: str
    application_version: str
    phase: str
    environment: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SystemInfoResponse(BaseModel):
    """Response payload for GET /api/v1/system/info."""

    app_name: str
    backend_version: str
    api_version: str
    phase: str
    environment: str
    python_version: str
    operating_system: str
    architecture: str
    cpu_cores: int | None = None
    cpu_model: str | None = None
    system_memory_total_mb: int | None = None
    system_memory_available_mb: int | None = None
    uptime_seconds: float = Field(..., ge=0.0)
    runtime_provider: str
    api_prefix: str
    storage_backend: str
    registered_agents_count: int
    supported_production_modes: list[str]
    registered_agents: list[str]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
