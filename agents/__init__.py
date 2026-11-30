"""DocuStudio_AI Agent package initialization and default pipeline registration."""

from agents.base import AgentMetadata, BaseAgent
from agents.editor_agent import VideoEditorAgent
from agents.registry import AgentRegistry
from agents.script_agent import ScriptAgent
from agents.thumbnail_agent import ThumbnailAgent
from agents.visual_agent import VisualGenerationAgent
from agents.voice_agent import VoiceAgent
from agents.youtube_agent import YouTubeUploaderAgent

_default_registry: AgentRegistry | None = None


def get_agent_registry() -> AgentRegistry:
    """Return a singleton AgentRegistry pre-populated with the 6 Phase 1 agent stubs."""
    global _default_registry
    if _default_registry is None:
        registry = AgentRegistry()
        registry.register(ScriptAgent())
        registry.register(VoiceAgent())
        registry.register(VisualGenerationAgent())
        registry.register(VideoEditorAgent())
        registry.register(ThumbnailAgent())
        registry.register(YouTubeUploaderAgent())
        _default_registry = registry
    return _default_registry


__all__ = [
    "AgentMetadata",
    "AgentRegistry",
    "BaseAgent",
    "ScriptAgent",
    "ThumbnailAgent",
    "VideoEditorAgent",
    "VisualGenerationAgent",
    "VoiceAgent",
    "YouTubeUploaderAgent",
    "get_agent_registry",
]
