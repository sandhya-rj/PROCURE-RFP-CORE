"""Mandatory Phase 9 tests for deal-closing execution."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Dict

from backend.database.session import AsyncSessionFactory, _configure_session_factory, init_db
from backend.models.phase9 import ComplianceStatus
from backend.models.product_state import User
from backend.services.auth_service import AuthService
from backend.services.phase9_deal_closing_service import Phase9DealClosingService


RFP_TEXT = """
TECHNICAL REQUIREMENTS
The contractor shall provide a secure cloud architecture and implementation plan.
The solution shall include integration capabilities and cybersecurity controls.

SUBMISSION REQUIREMENTS
Offerors must submit a technical volume and a management volume before the deadline.
The proposal format shall include traceability to evaluation factors.

EVALUATION CRITERIA
Evaluation factor 1 is technical approach.
Evaluation factor 2 is management and staffing.
Evaluation factor 3 is past performance relevance.
""".strip()


def _company_profile() -> Dict[str, Any]:
    return {
        "company_name": "Apex Federal Systems",
        "services": ["cloud architecture", "integration", "cybersecurity"],
        "capabilities": ["secure cloud", "technical approach", "delivery governance"],
        "certifications": ["FedRAMP", "NIST"],
        "past_performance": [
            "Delivered secure cloud modernization for a federal agency",
            "Implemented integration and cyber controls for mission systems",
        ],
        "cost_structure_notes": "Lean delivery pods with compliance-focused QA.",
    }


async def _ensure_user() -> User:
    auth = AuthService()
    unique = uuid.uuid4().hex[:8]
    email = f"phase9_{unique}@example.com"
    password = "Phase9SecurePass!"

    async with AsyncSessionFactory() as db:
        user = await auth.create_user(db, email=email, name="Phase9 User", password=password)
        await db.commit()
        return user


async def main() -> None:
    await init_db()
    _configure_session_factory()

    service = Phase9DealClosingService()
    user = await _ensure_user()

    async with AsyncSessionFactory() as db:
        first = await service.generate_execution_package(
            db=db,
            user=user,
            opportunity_id="PHASE9-OPP-001",
            rfp_text=RFP_TEXT,
            company_profile=_company_profile(),
        )

        compliance_rows = await service.get_compliance_matrix(db=db, user=user, proposal_execution_id=str(first.id))
        trace = await service.get_traceability(db=db, user=user, proposal_execution_id=str(first.id))

        # TEST 1 - PROPOSAL QUALITY
        proposal_doc = dict(first.proposal_document or {})
        required_sections = [
            "executive_summary",
            "technical_approach",
            "compliance_matrix_summary",
            "past_performance",
            "pricing_narrative",
        ]
        test1 = {
            "id": 1,
            "name": "PROPOSAL_QUALITY",
            "pass": all(bool(proposal_doc.get(k)) for k in required_sections),
            "sections_present": {k: bool(proposal_doc.get(k)) for k in required_sections},
        }

        # TEST 2 - COMPLIANCE
        all_mapped = len(compliance_rows) > 0 and all(bool(row.response_text.strip()) for row in compliance_rows)
        test2 = {
            "id": 2,
            "name": "COMPLIANCE",
            "pass": all_mapped,
            "mapped_count": len(compliance_rows),
            "missing_count": len([r for r in compliance_rows if r.status == ComplianceStatus.MISSING.value]),
        }

        # TEST 3 - TRACEABILITY
        req_links = list((trace or {}).get("requirement_links") or [])
        test3 = {
            "id": 3,
            "name": "TRACEABILITY",
            "pass": all(
                bool((trace or {}).get(section)) and "source" in (trace or {}).get(section)
                for section in [
                    "executive_summary",
                    "technical_approach",
                    "compliance_matrix_summary",
                    "past_performance",
                    "pricing_narrative",
                ]
            ) and len(req_links) > 0,
            "requirement_links": len(req_links),
        }

        # TEST 4 - CONSISTENCY
        second = await service.generate_execution_package(
            db=db,
            user=user,
            opportunity_id="PHASE9-OPP-001",
            rfp_text=RFP_TEXT,
            company_profile=_company_profile(),
        )
        test4 = {
            "id": 4,
            "name": "CONSISTENCY",
            "pass": (
                dict(first.proposal_document or {}) == dict(second.proposal_document or {})
                and int(first.missing_compliance_count or 0) == int(second.missing_compliance_count or 0)
            ),
            "first_score": int(first.predicted_evaluation_score or 0),
            "second_score": int(second.predicted_evaluation_score or 0),
        }

        # TEST 5 - LEARNING IMPROVEMENT
        await service.apply_outcome_learning(
            db=db,
            user=user,
            proposal_execution_id=str(first.id),
            outcome_status="won",
        )
        improved = await service.generate_execution_package(
            db=db,
            user=user,
            opportunity_id="PHASE9-OPP-001",
            rfp_text=RFP_TEXT,
            company_profile=_company_profile(),
        )
        test5 = {
            "id": 5,
            "name": "LEARNING",
            "pass": int(improved.predicted_evaluation_score or 0) >= int(second.predicted_evaluation_score or 0),
            "baseline_score": int(second.predicted_evaluation_score or 0),
            "improved_score": int(improved.predicted_evaluation_score or 0),
        }

        await db.commit()

        output: Dict[str, Any] = {
            "tests": [test1, test2, test3, test4, test5],
            "all_passed": all(t["pass"] for t in [test1, test2, test3, test4, test5]),
            "performance": {
                "generation_ms": int(first.generation_duration_ms or 0),
                "docx_built": bool(first.assembled_docx_path),
                "pdf_built": bool(first.assembled_pdf_path),
            },
        }

        print(json.dumps(output, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
