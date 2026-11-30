"""Central registry for DocuStudio_AI pipeline agents."""

from agents.base import AgentMetadata, BaseAgent


class AgentRegistry:
    """In-memory registry holding Phase 1+ pipeline agent registrations."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        """Register an agent instance by its unique agent_id."""
        meta = agent.describe()
        if meta.agent_id in self._agents:
            raise ValueError(f"Agent '{meta.agent_id}' is already registered.")
        self._agents[meta.agent_id] = agent

    def get(self, agent_id: str) -> BaseAgent | None:
        """Retrieve a registered agent by ID."""
        return self._agents.get(agent_id)

    def list_all(self) -> list[BaseAgent]:
        """Return all registered agent instances sorted by pipeline stage order."""
        return sorted(
            self._agents.values(),
            key=lambda agent: agent.describe().stage_order,
        )

    def list_metadata(self) -> list[AgentMetadata]:
        """Return all registered agent descriptors sorted by pipeline stage order."""
        return sorted(
            (agent.describe() for agent in self._agents.values()),
            key=lambda meta: meta.stage_order,
        )

    def count(self) -> int:
        """Return the total number of registered agents."""
        return len(self._agents)
