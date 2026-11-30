"""Worker-side allowlisted Script & Voice Agent task runner for Colab, Kaggle, and local workers."""

from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

from agents.script_agent import (
    ScriptAgent,
    ScriptCancelledError,
    ScriptGenerationInput,
    ScriptSectionData,
    TextInferenceBackend,
)
from agents.voice_agent import (
    AudioGenerationMode,
    AudioOutputFormat,
    TTSSynthesizerBackend,
    VoiceAgent,
    VoiceCancelledError,
    VoiceGenerationInput,
    VoicePreviewInput,
    concatenate_audio_files,
    export_audio,
    normalize_volume_audio,
    trim_silence_audio,
)
from agents.visual_agent import (
    ImageGenerationRequest,
    ImageGeneratorBackend,
    VideoGenerationRequest,
    VideoGeneratorBackend,
    VisualCancelledError,
    VisualGenerationAgent,
    VisualGenerationMode,
    build_scene_prompts,
    infer_visual_elements_from_narration,
    plan_scenes_from_script,
    validate_video_file,
)
from agents.editor_agent import (
    RenderCancelledError,
    TimelineProject,
    VideoEditorAgent,
    build_initial_timeline,
    validate_rendered_video,
)
from agents.thumbnail_agent import (
    ThumbnailAgent,
    ThumbnailCompositionSpec,
    plan_thumbnail_concepts,
)
from agents.youtube_agent import (
    YouTubeUploaderAgent,
    generate_grounded_metadata_draft,
)
from model_manager import FallbackConfigRecord, ModelCategory, ModelFallbackManager
from model_manager.schemas import ModelDefinition
from runtime_worker.authentication import RuntimeAuthenticator
from runtime_worker.client import WorkerClientError, WorkerHttpClient
from runtime_worker.model_ops import WorkerModelOperationsRunner

ALLOWED_AGENT_TASK_TYPES: frozenset[str] = frozenset(
    {
        "script_generate",
        "script_regenerate_section",
        "voice_preview",
        "voice_generate",
        "audio_process",
        "visual_scene_plan",
        "visual_prompt_generate",
        "image_generate",
        "video_generate_i2v",
        "video_generate_t2v",
        "video_validate",
        "visual_model_health",
        "editor_timeline_build",
        "editor_clip_process",
        "editor_audio_mix",
        "editor_render_video",
        "editor_render_validate",
        "thumbnail_analyze_video",
        "thumbnail_generate",
        "thumbnail_compose",
        "thumbnail_export",
        "youtube_metadata_generate",
    }
)


