"""Agent status and registration schemas."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class AgentId(str, Enum):
    """Canonical identifiers for the six DocuStudio_AI specialized agents."""

    SCRIPT_AGENT = "script_agent"
    VOICE_AGENT = "voice_agent"
    VISUAL_GENERATION_AGENT = "visual_generation_agent"
    VIDEO_EDITOR_AGENT = "video_editor_agent"
    THUMBNAIL_AGENT = "thumbnail_agent"
    YOUTUBE_UPLOADER_AGENT = "youtube_uploader_agent"


class AgentLifecycleState(str, Enum):
    """Execution states for registered agents."""

    REGISTERED = "registered"
    IDLE = "idle"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DISABLED = "disabled"


class AgentStatus(BaseModel):
    """Status snapshot for a single registered pipeline agent."""

    agent_id: AgentId
    name: str
    stage_order: int = Field(..., ge=1, le=6)
    description: str
    state: AgentLifecycleState = AgentLifecycleState.REGISTERED
    implemented: bool = False
    requires_gpu: bool = False
    planned_phase: str
    capabilities: list[str] = Field(default_factory=list)
    last_run_at: datetime | None = None
    error_message: str | None = None
