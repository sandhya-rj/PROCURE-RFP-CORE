"""
Pydantic schemas for proposal draft API responses.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel


class ProposalDraftResponse(BaseModel):
    id: UUID
    opportunity_id: UUID
    version: str
    status: str
    model_name: Optional[str] = None
    generation_duration_seconds: Optional[float] = None
    word_count: Optional[str] = None
    executive_summary: Optional[str] = None
    technical_approach: Optional[str] = None
    compliance_statement: Optional[str] = None
    risk_mitigation: Optional[str] = None
    implementation_timeline: Optional[List[Dict[str, Any]]] = None
    cost_structure_template: Optional[Dict[str, Any]] = None
    reviewer_notes: Optional[str] = None
    approved_by: Optional[str] = None
    submitted_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ProposalUpdateRequest(BaseModel):
    executive_summary: Optional[str] = None
    technical_approach: Optional[str] = None
    compliance_statement: Optional[str] = None
    risk_mitigation: Optional[str] = None
    implementation_timeline: Optional[List[Dict[str, Any]]] = None
    cost_structure_template: Optional[Dict[str, Any]] = None
    reviewer_notes: Optional[str] = None
    status: Optional[str] = None
