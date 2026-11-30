"""Runtime connection, pairing, multi-GPU hardware inspection, and session schemas."""

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class RuntimeProvider(str, Enum):
    """Supported compute providers for GPU execution."""

    NONE = "none"
    COLAB = "colab"
    KAGGLE = "kaggle"
    LOCAL = "local"


class RuntimeConnectionState(str, Enum):
    """Connection states across pairing, active heartbeats, disconnection, revocation, and expiry."""

    NOT_CONNECTED = "not_connected"
    WAITING_FOR_PAIRING = "waiting_for_pairing"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    DISCONNECTED = "disconnected"
    REVOKED = "revoked"
    EXPIRED = "expired"
    ERROR = "error"


class GPUDeviceInfo(BaseModel):
    """Hardware metrics for a single GPU accelerator reported by a worker or local host."""

    index: int = Field(default=0, ge=0)
    name: str
    total_vram_mb: int | None = Field(default=None, ge=0)
    used_vram_mb: int | None = Field(default=None, ge=0)
    available_vram_mb: int | None = Field(default=None, ge=0)
    uuid: str | None = None
    compute_capability: str | None = None
    utilization_percent: float | None = Field(default=None, ge=0.0, le=100.0)


class WorkerHardwareInfo(BaseModel):
    """Multi-GPU and host telemetry submitted by a runtime worker."""

    gpus: list[GPUDeviceInfo] = Field(default_factory=list)
    gpu_count: int = Field(default=0, ge=0)
    cuda_available: bool = False
    cuda_version: str | None = None
    pytorch_version: str | None = None
    system_ram_total_mb: int | None = Field(default=None, ge=0)
    system_ram_available_mb: int | None = Field(default=None, ge=0)
    cpu_count: int | None = Field(default=None, ge=1)
    os: str | None = None
    python_version: str | None = None
    disk_total_mb: int | None = Field(default=None, ge=0)
    disk_available_mb: int | None = Field(default=None, ge=0)


class RuntimeSessionSummary(BaseModel):
    """Public summary of a runtime worker session (never exposes session tokens)."""

    session_id: str
    provider: RuntimeProvider
    status: RuntimeConnectionState
    worker_label: str
    connected_at: datetime
    last_heartbeat: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    disconnected_at: datetime | None = None
    duration_seconds: int = Field(default=0, ge=0)
    hardware: WorkerHardwareInfo = Field(default_factory=WorkerHardwareInfo)


class RuntimeStatus(BaseModel):
    """Honest runtime status contract returning real multi-GPU and session telemetry."""

    connected: bool = False
    provider: RuntimeProvider = RuntimeProvider.NONE
    runtime_status: RuntimeConnectionState = RuntimeConnectionState.NOT_CONNECTED
    runtime_url_configured: bool = False
    gpu_available: bool = False
    gpu_name: str | None = None
    gpu_memory_total_mb: int | None = Field(default=None, ge=0)
    gpu_memory_used_mb: int | None = Field(default=None, ge=0)
    system_ram_total_mb: int | None = Field(default=None, ge=0)
    system_ram_available_mb: int | None = Field(default=None, ge=0)
    disk_total_mb: int | None = Field(default=None, ge=0)
    disk_available_mb: int | None = Field(default=None, ge=0)
    last_successful_connection: datetime | None = None
    diagnostic_message: str
    supports_lifecycle_control: bool = False
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Phase 4 multi-GPU & remote worker session telemetry
    active_session_id: str | None = None
    active_worker_label: str | None = None
    last_heartbeat: datetime | None = None
    session_expires_at: datetime | None = None
    session_duration_seconds: int | None = Field(default=None, ge=0)
    gpu_count: int = Field(default=0, ge=0)
    gpus: list[GPUDeviceInfo] = Field(default_factory=list)
    cuda_available: bool = False
    cuda_version: str | None = None
    pytorch_version: str | None = None
    active_sessions: list[RuntimeSessionSummary] = Field(default_factory=list)
    waiting_pairing_count: int = Field(default=0, ge=0)
    heartbeat_interval_seconds: int = Field(default=15, ge=3)


class RuntimePairRequest(BaseModel):
    """Request to generate a short-lived single-use pairing token."""

    provider: RuntimeProvider
    worker_label: str | None = Field(default=None, max_length=80)


class RuntimePairResponse(BaseModel):
    """One-time pairing token response returned to the studio UI."""

    token_id: str
    token_prefix: str
    pairing_token: str
    provider: RuntimeProvider
    worker_label: str | None = None
    created_at: datetime
    expires_at: datetime
    ttl_seconds: int
    heartbeat_interval_seconds: int


class RuntimeConnectRequest(BaseModel):
    """Worker request exchanging a one-time pairing token for a session credential."""

    pairing_token: str = Field(..., min_length=8, max_length=256)
    provider: RuntimeProvider | None = None
    worker_label: str | None = Field(default=None, max_length=80)
    worker_instance_id: str | None = Field(default=None, max_length=64)
    hardware: WorkerHardwareInfo = Field(default_factory=WorkerHardwareInfo)


class RuntimeConnectResponse(BaseModel):
    """Short-lived session credential issued once to an authenticated worker."""

    session_id: str
    session_token: str
    provider: RuntimeProvider
    worker_label: str
    connected_at: datetime
    expires_at: datetime
    heartbeat_interval_seconds: int


class RuntimeHeartbeatRequest(BaseModel):
    """Authenticated heartbeat payload carrying live worker hardware metrics."""

    session_id: str | None = Field(default=None, max_length=64)
    hardware: WorkerHardwareInfo = Field(default_factory=WorkerHardwareInfo)


class RuntimeHeartbeatResponse(BaseModel):
    """Backend acknowledgement for a worker heartbeat."""

    session_id: str
    status: RuntimeConnectionState
    last_heartbeat: datetime
    expires_at: datetime
    server_time: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RuntimeDisconnectRequest(BaseModel):
    """Optional session_id confirmation on graceful worker disconnect."""

    session_id: str | None = Field(default=None, max_length=64)


class RuntimeDisconnectResponse(BaseModel):
    """Confirmation of graceful worker disconnection."""

    session_id: str
    status: RuntimeConnectionState
    disconnected_at: datetime


class RuntimeRevokeRequest(BaseModel):
    """Request to revoke one session, all sessions for a provider, or all active sessions."""

    session_id: str | None = Field(default=None, max_length=64)
    provider: RuntimeProvider | None = None
    revoke_all: bool = False


class RuntimeRevokeResponse(BaseModel):
    """Result of revoking one or more runtime sessions."""

    revoked_session_ids: list[str]
    revoked_count: int
    status: RuntimeConnectionState
    revoked_at: datetime


class RuntimeTestConnectionRequest(BaseModel):
    """Input payload for POST /api/v1/runtime/test-connection."""

    connection_url: str = Field(..., min_length=1, max_length=512)
    provider: RuntimeProvider | None = None


class RuntimeTestConnectionResponse(BaseModel):
    """Diagnostic result of probing an external runtime endpoint."""

    reachable: bool
    provider: RuntimeProvider
    normalized_url: str
    http_status: int | None = None
    latency_ms: float | None = Field(default=None, ge=0.0)
    diagnostic_message: str
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
