"""Phase 8 unit and integration tests for Visual Agent, I2V/T2V, FFmpeg Validation & Recovery."""

from __future__ import annotations

import importlib.util
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from agents import get_agent_registry  # noqa: E402
from agents.visual_agent import (  # noqa: E402
    ImageGenerationRequest,
    VideoGenerationRequest,
    VisualFallbackResolver,
    VisualGenerationAgent,
    VisualGenerationMode,
    VisualMediaValidationError,
    VisualValidationError,
    build_scene_prompts,
    estimate_scene_duration_seconds,
    infer_visual_elements_from_narration,
    is_ffmpeg_available,
    is_ffprobe_available,
    plan_scenes_from_script,
    split_scene_narration,
    validate_image_file,
    validate_video_file,
)
from model_manager import (  # noqa: E402
    FallbackConfigRecord,
    GPUDeviceSnapshotInfo,
    GPUResourceManager,
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelDefinition,
    ModelFallbackManager,
    ModelLifecycleManager,
    ModelRegistry,
    PrecisionMode,
)
from runtime_worker.agent_ops import (  # noqa: E402
    ALLOWED_AGENT_TASK_TYPES,
    WorkerAgentOperationsRunner,
)
from runtime_worker.hardware import GPUDeviceSnapshot, HardwareSnapshot  # noqa: E402
from runtime_worker.model_ops import WorkerModelOperationsRunner  # noqa: E402

HAS_FULL_BACKEND = (
    importlib.util.find_spec("sqlalchemy") is not None
    and importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("pydantic_settings") is not None
    and importlib.util.find_spec("httpx") is not None
)
HAS_FFMPEG = is_ffmpeg_available() and is_ffprobe_available()


def _write_png_file(path: Path, width: int = 320, height: int = 180) -> Path:
    """Create a valid uncompressed PNG file with exact pixel dimensions using stdlib zlib."""
    path.parent.mkdir(parents=True, exist_ok=True)

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    row = b"\x00" + (b"\x18\x64\x96" * width)  # filter 0 + RGB pixels
    raw_scanlines = row * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw_scanlines, level=1))
        + _chunk(b"IEND", b"")
    )
    path.write_bytes(png_bytes)
    return path


