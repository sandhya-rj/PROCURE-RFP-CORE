# Architecture Memory: Production System Design Contract

## Architecture Objective
Operate a stable, production-grade procurement intelligence platform that reliably executes the full lifecycle from ingestion to actionable execution plans.

## Canonical Production Architecture
- FastAPI backend API layer
- Celery asynchronous processing layer
- PostgreSQL transactional persistence
- ChromaDB vector retrieval layer
- Elasticsearch operational search layer
- LLM-based analysis with deterministic decision overlays

## Pipeline Stages (Mandatory)
1. Source ingestion and normalization
2. Document extraction and fallback normalization
3. Section detection and chunk creation
4. Vector indexing and retrieval enablement
5. LLM-assisted analysis with strict structured parsing
6. Deterministic decisioning (blockers, effort, ROI, confidence)
7. Team-aware prioritization and scheduling simulation
8. Feedback-driven calibration and re-ranking

## Module Responsibilities

### FastAPI
- Validate all inputs at request boundaries.
- Return schema-compliant outputs only.
- Orchestrate synchronous execution-safe flows.

### Celery
- Run async long-running tasks (crawl, process, index, analyze).
- Maintain retry-safe and idempotent behavior.
- Avoid duplicate task definitions and name collisions.

### PostgreSQL
- Store authoritative entities: opportunities, documents, analyses, chunks, contacts, company profiles, decision feedback.
- Support auditability for deterministic decisions and fallback usage.

### ChromaDB
- Store semantic representations for chunk/profile retrieval.
- Provide deterministic fallback when vector calls fail.

### Elasticsearch
- Provide operational search and filtering at scale.
- Support dashboard retrieval and fast shortlist operations.

### Analysis and Decision Layers
- LLM layer: semantic extraction and synthesis.
- Deterministic layer: enforce blockers, confidence grounding, ROI/effort logic, and strict explainability.

## Non-Goals
- No new framework adoption without explicit request.
- No architecture rewrites of stable modules without production incident justification.
- No replacement of deterministic decision gates with pure LLM output.

## SYSTEM PRIORITY ORDER
1. System runs end-to-end
2. Deterministic outputs
3. Reliability > features
4. Observability
5. Then optimization

## Operational Guardrails
- Every stage must provide fallback behavior.
- Every failure must emit useful logs and preserve traceability.
- Every output contract must stay backward compatible or be explicitly versioned.
- Runtime safety is favored over feature velocity.
