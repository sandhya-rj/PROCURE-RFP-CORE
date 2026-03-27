"""
Structured opportunity discovery engine with deterministic relevance filtering.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Dict, List

import httpx
from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings
from backend.models.rfp import CrawlSource, OpportunityStatus, ProcurementType, RFPOpportunity


logger = logging.getLogger(__name__)


@dataclass
class DiscoveryFilters:
    naics_prefixes: List[str]
    notice_types: List[str]
    posted_after: datetime


class DiscoveryService:
    """Discover relevant opportunities without keyword search."""

    def enhance_query(self, query: str, company_profile: Dict[str, Any]) -> str:
        q = (query or "").strip().lower()
        services = " ".join((company_profile.get("services") or [])).lower()
        capabilities = " ".join((company_profile.get("capabilities") or [])).lower()
        profile_text = f"{q} {services} {capabilities}"

        if any(k in profile_text for k in ["cyber", "security", "zero trust", "siem", "soc"]):
            return "federal cybersecurity contracts cloud security zero trust soc siem"
        if any(k in profile_text for k in ["software", "saas", "application", "platform"]):
            return "federal software development saas platform modernization contracts"
        if any(k in profile_text for k in ["cloud", "aws", "azure", "migration"]):
            return "federal cloud migration aws azure platform operations opportunities"
        if any(k in profile_text for k in ["data", "analytics", "ai", "ml"]):
            return "federal data analytics ai ml automation contracts"

        if q:
            return f"federal contracts {q}"
        return "federal it services contracts"

    def discover_filters(self, company_profile: Dict[str, Any], query: str) -> DiscoveryFilters:
        services_text = " ".join(company_profile.get("services", []) + company_profile.get("capabilities", [])).lower()
        enriched_query = self.enhance_query(query, company_profile)
        profile_text = f"{services_text} {enriched_query.lower()}"

        if any(k in profile_text for k in ["cloud", "aws", "azure", "migration"]):
            naics = ["5415", "5182", "54151"]
        elif any(k in profile_text for k in ["cyber", "security", "zero trust"]):
            naics = ["54151", "561621"]
        elif any(k in profile_text for k in ["data", "analytics", "ai"]):
            naics = ["54151", "54171"]
        else:
            naics = ["5415", "54151"]

        if any(k in profile_text for k in ["quick", "rapid", "small"]):
            notice_types = ["RFQ", "RFI"]
        else:
            notice_types = ["RFP", "RFQ", "RFI", "IDIQ", "BPA"]

        return DiscoveryFilters(
            naics_prefixes=naics,
            notice_types=notice_types,
            posted_after=datetime.now(timezone.utc) - timedelta(days=210),
        )

    async def bulk_fetch_opportunities(
        self,
        db: AsyncSession,
        filters: DiscoveryFilters,
        minimum_count: int = 20,
        maximum_count: int = 50,
        query: str | None = None,
    ) -> List[Dict[str, Any]]:
        stmt = (
            select(RFPOpportunity)
            .where(RFPOpportunity.status == OpportunityStatus.ACTIVE)
            .where(RFPOpportunity.source == CrawlSource.SAM_GOV)
            .where(
                and_(
                    or_(*[RFPOpportunity.naics_code.like(f"{prefix}%") for prefix in filters.naics_prefixes]),
                    RFPOpportunity.procurement_type.in_(filters.notice_types),
                )
            )
            .order_by(desc(RFPOpportunity.published_date).nulls_last(), desc(RFPOpportunity.created_at))
            .limit(maximum_count)
        )

        result = await db.execute(stmt)
        rows = result.scalars().all()

        records = [self._model_to_record(r) for r in rows]
        records = [record for record in records if self._is_valid_real_opportunity(record)]

        sam_records = await self._fetch_sam_opportunities(filters=filters, query=query or "", max_count=maximum_count)
        if sam_records:
            await self._upsert_sam_records(db, sam_records)
            existing = {str(item.get("opportunity_id") or item.get("id") or "") for item in records}
            for sam_item in sam_records:
                unique_key = str(sam_item.get("opportunity_id") or sam_item.get("id") or "")
                if unique_key and unique_key not in existing:
                    records.append(sam_item)
                    existing.add(unique_key)

        # Never fabricate opportunities. If sources are empty, return empty.
        records = [record for record in records if self._is_valid_real_opportunity(record)]

        return records[:maximum_count]

    def ai_relevance_filter(
        self,
        opportunities: List[Dict[str, Any]],
        company_profile: Dict[str, Any],
        top_k: int = 20,
    ) -> List[Dict[str, Any]]:
        service_tokens = self._tokenize_list(company_profile.get("services", []) + company_profile.get("capabilities", []))
        industry_tokens = self._tokenize_list(company_profile.get("industry_focus", []))

        scored: List[Dict[str, Any]] = []
        for opp in opportunities:
            text = " ".join(
                [
                    opp.get("title", ""),
                    opp.get("description", ""),
                    opp.get("agency", ""),
                    opp.get("naics_code", ""),
                ]
            ).lower()

            service_overlap = sum(1 for token in service_tokens if token and token in text)
            industry_overlap = sum(1 for token in industry_tokens if token and token in text)

            naics_match = 1.0 if any((opp.get("naics_code") or "").startswith(prefix) for prefix in ["5415", "5182", "54151"]) else 0.4
            notice_match = 1.0 if opp.get("notice_type") in {"RFP", "RFQ", "IDIQ", "BPA"} else 0.65

            relevance = (
                min(1.0, service_overlap / max(1, len(service_tokens))) * 0.5
                + min(1.0, industry_overlap / max(1, len(industry_tokens) or 1)) * 0.2
                + naics_match * 0.2
                + notice_match * 0.1
            )

            scored.append({**opp, "relevance_score": round(relevance, 3)})

        scored.sort(key=lambda item: item["relevance_score"], reverse=True)
        return scored[:top_k]

    def discover_opportunities(
        self,
        opportunities: List[Dict[str, Any]],
        company_profile: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        return self.ai_relevance_filter(opportunities, company_profile=company_profile, top_k=20)

    async def _fetch_sam_opportunities(
        self,
        filters: DiscoveryFilters,
        query: str,
        max_count: int,
    ) -> List[Dict[str, Any]]:
        if not settings.SAM_GOV_API_KEY:
            logger.warning("SAM.gov search skipped: SAM_GOV_API_KEY is not configured")
            return []

        params: Dict[str, Any] = {
            "postedFrom": filters.posted_after.strftime("%m/%d/%Y"),
            "limit": max(20, min(50, max_count)),
            "offset": 0,
            "q": query.strip() or "federal services",
            "active": "Yes",
            "ptype": "o",
            "api_key": settings.SAM_GOV_API_KEY,
        }

        logger.info(
            "SAM.gov search request: q=%s postedFrom=%s limit=%s naics_prefixes=%s notice_types=%s",
            params.get("q"),
            params.get("postedFrom"),
            params.get("limit"),
            ",".join(filters.naics_prefixes),
            ",".join(filters.notice_types),
        )

        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                response = await client.get(settings.SAM_GOV_BASE_URL, params=params)

            if response.status_code != 200:
                logger.warning("SAM.gov search failed: status_code=%s", response.status_code)
                return []

            payload = response.json()
            candidates = payload.get("opportunitiesData") or payload.get("data") or []
            logger.info("SAM.gov raw candidates fetched: count=%s", len(candidates))
            mapped: List[Dict[str, Any]] = []

            for item in candidates:
                naics_code = str(item.get("naicsCode") or item.get("naics") or "")
                notice_type = str(item.get("type") or item.get("noticeType") or "RFP").upper()
                if not naics_code.startswith(tuple(filters.naics_prefixes)):
                    continue
                if filters.notice_types and notice_type not in set(filters.notice_types):
                    continue

                title = str(item.get("title") or item.get("solicitationTitle") or "").strip()
                agency = str(item.get("fullParentPathName") or item.get("department") or item.get("organizationName") or "").strip()
                description = str(item.get("description") or item.get("synopsis") or "").strip()
                notice_id = str(item.get("noticeId") or "").strip()
                opportunity_id = notice_id
                if not opportunity_id:
                    continue
                if not title or not agency:
                    continue

                posted_date = item.get("postedDate") or item.get("publishDate")
                response_deadline = item.get("responseDeadLine") or item.get("archiveDate")
                source_url = str(item.get("uiLink") or "").strip()
                if not source_url and notice_id:
                    source_url = f"https://sam.gov/opp/{notice_id}/view"

                candidate = {
                    "id": f"sam-{opportunity_id}",
                    "opportunity_id": opportunity_id,
                    "title": title,
                    "agency": agency,
                    "description": description,
                    "naics_code": naics_code,
                    "notice_type": notice_type,
                    "posted_date": posted_date,
                    "response_deadline": response_deadline,
                    "submission_deadline": response_deadline,
                    "estimated_value": self._to_float(item.get("award") or item.get("baseAndAllOptionsValue")),
                    "primary_contact_name": str(item.get("pointOfContact") or "").strip() or None,
                    "primary_contact_email": str(item.get("primaryPocEmail") or "").strip() or None,
                    "state": str(item.get("placeOfPerformanceState") or "").strip() or None,
                    "source": "sam.gov",
                    "source_url": source_url,
                }
                if self._is_valid_real_opportunity(candidate):
                    mapped.append(candidate)

            logger.info("SAM.gov mapped opportunities: count=%s", len(mapped))
            return mapped[:max_count]
        except Exception as exc:
            logger.exception("SAM.gov request/mapping exception: %s", exc)
            return []

    def _model_to_record(self, r: RFPOpportunity) -> Dict[str, Any]:
        return {
            "id": str(r.id),
            "opportunity_id": r.opportunity_id,
            "title": r.title,
            "agency": r.agency,
            "description": r.description or "",
            "naics_code": r.naics_code or "",
            "notice_type": r.procurement_type.value if r.procurement_type else "RFP",
            "posted_date": r.published_date.isoformat() if r.published_date else None,
            "response_deadline": r.submission_deadline.isoformat() if r.submission_deadline else None,
            "submission_deadline": r.submission_deadline.isoformat() if r.submission_deadline else None,
            "estimated_value": float(r.estimated_value or 0.0),
            "primary_contact_name": r.primary_contact_name,
            "primary_contact_email": r.primary_contact_email,
            "primary_contact_phone": r.primary_contact_phone,
            "state": r.state,
            "source": r.source.value if r.source else None,
            "source_url": r.opportunity_url,
        }

    async def _upsert_sam_records(self, db: AsyncSession, records: List[Dict[str, Any]]) -> None:
        for item in records:
            if not self._is_valid_real_opportunity(item):
                continue

            opportunity_id = str(item.get("opportunity_id") or "").strip()
            stmt = select(RFPOpportunity).where(RFPOpportunity.opportunity_id == opportunity_id)
            result = await db.execute(stmt)
            existing = result.scalar_one_or_none()

            published_date = self._parse_dt(item.get("posted_date"))
            deadline = self._parse_dt(item.get("submission_deadline"))

            if existing:
                existing.title = str(item.get("title") or existing.title)
                existing.agency = str(item.get("agency") or existing.agency)
                existing.description = str(item.get("description") or existing.description or "")
                existing.naics_code = str(item.get("naics_code") or existing.naics_code or "") or None
                existing.procurement_type = self._map_notice_type(item.get("notice_type"))
                existing.published_date = published_date or existing.published_date
                existing.submission_deadline = deadline or existing.submission_deadline
                existing.estimated_value = self._to_float(item.get("estimated_value"))
                existing.primary_contact_name = item.get("primary_contact_name") or existing.primary_contact_name
                existing.primary_contact_email = item.get("primary_contact_email") or existing.primary_contact_email
                existing.state = item.get("state") or existing.state
                existing.opportunity_url = str(item.get("source_url") or existing.opportunity_url or "") or None
                existing.source = CrawlSource.SAM_GOV
                existing.status = OpportunityStatus.ACTIVE
                existing.last_crawled_at = datetime.now(timezone.utc)
                continue

            db.add(
                RFPOpportunity(
                    opportunity_id=opportunity_id,
                    title=str(item.get("title") or "Untitled Opportunity"),
                    agency=str(item.get("agency") or "Unknown Agency"),
                    source=CrawlSource.SAM_GOV,
                    procurement_type=self._map_notice_type(item.get("notice_type")),
                    status=OpportunityStatus.ACTIVE,
                    description=str(item.get("description") or ""),
                    naics_code=str(item.get("naics_code") or "") or None,
                    published_date=published_date,
                    submission_deadline=deadline,
                    estimated_value=self._to_float(item.get("estimated_value")),
                    primary_contact_name=item.get("primary_contact_name"),
                    primary_contact_email=item.get("primary_contact_email"),
                    state=item.get("state"),
                    opportunity_url=str(item.get("source_url") or "") or None,
                    last_crawled_at=datetime.now(timezone.utc),
                )
            )

    def _is_valid_real_opportunity(self, item: Dict[str, Any]) -> bool:
        opp_id = str(item.get("id") or "").strip().lower()
        external_id = str(item.get("opportunity_id") or "").strip().lower()
        source = str(item.get("source") or "").strip().lower()
        source_url = str(item.get("source_url") or "").strip()

        if opp_id.startswith("demo") or external_id.startswith("demo"):
            return False
        if not external_id:
            return False
        if source != "sam.gov":
            return False
        if not source_url:
            return False
        return True

    def _map_notice_type(self, notice_type: Any) -> ProcurementType:
        value = str(notice_type or "").upper()
        if value in ProcurementType.__members__:
            return ProcurementType[value]
        return ProcurementType.OTHER

    def _parse_dt(self, value: Any) -> datetime | None:
        if not value:
            return None
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value

        raw = str(value).strip()
        if not raw:
            return None

        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"

        try:
            parsed = datetime.fromisoformat(raw)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed
        except ValueError:
            pass

        for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(raw[:19], fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    def _to_float(self, value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(str(value).replace(",", "").replace("$", ""))
        except (TypeError, ValueError):
            return None

    def _tokenize_list(self, values: List[str]) -> List[str]:
        tokens: List[str] = []
        for value in values:
            lower = str(value).lower()
            tokens.extend(part for part in lower.replace("/", " ").replace("-", " ").split() if len(part) > 2)
        return sorted(set(tokens))
