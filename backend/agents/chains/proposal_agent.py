"""
Proposal Generation Agent — generates full proposal drafts section by section
using LangChain chains with Ollama LLM.
"""

import json
import logging
import time
from typing import Any, Dict, List, Optional
from uuid import UUID

from langchain.chains import LLMChain

from backend.agents.chains.analysis_agent import RFPAnalysisAgent
from backend.agents.llm_provider import get_llm
from backend.agents.prompts.proposal_prompts import (
    COMPLIANCE_STATEMENT_PROMPT,
    COST_STRUCTURE_PROMPT,
    EXECUTIVE_SUMMARY_PROMPT,
    IMPLEMENTATION_TIMELINE_PROMPT,
    RISK_MITIGATION_PROMPT,
    TECHNICAL_APPROACH_PROMPT,
)
from backend.core.config import settings
from backend.core.exceptions import ProposalGenerationError
from backend.database.session import AsyncSessionFactory
from backend.models.analysis import RFPAnalysis
from backend.models.proposal import ProposalDraft, ProposalStatus
from backend.models.rfp import RFPOpportunity
from sqlalchemy import select

logger = logging.getLogger(__name__)


class ProposalGenerationAgent:
    """
    AI-powered proposal generator.
    Generates each proposal section independently for quality and robustness.
    """

    def __init__(self):
        self._llm = None

    @property
    def llm(self):
        if self._llm is None:
            self._llm = get_llm(temperature=0.3)
        return self._llm

    async def generate_full_proposal(
        self,
        opportunity_id: UUID,
        include_cost_template: bool = True,
        include_timeline: bool = True,
        company_strengths: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Generate a complete proposal draft for an opportunity.
        Returns the full proposal structure.
        """
        start_time = time.time()

        async with AsyncSessionFactory() as db:
            opp_stmt = select(RFPOpportunity).where(RFPOpportunity.id == opportunity_id)
            opp_result = await db.execute(opp_stmt)
            opp = opp_result.scalar_one_or_none()

            if not opp:
                raise ProposalGenerationError(f"Opportunity not found: {opportunity_id}")

            analysis_stmt = select(RFPAnalysis).where(
                RFPAnalysis.opportunity_id == opportunity_id
            )
            analysis_result = await db.execute(analysis_stmt)
            analysis = analysis_result.scalar_one_or_none()

        if not analysis:
            raise ProposalGenerationError(
                f"No AI analysis found for opportunity {opportunity_id}. Run analysis first.",
                {"opportunity_id": str(opportunity_id)},
            )

        logger.info("Generating proposal for opportunity %s: %s", opportunity_id, opp.title[:60])

        strengths = company_strengths or settings.company_services_list
        sections = {}

        sections["executive_summary"] = await self._generate_executive_summary(opp, analysis, strengths)
        sections["technical_approach"] = await self._generate_technical_approach(analysis)
        sections["compliance_statement"] = await self._generate_compliance_statement(analysis)

        timeline_data = None
        if include_timeline:
            timeline_data = await self._generate_timeline(opp, analysis)

        sections["risk_mitigation"] = await self._generate_risk_mitigation(opp, analysis)

        cost_data = None
        if include_cost_template:
            cost_data = await self._generate_cost_structure(opp, analysis)

        duration = round(time.time() - start_time, 2)
        all_text = " ".join(v for v in sections.values() if isinstance(v, str))
        word_count = len(all_text.split())

        proposal_data = {
            **sections,
            "implementation_timeline": timeline_data,
            "cost_structure_template": cost_data,
            "word_count": str(word_count),
            "generation_duration_seconds": duration,
            "model_name": settings.OLLAMA_MODEL,
        }

        draft_id = await self._persist_proposal(opportunity_id=opportunity_id, proposal_data=proposal_data)

        logger.info(
            "Proposal generated — opportunity=%s words=%d duration=%.1fs draft_id=%s",
            opportunity_id, word_count, duration, draft_id,
        )

        return {"draft_id": str(draft_id), "opportunity_id": str(opportunity_id), **proposal_data}

    async def _generate_executive_summary(self, opp, analysis, company_strengths):
        try:
            chain = LLMChain(llm=self.llm, prompt=EXECUTIVE_SUMMARY_PROMPT)
            return chain.run(
                rfp_title=opp.title,
                agency=opp.agency,
                contract_domain=analysis.contract_domain or "Technology",
                contract_summary=analysis.contract_summary or opp.description or "",
                technical_requirements=json.dumps((analysis.technical_requirements or [])[:5]),
                evaluation_criteria=json.dumps((analysis.evaluation_criteria or [])[:5]),
                company_name=settings.COMPANY_NAME,
                company_services=settings.COMPANY_SERVICES,
                company_clearances=settings.COMPANY_CLEARANCES,
                company_strengths=", ".join(company_strengths[:5]),
            )
        except Exception as e:
            logger.error("Executive summary generation failed: %s", e)
            return self._fallback_executive_summary(opp)

    async def _generate_technical_approach(self, analysis):
        try:
            chain = LLMChain(llm=self.llm, prompt=TECHNICAL_APPROACH_PROMPT)
            return chain.run(
                technical_requirements=json.dumps(analysis.technical_requirements or ["Provide technical solution"]),
                compliance_standards=json.dumps(analysis.compliance_standards or []),
                company_services=settings.COMPANY_SERVICES,
                company_clearances=settings.COMPANY_CLEARANCES,
            )
        except Exception as e:
            logger.error("Technical approach generation failed: %s", e)
            return "Technical approach section to be completed by the proposal team."

    async def _generate_compliance_statement(self, analysis):
        try:
            chain = LLMChain(llm=self.llm, prompt=COMPLIANCE_STATEMENT_PROMPT)
            return chain.run(
                compliance_standards=json.dumps(analysis.compliance_standards or []),
                company_clearances=settings.COMPANY_CLEARANCES,
            )
        except Exception as e:
            logger.error("Compliance statement generation failed: %s", e)
            return "Compliance statement to be completed by the compliance team."

    async def _generate_timeline(self, opp, analysis):
        try:
            chain = LLMChain(llm=self.llm, prompt=IMPLEMENTATION_TIMELINE_PROMPT)
            pop = (analysis.key_dates or {}).get("period_of_performance", "12 months")
            response = chain.run(
                rfp_title=opp.title,
                deliverables=json.dumps((analysis.deliverables or ["Project deliverables TBD"])[:8]),
                period_of_performance=pop,
            )
            helper = RFPAnalysisAgent()
            parsed = helper._parse_json_response(response, "timeline")
            return parsed.get("phases", []) if parsed else self._default_timeline()
        except Exception as e:
            logger.error("Timeline generation failed: %s", e)
            return self._default_timeline()

    async def _generate_risk_mitigation(self, opp, analysis):
        try:
            chain = LLMChain(llm=self.llm, prompt=RISK_MITIGATION_PROMPT)
            key_risks = (analysis.raw_analysis_json or {}).get("key_risks", ["Technical complexity", "Schedule risk"])
            return chain.run(
                rfp_title=opp.title,
                agency=opp.agency,
                key_risks=json.dumps(key_risks),
                technical_requirements=json.dumps((analysis.technical_requirements or [])[:5]),
            )
        except Exception as e:
            logger.error("Risk mitigation generation failed: %s", e)
            return "Risk mitigation section to be developed by the project team."

    async def _generate_cost_structure(self, opp, analysis):
        try:
            chain = LLMChain(llm=self.llm, prompt=COST_STRUCTURE_PROMPT)
            pop = (analysis.key_dates or {}).get("period_of_performance", "12 months")
            response = chain.run(
                rfp_title=opp.title,
                contract_domain=analysis.contract_domain or "Technology",
                period_of_performance=pop,
            )
            helper = RFPAnalysisAgent()
            return helper._parse_json_response(response, "cost_structure") or self._default_cost_structure()
        except Exception as e:
            logger.error("Cost structure generation failed: %s", e)
            return self._default_cost_structure()

    async def _persist_proposal(self, opportunity_id: UUID, proposal_data: Dict) -> UUID:
        async with AsyncSessionFactory() as db:
            draft = ProposalDraft(
                opportunity_id=opportunity_id,
                version="1.0",
                status=ProposalStatus.DRAFT,
                model_name=proposal_data.get("model_name"),
                generation_duration_seconds=proposal_data.get("generation_duration_seconds"),
                executive_summary=proposal_data.get("executive_summary"),
                technical_approach=proposal_data.get("technical_approach"),
                compliance_statement=proposal_data.get("compliance_statement"),
                implementation_timeline=proposal_data.get("implementation_timeline"),
                risk_mitigation=proposal_data.get("risk_mitigation"),
                cost_structure_template=proposal_data.get("cost_structure_template"),
                word_count=proposal_data.get("word_count"),
                full_proposal_json=proposal_data,
            )
            db.add(draft)
            await db.commit()
            await db.refresh(draft)
            return draft.id

    def _fallback_executive_summary(self, opp) -> str:
        return (
            f"{settings.COMPANY_NAME} is pleased to submit this proposal in response to "
            f"{opp.agency}'s {opp.title}. Our team brings deep expertise in "
            f"{settings.COMPANY_SERVICES} to deliver mission-critical solutions.\n\n"
            f"We understand the government's need and are committed to delivering "
            f"exceptional results that meet all technical and compliance requirements.\n\n"
            f"Our proven track record in government contracting, combined with our "
            f"certifications in {settings.COMPANY_CLEARANCES}, positions us as the "
            f"ideal partner for this engagement."
        )

    def _default_timeline(self) -> List[Dict]:
        return [
            {
                "phase": "Phase 1: Project Initiation",
                "duration": "Months 1-2",
                "deliverables": ["Project Management Plan", "Kickoff Meeting", "Baseline Assessment"],
                "milestones": ["Government approval of Project Management Plan"],
            },
            {
                "phase": "Phase 2: Design & Development",
                "duration": "Months 3-8",
                "deliverables": ["System Design Document", "Development Sprints", "Testing"],
                "milestones": ["CDR", "Sprint Reviews"],
            },
            {
                "phase": "Phase 3: Deployment & Transition",
                "duration": "Months 9-11",
                "deliverables": ["Production Deployment", "Training", "Documentation"],
                "milestones": ["Go-Live Approval"],
            },
            {
                "phase": "Phase 4: Operations & Maintenance",
                "duration": "Month 12+",
                "deliverables": ["Monthly Status Reports", "Help Desk Support"],
                "milestones": ["Option Year Award"],
            },
        ]

    def _default_cost_structure(self) -> Dict:
        return {
            "pricing_approach": "Firm Fixed Price with Time & Materials CLIN for optional services",
            "categories": [
                {"category": "Direct Labor", "unit": "Hours", "estimated_range": "TBD"},
                {"category": "Other Direct Costs", "unit": "Lump Sum", "estimated_range": "TBD"},
                {"category": "Indirect Costs (OH + G&A)", "unit": "Rate", "estimated_range": "TBD"},
                {"category": "Fee/Profit", "unit": "Percentage", "estimated_range": "TBD"},
            ],
            "notes": "Pricing subject to final scope agreement and contract vehicle terms.",
        }
