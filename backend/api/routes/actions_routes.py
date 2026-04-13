"""
Action tracking routes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.phase5_schemas import ActionCreateRequest, ActionResponse, ActionUpdateRequest
from backend.services.product_state_service import ProductStateService

router = APIRouter()
state_service = ProductStateService()


@router.get("", response_model=list[ActionResponse])
async def list_actions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[ActionResponse]:
    rows = await state_service.list_actions(db=db, user=current_user)
    return [
        ActionResponse(
            id=str(row.id),
            user_id=str(row.user_id),
            opportunity_id=row.opportunity_id,
            action_type=row.action_type,
            completed=bool(row.completed),
            timestamp=row.timestamp,
        )
        for row in rows
    ]


@router.post("", response_model=ActionResponse)
async def create_action(
    payload: ActionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ActionResponse:
    row = await state_service.create_action(
        db=db,
        user=current_user,
        opportunity_id=payload.opportunity_id,
        action_type=payload.action_type,
        completed=payload.completed,
    )
    return ActionResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        action_type=row.action_type,
        completed=bool(row.completed),
        timestamp=row.timestamp,
    )


@router.patch("/{action_id}", response_model=ActionResponse)
async def update_action(
    action_id: str,
    payload: ActionUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ActionResponse:
    try:
        row = await state_service.update_action(
            db=db,
            user=current_user,
            action_id=action_id,
            completed=payload.completed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return ActionResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        action_type=row.action_type,
        completed=bool(row.completed),
        timestamp=row.timestamp,
    )
