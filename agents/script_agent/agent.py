"""Phase 7 Script Generation Agent integrated with Model Manager and DocuStudio Agent Registry."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from agents.base import AgentMetadata, BaseAgent
from agents.script_agent.generator import (
    TextInferenceBackend,
    TransformersTextBackend,
    build_script_prompts,
    build_section_regeneration_prompts,
    parse_llm_script_response,
    parse_regenerated_section,
    resolve_text_model_for_script,
)
from agents.script_agent.schemas import (
    ScriptAgentError,
    ScriptCancelledError,
    ScriptGenerationInput,
    ScriptModelInfo,
    ScriptSectionData,
    StructuredScriptOutput,
)
from model_manager import (
    HardwareProfile,
    ModelCacheManager,
    ModelCompatibilityAnalyzer,
    ModelFallbackManager,
    ModelLifecycleManager,
    ModelRegistry,
    PrecisionMode,
)

logger = logging.getLogger("docustudio.agents.script")


class ScriptAgent(BaseAgent):
    """Generates, validates, and refines structured YouTube documentary scripts."""

    implemented = True

    metadata = AgentMetadata(
        agent_id="script_agent",
        name="Script Agent",
        stage_order=1,
        description="Generates structured YouTube scripts with hooks, timed narration sections, versioning, and approval.",
        requires_gpu=False,
        planned_phase="Phase 7",
        capabilities=(
            "topic_structuring",
            "script_generation",
            "section_regeneration",
            "versioned_editing",
        ),
    )

    def __init__(
        self,
        *,
        text_backend: TextInferenceBackend | None = None,
    ) -> None:
        super().__init__()
        self._text_backend: TextInferenceBackend = text_backend or TransformersTextBackend()

    def describe(self) -> AgentMetadata:
        return self.metadata

    def generate_script(
        self,
        req: ScriptGenerationInput,
        *,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        compatibility: ModelCompatibilityAnalyzer | None = None,
        fallback_manager: ModelFallbackManager | None = None,
        runtime_session_id: str | None = None,
        script_id: str | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[float, str], None] | None = None,
        unload_after: bool = False,
    ) -> StructuredScriptOutput:
        self.mark_running()
        try:
            if progress_callback:
                progress_callback(5.0, "Validating script configuration...")
            req.validate()

            if cancel_event is not None and cancel_event.is_set():
                raise ScriptCancelledError()

            compat = compatibility or ModelCompatibilityAnalyzer()
            if progress_callback:
                progress_callback(15.0, "Checking compatible text-generation models...")

            model, precision, gpu_indices, used_fallback, fallback_reason = resolve_text_model_for_script(
                registry=registry,
                cache_manager=cache_manager,
                compatibility=compat,
                hardware=hardware,
                requested_model_id=req.model_id,
                allow_fallback=req.allow_fallback,
                fallback_manager=fallback_manager,
            )

            if cancel_event is not None and cancel_event.is_set():
                raise ScriptCancelledError()

            if progress_callback:
                progress_callback(30.0, f"Loading model '{model.display_name}' ({precision.value})...")

            loaded = lifecycle_manager.load_model(
                model.model_id,
                hardware=hardware,
                runtime_session_id=runtime_session_id,
                precision=precision,
                target_gpu_index=gpu_indices[0] if gpu_indices else None,
            )
            cache_entry = cache_manager.get_entry(model.model_id, verify_integrity=False)
            if cache_entry is None:
                raise ScriptAgentError(
                    f"Model cache entry disappeared for '{model.model_id}'.",
                    code="MODEL_NOT_DOWNLOADED",
                )

            if cancel_event is not None and cancel_event.is_set():
                raise ScriptCancelledError()

            if progress_callback:
                progress_callback(50.0, "Generating structured script sections...")

            system_prompt, user_prompt = build_script_prompts(req)
            max_tokens = max(900, min(4096, int(req.target_duration_minutes) * 260))

            raw_output = self._text_backend.generate_text(
                model=model,
                cache_path=cache_entry.local_path,
                precision=loaded.precision,
                gpu_indices=list(loaded.gpu_indices),
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_new_tokens=max_tokens,
                cancel_event=cancel_event,
            )

            if progress_callback:
                progress_callback(85.0, "Organizing sections and estimating narration duration...")

            model_info = ScriptModelInfo(
                model_id=model.model_id,
                display_name=model.display_name,
                huggingface_repo=model.huggingface_repo,
                precision=loaded.precision.value,
                runtime_session_id=runtime_session_id,
                provider=hardware.provider,
                fallback_used=used_fallback,
                fallback_reason=fallback_reason,
                requested_model_id=req.model_id,
            )
            structured = parse_llm_script_response(
                raw_output,
                req=req,
                model_info=model_info,
                script_id=script_id,
            )

            if unload_after:
                lifecycle_manager.unload_model(model.model_id, runtime_session_id=runtime_session_id)

            if progress_callback:
                progress_callback(100.0, "Script generated and validated.")
            self.mark_completed()
            return structured
        except Exception as exc:
            self.mark_failed(str(exc))
            logger.warning("ScriptAgent generation failed: %s", exc)
            raise

    def regenerate_section(
        self,
        *,
        script_title: str,
        topic: str,
        language: str,
        writing_style: str,
        tone: str,
        section: ScriptSectionData,
        instructions: str,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        lifecycle_manager: ModelLifecycleManager,
        hardware: HardwareProfile,
        requested_model_id: str | None = None,
        allow_fallback: bool = True,
        fallback_manager: ModelFallbackManager | None = None,
        runtime_session_id: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[ScriptSectionData, ScriptModelInfo]:
        self.mark_running()
        try:
            compat = ModelCompatibilityAnalyzer()
            model, precision, gpu_indices, used_fallback, fallback_reason = resolve_text_model_for_script(
                registry=registry,
                cache_manager=cache_manager,
                compatibility=compat,
                hardware=hardware,
                requested_model_id=requested_model_id,
                allow_fallback=allow_fallback,
                fallback_manager=fallback_manager,
            )
            loaded = lifecycle_manager.load_model(
                model.model_id,
                hardware=hardware,
                runtime_session_id=runtime_session_id,
                precision=precision,
                target_gpu_index=gpu_indices[0] if gpu_indices else None,
            )
            cache_entry = cache_manager.get_entry(model.model_id, verify_integrity=False)
            if cache_entry is None:
                raise ScriptAgentError(
                    f"Model cache entry missing for '{model.model_id}'.",
                    code="MODEL_NOT_DOWNLOADED",
                )

            system_prompt, user_prompt = build_section_regeneration_prompts(
                title=script_title,
                topic=topic,
                language=language,
                writing_style=writing_style,
                tone=tone,
                section_title=section.section_title,
                current_narration=section.narration_text,
                instructions=instructions,
            )
            raw = self._text_backend.generate_text(
                model=model,
                cache_path=cache_entry.local_path,
                precision=loaded.precision,
                gpu_indices=list(loaded.gpu_indices),
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_new_tokens=900,
                cancel_event=cancel_event,
            )
            new_title, new_text = parse_regenerated_section(raw, fallback_title=section.section_title)
            updated = ScriptSectionData(
                section_id=section.section_id,
                section_title=new_title,
                narration_text=new_text,
                section_order=section.section_order,
                section_type=section.section_type,
            )
            updated.recalculate(tone=tone)
            model_info = ScriptModelInfo(
                model_id=model.model_id,
                display_name=model.display_name,
                huggingface_repo=model.huggingface_repo,
                precision=loaded.precision.value,
                runtime_session_id=runtime_session_id,
                provider=hardware.provider,
                fallback_used=used_fallback,
                fallback_reason=fallback_reason,
                requested_model_id=requested_model_id,
            )
            self.mark_completed()
            return updated, model_info
        except Exception as exc:
            self.mark_failed(str(exc))
            raise

    @staticmethod
    def render_markdown(script: StructuredScriptOutput) -> str:
        lines: list[str] = [
            f"# {script.title}",
            "",
            f"- Topic: {script.topic}",
            f"- Language: {script.language} | Style: {script.writing_style} | Tone: {script.tone} | Format: {script.script_format}",
            f"- Estimated Duration: {script.estimated_duration_seconds:.1f}s | Word Count: {script.total_word_count}",
            "",
        ]
        if script.introduction.strip():
            lines.extend(["## Introduction & Hook", "", script.introduction.strip(), ""])
        for sec in script.sections:
            lines.extend(
                [
                    f"## {sec.section_order}. {sec.section_title}",
                    "",
                    sec.narration_text.strip(),
                    "",
                ]
            )
        if script.conclusion.strip():
            lines.extend(["## Conclusion", "", script.conclusion.strip(), ""])
        return "\n".join(lines).strip() + "\n"
