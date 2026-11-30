"""Strict workflow & stage state machine transitions, blocking, and skip rules."""

from __future__ import annotations

from agents.workflow_orchestrator.schemas import StageState, WorkflowState

VALID_WORKFLOW_TRANSITIONS: dict[WorkflowState, frozenset[WorkflowState]] = {
    WorkflowState.DRAFT: frozenset(
        {WorkflowState.VALIDATING, WorkflowState.CANCELLED}
    ),
    WorkflowState.VALIDATING: frozenset(
        {WorkflowState.QUEUED, WorkflowState.FAILED, WorkflowState.CANCELLED}
    ),
    WorkflowState.QUEUED: frozenset(
        {
            WorkflowState.RUNNING,
            WorkflowState.PAUSE_REQUESTED,
            WorkflowState.PAUSED,
            WorkflowState.CANCEL_REQUESTED,
            WorkflowState.CANCELLED,
            WorkflowState.FAILED,
        }
    ),
    WorkflowState.RUNNING: frozenset(
        {
            WorkflowState.PAUSE_REQUESTED,
            WorkflowState.PAUSED,
            WorkflowState.WAITING_FOR_APPROVAL,
            WorkflowState.RECOVERING,
            WorkflowState.COMPLETED,
            WorkflowState.FAILED,
            WorkflowState.CANCEL_REQUESTED,
            WorkflowState.CANCELLED,
        }
    ),
    WorkflowState.PAUSE_REQUESTED: frozenset(
        {
            WorkflowState.PAUSED,
            WorkflowState.WAITING_FOR_APPROVAL,
            WorkflowState.CANCEL_REQUESTED,
            WorkflowState.CANCELLED,
            WorkflowState.COMPLETED,
            WorkflowState.FAILED,
        }
    ),
    WorkflowState.PAUSED: frozenset(
        {
            WorkflowState.QUEUED,
            WorkflowState.RUNNING,
            WorkflowState.RECOVERING,
            WorkflowState.CANCELLED,
            WorkflowState.FAILED,
        }
    ),
    WorkflowState.WAITING_FOR_APPROVAL: frozenset(
        {
            WorkflowState.RUNNING,
            WorkflowState.QUEUED,
            WorkflowState.PAUSE_REQUESTED,
            WorkflowState.PAUSED,
            WorkflowState.COMPLETED,
            WorkflowState.FAILED,
            WorkflowState.CANCEL_REQUESTED,
            WorkflowState.CANCELLED,
        }
    ),
    WorkflowState.RECOVERING: frozenset(
        {
            WorkflowState.QUEUED,
            WorkflowState.RUNNING,
            WorkflowState.PAUSED,
            WorkflowState.WAITING_FOR_APPROVAL,
            WorkflowState.COMPLETED,
            WorkflowState.FAILED,
            WorkflowState.CANCELLED,
        }
    ),
    WorkflowState.CANCEL_REQUESTED: frozenset(
        {
            WorkflowState.CANCELLED,
            WorkflowState.FAILED,
            WorkflowState.COMPLETED,
        }
    ),
    WorkflowState.FAILED: frozenset(
        {
            WorkflowState.RECOVERING,
            WorkflowState.QUEUED,
            WorkflowState.RUNNING,
        }
    ),
    WorkflowState.COMPLETED: frozenset(),
    WorkflowState.CANCELLED: frozenset(),
}

VALID_STAGE_TRANSITIONS: dict[StageState, frozenset[StageState]] = {
    StageState.PENDING: frozenset(
        {
            StageState.BLOCKED,
            StageState.READY,
            StageState.QUEUED,
            StageState.SKIPPED,
            StageState.CANCELLED,
        }
    ),
    StageState.BLOCKED: frozenset(
        {
            StageState.READY,
            StageState.PENDING,
            StageState.SKIPPED,
            StageState.CANCELLED,
        }
    ),
    StageState.READY: frozenset(
        {
            StageState.QUEUED,
            StageState.RUNNING,
            StageState.WAITING_FOR_APPROVAL,
            StageState.BLOCKED,
            StageState.SKIPPED,
            StageState.CANCELLED,
        }
    ),
    StageState.QUEUED: frozenset(
        {
            StageState.RUNNING,
            StageState.WAITING_FOR_APPROVAL,
            StageState.PENDING,
            StageState.FAILED,
            StageState.SKIPPED,
            StageState.CANCELLED,
        }
    ),
    StageState.RUNNING: frozenset(
        {
            StageState.WAITING_FOR_APPROVAL,
            StageState.COMPLETED,
            StageState.FAILED,
            StageState.RETRYING,
            StageState.CANCELLED,
        }
    ),
    StageState.WAITING_FOR_APPROVAL: frozenset(
        {
            StageState.COMPLETED,
            StageState.QUEUED,
            StageState.RUNNING,
            StageState.FAILED,
            StageState.SKIPPED,
            StageState.CANCELLED,
        }
    ),
    StageState.RETRYING: frozenset(
        {
            StageState.QUEUED,
            StageState.RUNNING,
            StageState.FAILED,
            StageState.CANCELLED,
        }
    ),
    StageState.FAILED: frozenset(
        {
            StageState.RETRYING,
            StageState.QUEUED,
            StageState.READY,
            StageState.SKIPPED,
            StageState.CANCELLED,
        }
    ),
    StageState.COMPLETED: frozenset(
        {
            # Only an explicit user single-stage retry can re-open COMPLETED
            StageState.RETRYING,
        }
    ),
    StageState.SKIPPED: frozenset(
        {
            StageState.READY,
            StageState.QUEUED,
        }
    ),
    StageState.CANCELLED: frozenset(
        {
            StageState.READY,
            StageState.QUEUED,
        }
    ),
}


class StageStateTransitionError(ValueError):
    """Raised when an invalid workflow or stage state transition is attempted."""


class StageManager:
    """Enforces workflow/stage transition tables, optional skips, and failure propagation."""

    def transition_workflow(
        self,
        current: WorkflowState,
        target: WorkflowState,
    ) -> WorkflowState:
        if current == target:
            return target
        allowed = VALID_WORKFLOW_TRANSITIONS.get(current, frozenset())
        if target not in allowed:
            raise StageStateTransitionError(
                f"Illegal workflow transition from '{current.value}' to '{target.value}'."
            )
        return target

    def transition_stage(
        self,
        current: StageState,
        target: StageState,
        *,
        allow_completed_rerun: bool = False,
    ) -> StageState:
        if current == target:
            return target
        if current == StageState.COMPLETED and target == StageState.RETRYING and not allow_completed_rerun:
            raise StageStateTransitionError(
                "Completed stage cannot re-run automatically without explicit retry."
            )
        allowed = VALID_STAGE_TRANSITIONS.get(current, frozenset())
        if target not in allowed:
            raise StageStateTransitionError(
                f"Illegal stage transition from '{current.value}' to '{target.value}'."
            )
        return target

    def can_skip_stage(
        self,
        *,
        is_optional: bool,
        current_state: StageState,
    ) -> tuple[bool, str]:
        if not is_optional:
            return False, "Mandatory workflow stages cannot be skipped."
        if current_state in {StageState.RUNNING, StageState.COMPLETED}:
            return False, f"Cannot skip stage while status is '{current_state.value}'."
        return True, "Optional stage can be skipped."
