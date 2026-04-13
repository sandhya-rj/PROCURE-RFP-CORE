from __future__ import annotations

import csv
import json
import random
import time
from pathlib import Path
from statistics import mean

from backend.api.routes import trajectory2_routes


def _candidate(opportunity_id: str, title: str, description: str, agency: str, label: bool, relevance: float, confidence: float) -> dict:
    return {
        "opportunity_id": opportunity_id,
        "title": title,
        "description": description,
        "agency": agency,
        "source_url": f"https://example.gov/{opportunity_id}",
        "label": label,
        "relevance_score": relevance,
        "confidence_score": confidence,
        "semantic_score": relevance,
        "token_overlap": confidence,
        "domain_match": (relevance + confidence) / 2,
    }


def build_benchmark_queries() -> list[dict]:
    return [
        {
            "query": "federal cybersecurity software platform",
            "candidates": [
                _candidate("q1-001", "Zero Trust Access Platform", "Software platform for identity and API security", "DHS", True, 0.95, 0.94),
                _candidate("q1-002", "Cloud SIEM Integration Services", "Cyber analytics, data ingestion, automation", "DoD", True, 0.91, 0.9),
                _candidate("q1-003", "SOC Workflow Automation", "Incident response orchestration and compliance dashboards", "FEMA", True, 0.88, 0.86),
                _candidate("q1-004", "Asphalt Resurfacing", "Road paving and concrete replacement", "DOT", False, 0.52, 0.45),
                _candidate("q1-005", "Plumbing Retrofit", "Building plumbing replacement", "GSA", False, 0.47, 0.42),
                _candidate("q1-006", "Endpoint Detection SaaS", "Managed software platform", "VA", True, 0.85, 0.83),
                _candidate("q1-007", "Security API Gateway", "API management with authz controls", "DOE", True, 0.84, 0.82),
                _candidate("q1-008", "HVAC Installation", "Building HVAC equipment services", "USDA", False, 0.43, 0.4),
                _candidate("q1-009", "Threat Intel Data Platform", "Analytics and AI correlation", "NSA", True, 0.83, 0.81),
                _candidate("q1-010", "Janitorial Services", "Custodial operations support", "NPS", False, 0.39, 0.38),
                _candidate("q1-011", "Cloud Compliance Portal", "FedRAMP software portal", "HHS", True, 0.8, 0.79),
                _candidate("q1-012", "Mobile App Modernization", "Application rewrite and API integration", "GSA", True, 0.79, 0.77),
            ],
        },
        {
            "query": "healthcare case management saas",
            "candidates": [
                _candidate("q2-001", "Case Management SaaS", "Software workflow and digital patient onboarding", "HHS", True, 0.93, 0.92),
                _candidate("q2-002", "Clinical Data Integration API", "Interoperability APIs and analytics", "VA", True, 0.9, 0.89),
                _candidate("q2-003", "Medical Records Platform", "Cloud application for records and compliance", "CMS", True, 0.89, 0.86),
                _candidate("q2-004", "Hospital Furniture Procurement", "Beds and furniture supply", "VA", False, 0.5, 0.45),
                _candidate("q2-005", "Digital Intake Portal", "Patient portal and automation", "NIH", True, 0.84, 0.82),
                _candidate("q2-006", "Roof Replacement Services", "Roofing renovation", "IHS", False, 0.44, 0.42),
                _candidate("q2-007", "Analytics Dashboard", "Healthcare analytics software", "CDC", True, 0.83, 0.81),
                _candidate("q2-008", "HVAC Repair", "Air conditioning repair", "NIH", False, 0.41, 0.39),
                _candidate("q2-009", "Interagency API Exchange", "API platform and governance", "ONC", True, 0.82, 0.8),
                _candidate("q2-010", "Construction Site Prep", "Earthwork and concrete prep", "USACE", False, 0.4, 0.37),
                _candidate("q2-011", "Data Quality Automation", "Software automation for records", "FDA", True, 0.8, 0.78),
                _candidate("q2-012", "Legacy App Modernization", "Refactor core application stack", "CMS", True, 0.79, 0.77),
            ],
        },
        {
            "query": "state government cloud data analytics",
            "candidates": [
                _candidate("q3-001", "Statewide Analytics Platform", "Data platform, dashboards, and APIs", "State CIO", True, 0.94, 0.92),
                _candidate("q3-002", "Data Lakehouse Modernization", "Cloud data integration and governance", "State Revenue", True, 0.92, 0.9),
                _candidate("q3-003", "Road Salt Procurement", "Seasonal salt and hardware supplies", "State DOT", False, 0.49, 0.45),
                _candidate("q3-004", "ETL Automation Services", "Workflow automation for analytics", "State Health", True, 0.87, 0.85),
                _candidate("q3-005", "Portal UX Redesign", "Digital citizen services portal", "State Labor", True, 0.85, 0.84),
                _candidate("q3-006", "Vehicle Fleet Maintenance", "Mechanical maintenance services", "State Police", False, 0.43, 0.41),
                _candidate("q3-007", "Identity API Gateway", "API security and identity federation", "State IT", True, 0.84, 0.82),
                _candidate("q3-008", "Building Renovation", "Construction renovation contract", "State Parks", False, 0.42, 0.4),
                _candidate("q3-009", "AI Insights Dashboard", "Machine learning analytics portal", "State Finance", True, 0.83, 0.81),
                _candidate("q3-010", "Digital Forms Workflow", "Application and workflow platform", "State DMV", True, 0.82, 0.8),
                _candidate("q3-011", "Asphalt Repair", "Paving and roadway repair", "State DOT", False, 0.39, 0.37),
                _candidate("q3-012", "Cloud Observability Stack", "Monitoring software and automation", "State IT", True, 0.81, 0.79),
            ],
        },
    ]


