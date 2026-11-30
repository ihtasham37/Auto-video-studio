"""YouTube/Shorts/Square/Custom export profiles and clean Phase 10 output handoff metadata."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from agents.editor_agent.schemas import (
    EditorValidationError,
    ExportProfile,
    ExportProfileId,
    RenderQualityPreset,
    SubtitleRenderMode,
)
from agents.editor_agent.validators import probe_media_file, require_ffmpeg_capabilities

QUALITY_PRESET_MAP: dict[str, tuple[str, int, str]] = {
    RenderQualityPreset.DRAFT.value: ("veryfast", 25, "128k"),
    RenderQualityPreset.STANDARD.value: ("medium", 20, "192k"),
    RenderQualityPreset.HIGH.value: ("slow", 17, "256k"),
    RenderQualityPreset.ARCHIVE.value: ("slow", 14, "320k"),
}

BUILTIN_EXPORT_PROFILES: dict[str, ExportProfile] = {
    ExportProfileId.YOUTUBE_LANDSCAPE_1080P.value: ExportProfile(
        profile_id=ExportProfileId.YOUTUBE_LANDSCAPE_1080P.value,
        label="YouTube Landscape 1080p (16:9)",
        aspect_ratio="16:9",
        width=1920,
        height=1080,
        fps=24.0,
        crf=20,
        preset="medium",
        audio_bitrate="192k",
        description="Standard YouTube documentary master (1920x1080 H.264 + AAC 48kHz).",
    ),
    ExportProfileId.YOUTUBE_LANDSCAPE_720P.value: ExportProfile(
        profile_id=ExportProfileId.YOUTUBE_LANDSCAPE_720P.value,
        label="YouTube Landscape 720p (16:9)",
        aspect_ratio="16:9",
        width=1280,
        height=720,
        fps=24.0,
        crf=21,
        preset="medium",
        audio_bitrate="192k",
        description="Faster HD export matching 720p source pipelines without heavy upscaling.",
    ),
    ExportProfileId.YOUTUBE_SHORTS_1080P.value: ExportProfile(
        profile_id=ExportProfileId.YOUTUBE_SHORTS_1080P.value,
        label="YouTube Shorts / Vertical (9:16)",
        aspect_ratio="9:16",
        width=1080,
        height=1920,
        fps=30.0,
        crf=20,
        preset="medium",
        audio_bitrate="192k",
        description="Vertical 9:16 short-form documentary cut for YouTube Shorts.",
    ),
    ExportProfileId.SQUARE_1080P.value: ExportProfile(
        profile_id=ExportProfileId.SQUARE_1080P.value,
        label="Square Social Master (1:1)",
        aspect_ratio="1:1",
        width=1080,
        height=1080,
        fps=24.0,
        crf=20,
        preset="medium",
        audio_bitrate="192k",
        description="Square 1:1 framed master export.",
    ),
}


def list_export_profiles() -> list[dict[str, Any]]:
    return [p.to_dict() for p in BUILTIN_EXPORT_PROFILES.values()]


def resolve_export_profile(
    *,
    profile_id: str = ExportProfileId.YOUTUBE_LANDSCAPE_1080P.value,
    quality_preset: str = RenderQualityPreset.STANDARD.value,
    subtitle_mode: str = SubtitleRenderMode.NONE.value,
    custom_width: int | None = None,
    custom_height: int | None = None,
    custom_fps: float | None = None,
    custom_aspect_ratio: str | None = None,
    max_source_width: int = 0,
    max_source_height: int = 0,
) -> ExportProfile:
    """Resolve and validate target export dimensions, FPS, encoding preset, and upscale detection."""
    if quality_preset not in QUALITY_PRESET_MAP:
        raise EditorValidationError(f"Unsupported quality preset '{quality_preset}'.")
    ffmpeg_preset, crf, audio_bitrate = QUALITY_PRESET_MAP[quality_preset]

    valid_sub_modes = {m.value for m in SubtitleRenderMode}
    if subtitle_mode not in valid_sub_modes:
        raise EditorValidationError(f"Unsupported subtitle_mode '{subtitle_mode}'.")

    if profile_id == ExportProfileId.CUSTOM.value:
        width = int(custom_width or 1280)
        height = int(custom_height or 720)
        fps = float(custom_fps or 24.0)
        aspect_ratio = custom_aspect_ratio or f"{width}:{height}"
        if width < 128 or height < 128 or width > 3840 or height > 3840:
            raise EditorValidationError("Custom export dimensions must be between 128 and 3840 pixels.")
        if width % 2 != 0 or height % 2 != 0:
            raise EditorValidationError("Video width and height must be even numbers for H.264 yuv420p.")
        if fps < 12.0 or fps > 60.0:
            raise EditorValidationError("Export FPS must be between 12 and 60.")
        base = ExportProfile(
            profile_id=ExportProfileId.CUSTOM.value,
            label=f"Custom ({width}x{height})",
            aspect_ratio=aspect_ratio,
            width=width,
            height=height,
            fps=fps,
            description="User-defined export resolution and frame rate.",
        )
    elif profile_id in BUILTIN_EXPORT_PROFILES:
        tmpl = BUILTIN_EXPORT_PROFILES[profile_id]
        base = ExportProfile(**tmpl.to_dict())
        if custom_fps is not None:
            base.fps = float(custom_fps)
    else:
        raise EditorValidationError(f"Unknown export profile '{profile_id}'.")

    base.preset = ffmpeg_preset
    base.crf = crf
    base.audio_bitrate = audio_bitrate
    base.subtitle_mode = subtitle_mode
    if max_source_width > 0 and max_source_height > 0:
        base.upscaled_from_source = base.width > max_source_width or base.height > max_source_height
    return base


def extract_representative_frame(
    video_path: Path,
    *,
    output_image_path: Path,
    timestamp_seconds: float = 1.0,
) -> Path:
    """Optional Phase 10 hook: extract a single still frame from the rendered master video."""
    if not video_path.is_file():
        raise EditorValidationError(f"Video file not found: '{video_path}'.")
    caps = require_ffmpeg_capabilities()
    assert caps.ffmpeg_path is not None
    probe = probe_media_file(video_path, decode_check=False)
    safe_ts = min(max(0.0, timestamp_seconds), max(0.0, (probe.duration_ms / 1000.0) - 0.1))

    output_image_path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            caps.ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{safe_ts:.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(output_image_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        shell=False,
    )
    if res.returncode != 0 or not output_image_path.is_file() or output_image_path.stat().st_size == 0:
        raise EditorValidationError(f"Failed to extract frame: {res.stderr}")
    return output_image_path


def build_phase10_handoff_metadata(
    *,
    project_id: str,
    title: str,
    render_job_id: str,
    asset_id: str,
    storage_path: str,
    download_url: str,
    checksum: str,
    width: int,
    height: int,
    fps: float,
    aspect_ratio: str,
    duration_ms: int,
    file_size_bytes: int,
    script_summary: str,
) -> dict[str, Any]:
    """Produce a clean Phase 10 metadata bundle without implementing Phase 10 thumbnail/YouTube workflows."""
    return {
        "ready_for_phase10": True,
        "project_id": project_id,
        "title": title,
        "render_job_id": render_job_id,
        "rendered_asset_id": asset_id,
        "storage_path": storage_path,
        "download_url": download_url,
        "checksum": checksum,
        "width": width,
        "height": height,
        "fps": fps,
        "aspect_ratio": aspect_ratio,
        "duration_ms": duration_ms,
        "duration_seconds": round(duration_ms / 1000.0, 3),
        "file_size_bytes": file_size_bytes,
        "script_summary": script_summary[:1000],
        "frame_extraction_supported": True,
    }