def _write_real_mp4_file(
    path: Path,
    *,
    width: int = 320,
    height: int = 180,
    fps: int = 24,
    duration_seconds: float = 1.0,
) -> Path:
    """Create a real playable H.264 MP4 clip using local FFmpeg (shell=False)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary required for test video fixture")
    path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={width}x{height}:rate={fps}:duration={duration_seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        shell=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg test fixture failed: {proc.stderr}")
    return path


def _fake_hardware(
    *,
    connected: bool = True,
    gpu_count: int = 1,
    vram_per_gpu_mb: int = 15360,
    vram_free_mb: int = 15100,
    disk_available_mb: int = 90000,
    system_ram_total_mb: int = 32768,
) -> HardwareProfile:
    gpus = (
        [
            GPUDeviceSnapshotInfo(
                index=idx,
                name="Tesla T4",
                total_vram_mb=vram_per_gpu_mb,
                used_vram_mb=vram_per_gpu_mb - vram_free_mb,
                available_vram_mb=vram_free_mb,
                uuid=f"GPU-PHASE8-T4-{idx}",
                compute_capability="7.5",
                utilization_percent=4.0,
            )
            for idx in range(gpu_count)
        ]
        if connected
        else []
    )
    return HardwareProfile(
        gpus=gpus,
        cuda_available=connected,
        cuda_version="12.1" if connected else None,
        pytorch_version="2.4.0",
        system_ram_total_mb=system_ram_total_mb,
        system_ram_available_mb=max(1024, system_ram_total_mb - 6000),
        disk_total_mb=120000,
        disk_available_mb=disk_available_mb,
        installed_packages={
            "torch",
            "diffusers",
            "transformers",
            "accelerate",
            "safetensors",
            "huggingface_hub",
        },
        runtime_connected=connected,
        provider="colab" if connected else "kaggle" if gpu_count > 1 else "none",
    )


def _mark_model_cached(cache: ModelCacheManager, model: ModelDefinition) -> Path:
    model_dir = cache.model_directory(model.model_id, model.category)
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "model_index.json").write_text('{"_class_name": "TestPipeline"}', encoding="utf-8")
    (model_dir / "weights.safetensors").write_bytes(b"TESTWEIGHTS" * 64)
    cache.register_cached_model(model)
    return model_dir


def _sample_script_payload(*, is_approved: bool = True) -> dict[str, Any]:
    return {
        "script_id": "scr_phase8",
        "title": "Subsea Optical Highways",
        "topic": "How fiber-optic cables connect continents beneath the deep ocean",
        "is_approved": is_approved,
        "introduction": (
            "Across the abyssal plain, thin glass strands carry nearly all global internet traffic. "
            "Every second, pulses of laser light cross entire oceans in darkness."
        ),
        "sections": [
            {
                "section_id": "sec_1",
                "section_order": 1,
                "section_title": "Cable Ship Operations",
                "narration_text": (
                    "Specialized cable ships navigate storm-tossed waters to lower armored repeaters onto the sea floor. "
                    "Engineers monitor tension sensors continuously from the bridge."
                ),
            },
            {
                "section_id": "sec_2",
                "section_order": 2,
                "section_title": "Laser Signal Amplification",
                "narration_text": (
                    "Inside underwater server vaults and optical repeaters, erbium-doped fibers boost fading signals every eighty kilometers."
                ),
            },
        ],
        "conclusion": "Hidden beneath miles of seawater, this fragile network binds modern civilization together.",
    }


class _StubImageBackend:
    """Deterministic stub generating real PNG files honoring requested dimensions and failure triggers."""

    def __init__(self, *, fail_model_ids: set[str] | None = None, write_corrupt: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_model_ids = fail_model_ids or set()
        self.write_corrupt = write_corrupt

    def generate_image(
        self,
        *,
        model: ModelDefinition,
        capabilities: Any,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        prompt: str,
        negative_prompt: str,
        width: int,
        height: int,
        steps: int | None,
        guidance_scale: float | None,
        seed: int | None,
        output_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        if cancel_event is not None and cancel_event.is_set():
            from agents.visual_agent import VisualCancelledError

            raise VisualCancelledError()
        self.calls.append(
            {
                "model_id": model.model_id,
                "width": width,
                "height": height,
                "steps": steps,
                "precision": precision.value,
                "gpu_indices": list(gpu_indices),
            }
        )
        if model.model_id in self.fail_model_ids:
            raise RuntimeError(f"Simulated CUDA OOM on {model.model_id}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if self.write_corrupt:
            output_path.write_bytes(b"NOT_A_PNG")
        else:
            _write_png_file(output_path, width=width, height=height)
        return {"width": width, "height": height}


class _StubVideoBackend:
    """Deterministic stub creating real H.264 MP4 files via FFmpeg (or invalid bytes if requested)."""

    def __init__(self, *, fail_model_ids: set[str] | None = None, write_corrupt: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_model_ids = fail_model_ids or set()
        self.write_corrupt = write_corrupt

    def generate_video(
        self,
        *,
        model: ModelDefinition,
        capabilities: Any,
        generation_mode: str,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        video_prompt: str,
        negative_prompt: str,
        reference_image_path: Path | None,
        width: int,
        height: int,
        duration_seconds: float,
        fps: int,
        steps: int | None,
        guidance_scale: float | None,
        motion_intensity: float | None,
        seed: int | None,
        output_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        if cancel_event is not None and cancel_event.is_set():
            from agents.visual_agent import VisualCancelledError

            raise VisualCancelledError()
        self.calls.append(
            {
                "model_id": model.model_id,
                "generation_mode": generation_mode,
                "reference_image_path": str(reference_image_path) if reference_image_path else None,
                "width": width,
                "height": height,
                "fps": fps,
                "duration_seconds": duration_seconds,
                "gpu_indices": list(gpu_indices),
            }
        )
        if model.model_id in self.fail_model_ids:
            raise RuntimeError(f"Simulated video inference failure on {model.model_id}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if self.write_corrupt:
            output_path.write_bytes(b"CORRUPT_MP4_PAYLOAD")
        else:
            _write_real_mp4_file(
                output_path,
                width=width,
                height=height,
                fps=fps,
                duration_seconds=min(1.5, max(0.5, duration_seconds)),
            )
        return {"width": width, "height": height, "fps": fps}


class Phase8VisualUnitTests(unittest.TestCase):
    """Tests for Phase 8 Agent Registry, Scene Planning, Validators, GPU Limits & Fallbacks."""

    def test_agent_registry_marks_visual_agent_implemented(self) -> None:
        registry = get_agent_registry()
        items = {item.agent_id: item for item in registry.list_metadata()}
        self.assertEqual(len(items), 6)
        visual_meta = items["visual_generation_agent"]
        visual_agent = registry.get("visual_generation_agent")
        self.assertIsNotNone(visual_agent)
        self.assertTrue(visual_agent.implemented)  # type: ignore[union-attr]
        self.assertEqual(visual_meta.stage_order, 3)
        self.assertEqual(visual_meta.planned_phase, "Phase 8")
        self.assertIn("image_to_video", visual_meta.capabilities)
        self.assertIn("text_to_video", visual_meta.capabilities)

    def test_scene_planning_requires_approved_script_and_builds_grounded_prompts(self) -> None:
        unapproved = _sample_script_payload(is_approved=False)
        with self.assertRaises(VisualValidationError) as ctx:
            plan_scenes_from_script(script_payload=unapproved)
        self.assertEqual(ctx.exception.code, "SCRIPT_NOT_APPROVED")

        approved = _sample_script_payload(is_approved=True)
        scenes = plan_scenes_from_script(
            script_payload=approved,
            aspect_ratio="16:9",
            target_resolution="480p",
            visual_style="Documentary",
            motion_style="smooth",
            generation_mode=VisualGenerationMode.IMAGE_TO_VIDEO.value,
            selected_model_id="ltx-video",
            target_scene_duration_seconds=10.0,
        )
        self.assertGreaterEqual(len(scenes), 4)
        self.assertEqual([s.scene_number for s in scenes], list(range(1, len(scenes) + 1)))
        self.assertIn("ocean", scenes[0].environment_description.lower())
        self.assertTrue(len(scenes[0].image_prompt) > 30)
        self.assertTrue(len(scenes[0].video_prompt) > 30)
        self.assertEqual(scenes[0].aspect_ratio, "16:9")

        # Narration split validation + clean sentence splitting
        left, right = split_scene_narration(approved["introduction"])
        self.assertIn("abyssal", left)
        self.assertIn("laser", right)
        self.assertGreaterEqual(estimate_scene_duration_seconds(left), 4.0)

        with self.assertRaises(VisualValidationError):
            split_scene_narration("Too short")

        # Prompt capability awareness: negative prompt suppressed when unsupported
        elems = infer_visual_elements_from_narration(
            section_title="Test",
            narration_text="Engineers inspect optical cables in a research vessel.",
        )
        prompts = build_scene_prompts(elems, custom_guidance="subtle handheld parallax")
        self.assertIn("subtle handheld parallax", prompts["image_prompt"])
        self.assertIn("subtle handheld parallax", prompts["video_prompt"])

    def test_dual_t4_non_pooled_vram_enforcement(self) -> None:
        """2x Tesla T4 (15 GB each) must NOT be pooled as 30 GB for single-GPU models."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            # Register a custom heavy 22 GB I2V model without CPU offload or small quant
            heavy_model = ModelDefinition(
                model_id="heavy-22gb-i2v",
                display_name="Heavy 22GB I2V",
                category=ModelCategory.IMAGE_TO_VIDEO,
                huggingface_repo="example/heavy-22gb",
                description="Custom heavy 22GB I2V test model requiring > 15GB VRAM.",
                version="main",
                disk_size_gb=22.0,
                min_vram_gb=22.0,
                recommended_vram_gb=24.0,
                min_system_ram_gb=16.0,
                supported_precisions=[PrecisionMode.FP16],
                default_precision=PrecisionMode.FP16,
                optimized_vram_gb={"fp16": 22.0},
                compute_capability_min="7.5",
                supports_cpu_offload=False,
                supports_multi_gpu=False,
                requires_cuda=True,
                required_dependencies=["torch", "diffusers"],
            )
            registry.register_custom(heavy_model)

            dual_t4 = _fake_hardware(connected=True, gpu_count=2, vram_per_gpu_mb=15360, vram_free_mb=15100)
            analyzer = ModelCompatibilityAnalyzer()
            report = analyzer.analyze(
                heavy_model,
                dual_t4,
                require_disk_for_download=False,
                already_cached=True,
            )
            self.assertFalse(report.compatible)
            self.assertIn("14.75 GB free", " ".join(report.reasons))

            # Attempting to allocate > single T4 VRAM via GPUResourceManager fails cleanly
            gpu_mgr = GPUResourceManager()
            with self.assertRaises(RuntimeError):
                gpu_mgr.allocate(
                    model_id=heavy_model.model_id,
                    required_vram_mb=22000,
                    devices=dual_t4.gpus,
                    runtime_session_id="sess_t4",
                    precision=PrecisionMode.FP16,
                    supports_multi_gpu=False,
                )

            # While Wan 2.1 T2V 1.3B (11.5 GB FP16) fits comfortably on GPU 0 of dual T4
            wan = registry.get("wan2.1-t2v-1.3b")
            assert wan is not None
            wan_report = analyzer.analyze(wan, dual_t4, require_disk_for_download=False, already_cached=True)
            self.assertTrue(wan_report.compatible)
            cache = ModelCacheManager(cache_dir=str(root / "cache"))
            _mark_model_cached(cache, wan)
            resolver = VisualFallbackResolver(registry=registry, cache_manager=cache, compatibility=analyzer)
            usable, _ = resolver.resolve_candidates(
                generation_mode=VisualGenerationMode.TEXT_TO_VIDEO.value,
                hardware=dual_t4,
                primary_model_id="wan2.1-t2v-1.3b",
            )
            self.assertEqual([u.model.model_id for u in usable], ["wan2.1-t2v-1.3b"])

    def test_image_validator_real_png_and_corrupt_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            good_png = _write_png_file(root / "valid.png", width=640, height=360)
            report = validate_image_file(good_png)
            self.assertTrue(report.valid)
            self.assertEqual(report.image_format, "png")
            self.assertEqual(report.width, 640)
            self.assertEqual(report.height, 360)
            self.assertGreater(report.file_size_bytes, 100)
            self.assertTrue(len(report.checksum) == 64)

            corrupt = root / "corrupt.png"
            corrupt.write_bytes(b"corrupted-not-an-image-bytes-here")
            with self.assertRaises(VisualMediaValidationError):
                validate_image_file(corrupt)

            empty = root / "empty.png"
            empty.write_bytes(b"")
            with self.assertRaises(VisualMediaValidationError):
                validate_image_file(empty)

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for real MP4 validation tests")
    def test_video_validator_real_ffmpeg_mp4_and_corrupt_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            mp4 = _write_real_mp4_file(root / "clip.mp4", width=480, height=270, fps=24, duration_seconds=1.0)
            report = validate_video_file(mp4, decode_check=True)
            self.assertTrue(report.valid)
            self.assertEqual(report.video_codec, "h264")
            self.assertEqual(report.width, 480)
            self.assertEqual(report.height, 270)
            self.assertAlmostEqual(report.fps, 24.0, delta=0.5)
            self.assertGreaterEqual(report.frame_count, 20)
            self.assertGreater(report.duration_seconds, 0.8)

            corrupt_mp4 = root / "broken.mp4"
            corrupt_mp4.write_bytes(b"INVALID_VIDEO_BYTES_12345")
            with self.assertRaises(VisualMediaValidationError):
                validate_video_file(corrupt_mp4, decode_check=True)

            zero_mp4 = root / "zero.mp4"
            zero_mp4.write_bytes(b"")
            with self.assertRaises(VisualMediaValidationError):
                validate_video_file(zero_mp4, decode_check=True)

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for end-to-end clip generation validation")
    def test_strict_i2v_t2v_separation_fallback_cancellation_and_vram_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            cache = ModelCacheManager(cache_dir=str(root / "cache"))
            gpu_mgr = GPUResourceManager()
            lifecycle = ModelLifecycleManager(registry=registry, cache_manager=cache, resource_manager=gpu_mgr)
            hw = _fake_hardware(connected=True, gpu_count=1, vram_per_gpu_mb=15360, vram_free_mb=15100)

            sdxl = registry.get("sdxl-base-1.0")
            flux = registry.get("flux-1-schnell")
            ltx = registry.get("ltx-video")
            wan = registry.get("wan2.1-t2v-1.3b")
            svd = registry.get("svd-xt-img2vid")
            assert sdxl and flux and ltx and wan and svd
            for m in (sdxl, flux, ltx, wan, svd):
                _mark_model_cached(cache, m)

            # 1. Image fallback: primary flux fails -> falls back to sdxl-base-1.0
            img_backend = _StubImageBackend(fail_model_ids={"flux-1-schnell"})
            vid_backend = _StubVideoBackend(fail_model_ids={"ltx-video"})
            agent = VisualGenerationAgent(image_backend=img_backend, video_backend=vid_backend)

            img_outcome = agent.generate_reference_image(
                ImageGenerationRequest(
                    project_id="proj_1",
                    scene_id="scn_1",
                    prompt="Cinematic documentary establishing view of a deep ocean cable vessel at dawn.",
                    model_id="flux-1-schnell",
                    fallback_model_ids=["sdxl-base-1.0"],
                    aspect_ratio="16:9",
                    target_resolution="576p",
                    unload_after=True,
                ),
                output_dir=root / "img_out",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
            )
            self.assertTrue(img_outcome.success, img_outcome.error_message)
            self.assertEqual(img_outcome.actual_model_id, "sdxl-base-1.0")
            self.assertTrue(img_outcome.used_fallback)
            self.assertIsNotNone(img_outcome.image_validation)
            self.assertTrue(img_outcome.image_validation.valid)  # type: ignore[union-attr]
            self.assertEqual(gpu_mgr.list_reservations(), [])  # VRAM released on unload_after

            ref_path = img_outcome.output_file_path
            assert ref_path is not None

            # 2. Strict I2V vs T2V: requesting T2V-only wan2.1-t2v-1.3b for I2V without allow_mode_fallback must fail
            strict_fail = agent.generate_scene_video(
                VideoGenerationRequest(
                    project_id="proj_1",
                    scene_id="scn_1",
                    generation_mode=VisualGenerationMode.IMAGE_TO_VIDEO.value,
                    video_prompt="Slow aerial zoom over cable ship cutting through ocean swell.",
                    reference_image_path=ref_path,
                    model_id="wan2.1-t2v-1.3b",
                    allow_fallback=False,
                    allow_mode_fallback=False,
                ),
                output_dir=root / "vid_strict",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
            )
            self.assertFalse(strict_fail.success)
            self.assertEqual(strict_fail.error_code, "NO_COMPATIBLE_VIDEO_MODEL")

            # 3. Missing reference image on I2V fails cleanly unless allow_mode_fallback=True
            missing_ref_fail = agent.generate_scene_video(
                VideoGenerationRequest(
                    project_id="proj_1",
                    scene_id="scn_1",
                    generation_mode=VisualGenerationMode.IMAGE_TO_VIDEO.value,
                    video_prompt="Slow aerial zoom over cable ship.",
                    reference_image_path=None,
                    model_id="ltx-video",
                    allow_mode_fallback=False,
                ),
                output_dir=root / "vid_missing_ref",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
            )
            self.assertFalse(missing_ref_fail.success)
            self.assertEqual(missing_ref_fail.error_code, "MISSING_REFERENCE_IMAGE")

            # 4. I2V fallback within I2V mode: ltx-video fails -> falls back to svd-xt-img2vid
            i2v_outcome = agent.generate_scene_video(
                VideoGenerationRequest(
                    project_id="proj_1",
                    scene_id="scn_1",
                    generation_mode=VisualGenerationMode.IMAGE_TO_VIDEO.value,
                    video_prompt="Smooth tracking shot of armored cable descending from stern A-frame.",
                    reference_image_path=ref_path,
                    model_id="ltx-video",
                    fallback_model_ids=["svd-xt-img2vid"],
                    allow_fallback=True,
                    allow_mode_fallback=False,
                    aspect_ratio="16:9",
                    target_resolution="480p",
                    duration_seconds=2.5,
                    unload_after=True,
                ),
                output_dir=root / "vid_i2v",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
            )
            self.assertTrue(i2v_outcome.success, i2v_outcome.error_message)
            self.assertEqual(i2v_outcome.actual_model_id, "svd-xt-img2vid")
            self.assertEqual(i2v_outcome.generation_mode, VisualGenerationMode.IMAGE_TO_VIDEO.value)
            self.assertTrue(i2v_outcome.used_fallback)
            self.assertIsNotNone(i2v_outcome.video_validation)
            self.assertTrue(i2v_outcome.video_validation.valid)  # type: ignore[union-attr]
            self.assertEqual(gpu_mgr.list_reservations(), [])

            # 5. Pure T2V mode: no reference image required, executes wan2.1-t2v-1.3b
            t2v_outcome = agent.generate_scene_video(
                VideoGenerationRequest(
                    project_id="proj_1",
                    scene_id="scn_2",
                    generation_mode=VisualGenerationMode.TEXT_TO_VIDEO.value,
                    video_prompt="Optical fiber core glowing with blue laser pulses inside dark marine casing.",
                    reference_image_path=None,
                    model_id="wan2.1-t2v-1.3b",
                    duration_seconds=3.0,
                    unload_after=True,
                ),
                output_dir=root / "vid_t2v",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
            )
            self.assertTrue(t2v_outcome.success, t2v_outcome.error_message)
            self.assertEqual(t2v_outcome.actual_model_id, "wan2.1-t2v-1.3b")
            self.assertEqual(t2v_outcome.generation_mode, VisualGenerationMode.TEXT_TO_VIDEO.value)
            self.assertEqual(vid_backend.calls[-1]["reference_image_path"], None)

            # 6. Cooperative cancellation aborts immediately without invoking inference
            cancel_ev = threading.Event()
            cancel_ev.set()
            cancelled = agent.generate_scene_video(
                VideoGenerationRequest(
                    project_id="proj_1",
                    scene_id="scn_3",
                    generation_mode=VisualGenerationMode.TEXT_TO_VIDEO.value,
                    video_prompt="Ocean trenches illuminated by submersible lights.",
                    model_id="wan2.1-t2v-1.3b",
                ),
                output_dir=root / "vid_cancel",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
                cancel_event=cancel_ev,
            )
            self.assertFalse(cancelled.success)
            self.assertEqual(cancelled.error_code, "VISUAL_CANCELLED")

            # 7. Corrupt generated video triggers validation failure & exhaustion
            corrupt_agent = VisualGenerationAgent(
                image_backend=img_backend,
                video_backend=_StubVideoBackend(write_corrupt=True),
            )
            corrupt_out = corrupt_agent.generate_scene_video(
                VideoGenerationRequest(
                    project_id="proj_1",
                    scene_id="scn_4",
                    generation_mode=VisualGenerationMode.TEXT_TO_VIDEO.value,
                    video_prompt="Corrupt test output.",
                    model_id="wan2.1-t2v-1.3b",
                    allow_fallback=False,
                ),
                output_dir=root / "vid_corrupt",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
            )
            self.assertFalse(corrupt_out.success)
            self.assertEqual(corrupt_out.error_code, "VIDEO_GENERATION_FAILED")

    def test_fallback_resolver_deduplicates_failed_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            cache = ModelCacheManager(cache_dir=str(root / "cache"))
            hw = _fake_hardware(connected=True, gpu_count=1, vram_per_gpu_mb=15360, vram_free_mb=15100)
            ltx = registry.get("ltx-video")
            svd = registry.get("svd-xt-img2vid")
            assert ltx and svd
            _mark_model_cached(cache, ltx)
            _mark_model_cached(cache, svd)

            fb_mgr = ModelFallbackManager(registry=registry, cache_manager=cache)
            fb_mgr.set_config(
                FallbackConfigRecord(
                    task_key="image_to_video",
                    category=ModelCategory.IMAGE_TO_VIDEO,
                    primary_model_id="ltx-video",
                    fallback_model_ids=["svd-xt-img2vid"],
                    auto_fallback_enabled=True,
                )
            )
            resolver = VisualFallbackResolver(
                registry=registry,
                cache_manager=cache,
                fallback_manager=fb_mgr,
            )
            usable, decision = resolver.resolve_candidates(
                generation_mode=VisualGenerationMode.IMAGE_TO_VIDEO.value,
                hardware=hw,
                failed_model_reasons={"ltx-video": "Prior failure"},
            )
            self.assertEqual([u.model.model_id for u in usable], ["svd-xt-img2vid"])
            self.assertTrue(decision.used_fallback)
            self.assertEqual(decision.selected_model_id, "svd-xt-img2vid")


