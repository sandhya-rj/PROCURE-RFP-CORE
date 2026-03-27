"""
Pydantic schemas for RFP opportunity API request/response.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


# ─── Enums (mirrored from models) ────────────────────────────────────────────

class ProcurementTypeEnum(str):
    RFP = "RFP"; RFQ = "RFQ"; RFI = "RFI"; IDIQ = "IDIQ"
    BPA = "BPA"; GRANT = "GRANT"; OTHER = "OTHER"


# ─── Analysis Schema ─────────────────────────────────────────────────────────

class RFPAnalysisResponse(BaseModel):
    id: UUID
    opportunity_id: UUID
    model_name: Optional[str] = None
    analysis_duration_seconds: Optional[float] = None
    contract_summary: Optional[str] = None
    technical_requirements: Optional[List[str]] = None
    compliance_standards: Optional[List[str]] = None
    evaluation_criteria: Optional[List[str]] = None
    deliverables: Optional[List[str]] = None
    key_dates: Optional[Dict[str, Any]] = None
    contract_domain: Optional[str] = None
    domain_confidence: Optional[float] = None
    service_alignment_score: Optional[float] = None
    compliance_score: Optional[float] = None
    value_score: Optional[float] = None
    deadline_score: Optional[float] = None
    overall_relevance_score: Optional[float] = None
    recommendation: Optional[str] = None
    scoring_rationale: Optional[str] = None
    key_strengths: Optional[List[str]] = None
    key_risks: Optional[List[str]] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ─── Document Schema ─────────────────────────────────────────────────────────

class RFPDocumentResponse(BaseModel):
    id: UUID
    opportunity_id: UUID
    filename: str
    original_url: Optional[str] = None
    local_path: Optional[str] = None
    file_size_bytes: Optional[int] = None
    mime_type: Optional[str] = None
    page_count: Optional[int] = None
    downloaded: bool = False
    text_extracted: bool = False
    chunk_count: Optional[int] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ─── RFP Summary (list view) ─────────────────────────────────────────────────

class RFPOpportunitySummary(BaseModel):
    id: UUID
    opportunity_id: str
    title: str
    agency: str
    sub_agency: Optional[str] = None
    source: str
    procurement_type: str
    status: str
    domain: Optional[str] = None
    published_date: Optional[datetime] = None
    submission_deadline: Optional[datetime] = None
    estimated_value: Optional[float] = None
    place_of_performance: Optional[str] = None
    state: Optional[str] = None
    naics_code: Optional[str] = None
    set_aside_code: Optional[str] = None
    relevance_score: Optional[float] = None
    recommendation: Optional[str] = None
    ai_analyzed: bool = False
    documents_downloaded: bool = False
    document_processed: bool = False
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ─── RFP Full Response ────────────────────────────────────────────────────────

class RFPOpportunityResponse(RFPOpportunitySummary):
    description: Optional[str] = None
    opportunity_url: Optional[str] = None
    document_urls: Optional[List[str]] = None
    primary_contact_name: Optional[str] = None
    primary_contact_email: Optional[str] = None
    primary_contact_phone: Optional[str] = None
    psc_code: Optional[str] = None
    contract_ceiling: Optional[float] = None
    award_date: Optional[datetime] = None
    indexed_in_es: bool = False
    indexed_in_chroma: bool = False
    last_crawled_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    # Nested relationships
    documents: List[RFPDocumentResponse] = []
    analysis: Optional[RFPAnalysisResponse] = None

    model_config = {"from_attributes": True}


# ─── Pagination ───────────────────────────────────────────────────────────────

class PaginatedRFPResponse(BaseModel):
    total: int
    page: int
    size: int
    pages: int
    items: List[RFPOpportunitySummary]


class RecommendationsResponse(BaseModel):
    total: int
    items: List[RFPOpportunitySummary]
    generated_at: datetime


# ─── Request Schemas ──────────────────────────────────────────────────────────

class RFPOpportunityCreate(BaseModel):
    opportunity_id: str
    title: str
    agency: str
    source: str = "manual"
    procurement_type: str = "RFP"
    description: Optional[str] = None
    sub_agency: Optional[str] = None
    published_date: Optional[datetime] = None
    submission_deadline: Optional[datetime] = None
    estimated_value: Optional[float] = None
    place_of_performance: Optional[str] = None
    state: Optional[str] = None
    naics_code: Optional[str] = None
    opportunity_url: Optional[str] = None
    document_urls: Optional[List[str]] = None
    set_aside_code: Optional[str] = None
    primary_contact_email: Optional[str] = None


class RFPOpportunityUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    domain: Optional[str] = None
    submission_deadline: Optional[datetime] = None
    estimated_value: Optional[float] = None
    relevance_score: Optional[float] = None
    recommendation: Optional[str] = None


class AnalyzeRFPRequest(BaseModel):
    rfp_id: UUID
    force_reanalysis: bool = False


class GenerateProposalRequest(BaseModel):
    rfp_id: UUID
    include_cost_template: bool = True
    include_timeline: bool = True
    company_strengths: Optional[List[str]] = None


class DemoAnalyzeUrlRequest(BaseModel):
    rfp_url: str = Field(..., description="Single RFP document or portal URL")
    title: Optional[str] = Field(default=None, description="Optional title override")
    agency: Optional[str] = Field(default=None, description="Optional agency override")
    description: Optional[str] = Field(default=None, description="Optional description override")
    company_domain: Optional[str] = Field(default=None, description="Company domain, e.g. company.com")
    company_size_tier: str = Field(default="medium", pattern="^(small|medium|large)$")


class DemoAnalyzeUrlResponse(BaseModel):
    rfp_id: UUID
    source_url: str
    summary: str
    key_requirements: List[str]
    organization_name: Optional[str] = None
    contacts: Dict[str, Optional[str]]
    recommendation: str
    bid_decision: str
    relevance_score: Optional[float] = None
    match_score: float
    win_probability: float
    effort_score: float
    effort_hours: str
    complexity_level: str
    roi_score: float
    priority_rank: int
    win_probability_reasoning: List[str]
    hard_blockers: List[str]
    soft_blockers: List[str]
    estimated_effort: Dict[str, Any]
    strategy: str
    rejection_reasons: List[str]
    feedback_id: Optional[UUID] = None
    decision_engine: Dict[str, Any]
    company_profile: Dict[str, Any]
    processing_stats: Dict[str, Any]


class DecisionFeedbackUpdateRequest(BaseModel):
    feedback_id: UUID
    actual_outcome: str = Field(..., pattern="^(WIN|LOSS|NO_BID|UNKNOWN)$")
    outcome_notes: Optional[str] = None


class DecisionFeedbackUpdateResponse(BaseModel):
    feedback_id: UUID
    actual_outcome: str
    prediction_delta: Optional[float] = None
    outcome_notes: Optional[str] = None


class TeamMemberInput(BaseModel):
    role: str = Field(..., pattern="^(engineer|proposal_writer|compliance_specialist)$")
    availability_hours_per_week: float = Field(default=35.0, ge=1.0, le=80.0)
    specializations: List[str] = Field(default_factory=list)


class PrioritizeRFPsRequest(BaseModel):
    rfp_ids: List[UUID] = Field(..., min_length=1, max_length=100)
    company_domain: Optional[str] = Field(default=None, description="Company domain, e.g. company.com")
    company_size_tier: str = Field(default="medium", pattern="^(small|medium|large)$")
    number_of_bids_team_can_handle: int = Field(default=5, ge=1, le=50)
    number_of_engineers: int = Field(default=2, ge=0, le=100)
    number_of_proposal_writers: int = Field(default=1, ge=0, le=100)
    number_of_compliance_specialists: int = Field(default=1, ge=0, le=100)
    planning_horizon_weeks: int = Field(default=4, ge=1, le=16)
    team_members: List[TeamMemberInput] = Field(default_factory=list)


class PrioritizedOpportunityResponse(BaseModel):
    rfp_id: UUID
    title: str
    agency: str
    decision: str
    win_probability: float
    effort_hours: str
    roi_score: float
    strategic_score: float
    priority_rank: int
    focus: bool
    why_selected: List[str]
    why_not_others: List[str]
    next_steps: List[str]
    compliance_steps: List[str]
    proposal_sections: List[str]
    agency_interaction_steps: List[str]
    estimated_timeline: str
    team_required: Dict[str, float]
    timeline_weeks: Dict[str, int]
    extraction_reliability: float
    fallback_usage: float
    confidence: float
    recommendation: str
    match_score: float
    priority_score: float
    risk_level: str
    hard_blockers: List[str]
    soft_blockers: List[str]


class RecommendedFocusItem(BaseModel):
    rfp_id: UUID
    title: str
    priority_rank: int
    recommendation: str


class PrioritizeRFPsResponse(BaseModel):
    total: int
    capacity: int
    focus_mode_recommendation: str
    ignored_count: int
    portfolio_feasibility: Dict[str, Any]
    conflict_report: Dict[str, Any]
    adjusted_feasible_portfolio: List[UUID]
    top_opportunities: List[PrioritizedOpportunityResponse]
    recommended_focus_list: List[RecommendedFocusItem]


class TaskResponse(BaseModel):
    task_id: str
    status: str
    message: Optional[str] = None
