"""Phase 2 deterministic match engine for opportunity qualification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Set


STOP_WORDS: Set[str] = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "into",
    "this",
    "that",
    "will",
    "shall",
    "must",
    "agency",
    "department",
    "services",
    "service",
    "contract",
    "opportunity",
    "federal",
    "government",
    "system",
    "platform",
}

SEMANTIC_MAP: Dict[str, Set[str]] = {
    "cybersecurity": {"cybersecurity", "cyber", "security", "threat", "siem", "soc", "zero", "trust", "incident"},
    "saas": {"saas", "software", "platform", "subscription", "cloud", "hosted"},
    "cloud": {"cloud", "aws", "azure", "gcp", "migration", "container", "kubernetes"},
    "zero trust": {"zero", "trust", "identity", "access", "iam"},
    "siem": {"siem", "monitoring", "log", "threat", "detection"},
    "fedramp": {"fedramp", "ato", "authorization"},
    "soc2": {"soc2", "soc", "audit"},
    "nist": {"nist", "800", "53", "rmf"},
    "defense": {"defense", "dod", "army", "navy", "air", "spaceforce"},
    "federal": {"federal", "civilian", "us", "government"},
}

COMPLIANCE_REQUIREMENTS: Dict[str, Set[str]] = {
    "FedRAMP": {"fedramp", "ato"},
    "NIST": {"nist", "800", "rmf", "fisma"},
    "CMMC": {"cmmc", "dfars"},
    "SOC2": {"soc2", "soc"},
}

AGENCY_MAP: Dict[str, Set[str]] = {
    "defense": {"dod", "department of defense", "army", "navy", "air force", "space force"},
    "federal": {"department", "administration", "agency", "federal"},
    "civilian": {"dhs", "gsa", "hhs", "va", "treasury", "energy", "commerce"},
}


@dataclass
class ComponentScores:
    capability_score: int
    service_score: int
    compliance_score: int
    agency_score: int
    timeline_score: int
    penalty_total: int


class Phase2MatchEngine:
    """Deterministic rule-based scorer for BID/REVIEW/SKIP decisions."""

    def compute_match(self, company_profile: Dict[str, Any], opportunity: Dict[str, Any]) -> Dict[str, Any]:
        opp_text = self._build_opportunity_text(opportunity)
        opp_tokens = self._tokenize(opp_text)

        services = [str(x).strip() for x in (company_profile.get("services") or []) if str(x).strip()]
        capabilities = [str(x).strip() for x in (company_profile.get("capabilities") or []) if str(x).strip()]
        certifications = [str(x).strip() for x in (company_profile.get("certifications") or []) if str(x).strip()]
        industry_focus = [str(x).strip() for x in (company_profile.get("industry_focus") or []) if str(x).strip()]

        capability_score, missing_capabilities = self._capability_component(capabilities, opp_tokens)
        service_score = self._service_component(services, opp_tokens)
        compliance_score, missing_compliance = self._compliance_component(certifications, opp_tokens)
        agency_score = self._agency_component(industry_focus, str(opportunity.get("agency") or ""))
        timeline_score, deadline_days = self._timeline_component(opportunity.get("response_deadline"))

        risk_flags: List[str] = []
        penalties = 0

        if missing_compliance:
            penalties += 10
            risk_flags.append("missing_compliance")

        description = str(opportunity.get("description") or "").strip()
        if len(description) < 40:
            penalties += 5
            risk_flags.append("unclear_scope")

        if deadline_days is not None and 0 <= deadline_days < 15:
            penalties += 5
            risk_flags.append("tight_deadline")
        elif deadline_days is not None and deadline_days < 0:
            risk_flags.append("expired")

        raw_total = capability_score + service_score + compliance_score + agency_score + timeline_score
        final_score = max(0, min(100, raw_total - penalties))

        if final_score >= 70:
            decision = "BID"
        elif final_score >= 40:
            decision = "REVIEW"
        else:
            decision = "SKIP"

        why_this_matters = self._build_why(
            capability_score=capability_score,
            service_score=service_score,
            compliance_score=compliance_score,
            agency_score=agency_score,
            timeline_score=timeline_score,
            deadline_days=deadline_days,
            penalties=penalties,
        )

        capability_gaps = missing_capabilities + [f"Missing certification: {x}" for x in missing_compliance]
        next_steps = self._next_steps(decision=decision, risk_flags=risk_flags, capability_gaps=capability_gaps)

        debug = {
            "opportunity_id": opportunity.get("opportunity_id"),
            "capability_score": capability_score,
            "service_score": service_score,
            "compliance_score": compliance_score,
            "agency_score": agency_score,
            "timeline_score": timeline_score,
            "penalty_total": penalties,
            "final_score": final_score,
            "decision": decision,
        }

        return {
            "opportunity_id": opportunity.get("opportunity_id"),
            "match_score": final_score,
            "decision": decision,
            "why_this_matters": why_this_matters,
            "risk_flags": risk_flags,
            "capability_gaps": capability_gaps,
            "next_steps": next_steps,
            "debug": debug,
        }

    def _build_opportunity_text(self, opportunity: Dict[str, Any]) -> str:
        chunks = [
            str(opportunity.get("title") or ""),
            str(opportunity.get("agency") or ""),
            str(opportunity.get("description") or ""),
        ]
        return " ".join(chunks).strip()

    def _tokenize(self, text: str) -> Set[str]:
        raw = re.sub(r"[^a-zA-Z0-9\s]", " ", text.lower())
        tokens = {tok for tok in raw.split() if len(tok) > 2 and tok not in STOP_WORDS}
        return tokens

    def _expanded_terms(self, terms: Iterable[str]) -> Set[str]:
        expanded: Set[str] = set()
        for term in terms:
            lower = term.lower().strip()
            if not lower:
                continue
            expanded.update(self._tokenize(lower))
            for key, synonyms in SEMANTIC_MAP.items():
                if key in lower or lower in key or lower in synonyms:
                    expanded.update(synonyms)
        return expanded

    def _overlap_ratio(self, lhs: Set[str], rhs: Set[str]) -> float:
        if not lhs:
            return 0.0
        overlap = lhs.intersection(rhs)
        return len(overlap) / len(lhs)

    def _capability_component(self, capabilities: List[str], opp_tokens: Set[str]) -> tuple[int, List[str]]:
        if not capabilities:
            return 0, []

        hits = 0
        gaps: List[str] = []
        for capability in capabilities:
            cap_terms = self._expanded_terms([capability])
            if cap_terms and len(cap_terms.intersection(opp_tokens)) == 0:
                gaps.append(f"Missing technical capability evidence: {capability}")
            else:
                hits += 1

        ratio = hits / max(1, len(capabilities))
        score = round(40 * ratio)
        return max(0, min(40, score)), gaps

    def _service_component(self, services: List[str], opp_tokens: Set[str]) -> int:
        if not services:
            return 0

        hits = 0
        for service in services:
            service_terms = self._expanded_terms([service])
            if service_terms and len(service_terms.intersection(opp_tokens)) > 0:
                hits += 1

        ratio = hits / max(1, len(services))
        score = round(20 * ratio)
        return max(0, min(20, score))

    def _compliance_component(self, certifications: List[str], opp_tokens: Set[str]) -> tuple[int, List[str]]:
        required: List[str] = []
        for cert_name, terms in COMPLIANCE_REQUIREMENTS.items():
            if len(terms.intersection(opp_tokens)) > 0:
                required.append(cert_name)

        if not required:
            return 15, []

        cert_tokens = self._expanded_terms(certifications)
        matched = 0
        missing: List[str] = []

        for cert_name in required:
            req_terms = COMPLIANCE_REQUIREMENTS[cert_name]
            if len(req_terms.intersection(cert_tokens)) > 0:
                matched += 1
            else:
                missing.append(cert_name)

        ratio = matched / max(1, len(required))
        score = round(15 * ratio)
        return max(0, min(15, score)), missing

    def _agency_component(self, industry_focus: List[str], agency: str) -> int:
        agency_lower = agency.lower().strip()
        if not agency_lower:
            normalized_focus = {x.lower().strip() for x in industry_focus}
            if normalized_focus.intersection({"federal", "defense", "civilian"}):
                return 5
            return 0

        focus_terms = self._expanded_terms(industry_focus)
        agency_terms = self._tokenize(agency_lower)

        for focus in industry_focus:
            mapped = AGENCY_MAP.get(focus.lower().strip(), set())
            if any(term in agency_lower for term in mapped):
                return 10

        ratio = self._overlap_ratio(focus_terms, agency_terms)
        score = round(10 * ratio)
        return max(0, min(10, score))

    def _timeline_component(self, response_deadline: Any) -> tuple[int, int | None]:
        deadline = self._coerce_datetime(response_deadline)
        if deadline is None:
            return 5, None

        now = datetime.now(timezone.utc)
        delta = deadline - now
        days_left = int(delta.total_seconds() // 86400)

        if days_left < 0:
            return 0, days_left
        if days_left > 30:
            return 15, days_left
        if days_left >= 15:
            return 10, days_left
        return 5, days_left

    def _coerce_datetime(self, value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value

        text = str(value).strip()
        if not text:
            return None

        candidate = text.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(candidate)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed
        except ValueError:
            return None

    def _build_why(
        self,
        capability_score: int,
        service_score: int,
        compliance_score: int,
        agency_score: int,
        timeline_score: int,
        deadline_days: int | None,
        penalties: int,
    ) -> str:
        timeline_note = (
            f"Timeline score: {timeline_score}/15 with {deadline_days} days remaining."
            if deadline_days is not None
            else f"Timeline score: {timeline_score}/15 with unknown deadline precision."
        )
        return (
            f"Capability match: {capability_score}/40. "
            f"Service alignment: {service_score}/20. "
            f"Compliance match: {compliance_score}/15. "
            f"Agency relevance: {agency_score}/10. "
            f"{timeline_note} "
            f"Risk penalties applied: {penalties}."
        )

    def _next_steps(self, decision: str, risk_flags: List[str], capability_gaps: List[str]) -> List[str]:
        steps: List[str] = []

        if decision == "BID":
            steps.extend(
                [
                    "Confirm solicitation scope and submission format",
                    "Prepare capability statement mapped to requirements",
                    "Identify contracting officer and clarification deadline",
                    "Build compliance evidence package",
                ]
            )
        elif decision == "REVIEW":
            steps.extend(
                [
                    "Run internal gate review for capability and compliance fit",
                    "Resolve top two capability gaps",
                    "Contact agency POC for scope clarification",
                    "Recompute score after gap remediation",
                ]
            )
        else:
            steps.extend(
                [
                    "Document no-bid rationale with score breakdown",
                    "Archive opportunity and monitor amendments",
                    "Track capability uplift items for future pursuits",
                ]
            )

        if "missing_compliance" in risk_flags:
            steps.insert(0, "Validate certification path for required compliance controls")
        if capability_gaps:
            steps.append("Assign owners for each listed capability gap")
        return steps
