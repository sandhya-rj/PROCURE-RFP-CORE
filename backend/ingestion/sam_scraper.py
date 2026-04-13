"""Playwright-powered SAM.gov scraper for real opportunity ingestion."""

from __future__ import annotations

import logging
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from playwright.async_api import Error as PlaywrightError

from backend.ingestion.parser import (
    extract_deadline,
    extract_description,
    extract_notice_id,
    parse_notice_type,
    parse_posted_date,
    parse_response_deadline,
    normalize_url,
    parse_agency,
    parse_title_from_block,
    valid_structured_opportunity,
)
from backend.ingestion.playwright_client import PlaywrightClient


logger = logging.getLogger(__name__)


@dataclass
class ScrapeMetrics:
    pages_visited: int = 0
    records_found: int = 0
    records_parsed: int = 0
    records_skipped: int = 0
    errors: int = 0


class SamScraper:
    """Scrapes SAM.gov search pages and detail pages into strict structured records."""

    SEARCH_URL = "https://sam.gov/search/?index=opp"

    def __init__(self, client: PlaywrightClient) -> None:
        self.client = client

    async def scrape(self, query: str, pages: int = 3, max_records: int = 120) -> Tuple[List[Dict[str, Any]], ScrapeMetrics]:
        metrics = ScrapeMetrics()
        search_page = await self.client.new_page()

        try:
            await self._submit_search(search_page, query)
        except PlaywrightError as exc:
            metrics.errors += 1
            logger.error("sam_scraper.search_failed query=%s reason=%s", query, str(exc))
            await search_page.close()
            return [], metrics

        logger.info("sam_scraper.search_query query=%s", query)
        logger.info("sam_scraper.search_page_url url=%s", search_page.url)

        candidates: List[Dict[str, str]] = []
        for page_index in range(1, pages + 1):
            url = self._url_with_page(search_page.url, page_index)
            logger.info("sam_scraper.page_visit page=%s url=%s", page_index, url)

            try:
                await search_page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                await search_page.wait_for_selector("a[href*='/opp/'][href*='/view']", timeout=60_000)
            except PlaywrightError as exc:
                metrics.errors += 1
                logger.error("sam_scraper.page_error page=%s reason=%s", page_index, str(exc))
                continue

            metrics.pages_visited += 1
            found_on_page = await self._extract_search_candidates(search_page)
            metrics.records_found += len(found_on_page)
            candidates.extend(found_on_page)

            if len(candidates) >= max_records:
                candidates = candidates[:max_records]
                break

        unique_candidates = self._dedupe_candidates(candidates)
        logger.info(
            "PAGINATION_LOG: pages_scraped=%s total_candidates=%s",
            metrics.pages_visited,
            len(unique_candidates),
        )
        logger.info("sam_scraper.search_summary pages_visited=%s records_found=%s unique_candidates=%s", metrics.pages_visited, metrics.records_found, len(unique_candidates))

        if not unique_candidates:
            logger.error("sam_scraper.no_results query=%s", query)
            await search_page.close()
            return [], metrics

        detail_page = await self.client.new_page()
        structured: List[Dict[str, Any]] = []

        for candidate in unique_candidates:
            notice_id = candidate.get("notice_id", "").strip()
            source_url = candidate.get("source_url", "").strip()

            if not notice_id:
                metrics.records_skipped += 1
                logger.info("sam_scraper.skip reason=missing_notice_id url=%s", source_url)
                continue
            if not source_url:
                metrics.records_skipped += 1
                logger.info("sam_scraper.skip reason=missing_url notice_id=%s", notice_id)
                continue

            record = await self._extract_detail_record(
                page=detail_page,
                source_url=source_url,
                notice_id_hint=notice_id,
                title_hint=candidate.get("title", "").strip(),
            )
            if not record:
                metrics.records_skipped += 1
                logger.info("sam_scraper.skip reason=detail_extraction_failed notice_id=%s", notice_id)
                continue

            if not valid_structured_opportunity(record):
                metrics.records_skipped += 1
                logger.info("sam_scraper.skip reason=invalid_record notice_id=%s", notice_id)
                continue

            logger.info(
                "SCRAPER_DETAIL_LOG: opportunity_url=%s title=%s agency=%s",
                source_url,
                record.get("title", ""),
                record.get("agency", ""),
            )

            structured.append(record)
            metrics.records_parsed += 1

        success_rate = 0.0
        if unique_candidates:
            success_rate = (metrics.records_parsed / len(unique_candidates)) * 100.0
        logger.info(
            "EXTRACTION_SUCCESS_RATE: total_scraped=%s valid_records=%s success_rate=%.2f",
            len(unique_candidates),
            metrics.records_parsed,
            success_rate,
        )

        await search_page.close()
        await detail_page.close()
        return structured, metrics

    async def _submit_search(self, page, query: str) -> None:
        await page.goto(self.SEARCH_URL, wait_until="domcontentloaded", timeout=90_000)
        await page.wait_for_selector("#newSimpleSearch", timeout=60_000)

        # Search input is stable on SAM.gov header search form.
        await page.fill("#newSimpleSearch", query)
        await page.keyboard.press("Enter")
        await page.wait_for_load_state("domcontentloaded")
        await page.wait_for_selector("a[href*='/opp/'][href*='/view']", timeout=60_000)

    def _url_with_page(self, current_url: str, page_number: int) -> str:
        parsed = urlparse(current_url)
        query = OrderedDict(parse_qsl(parsed.query, keep_blank_values=True))
        query["page"] = str(page_number)
        if "index" not in query:
            query["index"] = "opp"
        new_query = urlencode(list(query.items()), doseq=True)
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment))

    async def _extract_search_candidates(self, page) -> List[Dict[str, str]]:
        nodes = await page.evaluate(
            """
            () => {
                            const anchors = Array.from(document.querySelectorAll("a[href*='/opp/'][href*='/view'], a[href*='/workspace/contract/opp/'][href*='/view']"));
              return anchors.map((a) => {
                const href = a.getAttribute('href') || a.href || '';
                const container = a.closest('article, li, .search-result, .usa-card, .grid-row, div');
                const blockText = container ? container.innerText : '';
                return {
                  href,
                  title: (a.textContent || '').trim(),
                  blockText: blockText || ''
                };
              });
            }
            """
        )

        candidates: List[Dict[str, str]] = []
        for node in nodes or []:
            source_url = normalize_url(node.get("href") or "")
            notice_id = extract_notice_id(source_url) or ""
            block_text = node.get("blockText") or ""
            title = (node.get("title") or "").strip() or parse_title_from_block(block_text)
            agency = parse_agency(block_text)

            candidates.append(
                {
                    "notice_id": notice_id,
                    "title": title,
                    "agency": agency,
                    "notice_type": parse_notice_type(block_text),
                    "posted_date": parse_posted_date(block_text),
                    "response_deadline": parse_response_deadline(block_text),
                    "source_url": source_url,
                }
            )

        return candidates

    async def _extract_detail_record(
        self,
        page,
        source_url: str,
        notice_id_hint: str,
        title_hint: str,
    ) -> Dict[str, Any] | None:
        detail_text = await self._fetch_detail_text(page, source_url)
        if not detail_text:
            return None

        structured = await page.evaluate(
            """
            () => {
                const firstText = (selectors) => {
                    for (const selector of selectors) {
                        const node = document.querySelector(selector);
                        if (node && node.textContent && node.textContent.trim()) {
                            return node.textContent.trim();
                        }
                    }
                    return '';
                };

                const title = firstText([
                    'h1',
                    'h1[data-testid="opportunity-title"]',
                    '[data-testid="opportunity-title"]',
                    '.opportunity-title',
                    '.title',
                ]);

                const agency = firstText([
                    '.agency-name',
                    '[data-testid="agency"]',
                    '[data-testid="department"]',
                    '[data-testid="organization"]',
                    '.agency',
                    '.department',
                ]);

                const bodyText = (document.body && document.body.innerText) ? document.body.innerText : '';
                return {
                    title,
                    agency,
                    bodyText,
                };
            }
            """
        )

        body_text = str((structured or {}).get("bodyText") or detail_text)
        title = str((structured or {}).get("title") or "").strip() or title_hint
        agency = str((structured or {}).get("agency") or "").strip() or self._extract_agency_from_text(body_text)
        opportunity_id = notice_id_hint or (extract_notice_id(source_url) or "")
        posted_date = self._extract_metadata_value(body_text, ["posted date", "published date"])
        response_deadline = self._extract_metadata_value(body_text, ["response deadline", "current response date", "offers due"]) or extract_deadline(body_text)

        if not agency:
            logger.warning(
                "SCRAPER_DETAIL_LOG_SKIP: opportunity_url=%s title=%s agency=%s reason=missing_agency",
                source_url,
                title,
                agency,
            )
            return None

        return {
            "opportunity_id": opportunity_id,
            "title": title,
            "agency": agency,
            "notice_type": parse_notice_type(body_text),
            "posted_date": posted_date,
            "description": extract_description(body_text),
            "response_deadline": response_deadline,
            "source": "sam.gov",
            "source_url": source_url,
        }

    def _dedupe_candidates(self, candidates: List[Dict[str, str]]) -> List[Dict[str, str]]:
        seen = set()
        unique: List[Dict[str, str]] = []

        for item in candidates:
            key = (item.get("notice_id") or "", item.get("source_url") or "")
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        return unique

    async def _fetch_detail_text(self, page, source_url: str) -> str:
        for attempt in range(1, 4):
            try:
                logger.info("sam_scraper.detail_visit url=%s attempt=%s", source_url, attempt)
                await page.goto(source_url, wait_until="domcontentloaded", timeout=60_000)
                await page.wait_for_selector("body", timeout=30_000)
                await page.wait_for_selector("h1, [data-testid='agency'], .agency-name, .agency", timeout=12_000)
                detail_text = await page.evaluate("() => document.body ? document.body.innerText : ''")
                normalized = (detail_text or "").strip()
                if normalized:
                    return normalized
            except PlaywrightError as exc:
                logger.warning(
                    "sam_scraper.detail_retry url=%s attempt=%s reason=%s",
                    source_url,
                    attempt,
                    str(exc),
                )
                if attempt == 3:
                    logger.error("sam_scraper.detail_error url=%s reason=%s", source_url, str(exc))
        return ""

    def _extract_agency_from_text(self, text_blob: str) -> str:
        lines = [line.strip() for line in (text_blob or "").splitlines() if line and line.strip()]
        patterns = [
            re.compile(r"agency\s*[:\-]\s*(.+)", re.IGNORECASE),
            re.compile(r"department\s*[:\-]\s*(.+)", re.IGNORECASE),
            re.compile(r"office\s*[:\-]\s*(.+)", re.IGNORECASE),
        ]
        for line in lines:
            for pattern in patterns:
                match = pattern.search(line)
                if match:
                    value = match.group(1).strip()
                    if value:
                        return value[:220]
        return parse_agency(text_blob)

    def _extract_metadata_value(self, text_blob: str, labels: List[str]) -> str:
        lines = [line.strip() for line in (text_blob or "").splitlines() if line and line.strip()]
        for index, line in enumerate(lines):
            lower = line.lower()
            for label in labels:
                if label in lower:
                    for token in [":", "-"]:
                        if token in line:
                            right = line.split(token, 1)[1].strip()
                            if right:
                                return right[:160]
                    if index + 1 < len(lines):
                        return lines[index + 1][:160]
        return ""
