"""Phase 9 unit and real-FFmpeg integration tests for Video Editor Agent & Video Assembly Engine."""

from __future__ import annotations

import importlib.util
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import zlib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from agents import get_agent_registry  # noqa: E402
from agents.editor_agent import (  # noqa: E402
    AudioMixSettings,
    ClipEffectsConfig,
    EditorValidationError,
    SubtitleCue,
    SubtitleRenderMode,
    TimelineClip,
    TimelineIntegrityError,
    TimelineManager,
    TimelineProject,
    TimelineTextOverlay,
    TimelineTrack,
    TimelineTransition,
    TrackType,
    TransitionType,
    UnsupportedTransitionError,
    VideoEditorAgent,
    build_initial_timeline,
    build_narration_sync_report,
    check_ffmpeg_capabilities,
    extract_representative_frame,
    format_srt_timestamp,
    format_vtt_timestamp,
    generate_estimated_subtitles_from_scenes,
    mix_timeline_audio,
    ms_to_seconds,
    normalize_video_clip_to_segment,
    parse_subtitles,
    probe_media_file,
    render_srt,
    render_timeline_video,
    render_vtt,
    resolve_export_profile,
    seconds_to_ms,
    validate_rendered_video,
    validate_transition,
)
from agents.editor_agent.subtitle_manager import build_drawtext_filter  # noqa: E402
from runtime_worker.agent_ops import (  # noqa: E402
    ALLOWED_AGENT_TASK_TYPES,
    WorkerAgentOperationsRunner,
)
from runtime_worker.hardware import HardwareSnapshot  # noqa: E402
from runtime_worker.model_ops import WorkerModelOperationsRunner  # noqa: E402

HAS_FULL_BACKEND = (
    importlib.util.find_spec("sqlalchemy") is not None
    and importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("pydantic_settings") is not None
    and importlib.util.find_spec("httpx") is not None
)

_CAPS = check_ffmpeg_capabilities()
HAS_FFMPEG = _CAPS.ffmpeg_available and _CAPS.ffprobe_available


def _write_png_file(path: Path, width: int = 320, height: int = 180) -> Path:
    """Create a valid uncompressed RGB PNG file using stdlib zlib."""
    path.parent.mkdir(parents=True, exist_ok=True)

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    row = b"\x00" + (b"\x20\x70\xb0" * width)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(row * height, level=1))
        + _chunk(b"IEND", b"")
    )
    path.write_bytes(png_bytes)
    return path


def _make_sample_mp4(
    path: Path,
    *,
    width: int = 640,
    height: int = 360,
    fps: int = 24,
    duration_s: float = 2.0,
    color: str = "navy",
) -> Path:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary required")
    path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s={width}x{height}:r={fps}:d={duration_s}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        shell=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed creating test MP4: {res.stderr}")
    return path


def _make_sample_wav(
    path: Path,
    *,
    duration_s: float = 2.0,
    freq_hz: int = 440,
    sample_rate: int = 24000,
) -> Path:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary required")
    path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq_hz}:sample_rate={sample_rate}:duration={duration_s}",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        shell=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed creating test WAV: {res.stderr}")
    return path


class _DummyAuth:
    class _Creds:
        session_id = "sess_test_phase9"

    credentials = _Creds()

    @staticmethod
    def auth_headers() -> dict[str, str]:
        return {"Authorization": "Bearer test_token"}


