"""Workflow definition and readiness validator."""

from __future__ import annotations

from agents.workflow_orchestrator.dependency_resolver import DependencyResolver
from agents.workflow_orchestrator.execution_planner import ExecutionPlanner
from agents.workflow_orchestrator.schemas import (
    StageType,
    WorkflowDefinitionSpec,
    WorkflowValidationIssue,
    WorkflowValidationResult,
)
from agents.workflow_orchestrator.workflow_registry import WorkflowRegistry


class WorkflowValidator:
    """Validates workflow configurations, registered agents, and project asset readiness."""

    def __init__(
        self,
        registry: WorkflowRegistry | None = None,
        resolver: DependencyResolver | None = None,
        planner: ExecutionPlanner | None = None,
    ) -> None:
        self._registry = registry or WorkflowRegistry()
        self._resolver = resolver or DependencyResolver()
        self._planner = planner or ExecutionPlanner(self._resolver)

    def validate(
        self,
        definition: WorkflowDefinitionSpec,
        *,
        project_readiness: dict[str, bool] | None = None,
    ) -> WorkflowValidationResult:
        """Validate structure, DAG, registered agents, and optional project prerequisite assets."""
        issues: list[WorkflowValidationIssue] = []

        if not definition.name.strip():
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="INVALID_NAME",
                    message="Workflow configuration name must not be empty.",
                )
            )

        if not (1 <= definition.max_parallel_tasks <= 4):
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="INVALID_PARALLELISM",
                    message="max_parallel_tasks must be between 1 and 4.",
                )
            )

        issues.extend(self._resolver.validate_dag(definition))

        discovered = self._registry.discover_agents()
        for stage in definition.active_stages():
            agent_info = discovered.get(stage.agent_id)
            if agent_info is None:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="AGENT_NOT_REGISTERED",
                        message=f"Required agent '{stage.agent_id}' for stage '{stage.stage_type.value}' is not registered.",
                        stage_type=stage.stage_type.value,
                    )
                )
            elif not agent_info.implemented:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="AGENT_NOT_IMPLEMENTED",
                        message=f"Agent '{stage.agent_id}' is marked unimplemented and cannot be orchestrated.",
                        stage_type=stage.stage_type.value,
                    )
                )

        # Check project prerequisite assets when partial workflows run standalone
        if project_readiness is not None:
            active_keys = {s.stage_type.value for s in definition.active_stages()}
            has_script = bool(project_readiness.get("has_script"))
            has_audio = bool(project_readiness.get("has_audio"))
            has_visuals = bool(project_readiness.get("has_visuals"))
            has_render = bool(project_readiness.get("has_render"))
            youtube_connected = bool(project_readiness.get("youtube_connected"))

            if StageType.VOICE.value in active_keys and StageType.SCRIPT.value not in active_keys and not has_script:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="PREREQUISITE_SCRIPT_MISSING",
                        message="Voice stage requires an existing project script when Script stage is disabled.",
                        stage_type=StageType.VOICE.value,
                    )
                )
            if StageType.VISUAL.value in active_keys and StageType.SCRIPT.value not in active_keys and not has_script:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="PREREQUISITE_SCRIPT_MISSING",
                        message="Visual stage requires an existing project script when Script stage is disabled.",
                        stage_type=StageType.VISUAL.value,
                    )
                )
            if StageType.EDITOR.value in active_keys:
                if StageType.VOICE.value not in active_keys and not has_audio:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="warning",
                            code="NO_AUDIO_TRACK_YET",
                            message="No generated voice audio asset found yet; editor assembly will proceed video-only unless audio is added.",
                            stage_type=StageType.EDITOR.value,
                        )
                    )
                if StageType.VISUAL.value not in active_keys and not has_visuals:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="error",
                            code="PREREQUISITE_VISUALS_MISSING",
                            message="Video Editing requires either active Visual Generation or existing scene clips/images.",
                            stage_type=StageType.EDITOR.value,
                        )
                    )
            if StageType.YOUTUBE_PUBLISH.value in active_keys:
                if StageType.EDITOR.value not in active_keys and not has_render:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="error",
                            code="PREREQUISITE_RENDER_MISSING",
                            message="YouTube Publish requires either an active Video Editing stage or a rendered MP4 export.",
                            stage_type=StageType.YOUTUBE_PUBLISH.value,
                        )
                    )
                if not youtube_connected:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="warning",
                            code="YOUTUBE_NOT_CONNECTED",
                            message="No connected YouTube OAuth channel detected; publish stage will wait/fail until YouTube is connected.",
                            stage_type=StageType.YOUTUBE_PUBLISH.value,
                        )
                    )

        has_errors = any(i.severity == "error" for i in issues)
        plan = None
        if not has_errors:
            try:
                plan = self._planner.build_plan(definition)
            except ValueError as exc:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="PLAN_BUILD_FAILED",
                        message=str(exc),
                    )
                )
                has_errors = True

        return WorkflowValidationResult(
            valid=not has_errors,
            issues=issues,
            plan=plan,
        )
