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
        opportunity: Dict[str, Any],
        score: float,
        decision: str,
        gaps: List[str],
        risks: List[str],
        company_profile: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """Deterministically convert decision outputs into executable actions."""
        normalized_decision = str(decision or "REVIEW").upper()
        score_value = float(score or 0.0)
        risk_flags = [str(x).strip() for x in (risks or []) if str(x).strip()]
        capability_gaps = [str(x).strip() for x in (gaps or []) if str(x).strip()]
        company_profile = company_profile or {}

        priority_level = self._priority(score_value, risk_flags)
        why_this_matters = self._why_this_matters(opportunity, score_value, capability_gaps, risk_flags)
        recommended_actions = self._recommended_actions(opportunity, normalized_decision, capability_gaps, risk_flags)
        execution_checklist = self._execution_checklist(opportunity, normalized_decision, risk_flags)
        contact_strategy = self._contact_strategy(opportunity, normalized_decision, priority_level, risk_flags)
        suggested_email = self._suggested_email(opportunity, company_profile, normalized_decision, capability_gaps)

        result = {
            "opportunity_id": opportunity.get("opportunity_id"),
            "priority_level": priority_level,
            "why_this_matters": why_this_matters,
            "recommended_actions": recommended_actions,
            "execution_checklist": execution_checklist,
            "contact_strategy": contact_strategy,
            "suggested_email": suggested_email,
            "debug": {
                "opportunity_id": opportunity.get("opportunity_id"),
                "priority": priority_level,
                "actions_generated": len(recommended_actions),
                "gaps_detected": len(capability_gaps),
                "risks_detected": len(risk_flags),
            },
        }
        return result

    def generate_legacy_actions(
        self,
        company_profile: Dict[str, Any],
        opportunity: Dict[str, Any],
        decision_payload: Dict[str, Any],
        contact: Dict[str, Any],
    ) -> Dict[str, Any]:
        decision = decision_payload.get("decision", "REVIEW")
        score = float(decision_payload.get("match_score") or 0.0)
        gaps = list(decision_payload.get("missing_requirements") or decision_payload.get("capability_gaps") or [])
        risks = list(decision_payload.get("risks") or [])

        phase3 = self.generate_actions(
            opportunity=opportunity,
            score=score,
            decision=decision,
            gaps=gaps,
            risks=risks,
            company_profile=company_profile,
        )

        recipient_email = contact.get("email") or ""

        return {
            "next_steps": phase3["recommended_actions"],
            "suggested_email": phase3["suggested_email"]["body"],
            "contact_channel": recipient_email,
            "contact_priority": phase3["priority_level"],
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "phase3": phase3,
        }

    # Backward-compatible entrypoint for existing integrations.
    def generate_actions_from_decision(
        self,
        company_profile: Dict[str, Any],
        opportunity: Dict[str, Any],
        decision_payload: Dict[str, Any],
        contact: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self.generate_legacy_actions(company_profile, opportunity, decision_payload, contact)

    def _priority(self, score: float, risks: List[str]) -> str:
        high_risk_markers = {"missing_compliance", "high_compliance", "expired", "tight_deadline"}
        low_risk = len([r for r in risks if r.lower() in high_risk_markers]) == 0

        if score > 80 and low_risk:
            return "HIGH"
        if score >= 60:
            return "MEDIUM"
        return "LOW"

    def _why_this_matters(
        self,
        opportunity: Dict[str, Any],
        score: float,
        gaps: List[str],
        risks: List[str],
    ) -> Dict[str, str]:
        agency = str(opportunity.get("agency") or "Unknown agency")
        title = str(opportunity.get("title") or "Untitled opportunity")
        deadline = str(opportunity.get("response_deadline") or "deadline not provided")

        capability_alignment = (
            f"Match score {score:.1f} with {len(gaps)} capability gaps identified for {title}."
            if gaps
            else f"Match score {score:.1f} with no detected capability gaps for {title}."
        )

        agency_relevance = f"Agency target is {agency}; engagement strategy should align to this buyer organization."

        timeline = (
            f"Response deadline is {deadline}; risk flags include: {', '.join(risks)}."
            if risks
            else f"Response deadline is {deadline}; no explicit execution risks detected."
        )

        strategic_value = (
            "Opportunity aligns with current pursuit threshold and warrants execution planning."
            if score >= 60
            else "Opportunity is below primary pursuit threshold; actions focus on selective review or skip rationale."
        )

        return {
            "capability_alignment": capability_alignment,
            "agency_relevance": agency_relevance,
            "timeline": timeline,
            "strategic_value": strategic_value,
        }

    def _recommended_actions(
        self,
        opportunity: Dict[str, Any],
        decision: str,
        gaps: List[str],
        risks: List[str],
    ) -> List[str]:
        source_url = str(opportunity.get("source_url") or "")
        actions: List[str] = []

        if decision == "SKIP":
            actions.extend(
                [
                    "Document skip rationale using score, gaps, and risk evidence",
                    "Archive opportunity and monitor amendments on source URL",
                    "Map gaps to capability roadmap before similar future bids",
                ]
            )
        else:
            actions.extend(
                [
                    f"Review full opportunity package from {source_url}",
                    "Validate mandatory submission and compliance requirements",
                    "Assign proposal owner, technical lead, and compliance lead",
                    "Prepare capability statement aligned to opportunity scope",
                    "Identify contracting officer and clarification workflow",
                ]
            )

        actions.extend(self._gap_actions(gaps))
        actions.extend(self._risk_actions(risks))

        deduped: List[str] = []
        for item in actions:
            if item not in deduped:
                deduped.append(item)
        return deduped

    def _execution_checklist(self, opportunity: Dict[str, Any], decision: str, risks: List[str]) -> List[str]:
        checklist = [
            "Download opportunity documents and attachments",
            "Extract submission instructions and evaluation criteria",
            f"Confirm response deadline: {opportunity.get('response_deadline') or 'not provided'}",
            "Verify required certifications and representations",
            "Prepare pricing and technical response structure",
        ]

        if decision == "SKIP":
            checklist = [
                "Record skip reason in opportunity tracker",
                "Capture missing capabilities for roadmap",
                "Schedule amendment watch for this opportunity",
            ]

        if any(r.lower() in {"tight_deadline", "expired"} for r in risks):
            checklist.append("Trigger accelerated response governance review")

        return checklist

    def _contact_strategy(self, opportunity: Dict[str, Any], decision: str, priority: str, risks: List[str]) -> Dict[str, Any]:
        title = str(opportunity.get("title") or "Opportunity")
        timing = "within 48 hours" if priority == "HIGH" else "within 3 business days"
        if decision == "SKIP":
            timing = "only if amendment materially changes requirements"

        return {
            "targets": ["Contracting Officer", "Program Manager"],
            "why": f"Engage buyer stakeholders to clarify requirements and evaluation approach for {title}.",
            "when": timing,
            "channel": "email first, then SAM Q&A channel",
            "risk_notes": risks,
        }

    def _suggested_email(
        self,
        opportunity: Dict[str, Any],
        company_profile: Dict[str, Any],
        decision: str,
        gaps: List[str],
    ) -> Dict[str, str]:
        title = str(opportunity.get("title") or "Opportunity")
        agency = str(opportunity.get("agency") or "Agency")
        services = ", ".join([str(s) for s in (company_profile.get("services") or [])][:3]) or "relevant services"
        capabilities = ", ".join([str(c) for c in (company_profile.get("capabilities") or [])][:3]) or "relevant capabilities"
        certifications = ", ".join([str(c) for c in (company_profile.get("certifications") or [])][:3])
        cert_line = f"Certifications: {certifications}." if certifications else "Certifications available upon request."

        subject = f"Capability Introduction - {title}"
        body = (
            f"Hello {agency} acquisition team,\n\n"
            f"Our team is reviewing {title} and our focus areas include {services}.\n"
            f"Alignment to this opportunity includes capabilities in {capabilities}.\n"
            f"{cert_line}\n"
            f"Decision status is {decision}; we are evaluating scope fit and compliance expectations.\n"
            f"{('Known gaps under active mitigation: ' + '; '.join(gaps[:2]) + '.') if gaps else 'No critical capability gaps identified at this stage.'}\n\n"
            "Please share the preferred process for technical clarifications and next procurement milestones.\n\n"
            "Regards,\nBusiness Development Team"
        )

        return {
            "subject": subject,
            "body": body,
        }

    def _gap_actions(self, gaps: List[str]) -> List[str]:
        actions: List[str] = []
        for gap in gaps:
            g = gap.lower()
            if "fedramp" in g:
                actions.append("Evaluate partnership with FedRAMP-certified prime or subcontractor")
            elif "siem" in g:
                actions.append("Define SIEM delivery approach or partner with managed SOC provider")
            elif "zero trust" in g:
                actions.append("Map identity and access controls to zero-trust architecture requirements")
            elif "certification" in g:
                actions.append("Assign certification owner to close compliance evidence gap")
            else:
                actions.append(f"Create mitigation plan for gap: {gap}")
        return actions

    def _risk_actions(self, risks: List[str]) -> List[str]:
        actions: List[str] = []
        for risk in risks:
            r = risk.lower()
            if "tight_deadline" in r:
                actions.append("Stand up rapid response team and compress review cycles")
            elif "high_compliance" in r or "missing_compliance" in r:
                actions.append("Assign compliance specialist to validate control and certification coverage")
            elif "unclear_scope" in r:
                actions.append("Submit clarification questions to resolve ambiguous scope language")
            elif "expired" in r:
                actions.append("Stop active pursuit and monitor for re-release or amendment")
            else:
                actions.append(f"Mitigate identified risk: {risk}")
        return actions
