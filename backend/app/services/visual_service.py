"""Phase 8 Visual Agent, Scene Planning, Image/Video Generation, Validation & Checkpoint Service."""

from __future__ import annotations

import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.visual_agent import (
    ASPECT_RATIO_LABELS,
    CAMERA_MOVEMENT_PRESETS,
    MOTION_DIRECTION_PRESETS,
    VISUAL_STYLE_PRESETS,
    ImageGenerationRequest,
    ImageGeneratorBackend,
    VideoGenerationRequest,
    VideoGeneratorBackend,
    VisualGenerationAgent,
    VisualGenerationMode,
    VisualValidationError,
    build_phase9_scene_manifest,
    build_scene_prompts,
    estimate_scene_duration_seconds,
    infer_visual_elements_from_narration,
    is_ffmpeg_available,
    is_ffprobe_available,
    plan_scenes_from_script,
    split_scene_narration,
    validate_image_file,
    validate_video_file,
)
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.models import (
    AgentWorkerTaskModel,
    AudioAssetModel,
    LoadedModelInstanceModel,
    ModelCacheEntryModel,
    ModelFallbackConfigModel,
    ProductionJobModel,
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
    SceneAssetModel,
    ScenePromptVersionModel,
    ScriptModel,
    ScriptSectionModel,
    VisualGenerationAttemptModel,
    VisualGenerationJobModel,
    VisualModelExecutionModel,
    VisualSceneModel,
)
from app.schemas.project import AssetType, JobStatus, ProjectLifecycleState, StageStatus
from app.schemas.runtime import RuntimeProvider
from app.schemas.visual import (
    ResolutionOptionResponse,
    SceneAssetResponse,
    SceneImageGenerateRequest,
    ScenePromptVersionResponse,
    SceneVideoGenerateRequest,
    VisualAssetsListResponse,
    VisualBatchGenerateRequest,
    VisualFallbackConfigUpdateRequest,
    VisualFallbackHistoryResponse,
    VisualGenerationAttemptResponse,
    VisualGenerationJobResponse,
    VisualManifestResponse,
    VisualModelCapabilitiesResponse,
    VisualModelExecutionResponse,
    VisualModelsDiscoveryResponse,
    VisualPlanApproveRequest,
    VisualRegeneratePromptRequest,
    VisualSceneAttemptsResponse,
    VisualSceneDetailResponse,
    VisualSceneMergeRequest,
    VisualScenePlanRequest,
    VisualSceneReorderRequest,
    VisualSceneResponse,
    VisualScenesListResponse,
    VisualSceneSplitRequest,
    VisualSceneUpdateRequest,
)
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from app.services.model_service import ModelManagementService
from app.services.runtime_service import RuntimeService
from storage.project_storage import ProjectStorageProvider

