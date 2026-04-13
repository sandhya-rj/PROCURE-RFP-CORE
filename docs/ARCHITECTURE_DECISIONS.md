# ARCHITECTURE_DECISIONS

Date: 2026-04-13

## Accepted Decisions

1. Trajectory execution requires authentication.
   Evidence: [backend/api/routes/trajectory2_routes.py](backend/api/routes/trajectory2_routes.py)

2. Semantic retrieval drives candidate selection; pipeline uses ranked candidates and top-2 recommendation metadata.
   Evidence: [backend/api/routes/trajectory2_routes.py](backend/api/routes/trajectory2_routes.py), [backend/services/discovery_service.py](backend/services/discovery_service.py)

3. Run outputs are isolated per selected notice under run-scoped directories.
   Evidence: [backend/api/routes/trajectory2_routes.py](backend/api/routes/trajectory2_routes.py)

4. Export package is downloadable through authenticated API route.
   Evidence: [backend/api/routes/trajectory2_routes.py](backend/api/routes/trajectory2_routes.py), [EXECUTION_PROOF/phase6/export_auth_status.txt](EXECUTION_PROOF/phase6/export_auth_status.txt)

## Deferred or Rejected Decisions

1. Ship with scaffold-only generated code.
   Decision: Rejected for enterprise release.

2. Ship with variable (<10) top results for many domains.
   Decision: Rejected until retrieval quality contract is enforced.

3. Ship with generic PRD/SAD templates across materially different RFPs.
   Decision: Rejected.

## Open Risks (Blocking)

1. Retrieval quality contract not strict enough (top-10 quantity/quality inconsistency).
2. Artifact generation quality is not sufficiently RFP-specific.
3. Generated code lacks production implementation depth.
4. UI decision transparency is below enterprise acceptance threshold.

## Current Release Recommendation

Do not approve enterprise release until open risks are closed and re-verified under adversarial criteria.