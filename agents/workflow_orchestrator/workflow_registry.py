"""Built-in workflow templates and agent discovery for Phase 11."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents import get_agent_registry
from agents.workflow_orchestrator.schemas import (
    FailureCategory,
    RetryPolicy,
    STAGE_AGENT_MAP,
    StageSpec,
    StageType,
    WorkflowDefinitionSpec,
)


@dataclass(frozen=True)
class AgentCapabilityInfo:
    agent_id: str
    name: str
    stage_order: int
    implemented: bool
    capabilities: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "name": self.name,
            "stage_order": self.stage_order,
            "implemented": self.implemented,
            "capabilities": list(self.capabilities),
        }


class WorkflowRegistry:
    """Central registry of built-in workflow templates and agent capabilities."""

    def __init__(self) -> None:
        self._templates: dict[str, WorkflowDefinitionSpec] = {
            "complete_production": _build_complete_production_template(),
            "script_only": _build_single_stage_template(
                key="script_only",
                name="Script Only",
                description="Generate and version a structured documentary narration script.",
                stage=StageType.SCRIPT,
                requires_gpu=True,
                estimated_vram_mb=4096,
                approval_required=True,
            ),
            "voice_only": _build_single_stage_template(
                key="voice_only",
                name="Voice Only",
                description="Synthesize narration audio tracks from an existing project script.",
                stage=StageType.VOICE,
                requires_gpu=True,
                estimated_vram_mb=2048,
                approval_required=False,
            ),
            "visual_only": _build_single_stage_template(
                key="visual_only",
                name="Visual Only",
                description="Plan scenes and generate reference visuals or video clips from the project script.",
                stage=StageType.VISUAL,
                requires_gpu=True,
                estimated_vram_mb=6144,
                approval_required=False,
            ),
            "video_assembly": _build_single_stage_template(
                key="video_assembly",
                name="Video Assembly Only",
                description="Build an auto-assembled timeline, subtitles, and render final documentary MP4.",
                stage=StageType.EDITOR,
                requires_gpu=False,
                estimated_vram_mb=0,
                approval_required=True,
            ),
            "thumbnail_only": _build_single_stage_template(
                key="thumbnail_only",
                name="Thumbnail Only",
                description="Analyze visual frames and design/export YouTube thumbnail variants.",
                stage=StageType.THUMBNAIL,
                requires_gpu=False,
                estimated_vram_mb=0,
                approval_required=True,
            ),
            "youtube_metadata_only": _build_single_stage_template(
                key="youtube_metadata_only",
                name="YouTube Metadata Only",
                description="Generate SEO titles, description, chapters, tags, and pinned comment without publishing.",
                stage=StageType.YOUTUBE_METADATA,
                requires_gpu=False,
                estimated_vram_mb=0,
                approval_required=False,
            ),
        }

    def list_templates(self) -> list[WorkflowDefinitionSpec]:
        return [WorkflowDefinitionSpec.from_dict(t.to_dict()) for t in self._templates.values()]

    def get_template(self, template_key: str) -> WorkflowDefinitionSpec | None:
        tpl = self._templates.get(template_key)
        return WorkflowDefinitionSpec.from_dict(tpl.to_dict()) if tpl else None

    def discover_agents(self) -> dict[str, AgentCapabilityInfo]:
        registry = get_agent_registry()
        discovered: dict[str, AgentCapabilityInfo] = {}
        for meta in registry.list_metadata():
            agent = registry.get(meta.agent_id)
            discovered[meta.agent_id] = AgentCapabilityInfo(
                agent_id=meta.agent_id,
                name=meta.name,
                stage_order=meta.stage_order,
                implemented=bool(getattr(agent, "implemented", False)),
                capabilities=tuple(meta.capabilities),
            )
        return discovered


def _build_complete_production_template() -> WorkflowDefinitionSpec:
    return WorkflowDefinitionSpec(
        template_key="complete_production",
        name="Complete Documentary Production",
        description=(
            "End-to-end coordinated pipeline: Script -> parallel Voice & Visual generation -> "
            "Video Assembly -> parallel Thumbnail & YouTube Metadata -> optional explicitly confirmed Publish."
        ),
        max_parallel_tasks=2,
        stop_on_failure=True,
        auto_checkpoint_between_stages=True,
        allow_stage_skip=True,
        stages=[
            StageSpec(
                stage_type=StageType.SCRIPT,
                display_name="Script Generation",
                agent_id=STAGE_AGENT_MAP[StageType.SCRIPT],
                dependencies=[],
                enabled=True,
                optional=False,
                requires_gpu=True,
                estimated_vram_mb=4096,
                approval_required=False,
                retry_policy=RetryPolicy(max_retries=2),
            ),
            StageSpec(
                stage_type=StageType.VOICE,
                display_name="Voice Generation",
                agent_id=STAGE_AGENT_MAP[StageType.VOICE],
                dependencies=[StageType.SCRIPT.value],
                enabled=True,
                optional=False,
                requires_gpu=True,
                estimated_vram_mb=2048,
                approval_required=False,
                retry_policy=RetryPolicy(max_retries=2),
            ),
            StageSpec(
                stage_type=StageType.VISUAL,
                display_name="Visual Generation",
                agent_id=STAGE_AGENT_MAP[StageType.VISUAL],
                dependencies=[StageType.SCRIPT.value],
                enabled=True,
                optional=False,
                requires_gpu=True,
                estimated_vram_mb=6144,
                approval_required=False,
                retry_policy=RetryPolicy(max_retries=2),
            ),
            StageSpec(
                stage_type=StageType.EDITOR,
                display_name="Video Editing & Render",
                agent_id=STAGE_AGENT_MAP[StageType.EDITOR],
                dependencies=[StageType.VOICE.value, StageType.VISUAL.value],
                enabled=True,
                optional=False,
                requires_gpu=False,
                estimated_vram_mb=0,
                approval_required=False,
                retry_policy=RetryPolicy(
                    max_retries=1,
                    retryable_categories=(
                        FailureCategory.STORAGE_ERROR.value,
                        FailureCategory.RUNTIME_DISCONNECT.value,
                    ),
                ),
            ),
            StageSpec(
                stage_type=StageType.THUMBNAIL,
                display_name="Thumbnail Design",
                agent_id=STAGE_AGENT_MAP[StageType.THUMBNAIL],
                dependencies=[StageType.EDITOR.value],
                enabled=True,
                optional=True,
                requires_gpu=False,
                estimated_vram_mb=0,
                approval_required=False,
                retry_policy=RetryPolicy(max_retries=1),
            ),
            StageSpec(
                stage_type=StageType.YOUTUBE_METADATA,
                display_name="YouTube Metadata",
                agent_id=STAGE_AGENT_MAP[StageType.YOUTUBE_METADATA],
                dependencies=[StageType.SCRIPT.value, StageType.EDITOR.value],
                enabled=True,
                optional=True,
                requires_gpu=False,
                estimated_vram_mb=0,
                approval_required=False,
                retry_policy=RetryPolicy(max_retries=1),
            ),
            StageSpec(
                stage_type=StageType.YOUTUBE_PUBLISH,
                display_name="YouTube Publish (Confirmation Required)",
                agent_id=STAGE_AGENT_MAP[StageType.YOUTUBE_PUBLISH],
                dependencies=[StageType.EDITOR.value, StageType.YOUTUBE_METADATA.value],
                enabled=False,
                optional=True,
                requires_gpu=False,
                estimated_vram_mb=0,
                approval_required=True,
                retry_policy=RetryPolicy(
                    max_retries=1,
                    retryable_categories=(
                        FailureCategory.TRANSIENT_NETWORK_ERROR.value,
                        FailureCategory.YOUTUBE_QUOTA_ERROR.value,
                    ),
                ),
            ),
        ],
    )


def _build_single_stage_template(
    *,
    key: str,
    name: str,
    description: str,
    stage: StageType,
    requires_gpu: bool,
    estimated_vram_mb: int,
    approval_required: bool,
) -> WorkflowDefinitionSpec:
    return WorkflowDefinitionSpec(
        template_key=key,
        name=name,
        description=description,
        max_parallel_tasks=1,
        stop_on_failure=True,
        auto_checkpoint_between_stages=True,
        allow_stage_skip=False,
        stages=[
            StageSpec(
                stage_type=stage,
                display_name=stage.value.replace("_", " ").title(),
                agent_id=STAGE_AGENT_MAP[stage],
                dependencies=[],
                enabled=True,
                optional=False,
                requires_gpu=requires_gpu,
                estimated_vram_mb=estimated_vram_mb,
                approval_required=approval_required,
                retry_policy=RetryPolicy(max_retries=2 if requires_gpu else 1),
            )
        ],
    )
