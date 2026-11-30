"""TTS model capability catalog and real local/worker speech synthesis backends."""

from __future__ import annotations

import os
import threading
import wave
from pathlib import Path
from typing import Any, Protocol

from agents.voice_agent.audio_processor import is_mp3_encoder_available
from agents.voice_agent.schemas import (
    AudioOutputFormat,
    TTSModelCapabilities,
    VoiceAgentError,
    VoiceCancelledError,
    VoiceDescriptor,
)
from model_manager import (
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelDefinition,
    ModelRegistry,
)


def _builtin_tts_capability_specs() -> dict[str, dict[str, Any]]:
    """Accurate capability profiles matching each supported TTS model architecture."""
    formats = ["wav", "mp3"] if is_mp3_encoder_available() else ["wav"]
    return {
        "coqui-xtts-v2": {
            "supported_languages": [
                "en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "ko", "hi",
            ],
            "supports_gender_selection": True,
            "supports_speed": True,
            "supports_pitch": False,  # XTTS v2 exposes speed, not native pitch shifting
            "supports_volume": True,
            "supports_preview": True,
            "supported_formats": formats,
            "supported_sample_rates": [22050, 24000, 44100],
            "voices": [
                VoiceDescriptor(
                    voice_id="xtts_doc_male_en",
                    name="Marcus (Documentary Baritone)",
                    gender="male",
                    language="en",
                    style="documentary",
                    preview_supported=True,
                    description="Measured, authoritative documentary narrator voice.",
                ),
                VoiceDescriptor(
                    voice_id="xtts_doc_female_en",
                    name="Elena (Documentary Clear)",
                    gender="female",
                    language="en",
                    style="documentary",
                    preview_supported=True,
                    description="Crisp, balanced editorial voice suited for science and history.",
                ),
                VoiceDescriptor(
                    voice_id="xtts_story_neutral_en",
                    name="Rowan (Storytelling Warm)",
                    gender="neutral",
                    language="en",
                    style="storytelling",
                    preview_supported=True,
                    description="Conversational narrative pacing for long-form explainers.",
                ),
            ],
        },
        "suno-bark-small": {
            "supported_languages": ["en", "de", "es", "fr", "hi", "it", "ja", "ko", "pl", "pt", "ru", "tr", "zh"],
            "supports_gender_selection": True,
            "supports_speed": False,  # Bark does not provide native speaking rate control
            "supports_pitch": False,
            "supports_volume": True,
            "supports_preview": True,
            "supported_formats": formats,
            "supported_sample_rates": [24000, 44100],
            "voices": [
                VoiceDescriptor(
                    voice_id="v2/en_speaker_6",
                    name="Bark Speaker 6 (Male Studio)",
                    gender="male",
                    language="en",
                    style="informative",
                    preview_supported=True,
                    description="Expressive male voice preset from Bark v2 speaker embeddings.",
                ),
                VoiceDescriptor(
                    voice_id="v2/en_speaker_9",
                    name="Bark Speaker 9 (Female Studio)",
                    gender="female",
                    language="en",
                    style="informative",
                    preview_supported=True,
                    description="Clear female voice preset from Bark v2 speaker embeddings.",
                ),
                VoiceDescriptor(
                    voice_id="v2/en_speaker_3",
                    name="Bark Speaker 3 (Neutral Calm)",
                    gender="neutral",
                    language="en",
                    style="explainer",
                    preview_supported=True,
                    description="Balanced neutral explainer preset.",
                ),
            ],
        },
    }


