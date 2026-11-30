"""Build synchronized Phase 9 timelines from Phase 8 scene manifests and Phase 7 narration audio."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from agents.editor_agent.audio_mixer import build_narration_sync_report
from agents.editor_agent.schemas import (
    AudioMixSettings,
    FitMode,
    MissingAssetError,
    SubtitleRenderMode,
    TimelineClip,
    TimelineProject,
    TimelineTrack,
    TrackType,
    seconds_to_ms,
)
from agents.editor_agent.validators import probe_media_file


def build_initial_timeline(
    *,
    project_id: str,
    project_name: str,
    width: int = 1920,
    height: int = 1080,
    fps: float = 24.0,
    aspect_ratio: str = "16:9",
    scene_items: list[dict[str, Any]],
    narration_items: list[dict[str, Any]],
    subtitle_cues: list[Any] | None = None,
    fit_mode: str = FitMode.FIT_PAD.value,
) -> TimelineProject:
    """Construct a complete multi-track timeline from validated Phase 8 clips and Phase 7 narration."""
    video_track = TimelineTrack(
        track_id=f"trk_{uuid.uuid4().hex[:10]}",
        track_type=TrackType.VIDEO.value,
        name="Main Video",
        order_index=0,
    )
    narration_track = TimelineTrack(
        track_id=f"trk_{uuid.uuid4().hex[:10]}",
        track_type=TrackType.NARRATION.value,
        name="Narration Voiceover",
        order_index=1,
        volume=1.0,
    )
    music_track = TimelineTrack(
        track_id=f"trk_{uuid.uuid4().hex[:10]}",
        track_type=TrackType.MUSIC.value,
        name="Background Music",
        order_index=2,
        volume=1.0,
    )
    sfx_track = TimelineTrack(
        track_id=f"trk_{uuid.uuid4().hex[:10]}",
        track_type=TrackType.SFX.value,
        name="Sound Effects",
        order_index=3,
        volume=1.0,
    )
    subtitle_track = TimelineTrack(
        track_id=f"trk_{uuid.uuid4().hex[:10]}",
        track_type=TrackType.SUBTITLE.value,
        name="Subtitles",
        order_index=4,
    )
    overlay_track = TimelineTrack(
        track_id=f"trk_{uuid.uuid4().hex[:10]}",
        track_type=TrackType.TEXT_OVERLAY.value,
        name="Text Overlays",
        order_index=5,
    )

    cursor_ms = 0
    scene_cursor_map: dict[str, int] = {}
    section_cursor_map: dict[str, int] = {}

    for idx, item in enumerate(scene_items):
        file_path = Path(str(item["file_path"]))
        if not file_path.is_file():
            raise MissingAssetError(
                f"Scene {item.get('scene_number', idx + 1)} media file does not exist on disk: '{file_path}'."
            )
        probe = probe_media_file(file_path, decode_check=False)
        source_type = str(item.get("source_type") or ("image" if not probe.has_video else "video"))
        if source_type == "image" or probe.duration_ms <= 50:
            dur_ms = max(
                1000,
                seconds_to_ms(item.get("duration_seconds") or item.get("estimated_duration_seconds") or 4.0),
            )
            src_dur_ms = dur_ms
        else:
            src_dur_ms = probe.duration_ms
            dur_ms = max(100, src_dur_ms)

        scene_id = item.get("scene_id")
        section_id = item.get("section_id")
        if scene_id:
            scene_cursor_map[str(scene_id)] = cursor_ms
        if section_id and str(section_id) not in section_cursor_map:
            section_cursor_map[str(section_id)] = cursor_ms

        clip = TimelineClip(
            clip_id=f"clp_{uuid.uuid4().hex[:10]}",
            track_id=video_track.track_id,
            asset_id=item.get("asset_id"),
            source_path=str(file_path),
            source_type=source_type,
            label=str(item.get("label") or f"Scene {item.get('scene_number', idx + 1)}"),
            start_ms=cursor_ms,
            end_ms=cursor_ms + dur_ms,
            in_point_ms=0,
            out_point_ms=src_dur_ms,
            source_duration_ms=src_dur_ms,
            scene_id=str(scene_id) if scene_id else None,
            section_id=str(section_id) if section_id else None,
            fit_mode=fit_mode,
            position_index=idx,
        )
        video_track.clips.append(clip)
        cursor_ms += dur_ms

    # Align section narration audio to the first scene of each section, or combined master narration at 0ms
    nar_cursor_ms = 0
    for idx, nar in enumerate(narration_items):
        file_path = Path(str(nar["file_path"]))
        if not file_path.is_file():
            raise MissingAssetError(f"Narration audio missing on disk: '{file_path}'.")
        probe = probe_media_file(file_path, decode_check=False)
        dur_ms = max(100, probe.duration_ms or seconds_to_ms(nar.get("duration_seconds") or 1.0))
        section_id = nar.get("section_id")
        if section_id and str(section_id) in section_cursor_map:
            start_ms = section_cursor_map[str(section_id)]
        else:
            start_ms = 0 if len(narration_items) == 1 else nar_cursor_ms

        nclip = TimelineClip(
            clip_id=f"clp_{uuid.uuid4().hex[:10]}",
            track_id=narration_track.track_id,
            asset_id=nar.get("asset_id"),
            source_path=str(file_path),
            source_type="audio",
            label=str(nar.get("label") or f"Narration {idx + 1}"),
            start_ms=start_ms,
            end_ms=start_ms + dur_ms,
            in_point_ms=0,
            out_point_ms=dur_ms,
            source_duration_ms=dur_ms,
            section_id=str(section_id) if section_id else None,
            position_index=idx,
        )
        narration_track.clips.append(nclip)
        nar_cursor_ms = max(nar_cursor_ms, start_ms + dur_ms)

    sync_report = build_narration_sync_report(
        video_clips=video_track.clips,
        narration_clips=narration_track.clips,
    )

    return TimelineProject(
        timeline_id=f"tml_{uuid.uuid4().hex[:10]}",
        project_id=project_id,
        name=f"{project_name} · Master Timeline",
        width=width,
        height=height,
        fps=fps,
        aspect_ratio=aspect_ratio,
        subtitle_mode=SubtitleRenderMode.NONE.value,
        tracks=[video_track, narration_track, music_track, sfx_track, subtitle_track, overlay_track],
        transitions=[],
        text_overlays=[],
        subtitles=list(subtitle_cues or []),
        audio_mix=AudioMixSettings(),
        narration_sync_report=sync_report,
    )
