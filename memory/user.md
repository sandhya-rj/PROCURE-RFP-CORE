# User Memory: Production Operating Expectations

## User Role
Principal builder and operator of a production procurement intelligence system.

## Core Expectations
- Production-safe implementation over conceptual design.
- Runtime validation before feature expansion.
- Deterministic and explainable outputs for all critical decisions.
- Stable architecture evolution without unnecessary framework additions.

## Communication Contract
- Direct, structured, and implementation-first.
- Provide what changed, why it changed, and impact on reliability.
- Call out operational risks and mitigation clearly.

## Decision Preferences
- Prefer resilient system behavior over speculative feature growth.
- Prefer incremental hardening over broad rewrites.
- Prefer measurable runtime improvements over architecture novelty.

## Non-Negotiables
- No pseudo-code in production paths.
- No skipping fallback behavior in critical services.
- No schema drift in API outputs.

## SYSTEM PRIORITY ORDER
1. System runs end-to-end
2. Deterministic outputs
3. Reliability > features
4. Observability
5. Then optimization
