# DocuStudio_AI — Release Notes (v1.0.0)

**Release Date**: 2026-11-29  
**Release Status**: Phase 12 Final Integration, Testing, Packaging & Deployment

---

## What's Included in v1.0.0

### Phases 1–5 — Studio Foundation, Remote Runtime & Persistent Storage
- Next.js 15 / React 19 / TypeScript Control Plane with glassmorphic studio UI and configurable FastAPI endpoint.
- FastAPI + SQLAlchemy 2.x + SQLite persistence in WAL mode with foreign key enforcement, atomic JSON + SQLite checkpoints, SHA-256 asset integrity verification, and startup crash recovery.
- Authenticated Google Colab / Kaggle GPU worker pairing with SSRF protection, sliding-window rate limiting, and non-pooled per-GPU hardware inspection.

### Phases 6–11 — Full Six-Agent Pipeline & Workflow Orchestrator
- **Model & GPU Resource Manager**: Hugging Face catalog, custom model registration, local cache inspection, precision-aware VRAM estimates, and fallback routing.
- **Script & Voice Agents**: Versioned documentary script generation/approval, Bark/XTTS/HF TTS integration, FFprobe validation, and master/section audio assembly.
- **Visual Agent**: Scene planning, strict Image-to-Video vs Text-to-Video separation, candidate deduplication, and Phase 9 handoff manifests.
- **Video Editor Agent**: Multi-track timeline editor, transitions, timed overlays, SRT/VTT/ASS subtitles, audio ducking/mixing, immutable timeline snapshots, and real FFmpeg MP4 export rendering.
- **Thumbnail Designer & YouTube Publishing Agents**: Video keyframe analysis, FFmpeg layered thumbnail composition/export, Google OAuth 2.0 CSRF flow, AES-256-GCM encrypted tokens, grounded metadata/chapter generation, and confirmation-gated resumable YouTube Data API v3 upload.
- **Workflow Orchestrator & Monitoring**: DAG validation, cycle detection, parallel safe stages (`voice` + `visual`, `thumbnail` + `youtube_metadata`), single-GPU VRAM locking, bounded retries, explicit approval gates, and redacted audit events.

### Phase 12 — Production Integration, Hardening, Packaging & Verification
- **Bug Fixes Found During Cross-Phase Integration**: Fixed `AgentRegistry.list_all()`, `YouTubeUploaderAgent` base init, `EditorService` timeline undo/versioning DB uniqueness, `VoiceService` intro/conclusion section sequencing, `VisualService.get_phase9_manifest` signature & filename field, `VisualModelCapabilitiesResponse.supports_mode()`, and `ThumbnailService.analyze_video` argument mapping.
- **Ordered Schema Migrations (`0001`..`0008`)**: Sequential migration tracking plus automatic missing-column reconciliation for upgrading existing SQLite databases without data loss.
- **Security Hardening**: Upgraded OAuth token encryption to AES-256-GCM (`v2:`) with `v1:` backward compatibility, enforced shared OAuth redirect allowlisting, added automatic secret/token redaction to structured JSON logs, and added safe symlink/traversal-free tar extraction.
- **Operational Maintenance & Packaging**: Added central configuration validation (`/api/v1/system/config-status`), storage health (`/api/v1/system/storage-health`), orphan-safe cleanup (`/api/v1/system/cleanup`), SQLite Online Backup & SHA-256 verified restore (`/api/v1/system/backups`), Dockerfiles, `docker-compose.yml`, and startup/verification scripts.
