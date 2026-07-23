#!/bin/bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8001}"

curl -fsS "$BASE_URL/health"
printf "\n"
curl -fsS "$BASE_URL/ready"
printf "\n"
curl -fsS -X POST "$BASE_URL/api/graph-search" \
    -H "Content-Type: application/json" \
    -d '{"query":"哪些因素可能诱发滑坡？","session_id":"manual-test"}'
printf "\n"

