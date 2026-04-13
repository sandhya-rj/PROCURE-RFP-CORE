# AI Pipeline: Deterministic Execution Flow

Status: mandatory
Purpose: define executable, observable, and recoverable request flow for procurement intelligence

## Stage 1: Query Input

Actions:
1. Trim and validate input query.
2. Reject empty query with validation error.
3. Emit QUERY_RECEIVED log with normalized query and trace id.

Guards:
1. No execution continues on invalid query.
2. No hidden coercion to default query without log.

## Stage 2: Embedding

Actions:
1. Generate query embedding using configured embedding model.
2. Measure and log embedding time as EMBEDDING_TIME.

Guards:
1. Embedding failure must log EMBEDDING_FAILURE.
2. On embedding failure, trigger deterministic retrieval fallback path.

## Stage 3: Vector Retrieval

Actions:
1. Perform FAISS or vector matrix similarity search.
2. Request candidate pool with top_k >= 10 for downstream ranking stability.
3. Log RETRIEVAL_COUNT and TOP_RESULTS_IDS.

Guards:
1. Retrieval stage must not depend on LLM availability.
2. Hard similarity cutoffs that can zero out results are prohibited.
3. If retrieval returns empty while DB has records, trigger EMPTY_RESULT_BUG recovery.

## Stage 4: Ranking

Actions:
1. Compute deterministic relevance using semantic and keyword signals.
2. Sort by relevance and recency.
3. Log SIMILARITY_SCORES for top candidates.

Guards:
1. Ranking must be deterministic and reproducible.
2. LLM score cannot control candidate eligibility.

## Stage 5: Filtering

Actions:
1. Remove only invalid records (missing required contract fields).
2. Preserve all valid records.
3. Log FILTERED_COUNT and invalid reasons.

Guards:
1. Over-filtering based on heuristic thresholds is prohibited.
2. Every dropped record requires INVALID_DATA_DROPPED log.

## Stage 6: Result Guarantee

Actions:
1. Enforce minimum response count of 5 when valid DB records exist.
2. If post-filter results < 5, fill with next-best valid candidates from deterministic retrieval buffer.
3. Log FINAL_RESULT_COUNT.

Guards:
1. Never fabricate records.
2. Never return empty response when valid records exist.

## Stage 7: LLM Enrichment (Optional)

Actions:
1. Attempt LLM enrichment for reasoning, confidence_explanation, and risk only.
2. Enforce timeout, retry limit, and circuit breaker.
3. Log LLM latency and failures explicitly.

Guards:
1. LLM must never block deterministic response completion.
2. LLM failure must not crash or invalidate response.

## Stage 8: Validation

Actions:
1. Run strict response contract validation.
2. Drop invalid records.
3. If all dropped and DB has valid records, trigger EMPTY_RESULT_BUG deterministic recovery.

Guards:
1. No schema violation may pass to client.
2. Validation cannot be bypassed.

## Stage 9: Response

Actions:
1. Return schema-valid JSON response.
2. Include timing_ms for retrieval, llm, total.
3. Log TOTAL_LATENCY and response count.

Guards:
1. No null required fields.
2. No partial opportunity objects.

## Deterministic Recovery Order

When failures occur, recovery order is fixed:
1. Use cached or immediate deterministic retrieval candidates.
2. Skip LLM stage if unavailable or timed out.
3. Validate and emit best valid records.
4. Log failure and recovery events.

## Required Verification for Any Pipeline Change

1. Run mandatory queries: cyber security, healthcare AI, random nonsense.
2. Report count, ids, timing_ms.
3. Confirm schema-valid output for each query.