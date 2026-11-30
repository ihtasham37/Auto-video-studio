"""YouTube thumbnail format, signature, dimension, aspect ratio, and size validators.

References official YouTube Data API v3 `thumbnails.set` constraints:
- Accepted formats: JPEG (`image/jpeg`), PNG (`image/png`).
- Minimum width: 640 px (recommended HD 1280x720 for 16:9 or 1080x1920 for 9:16 Shorts).
- File size: Creator Studio recommends <= 2 MB; YouTube Data API v3 supports up to 50 MB.
  Both thresholds are configurable so projects never fail silently or rely on invented caps.
"""

from __future__ import annotations

import struct
from pathlib import Path

from agents.editor_agent.validators import probe_media_file
from agents.thumbnail_agent.schemas import (
    ThumbnailValidationError,
    ThumbnailValidationReport,
)

DEFAULT_YOUTUBE_RECOMMENDED_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_YOUTUBE_API_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_YOUTUBE_MIN_WIDTH = 640

ALLOWED_THUMBNAIL_EXTENSIONS = {".png", ".jpg", ".jpeg"}


def detect_image_signature(data: bytes) -> tuple[str, str] | None:
    """Verify binary image header magic bytes for PNG or JPEG."""
    if len(data) < 8:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg", "image/jpeg"
    return None


def _read_png_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return int(w), int(h)


def _read_jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    idx = 2
    n = len(data)
    while idx + 4 < n:
        if data[idx] != 0xFF:
            idx += 1
            continue
        while idx < n and data[idx] == 0xFF:
            idx += 1
        if idx >= n:
            break
        marker = data[idx]
        idx += 1
        if marker in {0xD8, 0xD9, 0x01} or (0xD0 <= marker <= 0xD7):
            continue
        if idx + 2 > n:
            break
        seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
        if seg_len < 2 or idx + seg_len > n:
            break
        if marker in {
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
        }:
            if idx + 7 <= n:
                h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
                return int(w), int(h)
            break
        idx += seg_len
    return None


def inspect_image_dimensions(path: Path) -> tuple[int, int, str, str]:
    """Return (width, height, format, mime_type) via signature + ffprobe/stdlib fallback."""
    if not path.is_file():
        raise ThumbnailValidationError(f"Thumbnail file '{path}' does not exist.", code="THUMBNAIL_MISSING")
    data = path.read_bytes()
    sig = detect_image_signature(data)
    if sig is None:
        raise ThumbnailValidationError(
            "Invalid thumbnail binary signature: only PNG and JPEG images are accepted.",
            code="INVALID_IMAGE_SIGNATURE",
        )
    img_fmt, mime = sig

    dims = _read_png_dimensions(data) if img_fmt == "png" else _read_jpeg_dimensions(data)
    if dims is None:
        try:
            probe = probe_media_file(path, decode_check=False)
            if probe.width > 0 and probe.height > 0:
                dims = (probe.width, probe.height)
        except Exception:
            dims = None

    if dims is None or dims[0] <= 0 or dims[1] <= 0:
        raise ThumbnailValidationError(
            "Unable to decode valid image width and height from thumbnail.",
            code="CORRUPT_IMAGE",
        )
    return dims[0], dims[1], img_fmt, mime


def validate_thumbnail_file(
    path: Path,
    *,
    expected_aspect_ratio: str = "16:9",
    recommended_max_bytes: int = DEFAULT_YOUTUBE_RECOMMENDED_MAX_BYTES,
    api_max_bytes: int = DEFAULT_YOUTUBE_API_MAX_BYTES,
    min_width: int = DEFAULT_YOUTUBE_MIN_WIDTH,
) -> ThumbnailValidationReport:
    """Validate an exported or uploaded thumbnail against YouTube rules."""
    width, height, img_fmt, mime = inspect_image_dimensions(path)
    size_bytes = path.stat().st_size

    ratio = width / max(1, height)
    if abs(ratio - (16 / 9)) < 0.06:
        actual_aspect = "16:9"
    elif abs(ratio - (9 / 16)) < 0.06:
        actual_aspect = "9:16"
    elif abs(ratio - 1.0) < 0.06:
        actual_aspect = "1:1"
    else:
        actual_aspect = f"{width}:{height}"

    errors: list[str] = []
    warnings: list[str] = []

    if width < min_width:
        errors.append(
            f"Thumbnail width {width}px is below YouTube's minimum requirement of {min_width}px."
        )
    if size_bytes > api_max_bytes:
        errors.append(
            f"Thumbnail file size ({size_bytes} bytes) exceeds configured API maximum ({api_max_bytes} bytes)."
        )
    if size_bytes > recommended_max_bytes:
        warnings.append(
            f"Thumbnail file size ({size_bytes / (1024 * 1024):.2f} MB) exceeds the 2 MB Studio recommendation "
            "(YouTube Data API v3 accepts up to 50 MB, or export as JPEG for smaller size)."
        )
    if expected_aspect_ratio and actual_aspect != expected_aspect_ratio:
        warnings.append(
            f"Thumbnail aspect ratio '{actual_aspect}' ({width}x{height}) differs from target '{expected_aspect_ratio}'."
        )

    return ThumbnailValidationReport(
        valid=len(errors) == 0,
        image_format=img_fmt,
        mime_type=mime,
        width=width,
        height=height,
        aspect_ratio=actual_aspect,
        file_size_bytes=size_bytes,
        within_recommended_limit=size_bytes <= recommended_max_bytes,
        within_api_limit=size_bytes <= api_max_bytes,
        recommended_max_bytes=recommended_max_bytes,
        api_max_bytes=api_max_bytes,
        min_width_required=min_width,
        warnings=warnings,
        errors=errors,
    )
