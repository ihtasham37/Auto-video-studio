# DocuStudio_AI — Production Architecture (v1.0.0)

## 1. Architectural Principles

DocuStudio_AI is engineered as a **decoupled, checkpoint-recoverable, multi-agent YouTube video production studio**:

1. **Permanent Control Plane (`frontend/` — Next.js 15 / Vercel / Docker)**:
   - Built with Next.js 15 App Router, React 19, TypeScript, and Tailwind CSS.
   - Communicates exclusively over REST (`NEXT_PUBLIC_API_BASE_URL`) with typed client wrappers in `frontend/lib/api.ts`.
   - Never holds OAuth client secrets, Google refresh tokens, or raw Hugging Face credentials.
2. **Backend Orchestration & Persistence (`backend/` & `storage/` — FastAPI + SQLite)**:
   - FastAPI (`backend/main.py`) validates configuration on startup (`app/core/config_validation.py`), executes ordered schema migrations (`0001_phase1_foundation` .. `0008_phase12_production_integration`), reconciles interrupted jobs/workflows via `RecoveryService`, and exposes versioned APIs under `/api/v1`.
   - SQLite runs in **WAL mode** with `PRAGMA foreign_keys=ON` and `synchronous=NORMAL`, paired with atomic filesystem asset storage (`storage/project_storage.py`) enforcing SHA-256 integrity checks and strict path confinement.
3. **Six-Stage Specialized Agent Pipeline (`agents/`)**:
   - Stage 1: `ScriptAgent` (`script_agent`) — Narrative structure, versioned edits, section regeneration, and approval gate.
   - Stage 2: `VoiceAgent` (`voice_agent`) — Narration synthesis, FFprobe validation, normalization, and master audio export.
   - Stage 3: `VisualGenerationAgent` (`visual_generation_agent`) — Scene planning, strict Image-to-Video vs Text-to-Video model capability routing, fallback chains, FFprobe validation, and Phase 9 manifest export.
   - Stage 4: `VideoEditorAgent` (`video_editor_agent`) — Multi-track timeline assembly, transitions, text overlays, subtitles, audio ducking/mixing, immutable snapshots, and FFmpeg MP4 rendering.
   - Stage 5: `ThumbnailAgent` (`thumbnail_agent`) — Keyframe scoring, layered FFmpeg text/image composition, and YouTube compliance validation.
   - Stage 6: `YouTubeUploaderAgent` (`youtube_uploader_agent`) — Google OAuth 2.0 PKCE/CSRF flow, AES-256-GCM encrypted token storage, grounded metadata/chapter markers, explicit confirmation tokens, and resumable YouTube Data API v3 upload.
4. **Central Workflow Orchestrator (`agents/workflow_orchestrator/`)**:
   - Coordinates multi-stage DAG templates (`complete_production`, `script_only`, `voice_only`, `visual_only`, `render_only`, `thumbnail_youtube`, etc.) with topological sorting, cycle rejection, bounded failure retries, non-pooled single-GPU VRAM reservation, human approval gates, and redacted audit events.
5. **Ephemeral Compute Plane (`runtime_worker/` & `model_manager/`)**:
   - Runs inside Google Colab, Kaggle Notebooks, or local GPU hosts, pairing via one-time tokens exchanged for short-lived Bearer session tokens and enforcing non-pooled per-GPU VRAM budgets (`Tesla T4` 16 GB limits respected without false VRAM pooling).
6. **Locked Production Modes**:
   - Every project locks one mode at creation (`ai_video`, `ai_cinematic`, `stock_video`, `hybrid`), preventing unapproved mid-pipeline mode switching across agents.
7. **Operational Resilience (`MaintenanceService` & `RecoveryService`)**:
   - Startup reconciliation transitions stale running jobs/workflows safely into `RECOVERING` / `INTERRUPTED` without losing `youtube_video_id` or `resumable_upload_uri`.
   - `POST /api/v1/system/backups` uses SQLite's native Online Backup API (`sqlite3.Connection.backup`) + SHA-256 `manifest.json` verification for atomic restore.
