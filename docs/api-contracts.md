# DocuStudio_AI — API Contracts (Phase 1)

All TypeScript types in `frontend/types/api.ts` are kept strictly aligned with the Python Pydantic v2 schemas in `backend/app/schemas/`.

## 1. Phase 1 Endpoints

### `GET /health`
Returns service liveness metadata.

Response (`HealthResponse`):
```json
{
  "status": "healthy",
  "service": "DocuStudio_AI Backend",
  "version": "0.1.0-phase1",
  "phase": "Phase 1 — Foundation",
  "environment": "development",
  "timestamp": "2026-11-25T12:00:00Z"
}
```

### `GET /api/v1/system/info`
Returns backend environment metadata, supported production modes, and registered agent IDs wrapped in `ApiResponse<SystemInfoResponse>`.

### `GET /api/v1/runtime/status`
Returns the current compute bridge state wrapped in `ApiResponse<RuntimeStatus>`.
In Phase 1, this endpoint reports `connection_state: "disconnected"`, `connected: false`, and `gpu: null`.

## 2. Error Envelope (`ErrorResponse`)

Centralized exception handlers in `backend/app/core/exceptions.py` return:
```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed.",
    "field": null
  },
  "details": [],
  "path": "/api/v1/...",
  "timestamp": "2026-11-25T12:00:00Z"
}
```

## 3. Shared Domain Contracts

- **ProductionMode**: `"ai_video" | "ai_cinematic" | "stock_video" | "hybrid"`
- **AspectRatio**: `"16:9" | "9:16"`
- **ProjectConfig**: Includes `production_mode` and `mode_locked: true` (validated to reject unlocked modes).
- **Project**: Canonical project descriptor (`id`, `title`, `topic`, `description`, `status`, `config`, `current_stage`, `storage_path`, `created_at`, `updated_at`).
- **RuntimeStatus**: `connection_state`, `provider`, `connected`, `runtime_url_configured`, `gpu`, `message`, `checked_at`.
- **AgentStatus**: `agent_id`, `name`, `stage_order`, `description`, `state`, `implemented`, `requires_gpu`, `planned_phase`, `capabilities`, `last_run_at`, `error_message`.

## 4. Phase 4 Runtime Pairing & Worker Session Endpoints

- `POST /api/v1/runtime/pair` — Generates a short-lived single-use pairing token (`pairing_token` displayed once; stored hashed only).
- `POST /api/v1/runtime/connect` — Exchanges a valid pairing token and initial `WorkerHardwareInfo` snapshot for a short-lived `session_id` and Bearer `session_token`.
- `POST /api/v1/runtime/heartbeat` — Requires `Authorization: Bearer <session_token>`; records live multi-GPU/RAM telemetry and refreshes `last_heartbeat`.
- `POST /api/v1/runtime/disconnect` — Requires `Authorization: Bearer <session_token>`; marks the worker session `disconnected` cleanly and triggers Phase 5 recovery preservation for active jobs.
- `POST /api/v1/runtime/revoke` — Studio control-plane endpoint immediately revoking one or all active sessions (`status: "revoked"`) and preserving active work for recovery.
- `GET /api/v1/runtime/status` — Returns aggregated multi-GPU telemetry, 8-state connection status (`not_connected`, `waiting_for_pairing`, `connecting`, `connected`, `reconnecting`, `disconnected`, `revoked`, `expired`), and active/recent session summaries (never exposes credentials).

## 5. Phase 5 Persistent Project Storage, Asset & Recovery Endpoints

