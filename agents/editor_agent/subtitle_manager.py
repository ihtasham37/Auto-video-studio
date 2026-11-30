"""Subtitle parsing, SRT/VTT export, estimated script-cue generation, and text overlay validation."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from agents.editor_agent.schemas import (
    EditorValidationError,
    SubtitleCue,
    TimelineTextOverlay,
    format_srt_timestamp,
    format_vtt_timestamp,
    seconds_to_ms,
)
from agents.editor_agent.validators import find_system_fonts

_TS_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{1,3})"
)

POSITION_PRESET_MAP: dict[str, tuple[str, str]] = {
    "top_center": ("(w-text_w)/2", "64"),
    "top_left": ("64", "64"),
    "center": ("(w-text_w)/2", "(h-text_h)/2"),
    "bottom_center": ("(w-text_w)/2", "h-text_h-88"),
    "bottom_left": ("64", "h-text_h-88"),
}


def _parse_ts_parts(h: str | None, m: str, s: str, ms_raw: str) -> int:
    hours = int(h or 0)
    minutes = int(m)
    seconds = int(s)
    millis = int(ms_raw.ljust(3, "0")[:3])
    return ((hours * 3600 + minutes * 60 + seconds) * 1000) + millis


def parse_subtitles(raw_text: str) -> list[SubtitleCue]:
    """Parse SRT or WebVTT text into normalized integer-ms SubtitleCue items."""
    text = raw_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise EditorValidationError("Subtitle content must not be empty.")

    lines = text.split("\n")
    if lines[0].strip().upper().startswith("WEBVTT"):
        lines = lines[1:]

    cues: list[SubtitleCue] = []
    idx = 0
    cue_num = 1
    while idx < len(lines):
        line = lines[idx].strip()
        if not line or line.startswith("NOTE"):
            idx += 1
            continue
        m = _TS_RE.search(line)
        if not m:
            # Optional numeric cue index line followed by timestamp line
            if idx + 1 < len(lines) and _TS_RE.search(lines[idx + 1]):
                idx += 1
                m = _TS_RE.search(lines[idx])
            else:
                idx += 1
                continue
        assert m is not None
        start_ms = _parse_ts_parts(m.group(1), m.group(2), m.group(3), m.group(4))
        end_ms = _parse_ts_parts(m.group(5), m.group(6), m.group(7), m.group(8))
        idx += 1
        body_lines: list[str] = []
        while idx < len(lines) and lines[idx].strip():
            body_lines.append(lines[idx].strip())
            idx += 1
        body = "\n".join(body_lines).strip()
        if body and end_ms > start_ms:
            cues.append(
                SubtitleCue(
                    cue_id=f"sub_{uuid.uuid4().hex[:10]}",
                    index=cue_num,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=body,
                    timing_source="uploaded",
                )
            )
            cue_num += 1

    if not cues:
        raise EditorValidationError("No valid SRT/VTT subtitle cues were found in input.")
    return cues


def render_srt(cues: list[SubtitleCue]) -> str:
    blocks: list[str] = []
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.index))
    for i, cue in enumerate(ordered, start=1):
        start_str = format_srt_timestamp(cue.start_ms)
        end_str = format_srt_timestamp(max(cue.start_ms + 100, cue.end_ms))
        clean_text = cue.text.replace("\r", "").strip()
        blocks.append(f"{i}\n{start_str} --> {end_str}\n{clean_text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def render_vtt(cues: list[SubtitleCue]) -> str:
    blocks: list[str] = ["WEBVTT", ""]
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.index))
    for i, cue in enumerate(ordered, start=1):
        start_str = format_vtt_timestamp(cue.start_ms)
        end_str = format_vtt_timestamp(max(cue.start_ms + 100, cue.end_ms))
        clean_text = cue.text.replace("\r", "").strip()
        blocks.append(f"{i}\n{start_str} --> {end_str}\n{clean_text}\n")
    return "\n".join(blocks)


def generate_estimated_subtitles_from_scenes(
    scenes: list[dict[str, Any]],
    *,
    max_chars_per_cue: int = 72,
) -> list[SubtitleCue]:
    """Generate script-aligned subtitles explicitly tagged 'estimated_from_script'."""
    cues: list[SubtitleCue] = []
    cursor_ms = 0
    cue_idx = 1

    for scene in scenes:
        text = str(scene.get("narration_text") or "").strip()
        dur_ms = max(
            1000,
            int(scene.get("duration_ms") or seconds_to_ms(scene.get("duration_seconds") or 4.0)),
        )
        if not text:
            cursor_ms += dur_ms
            continue

        # Split cleanly at sentence/clause boundaries
        raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        chunks: list[str] = []
        for sent in raw_sentences or [text]:
            words = sent.split()
            current: list[str] = []
            for w in words:
                candidate = " ".join([*current, w])
                if len(candidate) > max_chars_per_cue and current:
                    chunks.append(" ".join(current))
                    current = [w]
                else:
                    current.append(w)
            if current:
                chunks.append(" ".join(current))

        total_words = max(1, sum(len(ch.split()) for ch in chunks))
        local_cursor = cursor_ms
        for pos, chunk in enumerate(chunks):
            if pos == len(chunks) - 1:
                end_ms = cursor_ms + dur_ms
            else:
                share = max(700, int(round(dur_ms * (len(chunk.split()) / total_words))))
                end_ms = min(cursor_ms + dur_ms - 200, local_cursor + share)
            if end_ms <= local_cursor:
                end_ms = local_cursor + 500
            cues.append(
                SubtitleCue(
                    cue_id=f"sub_{uuid.uuid4().hex[:10]}",
                    index=cue_idx,
                    start_ms=local_cursor,
                    end_ms=end_ms,
                    text=chunk,
                    timing_source="estimated_from_script",
                )
            )
            cue_idx += 1
            local_cursor = end_ms
        cursor_ms += dur_ms

    return cues


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a filesystem path safely for FFmpeg subtitles/fontfile filter arguments."""
    s = str(path).replace("\\", "/")
    s = s.replace(":", "\\:").replace("'", "\\'").replace(",", "\\,").replace("[", "\\[").replace("]", "\\]")
    return s


