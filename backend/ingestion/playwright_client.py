"""Persistent Playwright browser client for ingestion workers."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from playwright.async_api import BrowserContext, Page, async_playwright


class PlaywrightClient:
    """Manages a persistent Chromium context for SAM.gov scraping sessions."""

    def __init__(self, user_data_dir: str = "./browser_data", headless: bool = False) -> None:
        self.user_data_dir = Path(user_data_dir).resolve()
        self.headless = headless
        self._pw = None
        self.context: Optional[BrowserContext] = None

    async def start(self) -> BrowserContext:
        if self.context is not None:
            return self.context

        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        self._pw = await async_playwright().start()
        self.context = await self._pw.chromium.launch_persistent_context(
            channel="chrome",
            user_data_dir=str(self.user_data_dir),
            headless=self.headless,
            viewport={"width": 1440, "height": 900},
            args=["--disable-blink-features=AutomationControlled"],
        )
        return self.context

    async def new_page(self) -> Page:
        context = await self.start()
        page = await context.new_page()
        page.set_default_timeout(60_000)
        return page

    async def close(self) -> None:
        if self.context is not None:
            await self.context.close()
            self.context = None
        if self._pw is not None:
            await self._pw.stop()
            self._pw = None
