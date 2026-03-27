"""
Action generation engine for next steps and suggested outreach email.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List


class ActionEngine:
    """Generate actionable operational steps and a contact-ready draft email."""

    def generate_actions(
        self,
        company_profile: Dict[str, Any],
        opportunity: Dict[str, Any],
        decision_payload: Dict[str, Any],
        contact: Dict[str, Any],
    ) -> Dict[str, Any]:
        decision = decision_payload.get("decision", "REVIEW")
        complexity = decision_payload.get("complexity", "MODERATE")
        urgency = str((opportunity.get("timeline") or {}).get("urgency") or "moderate").lower()

        base_steps: List[str] = [
            "Review solicitation package and validate mandatory submission artifacts.",
            "Build compliance matrix mapped to each stated requirement.",
            "Assign technical, pricing, and contracts owners with delivery deadlines.",
        ]

        if complexity == "HARD":
            base_steps.append("Launch executive risk review and partner strategy before committing final bid resources.")

        if decision == "SKIP":
            base_steps = [
                "Document skip rationale with capability and risk findings.",
                "Archive opportunity and monitor for amendment or recompete.",
                "Feed capability gaps into future readiness roadmap.",
            ]
        elif decision == "REVIEW":
            base_steps.append("Complete 48-hour go/no-go review with leadership sign-off.")
        else:
            base_steps.append("Initiate proposal kickoff immediately and secure executive sponsor approval.")

        recipient_name = contact.get("name") or "Contracting Officer"
        recipient_email = contact.get("email") or "contracting.office@agency.gov"
        company_name = company_profile.get("domain", "our organization")
        title = opportunity.get("title", "the solicitation")

        if decision == "BID" and urgency == "high":
            contact_priority = "HIGH"
        elif decision == "SKIP":
            contact_priority = "LOW"
        else:
            contact_priority = "MEDIUM"

        suggested_email = (
            f"Hi {recipient_name},\n\n"
            f"Our team at {company_name} reviewed {title} and is preparing a compliant response. "
            "We would appreciate clarification on requirement interpretation, evaluation emphasis, and amendment timing.\n\n"
            "Could you confirm the preferred channel for technical clarification submissions and expected response cadence?\n\n"
            "Thank you,\n"
            "Business Development Lead"
        )

        return {
            "next_steps": base_steps,
            "suggested_email": suggested_email,
            "contact_channel": recipient_email,
            "contact_priority": contact_priority,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