def run_benchmark(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = out_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    benchmark_rows: list[dict] = []
    per_query_precision: list[float] = []
    top2_precision: list[float] = []

    for query_pack in build_benchmark_queries():
        query = query_pack["query"]
        candidates = list(query_pack["candidates"])
        random.shuffle(candidates)

        enriched = [trajectory2_routes._enrich_with_software_relevance(item) for item in candidates]
        top10 = trajectory2_routes._ensure_ranked_top_10([row for row in enriched if row.get("software_is_relevant")])
        top2 = trajectory2_routes._rank_top_2(top10)

        if not top10:
            per_query_precision.append(0.0)
            top2_precision.append(0.0)
            continue

        relevant_top10 = sum(1 for row in top10 if bool(row.get("label")))
        relevant_top2 = sum(1 for row in top2 if bool(row.get("label")))
        per_query_precision.append(relevant_top10 / len(top10))
        top2_precision.append(relevant_top2 / max(1, len(top2)))

        for rank, row in enumerate(top10, start=1):
            benchmark_rows.append(
                {
                    "query": query,
                    "rank": rank,
                    "opportunity_id": row.get("opportunity_id"),
                    "title": row.get("title"),
                    "label_software": int(bool(row.get("label"))),
                    "pred_software": int(bool(row.get("software_is_relevant"))),
                    "software_relevance_score": f"{float(row.get('software_relevance_score') or 0.0):.3f}",
                    "relevance_score": f"{float(row.get('relevance_score') or 0.0):.3f}",
                    "confidence_score": f"{float(row.get('confidence_score') or 0.0):.3f}",
                    "ranking_rationale": str(row.get("relevance_reason") or ""),
                }
            )

    bench_tsv = out_dir / "benchmark.tsv"
    with bench_tsv.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(
            fp,
            delimiter="\t",
            fieldnames=[
                "query",
                "rank",
                "opportunity_id",
                "title",
                "label_software",
                "pred_software",
                "software_relevance_score",
                "relevance_score",
                "confidence_score",
                "ranking_rationale",
            ],
        )
        writer.writeheader()
        writer.writerows(benchmark_rows)

    # Adversarial and negative checks
    adversarial_hardware = trajectory2_routes._enrich_with_software_relevance(
        {
            "opportunity_id": "adv-001",
            "title": "Asphalt paving and roadway maintenance",
            "description": "Heavy equipment and construction services",
            "agency": "DOT",
            "relevance_score": 0.91,
            "confidence_score": 0.91,
        }
    )
    negative_path_ok = False
    try:
        trajectory2_routes._normalize_notice_id("../../etc/passwd")
    except Exception:
        negative_path_ok = True

    # Stress benchmark for deterministic ranking utility
    synthetic_rows = [
        trajectory2_routes._enrich_with_software_relevance(
            {
                "opportunity_id": f"stress-{idx}",
                "title": "Cloud platform api analytics" if idx % 3 else "road paving asphalt",
                "description": "software integration and workflow" if idx % 3 else "construction hvac plumbing",
                "agency": "GSA",
                "relevance_score": 0.5 + (idx % 5) * 0.05,
                "confidence_score": 0.4 + (idx % 4) * 0.07,
            }
        )
        for idx in range(250)
    ]
    stress_start = time.perf_counter()
    for _ in range(300):
        _ = trajectory2_routes._ensure_ranked_top_10([row for row in synthetic_rows if row.get("software_is_relevant")])
    stress_seconds = time.perf_counter() - stress_start

    metrics = {
        "benchmark_queries": len(build_benchmark_queries()),
        "precision_at_10_mean": round(mean(per_query_precision), 4) if per_query_precision else 0.0,
        "precision_at_10_min": round(min(per_query_precision), 4) if per_query_precision else 0.0,
        "top2_precision_mean": round(mean(top2_precision), 4) if top2_precision else 0.0,
        "adversarial_hardware_flagged_non_software": bool(not adversarial_hardware.get("software_is_relevant")),
        "negative_notice_id_validation_blocks_traversal": negative_path_ok,
        "stress_iterations": 300,
        "stress_dataset_size": len(synthetic_rows),
        "stress_total_seconds": round(stress_seconds, 4),
        "stress_iterations_per_second": round(300 / max(stress_seconds, 1e-9), 2),
    }

    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (logs_dir / "stress.log").write_text(
        f"stress_total_seconds={stress_seconds:.4f}\n"
        f"stress_iterations_per_second={metrics['stress_iterations_per_second']}\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    output_root = Path("EXECUTION_PROOF/ship_hardening/phase1")
    run_benchmark(output_root)
    print(f"Phase 1 benchmark outputs written to {output_root}")
