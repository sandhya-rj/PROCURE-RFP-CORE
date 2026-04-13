"""Phase 6 deterministic procurement intelligence engine.

This module provides explainable, non-LLM prediction and strategy outputs.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional


logger = logging.getLogger(__name__)


TOKEN_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9\-]{1,}")
STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "will",
    "shall",
    "agency",
    "federal",
    "government",
    "services",
    "requirements",
    "contract",
    "opportunity",
    "program",
    "support",
    "provide",
}

KNOWN_COMPETITOR_BUCKETS = [
    "Incumbent Prime Category",
    "Cybersecurity Specialist Category",
    "Cloud Integration Category",
    "Compliance-First Integrator Category",
    "Small Business Set-Aside Specialist Category",
]


@dataclass(frozen=True)
class PredictiveWeights:
    capability_fit: float = 0.30
    compliance_alignment: float = 0.25
    past_performance: float = 0.20
    timeline_score: float = 0.15
    agency_familiarity: float = 0.10


class Phase6IntelligenceEngine:
    """Explainable rule-based prediction and strategy engine."""

    def __init__(self) -> None:
        self.base_weights = PredictiveWeights()

    def evaluate_opportunity(
        self,
        company_profile: Dict[str, Any],
        opportunity: Dict[str, Any],
        analysis: Dict[str, Any],
        historical_opportunities: List[Dict[str, Any]],
        behavior_profile: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        behavior_profile = behavior_profile or {}

        opportunity_text = self._compose_opportunity_text(opportunity, analysis)
        opportunity_tokens = self._tokenize(opportunity_text)

        service_terms = self._collect_terms(company_profile.get("services") or [])
        capability_terms = self._collect_terms(company_profile.get("capabilities") or [])
        cert_terms = self._collect_terms(company_profile.get("certifications") or [])

        required_terms = self._collect_terms((analysis.get("technical_requirements") or []) + (analysis.get("compliance_requirements") or []))

        # Fail closed for insufficient evidence.
        if len(opportunity_tokens) < 8 or (not required_terms and not service_terms and not capability_terms):
            result = {
                "win_probability": None,
                "confidence_score": 0.0,
                "explanation": [
                    "Prediction withheld: insufficient deterministic evidence from opportunity requirements and profile signals."
                ],
                "score_components": {
                    "capability_fit": 0.0,
                    "compliance_alignment": 0.0,
                    "past_performance": 0.0,
                    "timeline_score": 0.0,
                    "agency_familiarity": 0.0,
                },
                "features_used": [
                    "technical_requirements",
                    "compliance_requirements",
                    "company_services",
                    "company_capabilities",
                    "company_certifications",
                    "response_deadline",
                    "agency",
                ],
                "competitor_insight": [],
                "positioning_strategy": [
                    "Collect richer requirement and profile evidence before pursuit prediction.",
                ],
                "capability_gaps": [
                    "Insufficient requirement evidence for reliable gap detection.",
                ],
                "confidence_factors": {
                    "requirements_present": bool(required_terms),
                    "opportunity_tokens": len(opportunity_tokens),
                    "historical_samples": len(historical_opportunities),
                },
            }
            self._log_prediction(opportunity, result)
            return result

        capability_fit, capability_gaps = self._capability_fit(capability_terms, service_terms, required_terms)
        compliance_alignment, compliance_gaps = self._compliance_alignment(cert_terms, required_terms)
        past_performance = self._past_performance_similarity(opportunity_tokens, historical_opportunities)
        timeline_score = self._timeline_feasibility(opportunity.get("response_deadline"))
        agency_familiarity = self._agency_familiarity(opportunity.get("agency"), historical_opportunities)

        score_components = {
            "capability_fit": capability_fit,
            "compliance_alignment": compliance_alignment,
            "past_performance": past_performance,
            "timeline_score": timeline_score,
            "agency_familiarity": agency_familiarity,
        }

        adjusted_weights = self._adjust_weights_for_behavior(
            base=self.base_weights,
            behavior_profile=behavior_profile,
            opportunity_tokens=opportunity_tokens,
        )

        win_probability = (
            adjusted_weights["capability_fit"] * capability_fit
            + adjusted_weights["compliance_alignment"] * compliance_alignment
            + adjusted_weights["past_performance"] * past_performance
            + adjusted_weights["timeline_score"] * timeline_score
            + adjusted_weights["agency_familiarity"] * agency_familiarity
        )
        win_probability = round(max(0.0, min(1.0, win_probability)), 4)

        confidence_score = self._confidence_score(
            required_terms_count=len(required_terms),
            historical_count=len(historical_opportunities),
            opportunity_tokens_count=len(opportunity_tokens),
            behavior_signal_strength=float(behavior_profile.get("signal_strength") or 0.0),
        )

        explanation = self._build_explanation(
            opportunity=opportunity,
            score_components=score_components,
            win_probability=win_probability,
            capability_gaps=capability_gaps + compliance_gaps,
            timeline_score=timeline_score,
        )

        competitors = self._competitor_insight(
            opportunity=opportunity,
            required_terms=required_terms,
            historical_opportunities=historical_opportunities,
        )

        positioning = self._positioning_strategy(
            opportunity=opportunity,
            score_components=score_components,
            capability_gaps=capability_gaps + compliance_gaps,
            competitors=competitors,
        )

        result = {
            "win_probability": win_probability,
            "confidence_score": confidence_score,
            "explanation": explanation,
            "score_components": score_components,
            "features_used": [
                "technical_requirements",
                "compliance_requirements",
                "company_services",
                "company_capabilities",
                "company_certifications",
                "response_deadline",
                "agency",
                "historical_opportunity_similarity",
                "user_behavior_signals",
            ],
            "competitor_insight": competitors,
            "positioning_strategy": positioning,
            "capability_gaps": (capability_gaps + compliance_gaps)[:6],
            "confidence_factors": {
                "requirements_present": len(required_terms),
                "historical_samples": len(historical_opportunities),
                "behavior_signal_strength": float(behavior_profile.get("signal_strength") or 0.0),
            },
            "weights": adjusted_weights,
        }

        self._log_prediction(opportunity, result)
        return result

    def build_market_intelligence(
        self,
        opportunities: List[Dict[str, Any]],
        analyzed: List[Dict[str, Any]],
        user_queries: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        user_queries = user_queries or []

        agency_counts: Dict[str, int] = {}
        capability_counts: Dict[str, int] = {}
        contract_type_counts: Dict[str, int] = {}

        for opp in opportunities:
            agency = str(opp.get("agency") or "").strip()
            notice_type = str(opp.get("notice_type") or "").strip()
            if agency:
                agency_counts[agency] = agency_counts.get(agency, 0) + 1
            if notice_type:
                contract_type_counts[notice_type] = contract_type_counts.get(notice_type, 0) + 1

        for item in analyzed:
            for req in item.get("technical_requirements", []) or []:
                key = str(req).strip()
                if key:
                    capability_counts[key] = capability_counts.get(key, 0) + 1

        top_agencies = [k for k, _ in sorted(agency_counts.items(), key=lambda x: x[1], reverse=True)[:5]]
        demand_trends = [k for k, _ in sorted(capability_counts.items(), key=lambda x: x[1], reverse=True)[:5]]
        growing_contract_types = [k for k, _ in sorted(contract_type_counts.items(), key=lambda x: x[1], reverse=True)[:4]]

        query_terms = self._collect_terms(user_queries)
        personalized_focus = [x for x in demand_trends if any(t in x.lower() for t in query_terms)][:3]

        return {
            "top_agencies": top_agencies,
            "demand_trends": demand_trends,
            "growing_contract_types": growing_contract_types,
            "personalized_focus": personalized_focus,
        }

    def recommend_next_actions(self, opportunities: List[Dict[str, Any]]) -> List[str]:
        scored = [item for item in opportunities if item.get("win_probability") is not None]
        if not scored:
            return ["Gather additional requirement evidence before next pursuit decisions."]

        scored.sort(key=lambda x: float(x.get("win_probability") or 0.0), reverse=True)
        top = scored[:3]
        low = [item for item in scored if float(item.get("win_probability") or 0.0) < 0.4][:2]

        actions: List[str] = []
        for item in top:
            actions.append(
                f"Pursue {item.get('title', 'opportunity')} with win probability {float(item.get('win_probability') or 0.0):.2f}."
            )
        for item in low:
            actions.append(
                f"Defer {item.get('title', 'opportunity')} until capability gaps are closed."
            )

        if not actions:
            actions.append("Continue balanced REVIEW workflow across qualified opportunities.")

        return actions[:6]

    def _compose_opportunity_text(self, opportunity: Dict[str, Any], analysis: Dict[str, Any]) -> str:
        chunks = [
            str(opportunity.get("title") or ""),
            str(opportunity.get("agency") or ""),
            str(opportunity.get("description") or ""),
            " ".join(str(x) for x in (analysis.get("technical_requirements") or [])),
            " ".join(str(x) for x in (analysis.get("compliance_requirements") or [])),
        ]
        return " ".join(x for x in chunks if x).strip().lower()

    def _tokenize(self, text: str) -> set[str]:
        tokens = {m.group(0).lower() for m in TOKEN_RE.finditer(text or "")}
        return {t for t in tokens if len(t) > 2 and t not in STOPWORDS}

    def _collect_terms(self, values: Iterable[Any]) -> set[str]:
        terms: set[str] = set()
        for value in values:
            terms.update(self._tokenize(str(value or "")))
        return terms

    def _capability_fit(self, capability_terms: set[str], service_terms: set[str], required_terms: set[str]) -> tuple[float, List[str]]:
        profile_terms = capability_terms.union(service_terms)
        if not required_terms:
            return 0.5, []

        overlap = profile_terms.intersection(required_terms)
        ratio = len(overlap) / max(1, len(required_terms))

        gaps = [term for term in sorted(required_terms) if term not in profile_terms][:6]
        score = round(max(0.0, min(1.0, ratio)), 4)
        return score, [f"Missing capability evidence for '{g}'" for g in gaps]

    def _compliance_alignment(self, cert_terms: set[str], required_terms: set[str]) -> tuple[float, List[str]]:
        compliance_tokens = {
            "fedramp",
            "ato",
            "nist",
            "fisma",
            "cmmc",
            "dfars",
            "soc2",
            "iso27001",
            "hipaa",
        }
        required_compliance = sorted([t for t in required_terms if t in compliance_tokens])

        if not required_compliance:
            return 0.8, []

        hit = len([t for t in required_compliance if t in cert_terms])
        score = round(hit / max(1, len(required_compliance)), 4)
        missing = [t for t in required_compliance if t not in cert_terms]
        return score, [f"Missing certification or control evidence for '{m}'" for m in missing]

    def _past_performance_similarity(self, opportunity_tokens: set[str], historical_opportunities: List[Dict[str, Any]]) -> float:
        if not historical_opportunities:
            return 0.4

        sims: List[float] = []
        for row in historical_opportunities[:60]:
            row_tokens = self._tokenize(
                " ".join(
                    [
                        str(row.get("title") or ""),
                        str(row.get("agency") or ""),
                        str(row.get("description") or ""),
                    ]
                )
            )
            if not row_tokens:
                continue
            inter = len(opportunity_tokens.intersection(row_tokens))
            union = len(opportunity_tokens.union(row_tokens))
            sims.append((inter / union) if union else 0.0)

        if not sims:
            return 0.4
        return round(max(0.0, min(1.0, sum(sims) / len(sims))), 4)

    def _timeline_feasibility(self, deadline_value: Any) -> float:
        if not deadline_value:
            return 0.5

        deadline_dt = self._coerce_dt(deadline_value)
        if deadline_dt is None:
            return 0.5

        days_left = (deadline_dt - datetime.now(timezone.utc)).total_seconds() / 86400
        if days_left < 0:
            return 0.0
        if days_left < 7:
            return 0.25
        if days_left < 15:
            return 0.45
        if days_left < 30:
            return 0.7
        return 0.9

    def _agency_familiarity(self, agency_value: Any, historical_opportunities: List[Dict[str, Any]]) -> float:
        agency = str(agency_value or "").strip().lower()
        if not agency:
            return 0.4
        if not historical_opportunities:
            return 0.4

        same = 0
        total = 0
        for row in historical_opportunities[:80]:
            row_agency = str(row.get("agency") or "").strip().lower()
            if not row_agency:
                continue
            total += 1
            if row_agency == agency:
                same += 1

        if total == 0:
            return 0.4
        return round(max(0.0, min(1.0, same / total)), 4)

    def _adjust_weights_for_behavior(
        self,
        base: PredictiveWeights,
        behavior_profile: Dict[str, Any],
        opportunity_tokens: set[str],
    ) -> Dict[str, float]:
        weights = {
            "capability_fit": base.capability_fit,
            "compliance_alignment": base.compliance_alignment,
            "past_performance": base.past_performance,
            "timeline_score": base.timeline_score,
            "agency_familiarity": base.agency_familiarity,
        }

        preferred_terms = {str(t).lower() for t in (behavior_profile.get("preferred_terms") or [])}
        overlap = preferred_terms.intersection(opportunity_tokens)

        if overlap:
            weights["capability_fit"] += 0.03
            weights["past_performance"] += 0.02
            weights["timeline_score"] -= 0.03
            weights["agency_familiarity"] -= 0.02

        total = sum(weights.values())
        for k in list(weights.keys()):
            weights[k] = round(weights[k] / total, 6)
        return weights

    def _confidence_score(
        self,
        required_terms_count: int,
        historical_count: int,
        opportunity_tokens_count: int,
        behavior_signal_strength: float,
    ) -> float:
        req = min(1.0, required_terms_count / 12)
        hist = min(1.0, historical_count / 30)
        tok = min(1.0, opportunity_tokens_count / 80)
        beh = max(0.0, min(1.0, behavior_signal_strength))
        score = 0.45 * req + 0.30 * hist + 0.20 * tok + 0.05 * beh
        return round(max(0.0, min(1.0, score)), 4)

    def _build_explanation(
        self,
        opportunity: Dict[str, Any],
        score_components: Dict[str, float],
        win_probability: float,
        capability_gaps: List[str],
        timeline_score: float,
    ) -> List[str]:
        explanation: List[str] = []
        agency = str(opportunity.get("agency") or "Unknown Agency")
        title = str(opportunity.get("title") or "Opportunity")

        top_component = max(score_components.items(), key=lambda x: x[1])
        explanation.append(
            f"Top signal: {top_component[0]} contributed {top_component[1]:.2f} for '{title}' at agency {agency}."
        )

        if score_components["compliance_alignment"] >= 0.8:
            explanation.append("Compliance alignment is strong against extracted requirement signals.")
        elif score_components["compliance_alignment"] < 0.4:
            explanation.append("Compliance readiness is weak relative to extracted controls.")

        if timeline_score < 0.5:
            explanation.append("Short response timeline reduces execution feasibility.")

        if capability_gaps:
            explanation.append(f"Detected capability gap impact: {capability_gaps[0]}.")

        explanation.append(f"Final deterministic win probability = {win_probability:.2f}.")
        return explanation[:6]

    def _competitor_insight(
        self,
        opportunity: Dict[str, Any],
        required_terms: set[str],
        historical_opportunities: List[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        agency = str(opportunity.get("agency") or "Unknown Agency")
        notice_type = str(opportunity.get("notice_type") or "Unknown Type")

        has_compliance = any(t in required_terms for t in {"fedramp", "cmmc", "dfars", "nist", "fisma"})
        has_cloud = any(t in required_terms for t in {"cloud", "aws", "azure", "kubernetes", "container"})
        has_cyber = any(t in required_terms for t in {"cyber", "siem", "zero", "trust", "soc"})

        insights: List[Dict[str, str]] = []
        insights.append(
            {
                "name": "Incumbent Prime Category",
                "reason": f"Repeated solicitations from {agency} indicate incumbent-category competition likelihood.",
            }
        )

        if has_cyber:
            insights.append(
                {
                    "name": "Cybersecurity Specialist Category",
                    "reason": "Technical requirement keywords indicate cybersecurity-specialist bidder patterns.",
                }
            )
        if has_cloud:
            insights.append(
                {
                    "name": "Cloud Integration Category",
                    "reason": "Cloud-centric scope signals attract cloud-integration focused vendors.",
                }
            )
        if has_compliance:
            insights.append(
                {
                    "name": "Compliance-First Integrator Category",
                    "reason": "Compliance-heavy requirements increase participation from compliance-focused integrators.",
                }
            )
        if "set aside" in notice_type.lower() or "8(a)" in notice_type.lower() or "small business" in notice_type.lower():
            insights.append(
                {
                    "name": "Small Business Set-Aside Specialist Category",
                    "reason": "Notice type indicates likely competition among set-aside specialist contractors.",
                }
            )

        filtered: List[Dict[str, str]] = []
        for item in insights:
            if item["name"] in KNOWN_COMPETITOR_BUCKETS:
                filtered.append(item)
        return filtered[:4]

    def _positioning_strategy(
        self,
        opportunity: Dict[str, Any],
        score_components: Dict[str, float],
        capability_gaps: List[str],
        competitors: List[Dict[str, str]],
    ) -> List[str]:
        agency = str(opportunity.get("agency") or "the target agency")
        strategy: List[str] = [
            f"Emphasize validated delivery outcomes aligned to {agency} mission priorities.",
        ]

        if score_components["compliance_alignment"] < 0.7:
            strategy.append("Lead with compliance remediation plan and evidence timeline to de-risk evaluation.")
        else:
            strategy.append("Differentiate with compliance maturity and audit-ready control evidence.")

        if capability_gaps:
            strategy.append(f"Address first critical gap explicitly: {capability_gaps[0]}.")

        if competitors:
            strategy.append(f"Differentiate against {competitors[0]['name']} through measurable implementation milestones.")

        if score_components["timeline_score"] < 0.5:
            strategy.append("Propose accelerated mobilization plan with 30-day execution checkpoints.")

        return strategy[:6]

    def _coerce_dt(self, value: Any) -> Optional[datetime]:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        text = str(value or "").strip()
        if not text:
            return None
        normalized = text.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    def _log_prediction(self, opportunity: Dict[str, Any], result: Dict[str, Any]) -> None:
        logger.info(
            "phase6.prediction features_used=%s score_components=%s final_probability=%s opportunity_id=%s",
            result.get("features_used"),
            result.get("score_components"),
            result.get("win_probability"),
            opportunity.get("opportunity_id") or opportunity.get("id"),
        )