class WorkerAgentOperationsRunner:
    """Polls allowlisted Phase 7 & Phase 8 agent tasks from FastAPI and executes them on the GPU runtime."""

    def __init__(
        self,
        *,
        authenticator: RuntimeAuthenticator,
        client: WorkerHttpClient,
        model_ops: WorkerModelOperationsRunner,
        poll_interval_seconds: float = 2.0,
        text_backend: TextInferenceBackend | None = None,
        synthesizer: TTSSynthesizerBackend | None = None,
        image_backend: ImageGeneratorBackend | None = None,
        video_backend: VideoGeneratorBackend | None = None,
    ) -> None:
        self._auth = authenticator
        self._client = client
        self._model_ops = model_ops
        self._poll_interval = max(0.5, float(poll_interval_seconds))

        self.script_agent = ScriptAgent(text_backend=text_backend)
        self.voice_agent = VoiceAgent(synthesizer=synthesizer)
        self.visual_agent = VisualGenerationAgent(
            image_backend=image_backend,
            video_backend=video_backend,
        )
        self.editor_agent = VideoEditorAgent()
        self.thumbnail_agent = ThumbnailAgent()
        self.youtube_agent = YouTubeUploaderAgent()

        self._lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_task: Callable[[dict[str, Any]], None] | None = None

    def cancel_task(self, task_id: str) -> None:
        with self._lock:
            ev = self._cancel_events.get(task_id)
            if ev is not None:
                ev.set()

    def _register_cancel_event(self, task_id: str) -> threading.Event:
        with self._lock:
            ev = threading.Event()
            self._cancel_events[task_id] = ev
            return ev

    def _clear_cancel_event(self, task_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(task_id, None)

    def poll_once(self) -> int:
        creds = self._auth.credentials
        if creds is None:
            return 0
        try:
            response = self._client.get_json(
                f"/api/v1/agents/worker/tasks/pending?session_id={creds.session_id}",
                headers=self._auth.auth_headers(),
                retry=False,
            )
        except WorkerClientError:
            return 0

        data = response.get("data") if isinstance(response.get("data"), dict) else response
        if not isinstance(data, dict):
            return 0

        for cid in data.get("cancel_task_ids") or []:
            self.cancel_task(str(cid))

        tasks = data.get("tasks")
        if not isinstance(tasks, list):
            return 0

        executed = 0
        for task in tasks:
            if not isinstance(task, dict):
                continue
            self.execute_task(task)
            executed += 1
        return executed

    def _sync_custom_definitions_and_fallbacks(
        self, task: dict[str, Any]
    ) -> ModelFallbackManager:
        for raw_def in task.get("model_definitions") or []:
            if isinstance(raw_def, dict):
                try:
                    defn = ModelDefinition.from_dict(raw_def)
                    if self._model_ops.registry.get(defn.model_id) is None:
                        self._model_ops.registry.register_custom(defn)
                except ValueError:
                    pass

        fallback_mgr = ModelFallbackManager(
            self._model_ops.registry,
            self._model_ops.cache,
        )
        for raw_fb in task.get("fallback_configs") or []:
            if isinstance(raw_fb, dict) and raw_fb.get("task_key"):
                try:
                    fallback_mgr.set_config(
                        FallbackConfigRecord(
                            task_key=str(raw_fb["task_key"]),
                            category=ModelCategory(str(raw_fb["category"])),
                            primary_model_id=str(raw_fb["primary_model_id"]),
                            fallback_model_ids=[str(m) for m in (raw_fb.get("fallback_model_ids") or [])],
                            auto_fallback_enabled=bool(raw_fb.get("auto_fallback_enabled", True)),
                        )
                    )
                except ValueError:
                    pass
        return fallback_mgr

    def execute_task(self, task: dict[str, Any]) -> dict[str, Any]:
        creds = self._auth.credentials
        session_id = creds.session_id if creds else str(task.get("runtime_session_id") or "")
        task_id = str(task["task_id"])
        task_type = str(task.get("task_type") or "")
        project_id = str(task.get("project_id") or "")
        payload = task.get("payload") if isinstance(task.get("payload"), dict) else {}

        if task_type not in ALLOWED_AGENT_TASK_TYPES:
            report = {
                "task_id": task_id,
                "status": "failed",
                "progress_percent": 0.0,
                "message": f"Rejected unsupported worker task_type '{task_type}'.",
                "error_code": "UNSUPPORTED_WORKER_TASK",
                "error_message": f"Task '{task_type}' is not in the Phase 7 allowlist.",
            }
            self._report_task(report)
            return report

        cancel_event = self._register_cancel_event(task_id)
        self._report_task(
            {
                "task_id": task_id,
                "status": "running",
                "progress_percent": 2.0,
                "message": f"Worker started {task_type}.",
            }
        )

        try:
            fallback_mgr = self._sync_custom_definitions_and_fallbacks(task)
            hw = self._model_ops.build_hardware_profile(session_id=session_id or None)
            result_payload: dict[str, Any] = {}
            message = f"{task_type} completed."

            if task_type == "script_generate":
                req = ScriptGenerationInput(
                    project_id=project_id,
                    topic=str(payload.get("topic") or ""),
                    title=payload.get("title"),
                    language=str(payload.get("language") or "en"),
                    target_audience=str(payload.get("target_audience") or "Curious general audience"),
                    category=str(payload.get("category") or "Documentary"),
                    target_duration_minutes=int(payload.get("target_duration_minutes") or 8),
                    writing_style=str(payload.get("writing_style") or "Analytical Documentary"),
                    tone=str(payload.get("tone") or "Professional"),
                    script_format=str(payload.get("script_format") or "Documentary"),
                    additional_instructions=str(payload.get("additional_instructions") or ""),
                    include_cta=bool(payload.get("include_cta", True)),
                    model_id=payload.get("model_id"),
                    allow_fallback=bool(payload.get("allow_fallback", True)),
                )

                def _on_script_progress(pct: float, msg: str) -> None:
                    self._report_task(
                        {
                            "task_id": task_id,
                            "status": "running",
                            "progress_percent": pct,
                            "message": msg,
                        }
                    )

                output = self.script_agent.generate_script(
                    req,
                    registry=self._model_ops.registry,
                    cache_manager=self._model_ops.cache,
                    lifecycle_manager=self._model_ops.lifecycle,
                    hardware=hw,
                    fallback_manager=fallback_mgr,
                    runtime_session_id=session_id or None,
                    script_id=payload.get("script_id"),
                    cancel_event=cancel_event,
                    progress_callback=_on_script_progress,
                    unload_after=bool(payload.get("unload_after", False)),
                )
                result_payload = {"script": output.to_dict()}
                message = f"Generated script '{output.title}' ({output.total_word_count} words)."

            elif task_type == "script_regenerate_section":
                sec_raw = payload.get("section") if isinstance(payload.get("section"), dict) else {}
                section = ScriptSectionData.from_dict(
                    sec_raw,
                    tone=str(payload.get("tone") or "Professional"),
                )
                updated_sec, model_info = self.script_agent.regenerate_section(
                    script_title=str(payload.get("script_title") or ""),
                    topic=str(payload.get("topic") or ""),
                    language=str(payload.get("language") or "en"),
                    writing_style=str(payload.get("writing_style") or "Analytical Documentary"),
                    tone=str(payload.get("tone") or "Professional"),
                    section=section,
                    instructions=str(payload.get("instructions") or ""),
                    registry=self._model_ops.registry,
                    cache_manager=self._model_ops.cache,
                    lifecycle_manager=self._model_ops.lifecycle,
                    hardware=hw,
                    requested_model_id=payload.get("model_id"),
                    allow_fallback=bool(payload.get("allow_fallback", True)),
                    fallback_manager=fallback_mgr,
                    runtime_session_id=session_id or None,
                    cancel_event=cancel_event,
                )
                result_payload = {
                    "section": updated_sec.to_dict(),
                    "model_info": model_info.to_dict(),
                }
                message = f"Regenerated section '{updated_sec.section_title}'."

            elif task_type == "voice_preview":
                with tempfile.TemporaryDirectory(prefix="docustudio_preview_") as tmpdir:
                    req = VoicePreviewInput(
                        project_id=project_id,
                        model_id=str(payload.get("model_id") or ""),
                        voice_id=str(payload.get("voice_id") or "narrator_default"),
                        language=str(payload.get("language") or "en"),
                        sample_text=str(payload.get("sample_text") or "Welcome to DocuStudio AI."),
                        speed=float(payload.get("speed") or 1.0),
                        pitch=float(payload["pitch"]) if payload.get("pitch") is not None else None,
                        volume=float(payload.get("volume") or 1.0),
                        sample_rate=int(payload.get("sample_rate") or 24000),
                        output_format=AudioOutputFormat(str(payload.get("output_format") or "wav")),
                    )
                    out_path, validation, caps = self.voice_agent.generate_preview(
                        req,
                        output_dir=Path(tmpdir),
                        registry=self._model_ops.registry,
                        cache_manager=self._model_ops.cache,
                        lifecycle_manager=self._model_ops.lifecycle,
                        hardware=hw,
                        runtime_session_id=session_id or None,
                        cancel_event=cancel_event,
                    )
                    uploaded = self._upload_audio_file(
                        task_id=task_id,
                        file_path=out_path,
                        role="preview",
                        section_id=None,
                        validation=validation.to_dict(),
                        model_id=req.model_id,
                        voice_id=req.voice_id,
                        language=req.language,
                    )
                    result_payload = {
                        "uploaded_asset": uploaded,
                        "validation": validation.to_dict(),
                        "capabilities": caps.to_dict(),
                    }
                    message = f"Generated voice preview for '{req.voice_id}'."

            elif task_type == "voice_generate":
                with tempfile.TemporaryDirectory(prefix="docustudio_voice_") as tmpdir:
                    req = VoiceGenerationInput(
                        project_id=project_id,
                        script_id=str(payload.get("script_id") or ""),
                        model_id=str(payload.get("model_id") or ""),
                        language=str(payload.get("language") or "en"),
                        voice_id=str(payload.get("voice_id") or "narrator_default"),
                        gender=payload.get("gender"),
                        speed=float(payload.get("speed") or 1.0),
                        pitch=float(payload["pitch"]) if payload.get("pitch") is not None else None,
                        volume=float(payload.get("volume") or 1.0),
                        output_format=AudioOutputFormat(str(payload.get("output_format") or "wav")),
                        sample_rate=int(payload.get("sample_rate") or 24000),
                        pause_between_sections_ms=int(payload.get("pause_between_sections_ms") or 450),
                        mode=AudioGenerationMode(str(payload.get("mode") or "batch_combined")),
                        trim_silence=bool(payload.get("trim_silence", False)),
                        normalize_volume=bool(payload.get("normalize_volume", True)),
                        unload_after=bool(payload.get("unload_after", False)),
                    )
                    sections = list(payload.get("sections") or [])

                    def _on_voice_progress(pct: float, msg: str, _sec_res: Any) -> None:
                        self._report_task(
                            {
                                "task_id": task_id,
                                "status": "running",
                                "progress_percent": pct,
                                "message": msg,
                            }
                        )

                    batch = self.voice_agent.generate_sections(
                        req,
                        sections=sections,
                        work_dir=Path(tmpdir),
                        registry=self._model_ops.registry,
                        cache_manager=self._model_ops.cache,
                        lifecycle_manager=self._model_ops.lifecycle,
                        hardware=hw,
                        runtime_session_id=session_id or None,
                        cancel_event=cancel_event,
                        progress_callback=_on_voice_progress,
                    )

                    uploaded_sections: list[dict[str, Any]] = []
                    for sec_res in batch.section_results:
                        entry: dict[str, Any] = {
                            "section_id": sec_res.section_id,
                            "section_order": sec_res.section_order,
                            "section_title": sec_res.section_title,
                            "success": sec_res.success,
                            "error_message": sec_res.error_message,
                            "validation": sec_res.validation.to_dict() if sec_res.validation else None,
                            "uploaded_asset": None,
                        }
                        if sec_res.success and sec_res.file_path and sec_res.validation:
                            entry["uploaded_asset"] = self._upload_audio_file(
                                task_id=task_id,
                                file_path=sec_res.file_path,
                                role="section",
                                section_id=sec_res.section_id,
                                validation=sec_res.validation.to_dict(),
                                model_id=req.model_id,
                                voice_id=req.voice_id,
                                language=req.language,
                            )
                        uploaded_sections.append(entry)

                    uploaded_master: dict[str, Any] | None = None
                    if batch.combined_file_path and batch.combined_validation:
                        uploaded_master = self._upload_audio_file(
                            task_id=task_id,
                            file_path=batch.combined_file_path,
                            role="full_narration",
                            section_id=None,
                            validation=batch.combined_validation.to_dict(),
                            model_id=req.model_id,
                            voice_id=req.voice_id,
                            language=req.language,
                        )

                    if batch.cancelled:
                        raise VoiceCancelledError()

                    result_payload = {
                        "job_id": payload.get("job_id"),
                        "section_results": uploaded_sections,
                        "master_asset": uploaded_master,
                        "master_validation": batch.combined_validation.to_dict() if batch.combined_validation else None,
                        "completed_count": batch.completed_count,
                        "failed_count": batch.failed_count,
                    }
                    message = (
                        f"Generated {batch.completed_count} section audio track(s)"
                        + (f" ({batch.failed_count} failed)." if batch.failed_count else ".")
                    )

            elif task_type == "audio_process":
                operation = str(payload.get("operation") or "")
                input_assets = list(payload.get("input_assets") or [])
                if not input_assets:
                    raise ValueError("audio_process requires at least one input asset.")

                with tempfile.TemporaryDirectory(prefix="docustudio_audioproc_") as tmpdir:
                    work_dir = Path(tmpdir)
                    local_inputs: list[Path] = []
                    for idx, item in enumerate(input_assets):
                        asset_id = str(item["asset_id"])
                        filename = Path(str(item.get("filename") or f"input_{idx}.wav")).name
                        dest = work_dir / f"in_{idx:03d}_{filename}"
                        self._client.download_to_file(
                            f"/api/v1/projects/{project_id}/assets/{asset_id}/download",
                            str(dest),
                            headers=self._auth.auth_headers(),
                        )
                        local_inputs.append(dest)

                    out_format = str(payload.get("output_format") or "wav").lower()
                    out_file = work_dir / f"processed_{task_id}.{out_format}"
                    if operation == "combine":
                        validation = concatenate_audio_files(
                            local_inputs,
                            out_file,
                            pause_ms=int(payload.get("pause_between_sections_ms") or 450),
                            target_sample_rate=int(payload.get("sample_rate") or 24000),
                            output_format=out_format,
                            normalize_final=bool(payload.get("normalize_volume", True)),
                            trim_section_silence=bool(payload.get("trim_silence", False)),
                        )
                    elif operation == "normalize":
                        validation = normalize_volume_audio(
                            local_inputs[0],
                            out_file,
                            volume_multiplier=float(payload.get("volume") or 1.0),
                        )
                    elif operation == "trim_silence":
                        validation = trim_silence_audio(local_inputs[0], out_file)
                    elif operation == "export":
                        validation = export_audio(
                            local_inputs[0],
                            out_file,
                            output_format=out_format,
                            sample_rate=int(payload["sample_rate"]) if payload.get("sample_rate") else None,
                        )
                    else:
                        raise ValueError(f"Unsupported audio_process operation '{operation}'.")

                    uploaded = self._upload_audio_file(
                        task_id=task_id,
                        file_path=out_file,
                        role="processed",
                        section_id=None,
                        validation=validation.to_dict(),
                        model_id=payload.get("model_id"),
                        voice_id=payload.get("voice_id"),
                        language=payload.get("language"),
                        source_audio_asset_id=payload.get("source_audio_asset_id"),
                    )
                    result_payload = {
                        "operation": operation,
                        "uploaded_asset": uploaded,
                        "validation": validation.to_dict(),
                    }
                    message = f"Audio processing '{operation}' completed."

            elif task_type == "visual_scene_plan":
                scenes = plan_scenes_from_script(
                    script_payload=dict(payload.get("script") or {}),
                    aspect_ratio=str(payload.get("aspect_ratio") or "16:9"),
                    target_resolution=str(payload.get("target_resolution") or "480p"),
                    visual_style=str(payload.get("visual_style") or "Cinematic"),
                    motion_style=str(payload.get("motion_style") or "cinematic"),
                    generation_mode=str(payload.get("generation_mode") or VisualGenerationMode.IMAGE_TO_VIDEO.value),
                    selected_model_id=payload.get("model_id"),
                    target_scene_duration_seconds=float(payload.get("target_scene_duration_seconds") or 12.0),
                    allow_unapproved=bool(payload.get("allow_unapproved", False)),
                )
                result_payload = {"scenes": [s.to_dict() for s in scenes]}
                message = f"Planned {len(scenes)} visual scene(s)."

            elif task_type == "visual_prompt_generate":
                elements = infer_visual_elements_from_narration(
                    section_title=str(payload.get("scene_title") or payload.get("source_section_title") or "Scene"),
                    narration_text=str(payload.get("narration_text") or ""),
                    visual_style=str(payload.get("visual_style") or "Cinematic"),
                    motion_style=str(payload.get("motion_style") or "cinematic"),
                    topic_context=str(payload.get("topic") or ""),
                )
                prompts = build_scene_prompts(
                    elements,
                    custom_guidance=str(payload.get("instructions") or ""),
                )
                result_payload = {
                    "scene_id": payload.get("scene_id"),
                    "prompts": prompts,
                    "elements": {
                        "environment": elements.environment,
                        "lighting": elements.lighting,
                        "atmosphere": elements.atmosphere,
                        "time_of_day": elements.time_of_day,
                        "composition": elements.composition,
                        "camera_movement": elements.camera_movement,
                        "subject_movement": elements.subject_movement,
                    },
                }
                message = "Regenerated visual scene prompts."

            elif task_type == "image_generate":
                with tempfile.TemporaryDirectory(prefix=f"docustudio_img_{project_id}_") as tmpdir:
                    scene_id = str(payload.get("scene_id") or "")
                    req = ImageGenerationRequest(
                        project_id=project_id,
                        scene_id=scene_id,
                        prompt=str(payload.get("image_prompt") or payload.get("prompt") or ""),
                        negative_prompt=str(payload.get("negative_prompt") or ""),
                        model_id=payload.get("model_id"),
                        fallback_model_ids=[str(m) for m in (payload.get("fallback_model_ids") or [])],
                        aspect_ratio=str(payload.get("aspect_ratio") or "16:9"),
                        target_resolution=str(payload.get("target_resolution") or "720p"),
                        width=int(payload["width"]) if payload.get("width") else None,
                        height=int(payload["height"]) if payload.get("height") else None,
                        seed=int(payload["seed"]) if payload.get("seed") is not None else None,
                        steps=int(payload["steps"]) if payload.get("steps") is not None else None,
                        guidance_scale=(
                            float(payload["guidance_scale"])
                            if payload.get("guidance_scale") is not None
                            else None
                        ),
                        image_format=str(payload.get("image_format") or "png"),
                        unload_after=bool(payload.get("unload_after", False)),
                    )

                    def _on_img_progress(pct: float, msg: str) -> None:
                        self._report_task(
                            {
                                "task_id": task_id,
                                "status": "running",
                                "progress_percent": pct,
                                "message": msg,
                            }
                        )

                    outcome = self.visual_agent.generate_reference_image(
                        req,
                        output_dir=Path(tmpdir),
                        registry=self._model_ops.registry,
                        cache_manager=self._model_ops.cache,
                        lifecycle_manager=self._model_ops.lifecycle,
                        hardware=hw,
                        fallback_manager=fallback_mgr,
                        runtime_session_id=session_id or None,
                        cancel_event=cancel_event,
                        progress_callback=_on_img_progress,
                    )
                    if not outcome.success or not outcome.output_file_path or not outcome.image_validation:
                        raise RuntimeError(outcome.error_message or "Image generation failed.")

                    uploaded = self._upload_image_file(
                        task_id=task_id,
                        file_path=Path(outcome.output_file_path),
                        scene_id=scene_id,
                        validation=outcome.image_validation.to_dict(),
                        model_id=outcome.actual_model_id,
                        prompt_used=req.prompt,
                    )
                    result_payload = {
                        "scene_id": scene_id,
                        "visual_job_id": payload.get("visual_job_id"),
                        "attempt_id": payload.get("attempt_id"),
                        "outcome": outcome.to_dict(),
                        "uploaded_asset": uploaded,
                    }
                    message = f"Generated reference image for scene {scene_id} using {outcome.actual_model_id}."

            elif task_type in {"video_generate_i2v", "video_generate_t2v"}:
                with tempfile.TemporaryDirectory(prefix=f"docustudio_vid_{project_id}_") as tmpdir:
                    work_dir = Path(tmpdir)
                    scene_id = str(payload.get("scene_id") or "")
                    mode = (
                        VisualGenerationMode.IMAGE_TO_VIDEO.value
                        if task_type == "video_generate_i2v"
                        else VisualGenerationMode.TEXT_TO_VIDEO.value
                    )
                    ref_local_path: str | None = None
                    if mode == VisualGenerationMode.IMAGE_TO_VIDEO.value and payload.get("reference_asset_id"):
                        ref_asset_id = str(payload["reference_asset_id"])
                        ref_ext = Path(str(payload.get("reference_filename") or "ref.png")).suffix or ".png"
                        ref_dest = work_dir / f"ref_{scene_id}{ref_ext}"
                        self._client.download_to_file(
                            f"/api/v1/projects/{project_id}/assets/{ref_asset_id}/download",
                            str(ref_dest),
                            headers=self._auth.auth_headers(),
                        )
                        ref_local_path = str(ref_dest)

                    req = VideoGenerationRequest(
                        project_id=project_id,
                        scene_id=scene_id,
                        generation_mode=mode,
                        video_prompt=str(payload.get("video_prompt") or ""),
                        negative_prompt=str(payload.get("negative_prompt") or ""),
                        reference_image_path=ref_local_path,
                        model_id=payload.get("model_id"),
                        fallback_model_ids=[str(m) for m in (payload.get("fallback_model_ids") or [])],
                        allow_fallback=bool(payload.get("allow_fallback", True)),
                        allow_mode_fallback=bool(payload.get("allow_mode_fallback", False)),
                        aspect_ratio=str(payload.get("aspect_ratio") or "16:9"),
                        target_resolution=str(payload.get("target_resolution") or "480p"),
                        duration_seconds=float(payload.get("duration_seconds") or 3.0),
                        fps=int(payload["fps"]) if payload.get("fps") else None,
                        motion_intensity=(
                            float(payload["motion_intensity"])
                            if payload.get("motion_intensity") is not None
                            else None
                        ),
                        camera_movement=str(payload.get("camera_movement") or "slow_zoom_in"),
                        seed=int(payload["seed"]) if payload.get("seed") is not None else None,
                        steps=int(payload["steps"]) if payload.get("steps") is not None else None,
                        guidance_scale=(
                            float(payload["guidance_scale"])
                            if payload.get("guidance_scale") is not None
                            else None
                        ),
                        output_format=str(payload.get("output_format") or "mp4"),
                        unload_after=bool(payload.get("unload_after", False)),
                    )

                    def _on_vid_progress(pct: float, msg: str) -> None:
                        self._report_task(
                            {
                                "task_id": task_id,
                                "status": "running",
                                "progress_percent": pct,
                                "message": msg,
                            }
                        )

                    outcome = self.visual_agent.generate_scene_video(
                        req,
                        output_dir=work_dir,
                        registry=self._model_ops.registry,
                        cache_manager=self._model_ops.cache,
                        lifecycle_manager=self._model_ops.lifecycle,
                        hardware=hw,
                        fallback_manager=fallback_mgr,
                        runtime_session_id=session_id or None,
                        cancel_event=cancel_event,
                        progress_callback=_on_vid_progress,
                    )
                    if not outcome.success or not outcome.output_file_path or not outcome.video_validation:
                        if outcome.error_code == "VISUAL_CANCELLED":
                            raise VisualCancelledError(outcome.error_message or "Cancelled by user.")
                        result_payload = {
                            "scene_id": scene_id,
                            "visual_job_id": payload.get("visual_job_id"),
                            "attempt_id": payload.get("attempt_id"),
                            "outcome": outcome.to_dict(),
                        }
                        report = {
                            "task_id": task_id,
                            "status": "failed",
                            "progress_percent": 0.0,
                            "message": outcome.error_message or "Video generation failed.",
                            "error_code": outcome.error_code or "VIDEO_GENERATION_FAILED",
                            "error_message": outcome.error_message or "Video generation failed.",
                            "result": result_payload,
                        }
                        self._report_task(report)
                        self._model_ops.sync_state()
                        return report

                    uploaded = self._upload_video_file(
                        task_id=task_id,
                        file_path=Path(outcome.output_file_path),
                        scene_id=scene_id,
                        generation_mode=outcome.generation_mode,
                        validation=outcome.video_validation.to_dict(),
                        model_id=outcome.actual_model_id,
                        prompt_used=req.video_prompt,
                    )
                    result_payload = {
                        "scene_id": scene_id,
                        "visual_job_id": payload.get("visual_job_id"),
                        "attempt_id": payload.get("attempt_id"),
                        "outcome": outcome.to_dict(),
                        "uploaded_asset": uploaded,
                    }
                    message = (
                        f"Generated & validated {outcome.generation_mode} clip for scene {scene_id} "
                        f"with {outcome.actual_model_id}."
                    )

            elif task_type == "video_validate":
                with tempfile.TemporaryDirectory(prefix=f"docustudio_val_{project_id}_") as tmpdir:
                    asset_id = str(payload.get("asset_id") or "")
                    filename = Path(str(payload.get("filename") or "clip.mp4")).name
                    dest = Path(tmpdir) / filename
                    self._client.download_to_file(
                        f"/api/v1/projects/{project_id}/assets/{asset_id}/download",
                        str(dest),
                        headers=self._auth.auth_headers(),
                    )
                    val_report = validate_video_file(dest, decode_check=True)
                    result_payload = {
                        "scene_asset_id": payload.get("scene_asset_id"),
                        "validation": val_report.to_dict(),
                    }
                    message = f"Validated video asset '{filename}' ({val_report.width}x{val_report.height})."

            elif task_type == "visual_model_health":
                caps = self.visual_agent.discover_models(
                    registry=self._model_ops.registry,
                    cache_manager=self._model_ops.cache,
                    lifecycle_manager=self._model_ops.lifecycle,
                    hardware=hw,
                )
                result_payload = {"models": [c.to_dict() for c in caps]}
                message = f"Inspected {len(caps)} visual model(s)."

            elif task_type == "editor_timeline_build":
                tl = build_initial_timeline(
                    project_id=project_id,
                    project_name=str(payload.get("project_name") or project_id),
                    width=int(payload.get("width") or 1920),
                    height=int(payload.get("height") or 1080),
                    fps=float(payload.get("fps") or 24.0),
                    aspect_ratio=str(payload.get("aspect_ratio") or "16:9"),
                    scene_items=list(payload.get("scene_items") or []),
                    narration_items=list(payload.get("narration_items") or []),
                )
                result_payload = {"timeline": tl.to_dict()}
                message = "Built Phase 9 timeline on worker."

            elif task_type in {"editor_clip_process", "editor_audio_mix", "editor_render_video"}:
                with tempfile.TemporaryDirectory(prefix=f"docustudio_ed_{project_id}_") as tmpdir:
                    work_dir = Path(tmpdir)
                    tl_dict = dict(payload.get("timeline") or {})
                    tl = TimelineProject.from_dict(tl_dict)
                    # Download referenced assets by asset_id into isolated work_dir
                    downloaded_map: dict[str, Path] = {}
                    for tr in tl.tracks:
                        for clip in tr.clips:
                            if clip.asset_id:
                                if clip.asset_id not in downloaded_map:
                                    ext = Path(clip.source_path).suffix or (
                                        ".wav" if clip.source_type == "audio" else ".mp4"
                                    )
                                    dest = work_dir / f"in_{clip.asset_id}{ext}"
                                    self._client.download_to_file(
                                        f"/api/v1/projects/{project_id}/assets/{clip.asset_id}/download",
                                        str(dest),
                                        headers=self._auth.auth_headers(),
                                    )
                                    downloaded_map[clip.asset_id] = dest
                                clip.source_path = str(downloaded_map[clip.asset_id])

                    if task_type == "editor_audio_mix":
                        mix_out = work_dir / f"mix_{task_id}.wav"
                        self.editor_agent.render_audio_preview(tl, output_path=mix_out)
                        result_payload = {"mixed_bytes_size": mix_out.stat().st_size}
                        message = "Mixed multi-track timeline audio on worker."
                    else:
                        exp = dict(payload.get("export_settings") or {})
                        out_mp4 = work_dir / f"master_{task_id}.mp4"

                        def _on_ed_progress(pct: float, msg: str) -> None:
                            self._report_task(
                                {
                                    "task_id": task_id,
                                    "status": "running",
                                    "progress_percent": pct,
                                    "message": msg,
                                }
                            )

                        res = self.editor_agent.render_video(
                            tl,
                            output_path=out_mp4,
                            profile_id=str(exp.get("profile_id") or "youtube_landscape_1080p"),
                            quality_preset=str(exp.get("quality_preset") or "standard"),
                            subtitle_mode=exp.get("subtitle_mode"),
                            custom_width=exp.get("custom_width"),
                            custom_height=exp.get("custom_height"),
                            custom_fps=exp.get("custom_fps"),
                            custom_aspect_ratio=exp.get("custom_aspect_ratio"),
                            cancel_event=cancel_event,
                            progress_callback=_on_ed_progress,
                            work_parent_dir=work_dir,
                        )
                        if not res.success or not res.output_path:
                            if res.error_code == "RENDER_CANCELLED":
                                raise RenderCancelledError(res.error_message or "Cancelled by user.")
                            raise RuntimeError(res.error_message or "Video render failed.")

                        uploaded = self._upload_render_file(
                            task_id=task_id,
                            file_path=Path(res.output_path),
                            render_job_id=str(payload.get("render_job_id") or ""),
                            upscaled=res.upscaled,
                            font_fallback_used=res.font_fallback_used,
                        )
                        result_payload = {
                            "render_job_id": payload.get("render_job_id"),
                            "attempt_id": payload.get("attempt_id"),
                            "render_result": res.to_dict(),
                            "uploaded_asset": uploaded,
                        }
                        message = f"Rendered & validated MP4 master ({res.width}x{res.height})."

            elif task_type == "editor_render_validate":
                with tempfile.TemporaryDirectory(prefix=f"docustudio_edval_{project_id}_") as tmpdir:
                    asset_id = str(payload.get("asset_id") or "")
                    filename = Path(str(payload.get("filename") or "master.mp4")).name
                    dest = Path(tmpdir) / filename
                    self._client.download_to_file(
                        f"/api/v1/projects/{project_id}/assets/{asset_id}/download",
                        str(dest),
                        headers=self._auth.auth_headers(),
                    )
                    probe = validate_rendered_video(dest, expect_audio=True)
                    result_payload = {"validation": probe.to_dict()}
                    message = f"Validated rendered video '{filename}' ({probe.width}x{probe.height})."

            elif task_type == "thumbnail_generate":
                concepts = plan_thumbnail_concepts(
                    project_name=str(payload.get("project_name") or project_id),
                    script_title=payload.get("script_title"),
                    topic=str(payload.get("topic") or ""),
                    scenes=list(payload.get("scenes") or []),
                    style=str(payload.get("style") or "professional_documentary"),
                    concept_count=int(payload.get("concept_count") or 3),
                    headline_override=payload.get("headline_override"),
                    subtitle_override=payload.get("subtitle_override"),
                    custom_prompt=str(payload.get("custom_prompt") or ""),
                    duration_seconds=float(payload.get("duration_seconds") or 60.0),
                )
                result_payload = {"concepts": [c.to_dict() for c in concepts]}
                message = f"Planned {len(concepts)} thumbnail concept(s) on worker."

            elif task_type in {"thumbnail_compose", "thumbnail_export"}:
                with tempfile.TemporaryDirectory(prefix=f"docustudio_th_{project_id}_") as tmpdir:
                    spec = ThumbnailCompositionSpec.from_dict(dict(payload.get("composition_spec") or {}))
                    out_fmt = str(payload.get("output_format") or "png")
                    out_file = Path(tmpdir) / f"thumb_{task_id}.{out_fmt}"
                    self.thumbnail_agent.compose(spec, output_path=out_file, output_format=out_fmt)
                    val = self.thumbnail_agent.validate_output(out_file)
                    result_payload = {"validation": val.to_dict(), "byte_size": out_file.stat().st_size}
                    message = f"Composed thumbnail ({val.width}x{val.height})."

            elif task_type == "thumbnail_analyze_video":
                with tempfile.TemporaryDirectory(prefix=f"docustudio_thanalyze_{project_id}_") as tmpdir:
                    asset_id = str(payload.get("asset_id") or "")
                    dest = Path(tmpdir) / "master.mp4"
                    self._client.download_to_file(
                        f"/api/v1/projects/{project_id}/assets/{asset_id}/download",
                        str(dest),
                        headers=self._auth.auth_headers(),
                    )
                    report = self.thumbnail_agent.analyze_video(
                        project_id=project_id,
                        render_asset_id=payload.get("render_asset_id"),
                        video_path=dest,
                        output_dir=Path(tmpdir) / "keyframes",
                        project_name=str(payload.get("project_name") or project_id),
                        script_title=payload.get("script_title"),
                        scenes=list(payload.get("scenes") or []),
                        phase10_handoff=dict(payload.get("phase10_handoff") or {}),
                    )
                    result_payload = {"analysis": report.to_dict()}
                    message = f"Analyzed video and extracted {len(report.candidate_keyframes)} keyframe(s)."

            elif task_type == "youtube_metadata_generate":
                draft = generate_grounded_metadata_draft(
                    project_name=str(payload.get("project_name") or project_id),
                    project_description=str(payload.get("project_description") or ""),
                    video_type=str(payload.get("video_type") or "Documentary"),
                    video_style=str(payload.get("video_style") or ""),
                    script_title=payload.get("script_title"),
                    script_intro=str(payload.get("script_intro") or ""),
                    sections=list(payload.get("sections") or []),
                    handoff_chapters=list(payload.get("handoff_chapters") or []),
                    duration_seconds=float(payload.get("duration_seconds") or 0.0),
                    suggested_thumbnail_id=payload.get("suggested_thumbnail_id"),
                    custom_instructions=str(payload.get("custom_instructions") or ""),
                )
                result_payload = {"metadata": draft.to_dict()}
                message = "Generated YouTube metadata draft on worker."

            final_status = "completed"
            if task_type == "voice_generate" and result_payload.get("failed_count", 0) > 0:
                if result_payload.get("completed_count", 0) == 0:
                    final_status = "failed"
                else:
                    final_status = "completed_with_errors"

            report = {
                "task_id": task_id,
                "status": final_status,
                "progress_percent": 100.0,
                "message": message,
                "result": result_payload,
            }
            self._report_task(report)
            self._model_ops.sync_state()
            if self._on_task is not None:
                self._on_task(report)
            return report

        except (ScriptCancelledError, VoiceCancelledError, VisualCancelledError, RenderCancelledError) as exc:
            report = {
                "task_id": task_id,
                "status": "cancelled",
                "progress_percent": 0.0,
                "message": str(exc),
                "error_code": getattr(exc, "code", "CANCELLED"),
                "error_message": str(exc),
            }
            self._report_task(report)
            self._model_ops.sync_state()
            return report
        except Exception as exc:
            report = {
                "task_id": task_id,
                "status": "failed",
                "progress_percent": 0.0,
                "message": f"{task_type} failed.",
                "error_code": getattr(exc, "code", "TASK_FAILED"),
                "error_message": str(exc),
            }
            self._report_task(report)
            self._model_ops.sync_state()
            return report
        finally:
            self._clear_cancel_event(task_id)

    def _upload_audio_file(
        self,
        *,
        task_id: str,
        file_path: Path,
        role: str,
        section_id: str | None,
        validation: dict[str, Any],
        model_id: str | None = None,
        voice_id: str | None = None,
        language: str | None = None,
        source_audio_asset_id: str | None = None,
    ) -> dict[str, Any]:
        fields = {
            "session_id": self._auth.credentials.session_id if self._auth.credentials else "local",
            "role": role,
            "audio_format": str(validation.get("audio_format") or "wav"),
            "sample_rate": str(validation.get("sample_rate") or 24000),
            "channels": str(validation.get("channels") or 1),
            "duration_seconds": str(validation.get("duration_seconds") or 0.0),
        }
        if section_id:
            fields["section_id"] = section_id
        if model_id:
            fields["model_id"] = model_id
        if voice_id:
            fields["voice_id"] = voice_id
        if language:
            fields["language"] = language
        if source_audio_asset_id:
            fields["source_audio_asset_id"] = source_audio_asset_id

        resp = self._client.post_multipart_file(
            f"/api/v1/agents/worker/tasks/{task_id}/upload-audio",
            file_path=str(file_path),
            field_name="file",
            form_fields=fields,
            headers=self._auth.auth_headers(),
        )
        data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        return dict(data) if isinstance(data, dict) else {}

    def _upload_image_file(
        self,
        *,
        task_id: str,
        file_path: Path,
        scene_id: str,
        validation: dict[str, Any],
        model_id: str | None = None,
        prompt_used: str = "",
    ) -> dict[str, Any]:
        fields = {
            "session_id": self._auth.credentials.session_id if self._auth.credentials else "local",
            "scene_id": scene_id,
            "image_format": str(validation.get("image_format") or "png"),
            "width": str(validation.get("width") or 0),
            "height": str(validation.get("height") or 0),
            "prompt_used": prompt_used[:2000],
        }
        if model_id:
            fields["model_id"] = model_id
        resp = self._client.post_multipart_file(
            f"/api/v1/agents/worker/tasks/{task_id}/upload-image",
            file_path=str(file_path),
            field_name="file",
            form_fields=fields,
            headers=self._auth.auth_headers(),
        )
        data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        return dict(data) if isinstance(data, dict) else {}

    def _upload_video_file(
        self,
        *,
        task_id: str,
        file_path: Path,
        scene_id: str,
        generation_mode: str,
        validation: dict[str, Any],
        model_id: str | None = None,
        prompt_used: str = "",
    ) -> dict[str, Any]:
        fields = {
            "session_id": self._auth.credentials.session_id if self._auth.credentials else "local",
            "scene_id": scene_id,
            "generation_mode": generation_mode,
            "container_format": str(validation.get("container_format") or "mp4"),
            "video_codec": str(validation.get("video_codec") or "h264"),
            "width": str(validation.get("width") or 0),
            "height": str(validation.get("height") or 0),
            "fps": str(validation.get("fps") or 0.0),
            "frame_count": str(validation.get("frame_count") or 0),
            "duration_seconds": str(validation.get("duration_seconds") or 0.0),
            "has_audio": "true" if validation.get("has_audio") else "false",
            "prompt_used": prompt_used[:2000],
        }
        if model_id:
            fields["model_id"] = model_id
        resp = self._client.post_multipart_file(
            f"/api/v1/agents/worker/tasks/{task_id}/upload-video",
            file_path=str(file_path),
            field_name="file",
            form_fields=fields,
            headers=self._auth.auth_headers(),
        )
        data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        return dict(data) if isinstance(data, dict) else {}

    def _upload_render_file(
        self,
        *,
        task_id: str,
        file_path: Path,
        render_job_id: str,
        upscaled: bool = False,
        font_fallback_used: bool = False,
    ) -> dict[str, Any]:
        fields = {
            "session_id": self._auth.credentials.session_id if self._auth.credentials else "local",
            "render_job_id": render_job_id,
            "upscaled": "true" if upscaled else "false",
            "font_fallback_used": "true" if font_fallback_used else "false",
        }
        resp = self._client.post_multipart_file(
            f"/api/v1/agents/worker/tasks/{task_id}/upload-render",
            file_path=str(file_path),
            field_name="file",
            form_fields=fields,
            headers=self._auth.auth_headers(),
        )
        data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        return dict(data) if isinstance(data, dict) else {}

    def _report_task(self, payload: dict[str, Any]) -> None:
        creds = self._auth.credentials
        if creds is None:
            return
        task_id = str(payload["task_id"])
        body = {
            "session_id": creds.session_id,
            **payload,
        }
        try:
            self._client.post_json(
                f"/api/v1/agents/worker/tasks/{task_id}/report",
                body,
                headers=self._auth.auth_headers(),
                retry=False,
            )
        except WorkerClientError:
            pass

    def start_background(self, on_task: Callable[[dict[str, Any]], None] | None = None) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._on_task = on_task
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="docustudio-agent-ops",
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
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
