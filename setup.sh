#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
COMPOSE_CMD="docker compose"

# Ensure Homebrew-installed binaries are visible in non-interactive shells.
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin:${PATH}"

red() { printf "\033[31m%s\033[0m\n" "$*"; }
green() { printf "\033[32m%s\033[0m\n" "$*"; }
yellow() { printf "\033[33m%s\033[0m\n" "$*"; }
blue() { printf "\033[36m%s\033[0m\n" "$*"; }

fail_with_hint() {
  red "ERROR: $1"
  yellow "Suggested fix: $2"
  exit 1
}

trap 'red "Setup failed at line $LINENO. Review logs above for exact command failure."' ERR

require_macos() {
  if [[ "$(uname -s)" != "Darwin" ]]; then
    fail_with_hint "This setup script currently supports macOS only." "Run on macOS or adapt setup steps for your OS."
  fi
}

ensure_homebrew() {
  if [[ -x /opt/homebrew/bin/brew ]]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  elif [[ -x /usr/local/bin/brew ]]; then
    eval "$(/usr/local/bin/brew shellenv)"
  fi

  if command -v brew >/dev/null 2>&1; then
    green "Homebrew already installed."
    return
  fi

  blue "Installing Homebrew..."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" || \
    fail_with_hint "Homebrew installation failed." "Check network access and rerun setup.sh."

  if [[ -x /opt/homebrew/bin/brew ]]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  elif [[ -x /usr/local/bin/brew ]]; then
    eval "$(/usr/local/bin/brew shellenv)"
  fi

  command -v brew >/dev/null 2>&1 || fail_with_hint "brew still not found after installation." "Open a new shell and rerun setup.sh."
  green "Homebrew installed successfully."
}

ensure_brew_package() {
  local pkg="$1"
  if brew list "$pkg" >/dev/null 2>&1; then
    green "$pkg already installed."
  else
    blue "Installing $pkg..."
    brew install "$pkg" || fail_with_hint "Failed to install $pkg." "Run: brew install $pkg"
  fi
}

ensure_brew_cask() {
  local cask="$1"
  if brew list --cask "$cask" >/dev/null 2>&1; then
    green "$cask already installed."
  else
    blue "Installing $cask..."
    brew install --cask "$cask" || fail_with_hint "Failed to install cask $cask." "Run: brew install --cask $cask"
  fi
}

ensure_python() {
  ensure_brew_package "python@3.11"

  if command -v python3.11 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3.11)"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  else
    fail_with_hint "Python 3.11+ not found after installation." "Run: brew link python@3.11"
  fi

  PY_VERSION="$($PYTHON_BIN -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  if [[ "$(printf '%s\n' "3.11" "$PY_VERSION" | sort -V | head -n1)" != "3.11" ]]; then
    fail_with_hint "Python version $PY_VERSION is below 3.11." "Ensure python3.11 is first in PATH."
  fi

  blue "Using Python: $PYTHON_BIN ($PY_VERSION)"
}

ensure_docker_toolchain() {
  ensure_brew_package "docker"
  ensure_brew_package "docker-compose"
  ensure_brew_package "colima"

  if ! docker info >/dev/null 2>&1; then
    blue "Starting Colima runtime for Docker..."
    colima start --cpu 4 --memory 8 --disk 60 || fail_with_hint "Failed to start Colima." "Run: colima start"
  fi

  docker info >/dev/null 2>&1 || fail_with_hint "Docker engine unavailable." "Run: colima status && colima start"

  if [[ -x /opt/homebrew/bin/docker-compose ]]; then
    COMPOSE_CMD="/opt/homebrew/bin/docker-compose"
  elif docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD="docker compose"
  elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD="docker-compose"
  else
    fail_with_hint "Neither docker compose nor docker-compose is available." "Install docker compose plugin."
  fi

  green "Docker + Compose are ready."
}

ensure_node() {
  ensure_brew_package "node"
  command -v npm >/dev/null 2>&1 || fail_with_hint "npm not found after node install." "Run: brew reinstall node"
}

ensure_ollama() {
  if command -v ollama >/dev/null 2>&1; then
    green "Ollama already installed."
  else
    ensure_brew_package "ollama"
  fi

  if ! curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1; then
    blue "Starting Ollama service..."
    brew services start ollama || true

    if ! curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1; then
      yellow "brew services start did not expose Ollama yet; starting background ollama serve."
      nohup ollama serve >/tmp/ollama-serve.log 2>&1 &
    fi
  fi

  local retries=20
  local ok=0
  for _ in $(seq 1 "$retries"); do
    if curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1; then
      ok=1
      break
    fi
    sleep 2
  done

  [[ "$ok" -eq 1 ]] || fail_with_hint "Ollama service not reachable on http://localhost:11434." "Run: brew services start ollama"

  local model_list
  model_list="$(ollama list 2>/dev/null || true)"

  if echo "$model_list" | grep -q "mistral"; then
    green "Ollama model mistral already present."
  else
    blue "Pulling Ollama model: mistral"
    ollama pull mistral || fail_with_hint "Failed to pull mistral model." "Run: ollama pull mistral"
  fi

  if echo "$model_list" | grep -q "nomic-embed-text"; then
    green "Ollama model nomic-embed-text already present."
  else
    blue "Pulling Ollama model: nomic-embed-text"
    ollama pull nomic-embed-text || fail_with_hint "Failed to pull nomic-embed-text model." "Run: ollama pull nomic-embed-text"
  fi

  ollama list | grep -q "mistral" || fail_with_hint "mistral model not present after setup." "Run: ollama list"
  green "Ollama is ready with required models."
}

