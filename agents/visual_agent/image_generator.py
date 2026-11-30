"""Image generation backend abstractions and real Diffusers execution for reference frames."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Protocol

from agents.visual_agent.schemas import (
    VisualAgentError,
    VisualCancelledError,
    VisualModelCapabilities,
)
from model_manager import ModelDefinition, PrecisionMode


class ImageGeneratorBackend(Protocol):
    """Protocol implemented by DiffusersImageBackend and deterministic test stubs."""

    def generate_image(
        self,
        *,
        model: ModelDefinition,
        capabilities: VisualModelCapabilities,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        prompt: str,
        negative_prompt: str,
        width: int,
        height: int,
        steps: int | None,
        guidance_scale: float | None,
        seed: int | None,
        output_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        ...


class DiffusersImageBackend:
    """Executes real SDXL / FLUX / Diffusers image pipelines on GPU or CPU."""

    def generate_image(
        self,
        *,
        model: ModelDefinition,
        capabilities: VisualModelCapabilities,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        prompt: str,
        negative_prompt: str,
        width: int,
        height: int,
        steps: int | None,
        guidance_scale: float | None,
        seed: int | None,
        output_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        if cancel_event is not None and cancel_event.is_set():
            raise VisualCancelledError()

        try:
            import diffusers  # type: ignore
            import torch  # type: ignore
        except ImportError as exc:
            raise VisualAgentError(
                f"Real image generation requires 'torch' and 'diffusers' on the runtime worker: {exc}",
                code="MISSING_IMAGE_DEPENDENCIES",
            ) from exc

        dtype = torch.float32
        if precision == PrecisionMode.FP16 and torch.cuda.is_available():
            dtype = torch.float16
        elif precision == PrecisionMode.BF16 and torch.cuda.is_available():
            dtype = torch.bfloat16

        model_source = cache_path if Path(cache_path).exists() else model.huggingface_repo
        pipe = diffusers.AutoPipelineForText2Image.from_pretrained(
            model_source,
            torch_dtype=dtype,
            local_files_only=Path(cache_path).exists(),
        )
        try:
            device = f"cuda:{gpu_indices[0]}" if (gpu_indices and torch.cuda.is_available()) else "cpu"
            if model.supports_cpu_offload and device.startswith("cuda") and hasattr(pipe, "enable_model_cpu_offload"):
                pipe.enable_model_cpu_offload()
            else:
                pipe = pipe.to(device)

            kwargs: dict[str, Any] = {
                "prompt": prompt,
                "width": int(width),
                "height": int(height),
            }
            if capabilities.supports_negative_prompt and negative_prompt.strip():
                kwargs["negative_prompt"] = negative_prompt.strip()
            if capabilities.supports_steps and steps is not None:
                kwargs["num_inference_steps"] = int(steps)
            if capabilities.supports_guidance_scale and guidance_scale is not None:
                kwargs["guidance_scale"] = float(guidance_scale)
            if capabilities.supports_seed and seed is not None:
                kwargs["generator"] = torch.Generator(device="cpu").manual_seed(int(seed))

            if cancel_event is not None and cancel_event.is_set():
                raise VisualCancelledError()

            result = pipe(**kwargs)
            image = result.images[0]
            output_path.parent.mkdir(parents=True, exist_ok=True)
            image.save(str(output_path))
            return {"width": image.width, "height": image.height, "device": device}
        finally:
            del pipe
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