def resolve_overlay_font(requested_font: str | None = None) -> tuple[str | None, bool]:
    """Return (font_path, fallback_used) after checking system font availability."""
    default_font, available = find_system_fonts()
    if requested_font:
        req_lower = requested_font.strip().lower()
        for font_path in available:
            if req_lower in Path(font_path).stem.lower():
                return font_path, False
        if default_font:
            return default_font, True
        return None, True
    return default_font, False


def build_drawtext_filter(
    overlay: TimelineTextOverlay,
    *,
    textfile_path: Path,
    font_path: str | None,
) -> str:
    """Build a safe drawtext filter using textfile= so user colons/quotes never break FFmpeg filtergraphs."""
    x_expr, y_expr = POSITION_PRESET_MAP.get(
        overlay.position_preset,
        (overlay.x_expr or "(w-text_w)/2", overlay.y_expr or "h-text_h-88"),
    )
    start_s = overlay.start_ms / 1000.0
    end_s = max(start_s + 0.1, overlay.end_ms / 1000.0)
    alpha_expr = f"{max(0.05, min(1.0, overlay.opacity)):.2f}"

    parts = [
        f"textfile='{escape_ffmpeg_filter_path(textfile_path)}'",
        f"fontsize={max(12, min(200, int(overlay.font_size)))}",
        f"fontcolor={overlay.font_color}",
        f"x={x_expr}",
        f"y={y_expr}",
        f"alpha={alpha_expr}",
        f"enable='between(t,{start_s:.3f},{end_s:.3f})'",
    ]
    if font_path:
        parts.insert(0, f"fontfile='{escape_ffmpeg_filter_path(Path(font_path))}'")
    if overlay.box_enabled:
        parts.extend(
            [
                "box=1",
                f"boxcolor={overlay.bg_color}@0.65",
                "boxborderw=14",
            ]
        )
    return "drawtext=" + ":".join(parts)
