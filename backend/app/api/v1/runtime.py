"""Runtime status, pairing, worker heartbeat, and connection endpoints under /api/v1/runtime."""

from fastapi import APIRouter, Depends, Header, Query, Request

from app.core.config import Settings, get_settings
from app.schemas.common import ApiResponse
from app.schemas.runtime import (
    RuntimeConnectRequest,
    RuntimeConnectResponse,
    RuntimeDisconnectRequest,
    RuntimeDisconnectResponse,
    RuntimeHeartbeatRequest,
    RuntimeHeartbeatResponse,
    RuntimePairRequest,
    RuntimePairResponse,
    RuntimeProvider,
    RuntimeRevokeRequest,
    RuntimeRevokeResponse,
    RuntimeStatus,
    RuntimeTestConnectionRequest,
    RuntimeTestConnectionResponse,
)
from app.services.runtime_service import RuntimeService

router = APIRouter(prefix="/runtime", tags=["Runtime"])


def _client_key(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


@router.get(
    "/status",
    response_model=ApiResponse[RuntimeStatus],
    summary="Get GPU Runtime Connection Status",
)
async def get_runtime_status(
    provider: RuntimeProvider | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RuntimeStatus]:
    """Return real GPU runtime connection status, sessions, and multi-GPU telemetry."""
    service = RuntimeService(settings)
    return ApiResponse[RuntimeStatus](
        message="Runtime status retrieved.",
        data=service.get_runtime_status(provider_filter=provider),
    )


@router.post(
    "/pair",
    response_model=ApiResponse[RuntimePairResponse],
    summary="Generate One-Time Runtime Pairing Token",
)
async def pair_runtime(
    payload: RuntimePairRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RuntimePairResponse]:
    """Generate a short-lived, single-use pairing token for a Colab or Kaggle worker."""
    service = RuntimeService(settings)
    result = service.create_pairing_token(payload, client_key=_client_key(request))
    return ApiResponse[RuntimePairResponse](
        message="Single-use pairing token generated. Copy it now; it is shown only once.",
        data=result,
    )


@router.post(
    "/connect",
    response_model=ApiResponse[RuntimeConnectResponse],
    summary="Exchange Pairing Token for Worker Session Credential",
)
async def connect_runtime_worker(
    payload: RuntimeConnectRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RuntimeConnectResponse]:
    """Authenticate a remote GPU worker using a single-use pairing token."""
    service = RuntimeService(settings)
    result = service.connect_worker(payload, client_key=_client_key(request))
    return ApiResponse[RuntimeConnectResponse](
        message="Runtime worker authenticated.",
        data=result,
    )


@router.post(
    "/heartbeat",
    response_model=ApiResponse[RuntimeHeartbeatResponse],
    summary="Submit Authenticated Worker Heartbeat",
)
async def worker_heartbeat(
    payload: RuntimeHeartbeatRequest,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RuntimeHeartbeatResponse]:
    """Record an authenticated worker heartbeat and refresh live GPU telemetry."""
    service = RuntimeService(settings)
    session = service.authenticate_worker_bearer(
        authorization,
        expected_session_id=payload.session_id,
    )
    result = service.record_heartbeat(session, payload)
    return ApiResponse[RuntimeHeartbeatResponse](
        message="Heartbeat acknowledged.",
        data=result,
    )


@router.post(
    "/disconnect",
    response_model=ApiResponse[RuntimeDisconnectResponse],
    summary="Gracefully Disconnect Worker Session",
)
async def disconnect_runtime_worker(
    payload: RuntimeDisconnectRequest | None = None,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RuntimeDisconnectResponse]:
    """Gracefully mark an authenticated worker session as disconnected."""
    service = RuntimeService(settings)
    req_payload = payload or RuntimeDisconnectRequest()
    session = service.authenticate_worker_bearer(
        authorization,
        expected_session_id=req_payload.session_id,
    )
    result = service.disconnect_worker(session, req_payload)
    return ApiResponse[RuntimeDisconnectResponse](
        message="Runtime worker disconnected.",
        data=result,
    )


@router.post(
    "/revoke",
    response_model=ApiResponse[RuntimeRevokeResponse],
    summary="Revoke Active Runtime Session(s)",
)
async def revoke_runtime_session(
    payload: RuntimeRevokeRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RuntimeRevokeResponse]:
    """Immediately revoke one or more worker sessions from the studio control plane."""
    service = RuntimeService(settings)
    result = service.revoke_sessions(payload)
    return ApiResponse[RuntimeRevokeResponse](
        message="Runtime session revocation applied.",
        data=result,
    )


@router.post(
    "/test-connection",
    response_model=ApiResponse[RuntimeTestConnectionResponse],
    summary="Test External Runtime Connection",
)
async def test_runtime_connection(
    payload: RuntimeTestConnectionRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[RuntimeTestConnectionResponse]:
    """Validate URL, enforce SSRF checks, and probe an external runtime endpoint."""
    service = RuntimeService(settings)
    result = await service.test_connection(payload)
    return ApiResponse[RuntimeTestConnectionResponse](
        message="Runtime connection test completed.",
        data=result,
    )
