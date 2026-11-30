"""Category/task model fallback chain configuration and compatibility resolution."""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from typing import Any

from model_manager.cache import ModelCacheManager
from model_manager.compatibility import ModelCompatibilityAnalyzer
from model_manager.registry import ModelRegistry
from model_manager.schemas import (
    HardwareProfile,
    ModelCategory,
    ModelCompatibilityStatus,
    utcnow_iso,
)


@dataclass(slots=True)
class FallbackConfigRecord:
    """Ordered fallback priority chain for a model category/task."""

    task_key: str
    category: ModelCategory
    primary_model_id: str
    fallback_model_ids: list[str] = field(default_factory=list)
    auto_fallback_enabled: bool = True
    updated_at: str = field(default_factory=utcnow_iso)

    def ordered_candidates(self) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for mid in [self.primary_model_id, *self.fallback_model_ids]:
            cleaned = mid.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                ordered.append(cleaned)
        return ordered

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["category"] = self.category.value
        return payload


@dataclass(slots=True)
class FallbackCandidateEvaluation:
    """Compatibility and cache readiness assessment for a candidate in a fallback chain."""

    model_id: str
    role: str
    compatible: bool
    compatibility_status: ModelCompatibilityStatus
    cached: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["compatibility_status"] = self.compatibility_status.value
        return payload


@dataclass(slots=True)
class FallbackResolutionResult:
    """Resolved primary or fallback model selection with transparent fallback rationale."""

    task_key: str
    category: ModelCategory
    selected_model_id: str | None
    used_fallback: bool
    fallback_reason: str | None
    evaluations: list[FallbackCandidateEvaluation] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_key": self.task_key,
            "category": self.category.value,
            "selected_model_id": self.selected_model_id,
            "used_fallback": self.used_fallback,
            "fallback_reason": self.fallback_reason,
            "evaluations": [e.to_dict() for e in self.evaluations],
        }


DEFAULT_FALLBACK_CONFIGS: list[FallbackConfigRecord] = [
    FallbackConfigRecord(
        task_key="script_llm",
        category=ModelCategory.TEXT_LLM,
        primary_model_id="qwen2.5-7b-instruct",
        fallback_model_ids=["qwen2.5-3b-instruct"],
    ),
    FallbackConfigRecord(
        task_key="image_generation",
        category=ModelCategory.IMAGE_GENERATION,
        primary_model_id="flux-1-schnell",
        fallback_model_ids=["sdxl-base-1.0"],
    ),
    FallbackConfigRecord(
        task_key="image_to_video",
        category=ModelCategory.IMAGE_TO_VIDEO,
        primary_model_id="ltx-video",
        fallback_model_ids=["svd-xt-img2vid"],
    ),
    FallbackConfigRecord(
        task_key="text_to_video",
        category=ModelCategory.TEXT_TO_VIDEO,
        primary_model_id="wan2.1-t2v-1.3b",
        fallback_model_ids=["ltx-video"],
    ),
    FallbackConfigRecord(
        task_key="text_to_speech",
        category=ModelCategory.TEXT_TO_SPEECH,
        primary_model_id="coqui-xtts-v2",
        fallback_model_ids=["suno-bark-small"],
    ),
    FallbackConfigRecord(
        task_key="audio_generation",
        category=ModelCategory.AUDIO_GENERATION,
        primary_model_id="musicgen-small",
        fallback_model_ids=[],
    ),
    FallbackConfigRecord(
        task_key="video_upscaling",
        category=ModelCategory.VIDEO_UPSCALING,
        primary_model_id="realesrgan-x4plus",
        fallback_model_ids=[],
    ),
    FallbackConfigRecord(
        task_key="video_enhancement",
        category=ModelCategory.VIDEO_ENHANCEMENT,
        primary_model_id="rife-frame-interpolator",
        fallback_model_ids=[],
    ),
]


