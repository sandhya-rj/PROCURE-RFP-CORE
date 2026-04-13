"""Step 2 verifier: execute SAM.gov search and prove result nodes are visible."""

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
QUERY = "cyber security"
SEARCH_INPUT_SELECTOR = "#newSimpleSearch"
RESULT_ITEM_SELECTOR = "a[href*='/opp/'][href*='/view'], a[href*='/workspace/contract/opp/'][href*='/view']"


async def verify_step2_search() -> Dict[str, Any]:
    client = PlaywrightClient(user_data_dir="./browser_data", headless=False)

    try:
        page = await client.new_page()
        await page.goto(SEARCH_URL, wait_until="domcontentloaded", timeout=90_000)
        await page.wait_for_selector(SEARCH_INPUT_SELECTOR, timeout=60_000)

        await page.fill(SEARCH_INPUT_SELECTOR, QUERY)
        logger.info("step2.query_entered query=%s", QUERY)

        await page.keyboard.press("Enter")

        # Wait until at least one opportunity link is present in DOM.
        await page.wait_for_selector(RESULT_ITEM_SELECTOR, timeout=60_000)

        current_url = page.url
        result_count = await page.locator(RESULT_ITEM_SELECTOR).count()
        results_container_detected = result_count > 0

        logger.info("step2.search_url_after_submit url=%s", current_url)
        logger.info("step2.results_container_detected detected=%s", results_container_detected)
        logger.info("step2.dom_result_count count=%s", result_count)

        return {
            "step": "step_2_search_execution",
            "query": QUERY,
            "search_executed": results_container_detected,
            "current_url": current_url,
            "results_container_detected": results_container_detected,
            "dom_result_count": result_count,
            "errors": [],
        }
    except PlaywrightError as exc:
        logger.error("step2.search_error error=%s", str(exc))
        return {
            "step": "step_2_search_execution",
            "query": QUERY,
            "search_executed": False,
            "current_url": SEARCH_URL,
            "results_container_detected": False,
            "dom_result_count": 0,
            "errors": [str(exc)],
        }
    finally:
        await client.close()


if __name__ == "__main__":
    result = asyncio.run(verify_step2_search())
    print("\n=== STEP 2 SEARCH RESULT ===")
    print(json.dumps(result, indent=2))
