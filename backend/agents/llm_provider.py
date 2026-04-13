"""
LLM provider factory — initializes Ollama LangChain integration.
Supports both Ollama and optional OpenAI fallback.
"""

import logging
from typing import Optional

from langchain_community.llms import Ollama
from langchain_community.embeddings import OllamaEmbeddings

from backend.core.config import settings

logger = logging.getLogger(__name__)

_llm_instance = None
_embedding_instance = None


def get_llm(
    temperature: Optional[float] = None,
    timeout: Optional[int] = None,
    max_tokens: Optional[int] = None,
) -> Ollama:
    """
    Get a configured Ollama LLM instance.
    Uses a module-level singleton per temperature setting.
    """
    global _llm_instance
    temp = temperature if temperature is not None else settings.OLLAMA_TEMPERATURE
    request_timeout = timeout if timeout is not None else settings.OLLAMA_TIMEOUT
    max_predict = max_tokens if max_tokens is not None else settings.OLLAMA_MAX_TOKENS

    if (
        _llm_instance is None
        or _llm_instance.temperature != temp
        or getattr(_llm_instance, "timeout", None) != request_timeout
        or getattr(_llm_instance, "num_predict", None) != max_predict
    ):
        logger.info(
            "Initializing Ollama LLM — model=%s url=%s temperature=%.2f timeout=%s max_tokens=%s",
            settings.OLLAMA_MODEL,
            settings.OLLAMA_BASE_URL,
            temp,
            request_timeout,
            max_predict,
        )
        _llm_instance = Ollama(
            model=settings.OLLAMA_MODEL,
            base_url=settings.OLLAMA_BASE_URL,
            temperature=temp,
            num_predict=max_predict,
            timeout=request_timeout,
            verbose=settings.DEBUG,
        )

    return _llm_instance


def get_embeddings() -> OllamaEmbeddings:
    """Get a configured Ollama Embeddings instance."""
    global _embedding_instance
    if _embedding_instance is None:
        logger.info(
            "Initializing Ollama Embeddings — model=%s",
            settings.OLLAMA_EMBED_MODEL,
        )
        _embedding_instance = OllamaEmbeddings(
            model=settings.OLLAMA_EMBED_MODEL,
            base_url=settings.OLLAMA_BASE_URL,
        )
    return _embedding_instance


def check_ollama_health() -> dict:
    """Check if Ollama is reachable and the model is available."""
    import httpx

    try:
        resp = httpx.get(f"{settings.OLLAMA_BASE_URL}/api/tags", timeout=10)
        if resp.status_code == 200:
            models = [m["name"] for m in resp.json().get("models", [])]
            has_llm = any(settings.OLLAMA_MODEL in m for m in models)
            has_embed = any(settings.OLLAMA_EMBED_MODEL in m for m in models)
            return {
                "status": "healthy",
                "models_available": models,
                "llm_model_ready": has_llm,
                "embed_model_ready": has_embed,
                "url": settings.OLLAMA_BASE_URL,
            }
        return {"status": "error", "http_status": resp.status_code}
    except Exception as e:
        return {"status": "unreachable", "error": str(e)}