- `GET /api/v1/projects/storage/summary` — Aggregate storage provider status, project count, asset count, checkpoint count, and disk usage bytes.
- `POST /api/v1/projects` — Creates a persistent SQLite project, initializes the 8 canonical production stages (`1. Research` .. `8. Export`), creates `data/projects/{project_id}/` directories and `project.json`, locks `production_mode`, and saves an initial checkpoint if enabled.
- `GET /api/v1/projects` — Paginated project listing with `search`, `status`, `production_mode`, `limit`, and `offset` query parameters.
- `GET /api/v1/projects/{project_id}` — Complete project detail including metadata, 8 stages, checksum-verified assets, execution history, checkpoint history, and recovery plan.
- `PATCH /api/v1/projects/{project_id}` — Updates editable project metadata; rejects attempts to unlock or alter `production_mode` (`400 PRODUCTION_MODE_LOCKED`).
- `DELETE /api/v1/projects/{project_id}` — Transactionally removes the SQLite project graph (cascading stages, jobs, assets, checkpoints) and cleans up the project workspace safely.
- `GET /api/v1/projects/{project_id}/assets` — Lists stored assets with disk existence and SHA-256 checksum validation status.
- `POST /api/v1/projects/{project_id}/assets` — Multipart upload storing validated asset types into structured subdirectories with unique filenames and SHA-256 checksums.
- `DELETE /api/v1/projects/{project_id}/assets/{asset_id}` — Deletes an asset record from SQLite and disk storage.
- `GET /api/v1/projects/{project_id}/history` — Returns `ProductionJob` execution history and stage records.
- `GET /api/v1/projects/{project_id}/progress` — Returns stage completion progress, latest valid checkpoint, and recovery diagnostics.
- `GET /api/v1/projects/{project_id}/checkpoints` — Lists saved checkpoints with integrity validation flags.
- `POST /api/v1/projects/{project_id}/checkpoints` — Writes an atomic checkpoint JSON snapshot and records it in SQLite without overwriting earlier checkpoints.
- `POST /api/v1/projects/{project_id}/checkpoints/{checkpoint_id}/restore` — Restores configuration and completed stage markers from a validated checkpoint without repeating completed stages.
- `POST /api/v1/projects/{project_id}/resume` — Restores the latest valid (or specified) checkpoint, creates a `checkpoint_recovery` job queued at the next incomplete stage, and updates project status.

## 6. Phase 6 GPU Resource Management & AI Model Manager Endpoints

- `GET /api/v1/models` — Lists curated + custom AI models with live per-GPU compatibility verdicts, cache status, and loaded instance status (`category` & `search` query params).
- `GET /api/v1/models/{model_id}` — Detailed model specification, compatibility report, cache metadata, and loaded instance state.
- `POST /api/v1/models/register` — Registers a custom Hugging Face model (`owner/repo` strictly validated; rejects URLs/path traversal).
- `DELETE /api/v1/models/{model_id}` — Deletes a user-registered custom model entry.
- `GET /api/v1/models/{model_id}/compatibility` — Evaluates independent per-GPU VRAM, system RAM, disk space, compute capability, precision/quantization, and dependency compatibility.
- `POST /api/v1/models/{model_id}/download` — Queues or executes a resumable Hugging Face weight download on the active GPU worker (never downloading remote worker models onto the backend host).
- `GET /api/v1/models/operations` / `GET /api/v1/models/operations/{operation_id}` / `POST /api/v1/models/operations/{operation_id}/cancel` — Inspects or cancels active model operations.
- `POST /api/v1/models/{model_id}/load` / `/unload` / `/reload` — Allocates/releases independent per-GPU VRAM reservations and manages model residency on the active worker.
- `GET /api/v1/models/{model_id}/health` — Checks loaded model instance health, GPU availability, and cache completeness.
- `GET /api/v1/gpu/devices` / `GET /api/v1/gpu/resources` / `POST /api/v1/gpu/refresh` — Inspects individual GPU devices (UUID, compute capability, utilization, independent VRAM, reserved vs free VRAM) and loaded model bindings.
- `GET /api/v1/model-cache` / `DELETE /api/v1/model-cache/{model_id}` — Inspects cached weights, storage persistence type (`persistent` vs `temporary_session`), SHA-256 checksum status, and deletes cached models.
- `GET /api/v1/models/fallback` / `POST /api/v1/models/fallback` / `POST /api/v1/models/fallback/{task_key}/resolve` — Manages ordered per-category fallback chains without executing AI generation pipelines.
- `GET /api/v1/models/worker/operations/pending` / `POST /api/v1/models/worker/operations/{operation_id}/report` / `POST /api/v1/models/worker/state` — Worker-authenticated (`Authorization: Bearer <session_token>`) endpoints for outbound Colab/Kaggle/Local model operations.

