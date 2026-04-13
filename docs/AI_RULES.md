# AI Rules: Master Control Law

Status: mandatory and enforceable
Scope: all production code paths for ingestion, retrieval, analysis, and response generation
Applies to: backend API, service layer, async workers, LLM integration, and validation gates

## 1. System Guarantees

1. API must return opportunities when persisted valid records exist.
2. Minimum response size is 5 opportunities for discovery flows when the database contains valid records.
3. Known user flows must not return HTTP 500. Known flows include opportunity discovery and RFP analysis endpoints.
4. Retrieval execution must never depend on LLM availability.
5. LLM execution must never block deterministic response completion.
6. System must degrade gracefully by returning deterministic outputs with explicit degradation metadata and logs.
7. Every response must include measurable timing fields for retrieval, llm, and total duration.
8. Every failure must be observable, named, and traceable to location and reason.

Compliance evidence required:
- structured logs for query, retrieval, filtering, validation, and response stages
- deterministic response object generation without LLM dependency
- test outputs for mandatory validation queries

## 2. Architecture Principles

1. Retrieval-first architecture is mandatory.
2. Vector similarity search is primary retrieval strategy.
3. Keyword/token overlap is secondary ranking signal.
4. LLM is optional enrichment only.
5. Critical path decisions and score eligibility use deterministic logic.
6. LLM output cannot authorize or suppress retrieval results.
7. Pipeline stages must be independently observable and timed.

Architecture order of operations:
1. Validate input
2. Build embedding/query features
3. Retrieve top candidates
4. Rank and filter deterministically
5. Guarantee minimum output when valid records exist
6. Optionally enrich with LLM
7. Validate schema and integrity
8. Return response with timing and trace metadata

## 3. Data Integrity Rules

Every emitted opportunity object must include valid values for:
1. opportunity_id: non-null, non-empty, unique within response
2. title: non-empty string
3. agency: non-empty string
4. source_url: valid HTTP or HTTPS URL
5. match_score: numeric and normalized to 0..100
6. decision: one of BID, REVIEW, SKIP, PURSUE
7. reasoning: non-empty list of non-empty strings

Integrity handling:
1. If any required field is missing or invalid, drop the record.
2. Log INVALID_DATA_DROPPED with record id, field violations, and source context.
3. Continue pipeline with remaining valid records.
4. If all records are invalid and database has valid records, trigger EMPTY_RESULT_BUG workflow.

## 4. Response Guarantees

1. No null for required contract fields.
2. No partial opportunity objects in response array.
3. Empty opportunities array is allowed only when database has no valid records.
4. All responses must conform to schema model and API contract.
5. JSON must be valid, parseable, and structurally consistent.

Response consistency rules:
1. Arrays must contain homogeneous object shape.
2. No schema drift in field names or required field types.
3. Pipeline timing object must always exist for successful responses.

## 5. LLM Usage Rules

Allowed LLM responsibilities:
1. reasoning enrichment
2. confidence explanation generation
3. risk narrative generation
4. concise summarization

Disallowed LLM responsibilities:
1. candidate retrieval
2. candidate filtering authority
3. deterministic score ownership
4. critical control flow gate decisions

Operational constraints:
1. Per invocation timeout must be <5 seconds.
2. Maximum retries: 2 total attempts.
3. Circuit breaker required for repeated failures.
4. Failures must emit LLM_TIMEOUT or LLM_FAILURE with reason.
5. On failure, deterministic response path must proceed.

## 6. Performance Rules

1. Total request latency target: <5 seconds.
2. Retrieval stage target: <1 second.
3. LLM stage is optional and must not stall response.
4. Request path must enforce LLM budget guardrails.
5. Any stage overrun must be logged with timing and stage name.

Performance evidence:
1. pipeline.timing_ms.retrieval
2. pipeline.timing_ms.llm
3. pipeline.timing_ms.total
4. logged stage durations for every request

## 7. Failure Rules

No silent failures are allowed.

Every failure log must include:
1. failure_type
2. service or function location
3. reason
4. query trace or request context
5. recovery action taken

Required named failure events:
1. EMPTY_RESULT_BUG
2. LLM_TIMEOUT
3. INVALID_DATA_DROPPED
4. PIPELINE_FAILURE
5. RETRIEVAL_DEGRADED

Failure handling order:
1. Log with structured payload
2. Apply deterministic recovery
3. Validate output
4. Return controlled response

## 8. Strict Prohibitions

Prohibited in production path:
1. fake results
2. hardcoded opportunities
3. random outputs
4. bypassed validation
5. ignored errors
6. silent data dropping without logs
7. schema-breaking response shortcuts

## 9. Verification Protocol

Every change touching retrieval, ranking, or response output must include:
1. log evidence for required events
2. schema validation pass
3. three mandatory query test outputs
4. latency metrics for each test query

Mandatory test queries:
1. cyber security
2. healthcare AI
3. random nonsense

## 10. Enforcement Clause

Any code violating this law is non-compliant and must be corrected before release.
Release gate conditions:
1. no known-flow HTTP 500
2. no silent fallback
3. schema-valid response
4. deterministic retrieval availability
5. verifiable logs and timing
