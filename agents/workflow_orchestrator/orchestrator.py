"""High-level WorkflowOrchestrator facade exposing template discovery, planning, and validation."""

from __future__ import annotations

from typing import Any

from agents.workflow_orchestrator.schemas import (
    ExecutionPlan,
    StageType,
    WorkflowDefinitionSpec,
    WorkflowValidationResult,
)
from agents.workflow_orchestrator.workflow_engine import WorkflowEngine
from agents.workflow_orchestrator.workflow_registry import AgentCapabilityInfo


class WorkflowOrchestrator:
    """Facade wrapping WorkflowEngine for synchronous planning, dry-run validation, and introspection."""

    def __init__(self, engine: WorkflowEngine | None = None) -> None:
        self.engine = engine or WorkflowEngine()

    def list_templates(self) -> list[WorkflowDefinitionSpec]:
        return self.engine.registry.list_templates()

    def get_template(self, template_key: str) -> WorkflowDefinitionSpec | None:
        return self.engine.registry.get_template(template_key)

    def list_registered_agents(self) -> list[AgentCapabilityInfo]:
        return list(self.engine.registry.discover_agents().values())

    def build_workflow(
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
        return self.engine.builder.build_from_template(
            template_key,
            name=name,
            description=description,
            enabled_stages=enabled_stages,
            approval_stages=approval_stages,
            stage_configs=stage_configs,
            stage_retries=stage_retries,
            max_parallel_tasks=max_parallel_tasks,
            stop_on_failure=stop_on_failure,
            auto_checkpoint_between_stages=auto_checkpoint_between_stages,
            include_youtube_publish=include_youtube_publish,
        )

    def validate(
        self,
        definition: WorkflowDefinitionSpec,
        *,
        project_readiness: dict[str, bool] | None = None,
    ) -> WorkflowValidationResult:
        return self.engine.validate_and_plan(definition, project_readiness=project_readiness)

    def plan(self, definition: WorkflowDefinitionSpec) -> ExecutionPlan:
        return self.engine.build_plan(definition)

    def canonical_stages(self) -> list[str]:
        return [s.value for s in StageType]
