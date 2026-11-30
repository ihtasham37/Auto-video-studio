"""Phase 7 Voice Generation, Validation, Section Retry, Audio Post-Processing, and Checkpoint Service."""

from __future__ import annotations

import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.voice_agent import (
    AudioGenerationMode,
    AudioOutputFormat,
    AudioProcessingError,
    TTSSynthesizerBackend,
    VoiceAgent,
    VoiceAgentError,
    VoiceGenerationInput,
    VoicePreviewInput,
    concatenate_audio_files,
    export_audio,
    inspect_and_validate_audio,
    is_ffmpeg_available,
    is_mp3_encoder_available,
    normalize_volume_audio,
    trim_silence_audio,
)
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.db.models import (
    AgentWorkerTaskModel,
    AudioAssetModel,
    LoadedModelInstanceModel,
    ModelCacheEntryModel,
    ProductionJobModel,
    ProjectAssetModel,
    ProjectModel,
    ProjectStageModel,
    ScriptModel,
    ScriptSectionModel,
    VoiceGenerationJobModel,
    VoiceGenerationSectionModel,
)
from app.schemas.project import AssetType, JobStatus, ProjectLifecycleState, StageStatus
from app.schemas.runtime import RuntimeProvider
from app.schemas.script_voice import (
    AudioAssetResponse,
    AudioAssetsListResponse,
    AudioCombineRequest,
    AudioExportRequest,
    AudioNormalizeRequest,
    AudioProcessingResponse,
    AudioTrimSilenceRequest,
    TTSModelCapabilitiesResponse,
    TTSModelsDiscoveryResponse,
    VoiceDescriptorResponse,
    VoiceGenerateRequest,
    VoiceGenerationJobResponse,
    VoiceGenerationSectionResponse,
    VoiceListResponse,
    VoicePreviewRequest,
    VoicePreviewResponse,
    VoiceRetrySectionRequest,
)
from app.services.checkpoint_service import CheckpointService, resolve_project_storage
from app.services.model_service import ModelManagementService
from app.services.runtime_service import RuntimeService
from storage.project_storage import ProjectStorageProvider

