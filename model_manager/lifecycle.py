"""Model lifecycle manager handling safe loading, unloading, reloading, and validation."""

from __future__ import annotations

import gc
import importlib.util
import re
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Callable

from model_manager.cache import ModelCacheManager
from model_manager.compatibility import ModelCompatibilityAnalyzer
from model_manager.health import ModelHealthMonitor
from model_manager.registry import ModelRegistry
from model_manager.resource_manager import GPUAllocationError, GPUResourceManager
from model_manager.schemas import (
    GPUAllocationStrategy,
    HardwareProfile,
    LoadedModelRecord,
    ModelDefinition,
    ModelHealthReport,
    ModelLoadStatus,
    PrecisionMode,
    utcnow_iso,
)

_SAFE_PACKAGE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_ALLOWED_INSTALLABLE_PACKAGES = frozenset(
    {
        "huggingface_hub",
        "safetensors",
        "accelerate",
        "transformers",
        "diffusers",
        "bitsandbytes",
        "sentencepiece",
        "einops",
        "protobuf",
    }
)


def _clear_cuda_cache() -> None:
    gc.collect()
    try:
        import torch  # type: ignore

        if getattr(torch, "cuda", None) is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
            if hasattr(torch.cuda, "ipc_collect"):
                torch.cuda.ipc_collect()
    except Exception:
        pass


def _default_model_validator(model: ModelDefinition, cache_path: str) -> dict[str, Any]:
    """Validate cached weights on disk without executing AI generation pipelines."""
    from pathlib import Path

    root = Path(cache_path)
    if not root.exists():
        raise RuntimeError(f"Cached directory '{cache_path}' does not exist.")
    files = [p for p in root.rglob("*") if p.is_file()]
    if not files:
        raise RuntimeError(f"Cached directory '{cache_path}' contains no weight files.")
    return {
        "validated": True,
        "file_count": len(files),
        "total_bytes": sum(p.stat().st_size for p in files),
    }


