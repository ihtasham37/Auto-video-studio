#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

PORT="${PORT:-3000}"
MODE="${1:-dev}"

if [[ "${MODE}" == "prod" || "${MODE}" == "production" ]]; then
  echo "Building and starting DocuStudio_AI Next.js Control Plane in production mode on port ${PORT}..."
  NODE_ENV=production npm --prefix "${REPO_ROOT}/frontend" run build
  exec npm --prefix "${REPO_ROOT}/frontend" run start -- --port "${PORT}"
else
  echo "Starting DocuStudio_AI Next.js Control Plane in development mode on port ${PORT}..."
  exec npm --prefix "${REPO_ROOT}/frontend" run dev -- --port "${PORT}"
fi
