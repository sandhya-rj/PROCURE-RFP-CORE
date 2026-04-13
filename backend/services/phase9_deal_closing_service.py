"""Phase 9 autonomous bid execution service focused on win probability."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, List, Tuple

import fitz  # type: ignore[reportMissingImports]
from docx import Document  # type: ignore[reportMissingImports]
from sqlalchemy import and_, desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.phase9 import (
    ComplianceMatrixItem,
    ComplianceStatus,
    EvaluationSimulationRun,
    ExtractedRequirement,
    KnowledgeAsset,
    OutcomeStatus,
    ProposalExecution,
    ProposalWorkflowState,
    RequirementType,
    SubmissionWorkflowEvent,
    TemplateLearningPattern,
)
from backend.models.product_state import User


class Phase9DealClosingService:
    """Builds a contextual, traceable, submission-ready bid package."""

    def __init__(self) -> None:
        self.output_root = Path("data/proposals")
        self.output_root.mkdir(parents=True, exist_ok=True)

    async def generate_execution_package(
        self,
        db: AsyncSession,
        user: User,
        opportunity_id: str,
        rfp_text: str,
        company_profile: Dict[str, Any],
    ) -> ProposalExecution:
        start = perf_counter()

        title, agency = await self._resolve_opportunity_context(db=db, opportunity_id=opportunity_id)
        title = title or f"Opportunity {opportunity_id}"
        agency = agency or "Unknown Agency"

        requirements = self._extract_requirements(rfp_text)
        if not requirements:
            requirements = [
                {
                    "requirement_type": RequirementType.TECHNICAL.value,
                    "requirement_text": "Deliver scoped technical solution aligned to solicitation intent.",
                    "source_excerpt": rfp_text[:220],
                    "source_offset": 0,
                }
            ]

        compliance_items = self._build_compliance_matrix(requirements=requirements, company_profile=company_profile)
        proposal_document, traceability = self._generate_proposal_document(
            opportunity_id=opportunity_id,
            title=title,
            agency=agency,
            requirements=requirements,
            compliance_items=compliance_items,
            company_profile=company_profile,
        )

        pricing_strategy = self._pricing_strategy(
            title=title,
            agency=agency,
            requirements=requirements,
            company_profile=company_profile,
        )
        negotiation_intelligence = self._negotiation_intelligence(agency=agency, requirements=requirements)
        contact_intelligence = await self._contact_intelligence(db=db, opportunity_id=opportunity_id, agency=agency)

        prediction, weaknesses, reasoning = await self._evaluation_simulation(
            db=db,
            user=user,
            requirements=requirements,
            compliance_items=compliance_items,
            proposal_document=proposal_document,
        )

        missing_count = len([x for x in compliance_items if x["status"] == ComplianceStatus.MISSING.value])
        generation_duration_ms = int((perf_counter() - start) * 1000)

        row = ProposalExecution(
            user_id=user.id,
            opportunity_id=opportunity_id,
            title=title,
            agency=agency,
            workflow_state=ProposalWorkflowState.DRAFT.value,
            proposal_document=proposal_document,
            traceability=traceability,
            pricing_strategy=pricing_strategy,
            negotiation_intelligence=negotiation_intelligence,
            contact_intelligence=contact_intelligence,
            predicted_evaluation_score=prediction,
            missing_compliance_count=missing_count,
            generation_duration_ms=generation_duration_ms,
            requires_human_override=True,
        )
        db.add(row)
        await db.flush()
        await db.refresh(row)

        req_rows: List[ExtractedRequirement] = []
        for req in requirements:
            req_row = ExtractedRequirement(
                proposal_execution_id=row.id,
                requirement_type=req["requirement_type"],
                requirement_text=req["requirement_text"],
                source_excerpt=req["source_excerpt"],
                source_offset=req.get("source_offset"),
            )
            db.add(req_row)
            req_rows.append(req_row)

        await db.flush()

        req_by_index = {idx: req_row for idx, req_row in enumerate(req_rows)}
        for item in compliance_items:
            ref_idx = int(item.get("requirement_index", 0))
            mapped_requirement = req_by_index.get(ref_idx)
            if not mapped_requirement:
                continue
            db.add(
                ComplianceMatrixItem(
                    proposal_execution_id=row.id,
                    requirement_id=mapped_requirement.id,
                    response_text=item["response_text"],
                    status=item["status"],
                    red_flag=bool(item["red_flag"]),
                )
            )

        db.add(
            EvaluationSimulationRun(
                proposal_execution_id=row.id,
                predicted_score=prediction,
                weaknesses=weaknesses,
                reasoning=reasoning,
            )
        )

        await self._assemble_documents(row=row)
        db.add(
            SubmissionWorkflowEvent(
                proposal_execution_id=row.id,
                from_state=ProposalWorkflowState.DRAFT.value,
                to_state=ProposalWorkflowState.DRAFT.value,
                actor_user_id=user.id,
                reason="Proposal package generated",
            )
        )

        db.add(
            KnowledgeAsset(
                user_id=user.id,
                proposal_execution_id=row.id,
                outcome_status=OutcomeStatus.UNKNOWN.value,
                proposal_snapshot=proposal_document,
                evaluation_snapshot={
                    "predicted_score": prediction,
                    "weaknesses": weaknesses,
                    "reasoning": reasoning,
                },
            )
        )

        await db.flush()
        await db.refresh(row)
        return row

    async def transition_workflow_state(
        self,
        db: AsyncSession,
        user: User,
        proposal_execution_id: str,
        to_state: str,
        reason: str | None,
    ) -> ProposalExecution:
        row = await self._proposal_owned_by_user(db=db, user=user, proposal_execution_id=proposal_execution_id)
        target = str(to_state or "").strip().lower()
        valid = {
            ProposalWorkflowState.DRAFT.value,
            ProposalWorkflowState.REVIEW.value,
            ProposalWorkflowState.APPROVED.value,
            ProposalWorkflowState.SUBMITTED.value,
        }
        if target not in valid:
            raise ValueError("Invalid workflow state")

        if target == ProposalWorkflowState.SUBMITTED.value and row.workflow_state != ProposalWorkflowState.APPROVED.value:
            raise ValueError("Submission requires approved state and human override")

        old_state = row.workflow_state
        row.workflow_state = target
        if target == ProposalWorkflowState.SUBMITTED.value:
            row.reviewed_by = user.id
            row.submitted_at = datetime.now(timezone.utc)

        db.add(
            SubmissionWorkflowEvent(
                proposal_execution_id=row.id,
                from_state=old_state,
                to_state=target,
                actor_user_id=user.id,
                reason=reason,
            )
        )
        await db.flush()
        await db.refresh(row)
        return row

    async def apply_outcome_learning(
        self,
        db: AsyncSession,
        user: User,
        proposal_execution_id: str,
        outcome_status: str,
    ) -> ProposalExecution:
        row = await self._proposal_owned_by_user(db=db, user=user, proposal_execution_id=proposal_execution_id)
        outcome = str(outcome_status or "").lower().strip()
        if outcome not in {OutcomeStatus.WON.value, OutcomeStatus.LOST.value}:
            raise ValueError("Outcome must be won or lost")

        row.outcome_status = outcome

        pattern_keys = self._extract_pattern_keys(row.proposal_document)
        for key in pattern_keys:
            stmt = select(TemplateLearningPattern).where(
                and_(
                    TemplateLearningPattern.user_id == user.id,
                    TemplateLearningPattern.pattern_key == key,
                )
            )
            pattern = (await db.execute(stmt)).scalar_one_or_none()
            if pattern is None:
                pattern = TemplateLearningPattern(
                    user_id=user.id,
                    pattern_key=key,
                    pattern_metadata={"source": "phase9_template_learning"},
                )
                db.add(pattern)

            if outcome == OutcomeStatus.WON.value:
                pattern.win_count = int(pattern.win_count or 0) + 1
            else:
                pattern.loss_count = int(pattern.loss_count or 0) + 1

            pattern.weight = int(pattern.win_count or 0) - int(pattern.loss_count or 0)

        knowledge_stmt = select(KnowledgeAsset).where(KnowledgeAsset.proposal_execution_id == row.id)
        asset = (await db.execute(knowledge_stmt)).scalar_one_or_none()
        if asset is not None:
            asset.outcome_status = outcome

        await db.flush()
        await db.refresh(row)
        return row

    async def get_compliance_matrix(self, db: AsyncSession, user: User, proposal_execution_id: str) -> List[ComplianceMatrixItem]:
        row = await self._proposal_owned_by_user(db=db, user=user, proposal_execution_id=proposal_execution_id)
        stmt = (
            select(ComplianceMatrixItem)
            .where(ComplianceMatrixItem.proposal_execution_id == row.id)
            .order_by(ComplianceMatrixItem.created_at.asc())
        )
        return list((await db.execute(stmt)).scalars().all())

    async def get_traceability(self, db: AsyncSession, user: User, proposal_execution_id: str) -> Dict[str, Any]:
        row = await self._proposal_owned_by_user(db=db, user=user, proposal_execution_id=proposal_execution_id)
        return dict(row.traceability or {})

    async def latest_evaluation(self, db: AsyncSession, user: User, proposal_execution_id: str) -> EvaluationSimulationRun:
        row = await self._proposal_owned_by_user(db=db, user=user, proposal_execution_id=proposal_execution_id)
        stmt = (
            select(EvaluationSimulationRun)
            .where(EvaluationSimulationRun.proposal_execution_id == row.id)
            .order_by(desc(EvaluationSimulationRun.created_at))
            .limit(1)
        )
        eval_row = (await db.execute(stmt)).scalar_one_or_none()
        if eval_row is None:
            raise ValueError("No evaluation found")
        return eval_row

    async def get_execution(self, db: AsyncSession, user: User, proposal_execution_id: str) -> ProposalExecution:
        return await self._proposal_owned_by_user(db=db, user=user, proposal_execution_id=proposal_execution_id)

    async def _resolve_opportunity_context(self, db: AsyncSession, opportunity_id: str) -> Tuple[str | None, str | None]:
        stmt = text(
            """
            SELECT title, agency
            FROM opportunities
            WHERE opportunity_id = :opportunity_id
            LIMIT 1
            """
        )
        row = (await db.execute(stmt, {"opportunity_id": opportunity_id})).mappings().first()
        if row:
            return str(row.get("title") or ""), str(row.get("agency") or "")
        return None, None

    def _extract_requirements(self, rfp_text: str) -> List[Dict[str, Any]]:
        lines = [ln.strip() for ln in (rfp_text or "").splitlines() if ln.strip()]
        requirements: List[Dict[str, Any]] = []

        tech_keys = ["shall", "technical", "architecture", "implementation", "security", "integration"]
        submission_keys = ["submit", "deadline", "proposal", "format", "volume", "page", "due"]
        eval_keys = ["evaluation", "factor", "criteria", "scored", "rating", "best value"]

        for idx, line in enumerate(lines):
            lowered = line.lower()
            req_type = None
            if any(k in lowered for k in eval_keys):
                req_type = RequirementType.EVALUATION.value
            elif any(k in lowered for k in submission_keys):
                req_type = RequirementType.SUBMISSION.value
            elif any(k in lowered for k in tech_keys):
                req_type = RequirementType.TECHNICAL.value

            if not req_type:
                continue

            requirements.append(
                {
                    "requirement_type": req_type,
                    "requirement_text": line,
                    "source_excerpt": line[:280],
                    "source_offset": idx,
                }
            )

        if len(requirements) > 80:
            requirements = requirements[:80]
        return requirements

    def _build_compliance_matrix(self, requirements: List[Dict[str, Any]], company_profile: Dict[str, Any]) -> List[Dict[str, Any]]:
        profile_tokens = self._profile_tokens(company_profile)
        matrix: List[Dict[str, Any]] = []

        for idx, req in enumerate(requirements):
            req_text = str(req.get("requirement_text") or "")
            req_tokens = set(re.findall(r"[a-zA-Z0-9]{3,}", req_text.lower()))
            overlap = profile_tokens.intersection(req_tokens)

            status = ComplianceStatus.MISSING.value
            if len(overlap) >= 2:
                status = ComplianceStatus.COMPLIANT.value
            elif len(overlap) == 1:
                status = ComplianceStatus.PARTIAL.value

            response_text = self._compliance_response(req_text=req_text, status=status, company_profile=company_profile)
            matrix.append(
                {
                    "requirement_index": idx,
                    "response_text": response_text,
                    "status": status,
                    "red_flag": status == ComplianceStatus.MISSING.value,
                }
            )

        return matrix

    def _generate_proposal_document(
        self,
        opportunity_id: str,
        title: str,
        agency: str,
        requirements: List[Dict[str, Any]],
        compliance_items: List[Dict[str, Any]],
        company_profile: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        company_name = str(company_profile.get("company_name") or "Company")
        services = company_profile.get("services") or []
        capabilities = company_profile.get("capabilities") or []
        past_perf = company_profile.get("past_performance") or []

        eval_requirements = [r for r in requirements if r["requirement_type"] == RequirementType.EVALUATION.value]
        missing = [x for x in compliance_items if x["status"] == ComplianceStatus.MISSING.value]

        executive_summary = (
            f"{company_name} proposes a mission-aligned response for {title} issued by {agency}. "
            f"This bid is structured to maximize evaluation performance against {max(1, len(eval_requirements))} identified criteria "
            f"while reducing compliance risk through explicit requirement mapping and traceable responses."
        )

        technical_approach = (
            f"Technical approach is centered on deterministic delivery of {', '.join(services[:4]) or 'required services'} "
            f"with capability emphasis on {', '.join(capabilities[:5]) or 'execution controls'}. "
            f"Each workstream is linked to extracted technical requirements and sequenced for deadline reliability."
        )

        compliance_matrix_summary = (
            f"Compliance posture: {len(compliance_items) - len(missing)} of {len(compliance_items)} requirements are compliant or partial. "
            f"Missing items ({len(missing)}) are flagged as red-risk and require pre-submission remediation."
        )

        past_performance_narrative = (
            "; ".join(past_perf[:3])
            if past_perf
            else f"{company_name} will present relevant past performance narratives mapped to {agency} mission outcomes."
        )

        pricing_narrative = (
            "Pricing strategy uses value-based positioning, risk-adjusted scope framing, and transparent assumptions. "
            "No synthetic rates or fabricated amounts are introduced; narrative remains strategy-only until priced artifacts are approved."
        )

        proposal_document = {
            "executive_summary": executive_summary,
            "technical_approach": technical_approach,
            "compliance_matrix_summary": compliance_matrix_summary,
            "past_performance": past_performance_narrative,
            "pricing_narrative": pricing_narrative,
        }

        traceability = {
            "executive_summary": {
                "source": "rfp_text + opportunity metadata",
                "inputs": ["title", "agency", "evaluation_requirements"],
                "reasoning": "Prioritize evaluation alignment and risk reduction to increase win probability.",
            },
            "technical_approach": {
                "source": "technical requirements + company capabilities",
                "inputs": ["requirements", "services", "capabilities"],
                "reasoning": "Match technical claims directly to requirement language.",
            },
            "compliance_matrix_summary": {
                "source": "compliance matrix engine",
                "inputs": ["requirement_to_response_status"],
                "reasoning": "Red flags are surfaced before submission to avoid disqualification.",
            },
            "past_performance": {
                "source": "company profile",
                "inputs": ["past_performance"],
                "reasoning": "Use evidence-backed delivery history for evaluator confidence.",
            },
            "pricing_narrative": {
                "source": "scope + cost strategy notes",
                "inputs": ["requirements", "cost_structure_notes"],
                "reasoning": "Position price for competitiveness without fabricated values.",
            },
            "requirement_links": [
                {
                    "index": idx,
                    "requirement_type": req["requirement_type"],
                    "requirement_text": req["requirement_text"],
                    "source_excerpt": req["source_excerpt"],
                }
                for idx, req in enumerate(requirements[:80])
            ],
            "opportunity_id": opportunity_id,
        }

        return proposal_document, traceability

    def _pricing_strategy(self, title: str, agency: str, requirements: List[Dict[str, Any]], company_profile: Dict[str, Any]) -> Dict[str, Any]:
        scope_size = len(requirements)
        tier = "targeted" if scope_size < 12 else "comprehensive" if scope_size < 35 else "enterprise"
        return {
            "positioning": f"{tier} value positioning for {title} at {agency}",
            "logic": [
                "Align price narrative to evaluated outcomes and mission risk reduction",
                "Highlight delivery certainty and compliance readiness as cost justifiers",
                "Avoid numeric fabrication; produce narrative-only strategy pending approved pricing model",
            ],
            "cost_structure_notes": str(company_profile.get("cost_structure_notes") or "No cost structure notes provided."),
        }

    def _negotiation_intelligence(self, agency: str, requirements: List[Dict[str, Any]]) -> Dict[str, Any]:
        eval_count = len([x for x in requirements if x["requirement_type"] == RequirementType.EVALUATION.value])
        submission_count = len([x for x in requirements if x["requirement_type"] == RequirementType.SUBMISSION.value])
        return {
            "leverage_points": [
                f"Demonstrable requirement traceability for {agency}",
                "Compliance risk transparency with remediation plan",
                "Execution timeline confidence with measurable milestones",
            ],
            "agency_priorities": [
                "Low execution risk",
                "Deadline reliability",
                "Evaluation-criteria alignment",
            ],
            "risk_areas": [
                f"Evaluation density: {eval_count} criteria-like lines extracted",
                f"Submission complexity: {submission_count} procedural lines extracted",
            ],
        }

    async def _contact_intelligence(self, db: AsyncSession, opportunity_id: str, agency: str) -> Dict[str, Any]:
        stmt = text(
            """
            SELECT agency, source_url
            FROM opportunities
            WHERE opportunity_id = :opportunity_id
            LIMIT 1
            """
        )
        row = (await db.execute(stmt, {"opportunity_id": opportunity_id})).mappings().first()
        source_url = str(row.get("source_url") or "") if row else ""

        return {
            "contracting_officer": "To be confirmed from official solicitation contact block",
            "stakeholders": [
                f"{agency} procurement office",
                "Technical evaluation board",
            ],
            "contact_strategy": [
                "Use formal Q&A channel listed in the solicitation",
                "Anchor communications to requirement IDs and compliance evidence",
                "Escalate clarification requests before submission lock",
            ],
            "outreach_plan": {
                "primary_channel": "Solicitation-authorized communication path",
                "source_url": source_url,
            },
        }

    async def _evaluation_simulation(
        self,
        db: AsyncSession,
        user: User,
        requirements: List[Dict[str, Any]],
        compliance_items: List[Dict[str, Any]],
        proposal_document: Dict[str, Any],
    ) -> Tuple[int, List[str], List[str]]:
        total = max(1, len(compliance_items))
        compliant = len([x for x in compliance_items if x["status"] == ComplianceStatus.COMPLIANT.value])
        partial = len([x for x in compliance_items if x["status"] == ComplianceStatus.PARTIAL.value])
        missing = len([x for x in compliance_items if x["status"] == ComplianceStatus.MISSING.value])

        base_score = int((compliant / total) * 70 + (partial / total) * 20)

        template_bonus = await self._template_learning_bonus(db=db, user_id=str(user.id), proposal_document=proposal_document)
        predicted = max(0, min(100, base_score + template_bonus - (missing * 5)))

        weaknesses = []
        if missing:
            weaknesses.append(f"{missing} requirements are marked missing and are disqualification risks")
        if partial:
            weaknesses.append(f"{partial} requirements are only partially covered")
        if predicted < 70:
            weaknesses.append("Predicted evaluator confidence is below competitive threshold")

        reasoning = [
            f"Compliance coverage drives {base_score} base points",
            f"Template learning contribution: {template_bonus}",
            f"Missing requirement penalty applied: {missing * 5}",
        ]

        _ = requirements
        return predicted, weaknesses, reasoning

    async def _template_learning_bonus(self, db: AsyncSession, user_id: str, proposal_document: Dict[str, Any]) -> int:
        keys = self._extract_pattern_keys(proposal_document)
        if not keys:
            return 0

        stmt = select(TemplateLearningPattern).where(
            and_(
                TemplateLearningPattern.user_id == user_id,
                TemplateLearningPattern.pattern_key.in_(keys),
            )
        )
        rows = list((await db.execute(stmt)).scalars().all())
        if not rows:
            return 0

        raw = sum(int(r.weight or 0) for r in rows)
        if raw <= 0:
            return 0
        return min(15, raw)

    async def _assemble_documents(self, row: ProposalExecution) -> None:
        out_dir = self.output_root / str(row.user_id) / str(row.id)
        out_dir.mkdir(parents=True, exist_ok=True)

        docx_path = out_dir / "proposal_package.docx"
        pdf_path = out_dir / "proposal_package.pdf"

        proposal = dict(row.proposal_document or {})

        document = Document()
        document.add_heading(f"Proposal Package - {row.title}", level=1)
        document.add_paragraph(f"Agency: {row.agency}")
        document.add_paragraph(f"Opportunity ID: {row.opportunity_id}")

        sections = [
            ("Executive Summary", proposal.get("executive_summary", "")),
            ("Technical Approach", proposal.get("technical_approach", "")),
            ("Compliance Matrix Summary", proposal.get("compliance_matrix_summary", "")),
            ("Past Performance", proposal.get("past_performance", "")),
            ("Pricing Narrative", proposal.get("pricing_narrative", "")),
        ]
        for title, body in sections:
            document.add_heading(title, level=2)
            document.add_paragraph(str(body or ""))

        document.save(docx_path)

        pdf = fitz.open()
        page = pdf.new_page()
        text_blocks = [
            f"Proposal Package - {row.title}",
            f"Agency: {row.agency}",
            f"Opportunity ID: {row.opportunity_id}",
            "",
        ]
        for title, body in sections:
            text_blocks.append(title)
            text_blocks.append(str(body or ""))
            text_blocks.append("")

        page.insert_textbox(fitz.Rect(40, 40, 555, 790), "\n".join(text_blocks), fontsize=10)
        pdf.save(pdf_path)
        pdf.close()

        row.assembled_docx_path = str(docx_path)
        row.assembled_pdf_path = str(pdf_path)

    def _profile_tokens(self, company_profile: Dict[str, Any]) -> set[str]:
        tokens: set[str] = set()
        for key in ["company_name", "services", "capabilities", "certifications", "past_performance"]:
            value = company_profile.get(key)
            if isinstance(value, list):
                blob = " ".join(str(v) for v in value)
            else:
                blob = str(value or "")
            tokens.update(re.findall(r"[a-zA-Z0-9]{3,}", blob.lower()))
        return tokens

    def _compliance_response(self, req_text: str, status: str, company_profile: Dict[str, Any]) -> str:
        company = str(company_profile.get("company_name") or "The team")
        if status == ComplianceStatus.COMPLIANT.value:
            return f"{company} provides direct evidence and implementation mapping for: {req_text}"
        if status == ComplianceStatus.PARTIAL.value:
            return f"{company} partially addresses this requirement and will add targeted artifacts before submission: {req_text}"
        return f"Requirement currently missing explicit evidence; red-flag remediation plan required pre-submission: {req_text}"

    def _extract_pattern_keys(self, proposal_document: Dict[str, Any]) -> List[str]:
        keys = []
        text_blob = " ".join(str(v) for v in proposal_document.values()).lower()
        if "compliance" in text_blob:
            keys.append("compliance_forward_narrative")
        if "timeline" in text_blob or "milestone" in text_blob:
            keys.append("timeline_confidence_language")
        if "mission" in text_blob or "agency" in text_blob:
            keys.append("agency_mission_alignment")
        return keys

    async def _proposal_owned_by_user(self, db: AsyncSession, user: User, proposal_execution_id: str) -> ProposalExecution:
        stmt = select(ProposalExecution).where(
            and_(ProposalExecution.id == proposal_execution_id, ProposalExecution.user_id == user.id)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise ValueError("Proposal execution not found")
        return row