class ModelLifecycleManager:
    """Coordinates explicit model loading, unloading, reloading, and health verification.

    Does NOT perform AI generation pipelines (strictly Phase 6 scope).
    """

    def __init__(
        self,
        *,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        resource_manager: GPUResourceManager,
        compatibility_analyzer: ModelCompatibilityAnalyzer | None = None,
        health_monitor: ModelHealthMonitor | None = None,
        load_hook: Callable[[ModelDefinition, str, PrecisionMode, list[int]], dict[str, Any]] | None = None,
        unload_hook: Callable[[LoadedModelRecord], None] | None = None,
    ) -> None:
        self._registry = registry
        self._cache = cache_manager
        self._resources = resource_manager
        self._compat = compatibility_analyzer or ModelCompatibilityAnalyzer()
        self._health = health_monitor or ModelHealthMonitor(cache_manager)
        self._load_hook = load_hook
        self._unload_hook = unload_hook
        self._guard = threading.RLock()
        self._loaded: dict[str, LoadedModelRecord] = {}

    def list_loaded(self, *, session_id: str | None = None) -> list[LoadedModelRecord]:
        with self._guard:
            items = list(self._loaded.values())
            if session_id is not None:
                items = [item for item in items if item.runtime_session_id == session_id]
            return items

    def get_loaded(self, model_id: str) -> LoadedModelRecord | None:
        with self._guard:
            return self._loaded.get(model_id)

    def load_model(
        self,
        model_id: str,
        *,
        hardware: HardwareProfile,
        runtime_session_id: str | None = None,
        precision: PrecisionMode | None = None,
        target_gpu_index: int | None = None,
        strategy: GPUAllocationStrategy | None = None,
        allow_cpu_offload: bool = True,
    ) -> LoadedModelRecord:
        model = self._registry.require(model_id)
        cache_entry = self._cache.get_entry(model_id, verify_integrity=True)
        if cache_entry is None or not cache_entry.is_complete:
            raise RuntimeError(
                f"Model '{model.display_name}' is not downloaded or cache verification failed. "
                "Download the model weights before loading."
            )

        with self._guard:
            existing = self._loaded.get(model_id)
            if existing is not None and existing.load_status == ModelLoadStatus.LOADED:
                self._cache.touch_last_used(model_id)
                return existing

        # Annotate hardware with existing GPU reservations so VRAM checks are accurate
        annotated_gpus = self._resources.annotate_devices(
            hardware.gpus, session_id=runtime_session_id
        )
        effective_hw = HardwareProfile(
            gpus=annotated_gpus,
            cuda_available=hardware.cuda_available,
            cuda_version=hardware.cuda_version,
            pytorch_version=hardware.pytorch_version,
            system_ram_total_mb=hardware.system_ram_total_mb,
            system_ram_available_mb=hardware.system_ram_available_mb,
            disk_total_mb=hardware.disk_total_mb,
            disk_available_mb=hardware.disk_available_mb,
            installed_packages=hardware.installed_packages,
            runtime_connected=hardware.runtime_connected,
            provider=hardware.provider,
        )

        report = self._compat.analyze(
            model,
            effective_hw,
            requested_precision=precision,
            requested_gpu_index=target_gpu_index,
            allow_cpu_offload=allow_cpu_offload,
            require_disk_for_download=False,
            already_cached=True,
        )
        if not report.compatible:
            raise RuntimeError(
                "; ".join(report.reasons)
                or f"Model '{model_id}' is incompatible with active hardware ({report.status.value})."
            )

        chosen_precision = precision or report.recommended_precision or model.default_precision
        chosen_strategy = strategy or report.recommended_strategy
        if chosen_strategy == GPUAllocationStrategy.MULTI_GPU_BALANCED and not model.supports_multi_gpu:
            raise GPUAllocationError(
                f"Model '{model_id}' does not support multi-GPU execution."
            )

        required_vram_mb = int(round(report.estimated_vram_required_gb * 1024))
        reservations = self._resources.allocate(
            model_id=model_id,
            required_vram_mb=required_vram_mb,
            devices=hardware.gpus,
            runtime_session_id=runtime_session_id,
            precision=chosen_precision,
            strategy=chosen_strategy,
            target_gpu_index=target_gpu_index,
            supports_multi_gpu=model.supports_multi_gpu,
            exclusive_gpu=False,
        )

        gpu_indices = [res.gpu_index for res in reservations] or list(report.recommended_gpu_indices)
        started = time.monotonic()
        try:
            self._resources.mark_gpu_busy(gpu_indices)
            hook_result = (
                self._load_hook(model, cache_entry.local_path, chosen_precision, gpu_indices)
                if self._load_hook is not None
                else _default_model_validator(model, cache_entry.local_path)
            )
            elapsed = round(time.monotonic() - started, 3)
            vram_consumed_mb = int(
                hook_result.get("vram_consumed_mb")
                or sum(res.reserved_vram_mb for res in reservations)
            )
            instance = LoadedModelRecord(
                instance_id=f"inst_{uuid.uuid4().hex[:12]}",
                model_id=model_id,
                runtime_session_id=runtime_session_id,
                load_status=ModelLoadStatus.LOADED,
                gpu_indices=gpu_indices,
                precision=chosen_precision,
                strategy=chosen_strategy,
                vram_consumed_mb=vram_consumed_mb,
                load_time_seconds=elapsed,
                loaded_at=utcnow_iso(),
                last_health_check=utcnow_iso(),
                health_status="healthy",
                error_message=None,
            )
            with self._guard:
                self._loaded[model_id] = instance
            self._cache.touch_last_used(model_id)
            return instance
        except Exception as exc:
            self._resources.release_for_model(model_id, runtime_session_id=runtime_session_id)
            _clear_cuda_cache()
            raise RuntimeError(f"Failed to load '{model.display_name}': {exc}") from exc
        finally:
            self._resources.clear_gpu_busy(gpu_indices)

    def unload_model(
        self,
        model_id: str,
        *,
        runtime_session_id: str | None = None,
    ) -> bool:
        with self._guard:
            existing = self._loaded.get(model_id)
            if existing is None:
                self._resources.release_for_model(model_id, runtime_session_id=runtime_session_id)
                return False
            existing.load_status = ModelLoadStatus.UNLOADING
            gpu_indices = list(existing.gpu_indices)

        try:
            self._resources.mark_gpu_busy(gpu_indices)
            if self._unload_hook is not None:
                self._unload_hook(existing)
        finally:
            self._resources.clear_gpu_busy(gpu_indices)
            self._resources.release_for_model(model_id, runtime_session_id=runtime_session_id)
            _clear_cuda_cache()
            with self._guard:
                self._loaded.pop(model_id, None)
        return True

    def reload_model(
        self,
        model_id: str,
        *,
        hardware: HardwareProfile,
        runtime_session_id: str | None = None,
        precision: PrecisionMode | None = None,
        target_gpu_index: int | None = None,
        strategy: GPUAllocationStrategy | None = None,
    ) -> LoadedModelRecord:
        self.unload_model(model_id, runtime_session_id=runtime_session_id)
        return self.load_model(
            model_id,
            hardware=hardware,
            runtime_session_id=runtime_session_id,
            precision=precision,
            target_gpu_index=target_gpu_index,
            strategy=strategy,
        )

    def health_check(
        self,
        model_id: str,
        *,
        hardware: HardwareProfile,
        heartbeat_stale: bool = False,
    ) -> ModelHealthReport:
        with self._guard:
            instance = self._loaded.get(model_id)
        if instance is None:
            cache_entry = self._cache.get_entry(model_id, verify_integrity=False)
            return ModelHealthReport(
                model_id=model_id,
                instance_id=None,
                healthy=False,
                status="not_loaded",
                checked_at=utcnow_iso(),
                gpu_indices=[],
                vram_consumed_mb=0,
                cache_present=bool(cache_entry and cache_entry.is_complete),
                runtime_connected=hardware.runtime_connected,
                issues=["Model is not currently loaded in GPU memory."],
            )
        return self._health.check(instance, hardware, heartbeat_stale=heartbeat_stale)

    def handle_session_disconnect(self, runtime_session_id: str) -> int:
        with self._guard:
            affected_ids = [
                mid
                for mid, rec in self._loaded.items()
                if rec.runtime_session_id == runtime_session_id
            ]
            for mid in affected_ids:
                self._loaded.pop(mid, None)
        self._resources.release_for_session(runtime_session_id)
        return len(affected_ids)

    def install_allowlisted_dependencies(self, packages: list[str]) -> list[str]:
        """Install only strictly allowlisted Python packages without shell=True."""
        to_install: list[str] = []
        for raw_pkg in packages:
            pkg = raw_pkg.strip().lower()
            if not _SAFE_PACKAGE_PATTERN.match(pkg) or pkg not in _ALLOWED_INSTALLABLE_PACKAGES:
                raise ValueError(
                    f"Package '{raw_pkg}' is not in the allowlisted AI dependency list."
                )
            if importlib.util.find_spec(pkg.replace("-", "_")) is None:
                to_install.append(pkg)

        if not to_install:
            return []

        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "-q", *to_install],
            timeout=300,
        )
        return to_install