## 7. Phase 7 Script & Voice Generation Endpoints

- `GET /api/v1/agents` — Lists all six registered DocuStudio_AI agents with live `implemented` flags, active task state, `last_run_at`, and `error_message`.
- `GET /api/v1/agents/tasks/{task_id}` / `POST /api/v1/agents/tasks/{task_id}/cancel` — Polls or requests cancellation for a dispatched Script or Voice worker task.
- `GET /api/v1/agents/worker/tasks/pending` / `POST /api/v1/agents/worker/tasks/{task_id}/upload-audio` / `POST /api/v1/agents/worker/tasks/{task_id}/report` — Worker-authenticated (`Authorization: Bearer <session_token>`) endpoints for allowlisted `script_generate`, `script_regenerate_section`, `voice_preview`, `voice_generate`, and `audio_process` tasks.
- `GET /api/v1/projects/{project_id}/assets/{asset_id}/download` — Streams/downloads a project asset after verifying project ownership, path confinement, disk presence, and SHA-256 checksum integrity.
- `POST /api/v1/projects/{project_id}/scripts/generate` — Generates a structured documentary script (`introduction`, ordered `sections`, `conclusion`) using the active runtime and a compatible `text_llm` model or fallback chain.
- `GET /api/v1/projects/{project_id}/scripts` / `GET /api/v1/projects/{project_id}/scripts/{script_id}` — Lists project scripts with extensible format/tone/writing-style presets or retrieves full script details.
- `PATCH /api/v1/projects/{project_id}/scripts/{script_id}` — Edits title, introduction, sections, or conclusion while recording an immutable `ScriptVersion` snapshot.
- `POST /api/v1/projects/{project_id}/scripts/{script_id}/regenerate` / `POST /api/v1/projects/{project_id}/scripts/{script_id}/sections/{section_id}/regenerate` — Regenerates the complete script or an individual section without overwriting earlier versions.
- `GET /api/v1/projects/{project_id}/scripts/{script_id}/versions` / `POST /api/v1/projects/{project_id}/scripts/{script_id}/versions/{version_number}/restore` — Lists immutable script versions or restores a previous version cleanly.
- `POST /api/v1/projects/{project_id}/scripts/{script_id}/approve` — Approves a validated script for voice generation and records a persistent recovery checkpoint.
- `GET /api/v1/voice/models` / `GET /api/v1/voice/models/{model_id}/voices` — Discovers registered/installed TTS models (`coqui-xtts-v2`, `suno-bark-small`, custom `text_to_speech`), per-GPU compatibility, exact capability flags (`supports_pitch`, `supports_speed`, `supports_gender_selection`, `supports_preview`, `mp3_export_available`), and voices.
- `POST /api/v1/projects/{project_id}/voice/preview` — Synthesizes a short validated preview audio clip without generating a full script.
- `POST /api/v1/projects/{project_id}/voice/generate` / `POST /api/v1/projects/{project_id}/voice/sections/generate` — Runs narration synthesis (`full_script`, `section_by_section`, `batch_combined`) for an approved script, validating every generated audio file before completion.
- `GET /api/v1/projects/{project_id}/voice/jobs/{voice_job_id}` / `POST .../sections/{section_id}/retry` / `POST .../cancel` — Inspects real-time section progress, retries only failed sections without regenerating completed tracks, or cancels active voice jobs.
- `GET /api/v1/projects/{project_id}/voice/audio` / `GET /api/v1/projects/{project_id}/voice/audio/{audio_asset_id}` — Lists or inspects validated audio assets and format metadata.
- `POST /api/v1/projects/{project_id}/audio/combine` / `/normalize` / `/trim-silence` / `/export` — Non-destructive audio post-processing creating new derived `AudioAsset` records referencing `source_audio_asset_id`.

## 8. Phase 8 Visual Agent & AI Video Generation Endpoints

