"""
Effort estimation and ROI scoring services for RFP prioritization.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


class EffortEstimationService:
    """Deterministic effort estimation based on document and requirement complexity."""

    COMPLEXITY_TERMS = [
        "zero trust", "real-time", "multi-region", "high availability", "fedramp high",
        "cmmc level 3", "cmmc level 2", "ts/sci", "data migration", "ai/ml",
        "mission critical", "24/7", "soc", "siem", "distributed",
    ]

    def estimate(
        self,
        analysis: Dict[str, Any],
        document_char_count: int,
        deliverable_count: int,
    ) -> Dict[str, Any]:
        requirements = analysis.get("technical_requirements") or []
        compliance = analysis.get("compliance_standards") or []
        deliverables = analysis.get("deliverables") or []

        req_count = len(requirements)
        compliance_count = len(compliance)
        deliverables_total = max(deliverable_count, len(deliverables))

        # Factor scoring (0-100 each)
        doc_factor = min(100.0, (document_char_count / 120000.0) * 100.0)
        req_factor = min(100.0, (req_count / 20.0) * 100.0)
        compliance_factor = min(100.0, (compliance_count / 10.0) * 100.0)
        technical_scope_factor = self._technical_scope_factor(requirements)
        deliverables_factor = min(100.0, (deliverables_total / 12.0) * 100.0)

        # Weighted effort score
        effort_score = (
            doc_factor * 0.20
            + req_factor * 0.25
            + compliance_factor * 0.20
            + technical_scope_factor * 0.20
            + deliverables_factor * 0.15
        )
        effort_score = round(max(0.0, min(100.0, effort_score)), 2)

        hours_range, midpoint = self._hours_from_effort(effort_score)
        complexity_level = self._complexity_level(effort_score)

        explainability = {
            "document_length_factor": round(doc_factor, 2),
            "requirements_factor": round(req_factor, 2),
            "compliance_factor": round(compliance_factor, 2),
            "technical_scope_factor": round(technical_scope_factor, 2),
            "deliverables_factor": round(deliverables_factor, 2),
        }

        return {
            "effort_score": effort_score,
            "estimated_hours_range": hours_range,
            "estimated_hours_midpoint": midpoint,
            "complexity_level": complexity_level,
            "explainability": explainability,
        }

    def _technical_scope_factor(self, requirements: List[str]) -> float:
        text = " ".join(requirements).lower()
        hits = 0
        for term in self.COMPLEXITY_TERMS:
            if term in text:
                hits += 1
        return min(100.0, (hits / 8.0) * 100.0)

    def _hours_from_effort(self, effort_score: float) -> Tuple[str, float]:
        if effort_score < 30:
            return "20-40", 30.0
        if effort_score < 55:
            return "40-80", 60.0
        if effort_score < 75:
            return "80-140", 110.0
        return "140-240", 190.0

    def _complexity_level(self, effort_score: float) -> str:
        if effort_score < 35:
            return "low"
        if effort_score < 70:
            return "medium"
        return "high"


class ROIScoringService:
    """Deterministic ROI scoring: ROI = (contract_value * win_probability) / effort."""

    def score(
        self,
        contract_value: float | None,
        win_probability: float,
        effort_hours_midpoint: float,
    ) -> Dict[str, Any]:
        value = float(contract_value or 0.0)
        wp = max(0.0, min(1.0, float(win_probability)))
        effort = max(1.0, float(effort_hours_midpoint))

        expected_value = value * wp
        raw_roi = expected_value / effort

        # Normalization target: $20k expected value per bid-hour ~= 100
        roi_score = min(100.0, (raw_roi / 20000.0) * 100.0)
        roi_score = round(max(0.0, roi_score), 2)

        reasoning = [
            f"Expected value={expected_value:,.0f} from value={value:,.0f} and win_probability={wp:.2f}",
            f"Effort midpoint={effort:.1f} hours",
            f"Raw ROI per hour={raw_roi:,.2f}",
        ]

        return {
            "roi_score": roi_score,
            "expected_value": round(expected_value, 2),
            "raw_roi_per_hour": round(raw_roi, 2),
            "reasoning": reasoning,
        }
