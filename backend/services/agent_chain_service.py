"""Three-stage LLM agent chain for analyzer -> architect -> generator handoff."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List

from backend.agents.llm_provider import check_ollama_health, get_llm


logger = logging.getLogger(__name__)


class AgentChainService:
    """Runs chained LLM agents and enforces structured handoff between stages."""

    LLM_MAX_TOKENS = 512
    LLM_TIMEOUT_SECONDS = 5
    LLM_RETRIES = 2
    MAX_CHAIN_SECONDS = 4.8
    UNSTABLE_DISABLE_SECONDS = 300

    _consecutive_failures: int = 0
    _breaker_open_until: float = 0.0
    _llm_disabled_until: float = 0.0

    def run(
        self,
        opportunity: Dict[str, Any],
        company_profile: Dict[str, Any],
        deterministic_decision: Dict[str, Any],
    ) -> Dict[str, Any]:
        now = time.time()
        if now < self._llm_disabled_until:
            logger.warning("agent_chain.llm_auto_disabled skip_until=%s", self._llm_disabled_until)
            return self._empty_payload()
        if now < self._breaker_open_until:
            logger.warning("agent_chain.circuit_open skip_until=%s", self._breaker_open_until)
            return self._empty_payload()

        health = check_ollama_health()
        if health.get("status") != "healthy" or not health.get("llm_model_ready"):
            logger.warning("agent_chain.llm_unavailable health=%s", health)
            return self._empty_payload()

        deadline = time.time() + self.MAX_CHAIN_SECONDS
        try:
            analyzer = self._run_analyzer(opportunity, deadline=deadline)
            architect = self._run_architect(opportunity, company_profile, analyzer, deadline=deadline)
            generator = self._run_generator(opportunity, deterministic_decision, analyzer, architect, deadline=deadline)
            self._consecutive_failures = 0
        except Exception as exc:
            self._consecutive_failures += 1
            logger.error("agent_chain.failed failures=%s error=%s", self._consecutive_failures, exc)
            if self._consecutive_failures >= 2:
                self._breaker_open_until = time.time() + 60
                logger.error("agent_chain.circuit_opened until=%s", self._breaker_open_until)
            if self._consecutive_failures >= 4:
                self._llm_disabled_until = time.time() + self.UNSTABLE_DISABLE_SECONDS
                logger.error("agent_chain.llm_auto_disabled until=%s", self._llm_disabled_until)
            return self._empty_payload()

        return {
            "analyzer": {
                "requirements": self._to_string_list(analyzer.get("requirements")),
                "compliance": self._to_string_list(analyzer.get("compliance")),
                "risks": self._to_string_list(analyzer.get("risks")),
                "summary": str(analyzer.get("summary") or "").strip(),
            },
            "architect": {
                "architecture": self._to_string_list(architect.get("architecture")),
                "positioning": self._to_string_list(architect.get("positioning")),
                "constraints": self._to_string_list(architect.get("constraints")),
            },
            "generator": {
                "reasoning": self._to_string_list(generator.get("reasoning")),
                "next_steps": self._to_string_list(generator.get("next_steps")),
                "draft_email": str(generator.get("draft_email") or "").strip(),
                "confidence_explanation": self._to_string_list(generator.get("confidence_explanation")),
                "risk": self._to_string_list(generator.get("risk")),
                "relevance_score": self._to_float_0_1(generator.get("relevance_score")),
            },
        }

    def _empty_payload(self) -> Dict[str, Any]:
        return {
            "analyzer": {"requirements": [], "compliance": [], "risks": [], "summary": ""},
            "architect": {"architecture": [], "positioning": [], "constraints": []},
            "generator": {
                "reasoning": ["LLM reasoning unavailable; fallback deterministic intelligence applied."],
                "next_steps": [],
                "draft_email": "",
                "confidence_explanation": ["Confidence reduced because LLM stage was unavailable or timed out."],
                "risk": ["Narrative reasoning degraded due to LLM failure; deterministic fallback in effect."],
                "relevance_score": 0.0,
            },
        }

    def _run_analyzer(self, opportunity: Dict[str, Any], deadline: float) -> Dict[str, Any]:
        prompt = (
            "You are Agent 1 (Analyzer). Output strict JSON only with keys "
            "requirements, compliance, risks, summary.\n"
            "Use only evidence from the opportunity payload.\n"
            "summary must be concise.\n"
            f"Opportunity payload: {json.dumps(opportunity, default=str)}"
        )
        payload = self._invoke_json(prompt, deadline=deadline)
        return {
            "requirements": self._to_string_list(payload.get("requirements")),
            "compliance": self._to_string_list(payload.get("compliance")),
            "risks": self._to_string_list(payload.get("risks")),
            "summary": str(payload.get("summary") or "").strip(),
        }

    def _run_architect(
        self,
        opportunity: Dict[str, Any],
        company_profile: Dict[str, Any],
        analyzer: Dict[str, Any],
        deadline: float,
    ) -> Dict[str, Any]:
        prompt = (
            "You are Agent 2 (Architect). Output strict JSON only with keys "
            "architecture, positioning, constraints.\n"
            "Design a win-focused technical approach grounded in analyzer findings and company profile.\n"
            "architecture should include concrete components/stack notes.\n"
            f"Opportunity payload: {json.dumps(opportunity, default=str)}\n"
            f"Company profile: {json.dumps(company_profile, default=str)}\n"
            f"Analyzer output: {json.dumps(analyzer, default=str)}"
        )
        payload = self._invoke_json(prompt, deadline=deadline)
        return {
            "architecture": self._to_string_list(payload.get("architecture")),
            "positioning": self._to_string_list(payload.get("positioning")),
            "constraints": self._to_string_list(payload.get("constraints")),
        }

    def _run_generator(
        self,
        opportunity: Dict[str, Any],
        deterministic_decision: Dict[str, Any],
        analyzer: Dict[str, Any],
        architect: Dict[str, Any],
        deadline: float,
    ) -> Dict[str, Any]:
        prompt = (
            "You are Agent 3 (Generator). Output strict JSON only with keys "
            "reasoning, next_steps, draft_email, confidence_explanation, risk, relevance_score.\n"
            "Generate execution-ready output based on architect and analyzer outputs.\n"
            "relevance_score must be a float between 0 and 1.\n"
            f"Opportunity payload: {json.dumps(opportunity, default=str)}\n"
            f"Deterministic decision: {json.dumps(deterministic_decision, default=str)}\n"
            f"Analyzer output: {json.dumps(analyzer, default=str)}\n"
            f"Architect output: {json.dumps(architect, default=str)}"
        )
        payload = self._invoke_json(prompt, deadline=deadline)
        return {
            "reasoning": self._to_string_list(payload.get("reasoning")),
            "next_steps": self._to_string_list(payload.get("next_steps")),
            "draft_email": str(payload.get("draft_email") or "").strip(),
            "confidence_explanation": self._to_string_list(payload.get("confidence_explanation")),
            "risk": self._to_string_list(payload.get("risk")),
            "relevance_score": self._to_float_0_1(payload.get("relevance_score")),
        }

    def _invoke_json(self, prompt: str, deadline: float) -> Dict[str, Any]:
        attempts = self.LLM_RETRIES + 1
        raw = ""
        last_error: Exception | None = None
        for attempt in range(attempts):
            remaining_chain = deadline - time.time()
            if remaining_chain <= 0:
                raise RuntimeError("AGENT_CHAIN_TIMEOUT_GUARD")
            try:
                timeout_for_attempt = min(float(self.LLM_TIMEOUT_SECONDS), max(0.35, remaining_chain))
                llm = get_llm(
                    temperature=0.0,
                    timeout=timeout_for_attempt,
                    max_tokens=self.LLM_MAX_TOKENS,
                )
                raw = str(llm.invoke(prompt)).strip()
                break
            except Exception as exc:
                last_error = exc
                if "timeout" in str(exc).lower():
                    logger.warning(
                        "LLM_TIMEOUT trace={location:%r, attempt:%s, reason:%r}",
                        "agent_chain_service._invoke_json",
                        attempt + 1,
                        str(exc),
                    )
                logger.warning("agent_chain.retry attempt=%s error=%s", attempt + 1, exc)
        else:
            raise RuntimeError(f"AGENT_CHAIN_LLM_TIMEOUT: {last_error}")

        text = raw
        if "```" in raw:
            chunks = [segment.strip() for segment in raw.split("```") if segment.strip()]
            for segment in chunks:
                if segment.startswith("json"):
                    segment = segment[4:].strip()
                if segment.startswith("{") and segment.endswith("}"):
                    text = segment
                    break
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"AGENT_CHAIN_INVALID_JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise RuntimeError("AGENT_CHAIN_INVALID_PAYLOAD: expected JSON object")
        return parsed

    def _to_string_list(self, value: Any) -> List[str]:
        if not isinstance(value, list):
            return []
        result: List[str] = []
        for item in value:
            text = str(item).strip()
            if text:
                result.append(text)
        return result

    def _to_float_0_1(self, value: Any) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, min(1.0, number))
