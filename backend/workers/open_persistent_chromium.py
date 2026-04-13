"""Open a persistent Chromium session for manual sign-in and reuse profile data."""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path

from backend.ingestion.playwright_client import PlaywrightClient


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def open_browser(start_url: str, user_data_dir: str) -> None:
    client = PlaywrightClient(user_data_dir=user_data_dir, headless=False)
    page = None

    try:
        page = await client.new_page()
        await page.goto(start_url, wait_until="domcontentloaded", timeout=90_000)
        logger.info("persistent_browser.opened url=%s", page.url)
        logger.info("persistent_browser.profile_dir=%s", str(Path(user_data_dir).resolve()))
        logger.info("persistent_browser.ready sign in manually and keep this process running")

        # Keep process alive so user can interact with browser.
        while True:
            await asyncio.sleep(1)
    except KeyboardInterrupt:
        logger.info("persistent_browser.shutdown requested")
    finally:
        await client.close()
        logger.info("persistent_browser.closed")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Open persistent Chromium for manual login")
    parser.add_argument(
        "--url",
        default="https://sam.gov/search/?index=opp",
        help="URL to open in browser",
    )
    parser.add_argument(
        "--profile-dir",
        default="./browser_data",
        help="Directory used for persistent Chromium profile",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    asyncio.run(open_browser(start_url=args.url, user_data_dir=args.profile_dir))
