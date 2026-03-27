# Product Memory: Autonomous Government Procurement Intelligence Platform

## Product Identity
This is a full production-grade end-to-end procurement intelligence system.
It is not an MVP, prototype, or exploratory stack.
It is the operating layer for ingestion, analysis, decisioning, prioritization, and execution planning across government opportunities.

## System Purpose
Convert fragmented procurement data into deterministic, explainable, and operationally actionable bid decisions that can be executed by real teams under real capacity constraints.

## Primary User Outcomes
- Reliable end-to-end opportunity processing from source URL to execution-ready recommendation.
- Deterministic bid/no-bid/conditional decisions with auditable rationale.
- Team-aware prioritized portfolio that is feasible to execute.
- Continuous learning from win/loss feedback without sacrificing deterministic controls.

## Canonical Pipeline Stages
1. Crawl and Ingest: collect opportunities/documents from sources (SAM.gov first, extensible adapters).
2. Extract and Normalize: parse documents to structured text with deterministic fallbacks.
3. Chunk and Index: persist chunks to PostgreSQL and semantic index in ChromaDB.
4. Analyze: LLM-assisted extraction with strict parsing and fallback behavior.
5. Score and Decide: deterministic decision engine overlays for fit, blockers, effort, ROI, confidence.
6. Search and Retrieve: Elasticsearch + vector retrieval for downstream reasoning and triage.
7. Prioritize and Plan: capacity-aware ranking, timeline simulation, and execution plan generation.
8. Feedback and Calibrate: adjust win probability and weights based on historical outcomes.

## Module Responsibilities
- FastAPI: synchronous API orchestration, request validation, response contracts.
- Celery: asynchronous processing for crawling, extraction, analysis, indexing, and heavy workloads.
- PostgreSQL: source of truth for opportunities, analyses, contacts, profiles, and feedback.
- ChromaDB: semantic similarity layer for document and profile retrieval.
- Elasticsearch: operational search, filtering, and retrieval performance.
- LLM Analysis Layer: semantic interpretation and structured extraction.
- Deterministic Decision Engine: blocker enforcement, confidence grounding, explainability, and policy-safe outcomes.

## Strict Non-Goals
- No unnecessary framework introduction (no CrewAI, no Kafka, no LangGraph) unless explicitly requested.
- No framework-driven rewrites of stable modules.
- No pseudo-code or partial logic in production paths.
- No non-deterministic decision output without traceable rationale.

## SYSTEM PRIORITY ORDER
1. System runs end-to-end
2. Deterministic outputs
3. Reliability > features
4. Observability
5. Then optimization

## Product Integrity Constraints
- All outputs must remain schema-valid and operationally actionable.
- All critical paths must have fallback behavior.
- Explainability is mandatory for recommendation and prioritization outputs.
- Runtime stability takes precedence over feature expansion.