- `GET /api/v1/visual/models` / `GET /api/v1/visual/models/{model_id}/capabilities` — Discovers registered image (`sdxl-base-1.0`, `flux-1-schnell`), I2V (`ltx-video`, `svd-xt-img2vid`), and T2V (`ltx-video`, `wan2.1-t2v-1.3b`) models with live per-GPU compatibility, mode filters (`image` | `i2v` | `t2v`), supported resolutions, fps, duration bounds, and parameter capability flags.
- `POST /api/v1/projects/{project_id}/visual/scenes/plan` — Breaks an approved script into ordered documentary scenes with duration estimates, visual direction, and prompts.
- `GET /api/v1/projects/{project_id}/visual/scenes` / `GET .../scenes/{scene_id}` — Lists scenes or retrieves detailed prompt versions, reference images, and generated clips for one scene.
- `PUT /api/v1/projects/{project_id}/visual/scenes/{scene_id}` / `POST .../split` / `POST .../merge` / `POST .../reorder` / `POST .../regenerate-prompt` / `POST .../approve` — Edits scene direction & prompts (recording `ScenePromptVersion`), splits/merges/reorders scenes, regenerates prompts, or approves the scene plan (Stage 4 checkpoint).
- `POST /api/v1/projects/{project_id}/visual/scenes/{scene_id}/image/generate` / `/image/upload` / `GET .../images` / `POST .../image/retry` — Generates reference images on GPU worker/local host or uploads validated user reference images (`is_user_upload = true`) without overwriting history.
- `POST /api/v1/projects/{project_id}/visual/scenes/{scene_id}/video/image-to-video` / `/video/text-to-video` / `/generate` / `/retry` — Generates & ffprobe/ffmpeg-validates I2V or T2V clips per scene.
- `POST /api/v1/projects/{project_id}/visual/generate-all` / `GET .../visual/jobs/{job_id}` / `POST .../visual/jobs/{job_id}/cancel` — Sequential/batch project clip generation, progress polling, and cooperative cancellation.
- `GET .../scenes/{scene_id}/attempts` / `GET .../visual/assets` / `POST .../select-clip` / `POST .../assets/{asset_id}/validate` / `GET .../fallback-history` / `PUT .../fallback-config` — Inspects attempt & fallback provenance, switches preferred clips, validates media files, and configures fallback chains.
- `GET /api/v1/projects/{project_id}/visual/manifest` — Returns the Phase 9 handoff manifest combining ordered scenes, validated video clips, reference images, checksums, durations, and script/audio links.
- `POST /api/v1/agents/worker/tasks/{task_id}/upload-image` / `POST .../upload-video` — Worker-authenticated endpoints validating & persisting worker-rendered reference images and video clips.

## 9. Phase 9 Video Editor Agent & Video Assembly Engine Endpoints

