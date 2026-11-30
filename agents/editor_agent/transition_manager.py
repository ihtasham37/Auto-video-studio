"""FFmpeg transition catalog, adjacency/duration validation, and xfade transition chain builder."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from agents.editor_agent.schemas import (
    TimelineClip,
    TimelineTransition,
    TransitionType,
    UnsupportedTransitionError,
)


@dataclass(frozen=True, slots=True)
class TransitionCatalogItem:
    transition_type: str
    label: str
    xfade_name: str | None
    description: str
    min_duration_ms: int = 100
    max_duration_ms: int = 3000
    default_duration_ms: int = 500

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


TRANSITION_CATALOG: dict[str, TransitionCatalogItem] = {
    TransitionType.CUT.value: TransitionCatalogItem(
        transition_type=TransitionType.CUT.value,
        label="Hard Cut",
        xfade_name=None,
        description="Instant frame-accurate cut between clips with zero overlap.",
        min_duration_ms=0,
        max_duration_ms=0,
        default_duration_ms=0,
    ),
    TransitionType.CROSSFADE.value: TransitionCatalogItem(
        transition_type=TransitionType.CROSSFADE.value,
        label="Crossfade",
        xfade_name="fade",
        description="Smooth alpha cross-dissolve between adjacent clips.",
        default_duration_ms=600,
    ),
    TransitionType.DISSOLVE.value: TransitionCatalogItem(
        transition_type=TransitionType.DISSOLVE.value,
        label="Dissolve",
        xfade_name="dissolve",
        description="Soft filmic pixel-blend dissolve between scenes.",
        default_duration_ms=650,
    ),
    TransitionType.DIP_TO_BLACK.value: TransitionCatalogItem(
        transition_type=TransitionType.DIP_TO_BLACK.value,
        label="Dip to Black",
        xfade_name="fadeblack",
        description="Fades outgoing clip briefly to black before revealing incoming clip.",
        default_duration_ms=800,
    ),
    TransitionType.FADE_IN.value: TransitionCatalogItem(
        transition_type=TransitionType.FADE_IN.value,
        label="Fade In",
        xfade_name="fade",
        description="Gentle fade transition emphasizing incoming scene reveal.",
        default_duration_ms=600,
    ),
    TransitionType.FADE_OUT.value: TransitionCatalogItem(
        transition_type=TransitionType.FADE_OUT.value,
        label="Fade Out",
        xfade_name="fadeblack",
        description="Gentle fade-through-black transition closing the prior scene.",
        default_duration_ms=600,
    ),
    TransitionType.WIPE.value: TransitionCatalogItem(
        transition_type=TransitionType.WIPE.value,
        label="Wipe Left",
        xfade_name="wipeleft",
        description="Directional horizontal wipe across the frame.",
        default_duration_ms=500,
    ),
    TransitionType.SLIDE.value: TransitionCatalogItem(
        transition_type=TransitionType.SLIDE.value,
        label="Slide Left",
        xfade_name="slideleft",
        description="Smooth sliding push transition between scenes.",
        default_duration_ms=500,
    ),
}


def list_supported_transitions() -> list[dict[str, Any]]:
    return [item.to_dict() for item in TRANSITION_CATALOG.values()]


def validate_transition(
    transition: TimelineTransition,
    *,
    ordered_clips: list[TimelineClip],
) -> TransitionCatalogItem:
    """Validate transition type, clip adjacency, and duration bounds against adjacent clips."""
    t_type = transition.transition_type
    if t_type not in TRANSITION_CATALOG:
        raise UnsupportedTransitionError(
            f"Unsupported transition type '{t_type}'. Allowed: {', '.join(TRANSITION_CATALOG.keys())}."
        )
    spec = TRANSITION_CATALOG[t_type]

    clip_idx = {c.clip_id: idx for idx, c in enumerate(ordered_clips)}
    if transition.from_clip_id not in clip_idx or transition.to_clip_id not in clip_idx:
        raise UnsupportedTransitionError(
            f"Transition '{transition.transition_id}' references unknown clips "
            f"('{transition.from_clip_id}' -> '{transition.to_clip_id}')."
        )
    idx_a = clip_idx[transition.from_clip_id]
    idx_b = clip_idx[transition.to_clip_id]
    if idx_b != idx_a + 1:
        raise UnsupportedTransitionError(
            "Transitions may only connect two immediately adjacent clips on the video track."
        )

    clip_a = ordered_clips[idx_a]
    clip_b = ordered_clips[idx_b]
    if t_type == TransitionType.CUT.value:
        if transition.duration_ms != 0:
            raise UnsupportedTransitionError("Hard cut transition duration must be 0ms.")
        return spec

    if transition.duration_ms < spec.min_duration_ms:
        raise UnsupportedTransitionError(
            f"Transition duration must be at least {spec.min_duration_ms}ms."
        )
    max_allowed = min(clip_a.duration_ms, clip_b.duration_ms) - 100
    if transition.duration_ms > max_allowed or transition.duration_ms > spec.max_duration_ms:
        raise UnsupportedTransitionError(
            f"Transition duration ({transition.duration_ms}ms) exceeds safe overlap limit "
            f"({max(0, min(max_allowed, spec.max_duration_ms))}ms) for clips '{clip_a.label}' "
            f"({clip_a.duration_ms}ms) and '{clip_b.label}' ({clip_b.duration_ms}ms)."
        )
    return spec