class _FakeWorkerClient:
    def __init__(self, source_files_by_asset_id: dict[str, Path]) -> None:
        self.source_files_by_asset_id = source_files_by_asset_id
        self.reports: list[dict[str, Any]] = []
        self.uploads: list[tuple[str, str, dict[str, str]]] = []
        self.pending_tasks: list[dict[str, Any]] = []

    def get_json(self, path: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        return {"data": {"tasks": list(self.pending_tasks)}}

    def post_json(
        self,
        path: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        self.reports.append({"path": path, "payload": payload})
        return {"success": True}

    def download_to_file(
        self,
        path: str,
        dest_path: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        # path format: /api/v1/projects/{project_id}/assets/{asset_id}/download
        parts = [p for p in path.split("/") if p]
        asset_id = parts[-2]
        src = self.source_files_by_asset_id[asset_id]
        shutil.copyfile(src, dest_path)

    def post_multipart_file(
        self,
        path: str,
        *,
        file_path: str,
        field_name: str,
        form_fields: dict[str, str],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        self.uploads.append((path, file_path, dict(form_fields)))
        return {
            "data": {
                "render_asset_id": f"rnd_{uuid.uuid4().hex[:8]}",
                "asset_id": f"ast_{uuid.uuid4().hex[:8]}",
                "validated": True,
                "file_size_bytes": Path(file_path).stat().st_size,
            }
        }


class Phase9UnitTests(unittest.TestCase):
    def test_agent_registry_marks_video_editor_implemented(self) -> None:
        registry = get_agent_registry()
        agent = registry.get("video_editor_agent")
        meta = agent.describe()
        self.assertTrue(agent.implemented)
        self.assertEqual(meta.stage_order, 4)
        self.assertEqual(meta.planned_phase, "Phase 9")
        self.assertFalse(meta.requires_gpu)

        health = VideoEditorAgent().health_check()
        self.assertEqual(health["agent_id"], "video_editor_agent")
        self.assertIn("ffmpeg_available", health)

    def test_integer_millisecond_and_subtitle_parsers(self) -> None:
        self.assertEqual(seconds_to_ms(1.2345), 1234)
        self.assertEqual(ms_to_seconds(2500), 2.5)
        self.assertEqual(format_srt_timestamp(3723456), "01:02:03,456")
        self.assertEqual(format_vtt_timestamp(3723456), "01:02:03.456")

        srt_raw = (
            "1\n"
            "00:00:00,000 --> 00:00:02,250\n"
            "First caption line.\n\n"
            "2\n"
            "00:00:02,500 --> 00:00:05,000\n"
            "Second caption line.\n"
        )
        cues = parse_subtitles(srt_raw)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0].start_ms, 0)
        self.assertEqual(cues[0].end_ms, 2250)
        self.assertEqual(cues[1].text, "Second caption line.")

        vtt_raw = render_vtt(cues)
        self.assertTrue(vtt_raw.startswith("WEBVTT"))
        reparsed = parse_subtitles(vtt_raw)
        self.assertEqual(len(reparsed), 2)
        self.assertEqual(render_srt(reparsed).count("-->"), 2)

        est = generate_estimated_subtitles_from_scenes(
            [
                {
                    "narration_text": "Ocean currents carry heat across hemispheres. Scientists track floats.",
                    "duration_ms": 4000,
                }
            ],
            max_chars_per_cue=48,
        )
        self.assertGreaterEqual(len(est), 2)
        self.assertTrue(all(c.timing_source == "estimated_from_script" for c in est))

    def test_timeline_editing_transitions_and_sync_report(self) -> None:
        vtrack = TimelineTrack(track_id="trk_v", track_type=TrackType.VIDEO.value, name="Video", order_index=0)
        ntrack = TimelineTrack(track_id="trk_n", track_type=TrackType.NARRATION.value, name="Nar", order_index=1)
        c1 = TimelineClip(
            clip_id="clp_1",
            track_id="trk_v",
            asset_id="ast_1",
            source_path="/tmp/a.mp4",
            source_type="video",
            label="Scene 1",
            start_ms=0,
            end_ms=2000,
            in_point_ms=0,
            out_point_ms=2000,
            source_duration_ms=2000,
            section_id="sec_1",
            position_index=0,
        )
        c2 = TimelineClip(
            clip_id="clp_2",
            track_id="trk_v",
            asset_id="ast_2",
            source_path="/tmp/b.mp4",
            source_type="video",
            label="Scene 2",
            start_ms=2000,
            end_ms=4000,
            in_point_ms=0,
            out_point_ms=2000,
            source_duration_ms=2000,
            section_id="sec_2",
            position_index=1,
        )
        vtrack.clips = [c1, c2]
        n1 = TimelineClip(
            clip_id="clp_n1",
            track_id="trk_n",
            asset_id="ast_n1",
            source_path="/tmp/n1.wav",
            source_type="audio",
            label="Nar 1",
            start_ms=0,
            end_ms=3400,
            in_point_ms=0,
            out_point_ms=3400,
            source_duration_ms=3400,
            section_id="sec_1",
        )
        ntrack.clips = [n1]

        tl = TimelineProject(
            timeline_id="tml_test",
            project_id="prj_test",
            name="Test",
            tracks=[vtrack, ntrack],
        )
        mgr = TimelineManager(tl)
        snap_before = mgr.snapshot()

        # Valid adjacent crossfade
        tr = TimelineTransition(
            transition_id="trn_1",
            from_clip_id="clp_1",
            to_clip_id="clp_2",
            transition_type=TransitionType.CROSSFADE.value,
            duration_ms=500,
        )
        validate_transition(tr, ordered_clips=vtrack.clips)
        tl.transitions.append(tr)

        # Reject invalid/non-adjacent/overlong transitions
        with self.assertRaises(UnsupportedTransitionError):
            validate_transition(
                TimelineTransition(
                    transition_id="bad",
                    from_clip_id="clp_1",
                    to_clip_id="clp_2",
                    transition_type="star_wipe_99",
                    duration_ms=500,
                ),
                ordered_clips=vtrack.clips,
            )
        with self.assertRaises(UnsupportedTransitionError):
            validate_transition(
                TimelineTransition(
                    transition_id="long",
                    from_clip_id="clp_1",
                    to_clip_id="clp_2",
                    transition_type="crossfade",
                    duration_ms=1950,
                ),
                ordered_clips=vtrack.clips,
            )

        # Split non-destructively then check timeline reflow & integrity
        first, second = mgr.split_clip("clp_1", split_offset_ms=1000)
        self.assertEqual(first.duration_ms, 1000)
        self.assertEqual(second.duration_ms, 1000)
        self.assertEqual(len(vtrack.clips), 3)
        # Stale transition clp_1 -> clp_2 pruned because `second` sits between them
        self.assertEqual(len(tl.transitions), 0)
        mgr.validate_integrity()

        # Narration longer than scene warning without truncation
        sync = build_narration_sync_report(video_clips=[c1], narration_clips=[n1])
        self.assertEqual(sync[0].status, "narration_longer_than_scene")
        self.assertGreater(sync[0].difference_ms, 0)

        # Undo restores previous snapshot cleanly
        restored = TimelineManager.from_snapshot(snap_before)
        self.assertEqual(len(restored.get_primary_track("video").clips), 2)

    def test_drawtext_and_export_profile_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            txt_path = Path(tmp) / "overlay:test.txt"
            txt_path.write_text('Chapter 1: "Deep Sea"', encoding="utf-8")
            filt = build_drawtext_filter(
                TimelineTextOverlay(
                    overlay_id="ovl_1",
                    track_id="trk_ovl",
                    text='Chapter 1: "Deep Sea"',
                    start_ms=0,
                    end_ms=2000,
                ),
                textfile_path=txt_path,
                font_path=None,
            )
            self.assertIn("textfile='", filt)
            self.assertNotIn("Chapter 1", filt)  # text safely stored in textfile

        # Custom export rejects odd dimensions
        with self.assertRaises(EditorValidationError):
            resolve_export_profile(profile_id="custom", custom_width=1281, custom_height=720)
        prof = resolve_export_profile(profile_id="youtube_shorts_1080p", quality_preset="high")
        self.assertEqual((prof.width, prof.height, prof.aspect_ratio), (1080, 1920, "9:16"))


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg & FFprobe binaries required for real render integration tests")
class Phase9RealFfmpegTests(unittest.TestCase):
    def test_clip_normalization_audio_mix_and_full_render_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory(prefix="docustudio_p9_test_") as tmp:
            root = Path(tmp)
            clip1 = _make_sample_mp4(root / "scene1.mp4", width=640, height=360, fps=24, duration_s=2.0, color="navy")
            clip2 = _make_sample_mp4(root / "scene2.mp4", width=640, height=360, fps=24, duration_s=2.0, color="teal")
            img3 = _write_png_file(root / "scene3.png", width=640, height=360)
            nar_wav = _make_sample_wav(root / "narration.wav", duration_s=4.5, freq_hz=440)
            bgm_wav = _make_sample_wav(root / "bgm.wav", duration_s=2.5, freq_hz=220)

            # Test fit_pad 9:16 normalization + visual filters
            seg_916 = root / "norm_916.mp4"
            normalize_video_clip_to_segment(
                TimelineClip(
                    clip_id="clp_norm",
                    track_id="trk_v",
                    asset_id="a1",
                    source_path=str(clip1),
                    source_type="video",
                    label="Portrait Fit",
                    start_ms=0,
                    end_ms=1200,
                    in_point_ms=0,
                    out_point_ms=1200,
                    source_duration_ms=2000,
                    fit_mode="fit_pad",
                    effects=ClipEffectsConfig(
                        brightness=0.05,
                        contrast=1.1,
                        saturation=1.15,
                        vignette=True,
                        fade_in_ms=200,
                    ),
                ),
                output_path=seg_916,
                target_width=360,
                target_height=640,
                target_fps=24.0,
            )
            p_916 = probe_media_file(seg_916)
            self.assertEqual((p_916.width, p_916.height), (360, 640))

            # Build initial synchronized timeline
            tl = build_initial_timeline(
                project_id="prj_p9",
                project_name="Ocean Test",
                width=1280,
                height=720,
                fps=24.0,
                aspect_ratio="16:9",
                scene_items=[
                    {"scene_id": "sc_1", "scene_number": 1, "section_id": "sec_1", "asset_id": "a1", "file_path": str(clip1), "source_type": "video", "label": "Scene 1"},
                    {"scene_id": "sc_2", "scene_number": 2, "section_id": "sec_1", "asset_id": "a2", "file_path": str(clip2), "source_type": "video", "label": "Scene 2"},
                    {"scene_id": "sc_3", "scene_number": 3, "section_id": "sec_2", "asset_id": "a3", "file_path": str(img3), "source_type": "image", "duration_seconds": 1.5, "label": "Scene 3 Still"},
                ],
                narration_items=[
                    {"asset_id": "n1", "file_path": str(nar_wav), "section_id": "sec_1", "label": "Narration"},
                ],
                subtitle_cues=[
                    SubtitleCue(cue_id="sub_1", index=1, start_ms=200, end_ms=2200, text="Deep ocean hydrothermal vents.", timing_source="uploaded"),
                    SubtitleCue(cue_id="sub_2", index=2, start_ms=2400, end_ms=4400, text="Life thriving without sunlight.", timing_source="uploaded"),
                ],
            )
            tl.subtitle_mode = SubtitleRenderMode.HARD_BURN_IN.value
            tl.audio_mix = AudioMixSettings(ducking_enabled=True, loudness_normalize=True)

            # Add background music track with looping & crossfade transition
            vclips = tl.tracks[0].clips
            tl.transitions.append(
                TimelineTransition(
                    transition_id="trn_xfade",
                    from_clip_id=vclips[0].clip_id,
                    to_clip_id=vclips[1].clip_id,
                    transition_type=TransitionType.CROSSFADE.value,
                    duration_ms=400,
                )
            )
            music_track = next(t for t in tl.tracks if t.track_type == TrackType.MUSIC.value)
            music_track.clips.append(
                TimelineClip(
                    clip_id="clp_bgm",
                    track_id=music_track.track_id,
                    asset_id="m1",
                    source_path=str(bgm_wav),
                    source_type="audio",
                    label="Ambient Score",
                    start_ms=0,
                    end_ms=4800,
                    in_point_ms=0,
                    out_point_ms=2500,
                    source_duration_ms=2500,
                    loop_enabled=True,
                    fade_out_ms=400,
                )
            )
            tl.text_overlays.append(
                TimelineTextOverlay(
                    overlay_id="ovl_title",
                    track_id="trk_ovl",
                    text='Zone 1: "Abyssal Plain"',
                    start_ms=200,
                    end_ms=2000,
                    position_preset="top_center",
                    font_size=32,
                )
            )

            # Test standalone audio mixer with ducking
            mixed_wav = root / "mixed.wav"
            mix_timeline_audio(tl, output_path=mixed_wav, target_duration_ms=4800)
            mix_probe = probe_media_file(mixed_wav)
            self.assertTrue(mix_probe.has_audio)
            self.assertGreaterEqual(mix_probe.duration_ms, 4300)

            # End-to-end 720p render with xfade + ducking + hard-burned SRT + drawtext
            out_mp4 = root / "master_720p.mp4"
            progress_points: list[float] = []
            res = render_timeline_video(
                tl,
                output_path=out_mp4,
                profile_id="youtube_landscape_720p",
                quality_preset="draft",
                progress_callback=lambda pct, msg: progress_points.append(pct),
            )
            self.assertTrue(res.success, msg=f"Render failed: {res.error_message}")
            self.assertTrue(out_mp4.is_file())
            self.assertGreater(res.file_size_bytes, 1024)
            self.assertTrue(res.upscaled)  # 640x360 sources upscaled to 1280x720
            self.assertGreater(len(progress_points), 1)

            verified = validate_rendered_video(out_mp4, expect_audio=True)
            self.assertEqual((verified.width, verified.height), (1280, 720))
            self.assertEqual(verified.video_codec, "h264")
            self.assertTrue(verified.has_audio)
            self.assertEqual(verified.audio_codec, "aac")
            self.assertGreaterEqual(verified.duration_ms, 4000)

            # Soft subtitle render + keyframe extraction hook
            soft_mp4 = root / "master_soft.mp4"
            res_soft = render_timeline_video(
                tl,
                output_path=soft_mp4,
                profile_id="custom",
                custom_width=640,
                custom_height=360,
                custom_fps=24.0,
                quality_preset="draft",
                subtitle_mode="soft_subtitles",
            )
            self.assertTrue(res_soft.success, msg=res_soft.error_message)
            kf = extract_representative_frame(
                soft_mp4,
                output_image_path=root / "keyframe.png",
                timestamp_seconds=0.5,
            )
            self.assertTrue(kf.is_file())
            self.assertGreater(kf.stat().st_size, 100)

    def test_render_cancellation_terminates_cleanly(self) -> None:
        with tempfile.TemporaryDirectory(prefix="docustudio_p9_cancel_") as tmp:
            root = Path(tmp)
            clip1 = _make_sample_mp4(root / "c1.mp4", width=640, height=360, duration_s=4.0)
            tl = build_initial_timeline(
                project_id="prj_cancel",
                project_name="Cancel Test",
                width=1280,
                height=720,
                fps=24.0,
                scene_items=[{"asset_id": "a1", "file_path": str(clip1), "source_type": "video", "label": "S1"}],
                narration_items=[],
            )
            cancel_ev = threading.Event()
            cancel_ev.set()
            out_mp4 = root / "cancelled.mp4"
            res = render_timeline_video(
                tl,
                output_path=out_mp4,
                profile_id="youtube_landscape_720p",
                quality_preset="draft",
                cancel_event=cancel_ev,
            )
            self.assertFalse(res.success)
            self.assertEqual(res.error_code, "RENDER_CANCELLED")
            self.assertFalse(out_mp4.exists())

    def test_worker_agent_ops_allowlist_and_editor_render(self) -> None:
        for required_task in (
            "editor_timeline_build",
            "editor_clip_process",
            "editor_audio_mix",
            "editor_render_video",
            "editor_render_validate",
        ):
            self.assertIn(required_task, ALLOWED_AGENT_TASK_TYPES)

        with tempfile.TemporaryDirectory(prefix="docustudio_p9_worker_") as tmp:
            root = Path(tmp)
            clip1 = _make_sample_mp4(root / "w1.mp4", width=640, height=360, duration_s=1.5)
            nar1 = _make_sample_wav(root / "wnar.wav", duration_s=1.5)

            tl = build_initial_timeline(
                project_id="prj_w",
                project_name="Worker Render",
                width=640,
                height=360,
                fps=24.0,
                scene_items=[{"asset_id": "ast_v1", "file_path": str(clip1), "source_type": "video", "label": "Clip 1"}],
                narration_items=[{"asset_id": "ast_a1", "file_path": str(nar1), "label": "Nar 1"}],
            )

            client = _FakeWorkerClient({"ast_v1": clip1, "ast_a1": nar1})
            auth = _DummyAuth()
            hw_snap = HardwareSnapshot(
                gpus=[],
                cuda_available=False,
                gpu_count=0,
                cuda_version=None,
                pytorch_version=None,
                system_ram_total_mb=16384,
                system_ram_available_mb=12000,
                cpu_count=4,
                os="Linux",
                python_version="3.11.2",
                disk_total_mb=100000,
                disk_available_mb=80000,
            )
            model_ops = WorkerModelOperationsRunner(
                authenticator=auth,  # type: ignore[arg-type]
                client=client,  # type: ignore[arg-type]
                provider="colab",
                cache_dir=str(root / "cache"),
                persistence_type="persistent",
                hardware_inspector=lambda: hw_snap,
            )
            runner = WorkerAgentOperationsRunner(
                authenticator=auth,  # type: ignore[arg-type]
                client=client,  # type: ignore[arg-type]
                model_ops=model_ops,
            )

            # Unsupported task rejected explicitly
            bad_res = runner.execute_task(
                {"task_id": "tsk_bad", "project_id": "prj_w", "task_type": "not_allowed_op", "payload": {}}
            )
            self.assertEqual(bad_res["status"], "failed")
            self.assertEqual(bad_res["error_code"], "UNSUPPORTED_WORKER_TASK")

            # Execute real worker render task
            ok_res = runner.execute_task(
                {
                    "task_id": "tsk_ed_1",
                    "project_id": "prj_w",
                    "task_type": "editor_render_video",
                    "payload": {
                        "render_job_id": "rjb_worker_1",
                        "attempt_id": "rat_worker_1",
                        "timeline": tl.to_dict(),
                        "export_settings": {
                            "profile_id": "custom",
                            "quality_preset": "draft",
                            "custom_width": 640,
                            "custom_height": 360,
                            "custom_fps": 24.0,
                            "custom_aspect_ratio": "16:9",
                        },
                    },
                }
            )
            self.assertEqual(ok_res["status"], "completed", msg=ok_res.get("error_message"))
            self.assertEqual(len(client.uploads), 1)
            self.assertIn("/upload-render", client.uploads[0][0])


@unittest.skipUnless(
    HAS_FULL_BACKEND and HAS_FFMPEG,
    "FastAPI/SQLAlchemy/httpx + FFmpeg required for backend DB, API, concurrency & recovery tests",
)
class Phase9BackendPersistenceAndRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="docustudio_p9_be_")
        self.root = Path(self._tmpdir.name)

        from app.core.config import Settings
        from app.db.base import dispose_database_engines, get_session_factory, init_database
        from app.db.models import (
            AudioAssetModel,
            ProjectAssetModel,
            ProjectModel,
            SceneAssetModel,
            ScriptModel,
            VisualSceneModel,
        )
        from app.services.checkpoint_service import resolve_project_storage
        from app.services.editor_service import EditorService
        from app.services.recovery_service import RecoveryService

        self.db_path = self.root / "studio.db"
        self.storage_root = self.root / "projects"
        self.settings = Settings(
            database_url=f"sqlite:///{self.db_path}",
            storage_local_path=str(self.storage_root),
        )
        dispose_database_engines()
        init_database(self.settings.database_url)
        SessionLocal = get_session_factory(self.settings.database_url)
        self.db = SessionLocal()
        self.storage = resolve_project_storage(self.settings)
        self.EditorService = EditorService
        self.RecoveryService = RecoveryService

        # Seed project + real video & audio files inside project storage
        self.project_id = f"prj_{uuid.uuid4().hex[:8]}"
        self.storage.initialize_project_workspace(
            self.project_id,
            {"project_id": self.project_id, "project_name": "Phase 9 DB Test"},
        )
        proj_dir = self.storage.resolve_project_root(self.project_id)
        v_path = _make_sample_mp4(proj_dir / "videos" / "clip1.mp4", width=640, height=360, duration_s=1.5)
        a_path = _make_sample_wav(proj_dir / "audio" / "nar1.wav", duration_s=1.5)

        self.db.add(
            ProjectModel(
                project_id=self.project_id,
                project_name="Phase 9 DB Test",
                description="Persistence verification",
                youtube_channel="DocuChannel",
                production_mode="ai_video",
                mode_locked=True,
                video_type="Documentary",
                video_style="Cinematic",
                resolution="720p",
                duration=1,
                aspect_ratio="16:9",
                motion_style="realistic",
            )
        )
        self.script_id = f"scr_{uuid.uuid4().hex[:8]}"
        self.db.add(
            ScriptModel(
                script_id=self.script_id,
                project_id=self.project_id,
                title="Phase 9 DB Test Script",
                topic="Persistence verification",
                is_approved=True,
                status="approved",
            )
        )
        self.v_asset_id = f"ast_v_{uuid.uuid4().hex[:6]}"
        self.a_asset_id = f"ast_a_{uuid.uuid4().hex[:6]}"
        self.db.add_all(
            [
                ProjectAssetModel(
                    asset_id=self.v_asset_id,
                    project_id=self.project_id,
                    filename="clip1.mp4",
                    asset_type="video",
                    storage_path="videos/clip1.mp4",
                    file_size=v_path.stat().st_size,
                    mime_type="video/mp4",
                    checksum="stub",
                ),
                ProjectAssetModel(
                    asset_id=self.a_asset_id,
                    project_id=self.project_id,
                    filename="nar1.wav",
                    asset_type="audio",
                    storage_path="audio/nar1.wav",
                    file_size=a_path.stat().st_size,
                    mime_type="audio/wav",
                    checksum="stub",
                ),
            ]
        )
        self.db.flush()
        self.scene_id = f"scn_{uuid.uuid4().hex[:6]}"
        self.scene_asset_id = f"sas_{uuid.uuid4().hex[:6]}"
        self.db.add(
            VisualSceneModel(
                scene_id=self.scene_id,
                project_id=self.project_id,
                script_id=self.script_id,
                source_section_id="sec_1",
                source_section_title="Intro",
                scene_number=1,
                scene_title="Opening Shot",
                narration_text="Opening narration line.",
                estimated_duration_seconds=1.5,
                target_clip_duration_seconds=1.5,
                active_video_asset_id=self.scene_asset_id,
                generation_status="completed",
                plan_approved=True,
            )
        )
        self.db.flush()
        self.db.add(
            SceneAssetModel(
                scene_asset_id=self.scene_asset_id,
                asset_id=self.v_asset_id,
                project_id=self.project_id,
                scene_id=self.scene_id,
                asset_role="generated_video",
                is_preferred=True,
                container_format="mp4",
                width=640,
                height=360,
                fps=24.0,
                duration_seconds=1.5,
                file_size_bytes=v_path.stat().st_size,
                checksum="stub",
                validated=True,
            )
        )
        self.db.add(
            AudioAssetModel(
                audio_asset_id=f"aud_{uuid.uuid4().hex[:6]}",
                asset_id=self.a_asset_id,
                project_id=self.project_id,
                script_id=self.script_id,
                section_id="sec_1",
                section_order=1,
                role="section",
                audio_format="wav",
                sample_rate=24000,
                channels=1,
                duration_seconds=1.5,
                file_size_bytes=a_path.stat().st_size,
                checksum="stub",
                validated=True,
            )
        )
        self.db.commit()

    def tearDown(self) -> None:
        from app.db.base import dispose_database_engines

        self.db.close()
        dispose_database_engines()
        self._tmpdir.cleanup()

    def test_timeline_version_render_history_and_recovery(self) -> None:
        from app.schemas.editor import RenderStartRequest, TimelineBuildRequest
        from app.db.models import RenderJobModel

        svc = self.EditorService(self.db, self.settings)
        tl = svc.build_timeline(self.project_id, TimelineBuildRequest())
        self.assertGreaterEqual(len(tl.tracks[0].clips), 1)
        svc.save_version(self.project_id, "Checkpoint 1")
        undone = svc.undo_timeline(self.project_id)
        self.assertEqual(undone.current_version, 3)
        self.assertTrue(any(v.version_number == 3 and "Undo to v1" in v.change_note for v in undone.versions))

        # Synchronous render writes MP4 into exports/ and creates RenderAsset
        job1 = svc.start_render(
            self.project_id,
            RenderStartRequest(
                profile_id="custom",
                quality_preset="draft",
                custom_width=640,
                custom_height=360,
                custom_fps=24.0,
            ),
            run_async=False,
        )
        self.assertEqual(job1.status, "completed")
        self.assertIsNotNone(job1.output_asset)

        # Second render preserves first render asset (both present in workspace)
        job2 = svc.start_render(
            self.project_id,
            RenderStartRequest(
                profile_id="custom",
                quality_preset="draft",
                custom_width=640,
                custom_height=360,
                custom_fps=24.0,
            ),
            run_async=False,
        )
        self.assertEqual(job2.status, "completed")
        ws = svc.get_workspace(self.project_id)
        self.assertEqual(len(ws.render_assets), 2)
        self.assertEqual(sum(1 for a in ws.render_assets if a.is_latest), 1)

        # Recovery marks interrupted render jobs without deleting saved timeline or completed exports
        interrupted_job = RenderJobModel(
            render_job_id="rjb_crashed",
            project_id=self.project_id,
            timeline_id=tl.timeline_id,
            execution_target="local",
            profile_id="youtube_landscape_720p",
            quality_preset="standard",
            subtitle_mode="none",
            status="running",
            progress_percent=42.0,
            current_step="Encoding...",
        )
        self.db.add(interrupted_job)
        self.db.commit()

        rec = self.RecoveryService(self.db, self.storage, self.settings)
        reconciled_count = rec.run_startup_recovery()
        self.assertGreaterEqual(reconciled_count, 1)
        self.db.refresh(interrupted_job)
        self.assertEqual(interrupted_job.status, "interrupted")

        ws_after = svc.get_workspace(self.project_id)
        self.assertIsNotNone(ws_after.timeline)
        self.assertEqual(len(ws_after.render_assets), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
