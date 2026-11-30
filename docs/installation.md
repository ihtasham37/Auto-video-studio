# DocuStudio_AI — Installation Guide (v1.0.0)

## 1. System Requirements

- **OS**: Linux (Ubuntu 22.04+ / Debian 12+), macOS, or Windows WSL2
- **Python**: `3.10` – `3.12` (tested on `3.11.2`)
- **Node.js**: `20.x` or `22.x` with `npm`
- **Media Tools**: `ffmpeg` and `ffprobe` installed and available on `PATH`
- **Optional GPU Worker**: NVIDIA CUDA GPU (15+ GB VRAM recommended for diffusion/video models) on Google Colab, Kaggle, or local Linux host.

Verify system binaries before setup:
```bash
python3.11 --version
node --version
npm --version
ffmpeg -version
ffprobe -version
```

---

## 2. Backend & Python Package Installation

1. Create an isolated Python virtual environment:
```bash
python3.11 -m venv .venv
source .venv/bin/activate
```
*(If on minimal Debian/Ubuntu where `python3.11-venv` is omitted, create with `--without-pip` and bootstrap pip via `https://bootstrap.pypa.io/get-pip.py`.)*

2. Install backend API requirements and the runtime worker package cleanly:
```bash
pip install --upgrade pip
pip install -r backend/requirements.txt
pip install -e ".[dev]"
```

3. Configure environment variables (copy template and edit safely without committing secrets):
```bash
cp .env.example backend/.env
```
Important production variables:
- `ENVIRONMENT=production` (use `development` locally)
- `TOKEN_PEPPER` (32+ random characters for HMAC token digests)
- `YOUTUBE_TOKEN_ENCRYPTION_KEY` (32+ random characters for AES-256-GCM OAuth token encryption)
- `CORS_ORIGINS` (comma-separated frontend origins; never `*` in production)

4. Start the FastAPI backend:
```bash
./scripts/start_backend.sh
```
On boot, the backend validates configuration, applies ordered SQLite migrations (`0001`..`0008`), runs startup recovery, and listens on `http://0.0.0.0:8000`.

---

## 3. Frontend Control Plane Installation

1. Install Next.js dependencies:
```bash
cd frontend
npm install
cp .env.example .env.local
```
Set `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` (or your deployed backend URL).

2. Run frontend typecheck and start server:
```bash
npm run lint
npm run dev
```
For production mode:
```bash
NODE_ENV=production npm run build
npm run start
```

---

## 4. Verification After Installation

Run the full automated verification script from the repository root:
```bash
./scripts/verify_system.sh
```
This runs:
- Full Python backend, agent, FFmpeg, migration, security, and backup/restore tests (`pytest`)
- Next.js TypeScript validation (`tsc --noEmit`)
- Next.js production build (`NODE_ENV=production next build`)
