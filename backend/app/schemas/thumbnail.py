"""Pydantic request/response schemas for the Phase 10 Thumbnail Designer Studio."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ThumbnailTextLayerSchema(BaseModel):
    layer_id: str | None = None
    role: str = Field(default="headline", pattern="^(headline|subtitle|badge)$")
    text: str = Field(default="", max_length=240)
    font_family: str = Field(default="Sans", max_length=120)
    font_size: int = Field(default=84, ge=12, le=260)
    font_color: str = Field(default="#FFFFFF", max_length=24)
    bg_color: str = Field(default="#000000", max_length=24)
    box_enabled: bool = False
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    x_norm: float = Field(default=0.06, ge=0.0, le=0.95)
    y_norm: float = Field(default=0.62, ge=0.0, le=0.95)
    align: str = Field(default="left", pattern="^(left|center|right)$")
    stroke_width: int = Field(default=4, ge=0, le=20)
    stroke_color: str = Field(default="#000000", max_length=24)
    shadow_enabled: bool = True


class ThumbnailLogoLayerSchema(BaseModel):
    asset_id: str | None = None
    image_path: str | None = None
    x_norm: float = Field(default=0.84, ge=0.0, le=0.95)
    y_norm: float = Field(default=0.06, ge=0.0, le=0.95)
    scale: float = Field(default=0.14, ge=0.04, le=0.6)
    opacity: float = Field(default=0.92, ge=0.0, le=1.0)


class ThumbnailCropSchema(BaseModel):
    enabled: bool = False
    x: int = Field(default=0, ge=0)
    y: int = Field(default=0, ge=0)
    width: int = Field(default=1280, ge=16, le=7680)
    height: int = Field(default=720, ge=16, le=4320)
    zoom: float = Field(default=1.0, ge=1.0, le=3.0)


class ThumbnailOverlaySchema(BaseModel):
    gradient_enabled: bool = True
    gradient_color: str = Field(default="#05070E", max_length=24)
    gradient_opacity: float = Field(default=0.58, ge=0.0, le=0.95)
    gradient_direction: str = Field(default="bottom", pattern="^(bottom|left|full)$")
    vignette: bool = True
    brightness: float = Field(default=0.0, ge=-0.5, le=0.5)
    contrast: float = Field(default=1.08, ge=0.5, le=2.0)
    saturation: float = Field(default=1.12, ge=0.0, le=2.5)


class ThumbnailCompositionSchema(BaseModel):
    style: str = "professional_documentary"
    source_type: str = "render_keyframe"
    background_asset_id: str | None = None
    background_image_path: str | None = None
    background_color: str = "#0B1220"
    accent_color: str = "#22D3EE"
    prompt_used: str = ""
    model_id: str | None = None
    width: int = Field(default=1280, ge=640, le=3840)
    height: int = Field(default=720, ge=360, le=2160)
    crop: ThumbnailCropSchema = Field(default_factory=ThumbnailCropSchema)
    overlay: ThumbnailOverlaySchema = Field(default_factory=ThumbnailOverlaySchema)
    text_layers: list[ThumbnailTextLayerSchema] = Field(default_factory=list)
    logo: ThumbnailLogoLayerSchema | None = None
    layered_editing_model: str = "separated_background_plus_declarative_layers"


class ThumbnailStylePresetResponse(BaseModel):
    style_id: str
    label: str
    description: str
    background_color: str
    accent_color: str
    headline_color: str
    subtitle_color: str
    gradient_color: str
    gradient_opacity: float
    prompt_suffix: str


class VideoAnalysisRequest(BaseModel):
    render_asset_id: str | None = None
    max_keyframes: int = Field(default=4, ge=1, le=8)
    vision_model_id: str | None = None


class VideoAnalysisMomentResponse(BaseModel):
    timestamp_seconds: float
    reason: str
    asset_id: str | None = None
    image_path: str | None = None
    scene_id: str | None = None
    label: str = ""


class VideoAnalysisResponse(BaseModel):
    project_id: str
    render_asset_id: str | None = None
    duration_seconds: float
    width: int
    height: int
    aspect_ratio: str
    fps: float
    analysis_mode: str
    vision_model_id: str | None = None
    vision_analysis_performed: bool = False
    analysis_disclosure: str
    title_context: str
    visual_subjects: list[str]
    scene_change_timestamps: list[float]
    candidate_keyframes: list[VideoAnalysisMomentResponse]
    suggested_moments: list[VideoAnalysisMomentResponse]


class ThumbnailGenerateRequest(BaseModel):
    render_asset_id: str | None = None
    style: str = Field(default="professional_documentary", max_length=64)
    aspect_ratio: str = Field(default="16:9", pattern="^(16:9|9:16)$")
    concept_count: int = Field(default=3, ge=1, le=5)
    custom_prompt: str = Field(default="", max_length=1500)
    headline_override: str | None = Field(default=None, max_length=120)
    subtitle_override: str | None = Field(default=None, max_length=160)
    background_source_asset_id: str | None = None
    keyframe_timestamp_seconds: float | None = Field(default=None, ge=0.0)
    output_format: str = Field(default="png", pattern="^(png|jpg|jpeg)$")


class ThumbnailUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    style_id: str | None = Field(default=None, max_length=64)
    generation_prompt: str | None = Field(default=None, max_length=1500)
    composition_spec: dict[str, Any] | None = None
    change_note: str = Field(default="Edited thumbnail layers", max_length=255)
    render_format: str = Field(default="png", pattern="^(png|jpg|jpeg)$")


class ThumbnailExportRequest(BaseModel):
    output_format: str = Field(default="png", pattern="^(png|jpg|jpeg)$")
    jpeg_quality: int = Field(default=3, ge=1, le=15)
    enforce_recommended_2mb: bool = True


class ThumbnailValidationResponse(BaseModel):
    valid: bool
    image_format: str
    mime_type: str
    width: int
    height: int
    aspect_ratio: str
    file_size_bytes: int
    within_recommended_limit: bool
    within_api_limit: bool
    recommended_max_bytes: int
    api_max_bytes: int
    min_width_required: int
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ThumbnailVersionResponse(BaseModel):
    version_id: str
    thumbnail_id: str
    version_number: int
    change_note: str
    created_at: datetime


class ThumbnailDesignResponse(BaseModel):
    thumbnail_id: str
    project_id: str
    render_asset_id: str | None = None
    title: str
    concept_summary: str
    style_id: str
    aspect_ratio: str
    generation_prompt: str
    negative_prompt: str
    composition_spec: dict[str, Any]
    background_asset_id: str | None = None
    logo_asset_id: str | None = None
    exported_thumbnail_asset_id: str | None = None
    exported_project_asset_id: str | None = None
    exported_download_url: str | None = None
    validation: ThumbnailValidationResponse | None = None
    status: str
    is_approved: bool
    current_version: int
    variant_group_id: str | None = None
    variant_index: int
    versions: list[ThumbnailVersionResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ThumbnailWorkspaceResponse(BaseModel):
    project_id: str
    styles: list[ThumbnailStylePresetResponse]
    available_fonts: list[str]
    designs: list[ThumbnailDesignResponse]
    approved_thumbnail_id: str | None = None
    latest_render_asset_id: str | None = None
    latest_render_duration_seconds: float | None = None
    latest_render_aspect_ratio: str | None = None
    candidate_assets: list[dict[str, Any]] = Field(default_factory=list)
    latest_analysis: VideoAnalysisResponse | None = None
