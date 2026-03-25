"""
Crawler Celery tasks — periodic crawl jobs for all procurement portals.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from celery import shared_task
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
    name="backend.tasks.crawler_tasks.run_all_crawlers",
    max_retries=2,
    default_retry_delay=120,
    soft_time_limit=3600,
    time_limit=3900,
)
def run_all_crawlers(self, lookback_hours: int = 24) -> Dict[str, Any]:
    """
    Run all configured procurement portal crawlers.
    Triggered by Celery Beat every 6 hours.
    """
    logger.info("Starting all crawlers — lookback_hours=%d", lookback_hours)
    try:
        from backend.services.crawler_service import CrawlerService
        service = CrawlerService()
        results = run_async(service.run_all_crawlers(lookback_hours=lookback_hours))
        logger.info("All crawlers complete: %s", results)

        # Trigger downstream processing
        process_all_pending_documents.apply_async(queue="processing")

        return {"status": "success", "results": results, "timestamp": datetime.now(timezone.utc).isoformat()}
    except Exception as exc:
        logger.error("run_all_crawlers failed: %s", exc)
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    name="backend.tasks.crawler_tasks.run_sam_gov_crawler",
    max_retries=3,
    default_retry_delay=60,
    soft_time_limit=1800,
)
def run_sam_gov_crawler(self, lookback_hours: int = 2) -> Dict[str, Any]:
    """Run only the SAM.gov API crawler (hourly)."""
    logger.info("Running SAM.gov crawler — lookback_hours=%d", lookback_hours)
    try:
        from backend.services.crawler_service import CrawlerService
        service = CrawlerService()
        result = run_async(service._run_sam_gov(lookback_hours=lookback_hours))
        logger.info("SAM.gov crawler complete: %s", result)
        return {"status": "success", "result": result}
    except Exception as exc:
        logger.error("run_sam_gov_crawler failed: %s", exc)
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    name="backend.tasks.crawler_tasks.crawl_and_download_opportunity",
    max_retries=3,
    soft_time_limit=300,
)
def crawl_and_download_opportunity(self, opportunity_id: str) -> Dict[str, Any]:
    """Download documents for a specific opportunity."""
    logger.info("Downloading documents for opportunity %s", opportunity_id)
    try:
        from backend.services.crawler_service import CrawlerService
        service = CrawlerService()
        results = run_async(service.download_documents_for_opportunity(opportunity_id))

        if results:
            # Trigger document processing
            process_opportunity_documents.apply_async(
                args=[opportunity_id], queue="processing"
            )

        return {"status": "success", "documents_downloaded": len(results)}
    except Exception as exc:
        logger.error("crawl_and_download failed for %s: %s", opportunity_id, exc)
        raise self.retry(exc=exc)


@celery_app.task(
    name="backend.tasks.crawler_tasks.mark_expired_opportunities",
    soft_time_limit=300,
)
def mark_expired_opportunities() -> Dict[str, Any]:
    """Mark opportunities whose submission deadlines have passed as EXPIRED."""
    logger.info("Marking expired opportunities...")

    async def _mark_expired():
        from sqlalchemy import update
        from backend.database.session import AsyncSessionFactory
        from backend.models.rfp import RFPOpportunity, OpportunityStatus

        async with AsyncSessionFactory() as db:
            now = datetime.now(timezone.utc)
            stmt = (
                update(RFPOpportunity)
                .where(
                    RFPOpportunity.submission_deadline < now,
                    RFPOpportunity.status == OpportunityStatus.ACTIVE,
                )
                .values(status=OpportunityStatus.EXPIRED)
            )
            result = await db.execute(stmt)
            await db.commit()
            return result.rowcount

    count = run_async(_mark_expired())
    logger.info("Marked %d opportunities as expired", count)
    return {"expired_count": count}


# Re-export for use in processing tasks
from backend.tasks.processing_tasks import process_opportunity_documents  # noqa: E402
