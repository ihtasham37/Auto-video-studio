"""Phase 7 Script Generation, Versioning, Editing, Approval, and Checkpoint Service."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import status as http_status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from agents.script_agent import (
    DEFAULT_SCRIPT_FORMATS,
    DEFAULT_SCRIPT_TONES,
    DEFAULT_WRITING_STYLES,
    ScriptAgent,
    ScriptAgentError,
    ScriptGenerationInput,
    ScriptSectionData,
    StructuredScriptOutput,
    TextInferenceBackend,
    count_words,
    estimate_narration_seconds,
)
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.models import (
    AgentWorkerTaskModel,
    ProductionJobModel,
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
    ScriptModel,
    ScriptSectionModel,
    ScriptVersionModel,
)
from app.schemas.project import AssetType, JobStatus, ProjectLifecycleState, StageStatus
from app.schemas.runtime import RuntimeProvider
from app.schemas.script_voice import (
    ScriptApproveRequest,
    ScriptGenerateRequest,
    ScriptListResponse,
    ScriptRegenerateSectionRequest,
    ScriptResponse,
    ScriptRestoreVersionRequest,
    ScriptSectionResponse,
    ScriptTaskDispatchResponse,
    ScriptUpdateRequest,
    ScriptVersionHistoryResponse,
    ScriptVersionResponse,
)
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from app.services.model_service import ModelManagementService
from app.services.runtime_service import RuntimeService
from storage.project_storage import ProjectStorageProvider

logger = get_logger("docustudio.script_service")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ScriptService:
    """Manages structured script generation, editing, version history, and approval."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        storage: ProjectStorageProvider | None = None,
        runtime_service: RuntimeService | None = None,
        text_backend: TextInferenceBackend | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or resolve_project_storage(settings)
        self._runtime = runtime_service or RuntimeService(settings)
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._text_backend = text_backend

    def _require_project(self, project_id: str) -> ProjectModel:
        project = self._db.get(ProjectModel, project_id)
        if project is None:
            raise AppException(
                message=f"Project '{project_id}' was not found.",
                code="PROJECT_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return project

    def _require_script(self, project_id: str, script_id: str) -> ScriptModel:
        script = self._db.get(ScriptModel, script_id)
        if script is None or script.project_id != project_id:
            raise AppException(
                message=f"Script '{script_id}' was not found for project '{project_id}'.",
                code="SCRIPT_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return script

    def _resolve_execution_target(self) -> tuple[str, str]:
        rt = self._runtime.get_runtime_status()
        if rt.connected and rt.active_session_id:
            return "worker", rt.active_session_id
        if rt.provider == RuntimeProvider.LOCAL:
            return "local", "local"
        raise AppException(
            message="Runtime is disconnected. Connect a Colab, Kaggle, or Local GPU runtime before running script generation.",
            code="RUNTIME_NOT_CONNECTED",
            status_code=http_status.HTTP_409_CONFLICT,
        )

    def _serialize_section(self, sec: ScriptSectionModel) -> ScriptSectionResponse:
        return ScriptSectionResponse(
            section_id=sec.section_id,
            script_id=sec.script_id,
            project_id=sec.project_id,
            section_order=int(sec.section_order),
            section_type=sec.section_type,
            section_title=sec.section_title,
            narration_text=sec.narration_text,
            word_count=int(sec.word_count),
            estimated_duration_seconds=float(sec.estimated_duration_seconds),
            created_at=sec.created_at,
            updated_at=sec.updated_at,
        )

    def _serialize_version(self, ver: ScriptVersionModel) -> ScriptVersionResponse:
        return ScriptVersionResponse(
            version_id=ver.version_id,
            script_id=ver.script_id,
            project_id=ver.project_id,
            version_number=int(ver.version_number),
            title=ver.title,
            introduction=ver.introduction,
            conclusion=ver.conclusion,
            full_narration_text=ver.full_narration_text,
            sections_snapshot=list(ver.sections_snapshot or []),
            total_word_count=int(ver.total_word_count),
            estimated_duration_seconds=float(ver.estimated_duration_seconds),
            model_info=dict(ver.model_info or {}),
            generation_settings=dict(ver.generation_settings or {}),
            change_note=ver.change_note,
            is_approved_snapshot=bool(ver.is_approved_snapshot),
            created_at=ver.created_at,
        )

    def serialize_script(self, script: ScriptModel) -> ScriptResponse:
        sections = list(
            self._db.scalars(
                select(ScriptSectionModel)
                .where(ScriptSectionModel.script_id == script.script_id)
                .order_by(ScriptSectionModel.section_order.asc())
            ).all()
        )
        return ScriptResponse(
            script_id=script.script_id,
            project_id=script.project_id,
            title=script.title,
            topic=script.topic,
            language=script.language,
            target_audience=script.target_audience,
            category=script.category,
            writing_style=script.writing_style,
            tone=script.tone,
            script_format=script.script_format,
            target_duration_minutes=int(script.target_duration_minutes),
            estimated_duration_seconds=float(script.estimated_duration_seconds),
            total_word_count=int(script.total_word_count),
            introduction=script.introduction,
            sections=[self._serialize_section(s) for s in sections],
            conclusion=script.conclusion,
            full_narration_text=script.full_narration_text,
            model_info=dict(script.model_info or {}),
            generation_settings=dict(script.generation_settings or {}),
            status=script.status,
            current_version=int(script.current_version),
            approved_version=script.approved_version,
            is_approved=bool(script.is_approved),
            approved_at=script.approved_at,
            asset_id=script.asset_id,
            error_message=script.error_message,
            created_at=script.created_at,
            updated_at=script.updated_at,
        )

    def _get_stage(self, project_id: str, stage_name: str) -> ProjectStageModel | None:
        return self._db.scalar(
            select(ProjectStageModel).where(
                ProjectStageModel.project_id == project_id,
                ProjectStageModel.stage_name == stage_name,
            )
        )

    def _save_script_backup_asset(
        self,
        project: ProjectModel,
        script: ScriptModel,
        sections: list[ScriptSectionModel],
        *,
        stage_id: str | None = None,
    ) -> str:
        payload = {
            "script_id": script.script_id,
            "project_id": project.project_id,
            "title": script.title,
            "topic": script.topic,
            "language": script.language,
            "target_audience": script.target_audience,
            "category": script.category,
            "writing_style": script.writing_style,
            "tone": script.tone,
            "script_format": script.script_format,
            "estimated_duration_seconds": float(script.estimated_duration_seconds),
            "total_word_count": int(script.total_word_count),
            "version": int(script.current_version),
            "is_approved": bool(script.is_approved),
            "introduction": script.introduction,
            "sections": [
                {
                    "section_id": s.section_id,
                    "section_order": int(s.section_order),
                    "section_type": s.section_type,
                    "section_title": s.section_title,
                    "narration_text": s.narration_text,
                    "word_count": int(s.word_count),
                    "estimated_duration_seconds": float(s.estimated_duration_seconds),
                }
                for s in sections
            ],
            "conclusion": script.conclusion,
            "full_narration_text": script.full_narration_text,
            "model_info": dict(script.model_info or {}),
            "generation_settings": dict(script.generation_settings or {}),
            "updated_at": _utcnow().isoformat(),
        }
        raw = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        stored = self._storage.save_asset(
            project_id=project.project_id,
            asset_type=AssetType.SCRIPT.value,
            original_filename=f"{script.script_id}_v{script.current_version}.json",
            content=raw,
            mime_type="application/json",
        )
        asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project.project_id,
            stage_id=stage_id,
            filename=stored.filename,
            asset_type=AssetType.SCRIPT.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type=stored.mime_type,
            checksum=stored.checksum,
            created_at=_utcnow(),
        )
        self._db.add(asset)
        self._db.flush()
        script.asset_id = asset.asset_id
        return asset.asset_id

    def _create_version_snapshot(
        self,
        script: ScriptModel,
        sections: list[ScriptSectionModel],
        *,
        change_note: str,
        is_approved_snapshot: bool = False,
    ) -> ScriptVersionModel:
        ver = ScriptVersionModel(
            version_id=f"ver_{uuid.uuid4().hex[:12]}",
            script_id=script.script_id,
            project_id=script.project_id,
            version_number=int(script.current_version),
            title=script.title,
            introduction=script.introduction,
            conclusion=script.conclusion,
            full_narration_text=script.full_narration_text,
            sections_snapshot=[
                {
                    "section_id": s.section_id,
                    "section_order": int(s.section_order),
                    "section_type": s.section_type,
                    "section_title": s.section_title,
                    "narration_text": s.narration_text,
                    "word_count": int(s.word_count),
                    "estimated_duration_seconds": float(s.estimated_duration_seconds),
                }
                for s in sections
            ],
            total_word_count=int(script.total_word_count),
            estimated_duration_seconds=float(script.estimated_duration_seconds),
            model_info=dict(script.model_info or {}),
            generation_settings=dict(script.generation_settings or {}),
            change_note=change_note[:255],
            is_approved_snapshot=is_approved_snapshot,
            created_at=_utcnow(),
        )
        self._db.add(ver)
        self._db.flush()
        return ver

    def _persist_structured_script(
        self,
        project: ProjectModel,
        structured: StructuredScriptOutput,
        *,
        target_script_id: str | None = None,
        change_note: str = "AI generated script",
    ) -> ScriptModel:
        now = _utcnow()
        existing = (
            self._db.get(ScriptModel, target_script_id)
            if target_script_id
            else None
        )
        if existing is not None and existing.project_id == project.project_id:
            script = existing
            script.title = structured.title
            script.topic = structured.topic
            script.language = structured.language
            script.target_audience = structured.target_audience
            script.category = structured.category
            script.writing_style = structured.writing_style
            script.tone = structured.tone
            script.script_format = structured.script_format
            script.target_duration_minutes = int(structured.target_duration_minutes)
            script.estimated_duration_seconds = float(structured.estimated_duration_seconds)
            script.total_word_count = int(structured.total_word_count)
            script.introduction = structured.introduction
            script.conclusion = structured.conclusion
            script.full_narration_text = structured.full_narration_text
            script.model_info = dict(structured.model_info)
            script.generation_settings = dict(structured.generation_settings)
            script.status = "generated"
            script.current_version = int(script.current_version) + 1
            script.is_approved = False
            script.error_message = None
            script.updated_at = now
            self._db.execute(
                delete(ScriptSectionModel).where(ScriptSectionModel.script_id == script.script_id)
            )
            self._db.flush()
        else:
            script = ScriptModel(
                script_id=target_script_id or structured.script_id,
                project_id=project.project_id,
                title=structured.title,
                topic=structured.topic,
                language=structured.language,
                target_audience=structured.target_audience,
                category=structured.category,
                writing_style=structured.writing_style,
                tone=structured.tone,
                script_format=structured.script_format,
                target_duration_minutes=int(structured.target_duration_minutes),
                estimated_duration_seconds=float(structured.estimated_duration_seconds),
                total_word_count=int(structured.total_word_count),
                introduction=structured.introduction,
                conclusion=structured.conclusion,
                full_narration_text=structured.full_narration_text,
                model_info=dict(structured.model_info),
                generation_settings=dict(structured.generation_settings),
                status="generated",
                current_version=1,
                approved_version=None,
                is_approved=False,
                created_at=now,
                updated_at=now,
            )
            self._db.add(script)
            self._db.flush()

        sec_models: list[ScriptSectionModel] = []
        for sec in structured.sections:
            sec_model = ScriptSectionModel(
                section_id=sec.section_id,
                script_id=script.script_id,
                project_id=project.project_id,
                section_order=int(sec.section_order),
                section_type=sec.section_type,
                section_title=sec.section_title,
                narration_text=sec.narration_text,
                word_count=int(sec.word_count),
                estimated_duration_seconds=float(sec.estimated_duration_seconds),
                created_at=now,
                updated_at=now,
            )
            self._db.add(sec_model)
            sec_models.append(sec_model)
        self._db.flush()

        self._create_version_snapshot(
            script,
            sec_models,
            change_note=change_note,
            is_approved_snapshot=False,
        )

        script_stage = self._get_stage(project.project_id, "Script")
        if script_stage is not None:
            if script_stage.stage_status != StageStatus.COMPLETED.value:
                script_stage.stage_status = StageStatus.RUNNING.value
                script_stage.progress = 85
                if script_stage.started_at is None:
                    script_stage.started_at = now
        self._save_script_backup_asset(
            project,
            script,
            sec_models,
            stage_id=script_stage.stage_id if script_stage else None,
        )

        project.current_stage = "Script"
        project.project_status = ProjectLifecycleState.IN_PROGRESS.value
        project.last_error = None
        project.updated_at = now
        self._db.flush()
        return script

    def _build_worker_model_context(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        custom_defs = [
            m.to_dict()
            for m in model_svc._registry.list_models()
            if not m.is_builtin
        ]
        fallbacks = [
            cfg.to_dict()
            for cfg in model_svc._fallback.list_configs()
        ]
        return custom_defs, fallbacks

    def generate_script(
        self,
        project_id: str,
        payload: ScriptGenerateRequest,
        *,
        target_script_id: str | None = None,
    ) -> ScriptTaskDispatchResponse:
        project = self._require_project(project_id)
        req_input = ScriptGenerationInput(
            project_id=project_id,
            topic=payload.topic,
            title=payload.title,
            language=payload.language,
            target_audience=payload.target_audience,
            category=payload.category,
            target_duration_minutes=payload.target_duration_minutes,
            writing_style=payload.writing_style,
            tone=payload.tone,
            script_format=payload.script_format,
            additional_instructions=payload.additional_instructions,
            include_cta=payload.include_cta,
            model_id=payload.model_id,
            allow_fallback=payload.allow_fallback,
        )
        try:
            req_input.validate()
        except ScriptAgentError as exc:
            raise AppException(
                message=exc.message,
                code=exc.code,
                status_code=http_status.HTTP_400_BAD_REQUEST,
            ) from exc

        target, session_id = self._resolve_execution_target()
        now = _utcnow()
        script_stage = self._get_stage(project_id, "Script")
        if script_stage is not None:
            script_stage.stage_status = StageStatus.RUNNING.value
            script_stage.progress = max(int(script_stage.progress), 10)
            if script_stage.started_at is None:
                script_stage.started_at = now

        job = ProductionJobModel(
            job_id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            job_type="script_generation",
            status=JobStatus.QUEUED.value if target == "worker" else JobStatus.RUNNING.value,
            progress=10,
            current_stage="Script",
            runtime_session_id=session_id if target == "worker" else None,
            started_at=now,
        )
        self._db.add(job)

        if target == "worker":
            model_defs, fallback_cfgs = self._build_worker_model_context()
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                agent_id="script_agent",
                task_type="script_generate",
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    **payload.model_dump(),
                    "script_id": target_script_id,
                    "production_job_id": job.job_id,
                    "model_definitions": model_defs,
                    "fallback_configs": fallback_cfgs,
                },
                message="Queued script generation on connected GPU runtime.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            project.project_status = ProjectLifecycleState.IN_PROGRESS.value
            project.current_stage = "Script"
            project.updated_at = now
            self._db.commit()
            return ScriptTaskDispatchResponse(
                script_id=target_script_id,
                task_id=task.task_id,
                status="queued",
                execution_target="worker",
                message="Script generation task queued for connected GPU worker.",
            )

        # Local execution path
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt = self._runtime.get_runtime_status()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        agent = ScriptAgent(text_backend=self._text_backend)
        try:
            structured = agent.generate_script(
                req_input,
                registry=model_svc._registry,
                cache_manager=model_svc._cache_mgr,
                lifecycle_manager=model_svc._lifecycle,
                hardware=hw,
                compatibility=model_svc._compat,
                fallback_manager=model_svc._fallback,
                runtime_session_id=session_id,
                script_id=target_script_id,
                unload_after=payload.unload_after,
            )
        except ScriptAgentError as exc:
            job.status = JobStatus.FAILED.value
            job.error_message = exc.message
            job.completed_at = _utcnow()
            if script_stage is not None:
                script_stage.stage_status = StageStatus.FAILED.value
            self._db.commit()
            status_code = (
                http_status.HTTP_409_CONFLICT
                if exc.code in {"NO_COMPATIBLE_TEXT_MODEL", "MODEL_NOT_DOWNLOADED"}
                else http_status.HTTP_422_UNPROCESSABLE_ENTITY
            )
            raise AppException(message=exc.message, code=exc.code, status_code=status_code) from exc
        except Exception as exc:
            job.status = JobStatus.FAILED.value
            job.error_message = str(exc)
            job.completed_at = _utcnow()
            self._db.commit()
            raise AppException(
                message=f"Script generation failed: {exc}",
                code="SCRIPT_GENERATION_FAILED",
                status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            ) from exc

        script = self._persist_structured_script(
            project,
            structured,
            target_script_id=target_script_id,
            change_note="Regenerated full script" if target_script_id else "Initial generated script",
        )
        job.status = JobStatus.COMPLETED.value
        job.progress = 100
        job.completed_at = _utcnow()
        self._db.commit()
        return ScriptTaskDispatchResponse(
            script_id=script.script_id,
            task_id=None,
            status="completed",
            execution_target="local",
            message=f"Generated structured script '{script.title}'.",
            script=self.serialize_script(script),
        )

    def apply_worker_script_result(
        self,
        project_id: str,
        script_dict: dict[str, Any],
        *,
        target_script_id: str | None = None,
        production_job_id: str | None = None,
    ) -> ScriptResponse:
        project = self._require_project(project_id)
        sections = [
            ScriptSectionData.from_dict(s, tone=str(script_dict.get("tone") or "Professional"))
            for s in (script_dict.get("sections") or [])
        ]
        structured = StructuredScriptOutput(
            script_id=str(script_dict.get("script_id") or target_script_id or f"scr_{uuid.uuid4().hex[:12]}"),
            project_id=project_id,
            title=str(script_dict.get("title") or "Untitled Script"),
            topic=str(script_dict.get("topic") or ""),
            language=str(script_dict.get("language") or "en"),
            target_audience=str(script_dict.get("target_audience") or "General audience"),
            category=str(script_dict.get("category") or "Documentary"),
            writing_style=str(script_dict.get("writing_style") or "Analytical Documentary"),
            tone=str(script_dict.get("tone") or "Professional"),
            script_format=str(script_dict.get("script_format") or "Documentary"),
            target_duration_minutes=int(script_dict.get("target_duration_minutes") or 8),
            estimated_duration_seconds=float(script_dict.get("estimated_duration_seconds") or 0.0),
            total_word_count=int(script_dict.get("total_word_count") or 0),
            introduction=str(script_dict.get("introduction") or ""),
            sections=sections,
            conclusion=str(script_dict.get("conclusion") or ""),
            full_narration_text=str(script_dict.get("full_narration_text") or ""),
            model_info=dict(script_dict.get("model_info") or {}),
            generation_settings=dict(script_dict.get("generation_settings") or {}),
        )
        structured.recalculate_and_validate()
        script = self._persist_structured_script(
            project,
            structured,
            target_script_id=target_script_id or structured.script_id,
            change_note="Regenerated full script on GPU worker" if target_script_id else "Generated on GPU worker",
        )
        if production_job_id:
            job = self._db.get(ProductionJobModel, production_job_id)
            if job is not None:
                job.status = JobStatus.COMPLETED.value
                job.progress = 100
                job.completed_at = _utcnow()
        self._db.commit()
        return self.serialize_script(script)

    def list_project_scripts(self, project_id: str) -> ScriptListResponse:
        self._require_project(project_id)
        rows = list(
            self._db.scalars(
                select(ScriptModel)
                .where(ScriptModel.project_id == project_id)
                .order_by(ScriptModel.updated_at.desc())
            ).all()
        )
        return ScriptListResponse(
            project_id=project_id,
            scripts=[self.serialize_script(r) for r in rows],
            formats=list(DEFAULT_SCRIPT_FORMATS),
            tones=list(DEFAULT_SCRIPT_TONES),
            writing_styles=list(DEFAULT_WRITING_STYLES),
        )

    def get_script(self, project_id: str, script_id: str) -> ScriptResponse:
        script = self._require_script(project_id, script_id)
        return self.serialize_script(script)

    def update_script(
        self,
        project_id: str,
        script_id: str,
        payload: ScriptUpdateRequest,
    ) -> ScriptResponse:
        project = self._require_project(project_id)
        script = self._require_script(project_id, script_id)
        now = _utcnow()

        if payload.title is not None:
            script.title = payload.title.strip()
        if payload.introduction is not None:
            script.introduction = payload.introduction.strip()
        if payload.conclusion is not None:
            script.conclusion = payload.conclusion.strip()

        if payload.sections is not None:
            if not payload.sections:
                raise AppException(
                    message="Script must retain at least one section.",
                    code="EMPTY_NARRATION",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )
            self._db.execute(
                delete(ScriptSectionModel).where(ScriptSectionModel.script_id == script_id)
            )
            self._db.flush()
            ordered_items = sorted(payload.sections, key=lambda s: s.section_order)
            for idx, item in enumerate(ordered_items, start=1):
                narration = item.narration_text.strip()
                if not narration:
                    raise AppException(
                        message=f"Section {idx} narration text must not be empty.",
                        code="EMPTY_NARRATION",
                        status_code=http_status.HTTP_400_BAD_REQUEST,
                    )
                self._db.add(
                    ScriptSectionModel(
                        section_id=item.section_id or f"sec_{uuid.uuid4().hex[:10]}",
                        script_id=script_id,
                        project_id=project_id,
                        section_order=idx,
                        section_type=item.section_type or "body",
                        section_title=item.section_title.strip(),
                        narration_text=narration,
                        word_count=count_words(narration),
                        estimated_duration_seconds=estimate_narration_seconds(
                            narration, tone=script.tone
                        ),
                        created_at=now,
                        updated_at=now,
                    )
                )
            self._db.flush()

        sections = list(
            self._db.scalars(
                select(ScriptSectionModel)
                .where(ScriptSectionModel.script_id == script_id)
                .order_by(ScriptSectionModel.section_order.asc())
            ).all()
        )
        parts: list[str] = []
        if script.introduction.strip():
            parts.append(script.introduction.strip())
        for sec in sections:
            parts.append(sec.narration_text.strip())
        if script.conclusion.strip():
            parts.append(script.conclusion.strip())

        full_text = "\n\n".join(parts).strip()
        if not full_text:
            raise AppException(
                message="Final narration text must not be empty.",
                code="EMPTY_NARRATION",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        script.full_narration_text = full_text
        script.total_word_count = count_words(full_text)
        script.estimated_duration_seconds = estimate_narration_seconds(full_text, tone=script.tone)
        script.current_version = int(script.current_version) + 1
        script.is_approved = False
        script.status = "edited"
        script.updated_at = now

        # Always preserve prior versions; append an immutable new version snapshot
        self._create_version_snapshot(
            script,
            sections,
            change_note=payload.change_note.strip() or "Manual script edit",
            is_approved_snapshot=False,
        )
        script_stage = self._get_stage(project_id, "Script")
        self._save_script_backup_asset(
            project,
            script,
            sections,
            stage_id=script_stage.stage_id if script_stage else None,
        )
        project.updated_at = now
        self._db.commit()
        return self.serialize_script(script)

    def regenerate_full_script(
        self,
        project_id: str,
        script_id: str,
        payload: ScriptGenerateRequest | None = None,
    ) -> ScriptTaskDispatchResponse:
        script = self._require_script(project_id, script_id)
        settings = dict(script.generation_settings or {})
        req = payload or ScriptGenerateRequest(
            topic=script.topic,
            title=script.title,
            language=script.language,
            target_audience=script.target_audience,
            category=script.category,
            target_duration_minutes=int(script.target_duration_minutes),
            writing_style=script.writing_style,
            tone=script.tone,
            script_format=script.script_format,
            additional_instructions=str(settings.get("additional_instructions") or ""),
            include_cta=bool(settings.get("include_cta", True)),
            model_id=settings.get("requested_model_id"),
            allow_fallback=bool(settings.get("allow_fallback", True)),
        )
        return self.generate_script(project_id, req, target_script_id=script_id)

    def regenerate_section(
        self,
        project_id: str,
        script_id: str,
        section_id: str,
        payload: ScriptRegenerateSectionRequest,
    ) -> ScriptTaskDispatchResponse:
        project = self._require_project(project_id)
        script = self._require_script(project_id, script_id)
        sec_model = self._db.get(ScriptSectionModel, section_id)
        if sec_model is None or sec_model.script_id != script_id:
            raise AppException(
                message=f"Section '{section_id}' was not found on script '{script_id}'.",
                code="SECTION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        target, session_id = self._resolve_execution_target()
        now = _utcnow()

        if target == "worker":
            model_defs, fallback_cfgs = self._build_worker_model_context()
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                agent_id="script_agent",
                task_type="script_regenerate_section",
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    "script_id": script_id,
                    "script_title": script.title,
                    "topic": script.topic,
                    "language": script.language,
                    "writing_style": script.writing_style,
                    "tone": script.tone,
                    "instructions": payload.instructions,
                    "model_id": payload.model_id,
                    "allow_fallback": payload.allow_fallback,
                    "section": {
                        "section_id": sec_model.section_id,
                        "section_title": sec_model.section_title,
                        "narration_text": sec_model.narration_text,
                        "section_order": int(sec_model.section_order),
                        "section_type": sec_model.section_type,
                    },
                    "model_definitions": model_defs,
                    "fallback_configs": fallback_cfgs,
                },
                message=f"Queued regeneration for section '{sec_model.section_title}'.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            self._db.commit()
            return ScriptTaskDispatchResponse(
                script_id=script_id,
                task_id=task.task_id,
                status="queued",
                execution_target="worker",
                message=f"Section regeneration queued for '{sec_model.section_title}'.",
            )

        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt = self._runtime.get_runtime_status()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        agent = ScriptAgent(text_backend=self._text_backend)
        sec_data = ScriptSectionData(
            section_id=sec_model.section_id,
            section_title=sec_model.section_title,
            narration_text=sec_model.narration_text,
            section_order=int(sec_model.section_order),
            section_type=sec_model.section_type,
        )
        try:
            updated_sec, model_info = agent.regenerate_section(
                script_title=script.title,
                topic=script.topic,
                language=script.language,
                writing_style=script.writing_style,
                tone=script.tone,
                section=sec_data,
                instructions=payload.instructions,
                registry=model_svc._registry,
                cache_manager=model_svc._cache_mgr,
                lifecycle_manager=model_svc._lifecycle,
                hardware=hw,
                requested_model_id=payload.model_id,
                allow_fallback=payload.allow_fallback,
                fallback_manager=model_svc._fallback,
                runtime_session_id=session_id,
            )
        except ScriptAgentError as exc:
            status_code = (
                http_status.HTTP_409_CONFLICT
                if exc.code in {"NO_COMPATIBLE_TEXT_MODEL", "MODEL_NOT_DOWNLOADED"}
                else http_status.HTTP_422_UNPROCESSABLE_ENTITY
            )
            raise AppException(message=exc.message, code=exc.code, status_code=status_code) from exc

        updated_resp = self.apply_worker_section_result(
            project_id,
            script_id,
            updated_sec.to_dict(),
            model_info=model_info.to_dict(),
        )
        return ScriptTaskDispatchResponse(
            script_id=script_id,
            task_id=None,
            status="completed",
            execution_target="local",
            message=f"Regenerated section '{updated_sec.section_title}'.",
            script=updated_resp,
        )

    def apply_worker_section_result(
        self,
        project_id: str,
        script_id: str,
        section_dict: dict[str, Any],
        *,
        model_info: dict[str, Any] | None = None,
    ) -> ScriptResponse:
        project = self._require_project(project_id)
        script = self._require_script(project_id, script_id)
        sec_id = str(section_dict.get("section_id") or "")
        sec_model = self._db.get(ScriptSectionModel, sec_id)
        if sec_model is None or sec_model.script_id != script_id:
            raise AppException(
                message=f"Section '{sec_id}' not found.",
                code="SECTION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        now = _utcnow()
        sec_model.section_title = str(section_dict.get("section_title") or sec_model.section_title).strip()
        sec_model.narration_text = str(section_dict.get("narration_text") or "").strip()
        sec_model.word_count = count_words(sec_model.narration_text)
        sec_model.estimated_duration_seconds = estimate_narration_seconds(
            sec_model.narration_text,
            tone=script.tone,
        )
        sec_model.updated_at = now
        self._db.flush()

        sections = list(
            self._db.scalars(
                select(ScriptSectionModel)
                .where(ScriptSectionModel.script_id == script_id)
                .order_by(ScriptSectionModel.section_order.asc())
            ).all()
        )
        parts = [p for p in [script.introduction.strip(), *(s.narration_text for s in sections), script.conclusion.strip()] if p]
        full_text = "\n\n".join(parts).strip()
        script.full_narration_text = full_text
        script.total_word_count = count_words(full_text)
        script.estimated_duration_seconds = estimate_narration_seconds(full_text, tone=script.tone)
        if model_info:
            script.model_info = dict(model_info)
        script.current_version = int(script.current_version) + 1
        script.is_approved = False
        script.status = "edited"
        script.updated_at = now

        self._create_version_snapshot(
            script,
            sections,
            change_note=f"Regenerated section {sec_model.section_order}: {sec_model.section_title}",
            is_approved_snapshot=False,
        )
        script_stage = self._get_stage(project_id, "Script")
        self._save_script_backup_asset(
            project,
            script,
            sections,
            stage_id=script_stage.stage_id if script_stage else None,
        )
        project.updated_at = now
        self._db.commit()
        return self.serialize_script(script)

    def approve_script(
        self,
        project_id: str,
        script_id: str,
        payload: ScriptApproveRequest | None = None,
    ) -> ScriptResponse:
        project = self._require_project(project_id)
        script = self._require_script(project_id, script_id)
        sections = list(
            self._db.scalars(
                select(ScriptSectionModel)
                .where(ScriptSectionModel.script_id == script_id)
                .order_by(ScriptSectionModel.section_order.asc())
            ).all()
        )
        if not sections or not script.full_narration_text.strip():
            raise AppException(
                message="Cannot approve an empty script without narration sections.",
                code="EMPTY_NARRATION",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        now = _utcnow()
        script.is_approved = True
        script.approved_version = int(script.current_version)
        script.approved_at = now
        script.status = "approved"
        script.updated_at = now

        current_ver = self._db.scalar(
            select(ScriptVersionModel).where(
                ScriptVersionModel.script_id == script_id,
                ScriptVersionModel.version_number == int(script.current_version),
            )
        )
        if current_ver is not None:
            current_ver.is_approved_snapshot = True
            if payload and payload.change_note:
                current_ver.change_note = payload.change_note[:255]

        # Advance stages: mark Research (if still pending) & Script completed
        all_stages = list(
            self._db.scalars(
                select(ProjectStageModel)
                .where(ProjectStageModel.project_id == project_id)
                .order_by(ProjectStageModel.stage_order.asc())
            ).all()
        )
        script_stage = None
        for st in all_stages:
            if st.stage_name in {"Research", "Script"}:
                st.stage_status = StageStatus.COMPLETED.value
                st.progress = 100
                if st.started_at is None:
                    st.started_at = now
                if st.completed_at is None:
                    st.completed_at = now
                if st.stage_name == "Script":
                    script_stage = st

        completed_count = len([st for st in all_stages if st.stage_status == StageStatus.COMPLETED.value])
        project.progress = max(int(project.progress), int(round((completed_count / max(len(all_stages), 1)) * 100)))
        project.current_stage = "Voice"
        project.project_status = ProjectLifecycleState.RECOVERABLE.value
        project.updated_at = now

        self._save_script_backup_asset(
            project,
            script,
            sections,
            stage_id=script_stage.stage_id if script_stage else None,
        )
        if project.auto_checkpoint_recovery:
            self._checkpoints.create_checkpoint(
                project,
                checkpoint_name=f"Script Approved · v{script.current_version}",
                stage_name="Script",
                progress_override=int(project.progress),
                automatic=True,
            )

        self._db.commit()
        return self.serialize_script(script)

    def get_version_history(
        self,
        project_id: str,
        script_id: str,
    ) -> ScriptVersionHistoryResponse:
        script = self._require_script(project_id, script_id)
        versions = list(
            self._db.scalars(
                select(ScriptVersionModel)
                .where(ScriptVersionModel.script_id == script_id)
                .order_by(ScriptVersionModel.version_number.desc())
            ).all()
        )
        return ScriptVersionHistoryResponse(
            script_id=script_id,
            project_id=project_id,
            current_version=int(script.current_version),
            approved_version=script.approved_version,
            versions=[self._serialize_version(v) for v in versions],
        )

    def restore_version(
        self,
        project_id: str,
        script_id: str,
        version_number: int,
        payload: ScriptRestoreVersionRequest | None = None,
    ) -> ScriptResponse:
        project = self._require_project(project_id)
        script = self._require_script(project_id, script_id)
        ver = self._db.scalar(
            select(ScriptVersionModel).where(
                ScriptVersionModel.script_id == script_id,
                ScriptVersionModel.version_number == version_number,
            )
        )
        if ver is None:
            raise AppException(
                message=f"Version v{version_number} was not found for script '{script_id}'.",
                code="SCRIPT_VERSION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        now = _utcnow()
        self._db.execute(
            delete(ScriptSectionModel).where(ScriptSectionModel.script_id == script_id)
        )
        self._db.flush()

        new_sections: list[ScriptSectionModel] = []
        for idx, raw_sec in enumerate(ver.sections_snapshot or [], start=1):
            narration = str(raw_sec.get("narration_text") or "").strip()
            sec_model = ScriptSectionModel(
                section_id=str(raw_sec.get("section_id") or f"sec_{uuid.uuid4().hex[:10]}"),
                script_id=script_id,
                project_id=project_id,
                section_order=int(raw_sec.get("section_order") or idx),
                section_type=str(raw_sec.get("section_type") or "body"),
                section_title=str(raw_sec.get("section_title") or f"Section {idx}"),
                narration_text=narration,
                word_count=count_words(narration),
                estimated_duration_seconds=estimate_narration_seconds(
                    narration, tone=script.tone
                ),
                created_at=now,
                updated_at=now,
            )
            self._db.add(sec_model)
            new_sections.append(sec_model)
        self._db.flush()

        script.title = ver.title
        script.introduction = ver.introduction
        script.conclusion = ver.conclusion
        script.full_narration_text = ver.full_narration_text
        script.total_word_count = int(ver.total_word_count)
        script.estimated_duration_seconds = float(ver.estimated_duration_seconds)
        script.model_info = dict(ver.model_info or script.model_info or {})
        script.current_version = int(script.current_version) + 1
        script.is_approved = False
        script.status = "restored"
        script.updated_at = now

        note = (
            payload.change_note.strip()
            if payload and payload.change_note
            else f"Restored from v{version_number}"
        )
        self._create_version_snapshot(
            script,
            new_sections,
            change_note=note,
            is_approved_snapshot=False,
        )
        script_stage = self._get_stage(project_id, "Script")
        self._save_script_backup_asset(
            project,
            script,
            new_sections,
            stage_id=script_stage.stage_id if script_stage else None,
        )
        project.updated_at = now
        self._db.commit()
        return self.serialize_script(script)
