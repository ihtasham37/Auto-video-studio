"""Phase 10 Thumbnail Designer Service: video analysis, variant generation, separated-layer editing, export, and approval."""

from __future__ import annotations

import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.thumbnail_agent import (
    ThumbnailAgent,
    ThumbnailCompositionSpec,
    ThumbnailError,
    ThumbnailLogoLayer,
    ThumbnailValidationError,
    compose_thumbnail_image,
    list_available_fonts,
    list_thumbnail_styles,
    plan_thumbnail_concepts,
    validate_thumbnail_file,
)
from agents.thumbnail_agent.video_analyzer import analyze_video_for_thumbnails
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.models import (
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
    RenderAssetModel,
    SceneAssetModel,
    ScriptModel,
    ThumbnailAssetModel,
    ThumbnailDesignModel,
    ThumbnailVersionModel,
    VisualSceneModel,
)
from app.schemas.project import AssetType, StageStatus
from app.schemas.thumbnail import (
    ThumbnailDesignResponse,
    ThumbnailExportRequest,
    ThumbnailGenerateRequest,
    ThumbnailStylePresetResponse,
    ThumbnailUpdateRequest,
    ThumbnailValidationResponse,
    ThumbnailVersionResponse,
    ThumbnailWorkspaceResponse,
    VideoAnalysisMomentResponse,
    VideoAnalysisRequest,
    VideoAnalysisResponse,
)
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from storage.project_storage import ProjectStorageProvider, StorageSecurityError

