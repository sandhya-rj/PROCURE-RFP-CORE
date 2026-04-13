"""Step 1 verifier: persistent Playwright navigation to SAM.gov Contract Opportunities."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict

from playwright.async_api import Error as PlaywrightError  # type: ignore[reportMissingImports]

from backend.ingestion.playwright_client import PlaywrightClient


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


SEARCH_URL = "https://sam.gov/search/?index=opp"


async def verify_navigation() -> Dict[str, Any]:
    """Open persistent browser and verify SAM.gov Contract Opportunities page loads."""
    client = PlaywrightClient(user_data_dir="./browser_data", headless=False)

    try:
        page = await client.new_page()
        logger.info("[STEP] navigation started url=%s", SEARCH_URL)
        await page.goto(SEARCH_URL, wait_until="domcontentloaded", timeout=90_000)

        # Required explicit wait strategy for dynamic elements.
        await page.wait_for_selector("#newSimpleSearch", timeout=60_000)

        title = await page.title()
        current_url = page.url
        if "sam.gov" not in current_url or "index=opp" not in current_url:
            raise PlaywrightError(f"Unexpected page URL after navigation: {current_url}")

        logger.info("[STEP] navigation success page_url=%s", current_url)
        logger.info("[STEP] selector verified selector=#newSimpleSearch contract_opportunities=index=opp")

        return {
            "step": "step_1_navigation",
            "verified": True,
            "search_query": None,
            "page_url": current_url,
            "page_title": title,
            "errors": [],
        }
    except PlaywrightError as exc:
        logger.error("[ERROR] navigation failed error=%s", str(exc))
        return {
            "step": "step_1_navigation",
            "verified": False,
            "search_query": None,
            "page_url": SEARCH_URL,
            "page_title": "",
            "errors": [str(exc)],
        }
    finally:
        await client.close()


if __name__ == "__main__":
    result = asyncio.run(verify_navigation())
    print("\n=== STEP 1 NAVIGATION RESULT ===")
    print(json.dumps(result, indent=2))
