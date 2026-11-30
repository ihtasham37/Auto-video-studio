# DocuStudio_AI — Phase 10: Thumbnail Designer & YouTube Automation Agent

## 1. Overview

Phase 10 activates the final two registered pipeline agents:

- **Stage 5 — `ThumbnailAgent` (`agents/thumbnail_agent/`)**: Extracts representative keyframes via Phase 9 FFmpeg/FFprobe (`metadata_and_keyframes` or optional `vision_model` mode with explicit disclosure), plans 1–5 layered thumbnail concepts, composes separated layers (background image/keyframe/upload, color adjustments, directional gradient scrim, vignette, independent text layers via `textfile=`, and channel logo overlay) via FFmpeg without regenerating AI artwork on text edits, validates YouTube dimensions/formats/size budgets (`640px+` width, `2 MB` Creator Studio warning vs `50 MB` API ceiling), and tracks immutable `ThumbnailVersion` snapshots.
- **Stage 6 — `YouTubeUploaderAgent` (`agents/youtube_agent/`)**: Generates metadata grounded in project script, scenes, and Phase 9 rendered timeline duration (`rendered_timeline` vs `script_estimated` chapter markers), validates YouTube Data API v3 limits (`100` title chars, `5000` description chars, `500` combined tag chars, `<`/`>` prohibition, `00:00` first chapter warning), manages backend-only Google OAuth 2.0 credentials with encrypted token storage at rest, and executes two-step user-confirmed resumable chunked uploads (`256 KB`-aligned chunks), preserving `youtube_video_id` if thumbnail attachment fails partially.

## 2. Setup Requirements for Live YouTube OAuth & Publishing

Without Google OAuth credentials, `/api/v1/youtube/oauth/status` honestly reports `status: "setup_required"` and returns configuration guidance instead of faking a connected channel.

To enable real YouTube Data API v3 publishing:

1. Create a Google Cloud project and enable **YouTube Data API v3**.
2. Create an **OAuth 2.0 Web Client ID** and configure the Authorized Redirect URI (default: `http://localhost:8000/api/v1/youtube/oauth/callback`).
3. Configure backend environment variables (see `.env.example`):
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `YOUTUBE_REDIRECT_URI` (defaults to `http://localhost:8000/api/v1/youtube/oauth/callback`)
   - `YOUTUBE_TOKEN_ENCRYPTION_KEY` (optional override; falls back to `DOCUSTUDIO_TOKEN_PEPPER` or an auto-generated `0600` local keyfile)
   - `DOCUSTUDIO_FRONTEND_BASE_URL` (optional browser redirect destination after OAuth callback, default `http://localhost:3000`)

## 3. Security & Non-Fabrication Guarantees

- **Zero credential leakage**: OAuth client secrets and access/refresh tokens stay exclusively inside FastAPI backend config and encrypted SQLite columns (`encrypted_access_token`, `encrypted_refresh_token` using HMAC-SHA256-CTR + Encrypt-then-MAC). They are never serialized in Pydantic API responses, logs, or sent to GPU workers (`ALLOWED_AGENT_TASK_TYPES` forbids publishing tasks on workers).
- **Mandatory user confirmation**: `POST /api/v1/projects/{id}/youtube/publish/prepare` computes a single-use `confirmation_digest`; `POST .../publish/confirm` rejects requests unless `confirmed_by_user=True` and the digest matches. Default privacy is `private`.
- **Honest disclosures**: Non-vision thumbnail analysis is explicitly labeled `"metadata_and_keyframes"`; non-rendered script chapter estimates are explicitly labeled `"script_estimated"`.
