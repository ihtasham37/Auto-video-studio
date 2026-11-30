"""FFmpeg/ffprobe capability probing, disk space checks, and media validation for Video Editor Agent."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from agents.editor_agent.schemas import (
    EditorValidationError,
    FfmpegCapabilities,
    FfmpegUnavailableError,
    InsufficientDiskSpaceError,
    MediaProbeInfo,
    MissingAssetError,
    seconds_to_ms,
)

DEFAULT_LINUX_FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
)

SUPPORTED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
SUPPORTED_AUDIO_EXTS = {".wav", ".mp3", ".flac", ".aac", ".ogg", ".m4a"}
SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_disk_space_bytes(target_dir: Path, required_bytes: int = 64 * 1024 * 1024) -> int:
    """Verify sufficient free disk space before writing intermediate/final video renders."""
    target_dir.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(str(target_dir))
    if usage.free < required_bytes:
        raise InsufficientDiskSpaceError(
            f"Insufficient free disk space in '{target_dir}': "
            f"{usage.free / (1024 * 1024):.1f} MB free, need at least {required_bytes / (1024 * 1024):.1f} MB."
        )
    return int(usage.free)


def find_system_fonts() -> tuple[str | None, tuple[str, ...]]:
    """Locate usable sans fonts safely via fc-match/fc-list or standard system paths."""
    found: list[str] = []
    fc_match = shutil.which("fc-match")
    if fc_match:
        try:
            res = subprocess.run(
                [fc_match, "-f", "%{file}\n", "sans"],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
                shell=False,
            )
            candidate = (res.stdout or "").strip().splitlines()[0].strip() if res.stdout.strip() else ""
            if candidate and Path(candidate).is_file():
                found.append(candidate)
        except Exception:
            pass

    for path_str in DEFAULT_LINUX_FONT_CANDIDATES:
        if Path(path_str).is_file() and path_str not in found:
            found.append(path_str)

    fc_list = shutil.which("fc-list")
    if fc_list:
        try:
            res = subprocess.run(
                [fc_list, ":", "file"],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
                shell=False,
            )
            for line in (res.stdout or "").splitlines()[:25]:
                fpath = line.split(":", 1)[0].strip()
                if fpath.lower().endswith((".ttf", ".otf")) and Path(fpath).is_file() and fpath not in found:
                    found.append(fpath)
        except Exception:
            pass

    return (found[0] if found else None), tuple(found)


def check_ffmpeg_capabilities() -> FfmpegCapabilities:
    """Inspect FFmpeg and FFprobe binaries, key encoders, filters, and available fonts."""
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        default_font, fonts = find_system_fonts()
        return FfmpegCapabilities(
            ffmpeg_available=bool(ffmpeg_path),
            ffprobe_available=bool(ffprobe_path),
            ffmpeg_path=ffmpeg_path,
            ffprobe_path=ffprobe_path,
            default_font_path=default_font,
            available_fonts=fonts,
        )

    version_str: str | None = None
    encoders: set[str] = set()
    filters: set[str] = set()

    try:
        v_res = subprocess.run(
            [ffmpeg_path, "-version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
            shell=False,
        )
        if v_res.stdout:
            version_str = v_res.stdout.splitlines()[0].strip()
    except Exception:
        pass

    try:
        e_res = subprocess.run(
            [ffmpeg_path, "-encoders"],
            capture_output=True,
            text=True,
            check=False,
            timeout=8,
            shell=False,
        )
        for line in (e_res.stdout or "").splitlines():
            m = re.match(r"^\s*[VAS\.]{6}\s+([A-Za-z0-9_]+)\s+", line)
            if m:
                encoders.add(m.group(1))
    except Exception:
        pass

    try:
        f_res = subprocess.run(
            [ffmpeg_path, "-filters"],
            capture_output=True,
            text=True,
            check=False,
            timeout=8,
            shell=False,
        )
        for line in (f_res.stdout or "").splitlines():
            m = re.match(r"^\s*[TSC\.]{3}\s+([A-Za-z0-9_]+)\s+", line)
            if m:
                filters.add(m.group(1))
    except Exception:
        pass

    default_font, fonts = find_system_fonts()
    return FfmpegCapabilities(
        ffmpeg_available=True,
        ffprobe_available=True,
        ffmpeg_path=ffmpeg_path,
        ffprobe_path=ffprobe_path,
        ffmpeg_version=version_str,
        encoders=tuple(sorted(encoders)),
        filters=tuple(sorted(filters)),
        default_font_path=default_font,
        available_fonts=fonts,
    )


def require_ffmpeg_capabilities() -> FfmpegCapabilities:
    caps = check_ffmpeg_capabilities()
    if not caps.ffmpeg_available or not caps.ffprobe_available:
        raise FfmpegUnavailableError(
            "FFmpeg and FFprobe are required for video editing and rendering, but one or both binaries are unavailable."
        )
    return caps


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in {"0/0", "0"}:
        return 0.0
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            return round(num / den, 3) if den > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return 0.0


def probe_media_file(path: Path | str, *, decode_check: bool = False) -> MediaProbeInfo:
    """Inspect a video, audio, or image asset via ffprobe and optionally verify decode integrity."""
    file_path = Path(path)
    if not file_path.is_file():
        raise MissingAssetError(f"Media file does not exist on disk: '{file_path}'.")

    size = file_path.stat().st_size
    if size <= 0:
        return MediaProbeInfo(
            valid=False,
            file_path=str(file_path),
            container_format=file_path.suffix.lstrip(".").lower() or "unknown",
            has_video=False,
            has_audio=False,
            video_codec=None,
            audio_codec=None,
            width=0,
            height=0,
            fps=0.0,
            duration_ms=0,
            sample_rate=0,
            channels=0,
            file_size_bytes=0,
            checksum=sha256_file(file_path),
            error_message="Media file is empty (0 bytes).",
        )

    caps = require_ffmpeg_capabilities()
    assert caps.ffprobe_path is not None
    assert caps.ffmpeg_path is not None

    cmd = [
        caps.ffprobe_path,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-print_format",
        "json",
        str(file_path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
        shell=False,
    )
    if res.returncode != 0:
        return MediaProbeInfo(
            valid=False,
            file_path=str(file_path),
            container_format=file_path.suffix.lstrip(".").lower() or "unknown",
            has_video=False,
            has_audio=False,
            video_codec=None,
            audio_codec=None,
            width=0,
            height=0,
            fps=0.0,
            duration_ms=0,
            sample_rate=0,
            channels=0,
            file_size_bytes=size,
            checksum=sha256_file(file_path),
            error_message=(res.stderr or "ffprobe failed to inspect file.").strip(),
        )

    try:
        payload: dict[str, Any] = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        return MediaProbeInfo(
            valid=False,
            file_path=str(file_path),
            container_format=file_path.suffix.lstrip(".").lower() or "unknown",
            has_video=False,
            has_audio=False,
            video_codec=None,
            audio_codec=None,
            width=0,
            height=0,
            fps=0.0,
            duration_ms=0,
            sample_rate=0,
            channels=0,
            file_size_bytes=size,
            checksum=sha256_file(file_path),
            error_message=f"Invalid ffprobe JSON output: {exc}",
        )

    streams = list(payload.get("streams") or [])
    fmt = dict(payload.get("format") or {})
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration_s = 0.0
    for candidate in (
        fmt.get("duration"),
        video_stream.get("duration") if video_stream else None,
        audio_stream.get("duration") if audio_stream else None,
    ):
        if candidate is not None:
            try:
                duration_s = max(duration_s, float(candidate))
            except (TypeError, ValueError):
                pass

    container = (fmt.get("format_name") or file_path.suffix.lstrip(".") or "unknown").split(",")[0].lower()
    width = int(video_stream.get("width") or 0) if video_stream else 0
    height = int(video_stream.get("height") or 0) if video_stream else 0
    fps = _parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")) if video_stream else 0.0
    sample_rate = int(audio_stream.get("sample_rate") or 0) if audio_stream else 0
    channels = int(audio_stream.get("channels") or 0) if audio_stream else 0

    decode_error: str | None = None
    if decode_check:
        dec = subprocess.run(
            [caps.ffmpeg_path, "-v", "error", "-i", str(file_path), "-f", "null", "-"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            shell=False,
        )
        if dec.returncode != 0:
            decode_error = (dec.stderr or "FFmpeg decode verification failed.").strip()

    is_valid = decode_error is None and (video_stream is not None or audio_stream is not None)
    return MediaProbeInfo(
        valid=is_valid,
        file_path=str(file_path),
        container_format=container,
        has_video=video_stream is not None and width > 0 and height > 0,
        has_audio=audio_stream is not None,
        video_codec=str(video_stream.get("codec_name")) if video_stream and video_stream.get("codec_name") else None,
        audio_codec=str(audio_stream.get("codec_name")) if audio_stream and audio_stream.get("codec_name") else None,
        width=width,
        height=height,
        fps=fps,
        duration_ms=seconds_to_ms(duration_s),
        sample_rate=sample_rate,
        channels=channels,
        file_size_bytes=size,
        checksum=sha256_file(file_path),
        error_message=decode_error,
    )


def validate_rendered_video(
    path: Path | str,
    *,
    expect_audio: bool = True,
    min_duration_ms: int = 100,
) -> MediaProbeInfo:
    """Validate a rendered MP4/MOV master video strictly before marking any render complete."""
    info = probe_media_file(path, decode_check=True)
    if not info.valid:
        raise EditorValidationError(
            info.error_message or f"Rendered video '{path}' failed FFmpeg decode verification."
        )
    if not info.has_video or info.width <= 0 or info.height <= 0:
        raise EditorValidationError(f"Rendered video '{path}' has no valid video stream.")
    if info.duration_ms < min_duration_ms:
        raise EditorValidationError(
            f"Rendered video duration ({info.duration_ms}ms) is shorter than minimum expected ({min_duration_ms}ms)."
        )
    if expect_audio and not info.has_audio:
        raise EditorValidationError(f"Rendered video '{path}' is missing its expected audio stream.")
    return info
