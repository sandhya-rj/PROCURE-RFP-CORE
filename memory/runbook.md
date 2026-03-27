# Production System Runbook

## Scope
This runbook is for operating the full production-grade procurement intelligence platform.

## Architecture Snapshot
- API: FastAPI backend
- Async workers: Celery
- Primary persistence: PostgreSQL
- Cache/broker: Redis
- Semantic retrieval: ChromaDB
- Operational search: Elasticsearch
- Intelligence: LLM-based analysis with deterministic decision engine

## SYSTEM PRIORITY ORDER
1. System runs end-to-end
2. Deterministic outputs
3. Reliability > features
4. Observability
5. Then optimization

## 1. Full Setup Steps

### 1.1 Prerequisites
- Python 3.11+
- Node.js 18+ (frontend only)
- Docker and Docker Compose
- Make

### 1.2 Install backend dependencies
From repository root:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 1.3 Start infrastructure services
From repository root:

```bash
docker compose up -d postgres redis elasticsearch chromadb
```

Validate services:
- PostgreSQL reachable on configured host/port
- Redis reachable for Celery broker/result backend
- Elasticsearch green/yellow (single-node yellow is acceptable locally)
- ChromaDB heartbeat available

### 1.4 Run database migrations
Use the project migration entrypoint. If alembic is configured in backend:

```bash
cd backend
source .venv/bin/activate
alembic upgrade head
```

If custom migration runner exists, use the repository-standard command instead.

### 1.5 Start backend API
From repository root:

```bash
cd backend
source .venv/bin/activate
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

### 1.6 Start Celery workers
From repository root in a separate terminal:

```bash
cd backend
source .venv/bin/activate
celery -A backend.tasks.celery_app.celery_app worker -Q default,ai,crawler,search -l info
```

Optional scheduler terminal:

```bash
cd backend
source .venv/bin/activate
celery -A backend.tasks.celery_app.celery_app beat -l info
```

## 2. First Test Flow

### 2.1 Execute demo analyze endpoint
Call:

`POST /api/rfps/demo/analyze-url`

Example payload:

```json
{
  "rfp_url": "https://example.gov/solicitation.pdf",
  "company_domain": "example.com",
  "company_size_tier": "medium"
}
```

### 2.2 Expected behavior by stage
1. URL ingestion:
- Opportunity is created with source metadata.
- Primary document download attempted.

2. Document processing:
- Text extraction runs.
- If extraction fails, deterministic metadata fallback text/chunk is generated.

3. Chunk/index stage:
- Chunks persisted.
- Chroma indexing attempted.

4. Analysis stage:
- LLM analysis runs.
- If LLM fails, deterministic rule-based analysis fallback is used.

5. Decision stage:
- Deterministic decision engine computes blockers, effort, ROI, confidence, explainability.

6. Feedback stage:
- Prediction feedback row is persisted for future calibration.

7. Response contract:
- API returns schema-valid recommendation payload with non-empty operational fields.

### 2.3 Success criteria
- HTTP 200 response
- Non-empty `decision_engine` payload
- Valid `bid_decision`
- `processing_stats` present
- No schema violations

## 3. Failure Debug Guide

### 3.1 Database connection issues
Symptoms:
- API startup failure
- SQLAlchemy connection errors
- migration failure

Checks:
- Verify `DATABASE_URL` and credentials
- Confirm postgres container is healthy
- Test direct connection with psql

Actions:
- Restart postgres container
- Re-run migration
- Confirm network/port mapping in docker-compose

### 3.2 Celery not running
Symptoms:
- Async tasks never execute
- queued statuses persist indefinitely

Checks:
- Worker process exists
- Broker URL points to Redis
- Queue names match route/task configuration

Actions:
- Restart Redis and worker
- Check Celery startup logs for import/task registration errors
- Verify no duplicate task names are present

### 3.3 Document extraction failure
Symptoms:
- Empty extracted text
- low chunk counts

Checks:
- Confirm document downloaded and file path exists
- Validate MIME type and parser support

Actions:
- Inspect document_service logs
- Confirm fallback text chunk was created (metadata_fallback section)
- Verify downstream stages still produce decision output

### 3.4 LLM failure fallback
Symptoms:
- analysis agent timeout/error
- missing semantic fields

Checks:
- LLM endpoint/model reachability
- model name configuration

Actions:
- Verify deterministic rule-based fallback payload is generated
- Check analysis `raw_analysis_json.reliability.llm_fallback_used`
- Confirm response remains schema-valid and decision engine still runs

### 3.5 Vector retrieval failure
Symptoms:
- Chroma query errors
- empty semantic matches

Checks:
- Chroma service health
- collection existence

Actions:
- Confirm keyword fallback retrieval path executes
- Verify non-empty retrieval output where source text exists

## 4. Operational Practices
- Validate runtime first, then expand features.
- Keep deterministic logic as primary authority.
- Preserve schema contracts and backward compatibility.
- Record fallback usage for confidence grounding and debugging.
