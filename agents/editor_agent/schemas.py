"""Phase 9 Video Editor Agent schemas, integer-millisecond timing helpers, and typed errors."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


def seconds_to_ms(seconds: float | int | None) -> int:
    """Convert float/int seconds to integer milliseconds to prevent cumulative drift."""
    if seconds is None:
        return 0
    return max(0, int(round(float(seconds) * 1000.0)))


def ms_to_seconds(ms: int) -> float:
    """Convert integer milliseconds to seconds."""
    return round(max(0, int(ms)) / 1000.0, 3)


def ms_to_ffmpeg_seconds(ms: int) -> str:
    """Format integer milliseconds cleanly for FFmpeg arguments (millisecond precision)."""
    return f"{max(0, int(ms)) / 1000.0:.3f}"


def format_srt_timestamp(ms: int) -> str:
    """Format integer ms as SRT timestamp HH:MM:SS,mmm."""
    clamped = max(0, int(ms))
    hours = clamped // 3_600_000
    clamped %= 3_600_000
    minutes = clamped // 60_000
    clamped %= 60_000
    seconds = clamped // 1000
    millis = clamped % 1000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def format_vtt_timestamp(ms: int) -> str:
    """Format integer ms as WebVTT timestamp HH:MM:SS.mmm."""
    return format_srt_timestamp(ms).replace(",", ".")


class TrackType(str, Enum):
    VIDEO = "video"
    NARRATION = "narration"
    MUSIC = "music"
    SFX = "sfx"
    SUBTITLE = "subtitle"
    TEXT_OVERLAY = "text_overlay"


class TransitionType(str, Enum):
    CUT = "cut"
    CROSSFADE = "crossfade"
    FADE_IN = "fade_in"
    FADE_OUT = "fade_out"
    DIP_TO_BLACK = "dip_to_black"
    DISSOLVE = "dissolve"
    WIPE = "wipe"
    SLIDE = "slide"


class FitMode(str, Enum):
    FIT_PAD = "fit_pad"
    CROP_FILL = "crop_fill"
    STRETCH = "stretch"


class SubtitleRenderMode(str, Enum):
    NONE = "none"
    SOFT_SUBTITLES = "soft_subtitles"
    HARD_BURN_IN = "hard_burn_in"


class ExportProfileId(str, Enum):
    YOUTUBE_LANDSCAPE_1080P = "youtube_landscape_1080p"
    YOUTUBE_LANDSCAPE_720P = "youtube_landscape_720p"
    YOUTUBE_SHORTS_1080P = "youtube_shorts_1080p"
    SQUARE_1080P = "square_1080p"
    CUSTOM = "custom"


class RenderQualityPreset(str, Enum):
    DRAFT = "draft"
    STANDARD = "standard"
    HIGH = "high"
    ARCHIVE = "archive"


class EditorError(RuntimeError):
    """Base structured error for Video Editor Agent operations."""

    code: str = "EDITOR_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class EditorValidationError(EditorError):
    code = "EDITOR_VALIDATION_ERROR"


class TimelineIntegrityError(EditorError):
    code = "TIMELINE_INTEGRITY_ERROR"


class MissingAssetError(EditorError):
    code = "MISSING_ASSET_ERROR"


class FfmpegUnavailableError(EditorError):
    code = "FFMPEG_UNAVAILABLE"


class InsufficientDiskSpaceError(EditorError):
    code = "INSUFFICIENT_DISK_SPACE"


class RenderCancelledError(EditorError):
    code = "RENDER_CANCELLED"


class UnsupportedTransitionError(EditorError):
    code = "UNSUPPORTED_TRANSITION"


@dataclass(slots=True)
class MediaProbeInfo:
    valid: bool
    file_path: str
    container_format: str
    has_video: bool
    has_audio: bool
    video_codec: str | None
    audio_codec: str | None
    width: int
    height: int
    fps: float
    duration_ms: int
    sample_rate: int
    channels: int
    file_size_bytes: int
    checksum: str
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class FfmpegCapabilities:
    ffmpeg_available: bool
    ffprobe_available: bool
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    ffmpeg_version: str | None = None
    encoders: tuple[str, ...] = ()
    filters: tuple[str, ...] = ()
    default_font_path: str | None = None
    available_fonts: tuple[str, ...] = ()

    def has_filter(self, name: str) -> bool:
        return name in self.filters

    def has_encoder(self, name: str) -> bool:
        return name in self.encoders

    def to_dict(self) -> dict[str, Any]:
        return {
            "ffmpeg_available": self.ffmpeg_available,
            "ffprobe_available": self.ffprobe_available,
            "ffmpeg_path": self.ffmpeg_path,
            "ffprobe_path": self.ffprobe_path,
            "ffmpeg_version": self.ffmpeg_version,
            "encoders": list(self.encoders),
            "filters": list(self.filters),
            "default_font_path": self.default_font_path,
            "available_fonts": list(self.available_fonts),
        }


@dataclass(slots=True)
class ClipEffectsConfig:
    brightness: float = 0.0  # -1.0 .. 1.0
    contrast: float = 1.0  # 0.0 .. 3.0
    saturation: float = 1.0  # 0.0 .. 3.0
    blur: float = 0.0  # 0.0 .. 10.0
    sharpen: float = 0.0  # 0.0 .. 3.0
    vignette: bool = False
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    crop: dict[str, int] | None = None  # {"x": int, "y": int, "width": int, "height": int}
    fit_mode: str = FitMode.FIT_PAD.value

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ClipEffectsConfig":
        if not raw:
            return cls()
        crop_val = raw.get("crop")
        return cls(
            brightness=float(raw.get("brightness", 0.0)),
            contrast=float(raw.get("contrast", 1.0)),
            saturation=float(raw.get("saturation", 1.0)),
            blur=float(raw.get("blur", 0.0)),
            sharpen=float(raw.get("sharpen", 0.0)),
            vignette=bool(raw.get("vignette", False)),
            fade_in_ms=max(0, int(raw.get("fade_in_ms", 0))),
            fade_out_ms=max(0, int(raw.get("fade_out_ms", 0))),
            crop=dict(crop_val) if isinstance(crop_val, dict) else None,
            fit_mode=str(raw.get("fit_mode") or FitMode.FIT_PAD.value),
        )


@dataclass(slots=True)
class TimelineClip:
    clip_id: str
    track_id: str
    asset_id: str | None
    source_path: str
    source_type: str  # "video" | "audio" | "image"
    label: str
    start_ms: int
    end_ms: int
    in_point_ms: int = 0
    out_point_ms: int = 0
    source_duration_ms: int = 0
    scene_id: str | None = None
    section_id: str | None = None
    speed: float = 1.0
    volume: float = 1.0
    muted: bool = False
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    loop_enabled: bool = False
    fit_mode: str = FitMode.FIT_PAD.value
    effects: ClipEffectsConfig = field(default_factory=ClipEffectsConfig)
    position_index: int = 0

    @property
    def duration_ms(self) -> int:
        return max(0, int(self.end_ms) - int(self.start_ms))

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["duration_ms"] = self.duration_ms
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TimelineClip":
        effects_raw = raw.get("effects")
        return cls(
            clip_id=str(raw.get("clip_id") or f"clp_{uuid.uuid4().hex[:10]}"),
            track_id=str(raw["track_id"]),
            asset_id=raw.get("asset_id"),
            source_path=str(raw["source_path"]),
            source_type=str(raw.get("source_type") or "video"),
            label=str(raw.get("label") or "Clip"),
            start_ms=max(0, int(raw["start_ms"])),
            end_ms=max(0, int(raw["end_ms"])),
            in_point_ms=max(0, int(raw.get("in_point_ms", 0))),
            out_point_ms=max(0, int(raw.get("out_point_ms", 0))),
            source_duration_ms=max(0, int(raw.get("source_duration_ms", 0))),
            scene_id=raw.get("scene_id"),
            section_id=raw.get("section_id"),
            speed=float(raw.get("speed", 1.0)),
            volume=float(raw.get("volume", 1.0)),
            muted=bool(raw.get("muted", False)),
            fade_in_ms=max(0, int(raw.get("fade_in_ms", 0))),
            fade_out_ms=max(0, int(raw.get("fade_out_ms", 0))),
            loop_enabled=bool(raw.get("loop_enabled", False)),
            fit_mode=str(raw.get("fit_mode") or FitMode.FIT_PAD.value),
            effects=ClipEffectsConfig.from_dict(effects_raw if isinstance(effects_raw, dict) else None),
            position_index=int(raw.get("position_index", 0)),
        )


@dataclass(slots=True)
class TimelineTransition:
    transition_id: str
    from_clip_id: str
    to_clip_id: str
    transition_type: str = TransitionType.CROSSFADE.value
    duration_ms: int = 500
    parameters: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TimelineTransition":
        return cls(
            transition_id=str(raw.get("transition_id") or f"trn_{uuid.uuid4().hex[:10]}"),
            from_clip_id=str(raw["from_clip_id"]),
            to_clip_id=str(raw["to_clip_id"]),
            transition_type=str(raw.get("transition_type") or TransitionType.CROSSFADE.value),
            duration_ms=max(0, int(raw.get("duration_ms", 500))),
            parameters=dict(raw.get("parameters") or {}),
        )


@dataclass(slots=True)
class TimelineTextOverlay:
    overlay_id: str
    track_id: str
    text: str
    start_ms: int
    end_ms: int
    position_preset: str = "bottom_center"
    x_expr: str = "(w-text_w)/2"
    y_expr: str = "h-text_h-72"
    font_family: str = "Sans"
    font_size: int = 42
    font_color: str = "#FFFFFF"
    bg_color: str = "#000000"
    box_enabled: bool = True
    opacity: float = 1.0
    fade_in_ms: int = 200
    fade_out_ms: int = 200

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TimelineTextOverlay":
        return cls(
            overlay_id=str(raw.get("overlay_id") or f"ovl_{uuid.uuid4().hex[:10]}"),
            track_id=str(raw["track_id"]),
            text=str(raw["text"]),
            start_ms=max(0, int(raw["start_ms"])),
            end_ms=max(0, int(raw["end_ms"])),
            position_preset=str(raw.get("position_preset") or "bottom_center"),
            x_expr=str(raw.get("x_expr") or "(w-text_w)/2"),
            y_expr=str(raw.get("y_expr") or "h-text_h-72"),
            font_family=str(raw.get("font_family") or "Sans"),
            font_size=max(12, min(200, int(raw.get("font_size", 42)))),
            font_color=str(raw.get("font_color") or "#FFFFFF"),
            bg_color=str(raw.get("bg_color") or "#000000"),
            box_enabled=bool(raw.get("box_enabled", True)),
            opacity=max(0.05, min(1.0, float(raw.get("opacity", 1.0)))),
            fade_in_ms=max(0, int(raw.get("fade_in_ms", 200))),
            fade_out_ms=max(0, int(raw.get("fade_out_ms", 200))),
        )


@dataclass(slots=True)
class SubtitleCue:
    cue_id: str
    index: int
    start_ms: int
    end_ms: int
    text: str
    style: dict[str, Any] = field(default_factory=dict)
    timing_source: str = "uploaded"  # "uploaded" | "manual" | "estimated_from_script"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SubtitleCue":
        return cls(
            cue_id=str(raw.get("cue_id") or f"sub_{uuid.uuid4().hex[:10]}"),
            index=max(1, int(raw.get("index", 1))),
            start_ms=max(0, int(raw["start_ms"])),
            end_ms=max(0, int(raw["end_ms"])),
            text=str(raw["text"]),
            style=dict(raw.get("style") or {}),
            timing_source=str(raw.get("timing_source") or "uploaded"),
        )


@dataclass(slots=True)
class AudioMixSettings:
    master_volume: float = 1.0
    narration_volume: float = 1.0
    music_volume: float = 0.28
    sfx_volume: float = 0.85
    ducking_enabled: bool = True
    ducking_amount_db: float = -10.0
    ducking_threshold: float = 0.02
    ducking_attack_ms: int = 80
    ducking_release_ms: int = 450
    loudness_normalize: bool = True
    target_lufs: float = -14.0
    peak_limit_db: float = -1.5

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "AudioMixSettings":
        if not raw:
            return cls()
        return cls(
            master_volume=float(raw.get("master_volume", 1.0)),
            narration_volume=float(raw.get("narration_volume", 1.0)),
            music_volume=float(raw.get("music_volume", 0.28)),
            sfx_volume=float(raw.get("sfx_volume", 0.85)),
            ducking_enabled=bool(raw.get("ducking_enabled", True)),
            ducking_amount_db=float(raw.get("ducking_amount_db", -10.0)),
            ducking_threshold=float(raw.get("ducking_threshold", 0.02)),
            ducking_attack_ms=max(5, int(raw.get("ducking_attack_ms", 80))),
            ducking_release_ms=max(20, int(raw.get("ducking_release_ms", 450))),
            loudness_normalize=bool(raw.get("loudness_normalize", True)),
            target_lufs=float(raw.get("target_lufs", -14.0)),
            peak_limit_db=float(raw.get("peak_limit_db", -1.5)),
        )


@dataclass(slots=True)
class TimelineTrack:
    track_id: str
    track_type: str
    name: str
    order_index: int
    muted: bool = False
    visible: bool = True
    locked: bool = False
    volume: float = 1.0
    clips: list[TimelineClip] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "track_type": self.track_type,
            "name": self.name,
            "order_index": self.order_index,
            "muted": self.muted,
            "visible": self.visible,
            "locked": self.locked,
            "volume": self.volume,
            "clips": [c.to_dict() for c in sorted(self.clips, key=lambda x: (x.start_ms, x.position_index))],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TimelineTrack":
        return cls(
            track_id=str(raw.get("track_id") or f"trk_{uuid.uuid4().hex[:10]}"),
            track_type=str(raw["track_type"]),
            name=str(raw.get("name") or raw["track_type"].title()),
            order_index=int(raw.get("order_index", 0)),
            muted=bool(raw.get("muted", False)),
            visible=bool(raw.get("visible", True)),
            locked=bool(raw.get("locked", False)),
            volume=float(raw.get("volume", 1.0)),
            clips=[TimelineClip.from_dict(c) for c in (raw.get("clips") or [])],
        )


@dataclass(slots=True)
class NarrationSyncItem:
    scene_id: str | None
    scene_number: int | None
    section_id: str | None
    audio_asset_id: str | None
    clip_id: str | None
    scene_duration_ms: int
    audio_duration_ms: int
    difference_ms: int
    status: str  # "aligned" | "narration_longer_than_scene" | "scene_longer_than_narration" | "missing_audio"
    recommendation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ExportProfile:
    profile_id: str
    label: str
    aspect_ratio: str
    width: int
    height: int
    fps: float
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    preset: str = "medium"
    crf: int = 20
    video_bitrate: str | None = None
    audio_bitrate: str = "192k"
    audio_sample_rate: int = 48000
    container_format: str = "mp4"
    subtitle_mode: str = SubtitleRenderMode.NONE.value
    upscaled_from_source: bool = False
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class TimelineProject:
    timeline_id: str
    project_id: str
    name: str
    width: int = 1920
    height: int = 1080
    fps: float = 24.0
    aspect_ratio: str = "16:9"
    sample_rate: int = 48000
    subtitle_mode: str = SubtitleRenderMode.NONE.value
    tracks: list[TimelineTrack] = field(default_factory=list)
    transitions: list[TimelineTransition] = field(default_factory=list)
    text_overlays: list[TimelineTextOverlay] = field(default_factory=list)
    subtitles: list[SubtitleCue] = field(default_factory=list)
    audio_mix: AudioMixSettings = field(default_factory=AudioMixSettings)
    narration_sync_report: list[NarrationSyncItem] = field(default_factory=list)

    @property
    def duration_ms(self) -> int:
        max_end = 0
        for t in self.tracks:
            for c in t.clips:
                max_end = max(max_end, c.end_ms)
        for ov in self.text_overlays:
            max_end = max(max_end, ov.end_ms)
        for sub in self.subtitles:
            max_end = max(max_end, sub.end_ms)
        return max_end

    def to_dict(self) -> dict[str, Any]:
        return {
            "timeline_id": self.timeline_id,
            "project_id": self.project_id,
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "aspect_ratio": self.aspect_ratio,
            "sample_rate": self.sample_rate,
            "duration_ms": self.duration_ms,
            "subtitle_mode": self.subtitle_mode,
            "tracks": [t.to_dict() for t in sorted(self.tracks, key=lambda x: x.order_index)],
            "transitions": [tr.to_dict() for tr in self.transitions],
            "text_overlays": [ov.to_dict() for ov in sorted(self.text_overlays, key=lambda x: x.start_ms)],
            "subtitles": [s.to_dict() for s in sorted(self.subtitles, key=lambda x: (x.start_ms, x.index))],
            "audio_mix": self.audio_mix.to_dict(),
            "narration_sync_report": [n.to_dict() for n in self.narration_sync_report],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TimelineProject":
        return cls(
            timeline_id=str(raw.get("timeline_id") or f"tml_{uuid.uuid4().hex[:10]}"),
            project_id=str(raw["project_id"]),
            name=str(raw.get("name") or "Master Timeline"),
            width=int(raw.get("width", 1920)),
            height=int(raw.get("height", 1080)),
            fps=float(raw.get("fps", 24.0)),
            aspect_ratio=str(raw.get("aspect_ratio") or "16:9"),
            sample_rate=int(raw.get("sample_rate", 48000)),
            subtitle_mode=str(raw.get("subtitle_mode") or SubtitleRenderMode.NONE.value),
            tracks=[TimelineTrack.from_dict(t) for t in (raw.get("tracks") or [])],
            transitions=[TimelineTransition.from_dict(tr) for tr in (raw.get("transitions") or [])],
            text_overlays=[TimelineTextOverlay.from_dict(ov) for ov in (raw.get("text_overlays") or [])],
            subtitles=[SubtitleCue.from_dict(s) for s in (raw.get("subtitles") or [])],
            audio_mix=AudioMixSettings.from_dict(raw.get("audio_mix")),
            narration_sync_report=[
                NarrationSyncItem(**item)
                for item in (raw.get("narration_sync_report") or [])
                if isinstance(item, dict)
            ],
        )


@dataclass(slots=True)
class RenderResult:
    success: bool
    output_path: str | None = None
    width: int = 0
    height: int = 0
    fps: float = 0.0
    duration_ms: int = 0
    file_size_bytes: int = 0
    checksum: str | None = None
    container_format: str = "mp4"
    video_codec: str | None = None
    audio_codec: str | None = None
    has_audio: bool = False
    upscaled: bool = False
    font_fallback_used: bool = False
    subtitle_mode_used: str = SubtitleRenderMode.NONE.value
    warnings: list[str] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    validation_info: dict[str, Any] = field(default_factory=dict)
    phase10_handoff: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
