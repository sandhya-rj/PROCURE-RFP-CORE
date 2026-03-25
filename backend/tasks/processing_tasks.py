"""
Document processing and AI analysis Celery tasks.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List
from uuid import UUID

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


# ─── Document Processing Tasks ───────────────────────────────────────────────

@celery_app.task(
    bind=True,
    name="backend.tasks.processing_tasks.process_opportunity_documents",
    max_retries=2,
    soft_time_limit=600,
    time_limit=660,
)
def process_opportunity_documents(self, opportunity_id: str) -> Dict[str, Any]:
    """Process all downloaded documents for a single opportunity."""
    logger.info("Processing documents for opportunity %s", opportunity_id)
    try:
        from backend.services.document_service import DocumentProcessingService
        service = DocumentProcessingService()
        result = run_async(service.process_opportunity_documents(UUID(opportunity_id)))

        logger.info(
            "Document processing complete for %s — chunks=%d",
            opportunity_id, result.get("chunks", 0)
        )

        # Index chunks into ChromaDB
        index_opportunity_vectors.apply_async(args=[opportunity_id], queue="ai")

        # Trigger AI analysis
        from backend.tasks.analysis_tasks import analyze_opportunity
        analyze_opportunity.apply_async(args=[opportunity_id], queue="ai")

        return {"status": "success", **result}
    except Exception as exc:
        logger.error("process_opportunity_documents failed for %s: %s", opportunity_id, exc)
        raise self.retry(exc=exc)


@celery_app.task(
    name="backend.tasks.processing_tasks.process_all_pending_documents",
    soft_time_limit=3600,
)
def process_all_pending_documents() -> Dict[str, Any]:
    """Find all opportunities with unprocessed documents and queue them."""

    async def _find_pending():
        from sqlalchemy import select
        from backend.database.session import AsyncSessionFactory
        from backend.models.rfp import RFPOpportunity

        async with AsyncSessionFactory() as db:
            stmt = select(RFPOpportunity.id).where(
                RFPOpportunity.documents_downloaded == True,
                RFPOpportunity.document_processed == False,
            ).limit(50)
            result = await db.execute(stmt)
            return [str(row[0]) for row in result.fetchall()]

    pending_ids = run_async(_find_pending())
    logger.info("Found %d opportunities with pending document processing", len(pending_ids))

    for opp_id in pending_ids:
        process_opportunity_documents.apply_async(args=[opp_id], queue="processing")

    return {"queued": len(pending_ids)}


@celery_app.task(
    bind=True,
    name="backend.tasks.processing_tasks.index_opportunity_vectors",
    max_retries=2,
    soft_time_limit=300,
)
def index_opportunity_vectors(self, opportunity_id: str) -> Dict[str, Any]:
    """Embed and store document chunks in ChromaDB."""
    logger.info("Indexing vectors for opportunity %s", opportunity_id)
    try:
        async def _index():
            from sqlalchemy import select
            from backend.database.session import AsyncSessionFactory
            from backend.models.analysis import AnalysisChunk
            from backend.agents.vector_store import VectorStoreService

            async with AsyncSessionFactory() as db:
                stmt = select(AnalysisChunk).where(
                    AnalysisChunk.opportunity_id == UUID(opportunity_id),
                    AnalysisChunk.chroma_id.isnot(None),
                )
                result = await db.execute(stmt)
                chunks = result.scalars().all()

                if not chunks:
                    return {"chunks_indexed": 0}

                vs = VectorStoreService()
                chunk_dicts = [
                    {
                        "chunk_id": c.chroma_id,
                        "content": c.content,
                        "metadata": {
                            "opportunity_id": str(c.opportunity_id),
                            "document_id": str(c.document_id) if c.document_id else None,
                            "section_type": c.section_type or "general",
                            "chunk_index": c.chunk_index,
                        },
                    }
                    for c in chunks
                ]

                count = vs.add_chunks(chunk_dicts)

                # Update indexed flag
                for chunk in chunks:
                    chunk.chroma_id = chunk.chroma_id  # already set
                await db.commit()

                return {"chunks_indexed": count}

        result = run_async(_index())
        logger.info("Vector indexing complete for %s: %s", opportunity_id, result)
        return {"status": "success", **result}
    except Exception as exc:
        logger.error("index_opportunity_vectors failed: %s", exc)
        raise self.retry(exc=exc)


# ─── Analysis Tasks ───────────────────────────────────────────────────────────

@celery_app.task(
    bind=True,
    name="backend.tasks.analysis_tasks.analyze_opportunity",
    max_retries=2,
    default_retry_delay=120,
    soft_time_limit=600,
    time_limit=660,
)
def analyze_opportunity(self, opportunity_id: str, force: bool = False) -> Dict[str, Any]:
    """Run AI analysis and scoring for a single opportunity."""
    logger.info("Analyzing opportunity %s (force=%s)", opportunity_id, force)
    try:
        from backend.services.intelligence_service import ContractIntelligenceEngine
        engine = ContractIntelligenceEngine()
        result = run_async(engine.score_opportunity(UUID(opportunity_id), force_reanalysis=force))

        logger.info(
            "Analysis complete — score=%.1f recommendation=%s",
            result.get("match_score", 0),
            result.get("recommendation", "N/A"),
        )

        # Index into Elasticsearch after analysis
        from backend.tasks.search_tasks import index_opportunity_to_elasticsearch
        index_opportunity_to_elasticsearch.apply_async(args=[opportunity_id], queue="search")

        return {"status": "success", **result}
    except Exception as exc:
        logger.error("analyze_opportunity failed for %s: %s", opportunity_id, exc)
        raise self.retry(exc=exc)


@celery_app.task(
    name="backend.tasks.analysis_tasks.analyze_all_pending_opportunities",
    soft_time_limit=7200,
)
def analyze_all_pending_opportunities(limit: int = 20) -> Dict[str, Any]:
    """Find all un-analyzed opportunities and queue them for analysis."""

    async def _find_pending():
        from sqlalchemy import select
        from backend.database.session import AsyncSessionFactory
        from backend.models.rfp import RFPOpportunity, OpportunityStatus

        async with AsyncSessionFactory() as db:
            stmt = (
                select(RFPOpportunity.id)
                .where(
                    RFPOpportunity.ai_analyzed == False,
                    RFPOpportunity.status == OpportunityStatus.ACTIVE,
                )
                .limit(limit)
            )
            result = await db.execute(stmt)
            return [str(row[0]) for row in result.fetchall()]

    pending_ids = run_async(_find_pending())
    logger.info("Queuing %d opportunities for AI analysis", len(pending_ids))

    for opp_id in pending_ids:
        analyze_opportunity.apply_async(args=[opp_id], queue="ai")

    return {"queued": len(pending_ids)}


@celery_app.task(
    bind=True,
    name="backend.tasks.analysis_tasks.generate_proposal_task",
    max_retries=1,
    soft_time_limit=1200,
)
def generate_proposal_task(
    self,
    opportunity_id: str,
    include_cost_template: bool = True,
    include_timeline: bool = True,
    company_strengths: List[str] = None,
) -> Dict[str, Any]:
    """Generate a proposal draft for a specific opportunity."""
    logger.info("Generating proposal for opportunity %s", opportunity_id)
    try:
        from backend.agents.chains.proposal_agent import ProposalGenerationAgent
        agent = ProposalGenerationAgent()
        result = run_async(
            agent.generate_full_proposal(
                opportunity_id=UUID(opportunity_id),
                include_cost_template=include_cost_template,
                include_timeline=include_timeline,
                company_strengths=company_strengths,
            )
        )
        logger.info("Proposal generated — draft_id=%s", result.get("draft_id"))
        return {"status": "success", "draft_id": result.get("draft_id")}
    except Exception as exc:
        logger.error("generate_proposal_task failed: %s", exc)
        raise self.retry(exc=exc)