logger = get_logger("docustudio.visual_service")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class VisualService:
    """Coordinates scene planning, prompt editing, reference images, I2V/T2V clips, fallback & recovery."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        storage: ProjectStorageProvider | None = None,
        runtime_service: RuntimeService | None = None,
        image_backend: ImageGeneratorBackend | None = None,
        video_backend: VideoGeneratorBackend | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or resolve_project_storage(settings)
        self._runtime = runtime_service or RuntimeService(settings)
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._image_backend = image_backend
        self._video_backend = video_backend

    def _build_visual_agent(self) -> VisualGenerationAgent:
        return VisualGenerationAgent(
            image_backend=self._image_backend,
            video_backend=self._video_backend,
        )

    def _require_project(self, project_id: str) -> ProjectModel:
        project = self._db.get(ProjectModel, project_id)
        if project is None:
            raise AppException(
                message=f"Project '{project_id}' was not found.",
                code="PROJECT_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return project

    def _require_scene(self, project_id: str, scene_id: str) -> VisualSceneModel:
        scene = self._db.get(VisualSceneModel, scene_id)
        if scene is None or scene.project_id != project_id:
            raise AppException(
                message=f"Visual scene '{scene_id}' was not found for project '{project_id}'.",
                code="VISUAL_SCENE_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return scene

    def _require_visual_job(self, project_id: str, visual_job_id: str) -> VisualGenerationJobModel:
        job = self._db.get(VisualGenerationJobModel, visual_job_id)
        if job is None or job.project_id != project_id:
            raise AppException(
                message=f"Visual generation job '{visual_job_id}' was not found for project '{project_id}'.",
                code="VISUAL_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return job

    def _resolve_target_script(self, project_id: str, script_id: str | None) -> ScriptModel:
        if script_id:
            script = self._db.get(ScriptModel, script_id)
            if script is None or script.project_id != project_id:
                raise AppException(
                    message=f"Script '{script_id}' was not found for project '{project_id}'.",
                    code="SCRIPT_NOT_FOUND",
                    status_code=http_status.HTTP_404_NOT_FOUND,
                )
            return script

        approved = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project_id, ScriptModel.is_approved.is_(True))
            .order_by(ScriptModel.updated_at.desc())
            .limit(1)
        )
        if approved is not None:
            return approved

        latest = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project_id)
            .order_by(ScriptModel.updated_at.desc())
            .limit(1)
        )
        if latest is None:
            raise AppException(
                message="No script exists for this project. Generate and approve a script in Phase 7 Script Studio first.",
                code="SCRIPT_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return latest

    def _resolve_execution_target(self) -> tuple[str, str]:
        rt = self._runtime.get_runtime_status()
        if rt.connected and rt.active_session_id:
            return "worker", rt.active_session_id
        if rt.provider == RuntimeProvider.LOCAL:
            return "local", "local"
        raise AppException(
            message="GPU runtime is disconnected. Connect a Colab, Kaggle, or Local GPU runtime before running visual generation.",
            code="RUNTIME_NOT_CONNECTED",
            status_code=http_status.HTTP_409_CONFLICT,
        )

    def _session_cache_and_loaded(self, session_id: str) -> tuple[set[str], set[str]]:
        cached = {
            row.model_id
            for row in self._db.scalars(
                select(ModelCacheEntryModel).where(
                    ModelCacheEntryModel.runtime_session_id == session_id,
                    ModelCacheEntryModel.is_complete.is_(True),
                )
            ).all()
        }
        loaded = {
            row.model_id
            for row in self._db.scalars(
                select(LoadedModelInstanceModel).where(
                    LoadedModelInstanceModel.runtime_session_id == session_id,
                    LoadedModelInstanceModel.load_status == "loaded",
                )
            ).all()
        }
        return cached, loaded

    def _get_stage(self, project_id: str, stage_name: str) -> ProjectStageModel | None:
        return self._db.scalar(
            select(ProjectStageModel).where(
                ProjectStageModel.project_id == project_id,
                ProjectStageModel.stage_name == stage_name,
            )
        )

    def _recalculate_project_progress(self, project: ProjectModel) -> None:
        stages = list(
            self._db.scalars(
                select(ProjectStageModel).where(ProjectStageModel.project_id == project.project_id)
            ).all()
        )
        if stages:
            project.progress = round(sum(int(st.progress) for st in stages) / len(stages))

    # ------------------------------------------------------------------
    # Serialization Helpers
    # ------------------------------------------------------------------

    def serialize_scene_asset(self, row: SceneAssetModel) -> SceneAssetResponse:
        return SceneAssetResponse(
            scene_asset_id=row.scene_asset_id,
            asset_id=row.asset_id,
            project_id=row.project_id,
            scene_id=row.scene_id,
            attempt_id=row.attempt_id,
            asset_role=row.asset_role,
            is_user_upload=bool(row.is_user_upload),
            is_preferred=bool(row.is_preferred),
            model_id=row.model_id,
            generation_mode=row.generation_mode,
            prompt_used=row.prompt_used,
            seed_used=row.seed_used,
            container_format=row.container_format,
            video_codec=row.video_codec,
            width=int(row.width),
            height=int(row.height),
            fps=float(row.fps) if row.fps is not None else None,
            frame_count=int(row.frame_count) if row.frame_count is not None else None,
            duration_seconds=float(row.duration_seconds) if row.duration_seconds is not None else None,
            has_audio=bool(row.has_audio),
            file_size_bytes=int(row.file_size_bytes),
            checksum=row.checksum,
            validated=bool(row.validated),
            validation_diagnostics=dict(row.validation_diagnostics or {}),
            download_url=f"/api/v1/projects/{row.project_id}/assets/{row.asset_id}/download",
            created_at=row.created_at,
        )

    def serialize_scene(self, row: VisualSceneModel, asset_map: dict[str, SceneAssetModel] | None = None) -> VisualSceneResponse:
        if asset_map is None:
            ids = [i for i in (row.active_reference_asset_id, row.active_video_asset_id) if i]
            asset_map = {}
            if ids:
                for a in self._db.scalars(
                    select(SceneAssetModel).where(SceneAssetModel.scene_asset_id.in_(ids))
                ).all():
                    asset_map[a.scene_asset_id] = a

        ref_dto = (
            self.serialize_scene_asset(asset_map[row.active_reference_asset_id])
            if row.active_reference_asset_id and row.active_reference_asset_id in asset_map
            else None
        )
        vid_dto = (
            self.serialize_scene_asset(asset_map[row.active_video_asset_id])
            if row.active_video_asset_id and row.active_video_asset_id in asset_map
            else None
        )
        return VisualSceneResponse(
            scene_id=row.scene_id,
            project_id=row.project_id,
            script_id=row.script_id,
            source_section_id=row.source_section_id,
            source_section_title=row.source_section_title,
            scene_number=int(row.scene_number),
            scene_title=row.scene_title,
            narration_text=row.narration_text,
            estimated_duration_seconds=float(row.estimated_duration_seconds),
            target_clip_duration_seconds=float(row.target_clip_duration_seconds),
            visual_description=row.visual_description,
            image_prompt=row.image_prompt,
            video_prompt=row.video_prompt,
            negative_prompt=row.negative_prompt,
            camera_movement=row.camera_movement,
            subject_movement=row.subject_movement,
            environment_description=row.environment_description,
            lighting=row.lighting,
            atmosphere=row.atmosphere,
            time_of_day=row.time_of_day,
            composition=row.composition,
            visual_style=row.visual_style,
            aspect_ratio=row.aspect_ratio,
            target_resolution=row.target_resolution,
            generation_mode=row.generation_mode,
            selected_model_id=row.selected_model_id,
            generation_status=row.generation_status,
            plan_approved=bool(row.plan_approved),
            active_reference_asset_id=row.active_reference_asset_id,
            active_reference_asset=ref_dto,
            active_video_asset_id=row.active_video_asset_id,
            active_video_asset=vid_dto,
            current_prompt_version=int(row.current_prompt_version),
            last_error=row.last_error,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def serialize_attempt(
        self,
        row: VisualGenerationAttemptModel,
        asset_map: dict[str, SceneAssetModel] | None = None,
    ) -> VisualGenerationAttemptResponse:
        exec_rows = list(
            self._db.scalars(
                select(VisualModelExecutionModel)
                .where(VisualModelExecutionModel.attempt_id == row.attempt_id)
                .order_by(VisualModelExecutionModel.created_at.asc())
            ).all()
        )
        out_asset: SceneAssetResponse | None = None
        if row.output_scene_asset_id:
            sa = (
                asset_map.get(row.output_scene_asset_id)
                if asset_map is not None
                else self._db.get(SceneAssetModel, row.output_scene_asset_id)
            )
            if sa is not None:
                out_asset = self.serialize_scene_asset(sa)

        return VisualGenerationAttemptResponse(
            attempt_id=row.attempt_id,
            visual_job_id=row.visual_job_id,
            scene_id=row.scene_id,
            project_id=row.project_id,
            worker_task_id=row.worker_task_id,
            stage=row.stage,
            generation_mode=row.generation_mode,
            requested_model_id=row.requested_model_id,
            actual_model_id=row.actual_model_id,
            used_fallback=bool(row.used_fallback),
            fallback_reason=row.fallback_reason,
            fallback_history=list(row.fallback_history or []),
            parameters=dict(row.parameters or {}),
            status=row.status,
            progress_percent=float(row.progress_percent),
            output_scene_asset_id=row.output_scene_asset_id,
            output_asset=out_asset,
            error_code=row.error_code,
            error_message=row.error_message,
            executions=[
                VisualModelExecutionResponse(
                    execution_id=e.execution_id,
                    attempt_id=e.attempt_id,
                    scene_id=e.scene_id,
                    model_id=e.model_id,
                    generation_mode=e.generation_mode,
                    runtime_session_id=e.runtime_session_id,
                    precision=e.precision,
                    strategy=e.strategy,
                    gpu_indices=list(e.gpu_indices or []),
                    vram_reserved_mb=int(e.vram_reserved_mb),
                    load_time_seconds=e.load_time_seconds,
                    inference_time_seconds=e.inference_time_seconds,
                    status=e.status,
                    used_as_fallback=bool(e.used_as_fallback),
                    error_message=e.error_message,
                    created_at=e.created_at,
                    completed_at=e.completed_at,
                )
                for e in exec_rows
            ],
            created_at=row.created_at,
            updated_at=row.updated_at,
            completed_at=row.completed_at,
        )

    def serialize_visual_job(self, job: VisualGenerationJobModel) -> VisualGenerationJobResponse:
        att_rows = list(
            self._db.scalars(
                select(VisualGenerationAttemptModel)
                .where(VisualGenerationAttemptModel.visual_job_id == job.visual_job_id)
                .order_by(VisualGenerationAttemptModel.created_at.asc())
            ).all()
        )
        asset_ids = [a.output_scene_asset_id for a in att_rows if a.output_scene_asset_id]
        asset_map: dict[str, SceneAssetModel] = {}
        if asset_ids:
            for sa in self._db.scalars(
                select(SceneAssetModel).where(SceneAssetModel.scene_asset_id.in_(asset_ids))
            ).all():
                asset_map[sa.scene_asset_id] = sa

        return VisualGenerationJobResponse(
            visual_job_id=job.visual_job_id,
            project_id=job.project_id,
            script_id=job.script_id,
            production_job_id=job.production_job_id,
            runtime_session_id=job.runtime_session_id,
            job_scope=job.job_scope,
            generation_mode=job.generation_mode,
            execution_mode=job.execution_mode,
            model_id=job.model_id,
            fallback_model_ids=list(job.fallback_model_ids or []),
            allow_fallback=bool(job.allow_fallback),
            allow_mode_fallback=bool(job.allow_mode_fallback),
            generation_settings=dict(job.generation_settings or {}),
            status=job.status,
            progress=float(job.progress),
            total_scenes=int(job.total_scenes),
            completed_scenes=int(job.completed_scenes),
            failed_scenes=int(job.failed_scenes),
            cancel_requested=bool(job.cancel_requested),
            error_message=job.error_message,
            attempts=[self.serialize_attempt(a, asset_map) for a in att_rows],
            created_at=job.created_at,
            updated_at=job.updated_at,
            completed_at=job.completed_at,
        )

    # ------------------------------------------------------------------
    # Model Discovery & Capabilities
    # ------------------------------------------------------------------

    def discover_models(self, *, mode_filter: str | None = None) -> VisualModelsDiscoveryResponse:
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt, session_id, is_remote = model_svc._active_runtime_context()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        cached_ids, loaded_ids = self._session_cache_and_loaded(session_id)
        if not is_remote and rt.provider == RuntimeProvider.LOCAL:
            for entry in model_svc._cache_mgr.list_entries(verify_integrity=False):
                if entry.is_complete:
                    cached_ids.add(entry.model_id)

        agent = self._build_visual_agent()
        caps_list = agent.discover_models(
            registry=model_svc._registry,
            cache_manager=model_svc._cache_mgr,
            lifecycle_manager=model_svc._lifecycle,
            hardware=hw,
            compatibility=model_svc._compat,
            mode_filter=mode_filter,
            cached_model_ids=cached_ids,
            loaded_model_ids=loaded_ids,
        )

        dtos = [
            VisualModelCapabilitiesResponse(
                model_id=c.model_id,
                display_name=c.display_name,
                huggingface_repo=c.huggingface_repo,
                category=c.category,
                supported_modes=list(c.supported_modes),
                required_dependencies=list(c.required_dependencies),
                min_vram_gb=c.min_vram_gb,
                recommended_vram_gb=c.recommended_vram_gb,
                min_system_ram_gb=c.min_system_ram_gb,
                disk_size_gb=c.disk_size_gb,
                supported_resolutions=[
                    ResolutionOptionResponse(**r.to_dict()) for r in c.supported_resolutions
                ],
                supported_aspect_ratios=list(c.supported_aspect_ratios),
                supported_fps=list(c.supported_fps),
                min_duration_seconds=c.min_duration_seconds,
                max_duration_seconds=c.max_duration_seconds,
                supported_precisions=list(c.supported_precisions),
                supports_quantization=c.supports_quantization,
                supports_cpu_offload=c.supports_cpu_offload,
                supports_multi_gpu=c.supports_multi_gpu,
                supported_input_formats=list(c.supported_input_formats),
                supported_output_formats=list(c.supported_output_formats),
                supports_seed=c.supports_seed,
                supports_negative_prompt=c.supports_negative_prompt,
                supports_steps=c.supports_steps,
                default_steps=c.default_steps,
                min_steps=c.min_steps,
                max_steps=c.max_steps,
                supports_guidance_scale=c.supports_guidance_scale,
                default_guidance_scale=c.default_guidance_scale,
                supports_motion_intensity=c.supports_motion_intensity,
                supports_camera_controls=list(c.supports_camera_controls),
                camera_control_via_prompt_only=c.camera_control_via_prompt_only,
                requires_gpu=c.requires_gpu,
                requires_hf_token=c.requires_hf_token,
                specs_verified=c.specs_verified,
                verification_note=c.verification_note,
                cached=c.cached,
                loaded=c.loaded,
                compatible=c.compatible,
                compatibility_status=c.compatibility_status,
                compatibility_reason=c.compatibility_reason,
                optimization_options=list(c.optimization_options),
                missing_dependencies=list(c.missing_dependencies),
            )
            for c in caps_list
        ]
        return VisualModelsDiscoveryResponse(
            models=dtos,
            runtime_connected=bool(rt.connected or rt.provider == RuntimeProvider.LOCAL),
            provider=rt.provider.value,
            ffmpeg_available=is_ffmpeg_available(),
            ffprobe_available=is_ffprobe_available(),
            style_presets=list(VISUAL_STYLE_PRESETS),
            camera_movement_presets=list(CAMERA_MOVEMENT_PRESETS),
            motion_direction_presets=list(MOTION_DIRECTION_PRESETS),
            aspect_ratios=list(ASPECT_RATIO_LABELS),
        )

    def get_model_capabilities(self, model_id: str) -> VisualModelCapabilitiesResponse:
        discovery = self.discover_models()
        target = next((m for m in discovery.models if m.model_id == model_id), None)
        if target is None:
            raise AppException(
                message=f"Visual model '{model_id}' is not registered.",
                code="VISUAL_MODEL_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return target

    # ------------------------------------------------------------------
    # Scene Planning & Editing
    # ------------------------------------------------------------------

    def _record_prompt_version(self, scene: VisualSceneModel, change_note: str) -> None:
        ver = ScenePromptVersionModel(
            prompt_version_id=f"spv_{uuid.uuid4().hex[:12]}",
            scene_id=scene.scene_id,
            project_id=scene.project_id,
            version_number=int(scene.current_prompt_version),
            visual_description=scene.visual_description,
            image_prompt=scene.image_prompt,
            video_prompt=scene.video_prompt,
            negative_prompt=scene.negative_prompt,
            camera_movement=scene.camera_movement,
            subject_movement=scene.subject_movement,
            visual_style=scene.visual_style,
            change_note=change_note[:255],
            created_at=_utcnow(),
        )
        self._db.add(ver)

    def _renumber_scenes(self, project_id: str) -> None:
        scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc(), VisualSceneModel.created_at.asc())
            ).all()
        )
        for idx, s in enumerate(scenes, start=1):
            s.scene_number = idx

    def plan_scenes(
        self,
        project_id: str,
        payload: VisualScenePlanRequest,
    ) -> VisualScenesListResponse:
        project = self._require_project(project_id)
        script = self._resolve_target_script(project_id, payload.script_id)
        if not script.is_approved and not payload.allow_unapproved:
            raise AppException(
                message="Approve your documentary script in Script Studio first before planning visual scenes (or confirm unapproved override).",
                code="SCRIPT_NOT_APPROVED",
                status_code=http_status.HTTP_409_CONFLICT,
            )

        sections = list(
            self._db.scalars(
                select(ScriptSectionModel)
                .where(ScriptSectionModel.script_id == script.script_id)
                .order_by(ScriptSectionModel.section_order.asc())
            ).all()
        )
        script_payload = {
            "script_id": script.script_id,
            "title": script.title,
            "topic": script.topic,
            "introduction": script.introduction,
            "conclusion": script.conclusion,
            "is_approved": bool(script.is_approved),
            "sections": [
                {
                    "section_id": s.section_id,
                    "section_order": s.section_order,
                    "section_type": s.section_type,
                    "section_title": s.section_title,
                    "narration_text": s.narration_text,
                }
                for s in sections
            ],
        }

        supported_controls = None
        if payload.model_id:
            try:
                caps = self.get_model_capabilities(payload.model_id)
                supported_controls = caps.supports_camera_controls
            except AppException:
                supported_controls = None

        try:
            planned = plan_scenes_from_script(
                script_payload=script_payload,
                aspect_ratio=payload.aspect_ratio or project.aspect_ratio or "16:9",
                target_resolution=payload.target_resolution or "480p",
                visual_style=payload.visual_style or project.video_style or "Cinematic",
                motion_style=payload.motion_style or project.motion_style or "cinematic",
                generation_mode=payload.generation_mode.value,
                selected_model_id=payload.model_id,
                target_scene_duration_seconds=payload.target_scene_duration_seconds,
                allow_unapproved=payload.allow_unapproved,
                supported_camera_controls=supported_controls,
            )
        except VisualValidationError as exc:
            raise AppException(
                message=str(exc),
                code=exc.code,
                status_code=http_status.HTTP_400_BAD_REQUEST,
            ) from exc

        now = _utcnow()
        existing = list(
            self._db.scalars(
                select(VisualSceneModel).where(VisualSceneModel.project_id == project_id)
            ).all()
        )
        if existing and payload.replace_existing:
            for old in existing:
                self._db.delete(old)
            self._db.flush()

        start_num = 1 if (not existing or payload.replace_existing) else len(existing) + 1
        for idx, item in enumerate(planned):
            scene = VisualSceneModel(
                scene_id=f"scn_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                script_id=script.script_id,
                source_section_id=item.source_section_id,
                source_section_title=item.source_section_title,
                scene_number=start_num + idx,
                scene_title=item.scene_title,
                narration_text=item.narration_text,
                estimated_duration_seconds=item.estimated_duration_seconds,
                target_clip_duration_seconds=min(5.0, max(2.0, min(item.estimated_duration_seconds, 4.0))),
                visual_description=item.visual_description,
                image_prompt=item.image_prompt,
                video_prompt=item.video_prompt,
                negative_prompt=item.negative_prompt,
                camera_movement=item.camera_movement,
                subject_movement=item.subject_movement,
                environment_description=item.environment_description,
                lighting=item.lighting,
                atmosphere=item.atmosphere,
                time_of_day=item.time_of_day,
                composition=item.composition,
                visual_style=item.visual_style,
                aspect_ratio=item.aspect_ratio,
                target_resolution=item.target_resolution,
                generation_mode=item.generation_mode,
                selected_model_id=item.selected_model_id,
                generation_status="prompt_ready",
                plan_approved=False,
                current_prompt_version=1,
                created_at=now,
                updated_at=now,
            )
            self._db.add(scene)
            self._db.flush()
            self._record_prompt_version(scene, "Planned from script")

        plan_stage = self._get_stage(project_id, "Scene planning")
        if plan_stage is not None:
            plan_stage.stage_status = StageStatus.RUNNING.value
            plan_stage.progress = 50
            if plan_stage.started_at is None:
                plan_stage.started_at = now
        project.current_stage = "Scene planning"
        project.project_status = ProjectLifecycleState.IN_PROGRESS.value
        project.updated_at = now
        self._recalculate_project_progress(project)

        self._db.commit()
        return self.list_scenes(project_id)

    def list_scenes(self, project_id: str) -> VisualScenesListResponse:
        self._require_project(project_id)
        scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        all_assets = list(
            self._db.scalars(
                select(SceneAssetModel).where(SceneAssetModel.project_id == project_id)
            ).all()
        )
        asset_map = {a.scene_asset_id: a for a in all_assets}

        latest_script = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project_id)
            .order_by(ScriptModel.is_approved.desc(), ScriptModel.updated_at.desc())
            .limit(1)
        )

        dtos = [self.serialize_scene(s, asset_map) for s in scenes]
        completed = sum(1 for s in scenes if s.generation_status == "completed")
        failed = sum(1 for s in scenes if s.generation_status in {"failed", "interrupted"})
        pending = len(scenes) - completed - failed
        return VisualScenesListResponse(
            project_id=project_id,
            script_id=scenes[0].script_id if scenes else (latest_script.script_id if latest_script else None),
            script_approved=bool(latest_script.is_approved) if latest_script else False,
            plan_approved=bool(scenes) and all(s.plan_approved for s in scenes),
            total_scenes=len(scenes),
            completed_scenes=completed,
            pending_scenes=max(0, pending),
            failed_scenes=failed,
            scenes=dtos,
        )

    def get_scene_detail(self, project_id: str, scene_id: str) -> VisualSceneDetailResponse:
        self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)
        versions = list(
            self._db.scalars(
                select(ScenePromptVersionModel)
                .where(ScenePromptVersionModel.scene_id == scene_id)
                .order_by(ScenePromptVersionModel.version_number.desc())
            ).all()
        )
        assets = list(
            self._db.scalars(
                select(SceneAssetModel)
                .where(SceneAssetModel.scene_id == scene_id)
                .order_by(SceneAssetModel.created_at.desc())
            ).all()
        )
        asset_map = {a.scene_asset_id: a for a in assets}
        ref_images = [
            self.serialize_scene_asset(a) for a in assets if a.asset_role == "reference_image"
        ]
        video_clips = [
            self.serialize_scene_asset(a) for a in assets if a.asset_role == "video_clip"
        ]
        return VisualSceneDetailResponse(
            scene=self.serialize_scene(scene, asset_map),
            prompt_versions=[
                ScenePromptVersionResponse(
                    prompt_version_id=v.prompt_version_id,
                    scene_id=v.scene_id,
                    version_number=int(v.version_number),
                    visual_description=v.visual_description,
                    image_prompt=v.image_prompt,
                    video_prompt=v.video_prompt,
                    negative_prompt=v.negative_prompt,
                    camera_movement=v.camera_movement,
                    subject_movement=v.subject_movement,
                    visual_style=v.visual_style,
                    change_note=v.change_note,
                    created_at=v.created_at,
                )
                for v in versions
            ],
            reference_images=ref_images,
            video_clips=video_clips,
        )

    def update_scene(
        self,
        project_id: str,
        scene_id: str,
        payload: VisualSceneUpdateRequest,
    ) -> VisualSceneResponse:
        self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)
        now = _utcnow()

        prompt_changed = False
        if payload.scene_title is not None:
            scene.scene_title = payload.scene_title.strip()
        if payload.narration_text is not None:
            scene.narration_text = payload.narration_text.strip()
            if payload.estimated_duration_seconds is None:
                scene.estimated_duration_seconds = estimate_scene_duration_seconds(scene.narration_text)
        if payload.estimated_duration_seconds is not None:
            scene.estimated_duration_seconds = float(payload.estimated_duration_seconds)
        if payload.target_clip_duration_seconds is not None:
            scene.target_clip_duration_seconds = float(payload.target_clip_duration_seconds)
        if payload.visual_description is not None and payload.visual_description != scene.visual_description:
            scene.visual_description = payload.visual_description.strip()
            prompt_changed = True
        if payload.image_prompt is not None and payload.image_prompt != scene.image_prompt:
            scene.image_prompt = payload.image_prompt.strip()
            prompt_changed = True
        if payload.video_prompt is not None and payload.video_prompt != scene.video_prompt:
            scene.video_prompt = payload.video_prompt.strip()
            prompt_changed = True
        if payload.negative_prompt is not None and payload.negative_prompt != scene.negative_prompt:
            scene.negative_prompt = payload.negative_prompt.strip()
            prompt_changed = True
        if payload.camera_movement is not None:
            scene.camera_movement = payload.camera_movement.strip()
            prompt_changed = True
        if payload.subject_movement is not None:
            scene.subject_movement = payload.subject_movement.strip()
            prompt_changed = True
        if payload.environment_description is not None:
            scene.environment_description = payload.environment_description.strip()
        if payload.lighting is not None:
            scene.lighting = payload.lighting.strip()
        if payload.atmosphere is not None:
            scene.atmosphere = payload.atmosphere.strip()
        if payload.time_of_day is not None:
            scene.time_of_day = payload.time_of_day.strip()
        if payload.composition is not None:
            scene.composition = payload.composition.strip()
        if payload.visual_style is not None:
            scene.visual_style = payload.visual_style.strip()
            prompt_changed = True
        if payload.aspect_ratio is not None:
            scene.aspect_ratio = payload.aspect_ratio.strip()
        if payload.target_resolution is not None:
            scene.target_resolution = payload.target_resolution.strip()
        if payload.generation_mode is not None:
            scene.generation_mode = payload.generation_mode.value
        if payload.selected_model_id is not None:
            scene.selected_model_id = payload.selected_model_id.strip() or None

        if prompt_changed:
            scene.current_prompt_version = int(scene.current_prompt_version) + 1
            self._record_prompt_version(scene, payload.change_note)

        scene.updated_at = now
        self._db.commit()
        return self.serialize_scene(scene)

    def split_scene(
        self,
        project_id: str,
        scene_id: str,
        payload: VisualSceneSplitRequest,
    ) -> VisualScenesListResponse:
        self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)
        left_text, right_text = split_scene_narration(scene.narration_text, split_index=payload.split_index)

        all_scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        orig_num = int(scene.scene_number)
        for s in all_scenes:
            if s.scene_number > orig_num:
                s.scene_number += 1

        now = _utcnow()
        scene.narration_text = left_text
        scene.estimated_duration_seconds = estimate_scene_duration_seconds(left_text)
        left_el = infer_visual_elements_from_narration(
            section_title=scene.source_section_title,
            narration_text=left_text,
            visual_style=scene.visual_style,
        )
        left_prompts = build_scene_prompts(left_el)
        scene.visual_description = left_prompts["visual_description"]
        scene.image_prompt = left_prompts["image_prompt"]
        scene.video_prompt = left_prompts["video_prompt"]
        scene.current_prompt_version += 1
        scene.updated_at = now
        self._record_prompt_version(scene, f"{payload.change_note} (part A)")

        right_el = infer_visual_elements_from_narration(
            section_title=scene.source_section_title,
            narration_text=right_text,
            visual_style=scene.visual_style,
        )
        right_prompts = build_scene_prompts(right_el)
        new_scene = VisualSceneModel(
            scene_id=f"scn_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            script_id=scene.script_id,
            source_section_id=scene.source_section_id,
            source_section_title=scene.source_section_title,
            scene_number=orig_num + 1,
            scene_title=f"{scene.scene_title} (Part 2)",
            narration_text=right_text,
            estimated_duration_seconds=estimate_scene_duration_seconds(right_text),
            target_clip_duration_seconds=scene.target_clip_duration_seconds,
            visual_description=right_prompts["visual_description"],
            image_prompt=right_prompts["image_prompt"],
            video_prompt=right_prompts["video_prompt"],
            negative_prompt=scene.negative_prompt,
            camera_movement=right_el.camera_movement,
            subject_movement=right_el.subject_movement,
            environment_description=right_el.environment,
            lighting=right_el.lighting,
            atmosphere=right_el.atmosphere,
            time_of_day=right_el.time_of_day,
            composition=right_el.composition,
            visual_style=scene.visual_style,
            aspect_ratio=scene.aspect_ratio,
            target_resolution=scene.target_resolution,
            generation_mode=scene.generation_mode,
            selected_model_id=scene.selected_model_id,
            generation_status="prompt_ready",
            plan_approved=False,
            current_prompt_version=1,
            created_at=now,
            updated_at=now,
        )
        self._db.add(new_scene)
        self._db.flush()
        self._record_prompt_version(new_scene, f"{payload.change_note} (part B)")
        self._renumber_scenes(project_id)
        self._db.commit()
        return self.list_scenes(project_id)

    def merge_scenes(
        self,
        project_id: str,
        scene_id: str,
        payload: VisualSceneMergeRequest,
    ) -> VisualScenesListResponse:
        self._require_project(project_id)
        first = self._require_scene(project_id, scene_id)
        second = self._require_scene(project_id, payload.target_scene_id)
        if first.scene_id == second.scene_id:
            raise AppException(
                message="Cannot merge a scene with itself.",
                code="INVALID_SCENE_MERGE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        if second.scene_number < first.scene_number:
            first, second = second, first

        merged_narration = f"{first.narration_text.strip()} {second.narration_text.strip()}".strip()
        first.narration_text = merged_narration
        first.estimated_duration_seconds = estimate_scene_duration_seconds(merged_narration)
        el = infer_visual_elements_from_narration(
            section_title=first.source_section_title,
            narration_text=merged_narration,
            visual_style=first.visual_style,
        )
        prompts = build_scene_prompts(el)
        first.visual_description = prompts["visual_description"]
        first.image_prompt = prompts["image_prompt"]
        first.video_prompt = prompts["video_prompt"]
        first.current_prompt_version += 1
        first.updated_at = _utcnow()
        self._record_prompt_version(first, payload.change_note)

        self._db.delete(second)
        self._db.flush()
        self._renumber_scenes(project_id)
        self._db.commit()
        return self.list_scenes(project_id)

    def reorder_scenes(
        self,
        project_id: str,
        payload: VisualSceneReorderRequest,
    ) -> VisualScenesListResponse:
        self._require_project(project_id)
        scenes = list(
            self._db.scalars(
                select(VisualSceneModel).where(VisualSceneModel.project_id == project_id)
            ).all()
        )
        by_id = {s.scene_id: s for s in scenes}
        if set(payload.ordered_scene_ids) != set(by_id.keys()):
            raise AppException(
                message="ordered_scene_ids must match the exact set of project scenes.",
                code="INVALID_SCENE_ORDER",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        now = _utcnow()
        for idx, sid in enumerate(payload.ordered_scene_ids, start=1):
            by_id[sid].scene_number = idx
            by_id[sid].updated_at = now
        self._db.commit()
        return self.list_scenes(project_id)

    def regenerate_scene_prompt(
        self,
        project_id: str,
        scene_id: str,
        payload: VisualRegeneratePromptRequest,
    ) -> VisualSceneResponse:
        self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)
        script = self._db.get(ScriptModel, scene.script_id)

        supported_controls = None
        target_model = payload.model_id or scene.selected_model_id
        if target_model:
            try:
                supported_controls = self.get_model_capabilities(target_model).supports_camera_controls
            except AppException:
                supported_controls = None

        elements = infer_visual_elements_from_narration(
            section_title=scene.source_section_title,
            narration_text=scene.narration_text,
            visual_style=scene.visual_style,
            topic_context=script.topic if script else "",
        )
        prompts = build_scene_prompts(
            elements,
            supported_camera_controls=supported_controls,
            custom_guidance=payload.instructions,
        )
        scene.visual_description = prompts["visual_description"]
        scene.image_prompt = prompts["image_prompt"]
        scene.video_prompt = prompts["video_prompt"]
        scene.negative_prompt = prompts["negative_prompt"]
        scene.camera_movement = elements.camera_movement
        scene.subject_movement = elements.subject_movement
        scene.environment_description = elements.environment
        scene.lighting = elements.lighting
        scene.atmosphere = elements.atmosphere
        scene.time_of_day = elements.time_of_day
        scene.composition = elements.composition
        scene.current_prompt_version += 1
        scene.updated_at = _utcnow()
        self._record_prompt_version(scene, payload.change_note)
        self._db.commit()
        return self.serialize_scene(scene)

    def approve_scene_plan(
        self,
        project_id: str,
        payload: VisualPlanApproveRequest,
    ) -> VisualScenesListResponse:
        project = self._require_project(project_id)
        scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        if not scenes:
            raise AppException(
                message="Plan scenes before approving the visual scene plan.",
                code="NO_VISUAL_SCENES",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        now = _utcnow()
        for scene in scenes:
            scene.plan_approved = True
            scene.updated_at = now

        plan_stage = self._get_stage(project_id, "Scene planning")
        if plan_stage is not None:
            plan_stage.stage_status = StageStatus.COMPLETED.value
            plan_stage.progress = 100
            if plan_stage.started_at is None:
                plan_stage.started_at = now
            plan_stage.completed_at = now

        self._recalculate_project_progress(project)
        project.updated_at = now
        self._db.flush()
        self._checkpoints.create_checkpoint(
            project,
            checkpoint_name=f"Scene Plan Approved · {len(scenes)} Scenes",
            stage_name="Scene planning",
            progress_override=project.progress,
            runtime_session={"scene_count": len(scenes)},
            automatic=True,
        )
        self._db.commit()
        return self.list_scenes(project_id)

    # ------------------------------------------------------------------
    # Reference Image Generation & User Upload
    # ------------------------------------------------------------------

    def store_validated_image_bytes(
        self,
        *,
        project_id: str,
        scene: VisualSceneModel,
        filename: str,
        content: bytes,
        is_user_upload: bool,
        model_id: str | None = None,
        prompt_used: str = "",
        attempt_id: str | None = None,
        seed_used: int | None = None,
        mark_preferred: bool = True,
    ) -> SceneAssetModel:
        if not content:
            raise AppException(
                message="Image file must not be empty.",
                code="EMPTY_ASSET_FILE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        clean_name = Path(filename).name
        with tempfile.TemporaryDirectory(prefix="docustudio_imgval_") as tmpdir:
            tmp_path = Path(tmpdir) / clean_name
            tmp_path.write_bytes(content)
            try:
                report = validate_image_file(tmp_path)
            except Exception as exc:
                raise AppException(
                    message=str(exc),
                    code="IMAGE_VALIDATION_FAILED",
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                ) from exc

        mime_map = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}
        stored = self._storage.save_asset(
            project_id=project_id,
            asset_type=AssetType.IMAGE.value,
            original_filename=clean_name,
            content=content,
            mime_type=mime_map.get(report.image_format, "image/png"),
        )
        visual_stage = self._get_stage(project_id, "Visual generation")
        now = _utcnow()
        proj_asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            stage_id=visual_stage.stage_id if visual_stage else None,
            filename=stored.filename,
            asset_type=AssetType.IMAGE.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type=stored.mime_type,
            checksum=stored.checksum,
            created_at=now,
        )
        self._db.add(proj_asset)
        self._db.flush()

        if mark_preferred:
            existing_imgs = list(
                self._db.scalars(
                    select(SceneAssetModel).where(
                        SceneAssetModel.scene_id == scene.scene_id,
                        SceneAssetModel.asset_role == "reference_image",
                        SceneAssetModel.is_preferred.is_(True),
                    )
                ).all()
            )
            for old in existing_imgs:
                old.is_preferred = False

        sa = SceneAssetModel(
            scene_asset_id=f"sas_{uuid.uuid4().hex[:12]}",
            asset_id=proj_asset.asset_id,
            project_id=project_id,
            scene_id=scene.scene_id,
            attempt_id=attempt_id,
            asset_role="reference_image",
            is_user_upload=is_user_upload,
            is_preferred=mark_preferred,
            model_id=model_id,
            generation_mode=VisualGenerationMode.REFERENCE_IMAGE_ONLY.value if not is_user_upload else "user_upload",
            prompt_used=prompt_used,
            seed_used=seed_used,
            container_format=report.image_format,
            video_codec=None,
            width=int(report.width),
            height=int(report.height),
            fps=None,
            frame_count=None,
            duration_seconds=None,
            has_audio=False,
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            validated=True,
            validation_diagnostics=report.to_dict(),
            created_at=now,
        )
        self._db.add(sa)
        self._db.flush()
        if mark_preferred:
            scene.active_reference_asset_id = sa.scene_asset_id
            if scene.generation_status in {"prompt_ready", "failed", "interrupted"}:
                scene.generation_status = "image_ready"
            scene.last_error = None
            scene.updated_at = now
        return sa

    def upload_scene_reference_image(
        self,
        project_id: str,
        scene_id: str,
        *,
        filename: str,
        content: bytes,
    ) -> SceneAssetResponse:
        self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)
        sa = self.store_validated_image_bytes(
            project_id=project_id,
            scene=scene,
            filename=filename,
            content=content,
            is_user_upload=True,
            model_id=None,
            prompt_used="",
            mark_preferred=True,
        )
        self._db.commit()
        return self.serialize_scene_asset(sa)

    def list_scene_images(self, project_id: str, scene_id: str) -> list[SceneAssetResponse]:
        self._require_project(project_id)
        self._require_scene(project_id, scene_id)
        rows = list(
            self._db.scalars(
                select(SceneAssetModel)
                .where(
                    SceneAssetModel.project_id == project_id,
                    SceneAssetModel.scene_id == scene_id,
                    SceneAssetModel.asset_role == "reference_image",
                )
                .order_by(SceneAssetModel.created_at.desc())
            ).all()
        )
        return [self.serialize_scene_asset(r) for r in rows]

    def generate_scene_image(
        self,
        project_id: str,
        scene_id: str,
        payload: SceneImageGenerateRequest,
    ) -> VisualGenerationJobResponse:
        project = self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)

        if payload.model_id:
            caps = self.get_model_capabilities(payload.model_id)
            if not caps.supports_mode(VisualGenerationMode.REFERENCE_IMAGE_ONLY.value):
                raise AppException(
                    message=f"Model '{caps.display_name}' does not support reference image generation.",
                    code="UNSUPPORTED_GENERATION_MODE",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )

        target, session_id = self._resolve_execution_target()
        prompt_text = (payload.prompt or scene.image_prompt or "").strip()
        if not prompt_text:
            raise AppException(
                message="Scene image_prompt must not be empty.",
                code="VISUAL_VALIDATION_ERROR",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        now = _utcnow()
        pjob = ProductionJobModel(
            job_id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            job_type="visual_image_generation",
            status=JobStatus.RUNNING.value,
            progress=0,
            current_stage="Visual generation",
            runtime_session_id=session_id,
            started_at=now,
        )
        self._db.add(pjob)

        vjob = VisualGenerationJobModel(
            visual_job_id=f"vis_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            script_id=scene.script_id,
            production_job_id=pjob.job_id,
            runtime_session_id=session_id,
            job_scope="image",
            generation_mode=VisualGenerationMode.REFERENCE_IMAGE_ONLY.value,
            execution_mode="sequential",
            model_id=payload.model_id,
            fallback_model_ids=list(payload.fallback_model_ids or []),
            allow_fallback=True,
            allow_mode_fallback=False,
            generation_settings=payload.model_dump(mode="json"),
            status="queued" if target == "worker" else "running",
            progress=0.0,
            total_scenes=1,
            completed_scenes=0,
            failed_scenes=0,
            created_at=now,
            updated_at=now,
        )
        self._db.add(vjob)

        attempt = VisualGenerationAttemptModel(
            attempt_id=f"att_{uuid.uuid4().hex[:12]}",
            visual_job_id=vjob.visual_job_id,
            scene_id=scene.scene_id,
            project_id=project_id,
            stage="image",
            generation_mode=VisualGenerationMode.REFERENCE_IMAGE_ONLY.value,
            requested_model_id=payload.model_id,
            parameters=payload.model_dump(mode="json"),
            status="queued" if target == "worker" else "running",
            created_at=now,
            updated_at=now,
        )
        self._db.add(attempt)
        scene.generation_status = "generating_image"
        scene.last_error = None
        scene.updated_at = now
        self._db.flush()

        if target == "worker":
            model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
            custom_defs = [m.to_dict() for m in model_svc._registry.list_models() if not m.is_builtin]
            fb_cfgs = [c.to_dict() for c in model_svc._fallback.list_configs()]
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                agent_id="visual_generation_agent",
                task_type="image_generate",
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    "visual_job_id": vjob.visual_job_id,
                    "attempt_id": attempt.attempt_id,
                    "scene_id": scene.scene_id,
                    "image_prompt": prompt_text,
                    "negative_prompt": payload.negative_prompt if payload.negative_prompt is not None else scene.negative_prompt,
                    "model_id": payload.model_id,
                    "fallback_model_ids": list(payload.fallback_model_ids or []),
                    "aspect_ratio": payload.aspect_ratio or scene.aspect_ratio,
                    "target_resolution": payload.target_resolution or "720p",
                    "width": payload.width,
                    "height": payload.height,
                    "seed": payload.seed,
                    "steps": payload.steps,
                    "guidance_scale": payload.guidance_scale,
                    "image_format": payload.image_format,
                    "unload_after": payload.unload_after,
                    "model_definitions": custom_defs,
                    "fallback_configs": fb_cfgs,
                },
                message=f"Queued reference image generation for scene {scene.scene_number}.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            attempt.worker_task_id = task.task_id
            self._db.commit()
            return self.serialize_visual_job(vjob)

        # Local execution path
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt = self._runtime.get_runtime_status()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        agent = self._build_visual_agent()
        req = ImageGenerationRequest(
            project_id=project_id,
            scene_id=scene.scene_id,
            prompt=prompt_text,
            negative_prompt=payload.negative_prompt if payload.negative_prompt is not None else scene.negative_prompt,
            model_id=payload.model_id,
            fallback_model_ids=list(payload.fallback_model_ids or []),
            aspect_ratio=payload.aspect_ratio or scene.aspect_ratio,
            target_resolution=payload.target_resolution or "720p",
            width=payload.width,
            height=payload.height,
            seed=payload.seed,
            steps=payload.steps,
            guidance_scale=payload.guidance_scale,
            image_format=payload.image_format,
            unload_after=payload.unload_after,
        )
        with tempfile.TemporaryDirectory(prefix="docustudio_locimg_") as tmpdir:
            outcome = agent.generate_reference_image(
                req,
                output_dir=Path(tmpdir),
                registry=model_svc._registry,
                cache_manager=model_svc._cache_mgr,
                lifecycle_manager=model_svc._lifecycle,
                hardware=hw,
                compatibility=model_svc._compat,
                fallback_manager=model_svc._fallback,
                runtime_session_id=session_id,
            )
            self.apply_attempt_outcome(
                project=project,
                vjob=vjob,
                attempt=attempt,
                scene=scene,
                outcome_dict=outcome.to_dict(),
                uploaded_file_bytes=Path(outcome.output_file_path).read_bytes()
                if outcome.success and outcome.output_file_path
                else None,
                uploaded_filename=Path(outcome.output_file_path).name
                if outcome.success and outcome.output_file_path
                else None,
            )
        self._db.commit()
        return self.serialize_visual_job(vjob)

    # ------------------------------------------------------------------
    # Video Generation (I2V / T2V / Batch / Retry / Cancel)
    # ------------------------------------------------------------------

    def store_validated_video_bytes(
        self,
        *,
        project_id: str,
        scene: VisualSceneModel,
        filename: str,
        content: bytes,
        generation_mode: str,
        model_id: str | None = None,
        prompt_used: str = "",
        attempt_id: str | None = None,
        seed_used: int | None = None,
        mark_preferred: bool = True,
    ) -> SceneAssetModel:
        if not content:
            raise AppException(
                message="Video file must not be empty.",
                code="EMPTY_ASSET_FILE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        clean_name = Path(filename).name
        with tempfile.TemporaryDirectory(prefix="docustudio_vidval_") as tmpdir:
            tmp_path = Path(tmpdir) / clean_name
            tmp_path.write_bytes(content)
            try:
                report = validate_video_file(tmp_path, decode_check=True)
            except Exception as exc:
                raise AppException(
                    message=str(exc),
                    code="VIDEO_VALIDATION_FAILED",
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                ) from exc

        mime_map = {"mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm", "mkv": "video/x-matroska"}
        stored = self._storage.save_asset(
            project_id=project_id,
            asset_type=AssetType.VIDEO.value,
            original_filename=clean_name,
            content=content,
            mime_type=mime_map.get(report.container_format, "video/mp4"),
        )
        visual_stage = self._get_stage(project_id, "Visual generation")
        now = _utcnow()
        proj_asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            stage_id=visual_stage.stage_id if visual_stage else None,
            filename=stored.filename,
            asset_type=AssetType.VIDEO.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type=stored.mime_type,
            checksum=stored.checksum,
            created_at=now,
        )
        self._db.add(proj_asset)
        self._db.flush()

        if mark_preferred:
            existing_vids = list(
                self._db.scalars(
                    select(SceneAssetModel).where(
                        SceneAssetModel.scene_id == scene.scene_id,
                        SceneAssetModel.asset_role == "video_clip",
                        SceneAssetModel.is_preferred.is_(True),
                    )
                ).all()
            )
            for old in existing_vids:
                old.is_preferred = False

        sa = SceneAssetModel(
            scene_asset_id=f"sas_{uuid.uuid4().hex[:12]}",
            asset_id=proj_asset.asset_id,
            project_id=project_id,
            scene_id=scene.scene_id,
            attempt_id=attempt_id,
            asset_role="video_clip",
            is_user_upload=False,
            is_preferred=mark_preferred,
            model_id=model_id,
            generation_mode=generation_mode,
            prompt_used=prompt_used,
            seed_used=seed_used,
            container_format=report.container_format,
            video_codec=report.video_codec,
            width=int(report.width),
            height=int(report.height),
            fps=float(report.fps),
            frame_count=int(report.frame_count),
            duration_seconds=float(report.duration_seconds),
            has_audio=bool(report.has_audio),
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            validated=True,
            validation_diagnostics=report.to_dict(),
            created_at=now,
        )
        self._db.add(sa)
        self._db.flush()
        if mark_preferred:
            scene.active_video_asset_id = sa.scene_asset_id
            scene.generation_status = "completed"
            scene.last_error = None
            scene.updated_at = now
        return sa

    def apply_attempt_outcome(
        self,
        *,
        project: ProjectModel,
        vjob: VisualGenerationJobModel,
        attempt: VisualGenerationAttemptModel,
        scene: VisualSceneModel,
        outcome_dict: dict[str, Any],
        uploaded_scene_asset: SceneAssetModel | None = None,
        uploaded_file_bytes: bytes | None = None,
        uploaded_filename: str | None = None,
    ) -> None:
        now = _utcnow()
        success = bool(outcome_dict.get("success", False))
        stage = str(outcome_dict.get("stage") or attempt.stage)
        exec_mode = str(outcome_dict.get("generation_mode") or attempt.generation_mode)
        actual_model = outcome_dict.get("actual_model_id")
        telemetry = dict(outcome_dict.get("execution_telemetry") or {})
        fb_history = list(outcome_dict.get("fallback_history") or [])

        attempt.actual_model_id = actual_model
        attempt.used_fallback = bool(outcome_dict.get("used_fallback", False))
        attempt.fallback_reason = outcome_dict.get("fallback_reason")
        attempt.fallback_history = fb_history
        attempt.completed_at = now
        attempt.updated_at = now

        if actual_model:
            exec_row = VisualModelExecutionModel(
                execution_id=f"vex_{uuid.uuid4().hex[:12]}",
                attempt_id=attempt.attempt_id,
                scene_id=scene.scene_id,
                project_id=project.project_id,
                model_id=str(actual_model),
                generation_mode=exec_mode,
                runtime_session_id=telemetry.get("runtime_session_id") or vjob.runtime_session_id,
                precision=telemetry.get("precision"),
                strategy=telemetry.get("strategy"),
                gpu_indices=list(telemetry.get("gpu_indices") or []),
                vram_reserved_mb=int(telemetry.get("vram_reserved_mb") or 0),
                load_time_seconds=telemetry.get("load_time_seconds"),
                inference_time_seconds=telemetry.get("inference_time_seconds"),
                status="completed" if success else "failed",
                used_as_fallback=attempt.used_fallback,
                error_message=None if success else outcome_dict.get("error_message"),
                created_at=now,
                completed_at=now,
            )
            self._db.add(exec_row)

        if success:
            sa = uploaded_scene_asset
            if sa is None and uploaded_file_bytes is not None:
                fname = uploaded_filename or (
                    f"scene_{scene.scene_number}_{actual_model or 'img'}.png"
                    if stage == "image"
                    else f"scene_{scene.scene_number}_{actual_model or 'vid'}.mp4"
                )
                if stage == "image":
                    sa = self.store_validated_image_bytes(
                        project_id=project.project_id,
                        scene=scene,
                        filename=fname,
                        content=uploaded_file_bytes,
                        is_user_upload=False,
                        model_id=actual_model,
                        prompt_used=str(attempt.parameters.get("prompt") or scene.image_prompt),
                        attempt_id=attempt.attempt_id,
                        seed_used=attempt.parameters.get("seed"),
                    )
                else:
                    sa = self.store_validated_video_bytes(
                        project_id=project.project_id,
                        scene=scene,
                        filename=fname,
                        content=uploaded_file_bytes,
                        generation_mode=exec_mode,
                        model_id=actual_model,
                        prompt_used=str(attempt.parameters.get("video_prompt") or scene.video_prompt),
                        attempt_id=attempt.attempt_id,
                        seed_used=attempt.parameters.get("seed"),
                    )
            if sa is not None:
                attempt.output_scene_asset_id = sa.scene_asset_id
                if stage == "image":
                    scene.active_reference_asset_id = sa.scene_asset_id
                    if scene.generation_status in {"generating_image", "prompt_ready", "failed", "interrupted"}:
                        scene.generation_status = "image_ready"
                else:
                    scene.active_video_asset_id = sa.scene_asset_id
                    scene.generation_status = "completed"
                scene.last_error = None
            attempt.status = "completed"
            attempt.progress_percent = 100.0
            attempt.error_code = None
            attempt.error_message = None
        else:
            err_code = outcome_dict.get("error_code") or "GENERATION_FAILED"
            err_msg = outcome_dict.get("error_message") or "Visual generation failed."
            attempt.status = "cancelled" if err_code == "VISUAL_CANCELLED" else "failed"
            attempt.progress_percent = 0.0
            attempt.error_code = err_code
            attempt.error_message = err_msg
            if scene.generation_status in {"generating_image", "generating_video", "validating"}:
                scene.generation_status = "cancelled" if err_code == "VISUAL_CANCELLED" else "failed"
            scene.last_error = err_msg

        scene.updated_at = now
        self._recompute_visual_job_totals(project, vjob)

    def _recompute_visual_job_totals(
        self,
        project: ProjectModel,
        vjob: VisualGenerationJobModel,
    ) -> None:
        attempts = list(
            self._db.scalars(
                select(VisualGenerationAttemptModel).where(
                    VisualGenerationAttemptModel.visual_job_id == vjob.visual_job_id
                )
            ).all()
        )
        total = max(1, len(attempts))
        done = sum(1 for a in attempts if a.status == "completed")
        failed = sum(1 for a in attempts if a.status in {"failed", "interrupted"})
        cancelled = sum(1 for a in attempts if a.status == "cancelled")
        active = sum(1 for a in attempts if a.status in {"queued", "running"})

        vjob.total_scenes = len(attempts)
        vjob.completed_scenes = done
        vjob.failed_scenes = failed
        vjob.progress = round(((done + failed + cancelled) / total) * 100.0, 1)
        now = _utcnow()
        vjob.updated_at = now

        if active == 0:
            vjob.completed_at = now
            if cancelled > 0 and done == 0 and failed == 0:
                vjob.status = "cancelled"
                vjob.error_message = "Visual generation cancelled by user."
            elif failed > 0 and done == 0:
                vjob.status = "failed"
                first_err = next((a.error_message for a in attempts if a.error_message), "Generation failed.")
                vjob.error_message = first_err
            elif failed > 0:
                vjob.status = "completed_with_errors"
                vjob.error_message = f"{failed} scene(s) failed."
            else:
                vjob.status = "completed"
                vjob.error_message = None

            if vjob.production_job_id:
                pjob = self._db.get(ProductionJobModel, vjob.production_job_id)
                if pjob:
                    pjob.status = (
                        JobStatus.COMPLETED.value
                        if vjob.status in {"completed", "completed_with_errors"}
                        else (JobStatus.CANCELLED.value if vjob.status == "cancelled" else JobStatus.FAILED.value)
                    )
                    pjob.progress = int(round(vjob.progress))
                    pjob.completed_at = now
                    pjob.error_message = vjob.error_message

        # Update Visual generation project stage when dealing with video clips
        if vjob.job_scope != "image":
            all_scenes = list(
                self._db.scalars(
                    select(VisualSceneModel).where(VisualSceneModel.project_id == project.project_id)
                ).all()
            )
            scene_total = max(1, len(all_scenes))
            scene_done = sum(1 for s in all_scenes if s.generation_status == "completed")
            stage = self._get_stage(project.project_id, "Visual generation")
            if stage is not None:
                stage.progress = min(100, round((scene_done / scene_total) * 100))
                if stage.started_at is None:
                    stage.started_at = now
                if scene_done == len(all_scenes) and all_scenes:
                    stage.stage_status = StageStatus.COMPLETED.value
                    stage.completed_at = now
                elif active > 0:
                    stage.stage_status = StageStatus.RUNNING.value
                elif vjob.status == "failed" and scene_done == 0:
                    stage.stage_status = StageStatus.FAILED.value
                else:
                    stage.stage_status = StageStatus.RUNNING.value if scene_done > 0 else StageStatus.INTERRUPTED.value

            self._recalculate_project_progress(project)
            project.current_stage = "Visual generation"
            project.updated_at = now

        if active == 0 and vjob.completed_scenes > 0 and project.auto_checkpoint_recovery:
            self._checkpoints.create_checkpoint(
                project,
                checkpoint_name=f"Visual Generation · {vjob.completed_scenes}/{vjob.total_scenes} Complete",
                job_id=vjob.production_job_id,
                stage_name="Visual generation",
                progress_override=project.progress,
                runtime_session={"visual_job_id": vjob.visual_job_id},
                automatic=True,
            )

    def _prepare_video_scene_dispatch(
        self,
        *,
        scene: VisualSceneModel,
        mode: str,
        model_id: str | None,
        fallback_model_ids: list[str],
        allow_fallback: bool,
        allow_mode_fallback: bool,
        video_prompt: str | None,
        negative_prompt: str | None,
        reference_asset_id: str | None,
        aspect_ratio: str | None,
        target_resolution: str | None,
        duration_seconds: float | None,
        fps: int | None,
        motion_intensity: float | None,
        camera_movement: str | None,
        seed: int | None,
        steps: int | None,
        guidance_scale: float | None,
        unload_after: bool,
    ) -> dict[str, Any]:
        if model_id:
            caps = self.get_model_capabilities(model_id)
            if not caps.supports_mode(mode) and not (
                allow_mode_fallback and caps.supports_mode(VisualGenerationMode.TEXT_TO_VIDEO.value)
            ):
                raise AppException(
                    message=f"Model '{caps.display_name}' supports {caps.supported_modes}, not '{mode}'.",
                    code="UNSUPPORTED_GENERATION_MODE",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )

        ref_asset: SceneAssetModel | None = None
        chosen_ref_id = reference_asset_id or scene.active_reference_asset_id
        if mode == VisualGenerationMode.IMAGE_TO_VIDEO.value:
            if chosen_ref_id:
                ref_asset = self._db.get(SceneAssetModel, chosen_ref_id)
                if ref_asset is None or ref_asset.project_id != scene.project_id:
                    raise AppException(
                        message=f"Reference image asset '{chosen_ref_id}' not found.",
                        code="REFERENCE_IMAGE_NOT_FOUND",
                        status_code=http_status.HTTP_404_NOT_FOUND,
                    )
            elif not allow_mode_fallback:
                raise AppException(
                    message=(
                        f"Scene {scene.scene_number} ('{scene.scene_title}') requires a reference image for Image-to-Video mode. "
                        "Generate or upload a reference image first, or switch to Text-to-Video."
                    ),
                    code="MISSING_REFERENCE_IMAGE",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )

        prompt_text = (video_prompt or scene.video_prompt or "").strip()
        if not prompt_text:
            raise AppException(
                message=f"Scene {scene.scene_number} video_prompt must not be empty.",
                code="VISUAL_VALIDATION_ERROR",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        ref_filename: str | None = None
        ref_project_asset_id: str | None = None
        if ref_asset is not None:
            proj_ref = self._db.get(ProjectAssetModel, ref_asset.asset_id)
            if proj_ref is not None:
                ref_filename = proj_ref.filename
                ref_project_asset_id = proj_ref.asset_id

        return {
            "scene_id": scene.scene_id,
            "generation_mode": mode,
            "video_prompt": prompt_text,
            "negative_prompt": negative_prompt if negative_prompt is not None else scene.negative_prompt,
            "reference_scene_asset_id": ref_asset.scene_asset_id if ref_asset else None,
            "reference_asset_id": ref_project_asset_id,
            "reference_filename": ref_filename,
            "model_id": model_id or scene.selected_model_id,
            "fallback_model_ids": list(fallback_model_ids),
            "allow_fallback": allow_fallback,
            "allow_mode_fallback": allow_mode_fallback,
            "aspect_ratio": aspect_ratio or scene.aspect_ratio,
            "target_resolution": target_resolution or scene.target_resolution,
            "duration_seconds": float(duration_seconds or scene.target_clip_duration_seconds or 3.0),
            "fps": fps,
            "motion_intensity": motion_intensity,
            "camera_movement": camera_movement or scene.camera_movement,
            "seed": seed,
            "steps": steps,
            "guidance_scale": guidance_scale,
            "unload_after": unload_after,
        }

    def generate_scene_video(
        self,
        project_id: str,
        scene_id: str,
        mode: VisualGenerationMode,
        payload: SceneVideoGenerateRequest,
    ) -> VisualGenerationJobResponse:
        project = self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)
        if mode not in {VisualGenerationMode.IMAGE_TO_VIDEO, VisualGenerationMode.TEXT_TO_VIDEO}:
            raise AppException(
                message=f"Invalid video generation mode '{mode.value}'.",
                code="UNSUPPORTED_GENERATION_MODE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        target, session_id = self._resolve_execution_target()
        params = self._prepare_video_scene_dispatch(
            scene=scene,
            mode=mode.value,
            model_id=payload.model_id,
            fallback_model_ids=list(payload.fallback_model_ids or []),
            allow_fallback=payload.allow_fallback,
            allow_mode_fallback=payload.allow_mode_fallback,
            video_prompt=payload.video_prompt,
            negative_prompt=payload.negative_prompt,
            reference_asset_id=payload.reference_asset_id,
            aspect_ratio=payload.aspect_ratio,
            target_resolution=payload.target_resolution,
            duration_seconds=payload.duration_seconds,
            fps=payload.fps,
            motion_intensity=payload.motion_intensity,
            camera_movement=payload.camera_movement,
            seed=payload.seed,
            steps=payload.steps,
            guidance_scale=payload.guidance_scale,
            unload_after=payload.unload_after,
        )

        now = _utcnow()
        pjob = ProductionJobModel(
            job_id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            job_type=f"visual_{mode.value}",
            status=JobStatus.RUNNING.value,
            progress=0,
            current_stage="Visual generation",
            runtime_session_id=session_id,
            started_at=now,
        )
        self._db.add(pjob)

        vjob = VisualGenerationJobModel(
            visual_job_id=f"vis_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            script_id=scene.script_id,
            production_job_id=pjob.job_id,
            runtime_session_id=session_id,
            job_scope="video",
            generation_mode=mode.value,
            execution_mode="sequential",
            model_id=params["model_id"],
            fallback_model_ids=list(payload.fallback_model_ids or []),
            allow_fallback=payload.allow_fallback,
            allow_mode_fallback=payload.allow_mode_fallback,
            generation_settings=params,
            status="queued" if target == "worker" else "running",
            progress=0.0,
            total_scenes=1,
            completed_scenes=0,
            failed_scenes=0,
            created_at=now,
            updated_at=now,
        )
        self._db.add(vjob)

        attempt = VisualGenerationAttemptModel(
            attempt_id=f"att_{uuid.uuid4().hex[:12]}",
            visual_job_id=vjob.visual_job_id,
            scene_id=scene.scene_id,
            project_id=project_id,
            stage="video",
            generation_mode=mode.value,
            requested_model_id=params["model_id"],
            parameters=params,
            status="queued" if target == "worker" else "running",
            created_at=now,
            updated_at=now,
        )
        self._db.add(attempt)
        scene.generation_mode = mode.value
        scene.generation_status = "generating_video"
        scene.last_error = None
        scene.updated_at = now
        self._db.flush()

        self._execute_or_queue_attempt(
            project=project,
            vjob=vjob,
            attempt=attempt,
            scene=scene,
            params=params,
            target=target,
            session_id=session_id,
        )
        self._db.commit()
        return self.serialize_visual_job(vjob)

    def generate_batch_videos(
        self,
        project_id: str,
        payload: VisualBatchGenerateRequest,
    ) -> VisualGenerationJobResponse:
        project = self._require_project(project_id)
        mode = payload.generation_mode
        if mode not in {VisualGenerationMode.IMAGE_TO_VIDEO, VisualGenerationMode.TEXT_TO_VIDEO}:
            raise AppException(
                message=f"Invalid video generation mode '{mode.value}'.",
                code="UNSUPPORTED_GENERATION_MODE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        all_scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        if not all_scenes:
            raise AppException(
                message="No visual scenes found. Plan scenes from your script first.",
                code="NO_VISUAL_SCENES",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        if payload.scene_ids:
            id_set = set(payload.scene_ids)
            selected_scenes = [s for s in all_scenes if s.scene_id in id_set]
        else:
            # Preserve previously completed scenes; process pending/image_ready/failed/interrupted scenes
            selected_scenes = [s for s in all_scenes if s.generation_status != "completed"]
            if not selected_scenes:
                selected_scenes = all_scenes

        if not selected_scenes:
            raise AppException(
                message="No matching scenes selected for generation.",
                code="NO_VISUAL_SCENES",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        target, session_id = self._resolve_execution_target()
        prepared: list[tuple[VisualSceneModel, dict[str, Any]]] = []
        for s in selected_scenes:
            params = self._prepare_video_scene_dispatch(
                scene=s,
                mode=mode.value,
                model_id=payload.model_id,
                fallback_model_ids=list(payload.fallback_model_ids or []),
                allow_fallback=payload.allow_fallback,
                allow_mode_fallback=payload.allow_mode_fallback,
                video_prompt=None,
                negative_prompt=None,
                reference_asset_id=None,
                aspect_ratio=payload.aspect_ratio,
                target_resolution=payload.target_resolution,
                duration_seconds=payload.duration_seconds,
                fps=payload.fps,
                motion_intensity=payload.motion_intensity,
                camera_movement=None,
                seed=payload.seed,
                steps=payload.steps,
                guidance_scale=payload.guidance_scale,
                unload_after=payload.unload_after,
            )
            prepared.append((s, params))

        now = _utcnow()
        pjob = ProductionJobModel(
            job_id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            job_type=f"visual_batch_{mode.value}",
            status=JobStatus.RUNNING.value,
            progress=0,
            current_stage="Visual generation",
            runtime_session_id=session_id,
            started_at=now,
        )
        self._db.add(pjob)

        vjob = VisualGenerationJobModel(
            visual_job_id=f"vis_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            script_id=selected_scenes[0].script_id,
            production_job_id=pjob.job_id,
            runtime_session_id=session_id,
            job_scope="batch",
            generation_mode=mode.value,
            execution_mode=payload.execution_mode,
            model_id=payload.model_id,
            fallback_model_ids=list(payload.fallback_model_ids or []),
            allow_fallback=payload.allow_fallback,
            allow_mode_fallback=payload.allow_mode_fallback,
            generation_settings=payload.model_dump(mode="json"),
            status="queued" if target == "worker" else "running",
            progress=0.0,
            total_scenes=len(prepared),
            completed_scenes=0,
            failed_scenes=0,
            created_at=now,
            updated_at=now,
        )
        self._db.add(vjob)

        for scene, params in prepared:
            attempt = VisualGenerationAttemptModel(
                attempt_id=f"att_{uuid.uuid4().hex[:12]}",
                visual_job_id=vjob.visual_job_id,
                scene_id=scene.scene_id,
                project_id=project_id,
                stage="video",
                generation_mode=mode.value,
                requested_model_id=params["model_id"],
                parameters=params,
                status="queued" if target == "worker" else "running",
                created_at=now,
                updated_at=now,
            )
            self._db.add(attempt)
            scene.generation_mode = mode.value
            scene.generation_status = "generating_video"
            scene.last_error = None
            scene.updated_at = now
            self._db.flush()

            self._execute_or_queue_attempt(
                project=project,
                vjob=vjob,
                attempt=attempt,
                scene=scene,
                params=params,
                target=target,
                session_id=session_id,
            )

        self._db.commit()
        return self.serialize_visual_job(vjob)

    def _execute_or_queue_attempt(
        self,
        *,
        project: ProjectModel,
        vjob: VisualGenerationJobModel,
        attempt: VisualGenerationAttemptModel,
        scene: VisualSceneModel,
        params: dict[str, Any],
        target: str,
        session_id: str,
    ) -> None:
        now = _utcnow()
        mode = str(params["generation_mode"])
        task_type = (
            "video_generate_i2v"
            if mode == VisualGenerationMode.IMAGE_TO_VIDEO.value
            else "video_generate_t2v"
        )

        if target == "worker":
            model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
            custom_defs = [m.to_dict() for m in model_svc._registry.list_models() if not m.is_builtin]
            fb_cfgs = [c.to_dict() for c in model_svc._fallback.list_configs()]
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project.project_id,
                agent_id="visual_generation_agent",
                task_type=task_type,
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    **params,
                    "visual_job_id": vjob.visual_job_id,
                    "attempt_id": attempt.attempt_id,
                    "model_definitions": custom_defs,
                    "fallback_configs": fb_cfgs,
                },
                message=f"Queued {mode} video generation for scene {scene.scene_number}.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            attempt.worker_task_id = task.task_id
            return

        # Local execution path
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt = self._runtime.get_runtime_status()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        agent = self._build_visual_agent()

        ref_local_path: str | None = None
        if params.get("reference_asset_id"):
            proj_asset = self._db.get(ProjectAssetModel, str(params["reference_asset_id"]))
            if proj_asset is not None:
                resolved = self._storage._resolve_within_project(project.project_id, proj_asset.storage_path)
                ref_local_path = str(resolved)

        req = VideoGenerationRequest(
            project_id=project.project_id,
            scene_id=scene.scene_id,
            generation_mode=mode,
            video_prompt=str(params["video_prompt"]),
            negative_prompt=str(params.get("negative_prompt") or ""),
            reference_image_path=ref_local_path,
            model_id=params.get("model_id"),
            fallback_model_ids=list(params.get("fallback_model_ids") or []),
            allow_fallback=bool(params.get("allow_fallback", True)),
            allow_mode_fallback=bool(params.get("allow_mode_fallback", False)),
            aspect_ratio=str(params.get("aspect_ratio") or "16:9"),
            target_resolution=str(params.get("target_resolution") or "480p"),
            duration_seconds=float(params.get("duration_seconds") or 3.0),
            fps=params.get("fps"),
            motion_intensity=params.get("motion_intensity"),
            camera_movement=str(params.get("camera_movement") or "slow_zoom_in"),
            seed=params.get("seed"),
            steps=params.get("steps"),
            guidance_scale=params.get("guidance_scale"),
            unload_after=bool(params.get("unload_after", False)),
        )
        with tempfile.TemporaryDirectory(prefix="docustudio_locvid_") as tmpdir:
            outcome = agent.generate_scene_video(
                req,
                output_dir=Path(tmpdir),
                registry=model_svc._registry,
                cache_manager=model_svc._cache_mgr,
                lifecycle_manager=model_svc._lifecycle,
                hardware=hw,
                compatibility=model_svc._compat,
                fallback_manager=model_svc._fallback,
                runtime_session_id=session_id,
            )
            self.apply_attempt_outcome(
                project=project,
                vjob=vjob,
                attempt=attempt,
                scene=scene,
                outcome_dict=outcome.to_dict(),
                uploaded_file_bytes=Path(outcome.output_file_path).read_bytes()
                if outcome.success and outcome.output_file_path
                else None,
                uploaded_filename=Path(outcome.output_file_path).name
                if outcome.success and outcome.output_file_path
                else None,
            )

    def get_visual_job(self, project_id: str, visual_job_id: str) -> VisualGenerationJobResponse:
        self._require_project(project_id)
        job = self._require_visual_job(project_id, visual_job_id)
        return self.serialize_visual_job(job)

    def cancel_visual_job(self, project_id: str, visual_job_id: str) -> VisualGenerationJobResponse:
        project = self._require_project(project_id)
        job = self._require_visual_job(project_id, visual_job_id)
        now = _utcnow()
        job.cancel_requested = True

        attempts = list(
            self._db.scalars(
                select(VisualGenerationAttemptModel).where(
                    VisualGenerationAttemptModel.visual_job_id == job.visual_job_id
                )
            ).all()
        )
        for att in attempts:
            if att.worker_task_id:
                task = self._db.get(AgentWorkerTaskModel, att.worker_task_id)
                if task and task.status in {"queued", "running"}:
                    task.cancel_requested = True
                    if task.status == "queued":
                        task.status = "cancelled"
                        task.completed_at = now
                    task.updated_at = now
            if att.status == "queued":
                att.status = "cancelled"
                att.completed_at = now
                att.updated_at = now
                sc = self._db.get(VisualSceneModel, att.scene_id)
                if sc and sc.generation_status in {"generating_image", "generating_video"}:
                    sc.generation_status = "cancelled"
                    sc.updated_at = now

        if all(a.status in {"completed", "failed", "cancelled", "interrupted"} for a in attempts):
            self._recompute_visual_job_totals(project, job)
        else:
            job.updated_at = now

        self._db.commit()
        return self.serialize_visual_job(job)

    def retry_scene(
        self,
        project_id: str,
        scene_id: str,
        payload: SceneVideoGenerateRequest,
    ) -> VisualGenerationJobResponse:
        scene = self._require_scene(project_id, scene_id)
        mode = (
            VisualGenerationMode(scene.generation_mode)
            if scene.generation_mode in {VisualGenerationMode.IMAGE_TO_VIDEO.value, VisualGenerationMode.TEXT_TO_VIDEO.value}
            else VisualGenerationMode.IMAGE_TO_VIDEO
        )
        return self.generate_scene_video(project_id, scene_id, mode, payload)

    # ------------------------------------------------------------------
    # Attempts, Assets, Clip Selection, Validation & Fallback History
    # ------------------------------------------------------------------

    def list_scene_attempts(self, project_id: str, scene_id: str) -> VisualSceneAttemptsResponse:
        self._require_project(project_id)
        self._require_scene(project_id, scene_id)
        attempts = list(
            self._db.scalars(
                select(VisualGenerationAttemptModel)
                .where(
                    VisualGenerationAttemptModel.project_id == project_id,
                    VisualGenerationAttemptModel.scene_id == scene_id,
                )
                .order_by(VisualGenerationAttemptModel.created_at.desc())
            ).all()
        )
        asset_ids = [a.output_scene_asset_id for a in attempts if a.output_scene_asset_id]
        asset_map: dict[str, SceneAssetModel] = {}
        if asset_ids:
            for sa in self._db.scalars(
                select(SceneAssetModel).where(SceneAssetModel.scene_asset_id.in_(asset_ids))
            ).all():
                asset_map[sa.scene_asset_id] = sa
        return VisualSceneAttemptsResponse(
            project_id=project_id,
            scene_id=scene_id,
            attempts=[self.serialize_attempt(a, asset_map) for a in attempts],
        )

    def list_visual_assets(self, project_id: str) -> VisualAssetsListResponse:
        self._require_project(project_id)
        rows = list(
            self._db.scalars(
                select(SceneAssetModel)
                .where(SceneAssetModel.project_id == project_id)
                .order_by(SceneAssetModel.created_at.desc())
            ).all()
        )
        return VisualAssetsListResponse(
            project_id=project_id,
            reference_images=[self.serialize_scene_asset(r) for r in rows if r.asset_role == "reference_image"],
            video_clips=[self.serialize_scene_asset(r) for r in rows if r.asset_role == "video_clip"],
        )

    def select_preferred_clip(
        self,
        project_id: str,
        scene_id: str,
        scene_asset_id: str,
    ) -> VisualSceneResponse:
        self._require_project(project_id)
        scene = self._require_scene(project_id, scene_id)
        target = self._db.get(SceneAssetModel, scene_asset_id)
        if target is None or target.project_id != project_id or target.scene_id != scene_id:
            raise AppException(
                message=f"Scene asset '{scene_asset_id}' not found for scene '{scene_id}'.",
                code="SCENE_ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        role_rows = list(
            self._db.scalars(
                select(SceneAssetModel).where(
                    SceneAssetModel.scene_id == scene_id,
                    SceneAssetModel.asset_role == target.asset_role,
                )
            ).all()
        )
        for row in role_rows:
            row.is_preferred = row.scene_asset_id == scene_asset_id

        if target.asset_role == "video_clip":
            scene.active_video_asset_id = target.scene_asset_id
            scene.generation_status = "completed"
        elif target.asset_role == "reference_image":
            scene.active_reference_asset_id = target.scene_asset_id
        scene.updated_at = _utcnow()
        self._db.commit()
        return self.serialize_scene(scene)

    def validate_clip_asset(self, project_id: str, scene_asset_id: str) -> SceneAssetResponse:
        self._require_project(project_id)
        sa = self._db.get(SceneAssetModel, scene_asset_id)
        if sa is None or sa.project_id != project_id:
            raise AppException(
                message=f"Scene asset '{scene_asset_id}' not found for project '{project_id}'.",
                code="SCENE_ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        proj_asset = self._db.get(ProjectAssetModel, sa.asset_id)
        if proj_asset is None:
            raise AppException(
                message="Underlying project asset record missing.",
                code="ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        resolved = self._storage._resolve_within_project(project_id, proj_asset.storage_path)
        if sa.asset_role == "reference_image":
            report = validate_image_file(resolved)
            sa.width = int(report.width)
            sa.height = int(report.height)
            sa.file_size_bytes = int(report.file_size_bytes)
            sa.checksum = report.checksum
            sa.validated = report.valid
            sa.validation_diagnostics = report.to_dict()
        else:
            report = validate_video_file(resolved, decode_check=True)
            sa.width = int(report.width)
            sa.height = int(report.height)
            sa.fps = float(report.fps)
            sa.frame_count = int(report.frame_count)
            sa.duration_seconds = float(report.duration_seconds)
            sa.video_codec = report.video_codec
            sa.container_format = report.container_format
            sa.has_audio = bool(report.has_audio)
            sa.file_size_bytes = int(report.file_size_bytes)
            sa.checksum = report.checksum
            sa.validated = report.valid
            sa.validation_diagnostics = report.to_dict()
        self._db.commit()
        return self.serialize_scene_asset(sa)

    def get_fallback_history(self, project_id: str) -> VisualFallbackHistoryResponse:
        self._require_project(project_id)
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        visual_keys = {"image_generation", "image_to_video", "text_to_video"}
        configs = [
            cfg.to_dict()
            for cfg in model_svc._fallback.list_configs()
            if cfg.task_key in visual_keys
        ]
        events = list(
            self._db.scalars(
                select(VisualGenerationAttemptModel)
                .where(VisualGenerationAttemptModel.project_id == project_id)
                .order_by(VisualGenerationAttemptModel.created_at.desc())
                .limit(50)
            ).all()
        )
        return VisualFallbackHistoryResponse(
            project_id=project_id,
            configs=configs,
            fallback_events=[self.serialize_attempt(e) for e in events],
        )

    def update_fallback_config(
        self,
        project_id: str,
        payload: VisualFallbackConfigUpdateRequest,
    ) -> VisualFallbackHistoryResponse:
        self._require_project(project_id)
        category_map = {
            "image_generation": "image_generation",
            "image_to_video": "image_to_video",
            "text_to_video": "text_to_video",
        }
        row = self._db.get(ModelFallbackConfigModel, payload.task_key)
        now = _utcnow()
        if row is None:
            row = ModelFallbackConfigModel(
                task_key=payload.task_key,
                category=category_map[payload.task_key],
                primary_model_id=payload.primary_model_id,
                fallback_model_ids=list(payload.fallback_model_ids),
                auto_fallback_enabled=payload.auto_fallback_enabled,
                updated_at=now,
            )
            self._db.add(row)
        else:
            row.primary_model_id = payload.primary_model_id
            row.fallback_model_ids = list(payload.fallback_model_ids)
            row.auto_fallback_enabled = payload.auto_fallback_enabled
            row.updated_at = now
        self._db.commit()
        return self.get_fallback_history(project_id)

    def get_phase9_manifest(self, project_id: str) -> VisualManifestResponse:
        self._require_project(project_id)
        scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        scene_assets = list(
            self._db.scalars(
                select(SceneAssetModel).where(SceneAssetModel.project_id == project_id)
            ).all()
        )
        sa_map = {a.scene_asset_id: a for a in scene_assets}
        proj_assets = {
            a.asset_id: a
            for a in self._db.scalars(
                select(ProjectAssetModel).where(ProjectAssetModel.project_id == project_id)
            ).all()
        }
        audio_assets = list(
            self._db.scalars(
                select(AudioAssetModel).where(AudioAssetModel.project_id == project_id)
            ).all()
        )
        audio_by_section_dicts: dict[str, dict[str, Any]] = {}
        master_audio_dict: dict[str, Any] | None = None
        for aud in audio_assets:
            aud_dict = {
                "audio_asset_id": aud.audio_asset_id,
                "asset_id": aud.asset_id,
                "checksum": aud.checksum,
                "duration_seconds": aud.duration_seconds,
                "download_url": f"/api/v1/projects/{project_id}/assets/{aud.asset_id}/download",
            }
            if aud.role in {"master", "full_narration"} and master_audio_dict is None:
                master_audio_dict = aud_dict
            elif aud.section_id and aud.section_id not in audio_by_section_dicts:
                audio_by_section_dicts[aud.section_id] = aud_dict

        scene_rows_dicts: list[dict[str, Any]] = []
        assets_by_id: dict[str, dict[str, Any]] = {}
        for sa in scene_assets:
            pa = proj_assets.get(sa.asset_id)
            assets_by_id[sa.scene_asset_id] = {
                "scene_asset_id": sa.scene_asset_id,
                "asset_id": sa.asset_id,
                "filename": pa.filename if pa else None,
                "storage_path": pa.storage_path if pa else None,
                "download_url": f"/api/v1/projects/{project_id}/assets/{sa.asset_id}/download",
                "checksum": sa.checksum,
                "width": sa.width,
                "height": sa.height,
                "fps": sa.fps,
                "frame_count": sa.frame_count,
                "duration_seconds": sa.duration_seconds,
                "video_codec": sa.video_codec,
                "container_format": sa.container_format,
                "model_id": sa.model_id,
                "is_user_upload": bool(sa.is_user_upload),
                "validated": bool(sa.validated),
            }

        for s in scenes:
            scene_rows_dicts.append(
                {
                    "scene_id": s.scene_id,
                    "scene_order": int(s.scene_number),
                    "scene_title": s.scene_title,
                    "source_section_id": s.source_section_id,
                    "source_section_title": s.source_section_title,
                    "narration_text": s.narration_text,
                    "estimated_duration_seconds": s.estimated_duration_seconds,
                    "visual_style": s.visual_style,
                    "aspect_ratio": s.aspect_ratio,
                    "target_resolution": s.target_resolution,
                    "generation_mode": s.generation_mode,
                    "generation_status": s.generation_status,
                    "scene_approved": bool(s.plan_approved),
                    "reference_image_asset_id": s.active_reference_asset_id,
                    "selected_video_asset_id": s.active_video_asset_id,
                }
            )

        script_id = scenes[0].script_id if scenes else None
        script_row = self._db.get(ScriptModel, script_id) if script_id else None
        script_dict = (
            {
                "script_id": script_row.script_id,
                "title": script_row.title,
                "current_version": int(script_row.current_version),
                "approved_version": script_row.approved_version,
                "is_approved": bool(script_row.is_approved),
            }
            if script_row is not None
            else None
        )
        manifest = build_phase9_scene_manifest(
            project_id=project_id,
            script=script_dict,
            scenes=scene_rows_dicts,
            scene_assets_by_id=assets_by_id,
            audio_assets_by_section_id=audio_by_section_dicts,
            master_audio_asset=master_audio_dict,
        )
        return VisualManifestResponse(
            project_id=manifest["project_id"],
            script_id=script_id,
            manifest_version=manifest["manifest_version"],
            generated_at=manifest["generated_at"],
            total_scenes=manifest["total_scenes"],
            completed_video_scenes=manifest["completed_video_scenes"],
            scenes=manifest["scenes"],
        )
