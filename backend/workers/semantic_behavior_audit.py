"""Validate query-driven intelligence dynamics against /api/agent/run."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000/api/agent/run")

QUERIES = ["cyber security", "cloud computing", "construction"]


def post_json(url: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body)


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def summarize(result: dict) -> dict:
    opps = result.get("opportunities", []) or []
    ids = [str(o.get("opportunity_id") or o.get("id") or "").strip() for o in opps]
    ids = [item for item in ids if item]
    semantic_scores = [float(o.get("semantic_score") or 0.0) for o in opps]
    avg_semantic = sum(semantic_scores) / len(semantic_scores) if semantic_scores else 0.0
    return {
        "count": len(opps),
        "ids": ids,
        "avg_semantic_score": round(avg_semantic, 6),
    }


def main() -> None:
    runs: dict[str, dict] = {}
    errors: dict[str, str] = {}

    for query in QUERIES:
        payload = {
            "query": query,
            "company_domain": "unknown",
            "company_description": "Services: Cybersecurity, SaaS | Capabilities: Zero Trust, SIEM, Cloud Security | Certifications: FedRAMP, SOC2 | Target agencies: DHS, DoD, GSA",
        }
        try:
            raw = post_json(API_URL, payload)
            run = raw.get("pipeline_run", raw) if isinstance(raw, dict) else {}
            runs[query] = summarize(run)
        except urllib.error.HTTPError as exc:
            errors[query] = f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='ignore')[:300]}"
        except Exception as exc:  # noqa: BLE001
            errors[query] = str(exc)

    pairwise_similarity: dict[str, float] = {}
    pairwise_difference: dict[str, float] = {}
    static_behavior_detected = False
    semantic_matching = any(float(item.get("avg_semantic_score") or 0.0) > 0.0 for item in runs.values())

    comparisons = [(QUERIES[0], QUERIES[1]), (QUERIES[0], QUERIES[2]), (QUERIES[1], QUERIES[2])]
    for left, right in comparisons:
        left_ids = set((runs.get(left) or {}).get("ids") or [])
        right_ids = set((runs.get(right) or {}).get("ids") or [])
        sim = jaccard(left_ids, right_ids)
        diff = 1.0 - sim
        key = f"{left} vs {right}"
        pairwise_similarity[key] = round(sim, 3)
        pairwise_difference[key] = round(diff, 3)
        if sim >= 1.0:
            static_behavior_detected = True

    min_difference = min(pairwise_difference.values()) if pairwise_difference else 0.0
    query_variation_pass = bool(pairwise_difference) and min_difference >= 0.60
    results_dynamic = query_variation_pass and not static_behavior_detected and not errors

    intelligence_validation = {
        "query_variation": "PASS" if query_variation_pass else "FAIL",
        "results_dynamic": bool(results_dynamic),
        "semantic_matching": bool(semantic_matching),
        "static_behavior_detected": bool(static_behavior_detected),
    }

    report = {
        "INTELLIGENCE_VALIDATION": intelligence_validation,
        "queries": QUERIES,
        "runs": runs,
        "pairwise_similarity": pairwise_similarity,
        "pairwise_difference": pairwise_difference,
        "errors": errors,
    }

    print(json.dumps(report, indent=2))

    if static_behavior_detected:
        raise RuntimeError("STATIC OUTPUT DETECTED")
    if not query_variation_pass:
        raise RuntimeError("STATIC OUTPUT DETECTED")
    if errors:
        raise RuntimeError("INTELLIGENCE VALIDATION FAILED")


if __name__ == "__main__":
    main()
