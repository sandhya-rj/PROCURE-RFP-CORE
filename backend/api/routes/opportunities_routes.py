"""
User-scoped opportunities and replayable dashboard state.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.phase5_schemas import (
    ActionResponse,
    DecisionResponse,
    EmailResponse,
    PersistedDashboardResponse,
    PipelineItemResponse,
    QueryHistoryResponse,
    UserOpportunityResponse,
    UserProfileMemoryResponse,
)
from backend.services.product_state_service import ProductStateService

router = APIRouter()
state_service = ProductStateService()


def _user_opp_to_schema(row) -> UserOpportunityResponse:
    return UserOpportunityResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        match_score=float(row.match_score or 0.0),
        decision=row.decision,
        saved_at=row.saved_at,
    )


def _pipeline_to_schema(row) -> PipelineItemResponse:
    return PipelineItemResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        stage=row.stage,
        updated_at=row.updated_at,
    )


def _decision_to_schema(row) -> DecisionResponse:
    return DecisionResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        decision=row.decision,
        timestamp=row.timestamp,
    )


def _action_to_schema(row) -> ActionResponse:
    return ActionResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        action_type=row.action_type,
        completed=bool(row.completed),
        timestamp=row.timestamp,
    )


@router.get("", response_model=list[UserOpportunityResponse])
async def list_opportunities(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[UserOpportunityResponse]:
    rows = await state_service.list_user_opportunities(db=db, user=current_user)
    return [_user_opp_to_schema(row) for row in rows]


@router.get("/dashboard", response_model=PersistedDashboardResponse)
async def dashboard_state(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> PersistedDashboardResponse:
    queries = await state_service.list_queries(db=db, user=current_user)
    opportunities = await state_service.list_user_opportunities(db=db, user=current_user)
    pipeline_items = await state_service.list_pipeline_items(db=db, user=current_user)
    decisions = await state_service.list_decisions(db=db, user=current_user)
    actions = await state_service.list_actions(db=db, user=current_user)
    emails = await state_service.list_emails(db=db, user=current_user)
    memory = await state_service.get_memory(db=db, user=current_user)
    analytics = await state_service.analytics(db=db, user=current_user)

    return PersistedDashboardResponse(
        queries=[
            QueryHistoryResponse(id=str(item.id), query_text=item.query_text, created_at=item.created_at)
            for item in queries
        ],
        user_opportunities=[_user_opp_to_schema(item) for item in opportunities],
        pipeline_items=[_pipeline_to_schema(item) for item in pipeline_items],
        decisions=[_decision_to_schema(item) for item in decisions],
        actions=[_action_to_schema(item) for item in actions],
        emails=[
            EmailResponse(
                id=str(item.id),
                user_id=str(item.user_id),
                opportunity_id=item.opportunity_id,
                subject=item.subject,
                body=item.body,
                sent=bool(item.sent),
                timestamp=item.timestamp,
            )
            for item in emails
        ],
        memory=(
            UserProfileMemoryResponse(
                user_id=str(memory.user_id),
                inferred_services=list(memory.inferred_services or []),
                inferred_capabilities=list(memory.inferred_capabilities or []),
                inferred_agencies=list(memory.inferred_agencies or []),
                updated_at=memory.updated_at,
            )
            if memory is not None
            else None
        ),
        analytics=analytics,
    )
