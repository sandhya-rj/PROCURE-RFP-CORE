"""
Proposal management API routes.
"""

import logging
from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.session import get_db_session
from backend.models.proposal import ProposalDraft
from backend.schemas.proposal_schemas import ProposalDraftResponse, ProposalUpdateRequest

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/proposals", response_model=List[ProposalDraftResponse], summary="List all proposals")
async def list_proposals(
    db: AsyncSession = Depends(get_db_session),
):
    """Get all proposal drafts ordered by creation date."""
    stmt = select(ProposalDraft).order_by(desc(ProposalDraft.created_at))
    result = await db.execute(stmt)
    proposals = result.scalars().all()
    return [ProposalDraftResponse.model_validate(p) for p in proposals]


@router.get("/proposals/{proposal_id}", response_model=ProposalDraftResponse, summary="Get proposal by ID")
async def get_proposal(
    proposal_id: UUID,
    db: AsyncSession = Depends(get_db_session),
):
    """Get a single proposal draft by ID."""
    stmt = select(ProposalDraft).where(ProposalDraft.id == proposal_id)
    result = await db.execute(stmt)
    proposal = result.scalar_one_or_none()

    if not proposal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Proposal {proposal_id} not found",
        )

    return ProposalDraftResponse.model_validate(proposal)


@router.patch("/proposals/{proposal_id}", response_model=ProposalDraftResponse, summary="Update proposal")
async def update_proposal(
    proposal_id: UUID,
    update_data: ProposalUpdateRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """Update a proposal draft (reviewer edits, status changes)."""
    stmt = select(ProposalDraft).where(ProposalDraft.id == proposal_id)
    result = await db.execute(stmt)
    proposal = result.scalar_one_or_none()

    if not proposal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Proposal {proposal_id} not found",
        )

    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(proposal, field, value)

    await db.commit()
    await db.refresh(proposal)
    logger.info("Proposal %s updated", proposal_id)
    return ProposalDraftResponse.model_validate(proposal)


@router.delete("/proposals/{proposal_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete proposal")
async def delete_proposal(
    proposal_id: UUID,
    db: AsyncSession = Depends(get_db_session),
):
    """Delete a proposal draft."""
    stmt = select(ProposalDraft).where(ProposalDraft.id == proposal_id)
    result = await db.execute(stmt)
    proposal = result.scalar_one_or_none()

    if not proposal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Proposal {proposal_id} not found",
        )

    await db.delete(proposal)
    await db.commit()
    logger.info("Proposal %s deleted", proposal_id)
