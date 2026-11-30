"""15-step FFmpeg video assembly & rendering engine with progress parsing and cooperative cancellation."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agents.editor_agent.audio_mixer import mix_timeline_audio
from agents.editor_agent.clip_manager import normalize_video_clip_to_segment
from agents.editor_agent.export_manager import resolve_export_profile
from agents.editor_agent.schemas import (
    EditorError,
    EditorValidationError,
    ExportProfile,
    MissingAssetError,
    RenderCancelledError,
    RenderResult,
    SubtitleRenderMode,
    TimelineClip,
    TimelineProject,
    TrackType,
    TransitionType,
    ms_to_ffmpeg_seconds,
)
from agents.editor_agent.subtitle_manager import (
    build_drawtext_filter,
    escape_ffmpeg_filter_path,
    render_srt,
    resolve_overlay_font,
)
from agents.editor_agent.timeline import TimelineManager
from agents.editor_agent.transition_manager import TRANSITION_CATALOG, validate_transition
from agents.editor_agent.validators import (
    check_disk_space_bytes,
    probe_media_file,
    require_ffmpeg_capabilities,
    validate_rendered_video,
)


def _check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RenderCancelledError("Render job cancelled by user.")


def _run_cancellable_ffmpeg(
    cmd: list[str],
    *,
    cancel_event: threading.Event | None = None,
    total_duration_ms: int = 1000,
    progress_callback: Callable[[float, str], None] | None = None,
    progress_start: float = 45.0,
    progress_end: float = 92.0,
    stage_label: str = "Encoding master video...",
) -> tuple[int, str]:
    """Execute FFmpeg via Popen with shell=False, progress pipe parsing, and instant termination on cancel."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
    )
    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_chunks.append(line)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
                raise RenderCancelledError("Render cancelled during FFmpeg encode.")

            line = raw_line.strip()
            if line.startswith("out_time_ms=") and progress_callback is not None:
                try:
                    # FFmpeg -progress reports microseconds in out_time_ms
                    out_ms = int(line.split("=", 1)[1]) // 1000
                    frac = max(0.0, min(1.0, out_ms / max(1, total_duration_ms)))
                    pct = progress_start + frac * (progress_end - progress_start)
                    progress_callback(round(pct, 1), stage_label)
                except ValueError:
                    pass

        rc = proc.wait()
        stderr_thread.join(timeout=2)
        return rc, "".join(stderr_chunks)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            stderr_thread.join(timeout=2)
            proc.stderr.close()


def _compose_video_segments_with_transitions(
    *,
    ffmpeg_path: str,
    segment_paths: list[Path],
    segment_clips: list[TimelineClip],
    segment_durations_ms: list[int],
    timeline: TimelineProject,
    work_dir: Path,
    profile: ExportProfile,
    cancel_event: threading.Event | None,
) -> tuple[Path, int, list[str]]:
    """Combine normalized video segments honoring hard cuts and FFmpeg xfade transitions."""
    logs: list[str] = []
    if len(segment_paths) == 1:
        return segment_paths[0], segment_durations_ms[0], logs

    tr_map: dict[tuple[str, str], tuple[str, int]] = {}
    for tr in timeline.transitions:
        if tr.transition_type != TransitionType.CUT.value and tr.duration_ms > 0:
            spec = TRANSITION_CATALOG.get(tr.transition_type)
            if spec and spec.xfade_name:
                tr_map[(tr.from_clip_id, tr.to_clip_id)] = (spec.xfade_name, tr.duration_ms)

    has_xfades = any(
        (segment_clips[i].clip_id, segment_clips[i + 1].clip_id) in tr_map
        for i in range(len(segment_clips) - 1)
    )

    out_composed = work_dir / "video_composed.mp4"

    if not has_xfades:
        concat_list = work_dir / "concat_list.txt"
        lines = []
        for p in segment_paths:
            escaped = str(p).replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = subprocess.run(
            [
                ffmpeg_path,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                str(out_composed),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
            shell=False,
        )
        if res.returncode != 0 or not out_composed.is_file() or out_composed.stat().st_size == 0:
            raise EditorValidationError(
                f"Failed to concatenate video segments: {(res.stderr or 'FFmpeg error').strip()}"
            )
        total_ms = sum(segment_durations_ms)
        logs.append(f"Concatenated {len(segment_paths)} normalized video clip(s) ({total_ms}ms).")
        return out_composed, total_ms, logs

    # When mixing hard cuts and transitions, combine consecutive cuts first or chain xfade/concat cleanly
    cmd: list[str] = [ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error"]
    for seg_p in segment_paths:
        cmd.extend(["-i", str(seg_p)])

    filter_parts: list[str] = []
    for i in range(len(segment_paths)):
        filter_parts.append(f"[{i}:v]setpts=PTS-STARTPTS,fps={profile.fps:.3f},format=yuv420p[vs{i}]")

    current_label = "vs0"
    current_dur_ms = segment_durations_ms[0]
    for i in range(len(segment_paths) - 1):
        _check_cancelled(cancel_event)
        clip_a = segment_clips[i]
        clip_b = segment_clips[i + 1]
        dur_b = segment_durations_ms[i + 1]
        next_label = f"vmix{i + 1}"
        pair = (clip_a.clip_id, clip_b.clip_id)

        if pair in tr_map:
            xfade_name, tr_dur_ms = tr_map[pair]
            offset_ms = max(0, current_dur_ms - tr_dur_ms)
            filter_parts.append(
                f"[{current_label}][vs{i + 1}]xfade=transition={xfade_name}:"
                f"duration={ms_to_ffmpeg_seconds(tr_dur_ms)}:offset={ms_to_ffmpeg_seconds(offset_ms)}[{next_label}]"
            )
            current_dur_ms = current_dur_ms + dur_b - tr_dur_ms
            logs.append(
                f"Applied '{xfade_name}' transition ({tr_dur_ms}ms) between '{clip_a.label}' and '{clip_b.label}'."
            )
        else:
            filter_parts.append(f"[{current_label}][vs{i + 1}]concat=n=2:v=1:a=0[{next_label}]")
            current_dur_ms += dur_b
        current_label = next_label

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            f"[{current_label}]",
            "-r",
            f"{profile.fps:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            str(out_composed),
        ]
    )
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=600, shell=False)
    if res.returncode != 0 or not out_composed.is_file() or out_composed.stat().st_size == 0:
        raise EditorValidationError(
            f"Video transition composition failed: {(res.stderr or 'FFmpeg error').strip()}"
        )
    return out_composed, current_dur_ms, logs


