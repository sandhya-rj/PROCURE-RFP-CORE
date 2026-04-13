from __future__ import annotations

import logging
import re
from typing import Any, Dict, List
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from backend.ingestion.parser import normalize_url, parse_agency, parse_posted_date, parse_response_deadline, parse_title_from_block
from backend.ingestion.models.rfp_raw import RfpRaw
from backend.ingestion.playwright_client import PlaywrightClient
from backend.ingestion.sources.sam_api_client import SamApiClient
from backend.ingestion.utils.http_client import HttpClient
from backend.ingestion.utils.parser import parse_datetime, parse_sgs_page

logger = logging.getLogger(__name__)


class SamGovScraper:
    def __init__(self, http_client: HttpClient) -> None:
        self.http_client = http_client
        self.api_client = SamApiClient(timeout_seconds=30.0, max_attempts=3)

    async def scrape_paginated(
        self,
        *,
        start_page: int = 1,
        max_pages: int = 10,
        page_size: int = 100,
        query: str = "*",
        query_params: Dict[str, Any] | None = None,
        query_tag: str = "",
    ) -> List[RfpRaw]:
        all_rows: List[RfpRaw] = []

        start_offset = max(0, (start_page - 1) * page_size)
        for step in range(max_pages):
            offset = start_offset + (step * page_size)
            try:
                payload = await self.api_client.fetch_page_async(
                    query=query,
                    offset=offset,
                    size=page_size,
                    query_params=query_params,
                )
                rows = parse_sgs_page(payload)
                if query_tag:
                    for row in rows:
                        row.query_tag = query_tag
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "sam_scraper.primary_api_failed query=%s offset=%s size=%s error=%s",
                    query,
                    offset,
                    page_size,
                    str(exc),
                )
                if not all_rows:
                    logger.warning("sam_scraper.switch_to_playwright reason=primary_api_unavailable")
                    return await self._playwright_fallback_bulk(pages=max_pages)
                break

            if not rows:
                logger.info("sam_scraper.pagination_stop offset=%s reason=no_rows", offset)
                break
            logger.info("sam_scraper.page_done offset=%s fetched=%s", offset, len(rows))
            all_rows.extend(rows)

        return all_rows

    async def _playwright_fallback_bulk(self, *, pages: int) -> List[RfpRaw]:
        client = PlaywrightClient(headless=True)
        try:
            page = await client.new_page()
            await page.goto("https://sam.gov/search/?index=opp", wait_until="domcontentloaded", timeout=90000)
            await page.wait_for_selector("#newSimpleSearch", timeout=60000)
            await page.fill("#newSimpleSearch", "information technology")
            await page.keyboard.press("Enter")
            await page.wait_for_selector("a[href*='/opp/'][href*='/view']", timeout=60000)

            search_url = page.url
            rows: List[RfpRaw] = []
            seen = set()
            for page_index in range(1, max(pages, 1) + 1):
                url = self._url_with_page(search_url, page_index)
                await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                await page.wait_for_selector("a[href*='/opp/'][href*='/view']", timeout=60000)

                candidates = await page.evaluate(
                    """
                    () => {
                        const anchors = Array.from(document.querySelectorAll("a[href*='/opp/'][href*='/view']"));
                        return anchors.map((a) => {
                            const href = a.getAttribute('href') || a.href || '';
                            const container = a.closest('article, li, .search-result, .usa-card, .grid-row, div');
                            const blockText = container ? container.innerText : '';
                            return {
                                href,
                                title: (a.textContent || '').trim(),
                                blockText,
                            };
                        });
                    }
                    """
                )

                for item in candidates or []:
                    href = str(item.get("href") or "")
                    source_url = normalize_url(href)
                    notice_id_match = re.search(r"/opp/([^/]+)/view", source_url)
                    if not notice_id_match:
                        continue
                    opportunity_id = notice_id_match.group(1).strip()
                    if opportunity_id in seen:
                        continue
                    seen.add(opportunity_id)

                    block_text = str(item.get("blockText") or "")
                    title = str(item.get("title") or "").strip() or parse_title_from_block(block_text)
                    agency = parse_agency(block_text)
                    if not title or not agency:
                        continue

                    rows.append(
                        RfpRaw(
                            opportunity_id=opportunity_id,
                            title=title,
                            agency=agency,
                            posted_date=parse_datetime(parse_posted_date(block_text)),
                            response_deadline=parse_datetime(parse_response_deadline(block_text)),
                            source_url=source_url,
                            document_links=[],
                        )
                    )
        except Exception as exc:  # noqa: BLE001
            logger.error("sam_scraper.playwright_failed pages=%s error=%s", pages, str(exc))
            return []
        finally:
            await client.close()

        logger.info("sam_scraper.playwright_bulk_done pages=%s fetched=%s", pages, len(rows))
        return rows

    def _url_with_page(self, current_url: str, page_number: int) -> str:
        parsed = urlparse(current_url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query["page"] = str(page_number)
        if "index" not in query:
            query["index"] = "opp"
        new_query = urlencode(query, doseq=True)
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment))
