"""Phase 5 unit and integration tests for persistent storage, SQLite CRUD, assets, checkpoints, and recovery."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from storage.project_storage import (  # noqa: E402
    PROJECT_SUBDIRECTORIES,
    LocalStorageProvider,
    StorageSecurityError,
    UnsupportedStorageProviderError,
    get_project_storage_provider,
)

HAS_FULL_BACKEND = (
    importlib.util.find_spec("sqlalchemy") is not None
    and importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("pydantic_settings") is not None
    and importlib.util.find_spec("httpx") is not None
)


class StorageProviderTests(unittest.TestCase):
    """Pure-stdlib verification of Phase 5 filesystem storage, checksums, checkpoints, and path traversal security."""

    def test_workspace_initialization_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            provider = LocalStorageProvider(Path(tmp) / "projects")
            self.assertTrue(provider.is_available())
            manifest = {
                "project_id": "proj_test_01",
                "project_name": "Ocean Trenches",
                "production_mode": "ai_cinematic",
            }
            project_dir = provider.initialize_project_workspace("proj_test_01", manifest)
            self.assertTrue((project_dir / "project.json").exists())
            for subdir in PROJECT_SUBDIRECTORIES:
                self.assertTrue((project_dir / subdir).is_dir(), f"Missing subdir {subdir}")

            loaded_manifest = provider.read_project_manifest("proj_test_01")
            self.assertIsNotNone(loaded_manifest)
            assert loaded_manifest is not None
            self.assertEqual(loaded_manifest["project_name"], "Ocean Trenches")

    def test_asset_storage_unique_names_checksum_and_corruption_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "projects"
            provider = LocalStorageProvider(root)
            provider.initialize_project_workspace("proj_ast_01", {"project_id": "proj_ast_01"})

            payload_a = b"Narration script draft version 1."
            payload_b = b"Narration script draft version 2."
            stored_a = provider.save_asset("proj_ast_01", "script", "outline.txt", payload_a)
            stored_b = provider.save_asset("proj_ast_01", "script", "outline.txt", payload_b)

            self.assertNotEqual(stored_a.filename, stored_b.filename)
            self.assertTrue(stored_a.storage_path.startswith("scripts/"))
            self.assertEqual(stored_a.checksum, hashlib.sha256(payload_a).hexdigest())
            self.assertEqual(stored_a.file_size, len(payload_a))

            ok = provider.verify_asset_checksum("proj_ast_01", stored_a.storage_path, stored_a.checksum)
            self.assertTrue(ok.exists)
            self.assertTrue(ok.checksum_valid)

            # Corrupt file on disk and confirm mismatch detection
            disk_file = root / "proj_ast_01" / stored_a.storage_path
            disk_file.write_bytes(b"TAMPERED BYTES")
            corrupted = provider.verify_asset_checksum("proj_ast_01", stored_a.storage_path, stored_a.checksum)
            self.assertTrue(corrupted.exists)
            self.assertFalse(corrupted.checksum_valid)

            # Delete file and confirm missing detection
            self.assertTrue(provider.delete_asset("proj_ast_01", stored_a.storage_path))
            missing = provider.verify_asset_checksum("proj_ast_01", stored_a.storage_path, stored_a.checksum)
            self.assertFalse(missing.exists)
            self.assertFalse(missing.checksum_valid)

    def test_file_type_validation_and_path_traversal_prevention(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            provider = LocalStorageProvider(Path(tmp) / "projects")
            provider.initialize_project_workspace("proj_sec_01", {"project_id": "proj_sec_01"})

            # Disallowed executable extension
            with self.assertRaises(StorageSecurityError):
                provider.save_asset("proj_sec_01", "script", "payload.exe", b"MZ")

            # Empty payload rejected
            with self.assertRaises(StorageSecurityError):
                provider.save_asset("proj_sec_01", "script", "empty.txt", b"")

            # Path traversal attempts blocked
            for bad_id in ("../escape", "proj/nested", "proj\\win", "bad\x00id"):
                with self.assertRaises(StorageSecurityError):
                    provider.initialize_project_workspace(bad_id, {})

            for bad_rel in ("../../etc/passwd", "/etc/passwd", "scripts/../../outside.txt", "bad\x00.txt"):
                with self.assertRaises(StorageSecurityError):
                    provider.verify_asset_checksum("proj_sec_01", bad_rel, "0" * 64)
                with self.assertRaises(StorageSecurityError):
                    provider.delete_asset("proj_sec_01", bad_rel)

    def test_atomic_checkpoint_preservation_usage_and_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            provider = LocalStorageProvider(Path(tmp) / "projects")
            provider.initialize_project_workspace("proj_chk_01", {"project_id": "proj_chk_01"})

            chk1 = {"checkpoint_id": "chk_1", "progress": 25, "completed_stages": ["Research", "Script"]}
            chk2 = {"checkpoint_id": "chk_2", "progress": 50, "completed_stages": ["Research", "Script", "Voice", "Scene planning"]}
            provider.write_checkpoint("proj_chk_01", "chk_1", chk1)
            provider.write_checkpoint("proj_chk_01", "chk_2", chk2)

            self.assertEqual(provider.read_checkpoint("proj_chk_01", "chk_1")["progress"], 25)
            self.assertEqual(provider.read_checkpoint("proj_chk_01", "chk_2")["progress"], 50)
            self.assertGreater(provider.get_project_usage_bytes("proj_chk_01"), 0)
            self.assertGreaterEqual(
                provider.get_total_usage_bytes(),
                provider.get_project_usage_bytes("proj_chk_01"),
            )

            self.assertTrue(provider.delete_project_workspace("proj_chk_01"))
            self.assertFalse(provider.delete_project_workspace("proj_chk_01"))

    def test_unsupported_future_storage_provider_raises_explicitly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(UnsupportedStorageProviderError):
                get_project_storage_provider("s3", Path(tmp))


class FrontendContractSyncTests(unittest.TestCase):
    """Verify frontend Phase 5 TypeScript contracts, API client endpoints, and offline handling."""

    def test_frontend_contracts_and_api_client_sync(self) -> None:
        api_ts = (REPO_ROOT / "frontend/types/api.ts").read_text(encoding="utf-8")
        client_ts = (REPO_ROOT / "frontend/lib/api-client.ts").read_text(encoding="utf-8")
        hook_ts = (REPO_ROOT / "frontend/hooks/use-projects.ts").read_text(encoding="utf-8")
        detail_ts = (REPO_ROOT / "frontend/components/views/project-detail-view.tsx").read_text(
            encoding="utf-8"
        )

        for symbol in (
            "ProjectDetailResponse",
            "ProjectListResponse",
            "ProjectAssetResponse",
            "CheckpointResponse",
            "RecoveryPlanResponse",
            "ProjectResumeResponse",
            "StorageSummaryResponse",
        ):
            self.assertIn(symbol, api_ts)

        for endpoint_fn in (
            "fetchProjects",
            "fetchProjectDetail",
            "createProjectApi",
            "updateProjectApi",
            "deleteProjectApi",
            "createProjectCheckpoint",
            "restoreProjectCheckpoint",
            "resumeProjectApi",
        ):
            self.assertIn(endpoint_fn, client_ts)

        # Authoritative projects must come from FastAPI, never MOCK_PROJECTS
        self.assertNotIn("MOCK_PROJECTS", hook_ts)
        self.assertIn("backendOffline", hook_ts)
        self.assertIn("Resume Project", detail_ts)
        self.assertIn("Restore", detail_ts)
        self.assertIn("Delete Project", detail_ts)


@unittest.skipUnless(
    HAS_FULL_BACKEND,
    "Full SQLAlchemy 2.x + FastAPI integration tests require backend/requirements.txt dependencies",
)
class Phase5BackendIntegrationTests(unittest.TestCase):
    """End-to-end Phase 5 database, API, checkpoint recovery, runtime disconnect, and startup tests."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.db_path = self.tmp_path / "docustudio_test.db"
        self.storage_dir = self.tmp_path / "projects"
        self.runtime_dir = self.tmp_path / "runtime_state"

        os.environ["DATABASE_URL"] = f"sqlite:///{self.db_path}"
        os.environ["STORAGE_LOCAL_PATH"] = str(self.storage_dir)
        os.environ["RUNTIME_STATE_DIR"] = str(self.runtime_dir)
        os.environ["STORAGE_BACKEND"] = "local"

        from app.core.config import get_settings
        from app.db.base import dispose_database_engines

        get_settings.cache_clear()
        dispose_database_engines()

        from fastapi.testclient import TestClient
        from main import create_app

        self.app = create_app()
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        from app.core.config import get_settings
        from app.db.base import dispose_database_engines

        dispose_database_engines()
        get_settings.cache_clear()
        self.tmp_dir.cleanup()

    def _create_sample_project(self, name: str = "Mariana Trench Ecology") -> dict:
        resp = self.client.post(
            "/api/v1/projects",
            json={
                "project_name": name,
                "description": "Deep-sea hydrothermal vents and chemosynthetic food webs.",
                "youtube_channel": "Abyssal Archive",
                "production_mode": "ai_cinematic",
                "mode_locked": True,
                "video_type": "Documentary",
                "video_style": "Atmospheric Realism",
                "resolution": "4K",
                "duration": 14,
                "aspect_ratio": "16:9",
                "motion_style": "cinematic",
                "auto_checkpoint_recovery": True,
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()["data"]

    def test_database_migrations_project_crud_filters_and_mode_lock(self) -> None:
        import sqlite3

        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT version FROM schema_migrations").fetchone()
            self.assertIsNotNone(row)

        p1 = self._create_sample_project("Voyager Interstellar")
        p2 = self._create_sample_project("Roman Marine Concrete")
        pid = p1["project_id"]

        # Filter & pagination
        listed = self.client.get("/api/v1/projects", params={"search": "Voyager", "limit": 10, "offset": 0})
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["data"]["total"], 1)
        self.assertEqual(listed.json()["data"]["items"][0]["project_id"], pid)

        # Reject changing locked production_mode
        bad_patch = self.client.patch(f"/api/v1/projects/{pid}", json={"production_mode": "stock_video"})
        self.assertEqual(bad_patch.status_code, 400)
        self.assertEqual(bad_patch.json()["error"]["code"], "PRODUCTION_MODE_LOCKED")

        # Valid metadata update
        good_patch = self.client.patch(
            f"/api/v1/projects/{pid}",
            json={"project_name": "Voyager Interstellar Extended", "resolution": "1440p"},
        )
        self.assertEqual(good_patch.status_code, 200)
        self.assertEqual(good_patch.json()["data"]["project_name"], "Voyager Interstellar Extended")
        self.assertEqual(good_patch.json()["data"]["production_mode"], "ai_cinematic")

        # Delete second project and confirm SQLite + disk cleanup
        del_resp = self.client.delete(f"/api/v1/projects/{p2['project_id']}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertTrue(del_resp.json()["data"]["deleted"])
        self.assertFalse((self.storage_dir / p2["project_id"]).exists())
        self.assertEqual(self.client.get(f"/api/v1/projects/{p2['project_id']}").status_code, 404)

    def test_asset_upload_verification_checkpoint_restore_and_resume_skips_completed(self) -> None:
        from app.core.config import get_settings
        from app.db.base import get_session_factory
        from app.db.models import ProjectModel, ProjectStageModel
        from sqlalchemy import select

        proj = self._create_sample_project("EUV Lithography")
        pid = proj["project_id"]

        # Upload script asset
        upload = self.client.post(
            f"/api/v1/projects/{pid}/assets",
            data={"asset_type": "script"},
            files={"file": ("narration.txt", b"Chapter 1: 13.5nm plasma generation.", "text/plain")},
        )
        self.assertEqual(upload.status_code, 201, upload.text)
        asset = upload.json()["data"]
        self.assertTrue(asset["checksum_valid"])
        self.assertEqual(asset["file_size"], 36)

        # Mark first 2 stages completed directly in DB to simulate prior completed stages
        settings = get_settings()
        with get_session_factory(settings.database_url)() as db:
            stages = list(
                db.scalars(
                    select(ProjectStageModel)
                    .where(ProjectStageModel.project_id == pid)
                    .order_by(ProjectStageModel.stage_order.asc())
                ).all()
            )
            for st in stages[:2]:
                st.stage_status = "completed"
                st.progress = 100
                st.completed_at = datetime.now(timezone.utc)
            model = db.get(ProjectModel, pid)
            assert model is not None
            model.progress = 25
            model.current_stage = "Voice"
            model.project_status = "recoverable"
            db.commit()

        # Save manual checkpoint at 25% (earlier initial checkpoint must also remain intact)
        chk_resp = self.client.post(
            f"/api/v1/projects/{pid}/checkpoints",
            json={"checkpoint_name": "After Script Complete"},
        )
        self.assertEqual(chk_resp.status_code, 201)
        chk_id = chk_resp.json()["data"]["checkpoint_id"]

        all_chks = self.client.get(f"/api/v1/projects/{pid}/checkpoints").json()["data"]
        self.assertGreaterEqual(len(all_chks), 2)

        # Resume must restore checkpoint and queue stage 3 ("Voice") without repeating stages 1-2
        resume_resp = self.client.post(f"/api/v1/projects/{pid}/resume", json={})
        self.assertEqual(resume_resp.status_code, 200, resume_resp.text)
        resume_data = resume_resp.json()["data"]
        self.assertEqual(resume_data["resumed_from_stage"], "Voice")
        self.assertEqual(resume_data["recovery"]["completed_stages"], ["Research", "Script"])
        self.assertEqual(resume_data["restored_checkpoint"]["checkpoint_id"], chk_id)

        # Storage summary reflects saved assets & checkpoints
        summary = self.client.get("/api/v1/projects/storage/summary").json()["data"]
        self.assertEqual(summary["project_count"], 1)
        self.assertGreaterEqual(summary["total_assets"], 1)
        self.assertGreaterEqual(summary["total_checkpoints"], 2)

    def test_runtime_disconnect_and_backend_restart_recovery(self) -> None:
        from app.core.config import get_settings
        from app.db.base import get_session_factory
        from app.db.models import ProductionJobModel, ProjectModel, ProjectStageModel
        from app.services.checkpoint_service import resolve_project_storage
        from app.services.recovery_service import RecoveryService
        from sqlalchemy import select

        proj = self._create_sample_project("Optical Lattice Clocks")
        pid = proj["project_id"]

        # Simulate active running job tied to a runtime session + stage 3 running
        settings = get_settings()
        with get_session_factory(settings.database_url)() as db:
            stages = list(
                db.scalars(
                    select(ProjectStageModel)
                    .where(ProjectStageModel.project_id == pid)
                    .order_by(ProjectStageModel.stage_order.asc())
                ).all()
            )
            stages[0].stage_status = "completed"
            stages[0].progress = 100
            stages[1].stage_status = "running"
            stages[1].progress = 55

            model = db.get(ProjectModel, pid)
            assert model is not None
            model.project_status = "in_progress"
            model.current_stage = "Script"
            model.progress = 18

            db.add(
                ProductionJobModel(
                    job_id="job_sim_disconnect",
                    project_id=pid,
                    job_type="pipeline_execution",
                    status="running",
                    progress=18,
                    current_stage="Script",
                    runtime_session_id="sess_colab_999",
                    started_at=datetime.now(timezone.utc),
                )
            )
            db.commit()

        # Simulate runtime disconnect recovery
        with get_session_factory(settings.database_url)() as db:
            storage = resolve_project_storage(settings)
            affected = RecoveryService(db, storage, settings).handle_runtime_disconnect(
                session_ids=["sess_colab_999"],
                reason="Colab session timed out",
            )
            db.commit()
            self.assertEqual(affected, 1)

        detail = self.client.get(f"/api/v1/projects/{pid}").json()["data"]
        self.assertEqual(detail["project"]["project_status"], "recoverable")
        self.assertEqual(detail["history"][0]["status"], "interrupted")
        self.assertEqual(detail["recovery"]["resume_from_stage"], "Script")

        # Now simulate an orphaned running job across backend restart
        with get_session_factory(settings.database_url)() as db:
            db.add(
                ProductionJobModel(
                    job_id="job_sim_restart",
                    project_id=pid,
                    job_type="pipeline_execution",
                    status="running",
                    progress=20,
                    current_stage="Script",
                    started_at=datetime.now(timezone.utc),
                )
            )
            db.commit()

            storage = resolve_project_storage(settings)
            reconciled = RecoveryService(db, storage, settings).run_startup_recovery()
            db.commit()
            self.assertEqual(reconciled, 1)

        history = self.client.get(f"/api/v1/projects/{pid}/history").json()["data"]["jobs"]
        statuses = {item["job_id"]: item["status"] for item in history}
        self.assertEqual(statuses["job_sim_restart"], "interrupted")


if __name__ == "__main__":
    unittest.main()
