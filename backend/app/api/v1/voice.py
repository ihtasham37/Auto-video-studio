"""Phase 7 Voice Generation, Voice Preview, Audio Validation, and Audio Post-Processing API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from agents.voice_agent.schemas import AudioGenerationMode
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.schemas.common import ApiResponse
from app.schemas.script_voice import (
    AudioAssetResponse,
    AudioAssetsListResponse,
    AudioCombineRequest,
    AudioExportRequest,
    AudioNormalizeRequest,
    AudioProcessingResponse,
    AudioTrimSilenceRequest,
    TTSModelsDiscoveryResponse,
    VoiceGenerateRequest,
    VoiceGenerationJobResponse,
    VoiceListResponse,
    VoicePreviewRequest,
    VoicePreviewResponse,
    VoiceRetrySectionRequest,
)
from app.services.voice_service import VoiceService

router = APIRouter(tags=["Voice & Audio"])


def _svc(db: Session, settings: Settings) -> VoiceService:
    return VoiceService(db, settings)


@router.get(
    "/voice/models",
    response_model=ApiResponse[TTSModelsDiscoveryResponse],
    summary="Discover registered/installed TTS models, GPU compatibility, and exact model capabilities",
)
def list_tts_models(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[TTSModelsDiscoveryResponse]:
    data = _svc(db, settings).discover_tts_models()
    return ApiResponse(message="TTS models and capabilities retrieved.", data=data)


@router.get(
    "/voice/models/{model_id}/voices",
    response_model=ApiResponse[VoiceListResponse],
    summary="List available voices for a TTS model filtered by language or gender when supported",
)
def list_model_voices(
    model_id: str,
    language: str | None = Query(default=None),
    gender: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VoiceListResponse]:
    data = _svc(db, settings).get_voices(model_id, language=language, gender=gender)
    return ApiResponse(message="Model voices retrieved.", data=data)


@router.post(
    "/projects/{project_id}/voice/preview",
    response_model=ApiResponse[VoicePreviewResponse],
    summary="Generate a short voice preview clip without generating a full script",
)
def generate_voice_preview(
    project_id: str,
    payload: VoicePreviewRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VoicePreviewResponse]:
    data = _svc(db, settings).generate_preview(project_id, payload)
    return ApiResponse(message=data.message, data=data)


@router.post(
    "/projects/{project_id}/voice/generate",
    response_model=ApiResponse[VoiceGenerationJobResponse],
    summary="Generate full, section-by-section, or batch-combined narration audio for an approved script",
)
def generate_voice_narration(
    project_id: str,
    payload: VoiceGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VoiceGenerationJobResponse]:
    data = _svc(db, settings).generate_voice(project_id, payload)
    return ApiResponse(message="Voice generation job processed.", data=data)


@router.post(
    "/projects/{project_id}/voice/sections/generate",
    response_model=ApiResponse[VoiceGenerationJobResponse],
    summary="Generate section-by-section narration audio for an approved script or selected sections",
)
def generate_voice_sections(
    project_id: str,
    payload: VoiceGenerateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VoiceGenerationJobResponse]:
    scoped = payload.model_copy(update={"mode": AudioGenerationMode.SECTION_BY_SECTION})
    data = _svc(db, settings).generate_voice(project_id, scoped)
    return ApiResponse(message="Section-by-section voice generation processed.", data=data)


@router.get(
    "/projects/{project_id}/voice/jobs/{voice_job_id}",
    response_model=ApiResponse[VoiceGenerationJobResponse],
    summary="Get real-time progress and per-section results for a voice generation job",
)
def get_voice_job_progress(
    project_id: str,
    voice_job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VoiceGenerationJobResponse]:
    data = _svc(db, settings).get_job_status(project_id, voice_job_id)
    return ApiResponse(message="Voice job status retrieved.", data=data)


@router.post(
    "/projects/{project_id}/voice/jobs/{voice_job_id}/sections/{section_id}/retry",
    response_model=ApiResponse[VoiceGenerationJobResponse],
    summary="Retry a failed section without regenerating already completed sections",
)
def retry_failed_voice_section(
    project_id: str,
    voice_job_id: str,
    section_id: str,
    payload: VoiceRetrySectionRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VoiceGenerationJobResponse]:
    data = _svc(db, settings).retry_failed_section(project_id, voice_job_id, section_id, payload)
    return ApiResponse(message="Failed section retry initiated.", data=data)


@router.post(
    "/projects/{project_id}/voice/jobs/{voice_job_id}/cancel",
    response_model=ApiResponse[VoiceGenerationJobResponse],
    summary="Cancel an active or queued voice generation job",
)
def cancel_voice_job(
    project_id: str,
    voice_job_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[VoiceGenerationJobResponse]:
    data = _svc(db, settings).cancel_job(project_id, voice_job_id)
    return ApiResponse(message="Voice generation cancellation requested.", data=data)


@router.get(
    "/projects/{project_id}/voice/audio",
    response_model=ApiResponse[AudioAssetsListResponse],
    summary="List validated audio assets and voice jobs for a project",
)
def list_project_audio_assets(
    project_id: str,
    script_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioAssetsListResponse]:
    data = _svc(db, settings).list_audio_assets(project_id, script_id=script_id)
    return ApiResponse(message="Project audio assets retrieved.", data=data)


@router.get(
    "/projects/{project_id}/voice/audio/{audio_asset_id}",
    response_model=ApiResponse[AudioAssetResponse],
    summary="Get detailed audio validation and format metadata for an audio asset",
)
def get_audio_asset_metadata(
    project_id: str,
    audio_asset_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioAssetResponse]:
    data = _svc(db, settings).get_audio_asset_detail(project_id, audio_asset_id)
    return ApiResponse(message="Audio asset metadata retrieved.", data=data)


@router.post(
    "/projects/{project_id}/audio/combine",
    response_model=ApiResponse[AudioProcessingResponse],
    summary="Concatenate ordered section audio assets with configurable pauses into a new asset",
)
def combine_project_audio(
    project_id: str,
    payload: AudioCombineRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioProcessingResponse]:
    data = _svc(db, settings).combine_audio(project_id, payload)
    return ApiResponse(message=data.message, data=data)


@router.post(
    "/projects/{project_id}/audio/normalize",
    response_model=ApiResponse[AudioProcessingResponse],
    summary="Normalize volume of an audio asset into a separate processed asset",
)
def normalize_project_audio(
    project_id: str,
    payload: AudioNormalizeRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioProcessingResponse]:
    data = _svc(db, settings).normalize_audio(project_id, payload)
    return ApiResponse(message=data.message, data=data)


@router.post(
    "/projects/{project_id}/audio/trim-silence",
    response_model=ApiResponse[AudioProcessingResponse],
    summary="Trim leading/trailing silence from an audio asset into a separate processed asset",
)
def trim_project_audio_silence(
    project_id: str,
    payload: AudioTrimSilenceRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioProcessingResponse]:
    data = _svc(db, settings).trim_silence(project_id, payload)
    return ApiResponse(message=data.message, data=data)


@router.post(
    "/projects/{project_id}/audio/export",
    response_model=ApiResponse[AudioProcessingResponse],
    summary="Export an audio asset to WAV or MP3 (when encoder available) as a separate asset",
)
def export_project_audio(
    project_id: str,
    payload: AudioExportRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[AudioProcessingResponse]:
    data = _svc(db, settings).export_audio_asset(project_id, payload)
    return ApiResponse(message=data.message, data=data)
