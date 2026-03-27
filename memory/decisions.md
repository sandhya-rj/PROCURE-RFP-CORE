# Decision Memory: Production Architecture and Operating Decisions

These decisions are active production constraints for this repository.

## Decision 1: End-to-End Runtime Integrity Is Mandatory
Status: Locked

Implication:
No feature is considered complete unless crawl, processing, analysis, decisioning, and API delivery work as one continuous flow.

## Decision 2: Deterministic Decision Layer Is Mandatory
Status: Locked

Implication:
LLM output may inform extraction, but final decision-critical outputs must pass deterministic checks and thresholds.

## Decision 3: Canonical Stack Is Fixed Unless Explicitly Changed
Status: Locked

Stack:
- FastAPI
- Celery
- PostgreSQL
- ChromaDB
- Elasticsearch
- LLM analysis + deterministic engine

Implication:
No framework changes without explicit instruction.

## Decision 4: Reliability Before Feature Expansion
Status: Locked

Implication:
Runtime validation, fallback behavior, and recovery paths are required before adding net-new feature scope.

## Decision 5: No Unnecessary Framework Introduction
Status: Locked

Explicitly prohibited unless requested:
- CrewAI
- Kafka
- LangGraph

## Decision 6: No Duplicate Task Definitions
Status: Locked

Implication:
Celery task names must be unique and stable to prevent runtime collisions.

## Decision 7: Schema-Strict Output Contracts
Status: Locked

Implication:
All API outputs must remain schema-valid; no partial/shape-drifting responses are allowed.

## Decision 8: Explainability and Auditability
Status: Locked

Implication:
Every recommendation must include interpretable rationale, confidence basis, and fallback traceability where applicable.

## Decision 9: Fallback Behavior for Critical Dependencies
Status: Locked

Implication:
Document extraction, LLM analysis, and vector retrieval must have deterministic fallback outputs to prevent empty responses.

## Decision 10: Feedback-Driven Calibration With Deterministic Boundaries
Status: Locked

Implication:
Historical outcomes may adjust weights/probabilities but cannot bypass deterministic constraints.

## SYSTEM PRIORITY ORDER
1. System runs end-to-end
2. Deterministic outputs
3. Reliability > features
4. Observability
5. Then optimization
