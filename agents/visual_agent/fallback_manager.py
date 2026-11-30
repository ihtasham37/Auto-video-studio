"""Phase 8 Visual Model Fallback Chain resolution with strict mode and compatibility guards."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.visual_agent.model_selector import build_visual_model_capabilities
from agents.visual_agent.schemas import (
    VisualFallbackCandidateLog,
    VisualFallbackDecision,
    VisualGenerationMode,
    VisualModelCapabilities,
)
from model_manager import (
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelDefinition,
    ModelFallbackManager,
    ModelRegistry,
    PrecisionMode,
)


@dataclass(slots=True)
class ResolvedVisualCandidate:
    """Usable candidate ready for loading/execution in a fallback chain."""

    model: ModelDefinition
    capabilities: VisualModelCapabilities
    precision: PrecisionMode
    gpu_indices: list[int]
    role: str
    compatibility_reason: str


class VisualFallbackResolver:
    """Resolves compatible ordered model candidates for image, I2V, and T2V execution.

    Enforces all Phase 8 fallback rules:
    - Verifies compatibility and required mode support before selecting any candidate.
    - Never silently switches I2V to T2V unless `allow_mode_fallback=True`.
    - Deduplicates candidates so failed models are never retried indefinitely.
    """

    def __init__(
        self,
        *,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        compatibility: ModelCompatibilityAnalyzer | None = None,
        fallback_manager: ModelFallbackManager | None = None,
    ) -> None:
        self._registry = registry
        self._cache = cache_manager
        self._compat = compatibility or ModelCompatibilityAnalyzer()
        self._fallback_mgr = fallback_manager

    @staticmethod
    def _task_key_for_mode(generation_mode: str) -> str:
        if generation_mode == VisualGenerationMode.REFERENCE_IMAGE_ONLY.value:
            return "image_generation"
        if generation_mode == VisualGenerationMode.TEXT_TO_VIDEO.value:
            return "text_to_video"
        return "image_to_video"

    def resolve_candidates(
        self,
        *,
        generation_mode: str,
        hardware: HardwareProfile,
        primary_model_id: str | None = None,
        fallback_model_ids: list[str] | None = None,
        allow_fallback: bool = True,
        allow_mode_fallback: bool = False,
        require_cached: bool = True,
        failed_model_reasons: dict[str, str] | None = None,
    ) -> tuple[list[ResolvedVisualCandidate], VisualFallbackDecision]:
        task_key = self._task_key_for_mode(generation_mode)
        ordered_ids: list[str] = []

        if primary_model_id:
            ordered_ids.append(primary_model_id.strip())
        elif self._fallback_mgr is not None:
            cfg = self._fallback_mgr.get_config(task_key)
            if cfg is not None:
                ordered_ids.extend(cfg.ordered_candidates() if allow_fallback else [cfg.primary_model_id])

        if allow_fallback:
            for fb in fallback_model_ids or []:
                cleaned = fb.strip()
                if cleaned and cleaned not in ordered_ids:
                    ordered_ids.append(cleaned)
            if self._fallback_mgr is not None:
                cfg = self._fallback_mgr.get_config(task_key)
                if cfg is not None and cfg.auto_fallback_enabled:
                    for fb in cfg.ordered_candidates():
                        if fb not in ordered_ids:
                            ordered_ids.append(fb)
            if (
                allow_mode_fallback
                and generation_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value
                and self._fallback_mgr is not None
            ):
                t2v_cfg = self._fallback_mgr.get_config("text_to_video")
                if t2v_cfg is not None:
                    for fb in t2v_cfg.ordered_candidates():
                        if fb not in ordered_ids:
                            ordered_ids.append(fb)
        else:
            ordered_ids = ordered_ids[:1]

        # If nothing configured, scan registry categories matching the mode
        if not ordered_ids:
            if generation_mode == VisualGenerationMode.REFERENCE_IMAGE_ONLY.value:
                cats = (ModelCategory.IMAGE_GENERATION,)
            elif generation_mode == VisualGenerationMode.TEXT_TO_VIDEO.value:
                cats = (ModelCategory.TEXT_TO_VIDEO, ModelCategory.IMAGE_TO_VIDEO)
            else:
                cats = (
                    (ModelCategory.IMAGE_TO_VIDEO, ModelCategory.TEXT_TO_VIDEO)
                    if allow_mode_fallback
                    else (ModelCategory.IMAGE_TO_VIDEO,)
                )
            for c in cats:
                for m in self._registry.list_models(category=c):
                    if m.model_id not in ordered_ids:
                        ordered_ids.append(m.model_id)

        # Deduplicate while preserving strict order
        deduped_ids: list[str] = []
        seen: set[str] = set()
        for mid in ordered_ids:
            if mid and mid not in seen:
                seen.add(mid)
                deduped_ids.append(mid)

        logs: list[VisualFallbackCandidateLog] = []
        usable: list[ResolvedVisualCandidate] = []
        prior_failures = failed_model_reasons or {}

        for idx, model_id in enumerate(deduped_ids):
            role = "primary" if idx == 0 else f"fallback_{idx}"
            if model_id in prior_failures:
                logs.append(
                    VisualFallbackCandidateLog(
                        model_id=model_id,
                        role=role,
                        attempted=True,
                        compatible=False,
                        cached=False,
                        succeeded=False,
                        reason=f"Previously failed in this run: {prior_failures[model_id]}",
                    )
                )
                continue

            model = self._registry.get(model_id)
            if model is None:
                logs.append(
                    VisualFallbackCandidateLog(
                        model_id=model_id,
                        role=role,
                        attempted=False,
                        compatible=False,
                        cached=False,
                        succeeded=False,
                        reason="Model is not registered in Model Registry.",
                    )
                )
                continue

            entry = self._cache.get_entry(model_id, verify_integrity=False)
            is_cached = bool(entry is not None and entry.is_complete)
            report = self._compat.analyze(
                model,
                hardware,
                require_disk_for_download=not is_cached,
                already_cached=is_cached,
            )
            caps = build_visual_model_capabilities(
                model,
                compatibility_report=report,
                cached=is_cached,
                loaded=False,
            )

            mode_ok = caps.supports_mode(generation_mode)
            if (
                not mode_ok
                and allow_mode_fallback
                and generation_mode == VisualGenerationMode.IMAGE_TO_VIDEO.value
                and caps.supports_mode(VisualGenerationMode.TEXT_TO_VIDEO.value)
            ):
                mode_ok = True

            if not mode_ok:
                logs.append(
                    VisualFallbackCandidateLog(
                        model_id=model_id,
                        role=role,
                        attempted=False,
                        compatible=False,
                        cached=is_cached,
                        succeeded=False,
                        reason=(
                            f"Model '{model.display_name}' does not support mode '{generation_mode}' "
                            f"(supports: {', '.join(caps.supported_modes)})."
                        ),
                    )
                )
                continue

            if not report.compatible:
                logs.append(
                    VisualFallbackCandidateLog(
                        model_id=model_id,
                        role=role,
                        attempted=False,
                        compatible=False,
                        cached=is_cached,
                        succeeded=False,
                        reason="; ".join(report.reasons) or f"Incompatible ({report.status.value}).",
                    )
                )
                continue

            if require_cached and not is_cached:
                logs.append(
                    VisualFallbackCandidateLog(
                        model_id=model_id,
                        role=role,
                        attempted=False,
                        compatible=False,
                        cached=False,
                        succeeded=False,
                        reason=f"Model '{model.display_name}' weights are not downloaded in cache.",
                    )
                )
                continue

            precision = report.recommended_precision or model.default_precision
            gpu_indices = list(report.recommended_gpu_indices)
            reason = "; ".join(report.reasons) or "Compatible"
            logs.append(
                VisualFallbackCandidateLog(
                    model_id=model_id,
                    role=role,
                    attempted=False,
                    compatible=True,
                    cached=is_cached,
                    succeeded=False,
                    reason=reason,
                )
            )
            usable.append(
                ResolvedVisualCandidate(
                    model=model,
                    capabilities=caps,
                    precision=precision,
                    gpu_indices=gpu_indices,
                    role=role,
                    compatibility_reason=reason,
                )
            )

        selected_id = usable[0].model.model_id if usable else None
        primary_id = deduped_ids[0] if deduped_ids else None
        used_fallback = bool(selected_id and primary_id and selected_id != primary_id)
        fallback_reason: str | None = None
        if used_fallback and logs:
            fallback_reason = logs[0].reason
        elif selected_id is None and logs:
            fallback_reason = "; ".join(f"{l.model_id}: {l.reason}" for l in logs)

        decision = VisualFallbackDecision(
            selected_model_id=selected_id,
            generation_mode=generation_mode,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            candidates=logs,
        )
        return usable, decision
