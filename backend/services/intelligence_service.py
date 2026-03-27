"""
Contract Intelligence Engine — scores, ranks, and classifies procurement opportunities.
Combines AI scoring with rule-based signals for robust recommendations.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.chains.analysis_agent import RFPAnalysisAgent
from backend.core.config import settings
from backend.core.exceptions import ScoringError
from backend.database.session import AsyncSessionFactory
from backend.models.analysis import RFPAnalysis
from backend.models.rfp import ContractDomain, OpportunityStatus, RFPOpportunity
from backend.models.proposal import ProposalStatus

logger = logging.getLogger(__name__)


# Score weight configuration
SCORING_WEIGHTS = {
    "service_alignment": 0.40,
    "compliance": 0.25,
    "contract_value": 0.15,
    "deadline_feasibility": 0.20,
}


class ContractIntelligenceEngine:
    """
    Multi-factor scoring engine for procurement opportunities.

    Scoring factors:
    1. Service alignment — how well company offerings match requirements (weight: 40%)
    2. Compliance compatibility — certifications vs required standards (weight: 25%)
    3. Contract value — attractiveness based on estimated value (weight: 15%)
    4. Deadline feasibility — time to prepare proposal (weight: 20%)
    """

    def __init__(self):
        self.company_services = set(s.lower() for s in settings.company_services_list)
        self.company_clearances = set(c.lower() for c in settings.company_clearances_list)
        self.analysis_agent = RFPAnalysisAgent()

    async def score_opportunity(
        self,
        opportunity_id: UUID,
        force_reanalysis: bool = False,
    ) -> Dict[str, Any]:
        """
        Full scoring pipeline for a single opportunity.
        Runs AI analysis if needed, then applies intelligence scoring.
        """
        async with AsyncSessionFactory() as db:
            # Load opportunity
            stmt = select(RFPOpportunity).where(RFPOpportunity.id == opportunity_id)
            result = await db.execute(stmt)
            opp = result.scalar_one_or_none()

            if not opp:
                raise ScoringError(f"Opportunity not found: {opportunity_id}")

            # Check if already analyzed
            if opp.ai_analyzed and not force_reanalysis:
                analysis_stmt = select(RFPAnalysis).where(
                    RFPAnalysis.opportunity_id == opportunity_id
                )
                analysis_result = await db.execute(analysis_stmt)
                existing = analysis_result.scalar_one_or_none()
                if existing and existing.overall_relevance_score is not None:
                    return self._format_score_result(opp, existing)

            # Run AI analysis
            metadata = {
                "title": opp.title,
                "agency": opp.agency,
                "description": opp.description,
                "submission_deadline": opp.submission_deadline,
            }
            context_text, document_fallback_used = await self._build_resilient_context_text(db, opp)
            reliability = {
                "document_fallback_used": document_fallback_used,
                "llm_fallback_used": False,
                "vector_fallback_used": False,
            }

            try:
                ai_result = await self.analysis_agent.analyze_opportunity(
                    opportunity_id=opportunity_id,
                    document_text=context_text,
                    opportunity_metadata=metadata,
                )
            except Exception as e:
                logger.warning("AI analysis failed for %s: %s — using rule-based scoring", opportunity_id, e)
                ai_result = self._build_rule_based_ai_fallback(opp, context_text)
                reliability["llm_fallback_used"] = True

            if not isinstance(ai_result, dict):
                ai_result = self._build_rule_based_ai_fallback(opp, context_text)
                reliability["llm_fallback_used"] = True

            ai_result.setdefault("contract_summary", self._build_fallback_text(opp))
            ai_result.setdefault("technical_requirements", [])
            ai_result.setdefault("compliance_standards", [])
            ai_result.setdefault("evaluation_criteria", [])
            ai_result.setdefault("deliverables", [])
            ai_result.setdefault("key_dates", {})
            ai_result.setdefault("contract_domain", "Other")
            ai_result.setdefault("domain_confidence", 0.5)
            ai_result.setdefault("scoring_rationale", "Deterministic fallback scoring pathway used")
            reliability["vector_fallback_used"] = bool(ai_result.get("vector_fallback_used", False))
            ai_result["reliability"] = reliability

            # Apply rule-based scoring overlay
            rule_scores = self._compute_rule_based_scores(opp, ai_result)

            # Merge AI + rule-based scores
            final_scores = self._merge_scores(ai_result, rule_scores)

            # Determine recommendation
            recommendation = self._determine_recommendation(final_scores["overall_relevance_score"])

            # Determine domain
            domain_str = ai_result.get("contract_domain", "Other")
            try:
                domain = ContractDomain(domain_str)
            except ValueError:
                domain = ContractDomain.OTHER

            # Persist analysis
            analysis = await self._persist_analysis(
                db=db,
                opportunity=opp,
                ai_result=ai_result,
                final_scores=final_scores,
                recommendation=recommendation,
            )

            # Update opportunity record
            opp.ai_analyzed = True
            opp.relevance_score = final_scores["overall_relevance_score"]
            opp.recommendation = recommendation
            if domain:
                opp.domain = domain

            await db.commit()
            await db.refresh(analysis)

            return self._format_score_result(opp, analysis)

    async def _build_resilient_context_text(self, db: AsyncSession, opp: RFPOpportunity) -> Tuple[str, bool]:
        """Use extracted document text when available, otherwise metadata fallback text."""
        from backend.models.rfp import RFPDocument

        stmt = (
            select(RFPDocument)
            .where(RFPDocument.opportunity_id == opp.id)
            .order_by(RFPDocument.created_at.asc())
            .limit(5)
        )
        result = await db.execute(stmt)
        docs = result.scalars().all()

        text_parts: List[str] = []
        for doc in docs:
            raw = (doc.raw_text or "").strip()
            if raw:
                text_parts.append(raw[:6000])

        if text_parts:
            return "\n\n".join(text_parts), False
        return self._build_fallback_text(opp), True

    def _build_rule_based_ai_fallback(self, opp: RFPOpportunity, context_text: str) -> Dict[str, Any]:
        """Provide deterministic analysis payload when LLM path is unavailable."""
        title = (opp.title or "").lower()
        desc = (opp.description or "").lower()
        text = f"{title} {desc} {context_text.lower()}"

        technical_requirements = []
        for keyword in ["cloud", "cyber", "data", "integration", "api", "kubernetes", "security"]:
            if keyword in text:
                technical_requirements.append(keyword)

        compliance = []
        for keyword in ["far", "dfars", "fedramp", "cmmc", "nist", "hipaa", "soc"]:
            if keyword in text:
                compliance.append(keyword.upper())

        domain = "Other"
        if any(k in text for k in ["defense", "dod", "cmmc", "dfars"]):
            domain = "Defense"
        elif any(k in text for k in ["it", "cloud", "software", "digital"]):
            domain = "IT"

        return {
            "contract_summary": self._build_fallback_text(opp),
            "technical_requirements": technical_requirements,
            "compliance_standards": compliance,
            "evaluation_criteria": ["Technical approach", "Management plan", "Price"],
            "deliverables": ["Proposal volumes", "Compliance matrix"],
            "key_dates": {},
            "contract_domain": domain,
            "domain_confidence": 0.45,
            "scoring_rationale": "Rule-based fallback analysis generated due AI/vector unavailability",
            "vector_fallback_used": True,
        }

    def _compute_rule_based_scores(
        self,
        opp: RFPOpportunity,
        ai_result: Dict,
    ) -> Dict[str, float]:
        """
        Rule-based scoring signals to supplement AI scoring.
        More deterministic and fast.
        """
        # Service alignment — keyword matching
        service_score = self._score_service_alignment(opp, ai_result)

        # Compliance compatibility
        compliance_score = self._score_compliance(ai_result)

        # Contract value
        value_score = self._score_contract_value(opp, ai_result)

        # Deadline feasibility
        deadline_score = self._score_deadline_feasibility(opp)

        # Weighted overall
        overall = (
            service_score * SCORING_WEIGHTS["service_alignment"]
            + compliance_score * SCORING_WEIGHTS["compliance"]
            + value_score * SCORING_WEIGHTS["contract_value"]
            + deadline_score * SCORING_WEIGHTS["deadline_feasibility"]
        )

        return {
            "service_alignment_score": round(service_score, 2),
            "compliance_score": round(compliance_score, 2),
            "value_score": round(value_score, 2),
            "deadline_score": round(deadline_score, 2),
            "overall_relevance_score": round(overall, 2),
        }

    def _score_service_alignment(self, opp: RFPOpportunity, ai_result: Dict) -> float:
        """Score service alignment using keyword matching."""
        score = 0.0
        text_to_check = " ".join([
            opp.title or "",
            opp.description or "",
            opp.naics_code or "",
            ai_result.get("contract_domain", ""),
            " ".join(ai_result.get("technical_requirements", [])),
        ]).lower()

        matched_services = 0
        for service in self.company_services:
            service_keywords = service.lower().split()
            if any(kw in text_to_check for kw in service_keywords):
                matched_services += 1

        if self.company_services:
            match_ratio = matched_services / len(self.company_services)
            score = min(10.0, match_ratio * 12)  # Scale to 0-10

        # Bonus for exact domain match
        domain_str = ai_result.get("contract_domain", "").lower()
        if any(svc in domain_str for svc in self.company_services):
            score = min(10.0, score + 1.5)

        return max(0.0, min(10.0, score))

    def _score_compliance(self, ai_result: Dict) -> float:
        """Score compliance compatibility."""
        if not ai_result:
            return 5.0  # Neutral if no AI data

        required_compliance = [
            c.lower() for c in ai_result.get("compliance_standards", [])
        ]

        if not required_compliance:
            return 8.0  # High score if no compliance required

        matched = 0
        for req in required_compliance:
            req_words = re.split(r"\s+|-", req)
            for clearance in self.company_clearances:
                clearance_words = re.split(r"\s+|-", clearance)
                if any(w in clearance for w in req_words) or any(c in req for c in clearance_words):
                    matched += 1
                    break

        ratio = matched / len(required_compliance)
        return round(min(10.0, ratio * 10), 2)

    def _score_contract_value(self, opp: RFPOpportunity, ai_result: Dict) -> float:
        """Score contract value attractiveness."""
        value = opp.estimated_value or ai_result.get("estimated_value")

        if not value:
            return 5.0  # Neutral if unknown

        try:
            value = float(value)
        except (TypeError, ValueError):
            return 5.0

        # Value tiers (in USD)
        if value >= 10_000_000:
            return 10.0
        elif value >= 5_000_000:
            return 8.5
        elif value >= 1_000_000:
            return 7.0
        elif value >= 500_000:
            return 5.5
        elif value >= 100_000:
            return 4.0
        else:
            return 2.0

    def _score_deadline_feasibility(self, opp: RFPOpportunity) -> float:
        """Score based on days available to prepare proposal."""
        if not opp.submission_deadline:
            return 7.0  # Assume adequate time

        now = datetime.now(timezone.utc)
        deadline = opp.submission_deadline
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)

        days_remaining = (deadline - now).days

        if days_remaining < 0:
            return 0.0  # Already expired
        elif days_remaining < 7:
            return 1.0  # Very tight
        elif days_remaining < 14:
            return 3.0  # Tight
        elif days_remaining < 21:
            return 5.0  # Moderate
        elif days_remaining < 30:
            return 7.0  # Comfortable
        elif days_remaining < 60:
            return 9.0  # Ideal
        else:
            return 8.0  # Long-term — good but track carefully

    def _merge_scores(
        self,
        ai_scores: Dict,
        rule_scores: Dict,
    ) -> Dict[str, float]:
        """Merge AI scores and rule-based scores (AI takes priority if available)."""
        merged = dict(rule_scores)

        # Use AI scores if they exist and are valid
        ai_fields = [
            "service_alignment_score",
            "compliance_score",
            "value_score",
            "deadline_score",
            "overall_relevance_score",
        ]
        for field in ai_fields:
            ai_val = ai_scores.get(field)
            if ai_val is not None:
                try:
                    float_val = float(ai_val)
                    if 0 <= float_val <= 10:
                        # Blend AI (70%) + rule-based (30%)
                        rule_val = rule_scores.get(field, 5.0)
                        merged[field] = round(float_val * 0.7 + rule_val * 0.3, 2)
                except (TypeError, ValueError):
                    pass

        return merged

    def _determine_recommendation(self, score: float) -> str:
        """Map overall score to bid recommendation."""
        if score >= 7.5:
            return "BID"
        elif score >= 5.0:
            return "REVIEW"
        else:
            return "NO_BID"

    def _build_fallback_text(self, opp: RFPOpportunity) -> str:
        """Build fallback document text from opportunity metadata."""
        parts = [
            f"Title: {opp.title}",
            f"Agency: {opp.agency}",
        ]
        if opp.description:
            parts.append(f"Description: {opp.description}")
        if opp.naics_code:
            parts.append(f"NAICS Code: {opp.naics_code}")
        return "\n\n".join(parts)

    async def _persist_analysis(
        self,
        db: AsyncSession,
        opportunity: RFPOpportunity,
        ai_result: Dict,
        final_scores: Dict,
        recommendation: str,
    ) -> RFPAnalysis:
        """Save or update analysis record in database."""
        def _coerce_float(value: Any) -> float | None:
            try:
                if value is None:
                    return None
                return float(value)
            except (TypeError, ValueError):
                return None

        # Remove existing
        existing_stmt = select(RFPAnalysis).where(
            RFPAnalysis.opportunity_id == opportunity.id
        )
        existing_result = await db.execute(existing_stmt)
        existing = existing_result.scalar_one_or_none()
        if existing:
            await db.delete(existing)
            await db.flush()

        analysis = RFPAnalysis(
            opportunity_id=opportunity.id,
            model_name=settings.OLLAMA_MODEL,
            contract_summary=ai_result.get("contract_summary"),
            technical_requirements=ai_result.get("technical_requirements", []),
            compliance_standards=ai_result.get("compliance_standards", []),
            evaluation_criteria=ai_result.get("evaluation_criteria", []),
            deliverables=ai_result.get("deliverables", []),
            key_dates=ai_result.get("key_dates", {}),
            contract_domain=ai_result.get("contract_domain"),
            domain_confidence=_coerce_float(ai_result.get("domain_confidence")),
            service_alignment_score=_coerce_float(final_scores.get("service_alignment_score")),
            compliance_score=_coerce_float(final_scores.get("compliance_score")),
            value_score=_coerce_float(final_scores.get("value_score")),
            deadline_score=_coerce_float(final_scores.get("deadline_score")),
            overall_relevance_score=_coerce_float(final_scores.get("overall_relevance_score")),
            recommendation=recommendation,
            scoring_rationale=ai_result.get("scoring_rationale"),
            analysis_duration_seconds=_coerce_float(ai_result.get("analysis_duration_seconds")),
            raw_analysis_json={**ai_result, **final_scores},
        )
        db.add(analysis)
        return analysis

    def _format_score_result(
        self,
        opp: RFPOpportunity,
        analysis: RFPAnalysis,
    ) -> Dict[str, Any]:
        """Format the final scoring result for API response."""
        return {
            "opportunity_id": str(opp.id),
            "title": opp.title,
            "agency": opp.agency,
            "match_score": analysis.overall_relevance_score,
            "recommendation": analysis.recommendation,
            "service_alignment_score": analysis.service_alignment_score,
            "compliance_score": analysis.compliance_score,
            "value_score": analysis.value_score,
            "deadline_score": analysis.deadline_score,
            "contract_domain": analysis.contract_domain,
            "contract_summary": analysis.contract_summary,
            "key_strengths": [],
            "key_risks": [],
            "scoring_rationale": analysis.scoring_rationale,
        }

    async def get_top_recommendations(
        self,
        limit: int = 20,
        min_score: float = 7.0,
    ) -> List[Dict[str, Any]]:
        """Get top scored opportunities for dashboard."""
        async with AsyncSessionFactory() as db:
            stmt = (
                select(RFPOpportunity)
                .where(
                    RFPOpportunity.status == OpportunityStatus.ACTIVE,
                    RFPOpportunity.ai_analyzed == True,
                    RFPOpportunity.relevance_score >= min_score,
                )
                .order_by(desc(RFPOpportunity.relevance_score))
                .limit(limit)
            )
            result = await db.execute(stmt)
            opps = result.scalars().all()

            return [
                {
                    "opportunity_id": str(o.id),
                    "title": o.title,
                    "agency": o.agency,
                    "domain": o.domain.value if o.domain else None,
                    "relevance_score": o.relevance_score,
                    "recommendation": o.recommendation,
                    "submission_deadline": o.submission_deadline.isoformat() if o.submission_deadline else None,
                    "estimated_value": o.estimated_value,
                    "source": o.source.value,
                }
                for o in opps
            ]


import re  # noqa: E402 — needed for _score_compliance
