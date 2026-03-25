"""
System health and status routes.
"""

import logging
import platform
import time
from datetime import datetime, timezone

from fastapi import APIRouter

from backend.core.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()

_start_time = time.time()


@router.get("/health", summary="Health check")
async def health_check():
    """Basic health check endpoint."""
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "uptime_seconds": round(time.time() - _start_time, 1),
    }


@router.get("/health/full", summary="Full system health check")
async def full_health_check():
    """Comprehensive system health check — checks all services."""
    checks = {}
    overall = "healthy"

    # Database
    try:
        from backend.database.session import get_engine
        from sqlalchemy import text
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = {"status": "healthy", "type": "PostgreSQL"}
    except Exception as e:
        checks["database"] = {"status": "unhealthy", "error": str(e)}
        overall = "degraded"

    # Elasticsearch
    try:
        from backend.search.elasticsearch_service import ElasticsearchService
        es = ElasticsearchService()
        es_health = await es.health_check()
        checks["elasticsearch"] = es_health
        if es_health.get("status") not in ("green", "yellow"):
            overall = "degraded"
    except Exception as e:
        checks["elasticsearch"] = {"status": "unhealthy", "error": str(e)}
        overall = "degraded"

    # ChromaDB
    try:
        from backend.agents.vector_store import VectorStoreService
        vs = VectorStoreService()
        chroma_health = vs.health_check()
        checks["chromadb"] = chroma_health
        if chroma_health.get("status") != "healthy":
            overall = "degraded"
    except Exception as e:
        checks["chromadb"] = {"status": "unhealthy", "error": str(e)}
        overall = "degraded"

    # Redis / Celery
    try:
        from backend.tasks.celery_app import celery_app
        inspect = celery_app.control.inspect(timeout=2.0)
        ping = inspect.ping()
        worker_count = len(ping) if ping else 0
        checks["celery"] = {
            "status": "healthy" if worker_count > 0 else "no_workers",
            "active_workers": worker_count,
        }
    except Exception as e:
        checks["celery"] = {"status": "unavailable", "error": str(e)}

    # Ollama
    try:
        from backend.agents.llm_provider import check_ollama_health
        checks["ollama"] = check_ollama_health()
        if checks["ollama"].get("status") != "healthy":
            overall = "degraded"
    except Exception as e:
        checks["ollama"] = {"status": "unavailable", "error": str(e)}

    return {
        "status": overall,
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "uptime_seconds": round(time.time() - _start_time, 1),
        "python_version": platform.python_version(),
        "services": checks,
    }


@router.get("/info", summary="Application information")
async def app_info():
    """Return application configuration info (non-sensitive)."""
    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "company": settings.COMPANY_NAME,
        "services": settings.company_services_list,
        "llm_model": settings.OLLAMA_MODEL,
        "debug": settings.DEBUG,
    }
