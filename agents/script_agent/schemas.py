"""Schemas, validation rules, and duration estimation helpers for the Script Generation Agent."""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

DEFAULT_SCRIPT_FORMATS: tuple[str, ...] = (
    "Documentary",
    "Educational",
    "Informative",
    "Storytelling",
    "Explainer",
    "Top 10 / List",
    "Historical",
    "Technology",
    "News-style narration",
)

DEFAULT_SCRIPT_TONES: tuple[str, ...] = (
    "Professional",
    "Conversational",
    "Serious",
    "Dramatic",
    "Educational",
    "Entertaining",
)

DEFAULT_WRITING_STYLES: tuple[str, ...] = (
    "Analytical Documentary",
    "Narrative Immersion",
    "Investigative Journalism",
    "Concise Explainer",
    "Academic Accessible",
)

WORDS_PER_MINUTE_BY_TONE: dict[str, int] = {
    "documentary": 138,
    "dramatic": 132,
    "serious": 138,
    "professional": 145,
    "educational": 142,
    "conversational": 152,
    "entertaining": 155,
    "news-style narration": 160,
}


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def count_words(text: str) -> int:
    cleaned = (text or "").strip()
    if not cleaned:
        return 0
    return len(re.findall(r"\b[\w'-]+\b", cleaned))


def estimate_narration_seconds(
    text: str,
    *,
    tone: str = "Professional",
    words_per_minute: int | None = None,
) -> float:
    words = count_words(text)
    if words == 0:
        return 0.0
    wpm = words_per_minute or WORDS_PER_MINUTE_BY_TONE.get(tone.strip().lower(), 145)
    wpm = max(80, min(240, int(wpm)))
    return round((words / wpm) * 60.0, 2)


class ScriptAgentError(RuntimeError):
    """Base domain error for Script Generation Agent failures."""

    def __init__(self, message: str, *, code: str = "SCRIPT_GENERATION_FAILED") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class ScriptValidationError(ScriptAgentError):
    """Raised when user inputs or generated script structure fail validation."""

    def __init__(self, message: str, *, code: str = "INVALID_SCRIPT") -> None:
        super().__init__(message, code=code)


class NoCompatibleScriptModelError(ScriptAgentError):
    """Raised when no compatible/cached text generation model is available."""

    def __init__(self, message: str, *, code: str = "NO_COMPATIBLE_TEXT_MODEL") -> None:
        super().__init__(message, code=code)


class ScriptCancelledError(ScriptAgentError):
    """Raised when script generation is cancelled by user request."""

    def __init__(self, message: str = "Script generation cancelled by user.") -> None:
        super().__init__(message, code="SCRIPT_CANCELLED")


@dataclass(slots=True)
class ScriptGenerationInput:
    """Validated configuration payload for generating a structured YouTube script."""

    project_id: str
    topic: str
    title: str | None = None
    language: str = "en"
    target_audience: str = "Curious general audience"
    category: str = "Documentary"
    target_duration_minutes: int = 8
    writing_style: str = "Analytical Documentary"
    tone: str = "Professional"
    script_format: str = "Documentary"
    additional_instructions: str = ""
    include_cta: bool = True
    model_id: str | None = None
    allow_fallback: bool = True

    def validate(self) -> None:
        if not self.project_id or not self.project_id.strip():
            raise ScriptValidationError("project_id is required.", code="INVALID_PROJECT_ID")
        topic = (self.topic or "").strip()
        if len(topic) < 5:
            raise ScriptValidationError(
                "Video topic or idea must be at least 5 characters.",
                code="INVALID_TOPIC",
            )
        if len(topic) > 4000:
            raise ScriptValidationError(
                "Video topic or idea must be under 4000 characters.",
                code="INVALID_TOPIC",
            )
        if not (1 <= int(self.target_duration_minutes) <= 120):
            raise ScriptValidationError(
                "Target video duration must be between 1 and 120 minutes.",
                code="INVALID_DURATION",
            )
        for field_name, val in (
            ("language", self.language),
            ("target_audience", self.target_audience),
            ("category", self.category),
            ("writing_style", self.writing_style),
            ("tone", self.tone),
            ("script_format", self.script_format),
        ):
            if not (val or "").strip():
                raise ScriptValidationError(
                    f"{field_name} must not be empty.",
                    code="INVALID_SCRIPT_CONFIG",
                )

    def to_settings_dict(self) -> dict[str, Any]:
        return {
            "language": self.language.strip(),
            "target_audience": self.target_audience.strip(),
            "category": self.category.strip(),
            "target_duration_minutes": int(self.target_duration_minutes),
            "writing_style": self.writing_style.strip(),
            "tone": self.tone.strip(),
            "script_format": self.script_format.strip(),
            "additional_instructions": self.additional_instructions.strip(),
            "include_cta": bool(self.include_cta),
            "requested_model_id": self.model_id,
            "allow_fallback": bool(self.allow_fallback),
        }


