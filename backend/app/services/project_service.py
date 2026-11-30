"""Database-backed project CRUD, asset tracking, progress, and recovery coordination."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.models import (
    CheckpointModel,
    ProductionJobModel,
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
)
from app.schemas.project import (
    CANONICAL_PRODUCTION_STAGES,
    AspectRatio,
    AssetType,
    CheckpointCreateRequest,
    CheckpointResponse,
    JobStatus,
    ProductionJobResponse,
    ProductionMode,
    Project,
    ProjectAssetResponse,
    ProjectAssetsListResponse,
    ProjectCreateRequest,
    ProjectDeleteResponse,
    ProjectDetailResponse,
    ProjectHistoryResponse,
    ProjectLifecycleState,
    ProjectListResponse,
    ProjectProgressResponse,
    ProjectResumeRequest,
    ProjectResumeResponse,
    ProjectStageResponse,
    ProjectUpdateRequest,
    StageStatus,
    StorageSummaryResponse,
)
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from app.services.recovery_service import RecoveryService
from storage.project_storage import ProjectStorageProvider, StorageSecurityError

logger = get_logger("docustudio.projects")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProjectService:
    """Transactional SQLite + filesystem service for DocuStudio_AI projects."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        storage: ProjectStorageProvider | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or resolve_project_storage(settings)
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._recovery = RecoveryService(db, self._storage, settings)

    def _require_project(self, project_id: str) -> ProjectModel:
        project = self._db.get(ProjectModel, project_id)
        if project is None:
            raise AppException(
                message=f"Project '{project_id}' was not found.",
                code="PROJECT_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return project

    def _serialize_project(self, model: ProjectModel) -> Project:
        stages = list(
            self._db.scalars(
                select(ProjectStageModel)
                .where(ProjectStageModel.project_id == model.project_id)
                .order_by(ProjectStageModel.stage_order.asc())
            ).all()
        )
        completed_stages = [
            st.stage_name for st in stages if st.stage_status == StageStatus.COMPLETED.value
        ]
        asset_count = int(
            self._db.scalar(
                select(func.count())
                .select_from(ProjectAssetModel)
                .where(ProjectAssetModel.project_id == model.project_id)
            )
            or 0
        )
        checkpoint_count = int(
            self._db.scalar(
                select(func.count())
                .select_from(CheckpointModel)
                .where(CheckpointModel.project_id == model.project_id)
            )
            or 0
        )
        latest_chk = self._db.scalar(
            select(CheckpointModel)
            .where(CheckpointModel.project_id == model.project_id)
            .order_by(CheckpointModel.created_at.desc())
            .limit(1)
        )
        usage_bytes = self._storage.get_project_usage_bytes(model.project_id)

        return Project(
            id=model.project_id,
            project_id=model.project_id,
            project_name=model.project_name,
            title=model.project_name,
            description=model.description,
            youtube_channel=model.youtube_channel,
            production_mode=ProductionMode(model.production_mode),
            mode_locked=bool(model.mode_locked),
            video_type=model.video_type,
            video_style=model.video_style,
            resolution=model.resolution,
            duration=int(model.duration),
            aspect_ratio=AspectRatio(model.aspect_ratio),
            motion_style=model.motion_style,
            voice_settings=dict(model.voice_settings or {}),
            subtitle_settings=dict(model.subtitle_settings or {}),
            music_settings=dict(model.music_settings or {}),
            auto_checkpoint_recovery=bool(model.auto_checkpoint_recovery),
            status=ProjectLifecycleState(model.project_status),
            project_status=ProjectLifecycleState(model.project_status),
            progress=int(model.progress),
            current_stage=model.current_stage,
            completed_stages=completed_stages,
            last_error=model.last_error,
            asset_count=asset_count,
            checkpoint_count=checkpoint_count,
            storage_usage_bytes=usage_bytes,
            latest_checkpoint_id=latest_chk.checkpoint_id if latest_chk else None,
            latest_checkpoint_at=latest_chk.created_at if latest_chk else None,
            created_at=model.created_at,
            updated_at=model.updated_at,
            last_opened_at=model.last_opened_at,
        )

    def _serialize_stage(self, st: ProjectStageModel) -> ProjectStageResponse:
        return ProjectStageResponse(
            stage_id=st.stage_id,
            project_id=st.project_id,
            stage_name=st.stage_name,
            stage_status=StageStatus(st.stage_status),
            stage_order=int(st.stage_order),
            progress=int(st.progress),
            started_at=st.started_at,
            completed_at=st.completed_at,
        )

    def _serialize_job(self, job: ProductionJobModel) -> ProductionJobResponse:
        return ProductionJobResponse(
            job_id=job.job_id,
            project_id=job.project_id,
            job_type=job.job_type,
            status=JobStatus(job.status),
            progress=int(job.progress),
            current_stage=job.current_stage,
            runtime_session_id=job.runtime_session_id,
            started_at=job.started_at,
            completed_at=job.completed_at,
            error_message=job.error_message,
        )

    def _serialize_asset(self, asset: ProjectAssetModel) -> ProjectAssetResponse:
        integrity = self._storage.verify_asset_checksum(
            asset.project_id,
            asset.storage_path,
            asset.checksum,
        )
        return ProjectAssetResponse(
            asset_id=asset.asset_id,
            project_id=asset.project_id,
            stage_id=asset.stage_id,
            filename=asset.filename,
            asset_type=AssetType(asset.asset_type),
            storage_path=asset.storage_path,
            file_size=int(asset.file_size),
            mime_type=asset.mime_type,
            checksum=asset.checksum,
            exists_on_disk=integrity.exists,
            checksum_valid=integrity.checksum_valid,
            created_at=asset.created_at,
        )

    def _write_manifest(self, model: ProjectModel) -> None:
        self._storage.write_project_manifest(
            model.project_id,
            {
                **self._checkpoints.build_config_snapshot(model),
                "project_id": model.project_id,
                "project_status": model.project_status,
                "progress": int(model.progress),
                "current_stage": model.current_stage,
                "created_at": model.created_at.isoformat(),
                "updated_at": model.updated_at.isoformat(),
            },
        )

    def create_project(self, payload: ProjectCreateRequest) -> Project:
        now = _utcnow()
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        initial_stage = CANONICAL_PRODUCTION_STAGES[0][1]

        model = ProjectModel(
            project_id=project_id,
            project_name=payload.project_name.strip(),
            description=payload.description.strip(),
            youtube_channel=payload.youtube_channel.strip(),
            production_mode=payload.production_mode.value,
            mode_locked=True,
            video_type=payload.video_type.strip(),
            video_style=payload.video_style.strip(),
            resolution=payload.resolution.strip(),
            duration=int(payload.duration),
            aspect_ratio=payload.aspect_ratio.value,
            motion_style=payload.motion_style.strip(),
            voice_settings=dict(payload.voice_settings),
            subtitle_settings=dict(payload.subtitle_settings),
            music_settings=dict(payload.music_settings),
            auto_checkpoint_recovery=bool(payload.auto_checkpoint_recovery),
            project_status=ProjectLifecycleState.CONFIGURED.value,
            progress=0,
            current_stage=initial_stage,
            last_error=None,
            created_at=now,
            updated_at=now,
            last_opened_at=now,
        )

        workspace_created = False
        try:
            self._storage.initialize_project_workspace(
                project_id,
                {
                    **self._checkpoints.build_config_snapshot(model),
                    "project_id": project_id,
                    "project_status": model.project_status,
                    "progress": 0,
                    "current_stage": initial_stage,
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                },
            )
            workspace_created = True

            self._db.add(model)
            for order, stage_name in CANONICAL_PRODUCTION_STAGES:
                self._db.add(
                    ProjectStageModel(
                        stage_id=f"stg_{project_id}_{order:02d}",
                        project_id=project_id,
                        stage_name=stage_name,
                        stage_status=StageStatus.PENDING.value,
                        stage_order=order,
                        progress=0,
                    )
                )
            self._db.flush()

            if payload.auto_checkpoint_recovery:
                self._checkpoints.create_checkpoint(
                    model,
                    checkpoint_name="Initial Configuration",
                    stage_name=initial_stage,
                    progress_override=0,
                    automatic=True,
                )

            self._db.commit()
            self._db.refresh(model)
        except Exception:
            self._db.rollback()
            if workspace_created:
                try:
                    self._storage.delete_project_workspace(project_id)
                except Exception:
                    pass
            raise

        logger.info(
            "Created persistent project",
            extra={
                "extra_data": {
                    "project_id": project_id,
                    "production_mode": model.production_mode,
                }
            },
        )
        return self._serialize_project(model)

    def list_projects(
        self,
        *,
        search: str | None = None,
        status_filter: ProjectLifecycleState | None = None,
        production_mode: ProductionMode | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ProjectListResponse:
        conditions = []
        if status_filter is not None:
            conditions.append(ProjectModel.project_status == status_filter.value)
        if production_mode is not None:
            conditions.append(ProjectModel.production_mode == production_mode.value)
        if search and search.strip():
            term = f"%{search.strip()}%"
            conditions.append(
                or_(
                    ProjectModel.project_name.ilike(term),
                    ProjectModel.description.ilike(term),
                    ProjectModel.youtube_channel.ilike(term),
                    ProjectModel.video_type.ilike(term),
                )
            )

        count_stmt = select(func.count()).select_from(ProjectModel)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
        total = int(self._db.scalar(count_stmt) or 0)

        stmt = select(ProjectModel)
        if conditions:
            stmt = stmt.where(*conditions)
        stmt = (
            stmt.order_by(ProjectModel.updated_at.desc(), ProjectModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list(self._db.scalars(stmt).all())

        return ProjectListResponse(
            items=[self._serialize_project(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_project_detail(self, project_id: str) -> ProjectDetailResponse:
        project = self._require_project(project_id)
        project.last_opened_at = _utcnow()
        self._db.commit()
        self._db.refresh(project)

        stages = [
            self._serialize_stage(st)
            for st in self._db.scalars(
                select(ProjectStageModel)
                .where(ProjectStageModel.project_id == project_id)
                .order_by(ProjectStageModel.stage_order.asc())
            ).all()
        ]
        assets = [
            self._serialize_asset(asset)
            for asset in self._db.scalars(
                select(ProjectAssetModel)
                .where(ProjectAssetModel.project_id == project_id)
                .order_by(ProjectAssetModel.created_at.desc())
            ).all()
        ]
        history = [
            self._serialize_job(job)
            for job in self._db.scalars(
                select(ProductionJobModel)
                .where(ProductionJobModel.project_id == project_id)
                .order_by(ProductionJobModel.started_at.desc())
            ).all()
        ]
        checkpoints = self._checkpoints.list_checkpoints(project_id)
        recovery = self._recovery.inspect_recovery(project)

        return ProjectDetailResponse(
            project=self._serialize_project(project),
            stages=stages,
            assets=assets,
            history=history,
            checkpoints=checkpoints,
            recovery=recovery,
        )

    def update_project(
        self, project_id: str, payload: ProjectUpdateRequest
    ) -> Project:
        project = self._require_project(project_id)

        if (
            payload.production_mode is not None
            and payload.production_mode.value != project.production_mode
        ):
            raise AppException(
                message="Production mode is permanently locked after project creation and cannot be changed.",
                code="PRODUCTION_MODE_LOCKED",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        if payload.mode_locked is False:
            raise AppException(
                message="production_mode must remain locked (mode_locked=True).",
                code="PRODUCTION_MODE_LOCKED",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if payload.project_name is not None:
            project.project_name = payload.project_name.strip()
        if payload.description is not None:
            project.description = payload.description.strip()
        if payload.youtube_channel is not None:
            project.youtube_channel = payload.youtube_channel.strip()
        if payload.video_type is not None:
            project.video_type = payload.video_type.strip()
        if payload.video_style is not None:
            project.video_style = payload.video_style.strip()
        if payload.resolution is not None:
            project.resolution = payload.resolution.strip()
        if payload.duration is not None:
            project.duration = int(payload.duration)
        if payload.aspect_ratio is not None:
            project.aspect_ratio = payload.aspect_ratio.value
        if payload.motion_style is not None:
            project.motion_style = payload.motion_style.strip()
        if payload.voice_settings is not None:
            project.voice_settings = dict(payload.voice_settings)
        if payload.subtitle_settings is not None:
            project.subtitle_settings = dict(payload.subtitle_settings)
        if payload.music_settings is not None:
            project.music_settings = dict(payload.music_settings)
        if payload.auto_checkpoint_recovery is not None:
            project.auto_checkpoint_recovery = bool(payload.auto_checkpoint_recovery)
        if payload.project_status is not None:
            project.project_status = payload.project_status.value
        if payload.progress is not None:
            project.progress = int(payload.progress)
        if payload.current_stage is not None:
            project.current_stage = payload.current_stage
        if payload.last_error is not None:
            project.last_error = payload.last_error

        project.updated_at = _utcnow()
        self._db.commit()
        self._db.refresh(project)
        self._write_manifest(project)
        return self._serialize_project(project)

    def delete_project(self, project_id: str) -> ProjectDeleteResponse:
        project = self._require_project(project_id)
        try:
            self._db.delete(project)
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

        files_removed = self._storage.delete_project_workspace(project_id)
        logger.info(
            "Deleted project and workspace",
            extra={"extra_data": {"project_id": project_id, "files_removed": files_removed}},
        )
        return ProjectDeleteResponse(
            project_id=project_id,
            deleted=True,
            files_removed=files_removed,
        )

    def store_asset(
        self,
        project_id: str,
        *,
        asset_type: AssetType,
        filename: str,
        content: bytes,
        stage_id: str | None = None,
        mime_type: str | None = None,
    ) -> ProjectAssetResponse:
        project = self._require_project(project_id)

        if stage_id is not None:
            stage = self._db.get(ProjectStageModel, stage_id)
            if stage is None or stage.project_id != project_id:
                raise AppException(
                    message=f"Stage '{stage_id}' does not belong to project '{project_id}'.",
                    code="STAGE_NOT_FOUND",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

        try:
            stored = self._storage.save_asset(
                project_id=project_id,
                asset_type=asset_type.value,
                original_filename=filename,
                content=content,
                mime_type=mime_type,
            )
        except StorageSecurityError as exc:
            raise AppException(
                message=str(exc),
                code="INVALID_ASSET_FILE",
                status_code=status.HTTP_400_BAD_REQUEST,
            ) from exc

        asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            stage_id=stage_id,
            filename=stored.filename,
            asset_type=asset_type.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type=stored.mime_type,
            checksum=stored.checksum,
            created_at=_utcnow(),
        )
        try:
            self._db.add(asset)
            project.updated_at = _utcnow()
            self._db.commit()
            self._db.refresh(asset)
        except Exception:
            self._db.rollback()
            self._storage.delete_asset(project_id, stored.storage_path)
            raise

        return self._serialize_asset(asset)

    def list_assets(self, project_id: str) -> ProjectAssetsListResponse:
        self._require_project(project_id)
        rows = list(
            self._db.scalars(
                select(ProjectAssetModel)
                .where(ProjectAssetModel.project_id == project_id)
                .order_by(ProjectAssetModel.created_at.desc())
            ).all()
        )
        serialized = [self._serialize_asset(row) for row in rows]
        total_size = sum(item.file_size for item in serialized)
        missing_count = sum(1 for item in serialized if not item.exists_on_disk)
        corrupted_count = sum(
            1 for item in serialized if item.exists_on_disk and not item.checksum_valid
        )
        return ProjectAssetsListResponse(
            project_id=project_id,
            assets=serialized,
            total_size_bytes=total_size,
            missing_count=missing_count,
            corrupted_count=corrupted_count,
        )

    def delete_asset(self, project_id: str, asset_id: str) -> bool:
        project = self._require_project(project_id)
        asset = self._db.get(ProjectAssetModel, asset_id)
        if asset is None or asset.project_id != project_id:
            raise AppException(
                message=f"Asset '{asset_id}' was not found for project '{project_id}'.",
                code="ASSET_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        rel_path = asset.storage_path
        self._db.delete(asset)
        project.updated_at = _utcnow()
        self._db.commit()
        return self._storage.delete_asset(project_id, rel_path)

    def resolve_asset_download(self, project_id: str, asset_id: str) -> tuple[Any, ProjectAssetModel]:
        self._require_project(project_id)
        asset = self._db.get(ProjectAssetModel, asset_id)
        if asset is None or asset.project_id != project_id:
            raise AppException(
                message=f"Asset '{asset_id}' was not found for project '{project_id}'.",
                code="ASSET_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        try:
            resolved = self._storage._resolve_within_project(project_id, asset.storage_path)  # type: ignore[attr-defined]
        except StorageSecurityError as exc:
            raise AppException(
                message=str(exc),
                code="INVALID_ASSET_PATH",
                status_code=status.HTTP_400_BAD_REQUEST,
            ) from exc

        integrity = self._storage.verify_asset_checksum(
            project_id,
            asset.storage_path,
            asset.checksum,
        )
        if not integrity.exists or not resolved.exists():
            raise AppException(
                message=f"Asset file '{asset.filename}' is missing from disk.",
                code="ASSET_FILE_MISSING",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if not integrity.checksum_valid:
            raise AppException(
                message=f"Asset '{asset.filename}' failed SHA-256 integrity verification.",
                code="ASSET_CHECKSUM_MISMATCH",
                status_code=status.HTTP_409_CONFLICT,
            )
        return resolved, asset

    def get_history(self, project_id: str) -> ProjectHistoryResponse:
        self._require_project(project_id)
        jobs = [
            self._serialize_job(row)
            for row in self._db.scalars(
                select(ProductionJobModel)
                .where(ProductionJobModel.project_id == project_id)
                .order_by(ProductionJobModel.started_at.desc())
            ).all()
        ]
        stages = [
            self._serialize_stage(row)
            for row in self._db.scalars(
                select(ProjectStageModel)
                .where(ProjectStageModel.project_id == project_id)
                .order_by(ProjectStageModel.stage_order.asc())
            ).all()
        ]
        return ProjectHistoryResponse(project_id=project_id, jobs=jobs, stages=stages)

    def get_progress(self, project_id: str) -> ProjectProgressResponse:
        project = self._require_project(project_id)
        stages = [
            self._serialize_stage(row)
            for row in self._db.scalars(
                select(ProjectStageModel)
                .where(ProjectStageModel.project_id == project_id)
                .order_by(ProjectStageModel.stage_order.asc())
            ).all()
        ]
        completed = [st.stage_name for st in stages if st.stage_status == StageStatus.COMPLETED]
        latest = self._checkpoints.get_latest_valid_checkpoint(project_id)
        latest_dto = (
            CheckpointResponse(
                checkpoint_id=latest.checkpoint_id,
                project_id=latest.project_id,
                job_id=latest.job_id,
                checkpoint_name=latest.checkpoint_name,
                stage_name=latest.stage_name,
                stage_order=latest.stage_order,
                progress=latest.progress,
                state_data=latest.state_data or {},
                is_valid=True,
                created_at=latest.created_at,
            )
            if latest
            else None
        )
        recovery = self._recovery.inspect_recovery(project)
        return ProjectProgressResponse(
            project_id=project_id,
            project_status=ProjectLifecycleState(project.project_status),
            progress=int(project.progress),
            current_stage=project.current_stage,
            completed_stages=completed,
            stages=stages,
            latest_checkpoint=latest_dto,
            recovery=recovery,
        )

    def create_checkpoint(
        self, project_id: str, payload: CheckpointCreateRequest
    ) -> CheckpointResponse:
        project = self._require_project(project_id)
        chk = self._checkpoints.create_checkpoint(
            project,
            checkpoint_name=payload.checkpoint_name,
            stage_name=payload.stage_name,
            progress_override=payload.progress,
            runtime_session=(
                {"session_id": payload.runtime_session_id}
                if payload.runtime_session_id
                else None
            ),
            automatic=False,
        )
        project.updated_at = _utcnow()
        self._db.commit()
        self._db.refresh(chk)
        return CheckpointResponse(
            checkpoint_id=chk.checkpoint_id,
            project_id=chk.project_id,
            job_id=chk.job_id,
            checkpoint_name=chk.checkpoint_name,
            stage_name=chk.stage_name,
            stage_order=chk.stage_order,
            progress=chk.progress,
            state_data=chk.state_data or {},
            is_valid=True,
            created_at=chk.created_at,
        )

    def list_checkpoints(self, project_id: str) -> list[CheckpointResponse]:
        self._require_project(project_id)
        return self._checkpoints.list_checkpoints(project_id)

    def restore_checkpoint(
        self, project_id: str, checkpoint_id: str | None = None
    ) -> ProjectDetailResponse:
        project = self._require_project(project_id)
        self._checkpoints.restore_checkpoint(project, checkpoint_id=checkpoint_id)
        self._db.commit()
        self._write_manifest(project)
        return self.get_project_detail(project_id)

    def resume_project(
        self, project_id: str, payload: ProjectResumeRequest
    ) -> ProjectResumeResponse:
        project = self._require_project(project_id)
        result = self._recovery.resume_project(
            project,
            checkpoint_id=payload.checkpoint_id,
            runtime_session_id=payload.runtime_session_id,
            project_serializer=self._serialize_project,
        )
        self._db.commit()
        return result

    def get_storage_summary(self) -> StorageSummaryResponse:
        project_count = int(
            self._db.scalar(select(func.count()).select_from(ProjectModel)) or 0
        )
        total_assets = int(
            self._db.scalar(select(func.count()).select_from(ProjectAssetModel)) or 0
        )
        total_checkpoints = int(
            self._db.scalar(select(func.count()).select_from(CheckpointModel)) or 0
        )
        return StorageSummaryResponse(
            storage_backend=self._storage.adapter_name,
            storage_available=self._storage.is_available(),
            project_count=project_count,
            total_assets=total_assets,
            total_checkpoints=total_checkpoints,
            total_usage_bytes=self._storage.get_total_usage_bytes(),
        )
