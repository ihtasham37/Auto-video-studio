"""Cooperative workflow pause and cancellation governance."""

from __future__ import annotations

from agents.workflow_orchestrator.schemas import StageState, WorkflowState
from agents.workflow_orchestrator.stage_manager import StageManager


class CancellationManager:
    """Coordinates pause requests, resume transitions, and cooperative task cancellation."""

    def __init__(self, stage_manager: StageManager | None = None) -> None:
        self._stages = stage_manager or StageManager()

    def request_pause(self, current_state: WorkflowState, *, has_running_stages: bool) -> WorkflowState:
        target = WorkflowState.PAUSE_REQUESTED if has_running_stages else WorkflowState.PAUSED
        return self._stages.transition_workflow(current_state, target)

    def finalize_pause_if_requested(
        self,
        current_state: WorkflowState,
        *,
        running_stage_count: int,
    ) -> WorkflowState:
        if current_state == WorkflowState.PAUSE_REQUESTED and running_stage_count == 0:
            return WorkflowState.PAUSED
        return current_state

    def request_cancel(self, current_state: WorkflowState, *, has_running_stages: bool) -> WorkflowState:
        target = WorkflowState.CANCEL_REQUESTED if has_running_stages else WorkflowState.CANCELLED
        return self._stages.transition_workflow(current_state, target)

    def finalize_cancel_if_requested(
        self,
        current_state: WorkflowState,
        *,
        running_stage_count: int,
    ) -> WorkflowState:
        if current_state == WorkflowState.CANCEL_REQUESTED and running_stage_count == 0:
            return WorkflowState.CANCELLED
        return current_state

    def can_dispatch_new_stages(self, workflow_state: WorkflowState) -> bool:
        return workflow_state in {WorkflowState.RUNNING, WorkflowState.RECOVERING}

    def cancellable_stage_states(self) -> frozenset[StageState]:
        return frozenset(
            {
                StageState.PENDING,
                StageState.BLOCKED,
                StageState.READY,
                StageState.QUEUED,
                StageState.WAITING_FOR_APPROVAL,
                StageState.RETRYING,
            }
        )
