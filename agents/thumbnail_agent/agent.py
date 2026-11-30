"""Phase 10 Thumbnail Designer Agent registered with DocuStudio_AI AgentRegistry."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.base import AgentMetadata, BaseAgent
from agents.editor_agent.validators import check_ffmpeg_capabilities
from agents.thumbnail_agent.image_compositor import compose_thumbnail_image
from agents.thumbnail_agent.schemas import ThumbnailCompositionSpec, VideoAnalysisReport
from agents.thumbnail_agent.template_manager import build_default_composition, list_thumbnail_styles
from agents.thumbnail_agent.text_renderer import list_available_fonts
from agents.thumbnail_agent.thumbnail_planner import plan_thumbnail_concepts
from agents.thumbnail_agent.validators import validate_thumbnail_file
from agents.thumbnail_agent.video_analyzer import analyze_video_for_thumbnails


class ThumbnailAgent(BaseAgent):
    """Designs episode-aligned YouTube thumbnails with editable text/logo/overlay layers."""

    implemented = True

    metadata = AgentMetadata(
        agent_id="thumbnail_agent",
        name="Thumbnail Designer Agent",
        stage_order=5,
        description=(
            "Analyzes rendered master videos, extracts keyframes, generates multi-concept "
            "thumbnail variations, and exports validated editable YouTube thumbnails."
        ),
        requires_gpu=False,
        planned_phase="Phase 10",
        capabilities=(
            "video_keyframe_analysis",
            "thumbnail_planning",
            "editable_layer_composition",
            "multi_style_variations",
            "youtube_thumbnail_validation",
        ),
    )

    def describe(self) -> AgentMetadata:
        return self.metadata

    def health_check(self) -> dict[str, Any]:
        caps = check_ffmpeg_capabilities()
        return {
            **super().health_check(),
            "ffmpeg_available": caps.ffmpeg_available,
            "ffprobe_available": caps.ffprobe_available,
            "has_drawtext": caps.has_filter("drawtext"),
            "available_fonts_count": len(list_available_fonts()),
            "styles_count": len(list_thumbnail_styles()),
        }

    def analyze_video(self, **kwargs: Any) -> VideoAnalysisReport:
        return analyze_video_for_thumbnails(**kwargs)

    def plan_concepts(self, **kwargs: Any):
        return plan_thumbnail_concepts(**kwargs)

    def build_default_composition(self, **kwargs: Any) -> ThumbnailCompositionSpec:
        return build_default_composition(**kwargs)

    def compose(
        self,
        spec: ThumbnailCompositionSpec,
        *,
        output_path: Path,
        output_format: str = "png",
        jpeg_quality: int = 3,
        max_target_bytes: int | None = None,
    ) -> Path:
        return compose_thumbnail_image(
            spec,
            output_path=output_path,
            output_format=output_format,
            jpeg_quality=jpeg_quality,
            max_target_bytes=max_target_bytes,
        )

    def validate_output(self, path: Path, **kwargs: Any):
        return validate_thumbnail_file(path, **kwargs)
