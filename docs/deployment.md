# DocuStudio_AI — Deployment Guide (v1.0.0)

## 1. Deployment Topologies

DocuStudio_AI supports three clean deployment modes:
1. **Docker Compose (Self-Hosted Workstation / VPS)** — runs both FastAPI backend (with FFmpeg) and Next.js frontend with persistent named volumes.
2. **Split Cloud + Ephemeral GPU (Vercel Frontend + Colab/Kaggle/VPS Backend)** — permanent Next.js control plane on Vercel connected to a tunneled/hosted FastAPI backend + remote GPU worker.
3. **Local Workstation** — Python `.venv` + Node.js running via `scripts/start_backend.sh` and `scripts/start_frontend.sh`.

---

## 2. Docker Compose Production Deployment

1. Prepare a `.env` file in the repository root (never commit `.env`):
```bash
cp .env.example .env
```
Set strong secrets and strict origins:
```env
ENVIRONMENT=production
CORS_ORIGINS=https://studio.yourdomain.com
NEXT_PUBLIC_API_BASE_URL=https://api.yourdomain.com
TOKEN_PEPPER=<generate-64-hex-chars>
YOUTUBE_TOKEN_ENCRYPTION_KEY=<generate-64-hex-chars>
```

2. Build and launch services:
```bash
docker compose up --build -d
```

3. Verify service health and readiness:
```bash
curl -fsS http://localhost:8000/health
curl -fsS http://localhost:8000/api/v1/system/config-status
curl -fsS http://localhost:8000/api/v1/system/migrations
```

Persistent state is stored inside Docker volumes:
- `docustudio_data` -> `/app/data` (SQLite DB `docustudio.db`, project asset workspaces, runtime state, snapshot backups)
- `docustudio_model_cache` -> `/app/model_cache` (downloaded Hugging Face model weights)

---

## 3. Vercel Frontend + Remote Backend Topology

1. Deploy `frontend/` to Vercel with:
   - Root Directory: `frontend`
   - Build Command: `npm run build`
   - Environment Variable: `NEXT_PUBLIC_API_BASE_URL=https://<your-backend-origin>`
2. Deploy `backend/` behind HTTPS (e.g., Nginx/Caddy reverse proxy or Cloud Run/VM with persistent disk for `/app/data`) with:
   - `CORS_ORIGINS=https://<your-vercel-domain>`
   - `YOUTUBE_FRONTEND_CALLBACK_URL=https://<your-vercel-domain>`
   - `YOUTUBE_REDIRECT_URI=https://<your-backend-origin>/api/v1/youtube/oauth/callback`
3. Note on Single-Tenant Access Control: Put control-plane routes behind reverse-proxy authentication / VPN / IP allowlist if exposing the backend over the public internet.

---

## 4. Option 1: All-in-One Kaggle Engine + Lightweight Windows `.exe` (4 GB RAM Friendly)

1. Push the repository to GitHub; `.github/workflows/build-windows.yml` builds Windows installers (`DocuStudio_AI-*-Setup.exe` and `DocuStudio_AI-*-Portable.exe`) on `windows-latest` and uploads them as GitHub Actions Artifacts (and GitHub Releases on `v*` tags).
2. Install/run the `.exe` on your laptop (runs only the standalone Next.js UI + Local Vault Sync in ~200 MB RAM).
3. Open `notebooks/DocuStudio_Kaggle_AllInOne.ipynb` on Kaggle with **GPU** and **Internet ON**, and run all cells.
4. Copy the printed `https://....trycloudflare.com` URL and paste it into the Desktop `.exe` **Connect URL** bar (or `/settings`).
5. Completed scripts, audio, thumbnails, final MP4 renders, and `.tar.gz` database snapshots automatically sync to `Documents/DocuStudio_Projects/`, and can be restored to a fresh Kaggle session in one click.

## 5. Worker-Only GPU Runtime Setup (Google Colab / Kaggle)

1. Open `notebooks/DocuStudio_Colab.ipynb` or `notebooks/DocuStudio_Kaggle.ipynb`.
2. In the DocuStudio UI (`/runtime`), click **Generate Pairing Token**.
3. Paste the backend URL and short-lived one-time pairing token (`ds_pair_...`) into the notebook worker cell.
4. The worker pairs over `/api/v1/runtime/connect`, receives a short-lived Bearer session token (`ds_sess_...`), probes real CUDA/VRAM hardware, syncs local model cache state, and begins polling tasks.
