"""
RFP Analysis Agent — uses LangChain chains with Ollama LLM to analyze
RFP documents and extract structured procurement intelligence.
"""

import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from langchain.chains import LLMChain
from langchain.schema.runnable import RunnableSequence

from backend.agents.llm_provider import get_llm
from backend.agents.prompts.analysis_prompts import (
    DOMAIN_CLASSIFICATION_PROMPT,
    RFP_ANALYSIS_PROMPT,
    SCORING_PROMPT,
)
from backend.agents.rag_retriever import LocalRAGRetriever
from backend.agents.vector_store import VectorStoreService
from backend.core.config import settings
from backend.core.exceptions import AIAnalysisError

logger = logging.getLogger(__name__)


class RFPAnalysisAgent:
    """
    AI agent for deep analysis of RFP documents.

    Capabilities:
    - Full document analysis and field extraction
    - Domain classification
    - Relevance scoring against company profile
    - Semantic retrieval from ChromaDB for context
    """

    def __init__(self):
        self.vector_store = VectorStoreService()
        self.local_rag = LocalRAGRetriever()
        self._llm = None

    @property
    def llm(self):
        if self._llm is None:
            self._llm = get_llm(temperature=0.1)
        return self._llm

    async def analyze_opportunity(
        self,
        opportunity_id: UUID,
        document_text: Optional[str] = None,
        opportunity_metadata: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        Full analysis pipeline for a single opportunity.
        Uses RAG (Retrieval Augmented Generation) with ChromaDB.
        """
        start_time = time.time()
        metadata = opportunity_metadata or {}

        logger.info("Analyzing opportunity %s", opportunity_id)

        # Build document context from RAG or raw text
        document_content = await self._build_document_context(
            opportunity_id=str(opportunity_id),
            fallback_text=document_text,
            metadata=metadata,
        )

        if not document_content:
            raise AIAnalysisError(
                f"No document content available for opportunity {opportunity_id}",
                {"opportunity_id": str(opportunity_id)},
            )

        # Run full analysis
        analysis_result = await self._run_analysis_chain(document_content, metadata)

        # Run scoring if analysis succeeded
        scoring_result = {}
        if analysis_result:
            scoring_result = await self._run_scoring_chain(analysis_result, metadata)

        # Merge results
        full_result = {
            **analysis_result,
            **scoring_result,
            "model_name": settings.OLLAMA_MODEL,
            "analysis_duration_seconds": round(time.time() - start_time, 2),
        }

        logger.info(
            "Analysis complete — opportunity=%s score=%.1f recommendation=%s duration=%.1fs",
            opportunity_id,
            full_result.get("overall_relevance_score", 0),
            full_result.get("recommendation", "N/A"),
            full_result.get("analysis_duration_seconds", 0),
        )

        return full_result

    async def _build_document_context(
        self,
        opportunity_id: str,
        fallback_text: Optional[str],
        metadata: Dict,
        max_context_chars: int = 8000,
    ) -> str:
        """
        Build document context using semantic retrieval from vector store.
        Falls back to raw text if ChromaDB has no chunks.
        """
        # Build targeted queries for key sections
        queries = [
            "technical requirements specifications system architecture",
            "compliance security FedRAMP NIST CMMC requirements",
            "evaluation criteria award factors scoring",
            "deliverables milestones period of performance",
            "project overview background purpose scope",
        ]

        retrieved_chunks = []
        seen_content = set()

        # Local FAISS knowledge base retrieval (Phase 3 RAG integration).
        local_query = " ".join(
            [
                str(metadata.get("title") or ""),
                str(metadata.get("description") or ""),
                str(metadata.get("agency") or ""),
            ]
        ).strip() or str(fallback_text or "")[:600]
        local_rows = self.local_rag.retrieve(local_query, top_k=5)
        for row in local_rows:
            content = str(row.get("text") or "").strip()
            if not content:
                continue
            content_hash = hash(content[:120])
            if content_hash in seen_content:
                continue
            seen_content.add(content_hash)
            retrieved_chunks.append(
                "[LOCAL_RAG]"
                f"\nnotice_id={row.get('notice_id', '')}"
                f"\nsource={row.get('source', '')}"
                f"\nfile={row.get('file_name', '')}"
                f"\n{content}"
            )

        for query in queries:
            results = self.vector_store.similarity_search(
                query=query,
                n_results=3,
                opportunity_id=opportunity_id,
            )
            for result in results:
                content = result["content"]
                content_hash = hash(content[:100])
                if content_hash not in seen_content and len(content) > 50:
                    seen_content.add(content_hash)
                    retrieved_chunks.append(
                        f"[{result['metadata'].get('section_type', 'general').upper()}]\n{content}"
                    )

        if retrieved_chunks:
            context = "\n\n---\n\n".join(retrieved_chunks)
            # Truncate to max context
            if len(context) > max_context_chars:
                context = context[:max_context_chars] + "\n...[truncated]"
            return context

        # Fallback to raw text
        if fallback_text:
            return fallback_text[:max_context_chars]

        # Use metadata description
        desc = metadata.get("description", "")
        title = metadata.get("title", "")
        return f"Title: {title}\n\nDescription: {desc}"

    async def _run_analysis_chain(
        self, document_content: str, metadata: Dict
    ) -> Dict[str, Any]:
        """Run the main RFP analysis LLM chain."""
        try:
            chain = LLMChain(llm=self.llm, prompt=RFP_ANALYSIS_PROMPT)
            response = chain.run(
                document_content=document_content,
                company_name=settings.COMPANY_NAME,
                company_services=settings.COMPANY_SERVICES,
                company_clearances=settings.COMPANY_CLEARANCES,
            )
            return self._parse_json_response(response, "analysis")
        except Exception as e:
            logger.error("Analysis chain failed: %s", e)
            raise AIAnalysisError(f"LLM analysis failed: {str(e)}")

    async def _run_scoring_chain(
        self, analysis: Dict, metadata: Dict
    ) -> Dict[str, Any]:
        """Run the relevance scoring LLM chain."""
        try:
            chain = LLMChain(llm=self.llm, prompt=SCORING_PROMPT)

            deadline = metadata.get("submission_deadline")
            deadline_str = deadline.isoformat() if deadline else "Not specified"

            response = chain.run(
                company_services=settings.COMPANY_SERVICES,
                company_clearances=settings.COMPANY_CLEARANCES,
                title=metadata.get("title", analysis.get("agency", "Unknown")),
                agency=analysis.get("agency", metadata.get("agency", "Unknown")),
                contract_domain=analysis.get("contract_domain", "Other"),
                technical_requirements=json.dumps(
                    analysis.get("technical_requirements", [])[:5]
                ),
                compliance_standards=json.dumps(
                    analysis.get("compliance_standards", [])
                ),
                estimated_value=str(analysis.get("estimated_value", "Not specified")),
                submission_deadline=deadline_str,
                set_aside=analysis.get("set_aside", "None"),
                today_date=datetime.now().strftime("%Y-%m-%d"),
            )
            return self._parse_json_response(response, "scoring")
        except Exception as e:
            logger.warning("Scoring chain failed: %s — using defaults", e)
            return {
                "service_alignment_score": 5.0,
                "compliance_score": 5.0,
                "value_score": 5.0,
                "deadline_score": 5.0,
                "overall_relevance_score": 5.0,
                "recommendation": "REVIEW",
                "scoring_rationale": "Automated scoring unavailable.",
            }

    async def classify_domain(
        self,
        title: str,
        agency: str,
        description: str,
    ) -> Dict[str, Any]:
        """Fast domain classification for quick categorization."""
        try:
            chain = LLMChain(llm=self.llm, prompt=DOMAIN_CLASSIFICATION_PROMPT)
            response = chain.run(
                title=title,
                agency=agency,
                description=description[:1000],
            )
            return self._parse_json_response(response, "domain_classification")
        except Exception as e:
            logger.warning("Domain classification failed: %s", e)
            return {"domain": "Other", "confidence": 0.0, "reasoning": str(e)}

    def _parse_json_response(self, response: str, context: str) -> Dict[str, Any]:
        """
        Robustly parse JSON from LLM response.
        Handles markdown code blocks and partial JSON.
        """
        if not response:
            logger.warning("Empty LLM response for context=%s", context)
            return {}

        # Strip markdown code blocks
        text = response.strip()
        text = re.sub(r"```(?:json)?\s*", "", text)
        text = re.sub(r"```\s*$", "", text)
        text = text.strip()

        # Find JSON object boundaries
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            text = text[start:end]

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Try to fix common LLM JSON issues
            text = re.sub(r",\s*}", "}", text)
            text = re.sub(r",\s*]", "]", text)
            try:
                return json.loads(text)
            except json.JSONDecodeError as e:
                logger.error(
                    "Failed to parse JSON (%s): %s\nRaw: %s",
                    context, e, text[:500]
                )
                return {}
