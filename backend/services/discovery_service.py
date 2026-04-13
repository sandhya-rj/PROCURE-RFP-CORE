"""
Structured opportunity discovery engine with deterministic relevance filtering.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import math
import time
from typing import Any, Dict, List

import httpx
import numpy as np
from sqlalchemy import and_, desc, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

try:
    import faiss  # type: ignore
except Exception:  # pragma: no cover - import errors surfaced at runtime
    faiss = None

try:
    from sentence_transformers import SentenceTransformer
except Exception:  # pragma: no cover - import errors surfaced at runtime
    SentenceTransformer = None

from backend.agents.llm_provider import get_embeddings
from backend.core.config import settings
from backend.models.rfp import CrawlSource, OpportunityStatus, ProcurementType, RFPOpportunity


logger = logging.getLogger(__name__)
_LAST_QUERY_RESULT_TRACE: Dict[str, Any] = {"query": None, "opportunity_ids": []}
_QUERY_OUTPUT_HISTORY: List[Dict[str, Any]] = []
_VECTOR_CACHE: Dict[str, Any] = {"signature": None, "records": [], "index": None, "vectors": None}
_EMBEDDING_MODEL: Any = None
MMR_LAMBDA = 0.7
MAX_PER_AGENCY = 2
STRONG_MATCH_THRESHOLD = 0.35


@dataclass
class DiscoveryFilters:
    naics_prefixes: List[str]
    notice_types: List[str]
    posted_after: datetime


class DiscoveryService:
    """Discover relevant opportunities without keyword search."""

    DOMAIN_SIGNAL_WORDS = {
        "cyber", "security", "healthcare", "medical", "cloud", "software", "ai", "data", "analytics", "defense"
    }
    LOW_INTENT_MARKERS = {"nonsense", "random", "asdf", "qwerty", "blah", "gibberish"}

    def enhance_query(self, query: str, company_profile: Dict[str, Any]) -> str:
        q = (query or "").strip().lower()
        if q:
            return q
        services = " ".join((company_profile.get("services") or [])).lower().strip()
        capabilities = " ".join((company_profile.get("capabilities") or [])).lower().strip()
        parts = [part for part in [q, services, capabilities] if part]
        return " ".join(parts).strip()

    async def search_opportunities(
        self,
        db: AsyncSession,
        query: str,
        company_profile: Dict[str, Any],
        top_k: int = 20,
        candidate_limit: int = 120,
        query_intent: Dict[str, Any] | None = None,
    ) -> List[Dict[str, Any]]:
        query_text = self.enhance_query(query, company_profile)
        if not query_text:
            raise RuntimeError("EMPTY_QUERY_NOT_ALLOWED")

        intent_signal = self._classify_query_intent(query=query_text, query_intent=query_intent)

        logger.info("QUERY_RECEIVED trace={query:%r, stage:%r}", query_text, "retrieval")

        final_k = min(max(int(top_k), 1), 20)
        ranked = await self._vector_search_opportunities(
            db=db,
            query=query_text,
            top_k=final_k,
            candidate_limit=max(int(candidate_limit), int(top_k)),
            query_intent=query_intent,
            diversity_boost=False,
            intent_signal=intent_signal,
        )
        filtered_out = 0
        final: List[Dict[str, Any]] = []
        for item in ranked:
            if self._is_valid_real_opportunity(item):
                final.append(item)
            else:
                filtered_out += 1
            if len(final) >= final_k:
                break

        logger.info("FILTERED_COUNT trace={query:%r, dropped:%s, retained:%s}", query_text, filtered_out, len(final))
        diversity_report = self._result_diversity_report(query=query_text, opportunities=final)
        if "low_agency_diversity" in (diversity_report.get("anomaly_flags") or []):
            logger.warning("ANOMALY_AUTO_FIX trace={query:%r, reason:%r}", query_text, "low_agency_diversity")
            reranked = await self._vector_search_opportunities(
                db=db,
                query=query_text,
                top_k=final_k,
                candidate_limit=max(int(candidate_limit), int(top_k)),
                query_intent=query_intent,
                diversity_boost=True,
                intent_signal=intent_signal,
            )
            final = [item for item in reranked if self._is_valid_real_opportunity(item)][:final_k]
            diversity_report = self._result_diversity_report(query=query_text, opportunities=final)

        strong_matches = [item for item in final if float(item.get("confidence_score") or 0.0) >= STRONG_MATCH_THRESHOLD]
        if not strong_matches:
            fallback_message = "No strong matches found. Showing closest results."
            for item in final:
                item["fallback_message"] = fallback_message
                item["weak_match"] = True
                item["relevance_reason"] = str(item.get("relevance_reason") or "") + " | fallback=closest_available"

        if diversity_report.get("anomaly_flags"):
            logger.warning(
                "REGRESSION_DETECTED trace={query:%r, anomaly_flags:%s, location:%r}",
                query_text,
                diversity_report.get("anomaly_flags"),
                "discovery_service.search_opportunities",
            )
        logger.info(
            "AGENCY_DISTRIBUTION trace={query:%r, distribution:%s}",
            query_text,
            diversity_report.get("agency_distribution") or {},
        )
        logger.info(
            "INTENT_CLASSIFICATION trace={query:%r, class:%r, domain:%r}",
            query_text,
            intent_signal.get("intent_class"),
            intent_signal.get("domain"),
        )
        self._assert_query_impact(query=query_text, opportunities=final)
        logger.info(
            "RETRIEVAL_RESULTS trace={query:%r, rows_returned:%s, opportunity_ids:%s}",
            query,
            len(final),
            [str(item.get("opportunity_id") or item.get("id") or "") for item in final],
        )
        return final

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

        if len(records) < minimum_count:
            relaxed_records = await self._fetch_relaxed_db_opportunities(
                db=db,
                maximum_count=maximum_count,
                query=query or "",
            )
            existing = {str(item.get("opportunity_id") or item.get("id") or "") for item in records}
            for item in relaxed_records:
                unique_key = str(item.get("opportunity_id") or item.get("id") or "")
                if unique_key and unique_key not in existing and self._is_valid_real_opportunity(item):
                    records.append(item)
                    existing.add(unique_key)

        if len(records) < minimum_count:
            ingested_records = await self._fetch_ingested_opportunities(
                db=db,
                maximum_count=maximum_count,
                query=query or "",
            )
            existing = {str(item.get("opportunity_id") or item.get("id") or "") for item in records}
            for item in ingested_records:
                unique_key = str(item.get("opportunity_id") or item.get("id") or "")
                if unique_key and unique_key not in existing and self._is_valid_real_opportunity(item):
                    records.append(item)
                    existing.add(unique_key)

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

    async def _fetch_relaxed_db_opportunities(
        self,
        db: AsyncSession,
        maximum_count: int,
        query: str,
    ) -> List[Dict[str, Any]]:
        base_stmt = (
            select(RFPOpportunity)
            .where(RFPOpportunity.status == OpportunityStatus.ACTIVE)
            .order_by(desc(RFPOpportunity.published_date).nulls_last(), desc(RFPOpportunity.created_at))
            .limit(maximum_count)
        )

        tokens = self._query_tokens(query)
        stmt = base_stmt
        if tokens:
            token_clauses = []
            for token in tokens:
                pattern = f"%{token}%"
                token_clauses.append(RFPOpportunity.title.ilike(pattern))
                token_clauses.append(RFPOpportunity.description.ilike(pattern))
                token_clauses.append(RFPOpportunity.agency.ilike(pattern))
            stmt = stmt.where(or_(*token_clauses))

        result = await db.execute(stmt)
        rows = result.scalars().all()
        return [self._model_to_record(r) for r in rows]

    async def _fetch_ingested_opportunities(
        self,
        db: AsyncSession,
        maximum_count: int,
        query: str,
    ) -> List[Dict[str, Any]]:
        tokens = self._query_tokens(query)

        query_sql = """
            SELECT
                id,
                opportunity_id,
                title,
                agency,
                description,
                notice_type,
                posted_date,
                response_deadline,
                source,
                source_url
            FROM opportunities
            WHERE source = 'sam.gov'
              AND opportunity_id IS NOT NULL
              AND TRIM(opportunity_id) <> ''
              AND source_url IS NOT NULL
              AND TRIM(source_url) <> ''
            ORDER BY posted_date DESC NULLS LAST, created_at DESC
            LIMIT :limit
        """

        if tokens:
            token_clauses = []
            params: Dict[str, Any] = {"limit": maximum_count}
            for index, token in enumerate(tokens):
                key = f"t{index}"
                params[key] = f"%{token}%"
                token_clauses.append(
                    f"(title ILIKE :{key} OR COALESCE(description, '') ILIKE :{key} OR COALESCE(agency, '') ILIKE :{key})"
                )
            token_filter = " AND (" + " OR ".join(token_clauses) + ")"
            query_sql = query_sql.replace("ORDER BY", token_filter + "\n            ORDER BY")
        else:
            params = {"limit": maximum_count}

        result = await db.execute(text(query_sql), params)
        rows = result.mappings().all()

        mapped: List[Dict[str, Any]] = []
        for row in rows:
            mapped.append(
                {
                    "id": f"ingested-{row['opportunity_id']}",
                    "opportunity_id": row["opportunity_id"],
                    "title": row["title"],
                    "agency": row.get("agency") or "",
                    "description": row.get("description") or "",
                    "naics_code": "",
                    "notice_type": row.get("notice_type") or "RFP",
                    "posted_date": row.get("posted_date").isoformat() if row.get("posted_date") else None,
                    "response_deadline": row.get("response_deadline").isoformat() if row.get("response_deadline") else None,
                    "submission_deadline": row.get("response_deadline").isoformat() if row.get("response_deadline") else None,
                    "estimated_value": None,
                    "primary_contact_name": None,
                    "primary_contact_email": None,
                    "state": None,
                    "source": row.get("source") or "sam.gov",
                    "source_url": row.get("source_url") or "",
                }
            )
        return mapped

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

    def _semantic_rank_opportunities(
        self,
        query: str,
        opportunities: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if not opportunities:
            return []

        query_tokens = set(self._query_tokens(query))
        texts = [self._opportunity_text(item) for item in opportunities]

        try:
            embedder = get_embeddings()
            query_vec = embedder.embed_query(query)
            doc_vecs = embedder.embed_documents(texts)
        except Exception as exc:
            raise RuntimeError(f"semantic_embedding_unavailable: {exc}") from exc

        ranked: List[Dict[str, Any]] = []
        for idx, item in enumerate(opportunities):
            item_tokens = set(self._query_tokens(texts[idx]))
            token_overlap = len(query_tokens.intersection(item_tokens)) / max(1, len(query_tokens) or 1)
            semantic_score = self._cosine_similarity(query_vec, doc_vecs[idx])
            combined = (semantic_score * 0.75) + (token_overlap * 0.25)
            ranked.append(
                {
                    **item,
                    "semantic_score": round(float(semantic_score), 6),
                    "token_overlap": round(float(token_overlap), 6),
                    "relevance_score": round(float(combined), 6),
                }
            )

        ranked.sort(key=lambda record: (float(record.get("relevance_score") or 0.0), str(record.get("posted_date") or "")), reverse=True)
        return ranked

    def _hash_embed_text(self, text: str, dims: int = 256) -> List[float]:
        vector = [0.0] * dims
        tokens = [token for token in self._query_tokens(text) if token]
        if not tokens:
            return vector
        for token in tokens:
            idx = hash(token) % dims
            vector[idx] += 1.0
        return vector

    def _opportunity_text(self, item: Dict[str, Any]) -> str:
        return " ".join(
            [
                str(item.get("title") or ""),
                str(item.get("agency") or ""),
                str(item.get("description") or ""),
                str(item.get("naics_code") or ""),
                str(item.get("notice_type") or ""),
            ]
        ).strip()

    def _cosine_similarity(self, a: List[float], b: List[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(y * y for y in b))
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _assert_query_impact(self, query: str, opportunities: List[Dict[str, Any]]) -> None:
        global _LAST_QUERY_RESULT_TRACE

        current_query = str(query or "").strip().lower()
        current_ids = [str(item.get("opportunity_id") or item.get("id") or "") for item in opportunities]
        current_ids = [item for item in current_ids if item]

        previous_query = str(_LAST_QUERY_RESULT_TRACE.get("query") or "").strip().lower()
        previous_ids = [str(item) for item in (_LAST_QUERY_RESULT_TRACE.get("opportunity_ids") or []) if str(item)]

        query_changed = bool(previous_query and current_query and previous_query != current_query)
        static_results = bool(previous_ids and current_ids and previous_ids == current_ids)

        if query_changed and static_results:
            raise RuntimeError("STATIC OUTPUT DETECTED")

        _LAST_QUERY_RESULT_TRACE = {
            "query": current_query,
            "opportunity_ids": current_ids,
        }

    def _result_diversity_report(self, query: str, opportunities: List[Dict[str, Any]]) -> Dict[str, Any]:
        global _QUERY_OUTPUT_HISTORY

        ids = [str(item.get("opportunity_id") or item.get("id") or "") for item in opportunities]
        ids = [item for item in ids if item]
        agencies = [str(item.get("agency") or "").strip().lower() for item in opportunities if str(item.get("agency") or "").strip()]
        agency_distribution: Dict[str, int] = {}
        for agency in agencies:
            agency_distribution[agency] = agency_distribution.get(agency, 0) + 1

        anomaly_flags: List[str] = []
        if not ids:
            anomaly_flags.append("empty_results")
        if len(set(ids)) < len(ids):
            anomaly_flags.append("duplicate_opportunity_ids")
        if len(set(agencies)) < 2 and len(opportunities) >= 4:
            anomaly_flags.append("low_agency_diversity")

        previous = _QUERY_OUTPUT_HISTORY[-1] if _QUERY_OUTPUT_HISTORY else None
        if previous:
            query_changed = str(previous.get("query") or "") != str(query or "")
            same_ids = list(previous.get("ids") or []) == ids and bool(ids)
            if query_changed and same_ids:
                anomaly_flags.append("static_results_across_queries")

        _QUERY_OUTPUT_HISTORY.append({"query": query, "ids": ids, "ts": time.time()})
        if len(_QUERY_OUTPUT_HISTORY) > 20:
            _QUERY_OUTPUT_HISTORY = _QUERY_OUTPUT_HISTORY[-20:]

        return {
            "query": query,
            "ids": ids,
            "anomaly_flags": anomaly_flags,
            "agency_distribution": agency_distribution,
        }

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
        source_url = r.opportunity_url or ""
        if not source_url and r.opportunity_id:
            source_url = f"https://sam.gov/opp/{r.opportunity_id}/view"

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
            "source_url": source_url,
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
        allowed_sources = {"sam.gov", "manual", "naspo", "sourcewell", "bidnet", "demandstar"}

        if opp_id.startswith("demo") or external_id.startswith("demo"):
            return False
        if not external_id:
            return False
        if source not in allowed_sources:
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

    def _query_tokens(self, query: str) -> List[str]:
        raw = str(query or "").lower().replace("/", " ").replace("-", " ").split()
        return sorted({token for token in raw if len(token) > 2})[:6]

    def _get_embedding_model(self) -> Any:
        global _EMBEDDING_MODEL
        if SentenceTransformer is None:
            raise RuntimeError("sentence-transformers is not installed")
        if _EMBEDDING_MODEL is None:
            _EMBEDDING_MODEL = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
        return _EMBEDDING_MODEL

    async def warmup_vector_index(self, db: AsyncSession) -> None:
        await self._build_vector_cache(db)

    async def _build_vector_cache(self, db: AsyncSession) -> None:
        global _VECTOR_CACHE

        signature_sql = text(
            """
            SELECT
                COUNT(*)::BIGINT AS total_rows,
                MAX(created_at) AS max_created_at
            FROM opportunities
            WHERE source = 'sam.gov'
              AND opportunity_id IS NOT NULL
              AND TRIM(opportunity_id) <> ''
              AND source_url IS NOT NULL
              AND TRIM(source_url) <> ''
            """
        )
        signature_row = (await db.execute(signature_sql)).mappings().first() or {}
        total_rows = int(signature_row.get("total_rows") or 0)
        max_created_at = signature_row.get("max_created_at")
        signature = f"{total_rows}:{str(max_created_at) if max_created_at else 'none'}"

        if _VECTOR_CACHE.get("signature") == signature and _VECTOR_CACHE.get("index") is not None:
            return

        corpus_sql = text(
            """
            SELECT
                opportunity_id,
                title,
                agency,
                description,
                notice_type,
                posted_date,
                response_deadline,
                source,
                source_url
            FROM opportunities
            WHERE source = 'sam.gov'
              AND opportunity_id IS NOT NULL
              AND TRIM(opportunity_id) <> ''
              AND source_url IS NOT NULL
              AND TRIM(source_url) <> ''
            ORDER BY posted_date DESC NULLS LAST, created_at DESC
            """
        )
        rows = (await db.execute(corpus_sql)).mappings().all()

        records: List[Dict[str, Any]] = []
        for row in rows:
            item = {
                "id": f"ingested-{row['opportunity_id']}",
                "opportunity_id": row["opportunity_id"],
                "title": row["title"],
                "agency": row.get("agency") or "",
                "description": row.get("description") or "",
                "naics_code": "",
                "notice_type": row.get("notice_type") or "RFP",
                "posted_date": row.get("posted_date").isoformat() if row.get("posted_date") else None,
                "response_deadline": row.get("response_deadline").isoformat() if row.get("response_deadline") else None,
                "submission_deadline": row.get("response_deadline").isoformat() if row.get("response_deadline") else None,
                "estimated_value": None,
                "primary_contact_name": None,
                "primary_contact_email": None,
                "state": None,
                "source": row.get("source") or "sam.gov",
                "source_url": row.get("source_url") or "",
            }
            if self._is_valid_real_opportunity(item):
                records.append(item)

        if not records:
            raise RuntimeError("NO_VALID_OPPORTUNITIES_FOR_VECTOR_INDEX")

        model = self._get_embedding_model()
        texts = [self._opportunity_text(item) for item in records]
        vectors = model.encode(
            texts,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        vectors = np.asarray(vectors, dtype="float32")
        index = None
        if faiss is not None:
            index = faiss.IndexFlatIP(vectors.shape[1])
            index.add(vectors)

        _VECTOR_CACHE = {
            "signature": signature,
            "records": records,
            "index": index,
            "vectors": vectors,
        }

    async def _vector_search_opportunities(
        self,
        db: AsyncSession,
        query: str,
        top_k: int,
        candidate_limit: int,
        query_intent: Dict[str, Any] | None = None,
        diversity_boost: bool = False,
        intent_signal: Dict[str, Any] | None = None,
    ) -> List[Dict[str, Any]]:
        await self._build_vector_cache(db)

        index = _VECTOR_CACHE.get("index")
        vectors = _VECTOR_CACHE.get("vectors")
        records: List[Dict[str, Any]] = _VECTOR_CACHE.get("records") or []
        if not records:
            raise RuntimeError("VECTOR_INDEX_UNAVAILABLE")

        model = self._get_embedding_model()
        query_vec = model.encode(
            [query],
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        query_vec = np.asarray(query_vec, dtype="float32")

        target_candidates = min(max(20, int(candidate_limit)), len(records))
        search_k = min(max(target_candidates, top_k * 4), len(records))
        if index is not None:
            scores, indices = index.search(query_vec, search_k)
            ranked_pairs = list(zip(indices[0], scores[0]))
        else:
            if vectors is None:
                raise RuntimeError("VECTOR_MATRIX_UNAVAILABLE")
            similarity = np.matmul(vectors, query_vec[0])
            best_idx = np.argsort(similarity)[::-1][:search_k]
            ranked_pairs = [(int(i), float(similarity[i])) for i in best_idx]

        ranked: List[Dict[str, Any]] = []
        intent_keywords = [
            str(item).strip().lower()
            for item in ((query_intent or {}).get("keywords") or [])
            if str(item).strip()
        ]
        query_tokens = set(self._query_tokens(query))
        target_agencies = [
            str(item).strip().lower()
            for item in ((query_intent or {}).get("target_agencies") or [])
            if str(item).strip()
        ]
        intent_class = str((intent_signal or {}).get("intent_class") or "medium")
        query_domain = str((intent_signal or {}).get("domain") or "general")

        for idx, score in ranked_pairs:
            if idx < 0 or idx >= len(records):
                continue
            semantic_score = float(score)
            item = dict(records[idx])
            item_text = self._opportunity_text(item).lower()
            item_tokens = set(self._query_tokens(item_text))
            keyword_tokens = set(intent_keywords).union(query_tokens)
            token_overlap = 0.0
            if keyword_tokens:
                token_overlap = len(item_tokens.intersection(keyword_tokens)) / max(1, len(keyword_tokens))
            agency = str(item.get("agency") or "").lower()
            agency_boost = 0.1 if any(target in agency for target in target_agencies) else 0.0

            item["semantic_score"] = round(semantic_score, 6)
            item["token_overlap"] = round(float(token_overlap), 6)
            item["relevance_score"] = round(min(1.0, semantic_score * 0.8 + token_overlap * 0.2 + agency_boost), 6)
            domain_match = self._compute_domain_match_score(
                item_text=item_text,
                item=item,
                query_domain=query_domain,
                keywords=list(keyword_tokens),
            )
            confidence_score = self._compute_confidence_score(
                semantic_score=semantic_score,
                keyword_overlap=float(token_overlap),
                domain_match=domain_match,
                intent_class=intent_class,
            )
            item["domain_match"] = round(domain_match, 6)
            item["confidence_score"] = round(confidence_score, 6)
            item["weak_match"] = bool(confidence_score < STRONG_MATCH_THRESHOLD)
            item["relevance_reason"] = (
                f"intent={intent_class}; semantic={semantic_score:.3f}; keyword={float(token_overlap):.3f}; "
                f"domain={domain_match:.3f}; confidence={confidence_score:.3f}"
            )
            item["_vector"] = vectors[idx].tolist() if vectors is not None else self._hash_embed_text(self._opportunity_text(item))
            ranked.append(item)

        # Stage 1: retrieve top candidates.
        candidates = ranked[:target_candidates]
        # Stage 2: MMR selection.
        mmr_ordered = self._apply_mmr_selection(candidates=candidates, top_n=min(20, len(candidates)), mmr_lambda=MMR_LAMBDA)
        # Stage 3/4: agency diversity cap then final top-k.
        selected = self._apply_agency_diversity_filter(
            candidates=mmr_ordered,
            top_k=top_k,
            strict_limit=MAX_PER_AGENCY,
            diversity_boost=diversity_boost,
        )

        for item in selected:
            item.pop("_vector", None)

        top_ids = [str(item.get("opportunity_id") or item.get("id") or "") for item in selected[:10]]
        top_scores = [float(item.get("relevance_score") or 0.0) for item in selected[:10]]
        logger.info("RETRIEVAL_COUNT trace={query:%r, count:%s}", query, len(selected))
        logger.info("TOP_RESULTS_IDS trace={query:%r, ids:%s}", query, top_ids)
        logger.info("SIMILARITY_SCORES trace={query:%r, scores:%s}", query, top_scores)

        logger.info(
            "VECTOR_RETRIEVAL query=%r records=%s selected=%s",
            query,
            len(records),
            len(selected),
        )

        return selected

    def _apply_mmr_selection(
        self,
        candidates: List[Dict[str, Any]],
        top_n: int,
        mmr_lambda: float,
    ) -> List[Dict[str, Any]]:
        if not candidates:
            return []

        remaining = list(candidates)
        selected: List[Dict[str, Any]] = []
        trace: List[Dict[str, Any]] = []

        while remaining and len(selected) < top_n:
            best_idx = 0
            best_score = -1e9
            for idx, item in enumerate(remaining):
                relevance = float(item.get("semantic_score") or 0.0)
                similarity_to_selected = 0.0
                if selected:
                    similarity_to_selected = max(
                        self._cosine_similarity(
                            list(item.get("_vector") or []),
                            list(chosen.get("_vector") or []),
                        )
                        for chosen in selected
                    )
                mmr_score = (mmr_lambda * relevance) - ((1.0 - mmr_lambda) * similarity_to_selected)
                if mmr_score > best_score:
                    best_score = mmr_score
                    best_idx = idx

            chosen = remaining.pop(best_idx)
            selected.append(chosen)
            trace.append(
                {
                    "id": str(chosen.get("opportunity_id") or chosen.get("id") or ""),
                    "semantic": round(float(chosen.get("semantic_score") or 0.0), 6),
                    "mmr_score": round(float(best_score), 6),
                }
            )

        logger.info("MMR_SELECTION_TRACE trace=%s", trace)
        return selected

    def _apply_agency_diversity_filter(
        self,
        candidates: List[Dict[str, Any]],
        top_k: int,
        strict_limit: int,
        diversity_boost: bool,
    ) -> List[Dict[str, Any]]:
        selected: List[Dict[str, Any]] = []
        agency_counts: Dict[str, int] = {}
        seen_domains: set[str] = set()

        for item in candidates:
            if len(selected) >= top_k:
                break

            agency_key = str(item.get("agency") or "UNKNOWN").strip().lower() or "unknown"
            if agency_counts.get(agency_key, 0) >= strict_limit:
                continue

            diversity_score = self._compute_diversity_score(
                item=item,
                selected=selected,
                agency_counts=agency_counts,
                seen_domains=seen_domains,
            )
            semantic_score = float(item.get("semantic_score") or 0.0)
            keyword_score = float(item.get("token_overlap") or 0.0)
            semantic_weight = 0.45 if diversity_boost else 0.6
            keyword_weight = 0.2
            diversity_weight = 0.35 if diversity_boost else 0.2
            final_score = (semantic_weight * semantic_score) + (keyword_weight * keyword_score) + (diversity_weight * diversity_score)
            final_score = max(0.0, min(1.0, final_score))

            item["diversity_score"] = round(float(diversity_score), 6)
            item["relevance_score"] = round(float(final_score), 6)
            selected.append(item)
            agency_counts[agency_key] = agency_counts.get(agency_key, 0) + 1
            seen_domains.add(self._derive_domain_key(item))

            logger.info(
                "DIVERSITY_SCORE trace={id:%r, agency:%r, score:%s, semantic:%s, keyword:%s}",
                item.get("opportunity_id") or item.get("id"),
                item.get("agency"),
                item.get("diversity_score"),
                item.get("semantic_score"),
                item.get("token_overlap"),
            )

        if len(selected) < top_k:
            seen_ids = {str(item.get("opportunity_id") or item.get("id") or "") for item in selected}
            for item in candidates:
                if len(selected) >= top_k:
                    break
                key = str(item.get("opportunity_id") or item.get("id") or "")
                if key in seen_ids:
                    continue
                selected.append(item)
                seen_ids.add(key)

        selected.sort(key=lambda record: float(record.get("relevance_score") or 0.0), reverse=True)
        return selected[:top_k]

    def _compute_diversity_score(
        self,
        item: Dict[str, Any],
        selected: List[Dict[str, Any]],
        agency_counts: Dict[str, int],
        seen_domains: set[str],
    ) -> float:
        agency_key = str(item.get("agency") or "UNKNOWN").strip().lower() or "unknown"
        agency_uniqueness = 1.0 if agency_counts.get(agency_key, 0) == 0 else 0.25

        domain_key = self._derive_domain_key(item)
        domain_spread = 1.0 if domain_key not in seen_domains else 0.35

        semantic_distance = 1.0
        if selected:
            max_similarity = max(
                self._cosine_similarity(list(item.get("_vector") or []), list(chosen.get("_vector") or []))
                for chosen in selected
            )
            semantic_distance = max(0.0, 1.0 - max_similarity)

        return max(0.0, min(1.0, (0.4 * agency_uniqueness) + (0.3 * domain_spread) + (0.3 * semantic_distance)))

    def _derive_domain_key(self, item: Dict[str, Any]) -> str:
        naics = str(item.get("naics_code") or "").strip()
        if naics:
            return naics[:3]
        notice = str(item.get("notice_type") or "").strip().lower()
        if notice:
            return notice
        title_tokens = self._query_tokens(str(item.get("title") or ""))
        return title_tokens[0] if title_tokens else "unknown"

    def _classify_query_intent(self, query: str, query_intent: Dict[str, Any] | None) -> Dict[str, Any]:
        tokens = self._query_tokens(query)
        lowered = str(query or "").lower()
        keyword_list = [
            str(item).strip().lower() for item in ((query_intent or {}).get("keywords") or []) if str(item).strip()
        ]
        domain = str((query_intent or {}).get("domain") or (tokens[0] if tokens else "general")).lower()

        has_domain_signal = bool(set(tokens).intersection(self.DOMAIN_SIGNAL_WORDS) or set(keyword_list).intersection(self.DOMAIN_SIGNAL_WORDS))
        has_low_marker = any(marker in lowered for marker in self.LOW_INTENT_MARKERS)

        if has_low_marker or (len(tokens) <= 2 and not has_domain_signal):
            intent_class = "low"
        elif has_domain_signal and len(tokens) >= 2:
            intent_class = "high"
        else:
            intent_class = "medium"

        return {
            "intent_class": intent_class,
            "domain": domain,
            "tokens": tokens,
        }

    def _compute_domain_match_score(
        self,
        item_text: str,
        item: Dict[str, Any],
        query_domain: str,
        keywords: List[str],
    ) -> float:
        if not query_domain or query_domain == "general":
            return 0.5

        title = str(item.get("title") or "").lower()
        agency = str(item.get("agency") or "").lower()
        naics = str(item.get("naics_code") or "").lower()
        domain_hits = 0

        domain_terms = set([query_domain] + [k for k in keywords if len(k) > 2])
        for term in domain_terms:
            if term in item_text:
                domain_hits += 1
            if term in title:
                domain_hits += 1
            if term in agency:
                domain_hits += 1
            if term in naics:
                domain_hits += 1

        return max(0.0, min(1.0, domain_hits / max(1, len(domain_terms) * 2)))

    def _compute_confidence_score(
        self,
        semantic_score: float,
        keyword_overlap: float,
        domain_match: float,
        intent_class: str,
    ) -> float:
        score = (0.5 * semantic_score) + (0.3 * keyword_overlap) + (0.2 * domain_match)
        if intent_class == "low":
            score *= 0.45
        elif intent_class == "medium":
            score *= 0.85
        return max(0.0, min(1.0, score))

    def _allow_broad_fallback(self, query: str) -> bool:
        return False
