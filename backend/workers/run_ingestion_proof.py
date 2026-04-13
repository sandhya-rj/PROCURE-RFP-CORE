"""Run strict SAM ingestion proof with pagination, extraction, DB, and API evidence."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from typing import Any, Dict

import httpx
from sqlalchemy import text

from backend.database.session import get_engine
from backend.ingestion.db_writer import OpportunityDBWriter
from backend.ingestion.parser import valid_structured_opportunity
from backend.ingestion.playwright_client import PlaywrightClient
from backend.ingestion.sam_scraper import SamScraper


logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def _db_evidence(query: str) -> Dict[str, Any]:
    engine = get_engine()
    async with engine.begin() as conn:
        total_rows = int((await conn.execute(text("SELECT COUNT(*) FROM opportunities WHERE source='sam.gov'"))).scalar_one())
        query_rows = int(
            (
                await conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM opportunities
                        WHERE source='sam.gov'
                          AND (
                            title ILIKE :q
                            OR COALESCE(description, '') ILIKE :q
                            OR COALESCE(agency, '') ILIKE :q
                          )
                        """
                    ),
                    {"q": f"%{query.split()[0]}%"},
                )
            ).scalar_one()
        )
        fake_rows = int(
            (
                await conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM opportunities
                        WHERE opportunity_id ~* '(demo|mock|test|synthetic)'
                           OR title ~* '(demo|mock|test|synthetic)'
                           OR COALESCE(agency, '') ~* '(demo|mock|test|synthetic)'
                        """
                    )
                )
            ).scalar_one()
        )
        null_agency_rows = int(
            (
                await conn.execute(
                    text("SELECT COUNT(*) FROM opportunities WHERE source='sam.gov' AND (agency IS NULL OR TRIM(agency)='')")
                )
            ).scalar_one()
        )
        null_source_url_rows = int(
            (
                await conn.execute(
                    text("SELECT COUNT(*) FROM opportunities WHERE source='sam.gov' AND (source_url IS NULL OR TRIM(source_url)='')")
                )
            ).scalar_one()
        )
        sample_rows = (
            await conn.execute(
                text(
                    """
                    SELECT opportunity_id, title, agency, source_url
                    FROM opportunities
                    WHERE source='sam.gov'
                    ORDER BY created_at DESC
                    LIMIT 5
                    """
                )
            )
        ).mappings().all()

    return {
        "total_sam_rows": total_rows,
        "query_rows": query_rows,
        "fake_rows": fake_rows,
        "null_agency_rows": null_agency_rows,
        "null_source_url_rows": null_source_url_rows,
        "sample_rows": [dict(r) for r in sample_rows],
    }


async def _api_evidence(query: str) -> Dict[str, Any]:
    api_url = "http://127.0.0.1:8000/api/agent/run"
    payload = {
        "query": query,
        "company_description": query,
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(api_url, json=payload)
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    except Exception as exc:
        return {"request_ok": False, "error": str(exc), "api_url": api_url}

    opportunities = body.get("opportunities") if isinstance(body, dict) else []
    opportunities = opportunities if isinstance(opportunities, list) else []

    valid_source = sum(1 for item in opportunities if str(item.get("source") or "").lower() == "sam.gov")
    valid_agency = sum(1 for item in opportunities if str(item.get("agency") or "").strip())
    valid_url = sum(1 for item in opportunities if str(item.get("source_url") or "").strip())
    compact_sample = [
        {
            "opportunity_id": item.get("opportunity_id"),
            "title": item.get("title"),
            "agency": item.get("agency"),
            "source": item.get("source"),
            "source_url": item.get("source_url"),
        }
        for item in opportunities[:5]
    ]

    return {
        "request_ok": True,
        "status_code": resp.status_code,
        "api_url": api_url,
        "opportunities_count": len(opportunities),
        "sam_source_count": valid_source,
        "agency_present_count": valid_agency,
        "source_url_present_count": valid_url,
        "sample": compact_sample,
    }


async def run_proof(query: str) -> Dict[str, Any]:
    client = PlaywrightClient(user_data_dir="./browser_data/proof_runner", headless=True)
    scraper = SamScraper(client=client)
    writer = OpportunityDBWriter()

    try:
        scraped_records, metrics = await scraper.scrape(query=query, pages=3, max_records=120)
        valid_records = [item for item in scraped_records if valid_structured_opportunity(item)]

        await writer.ensure_table()
        insert_counts = await writer.insert_opportunities(valid_records)

        total_candidates = metrics.records_found
        unique_detail_attempts = metrics.records_parsed + metrics.records_skipped
        success_rate = (metrics.records_parsed / unique_detail_attempts * 100.0) if unique_detail_attempts else 0.0

        db_evidence = await _db_evidence(query)
        api_evidence = await _api_evidence(query)

        return {
            "query": query,
            "pagination_log": {
                "pages_scraped": metrics.pages_visited,
                "total_candidates": total_candidates,
            },
            "extraction_success_rate": {
                "total_scraped": unique_detail_attempts,
                "valid_records": len(valid_records),
                "success_rate": round(success_rate, 2),
            },
            "db_insert_log": insert_counts,
            "db_quality": db_evidence,
            "api_quality": api_evidence,
        }
    finally:
        await client.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run strict ingestion proof")
    parser.add_argument("query", nargs="?", default="cyber security", help="search query")
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    result = asyncio.run(run_proof(args.query))
    print("INGESTION_PROOF_RESULT")
    print(json.dumps(result, indent=2, default=str))
