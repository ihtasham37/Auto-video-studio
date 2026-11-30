"""Phase 8 Visual Generation Agent integrated with Model Manager, GPU Resource Manager, and Agent Registry."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from agents.base import AgentMetadata, BaseAgent
from agents.visual_agent.fallback_manager import ResolvedVisualCandidate, VisualFallbackResolver
from agents.visual_agent.image_generator import DiffusersImageBackend, ImageGeneratorBackend
from agents.visual_agent.model_selector import discover_visual_models
from agents.visual_agent.prompt_builder import validate_scene_prompts
from agents.visual_agent.schemas import (
    ImageGenerationRequest,
    SceneExecutionOutcome,
    VideoGenerationRequest,
    VisualAgentError,
    VisualCancelledError,
    VisualFallbackCandidateLog,
    VisualFallbackExhaustedError,
    VisualGenerationMode,
    VisualModelCapabilities,
    VisualWorkflowStage,
    utcnow_iso,
)
from agents.visual_agent.validators import validate_image_file, validate_video_file
from agents.visual_agent.video_generator import DiffusersVideoBackend, VideoGeneratorBackend
from model_manager import (
    HardwareProfile,
    ModelCacheManager,
    ModelCompatibilityAnalyzer,
    ModelFallbackManager,
    ModelLifecycleManager,
    ModelRegistry,
)

logger = logging.getLogger("docustudio.agents.visual")


class VisualGenerationAgent(BaseAgent):
    """Transforms approved scripts into planned scenes, reference images, and validated I2V/T2V clips."""

    implemented = True

    metadata = AgentMetadata(
        agent_id="visual_generation_agent",
        name="Visual Generation Agent",
        stage_order=3,
        description="Plans scenes from approved scripts and generates validated reference images and I2V/T2V video clips.",
        requires_gpu=True,
        planned_phase="Phase 8",
        capabilities=(
            "scene_planning",
            "visual_prompting",
            "image_generation",
            "image_to_video",
            "text_to_video",
            "video_validation",
        ),
    )

    def __init__(
        self,
        *,
        image_backend: ImageGeneratorBackend | None = None,
        video_backend: VideoGeneratorBackend | None = None,
    ) -> None:
        super().__init__()
        self._image_backend: ImageGeneratorBackend = image_backend or DiffusersImageBackend()
        self._video_backend: VideoGeneratorBackend = video_backend or DiffusersVideoBackend()

    def describe(self) -> AgentMetadata:
        return self.metadata

    def discover_models(
        self,
        *,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        compatibility: ModelCompatibilityAnalyzer | None = None,
        mode_filter: str | None = None,
        cached_model_ids: set[str] | None = None,
        loaded_model_ids: set[str] | None = None,
    ) -> list[VisualModelCapabilities]:
        return discover_visual_models(
            registry=registry,
            cache_manager=cache_manager,
            lifecycle_manager=lifecycle_manager,
            hardware=hardware,
            compatibility=compatibility,
            mode_filter=mode_filter,
            cached_model_ids=cached_model_ids,
            loaded_model_ids=loaded_model_ids,
        )

    def generate_reference_image(
        self,
        req: ImageGenerationRequest,
        *,
        output_dir: Path,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        compatibility: ModelCompatibilityAnalyzer | None = None,
        fallback_manager: ModelFallbackManager | None = None,
        runtime_session_id: str | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[float, str], None] | None = None,
    ) -> SceneExecutionOutcome:
        self.mark_running()
        stage_history: list[dict[str, Any]] = []

        def _stage(stage: VisualWorkflowStage, pct: float, msg: str) -> None:
            stage_history.append({"stage": stage.value, "message": msg, "at": utcnow_iso()})
            if progress_callback:
                progress_callback(pct, msg)

        try:
            _stage(VisualWorkflowStage.PROMPT_CREATION, 5.0, "Validating image prompt...")
            validate_scene_prompts(image_prompt=req.prompt, require_image_prompt=True)
            if cancel_event is not None and cancel_event.is_set():
                raise VisualCancelledError()

            resolver = VisualFallbackResolver(
                registry=registry,
                cache_manager=cache_manager,
                compatibility=compatibility,
                fallback_manager=fallback_manager,
            )
            candidates, initial_decision = resolver.resolve_candidates(
                generation_mode=VisualGenerationMode.REFERENCE_IMAGE_ONLY.value,
                hardware=hardware,
                primary_model_id=req.model_id,
                fallback_model_ids=req.fallback_model_ids,
                allow_fallback=True,
                allow_mode_fallback=False,
                require_cached=True,
            )
            if not candidates:
                msg = initial_decision.fallback_reason or "No compatible cached image-generation model is available."
                raise VisualFallbackExhaustedError(msg, code="NO_COMPATIBLE_IMAGE_MODEL")

            output_dir.mkdir(parents=True, exist_ok=True)
            fmt = req.image_format.lower().strip()
            if fmt not in {"png", "jpg", "webp"}:
                fmt = "png"

            attempt_logs = list(initial_decision.candidates)
            failed_reasons: dict[str, str] = {}
            prior_failure_reason: str | None = None

            for idx, candidate in enumerate(candidates):
                if cancel_event is not None and cancel_event.is_set():
                    raise VisualCancelledError()

                model = candidate.model
                caps = candidate.capabilities
                if fmt not in caps.supported_output_formats:
                    fmt = caps.supported_output_formats[0] if caps.supported_output_formats else "png"

                width, height, _ = caps.resolve_dimensions(
                    aspect_ratio=req.aspect_ratio,
                    target_resolution=req.target_resolution,
                )
                if req.width and req.height:
                    width, height = int(req.width), int(req.height)

                _stage(
                    VisualWorkflowStage.REFERENCE_IMAGE,
                    25.0 + idx * 15.0,
                    f"Loading image model '{model.display_name}' ({candidate.precision.value})...",
                )
                loaded = None
                t0 = time.monotonic()
                try:
                    loaded = lifecycle_manager.load_model(
                        model.model_id,
                        hardware=hardware,
                        runtime_session_id=runtime_session_id,
                        precision=candidate.precision,
                    )
                    cache_entry = cache_manager.get_entry(model.model_id, verify_integrity=False)
                    cache_path = cache_entry.local_path if cache_entry else ""
                    out_path = output_dir / f"scene_{req.scene_id}_{model.model_id}.{fmt}"

                    _stage(
                        VisualWorkflowStage.REFERENCE_IMAGE,
                        55.0,
                        f"Generating reference image ({width}x{height}) with {model.display_name}...",
                    )
                    self._image_backend.generate_image(
                        model=model,
                        capabilities=caps,
                        cache_path=cache_path,
                        precision=candidate.precision,
                        gpu_indices=loaded.gpu_indices,
                        prompt=req.prompt,
                        negative_prompt=req.negative_prompt if caps.supports_negative_prompt else "",
                        width=width,
                        height=height,
                        steps=req.steps if caps.supports_steps else None,
                        guidance_scale=req.guidance_scale if caps.supports_guidance_scale else None,
                        seed=req.seed if caps.supports_seed else None,
                        output_path=out_path,
                        cancel_event=cancel_event,
                    )

                    _stage(VisualWorkflowStage.ASSET_PERSISTENCE, 90.0, "Validating generated image...")
                    validation = validate_image_file(out_path)
                    elapsed_s = round(time.monotonic() - t0, 3)
                    used_fb = idx > 0 or initial_decision.used_fallback

                    for log in attempt_logs:
                        if log.model_id == model.model_id:
                            log.attempted = True
                            log.succeeded = True
                            log.reason = "Succeeded"

                    self.mark_completed()
                    return SceneExecutionOutcome(
                        scene_id=req.scene_id,
                        stage="image",
                        success=True,
                        generation_mode=VisualGenerationMode.REFERENCE_IMAGE_ONLY.value,
                        requested_model_id=req.model_id or candidates[0].model.model_id,
                        actual_model_id=model.model_id,
                        used_fallback=used_fb,
                        fallback_reason=prior_failure_reason or initial_decision.fallback_reason,
                        fallback_history=[c.to_dict() for c in attempt_logs],
                        output_file_path=str(out_path),
                        image_validation=validation,
                        execution_telemetry={
                            "runtime_session_id": runtime_session_id,
                            "precision": loaded.precision.value,
                            "strategy": loaded.strategy.value,
                            "gpu_indices": loaded.gpu_indices,
                            "vram_reserved_mb": loaded.vram_consumed_mb,
                            "load_time_seconds": loaded.load_time_seconds,
                            "inference_time_seconds": elapsed_s,
                        },
                        stage_history=stage_history,
                    )
                except VisualCancelledError:
                    raise
                except Exception as exc:
                    err_str = str(exc)
                    failed_reasons[model.model_id] = err_str
                    if prior_failure_reason is None:
                        prior_failure_reason = f"{model.model_id}: {err_str}"
                    for log in attempt_logs:
                        if log.model_id == model.model_id:
                            log.attempted = True
                            log.succeeded = False
                            log.reason = err_str
                finally:
                    if loaded is not None and req.unload_after:
                        try:
                            lifecycle_manager.unload_model(model.model_id, runtime_session_id=runtime_session_id)
                        except Exception:
                            pass

            raise VisualFallbackExhaustedError(
                "All compatible image models failed: "
                + "; ".join(f"{mid}: {err}" for mid, err in failed_reasons.items()),
                code="IMAGE_GENERATION_FAILED",
            )
        except VisualCancelledError as exc:
            self.mark_failed(str(exc))
            return SceneExecutionOutcome(
                scene_id=req.scene_id,
                stage="image",
                success=False,
                generation_mode=VisualGenerationMode.REFERENCE_IMAGE_ONLY.value,
                requested_model_id=req.model_id,
                actual_model_id=None,
                used_fallback=False,
                fallback_reason=None,
                stage_history=stage_history,
                error_code=exc.code,
                error_message=str(exc),
            )
        except Exception as exc:
            self.mark_failed(str(exc))
            return SceneExecutionOutcome(
                scene_id=req.scene_id,
                stage="image",
                success=False,
                generation_mode=VisualGenerationMode.REFERENCE_IMAGE_ONLY.value,
                requested_model_id=req.model_id,
                actual_model_id=None,
                used_fallback=False,
                fallback_reason=None,
                stage_history=stage_history,
                error_code=getattr(exc, "code", "IMAGE_GENERATION_FAILED"),
                error_message=str(exc),
            )

    def generate_scene_video(
        self,
        req: VideoGenerationRequest,
        *,
        output_dir: Path,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        compatibility: ModelCompatibilityAnalyzer | None = None,
        fallback_manager: ModelFallbackManager | None = None,
        runtime_session_id: str | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[float, str], None] | None = None,
    ) -> SceneExecutionOutcome:
        self.mark_running()
        stage_history: list[dict[str, Any]] = []

        def _stage(stage: VisualWorkflowStage, pct: float, msg: str) -> None:
            stage_history.append({"stage": stage.value, "message": msg, "at": utcnow_iso()})
            if progress_callback:
                progress_callback(pct, msg)

        try:
            mode = str(req.generation_mode or VisualGenerationMode.IMAGE_TO_VIDEO.value)
            if mode not in {
                VisualGenerationMode.IMAGE_TO_VIDEO.value,
                VisualGenerationMode.TEXT_TO_VIDEO.value,
            }:
                raise VisualAgentError(
                    f"Unsupported video generation mode '{mode}'.",
                    code="UNSUPPORTED_GENERATION_MODE",
                )

            _stage(VisualWorkflowStage.PROMPT_CREATION, 5.0, "Validating video prompt and inputs...")
            validate_scene_prompts(video_prompt=req.video_prompt, require_video_prompt=True)

            ref_path: Path | None = None
            if mode == VisualGenerationMode.IMAGE_TO_VIDEO.value:
                if not req.reference_image_path:
                    if not req.allow_mode_fallback:
                        raise VisualAgentError(
                            "Image-to-Video mode requires a scene reference image (generated or uploaded).",
                            code="MISSING_REFERENCE_IMAGE",
                        )
                else:
                    ref_path = Path(req.reference_image_path)
                    validate_image_file(ref_path)

            if cancel_event is not None and cancel_event.is_set():
                raise VisualCancelledError()

            resolver = VisualFallbackResolver(
                registry=registry,
                cache_manager=cache_manager,
                compatibility=compatibility,
                fallback_manager=fallback_manager,
            )
            candidates, initial_decision = resolver.resolve_candidates(
                generation_mode=mode,
                hardware=hardware,
                primary_model_id=req.model_id,
                fallback_model_ids=req.fallback_model_ids,
                allow_fallback=req.allow_fallback,
                allow_mode_fallback=req.allow_mode_fallback,
                require_cached=True,
            )
            if not candidates:
                msg = initial_decision.fallback_reason or (
                    f"No compatible cached {mode} model is available on the active GPU runtime."
                )
                raise VisualFallbackExhaustedError(msg, code="NO_COMPATIBLE_VIDEO_MODEL")

            output_dir.mkdir(parents=True, exist_ok=True)
            attempt_logs: list[VisualFallbackCandidateLog] = list(initial_decision.candidates)
            failed_reasons: dict[str, str] = {}
            prior_failure_reason: str | None = None

            for idx, candidate in enumerate(candidates):
                if cancel_event is not None and cancel_event.is_set():
                    raise VisualCancelledError()

                model = candidate.model
                caps = candidate.capabilities

                # Determine actual execution mode for this candidate cleanly
                exec_mode = mode
                if exec_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value and not caps.supports_mode(exec_mode):
                    if req.allow_mode_fallback and caps.supports_mode(VisualGenerationMode.TEXT_TO_VIDEO.value):
                        exec_mode = VisualGenerationMode.TEXT_TO_VIDEO.value
                    else:
                        continue
                if exec_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value and ref_path is None:
                    if req.allow_mode_fallback and caps.supports_mode(VisualGenerationMode.TEXT_TO_VIDEO.value):
                        exec_mode = VisualGenerationMode.TEXT_TO_VIDEO.value
                    else:
                        continue

                width, height, _ = caps.resolve_dimensions(
                    aspect_ratio=req.aspect_ratio,
                    target_resolution=req.target_resolution,
                )
                fps = (
                    int(req.fps)
                    if req.fps and req.fps in caps.supported_fps
                    else (caps.supported_fps[0] if caps.supported_fps else 24)
                )
                min_d = caps.min_duration_seconds or 2.0
                max_d = caps.max_duration_seconds or 5.0
                duration_s = max(min_d, min(max_d, float(req.duration_seconds)))

                _stage(
                    VisualWorkflowStage.VIDEO_GENERATION,
                    20.0 + idx * 10.0,
                    f"Reserving GPU & loading video model '{model.display_name}' ({candidate.precision.value})...",
                )
                loaded = None
                t0 = time.monotonic()
                try:
                    loaded = lifecycle_manager.load_model(
                        model.model_id,
                        hardware=hardware,
                        runtime_session_id=runtime_session_id,
                        precision=candidate.precision,
                    )
                    cache_entry = cache_manager.get_entry(model.model_id, verify_integrity=False)
                    cache_path = cache_entry.local_path if cache_entry else ""
                    out_ext = "mp4" if "mp4" in caps.supported_output_formats else (caps.supported_output_formats[0] if caps.supported_output_formats else "mp4")
                    out_path = output_dir / f"scene_{req.scene_id}_{model.model_id}.{out_ext}"

                    _stage(
                        VisualWorkflowStage.VIDEO_GENERATION,
                        50.0,
                        f"Generating {exec_mode} clip ({width}x{height} @ {fps}fps, {duration_s:.1f}s) using {model.display_name}...",
                    )
                    self._video_backend.generate_video(
                        model=model,
                        capabilities=caps,
                        generation_mode=exec_mode,
                        cache_path=cache_path,
                        precision=candidate.precision,
                        gpu_indices=loaded.gpu_indices,
                        video_prompt=req.video_prompt,
                        negative_prompt=req.negative_prompt if caps.supports_negative_prompt else "",
                        reference_image_path=ref_path if exec_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value else None,
                        width=width,
                        height=height,
                        duration_seconds=duration_s,
                        fps=fps,
                        steps=req.steps if caps.supports_steps else None,
                        guidance_scale=req.guidance_scale if caps.supports_guidance_scale else None,
                        motion_intensity=req.motion_intensity if caps.supports_motion_intensity else None,
                        seed=req.seed if caps.supports_seed else None,
                        output_path=out_path,
                        cancel_event=cancel_event,
                    )

                    if cancel_event is not None and cancel_event.is_set():
                        raise VisualCancelledError()

                    _stage(
                        VisualWorkflowStage.VIDEO_VALIDATION,
                        88.0,
                        f"Validating generated video clip '{out_path.name}' via ffprobe/ffmpeg...",
                    )
                    validation = validate_video_file(out_path, decode_check=True)
                    elapsed_s = round(time.monotonic() - t0, 3)
                    used_fb = idx > 0 or initial_decision.used_fallback

                    for log in attempt_logs:
                        if log.model_id == model.model_id:
                            log.attempted = True
                            log.succeeded = True
                            log.reason = "Succeeded & validated"

                    _stage(VisualWorkflowStage.MANIFEST_CREATION, 98.0, "Clip validated and ready.")
                    self.mark_completed()
                    return SceneExecutionOutcome(
                        scene_id=req.scene_id,
                        stage="video",
                        success=True,
                        generation_mode=exec_mode,
                        requested_model_id=req.model_id or candidates[0].model.model_id,
                        actual_model_id=model.model_id,
                        used_fallback=used_fb,
                        fallback_reason=prior_failure_reason or initial_decision.fallback_reason,
                        fallback_history=[c.to_dict() for c in attempt_logs],
                        output_file_path=str(out_path),
                        video_validation=validation,
                        execution_telemetry={
                            "runtime_session_id": runtime_session_id,
                            "precision": loaded.precision.value,
                            "strategy": loaded.strategy.value,
                            "gpu_indices": loaded.gpu_indices,
                            "vram_reserved_mb": loaded.vram_consumed_mb,
                            "load_time_seconds": loaded.load_time_seconds,
                            "inference_time_seconds": elapsed_s,
                        },
                        stage_history=stage_history,
                    )
                except VisualCancelledError:
                    raise
                except Exception as exc:
                    err_str = str(exc)
                    failed_reasons[model.model_id] = err_str
                    if prior_failure_reason is None:
                        prior_failure_reason = f"{model.model_id}: {err_str}"
                    for log in attempt_logs:
                        if log.model_id == model.model_id:
                            log.attempted = True
                            log.succeeded = False
                            log.reason = err_str
                finally:
                    if loaded is not None and req.unload_after:
                        try:
                            lifecycle_manager.unload_model(model.model_id, runtime_session_id=runtime_session_id)
                        except Exception:
                            pass

            raise VisualFallbackExhaustedError(
                "All video generation models failed or failed validation: "
                + "; ".join(f"{mid}: {err}" for mid, err in failed_reasons.items()),
                code="VIDEO_GENERATION_FAILED",
            )
        except VisualCancelledError as exc:
            self.mark_failed(str(exc))
            return SceneExecutionOutcome(
                scene_id=req.scene_id,
                stage="video",
                success=False,
                generation_mode=req.generation_mode,
                requested_model_id=req.model_id,
                actual_model_id=None,
                used_fallback=False,
                fallback_reason=None,
                stage_history=stage_history,
                error_code=exc.code,
                error_message=str(exc),
            )
        except Exception as exc:
            self.mark_failed(str(exc))
            return SceneExecutionOutcome(
                scene_id=req.scene_id,
                stage="video",
                success=False,
                generation_mode=req.generation_mode,
                requested_model_id=req.model_id,
                actual_model_id=None,
                used_fallback=False,
                fallback_reason=None,
                fallback_history=[],
                stage_history=stage_history,
                error_code=getattr(exc, "code", "VIDEO_GENERATION_FAILED"),
                error_message=str(exc),
            )
