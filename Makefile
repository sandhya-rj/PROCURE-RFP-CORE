.PHONY: help setup run infra stop logs health

SHELL := /bin/bash
export PATH := /opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin:$(PATH)
COMPOSE := $(shell if [ -x /opt/homebrew/bin/docker-compose ]; then echo "/opt/homebrew/bin/docker-compose"; elif command -v docker-compose >/dev/null 2>&1; then echo "docker-compose"; elif command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then echo "docker compose"; else echo "docker-compose"; fi)
VENV_PYTHON := .venv/bin/python
VENV_PIP := .venv/bin/pip

help: ## Show available commands
	@echo "Available commands:"
	@echo "  make setup   - Fully automated local setup"
	@echo "  make run     - Run frontend + backend + Celery worker locally"
	@echo "  make infra   - Start infrastructure services"
	@echo "  make stop    - Stop app processes and infrastructure"
	@echo "  make logs    - Tail infrastructure logs"
	@echo "  make health  - Run runtime health checks"

setup: ## Fully automated setup (macOS)
	@bash ./setup.sh

infra: ## Start required infrastructure services
	@$(COMPOSE) up -d postgres redis elasticsearch chromadb

run: ## Run frontend + backend + celery worker locally
	@if [ ! -x "$(VENV_PYTHON)" ]; then echo "Virtualenv not found. Run: make setup"; exit 1; fi
	@if [ ! -f "frontend/package.json" ]; then echo "frontend/package.json not found"; exit 1; fi
	@pkill -f "uvicorn" 2>/dev/null || true
	@pkill -f "celery" 2>/dev/null || true
	@pkill -f "next dev" 2>/dev/null || true
	@sleep 1
	@$(VENV_PYTHON) -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload & \
	BACKEND_PID=$$!; \
	$(VENV_PYTHON) -m celery -A backend.tasks.celery_app worker --queues=default,processing,search,ai,crawler -l info & \
	WORKER_PID=$$!; \
	cd frontend && npm run dev:clean & \
	FRONTEND_PID=$$!; \
	echo "Backend PID=$$BACKEND_PID"; \
	echo "Celery PID=$$WORKER_PID"; \
	echo "Frontend PID=$$FRONTEND_PID"; \
	echo "Frontend: http://localhost:3000"; \
	echo "API docs: http://localhost:8000/api/docs"; \
	trap 'kill $$BACKEND_PID $$WORKER_PID $$FRONTEND_PID 2>/dev/null || true' INT TERM EXIT; \
	wait

stop: ## Stop infrastructure and local app processes
	-@pkill -f "uvicorn" || true
	-@pkill -f "celery" || true
	-@pkill -f "next dev" || true
	-@$(COMPOSE) stop postgres redis elasticsearch chromadb || true

logs: ## Tail infrastructure logs
	@$(COMPOSE) logs -f postgres redis elasticsearch chromadb

health: ## Validate runtime dependencies
	@if [ ! -x "$(VENV_PYTHON)" ]; then echo "Virtualenv not found. Run: make setup"; exit 1; fi
	@$(VENV_PYTHON) scripts/health_check.py
