"""Canonical schemas, enums, and dataclasses for Phase 11 Workflow Orchestration Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StageType(str, Enum):
    """Canonical orchestrated pipeline stages across Phases 7-10."""

    SCRIPT = "script"
    VOICE = "voice"
    VISUAL = "visual"
    EDITOR = "editor"
    THUMBNAIL = "thumbnail"
    YOUTUBE_METADATA = "youtube_metadata"
    YOUTUBE_PUBLISH = "youtube_publish"


STAGE_AGENT_MAP: dict[StageType, str] = {
    StageType.SCRIPT: "script_agent",
    StageType.VOICE: "voice_agent",
    StageType.VISUAL: "visual_generation_agent",
    StageType.EDITOR: "video_editor_agent",
    StageType.THUMBNAIL: "thumbnail_agent",
    StageType.YOUTUBE_METADATA: "youtube_uploader_agent",
    StageType.YOUTUBE_PUBLISH: "youtube_uploader_agent",
}

STAGE_TO_PROJECT_STAGE: dict[StageType, str] = {
    StageType.SCRIPT: "Script",
    StageType.VOICE: "Voice",
    StageType.VISUAL: "Visual generation",
    StageType.EDITOR: "Video editing",
    StageType.THUMBNAIL: "Thumbnail",
    StageType.YOUTUBE_METADATA: "Export",
    StageType.YOUTUBE_PUBLISH: "Export",
}


class WorkflowState(str, Enum):
    """Strict workflow execution lifecycle states."""

    DRAFT = "DRAFT"
    VALIDATING = "VALIDATING"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSE_REQUESTED = "PAUSE_REQUESTED"
    PAUSED = "PAUSED"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    RECOVERING = "RECOVERING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"


class StageState(str, Enum):
    """Strict per-stage execution lifecycle states."""

    PENDING = "PENDING"
    BLOCKED = "BLOCKED"
    READY = "READY"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    RETRYING = "RETRYING"
    CANCELLED = "CANCELLED"


class FailureCategory(str, Enum):
    """Standardized orchestration failure taxonomy."""

    TRANSIENT_NETWORK_ERROR = "transient_network_error"
    RUNTIME_DISCONNECT = "runtime_disconnect"
    GPU_OOM = "gpu_oom"
    MODEL_LOAD_FAILURE = "model_load_failure"
    MISSING_DEPENDENCY = "missing_dependency"
    VALIDATION_ERROR = "validation_error"
    FFMPEG_RENDER_ERROR = "ffmpeg_render_error"
    STORAGE_ERROR = "storage_error"
    YOUTUBE_AUTH_ERROR = "youtube_auth_error"
    YOUTUBE_QUOTA_ERROR = "youtube_quota_error"
    USER_REJECTED_APPROVAL = "user_rejected_approval"
    UNKNOWN_ERROR = "unknown_error"


class ProgressSource(str, Enum):
    """Honest provenance label for progress metrics."""

    REAL = "real"
    STAGE_BASED = "stage_based"
    INDETERMINATE = "indeterminate"


class ApprovalDecisionType(str, Enum):
    """Human approval actions for gated stages."""

    APPROVE = "approve"
    REJECT = "reject"
    REVISION = "revision"


TERMINAL_WORKFLOW_STATES: frozenset[WorkflowState] = frozenset(
    {
        WorkflowState.COMPLETED,
        WorkflowState.FAILED,
        WorkflowState.CANCELLED,
    }
)

ACTIVE_WORKFLOW_STATES: frozenset[WorkflowState] = frozenset(
    {
        WorkflowState.VALIDATING,
        WorkflowState.QUEUED,
        WorkflowState.RUNNING,
        WorkflowState.PAUSE_REQUESTED,
        WorkflowState.WAITING_FOR_APPROVAL,
        WorkflowState.RECOVERING,
        WorkflowState.CANCEL_REQUESTED,
    }
)

TERMINAL_STAGE_STATES: frozenset[StageState] = frozenset(
    {
        StageState.COMPLETED,
        StageState.FAILED,
        StageState.SKIPPED,
        StageState.CANCELLED,
    }
)


@dataclass
class RetryPolicy:
    """Retry configuration for a workflow stage."""

    max_retries: int = 2
    initial_backoff_seconds: float = 2.0
    backoff_multiplier: float = 2.0
    max_backoff_seconds: float = 60.0
    retryable_categories: tuple[str, ...] = (
        FailureCategory.TRANSIENT_NETWORK_ERROR.value,
        FailureCategory.RUNTIME_DISCONNECT.value,
        FailureCategory.GPU_OOM.value,
        FailureCategory.MODEL_LOAD_FAILURE.value,
        FailureCategory.YOUTUBE_QUOTA_ERROR.value,
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_retries": int(self.max_retries),
            "initial_backoff_seconds": float(self.initial_backoff_seconds),
            "backoff_multiplier": float(self.backoff_multiplier),
            "max_backoff_seconds": float(self.max_backoff_seconds),
            "retryable_categories": list(self.retryable_categories),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "RetryPolicy":
        if not raw:
            return cls()
        cats = raw.get("retryable_categories")
        return cls(
            max_retries=max(0, min(10, int(raw.get("max_retries", 2)))),
            initial_backoff_seconds=max(0.0, float(raw.get("initial_backoff_seconds", 2.0))),
            backoff_multiplier=max(1.0, float(raw.get("backoff_multiplier", 2.0))),
            max_backoff_seconds=max(1.0, float(raw.get("max_backoff_seconds", 60.0))),
            retryable_categories=tuple(cats) if isinstance(cats, (list, tuple)) else cls.retryable_categories,
        )


@dataclass
class StageSpec:
    """Declarative configuration for a single orchestrated stage in a workflow."""

    stage_type: StageType
    display_name: str
    agent_id: str
    dependencies: list[str] = field(default_factory=list)
    enabled: bool = True
    optional: bool = False
    requires_gpu: bool = False
    estimated_vram_mb: int = 0
    approval_required: bool = False
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    config: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage_type": self.stage_type.value,
            "display_name": self.display_name,
            "agent_id": self.agent_id,
            "dependencies": list(self.dependencies),
            "enabled": bool(self.enabled),
            "optional": bool(self.optional),
            "requires_gpu": bool(self.requires_gpu),
            "estimated_vram_mb": int(self.estimated_vram_mb),
            "approval_required": bool(self.approval_required),
            "retry_policy": self.retry_policy.to_dict(),
            "config": dict(self.config),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "StageSpec":
        st = StageType(str(raw["stage_type"]))
        return cls(
            stage_type=st,
            display_name=str(raw.get("display_name") or st.value.replace("_", " ").title()),
            agent_id=str(raw.get("agent_id") or STAGE_AGENT_MAP[st]),
            dependencies=[str(d) for d in raw.get("dependencies", [])],
            enabled=bool(raw.get("enabled", True)),
            optional=bool(raw.get("optional", False)),
            requires_gpu=bool(raw.get("requires_gpu", False)),
            estimated_vram_mb=max(0, int(raw.get("estimated_vram_mb", 0))),
            approval_required=bool(raw.get("approval_required", st == StageType.YOUTUBE_PUBLISH)),
            retry_policy=RetryPolicy.from_dict(raw.get("retry_policy")),
            config=dict(raw.get("config") or {}),
        )


@dataclass
class WorkflowDefinitionSpec:
    """Complete declarative DAG specification for an orchestration workflow."""

    template_key: str
    name: str
    description: str
    stages: list[StageSpec]
    max_parallel_tasks: int = 2
    stop_on_failure: bool = True
    auto_checkpoint_between_stages: bool = True
    allow_stage_skip: bool = True
    version: int = 1

    def active_stages(self) -> list[StageSpec]:
        return [s for s in self.stages if s.enabled]

    def stage_map(self) -> dict[str, StageSpec]:
        return {s.stage_type.value: s for s in self.stages}

    def to_dict(self) -> dict[str, Any]:
        return {
            "template_key": self.template_key,
            "name": self.name,
            "description": self.description,
            "stages": [s.to_dict() for s in self.stages],
            "max_parallel_tasks": int(self.max_parallel_tasks),
            "stop_on_failure": bool(self.stop_on_failure),
            "auto_checkpoint_between_stages": bool(self.auto_checkpoint_between_stages),
            "allow_stage_skip": bool(self.allow_stage_skip),
            "version": int(self.version),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "WorkflowDefinitionSpec":
        return cls(
            template_key=str(raw.get("template_key") or "custom"),
            name=str(raw.get("name") or "Custom Workflow"),
            description=str(raw.get("description") or ""),
            stages=[StageSpec.from_dict(s) for s in raw.get("stages", [])],
            max_parallel_tasks=max(1, min(4, int(raw.get("max_parallel_tasks", 2)))),
            stop_on_failure=bool(raw.get("stop_on_failure", True)),
            auto_checkpoint_between_stages=bool(raw.get("auto_checkpoint_between_stages", True)),
            allow_stage_skip=bool(raw.get("allow_stage_skip", True)),
            version=max(1, int(raw.get("version", 1))),
        )


@dataclass
class ExecutionBatch:
    """A topological wave of independent stages eligible for parallel scheduling."""

    batch_index: int
    stages: list[str]
    parallelizable: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_index": self.batch_index,
            "stages": list(self.stages),
            "parallelizable": self.parallelizable,
        }


@dataclass
class ExecutionPlan:
    """Validated DAG execution plan with topological batches."""

    template_key: str
    ordered_stages: list[str]
    batches: list[ExecutionBatch]
    dependencies: dict[str, list[str]]
    estimated_peak_vram_mb: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "template_key": self.template_key,
            "ordered_stages": list(self.ordered_stages),
            "batches": [b.to_dict() for b in self.batches],
            "dependencies": {k: list(v) for k, v in self.dependencies.items()},
            "estimated_peak_vram_mb": self.estimated_peak_vram_mb,
        }


@dataclass
class WorkflowValidationIssue:
    severity: str  # "error" | "warning"
    code: str
    message: str
    stage_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "stage_type": self.stage_type,
        }


@dataclass
class WorkflowValidationResult:
    valid: bool
    issues: list[WorkflowValidationIssue] = field(default_factory=list)
    plan: ExecutionPlan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "issues": [i.to_dict() for i in self.issues],
            "plan": self.plan.to_dict() if self.plan else None,
        }


@dataclass
class ResourceAllocationDecision:
    """Decision from the resource-aware GPU/runtime scheduler."""

    allowed: bool
    execution_target: str  # "local" | "worker" | "cpu"
    reason: str
    runtime_session_id: str | None = None
    assigned_gpu_index: int | None = None
    max_concurrent_gpu_stages: int = 1
    free_vram_mb: int | None = None
    model_cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "execution_target": self.execution_target,
            "reason": self.reason,
            "runtime_session_id": self.runtime_session_id,
            "assigned_gpu_index": self.assigned_gpu_index,
            "max_concurrent_gpu_stages": self.max_concurrent_gpu_stages,
            "free_vram_mb": self.free_vram_mb,
            "model_cached": self.model_cached,
        }


@dataclass
class StageExecutionOutcome:
    """Normalized result produced by a stage adapter."""

    success: bool
    stage_type: StageType
    progress_percent: float = 100.0
    progress_source: ProgressSource = ProgressSource.STAGE_BASED
    output_summary: dict[str, Any] = field(default_factory=dict)
    artifact_ids: list[str] = field(default_factory=list)
    waiting_for_approval: bool = False
    approval_summary: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    failure_category: FailureCategory | None = None
    retryable: bool = False
    runtime_session_id: str | None = None


@dataclass
class WorkflowEventPayload:
    """Structured workflow audit event."""

    event_type: str
    message: str
    severity: str = "info"  # "info" | "warning" | "error" | "success"
    stage_type: str | None = None
    stage_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class RecoveryTriagePlan:
    """Recovery guidance computed for an interrupted workflow execution."""

    workflow_id: str
    recoverable: bool
    preserved_completed_stages: list[str]
    interrupted_stages: list[str]
    pending_stages: list[str]
    blocked_stages: list[str]
    requires_explicit_reconfirmation: bool
    recommended_next_state: WorkflowState
    diagnostic_message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "recoverable": self.recoverable,
            "preserved_completed_stages": list(self.preserved_completed_stages),
            "interrupted_stages": list(self.interrupted_stages),
            "pending_stages": list(self.pending_stages),
            "blocked_stages": list(self.blocked_stages),
            "requires_explicit_reconfirmation": self.requires_explicit_reconfirmation,
            "recommended_next_state": self.recommended_next_state.value,
            "diagnostic_message": self.diagnostic_message,
        }
