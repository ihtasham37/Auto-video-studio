"""Model health monitoring for loaded instances, GPU integrity, and cache state."""

from __future__ import annotations

from model_manager.cache import ModelCacheManager
from model_manager.schemas import (
    HardwareProfile,
    LoadedModelRecord,
    ModelHealthReport,
    ModelLoadStatus,
    utcnow_iso,
)


class ModelHealthMonitor:
    """Checks loaded model readiness, worker connectivity, GPU availability, and cache state."""

    def __init__(self, cache_manager: ModelCacheManager) -> None:
        self._cache = cache_manager

    def check(
        self,
        instance: LoadedModelRecord,
        hardware: HardwareProfile,
        *,
        heartbeat_stale: bool = False,
    ) -> ModelHealthReport:
        now = utcnow_iso()
        issues: list[str] = []

        if instance.load_status != ModelLoadStatus.LOADED:
            issues.append(f"Instance load_status is '{instance.load_status.value}', not 'loaded'.")
        if instance.error_message:
            issues.append(instance.error_message)
        if not hardware.runtime_connected:
            issues.append("Target runtime worker is not currently connected.")
        if heartbeat_stale:
            issues.append("Runtime worker heartbeat is stale or delayed.")

        cache_entry = self._cache.get_entry(instance.model_id, verify_integrity=False)
        cache_present = bool(cache_entry is not None and cache_entry.is_complete)
        if not cache_present:
            issues.append("Model weight cache is missing or incomplete on the active storage.")

        gpu_map = {gpu.index: gpu for gpu in hardware.gpus}
        for gpu_idx in instance.gpu_indices:
            gpu = gpu_map.get(gpu_idx)
            if gpu is None:
                issues.append(f"Assigned GPU index {gpu_idx} is no longer present in hardware telemetry.")
            elif gpu.total_vram_mb is not None and gpu.available_vram_mb is not None:
                if gpu.available_vram_mb <= 64:
                    issues.append(
                        f"GPU {gpu_idx} ({gpu.name}) free VRAM critically low ({gpu.available_vram_mb} MB)."
                    )

        healthy = len(issues) == 0
        status_label = "healthy" if healthy else ("degraded" if hardware.runtime_connected else "unhealthy")

        instance.last_health_check = now
        instance.health_status = status_label
        return ModelHealthReport(
            model_id=instance.model_id,
            instance_id=instance.instance_id,
            healthy=healthy,
            status=status_label,
            checked_at=now,
            gpu_indices=list(instance.gpu_indices),
            vram_consumed_mb=instance.vram_consumed_mb,
            cache_present=cache_present,
            runtime_connected=hardware.runtime_connected,
            issues=issues,
        )
