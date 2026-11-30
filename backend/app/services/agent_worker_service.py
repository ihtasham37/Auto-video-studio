"""Agent Registry status aggregation and worker-authenticated Phase 7 task orchestration."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import get_agent_registry
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.models import (
    AgentWorkerTaskModel,
    ProductionJobModel,
    ProjectModel,
    ProjectStageModel,
    RenderAssetModel,
    RenderJobModel,
    ScriptModel,
    SceneAssetModel,
    ThumbnailDesignModel,
    VisualGenerationAttemptModel,
    VisualGenerationJobModel,
    VisualSceneModel,
    VoiceGenerationJobModel,
    VoiceGenerationSectionModel,
    YouTubeUploadJobModel,
)
from app.schemas.agent import AgentId, AgentLifecycleState, AgentStatus
from app.schemas.editor import RenderAssetResponse
from app.schemas.project import JobStatus, StageStatus
from app.schemas.runtime import RuntimeProvider
from app.schemas.script_voice import (
    AgentsListResponse,
    AgentTaskStatusResponse,
    AudioAssetResponse,
    WorkerAgentTaskItem,
    WorkerAgentTaskReportRequest,
    WorkerPendingAgentTasksResponse,
)
from app.schemas.visual import SceneAssetResponse
from app.services.editor_service import EditorService
from app.services.runtime_service import RuntimeService
from app.services.script_service import ScriptService
from app.services.visual_service import VisualService
from app.services.voice_service import VoiceService

logger = get_logger("docustudio.agent_worker_service")

ALLOWED_WORKER_AGENT_TASKS = frozenset(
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


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AgentWorkerService:
    """Connects Agent Registry telemetry with DB execution records and remote worker polling."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        runtime_service: RuntimeService | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._runtime = runtime_service or RuntimeService(settings)

    def _serialize_task(self, task: AgentWorkerTaskModel) -> AgentTaskStatusResponse:
        return AgentTaskStatusResponse(
            task_id=task.task_id,
            project_id=task.project_id,
            agent_id=task.agent_id,
            task_type=task.task_type,
            runtime_session_id=task.runtime_session_id,
            status=task.status,
            progress_percent=float(task.progress_percent),
            cancel_requested=bool(task.cancel_requested),
            message=task.message,
            error_code=task.error_code,
            error_message=task.error_message,
            result_payload=dict(task.result_payload or {}),
            created_at=task.created_at,
            updated_at=task.updated_at,
            completed_at=task.completed_at,
        )

    def list_agents_status(self) -> AgentsListResponse:
        rt = self._runtime.get_runtime_status()
        registry = get_agent_registry()
        agents_out: list[AgentStatus] = []

        for agent in registry.list_all():
            meta = agent.describe()
            health = agent.health_check()
            implemented = bool(health.get("implemented", False))

            latest_task = self._db.scalar(
                select(AgentWorkerTaskModel)
                .where(AgentWorkerTaskModel.agent_id == meta.agent_id)
                .order_by(AgentWorkerTaskModel.updated_at.desc())
                .limit(1)
            )
            state_str = str(health.get("state") or ("idle" if implemented else "registered"))
            last_run_at: datetime | None = None
            error_message = health.get("error_message")

            if health.get("last_run_at"):
                try:
                    last_run_at = datetime.fromisoformat(str(health["last_run_at"]))
                except ValueError:
                    last_run_at = None

            if implemented and latest_task is not None:
                if last_run_at is None or latest_task.updated_at > last_run_at:
                    last_run_at = latest_task.updated_at
                    if latest_task.status in {"queued", "running"}:
                        state_str = latest_task.status
                    elif latest_task.status in {"completed", "completed_with_errors"}:
                        state_str = "completed"
                    elif latest_task.status in {"failed", "cancelled", "interrupted"}:
                        state_str = "failed"
                        error_message = latest_task.error_message

            if implemented and meta.agent_id == "script_agent":
                latest_script = self._db.scalar(
                    select(ScriptModel).order_by(ScriptModel.updated_at.desc()).limit(1)
                )
                if latest_script is not None and (
                    last_run_at is None or latest_script.updated_at > last_run_at
                ):
                    last_run_at = latest_script.updated_at
                    if latest_script.status in {"generated", "edited", "approved", "restored"}:
                        state_str = "completed"
                    elif latest_script.status == "failed":
                        state_str = "failed"
                        error_message = latest_script.error_message

            if implemented and meta.agent_id == "voice_agent":
                latest_vjob = self._db.scalar(
                    select(VoiceGenerationJobModel)
                    .order_by(VoiceGenerationJobModel.updated_at.desc())
                    .limit(1)
                )
                if latest_vjob is not None and (
                    last_run_at is None or latest_vjob.updated_at > last_run_at
                ):
                    last_run_at = latest_vjob.updated_at
                    if latest_vjob.status in {"queued", "running"}:
                        state_str = latest_vjob.status
                    elif latest_vjob.status == "completed":
                        state_str = "completed"
                    elif latest_vjob.status in {"failed", "completed_with_errors", "cancelled", "interrupted"}:
                        state_str = "failed"
                        error_message = latest_vjob.error_message

            if implemented and meta.agent_id == "visual_generation_agent":
                latest_vis = self._db.scalar(
                    select(VisualGenerationJobModel)
                    .order_by(VisualGenerationJobModel.updated_at.desc())
                    .limit(1)
                )
                if latest_vis is not None and (
                    last_run_at is None or latest_vis.updated_at > last_run_at
                ):
                    last_run_at = latest_vis.updated_at
                    if latest_vis.status in {"queued", "running"}:
                        state_str = latest_vis.status
                    elif latest_vis.status == "completed":
                        state_str = "completed"
                    elif latest_vis.status in {"failed", "completed_with_errors", "cancelled", "interrupted"}:
                        state_str = "failed"
                        error_message = latest_vis.error_message

            if implemented and meta.agent_id == "video_editor_agent":
                latest_rjob = self._db.scalar(
                    select(RenderJobModel)
                    .order_by(RenderJobModel.updated_at.desc())
                    .limit(1)
                )
                if latest_rjob is not None and (
                    last_run_at is None or latest_rjob.updated_at > last_run_at
                ):
                    last_run_at = latest_rjob.updated_at
                    if latest_rjob.status in {"queued", "running"}:
                        state_str = latest_rjob.status
                    elif latest_rjob.status == "completed":
                        state_str = "completed"
                    elif latest_rjob.status in {"failed", "cancelled", "interrupted"}:
                        state_str = "failed"
                        error_message = latest_rjob.error_message

            if implemented and meta.agent_id == "thumbnail_agent":
                latest_thumb = self._db.scalar(
                    select(ThumbnailDesignModel)
                    .order_by(ThumbnailDesignModel.updated_at.desc())
                    .limit(1)
                )
                if latest_thumb is not None and (
                    last_run_at is None or latest_thumb.updated_at > last_run_at
                ):
                    last_run_at = latest_thumb.updated_at
                    state_str = "completed" if latest_thumb.status in {"generated", "edited", "exported", "approved"} else "idle"

            if implemented and meta.agent_id == "youtube_uploader_agent":
                latest_yt = self._db.scalar(
                    select(YouTubeUploadJobModel)
                    .order_by(YouTubeUploadJobModel.updated_at.desc())
                    .limit(1)
                )
                if latest_yt is not None and (
                    last_run_at is None or latest_yt.updated_at > last_run_at
                ):
                    last_run_at = latest_yt.updated_at
                    if latest_yt.status in {"queued", "uploading", "processing_thumbnail"}:
                        state_str = "running"
                    elif latest_yt.status == "completed":
                        state_str = "completed"
                    elif latest_yt.status in {"failed", "partial_failure", "interrupted", "cancelled"}:
                        state_str = "failed"
                        error_message = latest_yt.error_message

            try:
                lifecycle_state = AgentLifecycleState(state_str)
            except ValueError:
                lifecycle_state = AgentLifecycleState.IDLE if implemented else AgentLifecycleState.REGISTERED

            agents_out.append(
                AgentStatus(
                    agent_id=AgentId(meta.agent_id),
                    name=meta.name,
                    stage_order=meta.stage_order,
                    description=meta.description,
                    state=lifecycle_state,
                    implemented=implemented,
                    requires_gpu=meta.requires_gpu,
                    planned_phase=meta.planned_phase,
                    capabilities=list(meta.capabilities),
                    last_run_at=last_run_at,
                    error_message=error_message,
                )
            )

        return AgentsListResponse(
            agents=agents_out,
            runtime_connected=bool(rt.connected or rt.provider == RuntimeProvider.LOCAL),
            provider=rt.provider.value,
        )

    def get_task_status(self, task_id: str) -> AgentTaskStatusResponse:
        task = self._db.get(AgentWorkerTaskModel, task_id)
        if task is None:
            raise AppException(
                message=f"Agent task '{task_id}' was not found.",
                code="TASK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return self._serialize_task(task)

    def cancel_task(self, task_id: str) -> AgentTaskStatusResponse:
        task = self._db.get(AgentWorkerTaskModel, task_id)
        if task is None:
            raise AppException(
                message=f"Agent task '{task_id}' was not found.",
                code="TASK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        now = _utcnow()
        task.cancel_requested = True
        if task.status == "queued":
            task.status = "cancelled"
            task.completed_at = now
            task.message = "Cancelled before worker picked up task."
        task.updated_at = now
        self._db.commit()
        return self._serialize_task(task)

    def worker_poll_tasks(self, session_id: str) -> WorkerPendingAgentTasksResponse:
        queued_rows = list(
            self._db.scalars(
                select(AgentWorkerTaskModel)
                .where(
                    AgentWorkerTaskModel.runtime_session_id == session_id,
                    AgentWorkerTaskModel.status == "queued",
                )
                .order_by(AgentWorkerTaskModel.created_at.asc())
                .limit(5)
            ).all()
        )
        cancel_rows = list(
            self._db.scalars(
                select(AgentWorkerTaskModel).where(
                    AgentWorkerTaskModel.runtime_session_id == session_id,
                    AgentWorkerTaskModel.cancel_requested.is_(True),
                    AgentWorkerTaskModel.status == "running",
                )
            ).all()
        )

        items: list[WorkerAgentTaskItem] = []
        now = _utcnow()
        for row in queued_rows:
            if row.task_type not in ALLOWED_WORKER_AGENT_TASKS:
                row.status = "failed"
                row.error_code = "UNSUPPORTED_WORKER_TASK"
                row.error_message = f"Rejected disallowed task type '{row.task_type}'."
                row.completed_at = now
                continue
            row.status = "running"
            row.updated_at = now
            raw_payload = dict(row.payload or {})
            model_defs = list(raw_payload.pop("model_definitions", []) or [])
            fallback_cfgs = list(raw_payload.pop("fallback_configs", []) or [])
            items.append(
                WorkerAgentTaskItem(
                    task_id=row.task_id,
                    project_id=row.project_id,
                    agent_id=row.agent_id,
                    task_type=row.task_type,
                    runtime_session_id=session_id,
                    payload=raw_payload,
                    model_definitions=model_defs,
                    fallback_configs=fallback_cfgs,
                )
            )
        self._db.commit()
        return WorkerPendingAgentTasksResponse(
            session_id=session_id,
            tasks=items,
            cancel_task_ids=[r.task_id for r in cancel_rows],
        )

    def worker_upload_audio(
        self,
        session_id: str,
        task_id: str,
        *,
        filename: str,
        content: bytes,
        role: str,
        audio_format: str,
        sample_rate: int,
        channels: int,
        duration_seconds: float,
        section_id: str | None = None,
        model_id: str | None = None,
        voice_id: str | None = None,
        language: str | None = None,
        source_audio_asset_id: str | None = None,
    ) -> AudioAssetResponse:
        task = self._db.get(AgentWorkerTaskModel, task_id)
        if task is None or task.runtime_session_id != session_id:
            raise AppException(
                message=f"Agent task '{task_id}' not found for active worker session.",
                code="TASK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        payload = dict(task.payload or {})
        voice_svc = VoiceService(self._db, self._settings, runtime_service=self._runtime)
        section_order: int | None = None
        if section_id and isinstance(payload.get("sections"), list):
            for s in payload["sections"]:
                if isinstance(s, dict) and s.get("section_id") == section_id:
                    section_order = int(s.get("section_order") or 1)
                    break

        voice_stage = self._db.scalar(
            select(ProjectStageModel).where(
                ProjectStageModel.project_id == task.project_id,
                ProjectStageModel.stage_name == "Voice",
            )
        )
        audio_model = voice_svc.store_validated_audio_bytes(
            project_id=task.project_id,
            filename=filename,
            content=content,
            role=role,
            audio_format=audio_format,
            sample_rate=sample_rate,
            channels=channels,
            duration_seconds=duration_seconds,
            script_id=payload.get("script_id"),
            voice_job_id=payload.get("job_id"),
            section_id=section_id,
            section_order=section_order,
            model_id=model_id or payload.get("model_id"),
            voice_id=voice_id or payload.get("voice_id"),
            language=language or payload.get("language"),
            source_audio_asset_id=source_audio_asset_id,
            stage_id=voice_stage.stage_id if voice_stage else None,
        )
        self._db.commit()
        return voice_svc.serialize_audio_asset(audio_model)

    def worker_upload_image(
        self,
        session_id: str,
        task_id: str,
        *,
        filename: str,
        content: bytes,
        scene_id: str,
        model_id: str | None = None,
        prompt_used: str = "",
    ) -> SceneAssetResponse:
        task = self._db.get(AgentWorkerTaskModel, task_id)
        if task is None or task.runtime_session_id != session_id:
            raise AppException(
                message=f"Agent task '{task_id}' not found for active worker session.",
                code="TASK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        payload = dict(task.payload or {})
        vis_svc = VisualService(self._db, self._settings, runtime_service=self._runtime)
        scene = vis_svc._require_scene(task.project_id, scene_id or str(payload.get("scene_id") or ""))
        sa = vis_svc.store_validated_image_bytes(
            project_id=task.project_id,
            scene=scene,
            filename=filename,
            content=content,
            is_user_upload=False,
            model_id=model_id or payload.get("model_id"),
            prompt_used=prompt_used or str(payload.get("image_prompt") or ""),
            attempt_id=payload.get("attempt_id"),
            seed_used=payload.get("seed"),
            mark_preferred=True,
        )
        self._db.commit()
        return vis_svc.serialize_scene_asset(sa)

    def worker_upload_video(
        self,
        session_id: str,
        task_id: str,
        *,
        filename: str,
        content: bytes,
        scene_id: str,
        generation_mode: str,
        model_id: str | None = None,
        prompt_used: str = "",
    ) -> SceneAssetResponse:
        task = self._db.get(AgentWorkerTaskModel, task_id)
        if task is None or task.runtime_session_id != session_id:
            raise AppException(
                message=f"Agent task '{task_id}' not found for active worker session.",
                code="TASK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        payload = dict(task.payload or {})
        vis_svc = VisualService(self._db, self._settings, runtime_service=self._runtime)
        scene = vis_svc._require_scene(task.project_id, scene_id or str(payload.get("scene_id") or ""))
        sa = vis_svc.store_validated_video_bytes(
            project_id=task.project_id,
            scene=scene,
            filename=filename,
            content=content,
            generation_mode=generation_mode or str(payload.get("generation_mode") or "image_to_video"),
            model_id=model_id or payload.get("model_id"),
            prompt_used=prompt_used or str(payload.get("video_prompt") or ""),
            attempt_id=payload.get("attempt_id"),
            seed_used=payload.get("seed"),
            mark_preferred=True,
        )
        self._db.commit()
        return vis_svc.serialize_scene_asset(sa)

    def worker_upload_render(
        self,
        session_id: str,
        task_id: str,
        *,
        filename: str,
        content: bytes,
        render_job_id: str,
        upscaled: bool = False,
        font_fallback_used: bool = False,
    ) -> RenderAssetResponse:
        task = self._db.get(AgentWorkerTaskModel, task_id)
        if task is None or task.runtime_session_id != session_id:
            raise AppException(
                message=f"Agent task '{task_id}' not found for active worker session.",
                code="TASK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        payload = dict(task.payload or {})
        rjob_id = render_job_id or str(payload.get("render_job_id") or "")
        rjob = self._db.get(RenderJobModel, rjob_id) if rjob_id else None
        if rjob is None or rjob.project_id != task.project_id:
            raise AppException(
                message=f"Render job '{rjob_id}' not found.",
                code="RENDER_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        ed_svc = EditorService(self._db, self._settings, runtime_service=self._runtime)
        project = ed_svc._require_project(task.project_id)
        ra = ed_svc.store_validated_render_bytes(
            project=project,
            rjob=rjob,
            filename=filename,
            content=content,
            upscaled=upscaled,
            font_fallback_used=font_fallback_used,
        )
        self._db.commit()
        return ed_svc._serialize_render_asset(ra)

    def worker_report_task(
        self,
        session_id: str,
        task_id: str,
        report: WorkerAgentTaskReportRequest,
    ) -> AgentTaskStatusResponse:
        task = self._db.get(AgentWorkerTaskModel, task_id)
        if task is None or task.runtime_session_id != session_id:
            raise AppException(
                message=f"Agent task '{task_id}' not found for active worker session.",
                code="TASK_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        now = _utcnow()
        task.status = report.status
        task.progress_percent = float(report.progress_percent)
        task.message = report.message
        task.error_code = report.error_code
        task.error_message = report.error_message
        if report.result:
            task.result_payload = dict(report.result)
        task.updated_at = now

        if report.status in {"completed", "completed_with_errors", "failed", "cancelled"}:
            task.completed_at = now
            self._apply_terminal_result(task, report)

        self._db.commit()
        return self._serialize_task(task)

    def _apply_terminal_result(
        self,
        task: AgentWorkerTaskModel,
        report: WorkerAgentTaskReportRequest,
    ) -> None:
        payload = dict(task.payload or {})
        result = dict(report.result or {})
        now = _utcnow()

        if task.task_type == "script_generate":
            prod_job_id = payload.get("production_job_id")
            if report.status == "completed" and isinstance(result.get("script"), dict):
                script_svc = ScriptService(self._db, self._settings, runtime_service=self._runtime)
                saved_script = script_svc.apply_worker_script_result(
                    task.project_id,
                    result["script"],
                    target_script_id=payload.get("script_id"),
                    production_job_id=prod_job_id,
                )
                task.result_payload = {"script_id": saved_script.script_id, "script": saved_script.model_dump(mode="json")}
            else:
                if prod_job_id:
                    pjob = self._db.get(ProductionJobModel, prod_job_id)
                    if pjob:
                        pjob.status = (
                            JobStatus.CANCELLED.value
                            if report.status == "cancelled"
                            else JobStatus.FAILED.value
                        )
                        pjob.error_message = report.error_message or report.message
                        pjob.completed_at = now
                stage = self._db.scalar(
                    select(ProjectStageModel).where(
                        ProjectStageModel.project_id == task.project_id,
                        ProjectStageModel.stage_name == "Script",
                    )
                )
                if stage and stage.stage_status != StageStatus.COMPLETED.value:
                    stage.stage_status = StageStatus.FAILED.value

        elif task.task_type == "script_regenerate_section":
            if report.status == "completed" and isinstance(result.get("section"), dict):
                script_svc = ScriptService(self._db, self._settings, runtime_service=self._runtime)
                saved_script = script_svc.apply_worker_section_result(
                    task.project_id,
                    str(payload["script_id"]),
                    result["section"],
                    model_info=result.get("model_info"),
                )
                task.result_payload = {"script_id": saved_script.script_id, "script": saved_script.model_dump(mode="json")}

        elif task.task_type == "voice_generate":
            voice_job_id = str(payload.get("job_id") or "")
            voice_job = self._db.get(VoiceGenerationJobModel, voice_job_id) if voice_job_id else None
            project = self._db.get(ProjectModel, task.project_id)
            if voice_job is None or project is None:
                return

            voice_svc = VoiceService(self._db, self._settings, runtime_service=self._runtime)
            for item in result.get("section_results") or []:
                if not isinstance(item, dict):
                    continue
                sec_id = str(item.get("section_id") or "")
                vsec = self._db.scalar(
                    select(VoiceGenerationSectionModel).where(
                        VoiceGenerationSectionModel.voice_job_id == voice_job_id,
                        VoiceGenerationSectionModel.section_id == sec_id,
                    )
                )
                if vsec is None:
                    continue
                vsec.updated_at = now
                if item.get("success") and isinstance(item.get("uploaded_asset"), dict):
                    vsec.status = "completed"
                    vsec.audio_asset_id = item["uploaded_asset"].get("audio_asset_id")
                    vsec.error_message = None
                else:
                    vsec.status = "failed"
                    vsec.error_message = str(item.get("error_message") or report.error_message or "Failed")

            master_asset = result.get("master_asset")
            if isinstance(master_asset, dict) and master_asset.get("audio_asset_id"):
                voice_job.master_audio_asset_id = str(master_asset["audio_asset_id"])
            elif voice_job.mode == "full_script":
                first_vsec = self._db.scalar(
                    select(VoiceGenerationSectionModel).where(
                        VoiceGenerationSectionModel.voice_job_id == voice_job_id
                    )
                )
                if first_vsec and first_vsec.audio_asset_id:
                    voice_job.master_audio_asset_id = first_vsec.audio_asset_id

            if report.status == "cancelled":
                voice_job.status = "cancelled"
                voice_job.error_message = report.error_message or "Cancelled by user."
                voice_job.completed_at = now
                if voice_job.production_job_id:
                    pjob = self._db.get(ProductionJobModel, voice_job.production_job_id)
                    if pjob:
                        pjob.status = JobStatus.CANCELLED.value
                        pjob.completed_at = now
                        pjob.error_message = voice_job.error_message
            elif report.status == "failed" and not result.get("section_results"):
                voice_job.status = "failed"
                voice_job.error_message = report.error_message or report.message
                voice_job.completed_at = now
                if voice_job.production_job_id:
                    pjob = self._db.get(ProductionJobModel, voice_job.production_job_id)
                    if pjob:
                        pjob.status = JobStatus.FAILED.value
                        pjob.completed_at = now
                        pjob.error_message = voice_job.error_message
            else:
                voice_svc._recompute_voice_job_totals(project, voice_job)

        elif task.task_type in {"image_generate", "video_generate_i2v", "video_generate_t2v"}:
            vis_job_id = str(payload.get("visual_job_id") or "")
            attempt_id = str(payload.get("attempt_id") or "")
            scene_id = str(payload.get("scene_id") or "")
            project = self._db.get(ProjectModel, task.project_id)
            vjob = self._db.get(VisualGenerationJobModel, vis_job_id) if vis_job_id else None
            attempt = self._db.get(VisualGenerationAttemptModel, attempt_id) if attempt_id else None
            scene = self._db.get(VisualSceneModel, scene_id) if scene_id else None
            if project is None or vjob is None or attempt is None or scene is None:
                return

            vis_svc = VisualService(self._db, self._settings, runtime_service=self._runtime)
            outcome_dict = dict(result.get("outcome") or {})
            if not outcome_dict:
                outcome_dict = {
                    "scene_id": scene_id,
                    "stage": "image" if task.task_type == "image_generate" else "video",
                    "success": report.status == "completed",
                    "generation_mode": payload.get("generation_mode") or attempt.generation_mode,
                    "requested_model_id": payload.get("model_id"),
                    "actual_model_id": payload.get("model_id"),
                    "used_fallback": False,
                    "error_code": report.error_code,
                    "error_message": report.error_message or report.message,
                }
            uploaded_sa: SceneAssetModel | None = None
            uploaded = result.get("uploaded_asset")
            if isinstance(uploaded, dict) and uploaded.get("scene_asset_id"):
                uploaded_sa = self._db.get(SceneAssetModel, str(uploaded["scene_asset_id"]))

            vis_svc.apply_attempt_outcome(
                project=project,
                vjob=vjob,
                attempt=attempt,
                scene=scene,
                outcome_dict=outcome_dict,
                uploaded_scene_asset=uploaded_sa,
            )

        elif task.task_type == "editor_render_video":
            rjob_id = str(payload.get("render_job_id") or "")
            attempt_id = str(payload.get("attempt_id") or "")
            ed_svc = EditorService(self._db, self._settings, runtime_service=self._runtime)
            res_dict = dict(result.get("render_result") or {})
            if not res_dict:
                res_dict = {
                    "success": report.status == "completed",
                    "error_code": report.error_code,
                    "error_message": report.error_message or report.message,
                }
            uploaded_ra: RenderAssetModel | None = None
            uploaded = result.get("uploaded_asset")
            if isinstance(uploaded, dict) and uploaded.get("render_asset_id"):
                uploaded_ra = self._db.get(RenderAssetModel, str(uploaded["render_asset_id"]))
            ed_svc.apply_render_outcome(
                render_job_id=rjob_id,
                attempt_id=attempt_id,
                result_dict=res_dict,
                uploaded_render_asset=uploaded_ra,
            )
