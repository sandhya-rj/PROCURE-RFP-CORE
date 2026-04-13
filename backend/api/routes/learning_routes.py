"""Phase 7 routes for learning loop and team collaboration."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.phase7_schemas import (
    AssignmentRequest,
    AssignmentResponse,
    FeatureResponse,
    FeatureUpsertRequest,
    LearningPerformanceResponse,
    NotificationResponse,
    OrganizationCreateRequest,
    OrganizationMemberRequest,
    OrganizationMemberResponse,
    OrganizationResponse,
    OutcomeResponse,
    OutcomeUpsertRequest,
    PredictRequest,
    PredictResponse,
    SharedPipelineRequest,
    SharedPipelineResponse,
    TrainModelResponse,
    ActivityLogResponse,
)
from backend.services.phase7_learning_service import Phase7LearningService

router = APIRouter()
learning_service = Phase7LearningService()


@router.post("/outcomes", response_model=OutcomeResponse)
async def upsert_outcome(
    payload: OutcomeUpsertRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> OutcomeResponse:
    try:
        row = await learning_service.upsert_outcome(
            db=db,
            user_id=current_user.id,
            opportunity_id=payload.opportunity_id,
            final_status=payload.final_status,
            submitted=payload.submitted,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    return OutcomeResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        final_status=row.final_status,
        submitted=bool(row.submitted),
        timestamp=row.timestamp,
    )


@router.post("/features", response_model=FeatureResponse)
async def upsert_features(
    payload: FeatureUpsertRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> FeatureResponse:
    row = await learning_service.upsert_feature_row(
        db=db,
        user_id=current_user.id,
        opportunity_id=payload.opportunity_id,
        capability_fit=payload.capability_fit,
        compliance_score=payload.compliance_score,
        timeline_score=payload.timeline_score,
        agency_score=payload.agency_score,
        match_score=payload.match_score,
        deterministic_score=payload.deterministic_score,
        decision=payload.decision,
    )
    return FeatureResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        opportunity_id=row.opportunity_id,
        capability_fit=float(row.capability_fit),
        compliance_score=float(row.compliance_score),
        timeline_score=float(row.timeline_score),
        agency_score=float(row.agency_score),
        match_score=float(row.match_score),
        deterministic_score=float(row.deterministic_score),
        decision=row.decision,
        updated_at=row.updated_at,
    )


@router.post("/train", response_model=TrainModelResponse)
async def train_model(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> TrainModelResponse:
    result = await learning_service.train_model(db=db, user=current_user)
    return TrainModelResponse(**result)


@router.post("/predict", response_model=PredictResponse)
async def predict(
    payload: PredictRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> PredictResponse:
    result = await learning_service.predict_probability(
        db=db,
        user=current_user,
        feature_values={
            "capability_fit": payload.capability_fit,
            "compliance_score": payload.compliance_score,
            "timeline_score": payload.timeline_score,
            "agency_score": payload.agency_score,
        },
        deterministic_score=payload.deterministic_score,
    )
    return PredictResponse(**result)


@router.get("/performance", response_model=LearningPerformanceResponse)
async def performance(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> LearningPerformanceResponse:
    result = await learning_service.learning_performance(db=db, user=current_user)
    return LearningPerformanceResponse(**result)


@router.post("/organizations", response_model=OrganizationResponse)
async def create_organization(
    payload: OrganizationCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> OrganizationResponse:
    row = await learning_service.create_organization(db=db, owner=current_user, name=payload.name)
    return OrganizationResponse(id=str(row.id), name=row.name, created_at=row.created_at)


@router.post("/organizations/members", response_model=OrganizationMemberResponse)
async def add_organization_member(
    payload: OrganizationMemberRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> OrganizationMemberResponse:
    try:
        row = await learning_service.add_organization_user(
            db=db,
            actor=current_user,
            org_id=payload.org_id,
            target_user_id=payload.user_id,
            role=payload.role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    return OrganizationMemberResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        org_id=str(row.org_id),
        role=row.role,
        created_at=row.created_at,
    )


@router.post("/shared-pipeline", response_model=SharedPipelineResponse)
async def share_pipeline(
    payload: SharedPipelineRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> SharedPipelineResponse:
    try:
        row = await learning_service.share_pipeline_item(
            db=db,
            actor=current_user,
            org_id=payload.org_id,
            opportunity_id=payload.opportunity_id,
            assigned_to=payload.assigned_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    return SharedPipelineResponse(
        id=str(row.id),
        org_id=str(row.org_id),
        opportunity_id=row.opportunity_id,
        assigned_to=str(row.assigned_to) if row.assigned_to else None,
        created_by=str(row.created_by) if row.created_by else None,
        created_at=row.created_at,
    )


@router.get("/shared-pipeline", response_model=list[SharedPipelineResponse])
async def list_shared_pipeline(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[SharedPipelineResponse]:
    rows = await learning_service.list_shared_pipeline(db=db, user=current_user)
    return [
        SharedPipelineResponse(
            id=str(row.id),
            org_id=str(row.org_id),
            opportunity_id=row.opportunity_id,
            assigned_to=str(row.assigned_to) if row.assigned_to else None,
            created_by=str(row.created_by) if row.created_by else None,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/assignments", response_model=AssignmentResponse)
async def create_assignment(
    payload: AssignmentRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AssignmentResponse:
    row = await learning_service.assign_opportunity(
        db=db,
        actor=current_user,
        opportunity_id=payload.opportunity_id,
        assigned_user_id=payload.assigned_user_id,
    )
    return AssignmentResponse(
        id=str(row.id),
        opportunity_id=row.opportunity_id,
        assigned_user_id=str(row.assigned_user_id),
        assigned_by=str(row.assigned_by) if row.assigned_by else None,
        created_at=row.created_at,
    )


@router.get("/assignments", response_model=list[AssignmentResponse])
async def list_assignments(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[AssignmentResponse]:
    rows = await learning_service.list_assignments(db=db, user=current_user)
    return [
        AssignmentResponse(
            id=str(row.id),
            opportunity_id=row.opportunity_id,
            assigned_user_id=str(row.assigned_user_id),
            assigned_by=str(row.assigned_by) if row.assigned_by else None,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.get("/activity", response_model=list[ActivityLogResponse])
async def activity_logs(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[ActivityLogResponse]:
    rows = await learning_service.list_activity_logs(db=db, user=current_user)
    return [
        ActivityLogResponse(
            id=str(row.id),
            user_id=str(row.user_id),
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            timestamp=row.timestamp,
        )
        for row in rows
    ]


@router.get("/notifications", response_model=list[NotificationResponse])
async def notifications(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[NotificationResponse]:
    rows = await learning_service.list_notifications(db=db, user=current_user)
    return [
        NotificationResponse(
            id=str(row.id),
            user_id=str(row.user_id),
            event_type=row.event_type,
            message=row.message,
            read=bool(row.read),
            created_at=row.created_at,
        )
        for row in rows
    ]
