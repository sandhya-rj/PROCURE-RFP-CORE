"""
Search Celery tasks — Elasticsearch indexing and sync.
"""

import asyncio
import logging
from typing import Any, Dict

from celery.utils.log import get_task_logger

from backend.tasks.celery_app import celery_app

logger = get_task_logger(__name__)


def run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _build_es_document(opp, analysis=None) -> Dict[str, Any]:
    """Build Elasticsearch document from ORM models."""
    doc = {
        "id": str(opp.id),
        "opportunity_id": opp.opportunity_id,
        "title": opp.title,
        "agency": opp.agency,
        "sub_agency": opp.sub_agency,
        "source": opp.source.value if opp.source else None,
        "procurement_type": opp.procurement_type.value if opp.procurement_type else None,
        "status": opp.status.value if opp.status else None,
        "domain": opp.domain.value if opp.domain else None,
        "description": opp.description,
        "naics_code": opp.naics_code,
        "psc_code": opp.psc_code,
        "set_aside_code": opp.set_aside_code,
        "place_of_performance": opp.place_of_performance,
        "state": opp.state,
        "published_date": opp.published_date.isoformat() if opp.published_date else None,
        "submission_deadline": opp.submission_deadline.isoformat() if opp.submission_deadline else None,
        "estimated_value": opp.estimated_value,
        "relevance_score": opp.relevance_score,
        "recommendation": opp.recommendation,
        "ai_analyzed": opp.ai_analyzed,
        "created_at": opp.created_at.isoformat() if opp.created_at else None,
        "updated_at": opp.updated_at.isoformat() if opp.updated_at else None,
    }

    if analysis:
        doc["contract_summary"] = analysis.contract_summary
        doc["technical_requirements"] = " ".join(analysis.technical_requirements or [])
        doc["compliance_standards"] = analysis.compliance_standards or []

    return doc


@celery_app.task(
    bind=True,
    name="backend.tasks.search_tasks.index_opportunity_to_elasticsearch",
    max_retries=3,
    default_retry_delay=30,
    soft_time_limit=120,
)
def index_opportunity_to_elasticsearch(self, opportunity_id: str) -> Dict[str, Any]:
    """Index a single opportunity into Elasticsearch."""
    logger.info("Indexing opportunity %s to Elasticsearch", opportunity_id)

    async def _index():
        from uuid import UUID
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from backend.database.session import AsyncSessionFactory
        from backend.models.rfp import RFPOpportunity
        from backend.models.analysis import RFPAnalysis
        from backend.search.elasticsearch_service import ElasticsearchService

        async with AsyncSessionFactory() as db:
            stmt = (
                select(RFPOpportunity)
                .options(selectinload(RFPOpportunity.analysis))
                .where(RFPOpportunity.id == UUID(opportunity_id))
            )
            result = await db.execute(stmt)
            opp = result.scalar_one_or_none()

            if not opp:
                logger.warning("Opportunity %s not found for ES indexing", opportunity_id)
                return {"indexed": False, "reason": "not_found"}

            doc = _build_es_document(opp, opp.analysis)
            es = ElasticsearchService()
            await es.index_opportunity(doc)

            # Update indexed flag
            opp.indexed_in_es = True
            await db.commit()

            return {"indexed": True, "opportunity_id": opportunity_id}

    try:
        result = run_async(_index())
        logger.info("ES indexing complete: %s", result)
        return {"status": "success", **result}
    except Exception as exc:
        logger.error("ES indexing failed for %s: %s", opportunity_id, exc)
        raise self.retry(exc=exc)


@celery_app.task(
    name="backend.tasks.search_tasks.sync_elasticsearch_index",
    soft_time_limit=3600,
)
def sync_elasticsearch_index() -> Dict[str, Any]:
    """Sync all analyzed opportunities into Elasticsearch."""
    logger.info("Starting Elasticsearch full sync")

    async def _sync():
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from backend.database.session import AsyncSessionFactory
        from backend.models.rfp import RFPOpportunity, OpportunityStatus
        from backend.search.elasticsearch_service import ElasticsearchService

        async with AsyncSessionFactory() as db:
            stmt = (
                select(RFPOpportunity)
                .options(selectinload(RFPOpportunity.analysis))
                .where(RFPOpportunity.status == OpportunityStatus.ACTIVE)
            )
            result = await db.execute(stmt)
            opps = result.scalars().all()

            if not opps:
                return {"synced": 0}

            docs = [_build_es_document(o, o.analysis) for o in opps]
            es = ElasticsearchService()
            index_result = await es.bulk_index(docs)

            # Mark indexed
            for opp in opps:
                opp.indexed_in_es = True
            await db.commit()

            return {
                "synced": index_result.get("indexed", 0),
                "errors": index_result.get("errors", 0),
                "total_opportunities": len(opps),
            }

    try:
        result = run_async(_sync())
        logger.info("ES sync complete: %s", result)
        return {"status": "success", **result}
    except Exception as exc:
        logger.error("ES sync failed: %s", exc)
        return {"status": "failed", "error": str(exc)}
