"""Authenticated heartbeat sender with failure tracking and revocation handling."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any, Callable

from runtime_worker.authentication import RuntimeAuthenticator
from runtime_worker.client import WorkerClientError, WorkerHttpClient
from runtime_worker.hardware import HardwareSnapshot, inspect_hardware


class HeartbeatMonitor:
    """Periodically sends hardware telemetry heartbeats to the DocuStudio_AI backend."""

    def __init__(
        self,
        *,
        authenticator: RuntimeAuthenticator,
        client: WorkerHttpClient,
        interval_seconds: int = 15,
        hardware_inspector: Callable[[], HardwareSnapshot] = inspect_hardware,
        on_heartbeat: Callable[[dict[str, Any]], None] | None = None,
        on_terminated: Callable[[str], None] | None = None,
    ) -> None:
        self._authenticator = authenticator
        self._client = client
        self._interval_seconds = max(3, int(interval_seconds))
        self._hardware_inspector = hardware_inspector
        self._on_heartbeat = on_heartbeat
        self._on_terminated = on_terminated

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.consecutive_failures = 0
        self.last_ack_at: datetime | None = None
        self.termination_reason: str | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def send_once(self) -> dict[str, Any]:
        creds = self._authenticator.credentials
        if creds is None:
            raise RuntimeError("Cannot send heartbeat before authentication.")

        hardware = self._hardware_inspector()
        try:
            response = self._client.post_json(
                "/api/v1/runtime/heartbeat",
                {
                    "session_id": creds.session_id,
                    "hardware": hardware.to_dict(),
                },
                headers=self._authenticator.auth_headers(),
                retry=True,
            )
            self.consecutive_failures = 0
            self.last_ack_at = datetime.now(timezone.utc)
            data = response.get("data", response)
            if self._on_heartbeat is not None:
                self._on_heartbeat(data)
            return data
        except WorkerClientError as exc:
            self.consecutive_failures += 1
            if exc.status_code in {401, 403}:
                self.termination_reason = f"{exc.error_code}: {exc.message}"
                self._stop_event.set()
                if self._on_terminated is not None:
                    self._on_terminated(self.termination_reason)
            raise

    def start_background(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self.termination_reason = None
        self._thread = threading.Thread(
            target=self._run_loop,
            name="docustudio-runtime-heartbeat",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None

    def wait(self, timeout: float | None = None) -> bool:
        return self._stop_event.wait(timeout=timeout)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.send_once()
            except WorkerClientError:
                if self._stop_event.is_set():
                    break
            # Sleep in responsive increments up to interval_seconds
            if self._stop_event.wait(timeout=self._interval_seconds):
                break
