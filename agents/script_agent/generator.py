"""Prompt construction, structured parsing, and Hugging Face LLM inference for ScriptAgent."""

from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Protocol

from agents.script_agent.schemas import (
    NoCompatibleScriptModelError,
    ScriptAgentError,
    ScriptCancelledError,
    ScriptGenerationInput,
    ScriptModelInfo,
    ScriptSectionData,
    ScriptValidationError,
    StructuredScriptOutput,
    utcnow_iso,
)
from model_manager import (
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelDefinition,
    ModelFallbackManager,
    ModelLifecycleManager,
    ModelRegistry,
    PrecisionMode,
)


class TextInferenceBackend(Protocol):
    """Protocol for executing text generation on a verified cached model."""

    def generate_text(
        self,
        *,
        model: ModelDefinition,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        system_prompt: str,
        user_prompt: str,
        max_new_tokens: int,
        cancel_event: threading.Event | None = None,
    ) -> str:
        ...


class TransformersTextBackend:
    """Real Hugging Face Transformers causal-LM backend using cached weights on disk."""

    def generate_text(
        self,
        *,
        model: ModelDefinition,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        system_prompt: str,
        user_prompt: str,
        max_new_tokens: int,
        cancel_event: threading.Event | None = None,
    ) -> str:
        if cancel_event is not None and cancel_event.is_set():
            raise ScriptCancelledError()

        try:
            import torch  # type: ignore
            from transformers import (  # type: ignore
                AutoModelForCausalLM,
                AutoTokenizer,
                StoppingCriteria,
                StoppingCriteriaList,
            )
        except ImportError as exc:
            raise ScriptAgentError(
                "Required Python packages 'torch' and 'transformers' are not installed on this runtime.",
                code="MISSING_DEPENDENCIES",
            ) from exc

        weight_dir = Path(cache_path)
        if not weight_dir.exists() or not any(weight_dir.iterdir()):
            raise ScriptAgentError(
                f"Cached weights for '{model.display_name}' were not found at '{cache_path}'.",
                code="MODEL_NOT_DOWNLOADED",
            )

        dtype_map = {
            PrecisionMode.BF16: getattr(torch, "bfloat16", torch.float16),
            PrecisionMode.FP16: torch.float16,
            PrecisionMode.FP32: torch.float32,
        }
        torch_dtype = dtype_map.get(precision, torch.float16)
        use_cuda = bool(gpu_indices) and bool(getattr(torch, "cuda", None) and torch.cuda.is_available())
        if not use_cuda and torch_dtype == torch.float16:
            torch_dtype = torch.float32

        load_kwargs: dict[str, Any] = {
            "local_files_only": True,
            "trust_remote_code": False,
        }
        if precision == PrecisionMode.INT8:
            load_kwargs["load_in_8bit"] = True
        elif precision == PrecisionMode.INT4:
            load_kwargs["load_in_4bit"] = True
        else:
            load_kwargs["torch_dtype"] = torch_dtype

        if use_cuda:
            load_kwargs["device_map"] = {"": f"cuda:{gpu_indices[0]}"} if len(gpu_indices) == 1 else "auto"

        tokenizer = AutoTokenizer.from_pretrained(str(weight_dir), local_files_only=True)
        lm = AutoModelForCausalLM.from_pretrained(str(weight_dir), **load_kwargs)
        if not use_cuda and "device_map" not in load_kwargs:
            lm = lm.to("cpu")

        if hasattr(tokenizer, "apply_chat_template"):
            prompt_text = tokenizer.apply_chat_template(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                tokenize=False,
                add_generation_prompt=True,
            )
        else:
            prompt_text = f"System:\n{system_prompt}\n\nUser:\n{user_prompt}\n\nAssistant:\n"

        inputs = tokenizer(prompt_text, return_tensors="pt")
        target_device = next(lm.parameters()).device
        inputs = {k: v.to(target_device) for k, v in inputs.items()}

        class _CancelCriteria(StoppingCriteria):
            def __call__(self, input_ids: Any, scores: Any, **kwargs: Any) -> bool:
                return bool(cancel_event is not None and cancel_event.is_set())

        stopping = StoppingCriteriaList([_CancelCriteria()]) if cancel_event is not None else None
        with torch.no_grad():
            output_ids = lm.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=True,
                temperature=0.7,
                top_p=0.9,
                stopping_criteria=stopping,
            )

        if cancel_event is not None and cancel_event.is_set():
            raise ScriptCancelledError()

        prompt_len = inputs["input_ids"].shape[1]
        generated_ids = output_ids[0][prompt_len:]
        decoded = tokenizer.decode(generated_ids, skip_special_tokens=True)
        if not decoded or not decoded.strip():
            raise ScriptAgentError(
                f"Model '{model.display_name}' returned an empty generation response.",
                code="EMPTY_GENERATION",
            )
        return decoded.strip()