- `GET /api/v1/editor/catalog` — Probes live host `ffmpeg`/`ffprobe` binary capabilities, default system font availability, supported FFmpeg `xfade` transition catalog, YouTube export profiles (`youtube_landscape_1080p`, `youtube_landscape_720p`, `youtube_shorts_1080p`, `square_1080p`), quality presets, subtitle modes, and fit modes.
- `GET /api/v1/projects/{project_id}/editor/workspace` — Returns the complete Video Editor Studio workspace (persisted `EditorTimeline`, capability catalog, project media library, render jobs, validated `RenderAsset` exports, audio preview, and Phase 10 handoff summary).
- `POST /api/v1/projects/{project_id}/editor/timeline/build` — Assembles a synchronized multi-track timeline (`video`, `narration`, `music`, `sfx`, `text_overlay`, `subtitles`) from Phase 8 validated scene clips/images and Phase 7 narration audio with non-destructive duration & narration-sync diagnostics.
- `GET /api/v1/projects/{project_id}/editor/timeline` / `PATCH /api/v1/projects/{project_id}/editor/timeline` — Retrieves or updates timeline settings (name, width, height, FPS, aspect ratio, subtitle mode).
- `POST /api/v1/projects/{project_id}/editor/timeline/versions` / `POST .../undo` / `POST .../versions/{version_number}/restore` — Saves immutable timeline snapshots, reverts to the previous version, or restores a specific checkpoint version.
- `PATCH /api/v1/projects/{project_id}/editor/tracks/{track_id}` — Updates per-track `muted`, `visible`, `locked`, `volume`, and `name`.
- `POST /api/v1/projects/{project_id}/editor/clips` / `PATCH .../clips/{clip_id}` / `POST .../clips/{clip_id}/split` / `POST .../clips/{clip_id}/duplicate` / `DELETE .../clips/{clip_id}` — Non-destructive multi-track clip insertion, trim/reorder/speed/fit/effect editing (`brightness`, `contrast`, `saturation`, `blur`, `sharpen`, `vignette`, fades), splitting, duplication, and deletion with primary-track ripple reflow.
- `PUT /api/v1/projects/{project_id}/editor/transitions` — Configures and validates boundary transitions (`cut`, `crossfade`, `dissolve`, `dip_to_black`, `wipe`, `slide`, etc.) strictly between adjacent video clips.
- `PUT /api/v1/projects/{project_id}/editor/audio-mix` / `POST .../audio/upload` / `POST .../audio/preview-mix` — Updates master/narration/music/SFX gains, sidechain ducking, and `-14 LUFS` loudness normalization; uploads BGM/SFX audio with `ffprobe` validation; or renders a playable stereo mixed audio preview.
- `POST /api/v1/projects/{project_id}/editor/subtitles/upload` / `POST .../subtitles/generate` / `PUT .../subtitles` — Parses SRT/WebVTT subtitles, generates explicitly tagged `estimated_from_script` subtitle cues, or edits cues and subtitle render mode (`none`, `soft_subtitles`, `hard_burn_in`).
- `POST /api/v1/projects/{project_id}/editor/overlays` / `PATCH .../overlays/{overlay_id}` / `DELETE .../overlays/{overlay_id}` — Creates, edits, and deletes timed `drawtext` title/lower-third overlays.
- `POST /api/v1/projects/{project_id}/editor/render` / `GET .../render/{render_job_id}` / `POST .../render/{render_job_id}/cancel` / `POST .../render/{render_job_id}/retry` — Queues/executes real FFmpeg video assembly (`local` or `worker`), enforces per-project active render concurrency lock (`409`), streams progress/warnings/logs, supports process-terminating cancellation, validates H.264/AAC MP4 exports via `ffprobe`, preserves older renders, and populates Phase 10 handoff metadata.
- `POST /api/v1/projects/{project_id}/editor/renders/{render_asset_id}/extract-frame` — Phase 10 hook extracting a validated PNG keyframe from a completed render asset.
- `POST /api/v1/agents/worker/tasks/{task_id}/upload-render` — Worker-authenticated endpoint validating and storing worker-rendered master MP4 files.

## 10. Phase 10 Thumbnail Designer & YouTube Content & Publishing Endpoints

