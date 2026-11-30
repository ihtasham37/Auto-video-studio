# DocuStudio_AI — Troubleshooting Guide (v1.0.0)

## 1. Startup Fails in Production Mode
- **Symptom**: Backend raises `Fatal configuration errors in production` on startup.
- **Cause**: `CORS_ORIGINS` includes `*` wildcard while `ENVIRONMENT=production`, or `STORAGE_LOCAL_PATH` is not writable.
- **Fix**: Set explicit origin URLs (`CORS_ORIGINS=https://studio.example.com`) and verify permissions on `/app/data`.

## 2. `ffmpeg` or `ffprobe` Not Found
- **Symptom**: Voice validation, Video Editor rendering, or Thumbnail keyframe extraction fails with FFmpeg missing errors, or `GET /api/v1/system/config-status` shows `ffmpeg_media_tools: false`.
- **Fix**: Install FFmpeg on the host (`sudo apt-get install ffmpeg` / `brew install ffmpeg`) or run the official `backend/Dockerfile` which includes `ffmpeg`.

## 3. YouTube OAuth Shows `setup_required`
- **Symptom**: `GET /api/v1/youtube/oauth/status` returns `status: "setup_required"`.
- **Cause**: `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET` are not configured in `backend/.env`.
- **Fix**: Create Google Cloud OAuth 2.0 Web Client credentials with YouTube Data API v3 enabled, add `YOUTUBE_REDIRECT_URI` to authorized redirect URIs, set `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and `YOUTUBE_TOKEN_ENCRYPTION_KEY`, and restart the backend.

## 4. GPU Runtime Disconnects Mid-Generation
- **Symptom**: Colab or Kaggle session times out; active jobs show `INTERRUPTED` or workflows enter `RECOVERING`.
- **Fix**: Pair a fresh Colab/Kaggle GPU worker in `/runtime`, then click **Resume From Checkpoint** on the Project or Workflow view. Completed upstream assets and YouTube `resumable_upload_uri` / `youtube_video_id` state are preserved automatically.

## 5. `next build` Fails on `/404` Prerender in Custom Shells
- **Symptom**: Next.js build logs `<Html> should not be imported outside of pages/_document` if `NODE_ENV` was exported as something non-standard by the shell.
- **Fix**: Always run `NODE_ENV=production npm --prefix frontend run build` (handled automatically in `scripts/start_frontend.sh`, `scripts/verify_system.sh`, and `frontend/Dockerfile`).

## 6. Database Schema Out of Date After Pulling Updates
- **Fix**: Restart the FastAPI backend—`init_database()` runs ordered migrations `0001`..`0008` idempotently and reconciles any missing columns without losing existing projects. Inspect status anytime via `GET /api/v1/system/migrations`.
