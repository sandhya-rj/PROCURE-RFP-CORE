"""
Feedback loop service for prediction vs actual outcome tracking.
"""

from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.company import CompanyProfile, DecisionFeedback


class FeedbackService:
    @staticmethod
    async def store_prediction(
        db: AsyncSession,
        opportunity_id: UUID,
        company_domain: Optional[str],
        decision: str,
        confidence: float,
        win_probability: float,
        match_score: float,
    ) -> DecisionFeedback:
        company_id = None
        if company_domain:
            stmt = select(CompanyProfile).where(CompanyProfile.domain == company_domain)
            result = await db.execute(stmt)
            company = result.scalar_one_or_none()
            company_id = company.id if company else None

        feedback = DecisionFeedback(
            opportunity_id=opportunity_id,
            company_profile_id=company_id,
            predicted_decision=decision,
            predicted_confidence=confidence,
            predicted_win_probability=win_probability,
            predicted_match_score=match_score,
            actual_outcome="UNKNOWN",
        )
        db.add(feedback)
        await db.flush()
        return feedback

    @staticmethod
    async def record_outcome(
        db: AsyncSession,
        feedback_id: UUID,
        actual_outcome: str,
        outcome_notes: Optional[str] = None,
    ) -> DecisionFeedback:
        stmt = select(DecisionFeedback).where(DecisionFeedback.id == feedback_id)
        result = await db.execute(stmt)
        feedback = result.scalar_one_or_none()
        if feedback is None:
            raise ValueError(f"Feedback entry not found: {feedback_id}")

        feedback.actual_outcome = actual_outcome
        feedback.outcome_notes = outcome_notes
        feedback.prediction_delta = FeedbackService._compute_delta(
            predicted_prob=feedback.predicted_win_probability,
            actual_outcome=actual_outcome,
        )
        return feedback

    @staticmethod
    def _compute_delta(predicted_prob: Optional[float], actual_outcome: str) -> Optional[float]:
        if predicted_prob is None:
            return None
        actual = 1.0 if actual_outcome == "WIN" else 0.0
        return abs(predicted_prob - actual)
