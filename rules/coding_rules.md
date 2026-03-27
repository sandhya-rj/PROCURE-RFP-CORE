# Coding Rules: Production-Grade Implementation Standard

## Core Standard
All code generation must produce complete, runnable, production-quality implementations aligned with the architecture memory and decision memory.

## Development Gate (Mandatory)
- NO feature expansion before runtime validation.
- Validate current end-to-end behavior before adding net-new capability.

## Mandatory Code Properties

### Complete
Implement full logic paths, including success and failure states.

### Runnable
Generated code must compile/run in project context with valid imports and realistic execution behavior.

### Runtime-validated
New functionality must be verified against actual execution paths, not only static assumptions.

### Modular
Respect existing boundaries and responsibilities:
- crawler concerns in crawler/services
- processing concerns in document pipeline
- analysis and scoring concerns in intelligence/agent layers
- API concerns in route and schema layers

### Clean
Use consistent naming, deterministic flow, and readable structure.

## Prohibited Patterns

### No TODO placeholders
Never leave TODO, FIXME, stub methods, or intentionally incomplete blocks in delivered code.

### No pseudocode
Deliver real implementation, not conceptual outlines.

### No error handling gaps
Every external call, parse boundary, and persistence boundary must have explicit error handling.

### No architecture drift
Do not introduce contradictory patterns that violate memory/architecture principles.

### No duplicate task definitions
Do not define Celery tasks with duplicate names or overlapping registrations.

## Required Engineering Practices

### Every new feature must include
- Input validation
- Fallback logic
- Logging for normal and failure paths

### Validation at boundaries
Validate incoming data and model outputs with strict schemas.

### Explicit failure behavior
Return meaningful errors and avoid silent failures in critical paths.

### Deterministic decision overlays
For AI-driven logic, preserve deterministic scoring and threshold controls.

### Observability
Ensure logs and status signals are sufficient for operational debugging.

### Strict schema output compliance
All returned payloads must match declared schemas exactly.

### Idempotent-safe task behavior
Background tasks should tolerate retries without data corruption.

## SYSTEM PRIORITY ORDER
1. System runs end-to-end
2. Deterministic outputs
3. Reliability > features
4. Observability
5. Then optimization

## Code Review Checklist (Self-Enforced)
- Is implementation complete?
- Is it runnable in this repo context?
- Are failure paths covered?
- Is output aligned with product and architecture memory?
- Did complexity stay minimal for current phase?

If any answer is no, revise before delivering.
