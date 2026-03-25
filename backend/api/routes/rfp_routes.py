"""
RFP opportunity CRUD and management API routes.
"""

import logging
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.core.exceptions import RFPNotFoundException
from backend.database.session import get_db_session
from backend.models.rfp import (
    ContractDomain, CrawlSource, OpportunityStatus,
    ProcurementType, RFPOpportunity,
)
from backend.models.proposal import ProposalDraft
from backend.schemas.rfp_schemas import (
    AnalyzeRFPRequest,
    GenerateProposalRequest,
    PaginatedRFPResponse,
    RecommendationsResponse,
    RFPOpportunityCreate,
    RFPOpportunityResponse,
    RFPOpportunitySummary,
    RFPOpportunityUpdate,
    TaskResponse,
)
from backend.schemas.proposal_schemas import ProposalDraftResponse

logger = logging.getLogger(__name__)
router = APIRouter()


# ─── GET /rfps ───────────────────────────────────────────────────────────────

@router.get("", response_model=PaginatedRFPResponse, summary="List all RFP opportunities")
async def list_rfps(
    page: int = Query(default=1, ge=1, description="Page number"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    status: Optional[OpportunityStatus] = Query(default=None),
    domain: Optional[ContractDomain] = Query(default=None),
    source: Optional[CrawlSource] = Query(default=None),
    procurement_type: Optional[ProcurementType] = Query(default=None),
    ai_analyzed: Optional[bool] = Query(default=None),
    min_score: Optional[float] = Query(default=None, ge=0, le=10),
    sort_by: str = Query(default="created_at", pattern="^(created_at|submission_deadline|relevance_score|estimated_value)$"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Paginated list of all RFP opportunities with filtering and sorting.
    """
    stmt = select(RFPOpportunity)
    count_stmt = select(func.count(RFPOpportunity.id))

    # Apply filters
    filters = []
    if status:
        filters.append(RFPOpportunity.status == status)
    if domain:
        filters.append(RFPOpportunity.domain == domain)
    if source:
        filters.append(RFPOpportunity.source == source)
    if procurement_type:
        filters.append(RFPOpportunity.procurement_type == procurement_type)
    if ai_analyzed is not None:
        filters.append(RFPOpportunity.ai_analyzed == ai_analyzed)
    if min_score is not None:
        filters.append(RFPOpportunity.relevance_score >= min_score)

    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    # Apply sorting
    sort_col = getattr(RFPOpportunity, sort_by, RFPOpportunity.created_at)
    if sort_order == "desc":
        stmt = stmt.order_by(desc(sort_col).nulls_last())
    else:
        stmt = stmt.order_by(sort_col.nulls_last())

    # Pagination
    offset = (page - 1) * size
    stmt = stmt.offset(offset).limit(size)

    # Execute
    total_result = await db.execute(count_stmt)
    total = total_result.scalar() or 0

    result = await db.execute(stmt)
    opportunities = result.scalars().all()

    import math
    return PaginatedRFPResponse(
        total=total,
        page=page,
        size=size,
        pages=math.ceil(total / size) if size else 1,
        items=[RFPOpportunitySummary.model_validate(o) for o in opportunities],
    )


# ─── GET /rfps/recommendations ───────────────────────────────────────────────

@router.get(
    "/recommendations",
    response_model=RecommendationsResponse,
    summary="Get top AI-scored recommendations",
)
async def get_recommendations(
    limit: int = Query(default=20, ge=1, le=100),
    min_score: float = Query(default=7.0, ge=0, le=10),
    domain: Optional[ContractDomain] = Query(default=None),
    db: AsyncSession = Depends(get_db_session),
):
    """Return top-scoring opportunities recommended for bidding."""
    from datetime import datetime, timezone

    stmt = (
        select(RFPOpportunity)
        .where(
            RFPOpportunity.status == OpportunityStatus.ACTIVE,
            RFPOpportunity.ai_analyzed == True,
            RFPOpportunity.relevance_score >= min_score,
        )
        .order_by(desc(RFPOpportunity.relevance_score))
        .limit(limit)
    )
    if domain:
        stmt = stmt.where(RFPOpportunity.domain == domain)

    result = await db.execute(stmt)
    opps = result.scalars().all()

    return RecommendationsResponse(
        total=len(opps),
        items=[RFPOpportunitySummary.model_validate(o) for o in opps],
        generated_at=datetime.now(timezone.utc),
    )


# ─── GET /rfps/{id} ──────────────────────────────────────────────────────────

@router.get("/{rfp_id}", response_model=RFPOpportunityResponse, summary="Get RFP details")
async def get_rfp(
    rfp_id: UUID,
    db: AsyncSession = Depends(get_db_session),
):
    """Get full details of a single RFP opportunity including documents and analysis."""
    stmt = (
        select(RFPOpportunity)
        .options(
            selectinload(RFPOpportunity.documents),
            selectinload(RFPOpportunity.analysis),
        )
        .where(RFPOpportunity.id == rfp_id)
    )
    result = await db.execute(stmt)
    opp = result.scalar_one_or_none()

    if not opp:
        raise RFPNotFoundException(
            f"RFP with id {rfp_id} not found",
            {"id": str(rfp_id)},
        )

    return RFPOpportunityResponse.model_validate(opp)


# ─── PATCH /rfps/{id} ────────────────────────────────────────────────────────

@router.patch("/{rfp_id}", response_model=RFPOpportunityResponse, summary="Update RFP record")
async def update_rfp(
    rfp_id: UUID,
    update_data: RFPOpportunityUpdate,
    db: AsyncSession = Depends(get_db_session),
):
    """Partially update an RFP opportunity record."""
    stmt = select(RFPOpportunity).where(RFPOpportunity.id == rfp_id)
    result = await db.execute(stmt)
    opp = result.scalar_one_or_none()

    if not opp:
        raise RFPNotFoundException(f"RFP {rfp_id} not found")

    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(opp, field, value)

    await db.commit()
    await db.refresh(opp)
    return RFPOpportunityResponse.model_validate(opp)


# ─── POST /rfps/analyze ──────────────────────────────────────────────────────

@router.post("/analyze", response_model=TaskResponse, summary="Trigger AI analysis for an RFP")
async def analyze_rfp(
    request: AnalyzeRFPRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Trigger asynchronous AI analysis and scoring for an RFP.
    Returns a Celery task ID for status polling.
    """
    # Verify opportunity exists
    stmt = select(RFPOpportunity.id).where(RFPOpportunity.id == request.rfp_id)
    result = await db.execute(stmt)
    if not result.scalar_one_or_none():
        raise RFPNotFoundException(f"RFP {request.rfp_id} not found")

    from backend.tasks.analysis_tasks import analyze_opportunity
    task = analyze_opportunity.apply_async(
        args=[str(request.rfp_id), request.force_reanalysis],
        queue="ai",
    )

    logger.info("Analysis task queued — rfp_id=%s task_id=%s", request.rfp_id, task.id)

    return TaskResponse(
        task_id=task.id,
        status="queued",
        message=f"AI analysis queued for opportunity {request.rfp_id}",
    )


# ─── POST /rfps/generate-proposal ────────────────────────────────────────────

@router.post("/generate-proposal", response_model=TaskResponse, summary="Generate proposal draft")
async def generate_proposal(
    request: GenerateProposalRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Trigger asynchronous AI proposal generation for a high-relevance opportunity.
    """
    stmt = select(RFPOpportunity).where(RFPOpportunity.id == request.rfp_id)
    result = await db.execute(stmt)
    opp = result.scalar_one_or_none()

    if not opp:
        raise RFPNotFoundException(f"RFP {request.rfp_id} not found")

    if not opp.ai_analyzed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="RFP must be analyzed before generating a proposal. Run /analyze first.",
        )

    from backend.tasks.analysis_tasks import generate_proposal_task
    task = generate_proposal_task.apply_async(
        args=[str(request.rfp_id)],
        kwargs={
            "include_cost_template": request.include_cost_template,
            "include_timeline": request.include_timeline,
            "company_strengths": request.company_strengths,
        },
        queue="ai",
    )

    return TaskResponse(
        task_id=task.id,
        status="queued",
        message=f"Proposal generation queued for opportunity {request.rfp_id}",
    )


# ─── GET /rfps/{id}/proposals ────────────────────────────────────────────────

@router.get("/{rfp_id}/proposals", response_model=List[ProposalDraftResponse], summary="Get proposals for an RFP")
async def get_rfp_proposals(
    rfp_id: UUID,
    db: AsyncSession = Depends(get_db_session),
):
    """Get all generated proposal drafts for an RFP."""
    stmt = select(ProposalDraft).where(ProposalDraft.opportunity_id == rfp_id).order_by(
        desc(ProposalDraft.created_at)
    )
    result = await db.execute(stmt)
    proposals = result.scalars().all()
    return [ProposalDraftResponse.model_validate(p) for p in proposals]


# ─── POST /rfps (manual create) ──────────────────────────────────────────────

@router.post("", response_model=RFPOpportunityResponse, status_code=status.HTTP_201_CREATED, summary="Manually create RFP")
async def create_rfp(
    rfp_data: RFPOpportunityCreate,
    db: AsyncSession = Depends(get_db_session),
):
    """Manually create an RFP opportunity record."""
    new_opp = RFPOpportunity(**rfp_data.model_dump())
    db.add(new_opp)
    await db.commit()
    await db.refresh(new_opp)
    logger.info("Manual RFP created: %s", new_opp.opportunity_id)
    return RFPOpportunityResponse.model_validate(new_opp)
