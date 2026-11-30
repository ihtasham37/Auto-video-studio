"""Backend Phase 11 Workflow Orchestration & Monitoring Service."""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.workflow_orchestrator import (
    ACTIVE_WORKFLOW_STATES,
    ApprovalDecisionType,
    FailureCategory,
    ProgressSource,
    RecoveryTriagePlan,
    STAGE_TO_PROJECT_STAGE,
    StageExecutionOutcome,
    StageSpec,
    StageState,
    StageType,
    TERMINAL_WORKFLOW_STATES,
    WorkflowDefinitionSpec,
    WorkflowEngine,
    WorkflowState,
    sanitize_event_data,
    sanitize_text,
)
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.base import get_session_factory
from app.db.models import (
    AgentWorkerTaskModel,
    AudioAssetModel,
    ProjectModel,
    ProjectStageModel,
    RenderAssetModel,
    RenderJobModel,
    SceneAssetModel,
    ScriptModel,
    ThumbnailDesignModel,
    VisualGenerationJobModel,
    VisualSceneModel,
    VoiceGenerationJobModel,
    WorkflowApprovalModel,
    WorkflowAttemptModel,
    WorkflowCheckpointReferenceModel,
    WorkflowDefinitionModel,
    WorkflowDefinitionVersionModel,
    WorkflowDependencyModel,
    WorkflowEventModel,
    WorkflowExecutionModel,
    WorkflowStageExecutionModel,
    YouTubeAccountConnectionModel,
    YouTubeMetadataModel,
    YouTubeUploadJobModel,
)
from agents.visual_agent.schemas import VisualGenerationMode
from agents.voice_agent.schemas import AudioGenerationMode
from app.schemas.editor import RenderStartRequest, TimelineBuildRequest
from app.schemas.project import ProjectLifecycleState, StageStatus
from app.schemas.script_voice import (
    ScriptApproveRequest,
    ScriptGenerateRequest,
    VoiceGenerateRequest,
)
from app.schemas.thumbnail import ThumbnailExportRequest, ThumbnailGenerateRequest
from app.schemas.visual import (
    VisualBatchGenerateRequest,
    VisualPlanApproveRequest,
    VisualScenePlanRequest,
)
from app.schemas.workflow import (
    MonitoringOverviewResponse,
    MonitoringResourcesResponse,
    WorkflowApprovalDecisionRequest,
    WorkflowApprovalResponse,
    WorkflowAttemptResponse,
    WorkflowCheckpointRefResponse,
    WorkflowDefinitionCreateRequest,
    WorkflowDefinitionResponse,
    WorkflowDependencyEdgeResponse,
    WorkflowEventResponse,
    WorkflowExecutionResponse,
    WorkflowStageConfigSchema,
    WorkflowStageExecutionResponse,
    WorkflowStageSkipRequest,
    WorkflowStartRequest,
    WorkflowStatusSummaryResponse,
    WorkflowTemplateResponse,
    WorkflowValidateRequest,
    WorkflowValidationResponse,
)
from app.schemas.youtube import (
    YouTubeMetadataGenerateRequest,
    YouTubePublishConfirmRequest,
    YouTubePublishPrepareRequest,
)
from app.services.agent_worker_service import AgentWorkerService
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from app.services.editor_service import EditorService
from app.services.model_service import ModelManagementService
from app.services.runtime_service import RuntimeService
from app.services.script_service import ScriptService
from app.services.thumbnail_service import ThumbnailService
from app.services.visual_service import VisualService
from app.services.voice_service import VoiceService
from app.services.youtube_service import YouTubeService
from storage.project_storage import ProjectStorageProvider

logger = get_logger("docustudio.workflows")

