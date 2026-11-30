"""Phase 7 Voice Generation Agent package exports."""

from agents.voice_agent.agent import (
    SectionAudioResult,
    VoiceAgent,
    VoiceBatchExecutionResult,
)
from agents.voice_agent.audio_processor import (
    concatenate_audio_files,
    export_audio,
    inspect_and_validate_audio,
    is_ffmpeg_available,
    is_ffprobe_available,
    is_mp3_encoder_available,
    normalize_volume_audio,
    trim_silence_audio,
)
from agents.voice_agent.schemas import (
    AudioGenerationMode,
    AudioOutputFormat,
    AudioProcessingError,
    AudioValidationReport,
    TTSModelCapabilities,
    VoiceAgentError,
    VoiceCancelledError,
    VoiceDescriptor,
    VoiceGenerationInput,
    VoiceModelUnavailableError,
    VoicePreviewInput,
    VoiceValidationError,
)
from agents.voice_agent.tts_engine import (
    RealTTSSynthesizer,
    TTSSynthesizerBackend,
    build_tts_capabilities,
)

__all__ = [
    "AudioGenerationMode",
    "AudioOutputFormat",
    "AudioProcessingError",
    "AudioValidationReport",
    "RealTTSSynthesizer",
    "SectionAudioResult",
    "TTSModelCapabilities",
    "TTSSynthesizerBackend",
    "VoiceAgent",
    "VoiceAgentError",
    "VoiceBatchExecutionResult",
    "VoiceCancelledError",
    "VoiceDescriptor",
    "VoiceGenerationInput",
    "VoiceModelUnavailableError",
    "VoicePreviewInput",
    "VoiceValidationError",
    "build_tts_capabilities",
    "concatenate_audio_files",
    "export_audio",
    "inspect_and_validate_audio",
    "is_ffmpeg_available",
    "is_ffprobe_available",
    "is_mp3_encoder_available",
    "normalize_volume_audio",
    "trim_silence_audio",
]
