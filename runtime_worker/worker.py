"""High-level DocuStudio_AI GPU worker lifecycle orchestrator for Colab and Kaggle."""

from __future__ import annotations

import signal
import threading
import time
from typing import Any, Callable

from runtime_worker.agent_ops import WorkerAgentOperationsRunner
from runtime_worker.authentication import RuntimeAuthenticator, RuntimeSessionCredentials
from runtime_worker.client import WorkerClientError, WorkerHttpClient
from runtime_worker.config import WorkerConfig
from runtime_worker.hardware import HardwareSnapshot, inspect_hardware
from runtime_worker.heartbeat import HeartbeatMonitor
from runtime_worker.model_ops import WorkerModelOperationsRunner


class DocuStudioRuntimeWorker:
    """Connects a remote Colab or Kaggle GPU runtime to the DocuStudio_AI FastAPI backend."""

    def __init__(
        self,
        config: WorkerConfig,
        *,
        hardware_inspector: Callable[[], HardwareSnapshot] = inspect_hardware,
        enable_model_ops: bool = True,
        enable_agent_ops: bool = True,
        download_fetcher: Any | None = None,
        text_backend: Any | None = None,
        synthesizer: Any | None = None,
    ) -> None:
        self.config = config
        self._hardware_inspector = hardware_inspector
        self._client = WorkerHttpClient(config)
        self._authenticator = RuntimeAuthenticator(config, self._client)
        self._heartbeat: HeartbeatMonitor | None = None
        self._enable_model_ops = enable_model_ops
        self._model_ops: WorkerModelOperationsRunner | None = (
            WorkerModelOperationsRunner(
                authenticator=self._authenticator,
                client=self._client,
                provider=config.provider,
                cache_dir=config.model_cache_dir,
                persistence_type=config.storage_persistence_type or "temporary_session",
                poll_interval_seconds=config.model_ops_poll_interval_seconds,
                hardware_inspector=self._hardware_inspector,
                download_fetcher=download_fetcher,
            )
            if enable_model_ops
            else None
        )
        self._agent_ops: WorkerAgentOperationsRunner | None = (
            WorkerAgentOperationsRunner(
                authenticator=self._authenticator,
                client=self._client,
                model_ops=self._model_ops,
                poll_interval_seconds=config.agent_ops_poll_interval_seconds,
                text_backend=text_backend,
                synthesizer=synthesizer,
            )
            if enable_agent_ops and self._model_ops is not None
            else None
        )
        self._disconnected = False

    @property
    def credentials(self) -> RuntimeSessionCredentials | None:
        return self._authenticator.credentials

    @property
    def heartbeat_monitor(self) -> HeartbeatMonitor | None:
        return self._heartbeat

    @property
    def model_operations(self) -> WorkerModelOperationsRunner | None:
        return self._model_ops

    @property
    def agent_operations(self) -> WorkerAgentOperationsRunner | None:
        return self._agent_ops

    def inspect(self) -> HardwareSnapshot:
        return self._hardware_inspector()

    def connect(self, pairing_token: str) -> RuntimeSessionCredentials:
        snapshot = self._hardware_inspector()
        creds = self._authenticator.authenticate(
            pairing_token=pairing_token,
            hardware=snapshot,
        )
        self._disconnected = False
        interval = max(3, min(creds.heartbeat_interval_seconds, 60))
        self._heartbeat = HeartbeatMonitor(
            authenticator=self._authenticator,
            client=self._client,
            interval_seconds=interval,
            hardware_inspector=self._hardware_inspector,
        )
        if self._model_ops is not None:
            self._model_ops.sync_state()
        return creds

    def start_background(
        self,
        *,
        on_heartbeat: Callable[[dict[str, Any]], None] | None = None,
        on_terminated: Callable[[str], None] | None = None,
        on_model_operation: Callable[[dict[str, Any]], None] | None = None,
        on_agent_task: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        if self._heartbeat is None:
            raise RuntimeError("Call connect(pairing_token) before starting heartbeats.")
        if on_heartbeat is not None:
            self._heartbeat._on_heartbeat = on_heartbeat
        if on_terminated is not None:
            self._heartbeat._on_terminated = on_terminated
        self._heartbeat.start_background()
        if self._model_ops is not None:
            self._model_ops.start_background(on_operation=on_model_operation)
        if self._agent_ops is not None:
            self._agent_ops.start_background(on_task=on_agent_task)

    def run_forever(
        self,
        *,
        on_heartbeat: Callable[[dict[str, Any]], None] | None = None,
        on_terminated: Callable[[str], None] | None = None,
        on_model_operation: Callable[[dict[str, Any]], None] | None = None,
        on_agent_task: Callable[[dict[str, Any]], None] | None = None,
        install_signals: bool = True,
    ) -> None:
        """Start background heartbeats + allowlisted model & agent operation polling and block until stopped."""
        if self._heartbeat is None:
            raise RuntimeError("Call connect(pairing_token) before calling run_forever().")

        if install_signals and threading.current_thread() is threading.main_thread():
            def _handle_signal(_signum: int, _frame: Any) -> None:
                if self._heartbeat is not None:
                    self._heartbeat.stop()

            signal.signal(signal.SIGINT, _handle_signal)
            signal.signal(signal.SIGTERM, _handle_signal)

        self.start_background(
            on_heartbeat=on_heartbeat,
            on_terminated=on_terminated,
            on_model_operation=on_model_operation,
            on_agent_task=on_agent_task,
        )
        try:
            while self._heartbeat is not None and not self._heartbeat.wait(timeout=1.0):
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        finally:
            self.disconnect()

    def disconnect(self) -> bool:
        """Gracefully notify the backend, stop agent/model operations, and stop heartbeats."""
        if self._agent_ops is not None:
            self._agent_ops.stop()
        if self._model_ops is not None:
            self._model_ops.stop()
        if self._heartbeat is not None:
            self._heartbeat.stop()

        creds = self._authenticator.credentials
        if creds is None or self._disconnected:
            return False

        self._disconnected = True
        try:
            self._client.post_json(
                "/api/v1/runtime/disconnect",
                {"session_id": creds.session_id},
                headers=self._authenticator.auth_headers(),
                retry=False,
            )
            return True
        except WorkerClientError:
            return False
        finally:
            self._authenticator.clear()