logger = get_logger("docustudio.voice_service")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class VoiceService:
    """Coordinates TTS discovery, voice preview, narration synthesis, retry, and audio post-processing."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        *,
        storage: ProjectStorageProvider | None = None,
        runtime_service: RuntimeService | None = None,
        synthesizer: TTSSynthesizerBackend | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or resolve_project_storage(settings)
        self._runtime = runtime_service or RuntimeService(settings)
        self._checkpoints = CheckpointService(db, self._storage, settings)
        self._synthesizer = synthesizer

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

    def _require_voice_job(self, project_id: str, voice_job_id: str) -> VoiceGenerationJobModel:
        job = self._db.get(VoiceGenerationJobModel, voice_job_id)
        if job is None or job.project_id != project_id:
            raise AppException(
                message=f"Voice generation job '{voice_job_id}' was not found for project '{project_id}'.",
                code="VOICE_JOB_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return job

    def _require_audio_asset(self, project_id: str, audio_asset_id: str) -> AudioAssetModel:
        audio = self._db.get(AudioAssetModel, audio_asset_id)
        if audio is None or audio.project_id != project_id:
            raise AppException(
                message=f"Audio asset '{audio_asset_id}' was not found for project '{project_id}'.",
                code="AUDIO_ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return audio

    def _resolve_execution_target(self) -> tuple[str, str]:
        rt = self._runtime.get_runtime_status()
        if rt.connected and rt.active_session_id:
            return "worker", rt.active_session_id
        if rt.provider == RuntimeProvider.LOCAL:
            return "local", "local"
        raise AppException(
            message="Runtime is disconnected. Connect a Colab, Kaggle, or Local GPU runtime before generating voice audio.",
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

    def _build_voice_agent(self) -> VoiceAgent:
        return VoiceAgent(synthesizer=self._synthesizer)

    def serialize_audio_asset(self, model: AudioAssetModel) -> AudioAssetResponse:
        return AudioAssetResponse(
            audio_asset_id=model.audio_asset_id,
            asset_id=model.asset_id,
            project_id=model.project_id,
            script_id=model.script_id,
            voice_job_id=model.voice_job_id,
            section_id=model.section_id,
            section_order=model.section_order,
            role=model.role,
            model_id=model.model_id,
            voice_id=model.voice_id,
            language=model.language,
            audio_format=model.audio_format,
            sample_rate=int(model.sample_rate),
            channels=int(model.channels),
            duration_seconds=float(model.duration_seconds),
            file_size_bytes=int(model.file_size_bytes),
            checksum=model.checksum,
            validated=bool(model.validated),
            processing_applied=list(model.processing_applied or []),
            source_audio_asset_id=model.source_audio_asset_id,
            download_url=f"/api/v1/projects/{model.project_id}/assets/{model.asset_id}/download",
            created_at=model.created_at,
        )

    def serialize_voice_job(
        self,
        job: VoiceGenerationJobModel,
        *,
        task_id: str | None = None,
    ) -> VoiceGenerationJobResponse:
        sec_rows = list(
            self._db.scalars(
                select(VoiceGenerationSectionModel)
                .where(VoiceGenerationSectionModel.voice_job_id == job.voice_job_id)
                .order_by(VoiceGenerationSectionModel.section_order.asc())
            ).all()
        )
        asset_ids = [s.audio_asset_id for s in sec_rows if s.audio_asset_id]
        if job.master_audio_asset_id:
            asset_ids.append(job.master_audio_asset_id)
        asset_lookup: dict[str, AudioAssetModel] = {}
        if asset_ids:
            for a in self._db.scalars(
                select(AudioAssetModel).where(AudioAssetModel.audio_asset_id.in_(asset_ids))
            ).all():
                asset_lookup[a.audio_asset_id] = a

        sec_dtos = [
            VoiceGenerationSectionResponse(
                voice_section_id=s.voice_section_id,
                section_id=s.section_id,
                section_order=int(s.section_order),
                section_title=s.section_title,
                status=s.status,
                audio_asset_id=s.audio_asset_id,
                audio_asset=(
                    self.serialize_audio_asset(asset_lookup[s.audio_asset_id])
                    if s.audio_asset_id and s.audio_asset_id in asset_lookup
                    else None
                ),
                attempt_count=int(s.attempt_count),
                error_message=s.error_message,
                updated_at=s.updated_at,
            )
            for s in sec_rows
        ]
        master_dto = (
            self.serialize_audio_asset(asset_lookup[job.master_audio_asset_id])
            if job.master_audio_asset_id and job.master_audio_asset_id in asset_lookup
            else None
        )
        return VoiceGenerationJobResponse(
            voice_job_id=job.voice_job_id,
            project_id=job.project_id,
            script_id=job.script_id,
            production_job_id=job.production_job_id,
            runtime_session_id=job.runtime_session_id,
            model_id=job.model_id,
            mode=job.mode,
            voice_settings=dict(job.voice_settings or {}),
            status=job.status,
            progress=float(job.progress),
            total_sections=int(job.total_sections),
            completed_sections=int(job.completed_sections),
            failed_sections=int(job.failed_sections),
            master_audio_asset_id=job.master_audio_asset_id,
            master_audio_asset=master_dto,
            cancel_requested=bool(job.cancel_requested),
            error_message=job.error_message,
            sections=sec_dtos,
            task_id=task_id,
            created_at=job.created_at,
            updated_at=job.updated_at,
            completed_at=job.completed_at,
        )

    def discover_tts_models(self) -> TTSModelsDiscoveryResponse:
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt, session_id, is_remote = model_svc._active_runtime_context()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        cached_ids, loaded_ids = self._session_cache_and_loaded(session_id)
        if not is_remote and rt.provider == RuntimeProvider.LOCAL:
            for entry in model_svc._cache_mgr.list_entries(verify_integrity=False):
                if entry.is_complete:
                    cached_ids.add(entry.model_id)

        agent = self._build_voice_agent()
        caps_list = agent.discover_tts_models(
            registry=model_svc._registry,
            cache_manager=model_svc._cache_mgr,
            lifecycle_manager=model_svc._lifecycle,
            hardware=hw,
            compatibility=model_svc._compat,
            cached_model_ids=cached_ids,
            loaded_model_ids=loaded_ids,
        )
        dtos = [
            TTSModelCapabilitiesResponse(
                model_id=c.model_id,
                display_name=c.display_name,
                huggingface_repo=c.huggingface_repo,
                supported_languages=list(c.supported_languages),
                supports_gender_selection=c.supports_gender_selection,
                supports_speed=c.supports_speed,
                supports_pitch=c.supports_pitch,
                supports_volume=c.supports_volume,
                supports_preview=c.supports_preview,
                supported_formats=list(c.supported_formats),
                supported_sample_rates=list(c.supported_sample_rates),
                voices=[VoiceDescriptorResponse(**v.to_dict()) for v in c.voices],
                requires_gpu=c.requires_gpu,
                cached=c.cached,
                loaded=c.loaded,
                compatible=c.compatible,
                compatibility_status=c.compatibility_status,
                compatibility_reason=c.compatibility_reason,
            )
            for c in caps_list
        ]
        return TTSModelsDiscoveryResponse(
            models=dtos,
            runtime_connected=bool(rt.connected or rt.provider == RuntimeProvider.LOCAL),
            provider=rt.provider.value,
            ffmpeg_available=is_ffmpeg_available(),
            mp3_export_available=is_mp3_encoder_available(),
        )

    def get_voices(
        self,
        model_id: str,
        *,
        language: str | None = None,
        gender: str | None = None,
    ) -> VoiceListResponse:
        discovery = self.discover_tts_models()
        target = next((m for m in discovery.models if m.model_id == model_id), None)
        if target is None:
            raise AppException(
                message=f"TTS model '{model_id}' was not found.",
                code="NO_COMPATIBLE_TTS_MODEL",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        voices = target.voices
        if language:
            lang_l = language.strip().lower()
            filtered = [v for v in voices if v.language.lower() == lang_l]
            if filtered:
                voices = filtered
        if gender and target.supports_gender_selection:
            g_l = gender.strip().lower()
            voices = [v for v in voices if (v.gender or "").lower() == g_l]
        return VoiceListResponse(
            model_id=model_id,
            voices=voices,
            supports_gender_selection=target.supports_gender_selection,
            supports_preview=target.supports_preview,
        )

    def store_validated_audio_bytes(
        self,
        *,
        project_id: str,
        filename: str,
        content: bytes,
        role: str,
        audio_format: str,
        sample_rate: int,
        channels: int,
        duration_seconds: float,
        script_id: str | None = None,
        voice_job_id: str | None = None,
        section_id: str | None = None,
        section_order: int | None = None,
        model_id: str | None = None,
        voice_id: str | None = None,
        language: str | None = None,
        processing_applied: list[str] | None = None,
        source_audio_asset_id: str | None = None,
        stage_id: str | None = None,
    ) -> AudioAssetModel:
        if not content:
            raise AppException(
                message="Audio file content must not be empty.",
                code="AUDIO_VALIDATION_FAILED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        # Write to temp file and run real audio decoder validation before persisting!
        with tempfile.TemporaryDirectory(prefix="docustudio_val_") as tmpdir:
            tmp_file = Path(tmpdir) / Path(filename).name
            tmp_file.write_bytes(content)
            report = inspect_and_validate_audio(tmp_file, expected_format=audio_format)
            if not report.valid:
                raise AppException(
                    message="; ".join(report.issues) or "Audio file failed validation.",
                    code="AUDIO_VALIDATION_FAILED",
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                )

            stored = self._storage.save_asset(
                project_id=project_id,
                asset_type=AssetType.AUDIO.value,
                original_filename=Path(filename).name,
                content=content,
                mime_type="audio/mpeg" if report.audio_format == "mp3" else "audio/wav",
            )

        now = _utcnow()
        proj_asset = ProjectAssetModel(
            asset_id=f"ast_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            stage_id=stage_id,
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

        audio_model = AudioAssetModel(
            audio_asset_id=f"aud_{uuid.uuid4().hex[:12]}",
            asset_id=proj_asset.asset_id,
            project_id=project_id,
            script_id=script_id,
            voice_job_id=voice_job_id,
            section_id=section_id,
            section_order=section_order,
            role=role,
            model_id=model_id,
            voice_id=voice_id,
            language=language,
            audio_format=report.audio_format,
            sample_rate=int(report.sample_rate or sample_rate),
            channels=int(report.channels or channels),
            duration_seconds=float(report.duration_seconds or duration_seconds),
            file_size_bytes=stored.file_size,
            checksum=stored.checksum,
            validated=True,
            processing_applied=list(processing_applied or []),
            source_audio_asset_id=source_audio_asset_id,
            created_at=now,
        )
        self._db.add(audio_model)
        self._db.flush()
        return audio_model

    def generate_preview(
        self,
        project_id: str,
        payload: VoicePreviewRequest,
    ) -> VoicePreviewResponse:
        self._require_project(project_id)
        discovery = self.discover_tts_models()
        caps = next((m for m in discovery.models if m.model_id == payload.model_id), None)
        if caps is None:
            raise AppException(
                message=f"TTS model '{payload.model_id}' is not registered.",
                code="NO_COMPATIBLE_TTS_MODEL",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        if not caps.supports_preview:
            raise AppException(
                message=f"Model '{caps.display_name}' does not support voice preview generation.",
                code="PREVIEW_NOT_SUPPORTED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        if payload.output_format == AudioOutputFormat.MP3 and not is_mp3_encoder_available():
            raise AppException(
                message="MP3 encoder (ffmpeg/libmp3lame) is not available on this host. Select WAV format.",
                code="MP3_ENCODER_UNAVAILABLE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        target, session_id = self._resolve_execution_target()
        now = _utcnow()

        if target == "worker":
            model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
            custom_defs = [m.to_dict() for m in model_svc._registry.list_models() if not m.is_builtin]
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                agent_id="voice_agent",
                task_type="voice_preview",
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    **payload.model_dump(mode="json"),
                    "model_definitions": custom_defs,
                },
                message=f"Queued voice preview for '{payload.voice_id}'.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            self._db.commit()
            return VoicePreviewResponse(
                status="queued",
                task_id=task.task_id,
                message="Voice preview queued on connected GPU worker.",
            )

        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt = self._runtime.get_runtime_status()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        agent = self._build_voice_agent()
        req = VoicePreviewInput(
            project_id=project_id,
            model_id=payload.model_id,
            voice_id=payload.voice_id,
            language=payload.language,
            sample_text=payload.sample_text,
            speed=payload.speed,
            pitch=payload.pitch,
            volume=payload.volume,
            sample_rate=payload.sample_rate,
            output_format=payload.output_format,
        )
        try:
            with tempfile.TemporaryDirectory(prefix="docustudio_prev_") as tmpdir:
                out_path, validation, _ = agent.generate_preview(
                    req,
                    output_dir=Path(tmpdir),
                    registry=model_svc._registry,
                    cache_manager=model_svc._cache_mgr,
                    lifecycle_manager=model_svc._lifecycle,
                    hardware=hw,
                    runtime_session_id=session_id,
                )
                audio_model = self.store_validated_audio_bytes(
                    project_id=project_id,
                    filename=f"preview_{payload.voice_id}.{validation.audio_format}",
                    content=out_path.read_bytes(),
                    role="preview",
                    audio_format=validation.audio_format,
                    sample_rate=validation.sample_rate,
                    channels=validation.channels,
                    duration_seconds=validation.duration_seconds,
                    model_id=payload.model_id,
                    voice_id=payload.voice_id,
                    language=payload.language,
                )
        except VoiceAgentError as exc:
            status_code = (
                http_status.HTTP_409_CONFLICT
                if exc.code in {"NO_COMPATIBLE_TTS_MODEL", "MODEL_NOT_DOWNLOADED", "RUNTIME_NOT_CONNECTED"}
                else http_status.HTTP_422_UNPROCESSABLE_ENTITY
            )
            raise AppException(message=exc.message, code=exc.code, status_code=status_code) from exc

        self._db.commit()
        return VoicePreviewResponse(
            status="completed",
            task_id=None,
            message=f"Generated voice preview for '{payload.voice_id}'.",
            audio_asset=self.serialize_audio_asset(audio_model),
        )

    def _voice_stage(self, project_id: str) -> ProjectStageModel | None:
        return self._db.scalar(
            select(ProjectStageModel).where(
                ProjectStageModel.project_id == project_id,
                ProjectStageModel.stage_name == "Voice",
            )
        )

    def _finalize_voice_stage_and_checkpoint(
        self,
        project: ProjectModel,
        voice_job: VoiceGenerationJobModel,
    ) -> None:
        now = _utcnow()
        all_stages = list(
            self._db.scalars(
                select(ProjectStageModel)
                .where(ProjectStageModel.project_id == project.project_id)
                .order_by(ProjectStageModel.stage_order.asc())
            ).all()
        )
        for st in all_stages:
            if st.stage_name == "Voice":
                st.stage_status = StageStatus.COMPLETED.value
                st.progress = 100
                if st.started_at is None:
                    st.started_at = now
                st.completed_at = now

        completed_count = len([st for st in all_stages if st.stage_status == StageStatus.COMPLETED.value])
        project.progress = max(int(project.progress), int(round((completed_count / max(len(all_stages), 1)) * 100)))
        project.current_stage = "Scene planning"
        project.project_status = ProjectLifecycleState.RECOVERABLE.value
        project.last_error = None
        project.updated_at = now

        if project.auto_checkpoint_recovery:
            self._checkpoints.create_checkpoint(
                project,
                checkpoint_name=f"Voice Narration Complete · {voice_job.mode}",
                job_id=voice_job.production_job_id,
                stage_name="Voice",
                progress_override=int(project.progress),
                automatic=True,
            )

    def generate_voice(
        self,
        project_id: str,
        payload: VoiceGenerateRequest,
    ) -> VoiceGenerationJobResponse:
        project = self._require_project(project_id)
        script = self._require_script(project_id, payload.script_id)
        if not script.is_approved:
            raise AppException(
                message="Script must be approved before generating narration audio.",
                code="SCRIPT_NOT_APPROVED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        if payload.output_format == AudioOutputFormat.MP3 and not is_mp3_encoder_available():
            raise AppException(
                message="MP3 encoder (ffmpeg/libmp3lame) is not available on this host. Select WAV format.",
                code="MP3_ENCODER_UNAVAILABLE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        target, session_id = self._resolve_execution_target()
        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt = self._runtime.get_runtime_status()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        agent = self._build_voice_agent()

        try:
            caps = agent.get_model_capabilities(
                payload.model_id,
                registry=model_svc._registry,
                cache_manager=model_svc._cache_mgr,
                lifecycle_manager=model_svc._lifecycle,
                hardware=hw,
            )
            req = VoiceGenerationInput(
                project_id=project_id,
                script_id=script.script_id,
                model_id=payload.model_id,
                language=payload.language,
                voice_id=payload.voice_id,
                gender=payload.gender,
                speed=payload.speed,
                pitch=payload.pitch,
                volume=payload.volume,
                output_format=payload.output_format,
                sample_rate=payload.sample_rate,
                pause_between_sections_ms=payload.pause_between_sections_ms,
                mode=payload.mode,
                trim_silence=payload.trim_silence,
                normalize_volume=payload.normalize_volume,
                unload_after=payload.unload_after,
            )
            req.validate(capabilities=caps)
        except VoiceAgentError as exc:
            raise AppException(
                message=exc.message,
                code=exc.code,
                status_code=http_status.HTTP_400_BAD_REQUEST,
            ) from exc

        if payload.mode == AudioGenerationMode.FULL_SCRIPT:
            work_sections = [
                {
                    "section_id": "full_script",
                    "section_order": 1,
                    "section_title": f"{script.title} (Full Narration)",
                    "narration_text": script.full_narration_text,
                }
            ]
        else:
            script_sections = list(
                self._db.scalars(
                    select(ScriptSectionModel)
                    .where(ScriptSectionModel.script_id == script.script_id)
                    .order_by(ScriptSectionModel.section_order.asc())
                ).all()
            )
            raw_candidates: list[dict[str, Any]] = []
            if (script.introduction or "").strip():
                raw_candidates.append(
                    {
                        "section_id": "intro",
                        "section_title": "Introduction",
                        "narration_text": script.introduction.strip(),
                    }
                )
            for s in script_sections:
                raw_candidates.append(
                    {
                        "section_id": s.section_id,
                        "section_title": s.section_title,
                        "narration_text": s.narration_text,
                    }
                )
            if (script.conclusion or "").strip():
                raw_candidates.append(
                    {
                        "section_id": "conclusion",
                        "section_title": "Conclusion",
                        "narration_text": script.conclusion.strip(),
                    }
                )

            if payload.section_ids:
                wanted = set(payload.section_ids)
                raw_candidates = [c for c in raw_candidates if c["section_id"] in wanted]
                if not raw_candidates:
                    raise AppException(
                        message="None of the requested section_ids were found on the script.",
                        code="SECTION_NOT_FOUND",
                        status_code=http_status.HTTP_404_NOT_FOUND,
                    )

            if not raw_candidates:
                raise AppException(
                    message="Approved script has no sections to synthesize.",
                    code="EMPTY_NARRATION",
                    status_code=http_status.HTTP_400_BAD_REQUEST,
                )

            work_sections = [
                {
                    "section_id": item["section_id"],
                    "section_order": idx,
                    "section_title": item["section_title"],
                    "narration_text": item["narration_text"],
                }
                for idx, item in enumerate(raw_candidates, start=1)
            ]

        now = _utcnow()
        voice_stage = self._voice_stage(project_id)
        if voice_stage is not None:
            voice_stage.stage_status = StageStatus.RUNNING.value
            voice_stage.progress = max(int(voice_stage.progress), 5)
            if voice_stage.started_at is None:
                voice_stage.started_at = now

        prod_job = ProductionJobModel(
            job_id=f"job_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            job_type="voice_generation",
            status=JobStatus.QUEUED.value if target == "worker" else JobStatus.RUNNING.value,
            progress=5,
            current_stage="Voice",
            runtime_session_id=session_id if target == "worker" else None,
            started_at=now,
        )
        self._db.add(prod_job)

        voice_job = VoiceGenerationJobModel(
            voice_job_id=f"vjob_{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            script_id=script.script_id,
            production_job_id=prod_job.job_id,
            runtime_session_id=session_id if target == "worker" else None,
            model_id=payload.model_id,
            mode=payload.mode.value,
            voice_settings=req.to_settings_dict(),
            status="queued" if target == "worker" else "running",
            progress=5.0,
            total_sections=len(work_sections),
            completed_sections=0,
            failed_sections=0,
            created_at=now,
            updated_at=now,
        )
        self._db.add(voice_job)
        self._db.flush()

        sec_map: dict[str, VoiceGenerationSectionModel] = {}
        for item in work_sections:
            vsec = VoiceGenerationSectionModel(
                voice_section_id=f"vsec_{uuid.uuid4().hex[:12]}",
                voice_job_id=voice_job.voice_job_id,
                project_id=project_id,
                script_id=script.script_id,
                section_id=str(item["section_id"]),
                section_order=int(item["section_order"]),
                section_title=str(item["section_title"]),
                status="pending",
                attempt_count=1,
                updated_at=now,
            )
            self._db.add(vsec)
            sec_map[str(item["section_id"])] = vsec
        self._db.flush()

        project.current_stage = "Voice"
        project.project_status = ProjectLifecycleState.IN_PROGRESS.value
        project.updated_at = now

        if target == "worker":
            custom_defs = [m.to_dict() for m in model_svc._registry.list_models() if not m.is_builtin]
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                agent_id="voice_agent",
                task_type="voice_generate",
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    **req.to_settings_dict(),
                    "job_id": voice_job.voice_job_id,
                    "script_id": script.script_id,
                    "unload_after": payload.unload_after,
                    "sections": work_sections,
                    "model_definitions": custom_defs,
                },
                message="Queued voice narration generation on connected GPU worker.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            self._db.commit()
            return self.serialize_voice_job(voice_job, task_id=task.task_id)

        # Local execution
        try:
            with tempfile.TemporaryDirectory(prefix="docustudio_vgen_") as tmpdir:
                batch = agent.generate_sections(
                    req,
                    sections=work_sections,
                    work_dir=Path(tmpdir),
                    registry=model_svc._registry,
                    cache_manager=model_svc._cache_mgr,
                    lifecycle_manager=model_svc._lifecycle,
                    hardware=hw,
                    runtime_session_id=session_id,
                )

                for sec_res in batch.section_results:
                    vsec = sec_map.get(sec_res.section_id)
                    if vsec is None:
                        continue
                    vsec.updated_at = _utcnow()
                    if sec_res.success and sec_res.file_path and sec_res.validation:
                        audio_model = self.store_validated_audio_bytes(
                            project_id=project_id,
                            filename=sec_res.file_path.name,
                            content=sec_res.file_path.read_bytes(),
                            role="full_narration" if payload.mode == AudioGenerationMode.FULL_SCRIPT else "section",
                            audio_format=sec_res.validation.audio_format,
                            sample_rate=sec_res.validation.sample_rate,
                            channels=sec_res.validation.channels,
                            duration_seconds=sec_res.validation.duration_seconds,
                            script_id=script.script_id,
                            voice_job_id=voice_job.voice_job_id,
                            section_id=sec_res.section_id,
                            section_order=sec_res.section_order,
                            model_id=payload.model_id,
                            voice_id=payload.voice_id,
                            language=payload.language,
                            processing_applied=[
                                p
                                for p, on in (
                                    ("trim_silence", payload.trim_silence),
                                    ("normalize_volume", payload.normalize_volume),
                                )
                                if on
                            ],
                            stage_id=voice_stage.stage_id if voice_stage else None,
                        )
                        vsec.status = "completed"
                        vsec.audio_asset_id = audio_model.audio_asset_id
                        vsec.error_message = None
                        if payload.mode == AudioGenerationMode.FULL_SCRIPT:
                            voice_job.master_audio_asset_id = audio_model.audio_asset_id
                    else:
                        vsec.status = "failed"
                        vsec.error_message = sec_res.error_message

                if batch.combined_file_path and batch.combined_validation:
                    master = self.store_validated_audio_bytes(
                        project_id=project_id,
                        filename=f"narration_{script.script_id}.{batch.combined_validation.audio_format}",
                        content=batch.combined_file_path.read_bytes(),
                        role="full_narration",
                        audio_format=batch.combined_validation.audio_format,
                        sample_rate=batch.combined_validation.sample_rate,
                        channels=batch.combined_validation.channels,
                        duration_seconds=batch.combined_validation.duration_seconds,
                        script_id=script.script_id,
                        voice_job_id=voice_job.voice_job_id,
                        model_id=payload.model_id,
                        voice_id=payload.voice_id,
                        language=payload.language,
                        processing_applied=["concatenate", "normalize_volume"] if payload.normalize_volume else ["concatenate"],
                        stage_id=voice_stage.stage_id if voice_stage else None,
                    )
                    voice_job.master_audio_asset_id = master.audio_asset_id

                voice_job.completed_sections = batch.completed_count
                voice_job.failed_sections = batch.failed_count
                voice_job.completed_at = _utcnow()
                voice_job.updated_at = _utcnow()

                if batch.cancelled:
                    voice_job.status = "cancelled"
                    prod_job.status = JobStatus.CANCELLED.value
                elif batch.failed_count > 0:
                    voice_job.status = "completed_with_errors" if batch.completed_count > 0 else "failed"
                    voice_job.error_message = f"{batch.failed_count} section(s) failed synthesis."
                    prod_job.status = JobStatus.FAILED.value
                    prod_job.error_message = voice_job.error_message
                    if voice_stage is not None:
                        voice_stage.stage_status = StageStatus.FAILED.value
                else:
                    voice_job.status = "completed"
                    voice_job.progress = 100.0
                    prod_job.status = JobStatus.COMPLETED.value
                    prod_job.progress = 100
                    prod_job.completed_at = _utcnow()
                    self._finalize_voice_stage_and_checkpoint(project, voice_job)

                self._db.commit()
                return self.serialize_voice_job(voice_job)

        except VoiceAgentError as exc:
            # Never destroy approved script when voice synthesis fails!
            voice_job.status = "failed"
            voice_job.error_message = exc.message
            voice_job.completed_at = _utcnow()
            prod_job.status = JobStatus.FAILED.value
            prod_job.error_message = exc.message
            prod_job.completed_at = _utcnow()
            if voice_stage is not None:
                voice_stage.stage_status = StageStatus.FAILED.value
            self._db.commit()
            status_code = (
                http_status.HTTP_409_CONFLICT
                if exc.code in {"NO_COMPATIBLE_TTS_MODEL", "MODEL_NOT_DOWNLOADED", "RUNTIME_NOT_CONNECTED"}
                else http_status.HTTP_422_UNPROCESSABLE_ENTITY
            )
            raise AppException(message=exc.message, code=exc.code, status_code=status_code) from exc

    def retry_failed_section(
        self,
        project_id: str,
        voice_job_id: str,
        section_id: str,
        payload: VoiceRetrySectionRequest | None = None,
    ) -> VoiceGenerationJobResponse:
        project = self._require_project(project_id)
        voice_job = self._require_voice_job(project_id, voice_job_id)
        vsec = self._db.scalar(
            select(VoiceGenerationSectionModel).where(
                VoiceGenerationSectionModel.voice_job_id == voice_job_id,
                VoiceGenerationSectionModel.section_id == section_id,
            )
        )
        if vsec is None:
            raise AppException(
                message=f"Section '{section_id}' not found in voice job '{voice_job_id}'.",
                code="SECTION_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        if vsec.status == "completed":
            raise AppException(
                message=f"Section '{vsec.section_title}' already completed successfully and does not need retry.",
                code="SECTION_ALREADY_COMPLETED",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        script = self._require_script(project_id, voice_job.script_id)
        if section_id == "full_script":
            narration_text = script.full_narration_text
        elif section_id == "intro":
            narration_text = (script.introduction or "").strip()
            if not narration_text:
                raise AppException(
                    message="Script introduction text is empty.",
                    code="SECTION_NOT_FOUND",
                    status_code=http_status.HTTP_404_NOT_FOUND,
                )
        elif section_id == "conclusion":
            narration_text = (script.conclusion or "").strip()
            if not narration_text:
                raise AppException(
                    message="Script conclusion text is empty.",
                    code="SECTION_NOT_FOUND",
                    status_code=http_status.HTTP_404_NOT_FOUND,
                )
        else:
            sec_model = self._db.get(ScriptSectionModel, section_id)
            if sec_model is None:
                raise AppException(
                    message=f"Script section '{section_id}' no longer exists.",
                    code="SECTION_NOT_FOUND",
                    status_code=http_status.HTTP_404_NOT_FOUND,
                )
            narration_text = sec_model.narration_text

        target, session_id = self._resolve_execution_target()
        vs = dict(voice_job.voice_settings or {})
        model_id = (payload.model_id if payload and payload.model_id else None) or voice_job.model_id
        voice_id = (payload.voice_id if payload and payload.voice_id else None) or str(vs.get("voice_id") or "narrator_default")

        now = _utcnow()
        vsec.attempt_count = int(vsec.attempt_count) + 1
        vsec.status = "running" if target == "local" else "pending"
        vsec.error_message = None
        vsec.updated_at = now
        voice_job.status = "running" if target == "local" else "queued"
        voice_job.error_message = None
        voice_job.updated_at = now

        work_sections = [
            {
                "section_id": vsec.section_id,
                "section_order": int(vsec.section_order),
                "section_title": vsec.section_title,
                "narration_text": narration_text,
            }
        ]
        req = VoiceGenerationInput(
            project_id=project_id,
            script_id=script.script_id,
            model_id=model_id,
            language=str(vs.get("language") or "en"),
            voice_id=voice_id,
            gender=vs.get("gender"),
            speed=float(vs.get("speed") or 1.0),
            pitch=float(vs["pitch"]) if vs.get("pitch") is not None else None,
            volume=float(vs.get("volume") or 1.0),
            output_format=AudioOutputFormat(str(vs.get("output_format") or "wav")),
            sample_rate=int(vs.get("sample_rate") or 24000),
            pause_between_sections_ms=int(vs.get("pause_between_sections_ms") or 450),
            mode=AudioGenerationMode.SECTION_BY_SECTION,
            trim_silence=bool(vs.get("trim_silence", False)),
            normalize_volume=bool(vs.get("normalize_volume", True)),
        )

        if target == "worker":
            model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
            custom_defs = [m.to_dict() for m in model_svc._registry.list_models() if not m.is_builtin]
            task = AgentWorkerTaskModel(
                task_id=f"tsk_{uuid.uuid4().hex[:12]}",
                project_id=project_id,
                agent_id="voice_agent",
                task_type="voice_generate",
                runtime_session_id=session_id,
                status="queued",
                progress_percent=0.0,
                payload={
                    **req.to_settings_dict(),
                    "job_id": voice_job.voice_job_id,
                    "script_id": script.script_id,
                    "is_retry": True,
                    "sections": work_sections,
                    "model_definitions": custom_defs,
                },
                message=f"Retrying failed section '{vsec.section_title}' on GPU worker.",
                created_at=now,
                updated_at=now,
            )
            self._db.add(task)
            self._db.commit()
            return self.serialize_voice_job(voice_job, task_id=task.task_id)

        model_svc = ModelManagementService(self._db, self._settings, runtime_service=self._runtime)
        rt = self._runtime.get_runtime_status()
        hw = model_svc._hardware_profile_from_runtime(rt, session_id)
        agent = self._build_voice_agent()
        voice_stage = self._voice_stage(project_id)

        with tempfile.TemporaryDirectory(prefix="docustudio_retry_") as tmpdir:
            batch = agent.generate_sections(
                req,
                sections=work_sections,
                work_dir=Path(tmpdir),
                registry=model_svc._registry,
                cache_manager=model_svc._cache_mgr,
                lifecycle_manager=model_svc._lifecycle,
                hardware=hw,
                runtime_session_id=session_id,
            )
            sec_res = batch.section_results[0]
            if sec_res.success and sec_res.file_path and sec_res.validation:
                audio_model = self.store_validated_audio_bytes(
                    project_id=project_id,
                    filename=sec_res.file_path.name,
                    content=sec_res.file_path.read_bytes(),
                    role="section",
                    audio_format=sec_res.validation.audio_format,
                    sample_rate=sec_res.validation.sample_rate,
                    channels=sec_res.validation.channels,
                    duration_seconds=sec_res.validation.duration_seconds,
                    script_id=script.script_id,
                    voice_job_id=voice_job.voice_job_id,
                    section_id=sec_res.section_id,
                    section_order=sec_res.section_order,
                    model_id=model_id,
                    voice_id=voice_id,
                    language=req.language,
                    stage_id=voice_stage.stage_id if voice_stage else None,
                )
                vsec.status = "completed"
                vsec.audio_asset_id = audio_model.audio_asset_id
                vsec.error_message = None
            else:
                vsec.status = "failed"
                vsec.error_message = sec_res.error_message

        self._recompute_voice_job_totals(project, voice_job)
        self._db.commit()
        return self.serialize_voice_job(voice_job)

    def _recompute_voice_job_totals(
        self,
        project: ProjectModel,
        voice_job: VoiceGenerationJobModel,
    ) -> None:
        all_vsecs = list(
            self._db.scalars(
                select(VoiceGenerationSectionModel)
                .where(VoiceGenerationSectionModel.voice_job_id == voice_job.voice_job_id)
                .order_by(VoiceGenerationSectionModel.section_order.asc())
            ).all()
        )
        completed = sum(1 for s in all_vsecs if s.status == "completed")
        failed = sum(1 for s in all_vsecs if s.status == "failed")
        total = max(len(all_vsecs), 1)
        voice_job.completed_sections = completed
        voice_job.failed_sections = failed
        voice_job.progress = round((completed / total) * 100.0, 1)
        voice_job.updated_at = _utcnow()

        if failed == 0 and completed == len(all_vsecs):
            # If batch_combined mode and master doesn't exist yet (e.g., after section retry), combine now
            if (
                voice_job.mode == AudioGenerationMode.BATCH_COMBINED.value
                and not voice_job.master_audio_asset_id
                and all_vsecs
            ):
                asset_ids = [s.audio_asset_id for s in all_vsecs if s.audio_asset_id]
                if len(asset_ids) == len(all_vsecs):
                    combined = self._combine_audio_assets_internal(
                        project=project,
                        audio_asset_ids=asset_ids,
                        pause_between_sections_ms=int((voice_job.voice_settings or {}).get("pause_between_sections_ms") or 450),
                        sample_rate=int((voice_job.voice_settings or {}).get("sample_rate") or 24000),
                        output_format=str((voice_job.voice_settings or {}).get("output_format") or "wav"),
                        normalize_volume=bool((voice_job.voice_settings or {}).get("normalize_volume", True)),
                        trim_silence=False,
                        script_id=voice_job.script_id,
                        voice_job_id=voice_job.voice_job_id,
                        role="full_narration",
                    )
                    voice_job.master_audio_asset_id = combined.audio_asset_id

            voice_job.status = "completed"
            voice_job.completed_at = _utcnow()
            if voice_job.production_job_id:
                pjob = self._db.get(ProductionJobModel, voice_job.production_job_id)
                if pjob:
                    pjob.status = JobStatus.COMPLETED.value
                    pjob.progress = 100
                    pjob.completed_at = _utcnow()
            self._finalize_voice_stage_and_checkpoint(project, voice_job)
        elif failed > 0:
            voice_job.status = "completed_with_errors" if completed > 0 else "failed"
            voice_job.error_message = f"{failed} section(s) failed."

    def cancel_job(self, project_id: str, voice_job_id: str) -> VoiceGenerationJobResponse:
        self._require_project(project_id)
        voice_job = self._require_voice_job(project_id, voice_job_id)
        now = _utcnow()
        voice_job.cancel_requested = True
        if voice_job.status in {"queued", "running"}:
            voice_job.status = "cancelled"
            voice_job.completed_at = now
            voice_job.error_message = "Voice generation cancelled by user."
        voice_job.updated_at = now

        # Signal any matching pending/running worker tasks
        tasks = list(
            self._db.scalars(
                select(AgentWorkerTaskModel).where(
                    AgentWorkerTaskModel.project_id == project_id,
                    AgentWorkerTaskModel.status.in_(["queued", "running"]),
                )
            ).all()
        )
        for task in tasks:
            if (task.payload or {}).get("job_id") == voice_job_id:
                task.cancel_requested = True
                if task.status == "queued":
                    task.status = "cancelled"
                    task.completed_at = now
                task.updated_at = now

        if voice_job.production_job_id:
            pjob = self._db.get(ProductionJobModel, voice_job.production_job_id)
            if pjob and pjob.status in {JobStatus.QUEUED.value, JobStatus.RUNNING.value}:
                pjob.status = JobStatus.CANCELLED.value
                pjob.completed_at = now
                pjob.error_message = "Cancelled by user."

        self._db.commit()
        return self.serialize_voice_job(voice_job)

    def get_job_status(self, project_id: str, voice_job_id: str) -> VoiceGenerationJobResponse:
        self._require_project(project_id)
        voice_job = self._require_voice_job(project_id, voice_job_id)
        return self.serialize_voice_job(voice_job)

    def list_audio_assets(
        self,
        project_id: str,
        *,
        script_id: str | None = None,
    ) -> AudioAssetsListResponse:
        self._require_project(project_id)
        asset_stmt = (
            select(AudioAssetModel)
            .where(AudioAssetModel.project_id == project_id)
            .order_by(AudioAssetModel.created_at.desc())
        )
        if script_id:
            asset_stmt = asset_stmt.where(AudioAssetModel.script_id == script_id)
        assets = [self.serialize_audio_asset(a) for a in self._db.scalars(asset_stmt).all()]

        job_stmt = (
            select(VoiceGenerationJobModel)
            .where(VoiceGenerationJobModel.project_id == project_id)
            .order_by(VoiceGenerationJobModel.created_at.desc())
        )
        if script_id:
            job_stmt = job_stmt.where(VoiceGenerationJobModel.script_id == script_id)
        jobs = [self.serialize_voice_job(j) for j in self._db.scalars(job_stmt).all()]
        return AudioAssetsListResponse(project_id=project_id, assets=assets, jobs=jobs)

    def get_audio_asset_detail(self, project_id: str, audio_asset_id: str) -> AudioAssetResponse:
        audio = self._require_audio_asset(project_id, audio_asset_id)
        return self.serialize_audio_asset(audio)

    def _resolve_audio_disk_path(self, project_id: str, audio: AudioAssetModel) -> Path:
        proj_asset = self._db.get(ProjectAssetModel, audio.asset_id)
        if proj_asset is None:
            raise AppException(
                message="Underlying project asset record missing.",
                code="ASSET_NOT_FOUND",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        resolved = self._storage._resolve_within_project(project_id, proj_asset.storage_path)  # type: ignore[attr-defined]
        if not resolved.exists() or not resolved.is_file():
            raise AppException(
                message="Audio file missing from project storage.",
                code="ASSET_FILE_MISSING",
                status_code=http_status.HTTP_404_NOT_FOUND,
            )
        return resolved

    def _combine_audio_assets_internal(
        self,
        *,
        project: ProjectModel,
        audio_asset_ids: list[str],
        pause_between_sections_ms: int,
        sample_rate: int,
        output_format: str,
        normalize_volume: bool,
        trim_silence: bool,
        script_id: str | None = None,
        voice_job_id: str | None = None,
        role: str = "processed",
    ) -> AudioAssetModel:
        if output_format == "mp3" and not is_mp3_encoder_available():
            raise AppException(
                message="MP3 encoder (ffmpeg/libmp3lame) is not available on this host.",
                code="MP3_ENCODER_UNAVAILABLE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        source_models = [self._require_audio_asset(project.project_id, aid) for aid in audio_asset_ids]
        paths = [self._resolve_audio_disk_path(project.project_id, m) for m in source_models]
        voice_stage = self._voice_stage(project.project_id)

        with tempfile.TemporaryDirectory(prefix="docustudio_combine_") as tmpdir:
            out_path = Path(tmpdir) / f"combined_narration.{output_format}"
            try:
                validation = concatenate_audio_files(
                    paths,
                    out_path,
                    pause_ms=pause_between_sections_ms,
                    target_sample_rate=sample_rate,
                    output_format=output_format,
                    normalize_final=normalize_volume,
                    trim_section_silence=trim_silence,
                )
            except AudioProcessingError as exc:
                raise AppException(
                    message=exc.message,
                    code=exc.code,
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                ) from exc

            applied = ["concatenate"]
            if trim_silence:
                applied.append("trim_silence")
            if normalize_volume:
                applied.append("normalize_volume")

            return self.store_validated_audio_bytes(
                project_id=project.project_id,
                filename=out_path.name,
                content=out_path.read_bytes(),
                role=role,
                audio_format=validation.audio_format,
                sample_rate=validation.sample_rate,
                channels=validation.channels,
                duration_seconds=validation.duration_seconds,
                script_id=script_id or source_models[0].script_id,
                voice_job_id=voice_job_id or source_models[0].voice_job_id,
                model_id=source_models[0].model_id,
                voice_id=source_models[0].voice_id,
                language=source_models[0].language,
                processing_applied=applied,
                source_audio_asset_id=source_models[0].audio_asset_id,
                stage_id=voice_stage.stage_id if voice_stage else None,
            )

    def combine_audio(self, project_id: str, payload: AudioCombineRequest) -> AudioProcessingResponse:
        project = self._require_project(project_id)
        combined = self._combine_audio_assets_internal(
            project=project,
            audio_asset_ids=payload.audio_asset_ids,
            pause_between_sections_ms=payload.pause_between_sections_ms,
            sample_rate=payload.sample_rate,
            output_format=payload.output_format.value,
            normalize_volume=payload.normalize_volume,
            trim_silence=payload.trim_silence,
            script_id=payload.script_id,
            voice_job_id=payload.voice_job_id,
            role="processed",
        )
        self._db.commit()
        return AudioProcessingResponse(
            status="completed",
            message=f"Combined {len(payload.audio_asset_ids)} audio track(s) into a new asset.",
            audio_asset=self.serialize_audio_asset(combined),
        )

    def normalize_audio(self, project_id: str, payload: AudioNormalizeRequest) -> AudioProcessingResponse:
        self._require_project(project_id)
        src = self._require_audio_asset(project_id, payload.audio_asset_id)
        src_path = self._resolve_audio_disk_path(project_id, src)
        voice_stage = self._voice_stage(project_id)

        with tempfile.TemporaryDirectory(prefix="docustudio_norm_") as tmpdir:
            out_path = Path(tmpdir) / f"normalized_{src.audio_asset_id}.{src.audio_format}"
            try:
                validation = normalize_volume_audio(
                    src_path,
                    out_path,
                    volume_multiplier=payload.volume,
                )
            except AudioProcessingError as exc:
                raise AppException(
                    message=exc.message,
                    code=exc.code,
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                ) from exc

            new_asset = self.store_validated_audio_bytes(
                project_id=project_id,
                filename=out_path.name,
                content=out_path.read_bytes(),
                role="processed",
                audio_format=validation.audio_format,
                sample_rate=validation.sample_rate,
                channels=validation.channels,
                duration_seconds=validation.duration_seconds,
                script_id=src.script_id,
                voice_job_id=src.voice_job_id,
                section_id=src.section_id,
                section_order=src.section_order,
                model_id=src.model_id,
                voice_id=src.voice_id,
                language=src.language,
                processing_applied=[*(src.processing_applied or []), "normalize_volume"],
                source_audio_asset_id=src.audio_asset_id,
                stage_id=voice_stage.stage_id if voice_stage else None,
            )
        self._db.commit()
        return AudioProcessingResponse(
            status="completed",
            message="Normalized audio saved as a separate asset without modifying the original.",
            audio_asset=self.serialize_audio_asset(new_asset),
        )

    def trim_silence(self, project_id: str, payload: AudioTrimSilenceRequest) -> AudioProcessingResponse:
        self._require_project(project_id)
        src = self._require_audio_asset(project_id, payload.audio_asset_id)
        src_path = self._resolve_audio_disk_path(project_id, src)
        voice_stage = self._voice_stage(project_id)

        with tempfile.TemporaryDirectory(prefix="docustudio_trim_") as tmpdir:
            out_path = Path(tmpdir) / f"trimmed_{src.audio_asset_id}.{src.audio_format}"
            try:
                validation = trim_silence_audio(src_path, out_path)
            except AudioProcessingError as exc:
                raise AppException(
                    message=exc.message,
                    code=exc.code,
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                ) from exc

            new_asset = self.store_validated_audio_bytes(
                project_id=project_id,
                filename=out_path.name,
                content=out_path.read_bytes(),
                role="processed",
                audio_format=validation.audio_format,
                sample_rate=validation.sample_rate,
                channels=validation.channels,
                duration_seconds=validation.duration_seconds,
                script_id=src.script_id,
                voice_job_id=src.voice_job_id,
                section_id=src.section_id,
                section_order=src.section_order,
                model_id=src.model_id,
                voice_id=src.voice_id,
                language=src.language,
                processing_applied=[*(src.processing_applied or []), "trim_silence"],
                source_audio_asset_id=src.audio_asset_id,
                stage_id=voice_stage.stage_id if voice_stage else None,
            )
        self._db.commit()
        return AudioProcessingResponse(
            status="completed",
            message="Silence-trimmed audio saved as a separate asset.",
            audio_asset=self.serialize_audio_asset(new_asset),
        )

    def export_audio_asset(self, project_id: str, payload: AudioExportRequest) -> AudioProcessingResponse:
        self._require_project(project_id)
        src = self._require_audio_asset(project_id, payload.audio_asset_id)
        if payload.output_format == AudioOutputFormat.MP3 and not is_mp3_encoder_available():
            raise AppException(
                message="MP3 encoder (ffmpeg/libmp3lame) is not available on this host.",
                code="MP3_ENCODER_UNAVAILABLE",
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )
        src_path = self._resolve_audio_disk_path(project_id, src)
        voice_stage = self._voice_stage(project_id)

        with tempfile.TemporaryDirectory(prefix="docustudio_exp_") as tmpdir:
            out_path = Path(tmpdir) / f"export_{src.audio_asset_id}.{payload.output_format.value}"
            try:
                validation = export_audio(
                    src_path,
                    out_path,
                    output_format=payload.output_format.value,
                    sample_rate=payload.sample_rate,
                )
            except AudioProcessingError as exc:
                raise AppException(
                    message=exc.message,
                    code=exc.code,
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                ) from exc

            new_asset = self.store_validated_audio_bytes(
                project_id=project_id,
                filename=out_path.name,
                content=out_path.read_bytes(),
                role="processed",
                audio_format=validation.audio_format,
                sample_rate=validation.sample_rate,
                channels=validation.channels,
                duration_seconds=validation.duration_seconds,
                script_id=src.script_id,
                voice_job_id=src.voice_job_id,
                section_id=src.section_id,
                section_order=src.section_order,
                model_id=src.model_id,
                voice_id=src.voice_id,
                language=src.language,
                processing_applied=[*(src.processing_applied or []), f"export_{payload.output_format.value}"],
                source_audio_asset_id=src.audio_asset_id,
                stage_id=voice_stage.stage_id if voice_stage else None,
            )
        self._db.commit()
        return AudioProcessingResponse(
            status="completed",
            message=f"Exported audio to {payload.output_format.value.upper()} as a separate asset.",
            audio_asset=self.serialize_audio_asset(new_asset),
        )
