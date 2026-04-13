# AI Failure Modes: Detection and Recovery Matrix

Status: mandatory
Purpose: define deterministic handling for high-risk production failures

## 1. LLM Timeout

Cause:
1. local model overload
2. runtime timeout budget exceeded
3. downstream LLM transport errors

Detection:
1. asyncio timeout in LLM invocation
2. timeout logs with stage context
3. repeated timeout failures triggering breaker

Recovery Strategy:
1. emit LLM_TIMEOUT event
2. skip LLM enrichment for request
3. continue deterministic pipeline
4. apply circuit breaker after repeated failures

## 2. Empty Retrieval

Cause:
1. retrieval thresholds too strict
2. vector index stale or unavailable
3. filtering eliminated valid candidates

Detection:
1. RETRIEVAL_COUNT equals 0
2. FINAL_RESULT_COUNT equals 0 while DB has valid records
3. EMPTY_RESULT_BUG event emitted

Recovery Strategy:
1. remove hard threshold filtering in retrieval path
2. backfill from deterministic top-ranked candidates
3. enforce minimum 5 records when valid DB records exist

## 3. Invalid Database Records

Cause:
1. missing required fields in source data
2. malformed URLs
3. inconsistent ingestion metadata

Detection:
1. validation gate drops records
2. INVALID_RECORD_DROPPED logs include field failures

Recovery Strategy:
1. drop invalid records only
2. continue with valid records
3. emit aggregate dropped count metrics

## 4. Embedding Failure

Cause:
1. embedding model unavailable
2. model loading error
3. vector generation exception

Detection:
1. EMBEDDING_FAILURE event
2. exception in embedding stage

Recovery Strategy:
1. use deterministic lexical fallback ranking
2. return best valid candidates from fallback strategy
3. preserve schema-valid response

## 5. API Crash or Pipeline Exception

Cause:
1. uncaught exception in service layer
2. malformed intermediate payload
3. infrastructure dependency disruption

Detection:
1. PIPELINE_FAILURE logs with stack context
2. elevated HTTP 5xx in known flows

Recovery Strategy:
1. catch and map recoverable exceptions to controlled response path
2. preserve known-flow availability with deterministic output when possible
3. never emit partial malformed payloads

## 6. Verification of Recovery

Recovery is valid only if:
1. response schema remains valid
2. logs contain named failure and recovery event
3. no fake or placeholder records are generated
4. mandatory query tests pass without crash