"""Schemas for Phase 8 autonomous orchestration APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AutonomousModeRequest(BaseModel):
    enabled: bool


class AutonomousModeResponse(BaseModel):
    user_id: str
    enabled: bool
    updated_at: datetime


class TaskCreateRequest(BaseModel):
    type: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    assigned_agent: str
    requires_approval: bool = False
    idempotency_key: Optional[str] = None
    max_retries: int = 3
    depends_on_task_id: Optional[str] = None


class WorkflowCreateRequest(BaseModel):
    opportunity_id: str
    company_domain: Optional[str] = None


class TaskResponse(BaseModel):
    id: str
    user_id: str
    type: str
    payload: Dict[str, Any]
    status: str
    assigned_agent: str
    attempt_count: int
    max_retries: int
    requires_approval: bool
    idempotency_key: Optional[str] = None
    parent_task_id: Optional[str] = None
    depends_on_task_id: Optional[str] = None
    next_run_at: Optional[datetime] = None
    last_error: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    created_at: datetime
    updated_at: datetime


class TaskRunResponse(BaseModel):
    task_id: str
    status: str
    executed: bool
    message: str
    result: Optional[Dict[str, Any]] = None


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(description="approved | rejected")
    reason: Optional[str] = None


class ApprovalResponse(BaseModel):
    id: str
    task_id: str
    status: str
    approved_by: Optional[str] = None
    reason: Optional[str] = None
    created_at: datetime
    decided_at: Optional[datetime] = None


class TaskExecutionLogResponse(BaseModel):
    id: str
    task_id: str
    agent: str
    action: str
    status: str
    details: Dict[str, Any]
    timestamp: datetime


class AgentStatusResponse(BaseModel):
    autonomous_mode: bool
    tasks_pending: int
    tasks_running: int
    tasks_failed: int
    tasks_completed: int
    pending_approvals: int
    active_agents: List[str]
