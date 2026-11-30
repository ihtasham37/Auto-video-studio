"""Phase 11 Workflow Orchestration & Real-Time Monitoring API endpoints."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from agents.workflow_orchestrator import ApprovalDecisionType, TERMINAL_WORKFLOW_STATES, WorkflowState
from app.core.config import Settings, get_settings
from app.db.base import get_db, get_session_factory
from app.schemas.common import ApiResponse
from app.schemas.workflow import (
    MonitoringOverviewResponse,
    MonitoringResourcesResponse,
    WorkflowApprovalDecisionRequest,
    WorkflowApprovalResponse,
    WorkflowAttemptResponse,
    WorkflowDefinitionCreateRequest,
    WorkflowDefinitionResponse,
    WorkflowEventResponse,
    WorkflowExecutionResponse,
    WorkflowStageExecutionResponse,
    WorkflowStageSkipRequest,
    WorkflowStartRequest,
    WorkflowStatusSummaryResponse,
    WorkflowTemplateResponse,
    WorkflowValidateRequest,
    WorkflowValidationResponse,
)
from app.services.workflow_service import WorkflowService

router = APIRouter(tags=["Workflow Orchestration & Monitoring"])


def _svc(db: Session, settings: Settings) -> WorkflowService:
    return WorkflowService(db, settings)


@router.get(
    "/workflows/templates",
    response_model=ApiResponse[list[WorkflowTemplateResponse]],
    summary="List Built-in Workflow Templates",
)
def list_workflow_templates(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[WorkflowTemplateResponse]]:
    return ApiResponse[list[WorkflowTemplateResponse]](
        message="Workflow templates loaded.",
        data=_svc(db, settings).list_templates(),
    )


@router.get(
    "/workflows/definitions",
    response_model=ApiResponse[list[WorkflowDefinitionResponse]],
    summary="List Saved Custom Workflow Definitions",
)
def list_workflow_definitions(
    project_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[WorkflowDefinitionResponse]]:
    return ApiResponse[list[WorkflowDefinitionResponse]](
        message="Workflow definitions retrieved.",
        data=_svc(db, settings).list_definitions(project_id=project_id),
    )


@router.post(
    "/workflows/definitions",
    response_model=ApiResponse[WorkflowDefinitionResponse],
    summary="Save Reusable Custom Workflow Definition",
)
def create_workflow_definition(
    payload: WorkflowDefinitionCreateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowDefinitionResponse]:
    return ApiResponse[WorkflowDefinitionResponse](
        message="Workflow definition created.",
        data=_svc(db, settings).create_definition(payload),
    )


@router.post(
    "/workflows/definitions/{definition_id}/duplicate",
    response_model=ApiResponse[WorkflowDefinitionResponse],
    summary="Duplicate Saved Workflow Definition",
)
def duplicate_workflow_definition(
    definition_id: str,
    new_name: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowDefinitionResponse]:
    return ApiResponse[WorkflowDefinitionResponse](
        message="Workflow definition duplicated.",
        data=_svc(db, settings).duplicate_definition(definition_id, new_name=new_name),
    )


@router.post(
    "/projects/{project_id}/workflows/validate",
    response_model=ApiResponse[WorkflowValidationResponse],
    summary="Validate Workflow DAG & Project Readiness (Dry Run)",
)
def validate_project_workflow(
    project_id: str,
    payload: WorkflowValidateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowValidationResponse]:
    return ApiResponse[WorkflowValidationResponse](
        message="Workflow validation completed.",
        data=_svc(db, settings).validate_for_project(project_id, payload),
    )


@router.post(
    "/projects/{project_id}/workflows/start",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Start Orchestrated Project Workflow",
)
def start_project_workflow(
    project_id: str,
    payload: WorkflowStartRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Workflow execution queued.",
        data=_svc(db, settings).start_workflow(project_id, payload, spawn_background=True),
    )


@router.get(
    "/projects/{project_id}/workflows",
    response_model=ApiResponse[list[WorkflowExecutionResponse]],
    summary="List Project Workflow Executions",
)
def list_project_workflows(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[WorkflowExecutionResponse]]:
    return ApiResponse[list[WorkflowExecutionResponse]](
        message="Project workflows retrieved.",
        data=_svc(db, settings).list_project_workflows(project_id),
    )


@router.get(
    "/workflows/executions/{execution_id}",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Get Full Workflow Execution Detail",
)
def get_workflow_execution(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Workflow execution retrieved.",
        data=_svc(db, settings).get_workflow_execution(execution_id),
    )


@router.post(
    "/workflows/executions/{execution_id}/pause",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Pause Running Workflow",
)
def pause_workflow_execution(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Pause requested for workflow.",
        data=_svc(db, settings).pause_workflow(execution_id),
    )


@router.post(
    "/workflows/executions/{execution_id}/resume",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Resume Paused or Recovering Workflow",
)
def resume_workflow_execution(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Workflow resumed.",
        data=_svc(db, settings).resume_workflow(execution_id, spawn_background=True),
    )


@router.post(
    "/workflows/executions/{execution_id}/cancel",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Cooperatively Cancel Workflow Execution",
)
def cancel_workflow_execution(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Cancellation requested for workflow.",
        data=_svc(db, settings).cancel_workflow(execution_id),
    )


@router.post(
    "/workflows/executions/{execution_id}/retry",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Retry Failed Workflow From Remaining Stages",
)
def retry_workflow_execution(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Workflow retry queued.",
        data=_svc(db, settings).retry_workflow(execution_id, spawn_background=True),
    )


@router.post(
    "/workflows/executions/{execution_id}/stages/{stage_id}/retry",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Retry Single Stage & Unblock Downstream Stages",
)
def retry_workflow_stage(
    execution_id: str,
    stage_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Stage retry queued.",
        data=_svc(db, settings).retry_stage(execution_id, stage_id, spawn_background=True),
    )


@router.post(
    "/workflows/executions/{execution_id}/stages/{stage_id}/skip",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Skip Optional Workflow Stage",
)
def skip_workflow_stage(
    execution_id: str,
    stage_id: str,
    payload: WorkflowStageSkipRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Optional workflow stage skipped.",
        data=_svc(db, settings).skip_stage(execution_id, stage_id, payload, spawn_background=True),
    )


@router.get(
    "/workflows/executions/{execution_id}/status",
    response_model=ApiResponse[WorkflowStatusSummaryResponse],
    summary="Get Compact Workflow Status Summary",
)
def get_workflow_status_summary(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowStatusSummaryResponse]:
    return ApiResponse[WorkflowStatusSummaryResponse](
        message="Workflow status retrieved.",
        data=_svc(db, settings).get_workflow_status(execution_id),
    )


@router.get(
    "/workflows/executions/{execution_id}/events",
    response_model=ApiResponse[list[WorkflowEventResponse]],
    summary="List Workflow Audit & Execution Events",
)
def list_workflow_events(
    execution_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[WorkflowEventResponse]]:
    return ApiResponse[list[WorkflowEventResponse]](
        message="Workflow events retrieved.",
        data=_svc(db, settings).list_workflow_events(execution_id, limit=limit),
    )


@router.get(
    "/workflows/executions/{execution_id}/stages",
    response_model=ApiResponse[list[WorkflowStageExecutionResponse]],
    summary="List Workflow Stage Executions",
)
def list_workflow_stages(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[WorkflowStageExecutionResponse]]:
    return ApiResponse[list[WorkflowStageExecutionResponse]](
        message="Workflow stages retrieved.",
        data=_svc(db, settings).list_workflow_stages(execution_id),
    )


@router.get(
    "/workflows/executions/{execution_id}/attempts",
    response_model=ApiResponse[list[WorkflowAttemptResponse]],
    summary="List Stage Execution Attempts & Failure Provenance",
)
def list_workflow_attempts(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[WorkflowAttemptResponse]]:
    return ApiResponse[list[WorkflowAttemptResponse]](
        message="Workflow stage attempts retrieved.",
        data=_svc(db, settings).list_workflow_attempts(execution_id),
    )


@router.get(
    "/workflows/executions/{execution_id}/recovery-triage",
    response_model=ApiResponse[dict[str, Any]],
    summary="Inspect Recovery Triage Plan for Workflow",
)
def get_workflow_recovery_triage(
    execution_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict[str, Any]]:
    plan = _svc(db, settings).get_recovery_triage(execution_id)
    return ApiResponse[dict[str, Any]](
        message="Recovery triage evaluated.",
        data=plan.to_dict(),
    )


@router.get(
    "/workflows/executions/{execution_id}/stream",
    summary="Stream Real-Time Workflow Updates via SSE",
)
async def stream_workflow_execution(
    execution_id: str,
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Server-Sent Events stream emitting live DB workflow state transitions."""
    factory = get_session_factory(settings.database_url)

    async def _event_generator():
        last_key = ""
        for _ in range(180):
            db = factory()
            try:
                svc = WorkflowService(db, settings)
                exec_resp = svc.get_workflow_execution(execution_id)
                payload_json = exec_resp.model_dump(mode="json")
                fingerprint = f"{exec_resp.status}:{exec_resp.progress_percent}:{exec_resp.updated_at.isoformat()}"
                if fingerprint != last_key:
                    last_key = fingerprint
                    yield f"event: workflow_update\ndata: {json.dumps(payload_json)}\n\n"
                if WorkflowState(exec_resp.status) in TERMINAL_WORKFLOW_STATES:
                    break
            finally:
                db.close()
            await asyncio.sleep(1.5)

    return StreamingResponse(_event_generator(), media_type="text/event-stream")


