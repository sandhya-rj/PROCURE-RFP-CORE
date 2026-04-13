"""Phase 3 deterministic action engine tests with real opportunity data."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict

from sqlalchemy import text

from backend.database.session import get_engine
from backend.services.action_engine import ActionEngine


COMPANY_PROFILE = {
    "services": ["Cybersecurity", "SaaS"],
    "capabilities": ["Zero Trust", "SIEM", "Cloud Security"],
    "certifications": ["FedRAMP", "SOC2"],
    "industry_focus": ["Federal", "Defense"],
}


async def fetch_real_opportunity() -> Dict[str, Any]:
    engine = get_engine()
    query = text(
        """
        SELECT opportunity_id, title, agency, source_url, posted_date, response_deadline, source
        FROM opportunities
        ORDER BY created_at DESC
        LIMIT 1
        """
    )

    async with engine.begin() as conn:
        row = (await conn.execute(query)).mappings().first()

    return dict(row) if row else {}


def print_debug(data: Dict[str, Any]) -> None:
    debug = data.get("debug") or {}
    print(f"opportunity_id: {debug.get('opportunity_id')}")
    print(f"priority: {debug.get('priority')}")
    print(f"actions_generated: {debug.get('actions_generated')}")
    print(f"gaps_detected: {debug.get('gaps_detected')}")
    print(f"risks_detected: {debug.get('risks_detected')}")


async def main() -> None:
    opportunity = await fetch_real_opportunity()
    if not opportunity:
        print(json.dumps({"error": "No opportunities found in DB"}, indent=2))
        return

    engine = ActionEngine()

    high_output = engine.generate_actions(
        opportunity=opportunity,
        score=85,
        decision="BID",
        gaps=[],
        risks=[],
        company_profile=COMPANY_PROFILE,
    )

    medium_output = engine.generate_actions(
        opportunity=opportunity,
        score=60,
        decision="REVIEW",
        gaps=["Missing certification: FedRAMP"],
        risks=["unclear_scope"],
        company_profile=COMPANY_PROFILE,
    )

    low_output = engine.generate_actions(
        opportunity=opportunity,
        score=30,
        decision="SKIP",
        gaps=["Missing technical capability evidence: SIEM"],
        risks=["tight_deadline"],
        company_profile=COMPANY_PROFILE,
    )

    print("\n=== TEST 1 DEBUG (HIGH MATCH) ===")
    print_debug(high_output)

    print("\n=== TEST 2 DEBUG (MEDIUM MATCH) ===")
    print_debug(medium_output)

    print("\n=== TEST 3 DEBUG (LOW MATCH) ===")
    print_debug(low_output)

    results = {
        "test_1_high_match": {
            "pass": high_output.get("priority_level") == "HIGH" and len(high_output.get("recommended_actions") or []) >= 5,
            "output": high_output,
        },
        "test_2_medium_match": {
            "pass": medium_output.get("priority_level") == "MEDIUM" and any("review" in x.lower() for x in (medium_output.get("recommended_actions") or [])),
            "output": medium_output,
        },
        "test_3_low_match": {
            "pass": low_output.get("priority_level") == "LOW" and any("skip" in x.lower() for x in (low_output.get("recommended_actions") or [])),
            "output": low_output,
        },
    }

    print("\n=== PHASE 3 ACTION ENGINE OUTPUT ===")
    print(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
