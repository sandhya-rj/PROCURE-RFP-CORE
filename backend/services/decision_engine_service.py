"""
Deterministic matching and bid decision engine with explainability.
"""

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from backend.services.effort_roi_service import EffortEstimationService, ROIScoringService


@dataclass
class FactorScore:
    name: str
    score: float
    notes: List[str]


class BidDecisionEngine:
    """Compute 0-100 match score and final BID / NO_BID / CONDITIONAL_BID."""

    DEFAULT_WEIGHTS = {
        "capability_match": 0.30,
        "compliance_requirements": 0.25,
        "contract_size_fit": 0.15,
        "technical_complexity_fit": 0.15,
        "timeline_feasibility": 0.15,
    }

    def __init__(self, weights_path: str | None = None):
        self.weights_path = weights_path or os.getenv(
            "DECISION_WEIGHTS_PATH",
            os.path.join(os.path.dirname(__file__), "..", "core", "decision_weights.json"),
        )

    def evaluate(
        self,
        rfp: Dict[str, Any],
        analysis: Dict[str, Any],
        company_profile: Dict[str, Any],
        document_char_count: int = 0,
        deliverable_count: int = 0,
    ) -> Dict[str, Any]:
        hard_blockers, soft_blockers = self._classify_blockers(rfp, analysis, company_profile)

        factors: List[FactorScore] = []

        factors.append(self._capability_match(analysis, company_profile))
        factors.append(self._compliance_match(analysis, company_profile))
        factors.append(self._contract_size_fit(rfp, company_profile))
        factors.append(self._technical_complexity_fit(analysis, company_profile))
        factors.append(self._timeline_feasibility(rfp, analysis))

        weights_profile = self._select_weights_profile(rfp, analysis)
        active_weights = self._load_weights(weights_profile)

        total = 0.0
        for f in factors:
            total += f.score * active_weights.get(f.name, 0.0)

        match_score = round(max(0.0, min(100.0, total)), 2)

        missing, risky = self._gap_analysis(analysis, company_profile)
        effort_service = EffortEstimationService()
        effort_payload = effort_service.estimate(
            analysis=analysis,
            document_char_count=document_char_count,
            deliverable_count=deliverable_count,
        )

        estimated_effort = self._estimate_effort(match_score, missing, risky, effort_payload)
        win_probability, win_reasoning = self._win_probability(match_score, missing, risky, rfp, company_profile)
        roi_payload = ROIScoringService().score(
            contract_value=rfp.get("estimated_value"),
            win_probability=win_probability,
            effort_hours_midpoint=effort_payload["estimated_hours_midpoint"],
        )

        if hard_blockers:
            decision = "NO_BID"
            confidence = max(0.85, min(0.99, 0.80 + len(hard_blockers) * 0.04))
            reasons = hard_blockers
            action = "Do not bid unless blockers are removed; consider teaming or skipping"
        else:
            decision, confidence, reasons, action = self._decision_logic(match_score, missing, risky)
            if soft_blockers and decision == "BID":
                decision = "CONDITIONAL_BID"
                reasons = soft_blockers + reasons
                action = "Bid only if soft blocker conditions are resolved (partnering/remediation)"

        strengths = [note for f in factors if f.score >= 70 for note in f.notes[:2]]
        risks = risky + [note for f in factors if f.score < 50 for note in f.notes[:2]]

        return {
            "weight_profile": weights_profile,
            "weights": active_weights,
            "hard_blockers": hard_blockers,
            "soft_blockers": soft_blockers,
            "match_score": match_score,
            "factor_scores": {f.name: round(f.score, 2) for f in factors},
            "decision": decision,
            "confidence": round(confidence, 2),
            "reasons": reasons,
            "opportunity_strengths": strengths[:6],
            "risks": risks[:8],
            "recommended_action": action,
            "effort_score": effort_payload["effort_score"],
            "effort_hours": effort_payload["estimated_hours_range"],
            "complexity_level": effort_payload["complexity_level"],
            "estimated_effort": estimated_effort,
            "strategy": self._suggested_strategy(decision, hard_blockers + soft_blockers, missing, risky),
            "win_probability": round(win_probability, 3),
            "win_probability_reasoning": win_reasoning,
            "roi_score": roi_payload["roi_score"],
            "roi_reasoning": roi_payload["reasoning"],
            "expected_value": roi_payload["expected_value"],
            "gap_analysis": {
                "missing": missing,
                "risky": risky,
            },
            "explainability": {
                "why": reasons,
                "influencing_factors": [
                    {
                        "factor": f.name,
                        "score": round(f.score, 2),
                        "notes": f.notes,
                    }
                    for f in factors
                ],
                "blockers": {
                    "hard": hard_blockers,
                    "soft": soft_blockers,
                },
                "effort_factors": effort_payload["explainability"],
                "improve": self._improvement_recommendations(missing, risky),
            },
        }

    def _classify_blockers(
        self,
        rfp: Dict[str, Any],
        analysis: Dict[str, Any],
        company: Dict[str, Any],
    ) -> Tuple[List[str], List[str]]:
        hard: List[str] = []
        soft: List[str] = []

        required = [c.lower() for c in (analysis.get("compliance_standards") or [])]
        certs = [c.lower() for c in (company.get("certifications") or [])]
        subcontracting_available = bool(company.get("subcontracting_available", True))

        mandatory_markers = ["required", "mandatory", "must have", "shall have", "minimum"]
        for req in required:
            is_mandatory = any(m in req for m in mandatory_markers) or any(
                tag in req for tag in ["fedramp", "cmmc", "clearance", "secret", "top secret", "ts/sci"]
            )
            if is_mandatory and not any(cert in req or req in cert for cert in certs):
                message = f"Missing mandatory certification/standard: {req}"
                if subcontracting_available and any(k in req for k in ["fedramp", "cmmc", "soc", "iso"]):
                    soft.append(message + " (may be mitigated through certified partner)")
                else:
                    hard.append(message)

        # Security clearance hard blocker
        clearance_required = any(t in " ".join(required) for t in ["secret", "top secret", "ts/sci", "clearance"])
        security_clearances = [c.lower() for c in (company.get("security_clearances") or [])]
        if clearance_required and not security_clearances:
            hard.append("Security clearance requirement detected but company has no declared security clearance")

        # Geography hard blocker
        required_state = (rfp.get("state") or "").strip().upper()
        company_regions = [str(r).strip().upper() for r in (company.get("operating_regions") or [])]
        if required_state and company_regions and required_state not in company_regions and "NATIONAL" not in company_regions and "US" not in company_regions:
            soft.append(f"Geographic restriction mismatch: opportunity requires {required_state} but company regions do not include it")

        # Contract type hard blocker
        ptype = (rfp.get("procurement_type") or "").strip().upper()
        accepted_types = [str(t).strip().upper() for t in (company.get("accepted_contract_types") or [])]
        if ptype and accepted_types and ptype not in accepted_types:
            hard.append(f"Contract type mismatch: opportunity is {ptype} but company accepts {', '.join(accepted_types)}")

        # Expired deadline is always hard blocker.
        deadline = rfp.get("submission_deadline")
        if deadline:
            now = datetime.now(timezone.utc)
            if getattr(deadline, "tzinfo", None) is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            if deadline < now:
                hard.append("Submission deadline has already passed")

        return hard[:8], soft[:8]

    def _load_weights(self, profile: str) -> Dict[str, float]:
        try:
            with open(self.weights_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            weights = cfg.get(profile) or cfg.get("default") or self.DEFAULT_WEIGHTS
            normalized = self._normalize_weights(weights)
            return normalized
        except Exception:
            return dict(self.DEFAULT_WEIGHTS)

    def _select_weights_profile(self, rfp: Dict[str, Any], analysis: Dict[str, Any]) -> str:
        haystack = " ".join([
            str(rfp.get("agency") or ""),
            str(rfp.get("domain") or ""),
            str(analysis.get("contract_summary") or ""),
            " ".join(analysis.get("technical_requirements") or []),
            " ".join(analysis.get("compliance_standards") or []),
        ]).lower()
        if any(k in haystack for k in ["defense", "dod", "army", "navy", "air force", "cmmc", "ts/sci", "top secret"]):
            return "defense"
        if any(k in haystack for k in ["it services", "help desk", "managed services", "infrastructure"]):
            return "it_services"
        if any(k in haystack for k in ["digital", "modernization", "citizen experience", "government digital"]):
            return "government_digital"
        return "default"

    def _normalize_weights(self, weights: Dict[str, float]) -> Dict[str, float]:
        total = sum(float(v) for v in weights.values() if isinstance(v, (int, float)))
        if total <= 0:
            return dict(self.DEFAULT_WEIGHTS)
        return {k: float(v) / total for k, v in weights.items()}

    def _capability_match(self, analysis: Dict[str, Any], company: Dict[str, Any]) -> FactorScore:
        reqs = [r.lower() for r in (analysis.get("technical_requirements") or [])]
        caps = [c.lower() for c in (company.get("capabilities") or [])]
        services = [s.lower() for s in (company.get("services") or [])]
        catalog = set(caps + services)

        if not reqs:
            return FactorScore("capability_match", 60.0, ["Limited technical requirements in source document"])

        matched = 0
        notes = []
        for req in reqs[:20]:
            if any(token in req for token in catalog) or any(req_token in " ".join(catalog) for req_token in req.split()[:3]):
                matched += 1
        ratio = matched / max(1, len(reqs[:20]))
        score = ratio * 100
        notes.append(f"Matched {matched}/{len(reqs[:20])} requirement signals against company capability catalog")
        return FactorScore("capability_match", score, notes)

    def _compliance_match(self, analysis: Dict[str, Any], company: Dict[str, Any]) -> FactorScore:
        required = [c.lower() for c in (analysis.get("compliance_standards") or [])]
        available = [c.lower() for c in (company.get("certifications") or [])]
        if not required:
            return FactorScore("compliance_requirements", 85.0, ["No hard compliance requirements identified"])
        matched = 0
        for req in required:
            if any(a in req or req in a for a in available):
                matched += 1
        ratio = matched / max(1, len(required))
        score = ratio * 100
        notes = [f"Matched {matched}/{len(required)} compliance requirements"]
        return FactorScore("compliance_requirements", score, notes)

    def _contract_size_fit(self, rfp: Dict[str, Any], company: Dict[str, Any]) -> FactorScore:
        value = rfp.get("estimated_value")
        size_tier = str(company.get("size_tier") or "medium").lower()

        if value is None:
            return FactorScore("contract_size_fit", 60.0, ["Contract size unavailable; neutral score applied"])

        limits = {
            "small": 3_000_000,
            "medium": 15_000_000,
            "large": 100_000_000,
        }
        ceiling = limits.get(size_tier, 15_000_000)

        if value <= ceiling:
            return FactorScore("contract_size_fit", 85.0, [f"Estimated value {value:,.0f} is within {size_tier} tier ceiling"])
        ratio = min(3.0, value / max(1, ceiling))
        score = max(10.0, 100.0 / ratio)
        return FactorScore("contract_size_fit", score, [f"Estimated value {value:,.0f} exceeds {size_tier} tier ceiling {ceiling:,.0f}"])

    def _technical_complexity_fit(self, analysis: Dict[str, Any], company: Dict[str, Any]) -> FactorScore:
        reqs = analysis.get("technical_requirements") or []
        complexity_terms = [
            "real-time", "zero trust", "federated", "multi-region", "high availability",
            "mission critical", "fedramp high", "cmmc level 3", "ai/ml", "distributed",
        ]
        complexity = 0
        combined = " ".join(reqs).lower()
        for term in complexity_terms:
            if term in combined:
                complexity += 1

        capability_depth = len(company.get("capabilities") or [])
        if complexity <= 2:
            score = 80.0
        elif complexity <= 5:
            score = 65.0 + min(20.0, capability_depth)
        else:
            score = 40.0 + min(30.0, capability_depth * 1.5)
        notes = [f"Complexity markers detected: {complexity}", f"Capability depth signals: {capability_depth}"]
        return FactorScore("technical_complexity_fit", min(100.0, score), notes)

    def _timeline_feasibility(self, rfp: Dict[str, Any], analysis: Dict[str, Any]) -> FactorScore:
        deadline = rfp.get("submission_deadline")
        if not deadline:
            return FactorScore("timeline_feasibility", 70.0, ["No deadline detected; assumed feasible"])

        now = datetime.now(timezone.utc)
        if getattr(deadline, "tzinfo", None) is None:
            deadline = deadline.replace(tzinfo=timezone.utc)

        days = (deadline - now).days
        if days < 0:
            return FactorScore("timeline_feasibility", 0.0, ["Submission deadline has passed"])
        if days < 7:
            return FactorScore("timeline_feasibility", 20.0, [f"Only {days} days left to submit"])
        if days < 21:
            return FactorScore("timeline_feasibility", 55.0, [f"Tight timeline: {days} days"])
        if days < 45:
            return FactorScore("timeline_feasibility", 80.0, [f"Feasible timeline: {days} days"])
        return FactorScore("timeline_feasibility", 90.0, [f"Comfortable timeline: {days} days"])

    def _gap_analysis(self, analysis: Dict[str, Any], company: Dict[str, Any]) -> Tuple[List[str], List[str]]:
        missing: List[str] = []
        risky: List[str] = []

        required_compliance = [c.lower() for c in (analysis.get("compliance_standards") or [])]
        company_certs = [c.lower() for c in (company.get("certifications") or [])]

        for req in required_compliance:
            if not any(cert in req or req in cert for cert in company_certs):
                missing.append(f"Missing certification or evidence for requirement: {req}")

        reqs = [r.lower() for r in (analysis.get("technical_requirements") or [])]
        caps = [c.lower() for c in (company.get("capabilities") or [])]
        for req in reqs[:15]:
            if not any(cap in req or req in cap for cap in caps):
                risky.append(f"Capability gap risk: {req}")

        return missing[:8], risky[:8]

    def _decision_logic(self, score: float, missing: List[str], risky: List[str]) -> Tuple[str, float, List[str], str]:
        reasons: List[str] = []
        if missing:
            reasons.extend(missing[:3])
        if not reasons and risky:
            reasons.extend(risky[:3])

        critical_missing = len(missing) >= 2
        if score >= 75 and not critical_missing:
            return "BID", min(0.97, 0.55 + score / 200), reasons or ["Strong overall match across core factors"], "Proceed to capture and proposal planning"
        if score >= 50:
            action = "Bid only with mitigation plan (partnering, compliance remediation, or scope refinement)"
            return "CONDITIONAL_BID", min(0.9, 0.45 + score / 250), reasons or ["Moderate fit with manageable risks"], action
        action = "Do not bid now; address capability/compliance gaps or pursue as subcontractor"
        return "NO_BID", min(0.88, 0.5 + (100 - score) / 250), reasons or ["Low fit against critical bid factors"], action

    def _improvement_recommendations(self, missing: List[str], risky: List[str]) -> List[str]:
        recommendations: List[str] = []
        if missing:
            recommendations.append("Close certification/compliance gaps before next pursuit cycle")
        if risky:
            recommendations.append("Add partners/subcontractors for missing technical areas")
        recommendations.append("Build reusable proposal artifacts for common requirement patterns")
        return recommendations[:5]

    def _estimate_effort(
        self,
        score: float,
        missing: List[str],
        risky: List[str],
        effort_payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        gap_pressure = len(missing) * 2 + len(risky)
        baseline_level = effort_payload.get("complexity_level", "medium")
        baseline_hours = effort_payload.get("estimated_hours_range", "40-80")
        if score >= 75 and gap_pressure <= 2:
            return {"level": baseline_level, "hours": baseline_hours, "notes": "Minor tailoring and compliance verification"}
        if score >= 50 and gap_pressure <= 6:
            return {"level": baseline_level, "hours": baseline_hours, "notes": "Requires mitigation planning and additional artifacts"}
        return {"level": "high", "hours": baseline_hours, "notes": "Significant gaps and elevated delivery risk"}

    def _suggested_strategy(self, decision: str, blockers: List[str], missing: List[str], risky: List[str]) -> str:
        if decision == "NO_BID":
            if blockers:
                return "Skip or pursue only via strategic partner once blockers are resolved"
            return "Skip direct bid; pursue subcontracting or wait for better-fit opportunities"
        if decision == "CONDITIONAL_BID":
            if missing:
                return "Bid conditionally with compliance remediation and partner support"
            return "Bid with risk controls and narrowed scope commitments"
        return "Proceed with direct bid and prioritize proposal quality for differentiators"

    def _win_probability(
        self,
        match_score: float,
        missing: List[str],
        risky: List[str],
        rfp: Dict[str, Any],
        company: Dict[str, Any],
    ) -> Tuple[float, List[str]]:
        probability = match_score / 100.0
        reasons = [f"Base probability from match score: {match_score:.1f}%"]

        penalty = 0.0
        penalty += min(0.35, 0.08 * len(missing))
        penalty += min(0.25, 0.04 * len(risky))

        value = rfp.get("estimated_value")
        capacity = company.get("project_capacity_usd")
        if isinstance(value, (int, float)) and isinstance(capacity, (int, float)) and capacity > 0 and value > capacity:
            penalty += min(0.2, (value - capacity) / capacity * 0.08)
            reasons.append("Penalty applied: contract value exceeds inferred company project capacity")

        probability = max(0.01, min(0.99, probability - penalty))
        if missing:
            reasons.append(f"Penalty from compliance/certification gaps: {len(missing)}")
        if risky:
            reasons.append(f"Penalty from technical risk items: {len(risky)}")

        return probability, reasons
