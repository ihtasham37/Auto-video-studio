"""Checkpoint creation, validation, listing, and atomic restoration service."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT, Settings
from app.core.exceptions import AppException
from app.db.models import CheckpointModel, ProjectAssetModel, ProjectModel, ProjectStageModel
from app.schemas.project import (
    CANONICAL_PRODUCTION_STAGES,
    CheckpointResponse,
    ProjectLifecycleState,
    RecoveryPlanResponse,
    StageStatus,
)
from storage.project_storage import ProjectStorageProvider, get_project_storage_provider


def resolve_project_storage(settings: Settings) -> ProjectStorageProvider:
    """Resolve the configured project asset storage provider."""
    raw_path = Path(settings.storage_local_path)
    resolved = raw_path if raw_path.is_absolute() else (REPO_ROOT / raw_path).resolve()
    return get_project_storage_provider(settings.storage_backend, resolved)


def _compute_state_integrity_hash(payload_without_hash: dict[str, Any]) -> str:
    canonical = json.dumps(payload_without_hash, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CheckpointService:
    """Manages atomic stage checkpoints and restoration for DocuStudio_AI projects."""

    def __init__(
        self,
        db: Session,
        storage: ProjectStorageProvider,
        settings: Settings,
    ) -> None:
        self._db = db
        self._storage = storage
        self._settings = settings

    @staticmethod
    def build_config_snapshot(project: ProjectModel) -> dict[str, Any]:
        return {
            "project_name": project.project_name,
            "description": project.description,
            "youtube_channel": project.youtube_channel,
            "production_mode": project.production_mode,
            "mode_locked": bool(project.mode_locked),
            "video_type": project.video_type,
            "video_style": project.video_style,
            "resolution": project.resolution,
            "duration": int(project.duration),
            "aspect_ratio": project.aspect_ratio,
            "motion_style": project.motion_style,
            "voice_settings": dict(project.voice_settings or {}),
            "subtitle_settings": dict(project.subtitle_settings or {}),
            "music_settings": dict(project.music_settings or {}),
            "auto_checkpoint_recovery": bool(project.auto_checkpoint_recovery),
        }

    @staticmethod
    def validate_checkpoint_state(state_data: Any, expected_project_id: str) -> bool:
        if not isinstance(state_data, dict):
            return False
        required_keys = {
            "project_id",
            "current_stage",
            "completed_stages",
            "progress",
            "config_snapshot",
            "asset_references",
            "timestamp",
        }
        if not required_keys.issubset(state_data.keys()):
            return False
        if state_data.get("project_id") != expected_project_id:
            return False
        if not isinstance(state_data.get("completed_stages"), list):
            return False
        if not isinstance(state_data.get("config_snapshot"), dict):
            return False
        expected_hash = state_data.get("integrity_hash")
        if expected_hash:
            check_payload = {k: v for k, v in state_data.items() if k != "integrity_hash"}
            if _compute_state_integrity_hash(check_payload) != str(expected_hash):
                return False
        return True

    def _ordered_stages(self, project_id: str) -> list[ProjectStageModel]:
        stmt = (
            select(ProjectStageModel)
            .where(ProjectStageModel.project_id == project_id)
            .order_by(ProjectStageModel.stage_order.asc())
        )
        return list(self._db.scalars(stmt).all())

    def _project_assets(self, project_id: str) -> list[ProjectAssetModel]:
        stmt = (
            select(ProjectAssetModel)
            .where(ProjectAssetModel.project_id == project_id)
            .order_by(ProjectAssetModel.created_at.asc())
        )
        return list(self._db.scalars(stmt).all())

    def create_checkpoint(
        self,
        project: ProjectModel,
        *,
        checkpoint_name: str | None = None,
        job_id: str | None = None,
        stage_name: str | None = None,
        progress_override: int | None = None,
        runtime_session: dict[str, Any] | None = None,
        automatic: bool = False,
    ) -> CheckpointModel:
        now = _utcnow()
        stages = self._ordered_stages(project.project_id)
        assets = self._project_assets(project.project_id)

        completed_stages = [
            st.stage_name for st in stages if st.stage_status == StageStatus.COMPLETED.value
        ]
        resolved_stage = stage_name or project.current_stage
        if not resolved_stage:
            next_incomplete = next(
                (st.stage_name for st in stages if st.stage_status != StageStatus.COMPLETED.value),
                CANONICAL_PRODUCTION_STAGES[-1][1],
            )
            resolved_stage = next_incomplete

        stage_order_lookup = {st.stage_name: st.stage_order for st in stages}
        resolved_order = stage_order_lookup.get(resolved_stage, 1)
        resolved_progress = (
            progress_override
            if progress_override is not None
            else int(project.progress)
        )

        checkpoint_id = f"chk_{uuid.uuid4().hex[:12]}"
        resolved_name = (
            (checkpoint_name or "").strip()
            or f"{'Auto' if automatic else 'Manual'} · {resolved_stage} ({resolved_progress}%)"
        )

        asset_refs = [
            {
                "asset_id": asset.asset_id,
                "filename": asset.filename,
                "asset_type": asset.asset_type,
                "storage_path": asset.storage_path,
                "file_size": int(asset.file_size),
                "checksum": asset.checksum,
                "mime_type": asset.mime_type,
            }
            for asset in assets
        ]

        core_state: dict[str, Any] = {
            "checkpoint_id": checkpoint_id,
            "project_id": project.project_id,
            "job_id": job_id,
            "current_stage": resolved_stage,
            "stage_order": resolved_order,
            "completed_stages": completed_stages,
            "progress": resolved_progress,
            "config_snapshot": self.build_config_snapshot(project),
            "asset_references": asset_refs,
            "runtime_session": runtime_session,
            "automatic": automatic,
            "timestamp": now.isoformat(),
        }
        core_state["integrity_hash"] = _compute_state_integrity_hash(core_state)

        # Write immutable checkpoint file atomically BEFORE updating SQLite
        self._storage.write_checkpoint(project.project_id, checkpoint_id, core_state)

        model = CheckpointModel(
            checkpoint_id=checkpoint_id,
            project_id=project.project_id,
            job_id=job_id,
            checkpoint_name=resolved_name,
            stage_name=resolved_stage,
            stage_order=resolved_order,
            progress=resolved_progress,
            state_data=core_state,
            created_at=now,
        )
        self._db.add(model)
        self._db.flush()
        return model

    def list_checkpoints(self, project_id: str) -> list[CheckpointResponse]:
        stmt = (
            select(CheckpointModel)
            .where(CheckpointModel.project_id == project_id)
            .order_by(CheckpointModel.created_at.desc())
        )
        rows = list(self._db.scalars(stmt).all())
        responses: list[CheckpointResponse] = []
        for row in rows:
            valid = self.validate_checkpoint_state(row.state_data, project_id)
            responses.append(
                CheckpointResponse(
                    checkpoint_id=row.checkpoint_id,
                    project_id=row.project_id,
                    job_id=row.job_id,
                    checkpoint_name=row.checkpoint_name,
                    stage_name=row.stage_name,
                    stage_order=row.stage_order,
                    progress=row.progress,
                    state_data=row.state_data or {},
                    is_valid=valid,
                    created_at=row.created_at,
                )
            )
        return responses

    def get_latest_valid_checkpoint(self, project_id: str) -> CheckpointModel | None:
        stmt = (
            select(CheckpointModel)
            .where(CheckpointModel.project_id == project_id)
            .order_by(CheckpointModel.created_at.desc())
        )
        for row in self._db.scalars(stmt).all():
            if self.validate_checkpoint_state(row.state_data, project_id):
                return row
        return None

    def restore_checkpoint(
        self,
        project: ProjectModel,
        checkpoint_id: str | None = None,
    ) -> tuple[CheckpointModel | None, RecoveryPlanResponse]:
        target: CheckpointModel | None = None
        if checkpoint_id:
            target = self._db.get(CheckpointModel, checkpoint_id)
            if target is None or target.project_id != project.project_id:
                raise AppException(
                    message=f"Checkpoint '{checkpoint_id}' was not found for project '{project.project_id}'.",
                    code="CHECKPOINT_NOT_FOUND",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if not self.validate_checkpoint_state(target.state_data, project.project_id):
                raise AppException(
                    message=f"Checkpoint '{checkpoint_id}' failed integrity validation.",
                    code="INVALID_CHECKPOINT",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
        else:
            target = self.get_latest_valid_checkpoint(project.project_id)

        stages = self._ordered_stages(project.project_id)
        assets = self._project_assets(project.project_id)

        if target is None:
            completed_set = {
                st.stage_name for st in stages if st.stage_status == StageStatus.COMPLETED.value
            }
        else:
            state = target.state_data
            config_snap = state.get("config_snapshot") or {}
            # Restore editable config fields while keeping locked production_mode immutable
            if config_snap.get("video_type"):
                project.video_type = str(config_snap["video_type"])
            if config_snap.get("video_style"):
                project.video_style = str(config_snap["video_style"])
            if config_snap.get("resolution"):
                project.resolution = str(config_snap["resolution"])
            if config_snap.get("duration"):
                project.duration = int(config_snap["duration"])
            if config_snap.get("aspect_ratio"):
                project.aspect_ratio = str(config_snap["aspect_ratio"])
            if config_snap.get("motion_style"):
                project.motion_style = str(config_snap["motion_style"])
            if isinstance(config_snap.get("voice_settings"), dict):
                project.voice_settings = dict(config_snap["voice_settings"])
            if isinstance(config_snap.get("subtitle_settings"), dict):
                project.subtitle_settings = dict(config_snap["subtitle_settings"])
            if isinstance(config_snap.get("music_settings"), dict):
                project.music_settings = dict(config_snap["music_settings"])

            completed_set = set(state.get("completed_stages") or [])

        now = _utcnow()
        for stage in stages:
            if stage.stage_name in completed_set:
                stage.stage_status = StageStatus.COMPLETED.value
                stage.progress = 100
                if stage.completed_at is None:
                    stage.completed_at = now
            else:
                stage.stage_status = StageStatus.PENDING.value
                stage.progress = 0
                stage.completed_at = None

        next_stage = next(
            (st for st in stages if st.stage_name not in completed_set),
            None,
        )
        completed_count = len([st for st in stages if st.stage_status == StageStatus.COMPLETED.value])
        computed_progress = (
            target.progress
            if target is not None and completed_count == len(completed_set)
            else int(round((completed_count / max(len(stages), 1)) * 100))
        )

        project.progress = computed_progress
        project.current_stage = next_stage.stage_name if next_stage else None
        project.last_error = None
        if next_stage is None and stages:
            project.project_status = ProjectLifecycleState.COMPLETED.value
        elif completed_count > 0:
            project.project_status = ProjectLifecycleState.RECOVERABLE.value
        else:
            project.project_status = ProjectLifecycleState.CONFIGURED.value
        project.updated_at = now

        # Validate asset checksums on disk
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

        self._db.flush()

        plan = RecoveryPlanResponse(
            project_id=project.project_id,
            recoverable=next_stage is not None,
            latest_checkpoint_id=target.checkpoint_id if target else None,
            latest_checkpoint_name=target.checkpoint_name if target else None,
            latest_checkpoint_at=target.created_at if target else None,
            completed_stages=[st.stage_name for st in stages if st.stage_status == StageStatus.COMPLETED.value],
            resume_from_stage=next_stage.stage_name if next_stage else None,
            resume_from_stage_order=next_stage.stage_order if next_stage else None,
            verified_asset_count=verified_count,
            missing_assets=missing_assets,
            corrupted_assets=corrupted_assets,
            diagnostic_message=(
                f"Restored checkpoint '{target.checkpoint_name}'; ready to resume from '{next_stage.stage_name}'."
                if target and next_stage
                else f"Restored checkpoint '{target.checkpoint_name}'; all stages complete."
                if target
                else "No valid checkpoint found; using verified stage state."
            ),
        )
        return target, plan
