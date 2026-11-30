"""Non-intrusive host system inspection helpers using Python standard library."""

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class HostSystemMetrics:
    operating_system: str
    architecture: str
    cpu_cores: int | None
    cpu_model: str | None
    memory_total_mb: int | None
    memory_available_mb: int | None


@dataclass(frozen=True)
class LocalGPUInspection:
    available: bool
    device_name: str | None
    memory_total_mb: int | None
    memory_used_mb: int | None


def _read_proc_meminfo_mb() -> tuple[int | None, int | None]:
    meminfo_path = Path("/proc/meminfo")
    if not meminfo_path.exists():
        return None, None

    total_kb: int | None = None
    available_kb: int | None = None
    try:
        for line in meminfo_path.read_text(encoding="utf-8").splitlines():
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

    total_mb = total_kb // 1024 if total_kb is not None else None
    available_mb = available_kb // 1024 if available_kb is not None else None
    return total_mb, available_mb


def _read_cpu_model() -> str | None:
    cpuinfo_path = Path("/proc/cpuinfo")
    if cpuinfo_path.exists():
        try:
            for line in cpuinfo_path.read_text(encoding="utf-8").splitlines():
                if line.lower().startswith("model name") and ":" in line:
                    model = line.split(":", 1)[1].strip()
                    if model:
                        return model
        except OSError:
            pass
    proc = platform.processor().strip()
    return proc or None


def inspect_host_system() -> HostSystemMetrics:
    """Return real OS, CPU, and RAM metrics or None where unavailable."""
    total_mb, available_mb = _read_proc_meminfo_mb()
    return HostSystemMetrics(
        operating_system=f"{platform.system()} {platform.release()}".strip(),
        architecture=platform.machine() or "unknown",
        cpu_cores=os.cpu_count(),
        cpu_model=_read_cpu_model(),
        memory_total_mb=total_mb,
        memory_available_mb=available_mb,
    )


def inspect_local_gpu() -> LocalGPUInspection:
    """Safely check for a local NVIDIA GPU via nvidia-smi without shell execution."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return LocalGPUInspection(
            available=False,
            device_name=None,
            memory_total_mb=None,
            memory_used_mb=None,
        )

    try:
        result = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,memory.used",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return LocalGPUInspection(
                available=False,
                device_name=None,
                memory_total_mb=None,
                memory_used_mb=None,
            )

        first_line = result.stdout.strip().splitlines()[0]
        parts = [part.strip() for part in first_line.split(",")]
        if len(parts) < 3:
            return LocalGPUInspection(
                available=False,
                device_name=None,
                memory_total_mb=None,
                memory_used_mb=None,
            )

        total_mb = int(parts[1]) if parts[1].isdigit() else None
        used_mb = int(parts[2]) if parts[2].isdigit() else None
        return LocalGPUInspection(
            available=True,
            device_name=parts[0] or None,
            memory_total_mb=total_mb,
            memory_used_mb=used_mb,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return LocalGPUInspection(
            available=False,
            device_name=None,
            memory_total_mb=None,
            memory_used_mb=None,
        )