def render_timeline_video(
    timeline: TimelineProject,
    *,
    output_path: Path,
    profile_id: str = "youtube_landscape_1080p",
    quality_preset: str = "standard",
    subtitle_mode: str | None = None,
    custom_width: int | None = None,
    custom_height: int | None = None,
    custom_fps: float | None = None,
    custom_aspect_ratio: str | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Callable[[float, str], None] | None = None,
    work_parent_dir: Path | None = None,
) -> RenderResult:
    """Execute the full deterministic multi-track FFmpeg assembly and validation pipeline."""
    logs: list[str] = []
    warnings: list[str] = []
    started = time.monotonic()

    def _progress(pct: float, msg: str) -> None:
        logs.append(f"[{pct:5.1f}%] {msg}")
        if progress_callback is not None:
            progress_callback(pct, msg)

    temp_root: Path | None = None
    try:
        _check_cancelled(cancel_event)
        _progress(3.0, "Validating FFmpeg capabilities, disk space, and timeline integrity...")
        caps = require_ffmpeg_capabilities()
        assert caps.ffmpeg_path is not None

        output_path.parent.mkdir(parents=True, exist_ok=True)
        check_disk_space_bytes(output_path.parent, required_bytes=64 * 1024 * 1024)

        mgr = TimelineManager(timeline)
        mgr.validate_integrity()
        vtrack = mgr.get_primary_track(TrackType.VIDEO.value)
        ordered_video_clips = sorted(vtrack.clips, key=lambda c: (c.start_ms, c.position_index))
        if not ordered_video_clips:
            raise EditorValidationError("Video track has no clips to render.")

        # Validate source files exist and inspect max resolution to detect upscaling honestly
        max_src_w = 0
        max_src_h = 0
        for clip in ordered_video_clips:
            p = Path(clip.source_path)
            if not p.is_file():
                raise MissingAssetError(f"Video clip source missing on disk: '{p}'.")
            info = probe_media_file(p, decode_check=False)
            max_src_w = max(max_src_w, info.width)
            max_src_h = max(max_src_h, info.height)

        for track in timeline.tracks:
            if track.track_type in {TrackType.NARRATION.value, TrackType.MUSIC.value, TrackType.SFX.value} and not track.muted:
                for aclip in track.clips:
                    if not aclip.muted and not Path(aclip.source_path).is_file():
                        raise MissingAssetError(f"Audio clip source missing on disk: '{aclip.source_path}'.")

        for tr in timeline.transitions:
            validate_transition(tr, ordered_clips=ordered_video_clips)

        effective_sub_mode = subtitle_mode or timeline.subtitle_mode or SubtitleRenderMode.NONE.value
        profile = resolve_export_profile(
            profile_id=profile_id,
            quality_preset=quality_preset,
            subtitle_mode=effective_sub_mode,
            custom_width=custom_width,
            custom_height=custom_height,
            custom_fps=custom_fps,
            custom_aspect_ratio=custom_aspect_ratio,
            max_source_width=max_src_w,
            max_source_height=max_src_h,
        )
        if profile.upscaled_from_source:
            warnings.append(
                f"Source media max resolution ({max_src_w}x{max_src_h}) is smaller than export target "
                f"({profile.width}x{profile.height}); frame scaling applied."
            )

        temp_base = work_parent_dir or output_path.parent
        temp_base.mkdir(parents=True, exist_ok=True)
        temp_root = Path(tempfile.mkdtemp(prefix="docustudio_render_", dir=str(temp_base)))

        # Step 5: Normalize each clip sequentially
        segment_paths: list[Path] = []
        segment_durations_ms: list[int] = []
        n_clips = len(ordered_video_clips)
        for idx, clip in enumerate(ordered_video_clips):
            _check_cancelled(cancel_event)
            pct = 8.0 + ((idx / max(1, n_clips)) * 28.0)
            _progress(round(pct, 1), f"Normalizing video clip {idx + 1}/{n_clips}: {clip.label}")
            seg_out = temp_root / f"seg_{idx:04d}.mp4"
            normalize_video_clip_to_segment(
                clip,
                output_path=seg_out,
                target_width=profile.width,
                target_height=profile.height,
                target_fps=profile.fps,
                preset="veryfast",
                crf=max(14, profile.crf - 2),
            )
            seg_probe = probe_media_file(seg_out, decode_check=False)
            segment_paths.append(seg_out)
            segment_durations_ms.append(max(100, seg_probe.duration_ms or clip.duration_ms))

        _check_cancelled(cancel_event)
        _progress(38.0, "Composing timeline cuts and video transitions...")
        composed_video, video_dur_ms, comp_logs = _compose_video_segments_with_transitions(
            ffmpeg_path=caps.ffmpeg_path,
            segment_paths=segment_paths,
            segment_clips=ordered_video_clips,
            segment_durations_ms=segment_durations_ms,
            timeline=timeline,
            work_dir=temp_root,
            profile=profile,
            cancel_event=cancel_event,
        )
        logs.extend(comp_logs)

        # Compute narration/audio span vs video span so narration is never cut off mid-sentence
        nar_end_ms = 0
        for t in timeline.tracks:
            if not t.muted and t.track_type == TrackType.NARRATION.value:
                for c in t.clips:
                    if not c.muted:
                        nar_end_ms = max(nar_end_ms, c.end_ms)

        target_total_ms = max(video_dur_ms, nar_end_ms)
        pad_tail_ms = max(0, target_total_ms - video_dur_ms)
        if pad_tail_ms > 200:
            warnings.append(
                f"Narration extends {pad_tail_ms}ms beyond video cuts; held final frame cleanly to preserve full narration."
            )

        _check_cancelled(cancel_event)
        _progress(46.0, "Mixing multi-track audio (narration, music ducking, SFX, limiter)...")
        mixed_audio = temp_root / "master_mix.wav"
        mix_timeline_audio(
            timeline,
            output_path=mixed_audio,
            target_duration_ms=target_total_ms,
            sample_rate=profile.audio_sample_rate,
            output_codec="pcm_s16le",
        )

        # Prepare optional SRT & text overlays
        srt_path: Path | None = None
        sub_cues = [c for c in timeline.subtitles if c.text.strip()]
        subtitle_track = next(
            (t for t in timeline.tracks if t.track_type == TrackType.SUBTITLE.value),
            None,
        )
        sub_track_visible = subtitle_track.visible if subtitle_track is not None else True
        if sub_cues and sub_track_visible and effective_sub_mode != SubtitleRenderMode.NONE.value:
            srt_path = temp_root / "subtitles.srt"
            srt_path.write_text(render_srt(sub_cues), encoding="utf-8")
            logs.append(f"Prepared {len(sub_cues)} subtitle cue(s) ({effective_sub_mode}).")

        overlay_track = next(
            (t for t in timeline.tracks if t.track_type == TrackType.TEXT_OVERLAY.value),
            None,
        )
        overlay_visible = overlay_track.visible if overlay_track is not None else True
        active_overlays = timeline.text_overlays if overlay_visible else []

        vfilters_final: list[str] = []
        if pad_tail_ms > 50:
            vfilters_final.append(f"tpad=stop_mode=clone:stop_duration={ms_to_ffmpeg_seconds(pad_tail_ms)}")

        font_fallback_used = False
        if active_overlays:
            if not caps.has_filter("drawtext"):
                warnings.append("FFmpeg drawtext filter is unavailable; text overlays were skipped.")
            else:
                for ov_idx, ov in enumerate(active_overlays):
                    if not ov.text.strip():
                        continue
                    font_path, used_fb = resolve_overlay_font(ov.font_family)
                    if used_fb:
                        font_fallback_used = True
                    txt_file = temp_root / f"overlay_{ov_idx:03d}.txt"
                    txt_file.write_text(ov.text.strip(), encoding="utf-8")
                    vfilters_final.append(
                        build_drawtext_filter(ov, textfile_path=txt_file, font_path=font_path)
                    )
                if font_fallback_used:
                    warnings.append("Requested overlay font was not installed; used system default Sans font.")

        if srt_path and effective_sub_mode == SubtitleRenderMode.HARD_BURN_IN.value:
            if caps.has_filter("subtitles"):
                vfilters_final.append(f"subtitles='{escape_ffmpeg_filter_path(srt_path)}'")
            else:
                warnings.append("FFmpeg subtitles filter unavailable; falling back to soft subtitles.")
                effective_sub_mode = SubtitleRenderMode.SOFT_SUBTITLES.value

        staged_output = temp_root / f"staged_master.{profile.container_format}"
        cmd: list[str] = [
            caps.ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-progress",
            "pipe:1",
            "-nostats",
            "-i",
            str(composed_video),
            "-i",
            str(mixed_audio),
        ]

        attach_soft_subs = bool(
            srt_path
            and effective_sub_mode == SubtitleRenderMode.SOFT_SUBTITLES.value
            and caps.has_encoder("mov_text")
        )
        if attach_soft_subs and srt_path is not None:
            cmd.extend(["-i", str(srt_path)])

        cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
        if attach_soft_subs:
            cmd.extend(["-map", "2:0", "-c:s", "mov_text"])

        if vfilters_final:
            cmd.extend(["-vf", ",".join(vfilters_final)])

        cmd.extend(
            [
                "-c:v",
                profile.video_codec,
                "-preset",
                profile.preset,
                "-crf",
                str(profile.crf),
                "-r",
                f"{profile.fps:.3f}",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                profile.audio_codec,
                "-b:a",
                profile.audio_bitrate,
                "-ar",
                str(profile.audio_sample_rate),
                "-ac",
                "2",
                "-shortest",
                "-movflags",
                "+faststart",
                str(staged_output),
            ]
        )

        _check_cancelled(cancel_event)
        _progress(54.0, f"Encoding {profile.width}x{profile.height} MP4 master...")
        rc, stderr_out = _run_cancellable_ffmpeg(
            cmd,
            cancel_event=cancel_event,
            total_duration_ms=target_total_ms,
            progress_callback=progress_callback,
            progress_start=54.0,
            progress_end=92.0,
            stage_label=f"Encoding {profile.label}...",
        )
        if rc != 0 or not staged_output.is_file() or staged_output.stat().st_size == 0:
            raise EditorValidationError(
                f"Final FFmpeg render encode failed (exit {rc}): {stderr_out.strip() or 'Unknown FFmpeg error'}"
            )

        _check_cancelled(cancel_event)
        _progress(94.0, "Validating rendered video stream, audio stream, and container integrity...")
        final_probe = validate_rendered_video(
            staged_output,
            expect_audio=True,
            min_duration_ms=100,
        )

        # Atomic move into persistent final output destination
        tmp_dest = output_path.with_suffix(f".tmp_{os.getpid()}{output_path.suffix}")
        shutil.copyfile(staged_output, tmp_dest)
        os.replace(tmp_dest, output_path)
        elapsed = round(time.monotonic() - started, 2)
        _progress(100.0, f"Render completed and validated in {elapsed}s ({final_probe.width}x{final_probe.height}).")

        return RenderResult(
            success=True,
            output_path=str(output_path),
            width=final_probe.width,
            height=final_probe.height,
            fps=final_probe.fps,
            duration_ms=final_probe.duration_ms,
            file_size_bytes=final_probe.file_size_bytes,
            checksum=final_probe.checksum,
            container_format=final_probe.container_format,
            video_codec=final_probe.video_codec,
            audio_codec=final_probe.audio_codec,
            has_audio=final_probe.has_audio,
            upscaled=profile.upscaled_from_source,
            font_fallback_used=font_fallback_used,
            subtitle_mode_used=effective_sub_mode,
            warnings=warnings,
            logs=logs,
            validation_info=final_probe.to_dict(),
        )

    except RenderCancelledError as exc:
        logs.append(f"[CANCELLED] {exc}")
        return RenderResult(
            success=False,
            warnings=warnings,
            logs=logs,
            error_code=exc.code,
            error_message=str(exc),
        )
    except EditorError as exc:
        logs.append(f"[ERROR:{exc.code}] {exc}")
        return RenderResult(
            success=False,
            warnings=warnings,
            logs=logs,
            error_code=exc.code,
            error_message=str(exc),
        )
    except Exception as exc:
        logs.append(f"[ERROR] {exc}")
        return RenderResult(
            success=False,
            warnings=warnings,
            logs=logs,
            error_code="RENDER_FAILED",
            error_message=str(exc),
        )
    finally:
        if temp_root is not None and temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)
