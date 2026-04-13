"""
Agent orchestration service for RFP OS CORE end-to-end intelligence pipeline.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.llm_provider import check_ollama_health, get_llm
from backend.services.agent_chain_service import AgentChainService
from backend.models.product_state import User
from backend.services.action_engine import ActionEngine
from backend.services.company_service import CompanyService
from backend.services.decision_engine import DecisionEngine
from backend.services.discovery_service import DiscoveryService
from backend.services.match_engine import MatchEngine
from backend.services.prompt_builder import PromptBuilder
from backend.services.phase6_intelligence_engine import Phase6IntelligenceEngine
from backend.services.phase7_learning_service import Phase7LearningService
from backend.services.response_validator import OutputValidationError, ResponseValidator
from backend.services.rfp_analysis_service import RFPAnalysisService
from backend.services.skill_loader import SkillConfig, SkillLoader


FIND_OPPORTUNITIES = "FIND_OPPORTUNITIES"
ANALYZE_RFP = "ANALYZE_RFP"
DEFINE_COMPANY = "DEFINE_COMPANY"
CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"

logger = logging.getLogger(__name__)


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

    LLM_MAX_TOKENS = 512
    LLM_TIMEOUT_SECONDS = 5
    LLM_RETRIES = 1
    LLM_REQUEST_BUDGET_SECONDS = 1.25
    MIN_RESPONSE_RESULTS = 5
    RECENT_OUTPUT_MEMORY = 12

    _session_memory: Dict[str, Dict[str, Any]] = {}

    def __init__(self) -> None:
        self.company_service = CompanyService()
        self.discovery_service = DiscoveryService()
        self.rfp_analysis_service = RFPAnalysisService()
        self.match_engine = MatchEngine()
        self.decision_engine = DecisionEngine()
        self.action_engine = ActionEngine()
        self.agent_chain_service = AgentChainService()
        self.phase6_engine = Phase6IntelligenceEngine()
        self.phase7_learning = Phase7LearningService()
        self.prompt_builder = PromptBuilder()
        self.response_validator = ResponseValidator()
        self.skill_loader = SkillLoader(Path(__file__).resolve().parents[1] / "skills")

        # Per-run mutable execution state.
        self._active_skill: Optional[SkillConfig] = None
        self._active_agent_config: Optional[Dict[str, Any]] = None
        self._prompt_state: Optional[str] = None
        self._llm_consecutive_failures: int = 0
        self._llm_breaker_open_until: float = 0.0
        self._recent_query_outputs: List[Dict[str, Any]] = []

    async def run(
        self,
        db: AsyncSession,
        query: str,
        company_domain: str | None,
        company_description: str | None,
        intent: Optional[str] = None,
        skill_id: Optional[str] = None,
        user_id: Optional[str] = None,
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
            user_id=user_id,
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
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        started_at = time.perf_counter()
        retrieval_ms = 0
        llm_chain_ms = 0

        logger.info("QUERY_RECEIVED trace={query:%r}", query)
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
            query_intent = await self._interpret_query(query)
            discovered = await self.validation_layer(discovered)
        else:
            query_intent_task = asyncio.create_task(self._interpret_query(query))
            monitoring_task = asyncio.create_task(
                self._monitoring_thread(stage="retrieval", payload={"query": query, "intent": selected_intent})
            )
            retrieval_started = time.perf_counter()
            retrieval_task = asyncio.create_task(self.discover_opportunities(
                db,
                enriched_query,
                company_profile,
                query_intent=None,
            ))
            discovered = await retrieval_task
            retrieval_ms = int((time.perf_counter() - retrieval_started) * 1000)
            await monitoring_task
            query_intent = await query_intent_task
            validation_task = asyncio.create_task(self.validation_layer(discovered))
            regression_task = asyncio.create_task(self.regression_check(query=query, opportunities=discovered))
            discovered = await validation_task
            discovered = self._boost_discovered_with_intent(discovered, query_intent)
            discovery_regression = await regression_task
            if discovery_regression.get("anomaly_flags"):
                logger.warning(
                    "REGRESSION_DETECTED trace={query:%r, anomaly_flags:%s, stage:%r}",
                    query,
                    discovery_regression.get("anomaly_flags"),
                    "retrieval",
                )

        discovered = await self.validation_layer(discovered)

        analyzed = self.analyze_rfps(discovered)
        historical = await self._fetch_historical_opportunities(db=db, limit=120)
        behavior_profile = await self._build_behavior_profile(db=db, user_id=user_id)

        llm_enrichment_started = time.perf_counter()
        llm_enrichment = await self._enrich_opportunities_with_llm(
            query=query,
            opportunities=discovered[:5],
            query_intent=query_intent,
            company_profile=company_profile,
        )
        llm_chain_ms += int((time.perf_counter() - llm_enrichment_started) * 1000)

        opportunities: List[Dict[str, Any]] = []
        for idx, (raw_opp, analysis) in enumerate(zip(discovered[:8], analyzed[:8])):
            match = self.compute_match(company_profile, analysis)
            complexity = self.compute_complexity(analysis)
            decision = self.make_decision(match, analysis, company_profile)
            decision["complexity"] = complexity
            logger.info(
                "MATCH_SCORES trace={opportunity_id:%r, match_score:%s, service_fit:%s, experience_fit:%s}",
                raw_opp.get("opportunity_id") or raw_opp.get("id"),
                match.get("match_score"),
                match.get("service_fit"),
                match.get("experience_fit"),
            )
            logger.info(
                "DECISIONS trace={opportunity_id:%r, decision:%r, win_probability:%s, confidence:%s}",
                raw_opp.get("opportunity_id") or raw_opp.get("id"),
                decision.get("decision"),
                decision.get("win_probability"),
                decision.get("confidence_score"),
            )

            agent_chain: Dict[str, Any] = {}
            if selected_intent == ANALYZE_RFP and idx < 1:
                llm_started = time.perf_counter()
                agent_chain = self.agent_chain_service.run(
                    opportunity=raw_opp,
                    company_profile=company_profile,
                    deterministic_decision=decision,
                )
                llm_chain_ms += int((time.perf_counter() - llm_started) * 1000)

            analyzer_payload = agent_chain.get("analyzer") or {}
            architect_payload = agent_chain.get("architect") or {}
            generator_payload = agent_chain.get("generator") or {}

            llm_reasoning = [str(item).strip() for item in (generator_payload.get("reasoning") or []) if str(item).strip()]
            llm_next_steps = [str(item).strip() for item in (generator_payload.get("next_steps") or []) if str(item).strip()]
            llm_positioning = [str(item).strip() for item in (architect_payload.get("positioning") or []) if str(item).strip()]
            llm_requirements = [str(item).strip() for item in (analyzer_payload.get("requirements") or []) if str(item).strip()]
            llm_risks = [str(item).strip() for item in (analyzer_payload.get("risks") or []) if str(item).strip()]

            opp_key = str(raw_opp.get("opportunity_id") or raw_opp.get("id") or "")
            llm_item = llm_enrichment.get(opp_key, {})
            llm_reasoning = [str(item).strip() for item in (llm_item.get("reasoning") or llm_reasoning) if str(item).strip()]
            llm_confidence_explanation = [
                str(item).strip() for item in (llm_item.get("confidence_explanation") or []) if str(item).strip()
            ]
            llm_risk_analysis = [str(item).strip() for item in (llm_item.get("risk") or []) if str(item).strip()]
            llm_relevance_score = self._safe_float(llm_item.get("llm_relevance_score"), default=0.0)

            embedding_score = self._safe_float(raw_opp.get("semantic_score"), default=0.0)
            keyword_score = self._safe_float(raw_opp.get("token_overlap"), default=0.0)
            final_score = (0.6 * embedding_score) + (0.2 * keyword_score) + (0.2 * llm_relevance_score)
            final_score = max(0.0, min(1.0, final_score))

            if final_score >= 0.72:
                decision["decision"] = "BID"
            elif final_score >= 0.45:
                decision["decision"] = "REVIEW"
            else:
                decision["decision"] = "SKIP"

            contact = self.enrich_with_contact(raw_opp, analysis, decision)
            actions = self.generate_actions(company_profile, raw_opp, decision, contact)
            contact["priority"] = actions.get("contact_priority", contact.get("priority", "MEDIUM"))

            summary = self._build_summary(raw_opp, analysis, decision)
            why = self._build_why(match, decision, analysis)
            risks = self._build_risks(match, decision, analysis)
            capability_gaps = self._build_capability_gaps(company_profile, analysis)
            suggested_positioning = self._build_positioning_recommendations(
                company_profile=company_profile,
                opportunity=raw_opp,
                analysis=analysis,
                decision=decision,
                capability_gaps=capability_gaps,
            )

            phase6 = self.phase6_engine.evaluate_opportunity(
                company_profile=company_profile,
                opportunity=raw_opp,
                analysis=analysis,
                historical_opportunities=historical,
                behavior_profile=behavior_profile,
            )

            deterministic_probability = phase6.get("win_probability")
            model_confidence_score = float(phase6.get("confidence_score") or 0.0)
            retrieval_confidence_score = float(raw_opp.get("confidence_score") or 0.0)
            confidence_score = retrieval_confidence_score if retrieval_confidence_score > 0.0 else model_confidence_score
            if deterministic_probability is None:
                # Fail closed: do not emit a fake prediction.
                deterministic_probability = 0.0
                decision["uncertainty_reason"] = "Prediction withheld due to insufficient deterministic evidence."
                risks = risks + ["Win prediction withheld because evidence coverage was insufficient."]

            score_components = phase6.get("score_components") or {}
            opportunity_id = raw_opp.get("opportunity_id") or raw_opp.get("id") or ""
            if user_id and opportunity_id:
                try:
                    await self.phase7_learning.upsert_feature_row(
                        db=db,
                        user_id=user_id,
                        opportunity_id=str(opportunity_id),
                        capability_fit=float(score_components.get("capability_fit") or 0.0),
                        compliance_score=float(score_components.get("compliance_alignment") or 0.0),
                        timeline_score=float(score_components.get("timeline_score") or 0.0),
                        agency_score=float(score_components.get("agency_familiarity") or 0.0),
                        match_score=float(match.get("match_score") or 0.0),
                        deterministic_score=float(deterministic_probability),
                        decision=str(decision.get("decision") or "REVIEW"),
                    )
                except Exception as exc:
                    # Feature persistence is best-effort and must not break primary response flow.
                    logger.warning(
                        "PIPELINE_FAILURE trace={location:%r, reason:%r, recovery:%r}",
                        "agent_service._run_opportunity_pipeline.upsert_feature_row",
                        str(exc),
                        "continue_without_feature_persistence",
                    )

            ml_prediction = None
            if user_id:
                try:
                    current_user = await self._fetch_user_by_id(db=db, user_id=user_id)
                    if current_user is not None:
                        ml_prediction = await self.phase7_learning.predict_probability(
                            db=db,
                            user=current_user,
                            feature_values={
                                "capability_fit": float(score_components.get("capability_fit") or 0.0),
                                "compliance_score": float(score_components.get("compliance_alignment") or 0.0),
                                "timeline_score": float(score_components.get("timeline_score") or 0.0),
                                "agency_score": float(score_components.get("agency_familiarity") or 0.0),
                            },
                            deterministic_score=float(deterministic_probability),
                        )
                except Exception as exc:
                    logger.warning(
                        "PIPELINE_FAILURE trace={location:%r, reason:%r, recovery:%r}",
                        "agent_service._run_opportunity_pipeline.predict_probability",
                        str(exc),
                        "continue_without_ml_prediction",
                    )
                    ml_prediction = None

            ml_probability = None
            hybrid_probability = float(deterministic_probability)
            model_version = None
            model_reasoning: List[str] = []

            if ml_prediction:
                ml_probability = ml_prediction.get("ml_win_probability")
                hybrid_probability = float(ml_prediction.get("hybrid_win_probability") or deterministic_probability)
                model_version = ml_prediction.get("model_version")
                model_reasoning = list(ml_prediction.get("reasoning") or [])

            if user_id and opportunity_id:
                try:
                    current_user = await self._fetch_user_by_id(db=db, user_id=user_id)
                    if current_user is not None:
                        await self.phase7_learning.push_opportunity_alert_if_needed(
                            db=db,
                            user=current_user,
                            opportunity_id=str(opportunity_id),
                            win_probability=hybrid_probability,
                        )
                except Exception as exc:
                    logger.warning(
                        "PIPELINE_FAILURE trace={location:%r, reason:%r, recovery:%r}",
                        "agent_service._run_opportunity_pipeline.push_opportunity_alert_if_needed",
                        str(exc),
                        "continue_without_alert_push",
                    )

            source_url = str(raw_opp.get("source_url") or raw_opp.get("opportunity_url") or "").strip()
            if not source_url and opportunity_id:
                source_url = f"https://sam.gov/opp/{opportunity_id}/view"

            decision_reasons = [str(reason).strip() for reason in (decision.get("reasons") or []) if str(reason).strip()]
            if not decision_reasons:
                decision_reasons = [
                    "Decision generated from deterministic profile-to-requirement and risk evaluation.",
                ]
            if llm_reasoning:
                decision_reasons = list(dict.fromkeys(decision_reasons + llm_reasoning))

            confidence_explanation = list(llm_confidence_explanation) or [
                f"Hybrid score computed from embedding={embedding_score:.3f}, keyword={keyword_score:.3f}, llm={llm_relevance_score:.3f}.",
            ]

            risk_analysis = list(llm_risk_analysis) or [
                "LLM risk analysis unavailable; deterministic risk fallback applied.",
            ]

            next_steps_output = list(actions["next_steps"])
            if llm_next_steps:
                next_steps_output = list(dict.fromkeys(next_steps_output + llm_next_steps))

            output_risks = list(risks)
            if llm_risks:
                output_risks = list(dict.fromkeys(output_risks + llm_risks))

            output_positioning = list(suggested_positioning)
            if llm_positioning:
                output_positioning = list(dict.fromkeys(output_positioning + llm_positioning))

            output_requirements = list(analysis.get("technical_requirements", []))
            if llm_requirements:
                output_requirements = list(dict.fromkeys(output_requirements + llm_requirements))

            suggested_email = actions["suggested_email"]
            if generator_payload.get("draft_email"):
                suggested_email = str(generator_payload["draft_email"]).strip()

            company_context_terms = self._extract_company_context_terms(company_description, company_profile)
            domain_relevance = float(raw_opp.get("domain_match") or 0.0)
            agency_importance = self._compute_agency_importance(
                opportunity=raw_opp,
                query_intent=query_intent,
                company_profile=company_profile,
            )
            contract_size_score = self._compute_contract_size_score(raw_opp)
            recency_score = self._compute_recency_score(raw_opp)
            level5_match_score = round(final_score * 100.0, 2)
            opportunity_score = self._compute_opportunity_score(
                confidence_score=confidence_score,
                match_score=level5_match_score,
                domain_relevance=domain_relevance,
                agency_importance=agency_importance,
                contract_size_score=contract_size_score,
                recency_score=recency_score,
                company_context_terms=company_context_terms,
                opportunity=raw_opp,
            )
            key_risks_level5 = self._compute_key_risks(
                confidence_score=confidence_score,
                domain_relevance=domain_relevance,
                opportunity=raw_opp,
                analysis=analysis,
                weak_match=bool(raw_opp.get("weak_match", False)),
            )
            bid_recommendation = self._compute_bid_recommendation(
                confidence_score=confidence_score,
                match_score=level5_match_score,
                domain_relevance=domain_relevance,
                risk_signals=key_risks_level5,
            )
            why_this_is_relevant = self._compose_why_this_is_relevant(
                opportunity=raw_opp,
                confidence_score=confidence_score,
                match_score=level5_match_score,
                domain_relevance=domain_relevance,
                company_context_terms=company_context_terms,
            )
            recommended_action = self._compose_recommended_action(
                bid_recommendation=bid_recommendation,
                opportunity=raw_opp,
                key_risks=key_risks_level5,
            )

            opportunities.append(
                {
                    "id": raw_opp.get("id"),
                    "opportunity_id": raw_opp.get("opportunity_id") or raw_opp.get("id"),
                    "title": raw_opp.get("title") or "Untitled Opportunity",
                    "agency": raw_opp.get("agency") or "Unknown Agency",
                    "source": raw_opp.get("source"),
                    "source_url": source_url,
                    "semantic_score": float(raw_opp.get("semantic_score") or 0.0),
                    "token_overlap": float(raw_opp.get("token_overlap") or 0.0),
                    "retrieval_score": float(raw_opp.get("relevance_score") or 0.0),
                    "match_score": level5_match_score,
                    "opportunity_score": round(opportunity_score, 2),
                    "bid_recommendation": bid_recommendation,
                    "why_this_is_relevant": why_this_is_relevant,
                    "key_risks": key_risks_level5,
                    "recommended_action": recommended_action,
                    "decision": bid_recommendation,
                    "reasoning": decision_reasons,
                    "relevance_reason": str(raw_opp.get("relevance_reason") or "Deterministic relevance explanation unavailable."),
                    "confidence_explanation": confidence_explanation,
                    "risk": risk_analysis,
                    "confidence_score": confidence_score,
                    "model_confidence_score": model_confidence_score,
                    "retrieval_confidence_score": retrieval_confidence_score,
                    "weak_match": bool(raw_opp.get("weak_match", False)),
                    "fallback_message": str(raw_opp.get("fallback_message") or "").strip() or None,
                    "uncertainty_reason": decision.get("uncertainty_reason", "Limited confidence due to missing evidence."),
                    "win_probability": float(hybrid_probability),
                    "ml_win_probability": (float(ml_probability) if ml_probability is not None else None),
                    "deterministic_win_probability": float(deterministic_probability),
                    "hybrid_win_probability": float(hybrid_probability),
                    "model_version": (int(model_version) if model_version is not None else None),
                    "model_reasoning": model_reasoning,
                    "complexity": decision["complexity"],
                    "summary": summary,
                    "why": why,
                    "risks": output_risks,
                    "architecture_summary": architect_payload.get("architecture", []),
                    "llm_relevance_score": llm_relevance_score,
                    "hybrid_score": round(final_score, 6),
                    "capability_gaps": phase6.get("capability_gaps") or capability_gaps,
                    "suggested_positioning": phase6.get("positioning_strategy") or output_positioning,
                    "competitor_insight": phase6.get("competitor_insight") or [],
                    "positioning_strategy": phase6.get("positioning_strategy") or output_positioning,
                    "win_explanation": phase6.get("explanation") or [],
                    "prediction_features": phase6.get("features_used") or [],
                    "score_components": score_components,
                    "prediction_weights": phase6.get("weights") or {},
                    "requirements": output_requirements,
                    "contact": contact,
                    "next_steps": next_steps_output,
                    "suggested_email": suggested_email,
                }
            )

        refined = self.refine_results(opportunities, company_profile)
        validated_refined = self._validate_and_normalize_response_opportunities(refined)

        has_db_records = await self._has_valid_db_records(db)
        guaranteed = self._guarantee_minimum_results(
            primary=validated_refined,
            fallback=opportunities,
            minimum=self.MIN_RESPONSE_RESULTS if has_db_records else 0,
        )

        if has_db_records and not guaranteed:
            logger.error(
                "EMPTY_RESULT_BUG trace={query:%r, reason:%r, location:%r}",
                query,
                "No valid response opportunities after validation while database has records.",
                "agent_service._run_opportunity_pipeline",
            )

        logger.info("FINAL_RESULT_COUNT trace={query:%r, count:%s}", query, len(guaranteed[: self.MIN_RESPONSE_RESULTS]))

        runtime_regression = await self.regression_check(query=query, opportunities=guaranteed)
        if runtime_regression.get("anomaly_flags"):
            logger.error(
                "REGRESSION_DETECTED trace={query:%r, anomaly_flags:%s, stage:%r}",
                query,
                runtime_regression.get("anomaly_flags"),
                "response",
            )
            if "static_output_across_queries" in (runtime_regression.get("anomaly_flags") or []):
                raise RuntimeError("STATIC_OUTPUT_REGRESSION")

        intelligence_output = self._build_intelligence_output(
            query=query,
            company_profile=company_profile,
            discovered=discovered,
            analyzed=analyzed,
            opportunities=guaranteed,
            user_queries=behavior_profile.get("query_history") or [],
        )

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

        logger.info(
            "FINAL_OUTPUT trace={query:%r, rows_returned:%s, opportunity_ids:%s}",
            query,
            len(guaranteed[: self.MIN_RESPONSE_RESULTS]),
            [str(item.get("opportunity_id") or item.get("id") or "") for item in guaranteed[: self.MIN_RESPONSE_RESULTS]],
        )

        total_ms = int((time.perf_counter() - started_at) * 1000)
        logger.info(
            "PIPELINE_TIMING trace={query:%r, retrieval_ms:%s, llm_ms:%s, total_ms:%s}",
            query,
            retrieval_ms,
            llm_chain_ms,
            total_ms,
        )
        logger.info("TOTAL_LATENCY trace={query:%r, total_ms:%s}", query, total_ms)

        candidate_output = {
            "message": self._compose_initiative_message(company_profile, guaranteed),
            "query": query,
            "company_profile": company_profile,
            "opportunities": guaranteed[: self.MIN_RESPONSE_RESULTS],
            "intelligence_output": intelligence_output,
            "pipeline": {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "stages": stages,
                "execution_plan": execution_plan,
                "intent": selected_intent,
                "query_intent": query_intent,
                "timing_ms": {
                    "retrieval": retrieval_ms,
                    "llm": llm_chain_ms,
                    "total": total_ms,
                },
            },
            "skill_id": skill_id,
            "skill_output": None,
        }
        return await self.enforcement_layer(
            query=query,
            output=candidate_output,
            has_db_records=has_db_records,
        )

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
        if skill.use_backend:
            # Backend handlers own intent routing and should not hard-reject broad queries.
            return True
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
        user_id: Optional[str] = None,
    ) -> Any:
        if skill.use_backend:
            return await self._execute_with_backend(
                db=db,
                skill=skill,
                query=query,
                company_domain=company_domain,
                company_description=company_description,
                intent=intent,
                user_id=user_id,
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
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if skill.backend_handler == "opportunity_pipeline":
            try:
                return await self._run_opportunity_pipeline(
                    db=db,
                    query=query,
                    company_domain=company_domain,
                    company_description=company_description,
                    intent=intent,
                    skill_id=skill.skill_id,
                    user_id=user_id,
                )
            except Exception as exc:
                logger.error(
                    "PIPELINE_FAILURE trace={location:%r, reason:%r, recovery:%r}",
                    "agent_service._execute_with_backend",
                    str(exc),
                    "trigger_auto_debug_loop",
                )
                return await self._auto_debug_loop(
                    db=db,
                    query=query,
                    company_domain=company_domain,
                    company_description=company_description,
                    intent=intent,
                    skill_id=skill.skill_id,
                    user_id=user_id,
                    root_error=exc,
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

    def _compose_initiative_message(self, company_profile: Dict[str, Any], opportunities: List[Dict[str, Any]] | None = None) -> str:
        if opportunities:
            fallback_message = next((str(item.get("fallback_message") or "").strip() for item in opportunities if str(item.get("fallback_message") or "").strip()), "")
            if fallback_message:
                return fallback_message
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
        query_intent: Dict[str, Any] | None = None,
    ) -> List[Dict[str, Any]]:
        return await self.discovery_service.search_opportunities(
            db,
            query=query,
            company_profile=company_profile,
            top_k=20,
            candidate_limit=120,
            query_intent=query_intent,
        )

    async def _interpret_query(self, query: str) -> Dict[str, Any]:
        fallback_keywords = [token for token in query.lower().replace("-", " ").split() if len(token) > 2][:4]
        fallback = {
            "domain": fallback_keywords[0] if fallback_keywords else "general",
            "keywords": fallback_keywords,
            "target_agencies": [],
        }
        llm_json = await self._call_llm_json(
            prompt=(
                "Interpret procurement search query into strict JSON with keys: domain, keywords, target_agencies. "
                "keywords and target_agencies must be arrays of strings. No markdown. No prose. "
                f"Query: {query}"
            ),
            timeout_seconds=5,
            max_tokens=512,
            retries=1,
        )
        if not llm_json:
            return fallback
        return {
            "domain": str(llm_json.get("domain") or fallback["domain"]),
            "keywords": [str(k).strip() for k in (llm_json.get("keywords") or fallback["keywords"]) if str(k).strip()][:8],
            "target_agencies": [
                str(a).strip() for a in (llm_json.get("target_agencies") or fallback["target_agencies"]) if str(a).strip()
            ][:6],
        }

    async def _enrich_opportunities_with_llm(
        self,
        query: str,
        opportunities: List[Dict[str, Any]],
        query_intent: Dict[str, Any],
        company_profile: Dict[str, Any],
    ) -> Dict[str, Dict[str, Any]]:
        if not opportunities:
            return {}

        llm_json = await self._call_llm_json(
            prompt=(
                "For each opportunity, produce strict JSON object with key items (array). "
                "Each item must include: opportunity_id, llm_relevance_score (0..1), reasoning (array), "
                "confidence_explanation (array), risk (array). No markdown. No prose. "
                f"Query: {query}\n"
                f"Query intent: {json.dumps(query_intent, default=str)}\n"
                f"Company profile: {json.dumps(company_profile, default=str)}\n"
                f"Opportunities: {json.dumps(opportunities[:5], default=str)}"
            ),
            timeout_seconds=5,
            max_tokens=512,
            retries=1,
        )

        output: Dict[str, Dict[str, Any]] = {}
        items = (llm_json or {}).get("items") if isinstance(llm_json, dict) else None
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                opp_id = str(item.get("opportunity_id") or "").strip()
                if not opp_id:
                    continue
                output[opp_id] = {
                    "llm_relevance_score": self._safe_float(item.get("llm_relevance_score"), default=0.0),
                    "reasoning": [str(x).strip() for x in (item.get("reasoning") or []) if str(x).strip()],
                    "confidence_explanation": [
                        str(x).strip() for x in (item.get("confidence_explanation") or []) if str(x).strip()
                    ],
                    "risk": [str(x).strip() for x in (item.get("risk") or []) if str(x).strip()],
                }

        for opp in opportunities[:5]:
            opp_id = str(opp.get("opportunity_id") or opp.get("id") or "")
            if opp_id and opp_id not in output:
                output[opp_id] = {
                    "llm_relevance_score": 0.0,
                    "reasoning": ["LLM enrichment unavailable; relevance fallback applied."],
                    "confidence_explanation": ["Confidence explanation unavailable due to LLM timeout or failure."],
                    "risk": ["Risk narrative unavailable due to LLM timeout or failure."],
                }
        return output

    async def _call_llm_json(
        self,
        prompt: str,
        timeout_seconds: int,
        max_tokens: int,
        retries: int,
    ) -> Dict[str, Any] | None:
        now = time.time()
        if now < self._llm_breaker_open_until:
            logger.warning(
                "LLM_TIMEOUT trace={location:%r, reason:%r, recovery:%r}",
                "agent_service._call_llm_json",
                "circuit_breaker_open",
                "skip_llm_and_continue_deterministic",
            )
            return None

        health = check_ollama_health()
        if health.get("status") != "healthy" or not health.get("llm_model_ready"):
            logger.warning(
                "LLM_TIMEOUT trace={location:%r, reason:%r, recovery:%r}",
                "agent_service._call_llm_json",
                "llm_unhealthy_or_not_ready",
                "skip_llm_and_continue_deterministic",
            )
            return None

        attempts = retries + 1
        started = time.perf_counter()
        for _ in range(attempts):
            elapsed = time.perf_counter() - started
            remaining_budget = self.LLM_REQUEST_BUDGET_SECONDS - elapsed
            if remaining_budget <= 0:
                break
            try:
                llm = get_llm(temperature=0.0, timeout=timeout_seconds, max_tokens=max_tokens)
                per_attempt_timeout = min(float(timeout_seconds), max(0.35, remaining_budget))
                raw = await asyncio.wait_for(asyncio.to_thread(llm.invoke, prompt), timeout=per_attempt_timeout)
                payload_text = str(raw).strip()
                if "```" in payload_text:
                    chunks = [segment.strip() for segment in payload_text.split("```") if segment.strip()]
                    for segment in chunks:
                        if segment.startswith("json"):
                            segment = segment[4:].strip()
                        if segment.startswith("{") and segment.endswith("}"):
                            payload_text = segment
                            break
                parsed = json.loads(payload_text)
                if isinstance(parsed, dict):
                    self._llm_consecutive_failures = 0
                    return parsed
            except asyncio.TimeoutError:
                logger.warning(
                    "LLM_TIMEOUT trace={location:%r, reason:%r, recovery:%r}",
                    "agent_service._call_llm_json",
                    "request_budget_timeout",
                    "stop_retries_continue_deterministic",
                )
                # Do not retry timeout in request path; latency guard takes priority.
                break
            except Exception as exc:
                logger.warning(
                    "PIPELINE_FAILURE trace={location:%r, reason:%r, recovery:%r}",
                    "agent_service._call_llm_json",
                    str(exc),
                    "retry_or_skip_llm",
                )
                continue

        self._llm_consecutive_failures += 1
        if self._llm_consecutive_failures >= 2:
            self._llm_breaker_open_until = time.time() + 60
            logger.warning(
                "LLM_TIMEOUT trace={location:%r, reason:%r, recovery:%r}",
                "agent_service._call_llm_json",
                "consecutive_failures_breaker_opened",
                "skip_llm_for_60s",
            )
        return None

    async def _has_valid_db_records(self, db: AsyncSession) -> bool:
        row = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) AS n
                    FROM opportunities
                    WHERE source = 'sam.gov'
                      AND opportunity_id IS NOT NULL
                      AND TRIM(opportunity_id) <> ''
                      AND source_url IS NOT NULL
                      AND TRIM(source_url) <> ''
                    """
                )
            )
        ).mappings().first()
        return int((row or {}).get("n") or 0) > 0

    async def validation_layer(self, opportunities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        valid: List[Dict[str, Any]] = []
        dropped = 0
        for item in opportunities:
            if self._is_valid_discovered_opportunity(item):
                valid.append(item)
            else:
                dropped += 1
                logger.error(
                    "INVALID_RECORD_DROPPED trace={opportunity_id:%r, reasons:%s}",
                    item.get("opportunity_id") or item.get("id"),
                    ["validation_layer_invalid_discovery_record"],
                )
        logger.info("VALIDATION_CHECK trace={input:%s, valid:%s, dropped:%s}", len(opportunities), len(valid), dropped)
        return valid

    async def regression_check(self, query: str, opportunities: List[Dict[str, Any]]) -> Dict[str, Any]:
        ids = [str(item.get("opportunity_id") or item.get("id") or "") for item in opportunities if str(item.get("opportunity_id") or item.get("id") or "")]
        unique_ids = list(dict.fromkeys(ids))
        anomaly_flags: List[str] = []

        if not unique_ids:
            anomaly_flags.append("empty_result_regression")

        if len(unique_ids) != len(ids):
            anomaly_flags.append("duplicate_result_ids")

        if self._recent_query_outputs:
            previous = self._recent_query_outputs[-1]
            query_changed = str(previous.get("query") or "") != str(query or "")
            same_ids = list(previous.get("ids") or []) == unique_ids and bool(unique_ids)
            if query_changed and same_ids:
                anomaly_flags.append("static_output_across_queries")

        self._recent_query_outputs.append({"query": query, "ids": unique_ids, "ts": time.time()})
        if len(self._recent_query_outputs) > self.RECENT_OUTPUT_MEMORY:
            self._recent_query_outputs = self._recent_query_outputs[-self.RECENT_OUTPUT_MEMORY :]

        return {
            "query": query,
            "ids": unique_ids,
            "anomaly_flags": anomaly_flags,
        }

    async def enforcement_layer(
        self,
        query: str,
        output: Dict[str, Any],
        has_db_records: bool,
    ) -> Dict[str, Any]:
        opportunities = list(output.get("opportunities") or [])
        rule_violations: List[str] = []

        if has_db_records and not opportunities:
            rule_violations.append("empty_response_with_db_records")

        for item in opportunities:
            violations = self._response_violations(item)
            if violations:
                rule_violations.extend(violations)

        regression = await self.regression_check(query=query, opportunities=opportunities)
        if regression.get("anomaly_flags"):
            rule_violations.extend([f"regression:{flag}" for flag in regression.get("anomaly_flags") or []])

        if rule_violations:
            logger.error(
                "ENFORCER_BLOCK trace={query:%r, violations:%s, action:%r}",
                query,
                sorted(set(rule_violations)),
                "block_response_and_trigger_recovery",
            )
            raise RuntimeError(f"ENFORCER_VIOLATION: {sorted(set(rule_violations))}")

        logger.info("ENFORCER_PASS trace={query:%r, opportunity_count:%s}", query, len(opportunities))
        return output

    async def _monitoring_thread(self, stage: str, payload: Dict[str, Any]) -> None:
        started = time.perf_counter()
        logger.info("MONITOR_STAGE_START trace={stage:%r, payload:%s}", stage, payload)
        await asyncio.sleep(0)
        elapsed = int((time.perf_counter() - started) * 1000)
        logger.info("MONITOR_STAGE_END trace={stage:%r, elapsed_ms:%s}", stage, elapsed)

    def _analyze_failure_cause(self, error: Exception) -> str:
        text_error = str(error).lower()
        if "timeout" in text_error:
            return "timeout"
        if "enforcer" in text_error or "violation" in text_error:
            return "enforcement_violation"
        if "static_output" in text_error:
            return "static_output_regression"
        return "unknown"

    async def _auto_debug_loop(
        self,
        db: AsyncSession,
        query: str,
        company_domain: str | None,
        company_description: str | None,
        intent: Optional[str],
        skill_id: str,
        user_id: Optional[str],
        root_error: Exception,
    ) -> Dict[str, Any]:
        root_cause = self._analyze_failure_cause(root_error)
        logger.error(
            "AUTO_DEBUG_LOOP trace={query:%r, root_cause:%r, action:%r}",
            query,
            root_cause,
            "retry_with_safe_mode",
        )

        previous_breaker = self._llm_breaker_open_until
        self._llm_breaker_open_until = max(self._llm_breaker_open_until, time.time() + 120)
        try:
            safe_output = await self._run_opportunity_pipeline(
                db=db,
                query=query,
                company_domain=company_domain,
                company_description=company_description,
                intent=intent,
                skill_id=skill_id,
                user_id=user_id,
            )
            safe_output.setdefault("pipeline", {})["auto_debug"] = {
                "triggered": True,
                "root_cause": root_cause,
                "mode": "safe",
            }
            return safe_output
        except Exception as retry_error:
            logger.error(
                "PIPELINE_FAILURE trace={location:%r, reason:%r, recovery:%r}",
                "agent_service._auto_debug_loop",
                str(retry_error),
                "failed_safe_mode_retry",
            )
            raise
        finally:
            self._llm_breaker_open_until = max(previous_breaker, self._llm_breaker_open_until)

    def _validate_and_normalize_response_opportunities(
        self,
        opportunities: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        validated: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()

        for item in opportunities:
            current = dict(item)

            # Normalize list fields required by contract.
            current["reasoning"] = [str(v).strip() for v in (current.get("reasoning") or []) if str(v).strip()]
            current["confidence_explanation"] = [
                str(v).strip() for v in (current.get("confidence_explanation") or []) if str(v).strip()
            ]
            current["risk"] = [str(v).strip() for v in (current.get("risk") or []) if str(v).strip()]
            if not current["confidence_explanation"]:
                current["confidence_explanation"] = ["Deterministic confidence explanation applied due to unavailable LLM detail."]
            if not current["risk"]:
                current["risk"] = ["Deterministic risk profile applied from extracted metadata and score evidence."]

            if not current["reasoning"]:
                current["reasoning"] = ["Deterministic reasoning applied from profile-to-opportunity fit signals."]

            violation_reasons = self._response_violations(current)
            if violation_reasons:
                logger.error(
                    "INVALID_RECORD_DROPPED trace={opportunity_id:%r, reasons:%s}",
                    current.get("opportunity_id") or current.get("id"),
                    violation_reasons,
                )
                continue

            unique_key = str(current.get("opportunity_id") or "").strip()
            if unique_key in seen_ids:
                logger.error(
                    "INVALID_RECORD_DROPPED trace={opportunity_id:%r, reasons:%s}",
                    unique_key,
                    ["duplicate_opportunity_id"],
                )
                continue
            seen_ids.add(unique_key)
            validated.append(current)

        return validated

    def _guarantee_minimum_results(
        self,
        primary: List[Dict[str, Any]],
        fallback: List[Dict[str, Any]],
        minimum: int,
    ) -> List[Dict[str, Any]]:
        if minimum <= 0:
            return primary

        output: List[Dict[str, Any]] = list(primary)
        if len(output) >= minimum:
            return output

        seen = {str(item.get("opportunity_id") or "").strip() for item in output}
        for candidate in self._validate_and_normalize_response_opportunities(fallback):
            key = str(candidate.get("opportunity_id") or "").strip()
            if not key or key in seen:
                continue
            output.append(candidate)
            seen.add(key)
            if len(output) >= minimum:
                break
        return output

    def _response_violations(self, item: Dict[str, Any]) -> List[str]:
        violations: List[str] = []

        opportunity_id = str(item.get("opportunity_id") or "").strip()
        title = str(item.get("title") or "").strip()
        agency = str(item.get("agency") or "").strip()
        source_url = str(item.get("source_url") or "").strip()
        decision = str(item.get("decision") or "").strip().upper()

        if not opportunity_id:
            violations.append("missing_opportunity_id")
        if not title:
            violations.append("missing_title")
        if not agency:
            violations.append("missing_agency")
        if not source_url or not self._is_valid_http_url(source_url):
            violations.append("invalid_source_url")

        try:
            score = float(item.get("match_score"))
            if score < 0.0 or score > 100.0:
                violations.append("match_score_out_of_range")
        except (TypeError, ValueError):
            violations.append("invalid_match_score")

        if decision not in {"BID", "PURSUE", "REVIEW", "SKIP"}:
            violations.append("invalid_decision")

        reasoning = item.get("reasoning") or []
        if not isinstance(reasoning, list) or not [r for r in reasoning if str(r).strip()]:
            violations.append("missing_reasoning")

        return violations

    def _is_valid_http_url(self, value: str) -> bool:
        try:
            parsed = urlparse(value)
            return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
        except Exception:
            return False

    def _safe_float(self, value: Any, default: float = 0.0) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _boost_discovered_with_intent(
        self,
        discovered: List[Dict[str, Any]],
        query_intent: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if not discovered:
            return []

        keywords = [str(k).strip().lower() for k in (query_intent.get("keywords") or []) if str(k).strip()]
        agencies = [str(a).strip().lower() for a in (query_intent.get("target_agencies") or []) if str(a).strip()]
        if not keywords and not agencies:
            return discovered

        boosted: List[Dict[str, Any]] = []
        for item in discovered:
            item_copy = dict(item)
            text_blob = " ".join(
                [
                    str(item_copy.get("title") or ""),
                    str(item_copy.get("description") or ""),
                    str(item_copy.get("agency") or ""),
                ]
            ).lower()
            keyword_score = 0.0
            if keywords:
                matches = sum(1 for k in keywords if k in text_blob)
                keyword_score = matches / max(1, len(keywords))
            agency_score = 0.1 if any(a in str(item_copy.get("agency") or "").lower() for a in agencies) else 0.0
            semantic = self._safe_float(item_copy.get("semantic_score"), default=0.0)
            item_copy["token_overlap"] = round(max(self._safe_float(item_copy.get("token_overlap"), 0.0), keyword_score), 6)
            item_copy["relevance_score"] = round(min(1.0, semantic * 0.8 + keyword_score * 0.2 + agency_score), 6)
            boosted.append(item_copy)

        boosted.sort(key=lambda row: float(row.get("relevance_score") or 0.0), reverse=True)
        return boosted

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
            "phone": (opportunity.get("primary_contact_phone") or "Not provided by source").strip() or "Not provided by source",
            "priority": "MEDIUM",
        }

    def refine_results(self, opportunities: List[Dict[str, Any]], company_profile: Dict[str, Any]) -> List[Dict[str, Any]]:
        refined: List[Dict[str, Any]] = []
        for item in opportunities:
            score = float(item.get("match_score") or 0.0)
            confidence = float(item.get("confidence_score") or 0.0)
            if not str(item.get("bid_recommendation") or "").strip():
                item["bid_recommendation"] = self._compute_bid_recommendation(
                    confidence_score=confidence,
                    match_score=score,
                    domain_relevance=float(item.get("domain_match") or 0.0),
                    risk_signals=list(item.get("key_risks") or []),
                )

            if float(item.get("opportunity_score") or 0.0) <= 0.0:
                item["opportunity_score"] = round((score * 0.7) + (confidence * 30.0), 2)

            item["decision"] = str(item.get("bid_recommendation") or item.get("decision") or "REVIEW")

            if not item.get("risks"):
                item["risks"] = ["Risk detail limited due to incomplete source metadata."]

            if not item.get("why"):
                item["why"] = ["Decision retained after deterministic profile-to-requirement comparison."]

            if not item.get("key_risks"):
                item["key_risks"] = list(item.get("risks") or [])[:3]

            if not item.get("recommended_action"):
                item["recommended_action"] = self._compose_recommended_action(
                    bid_recommendation=str(item.get("bid_recommendation") or "REVIEW"),
                    opportunity=item,
                    key_risks=list(item.get("key_risks") or []),
                )

            if not item.get("why_this_is_relevant"):
                item["why_this_is_relevant"] = str(item.get("relevance_reason") or "Deterministic relevance rationale.")

            if item.get("decision") == "BID" and ("Not provided by source" in str(item.get("contact", {}).get("email", ""))):
                item["next_steps"] = [
                    "Locate official solicitation point-of-contact from source portal before committing bid resources."
                ] + list(item.get("next_steps") or [])

            refined.append(item)
        refined.sort(key=lambda row: float(row.get("opportunity_score") or 0.0), reverse=True)
        return refined

    def generate_actions(
        self,
        company_profile: Dict[str, Any],
        opportunity: Dict[str, Any],
        decision_payload: Dict[str, Any],
        contact: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self.action_engine.generate_actions_from_decision(company_profile, opportunity, decision_payload, contact)

    def _extract_company_context_terms(
        self,
        company_description: str | None,
        company_profile: Dict[str, Any],
    ) -> set[str]:
        terms: set[str] = set()
        blob = " ".join(
            [
                str(company_description or ""),
                " ".join(str(x) for x in (company_profile.get("services") or [])),
                " ".join(str(x) for x in (company_profile.get("capabilities") or [])),
                " ".join(str(x) for x in (company_profile.get("industry_focus") or [])),
            ]
        ).lower()
        for token in re.findall(r"[a-z0-9][a-z0-9\-\+]{2,}", blob):
            terms.add(token)
        return terms

    def _compute_agency_importance(
        self,
        opportunity: Dict[str, Any],
        query_intent: Dict[str, Any] | None,
        company_profile: Dict[str, Any],
    ) -> float:
        agency = str(opportunity.get("agency") or "").lower()
        if not agency:
            return 0.3

        target_agencies = [str(item).lower() for item in ((query_intent or {}).get("target_agencies") or [])]
        profile_focus = " ".join(str(x).lower() for x in (company_profile.get("industry_focus") or []))
        baseline = 0.45
        if any(name and name in agency for name in target_agencies):
            baseline += 0.35
        if "defense" in profile_focus and any(k in agency for k in ["dod", "army", "navy", "air force"]):
            baseline += 0.2
        if "health" in profile_focus and any(k in agency for k in ["hhs", "nih", "cms", "cdc", "va"]):
            baseline += 0.2
        if any(k in agency for k in ["gsa", "dhs", "dod", "hhs", "va", "nasa", "doe"]):
            baseline += 0.1
        return max(0.0, min(1.0, baseline))

    def _compute_contract_size_score(self, opportunity: Dict[str, Any]) -> float:
        raw_value = opportunity.get("estimated_value") or opportunity.get("award_amount") or opportunity.get("ceiling")
        if raw_value is None:
            return 0.45
        if isinstance(raw_value, (int, float)):
            value = float(raw_value)
        else:
            text = str(raw_value).replace(",", "")
            match = re.search(r"\d+(?:\.\d+)?", text)
            value = float(match.group(0)) if match else 0.0
        if value <= 0.0:
            return 0.45
        normalized = (math.log10(max(value, 1.0)) - 4.0) / 3.0
        return max(0.0, min(1.0, normalized))

    def _to_utc_datetime(self, raw_value: Any) -> datetime | None:
        if isinstance(raw_value, datetime):
            return raw_value if raw_value.tzinfo else raw_value.replace(tzinfo=timezone.utc)
        text = str(raw_value).strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in ["%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"]:
            try:
                parsed = datetime.strptime(text, fmt)
                return parsed.replace(tzinfo=timezone.utc)
            except Exception:
                continue
        return None

    def _compute_recency_score(self, opportunity: Dict[str, Any]) -> float:
        now = datetime.now(timezone.utc)
        raw_date = opportunity.get("posted_date") or opportunity.get("published_date") or opportunity.get("created_at")
        dt = self._to_utc_datetime(raw_date)
        if dt is None:
            return 0.5
        age_days = max(0, (now - dt).days)
        if age_days <= 7:
            return 1.0
        if age_days <= 21:
            return 0.85
        if age_days <= 45:
            return 0.65
        if age_days <= 90:
            return 0.4
        return 0.2

    def _compute_opportunity_score(
        self,
        confidence_score: float,
        match_score: float,
        domain_relevance: float,
        agency_importance: float,
        contract_size_score: float,
        recency_score: float,
        company_context_terms: set[str],
        opportunity: Dict[str, Any],
    ) -> float:
        title_blob = " ".join(
            [
                str(opportunity.get("title") or ""),
                str(opportunity.get("description") or ""),
                str(opportunity.get("agency") or ""),
            ]
        ).lower()
        context_hits = sum(1 for token in company_context_terms if token in title_blob)
        context_bonus = min(1.0, context_hits / 6.0)

        normalized_match = max(0.0, min(1.0, match_score / 100.0))
        normalized_conf = max(0.0, min(1.0, confidence_score))
        normalized_domain = max(0.0, min(1.0, domain_relevance))

        score = 100.0 * (
            (0.34 * normalized_match)
            + (0.24 * normalized_conf)
            + (0.16 * normalized_domain)
            + (0.12 * agency_importance)
            + (0.08 * contract_size_score)
            + (0.06 * recency_score)
            + (0.08 * context_bonus)
        )
        return max(0.0, min(100.0, score))

    def _compute_key_risks(
        self,
        confidence_score: float,
        domain_relevance: float,
        opportunity: Dict[str, Any],
        analysis: Dict[str, Any],
        weak_match: bool,
    ) -> List[str]:
        risks: List[str] = []
        if weak_match or confidence_score < 0.35:
            risks.append("Low evidence confidence may reduce bid competitiveness.")
        if domain_relevance < 0.35:
            risks.append("Domain alignment is weak relative to stated capability profile.")
        urgency = str(((analysis or {}).get("timeline") or {}).get("urgency") or "").lower()
        if urgency == "high":
            risks.append("High timeline urgency may compress proposal preparation window.")
        if not str(opportunity.get("source_url") or "").strip():
            risks.append("Source notice link is incomplete; validation overhead required.")
        return risks[:4] or ["No critical blockers detected, but perform final compliance review before submission."]

    def _compute_bid_recommendation(
        self,
        confidence_score: float,
        match_score: float,
        domain_relevance: float,
        risk_signals: List[str],
    ) -> str:
        risk_penalty = 4.0 * len([r for r in risk_signals if "low" in r.lower() or "weak" in r.lower()])
        if confidence_score < 0.15:
            risk_penalty += 10.0
        decision_score = (0.5 * match_score) + (30.0 * confidence_score) + (20.0 * domain_relevance) - risk_penalty
        if decision_score >= 58.0 and confidence_score >= 0.4 and domain_relevance >= 0.6:
            return "BID"
        if decision_score >= 40.0 and confidence_score >= 0.2:
            return "REVIEW"
        return "SKIP"

    def _compose_why_this_is_relevant(
        self,
        opportunity: Dict[str, Any],
        confidence_score: float,
        match_score: float,
        domain_relevance: float,
        company_context_terms: set[str],
    ) -> str:
        text_blob = " ".join([str(opportunity.get("title") or ""), str(opportunity.get("description") or "")]).lower()
        context_hits = [token for token in company_context_terms if token in text_blob][:3]
        context_phrase = ", ".join(context_hits) if context_hits else "core capability overlap"
        return (
            f"{opportunity.get('agency', 'Agency')} opportunity aligns via {context_phrase}; "
            f"match={match_score:.1f}, confidence={confidence_score:.3f}, domain={domain_relevance:.3f}."
        )

    def _compose_recommended_action(
        self,
        bid_recommendation: str,
        opportunity: Dict[str, Any],
        key_risks: List[str],
    ) -> str:
        title = str(opportunity.get("title") or "this opportunity")
        if bid_recommendation == "BID":
            return f"Proceed to bid/no-bid gate for {title}; assign proposal owner and draft capture plan within 24 hours."
        if bid_recommendation == "REVIEW":
            top_risk = key_risks[0] if key_risks else "evidence validation required"
            return f"Run analyst review on {title} to clear risk: {top_risk}"
        return f"Skip active pursuit of {title}; monitor for amendments or follow-on vehicles."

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

    def _build_capability_gaps(self, company_profile: Dict[str, Any], analysis: Dict[str, Any]) -> List[str]:
        company_terms = {
            str(item).lower()
            for item in (company_profile.get("services") or []) + (company_profile.get("capabilities") or [])
            if str(item).strip()
        }

        requirements = [str(x).strip() for x in (analysis.get("technical_requirements") or []) if str(x).strip()]
        compliance = [str(x).strip() for x in (analysis.get("compliance_requirements") or []) if str(x).strip()]

        gaps: List[str] = []
        for req in requirements + compliance:
            req_lower = req.lower()
            if not any(term in req_lower or req_lower in term for term in company_terms):
                gaps.append(req)

        if not gaps:
            return ["No major capability gaps detected from available source evidence."]
        return gaps[:4]

    def _build_positioning_recommendations(
        self,
        company_profile: Dict[str, Any],
        opportunity: Dict[str, Any],
        analysis: Dict[str, Any],
        decision: Dict[str, Any],
        capability_gaps: List[str],
    ) -> List[str]:
        services = [str(s).strip() for s in (company_profile.get("services") or []) if str(s).strip()]
        agency = str(opportunity.get("agency") or "target agency").strip()
        urgency = str((analysis.get("timeline") or {}).get("urgency") or "moderate").lower()

        positioning: List[str] = []
        if services:
            positioning.append(
                f"Lead with {services[0]} outcomes framed against {agency} mission delivery priorities."
            )

        if decision.get("decision") == "BID":
            positioning.append("Position as low-execution-risk partner with measurable delivery milestones.")
        elif decision.get("decision") == "REVIEW":
            positioning.append("Position as qualified contender contingent on closing specific compliance/evidence gaps.")
        else:
            positioning.append("Position for future cycles by requesting debrief insights and building past-performance alignment.")

        if urgency == "high":
            positioning.append("Emphasize rapid mobilization plan and 30-day execution readiness.")

        real_gaps = [g for g in capability_gaps if "no major capability gaps" not in g.lower()]
        if real_gaps:
            positioning.append(f"Address top gap explicitly in narrative: {real_gaps[0]}.")

        return positioning[:4]

    def _is_valid_discovered_opportunity(self, item: Dict[str, Any]) -> bool:
        opp_id = str(item.get("id") or "").strip().lower()
        external_id = str(item.get("opportunity_id") or "").strip().lower()
        source = str(item.get("source") or "").strip().lower()
        source_url = str(item.get("source_url") or item.get("opportunity_url") or "").strip()
        allowed_sources = {"sam.gov", "manual", "naspo", "sourcewell", "bidnet", "demandstar"}
        if not source_url and external_id and source == "sam.gov":
            source_url = f"https://sam.gov/opp/{external_id}/view"

        if opp_id.startswith("demo") or external_id.startswith("demo"):
            return False
        if not external_id:
            return False
        if source not in allowed_sources:
            return False
        if not source_url:
            return False
        title = str(item.get("title") or "").strip()
        agency = str(item.get("agency") or "").strip()
        if not title or not agency:
            return False

        # Enforce strict output quality when scored fields are present.
        has_scored_fields = any(field in item for field in ["match_score", "decision", "reasoning"])
        if has_scored_fields:
            if item.get("match_score") is None:
                return False
            if not str(item.get("decision") or "").strip():
                return False
            reasoning = item.get("reasoning")
            if not isinstance(reasoning, list) or not [r for r in reasoning if str(r).strip()]:
                return False
        return True

    def _build_intelligence_output(
        self,
        query: str,
        company_profile: Dict[str, Any],
        discovered: List[Dict[str, Any]],
        analyzed: List[Dict[str, Any]],
        opportunities: List[Dict[str, Any]],
        user_queries: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        user_queries = user_queries or []
        agencies: Dict[str, int] = {}
        for item in discovered:
            agency = str(item.get("agency") or "").strip()
            if agency:
                agencies[agency] = agencies.get(agency, 0) + 1

        top_agencies = [name for name, _ in sorted(agencies.items(), key=lambda x: x[1], reverse=True)[:5]]

        requirement_theme_counts: Dict[str, int] = {}
        compliance_theme_counts: Dict[str, int] = {}
        for item in analyzed:
            for req in item.get("technical_requirements", []) or []:
                requirement_theme_counts[req] = requirement_theme_counts.get(req, 0) + 1
            for comp in item.get("compliance_requirements", []) or []:
                compliance_theme_counts[comp] = compliance_theme_counts.get(comp, 0) + 1

        demand_trends = [
            trend
            for trend, _ in sorted(requirement_theme_counts.items(), key=lambda x: x[1], reverse=True)[:4]
        ]

        profile_capabilities = {str(c).lower() for c in (company_profile.get("capabilities") or [])}
        profile_services = {str(s).lower() for s in (company_profile.get("services") or [])}
        profile_terms = profile_capabilities.union(profile_services)

        gap_candidates = [
            term
            for term, _ in sorted(compliance_theme_counts.items(), key=lambda x: x[1], reverse=True)
            if term and not any(token in term.lower() for token in profile_terms)
        ]
        capability_gaps = gap_candidates[:4]

        phase6_market = self.phase6_engine.build_market_intelligence(
            opportunities=discovered,
            analyzed=analyzed,
            user_queries=user_queries,
        )

        if opportunities:
            market_insight = (
                f"Found {len(opportunities)} qualified opportunities from live sources. "
                "Current demand emphasizes capability-compliance alignment and timeline readiness."
            )
            recommended_actions = self.phase6_engine.recommend_next_actions(opportunities)
        else:
            profile_head = ", ".join((company_profile.get("services") or [])[:2]) or "current capabilities"
            market_insight = (
                f"No direct matches were found for '{query}' using live source constraints. "
                f"Market signal indicates adjacent demand around {profile_head}."
            )
            recommended_actions = [
                "Broaden capability keywords and include adjacent service terms in discovery profile.",
                "Track top agencies weekly and watch for new amendments/re-competes.",
                "Close the highest-frequency compliance/capability gaps before next cycle.",
            ]

        return {
            "market_insight": market_insight,
            "top_agencies": phase6_market.get("top_agencies") or top_agencies,
            "demand_trends": phase6_market.get("demand_trends") or demand_trends,
            "capability_gaps": capability_gaps,
            "recommended_actions": recommended_actions,
            "growing_contract_types": phase6_market.get("growing_contract_types") or [],
            "personalized_focus": phase6_market.get("personalized_focus") or [],
        }

    async def _fetch_historical_opportunities(self, db: AsyncSession, limit: int = 100) -> List[Dict[str, Any]]:
        stmt = text(
            """
            SELECT opportunity_id, title, agency, description, response_deadline, source_url, notice_type
            FROM opportunities
            WHERE source = 'sam.gov'
            ORDER BY created_at DESC
            LIMIT :limit
            """
        )
        rows = (await db.execute(stmt, {"limit": int(limit)})).mappings().all()
        return [dict(row) for row in rows]

    async def _build_behavior_profile(self, db: AsyncSession, user_id: Optional[str]) -> Dict[str, Any]:
        if not user_id:
            return {"preferred_terms": [], "signal_strength": 0.0, "query_history": []}

        query_rows = (
            await db.execute(
                text(
                    """
                    SELECT query_text
                    FROM queries
                    WHERE user_id = :user_id
                    ORDER BY created_at DESC
                    LIMIT 25
                    """
                ),
                {"user_id": user_id},
            )
        ).mappings().all()

        decision_counts = (
            await db.execute(
                text(
                    """
                    SELECT decision, COUNT(*) AS n
                    FROM decisions
                    WHERE user_id = :user_id
                    GROUP BY decision
                    """
                ),
                {"user_id": user_id},
            )
        ).mappings().all()

        query_texts = [str(r.get("query_text") or "").strip() for r in query_rows if str(r.get("query_text") or "").strip()]

        term_counts: Dict[str, int] = {}
        for text_item in query_texts:
            for token in [t for t in text_item.lower().replace("/", " ").replace("-", " ").split() if len(t) > 3]:
                term_counts[token] = term_counts.get(token, 0) + 1

        preferred_terms = [k for k, _ in sorted(term_counts.items(), key=lambda x: x[1], reverse=True)[:8]]

        total_decisions = sum(int(row.get("n") or 0) for row in decision_counts)
        bid_decisions = sum(int(row.get("n") or 0) for row in decision_counts if str(row.get("decision") or "").upper() == "BID")
        signal_strength = (bid_decisions / total_decisions) if total_decisions else 0.0

        return {
            "preferred_terms": preferred_terms,
            "signal_strength": signal_strength,
            "query_history": query_texts,
        }

    async def _fetch_user_by_id(self, db: AsyncSession, user_id: Optional[str]) -> Optional[User]:
        if not user_id:
            return None
        row = (
            await db.execute(
                text(
                    """
                    SELECT id, email, name, hashed_password, created_at
                    FROM users
                    WHERE id = :user_id
                    LIMIT 1
                    """
                ),
                {"user_id": user_id},
            )
        ).mappings().first()
        if not row:
            return None
        return User(
            id=row.get("id"),
            email=str(row.get("email") or ""),
            name=str(row.get("name") or ""),
            hashed_password=str(row.get("hashed_password") or ""),
            created_at=row.get("created_at"),
        )
