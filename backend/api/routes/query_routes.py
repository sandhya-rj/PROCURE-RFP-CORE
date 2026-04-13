"""
Query execution route with persistent history and user-scoped opportunity linkage.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.agent_schemas import AgentRunResponse
from backend.schemas.phase5_schemas import QueryRunRequest, QueryRunResponse
from backend.services.agent_service import AgentService, CLARIFICATION_REQUIRED, detect_intent
from backend.services.product_state_service import ProductStateService

router = APIRouter()
agent_service = AgentService()
state_service = ProductStateService()


@router.post("/run", response_model=QueryRunResponse)
async def run_query(
    payload: QueryRunRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> QueryRunResponse:
    query = (payload.query or "").strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="query is required")

    query_record = await state_service.record_query(db, current_user, query)

    company_description = (payload.company_description or query).strip()
    raw_domain = (payload.company_domain or "").strip().lower()
    company_domain = None if raw_domain in {"", "unknown", "n/a", "none", "undisclosed-company"} else raw_domain

    intent = detect_intent(query)
    if intent == CLARIFICATION_REQUIRED:
        run_response = AgentRunResponse(
            message=(
                "Got it. Do you want me to: "
                "1) Find contracts 2) Analyze an RFP URL 3) Refine your company profile?"
            )
        )
    else:
        try:
            result = await agent_service.run(
                db=db,
                query=query,
                company_domain=company_domain,
                company_description=company_description,
                intent=intent,
                skill_id=payload.skill_id,
                user_id=str(current_user.id),
            )
            run_response = AgentRunResponse(**result)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    await state_service.persist_agent_results(db=db, user=current_user, payload=run_response)

    return QueryRunResponse(
        query_id=str(query_record.id),
        pipeline_run=run_response,
    )
