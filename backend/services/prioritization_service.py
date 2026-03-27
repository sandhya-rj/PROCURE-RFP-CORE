"""
Prioritization engine for ranking multiple RFP opportunities.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple


class PrioritizationService:
    """Execution intelligence ranking with focus-mode capacity constraints."""

    FOCUS_DIRECTIVE = "FOCUS ON THESE - IGNORE OTHERS"

    BRAND_AGENCIES = {
        "department of defense",
        "defense",
        "nasa",
        "department of energy",
        "department of homeland security",
        "va",
        "department of veterans affairs",
        "gsa",
        "hhs",
    }

    def rank(
        self,
        opportunities: List[Dict[str, Any]],
        capacity: int = 5,
        team: Dict[str, Any] | None = None,
        planning_horizon_weeks: int = 4,
    ) -> Dict[str, Any]:
        ranked: List[Dict[str, Any]] = []
        capacity = max(1, min(50, int(capacity or 5)))
        team_model = self._build_team_model(team, planning_horizon_weeks)

        for item in opportunities:
            roi_score = float(item.get("roi_score", 0.0))
            time_to_cash = self._time_to_cash_factor(item)
            adjusted_roi = self._adjusted_roi(roi_score, time_to_cash["time_to_cash_factor"])

            base_win_probability = float(item.get("win_probability", 0.0))
            adjusted_win_probability = self._feedback_adjusted_win_probability(item, base_win_probability)

            strategic_score, strategic_breakdown = self._strategic_score(item)
            risk_level, risk_score = self._risk_level(item)
            weights = self._dynamic_weights(item)
            similarity_score = self._similarity_to_past(item)
            capability_data_score = self._capability_data_availability(item)
            data_completeness_score = self._data_completeness(item)

            # Priority blends adjusted ROI, strategic fit, historical confidence, and execution risk.
            priority_score = (
                adjusted_roi * weights["roi"]
                + strategic_score * weights["strategic"]
                + (adjusted_win_probability * 100.0) * weights["win"]
                + (100.0 - risk_score) * weights["risk"]
                - (time_to_cash["time_to_cash_factor"] - 1.0) * 8.0
            )

            confidence = self._priority_confidence(
                item=item,
                win_probability=adjusted_win_probability,
                completeness_score=data_completeness_score,
                similarity_score=similarity_score,
                capability_data_score=capability_data_score,
                extraction_reliability=float(item.get("extraction_reliability", 0.7)),
                fallback_usage=float(item.get("fallback_usage", 0.0)),
            )

            execution_plan = self._execution_plan(item)
            item_effort_hours = self._effort_midpoint(item.get("effort_hours", "40-80"))

            payload = {
                **item,
                "base_win_probability": round(base_win_probability, 3),
                "win_probability": round(adjusted_win_probability, 3),
                "roi_score": round(adjusted_roi, 2),
                "raw_roi_score": round(roi_score, 2),
                "strategic_score": round(strategic_score, 2),
                "strategic_score_breakdown": strategic_breakdown,
                "time_to_cash_factor": round(time_to_cash["time_to_cash_factor"], 3),
                "payment_delay_days": time_to_cash["payment_delay_days"],
                "contract_duration_months": time_to_cash["contract_duration_months"],
                "data_completeness_score": round(data_completeness_score, 2),
                "similarity_to_past_score": round(similarity_score, 2),
                "capability_data_score": round(capability_data_score, 2),
                "risk_level": risk_level,
                "risk_score": round(risk_score, 2),
                "confidence": round(confidence, 3),
                "priority_score": round(priority_score, 2),
                "applied_weights": weights,
                "execution_plan": execution_plan,
                "effort_hours_midpoint": item_effort_hours,
            }
            ranked.append(payload)

        ranked.sort(key=lambda x: x["priority_score"], reverse=True)
        for item in ranked:
            item["recommendation"] = self._focus_recommendation(item)

        eligible = [item for item in ranked if item.get("decision") != "NO_BID"]
        focus_candidates = sorted(
            eligible,
            key=lambda x: (float(x.get("roi_score", 0.0)), float(x.get("priority_score", 0.0))),
            reverse=True,
        )
        focus_by_capacity = focus_candidates[:capacity]
        focus_selected, feasibility = self._feasible_portfolio(focus_by_capacity, team_model)
        schedule = self._simulate_schedule(focus_selected, team_model)
        focus_selected = schedule["adjusted_feasible_portfolio"]
        conflict_report = schedule["conflict_report"]
        feasibility["selected_count_after_timeline"] = len(focus_selected)
        focus_ids = {item.get("rfp_id") for item in focus_selected}

        focused = [item for item in ranked if item.get("rfp_id") in focus_ids]
        focused.sort(key=lambda x: x["priority_score"], reverse=True)

        for i, item in enumerate(focused, start=1):
            item["priority_rank"] = i
            item["focus"] = True
            item["recommendation"] = self._focus_recommendation(item)

        excluded = [item for item in ranked if item.get("rfp_id") not in focus_ids]
        for item in excluded:
            item["focus"] = False

        for item in focused:
            item["why_selected"] = self._why_selected(item)
            item["why_not_others"] = self._why_not_others(item, excluded)
            item["next_steps"] = item.get("execution_plan", {}).get("next_steps", [])
            item["compliance_steps"] = item.get("execution_plan", {}).get("compliance_steps", [])
            item["proposal_sections"] = item.get("execution_plan", {}).get("proposal_sections", [])
            item["agency_interaction_steps"] = item.get("execution_plan", {}).get("agency_interaction_steps", [])
            item["estimated_timeline"] = item.get("execution_plan", {}).get("estimated_timeline", "2-4 weeks")
            item["timeline_weeks"] = item.get("execution_plan", {}).get("timeline_weeks", {"start_week": 1, "end_week": 2})
            item["team_required"] = item.get("execution_plan", {}).get("team_required", {})

        focus_list = [
            {
                "rfp_id": item.get("rfp_id"),
                "title": item.get("title"),
                "priority_rank": item["priority_rank"],
                "recommendation": item["recommendation"],
            }
            for item in focused
        ]

        return {
            "total": len(ranked),
            "capacity": capacity,
            "focus_mode_recommendation": self.FOCUS_DIRECTIVE,
            "top_opportunities": focused,
            "recommended_focus_list": focus_list,
            "ignored_count": len(excluded),
            "portfolio_feasibility": feasibility,
            "conflict_report": conflict_report,
            "adjusted_feasible_portfolio": [item.get("rfp_id") for item in focus_selected],
        }

    @staticmethod
    def _build_team_model(team: Dict[str, Any] | None, planning_horizon_weeks: int) -> Dict[str, Any]:
        planning_horizon_weeks = max(1, min(16, int(planning_horizon_weeks or 4)))
        team = team or {}
        members = team.get("members") or []

        role_hours_week = {
            "engineers": 0.0,
            "proposal_writers": 0.0,
            "compliance_specialists": 0.0,
        }
        specializations: Dict[str, List[str]] = {
            "engineers": [],
            "proposal_writers": [],
            "compliance_specialists": [],
        }

        if members:
            role_map = {
                "engineer": "engineers",
                "proposal_writer": "proposal_writers",
                "compliance_specialist": "compliance_specialists",
            }
            for member in members:
                role_raw = str(member.get("role") or "").strip().lower()
                role = role_map.get(role_raw)
                if not role:
                    continue
                avail = float(member.get("availability_hours_per_week") or 0.0)
                role_hours_week[role] += max(0.0, avail)
                for spec in member.get("specializations") or []:
                    norm = str(spec).strip().lower()
                    if norm and norm not in specializations[role]:
                        specializations[role].append(norm)
        else:
            engineers = max(0, int(team.get("engineers", 0)))
            proposal_writers = max(0, int(team.get("proposal_writers", 0)))
            compliance_specialists = max(0, int(team.get("compliance_specialists", 0)))
            weekly_hours = 35.0
            role_hours_week["engineers"] = engineers * weekly_hours
            role_hours_week["proposal_writers"] = proposal_writers * weekly_hours
            role_hours_week["compliance_specialists"] = compliance_specialists * weekly_hours

        headcount = {
            "engineers": int(team.get("engineers", 0)),
            "proposal_writers": int(team.get("proposal_writers", 0)),
            "compliance_specialists": int(team.get("compliance_specialists", 0)),
        }
        if members:
            headcount = {
                "engineers": sum(1 for m in members if str(m.get("role", "")).strip().lower() == "engineer"),
                "proposal_writers": sum(1 for m in members if str(m.get("role", "")).strip().lower() == "proposal_writer"),
                "compliance_specialists": sum(1 for m in members if str(m.get("role", "")).strip().lower() == "compliance_specialist"),
            }

        capacity_hours = {
            role: role_hours_week[role] * planning_horizon_weeks
            for role in role_hours_week
        }

        return {
            "headcount": headcount,
            "planning_horizon_weeks": planning_horizon_weeks,
            "capacity_hours": capacity_hours,
            "role_hours_per_week": role_hours_week,
            "specializations": specializations,
            "members": members,
        }

    def _feasible_portfolio(self, candidates: List[Dict[str, Any]], team_model: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        remaining = dict(team_model["capacity_hours"])
        selected: List[Dict[str, Any]] = []
        available_specs = set()
        for specs in (team_model.get("specializations") or {}).values():
            for spec in specs:
                available_specs.add(str(spec).strip().lower())

        for item in candidates:
            team_required = item.get("execution_plan", {}).get("team_required", {})
            required_specs = [str(s).strip().lower() for s in (item.get("execution_plan", {}).get("specialization_needed") or [])]
            required_engineering = float(team_required.get("engineers_hours", 0.0))
            required_writing = float(team_required.get("proposal_writers_hours", 0.0))
            required_compliance = float(team_required.get("compliance_specialists_hours", 0.0))

            fits = (
                required_engineering <= remaining.get("engineers", 0.0)
                and required_writing <= remaining.get("proposal_writers", 0.0)
                and required_compliance <= remaining.get("compliance_specialists", 0.0)
            )
            if not fits:
                continue

            missing_specs = [s for s in required_specs if s not in available_specs]
            if missing_specs:
                continue

            selected.append(item)
            remaining["engineers"] -= required_engineering
            remaining["proposal_writers"] -= required_writing
            remaining["compliance_specialists"] -= required_compliance

        used = {
            role: team_model["capacity_hours"][role] - remaining[role]
            for role in team_model["capacity_hours"]
        }

        overload_detected = len(selected) < len(candidates)
        return selected, {
            "overload_detected": overload_detected,
            "team_capacity_hours": team_model["capacity_hours"],
            "team_used_hours": {k: round(v, 2) for k, v in used.items()},
            "team_remaining_hours": {k: round(v, 2) for k, v in remaining.items()},
            "available_specializations": sorted(available_specs),
            "selected_count": len(selected),
            "requested_count": len(candidates),
        }

    def _simulate_schedule(self, selected: List[Dict[str, Any]], team_model: Dict[str, Any]) -> Dict[str, Any]:
        horizon = int(team_model.get("planning_horizon_weeks", 4))
        role_week_capacity = {
            role: float(team_model.get("role_hours_per_week", {}).get(role, 0.0))
            for role in ["engineers", "proposal_writers", "compliance_specialists"]
        }
        week_remaining = {
            role: [role_week_capacity[role] for _ in range(horizon)]
            for role in role_week_capacity
        }

        conflict_details: List[Dict[str, Any]] = []
        feasible: List[Dict[str, Any]] = []

        for item in selected:
            plan = item.get("execution_plan", {})
            weeks = plan.get("timeline_weeks") or {"start_week": 1, "end_week": 2}
            start_idx = max(0, int(weeks.get("start_week", 1)) - 1)
            end_idx = min(horizon - 1, int(weeks.get("end_week", 2)) - 1)
            span = max(1, end_idx - start_idx + 1)

            req = plan.get("team_required", {})
            per_week_need = {
                "engineers": float(req.get("engineers_hours", 0.0)) / span,
                "proposal_writers": float(req.get("proposal_writers_hours", 0.0)) / span,
                "compliance_specialists": float(req.get("compliance_specialists_hours", 0.0)) / span,
            }

            fits = True
            missing_roles: List[str] = []
            for role, need in per_week_need.items():
                for w in range(start_idx, end_idx + 1):
                    if need > week_remaining[role][w] + 1e-6:
                        fits = False
                        missing_roles.append(role)
                        break

            if not fits:
                conflict_details.append(
                    {
                        "rfp_id": item.get("rfp_id"),
                        "title": item.get("title"),
                        "conflict_roles": sorted(set(missing_roles)),
                        "timeline_weeks": {"start_week": start_idx + 1, "end_week": end_idx + 1},
                    }
                )
                continue

            for role, need in per_week_need.items():
                for w in range(start_idx, end_idx + 1):
                    week_remaining[role][w] -= need

            feasible.append(item)

        return {
            "adjusted_feasible_portfolio": feasible,
            "conflict_report": {
                "has_conflicts": len(conflict_details) > 0,
                "conflict_count": len(conflict_details),
                "conflicts": conflict_details,
                "role_week_capacity": role_week_capacity,
            },
        }

    def _strategic_score(self, item: Dict[str, Any]) -> tuple[float, Dict[str, float]]:
        agency = str(item.get("agency") or "").lower()

        new_agency_entry = bool(item.get("new_agency_entry", False))
        contract_duration_months = int(item.get("contract_duration_months") or 12)
        procurement_type = str(item.get("procurement_type") or "").lower()
        summary = str(item.get("contract_summary") or "").lower()

        relationship_potential = min(100.0, 40.0 + contract_duration_months * 2.0)
        if any(term in summary for term in ["multi-year", "enterprise", "program", "follow-on"]):
            relationship_potential = min(100.0, relationship_potential + 12.0)

        renewal_probability = 45.0
        if procurement_type in {"idiq", "bpa"}:
            renewal_probability += 30.0
        if any(term in summary for term in ["option year", "renew", "extension"]):
            renewal_probability += 20.0
        renewal_probability = min(100.0, renewal_probability)

        brand_value = 45.0
        if any(a in agency for a in self.BRAND_AGENCIES):
            brand_value = 85.0
        elif "department" in agency or "administration" in agency:
            brand_value = 70.0

        agency_entry_score = 90.0 if new_agency_entry else 55.0

        breakdown = {
            "new_agency_entry": agency_entry_score,
            "relationship_potential": round(relationship_potential, 2),
            "renewal_probability": round(renewal_probability, 2),
            "brand_value": round(brand_value, 2),
        }

        score = (
            agency_entry_score * 0.30
            + relationship_potential * 0.25
            + renewal_probability * 0.25
            + brand_value * 0.20
        )
        return min(100.0, max(0.0, score)), breakdown

    def _time_to_cash_factor(self, item: Dict[str, Any]) -> Dict[str, float]:
        procurement_type = str(item.get("procurement_type") or "RFP").upper()
        summary = str(item.get("contract_summary") or "")

        delay_defaults = {
            "RFP": 60,
            "RFQ": 45,
            "RFI": 30,
            "IDIQ": 90,
            "BPA": 75,
            "GRANT": 120,
        }
        duration_defaults = {
            "RFP": 12,
            "RFQ": 6,
            "RFI": 3,
            "IDIQ": 36,
            "BPA": 24,
            "GRANT": 18,
        }

        payment_delay = delay_defaults.get(procurement_type, 60)
        net_match = re.search(r"net\s*(30|45|60|90)", summary, flags=re.IGNORECASE)
        if net_match:
            payment_delay = int(net_match.group(1))

        duration_months = duration_defaults.get(procurement_type, 12)
        years_match = re.search(r"(\d+)\s*(year|years)", summary, flags=re.IGNORECASE)
        months_match = re.search(r"(\d+)\s*(month|months)", summary, flags=re.IGNORECASE)
        if years_match:
            duration_months = int(years_match.group(1)) * 12
        elif months_match:
            duration_months = int(months_match.group(1))

        time_to_cash_factor = 1.0 + (payment_delay / 120.0) + (duration_months / 24.0)
        return {
            "payment_delay_days": float(payment_delay),
            "contract_duration_months": float(duration_months),
            "time_to_cash_factor": float(max(1.0, time_to_cash_factor)),
        }

    def _dynamic_weights(self, item: Dict[str, Any]) -> Dict[str, float]:
        historical_win_rate = item.get("historical_win_rate")
        historical_sample_size = int(item.get("historical_sample_size") or 0)

        weights = {
            "roi": 0.50,
            "strategic": 0.25,
            "win": 0.15,
            "risk": 0.15,
        }

        if historical_win_rate is None or historical_sample_size < 3:
            return weights

        rate = float(historical_win_rate)
        if rate >= 0.65:
            weights["roi"] += 0.05
            weights["win"] += 0.05
            weights["risk"] -= 0.03
            weights["strategic"] -= 0.02
        elif rate <= 0.35:
            weights["risk"] += 0.07
            weights["strategic"] += 0.03
            weights["roi"] -= 0.06
            weights["win"] -= 0.04

        # Normalize to avoid drift.
        total = sum(weights.values())
        if total <= 0:
            return {"roi": 0.50, "strategic": 0.25, "win": 0.15, "risk": 0.15}
        return {k: round(v / total, 4) for k, v in weights.items()}

    @staticmethod
    def _adjusted_roi(roi_score: float, time_to_cash_factor: float) -> float:
        adjusted = roi_score * (1.0 / max(1.0, time_to_cash_factor))
        return max(0.0, min(100.0, adjusted))

    @staticmethod
    def _feedback_adjusted_win_probability(item: Dict[str, Any], base_win_probability: float) -> float:
        historical_win_rate = item.get("historical_win_rate")
        historical_sample_size = int(item.get("historical_sample_size") or 0)
        if historical_win_rate is None or historical_sample_size <= 0:
            return max(0.01, min(0.99, base_win_probability))

        history_weight = min(0.30, historical_sample_size * 0.02)
        adjusted = (base_win_probability * (1.0 - history_weight)) + (float(historical_win_rate) * history_weight)
        return max(0.01, min(0.99, adjusted))

    @staticmethod
    def _data_completeness(item: Dict[str, Any]) -> float:
        checks = [
            bool(item.get("contract_summary")),
            bool(item.get("technical_requirements")),
            bool(item.get("compliance_standards")),
            bool(item.get("effort_hours")),
            bool(item.get("roi_score") is not None),
            bool(item.get("agency")),
        ]
        return (sum(1 for c in checks if c) / len(checks)) * 100.0

    @staticmethod
    def _similarity_to_past(item: Dict[str, Any]) -> float:
        sample_size = int(item.get("historical_sample_size") or 0)
        return min(100.0, sample_size * 8.0)

    @staticmethod
    def _capability_data_availability(item: Dict[str, Any]) -> float:
        caps = item.get("company_capabilities") or []
        certs = item.get("company_certifications") or []
        industries = item.get("company_industries") or []
        score = min(100.0, len(caps) * 6.0 + len(certs) * 8.0 + len(industries) * 4.0)
        return max(0.0, score)

    def _priority_confidence(
        self,
        item: Dict[str, Any],
        win_probability: float,
        completeness_score: float,
        similarity_score: float,
        capability_data_score: float,
        extraction_reliability: float,
        fallback_usage: float,
    ) -> float:
        historical_sample_size = int(item.get("historical_sample_size") or 0)
        history_confidence = min(1.0, historical_sample_size / 20.0)
        blocker_penalty = min(0.25, 0.08 * len(item.get("hard_blockers", [])) + 0.04 * len(item.get("soft_blockers", [])))
        data_signal = (
            (completeness_score / 100.0) * 0.20
            + (similarity_score / 100.0) * 0.12
            + (capability_data_score / 100.0) * 0.08
            + extraction_reliability * 0.15
        )
        fallback_penalty = min(0.20, max(0.0, fallback_usage) * 0.25)
        base = 0.45 + (win_probability * 0.25) + (history_confidence * 0.15) + data_signal - blocker_penalty - fallback_penalty
        return max(0.05, min(0.99, base))

    def _execution_plan(self, item: Dict[str, Any]) -> Dict[str, Any]:
        effort_midpoint = self._effort_midpoint(item.get("effort_hours", "40-80"))
        hard_blockers = item.get("hard_blockers") or []
        soft_blockers = item.get("soft_blockers") or []
        decision = item.get("decision", "NO_BID")

        compliance_steps = [
            "Build FAR/DFARS applicability checklist",
            "Collect mandatory representations and certifications",
            "Validate compliance matrix against solicitation instructions",
            "Prepare required documentation package (forms, past performance, attestations)",
        ]
        proposal_sections = [
            "Technical approach section",
            "Management plan section",
            "Staffing and key personnel section",
            "Pricing and cost volume section",
        ]
        agency_interaction_steps = [
            "Identify contracting officer and communication channel",
            "Submit clarification questions before Q&A deadline",
            "Track amendments and confirm receipt",
            "Prepare final submission validation with agency checklist",
        ]

        next_steps = [
            "Contact agency",
            "Prepare FAR/DFARS compliance checklist",
            "Draft technical, management, and pricing proposal volumes",
        ]
        if soft_blockers:
            next_steps.insert(1, "Resolve conditional blockers and partner gaps")
            compliance_steps.insert(0, "Validate mitigation strategy for conditional compliance blockers")
        if decision == "NO_BID":
            next_steps = ["Document no-bid rationale", "Archive opportunity", "Monitor for future amendments"]
            compliance_steps = ["Record blocker rationale and compliance gaps for audit"]
            proposal_sections = ["No-bid decision memo"]
            agency_interaction_steps = ["Optional courtesy no-bid notice to agency"]

        weeks = max(1, int(round(effort_midpoint / 35.0)))
        timeline = f"{weeks}-{weeks + 1} weeks"

        complexity = str(item.get("complexity_level") or "medium").lower()
        eng_ratio = 0.45 if complexity == "high" else (0.35 if complexity == "medium" else 0.25)
        write_ratio = 0.35 if complexity == "high" else 0.40
        compliance_ratio = 1.0 - eng_ratio - write_ratio
        if hard_blockers:
            compliance_ratio += 0.10
            write_ratio -= 0.05
            eng_ratio -= 0.05

        team_required = {
            "engineers_hours": round(max(0.0, effort_midpoint * eng_ratio), 2),
            "proposal_writers_hours": round(max(0.0, effort_midpoint * write_ratio), 2),
            "compliance_specialists_hours": round(max(0.0, effort_midpoint * compliance_ratio), 2),
        }

        specialization_needed = self._required_specializations(item)
        start_week = 1
        end_week = max(start_week, start_week + weeks - 1)

        return {
            "next_steps": next_steps,
            "compliance_steps": compliance_steps,
            "proposal_sections": proposal_sections,
            "agency_interaction_steps": agency_interaction_steps,
            "estimated_timeline": timeline,
            "team_required": team_required,
            "timeline_weeks": {"start_week": start_week, "end_week": end_week},
            "specialization_needed": specialization_needed,
        }

    @staticmethod
    def _required_specializations(item: Dict[str, Any]) -> List[str]:
        requirements = " ".join(item.get("technical_requirements") or []).lower()
        compliance = " ".join(item.get("compliance_standards") or []).lower()
        out: List[str] = []
        if any(k in requirements for k in ["cloud", "aws", "azure", "kubernetes"]):
            out.append("cloud")
        if any(k in requirements for k in ["cyber", "zero trust", "soc", "siem"]):
            out.append("cybersecurity")
        if any(k in compliance for k in ["cmmc", "dfars", "dod", "fedramp", "far"]):
            out.append("compliance")
        if any(k in requirements for k in ["defense", "mission", "intel"]):
            out.append("defense")
        return sorted(set(out))

    @staticmethod
    def _effort_midpoint(effort_hours: str) -> float:
        match = re.match(r"\s*(\d+)\s*-\s*(\d+)\s*$", effort_hours or "")
        if match:
            low = float(match.group(1))
            high = float(match.group(2))
            return max(1.0, (low + high) / 2.0)
        digits = re.findall(r"\d+", effort_hours or "")
        if digits:
            return max(1.0, float(digits[0]))
        return 60.0

    def _risk_level(self, item: Dict[str, Any]) -> tuple[str, float]:
        blockers = len(item.get("hard_blockers", []))
        soft_blockers = len(item.get("soft_blockers", []))
        effort_score = float(item.get("effort_score", 0.0))
        win_probability = float(item.get("win_probability", 0.0))

        risk_score = blockers * 40 + soft_blockers * 15 + effort_score * 0.35 + (1.0 - win_probability) * 30
        risk_score = max(0.0, min(100.0, risk_score))

        if risk_score >= 70:
            return "high", risk_score
        if risk_score >= 40:
            return "medium", risk_score
        return "low", risk_score

    def _focus_recommendation(self, item: Dict[str, Any]) -> str:
        decision = item.get("decision", "NO_BID")
        rank = item.get("priority_rank", 999)
        risk = item.get("risk_level", "high")

        if decision == "NO_BID":
            return "Skip"
        if decision == "CONDITIONAL_BID":
            return "Pursue only with mitigation plan" if rank <= 5 else "Monitor and reassess"
        if decision == "BID" and risk != "high" and rank <= 5:
            return "High priority bid"
        return "Bid candidate"

    def _why_selected(self, item: Dict[str, Any]) -> List[str]:
        reasons: List[str] = []
        if float(item.get("win_probability", 0.0)) >= 0.65:
            reasons.append("High win probability")
        if float(item.get("effort_score", 100.0)) <= 45:
            reasons.append("Low effort")
        if not item.get("hard_blockers"):
            reasons.append("No compliance blockers")
        if float(item.get("roi_score", 0.0)) >= 40:
            reasons.append("Strong adjusted ROI")
        if float(item.get("strategic_score", 0.0)) >= 70:
            reasons.append("High strategic value")
        return reasons[:5] or ["Best trade-off across ROI, risk, and strategic fit"]

    def _why_not_others(self, item: Dict[str, Any], excluded: List[Dict[str, Any]]) -> List[str]:
        if not excluded:
            return ["Capacity allows focus on all currently evaluated opportunities"]

        avg_excluded_roi = sum(float(x.get("roi_score", 0.0)) for x in excluded) / len(excluded)
        avg_excluded_effort = sum(float(x.get("effort_score", 0.0)) for x in excluded) / len(excluded)
        avg_excluded_risk = sum(float(x.get("risk_score", 0.0)) for x in excluded) / len(excluded)

        reasons: List[str] = []
        if float(item.get("roi_score", 0.0)) > avg_excluded_roi:
            reasons.append("Lower ROI")
        if float(item.get("effort_score", 0.0)) < avg_excluded_effort:
            reasons.append("Higher effort")
        if float(item.get("risk_score", 100.0)) < avg_excluded_risk:
            reasons.append("Higher risk")
        return reasons[:3] or ["Lower combined execution priority"]
