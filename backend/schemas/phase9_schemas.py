"""Schemas for Phase 9 deal-closing execution APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class CompanyProfileInput(BaseModel):
    company_name: str
    services: List[str] = Field(default_factory=list)
    capabilities: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    past_performance: List[str] = Field(default_factory=list)
    cost_structure_notes: Optional[str] = None


class DealCloseRequest(BaseModel):
    opportunity_id: str
    rfp_text: str = Field(min_length=40)
    company_profile: CompanyProfileInput


class RequirementResponse(BaseModel):
    id: str
    requirement_type: str
    requirement_text: str
    source_excerpt: str


class ComplianceMatrixResponse(BaseModel):
    id: str
    requirement_id: str
    response_text: str
    status: str
    red_flag: bool


class ProposalExecutionResponse(BaseModel):
    proposal_execution_id: str
    opportunity_id: str
    title: str
    agency: str
    workflow_state: str
    predicted_evaluation_score: int
    missing_compliance_count: int
    assembled_docx_path: Optional[str] = None
    assembled_pdf_path: Optional[str] = None
    proposal_document: Dict[str, Any]
    pricing_strategy: Dict[str, Any]
    negotiation_intelligence: Dict[str, Any]
    contact_intelligence: Dict[str, Any]
    traceability: Dict[str, Any]
    generated_at: datetime


class EvaluationSimulationResponse(BaseModel):
    predicted_score: int
    weaknesses: List[str]
    reasoning: List[str]


class WorkflowTransitionRequest(BaseModel):
    to_state: str = Field(description="draft | review | approved | submitted")
    reason: Optional[str] = None


class OutcomeLearningRequest(BaseModel):
    outcome_status: str = Field(description="won | lost")


class TraceabilityResponse(BaseModel):
    proposal_execution_id: str
    traceability: Dict[str, Any]


class DealCloseSummaryResponse(BaseModel):
    proposal_execution_id: str
    workflow_state: str
    missing_compliance_count: int
    predicted_evaluation_score: int
    red_flags: List[str]
