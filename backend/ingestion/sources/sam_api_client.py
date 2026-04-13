from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any, Dict

import requests

logger = logging.getLogger(__name__)


class SamApiClient:
    BASE_URL = "https://sam.gov/api/prod/sgs/v1/search"

    def __init__(self, *, timeout_seconds: float = 30.0, max_attempts: int = 3) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max_attempts
        self.headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/hal+json",
            "Referer": "https://sam.gov/search/?index=opp",
            "Origin": "https://sam.gov",
        }

    def fetch_page(self, *, query: str, offset: int, size: int, query_params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        page_number = max(1, (offset // max(1, size)) + 1)
        params = {
            "index": "opp",
            "mode": "search",
            "sort": "-modifiedDate",
            "size": size,
            "page": page_number,
            "q": query,
        }
        if query_params:
            params.update(query_params)
            params["size"] = size
            params["page"] = page_number
            params["q"] = query_params.get("q", query)

        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            start_time = time.perf_counter()
            try:
                resp = requests.get(
                    self.BASE_URL,
                    headers=self.headers,
                    params=params,
                    timeout=self.timeout_seconds,
                )
                duration_ms = int((time.perf_counter() - start_time) * 1000)
                logger.info(
                    "sam_api_client.request_success endpoint=%s status_code=%s attempt=%s offset=%s size=%s duration_ms=%s",
                    self.BASE_URL,
                    resp.status_code,
                    attempt,
                    offset,
                    size,
                    duration_ms,
                )
                resp.raise_for_status()
                payload = resp.json()
                if not isinstance(payload, dict):
                    raise ValueError("SAM SGS response is not a JSON object")
                time.sleep(random.uniform(0.2, 0.5))
                return payload
            except Exception as exc:  # noqa: BLE001
                duration_ms = int((time.perf_counter() - start_time) * 1000)
                logger.warning(
                    "sam_api_client.request_failed endpoint=%s attempt=%s offset=%s size=%s duration_ms=%s error=%s",
                    self.BASE_URL,
                    attempt,
                    offset,
                    size,
                    duration_ms,
                    str(exc),
                )
                last_error = exc
                if attempt < self.max_attempts:
                    time.sleep(0.5 * attempt)

        if last_error is None:
            raise RuntimeError("SAM SGS request failed without exception details")
        raise last_error

    async def fetch_page_async(
        self,
        *,
        query: str,
        offset: int,
        size: int,
        query_params: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return await asyncio.to_thread(
            self.fetch_page,
            query=query,
            offset=offset,
            size=size,
            query_params=query_params,
        )
