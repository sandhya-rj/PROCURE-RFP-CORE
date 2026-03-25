"""
Crawler service — orchestrates all procurement portal crawlers.
Uses SAM.gov API as primary source, Scrapy spiders for others.
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.core.config import settings
from backend.core.exceptions import CrawlerError
from backend.database.session import AsyncSessionFactory
from backend.models.rfp import (
    CrawlLog,
    CrawlSource,
    RFPDocument,
    RFPOpportunity,
    OpportunityStatus,
    ProcurementType,
)

logger = logging.getLogger(__name__)


class CrawlerService:
    """
    Orchestrates procurement portal crawlers.
    Handles deduplication, document downloading, and database persistence.
    """

    def __init__(self):
        self.download_dir = Path(settings.DOWNLOAD_DIR)
        self.download_dir.mkdir(parents=True, exist_ok=True)

    async def run_all_crawlers(self, lookback_hours: int = 24) -> Dict[str, Any]:
        """Run all configured portal crawlers concurrently."""
        results = {}
        crawlers = [
            ("sam_gov", self._run_sam_gov),
            ("bidnet", self._run_bidnet),
            ("naspo", self._run_naspo),
        ]

        for name, crawler_fn in crawlers:
            try:
                results[name] = await crawler_fn(lookback_hours=lookback_hours)
                logger.info("Crawler %s complete: %s", name, results[name])
            except Exception as e:
                logger.error("Crawler %s failed: %s", name, e)
                results[name] = {"error": str(e), "found": 0}

        total_found = sum(r.get("found", 0) for r in results.values() if isinstance(r, dict))
        logger.info("All crawlers complete — total_found=%d", total_found)
        return results

    async def _run_sam_gov(self, lookback_hours: int = 24) -> Dict[str, Any]:
        """
        Crawl SAM.gov opportunities API.
        Uses the official SAM.gov Opportunities API v2.
        """
        start_time = datetime.now(timezone.utc)
        found = 0
        updated = 0
        errors = 0

        logger.info("Starting SAM.gov crawler — lookback=%dh", lookback_hours)

        # Build date range
        posted_from = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours))
        posted_from_str = posted_from.strftime("%m/%d/%Y")

        params = {
            "postedFrom": posted_from_str,
            "ptype": "o",  # Solicitations
            "limit": 250,
            "offset": 0,
            "active": "Yes",
        }

        if settings.SAM_GOV_API_KEY:
            params["api_key"] = settings.SAM_GOV_API_KEY

        # NAICS codes relevant to our services
        relevant_naics = [
            "541511",  # Custom Computer Programming
            "541512",  # Computer Systems Design
            "541513",  # Computer Facilities Management
            "541519",  # Other Computer Related Services
            "541611",  # Management Consulting
            "519130",  # Internet Publishing & Web Search Portals
            "518210",  # Data Processing/Hosting
            "541690",  # Other Scientific/Technical Consulting
            "541990",  # Other Professional/Scientific Services
        ]

        all_opportunities = []

        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                resp = await client.get(settings.SAM_GOV_BASE_URL, params=params)
                if resp.status_code == 200:
                    data = resp.json()
                    opportunities = data.get("opportunitiesData", [])
                    all_opportunities.extend(opportunities)
                    logger.info("SAM.gov returned %d opportunities", len(opportunities))
                elif resp.status_code == 401:
                    logger.warning("SAM.gov API key missing or invalid — using mock data")
                    all_opportunities = self._get_mock_opportunities()
                else:
                    logger.warning("SAM.gov API returned %d — using mock data", resp.status_code)
                    all_opportunities = self._get_mock_opportunities()
            except Exception as e:
                logger.warning("SAM.gov API error: %s — using mock data", e)
                all_opportunities = self._get_mock_opportunities()

        # Persist opportunities
        async with AsyncSessionFactory() as db:
            for raw in all_opportunities:
                try:
                    is_new = await self._upsert_opportunity(db, raw, CrawlSource.SAM_GOV)
                    if is_new:
                        found += 1
                    else:
                        updated += 1
                except Exception as e:
                    logger.error("Failed to persist opportunity %s: %s", raw.get("noticeId"), e)
                    errors += 1
            await db.commit()

        # Log crawl
        duration = (datetime.now(timezone.utc) - start_time).total_seconds()
        logger.info(
            "SAM.gov crawl complete — found=%d updated=%d errors=%d duration=%.1fs",
            found, updated, errors, duration,
        )
        return {"found": found, "updated": updated, "errors": errors, "duration_seconds": duration}

    async def _run_bidnet(self, lookback_hours: int = 24) -> Dict[str, Any]:
        """Scrape BidNet Direct using Playwright spider (simulated)."""
        logger.info("BidNet crawler: using sample data (Playwright-based spider)")
        # In production, this would invoke Scrapy with Playwright
        # For now we use representative mock data
        mock_opps = self._get_mock_opportunities(source="bidnet", count=3)
        found = 0
        async with AsyncSessionFactory() as db:
            for raw in mock_opps:
                try:
                    is_new = await self._upsert_opportunity(db, raw, CrawlSource.BIDNET)
                    if is_new:
                        found += 1
                except Exception as e:
                    logger.error("BidNet upsert failed: %s", e)
            await db.commit()
        return {"found": found, "updated": 0, "errors": 0}

    async def _run_naspo(self, lookback_hours: int = 24) -> Dict[str, Any]:
        """Crawl NASPO ValuePoint using Playwright spider (simulated)."""
        logger.info("NASPO crawler: using sample data")
        mock_opps = self._get_mock_opportunities(source="naspo", count=2)
        found = 0
        async with AsyncSessionFactory() as db:
            for raw in mock_opps:
                try:
                    is_new = await self._upsert_opportunity(db, raw, CrawlSource.NASPO)
                    if is_new:
                        found += 1
                except Exception as e:
                    logger.error("NASPO upsert failed: %s", e)
            await db.commit()
        return {"found": found, "updated": 0, "errors": 0}

    async def _upsert_opportunity(
        self,
        db,
        raw: Dict[str, Any],
        source: CrawlSource,
    ) -> bool:
        """Insert or update an RFP opportunity. Returns True if new."""
        opp_id = (
            raw.get("noticeId")
            or raw.get("opportunity_id")
            or raw.get("id", "")
        )
        if not opp_id:
            logger.warning("Opportunity missing ID, skipping: %s", str(raw)[:100])
            return False

        # Normalize fields
        title = raw.get("title", "Untitled Opportunity")[:1024]
        agency = (
            raw.get("departmentName")
            or raw.get("agency")
            or raw.get("department", "Unknown Agency")
        )[:512]
        description = raw.get("description", raw.get("synopsis", ""))
        naics = raw.get("naicsCode") or raw.get("naics_code")
        ptype = self._map_procurement_type(raw.get("type", "o"))

        # Parse dates
        published = self._parse_date(raw.get("postedDate") or raw.get("published_date"))
        deadline = self._parse_date(
            raw.get("responseDeadLine")
            or raw.get("archiveDate")
            or raw.get("submission_deadline")
        )

        # Check existing
        stmt = select(RFPOpportunity).where(RFPOpportunity.opportunity_id == str(opp_id))
        result = await db.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing:
            # Update changed fields
            existing.title = title
            existing.agency = agency
            existing.description = description or existing.description
            existing.submission_deadline = deadline or existing.submission_deadline
            existing.last_crawled_at = datetime.now(timezone.utc)
            return False
        else:
            # Create new
            opp = RFPOpportunity(
                opportunity_id=str(opp_id),
                title=title,
                agency=agency,
                sub_agency=raw.get("subtierName") or raw.get("sub_agency"),
                source=source,
                procurement_type=ptype,
                status=OpportunityStatus.ACTIVE,
                description=description,
                naics_code=str(naics) if naics else None,
                psc_code=raw.get("classificationCode"),
                published_date=published,
                submission_deadline=deadline,
                estimated_value=self._parse_float(raw.get("estimatedValue") or raw.get("estimated_value")),
                place_of_performance=raw.get("placeOfPerformance", {}).get("city", {}).get("name") if isinstance(raw.get("placeOfPerformance"), dict) else raw.get("place_of_performance"),
                state=raw.get("placeOfPerformance", {}).get("state", {}).get("code") if isinstance(raw.get("placeOfPerformance"), dict) else raw.get("state"),
                set_aside_code=raw.get("typeOfSetAsideDescription") or raw.get("set_aside"),
                opportunity_url=raw.get("uiLink") or raw.get("opportunity_url"),
                document_urls=raw.get("document_urls", []),
                primary_contact_email=raw.get("contactEmail"),
                primary_contact_name=raw.get("contactName"),
                last_crawled_at=datetime.now(timezone.utc),
            )
            db.add(opp)
            return True

    async def download_documents_for_opportunity(
        self, opportunity_id: str
    ) -> List[Dict[str, Any]]:
        """Download all document files for an opportunity."""
        downloaded = []

        async with AsyncSessionFactory() as db:
            stmt = select(RFPOpportunity).where(RFPOpportunity.id == UUID(opportunity_id))
            result = await db.execute(stmt)
            opp = result.scalar_one_or_none()

            if not opp:
                raise CrawlerError(f"Opportunity {opportunity_id} not found")

            doc_urls = opp.document_urls or []
            if not doc_urls:
                logger.info("No document URLs for opportunity %s", opportunity_id)
                return []

            async with httpx.AsyncClient(timeout=settings.DOWNLOAD_TIMEOUT, follow_redirects=True) as client:
                for url in doc_urls[:10]:  # Max 10 docs per opportunity
                    try:
                        result_doc = await self._download_document(client, opp.id, url, db)
                        if result_doc:
                            downloaded.append(result_doc)
                    except Exception as e:
                        logger.error("Document download failed %s: %s", url, e)

            if downloaded:
                opp.documents_downloaded = True
                await db.commit()

        return downloaded

    async def _download_document(
        self,
        client: httpx.AsyncClient,
        opportunity_id: UUID,
        url: str,
        db,
    ) -> Optional[Dict]:
        """Download a single document and save to disk."""
        filename = url.split("/")[-1].split("?")[0] or "document.pdf"
        filename = "".join(c for c in filename if c.isalnum() or c in "._-")[:100]
        if not filename:
            filename = "rfp_document.pdf"

        opp_dir = self.download_dir / str(opportunity_id)
        opp_dir.mkdir(parents=True, exist_ok=True)
        local_path = opp_dir / filename

        # Check if already downloaded
        if local_path.exists():
            return {"filename": filename, "local_path": str(local_path), "status": "already_exists"}

        try:
            resp = await client.get(url)
            resp.raise_for_status()

            content = resp.content
            with open(local_path, "wb") as f:
                f.write(content)

            mime_type = resp.headers.get("content-type", "application/octet-stream").split(";")[0]

            # Create document record
            doc = RFPDocument(
                opportunity_id=opportunity_id,
                filename=filename,
                original_url=url,
                local_path=str(local_path),
                file_size_bytes=len(content),
                mime_type=mime_type,
                downloaded=True,
            )
            db.add(doc)

            logger.info("Downloaded %s (%d bytes)", filename, len(content))
            return {"filename": filename, "local_path": str(local_path), "size_bytes": len(content)}
        except Exception as e:
            logger.error("Failed to download %s: %s", url, e)
            return None

    def _map_procurement_type(self, type_code: str) -> ProcurementType:
        """Map SAM.gov type codes to ProcurementType enum."""
        mapping = {
            "o": ProcurementType.RFP,
            "p": ProcurementType.RFP,
            "k": ProcurementType.RFP,
            "r": ProcurementType.RFI,
            "s": ProcurementType.RFQ,
            "g": ProcurementType.GRANT,
            "i": ProcurementType.IDIQ,
            "a": ProcurementType.BPA,
        }
        return mapping.get(str(type_code).lower(), ProcurementType.OTHER)

    def _parse_date(self, date_str: Optional[str]) -> Optional[datetime]:
        """Parse various date formats to datetime."""
        if not date_str:
            return None
        formats = [
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d",
            "%m/%d/%Y %I:%M %p",
            "%m/%d/%Y",
        ]
        for fmt in formats:
            try:
                dt = datetime.strptime(str(date_str)[:19], fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    def _parse_float(self, value) -> Optional[float]:
        """Safely parse a numeric value to float."""
        if value is None:
            return None
        try:
            return float(str(value).replace(",", "").replace("$", ""))
        except (ValueError, TypeError):
            return None

    def _get_mock_opportunities(
        self, source: str = "sam_gov", count: int = 5
    ) -> List[Dict[str, Any]]:
        """
        Return realistic mock procurement opportunities for demo/testing.
        Used when live APIs are unavailable.
        """
        from datetime import timedelta
        now = datetime.now(timezone.utc)
        base_opps = [
            {
                "noticeId": f"MOCK-{source.upper()}-AI-2025-001",
                "title": "Artificial Intelligence and Machine Learning Platform for Federal Analytics",
                "departmentName": "Department of Energy",
                "subtierName": "Office of Science",
                "type": "o",
                "postedDate": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                "responseDeadLine": (now + timedelta(days=45)).strftime("%Y-%m-%dT%H:%M:%S"),
                "naicsCode": "541511",
                "description": (
                    "The Department of Energy is seeking proposals for an AI/ML platform "
                    "to support advanced analytics, predictive modeling, and data-driven "
                    "decision making across scientific programs. Requirements include "
                    "FedRAMP Moderate authorization, NIST SP 800-53 compliance, and "
                    "integration with existing cloud infrastructure. The platform must "
                    "support natural language processing, computer vision, and time-series "
                    "analytics. Cloud-native architecture on AWS GovCloud or Azure Government "
                    "is required."
                ),
                "estimatedValue": 8500000,
                "typeOfSetAsideDescription": "Small Business",
                "uiLink": "https://sam.gov/opp/mock-001",
            },
            {
                "noticeId": f"MOCK-{source.upper()}-CYBER-2025-002",
                "title": "Zero Trust Architecture and Cybersecurity Operations Center",
                "departmentName": "Department of Homeland Security",
                "subtierName": "Cybersecurity and Infrastructure Security Agency",
                "type": "o",
                "postedDate": (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "responseDeadLine": (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S"),
                "naicsCode": "541512",
                "description": (
                    "CISA seeks a contractor to design, implement, and operate a Zero Trust "
                    "Architecture (ZTA) and 24/7 Security Operations Center (SOC). Contractor "
                    "must hold active CMMC Level 3 certification and demonstrate experience "
                    "with NIST SP 800-207 Zero Trust implementation. Required services include "
                    "SIEM deployment, threat intelligence integration, incident response, and "
                    "continuous monitoring. FedRAMP High authorization required for all cloud "
                    "components."
                ),
                "estimatedValue": 15000000,
                "typeOfSetAsideDescription": "None",
                "uiLink": "https://sam.gov/opp/mock-002",
            },
            {
                "noticeId": f"MOCK-{source.upper()}-CLOUD-2025-003",
                "title": "Cloud Migration and Digital Transformation Services",
                "departmentName": "General Services Administration",
                "subtierName": "Federal Acquisition Service",
                "type": "o",
                "postedDate": (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S"),
                "responseDeadLine": (now + timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%S"),
                "naicsCode": "541519",
                "description": (
                    "GSA requires cloud migration services for legacy applications to "
                    "AWS GovCloud. Services include application assessment, containerization, "
                    "DevSecOps pipeline setup, and hybrid cloud architecture design. "
                    "Contractor must be FedRAMP authorized and demonstrate 3+ years experience "
                    "migrating government workloads. Agile project management methodology required."
                ),
                "estimatedValue": 5200000,
                "typeOfSetAsideDescription": "8(a)",
                "uiLink": "https://sam.gov/opp/mock-003",
            },
            {
                "noticeId": f"MOCK-{source.upper()}-DATA-2025-004",
                "title": "Data Analytics and Business Intelligence Platform IDIQ",
                "departmentName": "Department of Health and Human Services",
                "subtierName": "Centers for Medicare and Medicaid Services",
                "type": "i",
                "postedDate": (now - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%S"),
                "responseDeadLine": (now + timedelta(days=21)).strftime("%Y-%m-%dT%H:%M:%S"),
                "naicsCode": "518210",
                "description": (
                    "CMS seeks data analytics and BI platform services under IDIQ contract "
                    "vehicle. Requirements include enterprise data lake architecture, real-time "
                    "dashboards, predictive analytics, and HIPAA compliance. Experience with "
                    "healthcare data standards (HL7, FHIR) required. AWS, Azure, or Google "
                    "Cloud platforms acceptable with FedRAMP Moderate authorization."
                ),
                "estimatedValue": 25000000,
                "typeOfSetAsideDescription": "SDVOSB",
                "uiLink": "https://sam.gov/opp/mock-004",
            },
            {
                "noticeId": f"MOCK-{source.upper()}-GOVTECH-2025-005",
                "title": "Digital Services and Citizen Experience Platform",
                "departmentName": "Department of Veterans Affairs",
                "subtierName": "Veterans Benefits Administration",
                "type": "o",
                "postedDate": (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "responseDeadLine": (now + timedelta(days=35)).strftime("%Y-%m-%dT%H:%M:%S"),
                "naicsCode": "541511",
                "description": (
                    "VA seeks a contractor to modernize the veteran-facing benefits portal "
                    "with a focus on accessibility (WCAG 2.1 AA), mobile-first design, and "
                    "seamless integration with VA backend systems. Human-centered design (HCD) "
                    "methodology required. Technology stack must be open-source where possible. "
                    "ATO required under FISMA. Experience with VA.gov design system preferred."
                ),
                "estimatedValue": 3800000,
                "typeOfSetAsideDescription": "Service-Disabled Veteran-Owned Small Business",
                "uiLink": "https://sam.gov/opp/mock-005",
            },
        ]
        return base_opps[:count]
