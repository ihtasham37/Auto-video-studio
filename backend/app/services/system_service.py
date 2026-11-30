"""System information service aggregating configuration, host metrics, and registered agents."""

import platform
from datetime import datetime, timezone

from agents import get_agent_registry
from app.core.config import Settings
from app.core.system_metrics import inspect_host_system
from app.schemas.common import SystemInfoResponse
from app.schemas.project import ProductionMode


class SystemService:
    """Provides read-only metadata about the backend environment, host metrics, and registered agents."""

    def __init__(self, settings: Settings, started_at: datetime | None = None) -> None:
        self._settings = settings
        self._started_at = started_at or datetime.now(timezone.utc)

    def get_system_info(self) -> SystemInfoResponse:
        registry = get_agent_registry()
        agents_meta = registry.list_metadata()
        metrics = inspect_host_system()
        uptime = max(
            0.0,
            round((datetime.now(timezone.utc) - self._started_at).total_seconds(), 2),
        )
        return SystemInfoResponse(
            app_name=self._settings.app_name,
            backend_version=self._settings.app_version,
            api_version="v1",
            phase=self._settings.phase,
            environment=self._settings.environment,
            python_version=platform.python_version(),
            operating_system=metrics.operating_system,
            architecture=metrics.architecture,
            cpu_cores=metrics.cpu_cores,
            cpu_model=metrics.cpu_model,
            system_memory_total_mb=metrics.memory_total_mb,
            system_memory_available_mb=metrics.memory_available_mb,
            uptime_seconds=uptime,
            runtime_provider=self._settings.runtime_provider,
            api_prefix=self._settings.api_v1_prefix,
            storage_backend=self._settings.storage_backend,
            registered_agents_count=registry.count(),
            supported_production_modes=[mode.value for mode in ProductionMode],
            registered_agents=[meta.agent_id for meta in agents_meta],
        )
