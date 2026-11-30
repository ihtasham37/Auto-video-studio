"""FFmpeg clip trimming, speed scaling, normalization, and non-destructive segment preparation."""

from __future__ import annotations

import subprocess
from pathlib import Path

from agents.editor_agent.effects_manager import (
    build_clip_effects_filters,
    build_fit_scale_filters,
)
from agents.editor_agent.schemas import (
    EditorValidationError,
    MissingAssetError,
    TimelineClip,
    ms_to_ffmpeg_seconds,
)
from agents.editor_agent.validators import probe_media_file, require_ffmpeg_capabilities


def normalize_speed(speed: float) -> float:
    val = float(speed)
    if val < 0.25 or val > 4.0:
        raise EditorValidationError("Clip playback speed must be between 0.25x and 4.0x.")
    return val


def build_atempo_chain(speed: float) -> list[str]:
    """FFmpeg atempo supports 0.5..2.0 per stage; chain filters for 0.25..4.0."""
    val = normalize_speed(speed)
    if abs(val - 1.0) < 1e-4:
        return []
    chain: list[str] = []
    remaining = val
    while remaining > 2.0:
        chain.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        chain.append("atempo=0.5")
        remaining /= 0.5
    if abs(remaining - 1.0) >= 1e-4:
        chain.append(f"atempo={remaining:.4f}")
    return chain


def normalize_video_clip_to_segment(
    clip: TimelineClip,
    *,
    output_path: Path,
    target_width: int,
    target_height: int,
    target_fps: float,
    preset: str = "fast",
    crf: int = 18,
) -> Path:
    """Render a non-destructive normalized intermediate video segment with matching geometry, FPS, pixel format, and effects."""
    src = Path(clip.source_path)
    if not src.is_file():
        raise MissingAssetError(f"Source media file missing for clip '{clip.label}': '{src}'.")

    caps = require_ffmpeg_capabilities()
    assert caps.ffmpeg_path is not None

    speed = normalize_speed(clip.speed)
    in_ms = max(0, int(clip.in_point_ms))
    target_timeline_ms = max(100, clip.duration_ms)

    probe = probe_media_file(src, decode_check=False)
    is_still_image = clip.source_type == "image" or (
        probe.has_video and probe.duration_ms <= 50 and src.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    )

    if clip.out_point_ms > in_ms:
        source_span_ms = clip.out_point_ms - in_ms
    elif is_still_image:
        source_span_ms = target_timeline_ms
    else:
        source_span_ms = max(100, int(round(target_timeline_ms * speed)))

    vfilters: list[str] = []
    if not is_still_image and abs(speed - 1.0) >= 1e-4:
        vfilters.append(f"setpts=PTS/{speed:.4f}")

    vfilters.append(f"fps={target_fps:.3f}")
    vfilters.extend(
        build_fit_scale_filters(
            target_width=target_width,
            target_height=target_height,
            fit_mode=clip.fit_mode or clip.effects.fit_mode,
            crop=clip.effects.crop,
        )
    )
    vfilters.extend(build_clip_effects_filters(clip, clip_rendered_duration_ms=target_timeline_ms))
    vfilters.append("format=yuv420p")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd: list[str] = [caps.ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error"]
    if is_still_image:
        cmd.extend(["-loop", "1", "-t", ms_to_ffmpeg_seconds(target_timeline_ms), "-i", str(src)])
    else:
        if clip.loop_enabled:
            cmd.extend(["-stream_loop", "-1"])
        if in_ms > 0:
            cmd.extend(["-ss", ms_to_ffmpeg_seconds(in_ms)])
        cmd.extend(["-i", str(src)])
        cmd.extend(["-t", ms_to_ffmpeg_seconds(target_timeline_ms)])
        if not clip.loop_enabled and source_span_ms > 0:
            # Ensure filter/stream stops cleanly at requested rendered duration
            pass

    cmd.extend(
        [
            "-an",
            "-vf",
            ",".join(vfilters),
            "-r",
            f"{target_fps:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
        shell=False,
    )
    if res.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        raise EditorValidationError(
            f"Failed to normalize clip '{clip.label}': {(res.stderr or 'FFmpeg exited non-zero').strip()}"
        )
    return output_path
