"""Real multi-GPU and host hardware inspection for Colab, Kaggle, and local workers."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True, slots=True)
class GPUDeviceSnapshot:
    """Hardware telemetry for a single CUDA GPU accelerator."""

    index: int
    name: str
    total_vram_mb: int | None
    used_vram_mb: int | None
    available_vram_mb: int | None
    uuid: str | None = None
    compute_capability: str | None = None
    utilization_percent: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class HardwareSnapshot:
    """Aggregated multi-GPU, PyTorch/CUDA, RAM, disk, CPU, and OS snapshot."""

    gpus: list[GPUDeviceSnapshot]
    gpu_count: int
    cuda_available: bool
    cuda_version: str | None
    pytorch_version: str | None
    system_ram_total_mb: int | None
    system_ram_available_mb: int | None
    cpu_count: int | None
    os: str
    python_version: str
    disk_total_mb: int | None = None
    disk_available_mb: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "gpus": [gpu.to_dict() for gpu in self.gpus],
            "gpu_count": self.gpu_count,
            "cuda_available": self.cuda_available,
            "cuda_version": self.cuda_version,
            "pytorch_version": self.pytorch_version,
            "system_ram_total_mb": self.system_ram_total_mb,
            "system_ram_available_mb": self.system_ram_available_mb,
            "cpu_count": self.cpu_count,
            "os": self.os,
            "python_version": self.python_version,
            "disk_total_mb": self.disk_total_mb,
            "disk_available_mb": self.disk_available_mb,
        }


def _read_proc_meminfo_mb() -> tuple[int | None, int | None]:
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return None, None
    total_kb: int | None = None
    available_kb: int | None = None
    try:
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    total_kb = int(parts[1])
            elif line.startswith("MemAvailable:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    available_kb = int(parts[1])
    except OSError:
        return None, None
    return (
        total_kb // 1024 if total_kb is not None else None,
        available_kb // 1024 if available_kb is not None else None,
    )


def _inspect_system_ram(psutil_mod: Any | None = None) -> tuple[int | None, int | None]:
    if psutil_mod is None:
        try:
            import psutil as imported_psutil  # type: ignore

            psutil_mod = imported_psutil
        except ImportError:
            psutil_mod = None

    if psutil_mod is not None:
        try:
            vm = psutil_mod.virtual_memory()
            return int(vm.total // (1024 * 1024)), int(vm.available // (1024 * 1024))
        except Exception:
            pass

    return _read_proc_meminfo_mb()


def _inspect_disk_mb(disk_path: str | Path | None = None) -> tuple[int | None, int | None]:
    target = Path(disk_path) if disk_path else Path.cwd()
    try:
        check_target = target if target.exists() else target.parent
        usage = shutil.disk_usage(check_target)
        return int(usage.total // (1024 * 1024)), int(usage.free // (1024 * 1024))
    except OSError:
        return None, None


def _query_nvidia_smi() -> list[GPUDeviceSnapshot]:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return []
    queries = [
        "--query-gpu=index,name,memory.total,memory.used,memory.free,uuid,utilization.gpu,compute_cap",
        "--query-gpu=index,name,memory.total,memory.used,memory.free",
    ]
    for query_arg in queries:
        try:
            result = subprocess.run(
                [nvidia_smi, query_arg, "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if result.returncode != 0 or not result.stdout.strip():
                continue
            devices: list[GPUDeviceSnapshot] = []
            for row_idx, line in enumerate(result.stdout.strip().splitlines()):
                parts = [part.strip() for part in line.split(",")]
                if len(parts) < 5:
                    continue
                idx = int(parts[0]) if parts[0].isdigit() else row_idx
                name = parts[1] or f"NVIDIA GPU {idx}"
                total_mb = int(float(parts[2])) if _is_number(parts[2]) else None
                used_mb = int(float(parts[3])) if _is_number(parts[3]) else None
                avail_mb = int(float(parts[4])) if _is_number(parts[4]) else None
                if avail_mb is None and total_mb is not None and used_mb is not None:
                    avail_mb = max(0, total_mb - used_mb)
                gpu_uuid = (
                    parts[5]
                    if len(parts) > 5 and parts[5] and parts[5].lower() not in {"[n/a]", "n/a"}
                    else None
                )
                util_pct = (
                    round(float(parts[6]), 1)
                    if len(parts) > 6 and _is_number(parts[6])
                    else None
                )
                compute_cap = (
                    parts[7]
                    if len(parts) > 7 and parts[7] and parts[7].lower() not in {"[n/a]", "n/a"}
                    else None
                )
                devices.append(
                    GPUDeviceSnapshot(
                        index=idx,
                        name=name,
                        total_vram_mb=total_mb,
                        used_vram_mb=used_mb,
                        available_vram_mb=avail_mb,
                        uuid=gpu_uuid,
                        compute_capability=compute_cap,
                        utilization_percent=util_pct,
                    )
                )
            if devices:
                return devices
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
    return []


def _is_number(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def _inspect_torch(torch_mod: Any | None = None) -> tuple[str | None, str | None, bool, list[GPUDeviceSnapshot]]:
    if torch_mod is None:
        try:
            import torch as imported_torch  # type: ignore

            torch_mod = imported_torch
        except ImportError:
            return None, None, False, []

    pytorch_version = getattr(torch_mod, "__version__", None)
    version_obj = getattr(torch_mod, "version", None)
    cuda_version = getattr(version_obj, "cuda", None) if version_obj is not None else None

    cuda_mod = getattr(torch_mod, "cuda", None)
    if cuda_mod is None:
        return pytorch_version, cuda_version, False, []

    try:
        cuda_available = bool(cuda_mod.is_available())
    except Exception:
        cuda_available = False

    if not cuda_available:
        return pytorch_version, cuda_version, False, []

    try:
        count = int(cuda_mod.device_count())
    except Exception:
        count = 0

    devices: list[GPUDeviceSnapshot] = []
    for idx in range(count):
        name = f"CUDA GPU {idx}"
        total_mb: int | None = None
        used_mb: int | None = None
        avail_mb: int | None = None
        compute_cap: str | None = None
        gpu_uuid: str | None = None
        try:
            props = cuda_mod.get_device_properties(idx)
            if getattr(props, "name", None):
                name = str(props.name)
            total_memory = getattr(props, "total_memory", None)
            if total_memory:
                total_mb = int(total_memory // (1024 * 1024))
            major = getattr(props, "major", None)
            minor = getattr(props, "minor", None)
            if isinstance(major, int) and isinstance(minor, int):
                compute_cap = f"{major}.{minor}"
            raw_uuid = getattr(props, "uuid", None)
            if raw_uuid is not None:
                gpu_uuid = str(raw_uuid)
        except Exception:
            pass

        mem_get_info = getattr(cuda_mod, "mem_get_info", None)
        if callable(mem_get_info):
            try:
                free_bytes, total_bytes = mem_get_info(idx)
                total_mb = int(total_bytes // (1024 * 1024))
                avail_mb = int(free_bytes // (1024 * 1024))
                used_mb = max(0, total_mb - avail_mb)
            except Exception:
                pass

        devices.append(
            GPUDeviceSnapshot(
                index=idx,
                name=name,
                total_vram_mb=total_mb,
                used_vram_mb=used_mb,
                available_vram_mb=avail_mb,
                uuid=gpu_uuid,
                compute_capability=compute_cap,
            )
        )

    return pytorch_version, cuda_version, True, devices


def inspect_hardware(
    *,
    torch_module: Any | None = None,
    psutil_module: Any | None = None,
    nvidia_smi_fn: Callable[[], list[GPUDeviceSnapshot]] | None = None,
    disk_path: str | Path | None = None,
) -> HardwareSnapshot:
    """Collect real multi-GPU, CUDA/PyTorch, RAM, disk, CPU, and OS telemetry.

    Never invents or hardcodes GPU models or VRAM sizes. Handles CPU-only machines
    and missing optional libraries gracefully.
    """
    pytorch_version, cuda_version, torch_cuda_available, torch_gpus = _inspect_torch(torch_module)
    smi_gpus = nvidia_smi_fn() if nvidia_smi_fn is not None else _query_nvidia_smi()

    merged_by_index: dict[int, GPUDeviceSnapshot] = {gpu.index: gpu for gpu in torch_gpus}
    for smi_gpu in smi_gpus:
        existing = merged_by_index.get(smi_gpu.index)
        if existing is None:
            merged_by_index[smi_gpu.index] = smi_gpu
        else:
            merged_by_index[smi_gpu.index] = GPUDeviceSnapshot(
                index=smi_gpu.index,
                name=smi_gpu.name or existing.name,
                total_vram_mb=(
                    smi_gpu.total_vram_mb
                    if smi_gpu.total_vram_mb is not None
                    else existing.total_vram_mb
                ),
                used_vram_mb=(
                    smi_gpu.used_vram_mb
                    if smi_gpu.used_vram_mb is not None
                    else existing.used_vram_mb
                ),
                available_vram_mb=(
                    smi_gpu.available_vram_mb
                    if smi_gpu.available_vram_mb is not None
                    else existing.available_vram_mb
                ),
                uuid=smi_gpu.uuid or existing.uuid,
                compute_capability=existing.compute_capability or smi_gpu.compute_capability,
                utilization_percent=(
                    smi_gpu.utilization_percent
                    if smi_gpu.utilization_percent is not None
                    else existing.utilization_percent
                ),
            )

    gpus = [merged_by_index[idx] for idx in sorted(merged_by_index)]
    cuda_available = torch_cuda_available or len(smi_gpus) > 0
    ram_total_mb, ram_available_mb = _inspect_system_ram(psutil_module)
    disk_total_mb, disk_available_mb = _inspect_disk_mb(disk_path)

    return HardwareSnapshot(
        gpus=gpus,
        gpu_count=len(gpus),
        cuda_available=cuda_available,
        cuda_version=cuda_version,
        pytorch_version=pytorch_version,
        system_ram_total_mb=ram_total_mb,
        system_ram_available_mb=ram_available_mb,
        cpu_count=os.cpu_count(),
        os=f"{platform.system()} {platform.release()}".strip(),
        python_version=platform.python_version(),
        disk_total_mb=disk_total_mb,
        disk_available_mb=disk_available_mb,
    )
