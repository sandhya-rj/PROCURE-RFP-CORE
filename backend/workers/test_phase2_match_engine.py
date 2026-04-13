"""Run mandatory deterministic tests for Phase 2 match engine."""

from __future__ import annotations

import asyncio
import json
import re
from copy import deepcopy
from typing import Any, Dict

import httpx
from sqlalchemy import text

from backend.database.session import get_engine
from backend.services.phase2_match_engine import Phase2MatchEngine


CYBER_COMPANY_PROFILE = {
    "services": ["Cybersecurity", "SaaS"],
    "capabilities": ["Zero Trust", "SIEM", "Cloud Security"],
    "certifications": ["FedRAMP", "SOC2"],
    "industry_focus": ["Federal", "Defense"],
}

AGRI_COMPANY_PROFILE = {
    "services": ["Agriculture Tools", "Farm Analytics"],
    "capabilities": ["Irrigation", "Crop Yield", "Soil Sensors"],
    "certifications": ["USDA Organic"],
    "industry_focus": ["Agriculture"],
}


async def fetch_relevant_opportunity() -> Dict[str, Any]:
    engine = get_engine()
    query = text(
        """
        SELECT opportunity_id, title, agency, description, posted_date, response_deadline, source, source_url
        FROM opportunities
        WHERE title ILIKE '%cyber%'
           OR COALESCE(description, '') ILIKE '%cyber%'
           OR title ILIKE '%security%'
        ORDER BY created_at DESC
        LIMIT 1
        """
    )

    async with engine.begin() as conn:
        row = (await conn.execute(query)).mappings().first()

    return dict(row) if row else {}


async def enrich_description_if_missing(opportunity: Dict[str, Any]) -> Dict[str, Any]:
    description = str(opportunity.get("description") or "").strip()
    source_url = str(opportunity.get("source_url") or "").strip()
    if description or not source_url:
        return opportunity

    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(source_url)
            resp.raise_for_status()
        text_only = re.sub(r"<[^>]+>", " ", resp.text)
        text_only = re.sub(r"\s+", " ", text_only).strip()
        if text_only:
            opportunity["description"] = text_only[:3000]
    except Exception:
        pass

    return opportunity


def print_debug(debug: Dict[str, Any]) -> None:
    print(f"opportunity_id: {debug.get('opportunity_id')}")
    print(f"capability_score: {debug.get('capability_score')}")
    print(f"service_score: {debug.get('service_score')}")
    print(f"compliance_score: {debug.get('compliance_score')}")
    print(f"timeline_score: {debug.get('timeline_score')}")
    print(f"final_score: {debug.get('final_score')}")
    print(f"decision: {debug.get('decision')}")


async def main() -> None:
    engine = Phase2MatchEngine()
    opportunity = await fetch_relevant_opportunity()

    if not opportunity:
        print(json.dumps({"error": "No relevant opportunity found in DB"}, indent=2))
        return

    opportunity = await enrich_description_if_missing(opportunity)

    # TEST 1: cybersecurity SaaS should score > 60
    test1 = engine.compute_match(CYBER_COMPANY_PROFILE, opportunity)

    # TEST 2: agriculture profile should score < 40
    test2 = engine.compute_match(AGRI_COMPANY_PROFILE, opportunity)

    # TEST 3: missing description should reduce score and add unclear scope risk
    missing_desc_opp = deepcopy(opportunity)
    missing_desc_opp["description"] = ""
    test3 = engine.compute_match(CYBER_COMPANY_PROFILE, missing_desc_opp)

    print("\n=== TEST 1 DEBUG ===")
    print_debug(test1["debug"])

    print("\n=== TEST 2 DEBUG ===")
    print_debug(test2["debug"])

    print("\n=== TEST 3 DEBUG ===")
    print_debug(test3["debug"])

    results = {
        "test_1_cybersecurity_expected_gt_60": {
            "score": test1["match_score"],
            "pass": test1["match_score"] > 60,
            "output": test1,
        },
        "test_2_agriculture_expected_lt_40": {
            "score": test2["match_score"],
            "pass": test2["match_score"] < 40,
            "output": test2,
        },
        "test_3_missing_description_penalty": {
            "baseline_score": test1["match_score"],
            "missing_description_score": test3["match_score"],
            "pass": test3["match_score"] < test1["match_score"] and "unclear_scope" in test3["risk_flags"],
            "output": test3,
        },
    }

    print("\n=== PHASE 2 MATCH ENGINE TEST RESULTS ===")
    print(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
