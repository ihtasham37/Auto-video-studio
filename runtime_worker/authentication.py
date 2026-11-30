"""Pairing token exchange and in-memory session credential manager."""

from __future__ import annotations

from dataclasses import dataclass

from runtime_worker.client import WorkerHttpClient
from runtime_worker.config import WorkerConfig
from runtime_worker.hardware import HardwareSnapshot


@dataclass(slots=True)
class RuntimeSessionCredentials:
    """Short-lived worker session credential kept strictly in memory."""

    session_id: str
    session_token: str
    provider: str
    worker_label: str
    expires_at: str
    heartbeat_interval_seconds: int

    def __repr__(self) -> str:
        return (
            "RuntimeSessionCredentials("
            f"session_id={self.session_id!r}, "
            "session_token='***REDACTED***', "
            f"provider={self.provider!r}, "
            f"expires_at={self.expires_at!r})"
        )


class RuntimeAuthenticator:
    """Exchanges a one-time pairing token for a short-lived worker session token."""

    def __init__(self, config: WorkerConfig, client: WorkerHttpClient) -> None:
        self._config = config
        self._client = client
        self._credentials: RuntimeSessionCredentials | None = None

    @property
    def credentials(self) -> RuntimeSessionCredentials | None:
        return self._credentials

    def auth_headers(self) -> dict[str, str]:
        if self._credentials is None:
            raise RuntimeError("Worker is not authenticated.")
        return {"Authorization": f"Bearer {self._credentials.session_token}"}

    def authenticate(
        self,
        *,
        pairing_token: str,
        hardware: HardwareSnapshot,
    ) -> RuntimeSessionCredentials:
        cleaned_token = pairing_token.strip()
        if not cleaned_token:
            raise ValueError("Pairing token must not be empty.")

        response = self._client.post_json(
            "/api/v1/runtime/connect",
            {
                "pairing_token": cleaned_token,
                "provider": self._config.provider,
                "worker_label": self._config.worker_label,
                "worker_instance_id": self._config.worker_instance_id,
                "hardware": hardware.to_dict(),
            },
            retry=False,
        )
        data = response.get("data", response)
        creds = RuntimeSessionCredentials(
            session_id=str(data["session_id"]),
            session_token=str(data["session_token"]),
            provider=str(data.get("provider", self._config.provider)),
            worker_label=str(data.get("worker_label", self._config.worker_label or "")),
            expires_at=str(data["expires_at"]),
            heartbeat_interval_seconds=int(
                data.get("heartbeat_interval_seconds", self._config.heartbeat_interval_seconds)
            ),
        )
        self._credentials = creds
        return creds

    def clear(self) -> None:
        self._credentials = None
