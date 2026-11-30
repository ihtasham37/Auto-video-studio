"""Pydantic schemas for Phase 11 Workflow Orchestration & Monitoring API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RetryPolicySchema(BaseModel):
    max_retries: int = Field(default=2, ge=0, le=10)
    initial_backoff_seconds: float = Field(default=2.0, ge=0.0, le=300.0)
    backoff_multiplier: float = Field(default=2.0, ge=1.0, le=10.0)
    max_backoff_seconds: float = Field(default=60.0, ge=1.0, le=3600.0)
    retryable_categories: list[str] = Field(default_factory=list)


class WorkflowStageConfigSchema(BaseModel):
    stage_type: str
    display_name: str
    agent_id: str
    dependencies: list[str] = Field(default_factory=list)
    enabled: bool = True
    optional: bool = False
    requires_gpu: bool = False
    estimated_vram_mb: int = Field(default=0, ge=0)
    approval_required: bool = False
    retry_policy: RetryPolicySchema = Field(default_factory=RetryPolicySchema)
    config: dict[str, Any] = Field(default_factory=dict)


class WorkflowTemplateResponse(BaseModel):
    template_key: str
    name: str
    description: str
    max_parallel_tasks: int
    stop_on_failure: bool
    auto_checkpoint_between_stages: bool
    allow_stage_skip: bool
    stages: list[WorkflowStageConfigSchema]


class ExecutionBatchResponse(BaseModel):
    batch_index: int
    stages: list[str]
    parallelizable: bool


class ExecutionPlanResponse(BaseModel):
    template_key: str
    ordered_stages: list[str]
    batches: list[ExecutionBatchResponse]
    dependencies: dict[str, list[str]]
    estimated_peak_vram_mb: int


class WorkflowValidationIssueResponse(BaseModel):
    severity: str
    code: str
    message: str
    stage_type: str | None = None


class WorkflowValidationResponse(BaseModel):
    valid: bool
    issues: list[WorkflowValidationIssueResponse]
    plan: ExecutionPlanResponse | None = None
    project_readiness: dict[str, bool] | None = None


class WorkflowDefinitionCreateRequest(BaseModel):
    project_id: str | None = None
    name: str = Field(..., min_length=2, max_length=160)
    description: str = Field(default="", max_length=2000)
    template_key: str = Field(default="complete_production", min_length=2, max_length=64)
    enabled_stages: list[str] | None = None
    approval_stages: list[str] | None = None
    stage_configs: dict[str, dict[str, Any]] | None = None
    stage_retries: dict[str, int] | None = None
    max_parallel_tasks: int | None = Field(default=None, ge=1, le=4)
    stop_on_failure: bool | None = None
    auto_checkpoint_between_stages: bool | None = None
    include_youtube_publish: bool | None = None
    change_note: str = Field(default="Initial workflow configuration", max_length=255)


class WorkflowDefinitionResponse(BaseModel):
    definition_id: str
    project_id: str | None = None
    name: str
    description: str
    template_key: str
    is_builtin: bool
    current_version: int
    max_parallel_tasks: int
    stop_on_failure: bool
    auto_checkpoint_between_stages: bool
    definition_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class WorkflowValidateRequest(BaseModel):
    definition_id: str | None = None
    template_key: str = Field(default="complete_production")
    name: str | None = None
    enabled_stages: list[str] | None = None
    approval_stages: list[str] | None = None
    stage_configs: dict[str, dict[str, Any]] | None = None
    stage_retries: dict[str, int] | None = None
    max_parallel_tasks: int | None = Field(default=None, ge=1, le=4)
    stop_on_failure: bool | None = None
    auto_checkpoint_between_stages: bool | None = None
    include_youtube_publish: bool | None = None


class WorkflowStartRequest(BaseModel):
    definition_id: str | None = None
    template_key: str = Field(default="complete_production")
    name: str | None = None
    enabled_stages: list[str] | None = None
    approval_stages: list[str] | None = None
    stage_configs: dict[str, dict[str, Any]] | None = None
    stage_retries: dict[str, int] | None = None
    max_parallel_tasks: int | None = Field(default=None, ge=1, le=4)
    stop_on_failure: bool | None = None
    auto_checkpoint_between_stages: bool | None = None
    include_youtube_publish: bool | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)
    dry_run_only: bool = False


class WorkflowStageExecutionResponse(BaseModel):
    stage_id: str
    workflow_id: str
    project_id: str
    stage_type: str
    display_name: str
    agent_id: str
    stage_order: int
    batch_index: int
    status: str
    optional: bool
    requires_gpu: bool
    estimated_vram_mb: int
    approval_required: bool
    progress_percent: float
    progress_source: str
    retry_count: int
    max_retries: int
    stage_config: dict[str, Any]
    output_summary: dict[str, Any]
    artifact_ids: list[str]
    linked_job_id: str | None = None
    runtime_session_id: str | None = None
    error_category: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime


class WorkflowApprovalResponse(BaseModel):
    approval_id: str
    workflow_id: str
    stage_id: str
    project_id: str
    stage_type: str
    status: str
    prompt_message: str
    artifact_snapshot: dict[str, Any]
    decision_notes: str | None = None
    decided_by: str | None = None
    requested_at: datetime
    decided_at: datetime | None = None


class WorkflowApprovalDecisionRequest(BaseModel):
    notes: str = Field(default="", max_length=2000)
    decided_by: str = Field(default="studio_operator", max_length=120)
    connection_id: str | None = None
    privacy_status: str | None = None


class WorkflowEventResponse(BaseModel):
    event_id: str
    workflow_id: str
    project_id: str
    stage_id: str | None = None
    stage_type: str | None = None
    event_type: str
    severity: str
    message: str
    metadata: dict[str, Any]
    created_at: datetime


class WorkflowAttemptResponse(BaseModel):
    attempt_id: str
    workflow_id: str
    stage_id: str
    stage_type: str
    attempt_number: int
    status: str
    execution_target: str
    runtime_session_id: str | None = None
    gpu_index: int | None = None
    failure_category: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class WorkflowDependencyEdgeResponse(BaseModel):
    stage_type: str
    depends_on_stage_type: str


class WorkflowCheckpointRefResponse(BaseModel):
    ref_id: str
    checkpoint_id: str
    stage_type: str | None = None
    workflow_state: str
    created_at: datetime


class WorkflowExecutionResponse(BaseModel):
    workflow_id: str
    project_id: str
    definition_id: str | None = None
    template_key: str
    name: str
    status: str
    progress_percent: float
    progress_source: str
    current_stage_type: str | None = None
    max_parallel_tasks: int
    stop_on_failure: bool
    auto_checkpoint_between_stages: bool
    pause_requested: bool
    cancel_requested: bool
    runtime_session_id: str | None = None
    execution_plan: dict[str, Any]
    resource_snapshot: dict[str, Any]
    error_category: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    paused_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    stages: list[WorkflowStageExecutionResponse] = Field(default_factory=list)
    dependencies: list[WorkflowDependencyEdgeResponse] = Field(default_factory=list)
    approvals: list[WorkflowApprovalResponse] = Field(default_factory=list)
    checkpoint_refs: list[WorkflowCheckpointRefResponse] = Field(default_factory=list)


class WorkflowStatusSummaryResponse(BaseModel):
    workflow_id: str
    project_id: str
    status: str
    progress_percent: float
    progress_source: str
    current_stage_type: str | None = None
    completed_stages: int
    total_stages: int
    running_stages: int
    waiting_approval_count: int
    failed_stages: int
    pause_requested: bool
    cancel_requested: bool
    updated_at: datetime


class WorkflowStageSkipRequest(BaseModel):
    reason: str = Field(default="Skipped by operator", max_length=500)


class MonitoringOverviewResponse(BaseModel):
    total_workflows: int
    active_workflows: int
    waiting_approval_workflows: int
    failed_workflows: int
    completed_workflows: int
    paused_workflows: int
    runtime_connected: bool
    runtime_session_id: str | None = None
    recent_executions: list[WorkflowExecutionResponse]
    pending_approvals: list[WorkflowApprovalResponse]


class MonitoringResourcesResponse(BaseModel):
    runtime_connected: bool
    runtime_type: str | None = None
    runtime_session_id: str | None = None
    gpu_count: int
    devices: list[dict[str, Any]]
    active_reservations: list[dict[str, Any]]
    cached_models_count: int
    loaded_models_count: int
    agents: list[dict[str, Any]]
