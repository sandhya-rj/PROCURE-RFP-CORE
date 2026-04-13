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

from backend.core.config import settings
from backend.core.exceptions import RFPNotFoundException
from backend.database.session import get_db_session
from backend.models.company import CompanyProfile, DecisionFeedback, OpportunityContact
from backend.models.rfp import (
    ContractDomain, CrawlSource, OpportunityStatus,
    ProcurementType, RFPOpportunity,
)
from backend.models.proposal import ProposalDraft
from backend.schemas.rfp_schemas import (
    AnalyzeRFPRequest,
    DemoAnalyzeUrlRequest,
    DemoAnalyzeUrlResponse,
    DecisionFeedbackUpdateRequest,
    DecisionFeedbackUpdateResponse,
    GenerateProposalRequest,
    PaginatedRFPResponse,
    PrioritizeRFPsRequest,
    PrioritizeRFPsResponse,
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


async def _index_vectors_sync(opportunity_id: UUID, db: AsyncSession) -> int:
    """Index analysis chunks in Chroma synchronously for deterministic demo flow."""
    from backend.agents.vector_store import VectorStoreService
    from backend.models.analysis import AnalysisChunk

    stmt = select(AnalysisChunk).where(AnalysisChunk.opportunity_id == opportunity_id)
    result = await db.execute(stmt)
    chunks = result.scalars().all()

    if not chunks:
        return 0

    vs = VectorStoreService()
    payload = [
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
        if c.chroma_id and c.content
    ]
    return vs.add_chunks(payload)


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


@router.post(
    "/demo/analyze-url",
    response_model=DemoAnalyzeUrlResponse,
    summary="Demo path: ingest and analyze one RFP URL end-to-end",
)
async def demo_analyze_url(
    request: DemoAnalyzeUrlRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Deterministic end-to-end path for demo validation:
    fetch URL -> create opportunity -> extract/chunk -> index vectors -> analyze -> return decision output.
    """
    if not settings.DEBUG:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Endpoint is disabled in production runtime",
        )

    from backend.services.crawler_service import CrawlerService
    from backend.services.contact_extraction_service import ContactExtractionService
    from backend.services.company_profile_service import CompanyProfileService
    from backend.services.decision_engine_service import BidDecisionEngine
    from backend.services.document_service import DocumentProcessingService
    from backend.services.feedback_service import FeedbackService
    from backend.services.intelligence_service import ContractIntelligenceEngine
    from backend.services.prioritization_service import PrioritizationService

    crawler = CrawlerService()
    ingest_result = await crawler.ingest_single_url_opportunity(
        rfp_url=request.rfp_url,
        title=request.title,
        agency=request.agency,
        description=request.description,
    )

    rfp_id = UUID(ingest_result["opportunity_id"])

    doc_service = DocumentProcessingService()
    processing_result = await doc_service.process_opportunity_documents(rfp_id)

    indexed_chunks = await _index_vectors_sync(rfp_id, db)

    engine = ContractIntelligenceEngine()
    score_result = await engine.score_opportunity(rfp_id, force_reanalysis=True)

    stmt = (
        select(RFPOpportunity)
        .options(
            selectinload(RFPOpportunity.analysis),
            selectinload(RFPOpportunity.documents),
        )
        .where(RFPOpportunity.id == rfp_id)
    )
    result = await db.execute(stmt)
    opp = result.scalar_one_or_none()

    if not opp or not opp.analysis:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Analysis did not produce persisted results",
        )

    # Deterministic contact extraction from raw document text, then merge with existing fields.
    doc_text = "\n\n".join((d.raw_text or "") for d in (opp.documents or []))[:120000]
    extracted_contacts = ContactExtractionService.extract_from_text(doc_text)
    await ContactExtractionService.merge_and_persist(db, opp.id, extracted_contacts)
    await db.commit()

    # Build/refresh company profile and vector representation.
    company_domain = request.company_domain or "example.com"
    company_service = CompanyProfileService()
    profile_record = await company_service.build_profile_from_domain(company_domain, db)
    profile_dict = profile_record.profile_json or company_service.build_fallback_profile(
        domain=company_domain,
        services=settings.company_services_list,
        clearances=settings.company_clearances_list,
    )
    profile_dict["size_tier"] = request.company_size_tier
    await db.commit()

    # Deterministic matching + decision.
    decision_engine = BidDecisionEngine()
    decision_payload = decision_engine.evaluate(
        rfp={
            "estimated_value": opp.estimated_value,
            "submission_deadline": opp.submission_deadline,
            "state": opp.state,
            "place_of_performance": opp.place_of_performance,
            "procurement_type": opp.procurement_type.value if opp.procurement_type else None,
            "agency": opp.agency,
            "domain": opp.domain.value if opp.domain else None,
        },
        analysis={
            "technical_requirements": opp.analysis.technical_requirements or [],
            "compliance_standards": opp.analysis.compliance_standards or [],
            "contract_summary": opp.analysis.contract_summary or "",
            "deliverables": opp.analysis.deliverables or [],
        },
        company_profile=profile_dict,
        document_char_count=len(doc_text),
        deliverable_count=len(opp.analysis.deliverables or []),
    )

    prioritized = PrioritizationService().rank([
        {
            "rfp_id": str(opp.id),
            "title": opp.title,
            "agency": opp.agency,
            "domain": opp.domain.value if opp.domain else None,
            "company_industries": profile_dict.get("industry_focus") or profile_dict.get("industries") or [],
            **decision_payload,
        }
    ])
    top_priority = (prioritized.get("top_opportunities") or [{}])[0]

    # Persist final decision into analysis raw payload for auditability.
    raw_payload = dict(opp.analysis.raw_analysis_json or {})
    raw_payload["decision_engine"] = decision_payload
    raw_payload["company_profile_domain"] = profile_dict.get("domain")
    opp.analysis.raw_analysis_json = raw_payload

    feedback = await FeedbackService.store_prediction(
        db=db,
        opportunity_id=opp.id,
        company_domain=profile_dict.get("domain"),
        decision=decision_payload.get("decision", "NO_BID"),
        confidence=float(decision_payload.get("confidence", 0.0)),
        win_probability=float(decision_payload.get("win_probability", 0.0)),
        match_score=float(decision_payload.get("match_score", 0.0)),
    )
    await db.commit()

    contact_stmt = select(OpportunityContact).where(OpportunityContact.opportunity_id == opp.id)
    contact_result = await db.execute(contact_stmt)
    contact = contact_result.scalar_one_or_none()

    recommendation = top_priority.get("recommendation") or opp.analysis.recommendation or "No recommendation"
    bid_decision = decision_payload.get("decision", "NO_BID")

    profile_stmt = select(CompanyProfile).where(CompanyProfile.domain == profile_dict.get("domain"))
    profile_result = await db.execute(profile_stmt)
    profile = profile_result.scalar_one_or_none()

    return DemoAnalyzeUrlResponse(
        rfp_id=opp.id,
        source_url=request.rfp_url,
        summary=opp.analysis.contract_summary or opp.description or "Summary unavailable",
        key_requirements=opp.analysis.technical_requirements or [],
        organization_name=contact.organization_name if contact else extracted_contacts.get("organization_name"),
        contacts={
            "name": (contact.contact_name if contact else opp.primary_contact_name) or opp.primary_contact_name,
            "email": ((contact.emails[0] if (contact and contact.emails) else None) or opp.primary_contact_email),
            "phone": ((contact.phone_numbers[0] if (contact and contact.phone_numbers) else None) or opp.primary_contact_phone),
        },
        recommendation=recommendation,
        bid_decision=bid_decision,
        relevance_score=opp.analysis.overall_relevance_score,
        match_score=decision_payload.get("match_score", 0.0),
        win_probability=decision_payload.get("win_probability", 0.0),
        effort_score=decision_payload.get("effort_score", 0.0),
        effort_hours=decision_payload.get("effort_hours", "40-80"),
        complexity_level=decision_payload.get("complexity_level", "medium"),
        roi_score=decision_payload.get("roi_score", 0.0),
        priority_rank=top_priority.get("priority_rank", 1),
        win_probability_reasoning=decision_payload.get("win_probability_reasoning", []),
        hard_blockers=decision_payload.get("hard_blockers", []),
        soft_blockers=decision_payload.get("soft_blockers", []),
        estimated_effort=decision_payload.get("estimated_effort", {}),
        strategy=decision_payload.get("strategy", ""),
        rejection_reasons=decision_payload.get("reasons", []),
        feedback_id=feedback.id,
        decision_engine=decision_payload,
        company_profile={
            "domain": profile.domain if profile else profile_dict.get("domain"),
            "homepage_url": profile.homepage_url if profile else profile_dict.get("homepage_url"),
            "services": profile.services if profile else profile_dict.get("services", []),
            "industries": profile.industries if profile else profile_dict.get("industries", []),
            "capabilities": profile.capabilities if profile else profile_dict.get("capabilities", []),
            "certifications": profile.certifications if profile else profile_dict.get("certifications", []),
            "technical_stack": profile.technical_stack if profile else profile_dict.get("technical_stack", []),
            "industry_focus": profile.industry_focus if profile else profile_dict.get("industry_focus", []),
            "operating_regions": profile.operating_regions if profile else profile_dict.get("operating_regions", []),
            "accepted_contract_types": profile.accepted_contract_types if profile else profile_dict.get("accepted_contract_types", []),
            "security_clearances": profile.security_clearances if profile else profile_dict.get("security_clearances", []),
            "size_tier": profile.size_tier if profile else profile_dict.get("size_tier", request.company_size_tier),
            "project_capacity_usd": profile.project_capacity_usd if profile else profile_dict.get("project_capacity_usd"),
            "vector_ref": profile.vector_ref if profile else None,
        },
        processing_stats={
            "documents_processed": processing_result.get("documents_processed", 0),
            "chunks_created": processing_result.get("chunks", 0),
            "chunks_indexed": indexed_chunks,
            "scoring_recommendation": score_result.get("recommendation"),
            "contact_confidence": (contact.extraction_confidence if contact else extracted_contacts.get("confidence", "low")),
        },
    )


@router.post(
    "/prioritize",
    response_model=PrioritizeRFPsResponse,
    summary="Prioritize multiple RFPs using deterministic effort, ROI, and blocker logic",
)
async def prioritize_rfps(
    request: PrioritizeRFPsRequest,
    db: AsyncSession = Depends(get_db_session),
):
    from backend.services.company_profile_service import CompanyProfileService
    from backend.services.decision_engine_service import BidDecisionEngine
    from backend.services.prioritization_service import PrioritizationService

    company_domain = request.company_domain or "example.com"
    company_service = CompanyProfileService()
    profile_record = await company_service.build_profile_from_domain(company_domain, db)
    company_profile = profile_record.profile_json or company_service.build_fallback_profile(
        domain=company_domain,
        services=settings.company_services_list,
        clearances=settings.company_clearances_list,
    )
    company_profile["size_tier"] = request.company_size_tier

    stmt = (
        select(RFPOpportunity)
        .options(
            selectinload(RFPOpportunity.analysis),
            selectinload(RFPOpportunity.documents),
        )
        .where(RFPOpportunity.id.in_(request.rfp_ids))
    )
    result = await db.execute(stmt)
    opportunities = result.scalars().all()

    if not opportunities:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No matching RFP opportunities found")

    feedback_stmt = (
        select(
            DecisionFeedback.actual_outcome,
            RFPOpportunity.agency,
            RFPOpportunity.domain,
        )
        .join(RFPOpportunity, RFPOpportunity.id == DecisionFeedback.opportunity_id)
        .where(DecisionFeedback.actual_outcome.in_(["WIN", "LOSS"]))
    )
    feedback_result = await db.execute(feedback_stmt)
    feedback_rows = feedback_result.all()

    agency_stats: dict[str, dict[str, int]] = {}
    domain_stats: dict[str, dict[str, int]] = {}

    for actual_outcome, agency, domain in feedback_rows:
        agency_key = (agency or "").strip().lower()
        domain_key = (domain.value if domain else "").strip().lower()

        if agency_key:
            agency_stats.setdefault(agency_key, {"wins": 0, "total": 0})
            agency_stats[agency_key]["total"] += 1
            if actual_outcome == "WIN":
                agency_stats[agency_key]["wins"] += 1

        if domain_key:
            domain_stats.setdefault(domain_key, {"wins": 0, "total": 0})
            domain_stats[domain_key]["total"] += 1
            if actual_outcome == "WIN":
                domain_stats[domain_key]["wins"] += 1

    engine = BidDecisionEngine()
    scored: List[dict] = []

    for opp in opportunities:
        if not opp.analysis:
            continue

        doc_text = "\n\n".join((d.raw_text or "") for d in (opp.documents or []))[:120000]
        decision = engine.evaluate(
            rfp={
                "estimated_value": opp.estimated_value,
                "submission_deadline": opp.submission_deadline,
                "state": opp.state,
                "place_of_performance": opp.place_of_performance,
                "procurement_type": opp.procurement_type.value if opp.procurement_type else None,
                "agency": opp.agency,
                "domain": opp.domain.value if opp.domain else None,
            },
            analysis={
                "technical_requirements": opp.analysis.technical_requirements or [],
                "compliance_standards": opp.analysis.compliance_standards or [],
                "contract_summary": opp.analysis.contract_summary or "",
                "deliverables": opp.analysis.deliverables or [],
            },
            company_profile=company_profile,
            document_char_count=len(doc_text),
            deliverable_count=len(opp.analysis.deliverables or []),
        )

        scored.append(
            {
                "rfp_id": str(opp.id),
                "title": opp.title,
                "agency": opp.agency,
                "domain": opp.domain.value if opp.domain else None,
                "procurement_type": opp.procurement_type.value if opp.procurement_type else None,
                "contract_summary": opp.analysis.contract_summary or "",
                "company_industries": company_profile.get("industry_focus") or company_profile.get("industries") or [],
                "company_capabilities": company_profile.get("capabilities") or [],
                "company_certifications": company_profile.get("certifications") or [],
                "technical_requirements": opp.analysis.technical_requirements or [],
                "compliance_standards": opp.analysis.compliance_standards or [],
                "extraction_reliability": _compute_extraction_reliability(opp),
                "fallback_usage": _compute_fallback_usage(opp),
                "new_agency_entry": (opp.agency or "").strip().lower() not in agency_stats,
                "historical_win_rate": _compute_history_win_rate(
                    agency=(opp.agency or "").strip().lower(),
                    domain=(opp.domain.value if opp.domain else "").strip().lower(),
                    agency_stats=agency_stats,
                    domain_stats=domain_stats,
                ),
                "historical_sample_size": _compute_history_sample_size(
                    agency=(opp.agency or "").strip().lower(),
                    domain=(opp.domain.value if opp.domain else "").strip().lower(),
                    agency_stats=agency_stats,
                    domain_stats=domain_stats,
                ),
                **decision,
            }
        )

    if not scored:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="None of the selected opportunities have analysis results yet",
        )

    ranked = PrioritizationService().rank(
        scored,
        capacity=request.number_of_bids_team_can_handle,
        team={
            "engineers": request.number_of_engineers,
            "proposal_writers": request.number_of_proposal_writers,
            "compliance_specialists": request.number_of_compliance_specialists,
            "members": [
                {
                    "role": m.role,
                    "availability_hours_per_week": m.availability_hours_per_week,
                    "specializations": m.specializations,
                }
                for m in request.team_members
            ],
        },
        planning_horizon_weeks=request.planning_horizon_weeks,
    )

    top_opportunities = [
        {
            "rfp_id": item.get("rfp_id"),
            "title": item.get("title"),
            "agency": item.get("agency"),
            "decision": item.get("decision"),
            "win_probability": item.get("win_probability"),
            "effort_hours": item.get("effort_hours"),
            "roi_score": item.get("roi_score"),
            "strategic_score": item.get("strategic_score"),
            "priority_rank": item.get("priority_rank"),
            "focus": item.get("focus", False),
            "why_selected": item.get("why_selected", []),
            "why_not_others": item.get("why_not_others", []),
            "next_steps": item.get("next_steps", []),
            "compliance_steps": item.get("compliance_steps", []),
            "proposal_sections": item.get("proposal_sections", []),
            "agency_interaction_steps": item.get("agency_interaction_steps", []),
            "estimated_timeline": item.get("estimated_timeline", "2-4 weeks"),
            "team_required": item.get("team_required", {}),
            "timeline_weeks": item.get("timeline_weeks", {"start_week": 1, "end_week": 2}),
            "extraction_reliability": item.get("extraction_reliability", 0.7),
            "fallback_usage": item.get("fallback_usage", 0.0),
            "confidence": item.get("confidence", 0.0),
            "recommendation": item.get("recommendation"),
            "match_score": item.get("match_score"),
            "priority_score": item.get("priority_score"),
            "risk_level": item.get("risk_level"),
            "hard_blockers": item.get("hard_blockers", []),
            "soft_blockers": item.get("soft_blockers", []),
        }
        for item in ranked.get("top_opportunities", [])
    ]

    focus_list = [
        {
            "rfp_id": item.get("rfp_id"),
            "title": item.get("title"),
            "priority_rank": item.get("priority_rank"),
            "recommendation": item.get("recommendation"),
        }
        for item in ranked.get("recommended_focus_list", [])
    ]

    return PrioritizeRFPsResponse(
        total=ranked.get("total", 0),
        capacity=ranked.get("capacity", request.number_of_bids_team_can_handle),
        focus_mode_recommendation=ranked.get("focus_mode_recommendation", "FOCUS ON THESE - IGNORE OTHERS"),
        ignored_count=ranked.get("ignored_count", 0),
        portfolio_feasibility=ranked.get("portfolio_feasibility", {}),
        conflict_report=ranked.get("conflict_report", {}),
        adjusted_feasible_portfolio=ranked.get("adjusted_feasible_portfolio", []),
        top_opportunities=top_opportunities,
        recommended_focus_list=focus_list,
    )


def _compute_history_win_rate(
    agency: str,
    domain: str,
    agency_stats: dict[str, dict[str, int]],
    domain_stats: dict[str, dict[str, int]],
) -> float | None:
    agency_data = agency_stats.get(agency)
    domain_data = domain_stats.get(domain)

    weighted_wins = 0.0
    weighted_total = 0.0

    if agency_data and agency_data["total"] > 0:
        weighted_wins += agency_data["wins"] * 0.6
        weighted_total += agency_data["total"] * 0.6
    if domain_data and domain_data["total"] > 0:
        weighted_wins += domain_data["wins"] * 0.4
        weighted_total += domain_data["total"] * 0.4

    if weighted_total <= 0:
        return None
    return weighted_wins / weighted_total


def _compute_history_sample_size(
    agency: str,
    domain: str,
    agency_stats: dict[str, dict[str, int]],
    domain_stats: dict[str, dict[str, int]],
) -> int:
    agency_total = agency_stats.get(agency, {}).get("total", 0)
    domain_total = domain_stats.get(domain, {}).get("total", 0)
    return int(agency_total + domain_total)


def _compute_extraction_reliability(opp: RFPOpportunity) -> float:
    docs = opp.documents or []
    if not docs:
        return 0.25

    total = len(docs)
    extracted = sum(1 for d in docs if d.text_extracted)
    chunked = sum(1 for d in docs if (d.chunk_count or 0) > 0)
    ratio = ((extracted / total) * 0.6) + ((chunked / total) * 0.4)
    return max(0.0, min(1.0, ratio))


def _compute_fallback_usage(opp: RFPOpportunity) -> float:
    raw = (opp.analysis.raw_analysis_json or {}) if opp.analysis else {}
    reliability = raw.get("reliability", {}) if isinstance(raw, dict) else {}
    used = [
        1.0 if reliability.get("llm_fallback_used") else 0.0,
        1.0 if reliability.get("vector_fallback_used") else 0.0,
        1.0 if reliability.get("document_fallback_used") else 0.0,
    ]
    return sum(used) / len(used)


@router.post(
    "/decision-feedback/outcome",
    response_model=DecisionFeedbackUpdateResponse,
    summary="Record actual bid outcome for decision feedback loop",
)
async def update_decision_feedback_outcome(
    request: DecisionFeedbackUpdateRequest,
    db: AsyncSession = Depends(get_db_session),
):
    from backend.services.feedback_service import FeedbackService

    try:
        feedback = await FeedbackService.record_outcome(
            db=db,
            feedback_id=request.feedback_id,
            actual_outcome=request.actual_outcome,
            outcome_notes=request.outcome_notes,
        )
        await db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    return DecisionFeedbackUpdateResponse(
        feedback_id=feedback.id,
        actual_outcome=feedback.actual_outcome or "UNKNOWN",
        prediction_delta=feedback.prediction_delta,
        outcome_notes=feedback.outcome_notes,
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


