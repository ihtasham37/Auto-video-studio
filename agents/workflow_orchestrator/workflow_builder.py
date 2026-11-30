"""Workflow builder constructing validated custom or template-based definitions."""

from __future__ import annotations

from typing import Any

from agents.workflow_orchestrator.schemas import (
    RetryPolicy,
    STAGE_AGENT_MAP,
    StageSpec,
    StageType,
    WorkflowDefinitionSpec,
)
from agents.workflow_orchestrator.workflow_registry import WorkflowRegistry


class WorkflowBuilder:
    """Constructs reusable workflow definitions from built-in templates and user overrides."""

    def __init__(self, registry: WorkflowRegistry | None = None) -> None:
        self._registry = registry or WorkflowRegistry()

    def build_from_template(
        self,
        template_key: str,
        *,
        name: str | None = None,
        description: str | None = None,
        enabled_stages: list[str] | None = None,
        approval_stages: list[str] | None = None,
        stage_configs: dict[str, dict[str, Any]] | None = None,
        stage_retries: dict[str, int] | None = None,
        max_parallel_tasks: int | None = None,
        stop_on_failure: bool | None = None,
        auto_checkpoint_between_stages: bool | None = None,
        include_youtube_publish: bool | None = None,
    ) -> WorkflowDefinitionSpec:
        base = self._registry.get_template(template_key)
        if base is None:
            raise ValueError(f"Unknown workflow template '{template_key}'.")

        enabled_set = set(enabled_stages) if enabled_stages is not None else None
        approval_set = set(approval_stages) if approval_stages is not None else None
        cfg_map = stage_configs or {}
        retry_map = stage_retries or {}

        updated_stages: list[StageSpec] = []
        for s in base.stages:
            key = s.stage_type.value
            enabled = s.enabled
            if enabled_set is not None:
                enabled = key in enabled_set
            if include_youtube_publish is not None and s.stage_type == StageType.YOUTUBE_PUBLISH:
                enabled = bool(include_youtube_publish)

            # Prune dependencies that are intentionally disabled when building a custom subset
            # ONLY if they are not required by DAG safety (validator catches unsafe subsets).
            approval_req = s.approval_required
            if approval_set is not None:
                approval_req = True if s.stage_type == StageType.YOUTUBE_PUBLISH else (key in approval_set)

            retry_policy = RetryPolicy.from_dict(s.retry_policy.to_dict())
            if key in retry_map:
                retry_policy.max_retries = max(0, min(10, int(retry_map[key])))

            merged_cfg = dict(s.config)
            if key in cfg_map and isinstance(cfg_map[key], dict):
                merged_cfg.update(cfg_map[key])

            updated_stages.append(
                StageSpec(
                    stage_type=s.stage_type,
                    display_name=s.display_name,
                    agent_id=s.agent_id or STAGE_AGENT_MAP[s.stage_type],
                    dependencies=list(s.dependencies),
                    enabled=enabled,
                    optional=s.optional,
                    requires_gpu=s.requires_gpu,
                    estimated_vram_mb=s.estimated_vram_mb,
                    approval_required=approval_req,
                    retry_policy=retry_policy,
                    config=merged_cfg,
                )
            )

        # If caller explicitly enabled a subset of stages where an upstream dependency was omitted
        # (for instance enabling voice+editor only when script already exists), strip disabled deps cleanly
        # while keeping safety checks active in WorkflowValidator.
        if enabled_set is not None:
            for st in updated_stages:
                st.dependencies = [d for d in st.dependencies if d in enabled_set]

        return WorkflowDefinitionSpec(
            template_key=base.template_key,
            name=(name or base.name).strip(),
            description=(description if description is not None else base.description).strip(),
            stages=updated_stages,
            max_parallel_tasks=(
                max(1, min(4, int(max_parallel_tasks)))
                if max_parallel_tasks is not None
                else base.max_parallel_tasks
            ),
            stop_on_failure=base.stop_on_failure if stop_on_failure is None else bool(stop_on_failure),
            auto_checkpoint_between_stages=(
                base.auto_checkpoint_between_stages
                if auto_checkpoint_between_stages is None
                else bool(auto_checkpoint_between_stages)
            ),
            allow_stage_skip=base.allow_stage_skip,
            version=1,
        )
