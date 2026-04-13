"""
Autonomous bid intelligence agent routes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.session import get_db_session
from backend.schemas.agent_schemas import AgentRunRequest, AgentRunResponse
from backend.services.agent_service import AgentService, CLARIFICATION_REQUIRED, detect_intent

router = APIRouter()


@router.post("/run", response_model=AgentRunResponse, summary="Run autonomous bid intelligence pipeline")
async def run_agent(
    request: AgentRunRequest,
    db: AsyncSession = Depends(get_db_session),
) -> AgentRunResponse:
    service = AgentService()
    query = (request.query or request.company_description or "").strip()
    company_description = (request.company_description or query).strip()
    raw_domain = (request.company_domain or "").strip().lower()
    company_domain = None if raw_domain in {"", "unknown", "n/a", "none", "undisclosed-company"} else raw_domain

    intent = detect_intent(query)

    if intent == CLARIFICATION_REQUIRED:
        return AgentRunResponse(
            message=(
                "Got it. Do you want me to: "
                "1) Find contracts 2) Analyze an RFP URL 3) Refine your company profile?"
            )
        )

    try:
        payload = await service.run(
            db=db,
            query=query,
            company_domain=company_domain,
            company_description=company_description,
            intent=intent,
            skill_id=request.skill_id,
        )
        return AgentRunResponse(**payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except RuntimeError:
        # Fail closed with a deterministic response body instead of surfacing 500s.
        return AgentRunResponse(
            message="Unable to complete this request right now. Please retry with a narrower query or use /api/query/run.",
            opportunities=[],
            pipeline={"status": "degraded"},
        )
