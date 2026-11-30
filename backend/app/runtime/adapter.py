"""Provider-independent runtime adapter architecture for DocuStudio_AI."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone

from app.core.system_metrics import inspect_host_system, inspect_local_gpu
from app.schemas.runtime import (
    GPUDeviceInfo,
    RuntimeConnectionState,
    RuntimeProvider,
    RuntimeSessionSummary,
    RuntimeStatus,
)


def _format_gpu_summary(gpus: list[GPUDeviceInfo]) -> tuple[str | None, int | None, int | None]:
    if not gpus:
        return None, None, None
    if len(gpus) == 1:
        name = gpus[0].name
    else:
        unique_names = list(dict.fromkeys(g.name for g in gpus))
        if len(unique_names) == 1:
            name = f"{len(gpus)}x {unique_names[0]}"
        else:
            name = f"{len(gpus)} GPUs ({', '.join(unique_names)})"

    totals = [g.total_vram_mb for g in gpus if g.total_vram_mb is not None]
    useds = [g.used_vram_mb for g in gpus if g.used_vram_mb is not None]
    total_mb = sum(totals) if totals else None
    used_mb = sum(useds) if useds else None
    return name, total_mb, used_mb


class BaseRuntimeProvider(ABC):
    """Provider-independent interface for inspecting GPU execution runtimes."""

    provider_type: RuntimeProvider
    supports_lifecycle_control: bool = False

    @abstractmethod
    def get_status(
        self,
        last_successful_connection: datetime | None = None,
        *,
        sessions: list[RuntimeSessionSummary] | None = None,
        waiting_pairing_count: int = 0,
        recent_expired_pairing: bool = False,
        heartbeat_interval_seconds: int = 15,
    ) -> RuntimeStatus:
        """Return honest runtime connectivity and hardware telemetry."""


class NoneProvider(BaseRuntimeProvider):
    """Default provider when no external GPU runtime is configured or paired."""

    provider_type = RuntimeProvider.NONE
    supports_lifecycle_control = False

    def get_status(
        self,
        last_successful_connection: datetime | None = None,
        *,
        sessions: list[RuntimeSessionSummary] | None = None,
        waiting_pairing_count: int = 0,
        recent_expired_pairing: bool = False,
        heartbeat_interval_seconds: int = 15,
    ) -> RuntimeStatus:
        metrics = inspect_host_system()
        state = (
            RuntimeConnectionState.WAITING_FOR_PAIRING
            if waiting_pairing_count > 0
            else RuntimeConnectionState.EXPIRED
            if recent_expired_pairing
            else RuntimeConnectionState.NOT_CONNECTED
        )
        msg = (
            "Waiting for a Colab or Kaggle worker to authenticate with the active pairing token."
            if state == RuntimeConnectionState.WAITING_FOR_PAIRING
            else "No external GPU runtime connected. Generate a pairing token for Colab or Kaggle."
        )
        return RuntimeStatus(
            connected=False,
            provider=RuntimeProvider.NONE,
            runtime_status=state,
            runtime_url_configured=False,
            gpu_available=False,
            gpu_name=None,
            gpu_memory_total_mb=None,
            gpu_memory_used_mb=None,
            system_ram_total_mb=metrics.memory_total_mb,
            system_ram_available_mb=metrics.memory_available_mb,
            last_successful_connection=last_successful_connection,
            diagnostic_message=msg,
            supports_lifecycle_control=self.supports_lifecycle_control,
            active_sessions=sessions or [],
            waiting_pairing_count=waiting_pairing_count,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
        )


class LocalProvider(BaseRuntimeProvider):
    """Inspects local host hardware and optional local worker sessions."""

    provider_type = RuntimeProvider.LOCAL
    supports_lifecycle_control = False

    def get_status(
        self,
        last_successful_connection: datetime | None = None,
        *,
        sessions: list[RuntimeSessionSummary] | None = None,
        waiting_pairing_count: int = 0,
        recent_expired_pairing: bool = False,
        heartbeat_interval_seconds: int = 15,
    ) -> RuntimeStatus:
        all_sessions = sessions or []
        active_local = next(
            (
                s
                for s in all_sessions
                if s.provider == RuntimeProvider.LOCAL
                and s.status in {RuntimeConnectionState.CONNECTED, RuntimeConnectionState.RECONNECTING}
            ),
            None,
        )
        if active_local is not None:
            return _status_from_session(
                active_local,
                all_sessions=all_sessions,
                waiting_pairing_count=waiting_pairing_count,
                heartbeat_interval_seconds=heartbeat_interval_seconds,
                supports_lifecycle_control=True,
            )

        metrics = inspect_host_system()
        gpu = inspect_local_gpu()
        gpus = (
            [
                GPUDeviceInfo(
                    index=0,
                    name=gpu.device_name or "Local GPU",
                    total_vram_mb=gpu.memory_total_mb,
                    used_vram_mb=gpu.memory_used_mb,
                    available_vram_mb=(
                        max(0, gpu.memory_total_mb - gpu.memory_used_mb)
                        if gpu.memory_total_mb is not None and gpu.memory_used_mb is not None
                        else None
                    ),
                )
            ]
            if gpu.available
            else []
        )
        gpu_note = (
            f"Local GPU detected: {gpu.device_name}."
            if gpu.available and gpu.device_name
            else "No local CUDA GPU detected."
        )
        return RuntimeStatus(
            connected=False,
            provider=RuntimeProvider.LOCAL,
            runtime_status=RuntimeConnectionState.NOT_CONNECTED,
            runtime_url_configured=False,
            gpu_available=gpu.available,
            gpu_name=gpu.device_name,
            gpu_memory_total_mb=gpu.memory_total_mb,
            gpu_memory_used_mb=gpu.memory_used_mb,
            system_ram_total_mb=metrics.memory_total_mb,
            system_ram_available_mb=metrics.memory_available_mb,
            last_successful_connection=last_successful_connection,
            diagnostic_message=(
                f"Local host inspected; no local worker session connected. {gpu_note}"
            ),
            supports_lifecycle_control=self.supports_lifecycle_control,
            gpu_count=len(gpus),
            gpus=gpus,
            cuda_available=gpu.available,
            active_sessions=all_sessions,
            waiting_pairing_count=waiting_pairing_count,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
        )


class _RemoteWorkerProvider(BaseRuntimeProvider):
    """Shared telemetry projector for authenticated remote GPU worker providers."""

    supports_lifecycle_control = True
    display_name: str = "Remote GPU"

    def get_status(
        self,
        last_successful_connection: datetime | None = None,
        *,
        sessions: list[RuntimeSessionSummary] | None = None,
        waiting_pairing_count: int = 0,
        recent_expired_pairing: bool = False,
        heartbeat_interval_seconds: int = 15,
    ) -> RuntimeStatus:
        all_sessions = sessions or []
        provider_sessions = [s for s in all_sessions if s.provider == self.provider_type]

        active_session = next(
            (
                s
                for s in provider_sessions
                if s.status in {RuntimeConnectionState.CONNECTED, RuntimeConnectionState.RECONNECTING}
            ),
            None,
        )
        if active_session is not None:
            return _status_from_session(
                active_session,
                all_sessions=all_sessions,
                waiting_pairing_count=waiting_pairing_count,
                heartbeat_interval_seconds=heartbeat_interval_seconds,
                supports_lifecycle_control=self.supports_lifecycle_control,
            )

        metrics = inspect_host_system()
        if waiting_pairing_count > 0:
            return RuntimeStatus(
                connected=False,
                provider=self.provider_type,
                runtime_status=RuntimeConnectionState.WAITING_FOR_PAIRING,
                runtime_url_configured=True,
                system_ram_total_mb=metrics.memory_total_mb,
                system_ram_available_mb=metrics.memory_available_mb,
                last_successful_connection=last_successful_connection,
                diagnostic_message=(
                    f"Waiting for {self.display_name} worker pairing. "
                    "Paste the one-time pairing token into the notebook launcher cell."
                ),
                supports_lifecycle_control=True,
                active_sessions=all_sessions,
                waiting_pairing_count=waiting_pairing_count,
                heartbeat_interval_seconds=heartbeat_interval_seconds,
            )

        latest_session = provider_sessions[0] if provider_sessions else None
        if latest_session is not None:
            state = latest_session.status
            if state == RuntimeConnectionState.REVOKED:
                diag = f"{self.display_name} session {latest_session.session_id} was revoked."
            elif state == RuntimeConnectionState.EXPIRED:
                diag = f"{self.display_name} session {latest_session.session_id} expired."
            else:
                state = RuntimeConnectionState.DISCONNECTED
                diag = (
                    f"{self.display_name} worker disconnected. Generate a new pairing token "
                    "and reconnect from the notebook."
                )
            return RuntimeStatus(
                connected=False,
                provider=self.provider_type,
                runtime_status=state,
                runtime_url_configured=False,
                system_ram_total_mb=latest_session.hardware.system_ram_total_mb or metrics.memory_total_mb,
                system_ram_available_mb=(
                    latest_session.hardware.system_ram_available_mb or metrics.memory_available_mb
                ),
                last_successful_connection=latest_session.last_heartbeat or last_successful_connection,
                diagnostic_message=diag,
                supports_lifecycle_control=True,
                active_session_id=latest_session.session_id,
                active_worker_label=latest_session.worker_label,
                last_heartbeat=latest_session.last_heartbeat,
                session_expires_at=latest_session.expires_at,
                session_duration_seconds=latest_session.duration_seconds,
                active_sessions=all_sessions,
                waiting_pairing_count=waiting_pairing_count,
                heartbeat_interval_seconds=heartbeat_interval_seconds,
            )

        if recent_expired_pairing:
            return RuntimeStatus(
                connected=False,
                provider=self.provider_type,
                runtime_status=RuntimeConnectionState.EXPIRED,
                runtime_url_configured=False,
                system_ram_total_mb=metrics.memory_total_mb,
                system_ram_available_mb=metrics.memory_available_mb,
                last_successful_connection=last_successful_connection,
                diagnostic_message=(
                    f"{self.display_name} pairing token expired before a worker connected. "
                    "Generate a fresh pairing token."
                ),
                supports_lifecycle_control=True,
                active_sessions=all_sessions,
                waiting_pairing_count=waiting_pairing_count,
                heartbeat_interval_seconds=heartbeat_interval_seconds,
            )

        return RuntimeStatus(
            connected=False,
            provider=self.provider_type,
            runtime_status=RuntimeConnectionState.NOT_CONNECTED,
            runtime_url_configured=False,
            system_ram_total_mb=metrics.memory_total_mb,
            system_ram_available_mb=metrics.memory_available_mb,
            last_successful_connection=last_successful_connection,
            diagnostic_message=(
                f"{self.display_name} provider ready. Generate a one-time pairing token to connect a notebook worker."
            ),
            supports_lifecycle_control=True,
            active_sessions=all_sessions,
            waiting_pairing_count=waiting_pairing_count,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
        )


class ColabProvider(_RemoteWorkerProvider):
    """Real Google Colab GPU runtime provider backed by outbound worker sessions."""

    provider_type = RuntimeProvider.COLAB
    display_name = "Google Colab"


class KaggleProvider(_RemoteWorkerProvider):
    """Real Kaggle GPU runtime provider backed by outbound worker sessions."""

    provider_type = RuntimeProvider.KAGGLE
    display_name = "Kaggle Notebook"


# Preserve Phase 3 class names as aliases for backward compatibility
ColabProviderPlaceholder = ColabProvider
KaggleProviderPlaceholder = KaggleProvider


def _status_from_session(
    session: RuntimeSessionSummary,
    *,
    all_sessions: list[RuntimeSessionSummary],
    waiting_pairing_count: int,
    heartbeat_interval_seconds: int,
    supports_lifecycle_control: bool,
) -> RuntimeStatus:
    hw = session.hardware
    gpu_name, total_vram_mb, used_vram_mb = _format_gpu_summary(hw.gpus)
    is_connected = session.status == RuntimeConnectionState.CONNECTED
    gpu_desc = gpu_name if hw.gpu_count > 0 and gpu_name else "CPU-only worker (no CUDA GPU)"
    state_note = (
        f"Connected to {session.provider.value} worker '{session.worker_label}' ({gpu_desc})."
        if is_connected
        else f"Heartbeat delayed for {session.provider.value} worker '{session.worker_label}'; awaiting reconnect."
    )
    return RuntimeStatus(
        connected=is_connected,
        provider=session.provider,
        runtime_status=session.status,
        runtime_url_configured=True,
        gpu_available=hw.gpu_count > 0 or hw.cuda_available,
        gpu_name=gpu_name,
        gpu_memory_total_mb=total_vram_mb,
        gpu_memory_used_mb=used_vram_mb,
        system_ram_total_mb=hw.system_ram_total_mb,
        system_ram_available_mb=hw.system_ram_available_mb,
        disk_total_mb=hw.disk_total_mb,
        disk_available_mb=hw.disk_available_mb,
        last_successful_connection=session.last_heartbeat,
        diagnostic_message=state_note,
        supports_lifecycle_control=supports_lifecycle_control,
        checked_at=datetime.now(timezone.utc),
        active_session_id=session.session_id,
        active_worker_label=session.worker_label,
        last_heartbeat=session.last_heartbeat,
        session_expires_at=session.expires_at,
        session_duration_seconds=session.duration_seconds,
        gpu_count=hw.gpu_count,
        gpus=hw.gpus,
        cuda_available=hw.cuda_available,
        cuda_version=hw.cuda_version,
        pytorch_version=hw.pytorch_version,
        active_sessions=all_sessions,
        waiting_pairing_count=waiting_pairing_count,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
    )


def get_runtime_provider(provider: RuntimeProvider | str) -> BaseRuntimeProvider:
    """Resolve the active runtime provider instance from configuration."""
    normalized = (
        provider if isinstance(provider, RuntimeProvider) else RuntimeProvider(provider)
    )
    mapping: dict[RuntimeProvider, BaseRuntimeProvider] = {
        RuntimeProvider.NONE: NoneProvider(),
        RuntimeProvider.LOCAL: LocalProvider(),
        RuntimeProvider.COLAB: ColabProvider(),
        RuntimeProvider.KAGGLE: KaggleProvider(),
    }
    return mapping[normalized]
