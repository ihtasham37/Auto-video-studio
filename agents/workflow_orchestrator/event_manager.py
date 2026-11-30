"""Structured workflow event builder with strict secret/token redaction."""

from __future__ import annotations

import re
from typing import Any

from agents.workflow_orchestrator.schemas import WorkflowEventPayload

SENSITIVE_KEY_SUBSTRINGS: tuple[str, ...] = (
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "private_key",
    "cookie",
    "session_key",
    "bearer",
)

_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_QUERY_SECRET_PATTERN = re.compile(
    r"((?:access_token|refresh_token|api_key|token|client_secret|code)=)([^&\s]+)",
    re.IGNORECASE,
)


def sanitize_text(text: str) -> str:
    cleaned = _BEARER_PATTERN.sub(r"\1[REDACTED]", text)
    cleaned = _QUERY_SECRET_PATTERN.sub(r"\1[REDACTED]", cleaned)
    return cleaned


def sanitize_event_data(data: Any) -> Any:
    """Recursively strip secrets, OAuth tokens, and private keys before logging/persistence."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if any(sub in key_lower for sub in SENSITIVE_KEY_SUBSTRINGS):
                sanitized[str(k)] = "[REDACTED]"
            else:
                sanitized[str(k)] = sanitize_event_data(v)
        return sanitized
    if isinstance(data, list):
        return [sanitize_event_data(item) for item in data]
    if isinstance(data, tuple):
        return [sanitize_event_data(item) for item in data]
    if isinstance(data, str):
        return sanitize_text(data)
    return data


class EventManager:
    """Constructs sanitized structured workflow events."""

    def build_event(
        self,
        *,
        event_type: str,
        message: str,
        severity: str = "info",
        stage_type: str | None = None,
        stage_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> WorkflowEventPayload:
        return WorkflowEventPayload(
            event_type=event_type,
            message=sanitize_text(message),
            severity=severity,
            stage_type=stage_type,
            stage_id=stage_id,
            metadata=sanitize_event_data(metadata or {}),
        )
