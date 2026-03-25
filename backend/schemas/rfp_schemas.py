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


class TaskResponse(BaseModel):
    task_id: str
    status: str
    message: Optional[str] = None
