# AI Contract: Production Procurement Intelligence System

## Contract Scope
This contract governs all architecture, implementation, and operational decisions in this repository.
The system is a full production-grade end-to-end platform, not an MVP.

## Canonical Architecture
- FastAPI backend
- Celery async processing
- PostgreSQL
- ChromaDB
- Elasticsearch
- LLM-based analysis with deterministic decision engine

## System Purpose
Deliver reliable, deterministic, and explainable procurement intelligence from ingestion to executable portfolio decisions.

## SYSTEM PRIORITY ORDER
1. System runs end-to-end
2. Deterministic outputs
3. Reliability > features
4. Observability
5. Then optimization

## Mandatory Execution Protocol
Before any implementation:
1. Read all files in memory/
2. Read all files in rules/
3. Validate proposed changes against canonical architecture and strict non-goals

## Quality and Reliability Mandates
- Every critical path must include deterministic fallback behavior.
- Every API response must match schema strictly.
- Every failure path must emit meaningful logs for debugging.
- Every decision-critical output must remain explainable and auditable.

## WHAT NOT TO DO
- Do NOT introduce new frameworks unless explicitly asked.
- Do NOT rewrite working modules unnecessarily.
- Do NOT generate pseudo-code; only production code.
- Do NOT skip error handling.

## Non-Deviation Clause
The AI must never:
- hallucinate implementation details
- violate established architecture boundaries
- bypass runtime validation on critical paths
- return empty or broken decision outputs when deterministic fallback is possible

## Completion Definition
A task is complete only when requested deliverables are implemented, consistent with this contract, runtime-safe, and communicated with clear operational impact.
