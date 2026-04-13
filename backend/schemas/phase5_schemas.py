"""
Schemas for Phase 5 persistent product APIs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from backend.schemas.agent_schemas import AgentOpportunity, AgentRunResponse


class AuthSignupRequest(BaseModel):
    email: str
    name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=128)


class AuthLoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=128)


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    name: str


class QueryRunRequest(BaseModel):
    query: str = Field(min_length=1)
    company_domain: Optional[str] = "unknown"
    company_description: Optional[str] = None
    skill_id: Optional[str] = "opportunity_intelligence"


class QueryRunResponse(BaseModel):
    query_id: str
    pipeline_run: AgentRunResponse


class UserOpportunityResponse(BaseModel):
    id: str
    user_id: str
    opportunity_id: str
    match_score: float
    decision: str
    saved_at: datetime


class DecisionRequest(BaseModel):
    opportunity_id: str = Field(min_length=1)
    decision: str = Field(min_length=1)


class DecisionResponse(BaseModel):
    id: str
    user_id: str
    opportunity_id: str
    decision: str
    timestamp: datetime


class PipelineItemResponse(BaseModel):
    id: str
    user_id: str
    opportunity_id: str
    stage: str
    updated_at: datetime


class PipelineStageUpdateRequest(BaseModel):
    opportunity_id: str = Field(min_length=1)
    stage: str = Field(min_length=1)


class ActionCreateRequest(BaseModel):
    opportunity_id: str = Field(min_length=1)
    action_type: str = Field(min_length=1)
    completed: bool = False


class ActionUpdateRequest(BaseModel):
    completed: bool


class ActionResponse(BaseModel):
    id: str
    user_id: str
    opportunity_id: str
    action_type: str
    completed: bool
    timestamp: datetime


class EmailCreateRequest(BaseModel):
    opportunity_id: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)


class EmailUpdateRequest(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None
    sent: Optional[bool] = None


class EmailResponse(BaseModel):
    id: str
    user_id: str
    opportunity_id: str
    subject: str
    body: str
    sent: bool
    timestamp: datetime


class UserProfileMemoryResponse(BaseModel):
    user_id: str
    inferred_services: List[str]
    inferred_capabilities: List[str]
    inferred_agencies: List[str]
    updated_at: datetime


class AnalyticsResponse(BaseModel):
    queries_per_user: int
    decisions_per_user: int
    actions_completed: int
    emails_sent: int
    pipeline_conversion_rate: float


class QueryHistoryResponse(BaseModel):
    id: str
    query_text: str
    created_at: datetime


class PersistedDashboardResponse(BaseModel):
    queries: List[QueryHistoryResponse]
    user_opportunities: List[UserOpportunityResponse]
    pipeline_items: List[PipelineItemResponse]
    decisions: List[DecisionResponse]
    actions: List[ActionResponse]
    emails: List[EmailResponse]
    memory: Optional[UserProfileMemoryResponse] = None
    analytics: AnalyticsResponse
