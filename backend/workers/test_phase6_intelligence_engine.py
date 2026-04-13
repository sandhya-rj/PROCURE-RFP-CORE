"""Mandatory tests for Phase 6 deterministic intelligence engine."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List

from sqlalchemy import text

from backend.database.session import AsyncSessionFactory, _configure_session_factory, init_db
from backend.services.phase6_intelligence_engine import KNOWN_COMPETITOR_BUCKETS, Phase6IntelligenceEngine


def _company_profile() -> Dict[str, Any]:
    return {
        "services": ["Cybersecurity", "Cloud Engineering", "SaaS"],
        "capabilities": ["Zero Trust", "SIEM", "FedRAMP Automation", "SOC Monitoring"],
        "certifications": ["FedRAMP", "SOC2", "NIST"],
        "industry_focus": ["Federal", "Defense"],
    }


async def _fetch_opportunities(limit: int = 3) -> List[Dict[str, Any]]:
    async with AsyncSessionFactory() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT opportunity_id, title, agency, description, response_deadline, notice_type, source_url
                    FROM opportunities
                    WHERE source = 'sam.gov'
                    ORDER BY created_at DESC
                    LIMIT :limit
                    """
                ),
                {"limit": int(limit)},
            )
        ).mappings().all()
        return [dict(r) for r in rows]


def _analysis_from_opp(opp: Dict[str, Any]) -> Dict[str, Any]:
    text_blob = f"{opp.get('title', '')} {opp.get('description', '')}".lower()
    technical = []
    compliance = []

    if "cyber" in text_blob or "siem" in text_blob:
        technical.extend(["cybersecurity", "siem", "zero trust"])
    if "cloud" in text_blob or "aws" in text_blob or "azure" in text_blob:
        technical.extend(["cloud", "kubernetes"])
    if "fedramp" in text_blob:
        compliance.extend(["fedramp", "ato"])
    if "nist" in text_blob:
        compliance.append("nist")

    if not technical:
        technical = ["technical support", "integration", "operations"]

    return {
        "technical_requirements": technical,
        "compliance_requirements": compliance,
    }


async def main() -> None:
    await init_db()
    _configure_session_factory()

    engine = Phase6IntelligenceEngine()
    opps = await _fetch_opportunities(limit=4)

    if len(opps) < 2:
        print(json.dumps({"error": "Need at least 2 real opportunities in DB for Phase 6 tests."}, indent=2))
        return

    historical = opps
    company = _company_profile()
    behavior = {"preferred_terms": ["cybersecurity", "federal", "saas"], "signal_strength": 0.7}

    eval_1 = engine.evaluate_opportunity(
        company_profile=company,
        opportunity=opps[0],
        analysis=_analysis_from_opp(opps[0]),
        historical_opportunities=historical,
        behavior_profile=behavior,
    )
    eval_2 = engine.evaluate_opportunity(
        company_profile=company,
        opportunity=opps[1],
        analysis=_analysis_from_opp(opps[1]),
        historical_opportunities=historical,
        behavior_profile=behavior,
    )

    # TEST 1 - probability varies and deterministic
    deterministic_eval = engine.evaluate_opportunity(
        company_profile=company,
        opportunity=opps[0],
        analysis=_analysis_from_opp(opps[0]),
        historical_opportunities=historical,
        behavior_profile=behavior,
    )
    test1 = {
        "id": 1,
        "name": "WIN PROBABILITY",
        "pass": (
            eval_1.get("win_probability") is not None
            and eval_2.get("win_probability") is not None
            and float(eval_1.get("win_probability")) != float(eval_2.get("win_probability"))
            and float(eval_1.get("win_probability")) == float(deterministic_eval.get("win_probability"))
        ),
        "eval_1": eval_1.get("win_probability"),
        "eval_2": eval_2.get("win_probability"),
        "repeat_eval_1": deterministic_eval.get("win_probability"),
    }

    # TEST 2 - explanation references real fields
    agency_name = str(opps[0].get("agency") or "").lower().strip()
    title_text = str(opps[0].get("title") or "").lower().strip()
    explanation = [str(x).lower() for x in (eval_1.get("explanation") or [])]
    grounded_match = any(
        (agency_name and agency_name in x) or (title_text and title_text in x)
        for x in explanation
    )
    test2 = {
        "id": 2,
        "name": "EXPLANATION",
        "pass": bool(explanation) and grounded_match,
        "explanation": eval_1.get("explanation"),
    }

    # TEST 3 - no hallucinated competitors
    competitors = eval_1.get("competitor_insight") or []
    valid_competitors = all(str(item.get("name") or "") in KNOWN_COMPETITOR_BUCKETS for item in competitors)
    test3 = {
        "id": 3,
        "name": "NO HALLUCINATION",
        "pass": valid_competitors,
        "competitors": competitors,
    }

    # TEST 4 - consistency (same input -> same output)
    consistency_ok = (
        eval_1.get("score_components") == deterministic_eval.get("score_components")
        and eval_1.get("explanation") == deterministic_eval.get("explanation")
    )
    test4 = {
        "id": 4,
        "name": "CONSISTENCY",
        "pass": consistency_ok,
    }

    output = {
        "tests": [test1, test2, test3, test4],
        "all_passed": all(x.get("pass") for x in [test1, test2, test3, test4]),
        "debug": {
            "features_used": eval_1.get("features_used"),
            "score_components": eval_1.get("score_components"),
            "final_probability": eval_1.get("win_probability"),
        },
    }

    print(json.dumps(output, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
