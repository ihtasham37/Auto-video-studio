"""Real FFmpeg-backed thumbnail image composition, cropping, overlays, logo placement, and PNG/JPEG export."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from agents.editor_agent.validators import check_ffmpeg_capabilities
from agents.thumbnail_agent.schemas import (
    ThumbnailCompositionSpec,
    ThumbnailValidationError,
)
from agents.thumbnail_agent.text_renderer import build_thumbnail_drawtext_filter


def _normalize_ffmpeg_color(raw: str, default: str = "0x05070E") -> str:
    cleaned = (raw or "").strip()
    if cleaned.startswith("#") and len(cleaned) == 7:
        return f"0x{cleaned[1:].upper()}"
    return default


def _run_ffmpeg(cmd: list[str]) -> None:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        shell=False,
    )
    if proc.returncode != 0:
        raise ThumbnailValidationError(
            f"FFmpeg thumbnail composition failed (exit {proc.returncode}): {proc.stderr.strip()[:500]}",
            code="THUMBNAIL_COMPOSE_FAILED",
        )


def compose_thumbnail_image(
    spec: ThumbnailCompositionSpec,
    *,
    output_path: Path,
    output_format: str = "png",
    jpeg_quality: int = 3,  # FFmpeg mjpeg -q:v scale 2 (best)..31 (smallest)
    max_target_bytes: int | None = None,
) -> Path:
    """Compose a real PNG/JPEG thumbnail from background/solid color, crop, scrim, logo, and separate text layers.

    Uses FFmpeg with `shell=False` and UTF-8 `textfile=` paths so text edits re-render without regenerating AI backgrounds.
    """
    caps = check_ffmpeg_capabilities()
    if not caps.ffmpeg_available or not caps.ffmpeg_path:
        raise ThumbnailValidationError(
            "FFmpeg binary is required for thumbnail image composition.",
            code="FFMPEG_UNAVAILABLE",
        )

    fmt = output_format.strip().lower()
    if fmt == "jpg":
        fmt = "jpeg"
    if fmt not in {"png", "jpeg"}:
        raise ThumbnailValidationError(
            f"Unsupported thumbnail export format '{output_format}'. Use 'png' or 'jpeg'.",
            code="UNSUPPORTED_IMAGE_FORMAT",
        )

    w = int(spec.width)
    h = int(spec.height)
    if w < 640 or h < 360 or w % 2 != 0 or h % 2 != 0:
        raise ThumbnailValidationError(
            f"Thumbnail dimensions {w}x{h} must be even integers with width >= 640px.",
            code="INVALID_DIMENSIONS",
        )

    bg_path = Path(spec.background_image_path) if spec.background_image_path else None
    has_bg_image = bg_path is not None and bg_path.is_file()
    logo_path = (
        Path(spec.logo.image_path)
        if spec.logo and spec.logo.image_path and Path(spec.logo.image_path).is_file()
        else None
    )

    with tempfile.TemporaryDirectory(prefix="docustudio_thumb_") as tmpdir:
        tmp_dir = Path(tmpdir)
        cmd: list[str] = [caps.ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error"]

        if has_bg_image and bg_path is not None:
            cmd.extend(["-i", str(bg_path)])
        else:
            bg_col = _normalize_ffmpeg_color(spec.background_color, "0x0B1220")
            cmd.extend(["-f", "lavfi", "-i", f"color=c={bg_col}:s={w}x{h}:d=1"])

        if logo_path is not None:
            cmd.extend(["-i", str(logo_path)])

        base_filters: list[str] = []
        if has_bg_image:
            if spec.crop.enabled and spec.crop.width > 16 and spec.crop.height > 16:
                cw = spec.crop.width
                ch = spec.crop.height
                cx = spec.crop.x
                cy = spec.crop.y
                base_filters.append(f"crop=min(iw\\,{cw}):min(ih\\,{ch}):min(max(0\\,{cx})\\,max(0\\,iw-{cw})):min(max(0\\,{cy})\\,max(0\\,ih-{ch}))")
            elif spec.crop.zoom > 1.01:
                z = spec.crop.zoom
                base_filters.append(f"crop=iw/{z:.3f}:ih/{z:.3f}:(iw-iw/{z:.3f})/2:(ih-ih/{z:.3f})/2")

            base_filters.extend(
                [
                    f"scale={w}:{h}:force_original_aspect_ratio=increase",
                    f"crop={w}:{h}",
                ]
            )

        # Color enhancement & vignette
        ov = spec.overlay
        if abs(ov.brightness) > 0.005 or abs(ov.contrast - 1.0) > 0.01 or abs(ov.saturation - 1.0) > 0.01:
            base_filters.append(
                f"eq=brightness={ov.brightness:.3f}:contrast={ov.contrast:.3f}:saturation={ov.saturation:.3f}"
            )
        if ov.vignette:
            base_filters.append("vignette=angle=PI/5")

        # Contrast scrim for legible headlines
        if ov.gradient_enabled and ov.gradient_opacity > 0.02:
            g_col = _normalize_ffmpeg_color(ov.gradient_color, "0x05070E")
            alpha = max(0.05, min(0.92, ov.gradient_opacity))
            if ov.gradient_direction == "left":
                bx, by, bw, bh = 0, 0, int(w * 0.58), h
            elif ov.gradient_direction == "full":
                bx, by, bw, bh = 0, 0, w, h
            else:
                bx, by, bw, bh = 0, int(h * 0.44), w, int(h * 0.56) + 4
            base_filters.append(f"drawbox=x={bx}:y={by}:w={bw}:h={bh}:color={g_col}@{alpha:.2f}:t=fill")

        # Accent edge rule bar for editorial framing
        accent_col = _normalize_ffmpeg_color(spec.accent_color, "0x22D3EE")
        base_filters.append(f"drawbox=x=0:y={h - 8}:w={w}:h=8:color={accent_col}@0.95:t=fill")

        text_dir = tmp_dir / "texts"
        drawtext_filters: list[str] = []
        if caps.has_filter("drawtext"):
            for layer in spec.text_layers:
                filt, _ = build_thumbnail_drawtext_filter(
                    layer,
                    text_file_dir=text_dir,
                    canvas_width=w,
                    canvas_height=h,
                )
                if filt:
                    drawtext_filters.append(filt)

        filter_complex_parts: list[str] = []
        current_label = "[0:v]"
        if base_filters:
            filter_complex_parts.append(f"{current_label}{','.join(base_filters)}[base_v]")
            current_label = "[base_v]"

        if logo_path is not None and spec.logo is not None:
            logo_w = max(32, int(round(w * spec.logo.scale)))
            lx = max(12, min(w - logo_w - 12, int(round(spec.logo.x_norm * w))))
            ly = max(12, min(h - 32, int(round(spec.logo.y_norm * h))))
            alpha_val = max(0.05, min(1.0, spec.logo.opacity))
            filter_complex_parts.append(
                f"[1:v]scale={logo_w}:-1:flags=lanczos,format=rgba,colorchannelmixer=aa={alpha_val:.2f}[logo_v]"
            )
            filter_complex_parts.append(
                f"{current_label}[logo_v]overlay={lx}:{ly}:format=auto[with_logo]"
            )
            current_label = "[with_logo]"

        if drawtext_filters:
            filter_complex_parts.append(f"{current_label}{','.join(drawtext_filters)}[out_v]")
            current_label = "[out_v]"

        if filter_complex_parts:
            cmd.extend(["-filter_complex", ";".join(filter_complex_parts), "-map", current_label])
        else:
            cmd.extend(["-map", "0:v"])

        staged = tmp_dir / f"thumb.{ 'jpg' if fmt == 'jpeg' else 'png' }"
        encode_cmd = list(cmd) + ["-frames:v", "1"]
        if fmt == "jpeg":
            q = max(2, min(28, int(jpeg_quality)))
            encode_cmd.extend(["-c:v", "mjpeg", "-q:v", str(q), "-pix_fmt", "yuvj420p", str(staged)])
        else:
            encode_cmd.extend(["-c:v", "png", str(staged)])

        _run_ffmpeg(encode_cmd)

        # If JPEG exceeds requested byte budget (e.g. 2 MB), adaptively step up compression safely
        if fmt == "jpeg" and max_target_bytes and staged.is_file() and staged.stat().st_size > max_target_bytes:
            for q_step in (6, 10, 15, 20):
                retry_cmd = list(cmd) + ["-frames:v", "1", "-c:v", "mjpeg", "-q:v", str(q_step), "-pix_fmt", "yuvj420p", str(staged)]
                _run_ffmpeg(retry_cmd)
                if staged.stat().st_size <= max_target_bytes:
                    break

        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_dest = output_path.with_suffix(f".tmp_{os.getpid()}{output_path.suffix}")
        shutil.copyfile(staged, tmp_dest)
        os.replace(tmp_dest, output_path)
    return output_path
