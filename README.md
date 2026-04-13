# PROCURE-RFP-CORE

Production-ready platform for government procurement intelligence, opportunity ranking, and RFP workflow automation.

## Product Overview

PROCURE-RFP-CORE helps teams discover, analyze, and prioritize public sector opportunities with an AI-assisted workflow.

Core capabilities include:
- Opportunity ingestion and normalization
- Search and ranking across procurement notices
- AI-assisted analysis and recommendation workflows
- End-to-end orchestration for requirement, architecture, and solution artifacts
- Web UI for interactive pipeline execution and review

## Architecture

High-level architecture:

```text
Frontend (Next.js)
  -> Backend API (FastAPI)
     -> PostgreSQL (state)
     -> Redis/Celery (async jobs)
     -> Elasticsearch (search)
     -> ChromaDB/Vector index (semantic retrieval)
     -> Ollama/LLM services (analysis + generation)
```

Primary source directories:
- `backend/`: API routes, services, models, schemas, workers
- `frontend/`: UI app, API client, components, types
- `scripts/`: data and pipeline utilities

## Features

- Multi-stage trajectory recommendation and execution pipeline
- Domain-aware opportunity retrieval and top-k ranking
- Exportable run artifacts and validation traces
- Authentication and user-scoped workflows
- Search/filter UI with detailed opportunity exploration
- Dockerized deployment with supporting infrastructure

## Setup Instructions

### Prerequisites

- Python 3.11+
- Node.js 18+
- Docker + Docker Compose (recommended)

### Option A: Docker Compose (recommended)

```bash
cp .env.example .env
docker compose up -d --build
```

Services exposed by default:
- Frontend: `http://localhost:3000`
- Backend API: `http://localhost:8000`
- API docs: `http://localhost:8000/docs`

### Option B: Local development

Backend:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd ..
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## Environment Variables

Use `.env.example` as baseline.

Important variables:
- `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`
- `REDIS_HOST`, `REDIS_PORT`
- `ES_HOST`, `ES_PORT`, `ES_INDEX_RFP`
- `CHROMA_HOST`, `CHROMA_PORT`, `CHROMA_COLLECTION_RFP`
- `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_EMBED_MODEL`
- `SECRET_KEY`, `LOG_LEVEL`, `DEBUG`
- `NEXT_PUBLIC_API_BASE_URL`

## Run Commands

Top-level:

```bash
docker compose up -d --build
docker compose down
```

Backend checks:

```bash
python scripts/health_check.py
```

Frontend:

```bash
cd frontend
npm run dev
npm run build
npm run lint
```

## Demo Workflow

1. Start backend and frontend.
2. Open the web app at `http://localhost:3000`.
3. Authenticate with a user account.
4. Submit a query in the intelligence console.
5. Run recommendation to produce top-ranked opportunities.
6. Select a recommended notice and execute full analysis.
7. Review generated artifacts and export package.

## Repository Structure

```text
.
├── backend/
├── frontend/
├── scripts/
├── docs/
├── tests/
├── README.md
├── .gitignore
├── docker-compose.yml
└── .env.example
```

Additional notes:
- Operational and audit documents are in `docs/`.
- Runtime-generated assets and proof artifacts are intentionally gitignored.

## License

Internal/proprietary unless a separate license file is added.
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # edit as needed
uvicorn backend.main:app --reload

# Frontend
cd frontend
npm install
npm run dev
```

### Database migrations

```bash
make migrate                    # Apply all migrations
make migrate-create MSG="add_column_x"  # Create new migration
```

---

## Features Not Yet Implemented

- [ ] User authentication (JWT login/logout)
- [ ] Multi-tenant company profiles
- [ ] Email notifications for new high-score opportunities
- [ ] Proposal PDF export (Word/PDF generation)
- [ ] SAM.gov webhook integration for real-time notifications
- [ ] Budget tracking and proposal win/loss recording
- [ ] Multi-language support

---

## Recommended Next Steps

1. **Get a SAM.gov API key** — Register at https://sam.gov and add to `.env`
2. **Tune company profile** — Edit `COMPANY_NAME`, `COMPANY_SERVICES`, and `COMPANY_CLEARANCES` in `.env`
3. **Add authentication** — Implement JWT-based user auth for multi-user access
4. **Custom scoring weights** — Adjust `SCORING_WEIGHTS` in `intelligence_service.py`
5. **Add more portals** — Implement new spiders in `crawler/spiders/playwright_spiders.py`
6. **Scale workers** — Increase Celery worker concurrency for production workloads

---

## Deployment Status

| Component | Status |
|-----------|--------|
| Backend API | ✅ Complete |
| Frontend Dashboard | ✅ Complete |
| AI Analysis Engine | ✅ Complete |
| Proposal Generator | ✅ Complete |
| Crawler Framework | ✅ Complete |
| Elasticsearch Search | ✅ Complete |
| Docker Infrastructure | ✅ Complete |
| User Auth | ❌ Not implemented |
| Production SSL | ❌ Not configured |

**Platform**: Self-hosted Docker Compose  
**Tech Stack**: FastAPI + Next.js + PostgreSQL + Elasticsearch + Ollama  
**Last Updated**: March 2026
