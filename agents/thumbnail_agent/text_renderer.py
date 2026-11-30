"""Safe text overlay filter construction and font discovery for Thumbnail Agent."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from agents.editor_agent.validators import check_ffmpeg_capabilities
from agents.thumbnail_agent.schemas import ThumbnailTextLayer


def list_available_fonts() -> list[str]:
    """Inspect installed fonts via fc-list when available, falling back to generic Sans/Serif/Mono."""
    fc_list = shutil.which("fc-list")
    fonts: list[str] = ["Sans", "Serif", "Monospace"]
    if fc_list:
        try:
            proc = subprocess.run(
                [fc_list, ":", "family"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
                shell=False,
            )
            if proc.returncode == 0:
                seen = set(fonts)
                for line in proc.stdout.splitlines():
                    for fam in line.split(","):
                        clean = fam.strip()
                        if clean and clean not in seen and len(clean) <= 64:
                            seen.add(clean)
                            fonts.append(clean)
                        if len(fonts) >= 24:
                            break
                    if len(fonts) >= 24:
                        break
        except Exception:
            pass
    return fonts


def resolve_font_path(font_family: str = "Sans") -> str | None:
    """Resolve an actual font file path cleanly using fc-match or Phase 9 default font discovery."""
    fc_match = shutil.which("fc-match")
    if fc_match and font_family.strip():
        try:
            proc = subprocess.run(
                [fc_match, "-f", "%{file}\n", font_family.strip()],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
                shell=False,
            )
            if proc.returncode == 0:
                candidate = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
                if candidate and Path(candidate).is_file():
                    return candidate
        except Exception:
            pass
    return check_ffmpeg_capabilities().default_font_path


def _escape_ffmpeg_path_value(path: Path) -> str:
    return (
        str(path)
        .replace("\\", "/")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )


def _normalize_hex_color(raw: str, default: str = "#FFFFFF") -> str:
    cleaned = (raw or "").strip()
    if cleaned.startswith("#") and len(cleaned) in {4, 7} and all(c in "0123456789abcdefABCDEF#" for c in cleaned):
        return cleaned
    return default


def build_thumbnail_drawtext_filter(
    layer: ThumbnailTextLayer,
    *,
    text_file_dir: Path,
    canvas_width: int,
    canvas_height: int,
) -> tuple[str | None, bool]:
    """Build an FFmpeg drawtext filter backed by an isolated UTF-8 `textfile=` file."""
    text = (layer.text or "").strip()
    if not text:
        return None, False

    text_file_dir.mkdir(parents=True, exist_ok=True)
    text_path = text_file_dir / f"{layer.layer_id}.txt"
    text_path.write_text(text, encoding="utf-8")

    font_path = resolve_font_path(layer.font_family)
    used_fallback = font_path is None

    color = _normalize_hex_color(layer.font_color, "#FFFFFF")
    stroke_color = _normalize_hex_color(layer.stroke_color, "#000000")
    bg_color = _normalize_hex_color(layer.bg_color, "#000000")

    x_px = int(round(layer.x_norm * canvas_width))
    y_px = int(round(layer.y_norm * canvas_height))
    if layer.align == "center":
        x_expr = f"max(24\\,min(w-text_w-24\\,(w-text_w)/2+{x_px - canvas_width // 2}))"
    elif layer.align == "right":
        x_expr = f"max(24\\,w-text_w-{max(24, int(round((1.0 - layer.x_norm) * canvas_width)))})"
    else:
        x_expr = str(max(20, min(canvas_width - 40, x_px)))
    y_expr = str(max(20, min(canvas_height - 40, y_px)))

    opts = [
        f"textfile='{_escape_ffmpeg_path_value(text_path)}'",
        f"fontsize={int(layer.font_size)}",
        f"fontcolor={color}@{max(0.05, min(1.0, layer.opacity)):.2f}",
        f"x={x_expr}",
        f"y={y_expr}",
        "expansion=none",
    ]
    if font_path:
        opts.append(f"fontfile='{_escape_ffmpeg_path_value(Path(font_path))}'")
    if layer.stroke_width > 0:
        opts.append(f"borderw={int(layer.stroke_width)}")
        opts.append(f"bordercolor={stroke_color}@0.90")
    if layer.shadow_enabled:
        opts.append("shadowcolor=black@0.75")
        opts.append("shadowx=3")
        opts.append("shadowy=3")
    if layer.box_enabled:
        opts.append("box=1")
        opts.append(f"boxcolor={bg_color}@0.72")
        opts.append("boxborderw=14")

    return "drawtext=" + ":".join(opts), used_fallback
