"""
Agent orchestration service for RFP OS CORE end-to-end intelligence pipeline.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.llm_provider import get_llm
from backend.services.action_engine import ActionEngine
from backend.services.company_service import CompanyService
from backend.services.decision_engine import DecisionEngine
from backend.services.discovery_service import DiscoveryService
from backend.services.match_engine import MatchEngine
from backend.services.prompt_builder import PromptBuilder
from backend.services.response_validator import OutputValidationError, ResponseValidator
from backend.services.rfp_analysis_service import RFPAnalysisService
from backend.services.skill_loader import SkillConfig, SkillLoader


FIND_OPPORTUNITIES = "FIND_OPPORTUNITIES"
ANALYZE_RFP = "ANALYZE_RFP"
DEFINE_COMPANY = "DEFINE_COMPANY"
CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"


def detect_intent(query: str) -> str:
    q = (query or "").lower().strip()
    if not q or len(q) < 2:
        return CLARIFICATION_REQUIRED

    if "http" in q or ".pdf" in q or any(x in q for x in ["analyze rfp", "analyze this rfp", "review rfp"]):
        return ANALYZE_RFP

    if any(x in q for x in ["we are", "our company", "we do", "we provide", "our capabilities", "about our company"]):
        return DEFINE_COMPANY

    if any(x in q for x in ["find", "contracts", "rfp", "opportunities", "bids", "solicitations", "procurement", "cyber", "security", "software", "saas", "cloud", "it services"]):
        return FIND_OPPORTUNITIES

    # Initiative-first default: treat vague but meaningful input as opportunity search.
    return FIND_OPPORTUNITIES


def classify_intent(query: str) -> str:
    """Backward-compatible alias for existing imports."""
    return detect_intent(query)


class AgentService:
    """Runs full autonomous bid-intelligence pipeline and returns structured results."""

    _session_memory: Dict[str, Dict[str, Any]] = {}

    def __init__(self) -> None:
        self.company_service = CompanyService()
        self.discovery_service = DiscoveryService()
        self.rfp_analysis_service = RFPAnalysisService()
        self.match_engine = MatchEngine()
        self.decision_engine = DecisionEngine()
        self.action_engine = ActionEngine()
        self.prompt_builder = PromptBuilder()
        self.response_validator = ResponseValidator()
        self.skill_loader = SkillLoader(Path(__file__).resolve().parents[1] / "skills")

        # Per-run mutable execution state.
        self._active_skill: Optional[SkillConfig] = None
        self._active_agent_config: Optional[Dict[str, Any]] = None
        self._prompt_state: Optional[str] = None

    async def run(
        self,
        db: AsyncSession,
        query: str,
        company_domain: str | None,
        company_description: str | None,
        intent: Optional[str] = None,
        skill_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._reset_execution_context()

        active_skill_id = (skill_id or "opportunity_intelligence").strip()
        skill = self.skill_loader.load_skill(active_skill_id)
        self._active_skill = skill
        self._active_agent_config = self._build_agent_config(skill)

        if not self._validate_input_relevance((query or company_description or "").strip(), skill):
            role_mismatch_output = {
                "message": "This task is outside my role.",
                "query": query,
                "company_profile": None,
                "opportunities": [],
                "pipeline": {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "stages": ["load_skill", "reset_context", "validate_input", "reject_role_mismatch"],
                    "intent": intent or detect_intent(query),
                },
                "skill_id": skill.skill_id,
                "skill_output": {"message": "This task is outside my role."},
            }
            return self.response_validator.validate_output(role_mismatch_output, "agent_run_response")

        execution_output = await self._execute_by_skill(
            db=db,
            skill=skill,
            query=query,
            company_domain=company_domain,
            company_description=company_description,
            intent=intent,
        )

        # Strict output enforcement for both backend and LLM skill paths.
        if skill.use_backend:
            validated = self.response_validator.validate_output(execution_output, skill.output_format)
            return validated

        validated_skill_output = self._enforce_output_format(execution_output, skill)
        return {
            "message": "",
            "query": query,
            "company_profile": None,
            "opportunities": [],
            "pipeline": {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "stages": [
                    "load_skill",
                    "reset_context",
                    "build_agent_config",
                    "validate_input",
                    "execute_llm",
                    "enforce_output_format",
                ],
                "intent": intent or detect_intent(query),
            },
            "skill_id": skill.skill_id,
            "skill_output": validated_skill_output,
        }

    async def _run_opportunity_pipeline(
        self,
        db: AsyncSession,
        query: str,
        company_domain: str | None,
        company_description: str | None,
        intent: Optional[str],
        skill_id: str,
    ) -> Dict[str, Any]:
        selected_intent = intent or detect_intent(query)
        memory = self._get_memory(company_domain)
        memory["last_query"] = query
        memory["intent_history"].append(selected_intent)

        company_profile = await self._resolve_company_profile(
            db=db,
            company_domain=company_domain,
            company_description=company_description,
            memory=memory,
        )

        if not company_profile.get("services"):
            inferred = self._infer_services_from_query(query)
            company_profile["services"] = inferred
            company_profile.setdefault("capabilities", inferred)

        execution_plan = self._build_execution_plan(selected_intent, query, company_profile)
        enriched_query = self.discovery_service.enhance_query(query, company_profile)

        if selected_intent == ANALYZE_RFP:
            discovered = self._seed_opportunity_from_rfp_url(query)
        else:
            discovered = await self.discover_opportunities(db, enriched_query, company_profile)

        discovered = [item for item in discovered if self._is_valid_discovered_opportunity(item)]

        analyzed = self.analyze_rfps(discovered)

        opportunities: List[Dict[str, Any]] = []
        for raw_opp, analysis in zip(discovered[:8], analyzed[:8]):
            match = self.compute_match(company_profile, analysis)
            complexity = self.compute_complexity(analysis)
            decision = self.make_decision(match, analysis, company_profile)
            decision["complexity"] = complexity
            contact = self.enrich_with_contact(raw_opp, analysis, decision)
            actions = self.generate_actions(company_profile, raw_opp, decision, contact)
            contact["priority"] = actions.get("contact_priority", contact.get("priority", "MEDIUM"))

            summary = self._build_summary(raw_opp, analysis, decision)
            why = self._build_why(match, decision, analysis)
            risks = self._build_risks(match, decision, analysis)

            opportunities.append(
                {
                    "id": raw_opp.get("id"),
                    "opportunity_id": raw_opp.get("opportunity_id") or raw_opp.get("id"),
                    "title": raw_opp.get("title") or "Untitled Opportunity",
                    "agency": raw_opp.get("agency") or "Unknown Agency",
                    "source": raw_opp.get("source"),
                    "source_url": raw_opp.get("source_url") or raw_opp.get("opportunity_url"),
                    "match_score": float(match["match_score"]),
                    "decision": decision["decision"],
                    "confidence_score": float(decision.get("confidence_score", 0.1)),
                    "uncertainty_reason": decision.get("uncertainty_reason", "Limited confidence due to missing evidence."),
                    "win_probability": float(decision["win_probability"]),
                    "complexity": decision["complexity"],
                    "summary": summary,
                    "why": why,
                    "risks": risks,
                    "requirements": analysis.get("technical_requirements", []),
                    "contact": contact,
                    "next_steps": actions["next_steps"],
                    "suggested_email": actions["suggested_email"],
                }
            )

        refined = self.refine_results(opportunities, company_profile)
        refined = [item for item in refined if self._is_valid_discovered_opportunity(item)]

        stages = ["intent", "memory", "plan", "build_company_profile"]
        if selected_intent == ANALYZE_RFP:
            stages.extend([
                "analyze_rfps",
                "compute_match",
                "compute_complexity",
                "reflect",
                "refine",
                "make_decision",
                "enrich_with_contact",
                "generate_actions",
            ])
        else:
            stages.extend([
                "discover_opportunities",
                "analyze_rfps",
                "compute_match",
                "compute_complexity",
                "reflect",
                "refine",
                "make_decision",
                "enrich_with_contact",
                "generate_actions",
            ])

        return {
            "message": self._compose_initiative_message(company_profile),
            "query": query,
            "company_profile": company_profile,
            "opportunities": refined[:5],
            "pipeline": {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "stages": stages,
                "execution_plan": execution_plan,
                "intent": selected_intent,
            },
            "skill_id": skill_id,
            "skill_output": None,
        }

    def _reset_execution_context(self) -> None:
        # Hard reset to avoid cross-skill bleeding.
        self._session_memory = {}
        self._active_skill = None
        self._active_agent_config = None
        self._prompt_state = None

    def _build_agent_config(self, skill: SkillConfig) -> Dict[str, Any]:
        return {
            "role": skill.role,
            "objective": skill.objective,
            "output_format": skill.output_format,
            "rules": list(skill.rules),
            "constraints": list(skill.constraints),
            "use_backend": skill.use_backend,
            "backend_handler": skill.backend_handler,
        }

    def _validate_input_relevance(self, user_input: str, skill: SkillConfig) -> bool:
        text = (user_input or "").strip().lower()
        if not text:
            return False
        if not skill.relevance_keywords:
            return True
        return any(k in text for k in skill.relevance_keywords)

    async def _execute_by_skill(
        self,
        db: AsyncSession,
        skill: SkillConfig,
        query: str,
        company_domain: str | None,
        company_description: str | None,
        intent: Optional[str],
    ) -> Any:
        if skill.use_backend:
            return await self._execute_with_backend(
                db=db,
                skill=skill,
                query=query,
                company_domain=company_domain,
                company_description=company_description,
                intent=intent,
            )
        return self._execute_with_llm(skill=skill, user_input=query)

    async def _execute_with_backend(
        self,
        db: AsyncSession,
        skill: SkillConfig,
        query: str,
        company_domain: str | None,
        company_description: str | None,
        intent: Optional[str],
    ) -> Dict[str, Any]:
        if skill.backend_handler == "opportunity_pipeline":
            return await self._run_opportunity_pipeline(
                db=db,
                query=query,
                company_domain=company_domain,
                company_description=company_description,
                intent=intent,
                skill_id=skill.skill_id,
            )
        raise ValueError(f"Unsupported backend handler: {skill.backend_handler}")

    def _execute_with_llm(self, skill: SkillConfig, user_input: str) -> Any:
        final_prompt = self.prompt_builder.build_final_prompt(skill, user_input)
        self._prompt_state = final_prompt

        llm = get_llm(temperature=0.0)
        response = llm.invoke(final_prompt)
        text = str(response).strip()
        return text

    def _enforce_output_format(self, raw_output: Any, skill: SkillConfig) -> Any:
        retries = 3
        candidate = raw_output

        for attempt in range(retries):
            try:
                return self.response_validator.validate_output(candidate, skill.output_format)
            except OutputValidationError:
                if attempt >= retries - 1:
                    raise
                if skill.use_backend:
                    raise
                repair_prompt = self.prompt_builder.build_final_prompt(
                    skill,
                    (
                        "Regenerate output in strict format. "
                        f"Required format={skill.output_format}. "
                        f"Previous invalid output: {str(candidate)[:1200]}"
                    ),
                )
                llm = get_llm(temperature=0.0)
                candidate = str(llm.invoke(repair_prompt)).strip()

    def _get_memory(self, company_domain: Optional[str]) -> Dict[str, Any]:
        normalized = (company_domain or "").strip().lower()
        key = "default" if normalized in {"", "unknown", "n/a", "none", "undisclosed-company"} else normalized
        if key not in self._session_memory:
            self._session_memory[key] = {
                "company_profile": None,
                "last_query": None,
                "intent_history": [],
            }
        return self._session_memory[key]

    async def _resolve_company_profile(
        self,
        db: AsyncSession,
        company_domain: Optional[str],
        company_description: Optional[str],
        memory: Dict[str, Any],
    ) -> Dict[str, Any]:
        if company_description:
            profile = await self.build_company_profile(db, company_domain, company_description)
            memory["company_profile"] = profile
            return profile

        if memory.get("company_profile"):
            return dict(memory["company_profile"])

        resolved_domain = company_domain if (company_domain or "").strip().lower() not in {"", "unknown", "n/a", "none", "undisclosed-company"} else None
        profile = await self.build_company_profile(db, resolved_domain, None)
        memory["company_profile"] = profile
        return profile

    def _build_execution_plan(self, intent: str, query: str, company_profile: Dict[str, Any]) -> Dict[str, Any]:
        if intent == ANALYZE_RFP:
            return {
                "steps": [
                    "Parse URL from query",
                    "Construct focused RFP candidate",
                    "Fetch contextual related opportunities",
                    "Run structured RFP analysis",
                    "Score and decide against company profile",
                ],
                "strategy": "Prioritize direct RFP analysis while preserving adjacent opportunity context.",
                "reasoning": "Intent indicates a concrete RFP artifact instead of open opportunity search.",
            }

        return {
            "steps": [
                "Fetch broad RFP set",
                "Filter by relevance and profile alignment",
                "Analyze top candidates",
                "Score, reflect, and decide",
            ],
            "strategy": "Broad-to-narrow discovery to surface highest-confidence bid targets.",
            "reasoning": f"Intent is opportunity discovery; query='{query[:120]}'.",
        }

    def _seed_opportunity_from_rfp_url(self, query: str) -> List[Dict[str, Any]]:
        return []

    def _extract_url(self, query: str) -> Optional[str]:
        for token in (query or "").split():
            normalized = token.strip().strip(".,;()[]{}<>")
            if normalized.startswith("http://") or normalized.startswith("https://"):
                parsed = urlparse(normalized)
                if parsed.scheme and parsed.netloc:
                    return normalized
        return None

    def _infer_services_from_query(self, query: str) -> List[str]:
        q = (query or "").lower()
        inferred: List[str] = []
        if any(k in q for k in ["cyber", "security", "zero trust", "soc", "siem"]):
            inferred.append("Cybersecurity")
        if any(k in q for k in ["software", "saas", "application", "platform", "development"]):
            inferred.append("Software Development")
        if any(k in q for k in ["cloud", "aws", "azure", "migration"]):
            inferred.append("Cloud Migration")
        if any(k in q for k in ["data", "analytics", "ai", "ml"]):
            inferred.append("Data Analytics")
        return inferred or ["IT Services"]

    def _compose_initiative_message(self, company_profile: Dict[str, Any]) -> str:
        services = company_profile.get("services") or []
        head = ", ".join(services[:2]) if services else "your capabilities"
        return (
            f"Got it. Based on {head}, I scanned federal opportunities and prioritized the most relevant contracts with decisions, risks, and next actions."
        )

    async def build_company_profile(
        self,
        db: AsyncSession,
        company_domain: str | None,
        company_description: str | None,
    ) -> Dict[str, Any]:
        return await self.company_service.build_company_profile(db, company_domain, company_description)

    async def discover_opportunities(
        self,
        db: AsyncSession,
        query: str,
        company_profile: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        filters = self.discovery_service.discover_filters(company_profile, query)
        bulk = await self.discovery_service.bulk_fetch_opportunities(
            db,
            filters,
            minimum_count=20,
            maximum_count=50,
            query=query,
        )
        return self.discovery_service.discover_opportunities(bulk, company_profile)

    def analyze_rfps(self, opportunities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return self.rfp_analysis_service.analyze_rfps(opportunities)

    def compute_match(self, company_profile: Dict[str, Any], rfp_analysis: Dict[str, Any]) -> Dict[str, Any]:
        return self.match_engine.compute_match(company_profile, rfp_analysis)

    def make_decision(
        self,
        match_result: Dict[str, Any],
        rfp_analysis: Dict[str, Any],
        company_profile: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self.decision_engine.make_decision(match_result, rfp_analysis, company_profile)

    def compute_complexity(self, rfp_analysis: Dict[str, Any]) -> str:
        return self.decision_engine.compute_complexity(rfp_analysis)

    def enrich_with_contact(
        self,
        opportunity: Dict[str, Any],
        rfp_analysis: Dict[str, Any],
        decision_payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        name = (opportunity.get("primary_contact_name") or "").strip()
        email = (opportunity.get("primary_contact_email") or "").strip()
        return {
            "name": name or "Not provided by source",
            "email": email or "Not provided by source",
            "priority": "MEDIUM",
        }

    def refine_results(self, opportunities: List[Dict[str, Any]], company_profile: Dict[str, Any]) -> List[Dict[str, Any]]:
        refined: List[Dict[str, Any]] = []
        for item in opportunities:
            score = float(item.get("match_score") or 0.0)
            confidence = float(item.get("confidence_score") or 0.0)
            decision = str(item.get("decision") or "REVIEW")

            if score < 35 and decision == "SKIP":
                continue

            if score > 90 and confidence < 0.7:
                item["match_score"] = 90.0
                item.setdefault("risks", []).append("Score normalized due to limited confidence evidence.")

            if not item.get("risks"):
                item["risks"] = ["Risk detail limited due to incomplete source metadata."]

            if not item.get("why"):
                item["why"] = ["Decision retained after deterministic profile-to-requirement comparison."]

            if item.get("decision") == "BID" and ("Not provided by source" in str(item.get("contact", {}).get("email", ""))):
                item["next_steps"] = [
                    "Locate official solicitation point-of-contact from source portal before committing bid resources."
                ] + list(item.get("next_steps") or [])

            refined.append(item)
        return refined

    def generate_actions(
        self,
        company_profile: Dict[str, Any],
        opportunity: Dict[str, Any],
        decision_payload: Dict[str, Any],
        contact: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self.action_engine.generate_actions(company_profile, opportunity, decision_payload, contact)

    def _build_summary(
        self,
        opportunity: Dict[str, Any],
        analysis: Dict[str, Any],
        decision: Dict[str, Any],
    ) -> str:
        return (
            f"{opportunity.get('agency', 'Agency')} solicitation for {opportunity.get('title', 'opportunity')} "
            f"shows {decision.get('complexity', 'MODERATE')} complexity with timeline pressure "
            f"{(analysis.get('timeline') or {}).get('urgency', 'moderate')} and decision {decision.get('decision', 'REVIEW')}."
        )

    def _build_why(
        self,
        match: Dict[str, Any],
        decision: Dict[str, Any],
        analysis: Dict[str, Any],
    ) -> List[str]:
        items = [
            f"Service fit score {match.get('service_fit', 0.0):.2f} aligns with extracted technical scope.",
            f"Experience fit score {match.get('experience_fit', 0.0):.2f} supports credible delivery posture.",
            f"Decision rationale: {decision.get('reasons', [''])[0]}",
        ]
        if (analysis.get("budget_signals") or {}).get("budget_tier") == "high":
            items.append("High-value contract profile can justify pursuit investment when risks are controlled.")
        return [i for i in items if i]

    def _build_risks(
        self,
        match: Dict[str, Any],
        decision: Dict[str, Any],
        analysis: Dict[str, Any],
    ) -> List[str]:
        risks = [
            f"Risk factor rated {match.get('risk_factor', 0.0):.2f} due to timeline and compliance pressure.",
            f"Timeline urgency is {(analysis.get('timeline') or {}).get('urgency', 'moderate')}.",
        ]
        risks.extend(decision.get("risks", [])[:2])
        risks.extend(decision.get("rejection_reasons", [])[:2])
        if decision.get("uncertainty_reason"):
            risks.append(str(decision["uncertainty_reason"]))
        return risks[:4]

    def _is_valid_discovered_opportunity(self, item: Dict[str, Any]) -> bool:
        opp_id = str(item.get("id") or "").strip().lower()
        external_id = str(item.get("opportunity_id") or "").strip().lower()
        source = str(item.get("source") or "").strip().lower()
        source_url = str(item.get("source_url") or item.get("opportunity_url") or "").strip()

        if opp_id.startswith("demo") or external_id.startswith("demo"):
            return False
        if not external_id:
            return False
        if source != "sam.gov":
            return False
        if not source_url:
            return False
        return True
