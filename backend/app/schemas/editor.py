"""Pydantic request/response contracts for Phase 9 Video Editor Agent & Video Assembly Engine."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ClipEffectsSchema(BaseModel):
    brightness: float = Field(default=0.0, ge=-1.0, le=1.0)
    contrast: float = Field(default=1.0, ge=0.0, le=3.0)
    saturation: float = Field(default=1.0, ge=0.0, le=3.0)
    blur: float = Field(default=0.0, ge=0.0, le=10.0)
    sharpen: float = Field(default=0.0, ge=0.0, le=3.0)
    vignette: bool = False
    fade_in_ms: int = Field(default=0, ge=0, le=15000)
    fade_out_ms: int = Field(default=0, ge=0, le=15000)
    crop: dict[str, int] | None = None
    fit_mode: str = "fit_pad"


class TimelineClipResponse(BaseModel):
    clip_id: str
    track_id: str
    asset_id: str | None = None
    source_path: str
    source_type: str
    label: str
    scene_id: str | None = None
    section_id: str | None = None
    start_ms: int
    end_ms: int
    duration_ms: int
    in_point_ms: int
    out_point_ms: int
    source_duration_ms: int
    speed: float = 1.0
    volume: float = 1.0
    muted: bool = False
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    loop_enabled: bool = False
    fit_mode: str = "fit_pad"
    effects: ClipEffectsSchema = Field(default_factory=ClipEffectsSchema)
    position_index: int = 0
    download_url: str | None = None


class EditorTrackResponse(BaseModel):
    track_id: str
    track_type: str
    name: str
    order_index: int
    muted: bool = False
    visible: bool = True
    locked: bool = False
    volume: float = 1.0
    clips: list[TimelineClipResponse] = Field(default_factory=list)


class TimelineTransitionResponse(BaseModel):
    transition_id: str
    from_clip_id: str
    to_clip_id: str
    transition_type: str
    duration_ms: int
    parameters: dict[str, Any] = Field(default_factory=dict)


class TextOverlayResponse(BaseModel):
    overlay_id: str
    track_id: str
    text: str
    start_ms: int
    end_ms: int
    position_preset: str
    x_expr: str
    y_expr: str
    font_family: str
    font_size: int
    font_color: str
    bg_color: str
    box_enabled: bool
    opacity: float
    fade_in_ms: int
    fade_out_ms: int


class SubtitleCueResponse(BaseModel):
    cue_id: str
    index: int
    start_ms: int
    end_ms: int
    text: str
    style: dict[str, Any] = Field(default_factory=dict)
    timing_source: str = "uploaded"


class AudioMixSettingsSchema(BaseModel):
    master_volume: float = Field(default=1.0, ge=0.0, le=3.0)
    narration_volume: float = Field(default=1.0, ge=0.0, le=3.0)
    music_volume: float = Field(default=0.28, ge=0.0, le=3.0)
    sfx_volume: float = Field(default=0.85, ge=0.0, le=3.0)
    ducking_enabled: bool = True
    ducking_amount_db: float = Field(default=-10.0, ge=-30.0, le=-1.0)
    ducking_threshold: float = Field(default=0.02, ge=0.001, le=0.5)
    ducking_attack_ms: int = Field(default=80, ge=5, le=500)
    ducking_release_ms: int = Field(default=450, ge=20, le=2000)
    loudness_normalize: bool = True
    target_lufs: float = Field(default=-14.0, ge=-24.0, le=-10.0)
    peak_limit_db: float = Field(default=-1.5, ge=-6.0, le=-0.1)


class NarrationSyncItemResponse(BaseModel):
    scene_id: str | None = None
    scene_number: int | None = None
    section_id: str | None = None
    audio_asset_id: str | None = None
    clip_id: str | None = None
    scene_duration_ms: int = 0
    audio_duration_ms: int = 0
    difference_ms: int = 0
    status: str = "aligned"
    recommendation: str = ""


class EditorVersionResponse(BaseModel):
    version_id: str
    timeline_id: str
    version_number: int
    change_note: str
    created_at: datetime


class EditorTimelineResponse(BaseModel):
    timeline_id: str
    project_id: str
    name: str
    width: int
    height: int
    fps: float
    aspect_ratio: str
    sample_rate: int
    subtitle_mode: str
    duration_ms: int
    current_version: int
    tracks: list[EditorTrackResponse] = Field(default_factory=list)
    transitions: list[TimelineTransitionResponse] = Field(default_factory=list)
    text_overlays: list[TextOverlayResponse] = Field(default_factory=list)
    subtitles: list[SubtitleCueResponse] = Field(default_factory=list)
    audio_mix: AudioMixSettingsSchema = Field(default_factory=AudioMixSettingsSchema)
    narration_sync_report: list[NarrationSyncItemResponse] = Field(default_factory=list)
    versions: list[EditorVersionResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TimelineBuildRequest(BaseModel):
    replace_existing: bool = False
    width: int | None = Field(default=None, ge=128, le=3840)
    height: int | None = Field(default=None, ge=128, le=3840)
    fps: float | None = Field(default=None, ge=12.0, le=60.0)
    aspect_ratio: str | None = None
    fit_mode: str = "fit_pad"
    generate_estimated_subtitles: bool = False


class TimelineUpdateRequest(BaseModel):
    name: str | None = None
    width: int | None = Field(default=None, ge=128, le=3840)
    height: int | None = Field(default=None, ge=128, le=3840)
    fps: float | None = Field(default=None, ge=12.0, le=60.0)
    aspect_ratio: str | None = None
    subtitle_mode: str | None = None
    change_note: str = "Timeline settings updated"


class TrackUpdateRequest(BaseModel):
    name: str | None = None
    muted: bool | None = None
    visible: bool | None = None
    locked: bool | None = None
    volume: float | None = Field(default=None, ge=0.0, le=3.0)


class ClipAddRequest(BaseModel):
    track_id: str | None = None
    track_type: str = "video"
    asset_id: str
    label: str | None = None
    start_ms: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, ge=100)
    in_point_ms: int = Field(default=0, ge=0)
    out_point_ms: int | None = Field(default=None, ge=0)
    loop_enabled: bool = False
    fit_mode: str = "fit_pad"


class ClipUpdateRequest(BaseModel):
    label: str | None = None
    start_ms: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, ge=100)
    in_point_ms: int | None = Field(default=None, ge=0)
    out_point_ms: int | None = Field(default=None, ge=0)
    position_index: int | None = Field(default=None, ge=0)
    speed: float | None = Field(default=None, ge=0.25, le=4.0)
    volume: float | None = Field(default=None, ge=0.0, le=3.0)
    muted: bool | None = None
    fade_in_ms: int | None = Field(default=None, ge=0, le=15000)
    fade_out_ms: int | None = Field(default=None, ge=0, le=15000)
    loop_enabled: bool | None = None
    fit_mode: str | None = None
    effects: ClipEffectsSchema | None = None
    replace_asset_id: str | None = None


class ClipSplitRequest(BaseModel):
    split_offset_ms: int = Field(..., ge=100)


class TransitionSetRequest(BaseModel):
    from_clip_id: str
    to_clip_id: str
    transition_type: str = "crossfade"
    duration_ms: int = Field(default=600, ge=0, le=3000)


class TextOverlayCreateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)
    start_ms: int = Field(default=0, ge=0)
    end_ms: int = Field(default=4000, ge=100)
    position_preset: str = "bottom_center"
    font_family: str = "Sans"
    font_size: int = Field(default=42, ge=12, le=200)
    font_color: str = "#FFFFFF"
    bg_color: str = "#000000"
    box_enabled: bool = True
    opacity: float = Field(default=1.0, ge=0.05, le=1.0)
    fade_in_ms: int = Field(default=200, ge=0, le=5000)
    fade_out_ms: int = Field(default=200, ge=0, le=5000)


class TextOverlayUpdateRequest(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=500)
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, ge=100)
    position_preset: str | None = None
    font_family: str | None = None
    font_size: int | None = Field(default=None, ge=12, le=200)
    font_color: str | None = None
    bg_color: str | None = None
    box_enabled: bool | None = None
    opacity: float | None = Field(default=None, ge=0.05, le=1.0)


class SubtitleCueItemRequest(BaseModel):
    cue_id: str | None = None
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=100)
    text: str = Field(..., min_length=1, max_length=1000)
    timing_source: str = "manual"


class SubtitlesUpdateRequest(BaseModel):
    subtitle_mode: str | None = None
    cues: list[SubtitleCueItemRequest] = Field(default_factory=list)


class SubtitleUploadTextRequest(BaseModel):
    raw_text: str = Field(..., min_length=1)
    subtitle_mode: str = "soft_subtitles"


class SubtitleGenerateRequest(BaseModel):
    subtitle_mode: str = "soft_subtitles"
    max_chars_per_cue: int = Field(default=72, ge=24, le=140)


class TimelineSaveVersionRequest(BaseModel):
    change_note: str = Field(default="Manual timeline checkpoint", max_length=255)


class RenderStartRequest(BaseModel):
    profile_id: str = "youtube_landscape_1080p"
    quality_preset: str = "standard"
    subtitle_mode: str | None = None
    custom_width: int | None = Field(default=None, ge=128, le=3840)
    custom_height: int | None = Field(default=None, ge=128, le=3840)
    custom_fps: float | None = Field(default=None, ge=12.0, le=60.0)
    custom_aspect_ratio: str | None = None
    execution_target: str = "local"  # "local" | "worker"


class RenderAssetResponse(BaseModel):
    render_asset_id: str
    asset_id: str
    project_id: str
    render_job_id: str | None = None
    timeline_id: str | None = None
    profile_id: str
    quality_preset: str
    subtitle_mode: str
    aspect_ratio: str
    width: int
    height: int
    fps: float
    duration_ms: int
    container_format: str
    video_codec: str | None = None
    audio_codec: str | None = None
    has_audio: bool
    upscaled: bool
    font_fallback_used: bool
    is_latest: bool
    file_size_bytes: int
    checksum: str
    validated: bool
    validation_diagnostics: dict[str, Any] = Field(default_factory=dict)
    phase10_handoff: dict[str, Any] = Field(default_factory=dict)
    download_url: str
    created_at: datetime


class RenderAttemptResponse(BaseModel):
    attempt_id: str
    render_job_id: str
    attempt_number: int
    status: str
    error_code: str | None = None
    error_message: str | None = None
    output_render_asset_id: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class RenderJobResponse(BaseModel):
    render_job_id: str
    project_id: str
    timeline_id: str
    production_job_id: str | None = None
    runtime_session_id: str | None = None
    worker_task_id: str | None = None
    execution_target: str
    profile_id: str
    quality_preset: str
    subtitle_mode: str
    export_settings: dict[str, Any] = Field(default_factory=dict)
    status: str
    progress_percent: float
    current_step: str
    cancel_requested: bool
    output_render_asset_id: str | None = None
    output_asset: RenderAssetResponse | None = None
    warnings: list[str] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    attempts: list[RenderAttemptResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class EditorCatalogResponse(BaseModel):
    ffmpeg_available: bool
    ffprobe_available: bool
    ffmpeg_version: str | None = None
    default_font_path: str | None = None
    transitions: list[dict[str, Any]] = Field(default_factory=list)
    export_profiles: list[dict[str, Any]] = Field(default_factory=list)
    quality_presets: list[str] = Field(default_factory=list)
    subtitle_modes: list[str] = Field(default_factory=list)
    fit_modes: list[str] = Field(default_factory=list)


class EditorMediaLibraryItem(BaseModel):
    asset_id: str
    filename: str
    asset_type: str
    role: str
    duration_ms: int
    width: int = 0
    height: int = 0
    file_size_bytes: int
    scene_id: str | None = None
    section_id: str | None = None
    download_url: str


class EditorWorkspaceResponse(BaseModel):
    project_id: str
    project_name: str
    timeline: EditorTimelineResponse | None = None
    catalog: EditorCatalogResponse
    media_library: list[EditorMediaLibraryItem] = Field(default_factory=list)
    render_jobs: list[RenderJobResponse] = Field(default_factory=list)
    render_assets: list[RenderAssetResponse] = Field(default_factory=list)
    audio_preview_asset: dict[str, Any] | None = None
    phase10_handoff: dict[str, Any] | None = None


class AudioPreviewResponse(BaseModel):
    asset_id: str
    audio_asset_id: str
    filename: str
    duration_ms: int
    file_size_bytes: int
    checksum: str
    download_url: str
