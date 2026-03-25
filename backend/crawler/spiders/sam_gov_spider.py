"""
SAM.gov API-based spider using the official Opportunities API v2.
Handles pagination, filtering by published date, and full metadata extraction.
"""

import asyncio
import hashlib
import json
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx

from backend.core.config import settings
from backend.core.exceptions import CrawlerError

logger = logging.getLogger(__name__)


class SAMGovSpider:
    """
    Spider for SAM.gov Opportunities API v2.
    Docs: https://open.gsa.gov/api/get-opportunities-public-api/
    """

    BASE_URL = "https://api.sam.gov/opportunities/v2/search"
    PAGE_SIZE = 100
    SOURCE_NAME = "sam.gov"

    def __init__(
        self,
        api_key: Optional[str] = None,
        lookback_hours: int = 24,
    ):
        self.api_key = api_key or settings.SAM_GOV_API_KEY
        self.lookback_hours = lookback_hours
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            headers={"User-Agent": settings.USER_AGENT},
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.client.aclose()

    def _build_params(self, offset: int = 0) -> Dict[str, Any]:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.lookback_hours)
        return {
            "api_key": self.api_key,
            "limit": self.PAGE_SIZE,
            "offset": offset,
            "postedFrom": cutoff.strftime("%m/%d/%Y"),
            "ptype": "o,k,r,s,g,a",  # solicitation types
            "status": "active",
        }

    async def _fetch_page(self, offset: int) -> Dict[str, Any]:
        params = self._build_params(offset)
        try:
            response = await self.client.get(self.BASE_URL, params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            raise CrawlerError(
                f"SAM.gov API error: {e.response.status_code}",
                {"url": str(e.request.url), "status": e.response.status_code},
            )
        except Exception as e:
            raise CrawlerError(f"SAM.gov fetch error: {str(e)}")

    def _parse_opportunity(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        """Parse raw SAM.gov API record into normalized opportunity dict."""
        notice_id = raw.get("noticeId", "")
        sol_num = raw.get("solicitationNumber", notice_id)
        opportunity_id = f"SAM-{sol_num or notice_id}"

        # Parse dates
        def parse_date(date_str: Optional[str]) -> Optional[datetime]:
            if not date_str:
                return None
            for fmt in ["%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d", "%m/%d/%Y"]:
                try:
                    return datetime.strptime(date_str[:19], fmt[:len(date_str[:19])])
                except ValueError:
                    continue
            return None

        # Extract document URLs
        attachments = raw.get("resourceLinks", []) or []
        doc_urls = [
            link.get("url") or link if isinstance(link, str) else ""
            for link in attachments
        ]
        doc_urls = [u for u in doc_urls if u]

        # Procurement type mapping
        type_map = {
            "o": "RFP", "k": "IDIQ", "r": "RFP", "s": "RFP",
            "g": "GRANT", "a": "RFQ", "p": "OTHER",
        }
        ptype_raw = (raw.get("type", "") or "").lower()
        procurement_type = type_map.get(ptype_raw, "OTHER")

        return {
            "opportunity_id": opportunity_id,
            "title": raw.get("title", "Untitled Opportunity")[:1024],
            "agency": raw.get("department", raw.get("agency", "Unknown Agency"))[:512],
            "sub_agency": (raw.get("subtier", "") or "")[:512] or None,
            "source": self.SOURCE_NAME,
            "procurement_type": procurement_type,
            "status": "ACTIVE" if raw.get("active", "Yes") == "Yes" else "EXPIRED",
            "published_date": parse_date(raw.get("postedDate")),
            "submission_deadline": parse_date(raw.get("responseDeadLine")),
            "estimated_value": None,  # Not always provided
            "description": (raw.get("description") or "")[:5000],
            "naics_code": raw.get("naicsCode", ""),
            "psc_code": raw.get("classificationCode", ""),
            "place_of_performance": raw.get("placeOfPerformance", {}).get("city", {}).get("name"),
            "state": raw.get("placeOfPerformance", {}).get("state", {}).get("code"),
            "opportunity_url": raw.get("uiLink", ""),
            "document_urls": doc_urls,
            "primary_contact_name": raw.get("pointOfContact", [{}])[0].get("fullName") if raw.get("pointOfContact") else None,
            "primary_contact_email": raw.get("pointOfContact", [{}])[0].get("email") if raw.get("pointOfContact") else None,
            "primary_contact_phone": raw.get("pointOfContact", [{}])[0].get("phone") if raw.get("pointOfContact") else None,
            "set_aside_code": raw.get("typeOfSetAside", ""),
            "raw_data": raw,
        }

    async def crawl(self) -> AsyncGenerator[Dict[str, Any], None]:
        """Yield parsed opportunities from SAM.gov."""
        logger.info("SAMGovSpider starting — lookback_hours=%d", self.lookback_hours)
        total_fetched = 0

        # First page to get total count
        first_page = await self._fetch_page(0)
        total_records = first_page.get("totalRecords", 0)
        opportunities = first_page.get("opportunitiesData", []) or []

        logger.info("SAMGov: %d total records found", total_records)

        for raw in opportunities:
            total_fetched += 1
            yield self._parse_opportunity(raw)

        # Paginate
        total_pages = math.ceil(total_records / self.PAGE_SIZE)
        for page in range(1, total_pages):
            offset = page * self.PAGE_SIZE
            page_data = await self._fetch_page(offset)
            page_opps = page_data.get("opportunitiesData", []) or []

            if not page_opps:
                break

            for raw in page_opps:
                total_fetched += 1
                yield self._parse_opportunity(raw)

            await asyncio.sleep(0.5)  # Respect rate limits

        logger.info("SAMGovSpider complete — fetched %d opportunities", total_fetched)
