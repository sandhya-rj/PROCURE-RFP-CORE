"""
Email persistence routes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.phase5_schemas import EmailCreateRequest, EmailResponse, EmailUpdateRequest
from backend.services.product_state_service import ProductStateService

router = APIRouter()
state_service = ProductStateService()


@router.get("", response_model=list[EmailResponse])
async def list_emails(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[EmailResponse]:
    rows = await state_service.list_emails(db=db, user=current_user)
    return [
        EmailResponse(
            id=str(row.id),
            user_id=str(row.user_id),
            opportunity_id=row.opportunity_id,
            subject=row.subject,
            body=row.body,
            sent=bool(row.sent),
            timestamp=row.timestamp,
        )
        for row in rows
    ]


@router.post("", response_model=EmailResponse)
async def create_email(
    payload: EmailCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> EmailResponse:
    row = await state_service.create_email(
        db=db,
        user=current_user,
        opportunity_id=payload.opportunity_id,
        subject=payload.subject,
        body=payload.body,
    )
    return EmailResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        subject=row.subject,
        body=row.body,
        sent=bool(row.sent),
        timestamp=row.timestamp,
    )


@router.patch("/{email_id}", response_model=EmailResponse)
async def update_email(
    email_id: str,
    payload: EmailUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> EmailResponse:
    try:
        row = await state_service.update_email(
            db=db,
            user=current_user,
            email_id=email_id,
            subject=payload.subject,
            body=payload.body,
            sent=payload.sent,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return EmailResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        subject=row.subject,
        body=row.body,
        sent=bool(row.sent),
        timestamp=row.timestamp,
    )
