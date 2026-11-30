"""Phase 7 unit and integration tests for Script & Voice Generation Agents."""

from __future__ import annotations

import importlib.util
import json
import math
import os
import struct
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from agents import get_agent_registry  # noqa: E402
from agents.script_agent import (  # noqa: E402
    NoCompatibleScriptModelError,
    ScriptAgent,
    ScriptCancelledError,
    ScriptGenerationInput,
    ScriptSectionData,
    ScriptValidationError,
    build_script_prompts,
)
from agents.voice_agent import (  # noqa: E402
    AudioGenerationMode,
    AudioOutputFormat,
    VoiceAgent,
    VoiceGenerationInput,
    VoicePreviewInput,
    concatenate_audio_files,
    export_audio,
    inspect_and_validate_audio,
    is_mp3_encoder_available,
    normalize_volume_audio,
    trim_silence_audio,
)
from model_manager import (  # noqa: E402
    FallbackConfigRecord,
    GPUDeviceSnapshotInfo,
    GPUResourceManager,
    HardwareProfile,
    ModelCacheManager,
    ModelCategory,
    ModelDefinition,
    ModelFallbackManager,
    ModelLifecycleManager,
    ModelRegistry,
    PrecisionMode,
    StoragePersistenceType,
)
from types import SimpleNamespace  # noqa: E402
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


def _fake_hardware(*, connected: bool = True, vram_free_mb: int = 15100) -> HardwareProfile:
    gpus = (
        [
            GPUDeviceSnapshotInfo(
                index=0,
                name="Tesla T4",
                total_vram_mb=15360,
                used_vram_mb=15360 - vram_free_mb,
                available_vram_mb=vram_free_mb,
                uuid="GPU-PHASE7-T4-0",
                compute_capability="7.5",
                utilization_percent=5.0,
            )
        ]
        if connected
        else []
    )
    return HardwareProfile(
        gpus=gpus,
        cuda_available=connected,
        cuda_version="12.1" if connected else None,
        pytorch_version="2.4.0",
        system_ram_total_mb=32768,
        system_ram_available_mb=24000,
        disk_total_mb=120000,
        disk_available_mb=80000,
        installed_packages={
            "torch",
            "transformers",
            "accelerate",
            "safetensors",
            "huggingface_hub",
            "TTS",
            "bark",
            "scipy",
        },
        runtime_connected=connected,
        provider="colab" if connected else "none",
    )


