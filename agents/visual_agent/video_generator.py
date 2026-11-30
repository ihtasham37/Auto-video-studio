"""Video generation backend abstractions for Image-to-Video (I2V) and Text-to-Video (T2V)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Protocol

from agents.visual_agent.schemas import (
    VisualAgentError,
    VisualCancelledError,
    VisualGenerationMode,
    VisualModelCapabilities,
)
from model_manager import ModelDefinition, PrecisionMode


class VideoGeneratorBackend(Protocol):
    """Protocol implemented by DiffusersVideoBackend and deterministic test stubs."""

    def generate_video(
        self,
        *,
        model: ModelDefinition,
        capabilities: VisualModelCapabilities,
        generation_mode: str,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        video_prompt: str,
        negative_prompt: str,
        reference_image_path: Path | None,
        width: int,
        height: int,
        duration_seconds: float,
        fps: int,
        steps: int | None,
        guidance_scale: float | None,
        motion_intensity: float | None,
        seed: int | None,
        output_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        ...


class DiffusersVideoBackend:
    """Executes real LTX-Video, Wan 2.1, or Stable Video Diffusion pipelines on GPU runtimes."""

    def generate_video(
        self,
        *,
        model: ModelDefinition,
        capabilities: VisualModelCapabilities,
        generation_mode: str,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        video_prompt: str,
        negative_prompt: str,
        reference_image_path: Path | None,
        width: int,
        height: int,
        duration_seconds: float,
        fps: int,
        steps: int | None,
        guidance_scale: float | None,
        motion_intensity: float | None,
        seed: int | None,
        output_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        if cancel_event is not None and cancel_event.is_set():
            raise VisualCancelledError()

        try:
            import diffusers  # type: ignore
            import torch  # type: ignore
            from diffusers.utils import export_to_video, load_image  # type: ignore
        except ImportError as exc:
            raise VisualAgentError(
                f"Real video generation requires 'torch' and 'diffusers' on the runtime worker: {exc}",
                code="MISSING_VIDEO_DEPENDENCIES",
            ) from exc

        dtype = torch.float32
        if precision == PrecisionMode.FP16 and torch.cuda.is_available():
            dtype = torch.float16
        elif precision == PrecisionMode.BF16 and torch.cuda.is_available():
            dtype = torch.bfloat16

        model_source = cache_path if Path(cache_path).exists() else model.huggingface_repo
        local_only = Path(cache_path).exists()
        num_frames = max(9, int(round(float(duration_seconds) * int(fps))))

        pipe: Any = None
        if model.model_id == "svd-xt-img2vid" or (
            generation_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value
            and "svd" in model.model_id.lower()
        ):
            pipe = diffusers.StableVideoDiffusionPipeline.from_pretrained(
                model_source, torch_dtype=dtype, local_files_only=local_only
            )
        elif "ltx" in model.model_id.lower():
            if generation_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value and hasattr(
                diffusers, "LTXImageToVideoPipeline"
            ):
                pipe = diffusers.LTXImageToVideoPipeline.from_pretrained(
                    model_source, torch_dtype=dtype, local_files_only=local_only
                )
            elif hasattr(diffusers, "LTXPipeline"):
                pipe = diffusers.LTXPipeline.from_pretrained(
                    model_source, torch_dtype=dtype, local_files_only=local_only
                )
        elif "wan" in model.model_id.lower() and hasattr(diffusers, "WanPipeline"):
            pipe = diffusers.WanPipeline.from_pretrained(
                model_source, torch_dtype=dtype, local_files_only=local_only
            )

        if pipe is None:
            pipe = diffusers.DiffusionPipeline.from_pretrained(
                model_source, torch_dtype=dtype, local_files_only=local_only
            )

        try:
            device = f"cuda:{gpu_indices[0]}" if (gpu_indices and torch.cuda.is_available()) else "cpu"
            if model.supports_cpu_offload and device.startswith("cuda") and hasattr(pipe, "enable_model_cpu_offload"):
                pipe.enable_model_cpu_offload()
            else:
                pipe = pipe.to(device)

            kwargs: dict[str, Any] = {
                "width": int(width),
                "height": int(height),
                "num_frames": num_frames,
            }
            if generation_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value:
                if reference_image_path is None:
                    raise VisualAgentError("I2V requires a reference image file.", code="MISSING_REFERENCE_IMAGE")
                kwargs["image"] = load_image(str(reference_image_path)).resize((int(width), int(height)))
                if "svd" not in model.model_id.lower():
                    kwargs["prompt"] = video_prompt
            else:
                kwargs["prompt"] = video_prompt

            if capabilities.supports_negative_prompt and negative_prompt.strip():
                kwargs["negative_prompt"] = negative_prompt.strip()
            if capabilities.supports_steps and steps is not None:
                kwargs["num_inference_steps"] = int(steps)
            if capabilities.supports_guidance_scale and guidance_scale is not None:
                kwargs["guidance_scale"] = float(guidance_scale)
            if capabilities.supports_motion_intensity and motion_intensity is not None:
                kwargs["motion_bucket_id"] = max(1, min(255, int(round(motion_intensity * 255))))
            if capabilities.supports_seed and seed is not None:
                kwargs["generator"] = torch.Generator(device="cpu").manual_seed(int(seed))

            if cancel_event is not None and cancel_event.is_set():
                raise VisualCancelledError()

            output = pipe(**kwargs)
            frames = output.frames[0]
            output_path.parent.mkdir(parents=True, exist_ok=True)
            export_to_video(frames, str(output_path), fps=int(fps))
            return {
                "width": int(width),
                "height": int(height),
                "fps": int(fps),
                "num_frames": len(frames),
                "device": device,
            }
        finally:
            del pipe
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
