# GovProcure AI Platform — Makefile
# ──────────────────────────────────────────────────────────────────────────────
.PHONY: help up down build logs ps clean dev seed migrate shell-backend shell-db
.DEFAULT_GOAL := help

COMPOSE        = docker compose
BACKEND_SVC    = backend
FRONTEND_SVC   = frontend
DB_SVC         = postgres
WORKER_AI      = celery-worker-ai
WORKER_CRAWLER = celery-worker-crawler

# ── Colors ────────────────────────────────────────────────────────────────────
RESET  = \033[0m
BOLD   = \033[1m
GREEN  = \033[32m
YELLOW = \033[33m
CYAN   = \033[36m

help: ## Show this help
	@echo ""
	@echo "$(BOLD)GovProcure AI Platform$(RESET)"
	@echo "──────────────────────────────────────────────────────────"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  $(CYAN)%-28s$(RESET) %s\n", $$1, $$2}'
	@echo ""

# ── Environment ───────────────────────────────────────────────────────────────
.env:
	@echo "$(YELLOW)Creating .env from .env.example ...$(RESET)"
	cp .env.example .env
	@echo "$(GREEN)Done. Edit .env to set real secrets.$(RESET)"

# ── Core lifecycle ────────────────────────────────────────────────────────────
up: .env ## Start all services (detached)
	$(COMPOSE) up -d
	@echo "$(GREEN)All services started. Frontend: http://localhost:3000  API: http://localhost:8000$(RESET)"

up-build: .env ## Rebuild images then start
	$(COMPOSE) up -d --build

down: ## Stop all services
	$(COMPOSE) down

restart: ## Restart all services
	$(COMPOSE) restart

build: ## Build all Docker images without starting
	$(COMPOSE) build

ps: ## Show running containers
	$(COMPOSE) ps

logs: ## Tail logs from all services
	$(COMPOSE) logs -f

logs-backend: ## Tail backend logs
	$(COMPOSE) logs -f $(BACKEND_SVC)

logs-worker: ## Tail AI-worker logs
	$(COMPOSE) logs -f $(WORKER_AI)

logs-crawler: ## Tail crawler-worker logs
	$(COMPOSE) logs -f $(WORKER_CRAWLER)

# ── Database ──────────────────────────────────────────────────────────────────
migrate: ## Run Alembic migrations (inside running backend)
	$(COMPOSE) exec $(BACKEND_SVC) alembic -c backend/alembic.ini upgrade head

migrate-create: ## Create a new Alembic migration (MSG=<message>)
	$(COMPOSE) exec $(BACKEND_SVC) alembic -c backend/alembic.ini revision --autogenerate -m "$(MSG)"

seed: ## Seed the database with sample data
	$(COMPOSE) exec $(BACKEND_SVC) python scripts/seed_data.py

shell-db: ## Open a psql shell in the database container
	$(COMPOSE) exec $(DB_SVC) psql -U procurement_user -d procurement_db

# ── Development helpers ───────────────────────────────────────────────────────
shell-backend: ## Open a bash shell in the backend container
	$(COMPOSE) exec $(BACKEND_SVC) bash

dev-backend: ## Run backend locally (no Docker)
	cd backend && uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend: ## Run frontend locally (no Docker)
	cd frontend && npm run dev

# ── Crawlers ──────────────────────────────────────────────────────────────────
crawl-all: ## Trigger all portal crawlers via API
	curl -s -X POST http://localhost:8000/api/tasks/trigger/crawl-all | python3 -m json.tool

crawl-sam: ## Trigger SAM.gov crawler via API
	curl -s -X POST http://localhost:8000/api/tasks/trigger/crawl-sam | python3 -m json.tool

analyze-all: ## Trigger AI analysis for all pending opportunities
	curl -s -X POST http://localhost:8000/api/tasks/trigger/analyze-all | python3 -m json.tool

sync-es: ## Trigger Elasticsearch index sync
	curl -s -X POST http://localhost:8000/api/tasks/trigger/sync-elasticsearch | python3 -m json.tool

# ── Health ─────────────────────────────────────────────────────────────────────
health: ## Check platform health
	@curl -s http://localhost:8000/api/health/full | python3 -m json.tool

# ── Cleanup ───────────────────────────────────────────────────────────────────
clean: ## Stop and remove containers, networks, volumes
	$(COMPOSE) down -v --remove-orphans

clean-data: ## Remove all Docker volumes (WARNING: destroys all data)
	$(COMPOSE) down -v
	docker volume prune -f

# ── Production ────────────────────────────────────────────────────────────────
deploy: ## Deploy to production (builds & starts with production overrides)
	$(COMPOSE) -f docker-compose.yml up -d --build

# ── Monitoring ────────────────────────────────────────────────────────────────
flower: ## Open Celery Flower task monitor
	@echo "Flower task monitor: http://localhost:5555"

kibana: ## Open Kibana Elasticsearch dashboard
	@echo "Kibana: http://localhost:5601"
