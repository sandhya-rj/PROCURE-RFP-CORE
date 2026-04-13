"""Phase 9 routes for autonomous deal-closing execution."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.phase9 import ComplianceMatrixItem, ProposalExecution
from backend.models.product_state import User
from backend.schemas.phase9_schemas import (
    ComplianceMatrixResponse,
    DealCloseRequest,
    DealCloseSummaryResponse,
    EvaluationSimulationResponse,
    OutcomeLearningRequest,
    ProposalExecutionResponse,
    TraceabilityResponse,
    WorkflowTransitionRequest,
)
from backend.services.phase9_deal_closing_service import Phase9DealClosingService

router = APIRouter()
service = Phase9DealClosingService()


def _proposal_response(row: ProposalExecution) -> ProposalExecutionResponse:
    return ProposalExecutionResponse(
        proposal_execution_id=str(row.id),
        opportunity_id=row.opportunity_id,
        title=row.title,
        agency=row.agency,
        workflow_state=row.workflow_state,
        predicted_evaluation_score=int(row.predicted_evaluation_score or 0),
        missing_compliance_count=int(row.missing_compliance_count or 0),
        assembled_docx_path=row.assembled_docx_path,
        assembled_pdf_path=row.assembled_pdf_path,
        proposal_document=dict(row.proposal_document or {}),
        pricing_strategy=dict(row.pricing_strategy or {}),
        negotiation_intelligence=dict(row.negotiation_intelligence or {}),
        contact_intelligence=dict(row.contact_intelligence or {}),
        traceability=dict(row.traceability or {}),
        generated_at=row.created_at,
    )


@router.post("/generate", response_model=ProposalExecutionResponse)
async def generate_deal_package(
    payload: DealCloseRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ProposalExecutionResponse:
    row = await service.generate_execution_package(
        db=db,
        user=current_user,
        opportunity_id=payload.opportunity_id,
        rfp_text=payload.rfp_text,
        company_profile=payload.company_profile.model_dump(),
    )
    await db.commit()
    return _proposal_response(row)


@router.get("/executions/{proposal_execution_id}", response_model=ProposalExecutionResponse)
async def get_execution(
    proposal_execution_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ProposalExecutionResponse:
    try:
        row = await service.get_execution(db=db, user=current_user, proposal_execution_id=proposal_execution_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _proposal_response(row)


@router.post("/executions/{proposal_execution_id}/transition", response_model=DealCloseSummaryResponse)
async def transition_execution_state(
    proposal_execution_id: str,
    payload: WorkflowTransitionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> DealCloseSummaryResponse:
    try:
        row = await service.transition_workflow_state(
            db=db,
            user=current_user,
            proposal_execution_id=proposal_execution_id,
            to_state=payload.to_state,
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    await db.commit()
    red_flags = []
    if int(row.missing_compliance_count or 0) > 0:
        red_flags.append("missing_compliance")
    if row.workflow_state == "submitted" and int(row.missing_compliance_count or 0) > 0:
        red_flags.append("submission_with_open_gaps")

    return DealCloseSummaryResponse(
        proposal_execution_id=str(row.id),
        workflow_state=row.workflow_state,
        missing_compliance_count=int(row.missing_compliance_count or 0),
        predicted_evaluation_score=int(row.predicted_evaluation_score or 0),
        red_flags=red_flags,
    )


@router.post("/executions/{proposal_execution_id}/outcome", response_model=DealCloseSummaryResponse)
async def apply_outcome_learning(
    proposal_execution_id: str,
    payload: OutcomeLearningRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> DealCloseSummaryResponse:
    try:
        row = await service.apply_outcome_learning(
            db=db,
            user=current_user,
            proposal_execution_id=proposal_execution_id,
            outcome_status=payload.outcome_status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    await db.commit()
    return DealCloseSummaryResponse(
        proposal_execution_id=str(row.id),
        workflow_state=row.workflow_state,
        missing_compliance_count=int(row.missing_compliance_count or 0),
        predicted_evaluation_score=int(row.predicted_evaluation_score or 0),
        red_flags=["missing_compliance"] if int(row.missing_compliance_count or 0) > 0 else [],
    )


@router.get("/executions/{proposal_execution_id}/compliance", response_model=List[ComplianceMatrixResponse])
async def compliance_matrix(
    proposal_execution_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[ComplianceMatrixResponse]:
    try:
        rows: List[ComplianceMatrixItem] = await service.get_compliance_matrix(
            db=db,
            user=current_user,
            proposal_execution_id=proposal_execution_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return [
        ComplianceMatrixResponse(
            id=str(row.id),
            requirement_id=str(row.requirement_id),
            response_text=row.response_text,
            status=row.status,
            red_flag=bool(row.red_flag),
        )
        for row in rows
    ]


@router.get("/executions/{proposal_execution_id}/traceability", response_model=TraceabilityResponse)
async def traceability(
    proposal_execution_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> TraceabilityResponse:
    try:
        trace = await service.get_traceability(db=db, user=current_user, proposal_execution_id=proposal_execution_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return TraceabilityResponse(
        proposal_execution_id=proposal_execution_id,
        traceability=trace,
    )


@router.get("/executions/{proposal_execution_id}/evaluation", response_model=EvaluationSimulationResponse)
async def evaluation(
    proposal_execution_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> EvaluationSimulationResponse:
    try:
        row = await service.latest_evaluation(db=db, user=current_user, proposal_execution_id=proposal_execution_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return EvaluationSimulationResponse(
        predicted_score=int(row.predicted_score),
        weaknesses=list(row.weaknesses or []),
        reasoning=list(row.reasoning or []),
    )
