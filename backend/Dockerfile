# DocuStudio_AI Backend Container (Python 3.11 + FastAPI + FFmpeg + Agent Pipeline)
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production \
    BACKEND_HOST=0.0.0.0 \
    BACKEND_PORT=8000 \
    DATABASE_URL=sqlite:////app/data/docustudio.db \
    STORAGE_LOCAL_PATH=/app/data/projects \
    RUNTIME_STATE_DIR=/app/data/runtime \
    MODEL_CACHE_DIR=/app/model_cache

WORKDIR /app

# Install FFmpeg (required for voice validation, video assembly, and thumbnail composition) + curl for healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first for layer caching
COPY backend/requirements.txt /app/backend/requirements.txt
COPY pyproject.toml README.md /app/
COPY runtime_worker /app/runtime_worker
RUN pip install --upgrade pip && \
    pip install -r /app/backend/requirements.txt && \
    pip install --no-deps -e /app

# Copy monorepo backend & shared Python packages
COPY agents /app/agents
COPY backend /app/backend
COPY model_manager /app/model_manager
COPY storage /app/storage
COPY utils /app/utils

# Create non-root runtime user and persistent mount directories
RUN useradd --create-home --shell /bin/bash appuser && \
    mkdir -p /app/data/projects /app/data/runtime /app/data/backups /app/model_cache && \
    chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "main:app", "--app-dir", "/app/backend", "--host", "0.0.0.0", "--port", "8000"]
