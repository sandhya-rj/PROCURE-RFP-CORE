# AI Contract: API Law and Schema Contract

Status: binding
Version: 1.0
Applies to endpoint: /api/agent/run

## 1. Request Contract

Request body:
{
	"query": "string"
}

Request requirements:
1. query is required and must be a non-empty string after trim.
2. Maximum query length must be enforced by API limits.
3. Invalid request body returns validation error, not internal server error.

## 2. Response Contract

Response body shape:
{
	"opportunities": [
		{
			"opportunity_id": "string",
			"title": "string",
			"agency": "string",
			"source_url": "string",
			"match_score": 0.0,
			"decision": "PURSUE | REVIEW | SKIP | BID",
			"reasoning": ["string"],
			"confidence_explanation": ["string"],
			"risk": ["string"]
		}
	],
	"pipeline": {
		"timing_ms": {
			"retrieval": 0,
			"llm": 0,
			"total": 0
		}
	}
}

Response rules:
1. opportunities must be an array of schema-valid objects.
2. No null values for required fields.
3. source_url must be valid HTTP or HTTPS URL.
4. match_score must be numeric.
5. decision must be enum constrained.
6. reasoning, confidence_explanation, and risk must contain non-empty strings.
7. pipeline.timing_ms fields must always be present and numeric.

## 3. Contract Invariants

1. No missing required fields.
2. No malformed JSON.
3. No schema drift by renaming required fields.
4. No type drift for required field types.
5. Array members must be structurally consistent.

## 4. Contract Violation Handling

1. Invalid records are dropped before response emission.
2. Contract violations are logged as INVALID_DATA_DROPPED with details.
3. If all records become invalid and valid DB records exist, emit EMPTY_RESULT_BUG and run deterministic recovery.
4. Contract recovery must never inject fake data.

## 5. Timing and Reliability Clause

1. Retrieval timing and total timing must be measured and returned.
2. LLM timing may be zero when skipped or unavailable.
3. LLM failure cannot fail contract response generation.
4. Endpoint must maintain schema-valid response under LLM outage.

## 6. Non-Compliance Definition

Any of the following is non-compliant:
1. Missing required fields in opportunities.
2. Empty opportunities when valid DB records exist.
3. Null required fields.
4. Unbounded blocking on LLM path.
5. HTTP 500 for known query flow due to recoverable internal failure.
