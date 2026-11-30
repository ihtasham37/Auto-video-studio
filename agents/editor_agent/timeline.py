"""Persistent integer-millisecond timeline manipulator supporting non-destructive editing and undo snapshots."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from agents.editor_agent.schemas import (
    ClipEffectsConfig,
    EditorValidationError,
    TimelineClip,
    TimelineIntegrityError,
    TimelineProject,
    TimelineTrack,
    TimelineTransition,
    TrackType,
    TransitionType,
)
from agents.editor_agent.transition_manager import validate_transition


class TimelineManager:
    """In-memory deterministic timeline editor backed by JSON/DB serialization."""

    def __init__(self, timeline: TimelineProject) -> None:
        self.timeline = timeline

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.timeline.to_dict())

    @classmethod
    def from_snapshot(cls, snapshot: dict[str, Any]) -> "TimelineManager":
        return cls(TimelineProject.from_dict(snapshot))

    def get_track(self, track_id: str) -> TimelineTrack:
        for t in self.timeline.tracks:
            if t.track_id == track_id:
                return t
        raise TimelineIntegrityError(f"Track '{track_id}' not found on timeline.")

    def get_primary_track(self, track_type: str) -> TimelineTrack:
        for t in sorted(self.timeline.tracks, key=lambda x: x.order_index):
            if t.track_type == track_type:
                return t
        raise TimelineIntegrityError(f"No '{track_type}' track found on timeline.")

    def find_clip(self, clip_id: str) -> tuple[TimelineTrack, TimelineClip]:
        for t in self.timeline.tracks:
            for c in t.clips:
                if c.clip_id == clip_id:
                    return t, c
        raise TimelineIntegrityError(f"Clip '{clip_id}' not found on timeline.")

    def _sort_track_clips(self, track: TimelineTrack) -> None:
        track.clips.sort(key=lambda c: (c.start_ms, c.position_index))
        for idx, c in enumerate(track.clips):
            c.position_index = idx

    def _reflow_video_track(self, track: TimelineTrack) -> None:
        """Keep sequential video clips contiguous without accidental overlaps."""
        if track.track_type != TrackType.VIDEO.value:
            self._sort_track_clips(track)
            return
        track.clips.sort(key=lambda c: (c.position_index, c.start_ms))
        cursor_ms = 0
        for idx, clip in enumerate(track.clips):
            dur = max(100, clip.duration_ms)
            clip.start_ms = cursor_ms
            clip.end_ms = cursor_ms + dur
            clip.position_index = idx
            cursor_ms = clip.end_ms

    def _prune_stale_transitions(self) -> None:
        """Remove transitions whose clips are no longer immediately adjacent."""
        try:
            vtrack = self.get_primary_track(TrackType.VIDEO.value)
        except TimelineIntegrityError:
            self.timeline.transitions.clear()
            return
        ordered = sorted(vtrack.clips, key=lambda c: (c.start_ms, c.position_index))
        pair_set = {
            (ordered[i].clip_id, ordered[i + 1].clip_id)
            for i in range(max(0, len(ordered) - 1))
        }
        kept: list[TimelineTransition] = []
        for tr in self.timeline.transitions:
            if (tr.from_clip_id, tr.to_clip_id) not in pair_set:
                continue
            try:
                validate_transition(tr, ordered_clips=ordered)
                kept.append(tr)
            except Exception:
                # Shrink transition safely or drop if clips became too short
                clip_a = next((c for c in ordered if c.clip_id == tr.from_clip_id), None)
                clip_b = next((c for c in ordered if c.clip_id == tr.to_clip_id), None)
                if clip_a and clip_b:
                    max_dur = min(clip_a.duration_ms, clip_b.duration_ms) - 100
                    if max_dur >= 100:
                        tr.duration_ms = min(tr.duration_ms, max_dur)
                        kept.append(tr)
        self.timeline.transitions = kept

    def add_track(self, *, track_type: str, name: str, volume: float = 1.0) -> TimelineTrack:
        valid_types = {t.value for t in TrackType}
        if track_type not in valid_types:
            raise EditorValidationError(f"Unsupported track_type '{track_type}'.")
        order_idx = max((t.order_index for t in self.timeline.tracks), default=-1) + 1
        track = TimelineTrack(
            track_id=f"trk_{uuid.uuid4().hex[:10]}",
            track_type=track_type,
            name=name.strip() or track_type.title(),
            order_index=order_idx,
            volume=max(0.0, min(3.0, float(volume))),
        )
        self.timeline.tracks.append(track)
        return track

    def add_clip(self, track_id: str, clip: TimelineClip, *, reflow_video: bool = True) -> TimelineClip:
        track = self.get_track(track_id)
        if track.locked:
            raise TimelineIntegrityError(f"Track '{track.name}' is locked.")
        if clip.end_ms <= clip.start_ms:
            raise EditorValidationError("Clip end_ms must be greater than start_ms.")
        clip.track_id = track_id
        track.clips.append(clip)
        if track.track_type == TrackType.VIDEO.value and reflow_video:
            self._reflow_video_track(track)
        else:
            self._sort_track_clips(track)
        self._prune_stale_transitions()
        return clip

    def remove_clip(self, clip_id: str, *, ripple: bool = True) -> None:
        track, clip = self.find_clip(clip_id)
        if track.locked:
            raise TimelineIntegrityError(f"Track '{track.name}' is locked.")
        track.clips = [c for c in track.clips if c.clip_id != clip.clip_id]
        if track.track_type == TrackType.VIDEO.value and ripple:
            self._reflow_video_track(track)
        else:
            self._sort_track_clips(track)
        self._prune_stale_transitions()

    def move_clip(
        self,
        clip_id: str,
        *,
        new_start_ms: int | None = None,
        new_position_index: int | None = None,
    ) -> TimelineClip:
        track, clip = self.find_clip(clip_id)
        if track.locked:
            raise TimelineIntegrityError(f"Track '{track.name}' is locked.")
        dur = clip.duration_ms
        if track.track_type == TrackType.VIDEO.value and new_position_index is not None:
            others = [c for c in sorted(track.clips, key=lambda x: x.position_index) if c.clip_id != clip_id]
            idx = max(0, min(len(others), int(new_position_index)))
            others.insert(idx, clip)
            for pos, item in enumerate(others):
                item.position_index = pos
            track.clips = others
            self._reflow_video_track(track)
        else:
            if new_start_ms is None:
                raise EditorValidationError("new_start_ms or new_position_index is required.")
            clamped = max(0, int(new_start_ms))
            clip.start_ms = clamped
            clip.end_ms = clamped + dur
            self._sort_track_clips(track)
        self._prune_stale_transitions()
        return clip

    def trim_clip(
        self,
        clip_id: str,
        *,
        in_point_ms: int | None = None,
        out_point_ms: int | None = None,
        start_ms: int | None = None,
        duration_ms: int | None = None,
    ) -> TimelineClip:
        track, clip = self.find_clip(clip_id)
        if track.locked:
            raise TimelineIntegrityError(f"Track '{track.name}' is locked.")
        new_in = clip.in_point_ms if in_point_ms is None else max(0, int(in_point_ms))
        new_out = clip.out_point_ms if out_point_ms is None else max(0, int(out_point_ms))
        if clip.source_duration_ms > 0 and new_out > clip.source_duration_ms and not clip.loop_enabled:
            new_out = clip.source_duration_ms
        if new_out > 0 and new_out <= new_in:
            raise EditorValidationError("Clip out_point_ms must be greater than in_point_ms.")

        clip.in_point_ms = new_in
        clip.out_point_ms = new_out
        if duration_ms is not None:
            new_dur = max(100, int(duration_ms))
        elif in_point_ms is not None or out_point_ms is not None:
            span = (new_out - new_in) if new_out > new_in else clip.duration_ms
            new_dur = max(100, int(round(span / max(0.25, clip.speed))))
        else:
            new_dur = clip.duration_ms

        if start_ms is not None and track.track_type != TrackType.VIDEO.value:
            clip.start_ms = max(0, int(start_ms))
        clip.end_ms = clip.start_ms + new_dur

        if track.track_type == TrackType.VIDEO.value:
            self._reflow_video_track(track)
        else:
            self._sort_track_clips(track)
        self._prune_stale_transitions()
        return clip

    def split_clip(self, clip_id: str, *, split_offset_ms: int) -> tuple[TimelineClip, TimelineClip]:
        """Split a clip non-destructively at split_offset_ms relative to the clip start."""
        track, clip = self.find_clip(clip_id)
        if track.locked:
            raise TimelineIntegrityError(f"Track '{track.name}' is locked.")
        dur = clip.duration_ms
        offset = int(split_offset_ms)
        if offset < 100 or (dur - offset) < 100:
            raise EditorValidationError(
                f"Split point ({offset}ms) must leave at least 100ms on both sides of the clip ({dur}ms)."
            )

        orig_end = clip.end_ms
        orig_out = clip.out_point_ms
        src_split = clip.in_point_ms + int(round(offset * clip.speed))

        clip.end_ms = clip.start_ms + offset
        clip.out_point_ms = src_split

        second = TimelineClip(
            clip_id=f"clp_{uuid.uuid4().hex[:10]}",
            track_id=track.track_id,
            asset_id=clip.asset_id,
            source_path=clip.source_path,
            source_type=clip.source_type,
            label=f"{clip.label} (Part 2)",
            start_ms=clip.end_ms,
            end_ms=orig_end,
            in_point_ms=src_split,
            out_point_ms=orig_out,
            source_duration_ms=clip.source_duration_ms,
            scene_id=clip.scene_id,
            section_id=clip.section_id,
            speed=clip.speed,
            volume=clip.volume,
            muted=clip.muted,
            fade_in_ms=0,
            fade_out_ms=clip.fade_out_ms,
            loop_enabled=clip.loop_enabled,
            fit_mode=clip.fit_mode,
            effects=ClipEffectsConfig.from_dict(clip.effects.to_dict()),
            position_index=clip.position_index + 1,
        )
        clip.fade_out_ms = 0
        insert_idx = track.clips.index(clip) + 1
        track.clips.insert(insert_idx, second)
        if track.track_type == TrackType.VIDEO.value:
            self._reflow_video_track(track)
        else:
            self._sort_track_clips(track)
        self._prune_stale_transitions()
        return clip, second

    def duplicate_clip(self, clip_id: str) -> TimelineClip:
        track, clip = self.find_clip(clip_id)
        if track.locked:
            raise TimelineIntegrityError(f"Track '{track.name}' is locked.")
        dur = clip.duration_ms
        clone = TimelineClip(
            clip_id=f"clp_{uuid.uuid4().hex[:10]}",
            track_id=track.track_id,
            asset_id=clip.asset_id,
            source_path=clip.source_path,
            source_type=clip.source_type,
            label=f"{clip.label} (Copy)",
            start_ms=clip.end_ms,
            end_ms=clip.end_ms + dur,
            in_point_ms=clip.in_point_ms,
            out_point_ms=clip.out_point_ms,
            source_duration_ms=clip.source_duration_ms,
            scene_id=clip.scene_id,
            section_id=clip.section_id,
            speed=clip.speed,
            volume=clip.volume,
            muted=clip.muted,
            fade_in_ms=clip.fade_in_ms,
            fade_out_ms=clip.fade_out_ms,
            loop_enabled=clip.loop_enabled,
            fit_mode=clip.fit_mode,
            effects=ClipEffectsConfig.from_dict(clip.effects.to_dict()),
            position_index=clip.position_index + 1,
        )
        insert_idx = track.clips.index(clip) + 1
        track.clips.insert(insert_idx, clone)
        if track.track_type == TrackType.VIDEO.value:
            self._reflow_video_track(track)
        else:
            self._sort_track_clips(track)
        self._prune_stale_transitions()
        return clone

    def set_transition(
        self,
        *,
        from_clip_id: str,
        to_clip_id: str,
        transition_type: str,
        duration_ms: int,
    ) -> TimelineTransition:
        vtrack = self.get_primary_track(TrackType.VIDEO.value)
        ordered = sorted(vtrack.clips, key=lambda c: (c.start_ms, c.position_index))
        existing = next(
            (t for t in self.timeline.transitions if t.from_clip_id == from_clip_id and t.to_clip_id == to_clip_id),
            None,
        )
        cand = TimelineTransition(
            transition_id=existing.transition_id if existing else f"trn_{uuid.uuid4().hex[:10]}",
            from_clip_id=from_clip_id,
            to_clip_id=to_clip_id,
            transition_type=transition_type,
            duration_ms=0 if transition_type == TransitionType.CUT.value else int(duration_ms),
        )
        validate_transition(cand, ordered_clips=ordered)
        if transition_type == TransitionType.CUT.value:
            self.timeline.transitions = [
                t for t in self.timeline.transitions if not (t.from_clip_id == from_clip_id and t.to_clip_id == to_clip_id)
            ]
            return cand
        if existing:
            existing.transition_type = cand.transition_type
            existing.duration_ms = cand.duration_ms
            return existing
        self.timeline.transitions.append(cand)
        return cand

    def validate_integrity(self) -> None:
        """Verify timeline structural consistency prior to save or render."""
        if self.timeline.width <= 0 or self.timeline.height <= 0 or self.timeline.width % 2 != 0 or self.timeline.height % 2 != 0:
            raise TimelineIntegrityError("Timeline resolution dimensions must be positive even integers.")
        if self.timeline.fps <= 0:
            raise TimelineIntegrityError("Timeline FPS must be greater than 0.")
        for track in self.timeline.tracks:
            for c in track.clips:
                if c.end_ms <= c.start_ms:
                    raise TimelineIntegrityError(f"Clip '{c.label}' has invalid time range {c.start_ms}..{c.end_ms}ms.")
        try:
            vtrack = self.get_primary_track(TrackType.VIDEO.value)
            ordered = sorted(vtrack.clips, key=lambda c: (c.start_ms, c.position_index))
            for tr in self.timeline.transitions:
                validate_transition(tr, ordered_clips=ordered)
        except TimelineIntegrityError:
            pass
