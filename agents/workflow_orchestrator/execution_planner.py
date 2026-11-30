"""Topological execution planner producing deterministic parallel stage waves."""

from __future__ import annotations

from agents.workflow_orchestrator.dependency_resolver import DependencyResolver
from agents.workflow_orchestrator.schemas import (
    ExecutionBatch,
    ExecutionPlan,
    StageType,
    WorkflowDefinitionSpec,
)

CANONICAL_STAGE_ORDER: dict[str, int] = {
    StageType.SCRIPT.value: 1,
    StageType.VOICE.value: 2,
    StageType.VISUAL.value: 3,
    StageType.EDITOR.value: 4,
    StageType.THUMBNAIL.value: 5,
    StageType.YOUTUBE_METADATA.value: 6,
    StageType.YOUTUBE_PUBLISH.value: 7,
}


class ExecutionPlanner:
    """Builds deterministic Kahn-ordered parallel execution batches from a valid workflow DAG."""

    def __init__(self, resolver: DependencyResolver | None = None) -> None:
        self._resolver = resolver or DependencyResolver()

    def build_plan(self, definition: WorkflowDefinitionSpec) -> ExecutionPlan:
        issues = self._resolver.validate_dag(definition)
        errors = [i for i in issues if i.severity == "error"]
        if errors:
            raise ValueError("; ".join(err.message for err in errors))

        active = definition.active_stages()
        stage_lookup = {s.stage_type.value: s for s in active}
        deps = self._resolver.effective_dependencies(definition)

        in_degree: dict[str, int] = {k: len(v) for k, v in deps.items()}
        dependents: dict[str, list[str]] = {k: [] for k in deps}
        for node, node_deps in deps.items():
            for dep in node_deps:
                dependents[dep].append(node)

        remaining = set(deps.keys())
        batches: list[ExecutionBatch] = []
        ordered_stages: list[str] = []
        batch_index = 0
        peak_vram = 0

        while remaining:
            wave = sorted(
                (n for n in remaining if in_degree[n] == 0),
                key=lambda k: CANONICAL_STAGE_ORDER.get(k, 99),
            )
            if not wave:
                raise ValueError("Unable to compute topological execution plan due to cyclic graph.")

            wave_vram = sum(
                int(stage_lookup[k].estimated_vram_mb)
                for k in wave
                if stage_lookup[k].requires_gpu
            )
            peak_vram = max(peak_vram, wave_vram)

            batches.append(
                ExecutionBatch(
                    batch_index=batch_index,
                    stages=wave,
                    parallelizable=len(wave) > 1 and definition.max_parallel_tasks > 1,
                )
            )
            ordered_stages.extend(wave)
            batch_index += 1

            for node in wave:
                remaining.remove(node)
                for child in dependents[node]:
                    in_degree[child] -= 1

        return ExecutionPlan(
            template_key=definition.template_key,
            ordered_stages=ordered_stages,
            batches=batches,
            dependencies=deps,
            estimated_peak_vram_mb=peak_vram,
        )