logger = get_logger("docustudio.thumbnail")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ThumbnailService:
    """Manages persistent Phase 10 thumbnail concepts, separated layers, versions, exports, and approval."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        storage: ProjectStorageProvider | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or resolve_project_storage(settings)
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._agent = ThumbnailAgent()

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _require_project(self, project_id: str) -> ProjectModel:
        project = self._db.get(ProjectModel, project_id)
        if project is None:
            raise AppException(
                message=f"Project '{project_id}' not found.",
                code="PROJECT_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return project

    def _require_design(self, project_id: str, thumbnail_id: str) -> ThumbnailDesignModel:
        design = self._db.get(ThumbnailDesignModel, thumbnail_id)
        if design is None or design.project_id != project_id:
            raise AppException(
                message=f"Thumbnail design '{thumbnail_id}' not found.",
                code="THUMBNAIL_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return design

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
        if not stages:
            return
        total = sum(int(st.progress or 0) for st in stages)
        project.progress = max(0, min(100, round(total / len(stages))))

    def _resolve_asset_disk_path(self, project_id: str, asset_id: str) -> Path:
        asset = self._db.get(ProjectAssetModel, asset_id)
        if asset is None or asset.project_id != project_id:
            raise AppException(
                message=f"Project asset '{asset_id}' not found.",
                code="ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        try:
            resolved = self._storage._resolve_within_project(project_id, asset.storage_path)
        except StorageSecurityError as exc:
            raise AppException(
                message=str(exc),
                code="INVALID_ASSET_PATH",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            ) from exc
        if not resolved.is_file():
            raise AppException(
                message=f"Asset file '{asset.filename}' is missing on disk.",
                code="ASSET_MISSING_ON_DISK",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return resolved

    def _store_thumbnail_asset(
        self,
        *,
        project_id: str,
        thumbnail_id: str | None,
        role: str,
        filename: str,
        content: bytes,
        aspect_ratio: str = "16:9",
        enforce_youtube_rules: bool = True,
    ) -> ThumbnailAssetModel:
        if len(content) == 0:
            raise AppException(
                message="Thumbnail image file is empty.",
                code="THUMBNAIL_EMPTY_FILE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        if len(content) > self._settings.youtube_thumbnail_api_max_bytes:
            raise AppException(
                message=f"Thumbnail exceeds maximum allowed size ({self._settings.youtube_thumbnail_api_max_bytes} bytes).",
                code="THUMBNAIL_TOO_LARGE",
                status_code=http_status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        with tempfile.TemporaryDirectory(prefix="docustudio_thumb_val_") as tmpdir:
            ext = Path(filename).suffix.lower() or ".png"
            tmp_path = Path(tmpdir) / f"candidate{ext}"
            tmp_path.write_bytes(content)
            report = validate_thumbnail_file(
                tmp_path,
                recommended_max_bytes=self._settings.youtube_thumbnail_recommended_max_bytes,
                api_max_bytes=self._settings.youtube_thumbnail_api_max_bytes,
                min_width=self._settings.youtube_thumbnail_min_width if enforce_youtube_rules else 32,
            )
            if not report.valid:
                raise AppException(
                    message="; ".join(report.errors) or "Invalid thumbnail image file.",
                    code="THUMBNAIL_VALIDATION_FAILED",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )

        stored = self._storage.save_asset(
            project_id,
            AssetType.THUMBNAIL.value,
            filename,
            content,
            mime_type=report.mime_type,
        )
        thumb_stage = self._get_stage(project_id, "Thumbnail")
        pa = ProjectAssetModel(
            asset_id=f"asset_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            stage_id=thumb_stage.stage_id if thumb_stage else None,
            filename=stored.filename,
            asset_type=AssetType.THUMBNAIL.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type=report.mime_type,
            checksum=stored.checksum,
        )
        self._db.add(pa)
        self._db.flush()

        ta = ThumbnailAssetModel(
            thumbnail_asset_id=f"thast_{uuid.uuid4().hex[:12]}",
            asset_id=pa.asset_id,
            project_id=project_id,
            thumbnail_id=thumbnail_id,
            role=role,
            image_format=report.image_format,
            width=report.width,
            height=report.height,
            aspect_ratio=report.aspect_ratio or aspect_ratio,
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            validated=True,
            exceeds_recommended_2mb=not report.within_recommended_limit,
            validation_diagnostics=report.to_dict(),
        )
        self._db.add(ta)
        self._db.flush()
        return ta

    def _hydrate_composition_paths(
        self, project_id: str, spec_dict: dict[str, Any]
    ) -> ThumbnailCompositionSpec:
        spec = ThumbnailCompositionSpec.from_dict(spec_dict)
        if spec.background_asset_id:
            try:
                spec.background_image_path = str(
                    self._resolve_asset_disk_path(project_id, spec.background_asset_id)
                )
            except AppException:
                spec.background_image_path = None
        if spec.logo and spec.logo.asset_id:
            try:
                spec.logo.image_path = str(
                    self._resolve_asset_disk_path(project_id, spec.logo.asset_id)
                )
            except AppException:
                spec.logo.image_path = None
        return spec

    def _render_and_store_export(
        self,
        *,
        project_id: str,
        design: ThumbnailDesignModel,
        output_format: str = "png",
        jpeg_quality: int = 3,
        enforce_recommended_2mb: bool = True,
    ) -> ThumbnailAssetModel:
        spec = self._hydrate_composition_paths(project_id, dict(design.composition_spec or {}))
        fmt = output_format.lower().lstrip(".")
        if fmt == "jpeg":
            fmt = "jpg"
        max_bytes = (
            self._settings.youtube_thumbnail_recommended_max_bytes
            if enforce_recommended_2mb and fmt == "jpg"
            else None
        )
        with tempfile.TemporaryDirectory(prefix="docustudio_thumb_render_") as tmpdir:
            out_file = Path(tmpdir) / f"{design.thumbnail_id}_v{design.current_version}.{fmt}"
            try:
                compose_thumbnail_image(
                    spec,
                    output_path=out_file,
                    output_format=fmt,
                    jpeg_quality=jpeg_quality,
                    max_target_bytes=max_bytes,
                )
            except ThumbnailError as exc:
                raise AppException(
                    message=str(exc),
                    code=exc.code,
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                ) from exc
            raw_bytes = out_file.read_bytes()

        return self._store_thumbnail_asset(
            project_id=project_id,
            thumbnail_id=design.thumbnail_id,
            role="export",
            filename=f"{design.thumbnail_id}_v{design.current_version}.{fmt}",
            content=raw_bytes,
            aspect_ratio=design.aspect_ratio,
            enforce_youtube_rules=True,
        )

    def _save_design_version(
        self, design: ThumbnailDesignModel, *, change_note: str
    ) -> ThumbnailVersionModel:
        ver = ThumbnailVersionModel(
            version_id=f"thver_{uuid.uuid4().hex[:12]}",
            thumbnail_id=design.thumbnail_id,
            project_id=design.project_id,
            version_number=int(design.current_version),
            change_note=change_note[:255],
            snapshot_data={
                "title": design.title,
                "style_id": design.style_id,
                "generation_prompt": design.generation_prompt,
                "negative_prompt": design.negative_prompt,
                "composition_spec": dict(design.composition_spec or {}),
                "background_asset_id": design.background_asset_id,
                "logo_asset_id": design.logo_asset_id,
            },
        )
        self._db.add(ver)
        self._db.flush()
        return ver

    def serialize_design(self, design: ThumbnailDesignModel) -> ThumbnailDesignResponse:
        exported_ta = (
            self._db.get(ThumbnailAssetModel, design.exported_thumbnail_asset_id)
            if design.exported_thumbnail_asset_id
            else None
        )
        val_resp: ThumbnailValidationResponse | None = None
        if exported_ta is not None and isinstance(exported_ta.validation_diagnostics, dict):
            diag = exported_ta.validation_diagnostics
            if "image_format" in diag:
                val_resp = ThumbnailValidationResponse(**diag)

        versions = [
            ThumbnailVersionResponse(
                version_id=v.version_id,
                thumbnail_id=v.thumbnail_id,
                version_number=v.version_number,
                change_note=v.change_note,
                created_at=v.created_at,
            )
            for v in sorted(design.versions, key=lambda x: x.version_number, reverse=True)
        ]

        # Strip server disk paths before returning composition_spec to UI
        clean_spec = dict(design.composition_spec or {})
        clean_spec.pop("background_image_path", None)
        if isinstance(clean_spec.get("logo"), dict):
            logo_clean = dict(clean_spec["logo"])
            logo_clean.pop("image_path", None)
            clean_spec["logo"] = logo_clean

        return ThumbnailDesignResponse(
            thumbnail_id=design.thumbnail_id,
            project_id=design.project_id,
            render_asset_id=design.render_asset_id,
            title=design.title,
            concept_summary=design.concept_summary,
            style_id=design.style_id,
            aspect_ratio=design.aspect_ratio,
            generation_prompt=design.generation_prompt,
            negative_prompt=design.negative_prompt,
            composition_spec=clean_spec,
            background_asset_id=design.background_asset_id,
            logo_asset_id=design.logo_asset_id,
            exported_thumbnail_asset_id=design.exported_thumbnail_asset_id,
            exported_project_asset_id=exported_ta.asset_id if exported_ta else None,
            exported_download_url=(
                f"/api/v1/projects/{design.project_id}/assets/{exported_ta.asset_id}/download"
                if exported_ta
                else None
            ),
            validation=val_resp,
            status=design.status,
            is_approved=bool(design.is_approved),
            current_version=int(design.current_version),
            variant_group_id=design.variant_group_id,
            variant_index=int(design.variant_index),
            versions=versions,
            created_at=design.created_at,
            updated_at=design.updated_at,
        )

    def _get_latest_render_asset(
        self, project_id: str, render_asset_id: str | None = None
    ) -> RenderAssetModel | None:
        if render_asset_id:
            ra = self._db.get(RenderAssetModel, render_asset_id)
            if ra is None or ra.project_id != project_id:
                raise AppException(
                    message=f"Render asset '{render_asset_id}' not found.",
                    code="RENDER_ASSET_NOT_FOUND",
                    status_code=http_status.HTTP_404_NOT_FOUND,
                )
            return ra
        return self._db.scalar(
            select(RenderAssetModel)
            .where(RenderAssetModel.project_id == project_id)
            .order_by(RenderAssetModel.is_latest.desc(), RenderAssetModel.created_at.desc())
            .limit(1)
        )

    def _get_latest_script(self, project_id: str) -> ScriptModel | None:
        return self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project_id)
            .order_by(ScriptModel.current_version.desc(), ScriptModel.updated_at.desc())
            .limit(1)
        )

    # ------------------------------------------------------------------
    # Public Workspace & Studio API
    # ------------------------------------------------------------------

    def get_workspace(self, project_id: str) -> ThumbnailWorkspaceResponse:
        project = self._require_project(project_id)
        designs = list(
            self._db.scalars(
                select(ThumbnailDesignModel)
                .where(ThumbnailDesignModel.project_id == project_id)
                .order_by(ThumbnailDesignModel.is_approved.desc(), ThumbnailDesignModel.updated_at.desc())
            ).all()
        )
        approved = next((d for d in designs if d.is_approved), None)
        latest_render = self._get_latest_render_asset(project_id)

        candidate_assets: list[dict[str, Any]] = []
        scene_imgs = list(
            self._db.scalars(
                select(SceneAssetModel)
                .where(
                    SceneAssetModel.project_id == project_id,
                    SceneAssetModel.asset_role == "reference_image",
                )
                .order_by(SceneAssetModel.is_preferred.desc(), SceneAssetModel.created_at.desc())
                .limit(12)
            ).all()
        )
        for sa in scene_imgs:
            candidate_assets.append(
                {
                    "asset_id": sa.asset_id,
                    "source_type": "scene_image",
                    "label": f"Scene {sa.scene_id} reference ({sa.width}x{sa.height})",
                    "download_url": f"/api/v1/projects/{project_id}/assets/{sa.asset_id}/download",
                }
            )

        thumb_bgs = list(
            self._db.scalars(
                select(ThumbnailAssetModel)
                .where(
                    ThumbnailAssetModel.project_id == project_id,
                    ThumbnailAssetModel.role.in_(["keyframe", "user_upload"]),
                )
                .order_by(ThumbnailAssetModel.created_at.desc())
                .limit(12)
            ).all()
        )
        for tb in thumb_bgs:
            candidate_assets.append(
                {
                    "asset_id": tb.asset_id,
                    "source_type": tb.role,
                    "label": f"{tb.role.replace('_', ' ').title()} ({tb.width}x{tb.height})",
                    "download_url": f"/api/v1/projects/{project_id}/assets/{tb.asset_id}/download",
                }
            )

        presets = [ThumbnailStylePresetResponse(**p) for p in list_thumbnail_styles()]
        return ThumbnailWorkspaceResponse(
            project_id=project.project_id,
            styles=presets,
            available_fonts=list_available_fonts(),
            designs=[self.serialize_design(d) for d in designs],
            approved_thumbnail_id=approved.thumbnail_id if approved else None,
            latest_render_asset_id=latest_render.render_asset_id if latest_render else None,
            latest_render_duration_seconds=(
                round(float(latest_render.duration_ms) / 1000.0, 2) if latest_render else None
            ),
            latest_render_aspect_ratio=latest_render.aspect_ratio if latest_render else project.aspect_ratio,
            candidate_assets=candidate_assets,
        )

    def analyze_video(
        self, project_id: str, payload: VideoAnalysisRequest
    ) -> VideoAnalysisResponse:
        project = self._require_project(project_id)
        ra = self._get_latest_render_asset(project_id, payload.render_asset_id)
        if ra is None:
            raise AppException(
                message="No rendered video found for this project yet. Export a master video in Video Editor first or upload an image background.",
                code="RENDER_ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )

        video_path = self._resolve_asset_disk_path(project_id, ra.asset_id)
        script = self._get_latest_script(project_id)
        scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        scene_dicts = [
            {
                "scene_id": sc.scene_id,
                "scene_title": sc.scene_title,
                "visual_description": sc.visual_description,
            }
            for sc in scenes
        ]

        with tempfile.TemporaryDirectory(prefix="docustudio_vid_analyze_") as tmpdir:
            report = analyze_video_for_thumbnails(
                project_id=project_id,
                video_path=video_path,
                render_asset_id=ra.render_asset_id,
                output_keyframes_dir=Path(tmpdir),
                script_title=(script.title if script else project.project_name),
                script_summary=project.description or "",
                scenes=scene_dicts,
                sample_count=payload.max_keyframes,
            )

            persisted_moments: list[VideoAnalysisMomentResponse] = []
            for idx, moment in enumerate(report.candidate_keyframes):
                asset_id: str | None = None
                if moment.image_path and Path(moment.image_path).is_file():
                    frame_bytes = Path(moment.image_path).read_bytes()
                    ta = self._store_thumbnail_asset(
                        project_id=project_id,
                        thumbnail_id=None,
                        role="keyframe",
                        filename=f"keyframe_{ra.render_asset_id}_{idx + 1}.png",
                        content=frame_bytes,
                        aspect_ratio=report.aspect_ratio,
                        enforce_youtube_rules=False,
                    )
                    asset_id = ta.asset_id
                persisted_moments.append(
                    VideoAnalysisMomentResponse(
                        timestamp_seconds=moment.timestamp_seconds,
                        reason=moment.reason,
                        asset_id=asset_id,
                        scene_id=moment.scene_id,
                        label=moment.label,
                    )
                )

        self._db.commit()
        return VideoAnalysisResponse(
            project_id=report.project_id,
            render_asset_id=report.render_asset_id,
            duration_seconds=report.duration_seconds,
            width=report.width,
            height=report.height,
            aspect_ratio=report.aspect_ratio,
            fps=report.fps,
            analysis_mode=report.analysis_mode,
            vision_model_id=report.vision_model_id,
            vision_analysis_performed=report.vision_analysis_performed,
            analysis_disclosure=report.analysis_disclosure,
            title_context=report.title_context,
            visual_subjects=report.visual_subjects,
            scene_change_timestamps=report.scene_change_timestamps,
            candidate_keyframes=persisted_moments,
            suggested_moments=[
                VideoAnalysisMomentResponse(
                    timestamp_seconds=m.timestamp_seconds,
                    reason=m.reason,
                    scene_id=m.scene_id,
                    label=m.label,
                )
                for m in report.suggested_moments
            ],
        )

    def generate_thumbnails(
        self, project_id: str, payload: ThumbnailGenerateRequest
    ) -> list[ThumbnailDesignResponse]:
        project = self._require_project(project_id)
        ra = (
            self._get_latest_render_asset(project_id, payload.render_asset_id)
            if payload.render_asset_id
            else self._get_latest_render_asset(project_id)
        )
        script = self._get_latest_script(project_id)
        scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        scene_dicts = [
            {"scene_id": sc.scene_id, "scene_title": sc.scene_title, "visual_description": sc.visual_description}
            for sc in scenes
        ]

        # Collect available candidate background asset IDs
        bg_asset_ids: list[str] = []
        if payload.background_source_asset_id:
            self._resolve_asset_disk_path(project_id, payload.background_source_asset_id)
            bg_asset_ids.append(payload.background_source_asset_id)
        else:
            existing_kfs = list(
                self._db.scalars(
                    select(ThumbnailAssetModel)
                    .where(
                        ThumbnailAssetModel.project_id == project_id,
                        ThumbnailAssetModel.role == "keyframe",
                    )
                    .order_by(ThumbnailAssetModel.created_at.desc())
                    .limit(payload.concept_count)
                ).all()
            )
            bg_asset_ids.extend([k.asset_id for k in existing_kfs])

            # Extract fresh keyframes from rendered video if none persisted yet
            if not bg_asset_ids and ra is not None:
                analysis = self.analyze_video(
                    project_id,
                    VideoAnalysisRequest(render_asset_id=ra.render_asset_id, max_keyframes=min(4, payload.concept_count)),
                )
                bg_asset_ids.extend([m.asset_id for m in analysis.candidate_keyframes if m.asset_id])

            if not bg_asset_ids:
                scene_imgs = list(
                    self._db.scalars(
                        select(SceneAssetModel)
                        .where(
                            SceneAssetModel.project_id == project_id,
                            SceneAssetModel.asset_role == "reference_image",
                        )
                        .order_by(SceneAssetModel.is_preferred.desc(), SceneAssetModel.created_at.desc())
                        .limit(payload.concept_count)
                    ).all()
                )
                bg_asset_ids.extend([sa.asset_id for sa in scene_imgs])

        concepts = plan_thumbnail_concepts(
            project_name=project.project_name,
            script_title=script.title if script else None,
            script_summary=project.description or project.project_name,
            scenes=scene_dicts,
            requested_style=payload.style,
            variant_count=payload.concept_count,
            custom_prompt=payload.custom_prompt,
        )

        group_id = f"thgrp_{uuid.uuid4().hex[:10]}"
        created_designs: list[ThumbnailDesignModel] = []
        now = _utcnow()
        thumb_width, thumb_height = (720, 1280) if payload.aspect_ratio == "9:16" else (1280, 720)

        for idx, concept in enumerate(concepts):
            bg_asset_id = bg_asset_ids[idx % len(bg_asset_ids)] if bg_asset_ids else None
            effective_headline = (payload.headline_override or "").strip() or concept.headline
            effective_subtitle = (
                payload.subtitle_override.strip()
                if payload.subtitle_override is not None
                else concept.subtitle
            )
            spec = self._agent.build_default_composition(
                style=concept.style,
                headline=effective_headline,
                subtitle=effective_subtitle,
                width=thumb_width,
                height=thumb_height,
                brand_accent_color=concept.accent_color,
            )
            spec.background_asset_id = bg_asset_id
            spec.prompt_used = concept.image_prompt
            spec.source_type = "render_keyframe" if bg_asset_id else "solid_backdrop"
            design = ThumbnailDesignModel(
                thumbnail_id=f"thumb_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                render_asset_id=ra.render_asset_id if ra else None,
                title=f"Concept #{idx + 1}: {concept.headline}",
                concept_summary=concept.visual_focus,
                style_id=concept.style,
                aspect_ratio=payload.aspect_ratio,
                generation_prompt=concept.image_prompt,
                negative_prompt=concept.negative_prompt,
                composition_spec=spec.to_dict(),
                background_asset_id=bg_asset_id,
                logo_asset_id=None,
                status="generated",
                is_approved=False,
                current_version=1,
                variant_group_id=group_id,
                variant_index=idx + 1,
                created_at=now,
                updated_at=now,
            )
            self._db.add(design)
            self._db.flush()

            exported = self._render_and_store_export(
                project_id=project_id,
                design=design,
                output_format=payload.output_format,
            )
            design.exported_thumbnail_asset_id = exported.thumbnail_asset_id
            self._save_design_version(design, change_note=f"Generated {concept.style} concept #{idx + 1}")
            created_designs.append(design)

        thumb_stage = self._get_stage(project_id, "Thumbnail")
        if thumb_stage and thumb_stage.stage_status != StageStatus.COMPLETED.value:
            thumb_stage.stage_status = StageStatus.RUNNING.value
            thumb_stage.progress = max(int(thumb_stage.progress or 0), 50)
            self._recalculate_project_progress(project)

        self._db.commit()
        return [self.serialize_design(d) for d in created_designs]

    def get_thumbnail(self, project_id: str, thumbnail_id: str) -> ThumbnailDesignResponse:
        self._require_project(project_id)
        design = self._require_design(project_id, thumbnail_id)
        return self.serialize_design(design)

    def update_thumbnail(
        self, project_id: str, thumbnail_id: str, payload: ThumbnailUpdateRequest
    ) -> ThumbnailDesignResponse:
        self._require_project(project_id)
        design = self._require_design(project_id, thumbnail_id)

        if payload.title is not None:
            design.title = payload.title.strip() or design.title
        if payload.style_id is not None:
            design.style_id = payload.style_id
        if payload.generation_prompt is not None:
            design.generation_prompt = payload.generation_prompt

        if payload.composition_spec is not None:
            merged_spec = ThumbnailCompositionSpec.from_dict(payload.composition_spec)
            # Preserve separated background_asset_id unless explicitly changed
            if merged_spec.background_asset_id:
                self._resolve_asset_disk_path(project_id, merged_spec.background_asset_id)
                design.background_asset_id = merged_spec.background_asset_id
            if merged_spec.logo and merged_spec.logo.asset_id:
                self._resolve_asset_disk_path(project_id, merged_spec.logo.asset_id)
                design.logo_asset_id = merged_spec.logo.asset_id
            elif merged_spec.logo is None:
                design.logo_asset_id = None
            design.composition_spec = merged_spec.to_dict()
            design.aspect_ratio = "9:16" if merged_spec.height > merged_spec.width else "16:9"

        design.current_version = int(design.current_version) + 1
        design.status = "edited"
        design.updated_at = _utcnow()

        exported = self._render_and_store_export(
            project_id=project_id,
            design=design,
            output_format=payload.render_format,
        )
        design.exported_thumbnail_asset_id = exported.thumbnail_asset_id
        self._save_design_version(design, change_note=payload.change_note)
        self._db.commit()
        return self.serialize_design(design)

    def upload_thumbnail_image(
        self,
        project_id: str,
        *,
        filename: str,
        content: bytes,
        role: str = "user_upload",
        target_thumbnail_id: str | None = None,
    ) -> ThumbnailDesignResponse:
        project = self._require_project(project_id)
        clean_role = role if role in {"user_upload", "logo"} else "user_upload"
        ta = self._store_thumbnail_asset(
            project_id=project_id,
            thumbnail_id=target_thumbnail_id,
            role=clean_role,
            filename=filename,
            content=content,
            enforce_youtube_rules=(clean_role != "logo"),
        )

        if target_thumbnail_id:
            design = self._require_design(project_id, target_thumbnail_id)
            spec = ThumbnailCompositionSpec.from_dict(dict(design.composition_spec or {}))
            if clean_role == "logo":
                spec.logo = ThumbnailLogoLayer(asset_id=ta.asset_id)
                design.logo_asset_id = ta.asset_id
                note = "Uploaded custom channel logo"
            else:
                spec.background_asset_id = ta.asset_id
                spec.source_type = "user_upload"
                design.background_asset_id = ta.asset_id
                note = "Uploaded replacement background image"
            design.composition_spec = spec.to_dict()
            design.current_version = int(design.current_version) + 1
            design.updated_at = _utcnow()
            exported = self._render_and_store_export(project_id=project_id, design=design)
            design.exported_thumbnail_asset_id = exported.thumbnail_asset_id
            self._save_design_version(design, change_note=note)
            self._db.commit()
            return self.serialize_design(design)

        # Create a new design using this uploaded image
        aspect_ratio = ta.aspect_ratio if ta.aspect_ratio in {"16:9", "9:16"} else project.aspect_ratio
        spec = self._agent.build_default_composition(
            style_id="professional_documentary",
            headline=project.project_name.upper()[:42],
            subtitle="UPLOADED DESIGN",
            aspect_ratio=aspect_ratio,
            background_asset_id=ta.asset_id,
        )
        design = ThumbnailDesignModel(
            thumbnail_id=f"thumb_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            render_asset_id=None,
            title=f"Uploaded: {Path(filename).stem[:80]}",
            concept_summary="User-uploaded custom thumbnail image",
            style_id="custom",
            aspect_ratio=aspect_ratio,
            generation_prompt="",
            negative_prompt="",
            composition_spec=spec.to_dict(),
            background_asset_id=ta.asset_id,
            status="uploaded",
            is_approved=False,
            current_version=1,
            variant_group_id=f"thgrp_{uuid.uuid4().hex[:10]}",
            variant_index=1,
        )
        self._db.add(design)
        self._db.flush()
        ta.thumbnail_id = design.thumbnail_id
        exported = self._render_and_store_export(project_id=project_id, design=design)
        design.exported_thumbnail_asset_id = exported.thumbnail_asset_id
        self._save_design_version(design, change_note="Created design from user upload")
        self._db.commit()
        return self.serialize_design(design)

    def duplicate_thumbnail(
        self, project_id: str, thumbnail_id: str
    ) -> ThumbnailDesignResponse:
        self._require_project(project_id)
        src = self._require_design(project_id, thumbnail_id)
        dup = ThumbnailDesignModel(
            thumbnail_id=f"thumb_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            render_asset_id=src.render_asset_id,
            title=f"{src.title} (Copy)",
            concept_summary=src.concept_summary,
            style_id=src.style_id,
            aspect_ratio=src.aspect_ratio,
            generation_prompt=src.generation_prompt,
            negative_prompt=src.negative_prompt,
            composition_spec=dict(src.composition_spec or {}),
            background_asset_id=src.background_asset_id,
            logo_asset_id=src.logo_asset_id,
            status="draft",
            is_approved=False,
            current_version=1,
            variant_group_id=src.variant_group_id,
            variant_index=int(src.variant_index) + 1,
        )
        self._db.add(dup)
        self._db.flush()
        exported = self._render_and_store_export(project_id=project_id, design=dup)
        dup.exported_thumbnail_asset_id = exported.thumbnail_asset_id
        self._save_design_version(dup, change_note=f"Duplicated from {src.thumbnail_id}")
        self._db.commit()
        return self.serialize_design(dup)

    def restore_version(
        self, project_id: str, thumbnail_id: str, version_number: int
    ) -> ThumbnailDesignResponse:
        self._require_project(project_id)
        design = self._require_design(project_id, thumbnail_id)
        ver = self._db.scalar(
            select(ThumbnailVersionModel).where(
                ThumbnailVersionModel.thumbnail_id == thumbnail_id,
                ThumbnailVersionModel.version_number == version_number,
            )
        )
        if ver is None:
            raise AppException(
                message=f"Thumbnail version v{version_number} not found.",
                code="THUMBNAIL_VERSION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        snap = dict(ver.snapshot_data or {})
        design.title = str(snap.get("title") or design.title)
        design.style_id = str(snap.get("style_id") or design.style_id)
        design.generation_prompt = str(snap.get("generation_prompt") or "")
        design.negative_prompt = str(snap.get("negative_prompt") or "")
        design.composition_spec = dict(snap.get("composition_spec") or {})
        design.background_asset_id = snap.get("background_asset_id")
        design.logo_asset_id = snap.get("logo_asset_id")
        design.current_version = int(design.current_version) + 1
        design.status = "edited"
        design.updated_at = _utcnow()

        exported = self._render_and_store_export(project_id=project_id, design=design)
        design.exported_thumbnail_asset_id = exported.thumbnail_asset_id
        self._save_design_version(design, change_note=f"Restored from v{version_number}")
        self._db.commit()
        return self.serialize_design(design)

    def export_thumbnail(
        self, project_id: str, thumbnail_id: str, payload: ThumbnailExportRequest
    ) -> ThumbnailDesignResponse:
        self._require_project(project_id)
        design = self._require_design(project_id, thumbnail_id)
        exported = self._render_and_store_export(
            project_id=project_id,
            design=design,
            output_format=payload.output_format,
            jpeg_quality=payload.jpeg_quality,
            enforce_recommended_2mb=payload.enforce_recommended_2mb,
        )
        design.exported_thumbnail_asset_id = exported.thumbnail_asset_id
        design.status = "exported" if not design.is_approved else "approved"
        design.updated_at = _utcnow()
        self._db.commit()
        return self.serialize_design(design)

    def approve_thumbnail(
        self, project_id: str, thumbnail_id: str
    ) -> ThumbnailDesignResponse:
        project = self._require_project(project_id)
        design = self._require_design(project_id, thumbnail_id)

        if not design.exported_thumbnail_asset_id:
            exported = self._render_and_store_export(project_id=project_id, design=design)
            design.exported_thumbnail_asset_id = exported.thumbnail_asset_id

        all_designs = list(
            self._db.scalars(
                select(ThumbnailDesignModel).where(ThumbnailDesignModel.project_id == project_id)
            ).all()
        )
        for item in all_designs:
            if item.thumbnail_id == thumbnail_id:
                item.is_approved = True
                item.status = "approved"
            else:
                item.is_approved = False
                if item.status == "approved":
                    item.status = "exported" if item.exported_thumbnail_asset_id else "draft"

        thumb_stage = self._get_stage(project_id, "Thumbnail")
        if thumb_stage is not None:
            thumb_stage.stage_status = StageStatus.COMPLETED.value
            thumb_stage.progress = 100
        self._recalculate_project_progress(project)
        project.updated_at = _utcnow()
        self._db.flush()

        if project.auto_checkpoint_recovery:
            self._checkpoints.create_checkpoint(
                project,
                checkpoint_name=f"Thumbnail Approved · {design.title[:60]}",
                stage_name="Thumbnail",
                progress_override=int(project.progress),
                automatic=True,
            )

        self._db.commit()
        return self.serialize_design(design)

    def get_download_path(self, project_id: str, thumbnail_id: str) -> tuple[Path, str, str]:
        self._require_project(project_id)
        design = self._require_design(project_id, thumbnail_id)
        if not design.exported_thumbnail_asset_id:
            exported = self._render_and_store_export(project_id=project_id, design=design)
            design.exported_thumbnail_asset_id = exported.thumbnail_asset_id
            self._db.commit()
        ta = self._db.get(ThumbnailAssetModel, design.exported_thumbnail_asset_id)
        if ta is None:
            raise AppException(
                message="Exported thumbnail asset record is missing.",
                code="THUMBNAIL_EXPORT_MISSING",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        pa = self._db.get(ProjectAssetModel, ta.asset_id)
        if pa is None:
            raise AppException(
                message="Underlying project asset record is missing.",
                code="ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        disk_path = self._resolve_asset_disk_path(project_id, pa.asset_id)
        return disk_path, pa.filename, pa.mime_type

    def delete_thumbnail(self, project_id: str, thumbnail_id: str) -> None:
        self._require_project(project_id)
        design = self._require_design(project_id, thumbnail_id)
        self._db.delete(design)
        self._db.commit()
