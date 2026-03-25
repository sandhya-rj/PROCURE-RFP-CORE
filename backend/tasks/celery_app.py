"""
Celery application configuration with Redis broker and beat scheduler.
All async background tasks are defined here.
"""

import logging
from celery import Celery
from celery.schedules import crontab
from kombu import Exchange, Queue

from backend.core.config import settings

logger = logging.getLogger(__name__)

# ─── Celery App ──────────────────────────────────────────────────────────────

celery_app = Celery(
    "govprocure",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "backend.tasks.crawler_tasks",
        "backend.tasks.processing_tasks",
        "backend.tasks.analysis_tasks",
        "backend.tasks.search_tasks",
    ],
)

# ─── Configuration ────────────────────────────────────────────────────────────

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    result_expires=86400,          # Results expire after 24 hours
    task_track_started=True,
    task_acks_late=True,           # Ack only after task completes
    worker_prefetch_multiplier=1,  # One task at a time per worker
    task_max_retries=3,
    task_default_retry_delay=60,   # 60 seconds between retries
    broker_connection_retry_on_startup=True,

    # Task routing to specific queues
    task_queues=(
        Queue("default",    Exchange("default"),    routing_key="default"),
        Queue("crawler",    Exchange("crawler"),    routing_key="crawler"),
        Queue("processing", Exchange("processing"), routing_key="processing"),
        Queue("ai",         Exchange("ai"),         routing_key="ai"),
        Queue("search",     Exchange("search"),     routing_key="search"),
    ),
    task_default_queue="default",
    task_routes={
        "backend.tasks.crawler_tasks.*":    {"queue": "crawler"},
        "backend.tasks.processing_tasks.*": {"queue": "processing"},
        "backend.tasks.analysis_tasks.*":   {"queue": "ai"},
        "backend.tasks.search_tasks.*":     {"queue": "search"},
    },
)

# ─── Beat Schedule (Periodic Tasks) ─────────────────────────────────────────

celery_app.conf.beat_schedule = {
    # Run all crawlers every 6 hours
    "crawl-all-portals": {
        "task": "backend.tasks.crawler_tasks.run_all_crawlers",
        "schedule": crontab(minute=0, hour="*/6"),
        "options": {"queue": "crawler"},
    },
    # Run SAM.gov crawler hourly (highest priority source)
    "crawl-sam-gov-hourly": {
        "task": "backend.tasks.crawler_tasks.run_sam_gov_crawler",
        "schedule": crontab(minute=15),
        "options": {"queue": "crawler"},
    },
    # Process newly downloaded documents every 30 minutes
    "process-pending-documents": {
        "task": "backend.tasks.processing_tasks.process_all_pending_documents",
        "schedule": crontab(minute="*/30"),
        "options": {"queue": "processing"},
    },
    # Analyze unanalyzed opportunities every hour
    "analyze-pending-opportunities": {
        "task": "backend.tasks.analysis_tasks.analyze_all_pending_opportunities",
        "schedule": crontab(minute=45),
        "options": {"queue": "ai"},
    },
    # Sync Elasticsearch index every 2 hours
    "sync-elasticsearch-index": {
        "task": "backend.tasks.search_tasks.sync_elasticsearch_index",
        "schedule": crontab(minute=0, hour="*/2"),
        "options": {"queue": "search"},
    },
    # Mark expired opportunities daily at midnight
    "mark-expired-opportunities": {
        "task": "backend.tasks.crawler_tasks.mark_expired_opportunities",
        "schedule": crontab(minute=0, hour=0),
        "options": {"queue": "crawler"},
    },
}