def _write_test_wav(
    path: Path,
    *,
    duration_seconds: float = 0.6,
    sample_rate: int = 24000,
    amplitude: int = 10000,
    leading_silence_ms: int = 0,
    trailing_silence_ms: int = 0,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lead_n = int((leading_silence_ms / 1000.0) * sample_rate)
    trail_n = int((trailing_silence_ms / 1000.0) * sample_rate)
    tone_n = max(100, int(duration_seconds * sample_rate))
    samples: list[int] = [0] * lead_n
    for i in range(tone_n):
        samples.append(int(amplitude * math.sin(2.0 * math.pi * 440.0 * (i / sample_rate))))
    samples.extend([0] * trail_n)
    raw = struct.pack(f"<{len(samples)}h", *samples)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(raw)


def _mark_model_cached(cache: ModelCacheManager, model: ModelDefinition) -> Path:
    model_dir = cache.model_directory(model.model_id, model.category)
    model_dir.mkdir(parents=True, exist_ok=True)
    weights = model_dir / "config.json"
    weights.write_text('{"architectures": ["TestModel"]}', encoding="utf-8")
    bin_file = model_dir / "model.safetensors"
    bin_file.write_bytes(b"TESTWEIGHTS" * 64)
    cache.register_cached_model(model)
    return model_dir


class _StubTextBackend:
    """Deterministic text backend for unit testing ScriptAgent structure, fallback, and cancel."""

    def __init__(self, *, fail_model_id: str | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_model_id = fail_model_id

    def generate_text(
        self,
        *,
        model: ModelDefinition,
        cache_path: str,
        precision: PrecisionMode,
        gpu_indices: list[int],
        system_prompt: str,
        user_prompt: str,
        max_new_tokens: int,
        cancel_event: threading.Event | None = None,
    ) -> str:
        self.calls.append(
            {
                "model_id": model.model_id,
                "cache_path": cache_path,
                "precision": precision.value,
                "gpu_indices": gpu_indices,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
            }
        )
        if cancel_event is not None and cancel_event.is_set():
            raise ScriptCancelledError()
        if self.fail_model_id and model.model_id == self.fail_model_id:
            raise RuntimeError("Simulated LLM inference error")
        if "Rewrite ONLY the requested section" in system_prompt:
            return json.dumps(
                {
                    "section_title": "Refined Deep-Sea Engineering",
                    "narration_text": (
                        "Submersible hulls endure crushing hydrostatic forces more than four hundred "
                        "times atmospheric pressure. Every weld and titanium hemisphere must hold without fatigue."
                    ),
                }
            )
        return json.dumps(
            {
                "title": "How Deep-Sea Cables Power the Modern Internet",
                "introduction": (
                    "Nearly ninety-nine percent of intercontinental internet traffic travels across the "
                    "ocean floor rather than through satellites."
                ),
                "sections": [
                    {
                        "section_title": "Glass Fibers Beneath the Abyss",
                        "section_type": "body",
                        "narration_text": (
                            "Inside each armored subsea cable sit hair-thin strands of ultra-pure silica glass "
                            "carrying laser pulses across entire ocean basins in milliseconds."
                        ),
                    },
                    {
                        "section_title": "Repeaters and Cable Ships",
                        "section_type": "body",
                        "narration_text": (
                            "Every eighty kilometers, optical repeaters amplify fading signals using erbium-doped "
                            "fiber powered by thousands of volts fed from coastal landing stations."
                        ),
                    },
                ],
                "conclusion": (
                    "Without these hidden corridors beneath the waves, global cloud infrastructure would "
                    "stall overnight. Subscribe for more deep engineering documentaries."
                ),
            }
        )


class _StubTTSSynthesizer:
    """Deterministic WAV synthesizer supporting isolated section failure injection."""

    def __init__(self, *, fail_contains: str | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_contains = fail_contains

    def synthesize_to_wav(
        self,
        *,
        model: ModelDefinition,
        cache_path: str,
        text: str,
        language: str,
        voice_id: str,
        speed: float,
        sample_rate: int,
        gpu_indices: list[int],
        output_wav_path: Path,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.calls.append(
            {
                "model_id": model.model_id,
                "text": text,
                "language": language,
                "voice_id": voice_id,
                "speed": speed,
                "sample_rate": sample_rate,
            }
        )
        if cancel_event is not None and cancel_event.is_set():
            raise Exception("Voice generation cancelled")
        if self.fail_contains and self.fail_contains in text:
            raise RuntimeError(f"Simulated TTS failure on snippet containing '{self.fail_contains}'")
        _write_test_wav(output_wav_path, duration_seconds=0.5, sample_rate=sample_rate)


class Phase7ScriptAgentTests(unittest.TestCase):
    """Tests ScriptAgent validation, generation, fallback provenance, section regen, and registry."""

    def test_registry_has_six_agents_and_phase7_implemented(self) -> None:
        registry = get_agent_registry()
        agents = registry.list_metadata()
        self.assertEqual(len(agents), 6)
        self.assertTrue(registry.get("script_agent").implemented)  # type: ignore[union-attr]
        self.assertTrue(registry.get("voice_agent").implemented)  # type: ignore[union-attr]
        self.assertTrue(registry.get("visual_generation_agent").implemented)  # type: ignore[union-attr]
        self.assertTrue(registry.get("youtube_uploader_agent").implemented)  # type: ignore[union-attr]

    def test_input_validation_and_prompt_builder(self) -> None:
        bad = ScriptGenerationInput(project_id="proj_1", topic="hi")
        with self.assertRaises(ScriptValidationError):
            bad.validate()

        good = ScriptGenerationInput(
            project_id="proj_1",
            topic="How submarine fiber-optic cables connect continents",
            language="es",
            target_audience="Engineering enthusiasts",
            category="Science & Tech",
            target_duration_minutes=10,
            writing_style="Investigative Journalism",
            tone="Dramatic",
            script_format="Historical",
            additional_instructions="Highlight 1858 transatlantic telegraph failures.",
            include_cta=True,
        )
        good.validate()
        sys_p, usr_p = build_script_prompts(good)
        self.assertIn("es", usr_p)
        self.assertIn("Historical", usr_p)
        self.assertIn("Dramatic", usr_p)
        self.assertIn("1858 transatlantic telegraph", usr_p)
        self.assertIn("JSON", sys_p)

    def test_generate_script_with_fallback_and_section_regeneration(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            cache = ModelCacheManager(root / "cache", persistence_type=StoragePersistenceType.PERSISTENT)
            lifecycle = ModelLifecycleManager(registry=registry, cache_manager=cache, resource_manager=GPUResourceManager())
            fallback_mgr = ModelFallbackManager(registry, cache)

            fallback_model = registry.get("qwen2.5-3b-instruct")
            self.assertIsNotNone(fallback_model)
            assert fallback_model is not None
            _mark_model_cached(cache, fallback_model)

            # Configure primary as an uncached larger model so fallback resolution activates
            fallback_mgr.set_config(
                FallbackConfigRecord(
                    task_key="script_llm",
                    category=ModelCategory.TEXT_LLM,
                    primary_model_id="qwen2.5-7b-instruct",
                    fallback_model_ids=["qwen2.5-3b-instruct"],
                    auto_fallback_enabled=True,
                )
            )

            stub = _StubTextBackend()
            agent = ScriptAgent(text_backend=stub)
            hw = _fake_hardware(connected=True)

            output = agent.generate_script(
                ScriptGenerationInput(
                    project_id="proj_test",
                    topic="How submarine cables carry global internet traffic",
                    target_duration_minutes=6,
                    tone="Professional",
                ),
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
                fallback_manager=fallback_mgr,
                runtime_session_id="sess_test",
            )

            self.assertEqual(output.title, "How Deep-Sea Cables Power the Modern Internet")
            self.assertEqual(len(output.sections), 2)
            self.assertGreater(output.total_word_count, 40)
            self.assertGreater(output.estimated_duration_seconds, 10.0)
            self.assertTrue(output.model_info["fallback_used"])
            self.assertEqual(output.model_info["model_id"], "qwen2.5-3b-instruct")
            self.assertIn(output.sections[0].narration_text, output.full_narration_text)
            self.assertIn(output.sections[0].section_title, ScriptAgent.render_markdown(output))

            # Regenerate section 1 cleanly without losing section order
            updated_sec, sec_info = agent.regenerate_section(
                script_title=output.title,
                topic=output.topic,
                language="en",
                writing_style=output.writing_style,
                tone=output.tone,
                section=output.sections[0],
                instructions="Focus on hydrostatic pressure",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
                fallback_manager=fallback_mgr,
                runtime_session_id="sess_test",
            )
            self.assertEqual(updated_sec.section_id, output.sections[0].section_id)
            self.assertEqual(updated_sec.section_order, 1)
            self.assertEqual(updated_sec.section_title, "Refined Deep-Sea Engineering")
            self.assertEqual(sec_info.model_id, "qwen2.5-3b-instruct")

    def test_script_fails_honestly_when_no_model_or_runtime_disconnected(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            cache = ModelCacheManager(root / "cache")
            lifecycle = ModelLifecycleManager(registry=registry, cache_manager=cache, resource_manager=GPUResourceManager())
            agent = ScriptAgent(text_backend=_StubTextBackend())

            with self.assertRaises(NoCompatibleScriptModelError):
                agent.generate_script(
                    ScriptGenerationInput(
                        project_id="proj_fail",
                        topic="Deep ocean engineering breakthroughs",
                    ),
                    registry=registry,
                    cache_manager=cache,
                    lifecycle_manager=lifecycle,
                    hardware=_fake_hardware(connected=False),
                )

            with self.assertRaises(NoCompatibleScriptModelError):
                agent.generate_script(
                    ScriptGenerationInput(
                        project_id="proj_fail",
                        topic="Deep ocean engineering breakthroughs",
                    ),
                    registry=registry,
                    cache_manager=cache,
                    lifecycle_manager=lifecycle,
                    hardware=_fake_hardware(connected=True),
                )

    def test_script_generation_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            cache = ModelCacheManager(root / "cache")
            lifecycle = ModelLifecycleManager(registry=registry, cache_manager=cache, resource_manager=GPUResourceManager())
            _mark_model_cached(cache, registry.get("qwen2.5-3b-instruct"))  # type: ignore[arg-type]

            agent = ScriptAgent(text_backend=_StubTextBackend())
            cancel_ev = threading.Event()
            cancel_ev.set()
            with self.assertRaises(ScriptCancelledError):
                agent.generate_script(
                    ScriptGenerationInput(
                        project_id="proj_cancel",
                        topic="Submarine communications cables",
                    ),
                    registry=registry,
                    cache_manager=cache,
                    lifecycle_manager=lifecycle,
                    hardware=_fake_hardware(connected=True),
                    cancel_event=cancel_ev,
                )


class Phase7VoiceAndAudioTests(unittest.TestCase):
    """Tests TTS capability discovery, audio validation, processing, section isolation, and cancel."""

    def test_tts_capability_matrix_and_custom_model_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            cache = ModelCacheManager(root / "cache")
            lifecycle = ModelLifecycleManager(registry=registry, cache_manager=cache, resource_manager=GPUResourceManager())

            custom_tts = ModelDefinition(
                model_id="custom-piper-tts",
                display_name="Custom Piper Voice",
                category=ModelCategory.TEXT_TO_SPEECH,
                huggingface_repo="rhasspy/piper-voices",
                description="Lightweight custom TTS",
                version="1.0",
                disk_size_gb=0.4,
                min_vram_gb=1.0,
                recommended_vram_gb=2.0,
                min_system_ram_gb=2.0,
                supported_precisions=[PrecisionMode.FP32],
                default_precision=PrecisionMode.FP32,
                requires_cuda=False,
                is_builtin=False,
            )
            registry.register_custom(custom_tts)

            agent = VoiceAgent(synthesizer=_StubTTSSynthesizer())
            caps = agent.discover_tts_models(
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=_fake_hardware(connected=True),
            )
            by_id = {c.model_id: c for c in caps}
            self.assertIn("coqui-xtts-v2", by_id)
            self.assertIn("suno-bark-small", by_id)
            self.assertIn("custom-piper-tts", by_id)

            # Verify accurate per-model capability hiding flags
            self.assertFalse(by_id["coqui-xtts-v2"].supports_pitch)
            self.assertTrue(by_id["coqui-xtts-v2"].supports_speed)
            self.assertTrue(by_id["coqui-xtts-v2"].supports_gender_selection)
            self.assertFalse(by_id["suno-bark-small"].supports_speed)
            self.assertFalse(by_id["suno-bark-small"].supports_pitch)

            female_voices = agent.get_voices_for_model(
                "coqui-xtts-v2",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=_fake_hardware(connected=True),
                gender="female",
            )
            self.assertTrue(len(female_voices) >= 1)
            self.assertTrue(all(v.gender == "female" for v in female_voices))

    def test_audio_validation_and_non_destructive_processing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            work = Path(tmpdir)
            # 1. Missing and zero-byte rejection
            missing_rep = inspect_and_validate_audio(work / "missing.wav")
            self.assertFalse(missing_rep.valid)

            empty_wav = work / "empty.wav"
            empty_wav.write_bytes(b"")
            empty_rep = inspect_and_validate_audio(empty_wav)
            self.assertFalse(empty_rep.valid)

            corrupt_wav = work / "corrupt.wav"
            corrupt_wav.write_bytes(b"NOT_A_VALID_WAV_HEADER")
            corrupt_rep = inspect_and_validate_audio(corrupt_wav)
            self.assertFalse(corrupt_rep.valid)

            # 2. Trim silence
            padded = work / "padded.wav"
            _write_test_wav(
                padded,
                duration_seconds=0.5,
                sample_rate=24000,
                leading_silence_ms=300,
                trailing_silence_ms=300,
            )
            trimmed = work / "trimmed.wav"
            trim_rep = trim_silence_audio(padded, trimmed)
            self.assertTrue(trim_rep.valid)
            self.assertLess(trim_rep.duration_seconds, 0.75)

            # 3. Normalize volume non-destructively
            norm = work / "norm.wav"
            norm_rep = normalize_volume_audio(trimmed, norm, volume_multiplier=1.2)
            self.assertTrue(norm_rep.valid)
            self.assertEqual(norm_rep.sample_rate, 24000)

            # 4. Concatenate with configurable pause
            part2 = work / "part2.wav"
            _write_test_wav(part2, duration_seconds=0.4, sample_rate=24000)
            combined = work / "combined.wav"
            comb_rep = concatenate_audio_files(
                [norm, part2],
                combined,
                pause_ms=400,
                target_sample_rate=24000,
                output_format="wav",
            )
            self.assertTrue(comb_rep.valid)
            self.assertGreater(comb_rep.duration_seconds, 1.1)

            # 5. Export WAV (and MP3 if encoder is present)
            exported_wav = work / "exported.wav"
            exp_rep = export_audio(combined, exported_wav, output_format="wav", sample_rate=22050)
            self.assertTrue(exp_rep.valid)
            self.assertEqual(exp_rep.sample_rate, 22050)

            if is_mp3_encoder_available():
                exported_mp3 = work / "exported.mp3"
                mp3_rep = export_audio(combined, exported_mp3, output_format="mp3", sample_rate=24000)
                self.assertTrue(mp3_rep.valid)
                self.assertEqual(mp3_rep.audio_format, "mp3")

    def test_preview_and_section_isolation_with_partial_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            registry = ModelRegistry()
            cache = ModelCacheManager(root / "cache")
            lifecycle = ModelLifecycleManager(registry=registry, cache_manager=cache, resource_manager=GPUResourceManager())
            xtts = registry.get("coqui-xtts-v2")
            self.assertIsNotNone(xtts)
            assert xtts is not None
            _mark_model_cached(cache, xtts)

            stub = _StubTTSSynthesizer(fail_contains="TRIGGER_FAIL")
            agent = VoiceAgent(synthesizer=stub)
            hw = _fake_hardware(connected=True)

            # Preview works independently of any script
            preview_path, prev_val, caps = agent.generate_preview(
                VoicePreviewInput(
                    project_id="proj_v1",
                    model_id="coqui-xtts-v2",
                    voice_id="xtts_doc_male_en",
                    sample_text="Testing voice preview clarity.",
                ),
                output_dir=root / "prev_out",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
                runtime_session_id="sess_test",
            )
            self.assertTrue(preview_path.exists())
            self.assertTrue(prev_val.valid)
            self.assertEqual(caps.model_id, "coqui-xtts-v2")

            # Batch sections where middle section fails -> sections 1 & 3 still succeed cleanly
            batch = agent.generate_sections(
                VoiceGenerationInput(
                    project_id="proj_v1",
                    script_id="scr_1",
                    model_id="coqui-xtts-v2",
                    voice_id="xtts_doc_male_en",
                    mode=AudioGenerationMode.BATCH_COMBINED,
                    output_format=AudioOutputFormat.WAV,
                ),
                sections=[
                    {"section_id": "sec_1", "section_order": 1, "section_title": "Intro", "narration_text": "Opening narration."},
                    {"section_id": "sec_2", "section_order": 2, "section_title": "Failure Point", "narration_text": "Contains TRIGGER_FAIL marker."},
                    {"section_id": "sec_3", "section_order": 3, "section_title": "Conclusion", "narration_text": "Closing thoughts."},
                ],
                work_dir=root / "batch_out",
                registry=registry,
                cache_manager=cache,
                lifecycle_manager=lifecycle,
                hardware=hw,
                runtime_session_id="sess_test",
            )
            self.assertEqual(batch.completed_count, 2)
            self.assertEqual(batch.failed_count, 1)
            self.assertIsNone(batch.combined_file_path)  # Does not combine partial broken output
            self.assertTrue(batch.section_results[0].success)
            self.assertFalse(batch.section_results[1].success)
            self.assertTrue(batch.section_results[2].success)
            self.assertIsNotNone(batch.section_results[0].validation)
            self.assertTrue(batch.section_results[0].validation.valid)  # type: ignore[union-attr]


class Phase7WorkerAgentOpsTests(unittest.TestCase):
    """Tests WorkerAgentOperationsRunner allowlist enforcement and Phase 7 task execution."""

    def test_worker_allowlist_and_task_execution(self) -> None:
        self.assertTrue(
            {
                "script_generate",
                "script_regenerate_section",
                "voice_preview",
                "voice_generate",
                "audio_process",
            }.issubset(ALLOWED_AGENT_TASK_TYPES)
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            auth = SimpleNamespace(
                credentials=SimpleNamespace(
                    session_id="sess_worker",
                    session_token="tok_worker",
                    provider="colab",
                ),
                auth_headers=lambda: {"Authorization": "Bearer tok_worker"},
            )
            reports: list[dict[str, Any]] = []
            uploads: list[dict[str, Any]] = []

            class _FakeClient:
                def get_json(self, path: str, headers: dict[str, str] | None = None, retry: bool = True) -> dict[str, Any]:
                    return {"data": {"tasks": [], "cancel_task_ids": []}}

                def post_json(self, path: str, payload: dict[str, Any], headers: dict[str, str] | None = None, retry: bool = True) -> dict[str, Any]:
                    reports.append({"path": path, "payload": payload})
                    return {"success": True, "data": {}}

                def post_multipart_file(self, path: str, *, file_path: str, field_name: str = "file", form_fields: dict[str, str] | None = None, headers: dict[str, str] | None = None) -> dict[str, Any]:
                    asset_record = {
                        "audio_asset_id": f"aud_{len(uploads) + 1}",
                        "asset_id": f"ast_{len(uploads) + 1}",
                        "project_id": "proj_w",
                        "audio_format": "wav",
                        "sample_rate": 24000,
                        "channels": 1,
                        "duration_seconds": 0.5,
                        "file_size_bytes": Path(file_path).stat().st_size,
                        "checksum": "abc",
                        "validated": True,
                        "role": (form_fields or {}).get("role", "section"),
                        "processing_applied": [],
                        "download_url": "/download",
                        "created_at": "2026-11-26T00:00:00Z",
                    }
                    uploads.append(asset_record)
                    return {"success": True, "data": asset_record}

                def download_to_file(self, path: str, dest_path: str, headers: dict[str, str] | None = None) -> Path:
                    p = Path(dest_path)
                    _write_test_wav(p, duration_seconds=0.4, sample_rate=24000)
                    return p

            hw_snap = HardwareSnapshot(
                gpus=[
                    GPUDeviceSnapshot(
                        index=0,
                        name="Tesla T4",
                        total_vram_mb=15360,
                        used_vram_mb=260,
                        available_vram_mb=15100,
                        uuid="GPU-PHASE7-T4-0",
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
            _mark_model_cached(model_ops.cache, model_ops.registry.get("qwen2.5-3b-instruct"))  # type: ignore[arg-type]
            _mark_model_cached(model_ops.cache, model_ops.registry.get("coqui-xtts-v2"))  # type: ignore[arg-type]

            runner = WorkerAgentOperationsRunner(
                authenticator=auth,  # type: ignore[arg-type]
                client=_FakeClient(),  # type: ignore[arg-type]
                model_ops=model_ops,
                text_backend=_StubTextBackend(),
                synthesizer=_StubTTSSynthesizer(),
            )

            # Disallowed task must be rejected cleanly
            bad_report = runner.execute_task(
                {
                    "task_id": "tsk_bad",
                    "project_id": "proj_w",
                    "task_type": "arbitrary_shell_exec",
                    "payload": {},
                }
            )
            self.assertEqual(bad_report["status"], "failed")
            self.assertEqual(bad_report["error_code"], "UNSUPPORTED_WORKER_TASK")

            # Script generation task succeeds
            scr_report = runner.execute_task(
                {
                    "task_id": "tsk_scr",
                    "project_id": "proj_w",
                    "task_type": "script_generate",
                    "payload": {
                        "topic": "How fiber cables span ocean trenches",
                        "model_id": "qwen2.5-3b-instruct",
                    },
                }
            )
            self.assertEqual(scr_report["status"], "completed")
            self.assertIn("script", scr_report["result"])

            # Voice preview task uploads validated audio
            prev_report = runner.execute_task(
                {
                    "task_id": "tsk_prev",
                    "project_id": "proj_w",
                    "task_type": "voice_preview",
                    "payload": {
                        "model_id": "coqui-xtts-v2",
                        "voice_id": "xtts_doc_male_en",
                        "sample_text": "Testing worker preview.",
                    },
                }
            )
            self.assertEqual(prev_report["status"], "completed")
            self.assertEqual(len(uploads), 1)


@unittest.skipUnless(HAS_FULL_BACKEND, "FastAPI/SQLAlchemy/httpx not installed in current Python environment")
class Phase7BackendApiTests(unittest.TestCase):
    """End-to-end SQLite + FastAPI integration tests for Phase 7 Script, Voice, and Recovery."""

    def test_end_to_end_script_voice_retry_postprocess_and_recovery(self) -> None:
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            os.environ["DATABASE_URL"] = f"sqlite:///{(root / 'test.db').as_posix()}"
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

            # 1. Create a project
            proj_resp = client.post(
                "/api/v1/projects",
                json={
                    "project_name": "Deep Ocean Cables",
                    "description": "Documentary on transoceanic fiber networks",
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

            # 2. Check /api/v1/agents reports 6 agents with script_agent & voice_agent implemented
            agents_resp = client.get("/api/v1/agents")
            self.assertEqual(agents_resp.status_code, 200)
            agent_items = {a["agent_id"]: a for a in agents_resp.json()["data"]["agents"]}
            self.assertEqual(len(agent_items), 6)
            self.assertTrue(agent_items["script_agent"]["implemented"])
            self.assertTrue(agent_items["voice_agent"]["implemented"])

            # 3. Check TTS discovery endpoint
            tts_resp = client.get("/api/v1/voice/models")
            self.assertEqual(tts_resp.status_code, 200)
            tts_map = {m["model_id"]: m for m in tts_resp.json()["data"]["models"]}
            self.assertFalse(tts_map["coqui-xtts-v2"]["supports_pitch"])

            # 4. Pair a remote worker session and run remote script/voice task flow
            pair_resp = client.post(
                "/api/v1/runtime/pair",
                json={"provider": "colab", "worker_label": "phase7-test-gpu"},
            )
            self.assertEqual(pair_resp.status_code, 200)
            pairing_token = pair_resp.json()["data"]["pairing_token"]

            conn_resp = client.post(
                "/api/v1/runtime/connect",
                json={
                    "pairing_token": pairing_token,
                    "provider": "colab",
                    "worker_label": "phase7-test-gpu",
                    "hardware": _fake_hardware(connected=True).to_dict()
                    if hasattr(_fake_hardware(connected=True), "to_dict")
                    else {
                        "gpus": [
                            {
                                "index": 0,
                                "name": "Tesla T4",
                                "total_vram_mb": 15360,
                                "used_vram_mb": 260,
                                "available_vram_mb": 15100,
                                "uuid": "GPU-PHASE7-T4-0",
                                "compute_capability": "7.5",
                                "utilization_percent": 5.0,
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
                        "disk_available_mb": 80000,
                    },
                },
            )
            self.assertEqual(conn_resp.status_code, 200, conn_resp.text)
            session_id = conn_resp.json()["data"]["session_id"]
            session_token = conn_resp.json()["data"]["session_token"]
            worker_headers = {"Authorization": f"Bearer {session_token}"}

            # Sync cached models onto worker state
            sync_resp = client.post(
                "/api/v1/models/worker/state",
                headers=worker_headers,
                json={
                    "session_id": session_id,
                    "cache_entries": [
                        {
                            "model_id": "qwen2.5-3b-instruct",
                            "runtime_session_id": session_id,
                            "category": "text_llm",
                            "huggingface_repo": "Qwen/Qwen2.5-3B-Instruct",
                            "version": "main",
                            "local_path": "/tmp/qwen3b",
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
                            "model_id": "coqui-xtts-v2",
                            "runtime_session_id": session_id,
                            "category": "text_to_speech",
                            "huggingface_repo": "coqui/XTTS-v2",
                            "version": "v2.0.2",
                            "local_path": "/tmp/xtts",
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
                    ],
                    "loaded_instances": [],
                },
            )
            self.assertEqual(sync_resp.status_code, 200, sync_resp.text)

            # Dispatch script generation task to remote worker
            gen_resp = client.post(
                f"/api/v1/projects/{project_id}/scripts/generate",
                json={
                    "topic": "How submarine cables span ocean basins",
                    "target_duration_minutes": 6,
                    "model_id": "qwen2.5-3b-instruct",
                },
            )
            self.assertEqual(gen_resp.status_code, 201, gen_resp.text)
            task_id = gen_resp.json()["data"]["task_id"]
            self.assertIsNotNone(task_id)

            # Worker polls & reports script completion
            poll_resp = client.get(
                f"/api/v1/agents/worker/tasks/pending?session_id={session_id}",
                headers=worker_headers,
            )
            self.assertEqual(poll_resp.status_code, 200)
            tasks = poll_resp.json()["data"]["tasks"]
            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0]["task_id"], task_id)

            report_resp = client.post(
                f"/api/v1/agents/worker/tasks/{task_id}/report",
                headers=worker_headers,
                json={
                    "session_id": session_id,
                    "status": "completed",
                    "progress_percent": 100.0,
                    "message": "Generated script cleanly.",
                    "result": {
                        "script": {
                            "title": "Subsea Internet Highways",
                            "topic": "How submarine cables span ocean basins",
                            "language": "en",
                            "target_audience": "Curious general audience",
                            "category": "Documentary",
                            "writing_style": "Analytical Documentary",
                            "tone": "Professional",
                            "script_format": "Documentary",
                            "target_duration_minutes": 6,
                            "introduction": "Beneath the ocean surface lies the backbone of the global internet.",
                            "sections": [
                                {
                                    "section_id": "sec_001",
                                    "section_order": 1,
                                    "section_title": "Glass Under Pressure",
                                    "section_type": "body",
                                    "narration_text": "Ultra-pure silica strands carry terabits across thousands of kilometers.",
                                },
                                {
                                    "section_id": "sec_002",
                                    "section_order": 2,
                                    "section_title": "Repairing the Deep",
                                    "section_type": "body",
                                    "narration_text": "Specialized cable ships haul broken lines from the abyssal plain.",
                                },
                            ],
                            "conclusion": "Every message crosses dark ocean trenches in fractions of a second.",
                            "model_info": {"model_id": "qwen2.5-3b-instruct", "fallback_used": False},
                            "generation_settings": {},
                        }
                    },
                },
            )
            self.assertEqual(report_resp.status_code, 200, report_resp.text)

            scripts_list = client.get(f"/api/v1/projects/{project_id}/scripts")
            self.assertEqual(scripts_list.status_code, 200)
            script_id = scripts_list.json()["data"]["scripts"][0]["script_id"]

            # Edit script (creates v2)
            edit_resp = client.patch(
                f"/api/v1/projects/{project_id}/scripts/{script_id}",
                json={"title": "Subsea Fiber Frontiers", "change_note": "Tightened title"},
            )
            self.assertEqual(edit_resp.status_code, 200)
            self.assertEqual(edit_resp.json()["data"]["current_version"], 2)

            # Restore v1 (creates v3 without overwriting v1 or v2)
            rest_resp = client.post(
                f"/api/v1/projects/{project_id}/scripts/{script_id}/versions/1/restore",
                json={"change_note": "Back to v1"},
            )
            self.assertEqual(rest_resp.status_code, 200)
            self.assertEqual(rest_resp.json()["data"]["current_version"], 3)

            versions_resp = client.get(f"/api/v1/projects/{project_id}/scripts/{script_id}/versions")
            self.assertEqual(len(versions_resp.json()["data"]["versions"]), 3)

            # Voice generation requires approved script -> rejects unapproved draft
            unapproved_voice = client.post(
                f"/api/v1/projects/{project_id}/voice/generate",
                json={"script_id": script_id, "model_id": "coqui-xtts-v2"},
            )
            self.assertEqual(unapproved_voice.status_code, 400)

            # Approve script & verify checkpoint recorded
            app_resp = client.post(
                f"/api/v1/projects/{project_id}/scripts/{script_id}/approve",
                json={"change_note": "Approved"},
            )
            self.assertEqual(app_resp.status_code, 200)
            self.assertTrue(app_resp.json()["data"]["is_approved"])

            # Voice generation dispatches & records partial failure + section retry
            vg_resp = client.post(
                f"/api/v1/projects/{project_id}/voice/generate",
                json={
                    "script_id": script_id,
                    "model_id": "coqui-xtts-v2",
                    "voice_id": "xtts_doc_male_en",
                    "mode": "batch_combined",
                },
            )
            self.assertEqual(vg_resp.status_code, 200, vg_resp.text)
            voice_job_id = vg_resp.json()["data"]["voice_job_id"]
            voice_task_id = vg_resp.json()["data"]["task_id"]
            sections = vg_resp.json()["data"]["sections"]
            self.assertEqual(len(sections), 4)  # intro + 2 sections + conclusion

            # Worker uploads valid WAV for section 0 and marks section 1 failed
            wav_bytes_path = root / "sec0.wav"
            _write_test_wav(wav_bytes_path, duration_seconds=0.5, sample_rate=24000)
            with wav_bytes_path.open("rb") as fh:
                up0 = client.post(
                    f"/api/v1/agents/worker/tasks/{voice_task_id}/upload-audio",
                    headers=worker_headers,
                    files={"file": ("sec0.wav", fh, "audio/wav")},
                    data={
                        "session_id": session_id,
                        "role": "section",
                        "audio_format": "wav",
                        "sample_rate": "24000",
                        "channels": "1",
                        "duration_seconds": "0.5",
                        "section_id": sections[0]["section_id"],
                        "model_id": "coqui-xtts-v2",
                        "voice_id": "xtts_doc_male_en",
                        "language": "en",
                    },
                )
            self.assertEqual(up0.status_code, 200, up0.text)
            uploaded0 = up0.json()["data"]

            # Test secure asset download endpoint
            dl_resp = client.get(
                f"/api/v1/projects/{project_id}/assets/{uploaded0['asset_id']}/download"
            )
            self.assertEqual(dl_resp.status_code, 200)
            self.assertGreater(len(dl_resp.content), 100)

            # Report section 0 succeeded, section 1 failed
            rep_v = client.post(
                f"/api/v1/agents/worker/tasks/{voice_task_id}/report",
                headers=worker_headers,
                json={
                    "session_id": session_id,
                    "status": "completed_with_errors",
                    "progress_percent": 100.0,
                    "message": "1 failed",
                    "result": {
                        "job_id": voice_job_id,
                        "section_results": [
                            {
                                "section_id": sections[0]["section_id"],
                                "section_order": 1,
                                "success": True,
                                "uploaded_asset": uploaded0,
                            },
                            {
                                "section_id": sections[1]["section_id"],
                                "section_order": 2,
                                "success": False,
                                "error_message": "Simulated CUDA glitch",
                            },
                        ],
                    },
                },
            )
            self.assertEqual(rep_v.status_code, 200, rep_v.text)

            # Retry ONLY failed section 1 (completed section 0 stays intact)
            retry_resp = client.post(
                f"/api/v1/projects/{project_id}/voice/jobs/{voice_job_id}/sections/{sections[1]['section_id']}/retry",
                json={},
            )
            self.assertEqual(retry_resp.status_code, 200, retry_resp.text)
            retry_task_id = retry_resp.json()["data"]["task_id"]
            retry_poll = client.get(
                f"/api/v1/agents/worker/tasks/pending?session_id={session_id}",
                headers=worker_headers,
            )
            self.assertEqual(len(retry_poll.json()["data"]["tasks"][0]["payload"]["sections"]), 1)
            self.assertEqual(
                retry_poll.json()["data"]["tasks"][0]["payload"]["sections"][0]["section_id"],
                sections[1]["section_id"],
            )

            # Disconnect runtime -> verify approved script and completed audio remain preserved
            disc_resp = client.post(
                "/api/v1/runtime/disconnect",
                headers=worker_headers,
                json={"session_id": session_id},
            )
            self.assertEqual(disc_resp.status_code, 200)
            after_script = client.get(f"/api/v1/projects/{project_id}/scripts/{script_id}")
            self.assertTrue(after_script.json()["data"]["is_approved"])
            after_job = client.get(f"/api/v1/projects/{project_id}/voice/jobs/{voice_job_id}")
            self.assertEqual(after_job.json()["data"]["sections"][0]["status"], "completed")

            # Clean up env vars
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
