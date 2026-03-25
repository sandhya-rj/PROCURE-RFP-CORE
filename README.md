# GovProcure AI Platform

> **Autonomous Government Procurement Intelligence** — AI-powered contract discovery, analysis, and proposal generation for GovTech companies pursuing federal and state procurement opportunities.

---

## Overview

GovProcure AI is a full-stack platform that:

1. **Crawls** government procurement portals (SAM.gov, NASPO, Sourcewell, BidNet, DemandStar) every 6 hours
2. **Downloads & processes** solicitation documents (PDFs, Word files) via OCR and text extraction
3. **Embeds** document chunks into a ChromaDB vector store for semantic retrieval
4. **Scores & analyzes** each opportunity using a local Ollama LLM (Llama 3) with multi-factor scoring
5. **Generates AI proposal drafts** with executive summary, technical approach, compliance statement, timeline, and cost structure
6. **Indexes** opportunities in Elasticsearch for full-text search with facets
7. **Presents** everything in a clean Next.js dashboard with real-time task monitoring

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Nginx Reverse Proxy :80                       │
│          /api/* → FastAPI :8000    /  → Next.js :3000           │
└──────────────────────┬──────────────────────────────────────────┘
                       │
        ┌──────────────┴────────────────┐
        │                               │
   FastAPI Backend               Next.js Frontend
   (Hono-style async)            (App Router + TailwindCSS)
        │
   ┌────┼────────────────────────────────────────┐
   │    │                                        │
  DB   Celery Workers                        Services
   │    │                                        │
PostgreSQL ├── crawler (crawls portals)        Elasticsearch
         ├── processing (PDF → chunks → embed)  ChromaDB
         ├── ai (LLM analysis + proposals)      Ollama (LLM)
         └── search (ES sync)                   Redis (broker)
```

---

## Technology Stack

| Layer | Technology |
|-------|-----------|
| **Backend** | FastAPI 0.115, Python 3.11, SQLAlchemy 2.0 (async), Alembic |
| **Task Queue** | Celery 5.4, Redis 7 |
| **AI / LLM** | LangChain 0.3, Ollama (Llama3), ChromaDB 0.5 |
| **Search** | Elasticsearch 8.15 |
| **Database** | PostgreSQL 16 |
| **Frontend** | Next.js 14 (App Router), TypeScript, TailwindCSS, Tanstack Query, Zustand |
| **Crawlers** | httpx, Playwright, Scrapy, SAM.gov REST API |
| **Document Processing** | PyMuPDF, pdfplumber, LangChain TextSplitters |
| **Infrastructure** | Docker Compose, Nginx, Kibana, Flower |

---

## Completed Features

### ✅ Backend
- [x] FastAPI application with full async SQLAlchemy ORM
- [x] PostgreSQL data models: `RFPOpportunity`, `RFPDocument`, `RFPAnalysis`, `ProposalDraft`, `CrawlLog`
- [x] Alembic database migrations (initial schema)
- [x] Celery task queues: `crawler`, `processing`, `ai`, `search`, `default`
- [x] Celery Beat scheduler (periodic tasks every 6h, 1h, 30min, 2h)
- [x] SAM.gov REST API spider (paginated, with lookback window)
- [x] Playwright-based NASPO/BidNet/Sourcewell/DemandStar spiders
- [x] PDF/document extraction and chunking pipeline
- [x] ChromaDB vector store integration for semantic search
- [x] Ollama LLM provider (Llama3) with LangChain chains
- [x] `RFPAnalysisAgent` — multi-factor opportunity scoring
- [x] `ContractIntelligenceEngine` — service alignment + compliance + value scoring
- [x] `ProposalGenerationAgent` — 6 parallel proposal sections
- [x] Elasticsearch service with custom analyzer, mapping, and facets
- [x] All API routes: `/api/rfps`, `/api/proposals`, `/api/tasks`, `/api/search`, `/api/health`
- [x] Request ID + timing middleware
- [x] Exception handlers and structured logging

### ✅ Frontend
- [x] Next.js 14 App Router with TypeScript
- [x] Sidebar navigation (`AppShell`)
- [x] Dashboard overview with live stats, service health, recommendations
- [x] Opportunities list with filters (status, domain, sort) and pagination
- [x] RFP detail view: overview, AI analysis scores, documents, proposals tabs
- [x] AI analysis trigger + proposal generation workflow
- [x] Full-text search interface with Elasticsearch facets
- [x] AI recommendations page with score filter
- [x] Proposal drafts viewer with section tabs, timeline, cost structure, and Markdown export
- [x] Zustand global state store
- [x] Axios API client with error interceptors

### ✅ Infrastructure
- [x] Docker Compose with all 14 services
- [x] Multi-stage Dockerfiles for backend and frontend
- [x] Nginx reverse proxy with rate limiting and LLM-timeout handling
- [x] Persistent volumes for PostgreSQL, Redis, Elasticsearch, ChromaDB, Ollama models
- [x] Makefile with developer-friendly commands
- [x] Environment file template (`.env.example`)
- [x] Seed data script with 6 realistic sample RFPs
- [x] Health check script

---

## Quick Start

### Prerequisites
- Docker ≥ 24.0 and Docker Compose ≥ 2.24
- 16 GB RAM recommended (Ollama LLM)
- 20 GB disk space (Docker images + data)

### 1. Clone and configure

```bash
git clone https://github.com/your-org/govprocure-ai.git
cd govprocure-ai
cp .env.example .env
# Edit .env → set SAM_GOV_API_KEY and SECRET_KEY
```

### 2. Start everything

```bash
make up-build        # Build images and start all services
# or
bash scripts/start.sh --build
```

This starts:
- PostgreSQL, Redis, Elasticsearch, ChromaDB
- Ollama (pulls `llama3` and `nomic-embed-text` models — ~5 GB, first run only)
- FastAPI backend on **:8000**
- Celery workers (ai, crawler, processing, search)
- Next.js frontend on **:3000**
- Nginx reverse proxy on **:80**
- Flower task monitor on **:5555**
- Kibana on **:5601**

### 3. Access the platform

| Service | URL |
|---------|-----|
| **Dashboard** | http://localhost:3000 |
| **API** | http://localhost:8000 |
| **API Docs** | http://localhost:8000/docs |
| **Flower** | http://localhost:5555 |
| **Kibana** | http://localhost:5601 |

### 4. Seed sample data (optional)

```bash
make seed
```

### 5. Run crawlers

```bash
make crawl-all        # Trigger all portal crawlers
make analyze-all      # Run AI analysis on opportunities
make sync-es          # Sync Elasticsearch index
```

---

## API Reference

### Opportunities
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/rfps` | List opportunities (paginated, filtered) |
| GET | `/api/rfps/recommendations` | AI bid recommendations |
| GET | `/api/rfps/{id}` | Full opportunity details + analysis + docs |
| POST | `/api/rfps` | Manually create opportunity |
| PATCH | `/api/rfps/{id}` | Update opportunity |
| POST | `/api/rfps/analyze` | Queue AI analysis task |
| POST | `/api/rfps/generate-proposal` | Queue proposal generation |
| GET | `/api/rfps/{id}/proposals` | Get proposal drafts for opportunity |

### Search
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/search/rfps` | Full-text Elasticsearch search |

### Proposals
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/proposals` | List all proposal drafts |
| GET | `/api/proposals/{id}` | Get proposal |
| PATCH | `/api/proposals/{id}` | Update (reviewer edits, status) |
| DELETE | `/api/proposals/{id}` | Delete proposal |

### Tasks & System
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/tasks/{task_id}` | Poll Celery task status |
| POST | `/api/tasks/trigger/crawl-all` | Trigger all crawlers |
| POST | `/api/tasks/trigger/analyze-all` | Trigger AI analysis |
| POST | `/api/tasks/trigger/sync-elasticsearch` | Sync ES index |
| GET | `/api/health` | Basic health check |
| GET | `/api/health/full` | Full service health (DB, ES, Chroma, Celery, Ollama) |

---

## Data Models

### RFPOpportunity
Core opportunity record capturing all procurement metadata: title, agency, type, status, domain, dates, financial value, NAICS/PSC codes, contact info, document URLs, AI analysis flags, and relevance scores.

### RFPAnalysis
AI-generated analysis linked 1-to-1 with an opportunity: contract summary, technical requirements, compliance standards, evaluation criteria, deliverables, domain classification, and 5-factor relevance scoring (service alignment, compliance, value, deadline, overall).

### ProposalDraft
AI-generated proposal sections linked to an opportunity: executive summary, technical approach, compliance statement, risk mitigation, implementation timeline (phases), and cost structure template (categories with ranges).

### RFPDocument
Solicitation documents linked to an opportunity: file metadata, download/extraction status, page count, raw text, and chunk count for vector indexing.

---

## AI Scoring Algorithm

Each opportunity receives a weighted composite score (0–10):

| Factor | Weight | Description |
|--------|--------|-------------|
| Service Alignment | 35% | LLM-assessed alignment with company's services |
| Compliance | 25% | Match with company certifications (FedRAMP, CMMC, etc.) |
| Contract Value | 20% | Estimated value within company's preferred range |
| Deadline Feasibility | 20% | Time remaining vs. proposal preparation requirements |

**Recommendation thresholds:**
- `BID` — score ≥ 7.5
- `REVIEW` — score 5.0–7.4
- `NO_BID` — score < 5.0

---

## Configuration

Key environment variables (see `.env.example` for full list):

```bash
SAM_GOV_API_KEY=          # SAM.gov API key for live data
SECRET_KEY=               # JWT secret (random 64-char string)
COMPANY_NAME=             # Your company name for AI scoring
COMPANY_SERVICES=         # Comma-separated services
COMPANY_CLEARANCES=       # Comma-separated security clearances
OLLAMA_MODEL=llama3       # LLM model (llama3 recommended)
```

---

## Development

### Run locally (without Docker)

```bash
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
