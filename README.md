# DocuStudio_AI (v1.0.0)

**DocuStudio_AI** is a modular, checkpoint-recoverable, multi-agent AI documentary production platform combining a permanent Next.js 15 / React 19 studio control plane, a FastAPI + SQLAlchemy + SQLite backend, six specialized production agents, an orchestrated DAG workflow engine, and authenticated remote GPU workers for Google Colab and Kaggle.

---

## Core Architecture

1. **Permanent Control Plane (`frontend/`)**: Next.js 15 App Router, React 19, TypeScript, and Tailwind CSS providing Dashboard, Projects, Project Creation Wizard, Script Studio, Voice Studio, Visual Studio, Multi-Track Video Editor, Thumbnail Designer Studio, YouTube Publishing Studio, Agent Pipeline Inspector, GPU Runtime Pairing, AI Model Manager, Workflow Orchestrator & Live Monitoring, and Settings.
2. **Backend Service & Persistence (`backend/` & `storage/`)**: FastAPI, Pydantic v2, SQLAlchemy 2.x, and SQLite (WAL mode + `PRAGMA foreign_keys=ON`) with ordered migrations (`0001_phase1_foundation` through `0008_phase12_production_integration`), atomic JSON + SQLite checkpoints, SHA-256 asset verification, orphan-safe storage cleanup, and online SQLite + project workspace snapshot backups.
3. **Six-Stage Specialized Agent Pipeline (`agents/`)**:
   - **Script Agent** (`script_agent`): Structured documentary narration generation, versioning, section regeneration, and approval gates.
   - **Voice Agent** (`voice_agent`): TTS voice synthesis (Bark, Coqui XTTS-v2, HF pipelines), real FFprobe duration validation, and master/section audio assembly.
   - **Visual Agent** (`visual_generation_agent`): Scene planning from approved scripts, strict Image-to-Video vs Text-to-Video model routing, fallback deduplication, FFprobe validation, and Phase 9 handoff manifests.
   - **Video Editor Agent** (`video_editor_agent`): Multi-track timeline assembly, transitions, text overlays, SRT/VTT/ASS subtitle timing, audio ducking/mixing, immutable timeline snapshots, and real FFmpeg YouTube MP4 rendering.
   - **Thumbnail Agent** (`thumbnail_agent`): Video keyframe analysis, FFmpeg-backed layered thumbnail composition (PNG/JPEG), custom image/logo upload, version history, and 16:9 YouTube validation.
   - **YouTube Uploader Agent** (`youtube_uploader_agent`): Google OAuth 2.0 CSRF state flow, AES-256-GCM encrypted token storage, grounded metadata/chapter generation, two-step confirmation publish safeguards, and chunked resumable YouTube Data API v3 upload.
4. **Central Workflow Orchestrator (`agents/workflow_orchestrator/`)**: DAG validation with cycle detection, single-GPU non-pooled VRAM scheduling, bounded retries, explicit approval gates, pause/resume/cancel, startup crash recovery, and audit timeline logging.
5. **Ephemeral GPU Runtime Worker (`runtime_worker/`, `model_manager/`, `notebooks/`)**: Authenticated Bearer-token pairing, SSRF-protected tunnel checks, hardware/VRAM inspection (`nvidia-smi`), and Hugging Face model caching (`Qwen2.5`, `XTTS-v2`, `FLUX`, `SVD`, `LTX`, `Wan2.1`).

---

## Quick Start (Local Development)

### Prerequisites
- Python **3.11+**
- Node.js **20+** / npm **10+**
- `ffmpeg` and `ffprobe` on system `PATH`

### 1. Backend Setup
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt -e ".[dev]"
cp .env.example backend/.env
./scripts/start_backend.sh
```
Backend health & interactive docs:
- `http://localhost:8000/health`
- `http://localhost:8000/docs`

### 2. Frontend Setup
```bash
cd frontend
npm install
cp .env.example .env.local
cd ..
./scripts/start_frontend.sh
```
Studio UI: `http://localhost:3000`

### 3. Option 1: Lightweight Windows `.exe` + All-in-One Kaggle (4 GB RAM Laptop)
- Run `notebooks/DocuStudio_Kaggle_AllInOne.ipynb` on Kaggle (GPU + Internet ON) to start the Backend, SQLite, FFmpeg, Cloudflare tunnel, and Auto-Paired GPU Worker.
- Push to GitHub to automatically build `DocuStudio_AI-*-Setup.exe` and `DocuStudio_AI-*-Portable.exe` via `.github/workflows/build-windows.yml`.
- Paste the Kaggle tunnel URL into the Desktop app's **Connect URL** bar; scripts, audio, thumbnails, final MP4 renders, and verified `.tar.gz` snapshots auto-sync into `Documents/DocuStudio_Projects/`.

### 4. Docker Compose (Backend + Frontend)
```bash
cp .env.example .env
docker compose up --build -d
```

### 5. Verification Suite
```bash
./scripts/verify_system.sh
```

---

## Documentation Index

- [System Architecture](docs/architecture.md)
- [Installation Guide](docs/installation.md)
- [Deployment Guide](docs/deployment.md)
- [API Contracts](docs/api-contracts.md)
- [Security Audit & Hardening](docs/security-audit.md)
- [Backup & Restore Runbook](docs/backup-and-restore.md)
- [Troubleshooting Guide](docs/troubleshooting.md)
- [Release Notes (v1.0.0)](docs/release-notes.md)
