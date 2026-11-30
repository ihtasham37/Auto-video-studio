"""Schemas, capabilities, and domain exceptions for the Voice Generation Agent."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class AudioGenerationMode(str, Enum):
    """Supported narration audio synthesis workflows."""

    FULL_SCRIPT = "full_script"
    SECTION_BY_SECTION = "section_by_section"
    BATCH_COMBINED = "batch_combined"


class AudioOutputFormat(str, Enum):
    """Supported exported narration audio formats."""

    WAV = "wav"
    MP3 = "mp3"


class VoiceAgentError(RuntimeError):
    """Base error for Voice Generation Agent operations."""

    def __init__(self, message: str, *, code: str = "VOICE_GENERATION_FAILED") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class VoiceValidationError(VoiceAgentError):
    """Raised when voice configuration or generated audio fails validation."""

    def __init__(self, message: str, *, code: str = "INVALID_VOICE_CONFIG") -> None:
        super().__init__(message, code=code)


class VoiceModelUnavailableError(VoiceAgentError):
    """Raised when no compatible/cached TTS model is available."""

    def __init__(self, message: str, *, code: str = "NO_COMPATIBLE_TTS_MODEL") -> None:
        super().__init__(message, code=code)


class VoiceCancelledError(VoiceAgentError):
    """Raised when voice generation is cancelled by user request."""

    def __init__(self, message: str = "Voice generation cancelled by user.") -> None:
        super().__init__(message, code="VOICE_CANCELLED")


class AudioProcessingError(VoiceAgentError):
    """Raised when audio validation, trimming, normalization, or encoding fails."""

    def __init__(self, message: str, *, code: str = "AUDIO_PROCESSING_FAILED") -> None:
        super().__init__(message, code=code)


@dataclass(frozen=True, slots=True)
class VoiceDescriptor:
    """Single voice preset supported by a TTS model."""

    voice_id: str
    name: str
    gender: str | None = None  # "male" | "female" | "neutral" | None
    language: str = "en"
    style: str = "documentary"
    preview_supported: bool = True
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class TTSModelCapabilities:
    """Exact capability matrix for a registered TTS model so UI hides unsupported controls."""

    model_id: str
    display_name: str
    huggingface_repo: str
    supported_languages: list[str]
    supports_gender_selection: bool
    supports_speed: bool
    supports_pitch: bool
    supports_volume: bool
    supports_preview: bool
    supported_formats: list[str]
    supported_sample_rates: list[int]
    voices: list[VoiceDescriptor]
    requires_gpu: bool = False
    cached: bool = False
    loaded: bool = False
    compatible: bool = False
    compatibility_status: str = "unknown_compatibility"
    compatibility_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["voices"] = [v.to_dict() for v in self.voices]
        return payload


@dataclass(slots=True)
class VoiceGenerationInput:
    """Validated input configuration for generating script narration audio."""

    project_id: str
    script_id: str
    model_id: str
    language: str = "en"
    voice_id: str = "narrator_default"
    gender: str | None = None
    speed: float = 1.0
    pitch: float | None = None
    volume: float = 1.0
    output_format: AudioOutputFormat = AudioOutputFormat.WAV
    sample_rate: int = 24000
    pause_between_sections_ms: int = 450
    mode: AudioGenerationMode = AudioGenerationMode.BATCH_COMBINED
    trim_silence: bool = False
    normalize_volume: bool = True
    unload_after: bool = False

    def validate(self, capabilities: TTSModelCapabilities | None = None) -> None:
        if not self.project_id.strip():
            raise VoiceValidationError("project_id is required.")
        if not self.script_id.strip():
            raise VoiceValidationError("script_id is required.")
        if not self.model_id.strip():
            raise VoiceValidationError("model_id is required.")
        if not (0.5 <= float(self.speed) <= 2.0):
            raise VoiceValidationError("Speaking speed must be between 0.5x and 2.0x.")
        if self.pitch is not None and not (-12.0 <= float(self.pitch) <= 12.0):
            raise VoiceValidationError("Pitch shift must be between -12 and +12 semitones.")
        if not (0.1 <= float(self.volume) <= 2.0):
            raise VoiceValidationError("Volume multiplier must be between 0.1 and 2.0.")
        if not (0 <= int(self.pause_between_sections_ms) <= 5000):
            raise VoiceValidationError("Pause between sections must be 0 to 5000 ms.")
        if int(self.sample_rate) not in {16000, 22050, 24000, 44100, 48000}:
            raise VoiceValidationError(
                "Sample rate must be one of 16000, 22050, 24000, 44100, or 48000 Hz."
            )
        if capabilities is not None:
            if (
                capabilities.supported_languages
                and self.language.lower() not in {l.lower() for l in capabilities.supported_languages}
            ):
                raise VoiceValidationError(
                    f"Language '{self.language}' is not supported by '{capabilities.display_name}'. "
                    f"Supported: {', '.join(capabilities.supported_languages)}."
                )
            if self.pitch is not None and abs(self.pitch) > 0.01 and not capabilities.supports_pitch:
                raise VoiceValidationError(
                    f"Pitch adjustment is not supported by '{capabilities.display_name}'."
                )
            if (
                capabilities.supported_sample_rates
                and int(self.sample_rate) not in capabilities.supported_sample_rates
            ):
                raise VoiceValidationError(
                    f"Sample rate {self.sample_rate} Hz is not supported by '{capabilities.display_name}'. "
                    f"Supported: {', '.join(str(r) for r in capabilities.supported_sample_rates)} Hz."
                )

    def to_settings_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "language": self.language,
            "voice_id": self.voice_id,
            "gender": self.gender,
            "speed": float(self.speed),
            "pitch": self.pitch,
            "volume": float(self.volume),
            "output_format": self.output_format.value,
            "sample_rate": int(self.sample_rate),
            "pause_between_sections_ms": int(self.pause_between_sections_ms),
            "mode": self.mode.value,
            "trim_silence": bool(self.trim_silence),
            "normalize_volume": bool(self.normalize_volume),
        }


@dataclass(slots=True)
class VoicePreviewInput:
    """Short preview synthesis request."""

    project_id: str
    model_id: str
    voice_id: str
    language: str = "en"
    sample_text: str = "Welcome to DocuStudio AI. Here is a brief studio voice preview."
    speed: float = 1.0
    pitch: float | None = None
    volume: float = 1.0
    sample_rate: int = 24000
    output_format: AudioOutputFormat = AudioOutputFormat.WAV

    def validate(self) -> None:
        text = (self.sample_text or "").strip()
        if len(text) < 4:
            raise VoiceValidationError("Preview text must be at least 4 characters.")
        if len(text) > 400:
            raise VoiceValidationError("Preview text must not exceed 400 characters.")


@dataclass(slots=True)
class AudioValidationReport:
    """Integrity, decodability, and metadata verification result for generated audio."""

    valid: bool
    file_exists: bool
    file_size_bytes: int
    decodable: bool
    duration_seconds: float
    audio_format: str
    sample_rate: int
    channels: int
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
