"""Image and video integrity validation via header inspection and FFmpeg/ffprobe (shell=False)."""

from __future__ import annotations

import hashlib
import json
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any

from agents.visual_agent.schemas import (
    ImageValidationReport,
    VideoValidationReport,
    VisualMediaValidationError,
)


def is_ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def is_ffprobe_available() -> bool:
    return shutil.which("ffprobe") is not None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_fps(raw_rate: str | None) -> float:
    if not raw_rate or raw_rate in {"0/0", "0"}:
        return 0.0
    if "/" in raw_rate:
        num_s, den_s = raw_rate.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            return round(num / den, 3) if den > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(raw_rate), 3)
    except ValueError:
        return 0.0


def _read_image_dimensions_fallback(data: bytes) -> tuple[str, int, int]:
    """Read PNG, JPEG, or WEBP magic header and dimensions without external dependencies."""
    if len(data) < 24:
        raise VisualMediaValidationError("Image file is too small or corrupted.")

    # PNG: 8-byte signature + IHDR chunk
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        width, height = struct.unpack(">II", data[16:24])
        return "png", int(width), int(height)

    # WEBP: RIFF....WEBP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return "webp", w, h
        if chunk == b"VP8 " and len(data) >= 30:
            w = int.from_bytes(data[26:28], "little") & 0x3FFF
            h = int.from_bytes(data[28:30], "little") & 0x3FFF
            return "webp", w, h
        if chunk == b"VP8L" and len(data) >= 25:
            b0, b1, b2, b3 = data[21], data[22], data[23], data[24]
            w = 1 + (((b1 & 0x3F) << 8) | b0)
            h = 1 + (((b3 & 0xF) << 10) | (b2 << 2) | ((b1 & 0xC0) >> 6))
            return "webp", w, h
        return "webp", 0, 0

    # JPEG: SOI 0xFF 0xD8, scan SOF0..SOF3 markers
    if data[:2] == b"\xff\xd8":
        idx = 2
        n = len(data)
        while idx + 4 < n:
            if data[idx] != 0xFF:
                idx += 1
                continue
            marker = data[idx + 1]
            if marker == 0xD9:  # EOI
                break
            if marker in {0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0x01, 0x00}:
                idx += 2
                continue
            seg_len = struct.unpack(">H", data[idx + 2 : idx + 4])[0]
            if marker in {0xC0, 0xC1, 0xC2, 0xC3} and idx + 9 <= n:
                height, width = struct.unpack(">HH", data[idx + 5 : idx + 9])
                return "jpg", int(width), int(height)
            if seg_len < 2:
                break
            idx += 2 + seg_len
        raise VisualMediaValidationError("JPEG image is missing frame dimensions.")

    raise VisualMediaValidationError("Unsupported or corrupted image file header (expected PNG, JPEG, or WEBP).")


def validate_image_file(file_path: Path | str) -> ImageValidationReport:
    """Validate image existence, non-zero byte size, format header, and pixel dimensions."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise VisualMediaValidationError(f"Image file does not exist: '{path}'.")
    size = path.stat().st_size
    if size <= 0:
        raise VisualMediaValidationError("Image file is empty (0 bytes).")

    image_format = path.suffix.lower().lstrip(".") or "png"
    width = 0
    height = 0

    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            width, height = img.size
            fmt = (img.format or image_format).lower()
            image_format = "jpg" if fmt == "jpeg" else fmt
    except ImportError:
        raw = path.read_bytes()
        image_format, width, height = _read_image_dimensions_fallback(raw)
    except Exception as exc:
        raise VisualMediaValidationError(f"Invalid or corrupted image file '{path.name}': {exc}") from exc

    if width <= 0 or height <= 0:
        raise VisualMediaValidationError(
            f"Image '{path.name}' reported invalid dimensions ({width}x{height})."
        )

    return ImageValidationReport(
        valid=True,
        file_path=str(path),
        image_format=image_format,
        width=int(width),
        height=int(height),
        file_size_bytes=size,
        checksum=_sha256_file(path),
        error_message=None,
    )


def validate_video_file(
    file_path: Path | str,
    *,
    decode_check: bool = True,
) -> VideoValidationReport:
    """Validate generated video file integrity, streams, dimensions, fps, frames, and codec.

    Uses argument arrays with `shell=False`. Raises `VisualMediaValidationError` on failure.
    """
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise VisualMediaValidationError(f"Video file does not exist: '{path}'.")
    size = path.stat().st_size
    if size <= 0:
        raise VisualMediaValidationError("Generated video file is empty (0 bytes).")

    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin is None:
        raise VisualMediaValidationError(
            "ffprobe is required to validate video files, but was not found on PATH."
        )

    probe_cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        proc = subprocess.run(
            probe_cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise VisualMediaValidationError(f"ffprobe timed out inspecting '{path.name}'.") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise VisualMediaValidationError(
            f"Corrupted or unreadable video container '{path.name}': {err or f'exit {proc.returncode}'}"
        )

    try:
        probe_data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise VisualMediaValidationError(f"Failed to parse ffprobe metadata for '{path.name}': {exc}") from exc

    streams = probe_data.get("streams") if isinstance(probe_data.get("streams"), list) else []
    fmt_info = probe_data.get("format") if isinstance(probe_data.get("format"), dict) else {}

    video_stream = next(
        (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
        None,
    )
    if video_stream is None:
        raise VisualMediaValidationError(f"File '{path.name}' contains no valid video stream.")

    audio_stream = next(
        (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"),
        None,
    )

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    codec = str(video_stream.get("codec_name") or "").strip()
    container = str(fmt_info.get("format_name") or path.suffix.lstrip(".") or "").strip()
    fps = _parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))

    try:
        duration = float(video_stream.get("duration") or fmt_info.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0

    raw_nb_frames = video_stream.get("nb_frames")
    try:
        frame_count = int(raw_nb_frames) if raw_nb_frames not in (None, "", "N/A") else 0
    except (TypeError, ValueError):
        frame_count = 0

    if frame_count <= 0 and duration > 0 and fps > 0:
        frame_count = max(1, int(round(duration * fps)))

    if width <= 0 or height <= 0:
        raise VisualMediaValidationError(f"Video '{path.name}' has invalid dimensions ({width}x{height}).")
    if duration <= 0.0 or frame_count <= 0:
        raise VisualMediaValidationError(
            f"Video '{path.name}' has invalid duration ({duration}s) or frame count ({frame_count})."
        )
    if not codec:
        raise VisualMediaValidationError(f"Video '{path.name}' is missing a valid video codec.")

    if decode_check:
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin is not None:
            dec_proc = subprocess.run(
                [ffmpeg_bin, "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "null", "-"],
                shell=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if dec_proc.returncode != 0:
                dec_err = (dec_proc.stderr or dec_proc.stdout or "").strip()
                raise VisualMediaValidationError(
                    f"Video frame decode failed for '{path.name}': {dec_err or f'exit {dec_proc.returncode}'}"
                )

    diagnostics: dict[str, Any] = {
        "format_name": container,
        "pix_fmt": video_stream.get("pix_fmt"),
        "bit_rate": fmt_info.get("bit_rate"),
        "nb_streams": len(streams),
    }

    return VideoValidationReport(
        valid=True,
        file_path=str(path),
        container_format=container,
        video_codec=codec,
        width=width,
        height=height,
        fps=fps,
        frame_count=frame_count,
        duration_seconds=round(duration, 3),
        has_audio=audio_stream is not None,
        file_size_bytes=size,
        checksum=_sha256_file(path),
        diagnostics=diagnostics,
        error_message=None,
    )
