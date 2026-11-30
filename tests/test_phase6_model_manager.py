"""Phase 6 unit and integration tests for GPU resource management and AI Model Manager."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from model_manager import (  # noqa: E402
    DownloadCancelledError,
    DuplicateDownloadError,
    FallbackConfigRecord,
    GPUAllocationError,
    GPUAllocationStrategy,
    GPUDeviceSnapshotInfo,
    GPUResourceManager,
    HardwareProfile,
    InsufficientDiskSpaceError,
    ModelCacheManager,
    ModelCategory,
    ModelCompatibilityAnalyzer,
    ModelCompatibilityStatus,
    ModelDefinition,
    ModelDownloadManager,
    ModelFallbackManager,
    ModelHealthMonitor,
    ModelLifecycleManager,
    ModelLoadStatus,
    ModelOperationStatus,
    ModelRegistry,
    PrecisionMode,
    StoragePersistenceType,
    validate_huggingface_repo_id,
)
from runtime_worker.hardware import GPUDeviceSnapshot, inspect_hardware  # noqa: E402
from runtime_worker.model_ops import WorkerModelOperationsRunner  # noqa: E402

HAS_FULL_BACKEND = (
    importlib.util.find_spec("sqlalchemy") is not None
    and importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("pydantic_settings") is not None
    and importlib.util.find_spec("httpx") is not None
)


def _fake_t4_hardware(
    *,
    gpu_count: int = 1,
    vram_free_mb: int = 15100,
    vram_total_mb: int = 15360,
    ram_free_mb: int = 24000,
    disk_free_mb: int = 80000,
    compute_cap: str = "7.5",
) -> HardwareProfile:
    gpus = [
        GPUDeviceSnapshotInfo(
            index=i,
            name="Tesla T4",
            total_vram_mb=vram_total_mb,
            used_vram_mb=vram_total_mb - vram_free_mb,
            available_vram_mb=vram_free_mb,
            uuid=f"GPU-TEST-T4-{i}",
            compute_capability=compute_cap,
            utilization_percent=5.0,
        )
        for i in range(gpu_count)
    ]
    return HardwareProfile(
        gpus=gpus,
        cuda_available=gpu_count > 0,
        cuda_version="12.1" if gpu_count > 0 else None,
        pytorch_version="2.4.0",
        system_ram_total_mb=32768,
        system_ram_available_mb=ram_free_mb,
        disk_total_mb=120000,
        disk_available_mb=disk_free_mb,
        installed_packages={"torch", "diffusers", "transformers", "accelerate", "safetensors", "huggingface_hub"},
        runtime_connected=True,
        provider="colab",
    )


class Phase6HardwareInspectionTests(unittest.TestCase):
    """Tests extended Phase 6 hardware inspection (UUID, compute capability, utilization, disk)."""

    def test_multi_gpu_inspection_with_compute_cap_uuid_and_disk(self) -> None:
        fake_smi = lambda: [
            GPUDeviceSnapshot(
                index=0,
                name="Tesla T4",
                total_vram_mb=15360,
                used_vram_mb=256,
                available_vram_mb=15104,
                uuid="GPU-AAA-0",
                utilization_percent=12.5,
                compute_capability="7.5",
            ),
            GPUDeviceSnapshot(
                index=1,
                name="Tesla T4",
                total_vram_mb=15360,
                used_vram_mb=512,
                available_vram_mb=14848,
                uuid="GPU-BBB-1",
                utilization_percent=0.0,
                compute_capability="7.5",
            ),
        ]

        class _FakeCuda:
            @staticmethod
            def is_available() -> bool:
                return True

            @staticmethod
            def device_count() -> int:
                return 2

            @staticmethod
            def get_device_properties(idx: int):
                return SimpleNamespace(
                    name="Tesla T4",
                    total_memory=15360 * 1024 * 1024,
                    major=7,
                    minor=5,
                )

            @staticmethod
            def mem_get_info(idx: int):
                return (15000 * 1024 * 1024, 15360 * 1024 * 1024)

        fake_torch = SimpleNamespace(
            __version__="2.4.0",
            version=SimpleNamespace(cuda="12.1"),
            cuda=_FakeCuda(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            snap = inspect_hardware(
                torch_module=fake_torch,
                nvidia_smi_fn=fake_smi,
                disk_path=tmp,
            )
            self.assertEqual(snap.gpu_count, 2)
            self.assertTrue(snap.cuda_available)
            self.assertEqual(snap.gpus[0].uuid, "GPU-AAA-0")
            self.assertEqual(snap.gpus[0].compute_capability, "7.5")
            self.assertEqual(snap.gpus[0].utilization_percent, 12.5)
            self.assertEqual(snap.gpus[1].uuid, "GPU-BBB-1")
            self.assertIsNotNone(snap.disk_total_mb)
            self.assertIsNotNone(snap.disk_available_mb)
            self.assertGreater(snap.disk_total_mb or 0, 0)

    def test_cpu_only_graceful_inspection(self) -> None:
        fake_torch = SimpleNamespace(
            __version__="2.4.0",
            version=SimpleNamespace(cuda=None),
            cuda=SimpleNamespace(is_available=lambda: False),
        )
        snap = inspect_hardware(torch_module=fake_torch, nvidia_smi_fn=lambda: [])
        self.assertEqual(snap.gpu_count, 0)
        self.assertFalse(snap.cuda_available)
        self.assertEqual(snap.gpus, [])


class Phase6RegistryAndCompatibilityTests(unittest.TestCase):
    """Tests ModelRegistry, HF validation, and independent per-GPU compatibility scoring."""

    def test_builtin_catalog_covers_all_eight_categories_and_ltx_video(self) -> None:
        reg = ModelRegistry()
        models = reg.list_models()
        categories_present = {m.category for m in models}
        for cat in ModelCategory:
            self.assertIn(cat, categories_present, f"Missing category {cat}")
        ltx = reg.get("ltx-video")
        self.assertIsNotNone(ltx)
        assert ltx is not None
        self.assertEqual(ltx.huggingface_repo, "Lightricks/LTX-Video")

    def test_huggingface_repo_validation_rejects_urls_and_traversal(self) -> None:
        self.assertEqual(
            validate_huggingface_repo_id("Lightricks/LTX-Video"),
            "Lightricks/LTX-Video",
        )
        for bad in (
            "https://huggingface.co/Lightricks/LTX-Video",
            "file:///etc/passwd",
            "../evil/repo",
            "org/repo/../secret",
            "org/repo with space",
            "singleword",
        ):
            with self.assertRaises(ValueError):
                validate_huggingface_repo_id(bad)

    def test_custom_model_registration_and_removal(self) -> None:
        reg = ModelRegistry()
        custom = ModelDefinition(
            model_id="custom-upscaler",
            display_name="Custom Upscaler",
            category=ModelCategory.VIDEO_UPSCALING,
            huggingface_repo="org/custom-upscaler",
            description="Test custom model",
            disk_size_gb=1.2,
            min_vram_gb=2.0,
            recommended_vram_gb=4.0,
        )
        reg.register_custom(custom)
        self.assertIsNotNone(reg.get("custom-upscaler"))
        self.assertTrue(reg.remove_custom("custom-upscaler"))
        self.assertIsNone(reg.get("custom-upscaler"))

        with self.assertRaises(ValueError):
            reg.remove_custom("ltx-video")

    def test_compatibility_scoring_single_gpu_and_optimization_recommendations(self) -> None:
        reg = ModelRegistry()
        compat = ModelCompatibilityAnalyzer()
        t4_hw = _fake_t4_hardware(gpu_count=1, vram_free_mb=15000, vram_total_mb=15360)

        # Lightweight T4-friendly model is directly compatible
        sdxl = reg.require("sdxl-base-1.0")
        sdxl_report = compat.analyze(sdxl, t4_hw)
        self.assertEqual(sdxl_report.status, ModelCompatibilityStatus.COMPATIBLE)
        self.assertTrue(sdxl_report.compatible)
        self.assertEqual(sdxl_report.recommended_gpu_indices, [0])

        # Heavy LTX-Video exceeds 15 GB in BF16 (~22 GB) -> compatible ONLY with optimization (FP8/INT8)
        ltx = reg.require("ltx-video")
        ltx_report = compat.analyze(ltx, t4_hw)
        self.assertEqual(ltx_report.status, ModelCompatibilityStatus.COMPATIBLE_WITH_OPTIMIZATION)
        self.assertTrue(ltx_report.compatible)
        self.assertIn(ltx_report.recommended_precision, {PrecisionMode.FP8, PrecisionMode.INT8})
        self.assertTrue(len(ltx_report.optimization_options) > 0)

    def test_multi_gpu_vram_is_never_pooled_for_single_gpu_models(self) -> None:
        reg = ModelRegistry()
        compat = ModelCompatibilityAnalyzer()
        # Two 12 GB GPUs (24 GB combined), but model does NOT support multi-GPU and needs 16 GB FP16
        single_gpu_heavy = ModelDefinition(
            model_id="heavy-single-gpu",
            display_name="Heavy Single GPU",
            category=ModelCategory.TEXT_TO_VIDEO,
            huggingface_repo="org/heavy-single",
            description="No multi-GPU support",
            disk_size_gb=10.0,
            min_vram_gb=16.0,
            recommended_vram_gb=18.0,
            supported_precisions=[PrecisionMode.FP16],
            default_precision=PrecisionMode.FP16,
            supports_cpu_offload=False,
            supports_multi_gpu=False,
        )
        reg.register_custom(single_gpu_heavy)
        two_gpu_12gb = _fake_t4_hardware(gpu_count=2, vram_free_mb=12288, vram_total_mb=12288)
        report = compat.analyze(single_gpu_heavy, two_gpu_12gb)
        self.assertEqual(report.status, ModelCompatibilityStatus.INSUFFICIENT_VRAM)
        self.assertFalse(report.compatible)

    def test_insufficient_ram_disk_compute_cap_and_offline_status(self) -> None:
        reg = ModelRegistry()
        compat = ModelCompatibilityAnalyzer()
        sdxl = reg.require("sdxl-base-1.0")

        low_ram = _fake_t4_hardware(ram_free_mb=2048)
        self.assertEqual(compat.analyze(sdxl, low_ram).status, ModelCompatibilityStatus.INSUFFICIENT_RAM)

        low_disk = _fake_t4_hardware(disk_free_mb=1024)
        self.assertEqual(
            compat.analyze(sdxl, low_disk, require_disk_for_download=True).status,
            ModelCompatibilityStatus.INSUFFICIENT_DISK,
        )

        old_gpu = _fake_t4_hardware(compute_cap="5.2")
        self.assertEqual(compat.analyze(sdxl, old_gpu).status, ModelCompatibilityStatus.UNSUPPORTED_GPU)

        offline = HardwareProfile(runtime_connected=False, provider="none")
        self.assertEqual(
            compat.analyze(sdxl, offline).status,
            ModelCompatibilityStatus.UNKNOWN_COMPATIBILITY,
        )


class Phase6CacheDownloadLifecycleTests(unittest.TestCase):
    """Tests cache integrity, download locks/cancellation, GPU reservations, lifecycle, and fallback."""

    def test_cache_organization_checksum_partial_and_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = ModelCacheManager(tmp, persistence_type=StoragePersistenceType.TEMPORARY_SESSION)
            reg = ModelRegistry()
            model = reg.require("realesrgan-x4plus")

            model_dir = cache.model_directory(model.model_id, model.category)
            model_dir.mkdir(parents=True, exist_ok=True)
            weight_file = model_dir / "weights.safetensors"
            weight_file.write_bytes(b"fake-safetensors-header-and-payload")

            entry = cache.register_cached_model(model)
            self.assertTrue(entry.is_complete)
            self.assertTrue(entry.checksum_verified)
            self.assertEqual(entry.storage_persistence_type, StoragePersistenceType.TEMPORARY_SESSION)
            self.assertIsNotNone(entry.checksum_sha256)

            # Corrupt a cached file and confirm validation catches mismatch
            weight_file.write_bytes(b"tampered-bytes")
            revalidated = cache.get_entry(model.model_id, verify_integrity=True)
            self.assertIsNotNone(revalidated)
            assert revalidated is not None
            self.assertFalse(revalidated.is_complete)
            self.assertFalse(revalidated.checksum_verified)

            # Partial file detection
            weight_file.write_bytes(b"fake-safetensors-header-and-payload")
            (model_dir / "shard.bin.incomplete").write_bytes(b"partial")
            entry_partial = cache.register_cached_model(model)
            self.assertFalse(entry_partial.is_complete)
            self.assertEqual(entry_partial.partial_files, ["shard.bin.incomplete"])

            # Cache summary & deletion
            summary = cache.disk_usage_summary()
            self.assertEqual(summary["cached_models_count"], 1)
            self.assertTrue(cache.delete_model_cache(model.model_id, model.category))
            self.assertIsNone(cache.get_entry(model.model_id))

    def test_download_manager_prevents_duplicates_supports_cancel_and_checks_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = ModelCacheManager(tmp)
            reg = ModelRegistry()
            small_model = reg.require("realesrgan-x4plus")

            # Disk space refusal test
            huge_model = ModelDefinition(
                model_id="giant-model",
                display_name="Giant Model",
                category=ModelCategory.TEXT_TO_VIDEO,
                huggingface_repo="org/giant-model",
                description="Exceeds local disk",
                disk_size_gb=999999.0,
                min_vram_gb=8.0,
                recommended_vram_gb=16.0,
            )
            dl_mgr = ModelDownloadManager(cache, fetcher=lambda *args: None)
            with self.assertRaises(InsufficientDiskSpaceError):
                dl_mgr.download_model(huge_model, operation_id="op_disk_fail")

            # Duplicate download prevention & cancellation test
            started_ev = threading.Event()
            release_ev = threading.Event()

            def _blocking_fetcher(repo_id, target_dir, rev, token, cancel_ev, on_prog):
                started_ev.set()
                while not release_ev.is_set():
                    if cancel_ev.is_set():
                        raise DownloadCancelledError("Cancelled in test")
                    time.sleep(0.02)
                (target_dir / "model.bin").write_bytes(b"ok")
                on_prog(2, 2, "model.bin")

            dl_blocking = ModelDownloadManager(cache, fetcher=_blocking_fetcher, disk_safety_margin_mb=0)
            errors: list[Exception] = []

            def _worker1():
                try:
                    dl_blocking.download_model(small_model, operation_id="op_1")
                except Exception as exc:
                    errors.append(exc)

            t1 = threading.Thread(target=_worker1)
            t1.start()
            self.assertTrue(started_ev.wait(timeout=2.0))

            with self.assertRaises(DuplicateDownloadError):
                dl_blocking.download_model(small_model, operation_id="op_dup")

            self.assertTrue(dl_blocking.cancel_download("op_1"))
            t1.join(timeout=2.0)
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], DownloadCancelledError)

    def test_gpu_resource_allocation_conflict_and_lifecycle_unload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = ModelCacheManager(tmp)
            reg = ModelRegistry()
            resources = GPUResourceManager()
            lifecycle = ModelLifecycleManager(
                registry=reg, cache_manager=cache, resource_manager=resources
            )

            # Seed two cached models
            m1 = reg.require("sdxl-base-1.0")
            m2 = reg.require("coqui-xtts-v2")
            for m in (m1, m2):
                d = cache.model_directory(m.model_id, m.category)
                d.mkdir(parents=True, exist_ok=True)
                (d / "weights.bin").write_bytes(b"weights")
                cache.register_cached_model(m)

            # Single 10 GB GPU: SDXL takes ~8.5 GB, leaving ~1.5 GB so XTTS (3 GB) must fail
            hw_10gb = _fake_t4_hardware(gpu_count=1, vram_free_mb=10240, vram_total_mb=10240)
            inst1 = lifecycle.load_model(m1.model_id, hardware=hw_10gb, runtime_session_id="sess_a")
            self.assertEqual(inst1.load_status, ModelLoadStatus.LOADED)
            self.assertEqual(inst1.gpu_indices, [0])

            with self.assertRaises(RuntimeError):
                lifecycle.load_model(m2.model_id, hardware=hw_10gb, runtime_session_id="sess_a")

            # Health check passes while loaded
            health = lifecycle.health_check(m1.model_id, hardware=hw_10gb)
            self.assertTrue(health.healthy)

            # Unload releases VRAM reservation so XTTS can load
            self.assertTrue(lifecycle.unload_model(m1.model_id, runtime_session_id="sess_a"))
            self.assertEqual(resources.list_reservations(session_id="sess_a"), [])

            inst2 = lifecycle.load_model(m2.model_id, hardware=hw_10gb, runtime_session_id="sess_a")
            self.assertEqual(inst2.load_status, ModelLoadStatus.LOADED)

            # Session disconnect clears loaded models and reservations
            cleared = lifecycle.handle_session_disconnect("sess_a")
            self.assertEqual(cleared, 1)
            self.assertEqual(resources.list_reservations(session_id="sess_a"), [])

    def test_fallback_resolution_on_low_vram_gpu(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = ModelCacheManager(tmp)
            reg = ModelRegistry()
            fb = ModelFallbackManager(reg, cache)

            # 8 GB GPU: FLUX.1-schnell (requires 10.5+ GB even in 4-bit) fails, falls back to SDXL (8.5 GB? Let's test 9 GB GPU where SDXL FP16 fits)
            hw_9gb = _fake_t4_hardware(gpu_count=1, vram_free_mb=9216, vram_total_mb=9216)
            res = fb.resolve("image_generation", hw_9gb)
            self.assertEqual(res.selected_model_id, "sdxl-base-1.0")
            self.assertTrue(res.used_fallback)
            self.assertIsNotNone(res.fallback_reason)

    def test_worker_allowlist_enforcement_and_no_credential_exposure(self) -> None:
        os.environ["HF_TOKEN"] = "hf_secret_do_not_leak_12345"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                fake_auth = SimpleNamespace(
                    credentials=SimpleNamespace(session_id="sess_test"),
                    auth_headers=lambda: {"Authorization": "Bearer fake"},
                )
                posted_reports: list[dict] = []

                class _FakeClient:
                    def post_json(self, path, payload, **kwargs):
                        posted_reports.append(payload)
                        return {"success": True}

                runner = WorkerModelOperationsRunner(
                    authenticator=fake_auth,  # type: ignore[arg-type]
                    client=_FakeClient(),  # type: ignore[arg-type]
                    provider="colab",
                    cache_dir=tmp,
                )
                # Unknown arbitrary shell/command op must be rejected immediately
                bad_res = runner.execute_operation(
                    {
                        "operation_id": "op_bad",
                        "operation_type": "shell_exec",
                        "model_id": "sdxl-base-1.0",
                        "parameters": {"cmd": "rm -rf /"},
                    }
                )
                self.assertEqual(bad_res["status"], ModelOperationStatus.FAILED.value)
                self.assertIn("allowlist", bad_res["error_message"].lower())
                self.assertNotIn("hf_secret_do_not_leak_12345", json.dumps(posted_reports))
        finally:
            os.environ.pop("HF_TOKEN", None)


@unittest.skipUnless(HAS_FULL_BACKEND, "Full FastAPI/SQLAlchemy backend dependencies not installed.")
class Phase6BackendApiIntegrationTests(unittest.TestCase):
    """End-to-end FastAPI + SQLite tests for Phase 6 endpoints and remote worker sync."""

    def test_end_to_end_models_gpu_cache_worker_and_disconnect_reconciliation(self) -> None:
        from fastapi.testclient import TestClient  # type: ignore
        from app.core.config import get_settings  # noqa: E402
        from app.db.base import dispose_database_engines  # noqa: E402
        from app.services.runtime_service import reset_runtime_rate_limiters  # noqa: E402
        from main import create_app  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            os.environ["DATABASE_URL"] = f"sqlite:///{tmp_path / 'studio.db'}"
            os.environ["STORAGE_LOCAL_PATH"] = str(tmp_path / "projects")
            os.environ["RUNTIME_STATE_DIR"] = str(tmp_path / "runtime")
            os.environ["MODEL_CACHE_DIR"] = str(tmp_path / "model_cache")
            os.environ["RUNTIME_PROVIDER"] = "colab"
            get_settings.cache_clear()
            dispose_database_engines()
            reset_runtime_rate_limiters()

            app = create_app()
            with TestClient(app) as client:
                # 1. Custom model registration + validation
                bad_reg = client.post(
                    "/api/v1/models/register",
                    json={
                        "model_id": "bad-url-model",
                        "display_name": "Bad URL",
                        "category": "text_llm",
                        "huggingface_repo": "https://evil.example.com/model",
                    },
                )
                self.assertEqual(bad_reg.status_code, 422)

                good_reg = client.post(
                    "/api/v1/models/register",
                    json={
                        "model_id": "custom-tiny-llm",
                        "display_name": "Custom Tiny LLM",
                        "category": "text_llm",
                        "huggingface_repo": "Qwen/Qwen2.5-1.5B-Instruct",
                        "disk_size_gb": 3.2,
                        "min_vram_gb": 3.0,
                        "recommended_vram_gb": 4.0,
                    },
                )
                self.assertEqual(good_reg.status_code, 200)

                # 2. Pair and connect a simulated Colab worker with 1x T4 GPU
                pair_res = client.post(
                    "/api/v1/runtime/pair",
                    json={"provider": "colab", "worker_label": "colab-t4-test"},
                )
                self.assertEqual(pair_res.status_code, 200)
                pairing_token = pair_res.json()["data"]["pairing_token"]

                connect_res = client.post(
                    "/api/v1/runtime/connect",
                    json={
                        "pairing_token": pairing_token,
                        "provider": "colab",
                        "hardware": {
                            "gpus": [
                                {
                                    "index": 0,
                                    "name": "Tesla T4",
                                    "total_vram_mb": 15360,
                                    "used_vram_mb": 256,
                                    "available_vram_mb": 15104,
                                    "uuid": "GPU-COLAB-0",
                                    "compute_capability": "7.5",
                                    "utilization_percent": 2.0,
                                }
                            ],
                            "gpu_count": 1,
                            "cuda_available": True,
                            "cuda_version": "12.1",
                            "pytorch_version": "2.4.0",
                            "system_ram_total_mb": 13000,
                            "system_ram_available_mb": 11500,
                            "disk_total_mb": 80000,
                            "disk_available_mb": 55000,
                        },
                    },
                )
                self.assertEqual(connect_res.status_code, 200)
                sess_id = connect_res.json()["data"]["session_id"]
                sess_token = connect_res.json()["data"]["session_token"]
                auth_headers = {"Authorization": f"Bearer {sess_token}"}

                # 3. Inspect GPU devices & compatibility
                gpu_res = client.get("/api/v1/gpu/devices")
                self.assertEqual(gpu_res.status_code, 200)
                self.assertEqual(len(gpu_res.json()["data"]["devices"]), 1)
                self.assertEqual(gpu_res.json()["data"]["devices"][0]["uuid"], "GPU-COLAB-0")

                # 4. Trigger download on remote worker -> queued for worker
                dl_res = client.post("/api/v1/models/custom-tiny-llm/download", json={})
                self.assertEqual(dl_res.status_code, 200)
                op_id = dl_res.json()["data"]["operation_id"]
                self.assertEqual(dl_res.json()["data"]["execution_target"], "worker")
                self.assertEqual(dl_res.json()["data"]["status"], "queued")

                # Duplicate download returns 409
                dup_dl = client.post("/api/v1/models/custom-tiny-llm/download", json={})
                self.assertEqual(dup_dl.status_code, 409)

                # Worker polls & reports download completion + state sync
                poll_res = client.get(
                    f"/api/v1/models/worker/operations/pending?session_id={sess_id}",
                    headers=auth_headers,
                )
                self.assertEqual(poll_res.status_code, 200)
                self.assertEqual(len(poll_res.json()["data"]["operations"]), 1)

                report_res = client.post(
                    f"/api/v1/models/worker/operations/{op_id}/report",
                    headers=auth_headers,
                    json={
                        "session_id": sess_id,
                        "status": "completed",
                        "progress_percent": 100.0,
                        "downloaded_bytes": 1024,
                        "total_bytes": 1024,
                        "message": "Downloaded cleanly",
                        "result": {
                            "cache_entry": {
                                "model_id": "custom-tiny-llm",
                                "category": "text_llm",
                                "huggingface_repo": "Qwen/Qwen2.5-1.5B-Instruct",
                                "version": "main",
                                "local_path": "/content/model_cache/text/custom-tiny-llm",
                                "size_bytes": 1024,
                                "file_count": 2,
                                "checksum_sha256": "abc123",
                                "checksum_verified": True,
                                "is_complete": True,
                                "storage_persistence_type": "temporary_session",
                            }
                        },
                    },
                )
                self.assertEqual(report_res.status_code, 200)

                # Sync loaded model + GPU reservation
                sync_res = client.post(
                    "/api/v1/models/worker/state",
                    headers=auth_headers,
                    json={
                        "session_id": sess_id,
                        "persistence_type": "temporary_session",
                        "cache_entries": [
                            {
                                "model_id": "custom-tiny-llm",
                                "category": "text_llm",
                                "huggingface_repo": "Qwen/Qwen2.5-1.5B-Instruct",
                                "version": "main",
                                "local_path": "/content/model_cache/text/custom-tiny-llm",
                                "size_bytes": 1024,
                                "file_count": 2,
                                "checksum_sha256": "abc123",
                                "checksum_verified": True,
                                "is_complete": True,
                                "storage_persistence_type": "temporary_session",
                            }
                        ],
                        "loaded_models": [
                            {
                                "instance_id": "inst_test_1",
                                "model_id": "custom-tiny-llm",
                                "load_status": "loaded",
                                "gpu_indices": [0],
                                "precision": "fp16",
                                "strategy": "single_gpu",
                                "vram_consumed_mb": 4096,
                                "health_status": "healthy",
                            }
                        ],
                        "reservations": [
                            {
                                "reservation_id": "res_test_1",
                                "model_id": "custom-tiny-llm",
                                "gpu_index": 0,
                                "gpu_uuid": "GPU-COLAB-0",
                                "reserved_vram_mb": 4096,
                                "strategy": "single_gpu",
                                "precision": "fp16",
                            }
                        ],
                    },
                )
                self.assertEqual(sync_res.status_code, 200)

                resources_res = client.get("/api/v1/gpu/resources")
                self.assertEqual(resources_res.status_code, 200)
                self.assertEqual(resources_res.json()["data"]["devices"][0]["reserved_vram_mb"], 4096)

                # Disconnect worker -> GPU reservations automatically released!
                disc_res = client.post(
                    "/api/v1/runtime/disconnect",
                    headers=auth_headers,
                    json={"session_id": sess_id},
                )
                self.assertEqual(disc_res.status_code, 200)

                resources_after = client.get("/api/v1/gpu/resources")
                self.assertEqual(resources_after.status_code, 200)
                self.assertEqual(resources_after.json()["data"]["reservations"], [])

                # Fallback persistence roundtrip
                fb_save = client.post(
                    "/api/v1/models/fallback",
                    json={
                        "task_key": "script_llm",
                        "category": "text_llm",
                        "primary_model_id": "qwen2.5-7b-instruct",
                        "fallback_model_ids": ["custom-tiny-llm"],
                        "auto_fallback_enabled": True,
                    },
                )
                self.assertEqual(fb_save.status_code, 200)
                fb_list = client.get("/api/v1/models/fallback")
                self.assertEqual(fb_list.status_code, 200)


if __name__ == "__main__":
    unittest.main()