_RUNNER_LOCK = threading.Lock()
_ACTIVE_WORKFLOW_RUNNERS: dict[str, threading.Thread] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowService:
    """Persistent workflow orchestration, monitoring, resource scheduling, and recovery service."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        runtime_service: RuntimeService | None = None,
        storage: ProjectStorageProvider | None = None,
        poll_interval_seconds: float = 1.0,
    ) -> None:
        self._db = db
        self._settings = settings
        self._runtime = runtime_service or RuntimeService(settings)
        self._storage = storage or resolve_project_storage(settings)
        self._engine = WorkflowEngine()
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._poll_interval = max(0.05, float(poll_interval_seconds))

    # ------------------------------------------------------------------
    # Serialization & helpers
    # ------------------------------------------------------------------

    def _require_project(self, project_id: str) -> ProjectModel:
        project = self._db.get(ProjectModel, project_id)
        if project is None:
            raise AppException(
                message=f"Project '{project_id}' was not found.",
                code="PROJECT_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return project

    def _require_execution(self, workflow_id: str) -> WorkflowExecutionModel:
        row = self._db.get(WorkflowExecutionModel, workflow_id)
        if row is None:
            raise AppException(
                message=f"Workflow execution '{workflow_id}' was not found.",
                code="WORKFLOW_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return row

    def _require_stage(self, workflow_id: str, stage_id: str) -> WorkflowStageExecutionModel:
        stage = self._db.get(WorkflowStageExecutionModel, stage_id)
        if stage is None or stage.workflow_id != workflow_id:
            raise AppException(
                message=f"Workflow stage '{stage_id}' was not found in workflow '{workflow_id}'.",
                code="WORKFLOW_STAGE_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return stage

    def _require_approval(self, approval_id: str) -> WorkflowApprovalModel:
        row = self._db.get(WorkflowApprovalModel, approval_id)
        if row is None:
            raise AppException(
                message=f"Approval request '{approval_id}' was not found.",
                code="APPROVAL_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return row

    def _serialize_definition(self, row: WorkflowDefinitionModel) -> WorkflowDefinitionResponse:
        return WorkflowDefinitionResponse(
            definition_id=row.definition_id,
            project_id=row.project_id,
            name=row.name,
            description=row.description,
            template_key=row.template_key,
            is_builtin=bool(row.is_builtin),
            current_version=int(row.current_version),
            max_parallel_tasks=int(row.max_parallel_tasks),
            stop_on_failure=bool(row.stop_on_failure),
            auto_checkpoint_between_stages=bool(row.auto_checkpoint_between_stages),
            definition_json=dict(row.definition_json or {}),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _serialize_stage(self, row: WorkflowStageExecutionModel) -> WorkflowStageExecutionResponse:
        return WorkflowStageExecutionResponse(
            stage_id=row.stage_id,
            workflow_id=row.workflow_id,
            project_id=row.project_id,
            stage_type=row.stage_type,
            display_name=row.display_name,
            agent_id=row.agent_id,
            stage_order=int(row.stage_order),
            batch_index=int(row.batch_index),
            status=row.status,
            optional=bool(row.optional),
            requires_gpu=bool(row.requires_gpu),
            estimated_vram_mb=int(row.estimated_vram_mb),
            approval_required=bool(row.approval_required),
            progress_percent=float(row.progress_percent),
            progress_source=row.progress_source,
            retry_count=int(row.retry_count),
            max_retries=int(row.max_retries),
            stage_config=dict(row.stage_config_json or {}),
            output_summary=dict(row.output_summary_json or {}),
            artifact_ids=list(row.artifact_ids or []),
            linked_job_id=row.linked_job_id,
            runtime_session_id=row.runtime_session_id,
            error_category=row.error_category,
            error_code=row.error_code,
            error_message=row.error_message,
            started_at=row.started_at,
            completed_at=row.completed_at,
            updated_at=row.updated_at,
        )

    def _serialize_approval(self, row: WorkflowApprovalModel) -> WorkflowApprovalResponse:
        return WorkflowApprovalResponse(
            approval_id=row.approval_id,
            workflow_id=row.workflow_id,
            stage_id=row.stage_id,
            project_id=row.project_id,
            stage_type=row.stage_type,
            status=row.status,
            prompt_message=row.prompt_message,
            artifact_snapshot=dict(row.artifact_snapshot_json or {}),
            decision_notes=row.decision_notes,
            decided_by=row.decided_by,
            requested_at=row.requested_at,
            decided_at=row.decided_at,
        )

    def _serialize_event(self, row: WorkflowEventModel) -> WorkflowEventResponse:
        return WorkflowEventResponse(
            event_id=row.event_id,
            workflow_id=row.workflow_id,
            project_id=row.project_id,
            stage_id=row.stage_id,
            stage_type=row.stage_type,
            event_type=row.event_type,
            severity=row.severity,
            message=row.message,
            metadata=dict(row.metadata_json or {}),
            created_at=row.created_at,
        )

    def _serialize_attempt(self, row: WorkflowAttemptModel) -> WorkflowAttemptResponse:
        return WorkflowAttemptResponse(
            attempt_id=row.attempt_id,
            workflow_id=row.workflow_id,
            stage_id=row.stage_id,
            stage_type=row.stage_type,
            attempt_number=int(row.attempt_number),
            status=row.status,
            execution_target=row.execution_target,
            runtime_session_id=row.runtime_session_id,
            gpu_index=row.gpu_index,
            failure_category=row.failure_category,
            error_code=row.error_code,
            error_message=row.error_message,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )

    def _serialize_execution(self, row: WorkflowExecutionModel) -> WorkflowExecutionResponse:
        stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel)
                .where(WorkflowStageExecutionModel.workflow_id == row.workflow_id)
                .order_by(WorkflowStageExecutionModel.stage_order.asc())
            ).all()
        )
        deps = list(
            self._db.scalars(
                select(WorkflowDependencyModel).where(WorkflowDependencyModel.workflow_id == row.workflow_id)
            ).all()
        )
        approvals = list(
            self._db.scalars(
                select(WorkflowApprovalModel)
                .where(WorkflowApprovalModel.workflow_id == row.workflow_id)
                .order_by(WorkflowApprovalModel.requested_at.desc())
            ).all()
        )
        refs = list(
            self._db.scalars(
                select(WorkflowCheckpointReferenceModel)
                .where(WorkflowCheckpointReferenceModel.workflow_id == row.workflow_id)
                .order_by(WorkflowCheckpointReferenceModel.created_at.desc())
            ).all()
        )
        return WorkflowExecutionResponse(
            workflow_id=row.workflow_id,
            project_id=row.project_id,
            definition_id=row.definition_id,
            template_key=row.template_key,
            name=row.name,
            status=row.status,
            progress_percent=float(row.progress_percent),
            progress_source=row.progress_source,
            current_stage_type=row.current_stage_type,
            max_parallel_tasks=int(row.max_parallel_tasks),
            stop_on_failure=bool(row.stop_on_failure),
            auto_checkpoint_between_stages=bool(row.auto_checkpoint_between_stages),
            pause_requested=bool(row.pause_requested),
            cancel_requested=bool(row.cancel_requested),
            runtime_session_id=row.runtime_session_id,
            execution_plan=dict(row.execution_plan_json or {}),
            resource_snapshot=dict(row.resource_snapshot_json or {}),
            error_category=row.error_category,
            error_message=row.error_message,
            started_at=row.started_at,
            paused_at=row.paused_at,
            completed_at=row.completed_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            stages=[self._serialize_stage(s) for s in stages],
            dependencies=[
                WorkflowDependencyEdgeResponse(
                    stage_type=d.stage_type,
                    depends_on_stage_type=d.depends_on_stage_type,
                )
                for d in deps
            ],
            approvals=[self._serialize_approval(a) for a in approvals],
            checkpoint_refs=[
                WorkflowCheckpointRefResponse(
                    ref_id=r.ref_id,
                    checkpoint_id=r.checkpoint_id,
                    stage_type=r.stage_type,
                    workflow_state=r.workflow_state,
                    created_at=r.created_at,
                )
                for r in refs
            ],
        )

    def _record_event(
        self,
        *,
        workflow_id: str,
        project_id: str,
        event_type: str,
        message: str,
        severity: str = "info",
        stage_id: str | None = None,
        stage_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> WorkflowEventModel:
        ev = self._engine.event_manager.build_event(
            event_type=event_type,
            message=message,
            severity=severity,
            stage_id=stage_id,
            stage_type=stage_type,
            metadata=metadata,
        )
        row = WorkflowEventModel(
            event_id=f"wev_{uuid.uuid4().hex[:12]}",
            workflow_id=workflow_id,
            project_id=project_id,
            stage_id=ev.stage_id,
            stage_type=ev.stage_type,
            event_type=ev.event_type,
            severity=ev.severity,
            message=ev.message,
            metadata_json=ev.metadata,
            created_at=ev.created_at,
        )
        self._db.add(row)
        return row

    def _compute_project_readiness(self, project_id: str) -> dict[str, bool]:
        has_script = (
            self._db.scalar(
                select(ScriptModel.script_id).where(ScriptModel.project_id == project_id).limit(1)
            )
            is not None
        )
        has_audio = (
            self._db.scalar(
                select(AudioAssetModel.audio_asset_id)
                .where(AudioAssetModel.project_id == project_id)
                .limit(1)
            )
            is not None
        )
        has_visuals = (
            self._db.scalar(
                select(SceneAssetModel.scene_asset_id)
                .where(SceneAssetModel.project_id == project_id)
                .limit(1)
            )
            is not None
            or self._db.scalar(
                select(VisualSceneModel.scene_id).where(VisualSceneModel.project_id == project_id).limit(1)
            )
            is not None
        )
        has_render = (
            self._db.scalar(
                select(RenderAssetModel.render_asset_id)
                .where(RenderAssetModel.project_id == project_id, RenderAssetModel.validated.is_(True))
                .limit(1)
            )
            is not None
        )
        has_thumbnail = (
            self._db.scalar(
                select(ThumbnailDesignModel.thumbnail_id)
                .where(ThumbnailDesignModel.project_id == project_id)
                .limit(1)
            )
            is not None
        )
        has_youtube_metadata = (
            self._db.scalar(
                select(YouTubeMetadataModel.metadata_id)
                .where(YouTubeMetadataModel.project_id == project_id)
                .limit(1)
            )
            is not None
        )
        youtube_connected = (
            self._db.scalar(
                select(YouTubeAccountConnectionModel.connection_id)
                .where(YouTubeAccountConnectionModel.status == "connected")
                .limit(1)
            )
            is not None
        )
        return {
            "has_script": has_script,
            "has_audio": has_audio,
            "has_visuals": has_visuals,
            "has_render": has_render,
            "has_thumbnail": has_thumbnail,
            "has_youtube_metadata": has_youtube_metadata,
            "youtube_connected": youtube_connected,
        }

    def _build_definition_spec_from_request(
        self,
        *,
        definition_id: str | None,
        template_key: str,
        name: str | None,
        description: str | None = None,
        enabled_stages: list[str] | None = None,
        approval_stages: list[str] | None = None,
        stage_configs: dict[str, dict[str, Any]] | None = None,
        stage_retries: dict[str, int] | None = None,
        max_parallel_tasks: int | None = None,
        stop_on_failure: bool | None = None,
        auto_checkpoint_between_stages: bool | None = None,
        include_youtube_publish: bool | None = None,
    ) -> tuple[WorkflowDefinitionSpec, WorkflowDefinitionModel | None]:
        def_row: WorkflowDefinitionModel | None = None
        if definition_id:
            def_row = self._db.get(WorkflowDefinitionModel, definition_id)
            if def_row is None:
                raise AppException(
                    message=f"Workflow definition '{definition_id}' was not found.",
                    code="WORKFLOW_DEFINITION_NOT_FOUND",
                    status_code=http_status.HTTP_404_NOT_FOUND,
                )
            spec = WorkflowDefinitionSpec.from_dict(def_row.definition_json)
            if name:
                spec.name = name.strip()
            if max_parallel_tasks is not None:
                spec.max_parallel_tasks = max_parallel_tasks
            if stop_on_failure is not None:
                spec.stop_on_failure = stop_on_failure
            if auto_checkpoint_between_stages is not None:
                spec.auto_checkpoint_between_stages = auto_checkpoint_between_stages
            return spec, def_row

        try:
            spec = self._engine.builder.build_from_template(
                template_key,
                name=name,
                description=description,
                enabled_stages=enabled_stages,
                approval_stages=approval_stages,
                stage_configs=stage_configs,
                stage_retries=stage_retries,
                max_parallel_tasks=max_parallel_tasks,
                stop_on_failure=stop_on_failure,
                auto_checkpoint_between_stages=auto_checkpoint_between_stages,
                include_youtube_publish=include_youtube_publish,
            )
        except ValueError as exc:
            raise AppException(
                message=str(exc),
                code="INVALID_WORKFLOW_TEMPLATE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            ) from exc
        return spec, None

    def _refresh_workflow_progress(self, workflow: WorkflowExecutionModel) -> None:
        stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel)
                .where(WorkflowStageExecutionModel.workflow_id == workflow.workflow_id)
                .order_by(WorkflowStageExecutionModel.stage_order.asc())
            ).all()
        )
        summary = self._engine.execution_manager.compute_workflow_progress(
            [
                {
                    "status": st.status,
                    "progress_percent": st.progress_percent,
                    "progress_source": st.progress_source,
                }
                for st in stages
            ]
        )
        workflow.progress_percent = summary.progress_percent
        workflow.progress_source = summary.progress_source.value
        running = next(
            (st for st in stages if st.status in {StageState.RUNNING.value, StageState.RETRYING.value}),
            None,
        )
        waiting = next(
            (st for st in stages if st.status == StageState.WAITING_FOR_APPROVAL.value),
            None,
        )
        workflow.current_stage_type = (
            running.stage_type
            if running
            else waiting.stage_type
            if waiting
            else None
        )
        workflow.updated_at = _utcnow()

    def _capture_resource_snapshot(self) -> dict[str, Any]:
        rt = self._runtime.get_runtime_status()
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        gpu_res = model_svc.get_gpu_resources()
        devices = [d.model_dump(mode="json") for d in gpu_res.devices]
        reservations = [r.model_dump(mode="json") for r in gpu_res.reservations]
        return {
            "runtime_connected": bool(rt.connected),
            "runtime_type": rt.provider.value if hasattr(rt.provider, "value") else str(rt.provider),
            "runtime_session_id": rt.active_session_id,
            "gpu_count": len(devices),
            "devices": devices,
            "active_reservations": reservations,
            "captured_at": _utcnow().isoformat(),
        }

    # ------------------------------------------------------------------
    # Templates, Definitions & Validation
    # ------------------------------------------------------------------

    def list_templates(self) -> list[WorkflowTemplateResponse]:
        templates = self._engine.registry.list_templates()
        return [
            WorkflowTemplateResponse(
                template_key=t.template_key,
                name=t.name,
                description=t.description,
                max_parallel_tasks=t.max_parallel_tasks,
                stop_on_failure=t.stop_on_failure,
                auto_checkpoint_between_stages=t.auto_checkpoint_between_stages,
                allow_stage_skip=t.allow_stage_skip,
                stages=[WorkflowStageConfigSchema(**s.to_dict()) for s in t.stages],
            )
            for t in templates
        ]

    def list_definitions(self, project_id: str | None = None) -> list[WorkflowDefinitionResponse]:
        stmt = select(WorkflowDefinitionModel).order_by(WorkflowDefinitionModel.updated_at.desc())
        if project_id:
            stmt = stmt.where(
                (WorkflowDefinitionModel.project_id == project_id)
                | (WorkflowDefinitionModel.project_id.is_(None))
            )
        rows = list(self._db.scalars(stmt).all())
        return [self._serialize_definition(r) for r in rows]

    def create_definition(self, payload: WorkflowDefinitionCreateRequest) -> WorkflowDefinitionResponse:
        if payload.project_id:
            self._require_project(payload.project_id)

        spec, _ = self._build_definition_spec_from_request(
            definition_id=None,
            template_key=payload.template_key,
            name=payload.name,
            description=payload.description,
            enabled_stages=payload.enabled_stages,
            approval_stages=payload.approval_stages,
            stage_configs=payload.stage_configs,
            stage_retries=payload.stage_retries,
            max_parallel_tasks=payload.max_parallel_tasks,
            stop_on_failure=payload.stop_on_failure,
            auto_checkpoint_between_stages=payload.auto_checkpoint_between_stages,
            include_youtube_publish=payload.include_youtube_publish,
        )
        validation = self._engine.validate_and_plan(spec)
        if not validation.valid:
            first_err = next((i.message for i in validation.issues if i.severity == "error"), "Invalid workflow definition.")
            raise AppException(
                message=first_err,
                code="WORKFLOW_VALIDATION_FAILED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
                details={"issues": [i.to_dict() for i in validation.issues]},
            )

        now = _utcnow()
        def_id = f"wfdef_{uuid.uuid4().hex[:12]}"
        row = WorkflowDefinitionModel(
            definition_id=def_id,
            project_id=payload.project_id,
            name=spec.name,
            description=spec.description,
            template_key=spec.template_key,
            is_builtin=False,
            current_version=1,
            max_parallel_tasks=spec.max_parallel_tasks,
            stop_on_failure=spec.stop_on_failure,
            auto_checkpoint_between_stages=spec.auto_checkpoint_between_stages,
            definition_json=spec.to_dict(),
            created_at=now,
            updated_at=now,
        )
        self._db.add(row)
        self._db.add(
            WorkflowDefinitionVersionModel(
                version_id=f"wfver_{uuid.uuid4().hex[:12]}",
                definition_id=def_id,
                version_number=1,
                change_note=payload.change_note,
                definition_json=spec.to_dict(),
                created_at=now,
            )
        )
        self._db.commit()
        self._db.refresh(row)
        return self._serialize_definition(row)

    def duplicate_definition(self, definition_id: str, new_name: str | None = None) -> WorkflowDefinitionResponse:
        src = self._db.get(WorkflowDefinitionModel, definition_id)
        if src is None:
            raise AppException(
                message=f"Workflow definition '{definition_id}' was not found.",
                code="WORKFLOW_DEFINITION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        now = _utcnow()
        copy_id = f"wfdef_{uuid.uuid4().hex[:12]}"
        spec = WorkflowDefinitionSpec.from_dict(src.definition_json)
        spec.name = (new_name or f"{src.name} (Copy)").strip()
        row = WorkflowDefinitionModel(
            definition_id=copy_id,
            project_id=src.project_id,
            name=spec.name,
            description=src.description,
            template_key=src.template_key,
            is_builtin=False,
            current_version=1,
            max_parallel_tasks=src.max_parallel_tasks,
            stop_on_failure=src.stop_on_failure,
            auto_checkpoint_between_stages=src.auto_checkpoint_between_stages,
            definition_json=spec.to_dict(),
            created_at=now,
            updated_at=now,
        )
        self._db.add(row)
        self._db.add(
            WorkflowDefinitionVersionModel(
                version_id=f"wfver_{uuid.uuid4().hex[:12]}",
                definition_id=copy_id,
                version_number=1,
                change_note=f"Duplicated from {src.name}",
                definition_json=spec.to_dict(),
                created_at=now,
            )
        )
        self._db.commit()
        self._db.refresh(row)
        return self._serialize_definition(row)

    def validate_for_project(
        self,
        project_id: str,
        payload: WorkflowValidateRequest,
    ) -> WorkflowValidationResponse:
        self._require_project(project_id)
        spec, _ = self._build_definition_spec_from_request(
            definition_id=payload.definition_id,
            template_key=payload.template_key,
            name=payload.name,
            enabled_stages=payload.enabled_stages,
            approval_stages=payload.approval_stages,
            stage_configs=payload.stage_configs,
            stage_retries=payload.stage_retries,
            max_parallel_tasks=payload.max_parallel_tasks,
            stop_on_failure=payload.stop_on_failure,
            auto_checkpoint_between_stages=payload.auto_checkpoint_between_stages,
            include_youtube_publish=payload.include_youtube_publish,
        )
        readiness = self._compute_project_readiness(project_id)
        result = self._engine.validate_and_plan(spec, project_readiness=readiness)
        return WorkflowValidationResponse(
            valid=result.valid,
            issues=[i.to_dict() for i in result.issues],
            plan=result.plan.to_dict() if result.plan else None,
            project_readiness=readiness,
        )

    # ------------------------------------------------------------------
    # Start & Execution Creation
    # ------------------------------------------------------------------

    def start_workflow(
        self,
        project_id: str,
        payload: WorkflowStartRequest,
        *,
        spawn_background: bool = True,
    ) -> WorkflowExecutionResponse:
        project = self._require_project(project_id)

        # Idempotent start check
        if payload.idempotency_key:
            existing = self._db.scalar(
                select(WorkflowExecutionModel).where(
                    WorkflowExecutionModel.project_id == project_id,
                    WorkflowExecutionModel.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None:
                return self._serialize_execution(existing)

        spec, def_row = self._build_definition_spec_from_request(
            definition_id=payload.definition_id,
            template_key=payload.template_key,
            name=payload.name,
            enabled_stages=payload.enabled_stages,
            approval_stages=payload.approval_stages,
            stage_configs=payload.stage_configs,
            stage_retries=payload.stage_retries,
            max_parallel_tasks=payload.max_parallel_tasks,
            stop_on_failure=payload.stop_on_failure,
            auto_checkpoint_between_stages=payload.auto_checkpoint_between_stages,
            include_youtube_publish=payload.include_youtube_publish,
        )
        readiness = self._compute_project_readiness(project_id)
        validation = self._engine.validate_and_plan(spec, project_readiness=readiness)
        if not validation.valid or validation.plan is None:
            first_err = next((i.message for i in validation.issues if i.severity == "error"), "Workflow validation failed.")
            raise AppException(
                message=first_err,
                code="WORKFLOW_VALIDATION_FAILED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
                details={"issues": [i.to_dict() for i in validation.issues]},
            )

        if payload.dry_run_only:
            raise AppException(
                message="Workflow passed dry-run validation. Call start with dry_run_only=false to execute.",
                code="DRY_RUN_VALID",
                status_code=http_status.HTTP_200_OK,
                details=validation.to_dict(),
            )

        now = _utcnow()
        workflow_id = f"wf_{uuid.uuid4().hex[:12]}"
        resource_snap = self._capture_resource_snapshot()
        plan = validation.plan
        batch_map: dict[str, int] = {}
        for batch in plan.batches:
            for st_key in batch.stages:
                batch_map[st_key] = batch.batch_index

        wf_row = WorkflowExecutionModel(
            workflow_id=workflow_id,
            project_id=project_id,
            definition_id=def_row.definition_id if def_row else None,
            template_key=spec.template_key,
            name=spec.name,
            status=WorkflowState.QUEUED.value,
            progress_percent=0.0,
            progress_source=ProgressSource.STAGE_BASED.value,
            current_stage_type=plan.ordered_stages[0] if plan.ordered_stages else None,
            max_parallel_tasks=spec.max_parallel_tasks,
            stop_on_failure=spec.stop_on_failure,
            auto_checkpoint_between_stages=spec.auto_checkpoint_between_stages,
            idempotency_key=payload.idempotency_key,
            runtime_session_id=resource_snap.get("runtime_session_id"),
            definition_snapshot=spec.to_dict(),
            execution_plan_json=plan.to_dict(),
            resource_snapshot_json=resource_snap,
            started_at=now,
            created_at=now,
            updated_at=now,
        )
        self._db.add(wf_row)
        self._db.flush()

        stage_lookup = spec.stage_map()
        for idx, stage_key in enumerate(plan.ordered_stages, start=1):
            st_spec = stage_lookup[stage_key]
            initial_deps = plan.dependencies.get(stage_key, [])
            st_status = StageState.READY.value if not initial_deps else StageState.PENDING.value
            stage_row = WorkflowStageExecutionModel(
                stage_id=f"wfs_{uuid.uuid4().hex[:12]}",
                workflow_id=workflow_id,
                project_id=project_id,
                stage_type=stage_key,
                display_name=st_spec.display_name,
                agent_id=st_spec.agent_id,
                stage_order=idx,
                batch_index=batch_map.get(stage_key, 0),
                status=st_status,
                optional=bool(st_spec.optional),
                requires_gpu=bool(st_spec.requires_gpu),
                estimated_vram_mb=int(st_spec.estimated_vram_mb),
                approval_required=bool(st_spec.approval_required),
                progress_percent=0.0,
                progress_source=ProgressSource.STAGE_BASED.value,
                retry_count=0,
                max_retries=int(st_spec.retry_policy.max_retries),
                retry_policy_json=st_spec.retry_policy.to_dict(),
                stage_config_json=dict(st_spec.config or {}),
                output_summary_json={},
                artifact_ids=[],
                created_at=now,
                updated_at=now,
            )
            self._db.add(stage_row)
            for dep_key in initial_deps:
                self._db.add(
                    WorkflowDependencyModel(
                        edge_id=f"wfe_{uuid.uuid4().hex[:12]}",
                        workflow_id=workflow_id,
                        stage_type=stage_key,
                        depends_on_stage_type=dep_key,
                    )
                )

        self._record_event(
            workflow_id=workflow_id,
            project_id=project_id,
            event_type="workflow_queued",
            severity="info",
            message=f"Queued workflow '{spec.name}' ({len(plan.ordered_stages)} stage(s)).",
            metadata={
                "template_key": spec.template_key,
                "ordered_stages": plan.ordered_stages,
                "max_parallel_tasks": spec.max_parallel_tasks,
            },
        )
        project.project_status = ProjectLifecycleState.IN_PROGRESS.value
        project.updated_at = now
        self._db.commit()
        self._db.refresh(wf_row)

        if spawn_background:
            self._spawn_background_runner(workflow_id)

        return self._serialize_execution(wf_row)

    # ------------------------------------------------------------------
    # Background Execution Loop
    # ------------------------------------------------------------------

    def _spawn_background_runner(self, workflow_id: str) -> None:
        with _RUNNER_LOCK:
            existing = _ACTIVE_WORKFLOW_RUNNERS.get(workflow_id)
            if existing is not None and existing.is_alive():
                return
            thread = threading.Thread(
                target=self._run_workflow_in_thread,
                args=(workflow_id, self._settings.database_url, self._poll_interval),
                name=f"workflow-runner-{workflow_id}",
                daemon=True,
            )
            _ACTIVE_WORKFLOW_RUNNERS[workflow_id] = thread
            thread.start()

    @staticmethod
    def _run_workflow_in_thread(
        workflow_id: str,
        database_url: str,
        poll_interval: float,
    ) -> None:
        from app.core.config import get_settings

        settings = get_settings()
        settings_copy = settings.model_copy(update={"database_url": database_url})
        factory = get_session_factory(database_url)
        session = factory()
        try:
            svc = WorkflowService(
                session,
                settings_copy,
                poll_interval_seconds=poll_interval,
            )
            svc.run_workflow_loop(workflow_id)
        except Exception as exc:  # pragma: no cover - defensive worker guard
            logger.exception("Workflow runner '%s' crashed: %s", workflow_id, exc)
            try:
                wf = session.get(WorkflowExecutionModel, workflow_id)
                if wf is not None and wf.status not in {s.value for s in TERMINAL_WORKFLOW_STATES}:
                    wf.status = WorkflowState.FAILED.value
                    wf.error_category = FailureCategory.UNKNOWN_ERROR.value
                    wf.error_message = sanitize_text(str(exc))
                    wf.completed_at = _utcnow()
                    session.commit()
            except Exception:
                pass
        finally:
            session.close()
            with _RUNNER_LOCK:
                _ACTIVE_WORKFLOW_RUNNERS.pop(workflow_id, None)

    def run_workflow_loop(self, workflow_id: str, *, max_cycles: int = 500) -> WorkflowExecutionResponse:
        """Advance ready batches cleanly until terminal state, pause, or approval gate."""
        for _ in range(max_cycles):
            wf = self._require_execution(workflow_id)
            current_state = WorkflowState(wf.status)

            if current_state in TERMINAL_WORKFLOW_STATES:
                break
            if current_state in {WorkflowState.PAUSED, WorkflowState.WAITING_FOR_APPROVAL}:
                break

            if current_state in {WorkflowState.QUEUED, WorkflowState.RECOVERING}:
                wf.status = WorkflowState.RUNNING.value
                self._record_event(
                    workflow_id=workflow_id,
                    project_id=wf.project_id,
                    event_type="workflow_started",
                    severity="info",
                    message=f"Workflow '{wf.name}' running.",
                )
                self._db.commit()
                current_state = WorkflowState.RUNNING

            if wf.cancel_requested:
                self._finalize_cancellation(wf)
                break

            if wf.pause_requested:
                wf.status = WorkflowState.PAUSED.value
                wf.paused_at = _utcnow()
                self._record_event(
                    workflow_id=workflow_id,
                    project_id=wf.project_id,
                    event_type="workflow_paused",
                    severity="warning",
                    message="Workflow paused between stage batches as requested.",
                )
                self._db.commit()
                break

            spec = WorkflowDefinitionSpec.from_dict(wf.definition_snapshot)
            plan = self._engine.build_plan(spec)
            stages = list(
                self._db.scalars(
                    select(WorkflowStageExecutionModel)
                    .where(WorkflowStageExecutionModel.workflow_id == workflow_id)
                    .order_by(WorkflowStageExecutionModel.stage_order.asc())
                ).all()
            )
            stage_by_key = {st.stage_type: st for st in stages}
            stage_states = {st.stage_type: StageState(st.status) for st in stages}

            # Recompute ready & blocked stages cleanly
            optional_keys = {st.stage_type for st in stages if st.optional}
            ready_keys, blocked_keys = self._engine.resolver.evaluate_readiness(
                plan.dependencies,
                stage_states,
                optional_stages=optional_keys,
            )
            changed = False
            for bk in blocked_keys:
                row = stage_by_key[bk]
                if row.status != StageState.BLOCKED.value:
                    row.status = StageState.BLOCKED.value
                    row.error_category = FailureCategory.MISSING_DEPENDENCY.value
                    row.error_message = "Blocked due to upstream dependency failure or cancellation."
                    self._record_event(
                        workflow_id=workflow_id,
                        project_id=wf.project_id,
                        stage_id=row.stage_id,
                        stage_type=bk,
                        event_type="stage_blocked",
                        severity="warning",
                        message=f"Stage '{row.display_name}' marked BLOCKED due to upstream dependency state.",
                    )
                    stage_states[bk] = StageState.BLOCKED
                    changed = True

            for rk in ready_keys:
                row = stage_by_key[rk]
                if row.status != StageState.READY.value:
                    row.status = StageState.READY.value
                    stage_states[rk] = StageState.READY
                    changed = True
            if changed:
                self._db.commit()

            dispatchable, _ = self._engine.select_dispatchable_stages(
                definition=spec,
                workflow_state=current_state,
                stage_states=stage_states,
                plan=plan,
            )

            if not dispatchable:
                next_wf_state = self._engine.compute_terminal_workflow_outcome(
                    workflow_state=current_state,
                    stage_states=stage_states,
                    stop_on_failure=bool(wf.stop_on_failure),
                )
                wf.status = next_wf_state.value
                self._refresh_workflow_progress(wf)
                if next_wf_state == WorkflowState.COMPLETED:
                    wf.completed_at = _utcnow()
                    self._record_event(
                        workflow_id=workflow_id,
                        project_id=wf.project_id,
                        event_type="workflow_completed",
                        severity="success",
                        message=f"Workflow '{wf.name}' completed all active stages.",
                    )
                    project = self._db.get(ProjectModel, wf.project_id)
                    if project is not None:
                        project.project_status = ProjectLifecycleState.COMPLETED.value
                        project.updated_at = _utcnow()
                elif next_wf_state == WorkflowState.FAILED:
                    wf.completed_at = _utcnow()
                    failed_msgs = [
                        f"{st.stage_type}: {st.error_message or 'failed'}"
                        for st in stages
                        if st.status == StageState.FAILED.value
                    ]
                    wf.error_message = "; ".join(failed_msgs) or "Workflow failed."
                    self._record_event(
                        workflow_id=workflow_id,
                        project_id=wf.project_id,
                        event_type="workflow_failed",
                        severity="error",
                        message=wf.error_message,
                    )
                self._db.commit()
                if next_wf_state in TERMINAL_WORKFLOW_STATES or next_wf_state in {
                    WorkflowState.PAUSED,
                    WorkflowState.WAITING_FOR_APPROVAL,
                }:
                    break
                time.sleep(self._poll_interval)
                continue

            # Filter ready stages via live GPU/runtime resource scheduler
            res_snap = self._capture_resource_snapshot()
            wf.resource_snapshot_json = res_snap
            cached_ids = self._get_cached_model_ids(res_snap.get("runtime_session_id"))
            selected_for_batch: list[tuple[StageSpec, dict[str, Any]]] = []
            active_gpu_in_batch = 0

            for cand in dispatchable:
                decision = self._engine.execution_manager.evaluate_resource_allocation(
                    cand,
                    runtime_connected=bool(res_snap.get("runtime_connected")),
                    runtime_session_id=res_snap.get("runtime_session_id"),
                    gpu_devices=list(res_snap.get("devices") or []),
                    active_gpu_stage_count=active_gpu_in_batch,
                    cached_model_ids=cached_ids,
                )
                if not decision.allowed:
                    self._record_event(
                        workflow_id=workflow_id,
                        project_id=wf.project_id,
                        stage_type=cand.stage_type.value,
                        event_type="stage_deferred_resource",
                        severity="info",
                        message=decision.reason,
                        metadata=decision.to_dict(),
                    )
                    continue
                if cand.requires_gpu:
                    active_gpu_in_batch += 1
                selected_for_batch.append((cand, decision.to_dict()))
                if len(selected_for_batch) >= max(1, decision.max_concurrent_gpu_stages):
                    # If GPU capacity is 1, stop expanding GPU parallel wave; non-GPU can still run next wave
                    if any(s.requires_gpu for s, _ in selected_for_batch):
                        break

            if not selected_for_batch:
                selected_for_batch.append((dispatchable[0], {"execution_target": "local", "assigned_gpu_index": None}))

            self._execute_batch(wf, selected_for_batch, stage_by_key)

        return self._serialize_execution(self._require_execution(workflow_id))

    def _get_cached_model_ids(self, runtime_session_id: str | None) -> set[str]:
        if not runtime_session_id:
            return set()
        try:
            model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
            cache = model_svc.get_cache_summary()
            return {
                entry.model_id
                for entry in cache.entries
                if entry.is_complete
            }
        except Exception:
            return set()

    def _execute_batch(
        self,
        wf: WorkflowExecutionModel,
        batch_items: list[tuple[StageSpec, dict[str, Any]]],
        stage_by_key: dict[str, WorkflowStageExecutionModel],
    ) -> None:
        if len(batch_items) == 1:
            spec, alloc = batch_items[0]
            self._run_single_stage(wf, spec, stage_by_key[spec.stage_type.value], alloc)
            return

        # Execute truly parallel stages in independent DB sessions to maintain SQLite/SQLAlchemy thread safety
        self._record_event(
            workflow_id=wf.workflow_id,
            project_id=wf.project_id,
            event_type="parallel_batch_started",
            severity="info",
            message=f"Executing parallel stages: {', '.join(s.stage_type.value for s, _ in batch_items)}.",
            metadata={"stages": [s.stage_type.value for s, _ in batch_items]},
        )
        self._db.commit()

        factory = get_session_factory(self._settings.database_url)

        def _worker_run(st_spec: StageSpec, alloc_dict: dict[str, Any]) -> None:
            local_session = factory()
            try:
                local_svc = WorkflowService(
                    local_session,
                    self._settings,
                    poll_interval_seconds=self._poll_interval,
                )
                local_wf = local_svc._require_execution(wf.workflow_id)
                local_stage = local_svc._db.scalar(
                    select(WorkflowStageExecutionModel).where(
                        WorkflowStageExecutionModel.workflow_id == wf.workflow_id,
                        WorkflowStageExecutionModel.stage_type == st_spec.stage_type.value,
                    )
                )
                if local_stage is not None:
                    local_svc._run_single_stage(local_wf, st_spec, local_stage, alloc_dict)
            finally:
                local_session.close()

        with ThreadPoolExecutor(max_workers=len(batch_items)) as pool:
            futures = [pool.submit(_worker_run, spec, alloc) for spec, alloc in batch_items]
            for fut in futures:
                fut.result()

        self._db.expire_all()
        wf_reloaded = self._require_execution(wf.workflow_id)
        self._refresh_workflow_progress(wf_reloaded)
        self._db.commit()

    def _run_single_stage(
        self,
        wf: WorkflowExecutionModel,
        stage_spec: StageSpec,
        stage_row: WorkflowStageExecutionModel,
        alloc: dict[str, Any],
    ) -> None:
        # Preserve completed stages cleanly unless explicitly retried
        if stage_row.status == StageState.COMPLETED.value:
            return

        now = _utcnow()
        stage_row.status = StageState.RUNNING.value
        stage_row.started_at = stage_row.started_at or now
        stage_row.error_category = None
        stage_row.error_code = None
        stage_row.error_message = None
        stage_row.runtime_session_id = alloc.get("runtime_session_id")
        if stage_row.progress_percent <= 0:
            stage_row.progress_percent = 5.0
        stage_row.progress_source = ProgressSource.STAGE_BASED.value

        attempt_num = int(stage_row.retry_count) + 1
        attempt_row = WorkflowAttemptModel(
            attempt_id=f"wfa_{uuid.uuid4().hex[:12]}",
            workflow_id=wf.workflow_id,
            stage_id=stage_row.stage_id,
            stage_type=stage_row.stage_type,
            attempt_number=attempt_num,
            status="running",
            execution_target=str(alloc.get("execution_target") or "local"),
            runtime_session_id=alloc.get("runtime_session_id"),
            gpu_index=alloc.get("assigned_gpu_index"),
            started_at=now,
        )
        self._db.add(attempt_row)
        self._record_event(
            workflow_id=wf.workflow_id,
            project_id=wf.project_id,
            stage_id=stage_row.stage_id,
            stage_type=stage_row.stage_type,
            event_type="stage_started",
            severity="info",
            message=f"Started '{stage_row.display_name}' (attempt {attempt_num}).",
            metadata={"allocation": alloc},
        )
        self._refresh_workflow_progress(wf)
        self._db.commit()

        outcome = self._dispatch_stage_adapter(wf, stage_spec, stage_row)

        self._db.expire_all()
        wf = self._require_execution(wf.workflow_id)
        stage_row = self._require_stage(wf.workflow_id, stage_row.stage_id)
        attempt_row = self._db.get(WorkflowAttemptModel, attempt_row.attempt_id) or attempt_row

        if outcome.success:
            stage_row.output_summary_json = dict(outcome.output_summary or {})
            stage_row.artifact_ids = list(outcome.artifact_ids or [])
            stage_row.progress_source = outcome.progress_source.value
            if outcome.runtime_session_id:
                stage_row.runtime_session_id = outcome.runtime_session_id

            needs_gate = self._engine.approval_manager.requires_approval(
                stage_spec,
                is_auto_publish_stage=(stage_spec.stage_type == StageType.YOUTUBE_PUBLISH),
            )
            if outcome.waiting_for_approval or (needs_gate and stage_spec.stage_type != StageType.YOUTUBE_PUBLISH):
                stage_row.status = StageState.WAITING_FOR_APPROVAL.value
                stage_row.progress_percent = max(90.0, float(outcome.progress_percent))
                attempt_row.status = "awaiting_approval"
                attempt_row.completed_at = _utcnow()

                prompt_msg = outcome.approval_summary or self._engine.approval_manager.build_approval_prompt(
                    stage_spec,
                    outcome.output_summary,
                )
                approval = WorkflowApprovalModel(
                    approval_id=f"wfapp_{uuid.uuid4().hex[:12]}",
                    workflow_id=wf.workflow_id,
                    stage_id=stage_row.stage_id,
                    project_id=wf.project_id,
                    stage_type=stage_row.stage_type,
                    status="pending",
                    prompt_message=prompt_msg,
                    artifact_snapshot_json=sanitize_event_data(outcome.output_summary),
                    requested_at=_utcnow(),
                )
                self._db.add(approval)
                wf.status = WorkflowState.WAITING_FOR_APPROVAL.value
                self._record_event(
                    workflow_id=wf.workflow_id,
                    project_id=wf.project_id,
                    stage_id=stage_row.stage_id,
                    stage_type=stage_row.stage_type,
                    event_type="approval_requested",
                    severity="warning",
                    message=prompt_msg,
                    metadata={"approval_id": approval.approval_id},
                )
            else:
                stage_row.status = StageState.COMPLETED.value
                stage_row.progress_percent = 100.0
                stage_row.completed_at = _utcnow()
                attempt_row.status = "completed"
                attempt_row.completed_at = _utcnow()
                self._record_event(
                    workflow_id=wf.workflow_id,
                    project_id=wf.project_id,
                    stage_id=stage_row.stage_id,
                    stage_type=stage_row.stage_type,
                    event_type="stage_completed",
                    severity="success",
                    message=f"Completed '{stage_row.display_name}'.",
                    metadata={"artifact_ids": stage_row.artifact_ids},
                )
                if wf.auto_checkpoint_between_stages:
                    self._create_workflow_checkpoint(wf, stage_row)
        else:
            # Handle failure classification & bounded retries
            existing_vid = self._get_existing_youtube_video_id(wf.project_id) if stage_spec.stage_type == StageType.YOUTUBE_PUBLISH else None
            decision = self._engine.retry_manager.evaluate_retry(
                stage_type=stage_spec.stage_type,
                policy=stage_spec.retry_policy,
                current_retry_count=int(stage_row.retry_count),
                error_code=outcome.error_code,
                error_message=outcome.error_message,
                existing_youtube_video_id=existing_vid,
            )
            cat = outcome.failure_category or decision.category
            attempt_row.status = "failed"
            attempt_row.failure_category = cat.value
            attempt_row.error_code = outcome.error_code
            attempt_row.error_message = sanitize_text(outcome.error_message or "Stage failed.")
            attempt_row.completed_at = _utcnow()

            stage_row.error_category = cat.value
            stage_row.error_code = outcome.error_code
            stage_row.error_message = sanitize_text(outcome.error_message or "Stage failed.")

            if decision.should_retry and not wf.cancel_requested and not wf.pause_requested:
                stage_row.retry_count = int(stage_row.retry_count) + 1
                stage_row.status = StageState.READY.value
                self._record_event(
                    workflow_id=wf.workflow_id,
                    project_id=wf.project_id,
                    stage_id=stage_row.stage_id,
                    stage_type=stage_row.stage_type,
                    event_type="stage_retry_scheduled",
                    severity="warning",
                    message=decision.reason,
                    metadata={
                        "category": cat.value,
                        "retry_count": stage_row.retry_count,
                        "backoff_seconds": decision.backoff_seconds,
                    },
                )
                self._db.commit()
                if decision.backoff_seconds > 0:
                    time.sleep(min(decision.backoff_seconds, 5.0))
                return

            stage_row.status = StageState.FAILED.value
            stage_row.completed_at = _utcnow()
            wf.error_category = cat.value
            self._record_event(
                workflow_id=wf.workflow_id,
                project_id=wf.project_id,
                stage_id=stage_row.stage_id,
                stage_type=stage_row.stage_type,
                event_type="stage_failed",
                severity="error",
                message=f"Stage '{stage_row.display_name}' failed ({cat.value}): {stage_row.error_message}",
                metadata={"error_code": outcome.error_code, "category": cat.value},
            )

        self._refresh_workflow_progress(wf)
        self._db.commit()

    def _create_workflow_checkpoint(
        self,
        wf: WorkflowExecutionModel,
        stage_row: WorkflowStageExecutionModel,
    ) -> None:
        project = self._db.get(ProjectModel, wf.project_id)
        if project is None:
            return
        stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel).where(
                    WorkflowStageExecutionModel.workflow_id == wf.workflow_id
                )
            ).all()
        )
        snapshot = self._engine.checkpoint_manager.build_checkpoint_snapshot(
            workflow_id=wf.workflow_id,
            workflow_state=WorkflowState(wf.status),
            stage_states={s.stage_type: StageState(s.status) for s in stages},
            stage_outputs={s.stage_type: dict(s.output_summary_json or {}) for s in stages},
            completed_batches=int(stage_row.batch_index) + 1,
        )
        cp = self._checkpoints.create_checkpoint(
            project,
            checkpoint_name=f"Workflow · {stage_row.display_name}",
            stage_name=STAGE_TO_PROJECT_STAGE.get(StageType(stage_row.stage_type), "Script"),
            progress_override=int(round(float(wf.progress_percent))),
            automatic=True,
        )
        self._db.add(
            WorkflowCheckpointReferenceModel(
                ref_id=f"wfcp_{uuid.uuid4().hex[:12]}",
                workflow_id=wf.workflow_id,
                project_id=wf.project_id,
                checkpoint_id=cp.checkpoint_id,
                stage_id=stage_row.stage_id,
                stage_type=stage_row.stage_type,
                workflow_state=wf.status,
                snapshot_json=snapshot,
                created_at=_utcnow(),
            )
        )

    def _get_existing_youtube_video_id(self, project_id: str) -> str | None:
        job = self._db.scalar(
            select(YouTubeUploadJobModel)
            .where(
                YouTubeUploadJobModel.project_id == project_id,
                YouTubeUploadJobModel.youtube_video_id.is_not(None),
            )
            .order_by(YouTubeUploadJobModel.updated_at.desc())
            .limit(1)
        )
        return job.youtube_video_id if job else None

    # ------------------------------------------------------------------
    # Concrete Phase 7-10 Stage Execution Adapters
    # ------------------------------------------------------------------

    def _dispatch_stage_adapter(
        self,
        wf: WorkflowExecutionModel,
        stage_spec: StageSpec,
        stage_row: WorkflowStageExecutionModel,
    ) -> StageExecutionOutcome:
        st = stage_spec.stage_type
        cfg = dict(stage_row.stage_config_json or {})
        project = self._require_project(wf.project_id)

        try:
            if st == StageType.SCRIPT:
                return self._exec_script_stage(wf, project, stage_row, cfg)
            if st == StageType.VOICE:
                return self._exec_voice_stage(wf, project, stage_row, cfg)
            if st == StageType.VISUAL:
                return self._exec_visual_stage(wf, project, stage_row, cfg)
            if st == StageType.EDITOR:
                return self._exec_editor_stage(wf, project, stage_row, cfg)
            if st == StageType.THUMBNAIL:
                return self._exec_thumbnail_stage(wf, project, stage_row, cfg)
            if st == StageType.YOUTUBE_METADATA:
                return self._exec_youtube_metadata_stage(wf, project, stage_row, cfg)
            if st == StageType.YOUTUBE_PUBLISH:
                return self._exec_youtube_publish_prepare_stage(wf, project, stage_row, cfg)
        except AppException as exc:
            return StageExecutionOutcome(
                success=False,
                stage_type=st,
                error_code=exc.code,
                error_message=exc.message,
                failure_category=self._engine.retry_manager.classify_failure(
                    error_code=exc.code,
                    error_message=exc.message,
                ),
            )
        except Exception as exc:  # pragma: no cover - defensive catch
            return StageExecutionOutcome(
                success=False,
                stage_type=st,
                error_code="UNEXPECTED_STAGE_ERROR",
                error_message=str(exc),
                failure_category=self._engine.retry_manager.classify_failure(exception=exc),
            )

        return StageExecutionOutcome(
            success=False,
            stage_type=st,
            error_code="UNSUPPORTED_STAGE",
            error_message=f"Unsupported stage type '{st.value}'.",
            failure_category=FailureCategory.VALIDATION_ERROR,
        )

    def _exec_script_stage(
        self,
        wf: WorkflowExecutionModel,
        project: ProjectModel,
        stage_row: WorkflowStageExecutionModel,
        cfg: dict[str, Any],
    ) -> StageExecutionOutcome:
        svc = ScriptService(self._db, self._settings, runtime_service=self._runtime)
        req = ScriptGenerateRequest(
            topic=str(cfg.get("topic") or project.description or project.project_name),
            title=str(cfg.get("title") or project.project_name),
            language=str(cfg.get("language") or "en"),
            target_audience=str(cfg.get("target_audience") or "Documentary viewers"),
            category=str(cfg.get("category") or project.video_type or "Documentary"),
            target_duration_minutes=max(1, min(60, int(cfg.get("target_duration_minutes") or project.duration or 5))),
            writing_style=str(cfg.get("writing_style") or "Analytical Documentary"),
            tone=str(cfg.get("tone") or "Professional"),
            script_format=str(cfg.get("script_format") or "Documentary"),
            additional_instructions=str(cfg.get("additional_instructions") or ""),
            include_cta=bool(cfg.get("include_cta", True)),
            model_id=cfg.get("model_id"),
            allow_fallback=bool(cfg.get("allow_fallback", True)),
        )
        resp = svc.generate_script(project.project_id, req)
        if resp.task_id and resp.status in {"queued", "running"}:
            stage_row.linked_job_id = resp.task_id
            self._db.commit()
            deadline = time.monotonic() + 600.0
            while time.monotonic() < deadline:
                self._db.expire_all()
                wf_check = self._require_execution(wf.workflow_id)
                if wf_check.cancel_requested:
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.SCRIPT,
                        error_code="WORKFLOW_CANCELLED",
                        error_message="Cancelled while awaiting script worker task.",
                    )
                task = self._db.get(AgentWorkerTaskModel, resp.task_id)
                if task is None:
                    break
                stage_row.progress_percent = float(task.progress_percent or stage_row.progress_percent)
                stage_row.progress_source = ProgressSource.REAL.value
                self._db.commit()
                if task.status == "completed":
                    break
                if task.status in {"failed", "interrupted", "cancelled"}:
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.SCRIPT,
                        error_code=task.error_code or "SCRIPT_WORKER_FAILED",
                        error_message=task.error_message or "Script generation task did not complete.",
                    )
                time.sleep(self._poll_interval)

        latest = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project.project_id)
            .order_by(ScriptModel.updated_at.desc())
            .limit(1)
        )
        if latest is None:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.SCRIPT,
                error_code="SCRIPT_NOT_PERSISTED",
                error_message="Script generation completed without a persisted script record.",
                failure_category=FailureCategory.STORAGE_ERROR,
            )
        if not stage_row.approval_required and not latest.is_approved:
            svc.approve_script(project.project_id, latest.script_id, ScriptApproveRequest(change_note="Auto-approved by workflow without script gate"))

        return StageExecutionOutcome(
            success=True,
            stage_type=StageType.SCRIPT,
            progress_percent=100.0,
            progress_source=ProgressSource.STAGE_BASED,
            artifact_ids=[latest.script_id],
            output_summary={
                "script_id": latest.script_id,
                "title": latest.title,
                "total_word_count": int(latest.total_word_count),
                "estimated_duration_seconds": float(latest.estimated_duration_seconds),
                "current_version": int(latest.current_version),
            },
        )

    def _exec_voice_stage(
        self,
        wf: WorkflowExecutionModel,
        project: ProjectModel,
        stage_row: WorkflowStageExecutionModel,
        cfg: dict[str, Any],
    ) -> StageExecutionOutcome:
        script = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project.project_id)
            .order_by(ScriptModel.is_approved.desc(), ScriptModel.updated_at.desc())
            .limit(1)
        )
        if script is None:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.VOICE,
                error_code="MISSING_SCRIPT",
                error_message="No project script available for voice generation.",
                failure_category=FailureCategory.MISSING_DEPENDENCY,
            )
        svc = VoiceService(self._db, self._settings, runtime_service=self._runtime)
        req = VoiceGenerateRequest(
            script_id=script.script_id,
            model_id=str(cfg.get("model_id") or "kokoro-82m"),
            voice_id=str(cfg.get("voice_id") or "en_narrator_warm"),
            language=str(cfg.get("language") or script.language or "en"),
            speed=float(cfg.get("speed") or 1.0),
            mode=AudioGenerationMode(
                str(cfg.get("mode") or AudioGenerationMode.BATCH_COMBINED.value)
            ),
        )
        job = svc.generate_voice(project.project_id, req)
        stage_row.linked_job_id = job.voice_job_id
        self._db.commit()

        if job.status in {"queued", "running"}:
            deadline = time.monotonic() + 600.0
            while time.monotonic() < deadline:
                self._db.expire_all()
                wf_check = self._require_execution(wf.workflow_id)
                if wf_check.cancel_requested:
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.VOICE,
                        error_code="WORKFLOW_CANCELLED",
                        error_message="Cancelled while awaiting voice generation job.",
                    )
                vjob = self._db.get(VoiceGenerationJobModel, job.voice_job_id)
                if vjob is None:
                    break
                total = max(1, int(vjob.total_sections))
                pct = round((int(vjob.completed_sections) / total) * 100.0, 1)
                stage_row.progress_percent = pct
                stage_row.progress_source = ProgressSource.REAL.value
                self._db.commit()
                if vjob.status in {"completed", "partial", "completed_with_errors"}:
                    break
                if vjob.status in {"failed", "interrupted", "cancelled"}:
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.VOICE,
                        error_code="VOICE_JOB_FAILED",
                        error_message=vjob.error_message or f"Voice generation ended with '{vjob.status}'.",
                    )
                time.sleep(self._poll_interval)

        final_vjob = self._db.get(VoiceGenerationJobModel, job.voice_job_id)
        if final_vjob is not None and final_vjob.status in {"failed", "interrupted", "cancelled"}:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.VOICE,
                error_code="VOICE_JOB_FAILED",
                error_message=final_vjob.error_message or f"Voice job failed ({final_vjob.status}).",
            )

        audio_ids = list(
            self._db.scalars(
                select(AudioAssetModel.audio_asset_id)
                .where(AudioAssetModel.project_id == project.project_id)
                .order_by(AudioAssetModel.created_at.desc())
            ).all()
        )
        return StageExecutionOutcome(
            success=True,
            stage_type=StageType.VOICE,
            progress_percent=100.0,
            progress_source=ProgressSource.REAL,
            artifact_ids=audio_ids,
            output_summary={
                "voice_job_id": job.voice_job_id,
                "audio_asset_count": len(audio_ids),
                "combined_audio_asset_id": getattr(final_vjob, "master_audio_asset_id", None),
            },
        )

    def _exec_visual_stage(
        self,
        wf: WorkflowExecutionModel,
        project: ProjectModel,
        stage_row: WorkflowStageExecutionModel,
        cfg: dict[str, Any],
    ) -> StageExecutionOutcome:
        script = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project.project_id)
            .order_by(ScriptModel.is_approved.desc(), ScriptModel.updated_at.desc())
            .limit(1)
        )
        if script is None:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.VISUAL,
                error_code="MISSING_SCRIPT",
                error_message="No project script available for visual planning & generation.",
                failure_category=FailureCategory.MISSING_DEPENDENCY,
            )

        svc = VisualService(self._db, self._settings, runtime_service=self._runtime)
        scenes_resp = svc.list_scenes(project.project_id)
        if not scenes_resp.scenes:
            scenes_resp = svc.plan_scenes(
                project.project_id,
                VisualScenePlanRequest(
                    script_id=script.script_id,
                    visual_style=str(cfg.get("visual_style") or project.video_style or "Cinematic"),
                    aspect_ratio=str(cfg.get("aspect_ratio") or project.aspect_ratio or "16:9"),
                    target_resolution=str(cfg.get("target_resolution") or "480p"),
                    allow_unapproved=bool(cfg.get("allow_unapproved", True)),
                ),
            )
        if any(not s.plan_approved for s in scenes_resp.scenes):
            svc.approve_scene_plan(
                project.project_id,
                VisualPlanApproveRequest(script_id=script.script_id),
            )

        batch_resp = svc.generate_batch_videos(
            project.project_id,
            VisualBatchGenerateRequest(
                generation_mode=VisualGenerationMode(
                    str(cfg.get("generation_mode") or VisualGenerationMode.TEXT_TO_VIDEO.value)
                ),
                model_id=cfg.get("model_id"),
                allow_fallback=bool(cfg.get("allow_fallback", True)),
                allow_mode_fallback=bool(cfg.get("allow_mode_fallback", True)),
            ),
        )
        stage_row.linked_job_id = batch_resp.visual_job_id
        self._db.commit()

        if batch_resp.status in {"queued", "running"}:
            deadline = time.monotonic() + 900.0
            while time.monotonic() < deadline:
                self._db.expire_all()
                wf_check = self._require_execution(wf.workflow_id)
                if wf_check.cancel_requested:
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.VISUAL,
                        error_code="WORKFLOW_CANCELLED",
                        error_message="Cancelled while awaiting visual generation job.",
                    )
                vjob = self._db.get(VisualGenerationJobModel, batch_resp.visual_job_id)
                if vjob is None:
                    break
                total = max(1, int(vjob.total_scenes))
                pct = round((int(vjob.completed_scenes) / total) * 100.0, 1)
                stage_row.progress_percent = pct
                stage_row.progress_source = ProgressSource.REAL.value
                self._db.commit()
                if vjob.status in {"completed", "partial", "completed_with_errors"}:
                    break
                if vjob.status in {"failed", "interrupted", "cancelled"}:
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.VISUAL,
                        error_code="VISUAL_JOB_FAILED",
                        error_message=vjob.error_message or f"Visual generation ended with '{vjob.status}'.",
                    )
                time.sleep(self._poll_interval)

        final_vjob = self._db.get(VisualGenerationJobModel, batch_resp.visual_job_id)
        if final_vjob is not None and final_vjob.status in {"failed", "interrupted", "cancelled"}:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.VISUAL,
                error_code="VISUAL_JOB_FAILED",
                error_message=final_vjob.error_message or "Visual generation failed.",
            )

        scene_asset_ids = list(
            self._db.scalars(
                select(SceneAssetModel.scene_asset_id)
                .where(SceneAssetModel.project_id == project.project_id)
                .order_by(SceneAssetModel.created_at.desc())
            ).all()
        )
        return StageExecutionOutcome(
            success=True,
            stage_type=StageType.VISUAL,
            progress_percent=100.0,
            progress_source=ProgressSource.REAL,
            artifact_ids=scene_asset_ids,
            output_summary={
                "visual_job_id": batch_resp.visual_job_id,
                "scene_asset_count": len(scene_asset_ids),
            },
        )

    def _exec_editor_stage(
        self,
        wf: WorkflowExecutionModel,
        project: ProjectModel,
        stage_row: WorkflowStageExecutionModel,
        cfg: dict[str, Any],
    ) -> StageExecutionOutcome:
        svc = EditorService(self._db, self._settings, runtime_service=self._runtime)
        ws = svc.get_workspace(project.project_id)
        if ws.timeline is None or not ws.timeline.tracks or not any(tr.clips for tr in ws.timeline.tracks):
            svc.build_timeline(
                project.project_id,
                TimelineBuildRequest(
                    replace_existing=ws.timeline is not None,
                    generate_estimated_subtitles=bool(cfg.get("include_subtitles", True)),
                ),
            )
        res_str = str(cfg.get("resolution") or project.resolution or "1080p").lower()
        default_profile = "youtube_landscape_720p" if "720" in res_str else "youtube_landscape_1080p"
        render_job = svc.start_render(
            project.project_id,
            RenderStartRequest(
                profile_id=str(cfg.get("profile_id") or default_profile),
                quality_preset=str(cfg.get("quality_preset") or "standard"),
                custom_fps=float(cfg.get("fps")) if cfg.get("fps") is not None else None,
            ),
        )
        stage_row.linked_job_id = render_job.render_job_id
        self._db.commit()

        if render_job.status in {"queued", "running"}:
            deadline = time.monotonic() + 900.0
            while time.monotonic() < deadline:
                self._db.expire_all()
                wf_check = self._require_execution(wf.workflow_id)
                if wf_check.cancel_requested:
                    try:
                        svc.cancel_render(project.project_id, render_job.render_job_id)
                    except Exception:
                        pass
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.EDITOR,
                        error_code="WORKFLOW_CANCELLED",
                        error_message="Cancelled during video render.",
                    )
                rjob = self._db.get(RenderJobModel, render_job.render_job_id)
                if rjob is None:
                    break
                stage_row.progress_percent = float(rjob.progress_percent or stage_row.progress_percent)
                stage_row.progress_source = ProgressSource.STAGE_BASED.value
                self._db.commit()
                if rjob.status == "completed":
                    break
                if rjob.status in {"failed", "interrupted", "cancelled"}:
                    return StageExecutionOutcome(
                        success=False,
                        stage_type=StageType.EDITOR,
                        error_code=rjob.error_code or "FFMPEG_RENDER_ERROR",
                        error_message=rjob.error_message or f"Render ended with '{rjob.status}'.",
                        failure_category=FailureCategory.FFMPEG_RENDER_ERROR,
                    )
                time.sleep(self._poll_interval)

        final_rjob = self._db.get(RenderJobModel, render_job.render_job_id)
        if final_rjob is not None and final_rjob.status != "completed":
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.EDITOR,
                error_code=final_rjob.error_code or "FFMPEG_RENDER_ERROR",
                error_message=final_rjob.error_message or "Video render did not complete.",
                failure_category=FailureCategory.FFMPEG_RENDER_ERROR,
            )

        render_asset_id = getattr(final_rjob, "output_render_asset_id", None)
        return StageExecutionOutcome(
            success=True,
            stage_type=StageType.EDITOR,
            progress_percent=100.0,
            progress_source=ProgressSource.STAGE_BASED,
            artifact_ids=[render_asset_id] if render_asset_id else [],
            output_summary={
                "render_job_id": render_job.render_job_id,
                "render_asset_id": render_asset_id,
            },
        )

    def _exec_thumbnail_stage(
        self,
        wf: WorkflowExecutionModel,
        project: ProjectModel,
        stage_row: WorkflowStageExecutionModel,
        cfg: dict[str, Any],
    ) -> StageExecutionOutcome:
        svc = ThumbnailService(self._db, self._settings)
        designs = svc.generate_thumbnails(
            project.project_id,
            ThumbnailGenerateRequest(
                style=str(cfg.get("style_preset") or cfg.get("style") or "professional_documentary"),
                aspect_ratio=str(cfg.get("aspect_ratio") or project.aspect_ratio or "16:9"),
                concept_count=max(1, min(5, int(cfg.get("num_variants") or cfg.get("concept_count") or 2))),
                headline_override=cfg.get("title_text") or cfg.get("headline_override"),
                subtitle_override=cfg.get("subtitle_text") or cfg.get("subtitle_override"),
                output_format=str(cfg.get("export_format") or cfg.get("output_format") or "png"),
            ),
        )
        if not designs:
            designs = svc.get_workspace(project.project_id).designs
        if not designs:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.THUMBNAIL,
                error_code="THUMBNAIL_NOT_CREATED",
                error_message="Thumbnail generation returned zero designs.",
            )
        top = designs[0]
        exported = svc.export_thumbnail(
            project.project_id,
            top.thumbnail_id,
            ThumbnailExportRequest(
                output_format=str(cfg.get("export_format") or cfg.get("output_format") or "png")
            ),
        )
        if not stage_row.approval_required:
            svc.approve_thumbnail(project.project_id, top.thumbnail_id)
        return StageExecutionOutcome(
            success=True,
            stage_type=StageType.THUMBNAIL,
            progress_percent=100.0,
            progress_source=ProgressSource.STAGE_BASED,
            artifact_ids=[top.thumbnail_id],
            output_summary={
                "thumbnail_id": top.thumbnail_id,
                "export_asset_id": getattr(exported, "exported_thumbnail_asset_id", None),
                "variant_count": len(designs),
            },
        )

    def _exec_youtube_metadata_stage(
        self,
        wf: WorkflowExecutionModel,
        project: ProjectModel,
        stage_row: WorkflowStageExecutionModel,
        cfg: dict[str, Any],
    ) -> StageExecutionOutcome:
        svc = YouTubeService(self._db, self._settings)
        meta = svc.generate_metadata(
            project.project_id,
            YouTubeMetadataGenerateRequest(
                custom_instructions=str(cfg.get("custom_instructions") or ""),
                privacy_status=str(cfg.get("privacy_status") or "private"),
            ),
        )
        return StageExecutionOutcome(
            success=True,
            stage_type=StageType.YOUTUBE_METADATA,
            progress_percent=100.0,
            progress_source=ProgressSource.STAGE_BASED,
            artifact_ids=[meta.metadata_id],
            output_summary={
                "metadata_id": meta.metadata_id,
                "title": meta.title,
                "privacy_status": meta.privacy_status,
                "tags_count": len(meta.tags or []),
                "chapters_count": len(meta.chapters or []),
            },
        )

    def _exec_youtube_publish_prepare_stage(
        self,
        wf: WorkflowExecutionModel,
        project: ProjectModel,
        stage_row: WorkflowStageExecutionModel,
        cfg: dict[str, Any],
    ) -> StageExecutionOutcome:
        svc = YouTubeService(self._db, self._settings)
        oauth_status = svc.get_oauth_status()
        connected = [acc for acc in oauth_status.accounts if acc.status == "connected"]
        if not connected:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.YOUTUBE_PUBLISH,
                error_code="YOUTUBE_OAUTH_REQUIRED",
                error_message="No connected YouTube OAuth channel found. Connect a YouTube channel before publishing.",
                failure_category=FailureCategory.YOUTUBE_AUTH_ERROR,
            )

        render_asset = self._db.scalar(
            select(RenderAssetModel)
            .where(RenderAssetModel.project_id == project.project_id, RenderAssetModel.validated.is_(True))
            .order_by(RenderAssetModel.created_at.desc())
            .limit(1)
        )
        if render_asset is None:
            return StageExecutionOutcome(
                success=False,
                stage_type=StageType.YOUTUBE_PUBLISH,
                error_code="MISSING_RENDER_ASSET",
                error_message="No validated rendered MP4 found for YouTube publishing.",
                failure_category=FailureCategory.MISSING_DEPENDENCY,
            )

        thumb = self._db.scalar(
            select(ThumbnailDesignModel)
            .where(ThumbnailDesignModel.project_id == project.project_id)
            .order_by(ThumbnailDesignModel.is_approved.desc(), ThumbnailDesignModel.updated_at.desc())
            .limit(1)
        )
        account = connected[0]
        prep = svc.prepare_publish(
            project.project_id,
            YouTubePublishPrepareRequest(
                render_asset_id=render_asset.render_asset_id,
                thumbnail_id=thumb.thumbnail_id if thumb else None,
                connection_id=str(cfg.get("connection_id") or account.connection_id),
                privacy_status=str(cfg.get("privacy_status") or "private"),
            ),
        )
        stage_row.linked_job_id = prep.upload_job_id
        return StageExecutionOutcome(
            success=True,
            stage_type=StageType.YOUTUBE_PUBLISH,
            progress_percent=90.0,
            progress_source=ProgressSource.STAGE_BASED,
            waiting_for_approval=True,
            approval_summary=(
                f"Prepared YouTube upload job '{prep.upload_job_id}' for '{prep.title}' "
                f"(channel: {account.channel_title}, privacy: {prep.privacy_status}). "
                "Explicit confirmation required before uploading."
            ),
            artifact_ids=[prep.upload_job_id],
            output_summary={
                "upload_job_id": prep.upload_job_id,
                "confirmation_digest": prep.confirmation_digest,
                "title": prep.title,
                "privacy_status": prep.privacy_status,
                "channel_id": account.channel_id,
                "channel_title": account.channel_title,
                "render_asset_id": render_asset.render_asset_id,
                "thumbnail_id": thumb.thumbnail_id if thumb else None,
            },
        )

    # ------------------------------------------------------------------
    # Control Actions: Pause, Resume, Cancel, Retry, Skip
    # ------------------------------------------------------------------

    def pause_workflow(self, workflow_id: str) -> WorkflowExecutionResponse:
        wf = self._require_execution(workflow_id)
        current = WorkflowState(wf.status)
        if current in TERMINAL_WORKFLOW_STATES:
            raise AppException(
                message=f"Cannot pause workflow in terminal state '{current.value}'.",
                code="INVALID_WORKFLOW_STATE",
                status_code=http_status.HTTP_409_CONFLICT,
            )
        has_running = (
            self._db.scalar(
                select(WorkflowStageExecutionModel.stage_id).where(
                    WorkflowStageExecutionModel.workflow_id == workflow_id,
                    WorkflowStageExecutionModel.status.in_([StageState.RUNNING.value, StageState.RETRYING.value]),
                ).limit(1)
            )
            is not None
        )
        target = self._engine.cancellation_manager.request_pause(current, has_running_stages=has_running)
        wf.pause_requested = True
        wf.status = target.value
        if target == WorkflowState.PAUSED:
            wf.paused_at = _utcnow()
        wf.updated_at = _utcnow()
        self._record_event(
            workflow_id=workflow_id,
            project_id=wf.project_id,
            event_type="pause_requested",
            severity="warning",
            message=f"Workflow transition to {target.value} requested by operator.",
        )
        self._db.commit()
        return self._serialize_execution(wf)

    def resume_workflow(self, workflow_id: str, *, spawn_background: bool = True) -> WorkflowExecutionResponse:
        wf = self._require_execution(workflow_id)
        current = WorkflowState(wf.status)
        if current not in {
            WorkflowState.PAUSED,
            WorkflowState.PAUSE_REQUESTED,
            WorkflowState.RECOVERING,
            WorkflowState.FAILED,
        }:
            raise AppException(
                message=f"Workflow in state '{current.value}' cannot be resumed.",
                code="INVALID_WORKFLOW_STATE",
                status_code=http_status.HTTP_409_CONFLICT,
            )

        stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel).where(
                    WorkflowStageExecutionModel.workflow_id == workflow_id
                )
            ).all()
        )
        # Re-open interrupted/failed non-completed stages cleanly; never alter COMPLETED stages
        for st in stages:
            if st.status in {StageState.FAILED.value, StageState.BLOCKED.value, StageState.CANCELLED.value}:
                # Never auto-reset youtube_publish without explicit approval check
                st.status = StageState.PENDING.value
                st.error_category = None
                st.error_code = None
                st.error_message = None

        wf.pause_requested = False
        wf.cancel_requested = False
        wf.status = WorkflowState.QUEUED.value
        wf.error_category = None
        wf.error_message = None
        wf.paused_at = None
        wf.completed_at = None
        wf.updated_at = _utcnow()
        self._refresh_workflow_progress(wf)
        self._record_event(
            workflow_id=workflow_id,
            project_id=wf.project_id,
            event_type="workflow_resumed",
            severity="info",
            message="Workflow resumed while preserving completed stage checkpoints.",
        )
        self._db.commit()

        if spawn_background:
            self._spawn_background_runner(workflow_id)
        return self._serialize_execution(wf)

    def _finalize_cancellation(self, wf: WorkflowExecutionModel) -> None:
        stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel).where(
                    WorkflowStageExecutionModel.workflow_id == wf.workflow_id
                )
            ).all()
        )
        cancellable = {s.value for s in self._engine.cancellation_manager.cancellable_stage_states()}
        now = _utcnow()
        for st in stages:
            if st.status in cancellable or st.status == StageState.RUNNING.value:
                st.status = StageState.CANCELLED.value
                st.completed_at = now
        wf.status = WorkflowState.CANCELLED.value
        wf.completed_at = now
        wf.updated_at = now
        self._refresh_workflow_progress(wf)
        self._record_event(
            workflow_id=wf.workflow_id,
            project_id=wf.project_id,
            event_type="workflow_cancelled",
            severity="warning",
            message="Workflow cancelled safely; completed assets preserved.",
        )
        self._db.commit()

    def cancel_workflow(self, workflow_id: str) -> WorkflowExecutionResponse:
        wf = self._require_execution(workflow_id)
        current = WorkflowState(wf.status)
        if current in TERMINAL_WORKFLOW_STATES:
            raise AppException(
                message=f"Workflow already in terminal state '{current.value}'.",
                code="INVALID_WORKFLOW_STATE",
                status_code=http_status.HTTP_409_CONFLICT,
            )
        has_running = (
            self._db.scalar(
                select(WorkflowStageExecutionModel.stage_id).where(
                    WorkflowStageExecutionModel.workflow_id == workflow_id,
                    WorkflowStageExecutionModel.status.in_([StageState.RUNNING.value, StageState.RETRYING.value]),
                ).limit(1)
            )
            is not None
        )
        target = self._engine.cancellation_manager.request_cancel(current, has_running_stages=has_running)
        wf.cancel_requested = True
        wf.status = target.value
        wf.updated_at = _utcnow()
        if not has_running:
            self._finalize_cancellation(wf)
        else:
            self._record_event(
                workflow_id=workflow_id,
                project_id=wf.project_id,
                event_type="cancel_requested",
                severity="warning",
                message="Cooperative workflow cancellation requested; draining active stage.",
            )
            self._db.commit()
        return self._serialize_execution(wf)

    def retry_workflow(self, workflow_id: str, *, spawn_background: bool = True) -> WorkflowExecutionResponse:
        wf = self._require_execution(workflow_id)
        current = WorkflowState(wf.status)
        if current not in {WorkflowState.FAILED, WorkflowState.PAUSED, WorkflowState.RECOVERING}:
            raise AppException(
                message=f"Workflow retry is valid from FAILED, PAUSED, or RECOVERING (currently '{current.value}').",
                code="INVALID_WORKFLOW_STATE",
                status_code=http_status.HTTP_409_CONFLICT,
            )
        return self.resume_workflow(workflow_id, spawn_background=spawn_background)

    def retry_stage(
        self,
        workflow_id: str,
        stage_id: str,
        *,
        spawn_background: bool = True,
    ) -> WorkflowExecutionResponse:
        wf = self._require_execution(workflow_id)
        stage = self._require_stage(workflow_id, stage_id)

        if stage.stage_type == StageType.YOUTUBE_PUBLISH.value:
            existing_vid = self._get_existing_youtube_video_id(wf.project_id)
            if existing_vid:
                raise AppException(
                    message=f"YouTube upload already produced video '{existing_vid}'; duplicate upload blocked.",
                    code="DUPLICATE_YOUTUBE_UPLOAD_BLOCKED",
                    status_code=http_status.HTTP_409_CONFLICT,
                )

        stage.status = StageState.READY.value
        stage.error_category = None
        stage.error_code = None
        stage.error_message = None
        stage.progress_percent = 0.0
        stage.completed_at = None
        stage.updated_at = _utcnow()

        # Reopen downstream blocked stages
        all_stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel).where(
                    WorkflowStageExecutionModel.workflow_id == workflow_id
                )
            ).all()
        )
        for st in all_stages:
            if st.status == StageState.BLOCKED.value:
                st.status = StageState.PENDING.value
                st.error_category = None
                st.error_message = None

        wf.status = WorkflowState.QUEUED.value
        wf.pause_requested = False
        wf.cancel_requested = False
        wf.error_category = None
        wf.error_message = None
        wf.completed_at = None
        wf.updated_at = _utcnow()
        self._record_event(
            workflow_id=workflow_id,
            project_id=wf.project_id,
            stage_id=stage.stage_id,
            stage_type=stage.stage_type,
            event_type="stage_manual_retry",
            severity="info",
            message=f"Operator requested manual retry of stage '{stage.display_name}'.",
        )
        self._refresh_workflow_progress(wf)
        self._db.commit()

        if spawn_background:
            self._spawn_background_runner(workflow_id)
        return self._serialize_execution(wf)

    def skip_stage(
        self,
        workflow_id: str,
        stage_id: str,
        payload: WorkflowStageSkipRequest | None = None,
        *,
        spawn_background: bool = True,
    ) -> WorkflowExecutionResponse:
        wf = self._require_execution(workflow_id)
        stage = self._require_stage(workflow_id, stage_id)
        can_skip, reason = self._engine.stage_manager.can_skip_stage(
            is_optional=bool(stage.optional),
            current_state=StageState(stage.status),
        )
        if not can_skip:
            raise AppException(
                message=reason,
                code="STAGE_CANNOT_BE_SKIPPED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        now = _utcnow()
        stage.status = StageState.SKIPPED.value
        stage.progress_percent = 100.0
        stage.completed_at = now
        stage.updated_at = now
        note = payload.reason if payload else "Skipped by operator"
        stage.output_summary_json = {"skipped": True, "reason": note}
        self._record_event(
            workflow_id=workflow_id,
            project_id=wf.project_id,
            stage_id=stage.stage_id,
            stage_type=stage.stage_type,
            event_type="stage_skipped",
            severity="warning",
            message=f"Optional stage '{stage.display_name}' skipped: {note}",
        )
        self._refresh_workflow_progress(wf)
        if wf.status in {WorkflowState.FAILED.value, WorkflowState.PAUSED.value}:
            wf.status = WorkflowState.QUEUED.value
            wf.completed_at = None
        self._db.commit()

        if spawn_background and wf.status in {WorkflowState.QUEUED.value, WorkflowState.RUNNING.value}:
            self._spawn_background_runner(workflow_id)
        return self._serialize_execution(wf)

    # ------------------------------------------------------------------
    # Explicit Human Approvals
    # ------------------------------------------------------------------

    def list_pending_approvals(self, project_id: str | None = None) -> list[WorkflowApprovalResponse]:
        stmt = (
            select(WorkflowApprovalModel)
            .where(WorkflowApprovalModel.status == "pending")
            .order_by(WorkflowApprovalModel.requested_at.desc())
        )
        if project_id:
            stmt = stmt.where(WorkflowApprovalModel.project_id == project_id)
        rows = list(self._db.scalars(stmt).all())
        return [self._serialize_approval(r) for r in rows]

    def decide_approval(
        self,
        approval_id: str,
        decision_type: ApprovalDecisionType,
        payload: WorkflowApprovalDecisionRequest | None = None,
        *,
        spawn_background: bool = True,
    ) -> WorkflowExecutionResponse:
        approval = self._require_approval(approval_id)
        if approval.status != "pending":
            raise AppException(
                message=f"Approval '{approval_id}' has already been decided ('{approval.status}').",
                code="APPROVAL_ALREADY_DECIDED",
                status_code=http_status.HTTP_409_CONFLICT,
            )

        wf = self._require_execution(approval.workflow_id)
        stage = self._require_stage(approval.workflow_id, approval.stage_id)
        notes = payload.notes if payload else ""
        decided_by = payload.decided_by if payload else "studio_operator"
        now = _utcnow()

        resolution = self._engine.approval_manager.apply_decision(
            stage_type=StageType(approval.stage_type),
            decision=decision_type,
            notes=notes,
        )

        approval.status = (
            "approved"
            if decision_type == ApprovalDecisionType.APPROVE
            else "revision_requested"
            if decision_type == ApprovalDecisionType.REVISION
            else "rejected"
        )
        approval.decision_notes = notes
        approval.decided_by = decided_by
        approval.decided_at = now

        if resolution.next_stage_action == "trigger_confirmed_publish":
            snap = dict(approval.artifact_snapshot_json or {})
            upload_job_id = str(snap.get("upload_job_id") or stage.linked_job_id or "")
            digest = str(snap.get("confirmation_digest") or "")
            if not upload_job_id or not digest:
                raise AppException(
                    message="Prepared YouTube upload confirmation digest is missing; prepare publish again.",
                    code="PUBLISH_CONFIRMATION_MISSING",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )
            yt_svc = YouTubeService(self._db, self._settings)
            upload_resp = yt_svc.confirm_publish(
                wf.project_id,
                YouTubePublishConfirmRequest(
                    upload_job_id=upload_job_id,
                    confirmation_digest=digest,
                    confirmed_by_user=True,
                ),
            )
            stage.status = StageState.COMPLETED.value
            stage.progress_percent = 100.0
            stage.completed_at = now
            stage.output_summary_json = {
                **dict(stage.output_summary_json or {}),
                "upload_job_id": upload_resp.upload_job_id,
                "upload_status": upload_resp.status,
                "youtube_video_id": upload_resp.youtube_video_id,
            }
            wf.status = WorkflowState.QUEUED.value
        elif resolution.next_stage_action == "complete_stage":
            if stage.stage_type == StageType.SCRIPT.value:
                script_id = (stage.output_summary_json or {}).get("script_id")
                if script_id:
                    ScriptService(self._db, self._settings).approve_script(
                        wf.project_id,
                        str(script_id),
                        ScriptApproveRequest(change_note=notes or "Approved via workflow gate"),
                    )
            elif stage.stage_type == StageType.THUMBNAIL.value:
                thumb_id = (stage.output_summary_json or {}).get("thumbnail_id")
                if thumb_id:
                    ThumbnailService(self._db, self._settings).approve_thumbnail(
                        wf.project_id,
                        str(thumb_id),
                    )
            stage.status = StageState.COMPLETED.value
            stage.progress_percent = 100.0
            stage.completed_at = now
            if wf.auto_checkpoint_between_stages:
                self._create_workflow_checkpoint(wf, stage)
            wf.status = WorkflowState.QUEUED.value
        elif resolution.next_stage_action == "rerun_stage":
            stage.status = StageState.READY.value
            stage.progress_percent = 0.0
            stage.completed_at = None
            wf.status = WorkflowState.QUEUED.value
        else:
            stage.status = StageState.FAILED.value
            stage.error_category = FailureCategory.USER_REJECTED_APPROVAL.value
            stage.error_message = resolution.message
            stage.completed_at = now
            wf.status = WorkflowState.FAILED.value
            wf.error_category = FailureCategory.USER_REJECTED_APPROVAL.value
            wf.error_message = resolution.message
            wf.completed_at = now

        self._record_event(
            workflow_id=wf.workflow_id,
            project_id=wf.project_id,
            stage_id=stage.stage_id,
            stage_type=stage.stage_type,
            event_type=f"approval_{approval.status}",
            severity="success" if approval.status == "approved" else "warning",
            message=resolution.message,
            metadata={"approval_id": approval.approval_id, "decided_by": decided_by},
        )
        self._refresh_workflow_progress(wf)
        self._db.commit()

        if spawn_background and wf.status == WorkflowState.QUEUED.value:
            self._spawn_background_runner(wf.workflow_id)
        return self._serialize_execution(wf)

    # ------------------------------------------------------------------
    # Querying & Monitoring
    # ------------------------------------------------------------------

    def list_project_workflows(self, project_id: str) -> list[WorkflowExecutionResponse]:
        self._require_project(project_id)
        rows = list(
            self._db.scalars(
                select(WorkflowExecutionModel)
                .where(WorkflowExecutionModel.project_id == project_id)
                .order_by(WorkflowExecutionModel.created_at.desc())
            ).all()
        )
        return [self._serialize_execution(r) for r in rows]

    def get_workflow_execution(self, workflow_id: str) -> WorkflowExecutionResponse:
        return self._serialize_execution(self._require_execution(workflow_id))

    def get_workflow_status(self, workflow_id: str) -> WorkflowStatusSummaryResponse:
        wf = self._require_execution(workflow_id)
        stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel).where(
                    WorkflowStageExecutionModel.workflow_id == workflow_id
                )
            ).all()
        )
        summary = self._engine.execution_manager.compute_workflow_progress(
            [
                {
                    "status": st.status,
                    "progress_percent": st.progress_percent,
                    "progress_source": st.progress_source,
                }
                for st in stages
            ]
        )
        return WorkflowStatusSummaryResponse(
            workflow_id=wf.workflow_id,
            project_id=wf.project_id,
            status=wf.status,
            progress_percent=summary.progress_percent,
            progress_source=summary.progress_source.value,
            current_stage_type=wf.current_stage_type,
            completed_stages=summary.completed_stages,
            total_stages=summary.total_stages,
            running_stages=summary.running_stages,
            waiting_approval_count=summary.waiting_approval_stages,
            failed_stages=summary.failed_stages,
            pause_requested=bool(wf.pause_requested),
            cancel_requested=bool(wf.cancel_requested),
            updated_at=wf.updated_at,
        )

    def list_workflow_events(self, workflow_id: str, limit: int = 100) -> list[WorkflowEventResponse]:
        self._require_execution(workflow_id)
        rows = list(
            self._db.scalars(
                select(WorkflowEventModel)
                .where(WorkflowEventModel.workflow_id == workflow_id)
                .order_by(WorkflowEventModel.created_at.desc())
                .limit(max(1, min(500, limit)))
            ).all()
        )
        return [self._serialize_event(r) for r in rows]

    def list_workflow_stages(self, workflow_id: str) -> list[WorkflowStageExecutionResponse]:
        self._require_execution(workflow_id)
        rows = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel)
                .where(WorkflowStageExecutionModel.workflow_id == workflow_id)
                .order_by(WorkflowStageExecutionModel.stage_order.asc())
            ).all()
        )
        return [self._serialize_stage(r) for r in rows]

    def list_workflow_attempts(self, workflow_id: str) -> list[WorkflowAttemptResponse]:
        self._require_execution(workflow_id)
        rows = list(
            self._db.scalars(
                select(WorkflowAttemptModel)
                .where(WorkflowAttemptModel.workflow_id == workflow_id)
                .order_by(WorkflowAttemptModel.started_at.desc())
            ).all()
        )
        return [self._serialize_attempt(r) for r in rows]

    def get_recovery_triage(self, workflow_id: str) -> RecoveryTriagePlan:
        wf = self._require_execution(workflow_id)
        stages = list(
            self._db.scalars(
                select(WorkflowStageExecutionModel).where(
                    WorkflowStageExecutionModel.workflow_id == workflow_id
                )
            ).all()
        )
        pending_app = (
            self._db.scalar(
                select(WorkflowApprovalModel.approval_id)
                .where(
                    WorkflowApprovalModel.workflow_id == workflow_id,
                    WorkflowApprovalModel.status == "pending",
                )
                .limit(1)
            )
            is not None
        )
        return self._engine.checkpoint_manager.compute_recovery_triage(
            workflow_id=workflow_id,
            stage_states={s.stage_type: StageState(s.status) for s in stages},
            has_pending_approval=pending_app,
            publish_stage_active=any(
                s.stage_type == StageType.YOUTUBE_PUBLISH.value for s in stages
            ),
        )

    def get_monitoring_overview(self, project_id: str | None = None) -> MonitoringOverviewResponse:
        stmt = select(WorkflowExecutionModel).order_by(WorkflowExecutionModel.updated_at.desc())
        if project_id:
            stmt = stmt.where(WorkflowExecutionModel.project_id == project_id)
        all_rows = list(self._db.scalars(stmt).all())

        active_vals = {s.value for s in ACTIVE_WORKFLOW_STATES}
        active_count = sum(1 for r in all_rows if r.status in active_vals)
        waiting_count = sum(1 for r in all_rows if r.status == WorkflowState.WAITING_FOR_APPROVAL.value)
        failed_count = sum(1 for r in all_rows if r.status == WorkflowState.FAILED.value)
        completed_count = sum(1 for r in all_rows if r.status == WorkflowState.COMPLETED.value)
        paused_count = sum(
            1 for r in all_rows if r.status in {WorkflowState.PAUSED.value, WorkflowState.PAUSE_REQUESTED.value}
        )

        rt = self._runtime.get_runtime_status()
        pending_approvals = self.list_pending_approvals(project_id=project_id)

        return MonitoringOverviewResponse(
            total_workflows=len(all_rows),
            active_workflows=active_count,
            waiting_approval_workflows=waiting_count,
            failed_workflows=failed_count,
            completed_workflows=completed_count,
            paused_workflows=paused_count,
            runtime_connected=bool(rt.connected),
            runtime_session_id=rt.active_session_id,
            recent_executions=[self._serialize_execution(r) for r in all_rows[:20]],
            pending_approvals=pending_approvals,
        )

    def get_monitoring_resources(self) -> MonitoringResourcesResponse:
        rt = self._runtime.get_runtime_status()
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        gpu_res = model_svc.get_gpu_resources()
        cache = model_svc.get_cache_summary()
        agent_svc = AgentWorkerService(self._db, self._settings, runtime_service=self._runtime)
        agents_status = agent_svc.list_agents_status()

        devices = [d.model_dump(mode="json") for d in gpu_res.devices]
        reservations = [r.model_dump(mode="json") for r in gpu_res.reservations]
        cached_count = int(cache.cached_models_count)
        loaded_count = len(gpu_res.loaded_models)
        agent_dicts = [a.model_dump(mode="json") for a in agents_status.agents]

        return MonitoringResourcesResponse(
            runtime_connected=bool(rt.connected),
            runtime_type=rt.provider.value if hasattr(rt.provider, "value") else str(rt.provider),
            runtime_session_id=rt.active_session_id,
            gpu_count=len(devices),
            devices=devices,
            active_reservations=reservations,
            cached_models_count=cached_count,
            loaded_models_count=loaded_count,
            agents=agent_dicts,
        )
