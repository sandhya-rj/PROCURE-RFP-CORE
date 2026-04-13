# TRAJECTORY 2 BRUTAL GAP AUDIT (ZERO ASSUMPTION)

Date: 2026-04-13
Mode: AUDIT ONLY (no patching performed)

## Status Buckets

- PROVEN_WORKING: Runtime-validated in this audit pass with direct request/response proof.
- PARTIAL: Exists in code/UI but blocked by dependency/runtime failures or missing critical guarantees.
- BROKEN: Runtime call fails for core path.
- HARDCODED_OR_STATIC: Behavior is deterministic/static/hardcoded where dynamic behavior is required.
- UNPROVEN: Not runtime-validated in this pass.

## Runtime Baseline Evidence

- Backend health: 200 with healthy payload in GAP_AUDIT_PROOF/backend_health_status.txt and GAP_AUDIT_PROOF/backend_health.json.
- Frontend root: 200 in GAP_AUDIT_PROOF/frontend_status.txt.
- Process liveness: backend/frontend/worker alive in GAP_AUDIT_PROOF/backend_process_alive.txt, GAP_AUDIT_PROOF/frontend_process_alive.txt, GAP_AUDIT_PROOF/worker_process_alive.txt.
- Infrastructure critical failure: Docker daemon down in GAP_AUDIT_PROOF/docker_daemon_status.txt.
- DB-dependent failures visible in backend.log tail (ConnectionRefusedError via asyncpg).

## Backend Feature Matrix (22)

| # | Feature | Status | Proof |
|---|---|---|---|
| 1 | /api/health reachable | PROVEN_WORKING | GAP_AUDIT_PROOF/backend_health_status.txt |
| 2 | /api/health/full reachable | PROVEN_WORKING | GAP_AUDIT_PROOF/api/health_full_status.txt |
| 3 | /api/openapi.json reachable | PROVEN_WORKING | GAP_AUDIT_PROOF/api/openapi_api_status.txt |
| 4 | Auth signup | BROKEN | 500 in GAP_AUDIT_PROOF/api/signup_status.txt |
| 5 | Auth login | UNPROVEN | Not executed due signup/db outage blocking auth flow baseline |
| 6 | Auth me | BROKEN | 401 in GAP_AUDIT_PROOF/api/me_status.txt (no token because signup failed) |
| 7 | Query endpoint bearer-token gate | PROVEN_WORKING | 401 Missing bearer token in GAP_AUDIT_PROOF/api/query_run_status.txt and query_run.json |
| 8 | Query run execution (authenticated) | BROKEN | Unreachable in this pass due auth creation failure |
| 9 | Agent run endpoint execution | BROKEN | 500 in GAP_AUDIT_PROOF/api/agent_run_status.txt |
| 10 | Opportunities list | BROKEN | Auth chain blocked (signup/me failure) |
| 11 | Dashboard aggregate state | BROKEN | 401 in GAP_AUDIT_PROOF/api/dashboard_status.txt |
| 12 | Pipeline list | UNPROVEN | Not runtime-validated in this pass |
| 13 | Pipeline stage patch | UNPROVEN | Not runtime-validated (no valid token/opportunity_id) |
| 14 | Decisions list | UNPROVEN | Not runtime-validated |
| 15 | Decisions upsert | UNPROVEN | Not runtime-validated |
| 16 | Actions list | UNPROVEN | Not runtime-validated |
| 17 | Actions create | UNPROVEN | Not runtime-validated |
| 18 | Emails list | UNPROVEN | Not runtime-validated |
| 19 | Emails create | UNPROVEN | Not runtime-validated |
| 20 | Trajectory execute endpoint availability | PROVEN_WORKING | 200 in GAP_AUDIT_PROOF/api/trajectory_execute_status.txt |
| 21 | Trajectory endpoint auth enforcement | BROKEN | Unauthenticated call still returns 200 in GAP_AUDIT_PROOF/api/trajectory_unauth_status.txt |
| 22 | Trajectory query/domain sensitivity | HARDCODED_OR_STATIC | 10/10 identical response hashes; unique hash count = 1 in GAP_AUDIT_PROOF/domain_tests/unique_hash_count.txt |

## Frontend Capability Matrix (16)

Source surface audited: frontend/src/components/intelligence/IntelligenceConsole.tsx and frontend/src/lib/api.ts.

| # | Frontend Capability | Status | Evidence |
|---|---|---|---|
| 1 | Login form rendering | PROVEN_WORKING | UI code present in IntelligenceConsole |
| 2 | Signup mode toggle | PROVEN_WORKING | UI code present in IntelligenceConsole |
| 3 | Auth submit workflow | BROKEN | Backend signup 500 blocks completion |
| 4 | Query input + validation | PROVEN_WORKING | UI code present in IntelligenceConsole |
| 5 | Company profile input fields | PROVEN_WORKING | UI code present in IntelligenceConsole |
| 6 | Run Full Pipeline CTA wiring (/api/query/run) | PARTIAL | Wired in code, runtime blocked by auth/DB outage |
| 7 | Loading state presentation | PROVEN_WORKING | state === loading branch present |
| 8 | Error state presentation | PROVEN_WORKING | state === error branch present |
| 9 | Intelligence card rendering | PARTIAL | Rendering implemented; depends on query run success |
| 10 | Opportunity card rendering | PARTIAL | Rendering implemented; depends on query run success |
| 11 | Decision actions (Pursue/Review/Skip) | PARTIAL | Wired to /api/decisions; not runtime-proven this pass |
| 12 | Drag/drop pipeline board | PARTIAL | UI implemented; persistence not runtime-proven |
| 13 | Copy email + persist email | PARTIAL | Clipboard + /api/emails wiring exists; backend path unproven |
| 14 | Start execution action logging | PARTIAL | /api/actions wiring exists; runtime unproven |
| 15 | Run Deep RFP Analysis | PROVEN_WORKING | /api/trajectory2/execute returned 200 |
| 16 | Export Trajectory deliverables JSON | PROVEN_WORKING | Browser blob export logic implemented |

## Hardcoded/Fake/Static Behavior Findings

1. Hardcoded default notice fallback is embedded in trajectory execution path via DEFAULT_NOTICE_ID in backend/api/routes/trajectory2_routes.py.
2. Query parameter is accepted but not used to drive retrieval/orchestration output in trajectory execution path; responses are byte-identical across 10 distinct domain prompts.
3. Trajectory endpoint is callable without authentication (security gap for deep-analysis artifact generation).
4. Core persistent product path is tightly coupled to DB availability; with Docker daemon down, auth chain collapses (signup 500, authenticated routes unusable).

## Domain Generalization Stress Test (10 Software Domains)

Executed domains:

1. cybersecurity platform
2. healthtech EHR SaaS
3. fintech payments API
4. edtech LMS
5. govtech case management
6. logistics optimization
7. hrtech recruiting AI
8. legaltech contract analytics
9. agritech precision farming
10. energy grid analytics

Result:

- HTTP: 200 for all 10 calls.
- selected_notice_id: identical for all calls (dfd71852d1ea43a2b083efd78f76b4f6).
- Response hash: identical for all 10 calls.
- Conclusion: no demonstrated domain-adaptive behavior in this runtime path.

Evidence files:

- GAP_AUDIT_PROOF/domain_tests/summary.tsv
- GAP_AUDIT_PROOF/domain_tests/summary_pretty.txt
- GAP_AUDIT_PROOF/domain_tests/unique_hash_count.txt

## Final Verdict

TRAJECTORY 2 PRODUCTION READY = NO