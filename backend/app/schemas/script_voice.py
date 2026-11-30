"""Pydantic v2 API contracts for Phase 7 Script & Voice Generation Agents."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from agents.voice_agent.schemas import AudioGenerationMode, AudioOutputFormat
from app.schemas.agent import AgentStatus

# ---------------------------------------------------------------------------
# Script Generation Schemas
# ---------------------------------------------------------------------------


class ScriptSectionResponse(BaseModel):
    section_id: str
    script_id: str
    project_id: str
    section_order: int = Field(..., ge=1)
    section_type: str = "body"
    section_title: str
    narration_text: str
    word_count: int = Field(..., ge=0)
    estimated_duration_seconds: float = Field(..., ge=0.0)
    created_at: datetime
    updated_at: datetime


class ScriptVersionResponse(BaseModel):
    version_id: str
    script_id: str
    project_id: str
    version_number: int = Field(..., ge=1)
    title: str
    introduction: str
    conclusion: str
    full_narration_text: str
    sections_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    total_word_count: int = Field(..., ge=0)
    estimated_duration_seconds: float = Field(..., ge=0.0)
    model_info: dict[str, Any] = Field(default_factory=dict)
    generation_settings: dict[str, Any] = Field(default_factory=dict)
    change_note: str
    is_approved_snapshot: bool = False
    created_at: datetime


class ScriptResponse(BaseModel):
    script_id: str
    project_id: str
    title: str
    topic: str
    language: str
    target_audience: str
    category: str
    writing_style: str
    tone: str
    script_format: str
    target_duration_minutes: int
    estimated_duration_seconds: float
    total_word_count: int
    introduction: str
    sections: list[ScriptSectionResponse] = Field(default_factory=list)
    conclusion: str
    full_narration_text: str
    model_info: dict[str, Any] = Field(default_factory=dict)
    generation_settings: dict[str, Any] = Field(default_factory=dict)
    status: str
    current_version: int
    approved_version: int | None = None
    is_approved: bool = False
    approved_at: datetime | None = None
    asset_id: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class ScriptGenerateRequest(BaseModel):
    topic: str = Field(..., min_length=5, max_length=4000)
    title: str | None = Field(default=None, max_length=255)
    language: str = Field(default="en", min_length=2, max_length=32)
    target_audience: str = Field(default="Curious general audience", min_length=2, max_length=255)
    category: str = Field(default="Documentary", min_length=2, max_length=120)
    target_duration_minutes: int = Field(default=8, ge=1, le=120)
    writing_style: str = Field(default="Analytical Documentary", min_length=2, max_length=120)
    tone: str = Field(default="Professional", min_length=2, max_length=120)
    script_format: str = Field(default="Documentary", min_length=2, max_length=120)
    additional_instructions: str = Field(default="", max_length=2000)
    include_cta: bool = True
    model_id: str | None = Field(default=None, max_length=128)
    allow_fallback: bool = True
    unload_after: bool = False


class ScriptSectionEditItem(BaseModel):
    section_id: str | None = Field(default=None, max_length=64)
    section_title: str = Field(..., min_length=1, max_length=255)
    narration_text: str = Field(..., min_length=1)
    section_order: int = Field(..., ge=1)
    section_type: str = Field(default="body", max_length=32)


class ScriptUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=255)
    introduction: str | None = None
    conclusion: str | None = None
    sections: list[ScriptSectionEditItem] | None = None
    change_note: str = Field(default="Manual edit", min_length=1, max_length=255)


class ScriptRegenerateSectionRequest(BaseModel):
    instructions: str = Field(default="", max_length=2000)
    model_id: str | None = Field(default=None, max_length=128)
    allow_fallback: bool = True


class ScriptApproveRequest(BaseModel):
    change_note: str = Field(default="Approved for voice generation", max_length=255)


class ScriptRestoreVersionRequest(BaseModel):
    change_note: str | None = Field(default=None, max_length=255)


class ScriptListResponse(BaseModel):
    project_id: str
    scripts: list[ScriptResponse] = Field(default_factory=list)
    formats: list[str] = Field(default_factory=list)
    tones: list[str] = Field(default_factory=list)
    writing_styles: list[str] = Field(default_factory=list)


class ScriptVersionHistoryResponse(BaseModel):
    script_id: str
    project_id: str
    current_version: int
    approved_version: int | None = None
    versions: list[ScriptVersionResponse] = Field(default_factory=list)


class ScriptTaskDispatchResponse(BaseModel):
    script_id: str | None = None
    task_id: str | None = None
    status: str
    execution_target: str
    message: str
    script: ScriptResponse | None = None


# ---------------------------------------------------------------------------
# Voice & Audio Processing Schemas
# ---------------------------------------------------------------------------


class VoiceDescriptorResponse(BaseModel):
    voice_id: str
    name: str
    gender: str | None = None
    language: str = "en"
    style: str = "documentary"
    preview_supported: bool = True
    description: str = ""


class TTSModelCapabilitiesResponse(BaseModel):
    model_id: str
    display_name: str
    huggingface_repo: str
    supported_languages: list[str] = Field(default_factory=list)
    supports_gender_selection: bool = False
    supports_speed: bool = False
    supports_pitch: bool = False
    supports_volume: bool = True
    supports_preview: bool = True
    supported_formats: list[str] = Field(default_factory=list)
    supported_sample_rates: list[int] = Field(default_factory=list)
    voices: list[VoiceDescriptorResponse] = Field(default_factory=list)
    requires_gpu: bool = False
    cached: bool = False
    loaded: bool = False
    compatible: bool = False
    compatibility_status: str = "unknown_compatibility"
    compatibility_reason: str = ""


class TTSModelsDiscoveryResponse(BaseModel):
    models: list[TTSModelCapabilitiesResponse] = Field(default_factory=list)
    runtime_connected: bool = False
    provider: str = "none"
    ffmpeg_available: bool = False
    mp3_export_available: bool = False


class VoiceListResponse(BaseModel):
    model_id: str
    voices: list[VoiceDescriptorResponse] = Field(default_factory=list)
    supports_gender_selection: bool = False
    supports_preview: bool = True


class VoicePreviewRequest(BaseModel):
    model_id: str = Field(..., min_length=1, max_length=128)
    voice_id: str = Field(default="narrator_default", min_length=1, max_length=128)
    language: str = Field(default="en", min_length=2, max_length=32)
    sample_text: str = Field(
        default="Welcome to DocuStudio AI. Here is a brief studio voice preview.",
        min_length=4,
        max_length=400,
    )
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    pitch: float | None = Field(default=None, ge=-12.0, le=12.0)
    volume: float = Field(default=1.0, ge=0.1, le=2.0)
    sample_rate: int = Field(default=24000)
    output_format: AudioOutputFormat = AudioOutputFormat.WAV


class AudioAssetResponse(BaseModel):
    audio_asset_id: str
    asset_id: str
    project_id: str
    script_id: str | None = None
    voice_job_id: str | None = None
    section_id: str | None = None
    section_order: int | None = None
    role: str
    model_id: str | None = None
    voice_id: str | None = None
    language: str | None = None
    audio_format: str
    sample_rate: int
    channels: int
    duration_seconds: float
    file_size_bytes: int
    checksum: str
    validated: bool
    processing_applied: list[str] = Field(default_factory=list)
    source_audio_asset_id: str | None = None
    download_url: str
    created_at: datetime


class VoicePreviewResponse(BaseModel):
    status: str
    task_id: str | None = None
    message: str
    audio_asset: AudioAssetResponse | None = None


class VoiceGenerateRequest(BaseModel):
    script_id: str = Field(..., min_length=1, max_length=64)
    model_id: str = Field(..., min_length=1, max_length=128)
    language: str = Field(default="en", min_length=2, max_length=32)
    voice_id: str = Field(default="narrator_default", min_length=1, max_length=128)
    gender: str | None = Field(default=None, max_length=32)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    pitch: float | None = Field(default=None, ge=-12.0, le=12.0)
    volume: float = Field(default=1.0, ge=0.1, le=2.0)
    output_format: AudioOutputFormat = AudioOutputFormat.WAV
    sample_rate: int = Field(default=24000)
    pause_between_sections_ms: int = Field(default=450, ge=0, le=5000)
    mode: AudioGenerationMode = AudioGenerationMode.BATCH_COMBINED
    trim_silence: bool = False
    normalize_volume: bool = True
    unload_after: bool = False
    section_ids: list[str] | None = None


class VoiceGenerationSectionResponse(BaseModel):
    voice_section_id: str
    section_id: str
    section_order: int
    section_title: str
    status: str
    audio_asset_id: str | None = None
    audio_asset: AudioAssetResponse | None = None
    attempt_count: int = 0
    error_message: str | None = None
    updated_at: datetime


class VoiceGenerationJobResponse(BaseModel):
    voice_job_id: str
    project_id: str
    script_id: str
    production_job_id: str | None = None
    runtime_session_id: str | None = None
    model_id: str
    mode: str
    voice_settings: dict[str, Any] = Field(default_factory=dict)
    status: str
    progress: float
    total_sections: int
    completed_sections: int
    failed_sections: int
    master_audio_asset_id: str | None = None
    master_audio_asset: AudioAssetResponse | None = None
    cancel_requested: bool = False
    error_message: str | None = None
    sections: list[VoiceGenerationSectionResponse] = Field(default_factory=list)
    task_id: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class VoiceRetrySectionRequest(BaseModel):
    model_id: str | None = Field(default=None, max_length=128)
    voice_id: str | None = Field(default=None, max_length=128)


class AudioAssetsListResponse(BaseModel):
    project_id: str
    assets: list[AudioAssetResponse] = Field(default_factory=list)
    jobs: list[VoiceGenerationJobResponse] = Field(default_factory=list)


class AudioCombineRequest(BaseModel):
    audio_asset_ids: list[str] = Field(..., min_length=1, max_length=200)
    pause_between_sections_ms: int = Field(default=450, ge=0, le=5000)
    sample_rate: int = Field(default=24000)
    output_format: AudioOutputFormat = AudioOutputFormat.WAV
    normalize_volume: bool = True
    trim_silence: bool = False
    script_id: str | None = Field(default=None, max_length=64)
    voice_job_id: str | None = Field(default=None, max_length=64)


class AudioNormalizeRequest(BaseModel):
    audio_asset_id: str = Field(..., min_length=1, max_length=64)
    volume: float = Field(default=1.0, ge=0.1, le=2.0)


class AudioTrimSilenceRequest(BaseModel):
    audio_asset_id: str = Field(..., min_length=1, max_length=64)


class AudioExportRequest(BaseModel):
    audio_asset_id: str = Field(..., min_length=1, max_length=64)
    output_format: AudioOutputFormat = AudioOutputFormat.WAV
    sample_rate: int | None = None


class AudioProcessingResponse(BaseModel):
    status: str
    task_id: str | None = None
    message: str
    audio_asset: AudioAssetResponse | None = None


# ---------------------------------------------------------------------------
# Agents & Worker Task Dispatch Schemas
# ---------------------------------------------------------------------------


class AgentsListResponse(BaseModel):
    agents: list[AgentStatus] = Field(default_factory=list)
    runtime_connected: bool = False
    provider: str = "none"


class AgentTaskStatusResponse(BaseModel):
    task_id: str
    project_id: str
    agent_id: str
    task_type: str
    runtime_session_id: str | None = None
    status: str
    progress_percent: float
    cancel_requested: bool = False
    message: str = ""
    error_code: str | None = None
    error_message: str | None = None
    result_payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class WorkerAgentTaskItem(BaseModel):
    task_id: str
    project_id: str
    agent_id: str
    task_type: str
    runtime_session_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    model_definitions: list[dict[str, Any]] = Field(default_factory=list)
    fallback_configs: list[dict[str, Any]] = Field(default_factory=list)


class WorkerPendingAgentTasksResponse(BaseModel):
    session_id: str
    tasks: list[WorkerAgentTaskItem] = Field(default_factory=list)
    cancel_task_ids: list[str] = Field(default_factory=list)


class WorkerAgentTaskReportRequest(BaseModel):
    session_id: str = Field(..., min_length=4, max_length=128)
    status: Literal[
        "queued",
        "running",
        "completed",
        "completed_with_errors",
        "failed",
        "cancelled",
    ]
    progress_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    message: str = Field(default="", max_length=1000)
    error_code: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=2000)
    result: dict[str, Any] = Field(default_factory=dict)
