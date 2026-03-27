"""
Deep RFP understanding engine for structured extraction.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List


class RFPAnalysisService:
    """Produce deep structured understanding for each selected RFP."""

    def analyze_rfps(self, rfps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [self._analyze_single(rfp) for rfp in rfps]

    def _analyze_single(self, rfp: Dict[str, Any]) -> Dict[str, Any]:
        text = " ".join([rfp.get("title", ""), rfp.get("description", "")]).lower()

        scope = self._extract_scope(rfp)
        technical_requirements = self._extract_technical_requirements(text)
        compliance_requirements = self._extract_compliance_requirements(text)
        budget_signals = self._extract_budget_signals(rfp)
        timeline = self._extract_timeline(rfp)

        return {
            "rfp_id": rfp.get("id"),
            "scope": scope,
            "technical_requirements": technical_requirements,
            "timeline": timeline,
            "budget_signals": budget_signals,
            "compliance_requirements": compliance_requirements,
            "structured_rfp_analysis": {
                "scope": scope,
                "technical_requirements": technical_requirements,
                "timeline": timeline,
                "budget_signals": budget_signals,
                "compliance_requirements": compliance_requirements,
            },
        }

    def _extract_scope(self, rfp: Dict[str, Any]) -> str:
        title = rfp.get("title", "Untitled opportunity")
        agency = rfp.get("agency", "Agency")
        description = (rfp.get("description", "") or "").strip()
        summary = description.split(".")[0].strip() if description else "Comprehensive delivery and operational support scope"
        return f"{agency} requires {title.lower()} with scope centered on {summary}."

    def _extract_technical_requirements(self, text: str) -> List[str]:
        signals = {
            "Cloud architecture and migration execution": ["cloud", "migration", "aws", "azure"],
            "Platform integration and API modernization": ["api", "integration", "microservices"],
            "Data engineering and analytics workflow": ["data", "etl", "analytics", "lakehouse"],
            "Cybersecurity controls and threat monitoring": ["cyber", "zero trust", "siem", "soc"],
            "Program governance and service-level reporting": ["sla", "governance", "kpi", "performance"],
        }
        requirements = [label for label, keys in signals.items() if any(key in text for key in keys)]
        return requirements or ["Technical and operational execution against solicitation requirements"]

    def _extract_compliance_requirements(self, text: str) -> List[str]:
        compliance_map = {
            "FedRAMP controls": ["fedramp"],
            "NIST 800-53 control alignment": ["nist"],
            "FAR/DFARS contractual compliance": ["far", "dfars", "dod"],
            "CMMC implementation evidence": ["cmmc"],
            "Section 508 accessibility": ["508", "accessibility"],
        }
        requirements = [label for label, keys in compliance_map.items() if any(key in text for key in keys)]
        return requirements or ["Agency and federal acquisition compliance evidence required"]

    def _extract_budget_signals(self, rfp: Dict[str, Any]) -> Dict[str, Any]:
        value = float(rfp.get("estimated_value") or 0.0)
        if value <= 0:
            range_label = "Undisclosed"
            budget_tier = "unknown"
        elif value < 1_500_000:
            range_label = "Below $1.5M"
            budget_tier = "low"
        elif value < 8_000_000:
            range_label = "$1.5M - $8M"
            budget_tier = "medium"
        else:
            range_label = "Above $8M"
            budget_tier = "high"

        return {
            "estimated_value": round(value, 2),
            "budget_range": range_label,
            "budget_tier": budget_tier,
        }

    def _extract_timeline(self, rfp: Dict[str, Any]) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        deadline_raw = rfp.get("submission_deadline")

        days_to_deadline = None
        urgency = "moderate"
        timeline_window = "4-8 weeks"

        if deadline_raw:
            try:
                deadline = datetime.fromisoformat(str(deadline_raw).replace("Z", "+00:00"))
                if deadline.tzinfo is None:
                    deadline = deadline.replace(tzinfo=timezone.utc)
                days_to_deadline = max(0, (deadline - now).days)
                if days_to_deadline <= 14:
                    urgency = "high"
                    timeline_window = "1-2 weeks"
                elif days_to_deadline <= 35:
                    urgency = "moderate"
                    timeline_window = "2-5 weeks"
                else:
                    urgency = "low"
                    timeline_window = "5-10 weeks"
            except Exception:
                pass

        return {
            "days_to_deadline": days_to_deadline if days_to_deadline is not None else 30,
            "urgency": urgency,
            "proposal_timeline_window": timeline_window,
        }