@router.get(
    "/workflows/approvals",
    response_model=ApiResponse[list[WorkflowApprovalResponse]],
    summary="List Pending Workflow Approvals",
)
def list_pending_approvals(
    project_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[WorkflowApprovalResponse]]:
    return ApiResponse[list[WorkflowApprovalResponse]](
        message="Pending approvals retrieved.",
        data=_svc(db, settings).list_pending_approvals(project_id=project_id),
    )


@router.post(
    "/workflows/approvals/{approval_id}/approve",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Explicitly Approve Pending Gate (or Confirm Prepared YouTube Publish)",
)
def approve_workflow_gate(
    approval_id: str,
    payload: WorkflowApprovalDecisionRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Approval recorded.",
        data=_svc(db, settings).decide_approval(
            approval_id,
            ApprovalDecisionType.APPROVE,
            payload,
            spawn_background=True,
        ),
    )


@router.post(
    "/workflows/approvals/{approval_id}/reject",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Reject Pending Gate",
)
def reject_workflow_gate(
    approval_id: str,
    payload: WorkflowApprovalDecisionRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Approval rejected.",
        data=_svc(db, settings).decide_approval(
            approval_id,
            ApprovalDecisionType.REJECT,
            payload,
            spawn_background=False,
        ),
    )


@router.post(
    "/workflows/approvals/{approval_id}/revision",
    response_model=ApiResponse[WorkflowExecutionResponse],
    summary="Request Revision for Pending Gate Stage",
)
def request_workflow_revision(
    approval_id: str,
    payload: WorkflowApprovalDecisionRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[WorkflowExecutionResponse]:
    return ApiResponse[WorkflowExecutionResponse](
        message="Revision requested.",
        data=_svc(db, settings).decide_approval(
            approval_id,
            ApprovalDecisionType.REVISION,
            payload,
            spawn_background=True,
        ),
    )


@router.get(
    "/workflows/monitoring/overview",
    response_model=ApiResponse[MonitoringOverviewResponse],
    summary="Get System-Wide Workflow Monitoring Overview",
)
def get_monitoring_overview(
    project_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[MonitoringOverviewResponse]:
    return ApiResponse[MonitoringOverviewResponse](
        message="Monitoring overview retrieved.",
        data=_svc(db, settings).get_monitoring_overview(project_id=project_id),
    )


@router.get(
    "/workflows/monitoring/resources",
    response_model=ApiResponse[MonitoringResourcesResponse],
    summary="Get Live GPU, Worker & Agent Monitoring Snapshot",
)
def get_monitoring_resources(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[MonitoringResourcesResponse]:
    return ApiResponse[MonitoringResourcesResponse](
        message="Resource monitor snapshot retrieved.",
        data=_svc(db, settings).get_monitoring_resources(),
    )
