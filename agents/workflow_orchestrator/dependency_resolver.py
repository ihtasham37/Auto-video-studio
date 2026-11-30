"""DAG dependency validation, cycle detection, and readiness resolution."""

from __future__ import annotations

from collections import deque

from agents.workflow_orchestrator.schemas import (
    StageSpec,
    StageState,
    StageType,
    WorkflowDefinitionSpec,
    WorkflowValidationIssue,
)

# Mandatory safety dependencies when both the upstream and downstream stages exist in a workflow,
# plus hard publish safety constraints.
MANDATORY_IF_PRESENT: dict[str, tuple[str, ...]] = {
    StageType.VOICE.value: (StageType.SCRIPT.value,),
    StageType.VISUAL.value: (StageType.SCRIPT.value,),
    StageType.EDITOR.value: (StageType.VOICE.value, StageType.VISUAL.value),
    StageType.YOUTUBE_METADATA.value: (StageType.SCRIPT.value,),
    StageType.YOUTUBE_PUBLISH.value: (StageType.EDITOR.value, StageType.YOUTUBE_METADATA.value),
}

SATISFIED_DEPENDENCY_STATES: frozenset[StageState] = frozenset(
    {
        StageState.COMPLETED,
        StageState.SKIPPED,
    }
)

FAILED_DEPENDENCY_STATES: frozenset[StageState] = frozenset(
    {
        StageState.FAILED,
        StageState.BLOCKED,
        StageState.CANCELLED,
    }
)


class DependencyResolver:
    """Validates workflow DAGs, detects cycles, and computes stage readiness."""

    def effective_dependencies(self, definition: WorkflowDefinitionSpec) -> dict[str, list[str]]:
        active_keys = {s.stage_type.value for s in definition.active_stages()}
        deps: dict[str, list[str]] = {}
        for stage in definition.active_stages():
            key = stage.stage_type.value
            # Filter explicit deps to declared stages (missing declared deps are flagged by validator)
            raw_deps = [d for d in stage.dependencies if d != key]
            # Automatically preserve declared active dependencies
            ordered: list[str] = []
            for d in raw_deps:
                if d not in ordered and d in active_keys:
                    ordered.append(d)
            deps[key] = ordered
        return deps

    def validate_dag(self, definition: WorkflowDefinitionSpec) -> list[WorkflowValidationIssue]:
        issues: list[WorkflowValidationIssue] = []
        active_stages = definition.active_stages()
        if not active_stages:
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="EMPTY_WORKFLOW",
                    message="Workflow must enable at least one pipeline stage.",
                )
            )
            return issues

        seen_keys: set[str] = set()
        active_keys: set[str] = set()
        for s in active_stages:
            key = s.stage_type.value
            if key in seen_keys:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="DUPLICATE_STAGE",
                        message=f"Stage '{key}' appears more than once in workflow definition.",
                        stage_type=key,
                    )
                )
            seen_keys.add(key)
            active_keys.add(key)

        all_declared_keys = {s.stage_type.value for s in definition.stages}

        # Check missing/disabled dependencies and mandatory safety constraints
        for s in active_stages:
            key = s.stage_type.value
            for dep in s.dependencies:
                if dep == key:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="error",
                            code="SELF_DEPENDENCY",
                            message=f"Stage '{key}' cannot depend on itself.",
                            stage_type=key,
                        )
                    )
                elif dep not in all_declared_keys:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="error",
                            code="MISSING_DEPENDENCY",
                            message=f"Stage '{key}' declares unknown dependency '{dep}'.",
                            stage_type=key,
                        )
                    )
                elif dep not in active_keys:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="error",
                            code="DISABLED_DEPENDENCY",
                            message=f"Stage '{key}' requires upstream stage '{dep}', which is disabled.",
                            stage_type=key,
                        )
                    )

            for required_if_present in MANDATORY_IF_PRESENT.get(key, ()):
                if required_if_present in active_keys and required_if_present not in s.dependencies:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="error",
                            code="SAFETY_DEPENDENCY_MISSING",
                            message=(
                                f"Stage '{key}' cannot bypass active upstream dependency "
                                f"'{required_if_present}'."
                            ),
                            stage_type=key,
                        )
                    )

        # Publish safety guard: YouTube publish cannot skip approval requirement
        for s in active_stages:
            if s.stage_type == StageType.YOUTUBE_PUBLISH and not s.approval_required:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="PUBLISH_APPROVAL_REQUIRED",
                        message=(
                            "YouTube Publish stage always requires explicit human approval "
                            "and Phase 10 confirmation."
                        ),
                        stage_type=s.stage_type.value,
                    )
                )

        # Cycle detection using Kahn's topological pass on raw active graph
        cycle_nodes = self.detect_cycle_nodes(active_stages)
        if cycle_nodes:
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="CIRCULAR_DEPENDENCY",
                    message=f"Circular dependency detected involving stages: {', '.join(sorted(cycle_nodes))}.",
                )
            )

        return issues

    def detect_cycle_nodes(self, stages: list[StageSpec]) -> list[str]:
        active_keys = {s.stage_type.value for s in stages if s.enabled}
        in_degree: dict[str, int] = {k: 0 for k in active_keys}
        adj: dict[str, list[str]] = {k: [] for k in active_keys}

        for s in stages:
            if not s.enabled:
                continue
            key = s.stage_type.value
            for dep in set(s.dependencies):
                if dep in active_keys and dep != key:
                    adj[dep].append(key)
                    in_degree[key] += 1

        queue: deque[str] = deque(sorted(k for k, deg in in_degree.items() if deg == 0))
        visited = 0
        while queue:
            node = queue.popleft()
            visited += 1
            for nxt in sorted(adj[node]):
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        if visited == len(active_keys):
            return []
        return [k for k, deg in in_degree.items() if deg > 0]

    def evaluate_readiness(
        self,
        dependencies: dict[str, list[str]],
        stage_states: dict[str, StageState],
        optional_stages: set[str] | None = None,
    ) -> tuple[list[str], list[str]]:
        """Return (newly_ready_stages, blocked_stages) based on current stage states."""
        optional = optional_stages or set()
        ready: list[str] = []
        blocked: list[str] = []

        for stage_key, deps in dependencies.items():
            state = stage_states.get(stage_key, StageState.PENDING)
            if state not in {StageState.PENDING, StageState.READY, StageState.BLOCKED}:
                continue

            has_failed_dep = any(
                stage_states.get(dep) in FAILED_DEPENDENCY_STATES
                for dep in deps
            )
            if has_failed_dep:
                blocked.append(stage_key)
                continue

            all_deps_satisfied = all(
                stage_states.get(dep) == StageState.COMPLETED
                or (stage_states.get(dep) == StageState.SKIPPED and dep in optional)
                for dep in deps
            )
            if all_deps_satisfied:
                ready.append(stage_key)

        return ready, blocked
