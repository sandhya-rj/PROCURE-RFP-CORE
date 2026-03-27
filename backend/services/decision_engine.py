"""
Explainable bid decision and complexity engine.
"""

from __future__ import annotations

from typing import Any, Dict, List


class DecisionEngine:
    """Generate decision, reasons, rejection reasons, win probability, and complexity."""

    def compute_complexity(self, rfp_analysis: Dict[str, Any]) -> str:
        tech_count = len(rfp_analysis.get("technical_requirements") or [])
        compliance_count = len(rfp_analysis.get("compliance_requirements") or [])
        days_to_deadline = int((rfp_analysis.get("timeline") or {}).get("days_to_deadline") or 30)

        score = 0
        if tech_count >= 5:
            score += 2
        elif tech_count >= 3:
            score += 1

        if compliance_count >= 3:
            score += 2
        elif compliance_count >= 1:
            score += 1

        if days_to_deadline <= 14:
            score += 2
        elif days_to_deadline <= 30:
            score += 1

        if score >= 5:
            return "HARD"
        if score >= 3:
            return "MODERATE"
        return "EASY"

    def make_decision(
        self,
        match_result: Dict[str, Any],
        rfp_analysis: Dict[str, Any],
        company_profile: Dict[str, Any],
    ) -> Dict[str, Any]:
        score = float(match_result.get("match_score") or 0.0)
        risk_penalty = float(match_result.get("risk_penalty") or match_result.get("risk_factor") or 0.5)
        complexity = self.compute_complexity(rfp_analysis)

        reasons: List[str] = []
        rejection_reasons: List[str] = []
        risks: List[str] = []

        reasons.extend(match_result.get("match_reasoning", [])[:3])
        reasons.append(f"Complexity evaluated as {complexity} using technical depth, compliance burden, and timeline urgency.")

        compliance_requirements = rfp_analysis.get("compliance_requirements") or []
        company_certs = company_profile.get("certifications") or []
        compliance_gap = max(0, len(compliance_requirements) - len(company_certs))
        if compliance_gap > 0:
            risks.append(f"Compliance coverage gap detected: {compliance_gap} requirement areas lack matching certifications.")

        days_to_deadline = int((rfp_analysis.get("timeline") or {}).get("days_to_deadline") or 30)
        if days_to_deadline <= 14:
            risks.append("Timeline is compressed (<=14 days), increasing proposal execution risk.")

        if not (rfp_analysis.get("technical_requirements") or []):
            risks.append("Technical requirements are incomplete; fit confidence is constrained.")

        adjusted_score = score - (risk_penalty * 12.0)

        if score > 70:
            decision = "BID"
            win_probability = min(0.95, max(0.45, (adjusted_score / 100.0) * 0.9))
        elif score > 40:
            decision = "REVIEW"
            win_probability = min(0.78, max(0.22, (adjusted_score / 100.0) * 0.72))
            reasons.append("Opportunity is directionally viable but needs risk mitigation and evidence strengthening.")
        else:
            decision = "SKIP"
            win_probability = min(0.45, max(0.05, (adjusted_score / 100.0) * 0.48))
            rejection_reasons = [
                "Risk-adjusted match score is below pursuit threshold.",
                "Capability/compliance alignment is insufficient for confident execution.",
            ]
            if compliance_gap > 0:
                rejection_reasons.append("Compliance burden exceeds demonstrated certification coverage.")

        if decision != "SKIP":
            reasons.append(f"Win probability estimated at {win_probability:.2f} from risk-adjusted scoring and complexity context.")

        data_quality_signals = [
            bool(rfp_analysis.get("technical_requirements")),
            bool(rfp_analysis.get("timeline")),
            bool(company_profile.get("services")),
            bool(company_profile.get("capabilities")),
        ]
        data_quality = sum(1 for x in data_quality_signals if x) / len(data_quality_signals)
        confidence_score = max(0.05, min(0.99, (score / 100.0) * 0.6 + data_quality * 0.4 - risk_penalty * 0.1))

        if decision == "BID" and confidence_score < 0.6:
            decision = "REVIEW"
            reasons.append("Decision downgraded from BID to REVIEW due to low confidence band.")

        if confidence_score < 0.45:
            uncertainty_reason = "Low confidence because source evidence is incomplete and/or compliance risk is high."
        elif compliance_gap > 0:
            uncertainty_reason = "Confidence reduced by unresolved compliance coverage gaps."
        else:
            uncertainty_reason = "Primary uncertainty is competitive landscape and unknown incumbent advantages."

        return {
            "decision": decision,
            "reasons": reasons,
            "risks": risks,
            "rejection_reasons": rejection_reasons,
            "win_probability": round(max(0.01, min(0.99, win_probability)), 3),
            "confidence_score": round(confidence_score, 3),
            "uncertainty_reason": uncertainty_reason,
            "complexity": complexity,
        }
