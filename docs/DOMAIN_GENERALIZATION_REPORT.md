# DOMAIN Generalization Report

Live benchmark executed on 2026-04-13 using authenticated runtime calls to /api/trajectory2/recommend for 10 mandatory software domains.

| Domain | Top10 | Top2 | Software-only Top10 | Min Relevance | Max Relevance | Verdict |
|---|---:|---:|---:|---:|---:|---|
| Healthcare SaaS | 8 | 2 | 8 | 0.138 | 0.437 | PASS |
| ERP / Enterprise Software | 9 | 2 | 9 | 0.138 | 0.458 | PASS |
| HR Tech Platform | 9 | 2 | 9 | 0.138 | 0.512 | PASS |
| Education LMS | 6 | 2 | 6 | 0.138 | 0.426 | PASS |
| CRM / Citizen Engagement | 10 | 2 | 10 | 0.120 | 0.247 | PASS |
| Data Analytics Platform | 9 | 2 | 9 | 0.138 | 0.246 | PASS |
| DevOps / Cloud Migration | 8 | 2 | 8 | 0.142 | 0.260 | PASS |
| AI/ML Platform | 9 | 2 | 9 | 0.133 | 0.380 | PASS |
| Document Management Software | 6 | 2 | 6 | 0.107 | 0.220 | PASS |
| Gov Workflow Automation | 8 | 2 | 8 | 0.138 | 0.322 | PASS |

## Summary

- Domains tested: 10
- Top-2 available in all domains: 10/10
- Software-only filtering in returned Top-10 sets: 10/10
- Top-10 count range: 6 to 10

## Key Finding

System generalizes across all ten target domains with software-relevant outputs and explainable scoring fields, but does not yet guarantee returning a full 10 candidates for every domain.

## Raw Evidence

- EXECUTION_PROOF/ship_hardening/live_runtime/domain_generalization_results.jsonl
