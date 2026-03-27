"""
Deterministic match engine for service, experience, complexity, and risk scoring.
"""

from __future__ import annotations

from typing import Any, Dict, List


class MatchEngine:
    """Compute match components and final 0-100 match score with reasoning."""

    def compute_match(self, company_profile: Dict[str, Any], rfp_analysis: Dict[str, Any]) -> Dict[str, Any]:
        services = [str(s).lower() for s in (company_profile.get("services") or [])]
        capabilities = [str(c).lower() for c in (company_profile.get("capabilities") or [])]
        strengths = [str(s).lower() for s in (company_profile.get("inferred_strengths") or [])]
        requirements = [str(r).lower() for r in (rfp_analysis.get("technical_requirements") or [])]
        compliance = [str(c).lower() for c in (rfp_analysis.get("compliance_requirements") or [])]
        timeline = rfp_analysis.get("timeline") or {}

        company_terms = set(self._tokenize(" ".join(services + capabilities + strengths)))
        requirement_terms = self._tokenize(" ".join(requirements))
        overlap_terms = [t for t in requirement_terms if t in company_terms]
        service_fit = (len(set(overlap_terms)) / max(1, len(set(requirement_terms)))) if requirement_terms else 0.0

        requirement_depth = len(requirements)
        capability_depth = len(set(self._tokenize(" ".join(capabilities + strengths))))
        experience_fit = min(1.0, capability_depth / max(3.0, requirement_depth * 1.2))

        days_to_deadline = int((timeline.get("days_to_deadline") or 30))
        urgency = str((timeline.get("urgency") or "moderate")).lower()
        technical_difficulty = 0.0
        if requirement_depth >= 8:
            technical_difficulty += 0.35
        elif requirement_depth >= 4:
            technical_difficulty += 0.2
        if urgency == "high" or days_to_deadline <= 14:
            technical_difficulty += 0.35
        elif urgency == "moderate" or days_to_deadline <= 30:
            technical_difficulty += 0.2
        complexity_fit = max(0.0, 1.0 - min(0.9, technical_difficulty))

        certifications = [str(c).lower() for c in (company_profile.get("certifications") or [])]
        unknown_signals = sum(1 for block in [requirements, compliance] if not block)
        compliance_gap = max(0, len(compliance) - len(certifications))
        risk_penalty = min(1.0, 0.08 + (compliance_gap * 0.15) + (unknown_signals * 0.2))

        weighted = (
            service_fit * 0.40
            + experience_fit * 0.25
            + complexity_fit * 0.20
            + (1.0 - risk_penalty) * 0.15
        )
        match_score = round(max(0.0, min(1.0, weighted)) * 100, 2)

        match_reasoning: List[str] = [
            f"Service fit={service_fit:.2f} from direct overlap of company services/capabilities with requirement terms.",
            f"Experience fit={experience_fit:.2f} from inferred capability depth against requirement depth={requirement_depth}.",
            f"Complexity fit={complexity_fit:.2f} from timeline pressure (days={days_to_deadline}) and technical difficulty.",
            f"Risk penalty={risk_penalty:.2f} from compliance gaps={compliance_gap} and unknown requirement signals={unknown_signals}.",
        ]

        return {
            "service_fit": round(service_fit, 3),
            "experience_fit": round(experience_fit, 3),
            "complexity_fit": round(complexity_fit, 3),
            "risk_penalty": round(risk_penalty, 3),
            "risk_factor": round(risk_penalty, 3),
            "match_score": match_score,
            "match_reasoning": match_reasoning,
        }

    def _tokenize(self, text: str) -> List[str]:
        return [tok for tok in "".join(c if c.isalnum() else " " for c in text.lower()).split() if len(tok) > 2]
