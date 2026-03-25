"""
Playwright-based spider for JavaScript-heavy procurement portals.
Handles BidNet Direct, DemandStar, NASPO, and Sourcewell.
"""

import asyncio
import logging
import re
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from backend.core.config import settings
from backend.core.exceptions import CrawlerError

logger = logging.getLogger(__name__)


class PlaywrightBaseCrawler:
    """Base class for Playwright-based scrapers."""

    SOURCE_NAME = "unknown"

    def __init__(self, headless: bool = True):
        self.headless = headless
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None

    async def __aenter__(self):
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=self.headless,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ],
        )
        self._context = await self._browser.new_context(
            user_agent=settings.USER_AGENT,
            viewport={"width": 1280, "height": 720},
            java_script_enabled=True,
        )
        return self

    async def __aexit__(self, *args):
        if self._context:
            await self._context.close()
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    async def new_page(self) -> Page:
        page = await self._context.new_page()
        page.set_default_timeout(30000)
        page.set_default_navigation_timeout(30000)
        return page

    async def safe_text(self, page: Page, selector: str, default: str = "") -> str:
        try:
            el = await page.query_selector(selector)
            if el:
                return (await el.text_content() or "").strip()
        except Exception:
            pass
        return default

    async def safe_attr(self, page: Page, selector: str, attr: str, default: str = "") -> str:
        try:
            el = await page.query_selector(selector)
            if el:
                return (await el.get_attribute(attr) or "").strip()
        except Exception:
            pass
        return default

    async def crawl(self) -> AsyncGenerator[Dict[str, Any], None]:
        raise NotImplementedError


class BidNetSpider(PlaywrightBaseCrawler):
    """Spider for BidNet Direct public solicitations."""

    SOURCE_NAME = "bidnet"
    BASE_URL = settings.BIDNET_BASE_URL

    async def crawl(self) -> AsyncGenerator[Dict[str, Any], None]:
        logger.info("BidNetSpider starting")
        page = await self.new_page()
        total = 0

        try:
            await page.goto(self.BASE_URL, wait_until="networkidle")
            await page.wait_for_selector(".solicitation-list, table, .bid-row", timeout=15000)

            # Iterate pages
            while True:
                rows = await page.query_selector_all(".solicitation-row, tr.bid-item, .bid-listing")
                if not rows:
                    # Fallback to generic table rows
                    rows = await page.query_selector_all("table tbody tr")

                for row in rows:
                    try:
                        opp = await self._parse_row(page, row)
                        if opp:
                            total += 1
                            yield opp
                    except Exception as e:
                        logger.warning("BidNet row parse error: %s", e)

                # Try to click "next page"
                next_btn = await page.query_selector("a.next, button[aria-label='Next'], .pagination-next:not(.disabled)")
                if not next_btn:
                    break
                await next_btn.click()
                await page.wait_for_load_state("networkidle")
                await asyncio.sleep(1)

        except Exception as e:
            logger.error("BidNetSpider error: %s", e)
            raise CrawlerError(f"BidNet crawl failed: {str(e)}")
        finally:
            await page.close()

        logger.info("BidNetSpider complete — fetched %d opportunities", total)

    async def _parse_row(self, page: Page, row) -> Optional[Dict[str, Any]]:
        cells = await row.query_selector_all("td")
        texts = [((await c.text_content()) or "").strip() for c in cells]
        if len(texts) < 3:
            return None

        title = texts[0] if texts else "Unknown"
        agency = texts[1] if len(texts) > 1 else "Unknown"
        deadline_raw = texts[2] if len(texts) > 2 else ""

        # Try to get URL
        link_el = await row.query_selector("a")
        url = ""
        if link_el:
            href = await link_el.get_attribute("href") or ""
            if href and not href.startswith("http"):
                href = f"https://www.bidnetdirect.com{href}"
            url = href

        opp_id = f"BIDNET-{abs(hash(title + agency))}"

        return {
            "opportunity_id": opp_id,
            "title": title[:1024],
            "agency": agency[:512],
            "source": self.SOURCE_NAME,
            "procurement_type": "RFP",
            "status": "ACTIVE",
            "published_date": None,
            "submission_deadline": self._parse_date(deadline_raw),
            "description": "",
            "opportunity_url": url,
            "document_urls": [],
        }

    def _parse_date(self, raw: str) -> Optional[datetime]:
        for fmt in ["%m/%d/%Y", "%Y-%m-%d", "%B %d, %Y"]:
            try:
                return datetime.strptime(raw.strip(), fmt)
            except ValueError:
                continue
        return None


