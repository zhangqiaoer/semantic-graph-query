#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."

PORT="${PORT:-8001}"
exec uv run uvicorn src.api_server:app \
    --host 0.0.0.0 \
    --port "$PORT" \
    --workers 1

