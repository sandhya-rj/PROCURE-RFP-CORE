"""
Persistence service for Phase 5 user-scoped product state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.product_state import (
    ActionRecord,
    DecisionRecord,
    EmailRecord,
    PipelineItem,
    PipelineStage,
    QueryHistory,
    User,
    UserOpportunity,
    UserProfileMemory,
)
from backend.schemas.agent_schemas import AgentRunResponse


def _to_str(value: Any) -> str:
    return str(value) if value is not None else ""


def _dedupe_keep_order(values: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    ordered: List[str] = []
    for value in values:
        item = value.strip()
        if not item or item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


class ProductStateService:
    async def record_query(self, db: AsyncSession, user: User, query_text: str) -> QueryHistory:
        record = QueryHistory(user_id=user.id, query_text=query_text.strip())
        db.add(record)
        await db.flush()
        await db.refresh(record)
        return record

    async def persist_agent_results(self, db: AsyncSession, user: User, payload: AgentRunResponse) -> None:
        opportunities = payload.opportunities or []
        for opp in opportunities:
            opportunity_id = (opp.opportunity_id or opp.id or "").strip()
            if not opportunity_id:
                continue

            existing_stmt = select(UserOpportunity).where(
                and_(
                    UserOpportunity.user_id == user.id,
                    UserOpportunity.opportunity_id == opportunity_id,
                )
            )
            existing_row = (await db.execute(existing_stmt)).scalar_one_or_none()
            if existing_row is None:
                existing_row = UserOpportunity(
                    user_id=user.id,
                    opportunity_id=opportunity_id,
                    match_score=float(opp.match_score or 0.0),
                    decision=_to_str(opp.decision or "REVIEW").upper(),
                )
                db.add(existing_row)
            else:
                existing_row.match_score = float(opp.match_score or 0.0)
                existing_row.decision = _to_str(opp.decision or existing_row.decision).upper()

            pipeline_stmt = select(PipelineItem).where(
                and_(PipelineItem.user_id == user.id, PipelineItem.opportunity_id == opportunity_id)
            )
            pipeline_item = (await db.execute(pipeline_stmt)).scalar_one_or_none()
            if pipeline_item is None:
                db.add(
                    PipelineItem(
                        user_id=user.id,
                        opportunity_id=opportunity_id,
                        stage=PipelineStage.NEW.value,
                    )
                )

        await self._update_user_profile_memory(db=db, user=user, payload=payload)

    async def upsert_decision(
        self,
        db: AsyncSession,
        user: User,
        opportunity_id: str,
        decision: str,
    ) -> DecisionRecord:
        record = DecisionRecord(
            user_id=user.id,
            opportunity_id=opportunity_id,
            decision=decision.upper(),
        )
        db.add(record)

        user_opp_stmt = select(UserOpportunity).where(
            and_(UserOpportunity.user_id == user.id, UserOpportunity.opportunity_id == opportunity_id)
        )
        user_opp = (await db.execute(user_opp_stmt)).scalar_one_or_none()
        if user_opp is not None:
            user_opp.decision = decision.upper()

        await db.flush()
        await db.refresh(record)
        return record

    async def list_decisions(self, db: AsyncSession, user: User) -> List[DecisionRecord]:
        stmt = (
            select(DecisionRecord)
            .where(DecisionRecord.user_id == user.id)
            .order_by(desc(DecisionRecord.timestamp))
            .limit(200)
        )
        return list((await db.execute(stmt)).scalars().all())

    async def list_user_opportunities(self, db: AsyncSession, user: User) -> List[UserOpportunity]:
        stmt = (
            select(UserOpportunity)
            .where(UserOpportunity.user_id == user.id)
            .order_by(desc(UserOpportunity.saved_at))
            .limit(500)
        )
        return list((await db.execute(stmt)).scalars().all())

    async def list_queries(self, db: AsyncSession, user: User) -> List[QueryHistory]:
        stmt = select(QueryHistory).where(QueryHistory.user_id == user.id).order_by(desc(QueryHistory.created_at)).limit(200)
        return list((await db.execute(stmt)).scalars().all())

    async def list_pipeline_items(self, db: AsyncSession, user: User) -> List[PipelineItem]:
        stmt = (
            select(PipelineItem)
            .where(PipelineItem.user_id == user.id)
            .order_by(desc(PipelineItem.updated_at))
            .limit(500)
        )
        return list((await db.execute(stmt)).scalars().all())

    async def update_pipeline_stage(
        self,
        db: AsyncSession,
        user: User,
        opportunity_id: str,
        stage: str,
    ) -> PipelineItem:
        stage_upper = stage.upper()
        if stage_upper not in {item.value for item in PipelineStage}:
            raise ValueError("Invalid pipeline stage")

        stmt = select(PipelineItem).where(
            and_(PipelineItem.user_id == user.id, PipelineItem.opportunity_id == opportunity_id)
        )
        item = (await db.execute(stmt)).scalar_one_or_none()
        if item is None:
            item = PipelineItem(user_id=user.id, opportunity_id=opportunity_id, stage=stage_upper)
            db.add(item)
        else:
            item.stage = stage_upper

        await db.flush()
        await db.refresh(item)
        return item

    async def create_action(
        self,
        db: AsyncSession,
        user: User,
        opportunity_id: str,
        action_type: str,
        completed: bool,
    ) -> ActionRecord:
        record = ActionRecord(
            user_id=user.id,
            opportunity_id=opportunity_id,
            action_type=action_type,
            completed=completed,
        )
        db.add(record)
        await db.flush()
        await db.refresh(record)
        return record

    async def update_action(self, db: AsyncSession, user: User, action_id: str, completed: bool) -> ActionRecord:
        stmt = select(ActionRecord).where(and_(ActionRecord.id == action_id, ActionRecord.user_id == user.id))
        record = (await db.execute(stmt)).scalar_one_or_none()
        if record is None:
            raise ValueError("Action not found")
        record.completed = completed
        await db.flush()
        await db.refresh(record)
        return record

    async def list_actions(self, db: AsyncSession, user: User) -> List[ActionRecord]:
        stmt = select(ActionRecord).where(ActionRecord.user_id == user.id).order_by(desc(ActionRecord.timestamp)).limit(500)
        return list((await db.execute(stmt)).scalars().all())

    async def create_email(
        self,
        db: AsyncSession,
        user: User,
        opportunity_id: str,
        subject: str,
        body: str,
    ) -> EmailRecord:
        record = EmailRecord(
            user_id=user.id,
            opportunity_id=opportunity_id,
            subject=subject,
            body=body,
        )
        db.add(record)
        await db.flush()
        await db.refresh(record)
        return record

    async def update_email(
        self,
        db: AsyncSession,
        user: User,
        email_id: str,
        subject: Optional[str] = None,
        body: Optional[str] = None,
        sent: Optional[bool] = None,
    ) -> EmailRecord:
        stmt = select(EmailRecord).where(and_(EmailRecord.id == email_id, EmailRecord.user_id == user.id))
        record = (await db.execute(stmt)).scalar_one_or_none()
        if record is None:
            raise ValueError("Email not found")

        if subject is not None:
            record.subject = subject
        if body is not None:
            record.body = body
        if sent is not None:
            record.sent = sent

        await db.flush()
        await db.refresh(record)
        return record

    async def list_emails(self, db: AsyncSession, user: User) -> List[EmailRecord]:
        stmt = select(EmailRecord).where(EmailRecord.user_id == user.id).order_by(desc(EmailRecord.timestamp)).limit(500)
        return list((await db.execute(stmt)).scalars().all())

    async def get_memory(self, db: AsyncSession, user: User) -> Optional[UserProfileMemory]:
        stmt = select(UserProfileMemory).where(UserProfileMemory.user_id == user.id)
        return (await db.execute(stmt)).scalar_one_or_none()

    async def analytics(self, db: AsyncSession, user: User) -> Dict[str, Any]:
        queries_count = await db.scalar(select(func.count(QueryHistory.id)).where(QueryHistory.user_id == user.id))
        decisions_count = await db.scalar(select(func.count(DecisionRecord.id)).where(DecisionRecord.user_id == user.id))
        actions_completed = await db.scalar(
            select(func.count(ActionRecord.id)).where(and_(ActionRecord.user_id == user.id, ActionRecord.completed.is_(True)))
        )
        emails_sent = await db.scalar(
            select(func.count(EmailRecord.id)).where(and_(EmailRecord.user_id == user.id, EmailRecord.sent.is_(True)))
        )

        pursuing_count = await db.scalar(
            select(func.count(PipelineItem.id)).where(
                and_(
                    PipelineItem.user_id == user.id,
                    PipelineItem.stage.in_([PipelineStage.PURSUING.value, PipelineStage.SUBMITTED.value]),
                )
            )
        )
        total_pipeline = await db.scalar(select(func.count(PipelineItem.id)).where(PipelineItem.user_id == user.id))

        numerator = float(pursuing_count or 0)
        denominator = float(total_pipeline or 0)
        conversion_rate = (numerator / denominator) if denominator > 0 else 0.0

        return {
            "queries_per_user": int(queries_count or 0),
            "decisions_per_user": int(decisions_count or 0),
            "actions_completed": int(actions_completed or 0),
            "emails_sent": int(emails_sent or 0),
            "pipeline_conversion_rate": conversion_rate,
        }

    async def _update_user_profile_memory(self, db: AsyncSession, user: User, payload: AgentRunResponse) -> None:
        opportunities = payload.opportunities or []

        services: List[str] = []
        capabilities: List[str] = []
        agencies: List[str] = []

        for opp in opportunities:
            services.extend([item for item in (opp.suggested_positioning or []) if isinstance(item, str)])
            capabilities.extend([item for item in (opp.capability_gaps or []) if isinstance(item, str)])
            if opp.agency:
                agencies.append(str(opp.agency))

        memory_stmt = select(UserProfileMemory).where(UserProfileMemory.user_id == user.id)
        memory = (await db.execute(memory_stmt)).scalar_one_or_none()

        if memory is None:
            memory = UserProfileMemory(
                user_id=user.id,
                inferred_services=_dedupe_keep_order(services)[:20],
                inferred_capabilities=_dedupe_keep_order(capabilities)[:20],
                inferred_agencies=_dedupe_keep_order(agencies)[:20],
            )
            db.add(memory)
        else:
            memory.inferred_services = _dedupe_keep_order(list(memory.inferred_services or []) + services)[:20]
            memory.inferred_capabilities = _dedupe_keep_order(list(memory.inferred_capabilities or []) + capabilities)[:20]
            memory.inferred_agencies = _dedupe_keep_order(list(memory.inferred_agencies or []) + agencies)[:20]
