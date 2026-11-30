"""Phase 7 Voice Generation Agent integrated with Model Manager, Audio Processor, and Agent Registry."""

from __future__ import annotations

import logging
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from agents.base import AgentMetadata, BaseAgent
from agents.voice_agent.audio_processor import (
    concatenate_audio_files,
    export_audio,
    inspect_and_validate_audio,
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
)
from agents.voice_agent.tts_engine import (
    RealTTSSynthesizer,
    TTSSynthesizerBackend,
    build_tts_capabilities,
)
from model_manager import (
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelLifecycleManager,
    ModelRegistry,
)

logger = logging.getLogger("docustudio.agents.voice")


@dataclass(slots=True)
class SectionAudioResult:
    """Result for a single synthesized script section."""

    section_id: str
    section_order: int
    section_title: str
    success: bool
    file_path: Path | None = None
    validation: AudioValidationReport | None = None
    error_message: str | None = None


@dataclass(slots=True)
class VoiceBatchExecutionResult:
    """Outcome of synthesizing full script, section-by-section, or batch-combined audio."""

    section_results: list[SectionAudioResult]
    combined_file_path: Path | None
    combined_validation: AudioValidationReport | None
    completed_count: int
    failed_count: int
    cancelled: bool = False


class VoiceAgent(BaseAgent):
    """Synthesizes validated narration audio and voice previews using Model Manager TTS models."""

    implemented = True

    metadata = AgentMetadata(
        agent_id="voice_agent",
        name="Voice Agent",
        stage_order=2,
        description="Converts approved narration scripts into validated WAV/MP3 voice-over tracks via compatible TTS models.",
        requires_gpu=True,
        planned_phase="Phase 7",
        capabilities=(
            "tts_synthesis",
            "voice_preview",
            "section_retry",
            "audio_post_processing",
        ),
    )

    def __init__(
        self,
        *,
        synthesizer: TTSSynthesizerBackend | None = None,
    ) -> None:
        super().__init__()
        self._synthesizer: TTSSynthesizerBackend = synthesizer or RealTTSSynthesizer()

    def describe(self) -> AgentMetadata:
        return self.metadata

    def discover_tts_models(
        self,
        *,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        compatibility: ModelCompatibilityAnalyzer | None = None,
        cached_model_ids: set[str] | None = None,
        loaded_model_ids: set[str] | None = None,
    ) -> list[TTSModelCapabilities]:
        compat = compatibility or ModelCompatibilityAnalyzer()
        tts_models = registry.list_models(category=ModelCategory.TEXT_TO_SPEECH)
        results: list[TTSModelCapabilities] = []
        for model in tts_models:
            if cached_model_ids is not None:
                is_cached = model.model_id in cached_model_ids
            else:
                entry = cache_manager.get_entry(model.model_id, verify_integrity=False)
                is_cached = bool(entry and entry.is_complete)
            if loaded_model_ids is not None:
                is_loaded = model.model_id in loaded_model_ids
            else:
                is_loaded = lifecycle_manager.get_loaded(model.model_id) is not None
            results.append(
                build_tts_capabilities(
                    model,
                    hardware=hardware,
                    compatibility=compat,
                    cached=is_cached,
                    loaded=is_loaded,
                )
            )
        return results

    def get_model_capabilities(
        self,
        model_id: str,
        *,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        compatibility: ModelCompatibilityAnalyzer | None = None,
        cached_model_ids: set[str] | None = None,
        loaded_model_ids: set[str] | None = None,
    ) -> TTSModelCapabilities:
        for cap in self.discover_tts_models(
            registry=registry,
            cache_manager=cache_manager,
            lifecycle_manager=lifecycle_manager,
            hardware=hardware,
            compatibility=compatibility,
            cached_model_ids=cached_model_ids,
            loaded_model_ids=loaded_model_ids,
        ):
            if cap.model_id == model_id:
                return cap
        raise VoiceModelUnavailableError(
            f"TTS model '{model_id}' is not registered in the Model Registry.",
            code="MODEL_NOT_FOUND",
        )

    def get_voices_for_model(
        self,
        model_id: str,
        *,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        language: str | None = None,
        gender: str | None = None,
    ) -> list[VoiceDescriptor]:
        caps = self.get_model_capabilities(
            model_id,
            registry=registry,
            cache_manager=cache_manager,
            lifecycle_manager=lifecycle_manager,
            hardware=hardware,
        )
        voices = caps.voices
        if language:
            lang_l = language.strip().lower()
            filtered = [v for v in voices if v.language.lower() == lang_l]
            if filtered:
                voices = filtered
        if gender and caps.supports_gender_selection:
            g_l = gender.strip().lower()
            voices = [v for v in voices if (v.gender or "").lower() == g_l]
        return voices

    def _prepare_model_for_synthesis(
        self,
        *,
        model_id: str,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        runtime_session_id: str | None,
    ) -> tuple[Any, str, list[int]]:
        if not hardware.runtime_connected:
            raise VoiceModelUnavailableError(
                "Runtime is disconnected. Connect a Colab, Kaggle, or Local GPU runtime before generating audio.",
                code="RUNTIME_NOT_CONNECTED",
            )
        model = registry.get(model_id)
        if model is None or model.category != ModelCategory.TEXT_TO_SPEECH:
            raise VoiceModelUnavailableError(
                f"'{model_id}' is not a registered text-to-speech model.",
                code="NO_COMPATIBLE_TTS_MODEL",
            )
        cache_entry = cache_manager.get_entry(model_id, verify_integrity=True)
        if cache_entry is None or not cache_entry.is_complete:
            raise VoiceModelUnavailableError(
                f"TTS model '{model.display_name}' is not downloaded in the active runtime cache. Download it first.",
                code="MODEL_NOT_DOWNLOADED",
            )
        loaded = lifecycle_manager.load_model(
            model_id,
            hardware=hardware,
            runtime_session_id=runtime_session_id,
        )
        return model, cache_entry.local_path, list(loaded.gpu_indices)

    def generate_preview(
        self,
        req: VoicePreviewInput,
        *,
        output_dir: Path,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        runtime_session_id: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[Path, AudioValidationReport, TTSModelCapabilities]:
        req.validate()
        caps = self.get_model_capabilities(
            req.model_id,
            registry=registry,
            cache_manager=cache_manager,
            lifecycle_manager=lifecycle_manager,
            hardware=hardware,
        )
        if not caps.supports_preview:
            raise VoiceAgentError(
                f"Model '{caps.display_name}' does not support short voice preview generation.",
                code="PREVIEW_NOT_SUPPORTED",
            )

        self.mark_running()
        try:
            model, cache_path, gpu_indices = self._prepare_model_for_synthesis(
                model_id=req.model_id,
                registry=registry,
                cache_manager=cache_manager,
                lifecycle_manager=lifecycle_manager,
                hardware=hardware,
                runtime_session_id=runtime_session_id,
            )
            output_dir.mkdir(parents=True, exist_ok=True)
            raw_wav = output_dir / f"preview_raw_{req.voice_id.replace('/', '_')}.wav"
            self._synthesizer.synthesize_to_wav(
                model=model,
                cache_path=cache_path,
                text=req.sample_text.strip(),
                language=req.language,
                voice_id=req.voice_id,
                speed=req.speed if caps.supports_speed else 1.0,
                sample_rate=req.sample_rate,
                gpu_indices=gpu_indices,
                output_wav_path=raw_wav,
                cancel_event=cancel_event,
            )

            final_path = raw_wav
            if req.volume != 1.0 or req.output_format != AudioOutputFormat.WAV or req.sample_rate:
                target_ext = req.output_format.value
                processed_path = output_dir / f"preview_{req.voice_id.replace('/', '_')}.{target_ext}"
                if req.volume != 1.0:
                    normalize_volume_audio(
                        raw_wav,
                        processed_path,
                        volume_multiplier=req.volume,
                    )
                else:
                    export_audio(
                        raw_wav,
                        processed_path,
                        output_format=target_ext,
                        sample_rate=req.sample_rate,
                    )
                if processed_path != raw_wav:
                    raw_wav.unlink(missing_ok=True)
                final_path = processed_path

            validation = inspect_and_validate_audio(
                final_path,
                expected_format=req.output_format.value,
            )
            if not validation.valid:
                raise AudioProcessingError(
                    "; ".join(validation.issues) or "Voice preview audio failed validation.",
                    code="AUDIO_VALIDATION_FAILED",
                )
            self.mark_completed()
            return final_path, validation, caps
        except Exception as exc:
            self.mark_failed(str(exc))
            raise

    def generate_sections(
        self,
        req: VoiceGenerationInput,
        *,
        sections: list[dict[str, Any]],
        work_dir: Path,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        runtime_session_id: str | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[float, str, SectionAudioResult | None], None] | None = None,
    ) -> VoiceBatchExecutionResult:
        """Synthesize ordered script sections with per-section failure isolation and validation."""
        if not sections:
            raise VoiceAgentError("No script sections supplied for narration synthesis.", code="EMPTY_NARRATION")

        caps = self.get_model_capabilities(
            req.model_id,
            registry=registry,
            cache_manager=cache_manager,
            lifecycle_manager=lifecycle_manager,
            hardware=hardware,
        )
        req.validate(capabilities=caps)

        self.mark_running()
        work_dir.mkdir(parents=True, exist_ok=True)

        try:
            model, cache_path, gpu_indices = self._prepare_model_for_synthesis(
                model_id=req.model_id,
                registry=registry,
                cache_manager=cache_manager,
                lifecycle_manager=lifecycle_manager,
                hardware=hardware,
                runtime_session_id=runtime_session_id,
            )

            ordered_sections = sorted(sections, key=lambda s: int(s["section_order"]))
            section_results: list[SectionAudioResult] = []
            successful_wavs: list[Path] = []
            total = len(ordered_sections)
            cancelled = False

            for idx, sec in enumerate(ordered_sections, start=1):
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break

                sec_id = str(sec["section_id"])
                sec_order = int(sec["section_order"])
                sec_title = str(sec.get("section_title") or f"Section {sec_order}")
                text = str(sec.get("narration_text") or "").strip()

                if not text:
                    res = SectionAudioResult(
                        section_id=sec_id,
                        section_order=sec_order,
                        section_title=sec_title,
                        success=False,
                        error_message="Section narration text is empty.",
                    )
                    section_results.append(res)
                    if progress_callback:
                        progress_callback((idx / total) * 85.0, f"Section {sec_order} failed: empty text", res)
                    continue

                raw_wav = work_dir / f"section_{sec_order:03d}_{sec_id}_raw.wav"
                try:
                    self._synthesizer.synthesize_to_wav(
                        model=model,
                        cache_path=cache_path,
                        text=text,
                        language=req.language,
                        voice_id=req.voice_id,
                        speed=req.speed if caps.supports_speed else 1.0,
                        sample_rate=req.sample_rate,
                        gpu_indices=gpu_indices,
                        output_wav_path=raw_wav,
                        cancel_event=cancel_event,
                    )

                    active_wav = raw_wav
                    if req.trim_silence:
                        trimmed_wav = work_dir / f"section_{sec_order:03d}_{sec_id}_trim.wav"
                        trim_silence_audio(active_wav, trimmed_wav)
                        active_wav = trimmed_wav
                    if req.normalize_volume or abs(req.volume - 1.0) > 0.01:
                        norm_wav = work_dir / f"section_{sec_order:03d}_{sec_id}_norm.wav"
                        normalize_volume_audio(active_wav, norm_wav, volume_multiplier=req.volume)
                        active_wav = norm_wav

                    # Export final per-section format if needed
                    final_section_path = active_wav
                    if req.output_format != AudioOutputFormat.WAV:
                        final_section_path = work_dir / f"section_{sec_order:03d}_{sec_id}.{req.output_format.value}"
                        validation = export_audio(
                            active_wav,
                            final_section_path,
                            output_format=req.output_format.value,
                            sample_rate=req.sample_rate,
                        )
                    else:
                        if req.sample_rate:
                            resampled_wav = work_dir / f"section_{sec_order:03d}_{sec_id}.wav"
                            validation = export_audio(
                                active_wav,
                                resampled_wav,
                                output_format="wav",
                                sample_rate=req.sample_rate,
                            )
                            final_section_path = resampled_wav
                        else:
                            validation = inspect_and_validate_audio(final_section_path, expected_format="wav")

                    if not validation.valid:
                        raise AudioProcessingError(
                            "; ".join(validation.issues) or "Generated section audio failed validation.",
                            code="AUDIO_VALIDATION_FAILED",
                        )

                    successful_wavs.append(active_wav)
                    res = SectionAudioResult(
                        section_id=sec_id,
                        section_order=sec_order,
                        section_title=sec_title,
                        success=True,
                        file_path=final_section_path,
                        validation=validation,
                    )
                    section_results.append(res)
                    if progress_callback:
                        progress_callback(
                            (idx / total) * 85.0,
                            f"Completed section {idx}/{total}: {sec_title}",
                            res,
                        )
                except VoiceCancelledError:
                    cancelled = True
                    break
                except Exception as sec_exc:
                    res = SectionAudioResult(
                        section_id=sec_id,
                        section_order=sec_order,
                        section_title=sec_title,
                        success=False,
                        error_message=str(sec_exc),
                    )
                    section_results.append(res)
                    if progress_callback:
                        progress_callback(
                            (idx / total) * 85.0,
                            f"Section {sec_order} failed: {sec_exc}",
                            res,
                        )

            combined_path: Path | None = None
            combined_validation: AudioValidationReport | None = None
            failed_count = sum(1 for r in section_results if not r.success)
            completed_count = sum(1 for r in section_results if r.success)

            if (
                not cancelled
                and failed_count == 0
                and successful_wavs
                and req.mode in {AudioGenerationMode.BATCH_COMBINED, AudioGenerationMode.FULL_SCRIPT}
            ):
                if progress_callback:
                    progress_callback(92.0, "Concatenating and validating master narration audio...", None)
                combined_target = work_dir / f"narration_master.{req.output_format.value}"
                combined_validation = concatenate_audio_files(
                    successful_wavs,
                    combined_target,
                    pause_ms=req.pause_between_sections_ms,
                    target_sample_rate=req.sample_rate,
                    output_format=req.output_format.value,
                    normalize_final=req.normalize_volume,
                    trim_section_silence=False,
                )
                if not combined_validation.valid:
                    raise AudioProcessingError(
                        "; ".join(combined_validation.issues) or "Combined narration failed validation.",
                        code="AUDIO_VALIDATION_FAILED",
                    )
                combined_path = combined_target

            if req.unload_after:
                lifecycle_manager.unload_model(model.model_id, runtime_session_id=runtime_session_id)

            if cancelled:
                self.mark_failed("Voice generation cancelled by user.")
            elif failed_count > 0:
                self.mark_failed(f"{failed_count} section(s) failed during synthesis.")
            else:
                self.mark_completed()
                if progress_callback:
                    progress_callback(100.0, "Narration audio generated and validated.", None)

            return VoiceBatchExecutionResult(
                section_results=section_results,
                combined_file_path=combined_path,
                combined_validation=combined_validation,
                completed_count=completed_count,
                failed_count=failed_count,
                cancelled=cancelled,
            )
        except Exception as exc:
            self.mark_failed(str(exc))
            raise
