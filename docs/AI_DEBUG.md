# AI Debug: Observability and Incident Rules

Status: mandatory
Purpose: guarantee full traceability and failure visibility across the AI procurement pipeline

## 1. Required Log Events

Each request must emit, in order when applicable:
1. QUERY_RECEIVED
2. EMBEDDING_TIME
3. RETRIEVAL_COUNT
4. TOP_RESULTS_IDS
5. SIMILARITY_SCORES
6. FILTERED_COUNT
7. FINAL_RESULT_COUNT
8. TOTAL_LATENCY

Log payload requirements for each event:
1. event name
2. query trace or request id
3. stage name
4. elapsed time (when applicable)
5. key numeric counters

## 2. Required Error Events

Named error events:
1. EMPTY_RESULT_BUG
2. LLM_TIMEOUT
3. INVALID_RECORD_DROPPED
4. PIPELINE_FAILURE
5. EMBEDDING_FAILURE
6. RETRIEVAL_FAILURE

Error payload requirements:
1. failure_type
2. location (module.function)
3. reason
4. exception class when available
5. recovery action

## 3. Logging Severity Rules

1. info: normal pipeline stages and metrics
2. warning: recoverable degradation, fallback, or budget guard events
3. error: stage failures requiring deterministic recovery
4. critical: unrecoverable failures that could impact availability

## 4. No Silent Failure Policy

1. Any exception in retrieval, ranking, validation, or enrichment must be logged.
2. Swallowed exceptions without logs are prohibited.
3. Best-effort operations may continue only after explicit warning log.

## 5. Timing Metrics Requirements

1. retrieval_ms: deterministic retrieval duration
2. llm_ms: LLM enrichment duration (0 if skipped)
3. total_ms: full request duration

All timing values must be non-negative integers.

## 6. Auditability

For post-incident analysis, logs must be sufficient to answer:
1. what query was received
2. how many candidates were retrieved
3. how many were dropped and why
4. whether LLM participated
5. why final count was N
6. where latency budget was spent