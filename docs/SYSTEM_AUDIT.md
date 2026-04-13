# SYSTEM_AUDIT.md

## Scope
Trajectory 2 end-to-end production audit across frontend, backend, API integration, retrieval/orchestration, persistence, and testability.

## Audit Method
- Static architecture/code inspection across frontend and backend runtime paths.
- Runtime smoke checks for process startup and HTTP reachability.
- Build/type checks for frontend.
- Health and test execution checks for backend.
- No implementation edits performed in this phase.

## Evidence Snapshot
- Frontend type check: PASS (`npm run type-check`).
- Frontend production build: PASS (`npm run build`).
- Frontend dev runtime smoke: PASS (`GET /` returned 200 and rendered "Intelligence Console").
- Backend import smoke: PASS with runtime guard override (`ALLOW_UNSUPPORTED_PYTHON=true ... import backend.main`).
- Backend health endpoint smoke: PASS (`GET /api/health` returned healthy).
- Auth-flow smoke (`POST /api/auth/signup`): FAIL (HTTP 500) due to DB connection refused.
- Dependency health check (`./.venv/bin/python scripts/health_check.py`): FAIL due to PostgreSQL/Redis/Elasticsearch not running.
- Infra startup attempt (`docker-compose up -d ...`): FAIL due to Docker daemon unavailable (`~/.colima/.../docker.sock` missing).
- Automated tests (`pytest backend/workers -q`): no executable pytest tests collected (exit code 5).
- Phase 5 verification script (`backend/workers/test_phase5_product_flow.py`): fails without DB; additionally requires `PYTHONPATH=.` when run as script.

## What Exists (Implemented and Present)

### Frontend
- Main user flow entry is implemented (`frontend/src/app/page.tsx` -> `IntelligenceConsole`).
- Full interactive console exists with:
  - auth (signup/login/session bootstrap),
  - query execution (`/api/query/run`),
  - persisted dashboard memory,
  - decisions/actions/emails,
  - drag-drop pipeline stage updates,
  - intelligence/action/strategy cards.
- API client layer is broad and centralized (`frontend/src/lib/api.ts`, `frontend/src/lib/api-client.ts`).
- Frontend build and type correctness are currently valid.

### Backend
- App startup/lifespan and router registration are comprehensive (`backend/main.py`).
- Product-state/auth/query/pipeline routes are present:
  - `/api/auth/*`, `/api/query/run`, `/api/opportunities/dashboard`, `/api/pipeline`, `/api/actions`, `/api/decisions`, `/api/emails`.
- Core orchestration service exists:
  - intent detection,
  - deterministic retrieval path,
  - LLM enrichment/fallback/circuit-breaker behaviors,
  - scoring and decision generation,
  - phase6/phase7 integration hooks.
- Discovery service includes vector ranking, fallback retrieval layers, diversity checks, and deterministic filtering.

### Retrieval + Agent Orchestration
- Retrieval stack exists with semantic ranking and fallback sources.
- Agent chain service is integrated into opportunity pipeline for selected contexts.
- Response shaping/validation layers are implemented.

## What Is Broken (Blocks Trajectory 2 Runtime Proof)

1. Infrastructure bootstrap is currently non-operational on this machine.
- `docker-compose up -d postgres redis elasticsearch chromadb` fails because Docker daemon is not running.
- Without this, DB/Redis/Elasticsearch-dependent flows fail.

2. Auth + persistent product flow is not runnable in current runtime state.
- `/api/auth/signup` returns HTTP 500 in smoke test due to DB connection refused.
- Any user-scoped end-to-end flow depending on persistence is blocked.

3. Health checks fail for critical dependencies in current environment.
- `scripts/health_check.py` fails PostgreSQL/Redis/Elasticsearch checks.
- This confirms production-like runtime is not yet up.

4. Test harness is not wired to an executable CI-style test path.
- `pytest backend/workers -q` yields no collected pytest tests (files are script-style executables, not pytest test functions).
- Current "test files" are mostly operational scripts and require manual environment setup.

5. Test script portability issue.
- Running `backend/workers/test_phase5_product_flow.py` directly fails without `PYTHONPATH=.`.
- This causes false-negative execution unless called with specific env setup.

## What Is Missing (Required for Production-Quality Trajectory 2)

1. Deterministic one-command runtime orchestration validation.
- Need a validated runbook command set that boots infra, backend, frontend, and verifies critical endpoints end-to-end.

2. Real automated test suite and gating.
- Missing robust pytest-based integration tests for:
  - auth + query + persistence flow,
  - retrieval and non-empty contract-compliant response guarantees,
  - regression/edge paths.
- Missing pass/fail gate command that can run unattended.

3. End-to-end proof artifacts.
- No single authoritative artifact proving a successful user journey from frontend input to backend orchestration to persisted state under live infra.

4. Resilience verification matrix.
- Missing formalized adversarial/runtime perturbation checks for Trajectory 2 path (timeouts, dependency outages, empty retrieval, malformed payloads).

## Root Causes

1. Environment/runtime dependency gap.
- Docker daemon unavailable prevents required local services from running.

2. Validation architecture gap.
- Existing worker "tests" are scripts, not a consistent pytest suite.
- Automated quality gates are therefore weak and non-repeatable.

3. Operational coupling to external services.
- End-to-end path currently depends heavily on DB/Redis/ES availability without a complete local orchestration proof sequence executed in this audit phase.

4. Documentation drift.
- README claims and "not implemented" statements are inconsistent with current code reality (auth exists in code, docs claim otherwise).
- This increases setup and execution ambiguity.

## Risk Assessment
- High risk for claiming production readiness until infra boot + auth/query persistence + retrieval orchestration are validated in one continuous run.
- Medium risk of regression due to absent pytest-style integration gates.
- Medium risk of onboarding/runtime confusion due to stale docs and script invocation caveats.

## Execution Plan (Phase 2+)

### Phase 2: Runtime Foundation Fix
1. Restore container runtime availability (Colima/Docker daemon) and verify `docker-compose` connectivity.
2. Boot core infra (`postgres`, `redis`, `elasticsearch`, `chromadb`) and confirm health.
3. Run migrations and re-run backend health checks until all critical dependencies pass.

### Phase 3: End-to-End Functional Proof
1. Start backend + frontend.
2. Execute canonical flow:
   - signup/login,
   - run query,
   - verify opportunities/intelligence payload,
   - persist decision/action/email,
   - verify dashboard replay state.
3. Capture reproducible proof artifact (command log + API responses summary).

### Phase 4: Test and Regression Hardening
1. Convert/augment script-style checks into real pytest integration tests.
2. Add deterministic gateway suite for required scenarios:
   - normal query,
   - weak/noise query,
   - dependency degraded path.
3. Ensure test command returns strict pass/fail and is CI-ready.

### Phase 5: Production Readiness Validation
1. Re-run frontend production build and backend smoke under live infra.
2. Run integration tests and regression suite.
3. Emit final readiness report with hard gate checklist and residual risks.

## Current Audit Verdict
- Trajectory 2 is partially implemented at code level, but not yet runtime-proven end-to-end in a production-quality manner on this environment.
- Primary blocker is infrastructure runtime unavailability, followed by missing formal automated integration gates.
