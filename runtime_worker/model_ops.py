"""Worker-side allowlisted AI model operation runner for Colab, Kaggle, and local workers."""

from __future__ import annotations

import threading
from typing import Any, Callable

from model_manager import (
    DownloadCancelledError,
    GPUAllocationStrategy,
    GPUDeviceSnapshotInfo,
    GPUResourceManager,
    HardwareProfile,
    ModelCacheManager,
    ModelDownloadManager,
    ModelLifecycleManager,
    ModelOperationStatus,
    ModelOperationType,
    ModelRegistry,
    PrecisionMode,
    StoragePersistenceType,
)
from model_manager.schemas import ModelDefinition
from runtime_worker.authentication import RuntimeAuthenticator
from runtime_worker.client import WorkerClientError, WorkerHttpClient
from runtime_worker.hardware import HardwareSnapshot, inspect_hardware


class WorkerModelOperationsRunner:
    """Polls allowlisted model operations from FastAPI and executes them on the active GPU runtime."""

    def __init__(
        self,
        *,
        authenticator: RuntimeAuthenticator,
        client: WorkerHttpClient,
        provider: str,
        cache_dir: str = "./model_cache",
        persistence_type: str | StoragePersistenceType = StoragePersistenceType.TEMPORARY_SESSION,
        poll_interval_seconds: float = 2.5,
        hardware_inspector: Callable[[], HardwareSnapshot] = inspect_hardware,
        download_fetcher: Any | None = None,
    ) -> None:
        self._auth = authenticator
        self._client = client
        self._provider = provider
        self._poll_interval = max(0.5, float(poll_interval_seconds))
        self._hardware_inspector = hardware_inspector

        self.registry = ModelRegistry()
        self.cache = ModelCacheManager(cache_dir, persistence_type=persistence_type)
        self.downloader = ModelDownloadManager(self.cache, fetcher=download_fetcher)
        self.resources = GPUResourceManager()
        self.lifecycle = ModelLifecycleManager(
            registry=self.registry,
            cache_manager=self.cache,
            resource_manager=self.resources,
        )

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_operation: Callable[[dict[str, Any]], None] | None = None

    def build_hardware_profile(self, session_id: str | None = None) -> HardwareProfile:
        snap = self._hardware_inspector()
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
            )
            for g in snap.gpus
        ]
        annotated = self.resources.annotate_devices(devices, session_id=session_id)
        return HardwareProfile(
            gpus=annotated,
            cuda_available=snap.cuda_available,
            cuda_version=snap.cuda_version,
            pytorch_version=snap.pytorch_version,
            system_ram_total_mb=snap.system_ram_total_mb,
            system_ram_available_mb=snap.system_ram_available_mb,
            disk_total_mb=snap.disk_total_mb,
            disk_available_mb=snap.disk_available_mb,
            runtime_connected=True,
            provider=self._provider,
        )

    def sync_state(self) -> None:
        creds = self._auth.credentials
        if creds is None:
            return
        snap = self._hardware_inspector()
        payload = {
            "session_id": creds.session_id,
            "cache_dir": str(self.cache.cache_dir),
            "persistence_type": self.cache.persistence_type.value,
            "cache_entries": [entry.to_dict() for entry in self.cache.list_entries(verify_integrity=False)],
            "loaded_models": [inst.to_dict() for inst in self.lifecycle.list_loaded()],
            "reservations": [res.to_dict() for res in self.resources.list_reservations()],
            "hardware": snap.to_dict(),
        }
        try:
            self._client.post_json(
                "/api/v1/models/worker/state",
                payload,
                headers=self._auth.auth_headers(),
                retry=False,
            )
        except WorkerClientError:
            pass

    def poll_once(self) -> int:
        creds = self._auth.credentials
        if creds is None:
            return 0
        try:
            response = self._client.get_json(
                f"/api/v1/models/worker/operations/pending?session_id={creds.session_id}",
                headers=self._auth.auth_headers(),
                retry=False,
            )
        except WorkerClientError:
            return 0

        data = response.get("data") if isinstance(response.get("data"), dict) else response
        operations = data.get("operations") if isinstance(data, dict) else None
        if not isinstance(operations, list):
            return 0

        cancel_ids = data.get("cancel_operation_ids") or []
        for cid in cancel_ids:
            self.downloader.cancel_download(str(cid))

        executed = 0
        for op in operations:
            if not isinstance(op, dict):
                continue
            self.execute_operation(op)
            executed += 1
        return executed

    def execute_operation(self, op: dict[str, Any]) -> dict[str, Any]:
        creds = self._auth.credentials
        session_id = creds.session_id if creds else op.get("runtime_session_id")
        operation_id = str(op["operation_id"])
        raw_type = str(op.get("operation_type") or "")
        model_id = str(op.get("model_id") or "")
        params = op.get("parameters") if isinstance(op.get("parameters"), dict) else {}

        # Register model metadata if provided dynamically (validated by ModelDefinition.from_dict)
        if isinstance(op.get("model_definition"), dict):
            try:
                defn = ModelDefinition.from_dict(op["model_definition"])
                if self.registry.get(defn.model_id) is None:
                    self.registry.register_custom(defn)
            except ValueError:
                pass

        try:
            op_type = ModelOperationType(raw_type)
        except ValueError:
            result = {
                "operation_id": operation_id,
                "status": ModelOperationStatus.FAILED.value,
                "progress_percent": 0.0,
                "message": f"Rejected unsupported operation_type '{raw_type}'.",
                "error_message": f"Operation '{raw_type}' is not in the worker allowlist.",
            }
            self._report_operation(result)
            return result

        self._report_operation(
            {
                "operation_id": operation_id,
                "status": ModelOperationStatus.RUNNING.value,
                "progress_percent": 5.0,
                "message": f"Worker executing {op_type.value}...",
            }
        )

        try:
            result_payload: dict[str, Any] = {}
            message = f"{op_type.value} completed."

            if op_type == ModelOperationType.DOWNLOAD_MODEL:
                model = self.registry.require(model_id)

                def _on_progress(progress: Any) -> None:
                    self._report_operation(
                        {
                            "operation_id": operation_id,
                            "status": progress.status.value,
                            "progress_percent": progress.progress_percent,
                            "downloaded_bytes": progress.downloaded_bytes,
                            "total_bytes": progress.total_bytes,
                            "speed_mbps": progress.speed_mbps,
                            "message": progress.message,
                        }
                    )

                entry = self.downloader.download_model(
                    model,
                    operation_id=operation_id,
                    version=params.get("version"),
                    progress_callback=_on_progress,
                )
                result_payload = {"cache_entry": entry.to_dict()}
                message = f"Downloaded and verified {model.display_name}."

            elif op_type == ModelOperationType.VALIDATE_MODEL:
                entry = self.cache.get_entry(model_id, verify_integrity=True)
                if entry is None or not entry.is_complete:
                    raise RuntimeError(
                        (entry.error_message if entry else None)
                        or f"Cache for '{model_id}' is missing or incomplete."
                    )
                result_payload = {"cache_entry": entry.to_dict()}
                message = f"Validated checksum for '{model_id}'."

            elif op_type == ModelOperationType.LOAD_MODEL:
                hw = self.build_hardware_profile(session_id=session_id)
                precision = (
                    PrecisionMode(str(params["precision"]))
                    if params.get("precision")
                    else None
                )
                strategy = (
                    GPUAllocationStrategy(str(params["strategy"]))
                    if params.get("strategy")
                    else None
                )
                gpu_index = (
                    int(params["gpu_index"]) if params.get("gpu_index") is not None else None
                )
                instance = self.lifecycle.load_model(
                    model_id,
                    hardware=hw,
                    runtime_session_id=session_id,
                    precision=precision,
                    target_gpu_index=gpu_index,
                    strategy=strategy,
                )
                result_payload = {"loaded_instance": instance.to_dict()}
                message = f"Loaded '{model_id}' on GPU(s) {instance.gpu_indices}."

            elif op_type == ModelOperationType.UNLOAD_MODEL:
                unloaded = self.lifecycle.unload_model(model_id, runtime_session_id=session_id)
                result_payload = {"unloaded": unloaded}
                message = f"Unloaded '{model_id}' and cleared GPU reservations."

            elif op_type == ModelOperationType.RELOAD_MODEL:
                hw = self.build_hardware_profile(session_id=session_id)
                precision = (
                    PrecisionMode(str(params["precision"]))
                    if params.get("precision")
                    else None
                )
                gpu_index = (
                    int(params["gpu_index"]) if params.get("gpu_index") is not None else None
                )
                instance = self.lifecycle.reload_model(
                    model_id,
                    hardware=hw,
                    runtime_session_id=session_id,
                    precision=precision,
                    target_gpu_index=gpu_index,
                )
                result_payload = {"loaded_instance": instance.to_dict()}
                message = f"Reloaded '{model_id}'."

            elif op_type == ModelOperationType.DELETE_CACHE:
                self.lifecycle.unload_model(model_id, runtime_session_id=session_id)
                model_obj = self.registry.get(model_id)
                removed = self.cache.delete_model_cache(
                    model_id, category=model_obj.category if model_obj else None
                )
                result_payload = {"deleted": removed}
                message = f"Removed cached files for '{model_id}'."

            elif op_type == ModelOperationType.HEALTH_CHECK:
                hw = self.build_hardware_profile(session_id=session_id)
                health = self.lifecycle.health_check(model_id, hardware=hw)
                result_payload = {"health": health.to_dict()}
                message = f"Health check for '{model_id}': {health.status}."

            elif op_type == ModelOperationType.INSTALL_DEPENDENCIES:
                pkgs = [str(p) for p in (params.get("packages") or [])]
                installed = self.lifecycle.install_allowlisted_dependencies(pkgs)
                result_payload = {"installed_packages": installed}
                message = (
                    f"Installed dependencies: {', '.join(installed)}."
                    if installed
                    else "All requested allowlisted dependencies already present."
                )

            elif op_type == ModelOperationType.HARDWARE_REFRESH:
                snap = self._hardware_inspector()
                result_payload = {"hardware": snap.to_dict()}
                message = "Refreshed GPU and disk telemetry."

            report = {
                "operation_id": operation_id,
                "status": ModelOperationStatus.COMPLETED.value,
                "progress_percent": 100.0,
                "message": message,
                "result": result_payload,
            }
            self._report_operation(report)
            self.sync_state()
            if self._on_operation is not None:
                self._on_operation(report)
            return report

        except DownloadCancelledError as exc:
            report = {
                "operation_id": operation_id,
                "status": ModelOperationStatus.CANCELLED.value,
                "progress_percent": 0.0,
                "message": str(exc),
                "error_message": str(exc),
            }
            self._report_operation(report)
            self.sync_state()
            return report
        except Exception as exc:
            report = {
                "operation_id": operation_id,
                "status": ModelOperationStatus.FAILED.value,
                "progress_percent": 0.0,
                "message": f"Operation '{op_type.value}' failed.",
                "error_message": str(exc),
            }
            self._report_operation(report)
            self.sync_state()
            return report

    def _report_operation(self, payload: dict[str, Any]) -> None:
        creds = self._auth.credentials
        if creds is None:
            return
        op_id = str(payload["operation_id"])
        body = {
            "session_id": creds.session_id,
            **payload,
        }
        try:
            self._client.post_json(
                f"/api/v1/models/worker/operations/{op_id}/report",
                body,
                headers=self._auth.auth_headers(),
                retry=False,
            )
        except WorkerClientError:
            pass

    def start_background(self, on_operation: Callable[[dict[str, Any]], None] | None = None) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._on_operation = on_operation
        self._stop_event.clear()
        self.sync_state()
        self._thread = threading.Thread(
            target=self._loop,
            name="docustudio-model-ops",
            daemon=True,
        )
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            if self._auth.credentials is not None:
                self.poll_once()
            self._stop_event.wait(self._poll_interval)

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        creds = self._auth.credentials
        if creds is not None:
            self.lifecycle.handle_session_disconnect(creds.session_id)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
