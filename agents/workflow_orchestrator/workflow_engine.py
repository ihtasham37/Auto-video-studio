"""Core WorkflowEngine driving step-by-step DAG orchestration state evaluation."""

from __future__ import annotations

from agents.workflow_orchestrator.approval_manager import ApprovalManager
from agents.workflow_orchestrator.cancellation_manager import CancellationManager
from agents.workflow_orchestrator.checkpoint_manager import WorkflowCheckpointManager
from agents.workflow_orchestrator.dependency_resolver import DependencyResolver
from agents.workflow_orchestrator.event_manager import EventManager
from agents.workflow_orchestrator.execution_manager import ExecutionManager
from agents.workflow_orchestrator.execution_planner import ExecutionPlanner
from agents.workflow_orchestrator.retry_manager import RetryManager
from agents.workflow_orchestrator.schemas import (
    ExecutionPlan,
    StageSpec,
    StageState,
    WorkflowDefinitionSpec,
    WorkflowState,
    WorkflowValidationResult,
)
from agents.workflow_orchestrator.stage_manager import StageManager
from agents.workflow_orchestrator.workflow_builder import WorkflowBuilder
from agents.workflow_orchestrator.workflow_registry import WorkflowRegistry
from agents.workflow_orchestrator.workflow_validator import WorkflowValidator


class WorkflowEngine:
    """Stateless coordination kernel operating on workflow state dictionaries & DB models."""

    def __init__(self) -> None:
        self.registry = WorkflowRegistry()
        self.resolver = DependencyResolver()
        self.planner = ExecutionPlanner(self.resolver)
        self.validator = WorkflowValidator(self.registry, self.resolver, self.planner)
        self.builder = WorkflowBuilder(self.registry)
        self.stage_manager = StageManager()
        self.approval_manager = ApprovalManager()
        self.retry_manager = RetryManager()
        self.cancellation_manager = CancellationManager(self.stage_manager)
        self.checkpoint_manager = WorkflowCheckpointManager()
        self.event_manager = EventManager()
        self.execution_manager = ExecutionManager()

    def validate_and_plan(
        self,
        definition: WorkflowDefinitionSpec,
        *,
        project_readiness: dict[str, bool] | None = None,
    ) -> WorkflowValidationResult:
        return self.validator.validate(definition, project_readiness=project_readiness)

    def build_plan(self, definition: WorkflowDefinitionSpec) -> ExecutionPlan:
        return self.planner.build_plan(definition)

    def select_dispatchable_stages(
        self,
        *,
        definition: WorkflowDefinitionSpec,
        workflow_state: WorkflowState,
        stage_states: dict[str, StageState],
        plan: ExecutionPlan,
    ) -> tuple[list[StageSpec], list[str]]:
        """Return (ready_stage_specs, blocked_stage_keys) respecting parallelism & pause/cancel gates."""
        if not self.cancellation_manager.can_dispatch_new_stages(workflow_state):
            return [], []

        optional_keys = {s.stage_type.value for s in definition.active_stages() if s.optional}
        ready_keys, blocked_keys = self.resolver.evaluate_readiness(
            plan.dependencies,
            stage_states,
            optional_stages=optional_keys,
        )

        active_running = sum(
            1
            for state in stage_states.values()
            if state in {StageState.RUNNING, StageState.QUEUED, StageState.RETRYING}
        )
        available_slots = max(0, int(definition.max_parallel_tasks) - active_running)
        if available_slots == 0:
            return [], blocked_keys

        stage_lookup = definition.stage_map()
        ordered_ready = [k for k in plan.ordered_stages if k in set(ready_keys)]
        selected_specs = [stage_lookup[k] for k in ordered_ready[:available_slots] if k in stage_lookup]
        return selected_specs, blocked_keys

    def compute_terminal_workflow_outcome(
        self,
        *,
        workflow_state: WorkflowState,
        stage_states: dict[str, StageState],
        stop_on_failure: bool,
    ) -> WorkflowState:
        """Infer whether workflow completed, failed, paused, cancelled, or stays running/waiting."""
        running_count = sum(
            1
            for st in stage_states.values()
            if st in {StageState.RUNNING, StageState.QUEUED, StageState.RETRYING}
        )
        waiting_approval_count = sum(
            1 for st in stage_states.values() if st == StageState.WAITING_FOR_APPROVAL
        )

        if workflow_state == WorkflowState.CANCEL_REQUESTED:
            return self.cancellation_manager.finalize_cancel_if_requested(
                workflow_state,
                running_stage_count=running_count,
            )

        if workflow_state == WorkflowState.PAUSE_REQUESTED:
            if running_count == 0 and waiting_approval_count == 0:
                return WorkflowState.PAUSED
            return WorkflowState.PAUSE_REQUESTED

        failed_stages = [k for k, st in stage_states.items() if st == StageState.FAILED]
        pending_or_ready = [
            k
            for k, st in stage_states.items()
            if st in {StageState.PENDING, StageState.READY}
        ]

        if running_count > 0:
            return WorkflowState.RUNNING

        if waiting_approval_count > 0:
            return WorkflowState.WAITING_FOR_APPROVAL

        if failed_stages and (stop_on_failure or not pending_or_ready):
            return WorkflowState.FAILED

        if not pending_or_ready:
            if all(st in {StageState.COMPLETED, StageState.SKIPPED} for st in stage_states.values()):
                return WorkflowState.COMPLETED
            if any(st == StageState.CANCELLED for st in stage_states.values()):
                return WorkflowState.CANCELLED
            return WorkflowState.FAILED

        return workflow_state
