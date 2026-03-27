"""
Schemas for autonomous bid intelligence agent endpoint.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AgentRunRequest(BaseModel):
    query: Optional[str] = Field(default=None)
    company_domain: Optional[str] = Field(default="unknown")
    company_description: Optional[str] = Field(default=None)
    skill_id: Optional[str] = Field(default="opportunity_intelligence")


class AgentContact(BaseModel):
    name: str
    email: str
    priority: str


class AgentOpportunity(BaseModel):
    id: str
    opportunity_id: str
    title: str
    agency: str
    source: str
    source_url: str
    match_score: float
    decision: str
    confidence_score: float
    uncertainty_reason: str
    win_probability: float
    complexity: str
    summary: str
    why: List[str]
    risks: List[str]
    requirements: List[str]
    contact: AgentContact
    next_steps: List[str]
    suggested_email: str


class AgentRunResponse(BaseModel):
    message: Optional[str] = None
    query: Optional[str] = None
    company_profile: Optional[Dict[str, Any]] = None
    opportunities: List[AgentOpportunity] = Field(default_factory=list)
    pipeline: Optional[Dict[str, Any]] = None
    skill_id: Optional[str] = None
    skill_output: Optional[Any] = None
