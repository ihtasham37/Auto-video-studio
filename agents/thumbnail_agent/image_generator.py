"""Capability-aware thumbnail AI background generation integrating ModelRegistry and optional bg-removal."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Protocol

from agents.thumbnail_agent.schemas import (
    BackgroundRemovalUnavailableError,
    ThumbnailError,
)
from agents.visual_agent.image_generator import DiffusersImageBackend, ImageGeneratorBackend
from agents.visual_agent.schemas import VisualModelCapabilities
from model_manager import (
    GPUResourceManager,
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelDefinition,
    ModelLifecycleManager,
    ModelRegistry,
    PrecisionMode,
)


class BackgroundRemovalBackend(Protocol):
    """Optional segmentation backend (e.g., rembg/RMBG) used strictly when available."""

    def remove_background(self, *, input_path: Path, output_path: Path) -> Path:
        ...


def discover_thumbnail_image_models(
    *,
    registry: ModelRegistry,
    cache_manager: ModelCacheManager,
    hardware: HardwareProfile,
    lifecycle_manager: ModelLifecycleManager | None = None,
) -> list[dict[str, Any]]:
    """Inspect image-generation models via existing Phase 6 ModelManager without hardcoding one model."""
    analyzer = ModelCompatibilityAnalyzer()
    items: list[dict[str, Any]] = []
    for model in registry.list_models(category=ModelCategory.IMAGE_GENERATION):
        compat = analyzer.analyze(model, hardware)
        entry = cache_manager.get_entry(model.model_id, verify_integrity=False)
        loaded = lifecycle_manager.get_loaded(model.model_id) if lifecycle_manager else None
        items.append(
            {
                "model_id": model.model_id,
                "display_name": model.display_name,
                "huggingface_repo": model.huggingface_repo,
                "compatible": compat.compatible,
                "compatibility_status": compat.status.value,
                "compatibility_reasons": list(compat.reasons),
                "cached": bool(entry and entry.is_complete and entry.checksum_verified),
                "loaded": loaded is not None,
                "recommended_precision": compat.recommended_precision.value,
                "min_vram_gb": model.min_vram_gb,
            }
        )
    return items


def generate_ai_thumbnail_background(
    *,
    prompt: str,
    negative_prompt: str,
    width: int,
    height: int,
    output_path: Path,
    registry: ModelRegistry,
    cache_manager: ModelCacheManager,
    lifecycle_manager: ModelLifecycleManager,
    hardware: HardwareProfile,
    requested_model_id: str | None = None,
    runtime_session_id: str | None = None,
    image_backend: ImageGeneratorBackend | None = None,
    steps: int = 24,
    guidance_scale: float = 6.5,
    seed: int | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Generate a clean background image via configured IMAGE_GENERATION model when available."""
    if not hardware.runtime_connected:
        raise ThumbnailError(
            "AI background generation requires a connected GPU runtime or local CUDA host; "
            "using keyframe or template background instead.",
            code="RUNTIME_DISCONNECTED",
        )

    candidates: list[ModelDefinition] = []
    if requested_model_id:
        req = registry.get(requested_model_id)
        if req is not None and req.category == ModelCategory.IMAGE_GENERATION:
            candidates.append(req)
    for m in registry.list_models(category=ModelCategory.IMAGE_GENERATION):
        if m not in candidates:
            candidates.append(m)

    analyzer = ModelCompatibilityAnalyzer()
    selected_model: ModelDefinition | None = None
    selected_prec = PrecisionMode.FP16
    selected_cache_path = ""
    reasons: list[str] = []

    for model in candidates:
        entry = cache_manager.get_entry(model.model_id, verify_integrity=False)
        if not entry or not entry.is_complete or not entry.checksum_verified:
            reasons.append(f"{model.model_id}: weights not downloaded/cached")
            continue
        compat = analyzer.analyze(model, hardware)
        if not compat.compatible:
            reasons.append(f"{model.model_id}: {'; '.join(compat.reasons) or 'incompatible hardware'}")
            continue
        selected_model = model
        selected_prec = compat.recommended_precision
        selected_cache_path = entry.cache_path
        break

    if selected_model is None:
        raise ThumbnailError(
            "No compatible cached image-generation model available: "
            + ("; ".join(reasons) if reasons else "none registered"),
            code="NO_IMAGE_MODEL_AVAILABLE",
        )

    backend = image_backend or DiffusersImageBackend()
    gpu_idx = [hardware.gpus[0].index] if hardware.gpus else []
    loaded = lifecycle_manager.load_model(
        selected_model.model_id,
        hardware=hardware,
        precision=selected_prec,
        session_id=runtime_session_id,
    )
    caps = VisualModelCapabilities(
        model_id=selected_model.model_id,
        supported_modes=["image"],
        supported_resolutions=[f"{width}x{height}"],
        supports_negative_prompt=True,
        supports_steps=True,
        supports_guidance_scale=True,
        supports_seed=True,
    )
    try:
        meta = backend.generate_image(
            model=selected_model,
            capabilities=caps,
            cache_path=selected_cache_path,
            precision=selected_prec,
            gpu_indices=loaded.gpu_indices or gpu_idx,
            prompt=prompt,
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            steps=steps,
            guidance_scale=guidance_scale,
            seed=seed,
            output_path=output_path,
            cancel_event=cancel_event,
        )
    finally:
        lifecycle_manager.unload_model(selected_model.model_id)

    return {
        "model_id": selected_model.model_id,
        "precision": selected_prec.value,
        "width": int(meta.get("width", width)),
        "height": int(meta.get("height", height)),
        "output_path": str(output_path),
    }


def remove_background_if_supported(
    *,
    input_path: Path,
    output_path: Path,
    bg_backend: BackgroundRemovalBackend | None = None,
) -> Path:
    """Invoke background removal ONLY when an actual segmentation backend/package exists."""
    if bg_backend is not None:
        return bg_backend.remove_background(input_path=input_path, output_path=output_path)
    try:
        import rembg  # type: ignore  # noqa: F401
    except ImportError as exc:
        raise BackgroundRemovalUnavailableError() from exc

    from rembg import remove  # type: ignore

    data = input_path.read_bytes()
    out_bytes = remove(data)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(out_bytes)
    return output_path
