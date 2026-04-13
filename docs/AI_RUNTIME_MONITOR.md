# AI Runtime Monitor: Live Reliability and Correctness Watcher

Status: mandatory
Purpose: continuously measure runtime quality and trigger autonomous corrective actions

## 1. Live Monitoring Metrics

Mandatory metrics:
1. query success rate
2. retrieval latency
3. total latency
4. error rate
5. empty response count
6. LLM timeout rate
7. validation-drop count

## 2. Monitoring Windows

Required windows:
1. 1-minute near-real-time
2. 5-minute operational
3. 30-minute stability trend

Window outputs must include baseline deltas and anomaly flags.

## 3. Alert Rules

Trigger alerts when:
1. error rate > 5%
2. empty responses > 0 with DB records present
3. latency exceeds threshold (total > 5s or retrieval > 1s)
4. static-output anomaly appears

Alert actions:
1. TRIGGER_ALERT event
2. TRIGGER_DEBUG_AGENT event
3. switch runtime to safe mode when needed

## 4. Runtime Auto-Actions

On severe anomaly:
1. disable unstable LLM path temporarily
2. enforce deterministic-only enrichment defaults
3. keep service available
4. continue mandatory telemetry

## 5. Required Runtime Events

1. RUNTIME_METRIC_SNAPSHOT
2. RUNTIME_ALERT_RAISED
3. RUNTIME_SAFE_MODE_ENABLED
4. RUNTIME_SAFE_MODE_CLEARED
5. RUNTIME_INCIDENT_RESOLVED

## 6. Monitor-to-Debug Contract

When invoking Debug Agent provide:
1. stage
2. query sample
3. metric breaches
4. anomaly flags
5. recent output fingerprints
6. attempted mitigation

## 7. Self-Validation Requirement

Monitor must validate monitor data itself:
1. reject malformed telemetry
2. detect missing metric pipelines
3. emit MONITOR_PIPELINE_FAILURE when telemetry path is broken

No silent monitor failure is allowed.