def build_tts_capabilities(
    model: ModelDefinition,
    *,
    hardware: HardwareProfile,
    compatibility: ModelCompatibilityAnalyzer,
    cached: bool,
    loaded: bool,
) -> TTSModelCapabilities:
    specs_map = _builtin_tts_capability_specs()
    spec = specs_map.get(model.model_id)
    formats = ["wav", "mp3"] if is_mp3_encoder_available() else ["wav"]
    if spec is None:
        spec = {
            "supported_languages": ["en"],
            "supports_gender_selection": False,
            "supports_speed": False,
            "supports_pitch": False,
            "supports_volume": True,
            "supports_preview": True,
            "supported_formats": formats,
            "supported_sample_rates": [24000],
            "voices": [
                VoiceDescriptor(
                    voice_id="default",
                    name=f"{model.display_name} Default",
                    gender="neutral",
                    language="en",
                    style="default",
                    preview_supported=True,
                    description="Default voice provided by this custom TTS model.",
                )
            ],
        }

    report = compatibility.analyze(model, hardware, already_cached=cached)
    reason = "; ".join(report.reasons) if report.reasons else report.verification_note
    return TTSModelCapabilities(
        model_id=model.model_id,
        display_name=model.display_name,
        huggingface_repo=model.huggingface_repo,
        supported_languages=list(spec["supported_languages"]),
        supports_gender_selection=bool(spec["supports_gender_selection"]),
        supports_speed=bool(spec["supports_speed"]),
        supports_pitch=bool(spec["supports_pitch"]),
        supports_volume=bool(spec["supports_volume"]),
        supports_preview=bool(spec["supports_preview"]),
        supported_formats=list(spec["supported_formats"]),
        supported_sample_rates=list(spec["supported_sample_rates"]),
        voices=list(spec["voices"]),
        requires_gpu=model.requires_cuda,
        cached=cached,
        loaded=loaded,
        compatible=report.compatible,
        compatibility_status=report.status.value,
        compatibility_reason=reason,
    )


