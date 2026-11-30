"""Phase 4 unit and integration tests for Colab/Kaggle pairing, worker heartbeats, hardware inspection, and notebooks.

NOTE ON TEST FIXTURES:
Hardware tests below use clearly labeled simulated GPU fixtures (TestFixture*) solely
to verify multi-GPU, single-GPU, and CPU-only parsing paths deterministically without
requiring physical NVIDIA GPUs in CI.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from runtime_worker.authentication import RuntimeAuthenticator  # noqa: E402
from runtime_worker.client import WorkerClientError  # noqa: E402
from runtime_worker.config import WorkerConfig  # noqa: E402
from runtime_worker.hardware import GPUDeviceSnapshot, inspect_hardware  # noqa: E402
from runtime_worker.heartbeat import HeartbeatMonitor  # noqa: E402
from runtime_worker.worker import DocuStudioRuntimeWorker  # noqa: E402
from storage.runtime_store import RuntimeSessionStore  # noqa: E402

HAS_FASTAPI = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("pydantic_settings") is not None
    and importlib.util.find_spec("httpx") is not None
)


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class _FakeCudaProps:
    def __init__(self, name: str, total_memory_bytes: int) -> None:
        self.name = name
        self.total_memory = total_memory_bytes


class _FakeTorchMultiGPU:
    __version__ = "2.5.1+cu121"

    class version:
        cuda = "12.1"

    class cuda:
        @staticmethod
        def is_available() -> bool:
            return True

        @staticmethod
        def device_count() -> int:
            return 2

        @staticmethod
        def get_device_properties(idx: int) -> _FakeCudaProps:
            return _FakeCudaProps(f"Simulated TestFixture T4 #{idx}", 15 * 1024 * 1024 * 1024)

        @staticmethod
        def mem_get_info(idx: int) -> tuple[int, int]:
            total = 15360 * 1024 * 1024
            free = (14000 - idx * 500) * 1024 * 1024
            return free, total


class _FakeTorchCPUOnly:
    __version__ = "2.5.1+cpu"

    class version:
        cuda = None

    class cuda:
        @staticmethod
        def is_available() -> bool:
            return False


class _FakePsutil:
    @staticmethod
    def virtual_memory() -> types.SimpleNamespace:
        return types.SimpleNamespace(
            total=32768 * 1024 * 1024,
            available=24576 * 1024 * 1024,
        )


class _InMemoryMockBackendClient:
    """In-memory mock client implementing the Phase 4 HTTP contract for worker tests."""

    def __init__(self, store: RuntimeSessionStore) -> None:
        self.store = store
        self.calls: list[tuple[str, dict]] = []
        self.valid_pairing_tokens: dict[str, str] = {}

    def post_json(
        self,
        path: str,
        payload: dict,
        *,
        headers: dict | None = None,
        retry: bool = True,
    ) -> dict:
        self.calls.append((path, payload))
        now = datetime.now(timezone.utc)

        if path == "/api/v1/runtime/connect":
            outcome, rec = self.store.consume_pairing_token(
                raw_token=payload["pairing_token"],
                hash_fn=_hash_token,
                now=now,
            )
            if outcome != "OK" or rec is None:
                raise WorkerClientError(
                    f"Rejected: {outcome}",
                    status_code=401,
                    error_code=outcome,
                )
            session_id = "sess_test_worker_1"
            session_token = "ds_sess_mock_secret_12345"
            self.store.create_session(
                session_id=session_id,
                session_token_hash=_hash_token(session_token),
                provider=rec["provider"],
                worker_label=payload.get("worker_label") or "mock-worker",
                worker_instance_id=payload.get("worker_instance_id"),
                connected_at=now,
                expires_at=now + timedelta(hours=1),
                hardware=payload.get("hardware") or {},
            )
            return {
                "success": True,
                "data": {
                    "session_id": session_id,
                    "session_token": session_token,
                    "provider": rec["provider"],
                    "worker_label": payload.get("worker_label") or "mock-worker",
                    "connected_at": now.isoformat(),
                    "expires_at": (now + timedelta(hours=1)).isoformat(),
                    "heartbeat_interval_seconds": 5,
                },
            }

        auth_header = (headers or {}).get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            raise WorkerClientError("Missing bearer", status_code=401, error_code="MISSING_BEARER_TOKEN")
        raw_sess = auth_header.split(" ", 1)[1]
        outcome, session = self.store.authenticate_session(
            raw_session_token=raw_sess,
            hash_fn=_hash_token,
            session_id=payload.get("session_id"),
            now=now,
        )
        if outcome != "OK" or session is None:
            raise WorkerClientError(f"Auth rejected: {outcome}", status_code=401, error_code=outcome)

        if path == "/api/v1/runtime/heartbeat":
            updated = self.store.record_heartbeat(
                session_id=session["session_id"],
                hardware=payload.get("hardware") or {},
                now=now,
            )
            assert updated is not None
            return {
                "success": True,
                "data": {
                    "session_id": updated["session_id"],
                    "status": updated["status"],
                    "last_heartbeat": updated["last_heartbeat"],
                    "expires_at": updated["expires_at"],
                },
            }

        if path == "/api/v1/runtime/disconnect":
            updated = self.store.disconnect_session(session["session_id"], now)
            assert updated is not None
            return {
                "success": True,
                "data": {
                    "session_id": updated["session_id"],
                    "status": updated["status"],
                    "disconnected_at": updated["disconnected_at"],
                },
            }

        raise AssertionError(f"Unexpected path {path}")


class RuntimeStoreSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.store = RuntimeSessionStore(self.tmp_dir.name)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_pairing_token_creation_hashed_only_and_single_use(self) -> None:
        now = datetime.now(timezone.utc)
        raw_token = "ds_pair_test_secret_abc123"
        sanitized = self.store.create_pairing_record(
            token_id="pair_1",
            token_prefix=raw_token[:14],
            token_hash=_hash_token(raw_token),
            provider="colab",
            worker_label="colab-test",
            created_at=now,
            expires_at=now + timedelta(minutes=5),
        )
        self.assertNotIn("token_hash", sanitized)

        raw_disk = self.store.state_file.read_text(encoding="utf-8")
        self.assertNotIn(raw_token, raw_disk)
        self.assertIn(_hash_token(raw_token), raw_disk)

        # Invalid token rejected
        outcome, _ = self.store.consume_pairing_token(
            raw_token="ds_pair_wrong",
            hash_fn=_hash_token,
            now=now + timedelta(seconds=1),
        )
        self.assertEqual(outcome, "INVALID_PAIRING_TOKEN")

        # Valid token succeeds once
        outcome, record = self.store.consume_pairing_token(
            raw_token=raw_token,
            hash_fn=_hash_token,
            now=now + timedelta(seconds=2),
        )
        self.assertEqual(outcome, "OK")
        self.assertIsNotNone(record)

        # Reuse rejected
        outcome_reuse, _ = self.store.consume_pairing_token(
            raw_token=raw_token,
            hash_fn=_hash_token,
            now=now + timedelta(seconds=3),
        )
        self.assertEqual(outcome_reuse, "PAIRING_TOKEN_USED")

    def test_pairing_token_expiration(self) -> None:
        now = datetime.now(timezone.utc)
        raw_token = "ds_pair_expiring_token"
        self.store.create_pairing_record(
            token_id="pair_exp",
            token_prefix=raw_token[:14],
            token_hash=_hash_token(raw_token),
            provider="kaggle",
            worker_label=None,
            created_at=now,
            expires_at=now + timedelta(seconds=30),
        )
        outcome, _ = self.store.consume_pairing_token(
            raw_token=raw_token,
            hash_fn=_hash_token,
            now=now + timedelta(seconds=31),
        )
        self.assertEqual(outcome, "PAIRING_TOKEN_EXPIRED")

    def test_session_auth_heartbeats_stale_detection_revocation_and_restart_persistence(self) -> None:
        now = datetime.now(timezone.utc)
        sess_token = "ds_sess_secret_token_xyz"
        self.store.create_session(
            session_id="sess_colab_1",
            session_token_hash=_hash_token(sess_token),
            provider="colab",
            worker_label="colab-a100",
            worker_instance_id="inst-1",
            connected_at=now,
            expires_at=now + timedelta(minutes=10),
            hardware={"gpu_count": 1, "gpus": [{"index": 0, "name": "TestFixture A100"}]},
        )
        # Second concurrent Kaggle session
        self.store.create_session(
            session_id="sess_kaggle_1",
            session_token_hash=_hash_token("ds_sess_kaggle_2"),
            provider="kaggle",
            worker_label="kaggle-t4x2",
            worker_instance_id="inst-2",
            connected_at=now + timedelta(seconds=1),
            expires_at=now + timedelta(minutes=10),
            hardware={"gpu_count": 2, "gpus": []},
        )

        raw_disk = self.store.state_file.read_text(encoding="utf-8")
        self.assertNotIn(sess_token, raw_disk)

        # Authenticate valid session
        outcome, sess = self.store.authenticate_session(
            raw_session_token=sess_token,
            hash_fn=_hash_token,
            session_id="sess_colab_1",
            now=now + timedelta(seconds=5),
        )
        self.assertEqual(outcome, "OK")
        self.assertIsNotNone(sess)

        # Stale heartbeat -> reconnecting -> disconnected
        sessions_stale = self.store.refresh_and_list_sessions(
            now=now + timedelta(seconds=50),
            stale_after_seconds=45,
            disconnect_after_seconds=120,
        )
        by_id = {item["session_id"]: item for item in sessions_stale}
        self.assertEqual(by_id["sess_colab_1"]["status"], "reconnecting")
        self.assertEqual(by_id["sess_kaggle_1"]["status"], "reconnecting")

        # Heartbeat recovers back to connected
        self.store.record_heartbeat(
            session_id="sess_colab_1",
            hardware={"gpu_count": 1, "gpus": [{"index": 0, "name": "TestFixture A100"}]},
            now=now + timedelta(seconds=55),
        )

        # Simulated backend restart: instantiate fresh store pointing at same dir
        restarted_store = RuntimeSessionStore(self.tmp_dir.name)
        restarted_sessions = restarted_store.refresh_and_list_sessions(
            now=now + timedelta(seconds=60),
            stale_after_seconds=45,
            disconnect_after_seconds=120,
        )
        restarted_by_id = {item["session_id"]: item for item in restarted_sessions}
        self.assertEqual(restarted_by_id["sess_colab_1"]["status"], "connected")

        # Revocation blocks subsequent worker heartbeats
        restarted_store.revoke_session("sess_colab_1", now + timedelta(seconds=65))
        outcome_revoked, _ = restarted_store.authenticate_session(
            raw_session_token=sess_token,
            hash_fn=_hash_token,
            session_id="sess_colab_1",
            now=now + timedelta(seconds=70),
        )
        self.assertEqual(outcome_revoked, "SESSION_REVOKED")

        # Session expiration check
        outcome_expired, _ = restarted_store.authenticate_session(
            raw_session_token="ds_sess_kaggle_2",
            hash_fn=_hash_token,
            session_id="sess_kaggle_1",
            now=now + timedelta(minutes=11),
        )
        self.assertEqual(outcome_expired, "SESSION_EXPIRED")


class HardwareDetectionTests(unittest.TestCase):
    def test_multi_gpu_detection_merges_torch_and_nvidia_smi_fixtures(self) -> None:
        smi_fixture = [
            GPUDeviceSnapshot(index=0, name="TestFixture Tesla T4", total_vram_mb=15360, used_vram_mb=1024, available_vram_mb=14336),
            GPUDeviceSnapshot(index=1, name="TestFixture Tesla T4", total_vram_mb=15360, used_vram_mb=512, available_vram_mb=14848),
        ]
        snap = inspect_hardware(
            torch_module=_FakeTorchMultiGPU,
            psutil_module=_FakePsutil,
            nvidia_smi_fn=lambda: smi_fixture,
        )
        self.assertTrue(snap.cuda_available)
        self.assertEqual(snap.gpu_count, 2)
        self.assertEqual(snap.cuda_version, "12.1")
        self.assertEqual(snap.pytorch_version, "2.5.1+cu121")
        self.assertEqual(snap.gpus[0].used_vram_mb, 1024)
        self.assertEqual(snap.gpus[1].available_vram_mb, 14848)
        self.assertEqual(snap.system_ram_total_mb, 32768)

    def test_cpu_only_fallback_does_not_invent_gpu(self) -> None:
        snap = inspect_hardware(
            torch_module=_FakeTorchCPUOnly,
            psutil_module=_FakePsutil,
            nvidia_smi_fn=lambda: [],
        )
        self.assertFalse(snap.cuda_available)
        self.assertEqual(snap.gpu_count, 0)
        self.assertEqual(snap.gpus, [])
        self.assertIsNotNone(snap.cpu_count)
        self.assertTrue(bool(snap.os))
        self.assertTrue(bool(snap.python_version))


class WorkerLifecycleTests(unittest.TestCase):
    def test_worker_connect_heartbeat_revocation_and_disconnect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = RuntimeSessionStore(tmp_dir)
            now = datetime.now(timezone.utc)
            raw_pair = "ds_pair_worker_flow_123"
            store.create_pairing_record(
                token_id="pair_w1",
                token_prefix=raw_pair[:14],
                token_hash=_hash_token(raw_pair),
                provider="colab",
                worker_label="colab-test",
                created_at=now,
                expires_at=now + timedelta(minutes=5),
            )

            mock_client = _InMemoryMockBackendClient(store)
            config = WorkerConfig(
                backend_url="https://api.docustudio.example",
                provider="colab",
                worker_label="colab-test",
            )
            worker = DocuStudioRuntimeWorker(
                config,
                hardware_inspector=lambda: inspect_hardware(
                    torch_module=_FakeTorchCPUOnly,
                    psutil_module=_FakePsutil,
                    nvidia_smi_fn=lambda: [],
                ),
            )
            worker._client = mock_client  # type: ignore[assignment]
            worker._authenticator = RuntimeAuthenticator(config, mock_client)  # type: ignore[arg-type]

            creds = worker.connect(raw_pair)
            self.assertEqual(creds.session_id, "sess_test_worker_1")
            self.assertNotIn(creds.session_token, repr(creds))

            assert worker.heartbeat_monitor is not None
            ack = worker.heartbeat_monitor.send_once()
            self.assertEqual(ack["status"], "connected")

            # Revoke server-side -> next heartbeat fails with 401 and sets termination_reason
            store.revoke_session(creds.session_id, datetime.now(timezone.utc))
            terminated: list[str] = []
            worker.heartbeat_monitor._on_terminated = terminated.append
            with self.assertRaises(WorkerClientError):
                worker.heartbeat_monitor.send_once()
            self.assertTrue(terminated)
            self.assertIn("SESSION_REVOKED", terminated[0])

    def test_graceful_worker_disconnect_updates_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = RuntimeSessionStore(tmp_dir)
            now = datetime.now(timezone.utc)
            raw_pair = "ds_pair_worker_flow_disconnect"
            store.create_pairing_record(
                token_id="pair_w2",
                token_prefix=raw_pair[:14],
                token_hash=_hash_token(raw_pair),
                provider="kaggle",
                worker_label="kaggle-test",
                created_at=now,
                expires_at=now + timedelta(minutes=5),
            )
            mock_client = _InMemoryMockBackendClient(store)
            config = WorkerConfig(
                backend_url="https://api.docustudio.example",
                provider="kaggle",
                worker_label="kaggle-test",
            )
            worker = DocuStudioRuntimeWorker(
                config,
                hardware_inspector=lambda: inspect_hardware(
                    torch_module=_FakeTorchCPUOnly,
                    psutil_module=_FakePsutil,
                    nvidia_smi_fn=lambda: [],
                ),
            )
            worker._client = mock_client  # type: ignore[assignment]
            worker._authenticator = RuntimeAuthenticator(config, mock_client)  # type: ignore[arg-type]

            worker.connect(raw_pair)
            ok = worker.disconnect()
            self.assertTrue(ok)
            sessions = store.refresh_and_list_sessions(
                now=datetime.now(timezone.utc),
                stale_after_seconds=45,
                disconnect_after_seconds=120,
            )
            self.assertEqual(sessions[0]["status"], "disconnected")


class NotebookCompatibilityTests(unittest.TestCase):
    def test_colab_and_kaggle_notebooks_are_valid_nbformat_and_use_shared_worker(self) -> None:
        colab_path = REPO_ROOT / "notebooks" / "DocuStudio_Colab.ipynb"
        kaggle_path = REPO_ROOT / "notebooks" / "DocuStudio_Kaggle.ipynb"

        for nb_path, expected_provider in (
            (colab_path, "colab"),
            (kaggle_path, "kaggle"),
        ):
            self.assertTrue(nb_path.exists(), f"Missing {nb_path}")
            nb = json.loads(nb_path.read_text(encoding="utf-8"))
            self.assertEqual(nb.get("nbformat"), 4)
            self.assertGreaterEqual(len(nb.get("cells", [])), 5)
            joined_src = "\n".join(
                "".join(cell.get("source", [])) for cell in nb["cells"]
            )
            self.assertIn("runtime_worker", joined_src)
            self.assertIn("DocuStudioRuntimeWorker", joined_src)
            self.assertIn("inspect_hardware", joined_src)
            self.assertIn("getpass", joined_src)
            self.assertIn(f'provider="{expected_provider}"', joined_src)

        kaggle_text = kaggle_path.read_text(encoding="utf-8")
        self.assertIn("Internet ON", kaggle_text)


@unittest.skipUnless(HAS_FASTAPI, "fastapi, pydantic-settings, and httpx are required for FastAPI TestClient tests")
class FastAPIRuntimeIntegrationTests(unittest.TestCase):
    def test_full_http_pairing_connect_heartbeat_revoke_flow(self) -> None:
        from fastapi.testclient import TestClient  # type: ignore
        from app.core.config import Settings, get_settings  # type: ignore
        from app.services.runtime_service import reset_runtime_rate_limiters  # type: ignore
        from main import create_app  # type: ignore

        reset_runtime_rate_limiters()
        with tempfile.TemporaryDirectory() as tmp_dir:
            test_settings = Settings(runtime_state_dir=tmp_dir, pairing_token_ttl_seconds=120)
            app = create_app()
            app.dependency_overrides[get_settings] = lambda: test_settings
            client = TestClient(app)

            pair_resp = client.post(
                "/api/v1/runtime/pair",
                json={"provider": "colab", "worker_label": "ci-colab"},
            )
            self.assertEqual(pair_resp.status_code, 200)
            pairing_token = pair_resp.json()["data"]["pairing_token"]

            connect_resp = client.post(
                "/api/v1/runtime/connect",
                json={
                    "pairing_token": pairing_token,
                    "provider": "colab",
                    "worker_label": "ci-colab",
                    "hardware": {
                        "gpu_count": 2,
                        "cuda_available": True,
                        "cuda_version": "12.1",
                        "pytorch_version": "2.5.1",
                        "gpus": [
                            {"index": 0, "name": "TestFixture T4", "total_vram_mb": 15360, "used_vram_mb": 1000, "available_vram_mb": 14360},
                            {"index": 1, "name": "TestFixture T4", "total_vram_mb": 15360, "used_vram_mb": 500, "available_vram_mb": 14860},
                        ],
                    },
                },
            )
            self.assertEqual(connect_resp.status_code, 200)
            sess_data = connect_resp.json()["data"]

            # Reuse fails
            reuse_resp = client.post(
                "/api/v1/runtime/connect",
                json={"pairing_token": pairing_token, "provider": "colab"},
            )
            self.assertEqual(reuse_resp.status_code, 401)

            # Heartbeat with bearer succeeds
            hb_resp = client.post(
                "/api/v1/runtime/heartbeat",
                headers={"Authorization": f"Bearer {sess_data['session_token']}"},
                json={"session_id": sess_data["session_id"], "hardware": {"gpu_count": 2}},
            )
            self.assertEqual(hb_resp.status_code, 200)

            # Status shows connected
            status_resp = client.get("/api/v1/runtime/status")
            self.assertEqual(status_resp.status_code, 200)
            self.assertTrue(status_resp.json()["data"]["connected"])
            self.assertEqual(status_resp.json()["data"]["gpu_count"], 2)

            # Revoke session
            revoke_resp = client.post(
                "/api/v1/runtime/revoke",
                json={"session_id": sess_data["session_id"]},
            )
            self.assertEqual(revoke_resp.status_code, 200)

            # Heartbeat after revoke rejected
            hb_after = client.post(
                "/api/v1/runtime/heartbeat",
                headers={"Authorization": f"Bearer {sess_data['session_token']}"},
                json={"session_id": sess_data["session_id"]},
            )
            self.assertEqual(hb_after.status_code, 401)


if __name__ == "__main__":
    unittest.main()