class ModelFallbackManager:
    """Stores ordered fallback chains and resolves the first compatible candidate."""

    def __init__(
        self,
        registry: ModelRegistry,
        cache_manager: ModelCacheManager,
        compatibility_analyzer: ModelCompatibilityAnalyzer | None = None,
    ) -> None:
        self._registry = registry
        self._cache = cache_manager
        self._compat = compatibility_analyzer or ModelCompatibilityAnalyzer()
        self._guard = threading.RLock()
        self._configs: dict[str, FallbackConfigRecord] = {
            cfg.task_key: FallbackConfigRecord(
                task_key=cfg.task_key,
                category=cfg.category,
                primary_model_id=cfg.primary_model_id,
                fallback_model_ids=list(cfg.fallback_model_ids),
                auto_fallback_enabled=cfg.auto_fallback_enabled,
            )
            for cfg in DEFAULT_FALLBACK_CONFIGS
        }

    def list_configs(self) -> list[FallbackConfigRecord]:
        with self._guard:
            return sorted(self._configs.values(), key=lambda c: c.task_key)

    def get_config(self, task_key: str) -> FallbackConfigRecord | None:
        with self._guard:
            return self._configs.get(task_key.strip())

    def set_config(self, config: FallbackConfigRecord) -> FallbackConfigRecord:
        self._registry.require(config.primary_model_id)
        for fb_id in config.fallback_model_ids:
            self._registry.require(fb_id)
        config.updated_at = utcnow_iso()
        with self._guard:
            self._configs[config.task_key] = config
        return config

    def resolve(
        self,
        task_key: str,
        hardware: HardwareProfile,
        *,
        require_cached: bool = False,
    ) -> FallbackResolutionResult:
        with self._guard:
            cfg = self._configs.get(task_key.strip())
        if cfg is None:
            raise KeyError(f"Fallback chain for task '{task_key}' is not configured.")

        evaluations: list[FallbackCandidateEvaluation] = []
        selected: str | None = None
        primary_failure_reason: str | None = None

        candidates = cfg.ordered_candidates() if cfg.auto_fallback_enabled else [cfg.primary_model_id]
        for idx, model_id in enumerate(candidates):
            role = "primary" if idx == 0 else f"fallback_{idx}"
            model = self._registry.get(model_id)
            if model is None:
                evaluations.append(
                    FallbackCandidateEvaluation(
                        model_id=model_id,
                        role=role,
                        compatible=False,
                        compatibility_status=ModelCompatibilityStatus.UNKNOWN_COMPATIBILITY,
                        cached=False,
                        reason="Model is not registered.",
                    )
                )
                if idx == 0:
                    primary_failure_reason = "Primary model is not registered."
                continue

            cache_entry = self._cache.get_entry(model_id, verify_integrity=False)
            is_cached = bool(cache_entry is not None and cache_entry.is_complete)
            report = self._compat.analyze(
                model,
                hardware,
                require_disk_for_download=not is_cached,
                already_cached=is_cached,
            )

            usable = report.compatible and (is_cached or not require_cached)
            reason = (
                "; ".join(report.reasons)
                if report.reasons
                else (
                    "Model weights not downloaded in cache."
                    if require_cached and not is_cached
                    else "Compatible"
                )
            )
            if require_cached and not is_cached and report.compatible:
                reason = "Hardware compatible, but model weights are not cached locally/on worker."

            evaluations.append(
                FallbackCandidateEvaluation(
                    model_id=model_id,
                    role=role,
                    compatible=usable,
                    compatibility_status=report.status,
                    cached=is_cached,
                    reason=reason,
                )
            )
            if idx == 0 and not usable:
                primary_failure_reason = reason
            if usable and selected is None:
                selected = model_id

        used_fallback = selected is not None and selected != cfg.primary_model_id
        return FallbackResolutionResult(
            task_key=cfg.task_key,
            category=cfg.category,
            selected_model_id=selected,
            used_fallback=used_fallback,
            fallback_reason=primary_failure_reason if used_fallback else (
                None if selected == cfg.primary_model_id else (primary_failure_reason or "No compatible model found in fallback chain.")
            ),
            evaluations=evaluations,
        )
