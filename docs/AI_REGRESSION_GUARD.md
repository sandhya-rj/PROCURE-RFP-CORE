# AI Regression Guard: Automatic Drift and Failure Blocker

Status: mandatory
Purpose: detect and block quality, behavior, and performance regressions before user impact escalates

## 1. Regression Detection Scope

Guard continuously tracks:
1. output patterns
2. latency drift
3. result count changes
4. static output across distinct queries
5. empty-response incidents

## 2. Regression Signals

Primary signals:
1. same result IDs across changed queries
2. sudden drop to zero or near-zero valid results
3. latency spike beyond threshold baseline
4. repeated invalid-record drops

Secondary signals:
1. abnormal decision distribution shift
2. rising LLM timeout ratio
3. reduced agency/title diversity

## 3. Trigger Rules

If any trigger fires:
1. FLAG_REGRESSION
2. block release or runtime promotion
3. emit incident log with evidence
4. activate auto-debug and safe-mode fallback

Hard triggers:
1. static results across mandatory queries
2. empty output with valid DB records
3. sustained total latency > 5s

## 4. Automated Incident Actions

On trigger:
1. capture previous fingerprint baseline
2. compare against current run
3. isolate likely failing stage
4. enforce safe-mode execution
5. mark deployment as BLOCKED

## 5. Revert Strategy

Policy target:
1. revert last change automatically in CI/CD-integrated environments
2. if automatic source revert unavailable in runtime-only context, disable unstable components and pin safe path

Runtime equivalent of revert:
1. disable unstable LLM enrichment path
2. lock deterministic retrieval + validation mode
3. preserve availability while preventing bad outputs

## 6. Required Incident Logs

1. REGRESSION_DETECTED
2. REGRESSION_BLOCK_APPLIED
3. REGRESSION_SAFE_MODE_ENABLED
4. REGRESSION_RECOVERY_STATUS

Each log must include:
1. query
2. anomaly flags
3. baseline vs current metrics
4. mitigation action

## 7. Exit Criteria from Regression State

Regression state may clear only after:
1. mandatory test engine pass
2. latency within threshold
3. diversity/static checks pass
4. no empty-result incident in validation window
