#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  PYTHON_BIN="$(command -v python3.11 || command -v python3)"
fi

HOST="${BACKEND_HOST:-0.0.0.0}"
PORT="${BACKEND_PORT:-8000}"

echo "Starting DocuStudio_AI FastAPI Backend on ${HOST}:${PORT}..."
exec "${PYTHON_BIN}" -m uvicorn main:app \
  --app-dir "${REPO_ROOT}/backend" \
  --host "${HOST}" \
  --port "${PORT}"
