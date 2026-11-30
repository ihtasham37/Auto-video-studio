"""Structured logging configuration for DocuStudio_AI backend."""

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

_SENSITIVE_KEY_RE = re.compile(
    r"(password|secret|token|authorization|api_key|apikey|access_token|refresh_token|client_secret|bearer|credential|pepper|encryption_key)",
    re.IGNORECASE,
)
_INLINE_SECRET_PATTERNS = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-~+/=]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\b(ds_pair_|ds_sess_)[A-Za-z0-9_\-]+"), r"\1[REDACTED]"),
    (re.compile(r"\b(ya29\.[A-Za-z0-9_\-.]+)"), "[REDACTED_OAUTH_TOKEN]"),
    (re.compile(r"\b(1//[A-Za-z0-9_\-]+)"), "[REDACTED_REFRESH_TOKEN]"),
    (re.compile(r"\b(hf_[A-Za-z0-9]{10,})"), "[REDACTED_HF_TOKEN]"),
)


def redact_sensitive_text(value: str) -> str:
    """Scrub known credential/bearer token patterns from free-form text."""
    text = value
    for pattern, replacement in _INLINE_SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_sensitive_data(obj: Any) -> Any:
    """Recursively mask sensitive dictionary keys and inline credential patterns."""
    if isinstance(obj, dict):
        sanitized: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            if _SENSITIVE_KEY_RE.search(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = redact_sensitive_data(v)
        return sanitized
    if isinstance(obj, (list, tuple)):
        return [redact_sensitive_data(item) for item in obj]
    if isinstance(obj, str):
        return redact_sensitive_text(obj)
    return obj


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with automatic secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
        }
        if hasattr(record, "request_id"):
            payload["request_id"] = getattr(record, "request_id")
        if hasattr(record, "extra_data"):
            payload["context"] = redact_sensitive_data(getattr(record, "extra_data"))
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root and uvicorn loggers with structured JSON output."""
    root_logger = logging.getLogger()
    root_logger.setLevel(level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredJsonFormatter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.addHandler(handler)
        uv_logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a named structured logger."""
    return logging.getLogger(name)
