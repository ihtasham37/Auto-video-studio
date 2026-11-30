#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  echo "Error: Virtual environment not found at ${REPO_ROOT}/.venv/bin/python" >&2
  exit 1
fi

echo "==> Running full Python backend & agent test suite..."
"${PYTHON_BIN}" -m pytest "${REPO_ROOT}/tests" -v --tb=short

echo "==> Running Next.js TypeScript typecheck..."
npm --prefix "${REPO_ROOT}/frontend" run lint

echo "==> Running Next.js production build..."
NODE_ENV=production npm --prefix "${REPO_ROOT}/frontend" run build

echo "==> All DocuStudio_AI verification checks passed."
