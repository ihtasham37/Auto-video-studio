"""Multi-track FFmpeg audio mixing, narration sync checking, music ducking, and loudness protection."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from agents.editor_agent.clip_manager import build_atempo_chain, normalize_speed
from agents.editor_agent.schemas import (
    AudioMixSettings,
    EditorValidationError,
    MissingAssetError,
    NarrationSyncItem,
    TimelineClip,
    TimelineProject,
    TrackType,
    ms_to_ffmpeg_seconds,
)
from agents.editor_agent.validators import probe_media_file, require_ffmpeg_capabilities


def build_narration_sync_report(
    *,
    video_clips: list[TimelineClip],
    narration_clips: list[TimelineClip],
) -> list[NarrationSyncItem]:
    """Compare scene clip durations vs aligned narration tracks without silently truncating narration."""
    report: list[NarrationSyncItem] = []
    nar_by_section: dict[str, TimelineClip] = {}
    master_nar: TimelineClip | None = None
    for nc in narration_clips:
        if nc.section_id:
            nar_by_section[nc.section_id] = nc
        elif master_nar is None:
            master_nar = nc

    for vclip in video_clips:
        linked: TimelineClip | None = None
        if vclip.section_id and vclip.section_id in nar_by_section:
            linked = nar_by_section[vclip.section_id]
        if linked is not None:
            diff_ms = linked.duration_ms - vclip.duration_ms
            if abs(diff_ms) <= 350:
                status = "aligned"
                rec = "Scene duration matches narration duration."
            elif diff_ms > 350:
                status = "narration_longer_than_scene"
                rec = (
                    f"Narration is {diff_ms}ms longer than scene '{vclip.label}'. "
                    "Extend clip duration or adjust cut pacing rather than truncating voiceover."
                )
            else:
                status = "scene_longer_than_narration"
                rec = (
                    f"Scene '{vclip.label}' is {abs(diff_ms)}ms longer than narration. "
                    "Natural breathing room or trim optional."
                )
            report.append(
                NarrationSyncItem(
                    scene_id=vclip.scene_id,
                    scene_number=vclip.position_index + 1,
                    section_id=vclip.section_id,
                    audio_asset_id=linked.asset_id,
                    clip_id=vclip.clip_id,
                    scene_duration_ms=vclip.duration_ms,
                    audio_duration_ms=linked.duration_ms,
                    difference_ms=diff_ms,
                    status=status,
                    recommendation=rec,
                )
            )
        elif master_nar is not None:
            report.append(
                NarrationSyncItem(
                    scene_id=vclip.scene_id,
                    scene_number=vclip.position_index + 1,
                    section_id=vclip.section_id,
                    audio_asset_id=master_nar.asset_id,
                    clip_id=vclip.clip_id,
                    scene_duration_ms=vclip.duration_ms,
                    audio_duration_ms=master_nar.duration_ms,
                    difference_ms=0,
                    status="aligned",
                    recommendation="Using combined master narration track across timeline.",
                )
            )
        else:
            report.append(
                NarrationSyncItem(
                    scene_id=vclip.scene_id,
                    scene_number=vclip.position_index + 1,
                    section_id=vclip.section_id,
                    audio_asset_id=None,
                    clip_id=vclip.clip_id,
                    scene_duration_ms=vclip.duration_ms,
                    audio_duration_ms=0,
                    difference_ms=0,
                    status="missing_audio",
                    recommendation="No narration track linked; add narration or render with available music/audio.",
                )
            )
    return report


def _clip_audio_filter_chain(
    clip: TimelineClip,
    *,
    track_volume: float,
    role_volume: float,
    sample_rate: int,
    target_duration_ms: int,
) -> list[str]:
    """Build deterministic FFmpeg audio filter chain for one audio clip placed at clip.start_ms."""
    filters: list[str] = []
    if clip.in_point_ms > 0 or clip.out_point_ms > clip.in_point_ms:
        trim_parts: list[str] = []
        if clip.in_point_ms > 0:
            trim_parts.append(f"start={ms_to_ffmpeg_seconds(clip.in_point_ms)}")
        if clip.out_point_ms > clip.in_point_ms:
            trim_parts.append(f"end={ms_to_ffmpeg_seconds(clip.out_point_ms)}")
        filters.append("atrim=" + ":".join(trim_parts))
        filters.append("asetpts=PTS-STARTPTS")

    speed = normalize_speed(clip.speed)
    if abs(speed - 1.0) >= 1e-4:
        filters.extend(build_atempo_chain(speed))

    clip_dur_ms = max(100, clip.duration_ms)
    if clip.loop_enabled:
        # Loop audio enough to span clip_dur_ms then cut cleanly
        filters.append(f"aloop=loop=-1:size={sample_rate * 60}")
        filters.append(f"atrim=end={ms_to_ffmpeg_seconds(clip_dur_ms)}")
        filters.append("asetpts=PTS-STARTPTS")
    else:
        filters.append(f"atrim=end={ms_to_ffmpeg_seconds(clip_dur_ms)}")
        filters.append("asetpts=PTS-STARTPTS")

    fade_in = max(0, int(clip.fade_in_ms or clip.effects.fade_in_ms or 0))
    fade_out = max(0, int(clip.fade_out_ms or clip.effects.fade_out_ms or 0))
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={ms_to_ffmpeg_seconds(min(fade_in, clip_dur_ms))}")
    if fade_out > 0 and clip_dur_ms > fade_out:
        st_ms = max(0, clip_dur_ms - fade_out)
        filters.append(f"afade=t=out:st={ms_to_ffmpeg_seconds(st_ms)}:d={ms_to_ffmpeg_seconds(fade_out)}")

    eff_vol = max(0.0, min(3.0, float(clip.volume) * float(track_volume) * float(role_volume)))
    filters.append(f"volume={eff_vol:.4f}")
    filters.append(f"aresample={sample_rate}")
    filters.append("aformat=sample_fmts=fltp:channel_layouts=stereo")
    if clip.start_ms > 0:
        delay = int(clip.start_ms)
        filters.append(f"adelay={delay}|{delay}")
    filters.append(f"apad=whole_dur={ms_to_ffmpeg_seconds(target_duration_ms)}")
    filters.append(f"atrim=end={ms_to_ffmpeg_seconds(target_duration_ms)}")
    return filters


def mix_timeline_audio(
    timeline: TimelineProject,
    *,
    output_path: Path,
    target_duration_ms: int,
    sample_rate: int = 48000,
    output_codec: str = "pcm_s16le",
    audio_bitrate: str = "192k",
    include_embedded_video_audio: bool = False,
) -> Path:
    """Mix narration, music, SFX, and optional video-track audio into a single synced stereo audio track."""
    caps = require_ffmpeg_capabilities()
    assert caps.ffmpeg_path is not None

    total_ms = max(500, int(target_duration_ms))
    mix: AudioMixSettings = timeline.audio_mix

    narration_clips: list[tuple[TimelineClip, float]] = []
    music_clips: list[tuple[TimelineClip, float]] = []
    sfx_clips: list[tuple[TimelineClip, float]] = []

    for track in timeline.tracks:
        if track.muted:
            continue
        if track.track_type == TrackType.NARRATION.value:
            for c in track.clips:
                if not c.muted:
                    narration_clips.append((c, track.volume))
        elif track.track_type == TrackType.MUSIC.value:
            for c in track.clips:
                if not c.muted:
                    music_clips.append((c, track.volume))
        elif track.track_type == TrackType.SFX.value:
            for c in track.clips:
                if not c.muted:
                    sfx_clips.append((c, track.volume))
        elif include_embedded_video_audio and track.track_type == TrackType.VIDEO.value:
            for c in track.clips:
                if not c.muted and c.source_type == "video":
                    src_path = Path(c.source_path)
                    if src_path.is_file():
                        probe = probe_media_file(src_path, decode_check=False)
                        if probe.has_audio:
                            sfx_clips.append((c, track.volume * 0.5))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    all_entries = narration_clips + music_clips + sfx_clips

    # Verify all referenced audio files exist on disk
    for clip, _ in all_entries:
        p = Path(clip.source_path)
        if not p.is_file():
            raise MissingAssetError(f"Audio asset missing for clip '{clip.label}': '{p}'.")

    # If no active audio clips exist, generate clean silent stereo audio so final MP4 has a valid audio track
    if not all_entries:
        cmd = [
            caps.ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r={sample_rate}:cl=stereo",
            "-t",
            ms_to_ffmpeg_seconds(total_ms),
            "-c:a",
            output_codec,
        ]
        if output_codec == "aac":
            cmd.extend(["-b:a", audio_bitrate])
        cmd.append(str(output_path))
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120, shell=False)
        if res.returncode != 0 or not output_path.is_file():
            raise EditorValidationError(f"Failed to synthesize silent audio bed: {res.stderr}")
        return output_path

    cmd: list[str] = [caps.ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error"]
    filter_parts: list[str] = []
    input_idx = 0

    nar_labels: list[str] = []
    mus_labels: list[str] = []
    sfx_labels: list[str] = []

    def _add_clip_input(clip: TimelineClip, track_vol: float, role_vol: float, label_prefix: str, seq: int) -> str:
        nonlocal input_idx
        if clip.loop_enabled:
            cmd.extend(["-stream_loop", "-1"])
        cmd.extend(["-i", str(clip.source_path)])
        out_label = f"{label_prefix}{seq}"
        chain = _clip_audio_filter_chain(
            clip,
            track_volume=track_vol,
            role_volume=role_vol,
            sample_rate=sample_rate,
            target_duration_ms=total_ms,
        )
        filter_parts.append(f"[{input_idx}:a]{','.join(chain)}[{out_label}]")
        input_idx += 1
        return out_label

    for i, (clip, tvol) in enumerate(narration_clips):
        nar_labels.append(_add_clip_input(clip, tvol, mix.narration_volume, "nar", i))
    for i, (clip, tvol) in enumerate(music_clips):
        mus_labels.append(_add_clip_input(clip, tvol, mix.music_volume, "mus", i))
    for i, (clip, tvol) in enumerate(sfx_clips):
        sfx_labels.append(_add_clip_input(clip, tvol, mix.sfx_volume, "sfx", i))

    def _sum_group(labels: list[str], out_name: str) -> str | None:
        if not labels:
            return None
        if len(labels) == 1:
            filter_parts.append(f"[{labels[0]}]anull[{out_name}]")
            return out_name
        joined = "".join(f"[{lbl}]" for lbl in labels)
        filter_parts.append(
            f"{joined}amix=inputs={len(labels)}:duration=first:dropout_transition=0:normalize=0[{out_name}]"
        )
        return out_name

    nar_bus = _sum_group(nar_labels, "nar_bus")
    mus_bus = _sum_group(mus_labels, "mus_bus")
    sfx_bus = _sum_group(sfx_labels, "sfx_bus")

    buses_to_mix: list[str] = []
    if nar_bus and mus_bus and mix.ducking_enabled and caps.has_filter("sidechaincompress"):
        # Split narration bus so one branch drives sidechaincompress while the other stays clean in the mix
        filter_parts.append(f"[{nar_bus}]asplit=2[nar_clean][nar_sc]")
        threshold = max(0.001, min(0.5, float(mix.ducking_threshold)))
        ratio = max(1.5, min(12.0, abs(float(mix.ducking_amount_db)) / 2.0 + 1.5))
        attack = max(5, min(500, int(mix.ducking_attack_ms)))
        release = max(20, min(2000, int(mix.ducking_release_ms)))
        filter_parts.append(
            f"[{mus_bus}][nar_sc]sidechaincompress="
            f"threshold={threshold:.4f}:ratio={ratio:.2f}:attack={attack}:release={release}:makeup=1[mus_ducked]"
        )
        buses_to_mix.extend(["nar_clean", "mus_ducked"])
    else:
        if nar_bus:
            buses_to_mix.append(nar_bus)
        if mus_bus:
            buses_to_mix.append(mus_bus)

    if sfx_bus:
        buses_to_mix.append(sfx_bus)

    if len(buses_to_mix) == 1:
        filter_parts.append(f"[{buses_to_mix[0]}]anull[pre_master]")
    else:
        joined = "".join(f"[{b}]" for b in buses_to_mix)
        filter_parts.append(
            f"{joined}amix=inputs={len(buses_to_mix)}:duration=first:dropout_transition=0:normalize=0[pre_master]"
        )

    master_chain = [f"volume={max(0.0, min(3.0, float(mix.master_volume))):.4f}"]
    if mix.loudness_normalize and caps.has_filter("loudnorm"):
        lufs = max(-24.0, min(-10.0, float(mix.target_lufs)))
        master_chain.append(f"loudnorm=I={lufs:.1f}:TP=-1.5:LRA=11")
    if caps.has_filter("alimiter"):
        # Limit peaks below ~ -1.5 dBFS (approx 0.841 linear)
        master_chain.append("alimiter=limit=0.841:attack=5:release=50")
    master_chain.append(f"aresample={sample_rate}")
    master_chain.append("aformat=sample_fmts=s16:channel_layouts=stereo")
    master_chain.append(f"atrim=end={ms_to_ffmpeg_seconds(total_ms)}")

    filter_parts.append(f"[pre_master]{','.join(master_chain)}[aout]")

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[aout]",
            "-c:a",
            output_codec,
        ]
    )
    if output_codec == "aac":
        cmd.extend(["-b:a", audio_bitrate])
    cmd.extend(["-ar", str(sample_rate), "-ac", "2", str(output_path)])

    res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=240, shell=False)
    if res.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        raise EditorValidationError(
            f"Audio mixdown failed: {(res.stderr or 'FFmpeg exited non-zero').strip()}"
        )
    return output_path
