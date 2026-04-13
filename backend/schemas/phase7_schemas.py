"""Schemas for Phase 7 learning and collaboration APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class OutcomeUpsertRequest(BaseModel):
    opportunity_id: str
    final_status: str = Field(description="WON | LOST | NO_BID")
    submitted: bool = False


class OutcomeResponse(BaseModel):
    id: str
    user_id: str
    opportunity_id: str
    final_status: str
    submitted: bool
    timestamp: datetime


class FeatureUpsertRequest(BaseModel):
    opportunity_id: str
    capability_fit: float
    compliance_score: float
    timeline_score: float
    agency_score: float
    match_score: float
    deterministic_score: float
    decision: str


class FeatureResponse(BaseModel):
    id: str
    user_id: str
    opportunity_id: str
    capability_fit: float
    compliance_score: float
    timeline_score: float
    agency_score: float
    match_score: float
    deterministic_score: float
    decision: str
    updated_at: datetime


class TrainModelResponse(BaseModel):
    trained: bool
    reason: Optional[str] = None
    model_id: Optional[str] = None
    version: Optional[int] = None
    accuracy: Optional[float] = None
    precision: Optional[float] = None
    recall: Optional[float] = None
    training_rows: int = 0
    features: List[str] = Field(default_factory=list)
    weights: Dict[str, float] = Field(default_factory=dict)
    reasoning: Optional[str] = None


class PredictRequest(BaseModel):
    capability_fit: float
    compliance_score: float
    timeline_score: float
    agency_score: float
    deterministic_score: Optional[float] = 0.0


class PredictResponse(BaseModel):
    model_available: bool
    ml_win_probability: Optional[float] = None
    hybrid_win_probability: float
    model_version: Optional[int] = None
    feature_contributions: Dict[str, float] = Field(default_factory=dict)
    feature_weights: Dict[str, float] = Field(default_factory=dict)
    reasoning: List[str] = Field(default_factory=list)


class LearningPerformanceResponse(BaseModel):
    total_outcomes: int
    submitted: int
    won: int
    win_rate: float
    conversion: float
    latest_model: Dict[str, Optional[float | int]]


class OrganizationCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)


class OrganizationMemberRequest(BaseModel):
    org_id: str
    user_id: str
    role: str = Field(description="admin | member")


class OrganizationResponse(BaseModel):
    id: str
    name: str
    created_at: datetime


class OrganizationMemberResponse(BaseModel):
    id: str
    user_id: str
    org_id: str
    role: str
    created_at: datetime


class SharedPipelineRequest(BaseModel):
    org_id: str
    opportunity_id: str
    assigned_to: Optional[str] = None


class SharedPipelineResponse(BaseModel):
    id: str
    org_id: str
    opportunity_id: str
    assigned_to: Optional[str] = None
    created_by: Optional[str] = None
    created_at: datetime


class AssignmentRequest(BaseModel):
    opportunity_id: str
    assigned_user_id: str


class AssignmentResponse(BaseModel):
    id: str
    opportunity_id: str
    assigned_user_id: str
    assigned_by: Optional[str] = None
    created_at: datetime


class ActivityLogResponse(BaseModel):
    id: str
    user_id: str
    action: str
    entity_type: str
    entity_id: str
    timestamp: datetime


class NotificationResponse(BaseModel):
    id: str
    user_id: str
    event_type: str
    message: str
    read: bool
    created_at: datetime
