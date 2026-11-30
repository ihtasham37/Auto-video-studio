# DocuStudio_AI — Setup & Deployment Guide

## 1. Prerequisites

- **Node.js**: 20.x or 22.x (`npm` 10+)
- **Python**: 3.11+ with `pip` and `venv`
- **FFmpeg & FFprobe**: Required on the backend/worker host for audio mixing, video rendering, keyframe extraction, and media validation (`ffmpeg -version`).

## 2. Environment Variables

### Frontend (`frontend/.env.local`)
Copy `frontend/.env.example` to `frontend/.env.local`:
```env
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```
You can also override this URL at runtime inside the **Settings** page in the UI during local development. Never place backend secrets or OAuth client secrets in `NEXT_PUBLIC_*` variables.

### Backend (`backend/.env`)
Copy `backend/.env.example` to `backend/.env` and customize for your deployment environment:
- Set `ENVIRONMENT=production` and restrict `CORS_ORIGINS` to your deployed frontend origin(s).
- Generate strong random values for `TOKEN_PEPPER` and `YOUTUBE_TOKEN_ENCRYPTION_KEY` in production.
- Configure `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REDIRECT_URI`, and `YOUTUBE_FRONTEND_CALLBACK_URL` only on the backend if enabling YouTube publishing.

## 3. Running & Deploying the Frontend (Next.js)

```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`.

To type-check and build for production:
```bash
npm --prefix frontend run lint
NODE_ENV=production npm --prefix frontend run build
```

### Vercel Deployment
1. Set the Vercel project **Root Directory** to `frontend`.
2. Configure `NEXT_PUBLIC_API_BASE_URL` to your deployed FastAPI backend HTTPS URL.
3. Add that Vercel domain to `CORS_ORIGINS` and `YOUTUBE_FRONTEND_CALLBACK_URL` on the backend.

## 4. Running & Packaging the Backend (FastAPI)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000
```

Verify endpoints:
- `GET http://localhost:8000/health`
- `GET http://localhost:8000/api/v1/system/info`
- `GET http://localhost:8000/api/v1/runtime/status`
- Interactive OpenAPI docs: `http://localhost:8000/docs`

### GPU Worker Package (`runtime_worker`) & Notebooks
- Package install (editable or wheel build): `pip install -e .` (uses root `pyproject.toml`).
- Launch `notebooks/DocuStudio_Colab.ipynb` or `notebooks/DocuStudio_Kaggle.ipynb`, generate a single-use pairing token from the **GPU Runtime** view, and connect securely outbound without exposing notebook ports.

## 5. End-to-End Verification

Run the complete test suite before deployment:
```bash
.venv/bin/pytest -v
```