class TTSSynthesizerBackend(Protocol):
    """Protocol for synthesizing spoken audio from text into a WAV file."""

    def synthesize_to_wav(
        self,
        *,
        model: ModelDefinition,
        cache_path: str,
        text: str,
        language: str,
        voice_id: str,
        speed: float,
        sample_rate: int,
        gpu_indices: list[int],
        output_wav_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        ...


class RealTTSSynthesizer:
    """Real neural TTS backend using cached Coqui XTTS-v2 or Hugging Face Bark weights."""

    def synthesize_to_wav(
        self,
        *,
        model: ModelDefinition,
        cache_path: str,
        text: str,
        language: str,
        voice_id: str,
        speed: float,
        sample_rate: int,
        gpu_indices: list[int],
        output_wav_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        if cancel_event is not None and cancel_event.is_set():
            raise VoiceCancelledError()

        weight_dir = Path(cache_path)
        if not weight_dir.exists() or not any(weight_dir.iterdir()):
            raise VoiceAgentError(
                f"Model weights for '{model.display_name}' were not found in cache '{cache_path}'.",
                code="MODEL_NOT_DOWNLOADED",
            )

        output_wav_path.parent.mkdir(parents=True, exist_ok=True)

        if "bark" in model.model_id or "bark" in model.huggingface_repo.lower():
            return self._run_bark(
                model=model,
                weight_dir=weight_dir,
                text=text,
                voice_id=voice_id,
                gpu_indices=gpu_indices,
                output_wav_path=output_wav_path,
                cancel_event=cancel_event,
            )

        if "xtts" in model.model_id or "xtts" in model.huggingface_repo.lower():
            return self._run_coqui_xtts(
                model=model,
                weight_dir=weight_dir,
                text=text,
                language=language,
                voice_id=voice_id,
                speed=speed,
                gpu_indices=gpu_indices,
                output_wav_path=output_wav_path,
                cancel_event=cancel_event,
            )

        # Generic Hugging Face transformers text-to-audio pipeline fallback for custom TTS models
        return self._run_hf_pipeline_tts(
            model=model,
            weight_dir=weight_dir,
            text=text,
            gpu_indices=gpu_indices,
            output_wav_path=output_wav_path,
            cancel_event=cancel_event,
        )

    def _run_bark(
        self,
        *,
        model: ModelDefinition,
        weight_dir: Path,
        text: str,
        voice_id: str,
        gpu_indices: list[int],
        output_wav_path: Path,
        cancel_event: threading.Event | None,
    ) -> Path:
        try:
            import numpy as np  # type: ignore
            import torch  # type: ignore
            from transformers import AutoProcessor, BarkModel  # type: ignore
        except ImportError as exc:
            raise VoiceAgentError(
                "Bark TTS requires 'torch', 'transformers', and 'numpy' installed on the runtime.",
                code="MISSING_DEPENDENCIES",
            ) from exc

        if cancel_event is not None and cancel_event.is_set():
            raise VoiceCancelledError()

        device = (
            f"cuda:{gpu_indices[0]}"
            if gpu_indices and getattr(torch, "cuda", None) and torch.cuda.is_available()
            else "cpu"
        )
        processor = AutoProcessor.from_pretrained(str(weight_dir), local_files_only=True)
        bark = BarkModel.from_pretrained(str(weight_dir), local_files_only=True).to(device)

        preset = voice_id if voice_id.startswith("v2/") else "v2/en_speaker_6"
        inputs = processor(text, voice_preset=preset)
        inputs = {k: v.to(device) for k, v in inputs.items()}
        with torch.no_grad():
            audio_arr = bark.generate(**inputs)

        if cancel_event is not None and cancel_event.is_set():
            raise VoiceCancelledError()

        pcm = audio_arr.cpu().numpy().squeeze()
        sr = int(getattr(bark.generation_config, "sample_rate", 24000) or 24000)
        pcm_norm = np.clip(pcm, -1.0, 1.0)
        pcm16 = (pcm_norm * 32767.0).astype(np.int16)
        with wave.open(str(output_wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm16.tobytes())
        return output_wav_path

    def _run_coqui_xtts(
        self,
        *,
        model: ModelDefinition,
        weight_dir: Path,
        text: str,
        language: str,
        voice_id: str,
        speed: float,
        gpu_indices: list[int],
        output_wav_path: Path,
        cancel_event: threading.Event | None,
    ) -> Path:
        try:
            import torch  # type: ignore
            from TTS.api import TTS  # type: ignore
        except ImportError as exc:
            raise VoiceAgentError(
                "Coqui XTTS-v2 requires the 'TTS' (Coqui TTS) and 'torch' packages on the active runtime. "
                "Install Coqui TTS on your Colab/Kaggle worker or use Suno Bark Small.",
                code="MISSING_DEPENDENCIES",
            ) from exc

        if cancel_event is not None and cancel_event.is_set():
            raise VoiceCancelledError()

        use_gpu = bool(gpu_indices) and bool(getattr(torch, "cuda", None) and torch.cuda.is_available())
        config_path = weight_dir / "config.json"
        if not config_path.exists():
            raise VoiceAgentError(
                f"Coqui XTTS config.json not found in '{weight_dir}'. Re-download '{model.model_id}'.",
                code="MODEL_CACHE_CORRUPTED",
            )
        tts = TTS(model_path=str(weight_dir), config_path=str(config_path), progress_bar=False, gpu=use_gpu)
        kwargs: dict[str, Any] = {
            "text": text,
            "file_path": str(output_wav_path),
            "language": language,
            "speed": float(speed),
        }
        speakers = getattr(tts, "speakers", None) or []
        if voice_id in speakers:
            kwargs["speaker"] = voice_id
        elif speakers:
            kwargs["speaker"] = speakers[0]
        tts.tts_to_file(**kwargs)
        return output_wav_path

    def _run_hf_pipeline_tts(
        self,
        *,
        model: ModelDefinition,
        weight_dir: Path,
        text: str,
        gpu_indices: list[int],
        output_wav_path: Path,
        cancel_event: threading.Event | None,
    ) -> Path:
        try:
            import numpy as np  # type: ignore
            import torch  # type: ignore
            from transformers import pipeline  # type: ignore
        except ImportError as exc:
            raise VoiceAgentError(
                "Custom Hugging Face TTS synthesis requires 'torch', 'transformers', and 'numpy'.",
                code="MISSING_DEPENDENCIES",
            ) from exc

        if cancel_event is not None and cancel_event.is_set():
            raise VoiceCancelledError()

        device = (
            gpu_indices[0]
            if gpu_indices and getattr(torch, "cuda", None) and torch.cuda.is_available()
            else -1
        )
        synth = pipeline("text-to-speech", model=str(weight_dir), device=device)
        res = synth(text)
        audio = np.asarray(res["audio"], dtype=np.float32).squeeze()
        sr = int(res.get("sampling_rate") or 24000)
        pcm16 = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
        with wave.open(str(output_wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm16.tobytes())
        return output_wav_path
