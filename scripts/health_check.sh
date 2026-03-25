#!/usr/bin/env bash
# ─── Health check script ──────────────────────────────────────────────────────
set -euo pipefail

BASE_URL="${1:-http://localhost:8000}"
GREEN="\033[32m"; RED="\033[31m"; YELLOW="\033[33m"; RESET="\033[0m"

check() {
  local name="$1"
  local url="$2"
  local status
  status=$(curl -s -o /dev/null -w "%{http_code}" "$url" 2>/dev/null || echo "000")
  if [[ "$status" == "200" ]]; then
    echo -e "  ${GREEN}✓${RESET} $name"
  else
    echo -e "  ${RED}✗${RESET} $name (HTTP $status)"
  fi
}

echo ""
echo "GovProcure AI Platform — Health Check"
echo "────────────────────────────────────"
check "Backend API"        "${BASE_URL}/api/health"
check "Frontend"           "http://localhost:3000"
check "Elasticsearch"      "http://localhost:9200/_cluster/health"
check "ChromaDB"           "http://localhost:8001/api/v1/heartbeat"
check "Flower (Celery)"    "http://localhost:5555"
check "Kibana"             "http://localhost:5601/api/status"
echo ""
echo "Full system health:"
curl -s "${BASE_URL}/api/health/full" | python3 -m json.tool 2>/dev/null || echo "(unavailable)"
echo ""