def build_script_prompts(req: ScriptGenerationInput) -> tuple[str, str]:
    """Build deterministic system and user prompts strictly scoped to Phase 7 narration."""
    approx_words = max(140, int(req.target_duration_minutes) * 145)
    section_count = max(3, min(10, int(round(req.target_duration_minutes / 1.5))))
    cta_instruction = (
        "Include a clear, natural call-to-action at the end of the conclusion."
        if req.include_cta
        else "Close cleanly without a generic subscribe call-to-action."
    )

    system_prompt = (
        "You are an expert YouTube scriptwriter for DocuStudio_AI. "
        "Write pure spoken narration organized cleanly for voice-over synthesis. "
        "Do NOT include camera directions, B-roll notes, image generation prompts, or sound effect cues. "
        "Respond ONLY with valid JSON matching the exact schema requested."
    )

    user_prompt = (
        f"Create a structured {req.script_format} script in language '{req.language}'.\n"
        f"Topic / Idea: {req.topic.strip()}\n"
        f"Requested Title: {(req.title or 'Generate a compelling title').strip()}\n"
        f"Category / Niche: {req.category}\n"
        f"Target Audience: {req.target_audience}\n"
        f"Writing Style: {req.writing_style}\n"
        f"Tone: {req.tone}\n"
        f"Target Duration: ~{req.target_duration_minutes} minutes (~{approx_words} spoken words)\n"
        f"Target Body Sections: {section_count}\n"
        f"Ending Guidance: {cta_instruction}\n"
        f"Additional Instructions: {req.additional_instructions.strip() or 'None'}\n\n"
        "Return strict JSON with keys:\n"
        '{\n'
        '  "title": "Final video title",\n'
        '  "introduction": "Engaging opening hook and introduction spoken narration",\n'
        '  "sections": [\n'
        '    {"section_title": "Section heading", "narration_text": "Spoken narration paragraphs..."}\n'
        "  ],\n"
        '  "conclusion": "Closing narration and call-to-action if requested"\n'
        "}"
    )
    return system_prompt, user_prompt


def build_section_regeneration_prompts(
    *,
    title: str,
    topic: str,
    language: str,
    writing_style: str,
    tone: str,
    section_title: str,
    current_narration: str,
    instructions: str = "",
) -> tuple[str, str]:
    system_prompt = (
        "You are an expert YouTube script editor for DocuStudio_AI. "
        "Rewrite ONLY the requested section as clean spoken narration. "
        "Do NOT include visual prompts, camera cues, or markdown formatting. "
        "Return JSON: {\"section_title\": \"...\", \"narration_text\": \"...\"}."
    )
    user_prompt = (
        f"Video Title: {title}\n"
        f"Topic: {topic}\n"
        f"Language: {language}\n"
        f"Style: {writing_style} | Tone: {tone}\n"
        f"Section Title: {section_title}\n"
        f"Current Narration:\n{current_narration}\n\n"
        f"Revision Instructions: {instructions.strip() or 'Improve clarity, narrative pacing, and engagement.'}"
    )
    return system_prompt, user_prompt


