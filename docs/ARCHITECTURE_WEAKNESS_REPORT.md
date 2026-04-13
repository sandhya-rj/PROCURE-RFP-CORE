# Architecture Weakness Report

## Executive Architecture Verdict
The current system combines script-driven batch logic with API request handling in ways that are brittle under load, difficult to audit, and unsafe for multi-tenant production. Major refactoring is required before enterprise deployment.

## Structural Weaknesses

### 1) Request-Path Orchestration of Heavy Jobs
Issue
- `trajectory2/execute` triggers full pipeline execution via blocking `subprocess.run` in request lifecycle (`backend/api/routes/trajectory2_routes.py:103-111`, `:465-470`).

Impact
- Worker starvation, poor tail latency, inability to scale concurrent users.

Refactor Recommendation
- Move to asynchronous job orchestration service with durable queue (Redis streams/Celery/RQ/Kafka) and explicit job states.

### 2) File-System Contract Between API and Pipeline Script
Issue
- API reads/writes many JSON/MD/SQL files directly in run folders (`trajectory2_routes.py:480-406`).

Impact
- Tight coupling to file shape and path conventions; schema changes silently break downstream.

Refactor Recommendation
- Introduce typed domain contracts and persistent artifact metadata in DB/object storage.

### 3) In-Memory Global State in Multi-Worker Runtime
Issue
- Globals `_PIPELINE_LOCKS` and `_PIPELINE_PROC` are process-local (`trajectory2_routes.py:28`, `pipeline_control_routes.py:26`), but uvicorn runs with 2 workers (`Dockerfile.backend:62-66`).

Impact
- Lock/process coordination is inconsistent across workers.

Refactor Recommendation
- Use distributed lock + centralized scheduler state store.

### 4) Unbounded Lock Dictionary Growth
Issue
- `_PIPELINE_LOCKS.setdefault(candidate_notice_id, asyncio.Lock())` creates lock entries per notice ID (`trajectory2_routes.py:466`).

Impact
- Potential memory growth and stale lock accumulation over long-running operations.

Refactor Recommendation
- Use bounded lock registry with TTL and eviction, or move locking to external store.

### 5) Incomplete Process Management in Pipeline Control
Issue
- Process started with `stdout=PIPE` and not consumed in route module (`pipeline_control_routes.py:56-64`).

Impact
- Potential pipe backpressure/hang depending on child output volume.

Refactor Recommendation
- Stream logs to file/queue and consume stdout asynchronously.

### 6) Retrieval Architecture Mismatch vs Product Scope
Issue
- Vector cache indexes only `sam.gov` source (`discovery_service.py:779-783`, `:807-812`) despite multi-source platform narrative.

Impact
- Retrieval blind spots and inconsistent ranking quality.

Refactor Recommendation
- Unified ingestion/indexing pipeline across sources with dedupe and provenance.

### 7) Naive Domain Classification/Scoring
Issue
- Query domain falls back to first token (`discovery_service.py:1133`); domain match is keyword hit counting (`:1166-1177`).

Impact
- Low semantic robustness for domain intent and explainability drift.

Refactor Recommendation
- Replace with calibrated classifier + embedding-based domain ontology matching.

### 8) Quality Scoring Not Architecture-Grade
Issue
- Quality metrics are heuristic constants (`benchmark_rfp_pipeline.py:986-999`) and not based on executable evidence.

Impact
- False readiness signals and weak release gating.

Refactor Recommendation
- Compute quality from tests, policy checks, and requirement verification outcomes.

### 9) Generated Schema/Code Are Non-Production Scaffolds
Issue
- DB schema uses blanket `TEXT` typing (`trajectory2_routes.py:274`).
- Generated API/model code is basic stubs (`trajectory2_routes.py:313-364`).

Impact
- Artifacts are not deployable architecture outputs.

Refactor Recommendation
- Use typed schema synthesis (constraints, indexes, relationships) and framework-specific production templates.

### 10) Hardcoded Environment Paths
Issue
- `RFP_DATA_PATH` is hardcoded to local absolute path (`config.py:4`).

Impact
- Deployment portability failures and environment coupling.

Refactor Recommendation
- Centralize storage config via env vars and deployment profiles.

## Technical Debt Signals
- Monolithic frontend component (`IntelligenceConsole.tsx`, 1018 lines).
- Large pydantic deprecation footprint and fragile env parsing (pytest reported 434 warnings + config parsing failures).
- Multiple route modules not aligned to a unified auth/RBAC policy.

## Recommended Target Architecture

### Control Plane
- API Gateway + AuthN/AuthZ + tenant policy engine.
- Job Orchestrator service for long-running analyses.
- Run Registry (job state, stage timestamps, actor identity).

### Data Plane
- Multi-source ingestion bus.
- Normalized procurement document store + vector index.
- Artifact store (object storage) + metadata DB.

### Intelligence Plane
- Retrieval service with calibrated ranking/explainability.
- Generation service with grounded prompts/citations.
- Validation service with executable, semantic, and policy checks.

### Experience Plane
- Real-time event stream service (SSE/WebSocket).
- Structured artifact viewers and comparison tools.

## Refactor Sequencing (Pragmatic)
1. Extract trajectory execution into async jobs.
2. Add shared state store + distributed locking.
3. Enforce auth/RBAC/tenant checks on all routes.
4. Replace static generation/validation with grounded pipeline + real checks.
5. Migrate artifact handling to object storage + metadata DB.
6. Rebuild UI into stage-based workflow with live telemetry.

## Architecture Acceptance Criteria
- 100 concurrent job submissions without API worker starvation.
- Cross-worker determinism for job state/locks.
- No critical action endpoints accessible without scoped auth.
- Retrieval benchmarks meet precision/recall targets across all enabled sources.
- Generation outputs pass semantic + executable validation gates before export.
