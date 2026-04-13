"""Phase 8 autonomous orchestration routes."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.autonomy import AgentTask, TaskApproval, TaskExecutionLog
from backend.models.product_state import User
from backend.schemas.phase8_schemas import (
    AgentStatusResponse,
    ApprovalDecisionRequest,
    ApprovalResponse,
    AutonomousModeRequest,
    AutonomousModeResponse,
    TaskCreateRequest,
    TaskExecutionLogResponse,
    TaskResponse,
    TaskRunResponse,
    WorkflowCreateRequest,
)
from backend.services.phase8_orchestrator_service import Phase8OrchestratorService

router = APIRouter()
service = Phase8OrchestratorService()


def _task_response(row: AgentTask) -> TaskResponse:
    return TaskResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        type=row.type,
        payload=dict(row.payload or {}),
        status=row.status,
        assigned_agent=row.assigned_agent,
        attempt_count=int(row.attempt_count or 0),
        max_retries=int(row.max_retries or 0),
        requires_approval=bool(row.requires_approval),
        idempotency_key=row.idempotency_key,
        parent_task_id=str(row.parent_task_id) if row.parent_task_id else None,
        depends_on_task_id=str(row.depends_on_task_id) if row.depends_on_task_id else None,
        next_run_at=row.next_run_at,
        last_error=row.last_error,
        result=dict(row.result or {}) if row.result else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _approval_response(row: TaskApproval) -> ApprovalResponse:
    return ApprovalResponse(
        id=str(row.id),
        task_id=str(row.task_id),
        status=row.status,
        approved_by=str(row.approved_by) if row.approved_by else None,
        reason=row.reason,
        created_at=row.created_at,
        decided_at=row.decided_at,
    )


def _log_response(row: TaskExecutionLog) -> TaskExecutionLogResponse:
    return TaskExecutionLogResponse(
        id=str(row.id),
        task_id=str(row.task_id),
        agent=row.agent,
        action=row.action,
        status=row.status,
        details=dict(row.details or {}),
        timestamp=row.timestamp,
    )


@router.put("/mode", response_model=AutonomousModeResponse)
async def set_autonomous_mode(
    payload: AutonomousModeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AutonomousModeResponse:
    row = await service.set_autonomous_mode(db=db, user=current_user, enabled=payload.enabled)
    await db.commit()
    return AutonomousModeResponse(user_id=str(row.user_id), enabled=bool(row.enabled), updated_at=row.updated_at)


@router.get("/mode", response_model=AutonomousModeResponse)
async def get_autonomous_mode(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AutonomousModeResponse:
    row = await service.get_autonomous_mode(db=db, user=current_user)
    await db.commit()
    return AutonomousModeResponse(user_id=str(row.user_id), enabled=bool(row.enabled), updated_at=row.updated_at)


@router.post("/tasks", response_model=TaskResponse)
async def create_task(
    payload: TaskCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> TaskResponse:
    row = await service.create_task(
        db=db,
        user=current_user,
        task_type=payload.type,
        payload=dict(payload.payload or {}),
        assigned_agent=payload.assigned_agent,
        requires_approval=payload.requires_approval,
        idempotency_key=payload.idempotency_key,
        max_retries=payload.max_retries,
        depends_on_task_id=payload.depends_on_task_id,
    )
    await db.commit()
    return _task_response(row)


@router.post("/workflows/default", response_model=List[TaskResponse])
async def create_default_workflow(
    payload: WorkflowCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[TaskResponse]:
    rows = await service.create_default_workflow(
        db=db,
        user=current_user,
        opportunity_id=payload.opportunity_id,
        company_domain=payload.company_domain,
    )
    await db.commit()
    return [_task_response(r) for r in rows]


@router.get("/tasks", response_model=List[TaskResponse])
async def list_tasks(
    limit: int = Query(default=200, ge=1, le=1000),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[TaskResponse]:
    rows = await service.list_tasks(db=db, user=current_user, limit=limit)
    return [_task_response(r) for r in rows]


@router.post("/tasks/{task_id}/run", response_model=TaskRunResponse)
async def run_task(
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> TaskRunResponse:
    try:
        result = await service.run_task(
            db=db,
            task_id=task_id,
            actor_user_id=str(current_user.id),
            runner_id="api_runner",
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    await db.commit()
    return TaskRunResponse(**result)


@router.post("/scheduler/run", response_model=List[TaskRunResponse])
async def run_scheduler_tick(
    limit: int = Query(default=50, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[TaskRunResponse]:
    mode = await service.get_autonomous_mode(db=db, user=current_user)
    if not mode.enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Autonomous mode is disabled for this user",
        )

    results = await service.run_due_tasks(db=db, user=current_user, limit=limit)
    await db.commit()
    return [TaskRunResponse(**item) for item in results]


@router.get("/approvals", response_model=List[ApprovalResponse])
async def list_approvals(
    pending_only: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[ApprovalResponse]:
    rows = await service.list_approvals(db=db, user=current_user, pending_only=pending_only)
    return [_approval_response(r) for r in rows]


@router.post("/approvals/{task_id}", response_model=ApprovalResponse)
async def decide_approval(
    task_id: str,
    payload: ApprovalDecisionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ApprovalResponse:
    try:
        row = await service.decide_approval(
            db=db,
            user=current_user,
            task_id=task_id,
            decision=payload.decision,
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    await db.commit()
    return _approval_response(row)


@router.get("/logs", response_model=List[TaskExecutionLogResponse])
async def list_logs(
    limit: int = Query(default=500, ge=1, le=2000),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[TaskExecutionLogResponse]:
    rows = await service.list_logs(db=db, user=current_user, limit=limit)
    return [_log_response(r) for r in rows]


@router.get("/status", response_model=AgentStatusResponse)
async def get_agent_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AgentStatusResponse:
    result: Dict[str, Any] = await service.agent_status(db=db, user=current_user)
    return AgentStatusResponse(**result)
