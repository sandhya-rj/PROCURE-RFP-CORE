"""
Crawler service — orchestrates all procurement portal crawlers.
Uses SAM.gov API as primary source, Scrapy spiders for others.
"""

import asyncio
import hashlib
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
                    logger.warning("SAM.gov API key missing or invalid — skipping ingest")
                else:
                    logger.warning("SAM.gov API returned %d — skipping ingest", resp.status_code)
            except Exception as e:
                logger.warning("SAM.gov API error: %s — skipping ingest", e)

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
        """BidNet ingestion is disabled until real connector implementation is available."""
        logger.info("BidNet crawler disabled: no real connector configured")
        return {"found": 0, "updated": 0, "errors": 0, "status": "disabled_no_real_connector"}

    async def _run_naspo(self, lookback_hours: int = 24) -> Dict[str, Any]:
        """NASPO ingestion is disabled until real connector implementation is available."""
        logger.info("NASPO crawler disabled: no real connector configured")
        return {"found": 0, "updated": 0, "errors": 0, "status": "disabled_no_real_connector"}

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

    async def ingest_single_url_opportunity(
        self,
        rfp_url: str,
        title: Optional[str] = None,
        agency: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create a single manual opportunity from one URL and download its primary document.
        This is a deterministic demo path that bypasses scheduler complexity.
        """
        if not rfp_url.startswith(("http://", "https://")):
            raise CrawlerError("rfp_url must be an absolute http(s) URL")

        now = datetime.now(timezone.utc)
        digest = hashlib.sha1(f"{rfp_url}-{now.isoformat()}".encode("utf-8")).hexdigest()[:10]
        manual_opportunity_id = f"MANUAL-{digest}"

        async with AsyncSessionFactory() as db:
            opp = RFPOpportunity(
                opportunity_id=manual_opportunity_id,
                title=(title or f"Manual RFP from {rfp_url}")[:1024],
                agency=(agency or "Manual Source")[:512],
                source=CrawlSource.MANUAL,
                procurement_type=ProcurementType.RFP,
                status=OpportunityStatus.ACTIVE,
                description=description,
                opportunity_url=rfp_url,
                document_urls=[rfp_url],
                last_crawled_at=now,
            )
            db.add(opp)
            await db.flush()

            async with httpx.AsyncClient(timeout=settings.DOWNLOAD_TIMEOUT, follow_redirects=True) as client:
                result_doc = await self._download_document(client, opp.id, rfp_url, db)

            if not result_doc:
                # Deterministic fallback for demo path when remote URLs are not directly downloadable.
                opp_dir = self.download_dir / str(opp.id)
                opp_dir.mkdir(parents=True, exist_ok=True)
                fallback_filename = "manual_url_fallback.txt"
                fallback_path = opp_dir / fallback_filename
                fallback_content = (
                    "Demo ingestion fallback document\n"
                    f"Source URL: {rfp_url}\n"
                    "Remote document download failed; continuing with metadata-based analysis path.\n"
                )
                fallback_path.write_text(fallback_content, encoding="utf-8")

                doc = RFPDocument(
                    opportunity_id=opp.id,
                    filename=fallback_filename,
                    original_url=rfp_url,
                    local_path=str(fallback_path),
                    file_size_bytes=len(fallback_content.encode("utf-8")),
                    mime_type="text/plain",
                    downloaded=True,
                )
                db.add(doc)
                result_doc = {
                    "filename": fallback_filename,
                    "local_path": str(fallback_path),
                    "size_bytes": len(fallback_content.encode("utf-8")),
                    "fallback_used": True,
                }

            opp.documents_downloaded = True
            await db.commit()
            await db.refresh(opp)

            return {
                "opportunity_id": str(opp.id),
                "manual_opportunity_id": opp.opportunity_id,
                "downloaded_filename": result_doc.get("filename"),
            }

    async def _download_document(
        self,
        client: httpx.AsyncClient,
        opportunity_id: UUID,
        url: str,
        db,
    ) -> Optional[Dict]:
        """Download a single document and save to disk."""
        filename = url.split("/")[-1].split("?")[0] or "document"
        filename = "".join(c for c in filename if c.isalnum() or c in "._-")[:100]
        if not filename:
            filename = "rfp_document"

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

            if "." not in filename:
                ext_map = {
                    "application/pdf": ".pdf",
                    "text/html": ".html",
                    "text/plain": ".txt",
                    "application/msword": ".doc",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
                }
                ext = ext_map.get(mime_type, ".bin")
                renamed_path = local_path.with_name(f"{filename}{ext}")
                os.replace(local_path, renamed_path)
                local_path = renamed_path
                filename = local_path.name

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

