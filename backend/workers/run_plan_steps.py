"""Run PLAN.md steps sequentially with strict proof output."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from typing import Any, Dict, List

from sqlalchemy import text

from backend.database.session import get_engine
from backend.ingestion.db_writer import OpportunityDBWriter
from backend.ingestion.parser import (
    contains_forbidden_tokens,
    extract_deadline,
    parse_deadline_to_iso,
    valid_structured_opportunity,
)
from backend.ingestion.playwright_client import PlaywrightClient
from backend.ingestion.sam_scraper import SamScraper


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


SEARCH_URL = "https://sam.gov/search/?index=opp"
SEARCH_INPUT_SELECTOR = "#newSimpleSearch"
RESULT_SELECTOR = "a[href*='/opp/'][href*='/view'], a[href*='/workspace/contract/opp/'][href*='/view']"


class StepFailure(Exception):
    pass


async def run_steps(query: str) -> Dict[str, Any]:
    client = PlaywrightClient(user_data_dir="./browser_data", headless=False)
    scraper = SamScraper(client=client)
    writer = OpportunityDBWriter()

    summary: Dict[str, Any] = {
        "query": query,
        "steps": {},
    }

    try:
        # STEP 1: Navigation
        logger.info("[STEP] navigation started")
        page = await client.new_page()
        await page.goto(SEARCH_URL, wait_until="domcontentloaded", timeout=90_000)
        await page.wait_for_selector(SEARCH_INPUT_SELECTOR, timeout=60_000)
        page_url = page.url
        logger.info("[STEP] navigation success page_url=%s", page_url)
        summary["steps"]["step_1_navigation"] = {
            "verified": True,
            "page_url": page_url,
        }

        # STEP 2: Search
        logger.info("[STEP] search execution started query=%s", query)
        await page.fill(SEARCH_INPUT_SELECTOR, query)
        await page.keyboard.press("Enter")
        await page.wait_for_selector(RESULT_SELECTOR, timeout=60_000)
        search_url = page.url
        dom_count = await page.locator(RESULT_SELECTOR).count()
        if dom_count <= 0:
            raise StepFailure("Search completed but no result nodes found")
        logger.info("[STEP] search executed page_url=%s", search_url)
        logger.info("[STEP] results found: %s", dom_count)
        summary["steps"]["step_2_search"] = {
            "verified": True,
            "page_url": search_url,
            "dom_result_count": dom_count,
        }

        # STEP 3: Result Extraction
        logger.info("[STEP] result extraction started")
        candidates = await scraper._extract_search_candidates(page)
        if len(candidates) == 0:
            raise StepFailure("Result extraction returned zero candidates")
        logger.info("[STEP] extracted: %s", len(candidates))
        summary["steps"]["step_3_result_extraction"] = {
            "verified": True,
            "extracted_count": len(candidates),
            "sample": candidates[:5],
        }

        # STEP 4: Detail Extraction
        logger.info("[STEP] detail extraction started")
        detail_page = await client.new_page()
        detailed_records: List[Dict[str, Any]] = []
        skipped_detail = 0

        for candidate in candidates[:12]:
            source_url = str(candidate.get("source_url") or "").strip()
            if not source_url:
                skipped_detail += 1
                continue

            detail_text = await scraper._fetch_detail_text(detail_page, source_url)
            if not detail_text:
                skipped_detail += 1
                continue

            record = {
                "opportunity_id": str(candidate.get("notice_id") or "").strip(),
                "title": str(candidate.get("title") or "").strip(),
                "agency": str(candidate.get("agency") or "").strip(),
                "posted_date": str(candidate.get("posted_date") or "").strip(),
                "response_deadline": str(candidate.get("response_deadline") or "").strip() or extract_deadline(detail_text),
                "source": "sam.gov",
                "source_url": source_url,
            }
            detailed_records.append(record)

        await detail_page.close()

        if len(detailed_records) == 0:
            raise StepFailure("Detail extraction produced zero records")

        logger.info("[STEP] detail extracted: %s", len(detailed_records))
        summary["steps"]["step_4_detail_extraction"] = {
            "verified": True,
            "detail_records": len(detailed_records),
            "detail_skipped": skipped_detail,
        }

        # STEP 5: Parsing / Normalization
        logger.info("[STEP] parsing started")
        normalized: List[Dict[str, Any]] = []
        skipped_parse = 0

        for item in detailed_records:
            normalized_item = {
                "opportunity_id": str(item.get("opportunity_id") or "").strip(),
                "title": str(item.get("title") or "").strip(),
                "agency": str(item.get("agency") or "").strip(),
                "posted_date": parse_deadline_to_iso(str(item.get("posted_date") or "")),
                "response_deadline": parse_deadline_to_iso(str(item.get("response_deadline") or "")),
                "source": "sam.gov",
                "source_url": str(item.get("source_url") or "").strip(),
            }

            if not valid_structured_opportunity(normalized_item):
                skipped_parse += 1
                continue
            token_blob = " ".join(
                [
                    normalized_item["opportunity_id"],
                    normalized_item["title"],
                    normalized_item["agency"],
                ]
            )
            if contains_forbidden_tokens(token_blob):
                skipped_parse += 1
                continue

            normalized.append(normalized_item)

        if len(normalized) == 0:
            raise StepFailure("Parsing/validation produced zero valid records")

        logger.info("[STEP] parsed valid: %s", len(normalized))
        summary["steps"]["step_5_parsing"] = {
            "verified": True,
            "valid_records": len(normalized),
            "skipped": skipped_parse,
        }

        # STEP 6: Database insertion
        logger.info("[STEP] database insertion started")
        await writer.ensure_table()
        insert_counts = await writer.insert_opportunities(normalized)
        logger.info("[STEP] inserted: %s", insert_counts["inserted"])
        logger.info("[STEP] skipped: %s", insert_counts["skipped"])
        summary["steps"]["step_6_database"] = {
            "verified": True,
            "inserted": insert_counts["inserted"],
            "skipped": insert_counts["skipped"],
        }

        # STEP 7: Verification
        logger.info("[STEP] verification started")
        engine = get_engine()
        async with engine.begin() as conn:
            total_rows = int((await conn.execute(text("SELECT COUNT(*) FROM opportunities"))).scalar_one())
            sam_rows = int((await conn.execute(text("SELECT COUNT(*) FROM opportunities WHERE source='sam.gov'"))).scalar_one())
            null_url_rows = int((await conn.execute(text("SELECT COUNT(*) FROM opportunities WHERE source_url IS NULL OR source_url=''"))).scalar_one())
            null_id_rows = int((await conn.execute(text("SELECT COUNT(*) FROM opportunities WHERE opportunity_id IS NULL OR opportunity_id=''"))).scalar_one())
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
            sample_rows = (
                await conn.execute(
                    text(
                        """
                        SELECT opportunity_id, title, agency, posted_date, response_deadline, source, source_url
                        FROM opportunities
                        ORDER BY created_at DESC
                        LIMIT 5
                        """
                    )
                )
            ).mappings().all()

        verification = {
            "test_scraped_at_least_5": len(normalized) >= 5,
            "test_db_rows_at_least_5": total_rows >= 5,
            "test_source_all_sam": sam_rows == total_rows,
            "test_source_url_not_null": null_url_rows == 0,
            "test_opportunity_id_not_null": null_id_rows == 0,
            "test_no_fake_data": fake_rows == 0,
            "counts": {
                "total_rows": total_rows,
                "sam_rows": sam_rows,
                "null_source_url_rows": null_url_rows,
                "null_opportunity_id_rows": null_id_rows,
                "fake_rows": fake_rows,
            },
            "sample_rows": [dict(r) for r in sample_rows],
        }

        if not all(
            [
                verification["test_scraped_at_least_5"],
                verification["test_db_rows_at_least_5"],
                verification["test_source_all_sam"],
                verification["test_source_url_not_null"],
                verification["test_opportunity_id_not_null"],
                verification["test_no_fake_data"],
            ]
        ):
            raise StepFailure(f"Verification failed: {json.dumps(verification, default=str)}")

        logger.info("[STEP] verification success")
        summary["steps"]["step_7_verification"] = {
            "verified": True,
            **verification,
        }

        return summary

    except Exception as exc:
        logger.error("[ERROR] pipeline failed reason=%s", str(exc))
        summary["error"] = str(exc)
        summary["failed"] = True
        return summary
    finally:
        await client.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run PLAN steps sequentially with proof")
    parser.add_argument("query", nargs="?", default="cyber security", help="Search query")
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    result = asyncio.run(run_steps(query=args.query))
    print("\n=== PLAN STEP EXECUTION RESULT ===")
    print(json.dumps(result, indent=2, default=str))