class Phase8WorkerAgentOpsTests(unittest.TestCase):
    """Tests WorkerAgentOperationsRunner Phase 8 allowlist and all 7 visual worker tasks."""

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required for worker visual video task tests")
    def test_worker_executes_all_phase8_tasks_and_uploads_assets(self) -> None:
        self.assertTrue(
            {
                "visual_scene_plan",
                "visual_prompt_generate",
                "image_generate",
                "video_generate_i2v",
                "video_generate_t2v",
                "video_validate",
                "visual_model_health",
            }.issubset(ALLOWED_AGENT_TASK_TYPES)
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            ref_png = _write_png_file(root / "source_ref.png", width=640, height=360)
            sample_mp4 = _write_real_mp4_file(root / "source_clip.mp4", width=480, height=270, fps=24)

            auth = SimpleNamespace(
                credentials=SimpleNamespace(
                    session_id="sess_p8_w",
                    session_token="tok_p8_w",
                    provider="colab",
                ),
                auth_headers=lambda: {"Authorization": "Bearer tok_p8_w"},
            )
            uploads: list[dict[str, Any]] = []
            reports: list[dict[str, Any]] = []

            class _FakeClient:
                def get_json(self, path: str, headers: dict[str, str] | None = None, retry: bool = True) -> dict[str, Any]:
                    return {"data": {"tasks": [], "cancel_task_ids": []}}

                def post_json(self, path: str, payload: dict[str, Any], headers: dict[str, str] | None = None, retry: bool = True) -> dict[str, Any]:
                    reports.append({"path": path, "payload": payload})
                    return {"success": True, "data": {}}

                def post_multipart_file(
                    self,
                    path: str,
                    *,
                    file_path: str,
                    field_name: str = "file",
                    form_fields: dict[str, str] | None = None,
                    headers: dict[str, str] | None = None,
                ) -> dict[str, Any]:
                    kind = "image" if "upload-image" in path else "video"
                    rec = {
                        "scene_asset_id": f"sas_{len(uploads) + 1}",
                        "asset_id": f"ast_{len(uploads) + 1}",
                        "project_id": "proj_w8",
                        "scene_id": (form_fields or {}).get("scene_id", "scn_1"),
                        "asset_kind": "reference_image" if kind == "image" else "video_clip",
                        "generation_mode": (form_fields or {}).get("generation_mode", "reference_image_only"),
                        "file_size_bytes": Path(file_path).stat().st_size,
                        "validated": True,
                    }
                    uploads.append(rec)
                    return {"success": True, "data": rec}

                def download_to_file(self, path: str, dest_path: str, headers: dict[str, str] | None = None) -> Path:
                    p = Path(dest_path)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    if "clip" in p.name or "validate" in path or p.suffix.lower() == ".mp4":
                        shutil.copy2(sample_mp4, p)
                    else:
                        shutil.copy2(ref_png, p)
                    return p

            hw_snap = HardwareSnapshot(
                gpus=[
                    GPUDeviceSnapshot(
                        index=0,
                        name="Tesla T4",
                        total_vram_mb=15360,
                        used_vram_mb=260,
                        available_vram_mb=15100,
                        uuid="GPU-PHASE8-T4-0",
                        utilization_percent=5.0,
                        compute_capability="7.5",
                    )
                ],
                cuda_available=True,
                gpu_count=1,
                cuda_version="12.1",
                pytorch_version="2.4.0",
                system_ram_total_mb=32768,
                system_ram_available_mb=24000,
                cpu_count=4,
                os="Linux",
                python_version="3.11.2",
                disk_total_mb=120000,
                disk_available_mb=80000,
            )

            model_ops = WorkerModelOperationsRunner(
                authenticator=auth,  # type: ignore[arg-type]
                client=_FakeClient(),  # type: ignore[arg-type]
                provider="colab",
                cache_dir=str(root / "cache"),
                persistence_type="persistent",
                hardware_inspector=lambda: hw_snap,
            )
            model_ops.registry = ModelRegistry()
            model_ops.lifecycle._registry = model_ops.registry  # type: ignore[attr-defined]
            for mid in ("sdxl-base-1.0", "ltx-video", "wan2.1-t2v-1.3b"):
                m = model_ops.registry.get(mid)
                assert m is not None
                _mark_model_cached(model_ops.cache, m)

            runner = WorkerAgentOperationsRunner(
                authenticator=auth,  # type: ignore[arg-type]
                client=_FakeClient(),  # type: ignore[arg-type]
                model_ops=model_ops,
                image_backend=_StubImageBackend(),
                video_backend=_StubVideoBackend(),
            )

            # 1. visual_scene_plan
            plan_rep = runner.execute_task(
                {
                    "task_id": "t_plan",
                    "project_id": "proj_w8",
                    "task_type": "visual_scene_plan",
                    "payload": {"script": _sample_script_payload(is_approved=True)},
                }
            )
            self.assertEqual(plan_rep["status"], "completed")
            self.assertGreaterEqual(len(plan_rep["result"]["scenes"]), 4)

            # 2. visual_prompt_generate
            prompt_rep = runner.execute_task(
                {
                    "task_id": "t_prompt",
                    "project_id": "proj_w8",
                    "task_type": "visual_prompt_generate",
                    "payload": {
                        "scene_id": "scn_1",
                        "scene_title": "Cable Ship",
                        "narration_text": "Engineers lower armored optical cable.",
                        "instructions": "dramatic overcast ocean swell",
                    },
                }
            )
            self.assertEqual(prompt_rep["status"], "completed")
            self.assertIn("dramatic overcast ocean swell", prompt_rep["result"]["prompts"]["video_prompt"])

            # 3. visual_model_health
            health_rep = runner.execute_task(
                {
                    "task_id": "t_health",
                    "project_id": "proj_w8",
                    "task_type": "visual_model_health",
                    "payload": {},
                }
            )
            self.assertEqual(health_rep["status"], "completed")
            self.assertGreaterEqual(len(health_rep["result"]["models"]), 5)

            # 4. image_generate
            img_rep = runner.execute_task(
                {
                    "task_id": "t_img",
                    "project_id": "proj_w8",
                    "task_type": "image_generate",
                    "payload": {
                        "scene_id": "scn_1",
                        "image_prompt": "Cinematic still of a research vessel laying deep sea optical fiber.",
                        "model_id": "sdxl-base-1.0",
                        "aspect_ratio": "16:9",
                        "target_resolution": "576p",
                        "unload_after": True,
                    },
                }
            )
            self.assertEqual(img_rep["status"], "completed", img_rep.get("error_message"))
            self.assertEqual(img_rep["result"]["uploaded_asset"]["asset_kind"], "reference_image")

            # 5. video_generate_i2v
            i2v_rep = runner.execute_task(
                {
                    "task_id": "t_i2v",
                    "project_id": "proj_w8",
                    "task_type": "video_generate_i2v",
                    "payload": {
                        "scene_id": "scn_1",
                        "video_prompt": "Slow drone push-in over stern cable drum.",
                        "reference_asset_id": "ast_1",
                        "reference_filename": "ref.png",
                        "model_id": "ltx-video",
                        "aspect_ratio": "16:9",
                        "target_resolution": "480p",
                        "duration_seconds": 3.0,
                        "unload_after": True,
                    },
                }
            )
            self.assertEqual(i2v_rep["status"], "completed", i2v_rep.get("error_message"))
            self.assertEqual(i2v_rep["result"]["uploaded_asset"]["asset_kind"], "video_clip")

            # 6. video_generate_t2v
            t2v_rep = runner.execute_task(
                {
                    "task_id": "t_t2v",
                    "project_id": "proj_w8",
                    "task_type": "video_generate_t2v",
                    "payload": {
                        "scene_id": "scn_2",
                        "video_prompt": "Glowing laser signals racing through glass core.",
                        "model_id": "wan2.1-t2v-1.3b",
                        "aspect_ratio": "16:9",
                        "target_resolution": "480p",
                        "duration_seconds": 3.0,
                        "unload_after": True,
                    },
                }
            )
            self.assertEqual(t2v_rep["status"], "completed", t2v_rep.get("error_message"))

            # 7. video_validate
            val_rep = runner.execute_task(
                {
                    "task_id": "t_val",
                    "project_id": "proj_w8",
                    "task_type": "video_validate",
                    "payload": {
                        "asset_id": "ast_2",
                        "scene_asset_id": "sas_2",
                        "filename": "clip.mp4",
                    },
                }
            )
            self.assertEqual(val_rep["status"], "completed", val_rep.get("error_message"))
            self.assertTrue(val_rep["result"]["validation"]["valid"])


@unittest.skipUnless(
    HAS_FULL_BACKEND and HAS_FFMPEG,
    "FastAPI/SQLAlchemy/httpx and ffmpeg/ffprobe required for Phase 8 backend integration tests",
)
class Phase8BackendApiTests(unittest.TestCase):
    """End-to-end SQLite + FastAPI REST integration tests for Phase 8 Visual Studio."""

    def test_visual_pipeline_endpoints_upload_retry_manifest_and_recovery(self) -> None:
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            os.environ["DATABASE_URL"] = f"sqlite:///{(root / 'test_p8.db').as_posix()}"
            os.environ["STORAGE_LOCAL_PATH"] = str(root / "projects")
            os.environ["RUNTIME_STATE_DIR"] = str(root / "runtime")
            os.environ["MODEL_CACHE_DIR"] = str(root / "model_cache")
            os.environ["RUNTIME_PROVIDER"] = "colab"

            from app.core.config import get_settings
            from app.db.base import dispose_database_engines, init_database
            from app.services.runtime_service import reset_runtime_rate_limiters
            from main import create_app

            get_settings.cache_clear()
            dispose_database_engines()
            reset_runtime_rate_limiters()
            init_database(get_settings().database_url)

            app = create_app()
            client = TestClient(app)
            client.__enter__()

            # 1. Create project & verify /agents marks visual_generation_agent implemented
            proj_resp = client.post(
                "/api/v1/projects",
                json={
                    "project_name": "Subsea Fiber Odyssey",
                    "description": "Deep ocean cable documentary",
                    "youtube_channel": "Deep Engineering",
                    "production_mode": "ai_video",
                    "mode_locked": True,
                    "video_type": "Documentary",
                    "video_style": "Cinematic",
                    "resolution": "1080p",
                    "duration": 8,
                    "aspect_ratio": "16:9",
                    "motion_style": "smooth",
                    "voice_settings": {},
                    "subtitle_settings": {},
                    "music_settings": {},
                    "auto_checkpoint_recovery": True,
                },
            )
            self.assertEqual(proj_resp.status_code, 201, proj_resp.text)
            project_id = proj_resp.json()["data"]["project_id"]

            agents_resp = client.get("/api/v1/agents")
            agent_map = {a["agent_id"]: a for a in agents_resp.json()["data"]["agents"]}
            self.assertTrue(agent_map["visual_generation_agent"]["implemented"])
            self.assertEqual(agent_map["visual_generation_agent"]["planned_phase"], "Phase 8")

            # 2. Visual model discovery returns honest capability descriptors
            vm_resp = client.get("/api/v1/visual/models")
            self.assertEqual(vm_resp.status_code, 200)
            vm_map = {m["model_id"]: m for m in vm_resp.json()["data"]["models"]}
            self.assertIn("ltx-video", vm_map)
            self.assertIn("wan2.1-t2v-1.3b", vm_map)
            self.assertEqual(vm_map["wan2.1-t2v-1.3b"]["supported_modes"], ["text_to_video"])

            # 3. Pair worker runtime & sync cached image/video models
            pair_resp = client.post(
                "/api/v1/runtime/pair",
                json={"provider": "colab", "worker_label": "phase8-gpu"},
            )
            pairing_token = pair_resp.json()["data"]["pairing_token"]
            conn_resp = client.post(
                "/api/v1/runtime/connect",
                json={
                    "pairing_token": pairing_token,
                    "provider": "colab",
                    "worker_label": "phase8-gpu",
                    "hardware": {
                        "gpus": [
                            {
                                "index": 0,
                                "name": "Tesla T4",
                                "total_vram_mb": 15360,
                                "used_vram_mb": 260,
                                "available_vram_mb": 15100,
                                "uuid": "GPU-P8-0",
                                "compute_capability": "7.5",
                                "utilization_percent": 4.0,
                            }
                        ],
                        "gpu_count": 1,
                        "cuda_available": True,
                        "cuda_version": "12.1",
                        "pytorch_version": "2.4.0",
                        "system_ram_total_mb": 32768,
                        "system_ram_available_mb": 24000,
                        "cpu_count": 4,
                        "os": "Linux",
                        "python_version": "3.11.2",
                        "disk_total_mb": 120000,
                        "disk_available_mb": 90000,
                    },
                },
            )
            self.assertEqual(conn_resp.status_code, 200, conn_resp.text)
            session_id = conn_resp.json()["data"]["session_id"]
            session_token = conn_resp.json()["data"]["session_token"]
            worker_headers = {"Authorization": f"Bearer {session_token}"}

            client.post(
                "/api/v1/models/worker/state",
                headers=worker_headers,
                json={
                    "session_id": session_id,
                    "cache_entries": [
                        {
                            "model_id": "sdxl-base-1.0",
                            "runtime_session_id": session_id,
                            "category": "image_generation",
                            "huggingface_repo": "stabilityai/stable-diffusion-xl-base-1.0",
                            "version": "main",
                            "local_path": "/tmp/sdxl",
                            "size_bytes": 1000,
                            "file_count": 2,
                            "checksum_sha256": "abc",
                            "checksum_verified": True,
                            "is_complete": True,
                            "storage_persistence_type": "temporary_session",
                            "partial_files": [],
                            "downloaded_at": "2026-11-26T00:00:00Z",
                            "last_used_at": "2026-11-26T00:00:00Z",
                        },
                        {
                            "model_id": "ltx-video",
                            "runtime_session_id": session_id,
                            "category": "image_to_video",
                            "huggingface_repo": "Lightricks/LTX-Video",
                            "version": "main",
                            "local_path": "/tmp/ltx",
                            "size_bytes": 1000,
                            "file_count": 2,
                            "checksum_sha256": "def",
                            "checksum_verified": True,
                            "is_complete": True,
                            "storage_persistence_type": "temporary_session",
                            "partial_files": [],
                            "downloaded_at": "2026-11-26T00:00:00Z",
                            "last_used_at": "2026-11-26T00:00:00Z",
                        },
                        {
                            "model_id": "wan2.1-t2v-1.3b",
                            "runtime_session_id": session_id,
                            "category": "text_to_video",
                            "huggingface_repo": "Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
                            "version": "main",
                            "local_path": "/tmp/wan",
                            "size_bytes": 1000,
                            "file_count": 2,
                            "checksum_sha256": "ghi",
                            "checksum_verified": True,
                            "is_complete": True,
                            "storage_persistence_type": "temporary_session",
                            "partial_files": [],
                            "downloaded_at": "2026-11-26T00:00:00Z",
                            "last_used_at": "2026-11-26T00:00:00Z",
                        },
                    ],
                    "loaded_instances": [],
                },
            )

            # 4. Create & approve a Phase 7 script via worker task
            scr_dispatch = client.post(
                f"/api/v1/projects/{project_id}/scripts/generate",
                json={"topic": "Subsea optical cables", "target_duration_minutes": 4},
            )
            scr_task_id = scr_dispatch.json()["data"]["task_id"]
            client.post(
                f"/api/v1/agents/worker/tasks/{scr_task_id}/report",
                headers=worker_headers,
                json={
                    "session_id": session_id,
                    "status": "completed",
                    "progress_percent": 100.0,
                    "message": "ok",
                    "result": {"script": _sample_script_payload(is_approved=True)},
                },
            )
            script_id = client.get(f"/api/v1/projects/{project_id}/scripts").json()["data"]["scripts"][0]["script_id"]
            # Planning before approval fails
            unapproved_plan = client.post(
                f"/api/v1/projects/{project_id}/visual/scenes/plan",
                json={"script_id": script_id},
            )
            self.assertEqual(unapproved_plan.status_code, 409)

            client.post(
                f"/api/v1/projects/{project_id}/scripts/{script_id}/approve",
                json={"change_note": "Ready for visuals"},
            )

            # 5. Plan scenes from approved script, split, update, and approve plan
            plan_resp = client.post(
                f"/api/v1/projects/{project_id}/visual/scenes/plan",
                json={
                    "script_id": script_id,
                    "visual_style": "Cinematic",
                    "aspect_ratio": "16:9",
                    "target_resolution": "480p",
                    "generation_mode": "image_to_video",
                },
            )
            self.assertEqual(plan_resp.status_code, 200, plan_resp.text)
            scenes = plan_resp.json()["data"]["scenes"]
            self.assertGreaterEqual(len(scenes), 4)
            scene0 = scenes[0]
            scene1 = scenes[1]

            # Edit scene prompts creates prompt version v2
            patch_resp = client.put(
                f"/api/v1/projects/{project_id}/visual/scenes/{scene0['scene_id']}",
                json={
                    "video_prompt": "Slow cinematic aerial dolly over deep sea cable ship at sunrise.",
                    "camera_movement": "dolly",
                    "change_note": "Refined dawn shot",
                },
            )
            self.assertEqual(patch_resp.status_code, 200, patch_resp.text)
            self.assertEqual(patch_resp.json()["data"]["current_prompt_version"], 2)

            approve_plan = client.post(
                f"/api/v1/projects/{project_id}/visual/scenes/approve",
                json={"change_note": "Approved"},
            )
            self.assertEqual(approve_plan.status_code, 200, approve_plan.text)

            # 6. Upload user reference image without overwriting AI image history
            png_path = _write_png_file(root / "user_ref.png", width=640, height=360)
            with png_path.open("rb") as fh:
                up_ref = client.post(
                    f"/api/v1/projects/{project_id}/visual/scenes/{scene0['scene_id']}/image/upload",
                    files={"file": ("user_ref.png", fh, "image/png")},
                )
            self.assertEqual(up_ref.status_code, 200, up_ref.text)
            ref_asset = up_ref.json()["data"]
            self.assertTrue(ref_asset["is_user_upload"])
            self.assertTrue(ref_asset["is_preferred"])

            # 7. Dispatch I2V video generation for scene 0, simulate worker upload & completion
            i2v_disp = client.post(
                f"/api/v1/projects/{project_id}/visual/scenes/{scene0['scene_id']}/video/image-to-video",
                json={
                    "model_id": "ltx-video",
                    "aspect_ratio": "16:9",
                    "target_resolution": "480p",
                    "duration_seconds": 3.0,
                },
            )
            self.assertEqual(i2v_disp.status_code, 200, i2v_disp.text)
            i2v_job = i2v_disp.json()["data"]
            i2v_task_id = i2v_job["attempts"][0]["worker_task_id"]

            mp4_path = _write_real_mp4_file(root / "scene0.mp4", width=832, height=480, fps=24, duration_seconds=1.2)
            with mp4_path.open("rb") as fh:
                up_vid = client.post(
                    f"/api/v1/agents/worker/tasks/{i2v_task_id}/upload-video",
                    headers=worker_headers,
                    files={"file": ("scene0.mp4", fh, "video/mp4")},
                    data={
                        "session_id": session_id,
                        "scene_id": scene0["scene_id"],
                        "generation_mode": "image_to_video",
                        "container_format": "mp4",
                        "video_codec": "h264",
                        "width": "832",
                        "height": "480",
                        "fps": "24.0",
                        "frame_count": "29",
                        "duration_seconds": "1.2",
                        "has_audio": "false",
                        "model_id": "ltx-video",
                        "prompt_used": "Slow aerial dolly",
                    },
                )
            self.assertEqual(up_vid.status_code, 200, up_vid.text)
            vid_asset = up_vid.json()["data"]

            rep_vid = client.post(
                f"/api/v1/agents/worker/tasks/{i2v_task_id}/report",
                headers=worker_headers,
                json={
                    "session_id": session_id,
                    "status": "completed",
                    "progress_percent": 100.0,
                    "message": "Scene 0 completed",
                    "result": {
                        "scene_id": scene0["scene_id"],
                        "visual_job_id": i2v_job["visual_job_id"],
                        "outcome": {
                            "scene_id": scene0["scene_id"],
                            "stage": "video",
                            "success": True,
                            "generation_mode": "image_to_video",
                            "requested_model_id": "ltx-video",
                            "actual_model_id": "ltx-video",
                            "used_fallback": False,
                            "execution_telemetry": {"vram_reserved_mb": 13500},
                        },
                        "uploaded_asset": vid_asset,
                    },
                },
            )
            self.assertEqual(rep_vid.status_code, 200, rep_vid.text)

            # 8. Dispatch T2V for scene 1 & simulate failure -> retry ONLY scene 1 while scene 0 stays completed
            t2v_disp = client.post(
                f"/api/v1/projects/{project_id}/visual/scenes/{scene1['scene_id']}/video/text-to-video",
                json={"model_id": "wan2.1-t2v-1.3b", "duration_seconds": 3.0},
            )
            self.assertEqual(t2v_disp.status_code, 200, t2v_disp.text)
            t2v_task_id = t2v_disp.json()["data"]["attempts"][0]["worker_task_id"]
            client.post(
                f"/api/v1/agents/worker/tasks/{t2v_task_id}/report",
                headers=worker_headers,
                json={
                    "session_id": session_id,
                    "status": "failed",
                    "progress_percent": 0.0,
                    "message": "Simulated CUDA failure",
                    "error_message": "Simulated CUDA failure",
                    "result": {"scene_id": scene1["scene_id"]},
                },
            )
            scenes_after_fail = {
                s["scene_id"]: s
                for s in client.get(f"/api/v1/projects/{project_id}/visual/scenes").json()["data"]["scenes"]
            }
            self.assertEqual(scenes_after_fail[scene0["scene_id"]]["generation_status"], "completed")
            self.assertEqual(scenes_after_fail[scene1["scene_id"]]["generation_status"], "failed")

            # Dispatch another T2V job on scene 1, then disconnect runtime -> interrupted status while scene 0 stays completed
            retry1 = client.post(
                f"/api/v1/projects/{project_id}/visual/scenes/{scene1['scene_id']}/retry",
                json={"generation_mode": "text_to_video", "model_id": "wan2.1-t2v-1.3b"},
            )
            self.assertEqual(retry1.status_code, 200, retry1.text)
            pending_job_id = retry1.json()["data"]["visual_job_id"]

            disc = client.post(
                "/api/v1/runtime/disconnect",
                headers=worker_headers,
                json={"session_id": session_id},
            )
            self.assertEqual(disc.status_code, 200)

            job_after_disc = client.get(f"/api/v1/projects/{project_id}/visual/jobs/{pending_job_id}").json()["data"]
            self.assertEqual(job_after_disc["status"], "interrupted")

            manifest = client.get(f"/api/v1/projects/{project_id}/visual/manifest").json()["data"]
            self.assertGreaterEqual(manifest["completed_video_scenes"], 1)
            self.assertEqual(manifest["scenes"][0]["video_clip"]["asset_id"], vid_asset["asset_id"])

            client.__exit__(None, None, None)
            for key in (
                "DATABASE_URL",
                "STORAGE_LOCAL_PATH",
                "RUNTIME_STATE_DIR",
                "MODEL_CACHE_DIR",
                "RUNTIME_PROVIDER",
            ):
                os.environ.pop(key, None)
            dispose_database_engines()


if __name__ == "__main__":
    unittest.main()
