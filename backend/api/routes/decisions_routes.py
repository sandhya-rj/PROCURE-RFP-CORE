"""
Decision tracking routes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.phase5_schemas import DecisionRequest, DecisionResponse
from backend.services.product_state_service import ProductStateService

router = APIRouter()
state_service = ProductStateService()


@router.get("", response_model=list[DecisionResponse])
async def list_decisions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[DecisionResponse]:
    rows = await state_service.list_decisions(db=db, user=current_user)
    return [
        DecisionResponse(
            id=str(row.id),
            user_id=str(row.user_id),
            opportunity_id=row.opportunity_id,
            decision=row.decision,
            timestamp=row.timestamp,
        )
        for row in rows
    ]


@router.post("", response_model=DecisionResponse)
async def create_decision(
    payload: DecisionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> DecisionResponse:
    row = await state_service.upsert_decision(
        db=db,
        user=current_user,
        opportunity_id=payload.opportunity_id,
        decision=payload.decision,
    )
    return DecisionResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        decision=row.decision,
        timestamp=row.timestamp,
    )
