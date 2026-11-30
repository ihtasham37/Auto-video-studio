"""FFmpeg video filter construction for clip scaling, cropping, color adjustments, blur, sharpen, vignette, and fades."""

from __future__ import annotations

from agents.editor_agent.schemas import (
    ClipEffectsConfig,
    EditorValidationError,
    FitMode,
    TimelineClip,
    ms_to_ffmpeg_seconds,
)


def build_fit_scale_filters(
    *,
    target_width: int,
    target_height: int,
    fit_mode: str,
    crop: dict[str, int] | None = None,
) -> list[str]:
    """Build explicit aspect-ratio adaptation filters (fit_pad, crop_fill, or stretch)."""
    filters: list[str] = []
    if crop and all(k in crop for k in ("x", "y", "width", "height")):
        cw = max(2, int(crop["width"]) - (int(crop["width"]) % 2))
        ch = max(2, int(crop["height"]) - (int(crop["height"]) % 2))
        cx = max(0, int(crop["x"]))
        cy = max(0, int(crop["y"]))
        filters.append(f"crop={cw}:{ch}:{cx}:{cy}")

    mode = fit_mode or FitMode.FIT_PAD.value
    if mode == FitMode.CROP_FILL.value:
        filters.append(
            f"scale={target_width}:{target_height}:force_original_aspect_ratio=increase:flags=lanczos"
        )
        filters.append(f"crop={target_width}:{target_height}")
    elif mode == FitMode.STRETCH.value:
        filters.append(f"scale={target_width}:{target_height}:flags=lanczos")
    else:
        # Default fit_pad preserves original aspect ratio with black pillarbox/letterbox padding
        filters.append(
            f"scale={target_width}:{target_height}:force_original_aspect_ratio=decrease:flags=lanczos"
        )
        filters.append(
            f"pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2:color=black"
        )
    filters.append("setsar=1")
    return filters


def build_clip_effects_filters(
    clip: TimelineClip,
    *,
    clip_rendered_duration_ms: int,
) -> list[str]:
    """Build FFmpeg video filter clauses for color adjustments, blur, sharpen, vignette, and fades."""
    eff: ClipEffectsConfig = clip.effects
    filters: list[str] = []

    brightness = max(-1.0, min(1.0, float(eff.brightness)))
    contrast = max(0.0, min(3.0, float(eff.contrast)))
    saturation = max(0.0, min(3.0, float(eff.saturation)))
    if abs(brightness) > 1e-4 or abs(contrast - 1.0) > 1e-4 or abs(saturation - 1.0) > 1e-4:
        filters.append(
            f"eq=brightness={brightness:.3f}:contrast={contrast:.3f}:saturation={saturation:.3f}"
        )

    blur = max(0.0, min(10.0, float(eff.blur)))
    if blur > 0.05:
        radius = max(1, min(15, int(round(blur))))
        filters.append(f"boxblur={radius}:1")

    sharpen = max(0.0, min(3.0, float(eff.sharpen)))
    if sharpen > 0.05:
        amount = max(0.1, min(2.5, sharpen))
        filters.append(f"unsharp=5:5:{amount:.2f}:5:5:0.0")

    if eff.vignette:
        filters.append("vignette=PI/4")

    fade_in = max(0, int(eff.fade_in_ms or clip.fade_in_ms or 0))
    fade_out = max(0, int(eff.fade_out_ms or clip.fade_out_ms or 0))
    if fade_in + fade_out > clip_rendered_duration_ms and clip_rendered_duration_ms > 0:
        raise EditorValidationError(
            f"Clip '{clip.label}' fade_in ({fade_in}ms) + fade_out ({fade_out}ms) "
            f"exceeds clip duration ({clip_rendered_duration_ms}ms)."
        )

    if fade_in > 0:
        filters.append(f"fade=t=in:st=0:d={ms_to_ffmpeg_seconds(fade_in)}")
    if fade_out > 0 and clip_rendered_duration_ms > fade_out:
        start_ms = max(0, clip_rendered_duration_ms - fade_out)
        filters.append(
            f"fade=t=out:st={ms_to_ffmpeg_seconds(start_ms)}:d={ms_to_ffmpeg_seconds(fade_out)}"
        )

    return filters
