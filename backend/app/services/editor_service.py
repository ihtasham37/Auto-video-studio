"""Phase 9 Video Editor Service: persistent timeline management, audio mix, subtitles, overlays, and FFmpeg render orchestration."""

from __future__ import annotations

import shutil
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import status as http_status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agents.editor_agent import (
    AudioMixSettings,
    ClipEffectsConfig,
    EditorError,
    SubtitleCue,
    SubtitleRenderMode,
    TimelineClip,
    TimelineManager,
    TimelineProject,
    TimelineTextOverlay,
    TimelineTrack,
    TimelineTransition,
    TrackType,
    VideoEditorAgent,
    build_initial_timeline,
    build_narration_sync_report,
    build_phase10_handoff_metadata,
    check_ffmpeg_capabilities,
    extract_representative_frame,
    generate_estimated_subtitles_from_scenes,
    list_export_profiles,
    list_supported_transitions,
    mix_timeline_audio,
    parse_subtitles,
    probe_media_file,
    render_srt,
    render_timeline_video,
    validate_rendered_video,
)
from agents.editor_agent.subtitle_manager import POSITION_PRESET_MAP
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.base import get_session_factory
from app.db.models import (
    AgentWorkerTaskModel,
    AudioAssetModel,
    AudioMixSettingsModel,
    EditorTimelineModel,
    EditorTrackModel,
    EditorVersionModel,
    ProductionJobModel,
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
    RenderAssetModel,
    RenderAttemptModel,
    RenderJobModel,
    SceneAssetModel,
    ScriptModel,
    TimelineClipModel,
    TimelineSubtitleModel,
    TimelineTextOverlayModel,
    TimelineTransitionModel,
    VisualSceneModel,
)
from app.schemas.editor import (
    AudioMixSettingsSchema,
    AudioPreviewResponse,
    ClipAddRequest,
    ClipEffectsSchema,
    ClipSplitRequest,
    ClipUpdateRequest,
    EditorCatalogResponse,
    EditorMediaLibraryItem,
    EditorTimelineResponse,
    EditorTrackResponse,
    EditorVersionResponse,
    EditorWorkspaceResponse,
    NarrationSyncItemResponse,
    RenderAssetResponse,
    RenderAttemptResponse,
    RenderJobResponse,
    RenderStartRequest,
    SubtitleCueResponse,
    SubtitleGenerateRequest,
    SubtitlesUpdateRequest,
    SubtitleUploadTextRequest,
    TextOverlayCreateRequest,
    TextOverlayResponse,
    TextOverlayUpdateRequest,
    TimelineBuildRequest,
    TimelineClipResponse,
    TimelineTransitionResponse,
    TimelineUpdateRequest,
    TrackUpdateRequest,
    TransitionSetRequest,
)
from app.schemas.project import AssetType, JobStatus, StageStatus
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from app.services.runtime_service import RuntimeService
from storage.project_storage import ProjectStorageProvider, StorageSecurityError

logger = get_logger("docustudio.editor")

_ACTIVE_RENDER_LOCK = threading.Lock()
_RENDER_CANCEL_EVENTS: dict[str, threading.Event] = {}
_RENDER_THREADS: dict[str, threading.Thread] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _register_cancel_event(render_job_id: str) -> threading.Event:
    with _ACTIVE_RENDER_LOCK:
        ev = threading.Event()
        _RENDER_CANCEL_EVENTS[render_job_id] = ev
        return ev


def _trigger_cancel_event(render_job_id: str) -> None:
    with _ACTIVE_RENDER_LOCK:
        ev = _RENDER_CANCEL_EVENTS.get(render_job_id)
        if ev is not None:
            ev.set()


def _cleanup_render_handles(render_job_id: str) -> None:
    with _ACTIVE_RENDER_LOCK:
        _RENDER_CANCEL_EVENTS.pop(render_job_id, None)
        _RENDER_THREADS.pop(render_job_id, None)


