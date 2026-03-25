"""
Search API routes — Elasticsearch full-text search for RFP opportunities.
"""

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Query

from backend.search.elasticsearch_service import ElasticsearchService

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/search", summary="Full-text search RFP opportunities")
async def search_rfps(
    q: str = Query(default="", description="Search query"),
    domain: Optional[str] = Query(default=None, description="Filter by domain"),
    agency: Optional[str] = Query(default=None, description="Filter by agency"),
    status: Optional[str] = Query(default=None, description="Filter by status"),
    procurement_type: Optional[str] = Query(default=None, description="Filter by type"),
    source: Optional[str] = Query(default=None, description="Filter by source"),
    min_score: Optional[float] = Query(default=None, ge=0, le=10),
    deadline_from: Optional[datetime] = Query(default=None, description="Deadline from (ISO date)"),
    deadline_to: Optional[datetime] = Query(default=None, description="Deadline to (ISO date)"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
):
    """
    Full-text search with Elasticsearch.
    Supports multi-field queries, filters, faceted aggregations, and pagination.

    Example: ?q=AI contracts Department of Energy&domain=AI&status=ACTIVE
    """
    es = ElasticsearchService()
    results = await es.search(
        query=q,
        domain=domain,
        agency=agency,
        status=status,
        procurement_type=procurement_type,
        source=source,
        min_score=min_score,
        deadline_from=deadline_from,
        deadline_to=deadline_to,
        page=page,
        size=size,
    )
    return results
