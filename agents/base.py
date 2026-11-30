"""Base contract and metadata definitions for DocuStudio_AI pipeline agents."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class AgentMetadata:
    """Immutable descriptor for a registered pipeline agent."""

    agent_id: str
    name: str
    stage_order: int
    description: str
    requires_gpu: bool
    planned_phase: str
    capabilities: tuple[str, ...] = field(default_factory=tuple)


class BaseAgent(ABC):
    """Abstract base class for all six DocuStudio_AI specialized agents."""

    metadata: AgentMetadata
    implemented: bool = False

    def __init__(self) -> None:
        self._state: str = "idle" if self.implemented else "registered"
        self._last_run_at: str | None = None
        self._error_message: str | None = None

    @abstractmethod
    def describe(self) -> AgentMetadata:
        """Return immutable metadata describing this agent's role and requirements."""

    def mark_running(self) -> None:
        from datetime import datetime, timezone

        self._state = "running"
        self._error_message = None
        self._last_run_at = datetime.now(timezone.utc).isoformat()

    def mark_completed(self) -> None:
        from datetime import datetime, timezone

        self._state = "completed"
        self._error_message = None
        self._last_run_at = datetime.now(timezone.utc).isoformat()

    def mark_failed(self, error_message: str) -> None:
        from datetime import datetime, timezone

        self._state = "failed"
        self._error_message = error_message
        self._last_run_at = datetime.now(timezone.utc).isoformat()

    def health_check(self) -> dict[str, Any]:
        """Return readiness and execution status for the agent registration."""
        return {
            "agent_id": self.metadata.agent_id,
            "state": self._state if self.implemented else "registered",
            "implemented": bool(self.implemented),
            "planned_phase": self.metadata.planned_phase,
            "last_run_at": self._last_run_at,
            "error_message": self._error_message,
        }