- `GET /api/v1/projects/{project_id}/thumbnails/workspace` — Returns thumbnail style presets, host-available fonts, generated/uploaded thumbnail designs, approved thumbnail ID, candidate background assets (keyframes/scene images), and latest video analysis report.
- `POST /api/v1/projects/{project_id}/thumbnails/analyze-video` — Probes rendered project video metadata and extracts candidate PNG keyframes via FFmpeg (`analysis_mode: "metadata_and_keyframes"` or `"vision_model"`, with explicit `analysis_disclosure`).
- `POST /api/v1/projects/{project_id}/thumbnails/generate` — Generates 1–5 layered thumbnail concepts (`composition_spec` keeping AI/keyframe base images cleanly separated from text, gradient scrim, crop, and logo layers) and exports initial PNG/JPEG images.
- `PUT /api/v1/projects/{project_id}/thumbnails/{thumbnail_id}` — Updates separated composition layers without overwriting AI background images, records an immutable `ThumbnailVersion` snapshot, and re-composes the output image via FFmpeg.
- `POST /api/v1/projects/{project_id}/thumbnails/upload` — Uploads user-supplied background artwork (`role="user_upload"`) or channel logo PNG/JPEG/WEBP overlays (`role="logo"`) with magic-byte validation.
- `POST /api/v1/projects/{project_id}/thumbnails/{thumbnail_id}/duplicate` / `/versions/{version_number}/restore` / `DELETE .../{thumbnail_id}` — Clones variants, restores immutable layer snapshots, or removes a thumbnail design cleanly.
- `POST /api/v1/projects/{project_id}/thumbnails/{thumbnail_id}/export` / `POST .../{thumbnail_id}/approve` — Exports validated PNG/JPEG thumbnails checking dimensions (`>= 640px`), YouTube Creator Studio `2 MB` target warning vs `50 MB` API max, or approves the active project thumbnail and records a persistent recovery checkpoint.
- `GET /api/v1/youtube/oauth/status` / `POST /api/v1/youtube/oauth/start` / `GET /api/v1/youtube/oauth/callback` / `DELETE /api/v1/youtube/accounts/{connection_id}` — Backend-only Google OAuth 2.0 flow returning honest `setup_required` instructions when credentials are absent, CSRF `state` validation, encrypted token storage at rest, zero plaintext token/secret responses, and revocation/disconnect.
- `GET /api/v1/youtube/accounts` / `GET /api/v1/youtube/playlists` — Lists connected YouTube channels (safe public fields + `has_refresh_token` only) and channel playlists via YouTube Data API v3.
- `GET /api/v1/projects/{project_id}/youtube/metadata` / `POST .../metadata/generate` / `PUT .../metadata` / `POST .../metadata/versions/{version_number}/restore` — Generates and edits grounded documentary YouTube titles, descriptions, tags, hashtags, official category IDs, chapters (`rendered_timeline` vs `script_estimated`), and validation checklists enforcing official YouTube limits (`100` / `5000` / `500` chars).
- `POST /api/v1/projects/{project_id}/youtube/publish/prepare` / `POST .../publish/confirm` — Requires explicit two-step review and matching `confirmation_digest` + `confirmed_by_user: true` (default `privacy_status: "private"`) before creating a resumable upload job (`videos.insert`, `thumbnails.set`, `playlistItems.insert`).
- `GET /api/v1/youtube/publish/jobs/{upload_job_id}` / `POST .../retry` / `POST .../thumbnail/retry` / `GET /api/v1/projects/{project_id}/youtube/publish/history` — Tracks chunked resumable upload progress, preserves `youtube_video_id` across partial thumbnail failures, retries safely, and returns project publish audit records.

## Phase 11 — Workflow Orchestration & Monitoring Endpoints

- `GET /api/v1/workflows/templates` — Lists built-in workflow presets (`complete_production`, `script_only`, `voice_only`, `visual_only`, `video_assembly`, `thumbnail_only`, `youtube_metadata_only`).
- `GET /api/v1/workflows/definitions` / `POST /api/v1/workflows/definitions` / `POST .../duplicate` — Lists, saves, versions, and duplicates reusable custom workflow configurations.
- `POST /api/v1/projects/{project_id}/workflows/validate` — Performs dry-run DAG cycle detection, agent registry verification, asset readiness checks, and returns topological execution waves.
- `POST /api/v1/projects/{project_id}/workflows/start` / `GET /api/v1/projects/{project_id}/workflows` — Launches or lists persistent workflow executions (supports `idempotency_key`).
- `GET /api/v1/workflows/executions/{execution_id}` / `/status` / `/stages` / `/events` / `/attempts` / `/recovery-triage` / `/stream` — Inspects full workflow graph, truthful progress provenance (`real` vs `stage_based` vs `indeterminate`), sanitized events, retry history, recovery triage, and SSE live updates.
- `POST /api/v1/workflows/executions/{execution_id}/pause` / `/resume` / `/cancel` / `/retry` — Cooperatively pauses, resumes from checkpoints, cancels, or retries remaining workflow stages.
- `POST /api/v1/workflows/executions/{execution_id}/stages/{stage_id}/retry` / `/skip` — Retries a failed/single stage (blocking duplicate YouTube video uploads) or skips an optional stage.
- `GET /api/v1/workflows/approvals` / `POST .../approvals/{approval_id}/approve|reject|revision` — Explicit human approval gate actions; confirming `youtube_publish` dispatches Phase 10's digest-verified upload confirmation.
- `GET /api/v1/workflows/monitoring/overview` / `/monitoring/resources` — System-wide workflow overview counters, pending approvals queue, non-pooled GPU telemetry, runtime status, and registered agents.