ensure_env_files() {
  [[ -f "$ROOT_DIR/.env.template" ]] || fail_with_hint ".env.template missing." "Create .env.template and rerun setup."

  if [[ ! -f "$ROOT_DIR/.env" ]]; then
    cp "$ROOT_DIR/.env.template" "$ROOT_DIR/.env"
    green "Created root .env from .env.template"
  else
    yellow "Root .env already exists; leaving unchanged."
  fi

  mkdir -p "$ROOT_DIR/backend"
  if [[ ! -f "$ROOT_DIR/backend/.env" ]]; then
    cp "$ROOT_DIR/.env.template" "$ROOT_DIR/backend/.env"
    green "Created backend/.env from .env.template"
  else
    yellow "backend/.env already exists; leaving unchanged."
  fi
}

setup_python_env() {
  local created_venv=0

  if [[ ! -d "$ROOT_DIR/.venv" ]]; then
    blue "Creating Python virtual environment..."
    "$PYTHON_BIN" -m venv "$ROOT_DIR/.venv" || fail_with_hint "Failed to create .venv." "Check python installation and permissions."
    created_venv=1
  else
    green "Python virtual environment already exists."
  fi

  if [[ "$created_venv" -eq 1 ]]; then
    "$ROOT_DIR/.venv/bin/python" -m pip install --upgrade pip setuptools wheel || \
      fail_with_hint "Failed to upgrade pip tooling." "Check internet connectivity and pip configuration."
  else
    green "Skipping pip tooling upgrade for existing virtualenv."
  fi

  blue "Installing backend dependencies..."
  "$ROOT_DIR/.venv/bin/pip" install -r "$ROOT_DIR/backend/requirements.txt" || \
    fail_with_hint "Backend dependency installation failed." "Review pip error and retry."
}

setup_frontend_deps() {
  if [[ -f "$ROOT_DIR/frontend/package.json" ]]; then
    blue "Installing frontend dependencies..."
    (
      cd "$ROOT_DIR/frontend"
      npm install
    ) || fail_with_hint "Frontend dependency installation failed." "Run: cd frontend && npm install"
  else
    yellow "No frontend/package.json found; skipping frontend install."
  fi
}

start_infra() {
  blue "Starting infrastructure services (Postgres, Redis, Elasticsearch, ChromaDB)..."
  $COMPOSE_CMD up -d postgres redis elasticsearch chromadb || \
    fail_with_hint "Failed to start Docker infrastructure services." "Run: docker compose logs"
}

wait_for_http() {
  local url="$1"
  local name="$2"
  local retries="${3:-60}"
  local sleep_seconds="${4:-2}"

  for _ in $(seq 1 "$retries"); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      green "$name is ready."
      return 0
    fi
    sleep "$sleep_seconds"
  done

  fail_with_hint "$name did not become healthy at $url." "Inspect with: docker compose logs $name"
}

wait_for_infra() {
  wait_for_http "http://localhost:9200" "Elasticsearch" 90 3
  wait_for_http "http://localhost:8001/api/v1/heartbeat" "ChromaDB" 60 2

  if ! docker exec govprocure_redis redis-cli ping >/dev/null 2>&1; then
    fail_with_hint "Redis ping failed." "Run: docker compose logs redis"
  fi
  green "Redis is ready."

  if ! docker exec govprocure_postgres pg_isready -U procurement_user -d procurement_db >/dev/null 2>&1; then
    fail_with_hint "PostgreSQL readiness check failed." "Run: docker compose logs postgres"
  fi
  green "PostgreSQL is ready."
}

run_migrations() {
  blue "Running Alembic migrations..."
  PYTHONPATH="$ROOT_DIR" "$ROOT_DIR/.venv/bin/alembic" -c "$ROOT_DIR/backend/alembic.ini" upgrade head || \
    fail_with_hint "Database migration failed." "Inspect backend/alembic.ini and DB connectivity."
}

run_health_check() {
  blue "Running post-setup health checks..."
  "$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/scripts/health_check.py" || \
    fail_with_hint "Health checks failed." "Run: .venv/bin/python scripts/health_check.py"
}

main() {
  require_macos
  ensure_homebrew
  ensure_python
  ensure_docker_toolchain
  ensure_node
  ensure_ollama
  ensure_env_files
  setup_python_env
  setup_frontend_deps
  start_infra
  wait_for_infra
  run_migrations
  run_health_check

  green "Setup complete."
  echo "Next steps:"
  echo "  1) make run"
  echo "  2) Open http://localhost:8000/api/docs"
}

main "$@"
