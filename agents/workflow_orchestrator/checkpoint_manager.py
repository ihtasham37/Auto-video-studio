"""Workflow checkpoint descriptors and recovery triage logic."""

from __future__ import annotations

from typing import Any

from agents.workflow_orchestrator.schemas import (
    RecoveryTriagePlan,
    StageState,
    StageType,
    WorkflowState,
)


class WorkflowCheckpointManager:
    """Computes workflow checkpoint snapshots and crash/disconnect recovery triage plans."""

    def build_checkpoint_snapshot(
        self,
        *,
        workflow_id: str,
        workflow_state: WorkflowState,
        stage_states: dict[str, StageState],
        stage_outputs: dict[str, dict[str, Any]],
        completed_batches: int,
    ) -> dict[str, Any]:
        return {
            "workflow_id": workflow_id,
            "workflow_state": workflow_state.value,
            "stage_states": {k: v.value for k, v in stage_states.items()},
            "completed_stages": [k for k, v in stage_states.items() if v == StageState.COMPLETED],
            "completed_batches": int(completed_batches),
            "stage_outputs": {k: dict(v) for k, v in stage_outputs.items()},
        }

    def compute_recovery_triage(
        self,
        *,
        workflow_id: str,
        stage_states: dict[str, StageState],
        has_pending_approval: bool = False,
        publish_stage_active: bool = False,
    ) -> RecoveryTriagePlan:
        preserved: list[str] = []
        interrupted: list[str] = []
        pending: list[str] = []
        blocked: list[str] = []

        for stage_key, state in stage_states.items():
            if state == StageState.COMPLETED:
                preserved.append(stage_key)
            elif state in {StageState.RUNNING, StageState.QUEUED, StageState.RETRYING}:
                interrupted.append(stage_key)
            elif state == StageState.BLOCKED:
                blocked.append(stage_key)
            elif state not in {StageState.SKIPPED, StageState.CANCELLED}:
                pending.append(stage_key)

        requires_reconfirm = bool(
            publish_stage_active
            and StageType.YOUTUBE_PUBLISH.value in interrupted
        )

        if interrupted or pending:
            next_state = WorkflowState.RECOVERING if interrupted else WorkflowState.PAUSED
            recoverable = True
            diag = (
                f"Preserved {len(preserved)} completed stage(s); "
                f"{len(interrupted)} interrupted stage(s) and {len(pending)} pending stage(s) can resume."
            )
            if requires_reconfirm:
                diag += " YouTube publish requires explicit user re-confirmation before uploading."
        elif has_pending_approval:
            next_state = WorkflowState.WAITING_FOR_APPROVAL
            recoverable = True
            diag = "Workflow waiting on explicit user approval decision."
        else:
            next_state = WorkflowState.FAILED
            recoverable = False
            diag = "No interrupted or pending stages remain to recover."

        return RecoveryTriagePlan(
            workflow_id=workflow_id,
            recoverable=recoverable,
            preserved_completed_stages=preserved,
            interrupted_stages=interrupted,
            pending_stages=pending,
            blocked_stages=blocked,
            requires_explicit_reconfirmation=requires_reconfirm,
            recommended_next_state=next_state,
            diagnostic_message=diag,
        )
