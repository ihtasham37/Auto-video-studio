"""Independent per-GPU resource allocation, reservation tracking, and lock manager."""

from __future__ import annotations

import threading
import uuid
from typing import Iterable

from model_manager.schemas import (
    GPUAllocationStrategy,
    GPUDeviceSnapshotInfo,
    GPUReservation,
    PrecisionMode,
)


class GPUAllocationError(RuntimeError):
    """Raised when GPU VRAM or device locking cannot satisfy an allocation request."""


class GPUResourceManager:
    """Manages per-GPU locks and independent VRAM reservations across single or multi-GPU rigs.

    CRITICAL INVARIANT: Multi-GPU VRAM is NEVER pooled into a single memory pool unless
    the caller explicitly selects `MULTI_GPU_BALANCED` for a multi-GPU-capable model.
    """

    def __init__(self) -> None:
        self._guard = threading.RLock()
        self._reservations: dict[str, GPUReservation] = {}
        self._gpu_busy: set[int] = set()

    def list_reservations(self, *, session_id: str | None = None) -> list[GPUReservation]:
        with self._guard:
            items = list(self._reservations.values())
            if session_id is not None:
                items = [r for r in items if r.runtime_session_id == session_id]
            return items

    def reserved_mb_by_gpu(self, *, session_id: str | None = None) -> dict[int, int]:
        with self._guard:
            totals: dict[int, int] = {}
            for res in self._reservations.values():
                if session_id is not None and res.runtime_session_id != session_id:
                    continue
                totals[res.gpu_index] = totals.get(res.gpu_index, 0) + res.reserved_vram_mb
            return totals

    def annotate_devices(
        self,
        devices: Iterable[GPUDeviceSnapshotInfo],
        *,
        session_id: str | None = None,
    ) -> list[GPUDeviceSnapshotInfo]:
        reserved = self.reserved_mb_by_gpu(session_id=session_id)
        annotated: list[GPUDeviceSnapshotInfo] = []
        for dev in devices:
            dev_reserved = reserved.get(dev.index, 0)
            annotated.append(
                GPUDeviceSnapshotInfo(
                    index=dev.index,
                    name=dev.name,
                    total_vram_mb=dev.total_vram_mb,
                    used_vram_mb=dev.used_vram_mb,
                    available_vram_mb=dev.available_vram_mb,
                    uuid=dev.uuid,
                    compute_capability=dev.compute_capability,
                    utilization_percent=dev.utilization_percent,
                    reserved_vram_mb=dev_reserved,
                )
            )
        return annotated

    def allocate(
        self,
        *,
        model_id: str,
        required_vram_mb: int,
        devices: list[GPUDeviceSnapshotInfo],
        runtime_session_id: str | None,
        precision: PrecisionMode,
        strategy: GPUAllocationStrategy = GPUAllocationStrategy.SINGLE_GPU,
        target_gpu_index: int | None = None,
        supports_multi_gpu: bool = False,
        exclusive_gpu: bool = False,
    ) -> list[GPUReservation]:
        """Reserve independent per-GPU VRAM for a model load without pooling across GPUs."""
        with self._guard:
            annotated = self.annotate_devices(devices, session_id=runtime_session_id)
            if strategy == GPUAllocationStrategy.CPU_OFFLOAD and not annotated:
                return []
            if not annotated:
                raise GPUAllocationError("No CUDA GPUs are available for model allocation.")

            # Prevent two concurrent loads/exclusive locks on the same GPU
            if target_gpu_index is not None:
                candidates = [g for g in annotated if g.index == target_gpu_index]
                if not candidates:
                    raise GPUAllocationError(f"Target GPU index {target_gpu_index} does not exist.")
            else:
                candidates = annotated

            if strategy == GPUAllocationStrategy.MULTI_GPU_BALANCED:
                if not supports_multi_gpu:
                    raise GPUAllocationError(
                        f"Model '{model_id}' does not support multi-GPU sharding; refusing to pool GPU VRAM."
                    )
                if len(candidates) < 2:
                    raise GPUAllocationError(
                        "multi_gpu_balanced strategy requires at least 2 active GPUs."
                    )
                for dev in candidates:
                    if dev.index in self._gpu_busy:
                        raise GPUAllocationError(
                            f"GPU {dev.index} is busy with another active load/unload operation."
                        )
                # Allocate proportional slice across available GPUs
                sorted_devs = sorted(
                    candidates,
                    key=lambda d: d.unreserved_available_vram_mb or 0,
                    reverse=True,
                )
                remaining = max(0, required_vram_mb)
                created: list[GPUReservation] = []
                for dev in sorted_devs:
                    free_mb = dev.unreserved_available_vram_mb or 0
                    if free_mb <= 0 or remaining <= 0:
                        continue
                    take_mb = min(free_mb, remaining)
                    created.append(
                        GPUReservation(
                            reservation_id=f"res_{uuid.uuid4().hex[:12]}",
                            model_id=model_id,
                            gpu_index=dev.index,
                            gpu_uuid=dev.uuid,
                            reserved_vram_mb=take_mb,
                            runtime_session_id=runtime_session_id,
                            strategy=strategy,
                            precision=precision,
                        )
                    )
                    remaining -= take_mb
                if remaining > 0 or not created:
                    raise GPUAllocationError(
                        f"Combined unreserved multi-GPU VRAM is insufficient ({required_vram_mb} MB needed)."
                    )
                for res in created:
                    self._reservations[res.reservation_id] = res
                    if exclusive_gpu:
                        self._gpu_busy.add(res.gpu_index)
                return created

            # Single-GPU or CPU-offload targeting one explicit GPU
            sorted_devs = sorted(
                candidates,
                key=lambda d: d.unreserved_available_vram_mb or 0,
                reverse=True,
            )
            chosen: GPUDeviceSnapshotInfo | None = None
            for dev in sorted_devs:
                if dev.index in self._gpu_busy:
                    continue
                free_mb = dev.unreserved_available_vram_mb
                if free_mb is None:
                    continue
                if free_mb >= required_vram_mb:
                    chosen = dev
                    break

            if chosen is None:
                best_free = sorted_devs[0].unreserved_available_vram_mb or 0
                raise GPUAllocationError(
                    f"Insufficient independent GPU VRAM for '{model_id}': "
                    f"needs {required_vram_mb} MB, best eligible GPU {sorted_devs[0].index} has {best_free} MB unreserved."
                )

            res = GPUReservation(
                reservation_id=f"res_{uuid.uuid4().hex[:12]}",
                model_id=model_id,
                gpu_index=chosen.index,
                gpu_uuid=chosen.uuid,
                reserved_vram_mb=max(0, required_vram_mb),
                runtime_session_id=runtime_session_id,
                strategy=strategy,
                precision=precision,
            )
            self._reservations[res.reservation_id] = res
            if exclusive_gpu:
                self._gpu_busy.add(chosen.index)
            return [res]

    def mark_gpu_busy(self, gpu_indices: Iterable[int]) -> None:
        with self._guard:
            self._gpu_busy.update(gpu_indices)

    def clear_gpu_busy(self, gpu_indices: Iterable[int]) -> None:
        with self._guard:
            for idx in gpu_indices:
                self._gpu_busy.discard(idx)

    def release_for_model(self, model_id: str, *, runtime_session_id: str | None = None) -> int:
        with self._guard:
            to_remove = [
                res_id
                for res_id, res in self._reservations.items()
                if res.model_id == model_id
                and (runtime_session_id is None or res.runtime_session_id == runtime_session_id)
            ]
            for res_id in to_remove:
                res = self._reservations.pop(res_id)
                self._gpu_busy.discard(res.gpu_index)
            return len(to_remove)

    def release_for_session(self, runtime_session_id: str) -> int:
        with self._guard:
            to_remove = [
                res_id
                for res_id, res in self._reservations.items()
                if res.runtime_session_id == runtime_session_id
            ]
            for res_id in to_remove:
                res = self._reservations.pop(res_id)
                self._gpu_busy.discard(res.gpu_index)
            return len(to_remove)

    def clear_all(self) -> int:
        with self._guard:
            count = len(self._reservations)
            self._reservations.clear()
            self._gpu_busy.clear()
            return count
