"""Configuration models for DocuStudio_AI remote GPU runtime workers."""

from __future__ import annotations

import os
import socket
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlparse


SUPPORTED_WORKER_PROVIDERS = ("colab", "kaggle", "local")


def normalize_backend_url(raw_url: str) -> str:
    """Validate and normalize the FastAPI backend URL."""
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        raise ValueError("Backend URL must not be empty.")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("Backend URL must start with http:// or https://.")
    if not parsed.netloc:
        raise ValueError("Backend URL must include a valid host.")
    if parsed.username or parsed.password:
        raise ValueError("Backend URL must not contain embedded credentials.")
    return f"{parsed.scheme.lower()}://{parsed.netloc}{parsed.path.rstrip('/')}"


def default_worker_label(provider: str) -> str:
    host = socket.gethostname() or "notebook"
    return f"{provider}-{host}"


@dataclass(slots=True)
class WorkerConfig:
    """Runtime worker settings loaded from notebook inputs or environment variables."""

    backend_url: str
    provider: str = "colab"
    worker_label: str | None = None
    worker_instance_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    heartbeat_interval_seconds: int = 15
    request_timeout_seconds: float = 10.0
    max_retries: int = 3
    backoff_base_seconds: float = 1.5
    verify_ssl: bool = True
    model_cache_dir: str = "./model_cache"
    model_ops_poll_interval_seconds: float = 2.5
    agent_ops_poll_interval_seconds: float = 2.0
    storage_persistence_type: str | None = None

    def __post_init__(self) -> None:
        self.backend_url = normalize_backend_url(self.backend_url)
        normalized_provider = self.provider.strip().lower()
        if normalized_provider not in SUPPORTED_WORKER_PROVIDERS:
            raise ValueError(
                f"Unsupported worker provider '{self.provider}'. Expected one of {SUPPORTED_WORKER_PROVIDERS}."
            )
        self.provider = normalized_provider
        if not self.worker_label:
            self.worker_label = default_worker_label(self.provider)
        if self.heartbeat_interval_seconds < 3:
            self.heartbeat_interval_seconds = 3
        if self.request_timeout_seconds <= 0:
            self.request_timeout_seconds = 10.0
        if self.model_ops_poll_interval_seconds < 0.5:
            self.model_ops_poll_interval_seconds = 0.5
        if self.agent_ops_poll_interval_seconds < 0.5:
            self.agent_ops_poll_interval_seconds = 0.5
        if self.storage_persistence_type is None:
            self.storage_persistence_type = (
                "temporary_session" if self.provider in {"colab", "kaggle"} else "persistent"
            )

    @classmethod
    def from_env(
        cls,
        *,
        backend_url: str | None = None,
        provider: str | None = None,
        worker_label: str | None = None,
    ) -> "WorkerConfig":
        resolved_url = backend_url or os.getenv("DOCUSTUDIO_BACKEND_URL", "")
        resolved_provider = provider or os.getenv("DOCUSTUDIO_RUNTIME_PROVIDER", "colab")
        resolved_label = worker_label or os.getenv("DOCUSTUDIO_WORKER_LABEL")
        interval = int(os.getenv("DOCUSTUDIO_HEARTBEAT_INTERVAL", "15"))
        timeout = float(os.getenv("DOCUSTUDIO_REQUEST_TIMEOUT", "10.0"))
        verify_ssl = os.getenv("DOCUSTUDIO_VERIFY_SSL", "true").lower() != "false"
        cache_dir = os.getenv("DOCUSTUDIO_MODEL_CACHE_DIR", "./model_cache")
        poll_interval = float(os.getenv("DOCUSTUDIO_MODEL_OPS_POLL_INTERVAL", "2.5"))
        agent_poll_interval = float(os.getenv("DOCUSTUDIO_AGENT_OPS_POLL_INTERVAL", "2.0"))
        persistence = os.getenv("DOCUSTUDIO_MODEL_CACHE_PERSISTENCE")
        return cls(
            backend_url=resolved_url,
            provider=resolved_provider,
            worker_label=resolved_label,
            heartbeat_interval_seconds=interval,
            request_timeout_seconds=timeout,
            verify_ssl=verify_ssl,
            model_cache_dir=cache_dir,
            model_ops_poll_interval_seconds=poll_interval,
            agent_ops_poll_interval_seconds=agent_poll_interval,
            storage_persistence_type=persistence,
        )
