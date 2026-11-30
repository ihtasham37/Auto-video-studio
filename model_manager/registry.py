"""AI Model Registry combining curated built-in entries and custom model registrations."""

from __future__ import annotations

import threading
from typing import Iterable

from model_manager.catalog import get_builtin_model_definitions
from model_manager.schemas import (
    ModelCategory,
    ModelDefinition,
    validate_huggingface_repo_id,
    validate_model_id,
)


class ModelRegistry:
    """Thread-safe registry for built-in and custom AI model metadata."""

    def __init__(self, custom_models: Iterable[ModelDefinition] | None = None) -> None:
        self._lock = threading.RLock()
        self._builtins: dict[str, ModelDefinition] = {
            item.model_id: item for item in get_builtin_model_definitions()
        }
        self._custom: dict[str, ModelDefinition] = {}
        if custom_models:
            for model in custom_models:
                self._custom[model.model_id] = model

    def list_models(
        self,
        *,
        category: ModelCategory | None = None,
        search: str | None = None,
    ) -> list[ModelDefinition]:
        with self._lock:
            combined: dict[str, ModelDefinition] = {**self._builtins, **self._custom}
            items = list(combined.values())

        if category is not None:
            items = [m for m in items if m.category == category]
        if search and search.strip():
            term = search.strip().lower()
            items = [
                m
                for m in items
                if term in m.model_id.lower()
                or term in m.display_name.lower()
                or term in m.huggingface_repo.lower()
                or term in m.description.lower()
                or any(term in tag.lower() for tag in m.tags)
            ]
        items.sort(key=lambda m: (m.category.value, not m.is_builtin, m.display_name.lower()))
        return items

    def get(self, model_id: str) -> ModelDefinition | None:
        cleaned = (model_id or "").strip()
        if not cleaned:
            return None
        with self._lock:
            return self._custom.get(cleaned) or self._builtins.get(cleaned)

    def require(self, model_id: str) -> ModelDefinition:
        model = self.get(model_id)
        if model is None:
            raise KeyError(f"Model '{model_id}' is not registered in the DocuStudio_AI model registry.")
        return model

    def register_custom(self, definition: ModelDefinition) -> ModelDefinition:
        validate_model_id(definition.model_id)
        validate_huggingface_repo_id(definition.huggingface_repo)
        with self._lock:
            if definition.model_id in self._builtins:
                raise ValueError(
                    f"Model ID '{definition.model_id}' is reserved by a built-in catalog entry."
                )
            definition.is_builtin = False
            self._custom[definition.model_id] = definition
            return definition

    def remove_custom(self, model_id: str) -> bool:
        with self._lock:
            if model_id in self._builtins:
                raise ValueError("Built-in catalog models cannot be deleted from the registry.")
            return self._custom.pop(model_id, None) is not None

    def replace_custom_models(self, models: Iterable[ModelDefinition]) -> None:
        with self._lock:
            self._custom = {m.model_id: m for m in models if m.model_id not in self._builtins}
