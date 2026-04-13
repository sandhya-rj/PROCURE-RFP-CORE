# AI Validation: Guard Layer Specification

Status: mandatory
Purpose: enforce record and response correctness before output emission

## 1. Pre-Response Validation Checks

Before returning response:
1. opportunities.length > 0 if valid DB records exist
2. all required fields present for each record
3. no null values on required fields
4. source_url is valid HTTP/HTTPS URL
5. decision is valid enum value
6. reasoning list contains at least one non-empty item

Required fields per opportunity:
1. opportunity_id
2. title
3. agency
4. source_url
5. match_score
6. decision
7. reasoning

## 2. Validation Actions

On invalid record:
1. drop record
2. emit INVALID_RECORD_DROPPED with precise reasons
3. continue with remaining candidates

On zero valid records:
1. check whether DB has valid records
2. if yes, emit EMPTY_RESULT_BUG and invoke deterministic recovery path
3. if no, return empty opportunities with explicit informational message

## 3. URL Validation Rule

Valid source_url must:
1. include scheme http or https
2. include host/netloc
3. be non-empty after trim

## 4. Score Validation Rule

1. match_score must be numeric
2. if normalized 0..1 internally, outbound conversion must be deterministic
3. out-of-range values must be clamped and logged

## 5. Contract Consistency Validation

1. response must match API contract
2. pipeline.timing_ms must contain retrieval, llm, total
3. no extra malformed fields that break client parsing assumptions

## 6. Enforcement Rule

Validation is mandatory and cannot be bypassed by feature flags, LLM state, or exception shortcuts.