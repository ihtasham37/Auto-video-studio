"""Phase 12 final integration, migration, security, backup/restore, and end-to-end tests."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for _entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import inspect, text  # noqa: E402


def _make_wav_bytes(duration_sec: float = 1.2, sample_rate: int = 24000) -> bytes:
    import math
    import struct
    import wave
    from io import BytesIO

    buf = BytesIO()
    n_samples = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(8000 * math.sin(2.0 * math.pi * 220.0 * (i / sample_rate)))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _make_mp4_file(target: Path, *, duration_sec: float = 1.5, color: str = "0x1d4ed8") -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=640x360:r=24:d={duration_sec}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
    if res.returncode != 0 or not target.is_file():
        raise RuntimeError(f"FFmpeg test fixture generation failed: {res.stderr}")


def _legacy_v1_encrypt(plaintext: str, key: bytes) -> str:
    enc_key = hmac.new(key, b"docustudio-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(key, b"docustudio-mac-v1", hashlib.sha256).digest()
    nonce = secrets.token_bytes(16)
    pt_bytes = plaintext.encode("utf-8")
    blocks: list[bytes] = []
    counter = 0
    remaining = len(pt_bytes)
    while remaining > 0:
        blocks.append(hmac.new(enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest())
        remaining -= 32
        counter += 1
    stream = b"".join(blocks)[: len(pt_bytes)]
    ct = bytes(a ^ b for a, b in zip(pt_bytes, stream))
    tag = hmac.new(mac_key, b"v1:" + nonce + ct, hashlib.sha256).digest()
    return "v1:{}:{}:{}".format(
        base64.urlsafe_b64encode(nonce).decode("ascii"),
        base64.urlsafe_b64encode(tag).decode("ascii"),
        base64.urlsafe_b64encode(ct).decode("ascii"),
    )


class Phase12MigrationAndConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="ds_p12_mig_")
        self.root = Path(self._tmpdir.name)

    def tearDown(self) -> None:
        from app.db.base import dispose_database_engines

        dispose_database_engines()
        self._tmpdir.cleanup()

    def test_clean_database_ordered_migrations_and_idempotency(self) -> None:
        from app.db.base import get_engine, init_database
        from app.db.migrations import CURRENT_SCHEMA_VERSION, MIGRATIONS, get_migration_status

        db_url = f"sqlite:///{self.root / 'clean.db'}"
        init_database(db_url)
        engine = get_engine(db_url)

        status_1 = get_migration_status(engine)
        self.assertTrue(status_1["up_to_date"])
        self.assertEqual(status_1["current_version"], CURRENT_SCHEMA_VERSION)
        self.assertEqual(status_1["applied_count"], len(MIGRATIONS))

        # Re-running init_database must stay strictly idempotent
        init_database(db_url)
        status_2 = get_migration_status(engine)
        self.assertEqual(status_2["applied_count"], len(MIGRATIONS))

    def test_legacy_database_upgrade_preserves_existing_projects_and_adds_missing_columns(self) -> None:
        from app.db.base import get_engine
        from app.db.migrations import CURRENT_SCHEMA_VERSION, get_migration_status, run_migrations

        legacy_db = self.root / "legacy.db"
        conn = sqlite3.connect(str(legacy_db))
        try:
            # Simulate an old Phase 1/5 database missing Phase 6-11 tables AND missing projects.last_opened_at
            conn.executescript(
                """
                CREATE TABLE projects (
                    project_id TEXT PRIMARY KEY,
                    project_name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    youtube_channel TEXT NOT NULL DEFAULT '',
                    production_mode TEXT NOT NULL,
                    mode_locked INTEGER NOT NULL DEFAULT 1,
                    video_type TEXT NOT NULL DEFAULT 'Documentary',
                    video_style TEXT NOT NULL DEFAULT 'Atmospheric Realism',
                    resolution TEXT NOT NULL DEFAULT '1080p',
                    duration INTEGER NOT NULL DEFAULT 8,
                    aspect_ratio TEXT NOT NULL DEFAULT '16:9',
                    motion_style TEXT NOT NULL DEFAULT 'cinematic',
                    voice_settings TEXT NOT NULL DEFAULT '{}',
                    subtitle_settings TEXT NOT NULL DEFAULT '{}',
                    music_settings TEXT NOT NULL DEFAULT '{}',
                    auto_checkpoint_recovery INTEGER NOT NULL DEFAULT 1,
                    project_status TEXT NOT NULL DEFAULT 'configured',
                    progress INTEGER NOT NULL DEFAULT 25,
                    current_stage TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                INSERT INTO projects (
                    project_id, project_name, production_mode, created_at, updated_at
                ) VALUES (
                    'proj_legacy_001', 'Legacy Mars Mission', 'ai_video',
                    '2025-01-01T00:00:00+00:00', '2025-01-01T00:00:00+00:00'
                );
                CREATE TABLE schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                INSERT INTO schema_migrations (version, applied_at) VALUES (
                    '0001_phase1_foundation', '2025-01-01T00:00:00+00:00'
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

        engine = get_engine(f"sqlite:///{legacy_db}")
        applied = run_migrations(engine)
        self.assertIn(CURRENT_SCHEMA_VERSION, applied)

        status_info = get_migration_status(engine)
        self.assertTrue(status_info["up_to_date"])
        self.assertEqual(status_info["applied_count"], 8)

        insp = inspect(engine)
        project_cols = {c["name"] for c in insp.get_columns("projects")}
        self.assertIn("last_opened_at", project_cols)
        self.assertIn("workflow_executions", insp.get_table_names())
        self.assertIn("youtube_account_connections", insp.get_table_names())

        with engine.begin() as c:
            row = c.execute(
                text("SELECT project_name, production_mode FROM projects WHERE project_id = 'proj_legacy_001'")
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "Legacy Mars Mission")
            self.assertEqual(row[1], "ai_video")

    def test_central_config_validation_never_leaks_secrets(self) -> None:
        from app.core.config import Settings
        from app.core.config_validation import validate_runtime_configuration

        secret_pepper = "super_secret_pepper_value_12345"
        secret_yt = "yt_client_secret_value_67890"
        secret_enc = "yt_enc_key_value_abcde"
        settings = Settings(
            environment="production",
            cors_origins=["*"],
            database_url=f"sqlite:///{self.root / 'cfg.db'}",
            storage_local_path=str(self.root / "projects"),
            token_pepper=secret_pepper,
            youtube_client_id="client_id_123",
            youtube_client_secret=secret_yt,
            youtube_token_encryption_key=secret_enc,
        )
        report = validate_runtime_configuration(settings)
        self.assertFalse(report["valid"])  # CORS '*' disallowed in production
        self.assertTrue(any("CORS_ORIGINS" in e for e in report["errors"]))
        serialized = json.dumps(report)
        self.assertNotIn(secret_pepper, serialized)
        self.assertNotIn(secret_yt, serialized)
        self.assertNotIn(secret_enc, serialized)


class Phase12SecurityHardeningTests(unittest.TestCase):
    def test_aes_gcm_v2_and_legacy_v1_token_decryption(self) -> None:
        from app.core.security import decrypt_secret_token, encrypt_secret_token

        key = hashlib.sha256(b"phase12-test-key").digest()
        secret = "ya29.test_oauth_access_token_payload"

        enc_v2 = encrypt_secret_token(secret, key)
        self.assertTrue(enc_v2.startswith("v2:"))
        self.assertEqual(decrypt_secret_token(enc_v2, key), secret)

        # Wrong key and tampered ciphertext must reject cleanly
        wrong_key = hashlib.sha256(b"wrong-key").digest()
        with self.assertRaises(ValueError):
            decrypt_secret_token(enc_v2, wrong_key)
        tampered = enc_v2[:-2] + ("AA" if not enc_v2.endswith("AA") else "BB")
        with self.assertRaises(ValueError):
            decrypt_secret_token(tampered, key)

        # Legacy v1 EtM envelope remains readable for seamless upgrades
        enc_v1 = _legacy_v1_encrypt(secret, key)
        self.assertTrue(enc_v1.startswith("v1:"))
        self.assertEqual(decrypt_secret_token(enc_v1, key), secret)

    def test_open_redirect_validation_blocks_untrusted_origins(self) -> None:
        from app.core.exceptions import AppException
        from app.core.security import validate_frontend_redirect_url

        allowed = ["http://localhost:3000", "https://studio.example.com"]
        fallback = "http://localhost:3000"

        self.assertEqual(
            validate_frontend_redirect_url("/projects/p1/youtube", allowed_frontend_origins=allowed, fallback_base_url=fallback),
            "http://localhost:3000/projects/p1/youtube",
        )
        self.assertEqual(
            validate_frontend_redirect_url("https://studio.example.com/projects/p1/youtube", allowed_frontend_origins=allowed, fallback_base_url=fallback),
            "https://studio.example.com/projects/p1/youtube",
        )

        for bad in ("https://evil.example/phish", "//evil.example", "/\\evil.example", "javascript:alert(1)"):
            with self.assertRaises(AppException):
                validate_frontend_redirect_url(bad, allowed_frontend_origins=allowed, fallback_base_url=fallback)

    def test_structured_json_formatter_redacts_tokens_and_secrets(self) -> None:
        from app.core.logging import StructuredJsonFormatter

        stream = StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(StructuredJsonFormatter())
        logger = logging.getLogger("test.redaction.phase12")
        logger.handlers.clear()
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False

        logger.info(
            "Auth debug Authorization Bearer secret_bearer_999 ds_sess_abc123456 hf_abcdef1234567890",
            extra={
                "extra_data": {
                    "project_id": "proj_1",
                    "access_token": "ya29.supersecret",
                    "nested": {"client_secret": "shhh", "safe": "ok"},
                }
            },
        )
        output = stream.getvalue()
        self.assertNotIn("secret_bearer_999", output)
        self.assertNotIn("ds_sess_abc123456", output)
        self.assertNotIn("hf_abcdef1234567890", output)
        self.assertNotIn("ya29.supersecret", output)
        self.assertNotIn("shhh", output)
        parsed = json.loads(output)
        self.assertEqual(parsed["context"]["project_id"], "proj_1")
        self.assertEqual(parsed["context"]["access_token"], "[REDACTED]")
        self.assertEqual(parsed["context"]["nested"]["client_secret"], "[REDACTED]")
        self.assertEqual(parsed["context"]["nested"]["safe"], "ok")


class Phase12BackupAndEndToEndApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="ds_p12_e2e_")
        self.root = Path(self._tmpdir.name)
        from app.core.config import Settings, get_settings
        from app.db.base import dispose_database_engines

        dispose_database_engines()
        self.settings = Settings(
            environment="development",
            database_url=f"sqlite:///{self.root / 'docustudio.db'}",
            storage_local_path=str(self.root / "projects"),
            runtime_state_dir=str(self.root / "runtime"),
            model_cache_dir=str(self.root / "model_cache"),
            token_pepper="phase12-e2e-pepper",
            youtube_token_encryption_key="phase12-e2e-yt-key",
        )
        from main import create_app

        self.app = create_app()
        self.app.dependency_overrides[get_settings] = lambda: self.settings
        # Patch startup get_settings() for lifespan consistency
        self._get_settings_patcher = patch("main.get_settings", return_value=self.settings)
        self._get_settings_patcher.start()
        self._client_cm = TestClient(self.app)
        self.client = self._client_cm.__enter__()

    def tearDown(self) -> None:
        from app.db.base import dispose_database_engines

        self._client_cm.__exit__(None, None, None)
        self._get_settings_patcher.stop()
        dispose_database_engines()
        self._tmpdir.cleanup()

    def test_system_diagnostics_orphan_safe_cleanup_and_verified_backup_restore(self) -> None:
        # 1. Verify system endpoints
        self.assertEqual(self.client.get("/health").status_code, 200)
        cfg_resp = self.client.get("/api/v1/system/config-status")
        self.assertEqual(cfg_resp.status_code, 200)
        self.assertTrue(cfg_resp.json()["data"]["valid"])

        mig_resp = self.client.get("/api/v1/system/migrations")
        self.assertEqual(mig_resp.status_code, 200)
        self.assertTrue(mig_resp.json()["data"]["up_to_date"])

        # 2. Create project + tracked asset + temp file + orphan file
        p_resp = self.client.post(
            "/api/v1/projects",
            json={
                "project_name": "Backup Verification Doc",
                "description": "Testing backup, restore, and orphan-safe cleanup",
                "youtube_channel": "TestChannel",
                "production_mode": "ai_video",
            },
        )
        self.assertEqual(p_resp.status_code, 201, p_resp.text)
        project_id = p_resp.json()["data"]["project_id"]

        upload_resp = self.client.post(
            f"/api/v1/projects/{project_id}/assets",
            data={"asset_type": "script"},
            files={"file": ("notes.txt", b"Tracked project notes for backup", "text/plain")},
        )
        self.assertEqual(upload_resp.status_code, 201, upload_resp.text)
        tracked_rel = upload_resp.json()["data"]["storage_path"]
        tracked_abs = self.root / "projects" / project_id / tracked_rel
        self.assertTrue(tracked_abs.is_file())

        # Create temp & orphan files inside project workspace
        temp_file = self.root / "projects" / project_id / "exports" / "partial_render.tmp"
        temp_file.write_bytes(b"incomplete temp")
        orphan_file = self.root / "projects" / project_id / "videos" / "unreferenced_orphan.mp4"
        orphan_file.write_bytes(b"unreferenced orphan data")

        # Dry run must detect both and delete nothing
        dry = self.client.post(
            "/api/v1/system/cleanup",
            json={"dry_run": True, "clean_temp": True, "clean_orphans": True},
        )
        self.assertEqual(dry.status_code, 200)
        self.assertEqual(len(dry.json()["data"]["temp_files"]), 1)
        self.assertEqual(len(dry.json()["data"]["orphan_files"]), 1)
        self.assertEqual(dry.json()["data"]["deleted_count"], 0)
        self.assertTrue(temp_file.is_file())
        self.assertTrue(orphan_file.is_file())
        self.assertTrue(tracked_abs.is_file())

        # Clean temp + orphan: referenced asset MUST NEVER be deleted
        clean = self.client.post(
            "/api/v1/system/cleanup",
            json={"dry_run": False, "clean_temp": True, "clean_orphans": True},
        )
        self.assertEqual(clean.status_code, 200)
        self.assertEqual(clean.json()["data"]["deleted_count"], 2)
        self.assertFalse(temp_file.exists())
        self.assertFalse(orphan_file.exists())
        self.assertTrue(tracked_abs.is_file())

        # Storage health endpoint works
        health_resp = self.client.get("/api/v1/system/storage-health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertGreater(health_resp.json()["data"]["projects_total_bytes"], 0)

        # 3. Create verified backup archive
        bak_resp = self.client.post("/api/v1/system/backups")
        self.assertEqual(bak_resp.status_code, 200, bak_resp.text)
        bak_data = bak_resp.json()["data"]
        archive_path = Path(bak_data["path"])
        self.assertTrue(archive_path.is_file())

        # Verify archive contents have manifest + DB + tracked asset
        with tarfile.open(archive_path, "r:gz") as tf:
            names = tf.getnames()
            self.assertIn("manifest.json", names)
            self.assertIn("database/docustudio.db", names)
            self.assertIn(f"projects/{project_id}/{tracked_rel}", names)

        # 4. Delete the project completely, then restore from backup!
        del_resp = self.client.delete(f"/api/v1/projects/{project_id}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/projects/{project_id}").status_code, 404)
        self.assertFalse(tracked_abs.exists())

        restore_resp = self.client.post(
            "/api/v1/system/backups/restore",
            json={"filename": bak_data["filename"]},
        )
        self.assertEqual(restore_resp.status_code, 200, restore_resp.text)
        self.assertEqual(restore_resp.json()["data"]["integrity_check"], "ok")

        # Verify project and checksum-validated asset are restored intact
        restored_proj = self.client.get(f"/api/v1/projects/{project_id}")
        self.assertEqual(restored_proj.status_code, 200, restored_proj.text)
        self.assertEqual(restored_proj.json()["data"]["project"]["project_name"], "Backup Verification Doc")
        self.assertTrue(tracked_abs.is_file())
        self.assertEqual(tracked_abs.read_bytes(), b"Tracked project notes for backup")

    def test_full_cross_agent_pipeline_and_real_ffmpeg_outputs(self) -> None:
        from app.db.base import get_session_factory
        from app.db.models import (
            AudioAssetModel,
            SceneAssetModel,
            ScriptModel,
            ScriptSectionModel,
            ScriptVersionModel,
            VisualSceneModel,
        )

        # 1. Create Project (Phase 5)
        proj_resp = self.client.post(
            "/api/v1/projects",
            json={
                "project_name": "Deep Sea Hydrothermal Vents",
                "description": "End-to-end documentary pipeline verification",
                "youtube_channel": "DeepScienceDocs",
                "production_mode": "ai_video",
                "resolution": "720p",
                "duration": 2,
                "aspect_ratio": "16:9",
            },
        )
        self.assertEqual(proj_resp.status_code, 201)
        project_id = proj_resp.json()["data"]["project_id"]

        # 2. Seed Script & Approve via Phase 7 API (/scripts/{script_id}/approve)
        script_id = "scr_e2e_01"
        session_factory = get_session_factory(self.settings.database_url)
        with session_factory() as db:
            db.add(
                ScriptModel(
                    script_id=script_id,
                    project_id=project_id,
                    title="Deep Sea Hydrothermal Vents: Origins of Life",
                    topic="Deep Sea Hydrothermal Vents",
                    introduction="Welcome to the abyssal spreading ridge where sunlight never reaches.",
                    conclusion="Hydrothermal vents remain our closest Earth analog to ocean worlds across the solar system.",
                    full_narration_text=(
                        "Welcome to the abyssal spreading ridge where sunlight never reaches. "
                        "Superheated mineral plumes rise from the ocean floor at four hundred degrees Celsius. "
                        "Hydrothermal vents remain our closest Earth analog to ocean worlds across the solar system."
                    ),
                    total_word_count=37,
                    estimated_duration_seconds=30.0,
                    current_version=1,
                    is_approved=False,
                    status="generated",
                )
            )
            db.flush()
            db.add(
                ScriptSectionModel(
                    section_id="sec_e2e_01",
                    script_id=script_id,
                    project_id=project_id,
                    section_order=1,
                    section_type="body",
                    section_title="Black Smokers",
                    narration_text="Superheated mineral plumes rise from the ocean floor at four hundred degrees Celsius.",
                    estimated_duration_seconds=30.0,
                    word_count=13,
                )
            )
            db.add(
                ScriptVersionModel(
                    version_id="ver_e2e_01",
                    script_id=script_id,
                    project_id=project_id,
                    version_number=1,
                    title="Deep Sea Hydrothermal Vents: Origins of Life",
                    introduction="Welcome to the abyssal spreading ridge where sunlight never reaches.",
                    conclusion="Hydrothermal vents remain our closest Earth analog to ocean worlds across the solar system.",
                    full_narration_text="Welcome to the abyssal spreading ridge...",
                    sections_snapshot=[
                        {
                            "section_id": "sec_e2e_01",
                            "section_order": 1,
                            "section_title": "Black Smokers",
                            "narration_text": "Superheated mineral plumes rise from the ocean floor at four hundred degrees Celsius.",
                        }
                    ],
                    total_word_count=37,
                    estimated_duration_seconds=30.0,
                    change_note="Initial structured script",
                )
            )
            db.commit()

        approve_script = self.client.post(
            f"/api/v1/projects/{project_id}/scripts/{script_id}/approve",
            json={"version_number": 1},
        )
        self.assertEqual(approve_script.status_code, 200, approve_script.text)
        self.assertTrue(approve_script.json()["data"]["is_approved"])

        # 3. Real Audio + Real FFmpeg Scene Clip ingested cleanly into DB + Storage (Phases 7-8)
        wav_bytes = _make_wav_bytes(duration_sec=1.6)
        aud_upload = self.client.post(
            f"/api/v1/projects/{project_id}/assets",
            data={"asset_type": "audio"},
            files={"file": ("master_narration.wav", wav_bytes, "audio/wav")},
        )
        self.assertEqual(aud_upload.status_code, 201)
        audio_asset_id = aud_upload.json()["data"]["asset_id"]
        audio_checksum = aud_upload.json()["data"]["checksum"]

        tmp_mp4 = self.root / "clip_tmp.mp4"
        _make_mp4_file(tmp_mp4, duration_sec=1.6, color="0x0f172a")
        vid_upload = self.client.post(
            f"/api/v1/projects/{project_id}/assets",
            data={"asset_type": "video"},
            files={"file": ("scene_01.mp4", tmp_mp4.read_bytes(), "video/mp4")},
        )
        self.assertEqual(vid_upload.status_code, 201)
        video_asset_id = vid_upload.json()["data"]["asset_id"]
        video_checksum = vid_upload.json()["data"]["checksum"]

        with session_factory() as db:
            db.add(
                AudioAssetModel(
                    audio_asset_id="aud_e2e_master",
                    asset_id=audio_asset_id,
                    project_id=project_id,
                    script_id=script_id,
                    section_id="full_script",
                    section_order=1,
                    role="master",
                    audio_format="wav",
                    sample_rate=24000,
                    channels=1,
                    duration_seconds=1.6,
                    file_size_bytes=len(wav_bytes),
                    checksum=audio_checksum,
                    validated=True,
                )
            )
            db.add(
                VisualSceneModel(
                    scene_id="scn_e2e_01",
                    project_id=project_id,
                    script_id=script_id,
                    source_section_id="sec_e2e_01",
                    source_section_title="Black Smokers",
                    scene_number=1,
                    scene_title="Abyssal Plume",
                    narration_text="Superheated mineral plumes rise from the ocean floor.",
                    estimated_duration_seconds=1.6,
                    target_clip_duration_seconds=1.6,
                    active_video_asset_id="sas_e2e_01",
                    generation_status="completed",
                    plan_approved=True,
                )
            )
            db.flush()
            db.add(
                SceneAssetModel(
                    scene_asset_id="sas_e2e_01",
                    asset_id=video_asset_id,
                    project_id=project_id,
                    scene_id="scn_e2e_01",
                    asset_role="generated_video",
                    is_preferred=True,
                    container_format="mp4",
                    width=640,
                    height=360,
                    fps=24.0,
                    duration_seconds=1.6,
                    file_size_bytes=tmp_mp4.stat().st_size,
                    checksum=video_checksum,
                    validated=True,
                )
            )
            db.commit()

        # Verify Phase 8 -> Phase 9 handoff manifest
        manifest_resp = self.client.get(f"/api/v1/projects/{project_id}/visual/manifest")
        self.assertEqual(manifest_resp.status_code, 200, manifest_resp.text)
        self.assertEqual(manifest_resp.json()["data"]["completed_video_scenes"], 1)

        # 4. Phase 9 Editor: auto-build timeline & execute REAL FFmpeg render
        tl_resp = self.client.post(f"/api/v1/projects/{project_id}/editor/timeline/build", json={})
        self.assertEqual(tl_resp.status_code, 200, tl_resp.text)
        render_resp = self.client.post(
            f"/api/v1/projects/{project_id}/editor/render",
            params={"sync": "true"},
            json={
                "profile_id": "custom",
                "quality_preset": "draft",
                "custom_width": 640,
                "custom_height": 360,
                "custom_fps": 24.0,
            },
        )
        self.assertEqual(render_resp.status_code, 200, render_resp.text)
        render_data = render_resp.json()["data"]
        self.assertEqual(render_data["status"], "completed")
        self.assertIsNotNone(render_data["output_render_asset_id"])
        self.assertIsNotNone(render_data["output_asset"])

        # 5. Phase 10 Thumbnail: analyze real rendered video, generate layered PNG, export & approve
        analyze_resp = self.client.post(
            f"/api/v1/projects/{project_id}/thumbnails/analyze-video",
            json={"max_keyframes": 3},
        )
        self.assertEqual(analyze_resp.status_code, 200, analyze_resp.text)
        keyframes = analyze_resp.json()["data"]["candidate_keyframes"]
        self.assertGreaterEqual(len(keyframes), 1)

        gen_thumb = self.client.post(
            f"/api/v1/projects/{project_id}/thumbnails/generate",
            json={"concept_count": 1, "style": "professional_documentary", "aspect_ratio": "16:9"},
        )
        self.assertEqual(gen_thumb.status_code, 200, gen_thumb.text)
        thumb_id = gen_thumb.json()["data"][0]["thumbnail_id"]

        exp_thumb = self.client.post(
            f"/api/v1/projects/{project_id}/thumbnails/{thumb_id}/export",
            json={"output_format": "png", "jpeg_quality": 3},
        )
        self.assertEqual(exp_thumb.status_code, 200, exp_thumb.text)
        self.assertTrue(exp_thumb.json()["data"]["validation"]["valid"])

        app_thumb = self.client.post(f"/api/v1/projects/{project_id}/thumbnails/{thumb_id}/approve")
        self.assertEqual(app_thumb.status_code, 200, app_thumb.text)
        self.assertTrue(app_thumb.json()["data"]["is_approved"])

        # 6. Phase 10 YouTube Metadata & Setup-Required Safeguard
        yt_meta = self.client.post(
            f"/api/v1/projects/{project_id}/youtube/metadata/generate",
            json={"custom_instructions": "Focus on deep sea hydrothermal science", "privacy_status": "private"},
        )
        self.assertEqual(yt_meta.status_code, 200, yt_meta.text)
        self.assertIn("Deep Sea Hydrothermal Vents", yt_meta.json()["data"]["title"])

        yt_status = self.client.get("/api/v1/youtube/oauth/status")
        self.assertEqual(yt_status.status_code, 200)
        self.assertEqual(yt_status.json()["data"]["status"], "setup_required")

        # 7. Phase 11 Workflow Orchestration DAG Validation, Definition, Monitoring & Checkpoint
        wf_val = self.client.post(
            f"/api/v1/projects/{project_id}/workflows/validate",
            json={"template_key": "complete_production"},
        )
        self.assertEqual(wf_val.status_code, 200, wf_val.text)
        self.assertTrue(wf_val.json()["data"]["valid"])

        wf_def = self.client.post(
            "/api/v1/workflows/definitions",
            json={
                "project_id": project_id,
                "name": "Phase 12 Verified E2E Workflow",
                "template_key": "complete_production",
                "enabled_stages": ["script", "voice", "visual", "editor", "thumbnail", "youtube_metadata"],
                "max_parallel_tasks": 2,
            },
        )
        self.assertEqual(wf_def.status_code, 200, wf_def.text)
        self.assertIn("definition_id", wf_def.json()["data"])

        chk_resp = self.client.post(
            f"/api/v1/projects/{project_id}/checkpoints",
            json={"checkpoint_name": "E2E Verified Checkpoint"},
        )
        self.assertEqual(chk_resp.status_code, 201, chk_resp.text)
        self.assertTrue(chk_resp.json()["data"]["is_valid"])

        detail_resp = self.client.get(f"/api/v1/projects/{project_id}")
        self.assertEqual(detail_resp.status_code, 200)
        self.assertGreaterEqual(len(detail_resp.json()["data"]["assets"]), 4)
