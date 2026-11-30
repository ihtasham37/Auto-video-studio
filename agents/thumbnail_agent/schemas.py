"""Typed domain schemas and exceptions for the Phase 10 Thumbnail Designer Agent."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class ThumbnailStyle(str, Enum):
    PROFESSIONAL_DOCUMENTARY = "professional_documentary"
    CINEMATIC = "cinematic"
    EDUCATIONAL = "educational"
    TECHNOLOGY_AI = "technology_ai"
    NEWS_CURRENT_AFFAIRS = "news_current_affairs"
    GAMING = "gaming"
    BUSINESS = "business"
    MINIMALIST = "minimalist"
    CUSTOM = "custom"


class ThumbnailSourceType(str, Enum):
    RENDER_KEYFRAME = "render_keyframe"
    SCENE_IMAGE = "scene_image"
    USER_UPLOAD = "user_upload"
    AI_GENERATED = "ai_generated"
    TEMPLATE_SOLID = "template_solid"


class ThumbnailError(RuntimeError):
    """Base domain error for Thumbnail Designer operations."""

    def __init__(self, message: str, *, code: str = "THUMBNAIL_ERROR") -> None:
        super().__init__(message)
        self.code = code


class ThumbnailValidationError(ThumbnailError):
    def __init__(self, message: str, *, code: str = "THUMBNAIL_VALIDATION_ERROR") -> None:
        super().__init__(message, code=code)


class BackgroundRemovalUnavailableError(ThumbnailError):
    def __init__(
        self,
        message: str = (
            "Automatic background removal is unavailable: no segmentation provider/model "
            "(e.g., rembg / RMBG) is configured on this runtime."
        ),
    ) -> None:
        super().__init__(message, code="BACKGROUND_REMOVAL_UNAVAILABLE")


@dataclass(slots=True)
class ThumbnailTextLayer:
    layer_id: str = field(default_factory=lambda: f"txt_{uuid.uuid4().hex[:8]}")
    role: str = "headline"  # headline | subtitle | badge
    text: str = ""
    font_family: str = "Sans"
    font_size: int = 84
    font_color: str = "#FFFFFF"
    bg_color: str = "#000000"
    box_enabled: bool = False
    opacity: float = 1.0
    x_norm: float = 0.06  # 0..1 relative to canvas width
    y_norm: float = 0.62  # 0..1 relative to canvas height
    align: str = "left"  # left | center | right
    stroke_width: int = 4
    stroke_color: str = "#000000"
    shadow_enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ThumbnailTextLayer":
        return cls(
            layer_id=str(raw.get("layer_id") or f"txt_{uuid.uuid4().hex[:8]}"),
            role=str(raw.get("role") or "headline"),
            text=str(raw.get("text") or ""),
            font_family=str(raw.get("font_family") or "Sans"),
            font_size=max(12, min(260, int(raw.get("font_size", 84)))),
            font_color=str(raw.get("font_color") or "#FFFFFF"),
            bg_color=str(raw.get("bg_color") or "#000000"),
            box_enabled=bool(raw.get("box_enabled", False)),
            opacity=max(0.0, min(1.0, float(raw.get("opacity", 1.0)))),
            x_norm=max(0.0, min(0.95, float(raw.get("x_norm", 0.06)))),
            y_norm=max(0.0, min(0.95, float(raw.get("y_norm", 0.62)))),
            align=str(raw.get("align") or "left"),
            stroke_width=max(0, min(20, int(raw.get("stroke_width", 4)))),
            stroke_color=str(raw.get("stroke_color") or "#000000"),
            shadow_enabled=bool(raw.get("shadow_enabled", True)),
        )


@dataclass(slots=True)
class ThumbnailLogoLayer:
    asset_id: str | None = None
    image_path: str | None = None
    x_norm: float = 0.84
    y_norm: float = 0.06
    scale: float = 0.14  # Fraction of canvas width
    opacity: float = 0.92

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ThumbnailLogoLayer | None":
        if not raw or (not raw.get("image_path") and not raw.get("asset_id")):
            return None
        return cls(
            asset_id=raw.get("asset_id"),
            image_path=raw.get("image_path"),
            x_norm=max(0.0, min(0.95, float(raw.get("x_norm", 0.84)))),
            y_norm=max(0.0, min(0.95, float(raw.get("y_norm", 0.06)))),
            scale=max(0.04, min(0.6, float(raw.get("scale", 0.14)))),
            opacity=max(0.0, min(1.0, float(raw.get("opacity", 0.92)))),
        )


@dataclass(slots=True)
class ThumbnailCropConfig:
    enabled: bool = False
    x: int = 0
    y: int = 0
    width: int = 1280
    height: int = 720
    zoom: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ThumbnailCropConfig":
        if not raw:
            return cls()
        return cls(
            enabled=bool(raw.get("enabled", False)),
            x=max(0, int(raw.get("x", 0))),
            y=max(0, int(raw.get("y", 0))),
            width=max(16, int(raw.get("width", 1280))),
            height=max(16, int(raw.get("height", 720))),
            zoom=max(1.0, min(3.0, float(raw.get("zoom", 1.0)))),
        )


@dataclass(slots=True)
class ThumbnailOverlayConfig:
    gradient_enabled: bool = True
    gradient_color: str = "#05070E"
    gradient_opacity: float = 0.58
    gradient_direction: str = "bottom"  # bottom | left | full
    vignette: bool = True
    brightness: float = 0.0
    contrast: float = 1.08
    saturation: float = 1.12

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ThumbnailOverlayConfig":
        if not raw:
            return cls()
        return cls(
            gradient_enabled=bool(raw.get("gradient_enabled", True)),
            gradient_color=str(raw.get("gradient_color") or "#05070E"),
            gradient_opacity=max(0.0, min(0.95, float(raw.get("gradient_opacity", 0.58)))),
            gradient_direction=str(raw.get("gradient_direction") or "bottom"),
            vignette=bool(raw.get("vignette", True)),
            brightness=max(-0.5, min(0.5, float(raw.get("brightness", 0.0)))),
            contrast=max(0.5, min(2.0, float(raw.get("contrast", 1.08)))),
            saturation=max(0.0, min(2.5, float(raw.get("saturation", 1.12)))),
        )


@dataclass(slots=True)
class ThumbnailCompositionSpec:
    """Separates background image asset, overlay/crop transforms, logo, and editable text layers."""

    style: str = ThumbnailStyle.PROFESSIONAL_DOCUMENTARY.value
    source_type: str = ThumbnailSourceType.RENDER_KEYFRAME.value
    background_asset_id: str | None = None
    background_image_path: str | None = None
    background_color: str = "#0B1220"
    accent_color: str = "#22D3EE"
    prompt_used: str = ""
    model_id: str | None = None
    width: int = 1280
    height: int = 720
    crop: ThumbnailCropConfig = field(default_factory=ThumbnailCropConfig)
    overlay: ThumbnailOverlayConfig = field(default_factory=ThumbnailOverlayConfig)
    text_layers: list[ThumbnailTextLayer] = field(default_factory=list)
    logo: ThumbnailLogoLayer | None = None
    layered_editing_model: str = "separated_background_plus_declarative_layers"

    def to_dict(self) -> dict[str, Any]:
        return {
            "style": self.style,
            "source_type": self.source_type,
            "background_asset_id": self.background_asset_id,
            "background_image_path": self.background_image_path,
            "background_color": self.background_color,
            "accent_color": self.accent_color,
            "prompt_used": self.prompt_used,
            "model_id": self.model_id,
            "width": self.width,
            "height": self.height,
            "crop": self.crop.to_dict(),
            "overlay": self.overlay.to_dict(),
            "text_layers": [t.to_dict() for t in self.text_layers],
            "logo": self.logo.to_dict() if self.logo else None,
            "layered_editing_model": self.layered_editing_model,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ThumbnailCompositionSpec":
        layers_raw = raw.get("text_layers") or []
        layers = [
            ThumbnailTextLayer.from_dict(item)
            for item in layers_raw
            if isinstance(item, dict)
        ]
        width = max(640, int(raw.get("width", 1280)))
        height = max(360, int(raw.get("height", 720)))
        if width % 2 != 0:
            width += 1
        if height % 2 != 0:
            height += 1
        return cls(
            style=str(raw.get("style") or ThumbnailStyle.PROFESSIONAL_DOCUMENTARY.value),
            source_type=str(raw.get("source_type") or ThumbnailSourceType.RENDER_KEYFRAME.value),
            background_asset_id=raw.get("background_asset_id"),
            background_image_path=raw.get("background_image_path"),
            background_color=str(raw.get("background_color") or "#0B1220"),
            accent_color=str(raw.get("accent_color") or "#22D3EE"),
            prompt_used=str(raw.get("prompt_used") or ""),
            model_id=raw.get("model_id"),
            width=width,
            height=height,
            crop=ThumbnailCropConfig.from_dict(raw.get("crop") if isinstance(raw.get("crop"), dict) else None),
            overlay=ThumbnailOverlayConfig.from_dict(raw.get("overlay") if isinstance(raw.get("overlay"), dict) else None),
            text_layers=layers,
            logo=ThumbnailLogoLayer.from_dict(raw.get("logo") if isinstance(raw.get("logo"), dict) else None),
            layered_editing_model=str(
                raw.get("layered_editing_model") or "separated_background_plus_declarative_layers"
            ),
        )


@dataclass(slots=True)
class VideoAnalysisMoment:
    timestamp_seconds: float
    reason: str
    asset_id: str | None = None
    image_path: str | None = None
    scene_id: str | None = None
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class VideoAnalysisReport:
    project_id: str
    render_asset_id: str | None
    duration_seconds: float
    width: int
    height: int
    aspect_ratio: str
    fps: float
    analysis_mode: str  # "metadata_and_keyframes" | "vision_model"
    vision_model_id: str | None = None
    vision_analysis_performed: bool = False
    analysis_disclosure: str = ""
    title_context: str = ""
    visual_subjects: list[str] = field(default_factory=list)
    scene_change_timestamps: list[float] = field(default_factory=list)
    candidate_keyframes: list[VideoAnalysisMoment] = field(default_factory=list)
    suggested_moments: list[VideoAnalysisMoment] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "render_asset_id": self.render_asset_id,
            "duration_seconds": self.duration_seconds,
            "width": self.width,
            "height": self.height,
            "aspect_ratio": self.aspect_ratio,
            "fps": self.fps,
            "analysis_mode": self.analysis_mode,
            "vision_model_id": self.vision_model_id,
            "vision_analysis_performed": self.vision_analysis_performed,
            "analysis_disclosure": self.analysis_disclosure,
            "title_context": self.title_context,
            "visual_subjects": list(self.visual_subjects),
            "scene_change_timestamps": list(self.scene_change_timestamps),
            "candidate_keyframes": [m.to_dict() for m in self.candidate_keyframes],
            "suggested_moments": [m.to_dict() for m in self.suggested_moments],
        }


@dataclass(slots=True)
class ThumbnailConcept:
    concept_id: str
    variant_index: int
    style: str
    headline: str
    subtitle: str
    visual_focus: str
    image_prompt: str
    negative_prompt: str
    background_color: str
    accent_color: str
    suggested_moment_seconds: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ThumbnailValidationReport:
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
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
