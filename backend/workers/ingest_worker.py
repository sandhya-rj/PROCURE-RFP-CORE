"""One-shot ingestion worker: Playwright -> SAM.gov -> Postgres."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from urllib.parse import urlparse
from typing import Any, Dict

from sqlalchemy import text

from backend.database.session import get_engine
from backend.ingestion.db_writer import OpportunityDBWriter
from backend.ingestion.playwright_client import PlaywrightClient
from backend.ingestion.parser import contains_forbidden_tokens
from backend.ingestion.sam_scraper import SamScraper


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def ingest_once(query: str) -> Dict[str, Any]:
    """Runs one ingestion cycle and returns execution summary."""
    client = PlaywrightClient(user_data_dir="./browser_data", headless=False)
    scraper = SamScraper(client=client)
    writer = OpportunityDBWriter()

    try:
        await writer.ensure_table()

        logger.info("step2.search.start query=%s", query)
        records, metrics = await scraper.scrape(query=query, pages=2, max_records=12)
        logger.info("step2.search.verify records_found=%s", metrics.records_found)
        logger.info("step3.extract.verify records_extracted=%s", len(records))

        extracted_items = [
            {
                "title": row.get("title"),
                "agency": row.get("agency"),
                "notice_id": row.get("opportunity_id"),
                "url": row.get("source_url"),
            }
            for row in records[:5]
        ]

        insert_counts = await writer.insert_opportunities(records)
        samples = await writer.fetch_sample_rows(limit=5)

        logger.info("ingest.summary pages_visited=%s", metrics.pages_visited)
        logger.info("ingest.summary records_found=%s", metrics.records_found)
        logger.info("ingest.summary records_parsed=%s", metrics.records_parsed)
        logger.info("ingest.summary records_inserted=%s", insert_counts["inserted"])
        logger.info("ingest.summary records_skipped=%s", metrics.records_skipped + insert_counts["skipped"])

        verification = await run_verification_checks(query=query, scraped_count=metrics.records_parsed)

        return {
            "query": query,
            "pages_visited": metrics.pages_visited,
            "results_found": metrics.records_found,
            "total_extracted": metrics.records_parsed,
            "total_inserted": insert_counts["inserted"],
            "records_skipped": metrics.records_skipped + insert_counts["skipped"],
            "extracted_items": extracted_items,
            "sample_records": samples,
            "verification": verification,
        }
    finally:
        await client.close()


async def verify_db(limit: int = 5) -> list[dict[str, Any]]:
    engine = get_engine()
    stmt = text(
        """
        SELECT opportunity_id, title, agency, notice_type, posted_date, response_deadline, source, source_url
        FROM opportunities
        ORDER BY created_at DESC
        LIMIT :limit;
        """
    )
    async with engine.begin() as conn:
        result = await conn.execute(stmt, {"limit": limit})
        rows = result.mappings().all()
    return [dict(row) for row in rows]


def _is_valid_url(value: str) -> bool:
    parsed = urlparse(value or "")
    return bool(parsed.scheme in {"http", "https"} and parsed.netloc)


def _has_synthetic_id(value: str) -> bool:
    raw = value or ""
    if contains_forbidden_tokens(raw):
        return True
    return raw.lower().startswith("synthetic")


async def run_verification_checks(query: str, scraped_count: int) -> Dict[str, Any]:
    rows = await verify_db(limit=50)

    test1 = scraped_count >= 5
    test2 = len(rows) >= 5

    field_failures = []
    fake_failures = []
    for row in rows:
        if row.get("source") != "sam.gov":
            field_failures.append({"opportunity_id": row.get("opportunity_id"), "reason": "source_not_sam"})
        if not row.get("opportunity_id"):
            field_failures.append({"opportunity_id": row.get("opportunity_id"), "reason": "missing_opportunity_id"})
        if not _is_valid_url(str(row.get("source_url") or "")):
            field_failures.append({"opportunity_id": row.get("opportunity_id"), "reason": "invalid_source_url"})

        check_blob = " ".join([
            str(row.get("opportunity_id") or ""),
            str(row.get("title") or ""),
            str(row.get("agency") or ""),
        ])
        if contains_forbidden_tokens(check_blob) or _has_synthetic_id(str(row.get("opportunity_id") or "")):
            fake_failures.append({"opportunity_id": row.get("opportunity_id"), "reason": "forbidden_token_or_synthetic_id"})

    return {
        "query": query,
        "test_1_scraped_at_least_5": test1,
        "test_2_db_has_at_least_5": test2,
        "test_3_field_validation": len(field_failures) == 0,
        "test_4_no_fake_data_tokens": len(fake_failures) == 0,
        "rows_checked": len(rows),
        "field_failures": field_failures,
        "fake_failures": fake_failures,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one SAM.gov ingestion cycle")
    parser.add_argument("query", nargs="?", default="cyber security", help="Search query")
    return parser.parse_args()


async def _run() -> None:
    args = _parse_args()
    summary = await ingest_once(args.query)
    print("\n=== INGESTION SUMMARY ===")
    print(json.dumps(summary, indent=2))

    rows = await verify_db(limit=5)
    print("\n=== DB VERIFICATION (opportunity_id, title, source, source_url) ===")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    asyncio.run(_run())
