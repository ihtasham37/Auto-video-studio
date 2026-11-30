"""Runtime status, pairing, worker authentication, heartbeat, and session management service."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import status

from app.core.config import REPO_ROOT, Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.core.security import (
    SlidingWindowRateLimiter,
    extract_bearer_token,
    generate_pairing_token,
    generate_session_token,
    hash_secret_token,
    validate_external_runtime_url,
)
from app.runtime.adapter import BaseRuntimeProvider, get_runtime_provider
from app.schemas.runtime import (
    RuntimeConnectionState,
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
    RuntimeSessionSummary,
    RuntimeStatus,
    RuntimeTestConnectionRequest,
    RuntimeTestConnectionResponse,
    WorkerHardwareInfo,
)
from storage.runtime_store import RuntimeSessionStore

logger = get_logger("docustudio.runtime_service")

_last_successful_connection: datetime | None = None
_STORE_CACHE: dict[Path, RuntimeSessionStore] = {}
_PAIR_RATE_LIMITER = SlidingWindowRateLimiter()
_CONNECT_RATE_LIMITER = SlidingWindowRateLimiter()
_RECONCILED_DISCONNECT_SESSIONS: set[str] = set()


def get_runtime_store(settings: Settings) -> RuntimeSessionStore:
    """Return a cached, thread-safe RuntimeSessionStore for the configured directory."""
    raw_dir = Path(settings.runtime_state_dir)
    resolved = raw_dir if raw_dir.is_absolute() else (REPO_ROOT / raw_dir).resolve()
    store = _STORE_CACHE.get(resolved)
    if store is None:
        store = RuntimeSessionStore(resolved)
        _STORE_CACHE[resolved] = store
    return store


def reset_runtime_rate_limiters() -> None:
    """Reset in-memory rate limiters (primarily for deterministic testing)."""
    _PAIR_RATE_LIMITER.reset()
    _CONNECT_RATE_LIMITER.reset()


def _parse_iso(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _to_session_summary(record: dict[str, Any], now: datetime) -> RuntimeSessionSummary:
    connected_at = _parse_iso(record.get("connected_at"))
    last_hb = _parse_iso(record.get("last_heartbeat"))
    expires_at = _parse_iso(record.get("expires_at"))
    revoked_at = _parse_iso(record["revoked_at"]) if record.get("revoked_at") else None
    disconnected_at = (
        _parse_iso(record["disconnected_at"]) if record.get("disconnected_at") else None
    )
    end_ref = revoked_at or disconnected_at or (expires_at if now >= expires_at else now)
    duration_seconds = max(0, int((end_ref - connected_at).total_seconds()))

    hardware_raw = record.get("hardware") or {}
    hardware = WorkerHardwareInfo.model_validate(hardware_raw)

    return RuntimeSessionSummary(
        session_id=str(record["session_id"]),
        provider=RuntimeProvider(record["provider"]),
        status=RuntimeConnectionState(record["status"]),
        worker_label=str(record.get("worker_label") or record["provider"]),
        connected_at=connected_at,
        last_heartbeat=last_hb,
        expires_at=expires_at,
        revoked_at=revoked_at,
        disconnected_at=disconnected_at,
        duration_seconds=duration_seconds,
        hardware=hardware,
    )


class RuntimeService:
    """Coordinates runtime providers, cryptographic worker pairing, heartbeats, and probes."""

    def __init__(
        self,
        settings: Settings,
        provider: BaseRuntimeProvider | None = None,
        store: RuntimeSessionStore | None = None,
    ) -> None:
        self._settings = settings
        self._explicit_provider = provider
        self._store = store or get_runtime_store(settings)

    def create_pairing_token(
        self,
        payload: RuntimePairRequest,
        *,
        client_key: str = "global",
    ) -> RuntimePairResponse:
        _PAIR_RATE_LIMITER.check(
            f"pair:{client_key}",
            max_requests=self._settings.pairing_rate_limit_max_requests,
            window_seconds=self._settings.rate_limit_window_seconds,
        )

        if payload.provider == RuntimeProvider.NONE:
            raise AppException(
                message="Select Google Colab, Kaggle, or Local before generating a pairing token.",
                code="INVALID_PAIRING_PROVIDER",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        now = datetime.now(timezone.utc)
        ttl = self._settings.pairing_token_ttl_seconds
        expires_at = now + timedelta(seconds=ttl)
        raw_token, token_prefix = generate_pairing_token()
        token_hash = hash_secret_token(raw_token, pepper=self._settings.token_pepper)
        token_id = f"pair_{uuid.uuid4().hex[:12]}"

        self._store.create_pairing_record(
            token_id=token_id,
            token_prefix=token_prefix,
            token_hash=token_hash,
            provider=payload.provider.value,
            worker_label=payload.worker_label,
            created_at=now,
            expires_at=expires_at,
        )

        logger.info(
            "Generated single-use runtime pairing token",
            extra={
                "extra_data": {
                    "token_id": token_id,
                    "token_prefix": token_prefix,
                    "provider": payload.provider.value,
                    "ttl_seconds": ttl,
                }
            },
        )

        return RuntimePairResponse(
            token_id=token_id,
            token_prefix=token_prefix,
            pairing_token=raw_token,
            provider=payload.provider,
            worker_label=payload.worker_label,
            created_at=now,
            expires_at=expires_at,
            ttl_seconds=ttl,
            heartbeat_interval_seconds=self._settings.runtime_heartbeat_interval_seconds,
        )

    def connect_worker(
        self,
        payload: RuntimeConnectRequest,
        *,
        client_key: str = "global",
    ) -> RuntimeConnectResponse:
        global _last_successful_connection

        _CONNECT_RATE_LIMITER.check(
            f"connect:{client_key}",
            max_requests=self._settings.connect_rate_limit_max_requests,
            window_seconds=self._settings.rate_limit_window_seconds,
        )

        now = datetime.now(timezone.utc)
        outcome, pairing_record = self._store.consume_pairing_token(
            raw_token=payload.pairing_token.strip(),
            hash_fn=lambda tok: hash_secret_token(tok, pepper=self._settings.token_pepper),
            now=now,
        )

        if outcome == "INVALID_PAIRING_TOKEN" or pairing_record is None:
            raise AppException(
                message="Invalid pairing token.",
                code="INVALID_PAIRING_TOKEN",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        if outcome == "PAIRING_TOKEN_USED":
            raise AppException(
                message="Pairing token has already been used. Generate a new pairing token.",
                code="PAIRING_TOKEN_USED",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        if outcome == "PAIRING_TOKEN_EXPIRED":
            raise AppException(
                message="Pairing token has expired. Generate a new pairing token.",
                code="PAIRING_TOKEN_EXPIRED",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        expected_provider = RuntimeProvider(pairing_record["provider"])
        resolved_provider = payload.provider or expected_provider
        if resolved_provider != expected_provider:
            raise AppException(
                message=(
                    f"Pairing token was issued for '{expected_provider.value}', "
                    f"not '{resolved_provider.value}'."
                ),
                code="PROVIDER_MISMATCH",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        session_id = f"sess_{uuid.uuid4().hex[:16]}"
        raw_session_token = generate_session_token()
        session_token_hash = hash_secret_token(
            raw_session_token, pepper=self._settings.token_pepper
        )
        session_expires_at = now + timedelta(seconds=self._settings.runtime_session_ttl_seconds)
        worker_label = (
            (payload.worker_label or "").strip()
            or pairing_record.get("worker_label")
            or f"{resolved_provider.value}-worker"
        )

        self._store.create_session(
            session_id=session_id,
            session_token_hash=session_token_hash,
            provider=resolved_provider.value,
            worker_label=worker_label,
            worker_instance_id=payload.worker_instance_id,
            connected_at=now,
            expires_at=session_expires_at,
            hardware=payload.hardware.model_dump(mode="json"),
        )
        self._store.attach_session_to_pairing(str(pairing_record["token_id"]), session_id)
        _last_successful_connection = now

        logger.info(
            "Authenticated remote GPU worker session",
            extra={
                "extra_data": {
                    "session_id": session_id,
                    "provider": resolved_provider.value,
                    "gpu_count": payload.hardware.gpu_count,
                }
            },
        )

        return RuntimeConnectResponse(
            session_id=session_id,
            session_token=raw_session_token,
            provider=resolved_provider,
            worker_label=worker_label,
            connected_at=now,
            expires_at=session_expires_at,
            heartbeat_interval_seconds=self._settings.runtime_heartbeat_interval_seconds,
        )

    def authenticate_worker_bearer(
        self,
        authorization_header: str | None,
        *,
        expected_session_id: str | None = None,
    ) -> dict[str, Any]:
        raw_token = extract_bearer_token(authorization_header)
        now = datetime.now(timezone.utc)
        outcome, session = self._store.authenticate_session(
            raw_session_token=raw_token,
            hash_fn=lambda tok: hash_secret_token(tok, pepper=self._settings.token_pepper),
            session_id=expected_session_id,
            now=now,
        )
        if outcome != "OK" or session is None:
            messages = {
                "INVALID_SESSION_TOKEN": "Invalid runtime session credential.",
                "SESSION_ID_MISMATCH": "Session identifier does not match the provided credential.",
                "SESSION_REVOKED": "Runtime session has been revoked by the studio.",
                "SESSION_DISCONNECTED": "Runtime session is already disconnected.",
                "SESSION_EXPIRED": "Runtime session has expired. Pair the worker again.",
            }
            raise AppException(
                message=messages.get(outcome, "Runtime session authentication failed."),
                code=outcome,
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        return session

    def record_heartbeat(
        self,
        session: dict[str, Any],
        payload: RuntimeHeartbeatRequest,
    ) -> RuntimeHeartbeatResponse:
        global _last_successful_connection

        now = datetime.now(timezone.utc)
        updated = self._store.record_heartbeat(
            session_id=str(session["session_id"]),
            hardware=payload.hardware.model_dump(mode="json"),
            now=now,
        )
        if updated is None:
            raise AppException(
                message="Runtime session not found.",
                code="SESSION_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        _last_successful_connection = now
        return RuntimeHeartbeatResponse(
            session_id=str(updated["session_id"]),
            status=RuntimeConnectionState(updated["status"]),
            last_heartbeat=now,
            expires_at=_parse_iso(updated["expires_at"]),
            server_time=now,
        )

    def _trigger_disconnect_recovery(self, session_ids: list[str], reason: str) -> None:
        if not session_ids:
            return
        try:
            from app.db.base import get_session_factory, init_database
            from app.services.checkpoint_service import resolve_project_storage
            from app.services.model_service import reconcile_model_sessions
            from app.services.recovery_service import RecoveryService

            init_database(self._settings.database_url)
            factory = get_session_factory(self._settings.database_url)
            storage = resolve_project_storage(self._settings)
            with factory() as db:
                recovery = RecoveryService(db, storage, self._settings)
                affected = recovery.handle_runtime_disconnect(
                    session_ids=session_ids,
                    reason=reason,
                )
                model_reconciled = reconcile_model_sessions(
                    db,
                    session_ids=session_ids,
                    reason=reason,
                )
                if affected > 0 or model_reconciled > 0:
                    db.commit()
            _RECONCILED_DISCONNECT_SESSIONS.update(session_ids)
        except Exception as exc:
            logger.warning("Runtime disconnect recovery check skipped or failed: %s", exc)

    def disconnect_worker(
        self,
        session: dict[str, Any],
        _payload: RuntimeDisconnectRequest | None = None,
    ) -> RuntimeDisconnectResponse:
        now = datetime.now(timezone.utc)
        updated = self._store.disconnect_session(str(session["session_id"]), now)
        if updated is None:
            raise AppException(
                message="Runtime session not found.",
                code="SESSION_NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        sid = str(updated["session_id"])
        self._trigger_disconnect_recovery(
            [sid],
            reason="GPU worker disconnected gracefully while a job was running; recovery checkpoint preserved.",
        )
        logger.info(
            "Remote GPU worker disconnected gracefully",
            extra={"extra_data": {"session_id": sid}},
        )
        return RuntimeDisconnectResponse(
            session_id=sid,
            status=RuntimeConnectionState(updated["status"]),
            disconnected_at=now,
        )

    def revoke_sessions(self, payload: RuntimeRevokeRequest) -> RuntimeRevokeResponse:
        now = datetime.now(timezone.utc)
        revoked_records: list[dict[str, Any]] = []

        if payload.session_id:
            record = self._store.revoke_session(payload.session_id, now)
            if record is None:
                raise AppException(
                    message=f"Runtime session '{payload.session_id}' was not found.",
                    code="SESSION_NOT_FOUND",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            revoked_records.append(record)
        else:
            provider_val = (
                payload.provider.value
                if payload.provider and payload.provider != RuntimeProvider.NONE
                else None
            )
            revoked_records = self._store.revoke_active_sessions(
                provider=provider_val,
                now=now,
            )

        revoked_ids = [str(item["session_id"]) for item in revoked_records]
        self._trigger_disconnect_recovery(
            revoked_ids,
            reason="Runtime session was revoked from the studio; active work preserved for recovery.",
        )
        logger.info(
            "Revoked runtime worker session(s)",
            extra={"extra_data": {"revoked_count": len(revoked_ids)}},
        )
        return RuntimeRevokeResponse(
            revoked_session_ids=revoked_ids,
            revoked_count=len(revoked_ids),
            status=RuntimeConnectionState.REVOKED,
            revoked_at=now,
        )

    def get_runtime_status(
        self,
        provider_filter: RuntimeProvider | None = None,
    ) -> RuntimeStatus:
        now = datetime.now(timezone.utc)
        raw_sessions = self._store.refresh_and_list_sessions(
            now=now,
            stale_after_seconds=self._settings.runtime_heartbeat_stale_seconds,
            disconnect_after_seconds=self._settings.runtime_heartbeat_disconnect_seconds,
        )
        lost_session_ids: list[str] = []
        for item in raw_sessions:
            sid = str(item["session_id"])
            item_status = str(item.get("status") or "")
            if item_status in {"connected", "reconnecting", "connecting"}:
                _RECONCILED_DISCONNECT_SESSIONS.discard(sid)
            elif item_status in {"disconnected", "expired", "revoked"} and sid not in _RECONCILED_DISCONNECT_SESSIONS:
                lost_session_ids.append(sid)

        if lost_session_ids:
            self._trigger_disconnect_recovery(
                lost_session_ids,
                reason="GPU runtime heartbeat timed out or session expired; recovery checkpoint preserved.",
            )

        summaries = [_to_session_summary(item, now) for item in raw_sessions]

        waiting_count = self._store.count_waiting_pairings(
            now=now,
            provider=(
                provider_filter.value
                if provider_filter and provider_filter != RuntimeProvider.NONE
                else None
            ),
        )
        recent_expired = self._store.has_recent_expired_pairing(
            now=now,
            provider=(
                provider_filter.value
                if provider_filter and provider_filter != RuntimeProvider.NONE
                else None
            ),
        )

        # Resolve which provider adapter projects the current status
        if self._explicit_provider is not None:
            provider_adapter = self._explicit_provider
        elif provider_filter is not None and provider_filter != RuntimeProvider.NONE:
            provider_adapter = get_runtime_provider(provider_filter)
        else:
            configured_provider = RuntimeProvider(self._settings.runtime_provider)
            active_session = next(
                (
                    s
                    for s in summaries
                    if s.status
                    in {RuntimeConnectionState.CONNECTED, RuntimeConnectionState.RECONNECTING}
                ),
                None,
            )
            if active_session is not None:
                provider_adapter = get_runtime_provider(active_session.provider)
            elif summaries and configured_provider == RuntimeProvider.NONE:
                provider_adapter = get_runtime_provider(summaries[0].provider)
            elif waiting_count > 0 and configured_provider == RuntimeProvider.NONE:
                provider_adapter = get_runtime_provider(RuntimeProvider.COLAB)
            else:
                provider_adapter = get_runtime_provider(configured_provider)

        return provider_adapter.get_status(
            last_successful_connection=_last_successful_connection,
            sessions=summaries,
            waiting_pairing_count=waiting_count,
            recent_expired_pairing=recent_expired,
            heartbeat_interval_seconds=self._settings.runtime_heartbeat_interval_seconds,
        )

    async def test_connection(
        self, payload: RuntimeTestConnectionRequest
    ) -> RuntimeTestConnectionResponse:
        global _last_successful_connection

        target_provider = payload.provider or RuntimeProvider(
            self._settings.runtime_provider
        )
        normalized_url = validate_external_runtime_url(payload.connection_url)
        probe_target = f"{normalized_url}/health"
        timeout = self._settings.runtime_probe_timeout_seconds

        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                follow_redirects=False,
            ) as client:
                response = await client.get(
                    probe_target,
                    headers={"Accept": "application/json"},
                )

            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            reachable = 200 <= response.status_code < 300

            if reachable:
                _last_successful_connection = datetime.now(timezone.utc)
                message = (
                    f"Runtime endpoint responded HTTP {response.status_code} "
                    f"in {latency_ms}ms."
                )
            else:
                message = (
                    f"Runtime endpoint returned non-healthy status HTTP "
                    f"{response.status_code}."
                )

            logger.info(
                "Runtime connection test completed",
                extra={
                    "extra_data": {
                        "provider": target_provider.value,
                        "reachable": reachable,
                        "http_status": response.status_code,
                        "latency_ms": latency_ms,
                    }
                },
            )
            return RuntimeTestConnectionResponse(
                reachable=reachable,
                provider=target_provider,
                normalized_url=normalized_url,
                http_status=response.status_code,
                latency_ms=latency_ms,
                diagnostic_message=message,
            )
        except httpx.TimeoutException:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            logger.warning("Runtime connection probe timed out after %ss", timeout)
            return RuntimeTestConnectionResponse(
                reachable=False,
                provider=target_provider,
                normalized_url=normalized_url,
                http_status=None,
                latency_ms=latency_ms,
                diagnostic_message=f"Connection timed out after {timeout}s.",
            )
        except httpx.RequestError:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            logger.warning("Runtime connection probe failed: unreachable host")
            return RuntimeTestConnectionResponse(
                reachable=False,
                provider=target_provider,
                normalized_url=normalized_url,
                http_status=None,
                latency_ms=latency_ms,
                diagnostic_message="Target runtime host could not be reached.",
            )
