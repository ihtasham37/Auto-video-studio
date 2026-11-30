# Phase 11 — Intelligent Workflow Orchestration & Monitoring Engine

## Architecture Overview

Phase 11 introduces a centralized DAG-based workflow orchestrator (`agents/workflow_orchestrator/`) and persistent backend coordinator (`backend/app/services/workflow_service.py`) connecting all six production agents from Phases 1–10:

1. **Script Generation** (`script` -> `script_agent` -> `ScriptService`)
2. **Voice Generation** (`voice` -> `voice_agent` -> `VoiceService`)
3. **Visual Generation** (`visual` -> `visual_generation_agent` -> `VisualService`)
4. **Video Editing & Assembly** (`editor` -> `video_editor_agent` -> `EditorService`)
5. **Thumbnail Design & Export** (`thumbnail` -> `thumbnail_agent` -> `ThumbnailService`)
6. **YouTube Metadata Generation** (`youtube_metadata` -> `youtube_uploader_agent` -> `YouTubeService`)
7. **YouTube Publishing** (`youtube_publish` -> `youtube_uploader_agent` -> `YouTubeService`, optional and strictly gated by explicit human confirmation)

## Built-In Templates

- `complete_production`: Full pipeline (`script` -> parallel `voice` + `visual` -> `editor` -> parallel `thumbnail` + `youtube_metadata` -> optional `youtube_publish`)
- `script_only`
- `voice_only`
- `visual_only`
- `video_assembly`
- `thumbnail_only`
- `youtube_metadata_only`

## State Machines

### Workflow States
`DRAFT` -> `VALIDATING` -> `QUEUED` -> `RUNNING` <-> `WAITING_FOR_APPROVAL` / `PAUSE_REQUESTED` / `PAUSED` / `RECOVERING` -> `COMPLETED` | `FAILED` | `CANCEL_REQUESTED` -> `CANCELLED`.

### Stage States
`PENDING`, `BLOCKED`, `READY`, `QUEUED`, `RUNNING`, `WAITING_FOR_APPROVAL`, `COMPLETED`, `FAILED`, `SKIPPED`, `RETRYING`, `CANCELLED`.

## Safety & Truthfulness Guarantees

- **No Automatic YouTube Publishing**: `youtube_publish` prepares the Phase 10 `YouTubeUploadJobModel` confirmation digest and enters `WAITING_FOR_APPROVAL`. Upload only begins when the user explicitly clicks Approve/Confirm.
- **No Inferred Approval**: Viewing assets never approves a stage; explicit `approve`, `reject`, or `revision` decisions are recorded in `workflow_approvals`.
- **No Duplicate Uploads**: `RetryManager` and `WorkflowService.retry_stage` block re-uploading when an upload job already holds a `youtube_video_id`.
- **Honest Progress Provenance**: Every stage and workflow exposes `progress_source` (`real`, `stage_based`, or `indeterminate`).
- **Non-Pooled GPU Resource Scheduling**: `ExecutionManager.evaluate_resource_allocation` evaluates each GPU device individually and serializes GPU stages when VRAM cannot safely hold parallel GPU tasks.
- **Secret Redaction**: `sanitize_event_data` and `sanitize_text` strip Bearer tokens, OAuth tokens, passwords, and secrets prior to persisting `workflow_events`.
- **Crash & Disconnect Recovery**: `RecoveryService` reconciles interrupted Phase 11 runs on backend startup and runtime disconnects into `RECOVERING` while preserving completed stage checkpoints.