class DemandStarSpider(PlaywrightBaseCrawler):
    """Spider for DemandStar public opportunity search."""

    SOURCE_NAME = "demandstar"
    BASE_URL = settings.DEMANDSTAR_BASE_URL
    API_URL = "https://api.demandstar.com/v1/solicitations"

    async def crawl(self) -> AsyncGenerator[Dict[str, Any], None]:
        """
        DemandStar exposes a REST API that the frontend calls.
        We intercept the XHR request to get structured data.
        """
        logger.info("DemandStarSpider starting")
        page = await self.new_page()
        total = 0
        captured_data: List[Dict] = []

        async def handle_response(response):
            if "solicitations" in response.url and response.request.method == "GET":
                try:
                    data = await response.json()
                    items = data.get("data", data.get("results", data.get("solicitations", [])))
                    if isinstance(items, list):
                        captured_data.extend(items)
                except Exception:
                    pass

        page.on("response", handle_response)

        try:
            await page.goto(self.BASE_URL, wait_until="networkidle")
            await asyncio.sleep(3)  # Allow XHR to complete

            for raw in captured_data:
                opp = self._parse_demandstar(raw)
                if opp:
                    total += 1
                    yield opp

        except Exception as e:
            logger.error("DemandStarSpider error: %s", e)
        finally:
            await page.close()

        logger.info("DemandStarSpider complete — fetched %d", total)

    def _parse_demandstar(self, raw: Dict) -> Optional[Dict[str, Any]]:
        opp_id = raw.get("id") or raw.get("solicitationId") or raw.get("noticeId")
        if not opp_id:
            return None
        return {
            "opportunity_id": f"DEMANDSTAR-{opp_id}",
            "title": raw.get("title", "Unknown")[:1024],
            "agency": raw.get("agencyName", raw.get("entity", "Unknown"))[:512],
            "source": self.SOURCE_NAME,
            "procurement_type": raw.get("type", "RFP"),
            "status": "ACTIVE",
            "published_date": None,
            "submission_deadline": raw.get("dueDate"),
            "description": raw.get("description", ""),
            "opportunity_url": raw.get("url", raw.get("detailUrl", "")),
            "document_urls": raw.get("attachments", []),
        }


class NASPOSpider(PlaywrightBaseCrawler):
    """Spider for NASPO ValuePoint cooperative contracts."""

    SOURCE_NAME = "naspo"
    BASE_URL = settings.NASPO_BASE_URL

    async def crawl(self) -> AsyncGenerator[Dict[str, Any], None]:
        logger.info("NASPOSpider starting")
        page = await self.new_page()
        total = 0

        try:
            await page.goto(self.BASE_URL, wait_until="networkidle")
            await asyncio.sleep(2)

            # NASPO lists contracts as cards/table rows
            items = await page.query_selector_all(".contract-item, .portfolio-item, .contract-card")

            for item in items:
                try:
                    title = await self.safe_text(page=page, selector="h2, h3, .title")
                    if not title:
                        # Fall back to item-level query
                        title_el = await item.query_selector("h2, h3, .contract-title, .title")
                        title = ((await title_el.text_content()) or "").strip() if title_el else "Unknown"

                    agency = "NASPO ValuePoint"
                    link_el = await item.query_selector("a")
                    url = ""
                    if link_el:
                        href = await link_el.get_attribute("href") or ""
                        url = href if href.startswith("http") else f"https://www.naspovaluepoint.org{href}"

                    opp_id = f"NASPO-{abs(hash(title + url))}"

                    if title and title != "Unknown":
                        total += 1
                        yield {
                            "opportunity_id": opp_id,
                            "title": title[:1024],
                            "agency": agency,
                            "source": self.SOURCE_NAME,
                            "procurement_type": "IDIQ",
                            "status": "ACTIVE",
                            "published_date": None,
                            "submission_deadline": None,
                            "description": "",
                            "opportunity_url": url,
                            "document_urls": [],
                        }
                except Exception as e:
                    logger.warning("NASPOSpider row parse error: %s", e)

        except Exception as e:
            logger.error("NASPOSpider error: %s", e)
        finally:
            await page.close()

        logger.info("NASPOSpider complete — fetched %d", total)


class SourcewellSpider(PlaywrightBaseCrawler):
    """Spider for Sourcewell cooperative purchasing contracts."""

    SOURCE_NAME = "sourcewell"
    BASE_URL = settings.SOURCEWELL_BASE_URL

    async def crawl(self) -> AsyncGenerator[Dict[str, Any], None]:
        logger.info("SourcewellSpider starting")
        page = await self.new_page()
        total = 0

        try:
            await page.goto(self.BASE_URL, wait_until="networkidle")
            await asyncio.sleep(2)

            # Sourcewell has a searchable contract catalog
            contracts = await page.query_selector_all(".views-row, .contract-row, tr.contract")

            for contract in contracts:
                try:
                    title_el = await contract.query_selector("h3, h4, td.title, .contract-title")
                    title = ((await title_el.text_content()) or "").strip() if title_el else "Unknown"
                    if not title or title == "Unknown":
                        continue

                    link_el = await contract.query_selector("a")
                    url = ""
                    if link_el:
                        href = await link_el.get_attribute("href") or ""
                        url = href if href.startswith("http") else f"https://www.sourcewell-mn.gov{href}"

                    opp_id = f"SOURCEWELL-{abs(hash(title + url))}"
                    total += 1
                    yield {
                        "opportunity_id": opp_id,
                        "title": title[:1024],
                        "agency": "Sourcewell",
                        "source": self.SOURCE_NAME,
                        "procurement_type": "IDIQ",
                        "status": "ACTIVE",
                        "published_date": None,
                        "submission_deadline": None,
                        "description": "",
                        "opportunity_url": url,
                        "document_urls": [],
                    }
                except Exception as e:
                    logger.warning("SourcewellSpider row error: %s", e)

        except Exception as e:
            logger.error("SourcewellSpider error: %s", e)
        finally:
            await page.close()

        logger.info("SourcewellSpider complete — fetched %d", total)
