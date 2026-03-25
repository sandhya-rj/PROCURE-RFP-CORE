"""
AI Analysis and Proposal Generation Celery tasks.
These are referenced by processing_tasks.py and celery_app.py include list.
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional
from uuid import UUID

from celery.utils.log import get_task_logger

from backend.tasks.celery_app import celery_app

logger = get_task_logger(__name__)


def run_async(coro):
    """Helper to run async coroutines inside synchronous Celery tasks."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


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
    time_limit=1260,
)
def generate_proposal_task(
    self,
    opportunity_id: str,
    include_cost_template: bool = True,
    include_timeline: bool = True,
    company_strengths: Optional[List[str]] = None,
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