class EditorService:
    """Manages Phase 9 timelines, edits, versions, audio mixes, subtitles, and FFmpeg video renders."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        runtime_service: RuntimeService | None = None,
        storage: ProjectStorageProvider | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or resolve_project_storage(settings)
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._runtime = runtime_service or RuntimeService(settings)
        self._agent = VideoEditorAgent()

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

    def _require_timeline(self, project_id: str) -> EditorTimelineModel:
        tl = self._db.scalar(
            select(EditorTimelineModel)
            .where(EditorTimelineModel.project_id == project_id)
            .order_by(EditorTimelineModel.created_at.desc())
        )
        if tl is None:
            raise AppException(
                message="No editor timeline exists for this project yet. Build timeline first.",
                code="TIMELINE_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return tl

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

    def _resolve_asset_disk_path(self, project_id: str, asset: ProjectAssetModel) -> Path:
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
                message=f"Asset '{asset.filename}' is missing on disk ({asset.storage_path}).",
                code="ASSET_MISSING_ON_DISK",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return resolved

    def _model_to_domain(self, tl: EditorTimelineModel) -> TimelineProject:
        tracks: list[TimelineTrack] = []
        for tr in sorted(tl.tracks, key=lambda x: x.order_index):
            clips = [
                TimelineClip(
                    clip_id=c.clip_id,
                    track_id=c.track_id,
                    asset_id=c.asset_id,
                    source_path=c.source_path,
                    source_type=c.source_type,
                    label=c.label,
                    scene_id=c.scene_id,
                    section_id=c.section_id,
                    start_ms=c.start_ms,
                    end_ms=c.end_ms,
                    in_point_ms=c.in_point_ms,
                    out_point_ms=c.out_point_ms,
                    source_duration_ms=c.source_duration_ms,
                    speed=c.speed,
                    volume=c.volume,
                    muted=c.muted,
                    fade_in_ms=c.fade_in_ms,
                    fade_out_ms=c.fade_out_ms,
                    loop_enabled=c.loop_enabled,
                    fit_mode=c.fit_mode,
                    effects=ClipEffectsConfig.from_dict(c.effects),
                    position_index=c.position_index,
                )
                for c in sorted(tr.clips, key=lambda x: (x.start_ms, x.position_index))
            ]
            tracks.append(
                TimelineTrack(
                    track_id=tr.track_id,
                    track_type=tr.track_type,
                    name=tr.name,
                    order_index=tr.order_index,
                    muted=tr.muted,
                    visible=tr.visible,
                    locked=tr.locked,
                    volume=tr.volume,
                    clips=clips,
                )
            )

        transitions = [
            TimelineTransition(
                transition_id=t.transition_id,
                from_clip_id=t.from_clip_id,
                to_clip_id=t.to_clip_id,
                transition_type=t.transition_type,
                duration_ms=t.duration_ms,
                parameters=dict(t.parameters or {}),
            )
            for t in tl.transitions
        ]
        overlays = [
            TimelineTextOverlay(
                overlay_id=o.overlay_id,
                track_id=o.track_id,
                text=o.text,
                start_ms=o.start_ms,
                end_ms=o.end_ms,
                position_preset=o.position_preset,
                x_expr=o.x_expr,
                y_expr=o.y_expr,
                font_family=o.font_family,
                font_size=o.font_size,
                font_color=o.font_color,
                bg_color=o.bg_color,
                box_enabled=o.box_enabled,
                opacity=o.opacity,
                fade_in_ms=o.fade_in_ms,
                fade_out_ms=o.fade_out_ms,
            )
            for o in sorted(tl.text_overlays, key=lambda x: x.start_ms)
        ]
        subtitles = [
            SubtitleCue(
                cue_id=s.cue_id,
                index=s.cue_index,
                start_ms=s.start_ms,
                end_ms=s.end_ms,
                text=s.text,
                style=dict(s.style or {}),
                timing_source=s.timing_source,
            )
            for s in sorted(tl.subtitles, key=lambda x: (x.start_ms, x.cue_index))
        ]
        mix_row = tl.audio_mix
        audio_mix = (
            AudioMixSettings(
                master_volume=mix_row.master_volume,
                narration_volume=mix_row.narration_volume,
                music_volume=mix_row.music_volume,
                sfx_volume=mix_row.sfx_volume,
                ducking_enabled=mix_row.ducking_enabled,
                ducking_amount_db=mix_row.ducking_amount_db,
                ducking_threshold=mix_row.ducking_threshold,
                ducking_attack_ms=mix_row.ducking_attack_ms,
                ducking_release_ms=mix_row.ducking_release_ms,
                loudness_normalize=mix_row.loudness_normalize,
                target_lufs=mix_row.target_lufs,
                peak_limit_db=mix_row.peak_limit_db,
            )
            if mix_row
            else AudioMixSettings()
        )
        return TimelineProject(
            timeline_id=tl.timeline_id,
            project_id=tl.project_id,
            name=tl.name,
            width=tl.width,
            height=tl.height,
            fps=tl.fps,
            aspect_ratio=tl.aspect_ratio,
            sample_rate=tl.sample_rate,
            subtitle_mode=tl.subtitle_mode,
            tracks=tracks,
            transitions=transitions,
            text_overlays=overlays,
            subtitles=subtitles,
            audio_mix=audio_mix,
        )

    def _sync_domain_to_db(
        self,
        tl: EditorTimelineModel,
        domain: TimelineProject,
        *,
        record_version_note: str | None = None,
    ) -> EditorTimelineModel:
        now = _utcnow()
        # Recompute narration sync report cleanly
        vclips: list[TimelineClip] = []
        nclips: list[TimelineClip] = []
        for t in domain.tracks:
            if t.track_type == TrackType.VIDEO.value:
                vclips.extend(t.clips)
            elif t.track_type == TrackType.NARRATION.value:
                nclips.extend(t.clips)
        domain.narration_sync_report = build_narration_sync_report(
            video_clips=vclips,
            narration_clips=nclips,
        )

        tl.name = domain.name
        tl.width = domain.width
        tl.height = domain.height
        tl.fps = domain.fps
        tl.aspect_ratio = domain.aspect_ratio
        tl.sample_rate = domain.sample_rate
        tl.subtitle_mode = domain.subtitle_mode
        tl.duration_ms = domain.duration_ms
        tl.narration_sync_report = [n.to_dict() for n in domain.narration_sync_report]
        tl.updated_at = now

        # Replace child collections cleanly (cascades orphan deletes)
        tl.tracks.clear()
        self._db.flush()
        for t in sorted(domain.tracks, key=lambda x: x.order_index):
            t_row = EditorTrackModel(
                track_id=t.track_id,
                timeline_id=tl.timeline_id,
                project_id=tl.project_id,
                track_type=t.track_type,
                name=t.name,
                order_index=t.order_index,
                muted=t.muted,
                visible=t.visible,
                locked=t.locked,
                volume=t.volume,
            )
            for c in t.clips:
                t_row.clips.append(
                    TimelineClipModel(
                        clip_id=c.clip_id,
                        track_id=t.track_id,
                        timeline_id=tl.timeline_id,
                        project_id=tl.project_id,
                        asset_id=c.asset_id,
                        source_path=c.source_path,
                        source_type=c.source_type,
                        label=c.label,
                        scene_id=c.scene_id,
                        section_id=c.section_id,
                        start_ms=c.start_ms,
                        end_ms=c.end_ms,
                        in_point_ms=c.in_point_ms,
                        out_point_ms=c.out_point_ms,
                        source_duration_ms=c.source_duration_ms,
                        speed=c.speed,
                        volume=c.volume,
                        muted=c.muted,
                        fade_in_ms=c.fade_in_ms,
                        fade_out_ms=c.fade_out_ms,
                        loop_enabled=c.loop_enabled,
                        fit_mode=c.fit_mode,
                        effects=c.effects.to_dict(),
                        position_index=c.position_index,
                    )
                )
            tl.tracks.append(t_row)

        tl.transitions.clear()
        self._db.flush()
        for tr in domain.transitions:
            tl.transitions.append(
                TimelineTransitionModel(
                    transition_id=tr.transition_id,
                    timeline_id=tl.timeline_id,
                    project_id=tl.project_id,
                    from_clip_id=tr.from_clip_id,
                    to_clip_id=tr.to_clip_id,
                    transition_type=tr.transition_type,
                    duration_ms=tr.duration_ms,
                    parameters=dict(tr.parameters or {}),
                )
            )

        tl.text_overlays.clear()
        self._db.flush()
        for ov in domain.text_overlays:
            tl.text_overlays.append(
                TimelineTextOverlayModel(
                    overlay_id=ov.overlay_id,
                    timeline_id=tl.timeline_id,
                    track_id=ov.track_id,
                    project_id=tl.project_id,
                    text=ov.text,
                    start_ms=ov.start_ms,
                    end_ms=ov.end_ms,
                    position_preset=ov.position_preset,
                    x_expr=ov.x_expr,
                    y_expr=ov.y_expr,
                    font_family=ov.font_family,
                    font_size=ov.font_size,
                    font_color=ov.font_color,
                    bg_color=ov.bg_color,
                    box_enabled=ov.box_enabled,
                    opacity=ov.opacity,
                    fade_in_ms=ov.fade_in_ms,
                    fade_out_ms=ov.fade_out_ms,
                )
            )

        tl.subtitles.clear()
        self._db.flush()
        for idx, sub in enumerate(sorted(domain.subtitles, key=lambda x: (x.start_ms, x.index)), start=1):
            tl.subtitles.append(
                TimelineSubtitleModel(
                    cue_id=sub.cue_id,
                    timeline_id=tl.timeline_id,
                    project_id=tl.project_id,
                    cue_index=idx,
                    start_ms=sub.start_ms,
                    end_ms=sub.end_ms,
                    text=sub.text,
                    style=dict(sub.style or {}),
                    timing_source=sub.timing_source,
                )
            )

        if tl.audio_mix is None:
            tl.audio_mix = AudioMixSettingsModel(
                mix_id=f"mix_{uuid.uuid4().hex[:10]}",
                timeline_id=tl.timeline_id,
                project_id=tl.project_id,
            )
        tl.audio_mix.master_volume = domain.audio_mix.master_volume
        tl.audio_mix.narration_volume = domain.audio_mix.narration_volume
        tl.audio_mix.music_volume = domain.audio_mix.music_volume
        tl.audio_mix.sfx_volume = domain.audio_mix.sfx_volume
        tl.audio_mix.ducking_enabled = domain.audio_mix.ducking_enabled
        tl.audio_mix.ducking_amount_db = domain.audio_mix.ducking_amount_db
        tl.audio_mix.ducking_threshold = domain.audio_mix.ducking_threshold
        tl.audio_mix.ducking_attack_ms = domain.audio_mix.ducking_attack_ms
        tl.audio_mix.ducking_release_ms = domain.audio_mix.ducking_release_ms
        tl.audio_mix.loudness_normalize = domain.audio_mix.loudness_normalize
        tl.audio_mix.target_lufs = domain.audio_mix.target_lufs
        tl.audio_mix.peak_limit_db = domain.audio_mix.peak_limit_db
        tl.audio_mix.updated_at = now

        if record_version_note:
            db_max_ver = self._db.scalar(
                select(func.max(EditorVersionModel.version_number)).where(
                    EditorVersionModel.timeline_id == tl.timeline_id
                )
            ) or 0
            mem_max_ver = max((v.version_number for v in tl.versions), default=0)
            next_ver = max(int(db_max_ver), int(mem_max_ver)) + 1
            tl.current_version = next_ver
            ver_model = EditorVersionModel(
                version_id=f"edv_{uuid.uuid4().hex[:10]}",
                timeline_id=tl.timeline_id,
                project_id=tl.project_id,
                version_number=next_ver,
                change_note=record_version_note[:255],
                snapshot_data=domain.to_dict(),
                created_at=now,
            )
            tl.versions.append(ver_model)
        self._db.flush()
        return tl

    def _serialize_timeline(self, tl: EditorTimelineModel) -> EditorTimelineResponse:
        tracks_out: list[EditorTrackResponse] = []
        for tr in sorted(tl.tracks, key=lambda x: x.order_index):
            clips_out = [
                TimelineClipResponse(
                    clip_id=c.clip_id,
                    track_id=c.track_id,
                    asset_id=c.asset_id,
                    source_path=c.source_path,
                    source_type=c.source_type,
                    label=c.label,
                    scene_id=c.scene_id,
                    section_id=c.section_id,
                    start_ms=c.start_ms,
                    end_ms=c.end_ms,
                    duration_ms=max(0, c.end_ms - c.start_ms),
                    in_point_ms=c.in_point_ms,
                    out_point_ms=c.out_point_ms,
                    source_duration_ms=c.source_duration_ms,
                    speed=c.speed,
                    volume=c.volume,
                    muted=c.muted,
                    fade_in_ms=c.fade_in_ms,
                    fade_out_ms=c.fade_out_ms,
                    loop_enabled=c.loop_enabled,
                    fit_mode=c.fit_mode,
                    effects=ClipEffectsSchema(**(c.effects or {})),
                    position_index=c.position_index,
                    download_url=(
                        f"/api/v1/projects/{tl.project_id}/assets/{c.asset_id}/download"
                        if c.asset_id
                        else None
                    ),
                )
                for c in sorted(tr.clips, key=lambda x: (x.start_ms, x.position_index))
            ]
            tracks_out.append(
                EditorTrackResponse(
                    track_id=tr.track_id,
                    track_type=tr.track_type,
                    name=tr.name,
                    order_index=tr.order_index,
                    muted=tr.muted,
                    visible=tr.visible,
                    locked=tr.locked,
                    volume=tr.volume,
                    clips=clips_out,
                )
            )

        mix = tl.audio_mix
        mix_schema = (
            AudioMixSettingsSchema(
                master_volume=mix.master_volume,
                narration_volume=mix.narration_volume,
                music_volume=mix.music_volume,
                sfx_volume=mix.sfx_volume,
                ducking_enabled=mix.ducking_enabled,
                ducking_amount_db=mix.ducking_amount_db,
                ducking_threshold=mix.ducking_threshold,
                ducking_attack_ms=mix.ducking_attack_ms,
                ducking_release_ms=mix.ducking_release_ms,
                loudness_normalize=mix.loudness_normalize,
                target_lufs=mix.target_lufs,
                peak_limit_db=mix.peak_limit_db,
            )
            if mix
            else AudioMixSettingsSchema()
        )
        return EditorTimelineResponse(
            timeline_id=tl.timeline_id,
            project_id=tl.project_id,
            name=tl.name,
            width=tl.width,
            height=tl.height,
            fps=tl.fps,
            aspect_ratio=tl.aspect_ratio,
            sample_rate=tl.sample_rate,
            subtitle_mode=tl.subtitle_mode,
            duration_ms=tl.duration_ms,
            current_version=tl.current_version,
            tracks=tracks_out,
            transitions=[
                TimelineTransitionResponse(
                    transition_id=t.transition_id,
                    from_clip_id=t.from_clip_id,
                    to_clip_id=t.to_clip_id,
                    transition_type=t.transition_type,
                    duration_ms=t.duration_ms,
                    parameters=dict(t.parameters or {}),
                )
                for t in tl.transitions
            ],
            text_overlays=[
                TextOverlayResponse(
                    overlay_id=o.overlay_id,
                    track_id=o.track_id,
                    text=o.text,
                    start_ms=o.start_ms,
                    end_ms=o.end_ms,
                    position_preset=o.position_preset,
                    x_expr=o.x_expr,
                    y_expr=o.y_expr,
                    font_family=o.font_family,
                    font_size=o.font_size,
                    font_color=o.font_color,
                    bg_color=o.bg_color,
                    box_enabled=o.box_enabled,
                    opacity=o.opacity,
                    fade_in_ms=o.fade_in_ms,
                    fade_out_ms=o.fade_out_ms,
                )
                for o in sorted(tl.text_overlays, key=lambda x: x.start_ms)
            ],
            subtitles=[
                SubtitleCueResponse(
                    cue_id=s.cue_id,
                    index=s.cue_index,
                    start_ms=s.start_ms,
                    end_ms=s.end_ms,
                    text=s.text,
                    style=dict(s.style or {}),
                    timing_source=s.timing_source,
                )
                for s in sorted(tl.subtitles, key=lambda x: (x.start_ms, x.cue_index))
            ],
            audio_mix=mix_schema,
            narration_sync_report=[
                NarrationSyncItemResponse(**item)
                for item in (tl.narration_sync_report or [])
                if isinstance(item, dict)
            ],
            versions=[
                EditorVersionResponse(
                    version_id=v.version_id,
                    timeline_id=v.timeline_id,
                    version_number=v.version_number,
                    change_note=v.change_note,
                    created_at=v.created_at,
                )
                for v in sorted(tl.versions, key=lambda x: x.version_number, reverse=True)
            ],
            created_at=tl.created_at,
            updated_at=tl.updated_at,
        )

    def _serialize_render_asset(self, ra: RenderAssetModel) -> RenderAssetResponse:
        return RenderAssetResponse(
            render_asset_id=ra.render_asset_id,
            asset_id=ra.asset_id,
            project_id=ra.project_id,
            render_job_id=ra.render_job_id,
            timeline_id=ra.timeline_id,
            profile_id=ra.profile_id,
            quality_preset=ra.quality_preset,
            subtitle_mode=ra.subtitle_mode,
            aspect_ratio=ra.aspect_ratio,
            width=ra.width,
            height=ra.height,
            fps=ra.fps,
            duration_ms=ra.duration_ms,
            container_format=ra.container_format,
            video_codec=ra.video_codec,
            audio_codec=ra.audio_codec,
            has_audio=ra.has_audio,
            upscaled=ra.upscaled,
            font_fallback_used=ra.font_fallback_used,
            is_latest=ra.is_latest,
            file_size_bytes=ra.file_size_bytes,
            checksum=ra.checksum,
            validated=ra.validated,
            validation_diagnostics=dict(ra.validation_diagnostics or {}),
            phase10_handoff=dict(ra.phase10_handoff or {}),
            download_url=f"/api/v1/projects/{ra.project_id}/assets/{ra.asset_id}/download",
            created_at=ra.created_at,
        )

    def _serialize_render_job(self, job: RenderJobModel) -> RenderJobResponse:
        out_asset: RenderAssetResponse | None = None
        if job.output_render_asset_id:
            ra = self._db.get(RenderAssetModel, job.output_render_asset_id)
            if ra is not None:
                out_asset = self._serialize_render_asset(ra)
        return RenderJobResponse(
            render_job_id=job.render_job_id,
            project_id=job.project_id,
            timeline_id=job.timeline_id,
            production_job_id=job.production_job_id,
            runtime_session_id=job.runtime_session_id,
            worker_task_id=job.worker_task_id,
            execution_target=job.execution_target,
            profile_id=job.profile_id,
            quality_preset=job.quality_preset,
            subtitle_mode=job.subtitle_mode,
            export_settings=dict(job.export_settings or {}),
            status=job.status,
            progress_percent=job.progress_percent,
            current_step=job.current_step,
            cancel_requested=job.cancel_requested,
            output_render_asset_id=job.output_render_asset_id,
            output_asset=out_asset,
            warnings=list(job.warnings or []),
            logs=list(job.logs or []),
            error_code=job.error_code,
            error_message=job.error_message,
            attempts=[
                RenderAttemptResponse(
                    attempt_id=a.attempt_id,
                    render_job_id=a.render_job_id,
                    attempt_number=a.attempt_number,
                    status=a.status,
                    error_code=a.error_code,
                    error_message=a.error_message,
                    output_render_asset_id=a.output_render_asset_id,
                    created_at=a.created_at,
                    completed_at=a.completed_at,
                )
                for a in job.attempts
            ],
            created_at=job.created_at,
            updated_at=job.updated_at,
            completed_at=job.completed_at,
        )

    # ------------------------------------------------------------------
    # Workspace, Catalog & Media Library
    # ------------------------------------------------------------------

    def get_catalog(self) -> EditorCatalogResponse:
        caps = check_ffmpeg_capabilities()
        return EditorCatalogResponse(
            ffmpeg_available=caps.ffmpeg_available,
            ffprobe_available=caps.ffprobe_available,
            ffmpeg_version=caps.ffmpeg_version,
            default_font_path=caps.default_font_path,
            transitions=list_supported_transitions(),
            export_profiles=list_export_profiles(),
            quality_presets=["draft", "standard", "high", "archive"],
            subtitle_modes=["none", "soft_subtitles", "hard_burn_in"],
            fit_modes=["fit_pad", "crop_fill", "stretch"],
        )

    def _build_media_library(self, project_id: str) -> list[EditorMediaLibraryItem]:
        items: list[EditorMediaLibraryItem] = []
        proj_assets = {
            a.asset_id: a
            for a in self._db.scalars(
                select(ProjectAssetModel).where(ProjectAssetModel.project_id == project_id)
            ).all()
        }
        seen_asset_ids: set[str] = set()

        for sa in self._db.scalars(
            select(SceneAssetModel)
            .where(SceneAssetModel.project_id == project_id)
            .order_by(SceneAssetModel.created_at.desc())
        ).all():
            pa = proj_assets.get(sa.asset_id)
            if pa is None or sa.asset_id in seen_asset_ids:
                continue
            seen_asset_ids.add(sa.asset_id)
            items.append(
                EditorMediaLibraryItem(
                    asset_id=sa.asset_id,
                    filename=pa.filename,
                    asset_type="video" if sa.asset_role == "video_clip" else "image",
                    role=sa.asset_role,
                    duration_ms=int(round((sa.duration_seconds or 4.0) * 1000))
                    if sa.asset_role == "video_clip"
                    else 4000,
                    width=sa.width,
                    height=sa.height,
                    file_size_bytes=sa.file_size_bytes,
                    scene_id=sa.scene_id,
                    download_url=f"/api/v1/projects/{project_id}/assets/{sa.asset_id}/download",
                )
            )

        for aud in self._db.scalars(
            select(AudioAssetModel)
            .where(AudioAssetModel.project_id == project_id)
            .order_by(AudioAssetModel.created_at.desc())
        ).all():
            pa = proj_assets.get(aud.asset_id)
            if pa is None or aud.asset_id in seen_asset_ids:
                continue
            seen_asset_ids.add(aud.asset_id)
            items.append(
                EditorMediaLibraryItem(
                    asset_id=aud.asset_id,
                    filename=pa.filename,
                    asset_type="audio",
                    role=aud.role,
                    duration_ms=int(round((aud.duration_seconds or 0.0) * 1000)),
                    file_size_bytes=aud.file_size_bytes,
                    section_id=aud.section_id,
                    download_url=f"/api/v1/projects/{project_id}/assets/{aud.asset_id}/download",
                )
            )

        return items

    def get_workspace(self, project_id: str) -> EditorWorkspaceResponse:
        project = self._require_project(project_id)
        tl = self._db.scalar(
            select(EditorTimelineModel)
            .where(EditorTimelineModel.project_id == project_id)
            .order_by(EditorTimelineModel.created_at.desc())
        )
        jobs = list(
            self._db.scalars(
                select(RenderJobModel)
                .where(RenderJobModel.project_id == project_id)
                .order_by(RenderJobModel.created_at.desc())
            ).all()
        )
        assets = list(
            self._db.scalars(
                select(RenderAssetModel)
                .where(RenderAssetModel.project_id == project_id)
                .order_by(RenderAssetModel.created_at.desc())
            ).all()
        )
        preview_aud = self._db.scalar(
            select(AudioAssetModel)
            .where(AudioAssetModel.project_id == project_id, AudioAssetModel.role == "editor_mix_preview")
            .order_by(AudioAssetModel.created_at.desc())
        )
        preview_info: dict[str, Any] | None = None
        if preview_aud is not None:
            pa = self._db.get(ProjectAssetModel, preview_aud.asset_id)
            preview_info = {
                "asset_id": preview_aud.asset_id,
                "audio_asset_id": preview_aud.audio_asset_id,
                "filename": pa.filename if pa else "mix_preview.wav",
                "duration_ms": int(round(preview_aud.duration_seconds * 1000)),
                "download_url": f"/api/v1/projects/{project_id}/assets/{preview_aud.asset_id}/download",
            }
        latest_render = next((a for a in assets if a.is_latest), assets[0] if assets else None)
        return EditorWorkspaceResponse(
            project_id=project.project_id,
            project_name=project.project_name,
            timeline=self._serialize_timeline(tl) if tl else None,
            catalog=self.get_catalog(),
            media_library=self._build_media_library(project_id),
            render_jobs=[self._serialize_render_job(j) for j in jobs],
            render_assets=[self._serialize_render_asset(a) for a in assets],
            audio_preview_asset=preview_info,
            phase10_handoff=dict(latest_render.phase10_handoff or {}) if latest_render else None,
        )

    # ------------------------------------------------------------------
    # Timeline Build, Versions & Settings
    # ------------------------------------------------------------------

    def build_timeline(self, project_id: str, payload: TimelineBuildRequest) -> EditorTimelineResponse:
        project = self._require_project(project_id)
        existing = self._db.scalar(
            select(EditorTimelineModel).where(EditorTimelineModel.project_id == project_id)
        )
        if existing is not None and not payload.replace_existing:
            return self._serialize_timeline(existing)

        scenes = list(
            self._db.scalars(
                select(VisualSceneModel)
                .where(VisualSceneModel.project_id == project_id)
                .order_by(VisualSceneModel.scene_number.asc())
            ).all()
        )
        if not scenes:
            raise AppException(
                message="No visual scenes found. Plan and generate or upload scene media in Visual Studio first.",
                code="NO_VISUAL_SCENES",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        scene_assets_by_id = {
            sa.scene_asset_id: sa
            for sa in self._db.scalars(
                select(SceneAssetModel).where(SceneAssetModel.project_id == project_id)
            ).all()
        }
        proj_assets = {
            a.asset_id: a
            for a in self._db.scalars(
                select(ProjectAssetModel).where(ProjectAssetModel.project_id == project_id)
            ).all()
        }

        scene_items: list[dict[str, Any]] = []
        sub_scene_inputs: list[dict[str, Any]] = []
        for s in scenes:
            chosen_sa = (
                scene_assets_by_id.get(s.active_video_asset_id)
                if s.active_video_asset_id
                else None
            )
            source_type = "video"
            if chosen_sa is None and s.active_reference_asset_id:
                chosen_sa = scene_assets_by_id.get(s.active_reference_asset_id)
                source_type = "image"
            if chosen_sa is None:
                continue
            pa = proj_assets.get(chosen_sa.asset_id)
            if pa is None:
                continue
            disk_path = self._resolve_asset_disk_path(project_id, pa)
            dur_s = (
                float(chosen_sa.duration_seconds)
                if source_type == "video" and chosen_sa.duration_seconds
                else float(s.target_clip_duration_seconds or s.estimated_duration_seconds or 4.0)
            )
            scene_items.append(
                {
                    "scene_id": s.scene_id,
                    "scene_number": s.scene_number,
                    "section_id": s.source_section_id,
                    "asset_id": pa.asset_id,
                    "file_path": str(disk_path),
                    "source_type": source_type,
                    "label": f"Scene {s.scene_number}: {s.scene_title}",
                    "duration_seconds": dur_s,
                    "estimated_duration_seconds": s.estimated_duration_seconds,
                }
            )
            sub_scene_inputs.append(
                {
                    "narration_text": s.narration_text,
                    "duration_seconds": dur_s,
                }
            )

        if not scene_items:
            raise AppException(
                message="No generated video clips or reference images exist on disk for the planned scenes.",
                code="NO_SCENE_MEDIA_READY",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        # Gather Phase 7 narration audio (prefer per-section narration if present, else combined master)
        audio_rows = list(
            self._db.scalars(
                select(AudioAssetModel)
                .where(AudioAssetModel.project_id == project_id)
                .order_by(AudioAssetModel.section_order.asc(), AudioAssetModel.created_at.desc())
            ).all()
        )
        section_audio_items: list[dict[str, Any]] = []
        seen_sections: set[str] = set()
        master_audio_item: dict[str, Any] | None = None
        for aud in audio_rows:
            if aud.role in {"editor_mix_preview", "music", "sfx"}:
                continue
            pa = proj_assets.get(aud.asset_id)
            if pa is None:
                continue
            disk_path = self._resolve_asset_disk_path(project_id, pa)
            if aud.role == "section" and aud.section_id and aud.section_id not in seen_sections:
                seen_sections.add(aud.section_id)
                section_audio_items.append(
                    {
                        "asset_id": pa.asset_id,
                        "file_path": str(disk_path),
                        "section_id": aud.section_id,
                        "label": f"Narration · Sec {aud.section_order or len(section_audio_items) + 1}",
                        "duration_seconds": aud.duration_seconds,
                    }
                )
            elif aud.role in {"full_narration", "master", "combined", "processed"} and master_audio_item is None:
                master_audio_item = {
                    "asset_id": pa.asset_id,
                    "file_path": str(disk_path),
                    "section_id": None,
                    "label": "Master Narration",
                    "duration_seconds": aud.duration_seconds,
                }

        narration_items = section_audio_items if section_audio_items else ([master_audio_item] if master_audio_item else [])
        sub_cues = (
            generate_estimated_subtitles_from_scenes(sub_scene_inputs)
            if payload.generate_estimated_subtitles
            else []
        )

        # Resolve target timeline geometry
        aspect = payload.aspect_ratio or project.aspect_ratio or "16:9"
        if payload.width and payload.height:
            width, height = payload.width, payload.height
        elif aspect == "9:16":
            width, height = 1080, 1920
        elif aspect == "1:1":
            width, height = 1080, 1080
        else:
            width, height = 1920, 1080
        fps = payload.fps or 24.0

        domain = build_initial_timeline(
            project_id=project_id,
            project_name=project.project_name,
            width=width,
            height=height,
            fps=fps,
            aspect_ratio=aspect,
            scene_items=scene_items,
            narration_items=narration_items,
            subtitle_cues=sub_cues,
            fit_mode=payload.fit_mode,
        )
        if sub_cues:
            domain.subtitle_mode = SubtitleRenderMode.SOFT_SUBTITLES.value

        if existing is not None:
            self._db.delete(existing)
            self._db.flush()

        now = _utcnow()
        tl = EditorTimelineModel(
            timeline_id=domain.timeline_id,
            project_id=project_id,
            name=domain.name,
            width=domain.width,
            height=domain.height,
            fps=domain.fps,
            aspect_ratio=domain.aspect_ratio,
            sample_rate=domain.sample_rate,
            subtitle_mode=domain.subtitle_mode,
            duration_ms=domain.duration_ms,
            current_version=1,
            created_at=now,
            updated_at=now,
        )
        self._db.add(tl)
        self._sync_domain_to_db(tl, domain, record_version_note="Initial timeline assembled from scenes and narration")

        stage = self._get_stage(project_id, "Video editing")
        if stage is not None and stage.stage_status != StageStatus.COMPLETED.value:
            stage.stage_status = StageStatus.RUNNING.value
            stage.progress = max(stage.progress, 25)
            if stage.started_at is None:
                stage.started_at = now
        project.current_stage = "Video editing"
        self._recalculate_project_progress(project)
        project.updated_at = now
        self._db.commit()
        return self._serialize_timeline(tl)

    def get_timeline(self, project_id: str) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        return self._serialize_timeline(tl)

    def update_timeline(self, project_id: str, payload: TimelineUpdateRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        if payload.name is not None:
            domain.name = payload.name.strip() or domain.name
        if payload.width is not None:
            if payload.width % 2 != 0:
                raise AppException("Timeline width must be an even integer.", code="EDITOR_VALIDATION_ERROR")
            domain.width = payload.width
        if payload.height is not None:
            if payload.height % 2 != 0:
                raise AppException("Timeline height must be an even integer.", code="EDITOR_VALIDATION_ERROR")
            domain.height = payload.height
        if payload.fps is not None:
            domain.fps = payload.fps
        if payload.aspect_ratio is not None:
            domain.aspect_ratio = payload.aspect_ratio
        if payload.subtitle_mode is not None:
            domain.subtitle_mode = payload.subtitle_mode
        try:
            TimelineManager(domain).validate_integrity()
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc

        self._sync_domain_to_db(tl, domain, record_version_note=payload.change_note)
        self._db.commit()
        return self._serialize_timeline(tl)

    def save_version(self, project_id: str, change_note: str) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        self._sync_domain_to_db(tl, domain, record_version_note=change_note or "Saved timeline checkpoint")
        self._db.commit()
        return self._serialize_timeline(tl)

    def restore_version(self, project_id: str, version_number: int) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        ver = self._db.scalar(
            select(EditorVersionModel).where(
                EditorVersionModel.timeline_id == tl.timeline_id,
                EditorVersionModel.version_number == version_number,
            )
        )
        if ver is None:
            raise AppException(
                message=f"Timeline version v{version_number} not found.",
                code="VERSION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        domain = TimelineProject.from_dict(ver.snapshot_data)
        self._sync_domain_to_db(tl, domain, record_version_note=f"Restored v{version_number}")
        self._db.commit()
        return self._serialize_timeline(tl)

    def undo_timeline(self, project_id: str) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        versions = sorted(tl.versions, key=lambda v: v.version_number, reverse=True)
        if len(versions) < 2:
            raise AppException(
                message="No earlier timeline version available to undo.",
                code="NOTHING_TO_UNDO",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        target_ver = versions[1]
        domain = TimelineProject.from_dict(target_ver.snapshot_data)
        self._sync_domain_to_db(tl, domain, record_version_note=f"Undo to v{target_ver.version_number}")
        self._db.commit()
        return self._serialize_timeline(tl)

    # ------------------------------------------------------------------
    # Track & Clip Editing
    # ------------------------------------------------------------------

    def update_track(self, project_id: str, track_id: str, payload: TrackUpdateRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        mgr = TimelineManager(domain)
        try:
            track = mgr.get_track(track_id)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code, status_code=http_status.HTTP_404_NOT_FOUND) from exc

        if payload.name is not None:
            track.name = payload.name.strip() or track.name
        if payload.muted is not None:
            track.muted = payload.muted
        if payload.visible is not None:
            track.visible = payload.visible
        if payload.locked is not None:
            track.locked = payload.locked
        if payload.volume is not None:
            track.volume = payload.volume

        self._sync_domain_to_db(tl, domain, record_version_note=f"Updated track '{track.name}'")
        self._db.commit()
        return self._serialize_timeline(tl)

    def add_clip(self, project_id: str, payload: ClipAddRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        asset = self._db.get(ProjectAssetModel, payload.asset_id)
        if asset is None or asset.project_id != project_id:
            raise AppException(
                message=f"Project asset '{payload.asset_id}' not found.",
                code="ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        disk_path = self._resolve_asset_disk_path(project_id, asset)
        probe = probe_media_file(disk_path, decode_check=False)
        source_type = (
            "audio"
            if asset.asset_type == AssetType.AUDIO.value
            else ("image" if asset.asset_type == AssetType.IMAGE.value else "video")
        )
        src_dur = max(100, probe.duration_ms or 4000)

        domain = self._model_to_domain(tl)
        mgr = TimelineManager(domain)
        try:
            track = (
                mgr.get_track(payload.track_id)
                if payload.track_id
                else mgr.get_primary_track(payload.track_type)
            )
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code, status_code=http_status.HTTP_404_NOT_FOUND) from exc

        dur_ms = int(payload.duration_ms or src_dur)
        default_start = max((c.end_ms for c in track.clips), default=0)
        start_ms = int(payload.start_ms) if payload.start_ms is not None else default_start
        clip = TimelineClip(
            clip_id=f"clp_{uuid.uuid4().hex[:10]}",
            track_id=track.track_id,
            asset_id=asset.asset_id,
            source_path=str(disk_path),
            source_type=source_type,
            label=payload.label or asset.filename,
            start_ms=start_ms,
            end_ms=start_ms + dur_ms,
            in_point_ms=payload.in_point_ms,
            out_point_ms=payload.out_point_ms or src_dur,
            source_duration_ms=src_dur,
            loop_enabled=payload.loop_enabled,
            fit_mode=payload.fit_mode,
        )
        try:
            mgr.add_clip(track.track_id, clip)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc

        self._sync_domain_to_db(tl, domain, record_version_note=f"Added clip '{clip.label}'")
        self._db.commit()
        return self._serialize_timeline(tl)

    def update_clip(self, project_id: str, clip_id: str, payload: ClipUpdateRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        mgr = TimelineManager(domain)
        try:
            track, clip = mgr.find_clip(clip_id)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code, status_code=http_status.HTTP_404_NOT_FOUND) from exc

        if track.locked:
            raise AppException(f"Track '{track.name}' is locked.", code="TRACK_LOCKED")

        if payload.replace_asset_id:
            asset = self._db.get(ProjectAssetModel, payload.replace_asset_id)
            if asset is None or asset.project_id != project_id:
                raise AppException("Replacement asset not found.", code="ASSET_NOT_FOUND", status_code=404)
            disk_path = self._resolve_asset_disk_path(project_id, asset)
            probe = probe_media_file(disk_path, decode_check=False)
            clip.asset_id = asset.asset_id
            clip.source_path = str(disk_path)
            clip.source_duration_ms = max(100, probe.duration_ms or clip.duration_ms)
            clip.in_point_ms = 0
            clip.out_point_ms = clip.source_duration_ms

        if payload.label is not None:
            clip.label = payload.label.strip() or clip.label
        if payload.speed is not None:
            clip.speed = payload.speed
        if payload.volume is not None:
            clip.volume = payload.volume
        if payload.muted is not None:
            clip.muted = payload.muted
        if payload.fade_in_ms is not None:
            clip.fade_in_ms = payload.fade_in_ms
        if payload.fade_out_ms is not None:
            clip.fade_out_ms = payload.fade_out_ms
        if payload.loop_enabled is not None:
            clip.loop_enabled = payload.loop_enabled
        if payload.fit_mode is not None:
            clip.fit_mode = payload.fit_mode
        if payload.effects is not None:
            clip.effects = ClipEffectsConfig.from_dict(payload.effects.model_dump())

        try:
            if any(
                v is not None
                for v in (payload.in_point_ms, payload.out_point_ms, payload.duration_ms, payload.start_ms)
            ):
                mgr.trim_clip(
                    clip_id,
                    in_point_ms=payload.in_point_ms,
                    out_point_ms=payload.out_point_ms,
                    start_ms=payload.start_ms,
                    duration_ms=payload.duration_ms,
                )
            if payload.position_index is not None:
                mgr.move_clip(clip_id, new_position_index=payload.position_index)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc

        self._sync_domain_to_db(tl, domain, record_version_note=f"Edited clip '{clip.label}'")
        self._db.commit()
        return self._serialize_timeline(tl)

    def split_clip(self, project_id: str, clip_id: str, payload: ClipSplitRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        mgr = TimelineManager(domain)
        try:
            c1, _ = mgr.split_clip(clip_id, split_offset_ms=payload.split_offset_ms)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc
        self._sync_domain_to_db(tl, domain, record_version_note=f"Split clip '{c1.label}'")
        self._db.commit()
        return self._serialize_timeline(tl)

    def duplicate_clip(self, project_id: str, clip_id: str) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        mgr = TimelineManager(domain)
        try:
            clone = mgr.duplicate_clip(clip_id)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc
        self._sync_domain_to_db(tl, domain, record_version_note=f"Duplicated clip '{clone.label}'")
        self._db.commit()
        return self._serialize_timeline(tl)

    def remove_clip(self, project_id: str, clip_id: str) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        mgr = TimelineManager(domain)
        try:
            mgr.remove_clip(clip_id)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc
        self._sync_domain_to_db(tl, domain, record_version_note="Removed timeline clip")
        self._db.commit()
        return self._serialize_timeline(tl)

    # ------------------------------------------------------------------
    # Transitions
    # ------------------------------------------------------------------

    def set_transition(self, project_id: str, payload: TransitionSetRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        mgr = TimelineManager(domain)
        try:
            mgr.set_transition(
                from_clip_id=payload.from_clip_id,
                to_clip_id=payload.to_clip_id,
                transition_type=payload.transition_type,
                duration_ms=payload.duration_ms,
            )
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc
        self._sync_domain_to_db(
            tl,
            domain,
            record_version_note=f"Set '{payload.transition_type}' transition ({payload.duration_ms}ms)",
        )
        self._db.commit()
        return self._serialize_timeline(tl)

    # ------------------------------------------------------------------
    # Audio Mix, BGM/SFX Upload & Preview Mix
    # ------------------------------------------------------------------

    def update_audio_mix(self, project_id: str, payload: AudioMixSettingsSchema) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        domain.audio_mix = AudioMixSettings(**payload.model_dump())
        self._sync_domain_to_db(tl, domain, record_version_note="Updated audio mixer & ducking settings")
        self._db.commit()
        return self._serialize_timeline(tl)

    def upload_audio_track_asset(
        self,
        project_id: str,
        *,
        filename: str,
        content: bytes,
        role: str = "music",  # "music" | "sfx" | "narration"
        add_to_timeline: bool = True,
        loop_enabled: bool = False,
        volume: float = 0.35,
    ) -> EditorWorkspaceResponse:
        self._require_project(project_id)
        clean_role = role if role in {"music", "sfx", "narration"} else "music"
        clean_name = Path(filename).name
        with tempfile.TemporaryDirectory(prefix="docustudio_audup_") as tmpdir:
            tmp_path = Path(tmpdir) / clean_name
            tmp_path.write_bytes(content)
            probe = probe_media_file(tmp_path, decode_check=True)
            if not probe.valid or not probe.has_audio:
                raise AppException(
                    message=probe.error_message or "Uploaded file does not contain a valid audio stream.",
                    code="INVALID_AUDIO_FILE",
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                )

        stored = self._storage.save_asset(
            project_id=project_id,
            asset_type=AssetType.AUDIO.value,
            original_filename=clean_name,
            content=content,
            mime_type="audio/mpeg" if clean_name.lower().endswith(".mp3") else "audio/wav",
        )
        stage = self._get_stage(project_id, "Video editing")
        now = _utcnow()
        proj_asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            stage_id=stage.stage_id if stage else None,
            filename=stored.filename,
            asset_type=AssetType.AUDIO.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type=stored.mime_type,
            checksum=stored.checksum,
            created_at=now,
        )
        self._db.add(proj_asset)
        self._db.flush()

        aud_row = AudioAssetModel(
            audio_asset_id=f"aud_{uuid.uuid4().hex[:12]}",
            asset_id=proj_asset.asset_id,
            project_id=project_id,
            role=clean_role,
            audio_format=Path(stored.filename).suffix.lstrip(".").lower() or "wav",
            sample_rate=probe.sample_rate or 48000,
            channels=probe.channels or 2,
            duration_seconds=round(probe.duration_ms / 1000.0, 3),
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            validated=True,
            created_at=now,
        )
        self._db.add(aud_row)
        self._db.flush()

        if add_to_timeline:
            tl = self._db.scalar(
                select(EditorTimelineModel).where(EditorTimelineModel.project_id == project_id)
            )
            if tl is not None:
                domain = self._model_to_domain(tl)
                mgr = TimelineManager(domain)
                track = mgr.get_primary_track(clean_role)
                disk_path = self._resolve_asset_disk_path(project_id, proj_asset)
                target_dur = (
                    max(probe.duration_ms, domain.duration_ms)
                    if (clean_role == "music" and loop_enabled and domain.duration_ms > 0)
                    else max(100, probe.duration_ms)
                )
                clip = TimelineClip(
                    clip_id=f"clp_{uuid.uuid4().hex[:10]}",
                    track_id=track.track_id,
                    asset_id=proj_asset.asset_id,
                    source_path=str(disk_path),
                    source_type="audio",
                    label=clean_name,
                    start_ms=0,
                    end_ms=target_dur,
                    in_point_ms=0,
                    out_point_ms=max(100, probe.duration_ms),
                    source_duration_ms=max(100, probe.duration_ms),
                    volume=volume,
                    loop_enabled=loop_enabled,
                )
                mgr.add_clip(track.track_id, clip, reflow_video=False)
                self._sync_domain_to_db(tl, domain, record_version_note=f"Added {clean_role} '{clean_name}'")

        self._db.commit()
        return self.get_workspace(project_id)

    def generate_audio_mix_preview(self, project_id: str) -> AudioPreviewResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        dur = max(1000, domain.duration_ms)
        with tempfile.TemporaryDirectory(prefix="docustudio_audmix_") as tmpdir:
            preview_path = Path(tmpdir) / f"mix_preview_{project_id}.wav"
            try:
                mix_timeline_audio(
                    domain,
                    output_path=preview_path,
                    target_duration_ms=dur,
                    sample_rate=domain.sample_rate,
                    output_codec="pcm_s16le",
                )
            except EditorError as exc:
                raise AppException(str(exc), code=exc.code) from exc
            probe = probe_media_file(preview_path, decode_check=True)
            content = preview_path.read_bytes()

        stored = self._storage.save_asset(
            project_id=project_id,
            asset_type=AssetType.AUDIO.value,
            original_filename="editor_mix_preview.wav",
            content=content,
            mime_type="audio/wav",
        )
        now = _utcnow()
        proj_asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            filename=stored.filename,
            asset_type=AssetType.AUDIO.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type="audio/wav",
            checksum=stored.checksum,
            created_at=now,
        )
        self._db.add(proj_asset)
        self._db.flush()

        aud = AudioAssetModel(
            audio_asset_id=f"aud_{uuid.uuid4().hex[:12]}",
            asset_id=proj_asset.asset_id,
            project_id=project_id,
            role="editor_mix_preview",
            audio_format="wav",
            sample_rate=probe.sample_rate or domain.sample_rate,
            channels=probe.channels or 2,
            duration_seconds=round(probe.duration_ms / 1000.0, 3),
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            validated=True,
            created_at=now,
        )
        self._db.add(aud)
        self._db.commit()
        return AudioPreviewResponse(
            asset_id=proj_asset.asset_id,
            audio_asset_id=aud.audio_asset_id,
            filename=stored.filename,
            duration_ms=probe.duration_ms,
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            download_url=f"/api/v1/projects/{project_id}/assets/{proj_asset.asset_id}/download",
        )

    # ------------------------------------------------------------------
    # Subtitles & Text Overlays
    # ------------------------------------------------------------------

    def upload_subtitles_text(self, project_id: str, payload: SubtitleUploadTextRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        try:
            cues = parse_subtitles(payload.raw_text)
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc

        stored = self._storage.save_asset(
            project_id=project_id,
            asset_type=AssetType.SUBTITLE.value,
            original_filename="timeline_subtitles.srt",
            content=render_srt(cues).encode("utf-8"),
            mime_type="application/x-subrip",
        )
        self._db.add(
            ProjectAssetModel(
                asset_id=f"ast_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                filename=stored.filename,
                asset_type=AssetType.SUBTITLE.value,
                storage_path=stored.storage_path,
                file_size=stored.file_size,
                mime_type=stored.mime_type,
                checksum=stored.checksum,
            )
        )

        domain = self._model_to_domain(tl)
        domain.subtitles = cues
        domain.subtitle_mode = payload.subtitle_mode
        self._sync_domain_to_db(tl, domain, record_version_note=f"Uploaded {len(cues)} subtitle cues")
        self._db.commit()
        return self._serialize_timeline(tl)

    def generate_subtitles_from_script(
        self,
        project_id: str,
        payload: SubtitleGenerateRequest,
    ) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        vtrack = TimelineManager(domain).get_primary_track(TrackType.VIDEO.value)
        scenes_map = {
            s.scene_id: s
            for s in self._db.scalars(
                select(VisualSceneModel).where(VisualSceneModel.project_id == project_id)
            ).all()
        }
        scene_inputs: list[dict[str, Any]] = []
        for c in sorted(vtrack.clips, key=lambda x: (x.start_ms, x.position_index)):
            sc = scenes_map.get(c.scene_id) if c.scene_id else None
            txt = sc.narration_text if sc else c.label
            scene_inputs.append({"narration_text": txt, "duration_ms": c.duration_ms})

        cues = generate_estimated_subtitles_from_scenes(
            scene_inputs, max_chars_per_cue=payload.max_chars_per_cue
        )
        domain.subtitles = cues
        domain.subtitle_mode = payload.subtitle_mode
        self._sync_domain_to_db(
            tl,
            domain,
            record_version_note=f"Generated {len(cues)} script-estimated subtitle cues",
        )
        self._db.commit()
        return self._serialize_timeline(tl)

    def update_subtitles(self, project_id: str, payload: SubtitlesUpdateRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        domain.subtitles = [
            SubtitleCue(
                cue_id=item.cue_id or f"sub_{uuid.uuid4().hex[:10]}",
                index=idx,
                start_ms=item.start_ms,
                end_ms=max(item.start_ms + 100, item.end_ms),
                text=item.text.strip(),
                timing_source=item.timing_source,
            )
            for idx, item in enumerate(payload.cues, start=1)
        ]
        if payload.subtitle_mode is not None:
            domain.subtitle_mode = payload.subtitle_mode
        self._sync_domain_to_db(tl, domain, record_version_note="Updated subtitle cues")
        self._db.commit()
        return self._serialize_timeline(tl)

    def add_text_overlay(self, project_id: str, payload: TextOverlayCreateRequest) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        if payload.end_ms <= payload.start_ms:
            raise AppException("Text overlay end_ms must exceed start_ms.", code="EDITOR_VALIDATION_ERROR")
        domain = self._model_to_domain(tl)
        otrack = TimelineManager(domain).get_primary_track(TrackType.TEXT_OVERLAY.value)
        x_expr, y_expr = POSITION_PRESET_MAP.get(
            payload.position_preset,
            POSITION_PRESET_MAP["bottom_center"],
        )
        domain.text_overlays.append(
            TimelineTextOverlay(
                overlay_id=f"ovl_{uuid.uuid4().hex[:10]}",
                track_id=otrack.track_id,
                text=payload.text.strip(),
                start_ms=payload.start_ms,
                end_ms=payload.end_ms,
                position_preset=payload.position_preset,
                x_expr=x_expr,
                y_expr=y_expr,
                font_family=payload.font_family,
                font_size=payload.font_size,
                font_color=payload.font_color,
                bg_color=payload.bg_color,
                box_enabled=payload.box_enabled,
                opacity=payload.opacity,
                fade_in_ms=payload.fade_in_ms,
                fade_out_ms=payload.fade_out_ms,
            )
        )
        self._sync_domain_to_db(tl, domain, record_version_note=f"Added text overlay '{payload.text[:24]}'")
        self._db.commit()
        return self._serialize_timeline(tl)

    def update_text_overlay(
        self,
        project_id: str,
        overlay_id: str,
        payload: TextOverlayUpdateRequest,
    ) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        target = next((o for o in domain.text_overlays if o.overlay_id == overlay_id), None)
        if target is None:
            raise AppException("Text overlay not found.", code="OVERLAY_NOT_FOUND", status_code=404)
        if payload.text is not None:
            target.text = payload.text.strip()
        if payload.start_ms is not None:
            target.start_ms = payload.start_ms
        if payload.end_ms is not None:
            target.end_ms = payload.end_ms
        if target.end_ms <= target.start_ms:
            raise AppException("Text overlay end_ms must exceed start_ms.", code="EDITOR_VALIDATION_ERROR")
        if payload.position_preset is not None:
            target.position_preset = payload.position_preset
            target.x_expr, target.y_expr = POSITION_PRESET_MAP.get(
                payload.position_preset, (target.x_expr, target.y_expr)
            )
        if payload.font_family is not None:
            target.font_family = payload.font_family
        if payload.font_size is not None:
            target.font_size = payload.font_size
        if payload.font_color is not None:
            target.font_color = payload.font_color
        if payload.bg_color is not None:
            target.bg_color = payload.bg_color
        if payload.box_enabled is not None:
            target.box_enabled = payload.box_enabled
        if payload.opacity is not None:
            target.opacity = payload.opacity

        self._sync_domain_to_db(tl, domain, record_version_note=f"Updated text overlay '{target.text[:24]}'")
        self._db.commit()
        return self._serialize_timeline(tl)

    def delete_text_overlay(self, project_id: str, overlay_id: str) -> EditorTimelineResponse:
        self._require_project(project_id)
        tl = self._require_timeline(project_id)
        domain = self._model_to_domain(tl)
        before = len(domain.text_overlays)
        domain.text_overlays = [o for o in domain.text_overlays if o.overlay_id != overlay_id]
        if len(domain.text_overlays) == before:
            raise AppException("Text overlay not found.", code="OVERLAY_NOT_FOUND", status_code=404)
        self._sync_domain_to_db(tl, domain, record_version_note="Deleted text overlay")
        self._db.commit()
        return self._serialize_timeline(tl)

    # ------------------------------------------------------------------
    # Render Orchestration, Progress, Cancel, Retry & Persistence
    # ------------------------------------------------------------------

    def _ensure_no_active_render(self, project_id: str) -> None:
        active = self._db.scalar(
            select(RenderJobModel).where(
                RenderJobModel.project_id == project_id,
                RenderJobModel.status.in_(["queued", "running"]),
            )
        )
        if active is not None:
            raise AppException(
                message=(
                    f"Render job '{active.render_job_id}' is already {active.status} for this project. "
                    "Wait for it to finish or cancel it before starting another render."
                ),
                code="RENDER_ALREADY_ACTIVE",
                status_code=http_status.HTTP_409_CONFLICT,
            )

    def start_render(
        self,
        project_id: str,
        payload: RenderStartRequest,
        *,
        run_async: bool = True,
    ) -> RenderJobResponse:
        project = self._require_project(project_id)
        tl = self._require_timeline(project_id)
        self._ensure_no_active_render(project_id)

        caps = check_ffmpeg_capabilities()
        if not caps.ffmpeg_available or not caps.ffprobe_available:
            raise AppException(
                message="FFmpeg and FFprobe are required for rendering, but are unavailable on this host.",
                code="FFMPEG_UNAVAILABLE",
                status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        domain = self._model_to_domain(tl)
        try:
            TimelineManager(domain).validate_integrity()
        except EditorError as exc:
            raise AppException(str(exc), code=exc.code) from exc

        rt_status = self._runtime.get_runtime_status()
        use_worker = (
            payload.execution_target == "worker"
            and rt_status.connected
            and rt_status.active_session_id is not None
        )
        exec_target = "worker" if use_worker else "local"
        session_id = rt_status.active_session_id if use_worker else None

        now = _utcnow()
        sub_mode = payload.subtitle_mode or domain.subtitle_mode or SubtitleRenderMode.NONE.value

        pjob = ProductionJobModel(
            job_id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            job_type="video_render",
            status=JobStatus.RUNNING.value,
            progress=0,
            current_stage="Video editing",
            runtime_session_id=session_id,
            started_at=now,
        )
        self._db.add(pjob)

        rjob = RenderJobModel(
            render_job_id=f"rnd_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            timeline_id=tl.timeline_id,
            production_job_id=pjob.job_id,
            runtime_session_id=session_id,
            execution_target=exec_target,
            profile_id=payload.profile_id,
            quality_preset=payload.quality_preset,
            subtitle_mode=sub_mode,
            export_settings=payload.model_dump(mode="json"),
            timeline_snapshot=domain.to_dict(),
            status="queued" if use_worker else "running",
            progress_percent=1.0,
            current_step="Queued for worker render" if use_worker else "Starting FFmpeg render pipeline",
            logs=["Render job initialized."],
            created_at=now,
            updated_at=now,
        )
        self._db.add(rjob)

        attempt = RenderAttemptModel(
            attempt_id=f"rat_{uuid.uuid4().hex[:12]}",
            render_job_id=rjob.render_job_id,
            project_id=project_id,
            attempt_number=1,
            status="queued" if use_worker else "running",
            created_at=now,
        )
        self._db.add(attempt)

        stage = self._get_stage(project_id, "Video editing")
        if stage is not None:
            stage.stage_status = StageStatus.RUNNING.value
            stage.progress = max(stage.progress, 35)
            if stage.started_at is None:
                stage.started_at = now
        project.current_stage = "Video editing"
        project.updated_at = now
        self._db.flush()

        if use_worker and session_id:
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                agent_id="video_editor_agent",
                task_type="editor_render_video",
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    "render_job_id": rjob.render_job_id,
                    "attempt_id": attempt.attempt_id,
                    "timeline": domain.to_dict(),
                    "export_settings": payload.model_dump(mode="json"),
                },
                message="Queued final video render on connected worker.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            rjob.worker_task_id = task.task_id
            self._db.commit()
            return self._serialize_render_job(rjob)

        self._db.commit()
        if run_async:
            self._spawn_local_render_thread(rjob.render_job_id, attempt.attempt_id)
            self._db.refresh(rjob)
            return self._serialize_render_job(rjob)

        self._execute_local_render(rjob.render_job_id, attempt.attempt_id)
        self._db.expire_all()
        refreshed = self._db.get(RenderJobModel, rjob.render_job_id)
        assert refreshed is not None
        return self._serialize_render_job(refreshed)

    def _spawn_local_render_thread(self, render_job_id: str, attempt_id: str) -> None:
        cancel_ev = _register_cancel_event(render_job_id)
        th = threading.Thread(
            target=self._execute_local_render,
            args=(render_job_id, attempt_id, cancel_ev),
            name=f"docustudio-render-{render_job_id}",
            daemon=True,
        )
        with _ACTIVE_RENDER_LOCK:
            _RENDER_THREADS[render_job_id] = th
        th.start()

    def _execute_local_render(
        self,
        render_job_id: str,
        attempt_id: str,
        cancel_ev: threading.Event | None = None,
    ) -> None:
        if cancel_ev is None:
            cancel_ev = _register_cancel_event(render_job_id)
        factory = get_session_factory(self._settings.database_url)
        last_reported = {"pct": -1.0}

        def _on_progress(pct: float, step: str) -> None:
            if pct - last_reported["pct"] < 4.0 and pct < 100.0:
                return
            last_reported["pct"] = pct
            db = factory()
            try:
                rj = db.get(RenderJobModel, render_job_id)
                if rj and rj.status in {"queued", "running"}:
                    rj.progress_percent = float(pct)
                    rj.current_step = step[:255]
                    rj.updated_at = _utcnow()
                    if rj.cancel_requested:
                        cancel_ev.set()
                    db.commit()
            except Exception:
                db.rollback()
            finally:
                db.close()

        db = factory()
        try:
            rj = db.get(RenderJobModel, render_job_id)
            att = db.get(RenderAttemptModel, attempt_id)
            if rj is None or att is None:
                return
            project = db.get(ProjectModel, rj.project_id)
            if project is None:
                return
            timeline = TimelineProject.from_dict(rj.timeline_snapshot)
            settings_dict = dict(rj.export_settings or {})

            with tempfile.TemporaryDirectory(prefix=f"docustudio_rndout_{rj.project_id}_") as tmpdir:
                out_file = Path(tmpdir) / f"{rj.project_id}_{rj.profile_id}.mp4"
                result = render_timeline_video(
                    timeline,
                    output_path=out_file,
                    profile_id=str(settings_dict.get("profile_id") or rj.profile_id),
                    quality_preset=str(settings_dict.get("quality_preset") or rj.quality_preset),
                    subtitle_mode=settings_dict.get("subtitle_mode") or rj.subtitle_mode,
                    custom_width=settings_dict.get("custom_width"),
                    custom_height=settings_dict.get("custom_height"),
                    custom_fps=settings_dict.get("custom_fps"),
                    custom_aspect_ratio=settings_dict.get("custom_aspect_ratio"),
                    cancel_event=cancel_ev,
                    progress_callback=_on_progress,
                    work_parent_dir=Path(tmpdir),
                )
                rendered_bytes = out_file.read_bytes() if result.success and out_file.is_file() else None
                rendered_name = out_file.name if result.success else None

            svc = EditorService(db, self._settings, runtime_service=self._runtime)
            svc.apply_render_outcome(
                render_job_id=render_job_id,
                attempt_id=attempt_id,
                result_dict=result.to_dict(),
                rendered_bytes=rendered_bytes,
                rendered_filename=rendered_name,
            )
            db.commit()
        except Exception as exc:
            logger.exception("Local render failed unexpectedly for %s: %s", render_job_id, exc)
            db.rollback()
            rj = db.get(RenderJobModel, render_job_id)
            att = db.get(RenderAttemptModel, attempt_id)
            now = _utcnow()
            if rj is not None:
                rj.status = "failed"
                rj.error_code = "RENDER_FAILED"
                rj.error_message = str(exc)
                rj.current_step = "Failed"
                rj.completed_at = now
                rj.updated_at = now
            if att is not None:
                att.status = "failed"
                att.error_code = "RENDER_FAILED"
                att.error_message = str(exc)
                att.completed_at = now
            db.commit()
        finally:
            db.close()
            _cleanup_render_handles(render_job_id)

    def store_validated_render_bytes(
        self,
        *,
        project: ProjectModel,
        rjob: RenderJobModel,
        filename: str,
        content: bytes,
        upscaled: bool = False,
        font_fallback_used: bool = False,
    ) -> RenderAssetModel:
        if not content:
            raise AppException("Rendered video file is empty.", code="EMPTY_ASSET_FILE", status_code=400)
        clean_name = Path(filename).name
        with tempfile.TemporaryDirectory(prefix="docustudio_rndval_") as tmpdir:
            tmp_path = Path(tmpdir) / clean_name
            tmp_path.write_bytes(content)
            try:
                info = validate_rendered_video(tmp_path, expect_audio=True, min_duration_ms=100)
            except EditorError as exc:
                raise AppException(str(exc), code=exc.code, status_code=422) from exc

        stored = self._storage.save_asset(
            project_id=project.project_id,
            asset_type=AssetType.EXPORT.value,
            original_filename=clean_name,
            content=content,
            mime_type="video/mp4",
        )
        stage = self._get_stage(project.project_id, "Video editing")
        now = _utcnow()
        proj_asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project.project_id,
            stage_id=stage.stage_id if stage else None,
            filename=stored.filename,
            asset_type=AssetType.EXPORT.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type="video/mp4",
            checksum=stored.checksum,
            created_at=now,
        )
        self._db.add(proj_asset)
        self._db.flush()

        # Mark prior latest render false (without deleting them!)
        for old in self._db.scalars(
            select(RenderAssetModel).where(
                RenderAssetModel.project_id == project.project_id,
                RenderAssetModel.is_latest.is_(True),
            )
        ).all():
            old.is_latest = False

        latest_script = self._db.scalar(
            select(ScriptModel)
            .where(ScriptModel.project_id == project.project_id)
            .order_by(ScriptModel.is_approved.desc(), ScriptModel.updated_at.desc())
        )
        summary = (
            (latest_script.introduction or latest_script.full_narration_text or "")[:800]
            if latest_script
            else project.description
        )
        aspect = str((rjob.timeline_snapshot or {}).get("aspect_ratio") or project.aspect_ratio or "16:9")
        if rjob.profile_id == "youtube_shorts_1080p":
            aspect = "9:16"
        elif rjob.profile_id == "square_1080p":
            aspect = "1:1"

        ra_id = f"rna_{uuid.uuid4().hex[:12]}"
        dl_url = f"/api/v1/projects/{project.project_id}/assets/{proj_asset.asset_id}/download"
        handoff = build_phase10_handoff_metadata(
            project_id=project.project_id,
            title=latest_script.title if latest_script else project.project_name,
            render_job_id=rjob.render_job_id,
            asset_id=proj_asset.asset_id,
            storage_path=stored.storage_path,
            download_url=dl_url,
            checksum=stored.checksum,
            width=info.width,
            height=info.height,
            fps=info.fps,
            aspect_ratio=aspect,
            duration_ms=info.duration_ms,
            file_size_bytes=stored.file_size,
            script_summary=summary,
        )

        ra = RenderAssetModel(
            render_asset_id=ra_id,
            asset_id=proj_asset.asset_id,
            project_id=project.project_id,
            render_job_id=rjob.render_job_id,
            timeline_id=rjob.timeline_id,
            profile_id=rjob.profile_id,
            quality_preset=rjob.quality_preset,
            subtitle_mode=rjob.subtitle_mode,
            aspect_ratio=aspect,
            width=info.width,
            height=info.height,
            fps=info.fps,
            duration_ms=info.duration_ms,
            container_format=info.container_format,
            video_codec=info.video_codec,
            audio_codec=info.audio_codec,
            has_audio=info.has_audio,
            upscaled=upscaled,
            font_fallback_used=font_fallback_used,
            is_latest=True,
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            validated=True,
            validation_diagnostics=info.to_dict(),
            phase10_handoff=handoff,
            created_at=now,
        )
        self._db.add(ra)
        self._db.flush()
        return ra

    def apply_render_outcome(
        self,
        *,
        render_job_id: str,
        attempt_id: str,
        result_dict: dict[str, Any],
        rendered_bytes: bytes | None = None,
        rendered_filename: str | None = None,
        uploaded_render_asset: RenderAssetModel | None = None,
    ) -> None:
        rjob = self._db.get(RenderJobModel, render_job_id)
        att = self._db.get(RenderAttemptModel, attempt_id)
        if rjob is None or att is None:
            return
        project = self._db.get(ProjectModel, rjob.project_id)
        if project is None:
            return
        now = _utcnow()
        success = bool(result_dict.get("success", False))
        rjob.warnings = list(result_dict.get("warnings") or [])
        rjob.logs = list(result_dict.get("logs") or [])

        if success:
            ra = uploaded_render_asset
            if ra is None and rendered_bytes is not None:
                ra = self.store_validated_render_bytes(
                    project=project,
                    rjob=rjob,
                    filename=rendered_filename or f"{project.project_id}_{rjob.profile_id}.mp4",
                    content=rendered_bytes,
                    upscaled=bool(result_dict.get("upscaled", False)),
                    font_fallback_used=bool(result_dict.get("font_fallback_used", False)),
                )
            if ra is None:
                success = False
                result_dict["error_code"] = "MISSING_RENDER_OUTPUT"
                result_dict["error_message"] = "Render reported success without output video file."
            else:
                rjob.output_render_asset_id = ra.render_asset_id
                att.output_render_asset_id = ra.render_asset_id

        if success:
            rjob.status = "completed"
            rjob.progress_percent = 100.0
            rjob.current_step = "Completed & Validated"
            rjob.error_code = None
            rjob.error_message = None
            rjob.completed_at = now
            att.status = "completed"
            att.completed_at = now

            if rjob.production_job_id:
                pjob = self._db.get(ProductionJobModel, rjob.production_job_id)
                if pjob:
                    pjob.status = JobStatus.COMPLETED.value
                    pjob.progress = 100
                    pjob.completed_at = now
                    pjob.error_message = None

            for stage_name in ("Video editing", "Export"):
                st = self._get_stage(project.project_id, stage_name)
                if st is not None:
                    st.stage_status = StageStatus.COMPLETED.value
                    st.progress = 100
                    if st.started_at is None:
                        st.started_at = now
                    st.completed_at = now

            self._recalculate_project_progress(project)
            project.current_stage = "Export"
            project.updated_at = now
            if project.auto_checkpoint_recovery:
                self._checkpoints.create_checkpoint(
                    project,
                    checkpoint_name=f"Video Render Complete · {rjob.profile_id}",
                    job_id=rjob.production_job_id,
                    stage_name="Export",
                    progress_override=project.progress,
                    runtime_session={"render_job_id": rjob.render_job_id},
                    automatic=True,
                )
        else:
            err_code = str(result_dict.get("error_code") or "RENDER_FAILED")
            err_msg = str(result_dict.get("error_message") or "Render failed.")
            is_cancel = err_code == "RENDER_CANCELLED" or rjob.cancel_requested
            final_status = "cancelled" if is_cancel else "failed"
            rjob.status = final_status
            rjob.error_code = err_code
            rjob.error_message = err_msg
            rjob.current_step = "Cancelled" if is_cancel else "Failed"
            rjob.completed_at = now
            att.status = final_status
            att.error_code = err_code
            att.error_message = err_msg
            att.completed_at = now

            if rjob.production_job_id:
                pjob = self._db.get(ProductionJobModel, rjob.production_job_id)
                if pjob:
                    pjob.status = JobStatus.CANCELLED.value if is_cancel else JobStatus.FAILED.value
                    pjob.completed_at = now
                    pjob.error_message = err_msg

            st = self._get_stage(project.project_id, "Video editing")
            if st is not None and st.stage_status != StageStatus.COMPLETED.value:
                st.stage_status = StageStatus.INTERRUPTED.value if is_cancel else StageStatus.FAILED.value

        rjob.updated_at = now
        self._db.flush()

    def get_render_job(self, project_id: str, render_job_id: str) -> RenderJobResponse:
        self._require_project(project_id)
        rjob = self._db.get(RenderJobModel, render_job_id)
        if rjob is None or rjob.project_id != project_id:
            raise AppException(
                message=f"Render job '{render_job_id}' not found.",
                code="RENDER_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return self._serialize_render_job(rjob)

    def cancel_render(self, project_id: str, render_job_id: str) -> RenderJobResponse:
        self._require_project(project_id)
        rjob = self._db.get(RenderJobModel, render_job_id)
        if rjob is None or rjob.project_id != project_id:
            raise AppException("Render job not found.", code="RENDER_JOB_NOT_FOUND", status_code=404)
        now = _utcnow()
        rjob.cancel_requested = True
        rjob.updated_at = now
        _trigger_cancel_event(render_job_id)

        if rjob.worker_task_id:
            task = self._db.get(AgentWorkerTaskModel, rjob.worker_task_id)
            if task and task.status in {"queued", "running"}:
                task.cancel_requested = True
                if task.status == "queued":
                    task.status = "cancelled"
                    task.completed_at = now
                    rjob.status = "cancelled"
                    rjob.current_step = "Cancelled"
                    rjob.completed_at = now
                task.updated_at = now

        if rjob.status == "queued" and not rjob.worker_task_id:
            rjob.status = "cancelled"
            rjob.current_step = "Cancelled"
            rjob.completed_at = now

        self._db.commit()
        return self._serialize_render_job(rjob)

    def retry_render(
        self,
        project_id: str,
        render_job_id: str,
        *,
        run_async: bool = True,
    ) -> RenderJobResponse:
        self._require_project(project_id)
        rjob = self._db.get(RenderJobModel, render_job_id)
        if rjob is None or rjob.project_id != project_id:
            raise AppException("Render job not found.", code="RENDER_JOB_NOT_FOUND", status_code=404)
        self._ensure_no_active_render(project_id)
        if rjob.status not in {"failed", "cancelled", "interrupted"}:
            raise AppException(
                message=f"Render job '{render_job_id}' is '{rjob.status}' and does not require retry.",
                code="INVALID_RETRY_STATE",
                status_code=400,
            )

        now = _utcnow()
        attempt_no = len(rjob.attempts) + 1
        rjob.cancel_requested = False
        rjob.error_code = None
        rjob.error_message = None
        rjob.completed_at = None
        rjob.progress_percent = 1.0
        rjob.status = "queued" if rjob.execution_target == "worker" else "running"
        rjob.current_step = f"Retrying render (attempt #{attempt_no})"
        rjob.updated_at = now

        att = RenderAttemptModel(
            attempt_id=f"rat_{uuid.uuid4().hex[:12]}",
            render_job_id=rjob.render_job_id,
            project_id=project_id,
            attempt_number=attempt_no,
            status=rjob.status,
            created_at=now,
        )
        self._db.add(att)
        self._db.commit()

        if rjob.execution_target == "local":
            if run_async:
                self._spawn_local_render_thread(rjob.render_job_id, att.attempt_id)
            else:
                self._execute_local_render(rjob.render_job_id, att.attempt_id)
                self._db.expire_all()
                rjob = self._db.get(RenderJobModel, render_job_id) or rjob
        return self._serialize_render_job(rjob)

    def extract_keyframe(
        self,
        project_id: str,
        render_asset_id: str,
        timestamp_seconds: float = 1.0,
    ) -> dict[str, Any]:
        self._require_project(project_id)
        ra = self._db.get(RenderAssetModel, render_asset_id)
        if ra is None or ra.project_id != project_id:
            raise AppException("Render asset not found.", code="RENDER_ASSET_NOT_FOUND", status_code=404)
        pa = self._db.get(ProjectAssetModel, ra.asset_id)
        if pa is None:
            raise AppException("Underlying project asset missing.", code="ASSET_NOT_FOUND", status_code=404)
        video_path = self._resolve_asset_disk_path(project_id, pa)

        with tempfile.TemporaryDirectory(prefix="docustudio_frame_") as tmpdir:
            frame_out = Path(tmpdir) / f"frame_{ra.render_asset_id}.png"
            extract_representative_frame(
                video_path, output_image_path=frame_out, timestamp_seconds=timestamp_seconds
            )
            content = frame_out.read_bytes()

        stored = self._storage.save_asset(
            project_id=project_id,
            asset_type=AssetType.IMAGE.value,
            original_filename=f"keyframe_{ra.render_asset_id}.png",
            content=content,
            mime_type="image/png",
        )
        img_asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            filename=stored.filename,
            asset_type=AssetType.IMAGE.value,
            storage_path=stored.storage_path,
            file_size=stored.file_size,
            mime_type="image/png",
            checksum=stored.checksum,
        )
        self._db.add(img_asset)
        self._db.commit()
        return {
            "asset_id": img_asset.asset_id,
            "filename": stored.filename,
            "download_url": f"/api/v1/projects/{project_id}/assets/{img_asset.asset_id}/download",
            "checksum": stored.checksum,
        }
