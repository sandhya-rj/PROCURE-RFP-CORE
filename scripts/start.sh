#!/usr/bin/env bash
# ─── GovProcure AI Platform — Quick-start script ─────────────────────────────
# Usage:  bash scripts/start.sh [--build]
set -euo pipefail

BUILD=""
for arg in "$@"; do
  [[ "$arg" == "--build" ]] && BUILD="--build"
done

GREEN="\033[32m"
YELLOW="\033[33m"
CYAN="\033[36m"
RESET="\033[0m"

banner() { echo -e "${CYAN}► $1${RESET}"; }
success() { echo -e "${GREEN}✓ $1${RESET}"; }
warn() { echo -e "${YELLOW}⚠ $1${RESET}"; }

# ── Ensure .env exists ────────────────────────────────────────────────────────
if [[ ! -f .env ]]; then
  warn ".env not found. Copying from .env.example ..."
  cp .env.example .env
  warn "Edit .env to set your SAM_GOV_API_KEY and SECRET_KEY before running in production."
fi

# ── Start services ────────────────────────────────────────────────────────────
banner "Starting all services${BUILD:+ (with rebuild)} ..."
docker compose up -d ${BUILD}

# ── Wait for backend health check ─────────────────────────────────────────────
banner "Waiting for backend to become healthy ..."
MAX=30; COUNT=0
until curl -sf http://localhost:8000/api/health > /dev/null 2>&1; do
  COUNT=$((COUNT+1))
  if [[ $COUNT -ge $MAX ]]; then
    warn "Backend did not become healthy within ${MAX} seconds. Check logs:"
    echo "  docker compose logs backend"
    exit 1
  fi
  echo -n "."
  sleep 2
done
echo ""
success "Backend is healthy."

# ── Print access info ─────────────────────────────────────────────────────────
echo ""
echo -e "${CYAN}═══════════════════════════════════════════════════════${RESET}"
echo -e "${GREEN}  GovProcure AI Platform is running!${RESET}"
echo -e "${CYAN}═══════════════════════════════════════════════════════${RESET}"
echo -e "  Frontend:     http://localhost:3000"
echo -e "  API:          http://localhost:8000"
echo -e "  API Docs:     http://localhost:8000/docs"
echo -e "  Flower:       http://localhost:5555"
echo -e "  Kibana:       http://localhost:5601"
echo ""
echo -e "  Trigger crawlers:  ${CYAN}make crawl-all${RESET}"
echo -e "  Run AI analysis:   ${CYAN}make analyze-all${RESET}"
echo -e "  View logs:         ${CYAN}make logs${RESET}"
echo ""
