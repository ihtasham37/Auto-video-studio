"""Phase 11 tests: Intelligent Workflow Orchestration & Monitoring Engine."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from agents.workflow_orchestrator import (  # noqa: E402
    ApprovalDecisionType,
    FailureCategory,
    ProgressSource,
    RetryPolicy,
    StageSpec,
    StageState,
    StageStateTransitionError,
    StageType,
    WorkflowDefinitionSpec,
    WorkflowOrchestrator,
    WorkflowState,
    sanitize_event_data,
    sanitize_text,
)

HAS_FULL_BACKEND = (
    importlib.util.find_spec("sqlalchemy") is not None
    and importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("pydantic_settings") is not None
    and importlib.util.find_spec("httpx") is not None
)


class WorkflowOrchestratorCoreTests(unittest.TestCase):
    """Pure Python unit tests for DAG validation, planning, state machine, retries, approvals, and safety."""

    def setUp(self) -> None:
        self.orchestrator = WorkflowOrchestrator()

    def test_builtin_templates_and_agent_discovery(self) -> None:
        templates = {t.template_key: t for t in self.orchestrator.list_templates()}
        expected = {
            "complete_production",
            "script_only",
            "voice_only",
            "visual_only",
            "video_assembly",
            "thumbnail_only",
            "youtube_metadata_only",
        }
        self.assertEqual(set(templates.keys()), expected)

        agents = {a.agent_id: a for a in self.orchestrator.list_registered_agents()}
        self.assertEqual(len(agents), 6)
        self.assertTrue(all(a.implemented for a in agents.values()))

    def test_complete_production_parallel_waves_and_safety_defaults(self) -> None:
        spec = self.orchestrator.build_workflow("complete_production", include_youtube_publish=True)
        res = self.orchestrator.validate(spec)
        self.assertTrue(res.valid, [i.message for i in res.issues])
        self.assertIsNotNone(res.plan)
        batches = [b.stages for b in res.plan.batches]
        self.assertEqual(
            batches,
            [
                ["script"],
                ["voice", "visual"],
                ["editor"],
                ["thumbnail", "youtube_metadata"],
                ["youtube_publish"],
            ],
        )

    def test_cycle_detection_blocks_invalid_dag(self) -> None:
        spec = WorkflowDefinitionSpec(
            template_key="custom_cycle",
            name="Cyclic Workflow",
            description="Invalid cycle",
            stages=[
                StageSpec(
                    stage_type=StageType.SCRIPT,
                    display_name="Script",
                    agent_id="script_agent",
                    dependencies=[StageType.VOICE.value],
                ),
                StageSpec(
                    stage_type=StageType.VOICE,
                    display_name="Voice",
                    agent_id="voice_agent",
                    dependencies=[StageType.SCRIPT.value],
                ),
            ],
        )
        res = self.orchestrator.validate(spec)
        self.assertFalse(res.valid)
        codes = {i.code for i in res.issues}
        self.assertIn("CIRCULAR_DEPENDENCY", codes)

    def test_safety_prevents_unconfirmed_youtube_publish_and_missing_deps(self) -> None:
        spec = self.orchestrator.build_workflow("complete_production", include_youtube_publish=True)
        # Attempt to disable approval gate on youtube_publish
        for st in spec.stages:
            if st.stage_type == StageType.YOUTUBE_PUBLISH:
                st.approval_required = False
        res = self.orchestrator.validate(spec)
        self.assertFalse(res.valid)
        self.assertIn("PUBLISH_APPROVAL_REQUIRED", {i.code for i in res.issues})

    def test_partial_workflow_asset_readiness_enforcement(self) -> None:
        voice_only = self.orchestrator.build_workflow("voice_only")
        res_missing = self.orchestrator.validate(
            voice_only,
            project_readiness={"has_script": False, "has_audio": False, "has_visuals": False, "has_render": False},
        )
        self.assertFalse(res_missing.valid)
        self.assertIn("PREREQUISITE_SCRIPT_MISSING", {i.code for i in res_missing.issues})

        res_ready = self.orchestrator.validate(
            voice_only,
            project_readiness={"has_script": True, "has_audio": False, "has_visuals": False, "has_render": False},
        )
        self.assertTrue(res_ready.valid)

    def test_stage_and_workflow_state_machine_and_completed_preservation(self) -> None:
        sm = self.orchestrator.engine.stage_manager
        wf = sm.transition_workflow(WorkflowState.DRAFT, WorkflowState.VALIDATING)
        wf = sm.transition_workflow(wf, WorkflowState.QUEUED)
        wf = sm.transition_workflow(wf, WorkflowState.RUNNING)
        wf = sm.transition_workflow(wf, WorkflowState.WAITING_FOR_APPROVAL)
        wf = sm.transition_workflow(wf, WorkflowState.RUNNING)
        wf = sm.transition_workflow(wf, WorkflowState.COMPLETED)
        self.assertEqual(wf, WorkflowState.COMPLETED)

        with self.assertRaises(StageStateTransitionError):
            sm.transition_workflow(WorkflowState.COMPLETED, WorkflowState.RUNNING)

        with self.assertRaises(StageStateTransitionError):
            sm.transition_stage(
                StageState.COMPLETED,
                StageState.RETRYING,
                allow_completed_rerun=False,
            )

    def test_failure_classification_backoff_and_duplicate_upload_guard(self) -> None:
        rm = self.orchestrator.engine.retry_manager
        policy = RetryPolicy(max_retries=2, initial_backoff_seconds=2.0, backoff_multiplier=2.0, max_backoff_seconds=30.0)

        self.assertEqual(
            rm.classify_failure(error_message="CUDA error: out of memory when loading video model"),
            FailureCategory.GPU_OOM,
        )
        self.assertEqual(
            rm.classify_failure(error_code="YOUTUBE_OAUTH_REQUIRED"),
            FailureCategory.YOUTUBE_AUTH_ERROR,
        )
        self.assertEqual(
            rm.classify_failure(error_message="Connection reset during chunk upload"),
            FailureCategory.TRANSIENT_NETWORK_ERROR,
        )

        # Transient network error is retryable with exponential backoff
        d1 = rm.evaluate_retry(
            stage_type=StageType.VOICE,
            policy=policy,
            current_retry_count=0,
            error_message="Connection reset by peer",
        )
        self.assertTrue(d1.should_retry)
        self.assertEqual(d1.backoff_seconds, 2.0)

        d2 = rm.evaluate_retry(
            stage_type=StageType.VOICE,
            policy=policy,
            current_retry_count=1,
            error_message="Connection reset by peer",
        )
        self.assertTrue(d2.should_retry)
        self.assertEqual(d2.backoff_seconds, 4.0)

        # Auth error is non-retryable
        d_auth = rm.evaluate_retry(
            stage_type=StageType.YOUTUBE_PUBLISH,
            policy=policy,
            current_retry_count=0,
            error_code="YOUTUBE_OAUTH_REQUIRED",
        )
        self.assertFalse(d_auth.should_retry)

        # Duplicate YouTube upload blocked if youtube_video_id already recorded
        d_dup = rm.evaluate_retry(
            stage_type=StageType.YOUTUBE_PUBLISH,
            policy=policy,
            current_retry_count=0,
            error_message="Temporary network glitch after insert",
            existing_youtube_video_id="yt_vid_999",
        )
        self.assertFalse(d_dup.should_retry)
        self.assertIn("duplicate", d_dup.reason.lower())

    def test_dependency_failure_blocking_and_optional_skip(self) -> None:
        spec = self.orchestrator.build_workflow("complete_production", include_youtube_publish=False)
        plan = self.orchestrator.plan(spec)
        optional_set = {s.stage_type.value for s in spec.active_stages() if s.optional}

        ready, blocked = self.orchestrator.engine.resolver.evaluate_readiness(
            plan.dependencies,
            {
                "script": StageState.COMPLETED,
                "voice": StageState.FAILED,
                "visual": StageState.COMPLETED,
                "editor": StageState.PENDING,
                "thumbnail": StageState.PENDING,
                "youtube_metadata": StageState.PENDING,
            },
            optional_stages=optional_set,
        )
        self.assertEqual(ready, [])
        self.assertEqual(blocked, ["editor"])

        # Check optional stage skip rules
        can_skip_mand, _ = self.orchestrator.engine.stage_manager.can_skip_stage(
            is_optional=False,
            current_state=StageState.PENDING,
        )
        self.assertFalse(can_skip_mand)
        can_skip_opt, _ = self.orchestrator.engine.stage_manager.can_skip_stage(
            is_optional=True,
            current_state=StageState.FAILED,
        )
        self.assertTrue(can_skip_opt)

    def test_resource_scheduler_never_pools_multi_gpu_vram(self) -> None:
        exec_mgr = self.orchestrator.engine.execution_manager
        heavy_visual = StageSpec(
            stage_type=StageType.VISUAL,
            display_name="Visual",
            agent_id="visual_generation_agent",
            requires_gpu=True,
            estimated_vram_mb=10000,
        )
        # Two 6 GB GPUs total 12 GB, but NEITHER single GPU has 10 GB free -> must serialize when active_gpu_stage_count > 0!
        gpus = [
            {"gpu_index": 0, "total_vram_mb": 6144, "free_vram_mb": 6000},
            {"gpu_index": 1, "total_vram_mb": 6144, "free_vram_mb": 6000},
        ]
        deferred = exec_mgr.evaluate_resource_allocation(
            heavy_visual,
            runtime_connected=True,
            runtime_session_id="rt_1",
            gpu_devices=gpus,
            active_gpu_stage_count=1,
        )
        self.assertFalse(deferred.allowed)
        self.assertEqual(deferred.max_concurrent_gpu_stages, 1)

        # Parallel capacity allowed when each GPU independently fits the model
        fit_gpus = [
            {"gpu_index": 0, "total_vram_mb": 16384, "free_vram_mb": 14000},
            {"gpu_index": 1, "total_vram_mb": 16384, "free_vram_mb": 14000},
        ]
        ok = exec_mgr.evaluate_resource_allocation(
            heavy_visual,
            runtime_connected=True,
            runtime_session_id="rt_1",
            gpu_devices=fit_gpus,
            active_gpu_stage_count=1,
        )
        self.assertTrue(ok.allowed)
        self.assertEqual(ok.max_concurrent_gpu_stages, 2)

    def test_truthful_progress_sources_and_secret_redaction(self) -> None:
        exec_mgr = self.orchestrator.engine.execution_manager
        summary = exec_mgr.compute_workflow_progress(
            [
                {"status": "COMPLETED", "progress_percent": 100.0, "progress_source": "real"},
                {"status": "RUNNING", "progress_percent": 0.0, "progress_source": "indeterminate"},
            ]
        )
        self.assertEqual(summary.progress_source, ProgressSource.INDETERMINATE)
        self.assertEqual(summary.progress_percent, 50.0)

        sanitized = sanitize_event_data(
            {
                "access_token": "ya29.supersecret",
                "refresh_token": "1//secret",
                "nested": {"authorization": "Bearer abc.def.ghi"},
                "safe_key": "ok",
            }
        )
        self.assertEqual(sanitized["access_token"], "[REDACTED]")
        self.assertEqual(sanitized["refresh_token"], "[REDACTED]")
        self.assertEqual(sanitized["nested"]["authorization"], "[REDACTED]")
        self.assertEqual(sanitized["safe_key"], "ok")
        self.assertEqual(sanitize_text("Header: Bearer xyz123secret"), "Header: Bearer [REDACTED]")

    def test_approval_decisions_and_recovery_triage(self) -> None:
        am = self.orchestrator.engine.approval_manager
        res_pub = am.apply_decision(
            stage_type=StageType.YOUTUBE_PUBLISH,
            decision=ApprovalDecisionType.APPROVE,
            notes="Verified metadata and privacy",
        )
        self.assertEqual(res_pub.next_stage_action, "trigger_confirmed_publish")

        res_rev = am.apply_decision(
            stage_type=StageType.SCRIPT,
            decision=ApprovalDecisionType.REVISION,
            notes="Make intro punchier",
        )
        self.assertEqual(res_rev.next_stage_action, "rerun_stage")

        triage = self.orchestrator.engine.checkpoint_manager.compute_recovery_triage(
            workflow_id="wf_abc",
            stage_states={
                "script": StageState.COMPLETED,
                "voice": StageState.RUNNING,
                "youtube_publish": StageState.RUNNING,
            },
            publish_stage_active=True,
        )
        self.assertTrue(triage.recoverable)
        self.assertEqual(triage.preserved_completed_stages, ["script"])
        self.assertTrue(triage.requires_explicit_reconfirmation)
        self.assertEqual(triage.recommended_next_state, WorkflowState.RECOVERING)


@unittest.skipUnless(HAS_FULL_BACKEND, "FastAPI/SQLAlchemy/httpx not installed in environment")
class WorkflowBackendIntegrationTests(unittest.TestCase):
    """End-to-end persistence, API contract, startup recovery & approval integration checks."""

    def setUp(self) -> None:
        from fastapi.testclient import TestClient
        from app.core.config import get_settings
        from app.db.base import CURRENT_SCHEMA_VERSION, dispose_database_engines, init_database
        from main import create_app

        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_phase11.db"
        self.projects_root = Path(self.tmp_dir.name) / "projects"
        self.projects_root.mkdir(parents=True, exist_ok=True)

        import os
        os.environ["DATABASE_URL"] = f"sqlite:///{self.db_path}"
        os.environ["STORAGE_LOCAL_PATH"] = str(self.projects_root)
        get_settings.cache_clear()
        dispose_database_engines()
        init_database(f"sqlite:///{self.db_path}")

        app = create_app()
        self.client = TestClient(app)
        self.schema_version = CURRENT_SCHEMA_VERSION

    def tearDown(self) -> None:
        from app.db.base import dispose_database_engines
        dispose_database_engines()
        self.tmp_dir.cleanup()

    def test_api_templates_definition_validation_idempotency_and_monitoring(self) -> None:
        # 1. Templates endpoint
        r_tpl = self.client.get("/api/v1/workflows/templates")
        self.assertEqual(r_tpl.status_code, 200)
        tpls = r_tpl.json()["data"]
        self.assertGreaterEqual(len(tpls), 7)

        # 2. Create a test project
        r_proj = self.client.post(
            "/api/v1/projects",
            json={
                "project_name": "Phase 11 Orchestration Test",
                "youtube_channel": "TestChannel",
                "production_mode": "ai_cinematic",
                "resolution": "1080p",
                "duration": 3,
            },
        )
        self.assertEqual(r_proj.status_code, 201, r_proj.text)
        project_id = r_proj.json()["data"]["project_id"]

        # 3. Validate partial workflow cleanly fails when script missing, passes when script_only selected
        r_val_fail = self.client.post(
            f"/api/v1/projects/{project_id}/workflows/validate",
            json={"template_key": "voice_only"},
        )
        self.assertEqual(r_val_fail.status_code, 200)
        self.assertFalse(r_val_fail.json()["data"]["valid"])

        r_val_ok = self.client.post(
            f"/api/v1/projects/{project_id}/workflows/validate",
            json={"template_key": "complete_production"},
        )
        self.assertEqual(r_val_ok.status_code, 200)
        self.assertTrue(r_val_ok.json()["data"]["valid"])

        # 4. Save reusable definition & duplicate
        r_def = self.client.post(
            "/api/v1/workflows/definitions",
            json={
                "project_id": project_id,
                "name": "Custom Script + Audio",
                "template_key": "complete_production",
                "enabled_stages": ["script", "voice"],
                "max_parallel_tasks": 2,
            },
        )
        self.assertEqual(r_def.status_code, 200)
        def_id = r_def.json()["data"]["definition_id"]

        r_dup = self.client.post(f"/api/v1/workflows/definitions/{def_id}/duplicate")
        self.assertEqual(r_dup.status_code, 200)

        # 5. Monitoring overview & resources
        r_ov = self.client.get("/api/v1/workflows/monitoring/overview")
        self.assertEqual(r_ov.status_code, 200)
        r_res = self.client.get("/api/v1/workflows/monitoring/resources")
        self.assertEqual(r_res.status_code, 200)
        self.assertEqual(len(r_res.json()["data"]["agents"]), 6)

    def test_startup_recovery_and_idempotent_workflow_creation(self) -> None:
        from app.core.config import get_settings
        from app.db.base import get_session_factory
        from app.db.models import WorkflowExecutionModel, WorkflowStageExecutionModel
        from app.schemas.workflow import WorkflowStartRequest
        from app.services.recovery_service import RecoveryService
        from app.services.workflow_service import WorkflowService
        from app.services.checkpoint_service import resolve_project_storage

        r_proj = self.client.post(
            "/api/v1/projects",
            json={
                "project_name": "Recovery Test Documentary",
                "youtube_channel": "TestChannel",
                "production_mode": "ai_video",
                "resolution": "1080p",
                "duration": 2,
            },
        )
        project_id = r_proj.json()["data"]["project_id"]

        settings = get_settings()
        db = get_session_factory(settings.database_url)()
        try:
            svc = WorkflowService(db, settings)
            wf1 = svc.start_workflow(
                project_id,
                WorkflowStartRequest(template_key="complete_production", idempotency_key="idem-1"),
                spawn_background=False,
            )
            wf2 = svc.start_workflow(
                project_id,
                WorkflowStartRequest(template_key="complete_production", idempotency_key="idem-1"),
                spawn_background=False,
            )
            self.assertEqual(wf1.workflow_id, wf2.workflow_id)

            # Simulate mid-flight execution crash with completed script + running voice
            wf_row = db.get(WorkflowExecutionModel, wf1.workflow_id)
            wf_row.status = "RUNNING"
            for st in db.query(WorkflowStageExecutionModel).filter_by(workflow_id=wf1.workflow_id).all():
                if st.stage_type == "script":
                    st.status = "COMPLETED"
                    st.progress_percent = 100.0
                elif st.stage_type == "voice":
                    st.status = "RUNNING"
            db.commit()

            rec = RecoveryService(db, resolve_project_storage(settings), settings)
            count = rec.run_startup_recovery()
            self.assertGreaterEqual(count, 1)
            db.expire_all()
            wf_after = db.get(WorkflowExecutionModel, wf1.workflow_id)
            self.assertEqual(wf_after.status, "RECOVERING")
            triage = svc.get_recovery_triage(wf1.workflow_id)
            self.assertEqual(triage.preserved_completed_stages, ["script"])
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
