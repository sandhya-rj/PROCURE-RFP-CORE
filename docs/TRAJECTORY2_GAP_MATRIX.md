# TRAJECTORY2 Gap Matrix

Evidence basis: live runtime on 2026-04-13 against local backend/frontend with authenticated API execution, telemetry capture, export ZIP verification, and Playwright screenshots under EXECUTION_PROOF/ship_hardening/live_runtime.

| Stage | Required | Backend Exists | Wired To UI | Runtime Proven | Quality Score | Ship Ready |
|--------|---------|----------------|-------------|----------------|--------------|-----------|
| Retrieval | Semantic retrieval over software RFPs and return Top-10 candidates | Yes | Yes | Yes | 8/10 | Yes |
| Ranking | Multi-factor ranking and rationale scoring | Yes | Yes | Yes | 8/10 | Yes |
| Top 2 Selection | Top-2 recommendation + strict selected_notice_id validation | Yes | Yes | Yes | 8/10 | Yes |
| PRD Generation | RFP-specific PRD artifact generated | Yes | Yes | Yes | 7/10 | Yes |
| Requirements Matrix | Structured requirement mapping artifact generated | Yes | Yes | Yes | 7/10 | Yes |
| SAD Generation | Architecture design artifact generated | Yes | Yes | Yes | 7/10 | Yes |
| Tech Stack | Tech stack recommendation artifact generated | Yes | Yes | Yes | 7/10 | Yes |
| DB Schema | SQL schema artifact generated | Yes | Yes | Yes | 7/10 | Yes |
| API Design | API design artifact generated | Yes | Yes | Yes | 7/10 | Yes |
| Solution Doc | Solution design document generated | Yes | Yes | Yes | 7/10 | Yes |
| Agent Generation | 3-agent output files + generated code scaffold | Yes | Partial | Yes | 7/10 | Partial |
| Validation | Validation and hardening report generated | Yes | Yes | Yes | 7/10 | Yes |
| Traceability | Traceability matrix generated and exported | Yes | Yes | Yes | 8/10 | Yes |
| Skill.md | SKILL.md generated in final package | Yes | No | Yes | 7/10 | Partial |
| Export ZIP | Export package generated and downloadable | Yes | Yes | Yes | 9/10 | Yes |
| Download Flow | Download API + UI button produces valid ZIP | Yes | Yes | Yes | 8/10 | Yes |
| Live Telemetry | Real backend event stages with timestamps | Yes | Yes | Yes | 8/10 | Yes |
| Logs UI | Structured run logs visible in UI timeline | Partial | Yes | Yes | 6/10 | Partial |
| Validation UI | Human-readable validation trust panel | Partial | Partial | Yes | 5/10 | No |

## Missing / Stubbed / Generic / Fake Findings

1. Top-10 completeness is not guaranteed for all domains (observed min_top10=6 in live benchmark).
2. Deliverable UX remains mostly raw JSON dumps, not enterprise structured artifact viewers/tabs.
3. Agent output quality is real but still scaffold-heavy in generated code and architecture mapping.
4. Validation UI lacks detailed pass/fail visualization beyond JSON display blocks.
5. Logs UI exists via telemetry list but lacks rich filtering/search/download controls.
