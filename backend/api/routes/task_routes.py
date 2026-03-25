"""
Task management API routes — status polling and manual task triggering.
"""

import logging
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, status

from backend.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/{task_id}", summary="Get task status")
async def get_task_status(task_id: str) -> Dict[str, Any]:
    """Poll the status of a Celery task by task ID."""
    task = celery_app.AsyncResult(task_id)

    result_data = {
        "task_id": task_id,
        "status": task.state,
    }

    if task.state == "PENDING":
        result_data["message"] = "Task is waiting to be executed"
    elif task.state == "STARTED":
        result_data["message"] = "Task is currently running"
        result_data["info"] = task.info
    elif task.state == "SUCCESS":
        result_data["message"] = "Task completed successfully"
        result_data["result"] = task.result
    elif task.state == "FAILURE":
        result_data["message"] = "Task failed"
        result_data["error"] = str(task.info)
    elif task.state == "RETRY":
        result_data["message"] = "Task is being retried"
    elif task.state == "REVOKED":
        result_data["message"] = "Task was revoked"

    return result_data


@router.delete("/{task_id}", summary="Cancel a task")
async def cancel_task(task_id: str) -> Dict[str, Any]:
    """Cancel a pending or running Celery task."""
    celery_app.control.revoke(task_id, terminate=True)
    return {"task_id": task_id, "message": "Task revoke request sent"}


@router.post("/trigger/crawl-all", summary="Trigger all crawlers")
async def trigger_crawl_all() -> Dict[str, Any]:
    """Manually trigger all procurement portal crawlers."""
    from backend.tasks.crawler_tasks import run_all_crawlers
    task = run_all_crawlers.apply_async(queue="crawler")
    return {"task_id": task.id, "status": "queued", "message": "All crawlers triggered"}


@router.post("/trigger/crawl-sam", summary="Trigger SAM.gov crawler")
async def trigger_sam_crawl() -> Dict[str, Any]:
    """Manually trigger the SAM.gov crawler."""
    from backend.tasks.crawler_tasks import run_sam_gov_crawler
    task = run_sam_gov_crawler.apply_async(queue="crawler")
    return {"task_id": task.id, "status": "queued", "message": "SAM.gov crawler triggered"}


@router.post("/trigger/process-documents", summary="Process all pending documents")
async def trigger_process_documents() -> Dict[str, Any]:
    """Manually trigger document processing for all pending opportunities."""
    from backend.tasks.processing_tasks import process_all_pending_documents
    task = process_all_pending_documents.apply_async(queue="processing")
    return {"task_id": task.id, "status": "queued", "message": "Document processing triggered"}


@router.post("/trigger/analyze-all", summary="Analyze all pending opportunities")
async def trigger_analyze_all() -> Dict[str, Any]:
    """Manually trigger AI analysis for all un-analyzed opportunities."""
    from backend.tasks.analysis_tasks import analyze_all_pending_opportunities
    task = analyze_all_pending_opportunities.apply_async(queue="ai")
    return {"task_id": task.id, "status": "queued", "message": "Analysis triggered for all pending"}


@router.post("/trigger/sync-elasticsearch", summary="Sync Elasticsearch index")
async def trigger_es_sync() -> Dict[str, Any]:
    """Manually trigger Elasticsearch index sync."""
    from backend.tasks.search_tasks import sync_elasticsearch_index
    task = sync_elasticsearch_index.apply_async(queue="search")
    return {"task_id": task.id, "status": "queued", "message": "Elasticsearch sync triggered"}
