"""Video analysis service using Phase 9 probe & keyframe extraction plus optional vision model."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from agents.editor_agent.export_manager import extract_representative_frame
from agents.editor_agent.validators import probe_media_file
from agents.thumbnail_agent.schemas import (
    ThumbnailValidationError,
    VideoAnalysisMoment,
    VideoAnalysisReport,
)


class VisionUnderstandingBackend(Protocol):
    """Optional vision-language backend capable of interpreting extracted video frames."""

    model_id: str

    def describe_keyframes(
        self,
        *,
        image_paths: list[Path],
        title_context: str,
    ) -> dict[str, Any]:
        ...


def analyze_video_for_thumbnails(
    *,
    project_id: str,
    video_path: Path,
    render_asset_id: str | None = None,
    output_keyframes_dir: Path,
    script_title: str = "",
    script_summary: str = "",
    scenes: list[dict[str, Any]] | None = None,
    vision_backend: VisionUnderstandingBackend | None = None,
    sample_count: int = 4,
) -> VideoAnalysisReport:
    """Analyze rendered video metadata, extract Phase 9 keyframes, and optionally run vision inference.

    Strictly distinguishes real vision model understanding (`analysis_mode="vision_model"`)
    from metadata + keyframe extraction (`analysis_mode="metadata_and_keyframes"`).
    """
    if not video_path.is_file():
        raise ThumbnailValidationError(
            f"Video file '{video_path}' not found for analysis.",
            code="RENDER_VIDEO_MISSING",
        )

    probe = probe_media_file(video_path, decode_check=False)
    duration_s = max(0.5, float(probe.duration_ms) / 1000.0)
    w = max(2, int(probe.width or 1280))
    h = max(2, int(probe.height or 720))
    ratio = w / max(1, h)
    if abs(ratio - (16 / 9)) < 0.06:
        aspect = "16:9"
    elif abs(ratio - (9 / 16)) < 0.06:
        aspect = "9:16"
    elif abs(ratio - 1.0) < 0.06:
        aspect = "1:1"
    else:
        aspect = f"{w}:{h}"

    output_keyframes_dir.mkdir(parents=True, exist_ok=True)
    n = max(1, min(6, int(sample_count)))
    # Sample balanced timestamps away from pure fade-in black (12% .. 86%)
    if n == 1:
        fractions = [0.25]
    else:
        fractions = [0.12 + (0.74 * i) / (n - 1) for i in range(n)]

    scene_list = list(scenes or [])
    candidate_keyframes: list[VideoAnalysisMoment] = []
    suggested_moments: list[VideoAnalysisMoment] = []
    scene_change_ts: list[float] = []

    for idx, frac in enumerate(fractions):
        ts = round(min(max(0.2, duration_s * frac), max(0.2, duration_s - 0.15)), 2)
        scene_change_ts.append(ts)
        frame_file = output_keyframes_dir / f"keyframe_{idx + 1}_{int(ts * 1000)}ms.png"
        # Reuse Phase 9 FFmpeg keyframe extraction utility directly
        extract_representative_frame(video_path, output_image_path=frame_file, timestamp_seconds=ts)

        scene_hint = scene_list[idx % len(scene_list)] if scene_list else None
        reason = (
            f"Scene frame near {ts:.1f}s ({scene_hint.get('scene_title')})"
            if scene_hint and scene_hint.get("scene_title")
            else f"Representative video frame at {ts:.1f}s ({int(frac * 100)}%)"
        )
        moment = VideoAnalysisMoment(
            timestamp_seconds=ts,
            reason=reason,
            image_path=str(frame_file),
            scene_id=str(scene_hint.get("scene_id")) if scene_hint and scene_hint.get("scene_id") else None,
            label=f"Frame #{idx + 1} · {ts:.1f}s",
        )
        candidate_keyframes.append(moment)
        if idx < 3:
            suggested_moments.append(moment)

    visual_subjects: list[str] = []
    vision_model_id: str | None = None
    vision_performed = False
    analysis_mode = "metadata_and_keyframes"
    disclosure = (
        "Analyzed video duration, resolution, keyframes via FFmpeg/FFprobe, and script/scene context. "
        "No vision model was loaded to inspect image pixels semantically."
    )

    if vision_backend is not None and candidate_keyframes:
        image_paths = [Path(m.image_path) for m in candidate_keyframes if m.image_path]
        vis_out = vision_backend.describe_keyframes(
            image_paths=image_paths,
            title_context=script_title or script_summary,
        )
        subjects = vis_out.get("visual_subjects") or []
        if isinstance(subjects, list):
            visual_subjects = [str(s).strip() for s in subjects if str(s).strip()]
        vision_model_id = getattr(vision_backend, "model_id", None) or vis_out.get("model_id")
        vision_performed = True
        analysis_mode = "vision_model"
        disclosure = f"Keyframes analyzed with configured vision model '{vision_model_id or 'custom'}'."
    else:
        for sc in scene_list[:5]:
            title = str(sc.get("scene_title") or "").strip()
            if title:
                visual_subjects.append(title)

    return VideoAnalysisReport(
        project_id=project_id,
        render_asset_id=render_asset_id,
        duration_seconds=round(duration_s, 2),
        width=w,
        height=h,
        aspect_ratio=aspect,
        fps=round(float(probe.fps or 24.0), 2),
        analysis_mode=analysis_mode,
        vision_model_id=vision_model_id,
        vision_analysis_performed=vision_performed,
        analysis_disclosure=disclosure,
        title_context=(script_title or script_summary)[:240],
        visual_subjects=visual_subjects,
        scene_change_timestamps=scene_change_ts,
        candidate_keyframes=candidate_keyframes,
        suggested_moments=suggested_moments,
    )
