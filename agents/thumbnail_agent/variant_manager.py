"""Versioned thumbnail variant & composition snapshot helpers."""

from __future__ import annotations

import copy
from typing import Any

from agents.thumbnail_agent.schemas import ThumbnailCompositionSpec


def clone_composition_spec(spec: ThumbnailCompositionSpec) -> ThumbnailCompositionSpec:
    return ThumbnailCompositionSpec.from_dict(copy.deepcopy(spec.to_dict()))


def apply_layer_updates(
    spec: ThumbnailCompositionSpec,
    updates: dict[str, Any],
) -> ThumbnailCompositionSpec:
    """Apply non-destructive text, color, logo, crop, or overlay updates cleanly."""
    merged = spec.to_dict()
    for key in (
        "style",
        "source_type",
        "background_asset_id",
        "background_image_path",
        "background_color",
        "accent_color",
        "prompt_used",
        "model_id",
        "width",
        "height",
        "crop",
        "overlay",
        "text_layers",
    ):
        if key in updates and updates[key] is not None:
            merged[key] = updates[key]
    if "logo" in updates:
        merged["logo"] = updates["logo"]
    return ThumbnailCompositionSpec.from_dict(merged)
