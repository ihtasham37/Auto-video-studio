"""Production recovery, runtime disconnect handling, and backend startup reconciliation."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import (
    AgentWorkerTaskModel,
    ProductionJobModel,
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
    RenderAttemptModel,
    RenderJobModel,
    VisualGenerationAttemptModel,
    VisualGenerationJobModel,
    VisualModelExecutionModel,
    VisualSceneModel,
    VoiceGenerationJobModel,
    WorkflowAttemptModel,
    WorkflowEventModel,
    WorkflowExecutionModel,
    WorkflowStageExecutionModel,
    YouTubeUploadJobModel,
)
from app.schemas.project import (
    CheckpointResponse,
    JobStatus,
    ProductionJobResponse,
    ProjectLifecycleState,
    ProjectResumeResponse,
    RecoveryPlanResponse,
    StageStatus,
)
from app.services.checkpoint_service import CheckpointService
from storage.project_storage import ProjectStorageProvider

logger = get_logger("docustudio.recovery")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RecoveryService:
    """Coordinates stage-aware recovery, startup reconciliation, and runtime disconnect preservation."""

    def __init__(
        self,
        db: Session,
        storage: ProjectStorageProvider,
        settings: Settings,
    ) -> None:
        self._db = db
        self._storage = storage
        self._settings = settings
        self._checkpoints = CheckpointService(db, storage, settings)

    def inspect_recovery(self, project: ProjectModel) -> RecoveryPlanResponse:
        stages = list(
            self._db.scalars(
                select(ProjectStageModel)
                .where(ProjectStageModel.project_id == project.project_id)
                .order_by(ProjectStageModel.stage_order.asc())
            ).all()
        )
        assets = list(
            self._db.scalars(
                select(ProjectAssetModel).where(ProjectAssetModel.project_id == project.project_id)
            ).all()
        )
        latest = self._checkpoints.get_latest_valid_checkpoint(project.project_id)

        completed_stages = [
            st.stage_name for st in stages if st.stage_status == StageStatus.COMPLETED.value
        ]
        next_incomplete = next(
            (st for st in stages if st.stage_status != StageStatus.COMPLETED.value),
            None,
        )

        missing_assets: list[str] = []
        corrupted_assets: list[str] = []
        verified_count = 0
        for asset in assets:
            integrity = self._storage.verify_asset_checksum(
                project.project_id,
                asset.storage_path,
                asset.checksum,
            )
            if not integrity.exists:
                missing_assets.append(asset.filename)
            elif not integrity.checksum_valid:
                corrupted_assets.append(asset.filename)
            else:
                verified_count += 1

        recoverable = next_incomplete is not None and (
            project.project_status
            in {
                ProjectLifecycleState.RECOVERABLE.value,
                ProjectLifecycleState.FAILED.value,
                ProjectLifecycleState.IN_PROGRESS.value,
            }
            or len(completed_stages) > 0
            or latest is not None
        )

        if next_incomplete is None and stages:
            diag = "All documentary production stages are completed."
        elif missing_assets or corrupted_assets:
            diag = (
                f"Resume point '{next_incomplete.stage_name}' identified, "
                f"with {len(missing_assets)} missing and {len(corrupted_assets)} corrupted asset(s)."
            )
        elif latest is not None:
            diag = (
                f"Latest valid checkpoint '{latest.checkpoint_name}' ready; "
                f"{len(completed_stages)}/{len(stages)} stages completed, resume at '{next_incomplete.stage_name}'."
            )
        else:
            diag = f"Ready to start or resume from stage '{next_incomplete.stage_name if next_incomplete else 'Research'}'."

        return RecoveryPlanResponse(
            project_id=project.project_id,
            recoverable=recoverable,
            latest_checkpoint_id=latest.checkpoint_id if latest else None,
            latest_checkpoint_name=latest.checkpoint_name if latest else None,
            latest_checkpoint_at=latest.created_at if latest else None,
            completed_stages=completed_stages,
            resume_from_stage=next_incomplete.stage_name if next_incomplete else None,
            resume_from_stage_order=next_incomplete.stage_order if next_incomplete else None,
            verified_asset_count=verified_count,
            missing_assets=missing_assets,
            corrupted_assets=corrupted_assets,
            diagnostic_message=diag,
        )

    def resume_project(
        self,
        project: ProjectModel,
        *,
        checkpoint_id: str | None = None,
        runtime_session_id: str | None = None,
        project_serializer: Any = None,
    ) -> ProjectResumeResponse:
        restored_model, recovery_plan = self._checkpoints.restore_checkpoint(
            project,
            checkpoint_id=checkpoint_id,
        )
        now = _utcnow()
        resume_stage = recovery_plan.resume_from_stage

        job = ProductionJobModel(
            job_id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project.project_id,
            job_type="checkpoint_recovery",
            status=(
                JobStatus.COMPLETED.value
                if resume_stage is None
                else JobStatus.QUEUED.value
            ),
            progress=int(project.progress),
            current_stage=resume_stage,
            runtime_session_id=runtime_session_id,
            started_at=now,
            completed_at=now if resume_stage is None else None,
            error_message=None,
        )
        self._db.add(job)

        if resume_stage is not None:
            project.project_status = (
                ProjectLifecycleState.IN_PROGRESS.value
                if runtime_session_id
                else ProjectLifecycleState.CONFIGURED.value
            )
            project.current_stage = resume_stage
        else:
            project.project_status = ProjectLifecycleState.COMPLETED.value
            project.current_stage = None
        project.last_error = None
        project.updated_at = now

        self._db.flush()
        self._storage.write_project_manifest(
            project.project_id,
            {
                **self._checkpoints.build_config_snapshot(project),
                "project_id": project.project_id,
                "project_status": project.project_status,
                "progress": int(project.progress),
                "current_stage": project.current_stage,
                "updated_at": now.isoformat(),
            },
        )

        restored_dto = (
            CheckpointResponse(
                checkpoint_id=restored_model.checkpoint_id,
                project_id=restored_model.project_id,
                job_id=restored_model.job_id,
                checkpoint_name=restored_model.checkpoint_name,
                stage_name=restored_model.stage_name,
                stage_order=restored_model.stage_order,
                progress=restored_model.progress,
                state_data=restored_model.state_data or {},
                is_valid=True,
                created_at=restored_model.created_at,
            )
            if restored_model is not None
            else None
        )

        job_dto = ProductionJobResponse(
            job_id=job.job_id,
            project_id=job.project_id,
            job_type=job.job_type,
            status=JobStatus(job.status),
            progress=job.progress,
            current_stage=job.current_stage,
            runtime_session_id=job.runtime_session_id,
            started_at=job.started_at,
            completed_at=job.completed_at,
            error_message=job.error_message,
        )

        project_dto = project_serializer(project)
        return ProjectResumeResponse(
            project=project_dto,
            job=job_dto,
            restored_checkpoint=restored_dto,
            recovery=recovery_plan,
            resumed_from_stage=resume_stage,
        )

    def _reconcile_phase7_jobs(
        self,
        *,
        session_ids: list[str] | None,
        reason: str,
    ) -> int:
        """Mark interrupted Phase 7 voice jobs & worker tasks while preserving completed sections/scripts."""
        now = _utcnow()
        count = 0

        task_stmt = select(AgentWorkerTaskModel).where(
            AgentWorkerTaskModel.status.in_(["queued", "running"])
        )
        if session_ids is not None:
            if not session_ids:
                return 0
            task_stmt = task_stmt.where(AgentWorkerTaskModel.runtime_session_id.in_(session_ids))
        for task in self._db.scalars(task_stmt).all():
            task.status = "interrupted"
            task.error_code = "RUNTIME_DISCONNECTED"
            task.error_message = reason
            task.message = reason
            task.completed_at = now
            task.updated_at = now
            count += 1

        vjob_stmt = select(VoiceGenerationJobModel).where(
            VoiceGenerationJobModel.status.in_(["queued", "running"])
        )
        if session_ids is not None:
            vjob_stmt = vjob_stmt.where(VoiceGenerationJobModel.runtime_session_id.in_(session_ids))
        for vjob in self._db.scalars(vjob_stmt).all():
            vjob.status = "interrupted"
            vjob.error_message = reason
            vjob.completed_at = now
            vjob.updated_at = now
            count += 1

        return count

    def _reconcile_phase8_jobs(
        self,
        *,
        session_ids: list[str] | None,
        reason: str,
    ) -> int:
        """Mark interrupted Phase 8 visual jobs/attempts/executions/scenes while keeping completed scenes & assets."""
        now = _utcnow()
        count = 0

        vjob_stmt = select(VisualGenerationJobModel).where(
            VisualGenerationJobModel.status.in_(["queued", "running"])
        )
        if session_ids is not None:
            if not session_ids:
                return 0
            vjob_stmt = vjob_stmt.where(VisualGenerationJobModel.runtime_session_id.in_(session_ids))

        interrupted_job_ids: list[str] = []
        for vjob in self._db.scalars(vjob_stmt).all():
            vjob.status = "interrupted"
            vjob.error_message = reason
            vjob.completed_at = now
            vjob.updated_at = now
            interrupted_job_ids.append(vjob.visual_job_id)
            count += 1

        att_stmt = select(VisualGenerationAttemptModel).where(
            VisualGenerationAttemptModel.status.in_(["queued", "running"])
        )
        if session_ids is not None:
            if interrupted_job_ids:
                att_stmt = att_stmt.where(
                    VisualGenerationAttemptModel.visual_job_id.in_(interrupted_job_ids)
                )
            else:
                att_stmt = att_stmt.where(VisualGenerationAttemptModel.attempt_id == "__none__")

        interrupted_attempt_ids: list[str] = []
        interrupted_scene_ids: list[str] = []
        for att in self._db.scalars(att_stmt).all():
            att.status = "interrupted"
            att.error_code = "RUNTIME_DISCONNECTED"
            att.error_message = reason
            att.completed_at = now
            att.updated_at = now
            interrupted_attempt_ids.append(att.attempt_id)
            interrupted_scene_ids.append(att.scene_id)
            count += 1

        exec_stmt = select(VisualModelExecutionModel).where(
            VisualModelExecutionModel.status == "running"
        )
        if session_ids is not None:
            if interrupted_attempt_ids:
                exec_stmt = exec_stmt.where(
                    VisualModelExecutionModel.attempt_id.in_(interrupted_attempt_ids)
                )
            else:
                exec_stmt = exec_stmt.where(VisualModelExecutionModel.execution_id == "__none__")
        for exc_row in self._db.scalars(exec_stmt).all():
            exc_row.status = "interrupted"
            exc_row.error_message = reason
            exc_row.completed_at = now
            count += 1

        scene_stmt = select(VisualSceneModel).where(
            VisualSceneModel.generation_status.in_(["generating_image", "generating_video", "validating"])
        )
        if session_ids is not None:
            if interrupted_scene_ids:
                scene_stmt = scene_stmt.where(VisualSceneModel.scene_id.in_(interrupted_scene_ids))
            else:
                scene_stmt = scene_stmt.where(VisualSceneModel.scene_id == "__none__")
        for scene in self._db.scalars(scene_stmt).all():
            scene.generation_status = "interrupted"
            scene.last_error = reason
            scene.updated_at = now
            count += 1

        return count

    def _reconcile_phase9_jobs(
        self,
        *,
        session_ids: list[str] | None,
        reason: str,
    ) -> int:
        """Mark interrupted Phase 9 render jobs & attempts while preserving timelines, versions, and completed exports."""
        now = _utcnow()
        count = 0

        rjob_stmt = select(RenderJobModel).where(
            RenderJobModel.status.in_(["queued", "running"])
        )
        if session_ids is not None:
            if not session_ids:
                return 0
            rjob_stmt = rjob_stmt.where(RenderJobModel.runtime_session_id.in_(session_ids))

        interrupted_job_ids: list[str] = []
        for rjob in self._db.scalars(rjob_stmt).all():
            rjob.status = "interrupted"
            rjob.error_code = "RENDER_INTERRUPTED"
            rjob.error_message = reason
            rjob.current_step = "Interrupted"
            rjob.completed_at = now
            rjob.updated_at = now
            interrupted_job_ids.append(rjob.render_job_id)
            count += 1

        att_stmt = select(RenderAttemptModel).where(
            RenderAttemptModel.status.in_(["queued", "running"])
        )
        if session_ids is not None:
            if interrupted_job_ids:
                att_stmt = att_stmt.where(
                    RenderAttemptModel.render_job_id.in_(interrupted_job_ids)
                )
            else:
                att_stmt = att_stmt.where(RenderAttemptModel.attempt_id == "__none__")

        for att in self._db.scalars(att_stmt).all():
            att.status = "interrupted"
            att.error_code = "RENDER_INTERRUPTED"
            att.error_message = reason
            att.completed_at = now
            count += 1

        return count

    def _reconcile_phase10_uploads(self, *, reason: str) -> int:
        """Mark interrupted Phase 10 YouTube upload jobs safely without discarding partial video IDs or URIs."""
        now = _utcnow()
        count = 0
        rows = list(
            self._db.scalars(
                select(YouTubeUploadJobModel).where(
                    YouTubeUploadJobModel.status.in_(["queued", "uploading", "processing_thumbnail"])
                )
            ).all()
        )
        for job in rows:
            job.status = "interrupted"
            job.error_code = "YOUTUBE_UPLOAD_INTERRUPTED"
            job.error_message = reason
            job.updated_at = now
            count += 1
        return count

    def _reconcile_phase11_workflows(
        self,
        *,
        session_ids: list[str] | None,
        reason: str,
    ) -> int:
        """Move interrupted Phase 11 workflow runs to RECOVERING while preserving completed stages."""
        now = _utcnow()
        count = 0
        wf_stmt = select(WorkflowExecutionModel).where(
            WorkflowExecutionModel.status.in_(
                ["QUEUED", "RUNNING", "PAUSE_REQUESTED", "CANCEL_REQUESTED"]
            )
        )
        if session_ids is not None:
            if not session_ids:
                return 0
            wf_stmt = wf_stmt.where(WorkflowExecutionModel.runtime_session_id.in_(session_ids))

        for wf in self._db.scalars(wf_stmt).all():
            stages = list(
                self._db.scalars(
                    select(WorkflowStageExecutionModel).where(
                        WorkflowStageExecutionModel.workflow_id == wf.workflow_id
                    )
                ).all()
            )
            for st in stages:
                if st.status in {"RUNNING", "RETRYING", "QUEUED"}:
                    # Reset interrupted in-flight stage to READY unless completed
                    st.status = "READY"
                    st.error_category = "runtime_disconnect"
                    st.error_message = reason
                    st.updated_at = now
                    count += 1
            for att in self._db.scalars(
                select(WorkflowAttemptModel).where(
                    WorkflowAttemptModel.workflow_id == wf.workflow_id,
                    WorkflowAttemptModel.status == "running",
                )
            ).all():
                att.status = "interrupted"
                att.failure_category = "runtime_disconnect"
                att.error_message = reason
                att.completed_at = now

            wf.status = "RECOVERING"
            wf.error_category = "runtime_disconnect"
            wf.error_message = reason
            wf.updated_at = now
            self._db.add(
                WorkflowEventModel(
                    event_id=f"wev_{uuid.uuid4().hex[:12]}",
                    workflow_id=wf.workflow_id,
                    project_id=wf.project_id,
                    event_type="workflow_recovery_reconciled",
                    severity="warning",
                    message=reason,
                    metadata_json={
                        "preserved_completed": [
                            s.stage_type for s in stages if s.status == "COMPLETED"
                        ]
                    },
                    created_at=now,
                )
            )
            count += 1
        return count

    def handle_runtime_disconnect(
        self,
        *,
        session_ids: list[str],
        reason: str = "GPU runtime disconnected during execution.",
    ) -> int:
        """Mark running jobs tied to disconnected runtimes as interrupted and save recovery checkpoints."""
        if not session_ids:
            return 0

        now = _utcnow()
        stmt = select(ProductionJobModel).where(
            ProductionJobModel.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
            ProductionJobModel.runtime_session_id.in_(session_ids),
        )
        affected_jobs = list(self._db.scalars(stmt).all())
        phase7_count = self._reconcile_phase7_jobs(session_ids=session_ids, reason=reason)
        phase8_count = self._reconcile_phase8_jobs(session_ids=session_ids, reason=reason)
        phase9_count = self._reconcile_phase9_jobs(session_ids=session_ids, reason=reason)
        phase11_count = self._reconcile_phase11_workflows(session_ids=session_ids, reason=reason)
        if not affected_jobs and phase7_count == 0 and phase8_count == 0 and phase9_count == 0 and phase11_count == 0:
            return 0

        touched_projects: dict[str, ProjectModel] = {}
        for job in affected_jobs:
            job.status = JobStatus.INTERRUPTED.value
            job.completed_at = now
            job.error_message = reason

            project = self._db.get(ProjectModel, job.project_id)
            if project is None:
                continue

            stages = list(
                self._db.scalars(
                    select(ProjectStageModel)
                    .where(ProjectStageModel.project_id == project.project_id)
                    .order_by(ProjectStageModel.stage_order.asc())
                ).all()
            )
            for st in stages:
                if st.stage_status == StageStatus.RUNNING.value:
                    st.stage_status = StageStatus.INTERRUPTED.value

            project.project_status = ProjectLifecycleState.RECOVERABLE.value
            project.last_error = reason
            project.updated_at = now
            touched_projects[project.project_id] = project

            if project.auto_checkpoint_recovery:
                self._checkpoints.create_checkpoint(
                    project,
                    checkpoint_name=f"Auto Recovery · {job.current_stage or project.current_stage or 'Interrupted'}",
                    job_id=job.job_id,
                    stage_name=job.current_stage or project.current_stage,
                    progress_override=int(job.progress),
                    runtime_session={
                        "session_id": job.runtime_session_id,
                        "status": "disconnected",
                        "reason": reason,
                    },
                    automatic=True,
                )

            self._storage.write_project_manifest(
                project.project_id,
                {
                    **self._checkpoints.build_config_snapshot(project),
                    "project_id": project.project_id,
                    "project_status": project.project_status,
                    "progress": int(project.progress),
                    "current_stage": project.current_stage,
                    "last_error": reason,
                    "updated_at": now.isoformat(),
                },
            )

        self._db.flush()
        logger.warning(
            "Preserved %d interrupted project(s), %d Phase 7 record(s), %d Phase 8 record(s), and %d Phase 9 render(s) after runtime disconnect",
            len(touched_projects),
            phase7_count,
            phase8_count,
            phase9_count,
        )
        return len(affected_jobs) + phase7_count + phase8_count + phase9_count

    def run_startup_recovery(self) -> int:
        """Reconcile any jobs left in 'running' state after an unexpected backend restart."""
        now = _utcnow()
        from app.services.model_service import reconcile_model_sessions

        orphaned_jobs = list(
            self._db.scalars(
                select(ProductionJobModel).where(
                    ProductionJobModel.status == JobStatus.RUNNING.value
                )
            ).all()
        )
        reason = "Backend restarted while production job was active; project marked recoverable."
        for job in orphaned_jobs:
            job.status = JobStatus.INTERRUPTED.value
            job.completed_at = now
            job.error_message = reason

            project = self._db.get(ProjectModel, job.project_id)
            if project is None:
                continue

            stages = list(
                self._db.scalars(
                    select(ProjectStageModel)
                    .where(ProjectStageModel.project_id == project.project_id)
                    .order_by(ProjectStageModel.stage_order.asc())
                ).all()
            )
            for st in stages:
                if st.stage_status == StageStatus.RUNNING.value:
                    st.stage_status = StageStatus.INTERRUPTED.value

            project.project_status = ProjectLifecycleState.RECOVERABLE.value
            project.last_error = reason
            project.updated_at = now

            if project.auto_checkpoint_recovery:
                self._checkpoints.create_checkpoint(
                    project,
                    checkpoint_name=f"Startup Recovery · {job.current_stage or project.current_stage or 'Stage'}",
                    job_id=job.job_id,
                    stage_name=job.current_stage or project.current_stage,
                    progress_override=int(job.progress),
                    runtime_session={
                        "session_id": job.runtime_session_id,
                        "status": "backend_restarted",
                    },
                    automatic=True,
                )

            self._storage.write_project_manifest(
                project.project_id,
                {
                    **self._checkpoints.build_config_snapshot(project),
                    "project_id": project.project_id,
                    "project_status": project.project_status,
                    "progress": int(project.progress),
                    "current_stage": project.current_stage,
                    "last_error": reason,
                    "updated_at": now.isoformat(),
                },
            )

        reconciled_models = reconcile_model_sessions(
            self._db,
            session_ids=None,
            reason="Backend restarted; GPU reservations cleared until worker reconnects.",
        )
        reconciled_phase7 = self._reconcile_phase7_jobs(session_ids=None, reason=reason)
        reconciled_phase8 = self._reconcile_phase8_jobs(session_ids=None, reason=reason)
        reconciled_phase9 = self._reconcile_phase9_jobs(session_ids=None, reason=reason)
        reconciled_phase10 = self._reconcile_phase10_uploads(
            reason="Backend restarted while YouTube upload was active; job can be safely retried without duplicate upload."
        )
        reconciled_phase11 = self._reconcile_phase11_workflows(
            session_ids=None,
            reason="Backend restarted during workflow execution; completed stages preserved and workflow set to RECOVERING.",
        )
        total_reconciled = (
            len(orphaned_jobs)
            + reconciled_models
            + reconciled_phase7
            + reconciled_phase8
            + reconciled_phase9
            + reconciled_phase10
            + reconciled_phase11
        )
        if total_reconciled > 0:
            self._db.flush()
            logger.info(
                "Startup recovery reconciled %d interrupted job(s), %d Phase 7 task(s), %d Phase 8 record(s), %d Phase 9 render(s), %d Phase 10 upload(s), %d Phase 11 workflow record(s), and %d model/GPU record(s)",
                len(orphaned_jobs),
                reconciled_phase7,
                reconciled_phase8,
                reconciled_phase9,
                reconciled_phase10,
                reconciled_phase11,
                reconciled_models,
            )
        return total_reconciled