def parse_llm_script_response(
    raw_text: str,
    *,
    req: ScriptGenerationInput,
    model_info: ScriptModelInfo,
    script_id: str | None = None,
) -> StructuredScriptOutput:
    """Parse JSON (or fallback markdown headings) into a validated StructuredScriptOutput."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise ScriptValidationError("LLM returned empty script output.", code="EMPTY_NARRATION")

    parsed_json: dict[str, Any] | None = None
    json_match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if json_match:
        try:
            candidate = json.loads(json_match.group(0))
            if isinstance(candidate, dict):
                parsed_json = candidate
        except json.JSONDecodeError:
            parsed_json = None

    title = (req.title or "").strip()
    introduction = ""
    conclusion = ""
    raw_sections: list[dict[str, str]] = []

    if parsed_json is not None:
        title = str(parsed_json.get("title") or title or req.topic[:80]).strip()
        introduction = str(
            parsed_json.get("introduction")
            or parsed_json.get("hook")
            or parsed_json.get("opening_hook")
            or ""
        ).strip()
        conclusion = str(
            parsed_json.get("conclusion")
            or parsed_json.get("outro")
            or parsed_json.get("ending")
            or ""
        ).strip()
        secs = parsed_json.get("sections") or parsed_json.get("body_sections") or []
        if isinstance(secs, list):
            for idx, item in enumerate(secs, start=1):
                if isinstance(item, dict):
                    stitle = str(item.get("section_title") or item.get("title") or f"Section {idx}").strip()
                    stext = str(item.get("narration_text") or item.get("text") or item.get("content") or "").strip()
                    if stext:
                        raw_sections.append({"section_title": stitle, "narration_text": stext})
    else:
        # Structured markdown heading fallback
        blocks = re.split(r"\n#{1,3}\s+", f"\n{cleaned}")
        chunks = [b.strip() for b in blocks if b.strip()]
        if not title:
            title = req.topic.strip()[:90]
        if len(chunks) >= 3:
            introduction = _strip_heading_line(chunks[0])
            conclusion = _strip_heading_line(chunks[-1])
            for idx, block in enumerate(chunks[1:-1], start=1):
                lines = block.splitlines()
                heading = lines[0].strip("#: ") if lines else f"Section {idx}"
                body = "\n".join(lines[1:]).strip() if len(lines) > 1 else block
                if body:
                    raw_sections.append({"section_title": heading, "narration_text": body})
        elif chunks:
            raw_sections.append({"section_title": "Main Narration", "narration_text": cleaned})

    if not raw_sections:
        if introduction:
            raw_sections.append({"section_title": "Main Narration", "narration_text": introduction})
            introduction = ""
        else:
            raise ScriptValidationError(
                "Generated script did not contain any structured narration sections.",
                code="INVALID_SCRIPT_STRUCTURE",
            )

    if not introduction and len(raw_sections) > 1:
        introduction = raw_sections[0]["narration_text"]
        raw_sections = raw_sections[1:]

    section_objs = [
        ScriptSectionData(
            section_id=f"sec_{uuid.uuid4().hex[:10]}",
            section_title=item["section_title"],
            narration_text=item["narration_text"],
            section_order=idx,
            section_type="body",
        )
        for idx, item in enumerate(raw_sections, start=1)
    ]

    output = StructuredScriptOutput(
        script_id=script_id or f"scr_{uuid.uuid4().hex[:12]}",
        project_id=req.project_id,
        title=title or req.topic.strip()[:90],
        topic=req.topic.strip(),
        language=req.language.strip(),
        target_audience=req.target_audience.strip(),
        category=req.category.strip(),
        writing_style=req.writing_style.strip(),
        tone=req.tone.strip(),
        script_format=req.script_format.strip(),
        target_duration_minutes=int(req.target_duration_minutes),
        estimated_duration_seconds=0.0,
        total_word_count=0,
        introduction=introduction,
        sections=section_objs,
        conclusion=conclusion,
        full_narration_text="",
        model_info=model_info.to_dict(),
        generation_settings=req.to_settings_dict(),
        created_at=utcnow_iso(),
    )
    output.recalculate_and_validate()
    return output


def parse_regenerated_section(raw_text: str, *, fallback_title: str) -> tuple[str, str]:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise ScriptValidationError("Regenerated section narration must not be empty.", code="EMPTY_NARRATION")
    json_match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if json_match:
        try:
            obj = json.loads(json_match.group(0))
            if isinstance(obj, dict) and obj.get("narration_text"):
                return (
                    str(obj.get("section_title") or fallback_title).strip(),
                    str(obj["narration_text"]).strip(),
                )
        except json.JSONDecodeError:
            pass
    return fallback_title, cleaned


def _strip_heading_line(block: str) -> str:
    lines = block.splitlines()
    if len(lines) > 1 and len(lines[0]) < 80:
        return "\n".join(lines[1:]).strip()
    return block.strip()


def resolve_text_model_for_script(
    *,
    registry: ModelRegistry,
    cache_manager: ModelCacheManager,
    compatibility: ModelCompatibilityAnalyzer,
    hardware: HardwareProfile,
    requested_model_id: str | None = None,
    allow_fallback: bool = True,
    fallback_manager: ModelFallbackManager | None = None,
) -> tuple[ModelDefinition, PrecisionMode, list[int], bool, str | None]:
    """Resolve a compatible, cached text_llm model without silently switching unrecorded."""
    if not hardware.runtime_connected:
        raise NoCompatibleScriptModelError(
            "Runtime is disconnected. Connect a Google Colab, Kaggle, or Local runtime before generating scripts.",
            code="RUNTIME_NOT_CONNECTED",
        )

    candidates: list[ModelDefinition] = []
    primary_expected_id: str | None = None
    if requested_model_id:
        model = registry.get(requested_model_id)
        if model is None:
            raise NoCompatibleScriptModelError(
                f"Requested text model '{requested_model_id}' was not found in the Model Registry.",
                code="MODEL_NOT_FOUND",
            )
        if model.category != ModelCategory.TEXT_LLM:
            raise NoCompatibleScriptModelError(
                f"Model '{model.display_name}' belongs to '{model.category.value}', not 'text_llm'.",
                code="INCOMPATIBLE_MODEL_TASK",
            )
        primary_expected_id = model.model_id
        candidates.append(model)
    elif fallback_manager is not None:
        fb_cfg = fallback_manager.get_config("script_llm")
        if fb_cfg and fb_cfg.category == ModelCategory.TEXT_LLM:
            primary_expected_id = fb_cfg.primary_model_id
            for mid in [fb_cfg.primary_model_id, *fb_cfg.fallback_model_ids]:
                m = registry.get(mid)
                if m is not None and m.category == ModelCategory.TEXT_LLM and m not in candidates:
                    candidates.append(m)

    if allow_fallback:
        if fallback_manager is not None:
            fb_cfg = fallback_manager.get_config("script_llm")
            if fb_cfg and fb_cfg.category == ModelCategory.TEXT_LLM:
                for mid in [fb_cfg.primary_model_id, *fb_cfg.fallback_model_ids]:
                    m = registry.get(mid)
                    if m is not None and m.category == ModelCategory.TEXT_LLM and m not in candidates:
                        candidates.append(m)
        for m in registry.list_models(category=ModelCategory.TEXT_LLM):
            if m not in candidates:
                candidates.append(m)

    rejection_reasons: list[str] = []
    for idx, candidate in enumerate(candidates):
        cache_entry = cache_manager.get_entry(candidate.model_id, verify_integrity=True)
        if cache_entry is None or not cache_entry.is_complete:
            rejection_reasons.append(f"{candidate.model_id}: model weights not downloaded/cached")
            if requested_model_id and idx == 0 and not allow_fallback:
                break
            continue

        report = compatibility.analyze(candidate, hardware, already_cached=True)
        if not report.compatible:
            rejection_reasons.append(
                f"{candidate.model_id}: {', '.join(report.reasons) or report.status.value}"
            )
            if requested_model_id and idx == 0 and not allow_fallback:
                break
            continue

        used_fallback = bool(primary_expected_id and candidate.model_id != primary_expected_id)
        fallback_reason = (
            f"Primary model '{primary_expected_id}' unavailable ({rejection_reasons[0]}); fell back to '{candidate.model_id}'."
            if used_fallback and rejection_reasons
            else None
        )
        precision = report.recommended_precision or candidate.default_precision
        return candidate, precision, list(report.recommended_gpu_indices), used_fallback, fallback_reason

    summary = "; ".join(rejection_reasons) if rejection_reasons else "No text_llm models registered."
    raise NoCompatibleScriptModelError(
        f"No compatible cached text-generation model available: {summary}",
        code="NO_COMPATIBLE_TEXT_MODEL",
    )
