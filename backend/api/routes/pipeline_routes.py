"""
Pipeline routes for stage progression.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.phase5_schemas import PipelineItemResponse, PipelineStageUpdateRequest
from backend.services.product_state_service import ProductStateService

router = APIRouter()
state_service = ProductStateService()


@router.get("", response_model=list[PipelineItemResponse])
async def list_pipeline(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[PipelineItemResponse]:
    rows = await state_service.list_pipeline_items(db=db, user=current_user)
    return [
        PipelineItemResponse(
            id=str(row.id),
            user_id=str(row.user_id),
            opportunity_id=row.opportunity_id,
            stage=row.stage,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


@router.patch("", response_model=PipelineItemResponse)
async def update_pipeline_stage(
    payload: PipelineStageUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> PipelineItemResponse:
    try:
        row = await state_service.update_pipeline_stage(
            db=db,
            user=current_user,
            opportunity_id=payload.opportunity_id,
            stage=payload.stage,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    return PipelineItemResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        stage=row.stage,
        updated_at=row.updated_at,
    )
