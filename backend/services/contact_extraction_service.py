"""
Deterministic contact extraction using regex and heuristics.
"""

import re
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.company import OpportunityContact
from backend.models.rfp import RFPOpportunity


EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b")

# Lightweight person-name hint around contact markers.
NAME_HINT_RE = re.compile(
    r"(?:point\s+of\s+contact|contact|contracting\s+officer|procurement\s+specialist)\s*[:\-]?\s*([A-Z][a-z]+\s+[A-Z][a-z]+)",
    re.IGNORECASE,
)

# Very small org suffix heuristic.
ORG_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9&.,\-\s]{2,80}\s(?:Agency|Department|Office|Administration|Bureau|Authority|Commission|LLC|Inc|Corporation|Corp))\b"
)


class ContactExtractionService:
    """Regex + heuristic extractor with DB persistence and merge semantics."""

    @staticmethod
    def extract_from_text(text: str) -> Dict[str, Optional[object]]:
        if not text:
            return {
                "emails": [],
                "phone_numbers": [],
                "contact_name": None,
                "organization_name": None,
                "confidence": "low",
            }

        emails = sorted(set(m.group(0).strip().lower() for m in EMAIL_RE.finditer(text)))[:10]
        phones = sorted(set(ContactExtractionService._normalize_phone(m.group(0)) for m in PHONE_RE.finditer(text)))[:10]

        name_match = NAME_HINT_RE.search(text)
        contact_name = name_match.group(1).strip() if name_match else None

        org_match = ORG_RE.search(text)
        organization_name = org_match.group(1).strip() if org_match else None

        signal_count = (1 if emails else 0) + (1 if phones else 0) + (1 if contact_name else 0)
        confidence = "high" if signal_count >= 2 else ("medium" if signal_count == 1 else "low")

        return {
            "emails": emails,
            "phone_numbers": phones,
            "contact_name": contact_name,
            "organization_name": organization_name,
            "confidence": confidence,
        }

    @staticmethod
    async def merge_and_persist(
        db: AsyncSession,
        opportunity_id: UUID,
        extracted: Dict[str, Optional[object]],
    ) -> OpportunityContact:
        opp_stmt = select(RFPOpportunity).where(RFPOpportunity.id == opportunity_id)
        opp_result = await db.execute(opp_stmt)
        opp = opp_result.scalar_one_or_none()
        if opp is None:
            raise ValueError(f"Opportunity not found: {opportunity_id}")

        # Merge deterministic extraction with existing source fields.
        merged_name = opp.primary_contact_name or extracted.get("contact_name")
        merged_org = extracted.get("organization_name") or opp.agency

        extracted_emails = extracted.get("emails") or []
        if opp.primary_contact_email and opp.primary_contact_email not in extracted_emails:
            extracted_emails = [opp.primary_contact_email] + list(extracted_emails)

        extracted_phones = extracted.get("phone_numbers") or []
        if opp.primary_contact_phone:
            normalized_primary = ContactExtractionService._normalize_phone(opp.primary_contact_phone)
            if normalized_primary and normalized_primary not in extracted_phones:
                extracted_phones = [normalized_primary] + list(extracted_phones)

        # Write back merged canonical fields on opportunity.
        opp.primary_contact_name = merged_name
        opp.primary_contact_email = extracted_emails[0] if extracted_emails else opp.primary_contact_email
        opp.primary_contact_phone = extracted_phones[0] if extracted_phones else opp.primary_contact_phone

        existing_stmt = select(OpportunityContact).where(OpportunityContact.opportunity_id == opportunity_id)
        existing_result = await db.execute(existing_stmt)
        contact = existing_result.scalar_one_or_none()

        source_summary = (
            f"emails={len(extracted_emails)} phones={len(extracted_phones)} "
            f"name={'yes' if merged_name else 'no'}"
        )

        if contact is None:
            contact = OpportunityContact(
                opportunity_id=opportunity_id,
                contact_name=merged_name,
                organization_name=merged_org,
                emails=extracted_emails,
                phone_numbers=extracted_phones,
                extraction_confidence=extracted.get("confidence", "medium"),
                source_summary=source_summary,
            )
            db.add(contact)
        else:
            contact.contact_name = merged_name
            contact.organization_name = merged_org
            contact.emails = extracted_emails
            contact.phone_numbers = extracted_phones
            contact.extraction_confidence = extracted.get("confidence", "medium")
            contact.source_summary = source_summary

        return contact

    @staticmethod
    def _normalize_phone(raw: str) -> str:
        digits = re.sub(r"\D", "", raw)
        if len(digits) == 11 and digits.startswith("1"):
            digits = digits[1:]
        if len(digits) != 10:
            return raw.strip()
        return f"({digits[0:3]}) {digits[3:6]}-{digits[6:10]}"
