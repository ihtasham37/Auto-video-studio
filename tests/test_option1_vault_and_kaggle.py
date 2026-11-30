"""Automated tests for Option 1: Backup download, upload-restore, vault sync manifests, CORS, and Kaggle All-in-One notebook."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for p in (str(REPO_ROOT), str(BACKEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.core.config import Settings  # noqa: E402
from app.db.base import dispose_database_engines, get_session_factory, init_database  # noqa: E402
from app.db.models import ProjectAssetModel, ScriptModel, ScriptSectionModel  # noqa: E402
from main import create_app  # noqa: E402


class Option1VaultAndKaggleTests(unittest.TestCase):
    """Validates backend vault manifests, backup download/upload-restore, CORS, and Kaggle notebook."""

    def test_kaggle_all_in_one_notebook_is_valid_and_auto_pairs(self) -> None:
        nb_path = REPO_ROOT / "notebooks" / "DocuStudio_Kaggle_AllInOne.ipynb"
        self.assertTrue(nb_path.is_file())
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb.get("nbformat"), 4)
        joined = "\n".join("".join(c.get("source", [])) for c in nb.get("cells", []))
        self.assertIn("uvicorn", joined)
        self.assertIn("cloudflared", joined)
        self.assertIn("/api/v1/runtime/pair", joined)
        self.assertIn("DocuStudioRuntimeWorker", joined)

    def test_backup_download_upload_restore_vault_manifest_and_desktop_cors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ds_opt1_") as tmp:
            root = Path(tmp)
            db_path = root / "docustudio.db"
            storage_dir = root / "projects"
            runtime_dir = root / "runtime"
            model_dir = root / "model_cache"
            for d in (storage_dir, runtime_dir, model_dir):
                d.mkdir(parents=True, exist_ok=True)

            settings = Settings(
                environment="development",
                database_url=f"sqlite:///{db_path}",
                storage_local_path=str(storage_dir),
                runtime_state_dir=str(runtime_dir),
                model_cache_dir=str(model_dir),
                token_pepper="opt1-test-pepper",
            )
            init_database(settings.database_url)

            app = create_app()
            from app.core.config import get_settings

            app.dependency_overrides[get_settings] = lambda: settings
            client = TestClient(app)

            # Loopback desktop origin should pass CORS
            cors_res = client.options(
                "/api/v1/system/vault-index",
                headers={
                    "Origin": "http://127.0.0.1:41987",
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(cors_res.headers.get("access-control-allow-origin"), "http://127.0.0.1:41987")

            # Create project + seed script & deliverable asset
            create_resp = client.post(
                "/api/v1/projects",
                json={
                    "project_name": "Ocean Mysteries",
                    "description": "Deep sea documentary",
                    "production_mode": "ai_cinematic",
                    "resolution": "1080p",
                    "duration": 5,
                    "aspect_ratio": "16:9",
                },
            )
            self.assertEqual(create_resp.status_code, 201, create_resp.text)
            project_id = create_resp.json()["data"]["project_id"]

            # Add script & an audio deliverable directly to DB + disk
            audio_bytes = b"RIFF_TEST_AUDIO_PAYLOAD"
            audio_sha = hashlib.sha256(audio_bytes).hexdigest()
            proj_audio_dir = storage_dir / project_id / "audio"
            proj_audio_dir.mkdir(parents=True, exist_ok=True)
            audio_file = proj_audio_dir / "master_narration.wav"
            audio_file.write_bytes(audio_bytes)

            SessionFactory = get_session_factory(settings.database_url)
            with SessionFactory() as db:
                script = ScriptModel(
                    script_id="scr_opt1_1",
                    project_id=project_id,
                    title="Deep Ocean Secrets",
                    topic="Oceans",
                    language="en",
                    introduction="Welcome beneath the waves.",
                    conclusion="The abyss keeps its secrets.",
                    full_narration_text="Welcome beneath the waves. Exploring trenches.",
                    status="approved",
                    is_approved=True,
                )
                db.add(script)
                db.flush()
                db.add(
                    ScriptSectionModel(
                        section_id="sec_opt1_1",
                        script_id=script.script_id,
                        project_id=project_id,
                        section_order=1,
                        section_title="Midnight Zone",
                        narration_text="Bioluminescent life thrives in total darkness.",
                    )
                )
                pa = ProjectAssetModel(
                    asset_id="ast_opt1_aud",
                    project_id=project_id,
                    filename="master_narration.wav",
                    asset_type="audio",
                    storage_path=str(audio_file),
                    file_size=len(audio_bytes),
                    mime_type="audio/wav",
                    checksum=audio_sha,
                )
                db.add(pa)
                db.flush()
                from app.db.models import AudioAssetModel

                db.add(
                    AudioAssetModel(
                        audio_asset_id="aud_opt1_1",
                        asset_id=pa.asset_id,
                        project_id=project_id,
                        role="master",
                        audio_format="wav",
                        duration_seconds=3.5,
                        file_size_bytes=len(audio_bytes),
                        checksum=audio_sha,
                        validated=True,
                    )
                )
                db.commit()

            # Vault index & project vault manifest
            idx_resp = client.get("/api/v1/system/vault-index")
            self.assertEqual(idx_resp.status_code, 200)
            idx_items = idx_resp.json()["data"]
            self.assertEqual(len(idx_items), 1)
            self.assertTrue(idx_items[0]["has_script"])
            self.assertTrue(idx_items[0]["has_master_audio"])

            manifest_resp = client.get(f"/api/v1/system/projects/{project_id}/vault-manifest")
            self.assertEqual(manifest_resp.status_code, 200)
            manifest = manifest_resp.json()["data"]
            self.assertEqual(manifest["script"]["title"], "Deep Ocean Secrets")
            self.assertEqual(len(manifest["deliverables"]), 1)
            self.assertEqual(manifest["deliverables"][0]["category"], "audio")
            self.assertEqual(manifest["deliverables"][0]["sha256"], audio_sha)

            # Create backup & download it over HTTP
            bk_resp = client.post("/api/v1/system/backups")
            self.assertEqual(bk_resp.status_code, 200)
            bk_name = bk_resp.json()["data"]["filename"]

            dl_resp = client.get(f"/api/v1/system/backups/{bk_name}/download")
            self.assertEqual(dl_resp.status_code, 200)
            archive_bytes = dl_resp.content
            self.assertGreater(len(archive_bytes), 100)

            # Path traversal on backup download must be rejected
            bad_dl = client.get("/api/v1/system/backups/..%2F..%2Fetc%2Fpasswd/download")
            self.assertIn(bad_dl.status_code, (400, 404))

            # Wipe database/project (simulate expired Kaggle session!) and restore via upload-restore
            client.delete(f"/api/v1/projects/{project_id}")
            self.assertEqual(client.get("/api/v1/system/vault-index").json()["data"], [])

            up_resp = client.post(
                "/api/v1/system/backups/upload-restore",
                files={"file": (bk_name, archive_bytes, "application/gzip")},
            )
            self.assertEqual(up_resp.status_code, 200, up_resp.text)
            self.assertEqual(up_resp.json()["data"]["integrity_check"], "ok")

            # Project & script are 100% back!
            restored_idx = client.get("/api/v1/system/vault-index").json()["data"]
            self.assertEqual(len(restored_idx), 1)
            self.assertEqual(restored_idx[0]["project_id"], project_id)
            dispose_database_engines()


if __name__ == "__main__":
    unittest.main()
