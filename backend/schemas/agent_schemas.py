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
    phone: str
    priority: str


class AgentOpportunity(BaseModel):
    id: str
    opportunity_id: str
    title: str
    agency: str
    source: str
    source_url: str
    semantic_score: Optional[float] = Field(default=None)
    token_overlap: Optional[float] = Field(default=None)
    retrieval_score: Optional[float] = Field(default=None)
    match_score: float
    opportunity_score: Optional[float] = Field(default=None)
    bid_recommendation: Optional[str] = Field(default=None)
    why_this_is_relevant: Optional[str] = Field(default=None)
    key_risks: List[str] = Field(default_factory=list)
    recommended_action: Optional[str] = Field(default=None)
    decision: str
    reasoning: List[str] = Field(default_factory=list)
    confidence_explanation: List[str] = Field(default_factory=list)
    risk: List[str] = Field(default_factory=list)
    confidence_score: float
    model_confidence_score: Optional[float] = Field(default=None)
    retrieval_confidence_score: Optional[float] = Field(default=None)
    relevance_reason: Optional[str] = Field(default=None)
    weak_match: Optional[bool] = Field(default=None)
    fallback_message: Optional[str] = Field(default=None)
    uncertainty_reason: str
    win_probability: float
    complexity: str
    summary: str
    why: List[str]
    risks: List[str]
    capability_gaps: List[str]
    suggested_positioning: List[str]
    competitor_insight: List[Dict[str, str]] = Field(default_factory=list)
    positioning_strategy: List[str] = Field(default_factory=list)
    win_explanation: List[str] = Field(default_factory=list)
    prediction_features: List[str] = Field(default_factory=list)
    score_components: Dict[str, float] = Field(default_factory=dict)
    prediction_weights: Dict[str, float] = Field(default_factory=dict)
    ml_win_probability: Optional[float] = Field(default=None)
    deterministic_win_probability: Optional[float] = Field(default=None)
    hybrid_win_probability: Optional[float] = Field(default=None)
    model_version: Optional[int] = Field(default=None)
    model_reasoning: List[str] = Field(default_factory=list)
    requirements: List[str]
    contact: AgentContact
    next_steps: List[str]
    suggested_email: str


class AgentRunResponse(BaseModel):
    message: Optional[str] = None
    query: Optional[str] = None
    company_profile: Optional[Dict[str, Any]] = None
    opportunities: List[AgentOpportunity] = Field(default_factory=list)
    intelligence_output: Optional[Dict[str, Any]] = None
    pipeline: Optional[Dict[str, Any]] = None
    skill_id: Optional[str] = None
    skill_output: Optional[Any] = None
