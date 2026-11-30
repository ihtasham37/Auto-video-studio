"""Video Editor Agent orchestrating timeline assembly, audio mixing, subtitles, and FFmpeg video rendering."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agents.base import AgentMetadata, BaseAgent
from agents.editor_agent.audio_mixer import mix_timeline_audio
from agents.editor_agent.export_manager import (
    extract_representative_frame,
    list_export_profiles,
)
from agents.editor_agent.project_builder import build_initial_timeline
from agents.editor_agent.render_engine import render_timeline_video
from agents.editor_agent.schemas import FfmpegCapabilities, RenderResult, TimelineProject
from agents.editor_agent.transition_manager import list_supported_transitions
from agents.editor_agent.validators import check_ffmpeg_capabilities, probe_media_file


class VideoEditorAgent(BaseAgent):
    """Phase 9 Video Editor Agent assembling scenes, narration, music, subtitles, overlays, and MP4 masters."""

    implemented = True

    metadata = AgentMetadata(
        agent_id="video_editor_agent",
        name="Video Editor Agent",
        stage_order=4,
        description=(
            "Assembles scene timelines, mixes narration and background music with ducking, "
            "renders subtitles/overlays, and exports validated MP4 masters."
        ),
        requires_gpu=False,
        planned_phase="Phase 9",
        capabilities=(
            "timeline_assembly",
            "clip_trim_split",
            "video_transitions",
            "audio_mixing_ducking",
            "subtitles_text_overlays",
            "ffmpeg_rendering",
            "export_profiles",
        ),
    )

    def describe(self) -> AgentMetadata:
        return self.metadata

    def health_check(self) -> dict[str, Any]:
        caps: FfmpegCapabilities = check_ffmpeg_capabilities()
        return {
            **super().health_check(),
            "ffmpeg_available": caps.ffmpeg_available,
            "ffprobe_available": caps.ffprobe_available,
            "ffmpeg_version": caps.ffmpeg_version,
            "has_libx264": caps.has_encoder("libx264"),
            "has_aac": caps.has_encoder("aac"),
            "has_xfade": caps.has_filter("xfade"),
            "has_sidechaincompress": caps.has_filter("sidechaincompress"),
            "has_drawtext": caps.has_filter("drawtext"),
            "has_subtitles": caps.has_filter("subtitles"),
            "default_font_path": caps.default_font_path,
        }

    def list_transitions(self) -> list[dict[str, Any]]:
        return list_supported_transitions()

    def list_export_profiles(self) -> list[dict[str, Any]]:
        return list_export_profiles()

    def build_project_timeline(self, **kwargs: Any) -> TimelineProject:
        return build_initial_timeline(**kwargs)

    def render_video(
        self,
        timeline: TimelineProject,
        *,
        output_path: Path,
        profile_id: str = "youtube_landscape_1080p",
        quality_preset: str = "standard",
        subtitle_mode: str | None = None,
        custom_width: int | None = None,
        custom_height: int | None = None,
        custom_fps: float | None = None,
        custom_aspect_ratio: str | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[float, str], None] | None = None,
        work_parent_dir: Path | None = None,
    ) -> RenderResult:
        return render_timeline_video(
            timeline,
            output_path=output_path,
            profile_id=profile_id,
            quality_preset=quality_preset,
            subtitle_mode=subtitle_mode,
            custom_width=custom_width,
            custom_height=custom_height,
            custom_fps=custom_fps,
            custom_aspect_ratio=custom_aspect_ratio,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
            work_parent_dir=work_parent_dir,
        )

    def render_audio_preview(
        self,
        timeline: TimelineProject,
        *,
        output_path: Path,
        duration_ms: int | None = None,
    ) -> Path:
        dur = duration_ms or max(1000, timeline.duration_ms)
        return mix_timeline_audio(
            timeline,
            output_path=output_path,
            target_duration_ms=dur,
            sample_rate=timeline.sample_rate,
            output_codec="pcm_s16le",
        )

    def probe_media(self, path: Path | str, *, decode_check: bool = False) -> dict[str, Any]:
        return probe_media_file(path, decode_check=decode_check).to_dict()

    def extract_keyframe(
        self,
        video_path: Path,
        *,
        output_image_path: Path,
        timestamp_seconds: float = 1.0,
    ) -> Path:
        return extract_representative_frame(
            video_path,
            output_image_path=output_image_path,
            timestamp_seconds=timestamp_seconds,
        )
