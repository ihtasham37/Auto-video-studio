"""Hardware and dependency compatibility analyzer for AI models."""

from __future__ import annotations

import importlib.util
from typing import Iterable

from model_manager.schemas import (
    CompatibilityReport,
    GPUAllocationStrategy,
    GPUDeviceSnapshotInfo,
    HardwareProfile,
    ModelCompatibilityStatus,
    ModelDefinition,
    PrecisionMode,
)


def _parse_compute_cap(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    parts = value.strip().split(".")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    return int(parts[0]), int(parts[1])


def _installed_package_check(pkg: str, installed_packages: set[str] | None) -> bool:
    normalized = pkg.strip().lower().replace("-", "_")
    if installed_packages is not None:
        return normalized in {p.strip().lower().replace("-", "_") for p in installed_packages}
    return importlib.util.find_spec(normalized) is not None


def _precision_vram_gb(model: ModelDefinition, precision: PrecisionMode) -> float:
    if precision.value in model.optimized_vram_gb:
        return float(model.optimized_vram_gb[precision.value])
    base = float(model.recommended_vram_gb or model.min_vram_gb or 0.0)
    if precision == PrecisionMode.FP32:
        return round(base * 1.8, 2)
    if precision in {PrecisionMode.INT8, PrecisionMode.FP8}:
        return round(max(model.min_vram_gb, base * 0.6), 2)
    if precision == PrecisionMode.INT4:
        return round(max(model.min_vram_gb * 0.75, base * 0.4), 2)
    return base


class ModelCompatibilityAnalyzer:
    """Evaluates whether a model can run cleanly or with optimization on target hardware.

    Enforces independent per-GPU VRAM checking (never pooling multi-GPU memory unless
    a model explicitly supports `supports_multi_gpu`).
    """

    def analyze(
        self,
        model: ModelDefinition,
        hardware: HardwareProfile,
        *,
        requested_precision: PrecisionMode | None = None,
        requested_gpu_index: int | None = None,
        allow_cpu_offload: bool = True,
        require_disk_for_download: bool = False,
        already_cached: bool = False,
    ) -> CompatibilityReport:
        reasons: list[str] = []
        warnings: list[str] = []
        optimizations: list[str] = []

        if not model.specs_verified:
            warnings.append(
                model.verification_note
                or "Model VRAM/resource requirements are estimated; validate on your active GPU before large jobs."
            )

        # 1. Dependency checks (skipped/annotated only when known locally or provided by worker)
        missing_deps: list[str] = []
        if hardware.installed_packages is not None or hardware.provider == "local":
            for dep in model.required_dependencies:
                if not _installed_package_check(dep, hardware.installed_packages):
                    missing_deps.append(dep)

        # 2. Check hardware visibility
        if not hardware.runtime_connected and hardware.provider in {"none", "colab", "kaggle"} and not hardware.gpus:
            return CompatibilityReport(
                model_id=model.model_id,
                status=ModelCompatibilityStatus.UNKNOWN_COMPATIBILITY,
                compatible=False,
                recommended_gpu_indices=[],
                recommended_precision=requested_precision or model.default_precision,
                recommended_strategy=GPUAllocationStrategy.SINGLE_GPU,
                estimated_vram_required_gb=_precision_vram_gb(
                    model, requested_precision or model.default_precision
                ),
                available_ram_gb=(
                    round(hardware.system_ram_available_mb / 1024.0, 2)
                    if hardware.system_ram_available_mb is not None
                    else None
                ),
                available_disk_gb=(
                    round(hardware.disk_available_mb / 1024.0, 2)
                    if hardware.disk_available_mb is not None
                    else None
                ),
                reasons=["No active GPU worker is connected to inspect VRAM, RAM, and disk availability."],
                warnings=warnings,
                optimization_options=[],
                missing_dependencies=missing_deps,
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        ram_avail_gb = (
            round(hardware.system_ram_available_mb / 1024.0, 2)
            if hardware.system_ram_available_mb is not None
            else (
                round(hardware.system_ram_total_mb / 1024.0, 2)
                if hardware.system_ram_total_mb is not None
                else None
            )
        )
        disk_avail_gb = (
            round(hardware.disk_available_mb / 1024.0, 2)
            if hardware.disk_available_mb is not None
            else None
        )

        # 3. Check disk space if download is needed
        if require_disk_for_download and not already_cached and disk_avail_gb is not None:
            if disk_avail_gb < model.disk_size_gb:
                reasons.append(
                    f"Insufficient free disk space: {disk_avail_gb:.2f} GB available, "
                    f"requires ~{model.disk_size_gb:.2f} GB."
                )
                return CompatibilityReport(
                    model_id=model.model_id,
                    status=ModelCompatibilityStatus.INSUFFICIENT_DISK,
                    compatible=False,
                    recommended_gpu_indices=[],
                    recommended_precision=requested_precision or model.default_precision,
                    estimated_vram_required_gb=_precision_vram_gb(
                        model, requested_precision or model.default_precision
                    ),
                    available_ram_gb=ram_avail_gb,
                    available_disk_gb=disk_avail_gb,
                    reasons=reasons,
                    warnings=warnings,
                    optimization_options=["Free cache space or mount external persistent storage."],
                    missing_dependencies=missing_deps,
                    specs_verified=model.specs_verified,
                    verification_note=model.verification_note,
                )

        # 4. System RAM check
        if ram_avail_gb is not None and ram_avail_gb < model.min_system_ram_gb:
            reasons.append(
                f"Insufficient system RAM: {ram_avail_gb:.2f} GB available, "
                f"requires at least {model.min_system_ram_gb:.1f} GB."
            )
            return CompatibilityReport(
                model_id=model.model_id,
                status=ModelCompatibilityStatus.INSUFFICIENT_RAM,
                compatible=False,
                recommended_gpu_indices=[],
                recommended_precision=requested_precision or model.default_precision,
                estimated_vram_required_gb=_precision_vram_gb(
                    model, requested_precision or model.default_precision
                ),
                available_ram_gb=ram_avail_gb,
                available_disk_gb=disk_avail_gb,
                reasons=reasons,
                warnings=warnings,
                optimization_options=["Select a smaller model variant or higher-RAM runtime."],
                missing_dependencies=missing_deps,
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        # 5. GPU presence & compute capability check
        candidate_gpus: list[GPUDeviceSnapshotInfo] = list(hardware.gpus)
        if requested_gpu_index is not None:
            candidate_gpus = [g for g in candidate_gpus if g.index == requested_gpu_index]
            if not candidate_gpus:
                return CompatibilityReport(
                    model_id=model.model_id,
                    status=ModelCompatibilityStatus.UNSUPPORTED_GPU,
                    compatible=False,
                    reasons=[f"Requested GPU index {requested_gpu_index} was not found on the active runtime."],
                    warnings=warnings,
                    available_ram_gb=ram_avail_gb,
                    available_disk_gb=disk_avail_gb,
                    specs_verified=model.specs_verified,
                    verification_note=model.verification_note,
                )

        if not candidate_gpus or not hardware.cuda_available:
            if not model.requires_cuda and (ram_avail_gb is None or ram_avail_gb >= model.min_system_ram_gb):
                status_val = (
                    ModelCompatibilityStatus.MISSING_DEPENDENCIES
                    if missing_deps
                    else ModelCompatibilityStatus.COMPATIBLE_WITH_OPTIMIZATION
                )
                return CompatibilityReport(
                    model_id=model.model_id,
                    status=status_val,
                    compatible=len(missing_deps) == 0,
                    recommended_gpu_indices=[],
                    recommended_precision=PrecisionMode.FP32,
                    recommended_strategy=GPUAllocationStrategy.CPU_OFFLOAD,
                    estimated_vram_required_gb=0.0,
                    max_single_gpu_available_gb=0.0,
                    available_ram_gb=ram_avail_gb,
                    available_disk_gb=disk_avail_gb,
                    reasons=(
                        [f"Missing required dependencies: {', '.join(missing_deps)}"]
                        if missing_deps
                        else []
                    ),
                    warnings=warnings + ["No CUDA GPU detected; CPU execution will be significantly slower."],
                    optimization_options=["Run on CPU fallback (slow) or attach a CUDA GPU runtime."],
                    missing_dependencies=missing_deps,
                    specs_verified=model.specs_verified,
                    verification_note=model.verification_note,
                )
            return CompatibilityReport(
                model_id=model.model_id,
                status=ModelCompatibilityStatus.UNSUPPORTED_GPU,
                compatible=False,
                available_ram_gb=ram_avail_gb,
                available_disk_gb=disk_avail_gb,
                reasons=["CUDA GPU is required for this model, but no active CUDA GPU was detected."],
                warnings=warnings,
                missing_dependencies=missing_deps,
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        min_cc = _parse_compute_cap(model.compute_capability_min)
        eligible_gpus: list[GPUDeviceSnapshotInfo] = []
        unsupported_cc_reasons: list[str] = []
        for gpu in candidate_gpus:
            gpu_cc = _parse_compute_cap(gpu.compute_capability)
            if min_cc is not None and gpu_cc is not None and gpu_cc < min_cc:
                unsupported_cc_reasons.append(
                    f"GPU {gpu.index} ({gpu.name}) compute capability {gpu.compute_capability} "
                    f"is below required {model.compute_capability_min}."
                )
            else:
                eligible_gpus.append(gpu)

        if not eligible_gpus:
            return CompatibilityReport(
                model_id=model.model_id,
                status=ModelCompatibilityStatus.UNSUPPORTED_GPU,
                compatible=False,
                available_ram_gb=ram_avail_gb,
                available_disk_gb=disk_avail_gb,
                reasons=unsupported_cc_reasons,
                warnings=warnings,
                missing_dependencies=missing_deps,
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        # Compute per-GPU unreserved free VRAM (NEVER pool multi-GPU VRAM blindly)
        gpu_free_gb: list[tuple[GPUDeviceSnapshotInfo, float]] = []
        for gpu in eligible_gpus:
            avail_mb = gpu.unreserved_available_vram_mb
            if avail_mb is not None:
                gpu_free_gb.append((gpu, round(avail_mb / 1024.0, 2)))

        if not gpu_free_gb:
            return CompatibilityReport(
                model_id=model.model_id,
                status=ModelCompatibilityStatus.UNKNOWN_COMPATIBILITY,
                compatible=False,
                available_ram_gb=ram_avail_gb,
                available_disk_gb=disk_avail_gb,
                reasons=["GPU VRAM metrics were unavailable from the worker."],
                warnings=warnings,
                missing_dependencies=missing_deps,
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        gpu_free_gb.sort(key=lambda item: item[1], reverse=True)
        best_gpu, max_single_free_gb = gpu_free_gb[0]
        total_eligible_free_gb = round(sum(val for _, val in gpu_free_gb), 2)

        target_precision = requested_precision or model.default_precision
        if target_precision not in model.supported_precisions:
            target_precision = model.default_precision

        default_vram_gb = _precision_vram_gb(model, target_precision)

        # Check direct fit on a single GPU at default/requested precision
        if max_single_free_gb >= default_vram_gb:
            if missing_deps:
                return CompatibilityReport(
                    model_id=model.model_id,
                    status=ModelCompatibilityStatus.MISSING_DEPENDENCIES,
                    compatible=False,
                    recommended_gpu_indices=[best_gpu.index],
                    recommended_precision=target_precision,
                    recommended_strategy=GPUAllocationStrategy.SINGLE_GPU,
                    estimated_vram_required_gb=default_vram_gb,
                    max_single_gpu_available_gb=max_single_free_gb,
                    available_ram_gb=ram_avail_gb,
                    available_disk_gb=disk_avail_gb,
                    reasons=[f"Missing required dependencies: {', '.join(missing_deps)}"],
                    warnings=warnings,
                    missing_dependencies=missing_deps,
                    specs_verified=model.specs_verified,
                    verification_note=model.verification_note,
                )
            return CompatibilityReport(
                model_id=model.model_id,
                status=ModelCompatibilityStatus.COMPATIBLE,
                compatible=True,
                recommended_gpu_indices=[best_gpu.index],
                recommended_precision=target_precision,
                recommended_strategy=GPUAllocationStrategy.SINGLE_GPU,
                estimated_vram_required_gb=default_vram_gb,
                max_single_gpu_available_gb=max_single_free_gb,
                available_ram_gb=ram_avail_gb,
                available_disk_gb=disk_avail_gb,
                reasons=[
                    f"Fits cleanly on GPU {best_gpu.index} ({best_gpu.name}: {max_single_free_gb:.2f} GB free vs ~{default_vram_gb:.2f} GB required in {target_precision.value})."
                ],
                warnings=warnings,
                optimization_options=[],
                missing_dependencies=[],
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        # Evaluate lower-precision optimizations if caller did not lock precision exclusively
        candidate_precisions: Iterable[PrecisionMode] = (
            [requested_precision]
            if requested_precision is not None
            else [
                p
                for p in (
                    PrecisionMode.FP16,
                    PrecisionMode.BF16,
                    PrecisionMode.FP8,
                    PrecisionMode.INT8,
                    PrecisionMode.INT4,
                )
                if p in model.supported_precisions
            ]
        )
        for opt_precision in candidate_precisions:
            if opt_precision is None:
                continue
            needed_gb = _precision_vram_gb(model, opt_precision)
            if max_single_free_gb >= needed_gb:
                optimizations.append(
                    f"Use {opt_precision.value.upper()} precision/quantization (~{needed_gb:.1f} GB VRAM)"
                )
                if missing_deps:
                    return CompatibilityReport(
                        model_id=model.model_id,
                        status=ModelCompatibilityStatus.MISSING_DEPENDENCIES,
                        compatible=False,
                        recommended_gpu_indices=[best_gpu.index],
                        recommended_precision=opt_precision,
                        recommended_strategy=GPUAllocationStrategy.SINGLE_GPU,
                        estimated_vram_required_gb=needed_gb,
                        max_single_gpu_available_gb=max_single_free_gb,
                        available_ram_gb=ram_avail_gb,
                        available_disk_gb=disk_avail_gb,
                        reasons=[f"Missing required dependencies: {', '.join(missing_deps)}"],
                        warnings=warnings,
                        optimization_options=optimizations,
                        missing_dependencies=missing_deps,
                        specs_verified=model.specs_verified,
                        verification_note=model.verification_note,
                    )
                return CompatibilityReport(
                    model_id=model.model_id,
                    status=ModelCompatibilityStatus.COMPATIBLE_WITH_OPTIMIZATION,
                    compatible=True,
                    recommended_gpu_indices=[best_gpu.index],
                    recommended_precision=opt_precision,
                    recommended_strategy=GPUAllocationStrategy.SINGLE_GPU,
                    estimated_vram_required_gb=needed_gb,
                    max_single_gpu_available_gb=max_single_free_gb,
                    available_ram_gb=ram_avail_gb,
                    available_disk_gb=disk_avail_gb,
                    reasons=[
                        f"Default precision ({target_precision.value}) requires ~{default_vram_gb:.1f} GB, exceeding GPU {best_gpu.index}'s {max_single_free_gb:.1f} GB free VRAM. Compatible using {opt_precision.value.upper()}."
                    ],
                    warnings=warnings,
                    optimization_options=optimizations,
                    missing_dependencies=[],
                    specs_verified=model.specs_verified,
                    verification_note=model.verification_note,
                )

        # Evaluate explicit multi-GPU balanced sharding ONLY if supported by the model
        if (
            model.supports_multi_gpu
            and requested_gpu_index is None
            and len(gpu_free_gb) > 1
            and total_eligible_free_gb >= default_vram_gb
        ):
            chosen: list[int] = []
            accumulated = 0.0
            for gpu, free_gb in gpu_free_gb:
                chosen.append(gpu.index)
                accumulated += free_gb
                if accumulated >= default_vram_gb:
                    break
            optimizations.append(
                f"Shard across GPUs {chosen} via multi_gpu_balanced (~{accumulated:.1f} GB combined free)"
            )
            return CompatibilityReport(
                model_id=model.model_id,
                status=(
                    ModelCompatibilityStatus.MISSING_DEPENDENCIES
                    if missing_deps
                    else ModelCompatibilityStatus.COMPATIBLE_WITH_OPTIMIZATION
                ),
                compatible=len(missing_deps) == 0,
                recommended_gpu_indices=chosen,
                recommended_precision=target_precision,
                recommended_strategy=GPUAllocationStrategy.MULTI_GPU_BALANCED,
                estimated_vram_required_gb=default_vram_gb,
                max_single_gpu_available_gb=max_single_free_gb,
                available_ram_gb=ram_avail_gb,
                available_disk_gb=disk_avail_gb,
                reasons=[
                    f"Single GPU free VRAM ({max_single_free_gb:.1f} GB) is insufficient, but model supports balanced sharding across {len(chosen)} GPUs."
                ],
                warnings=warnings,
                optimization_options=optimizations,
                missing_dependencies=missing_deps,
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        # Evaluate CPU offloading if model supports it and minimum active VRAM fits
        if (
            allow_cpu_offload
            and model.supports_cpu_offload
            and max_single_free_gb >= min(model.min_vram_gb, default_vram_gb) * 0.65
            and (ram_avail_gb is None or ram_avail_gb >= model.min_system_ram_gb)
        ):
            optimizations.append("Enable sequential/model CPU offloading to reduce peak VRAM")
            if PrecisionMode.FP8 in model.supported_precisions:
                optimizations.append("Combine with FP8 weight casting if supported by GPU")
            if PrecisionMode.INT8 in model.supported_precisions:
                optimizations.append("Combine with INT8 quantization")
            return CompatibilityReport(
                model_id=model.model_id,
                status=(
                    ModelCompatibilityStatus.MISSING_DEPENDENCIES
                    if missing_deps
                    else ModelCompatibilityStatus.COMPATIBLE_WITH_OPTIMIZATION
                ),
                compatible=len(missing_deps) == 0,
                recommended_gpu_indices=[best_gpu.index],
                recommended_precision=target_precision,
                recommended_strategy=GPUAllocationStrategy.CPU_OFFLOAD,
                estimated_vram_required_gb=round(min(model.min_vram_gb, default_vram_gb), 2),
                max_single_gpu_available_gb=max_single_free_gb,
                available_ram_gb=ram_avail_gb,
                available_disk_gb=disk_avail_gb,
                reasons=[
                    f"Free VRAM on GPU {best_gpu.index} ({max_single_free_gb:.1f} GB) is below full residency (~{default_vram_gb:.1f} GB); compatible only with CPU offloading."
                ],
                warnings=warnings + ["CPU offloading lowers throughput compared to full-GPU residency."],
                optimization_options=optimizations,
                missing_dependencies=missing_deps,
                specs_verified=model.specs_verified,
                verification_note=model.verification_note,
            )

        # Otherwise insufficient VRAM
        if model.supports_cpu_offload:
            optimizations.append("Enable CPU offloading on a higher-RAM runtime")
        for opt_p in model.supported_precisions:
            if opt_p != target_precision:
                optimizations.append(f"Try {opt_p.value.upper()} quantization (~{_precision_vram_gb(model, opt_p):.1f} GB)")

        return CompatibilityReport(
            model_id=model.model_id,
            status=ModelCompatibilityStatus.INSUFFICIENT_VRAM,
            compatible=False,
            recommended_gpu_indices=[],
            recommended_precision=target_precision,
            recommended_strategy=GPUAllocationStrategy.SINGLE_GPU,
            estimated_vram_required_gb=default_vram_gb,
            max_single_gpu_available_gb=max_single_free_gb,
            available_ram_gb=ram_avail_gb,
            available_disk_gb=disk_avail_gb,
            reasons=[
                f"Insufficient per-GPU VRAM: largest free GPU ({best_gpu.name}, index {best_gpu.index}) has {max_single_free_gb:.2f} GB free, while {model.display_name} requires ~{default_vram_gb:.2f} GB in {target_precision.value}."
            ],
            warnings=warnings,
            optimization_options=optimizations,
            missing_dependencies=missing_deps,
            specs_verified=model.specs_verified,
            verification_note=model.verification_note,
        )