@dataclass(slots=True)
class ScriptSectionData:
    """Single ordered section prepared for narration and future Phase 8 scene planning."""

    section_id: str
    section_title: str
    narration_text: str
    section_order: int
    section_type: str = "body"  # "intro" | "body" | "conclusion"
    word_count: int = 0
    estimated_duration_seconds: float = 0.0

    def recalculate(self, *, tone: str = "Professional") -> None:
        self.section_title = self.section_title.strip() or f"Section {self.section_order}"
        self.narration_text = self.narration_text.strip()
        self.word_count = count_words(self.narration_text)
        self.estimated_duration_seconds = estimate_narration_seconds(
            self.narration_text,
            tone=tone,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, tone: str = "Professional") -> "ScriptSectionData":
        sec = cls(
            section_id=str(raw.get("section_id") or f"sec_{uuid.uuid4().hex[:10]}"),
            section_title=str(raw.get("section_title") or "Untitled Section"),
            narration_text=str(raw.get("narration_text") or ""),
            section_order=int(raw.get("section_order") or 1),
            section_type=str(raw.get("section_type") or "body"),
            word_count=int(raw.get("word_count") or 0),
            estimated_duration_seconds=float(raw.get("estimated_duration_seconds") or 0.0),
        )
        sec.recalculate(tone=tone)
        return sec


@dataclass(slots=True)
class ScriptModelInfo:
    """Exact provenance of the text model used to produce or regenerate a script."""

    model_id: str
    display_name: str
    huggingface_repo: str
    precision: str | None = None
    runtime_session_id: str | None = None
    provider: str = "local"
    fallback_used: bool = False
    fallback_reason: str | None = None
    requested_model_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class StructuredScriptOutput:
    """Canonical structured script output consumed by editor, Voice Agent, and Phase 8."""

    script_id: str
    project_id: str
    title: str
    topic: str
    language: str
    target_audience: str
    category: str
    writing_style: str
    tone: str
    script_format: str
    target_duration_minutes: int
    estimated_duration_seconds: float
    total_word_count: int
    introduction: str
    sections: list[ScriptSectionData]
    conclusion: str
    full_narration_text: str
    model_info: dict[str, Any]
    generation_settings: dict[str, Any]
    created_at: str = field(default_factory=utcnow_iso)

    def recalculate_and_validate(self) -> None:
        ordered = sorted(self.sections, key=lambda s: s.section_order)
        narration_parts: list[str] = []

        if self.introduction.strip():
            narration_parts.append(self.introduction.strip())

        for idx, sec in enumerate(ordered, start=1):
            sec.section_order = idx
            sec.recalculate(tone=self.tone)
            if not sec.narration_text:
                raise ScriptValidationError(
                    f"Section {idx} ('{sec.section_title}') has empty narration text.",
                    code="EMPTY_NARRATION",
                )
            narration_parts.append(sec.narration_text)

        if self.conclusion.strip():
            narration_parts.append(self.conclusion.strip())

        self.sections = ordered
        self.full_narration_text = "\n\n".join(narration_parts).strip()
        if not self.full_narration_text:
            raise ScriptValidationError(
                "Final narration text must not be empty.",
                code="EMPTY_NARRATION",
            )
        self.total_word_count = count_words(self.full_narration_text)
        self.estimated_duration_seconds = estimate_narration_seconds(
            self.full_narration_text,
            tone=self.tone,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["sections"] = [s.to_dict() for s in self.sections]
        return payload
