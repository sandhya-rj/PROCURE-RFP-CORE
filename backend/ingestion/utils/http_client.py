from __future__ import annotations

import logging
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

from backend.ingestion.utils.retry import with_retries

logger = logging.getLogger(__name__)

DOWNLOADABLE_CONTENT_MARKERS = (
    "application/pdf",
    "application/msword",
    "application/vnd",
    "application/octet-stream",
)


def _normalize_download_url(url: str) -> str:
    clean = (url or "").strip()
    if not clean:
        return clean
    if clean.startswith("//"):
        clean = f"https:{clean}"
    if clean.startswith("www."):
        clean = f"https://{clean}"

    parsed = urlparse(clean)
    if not parsed.scheme:
        parsed = urlparse(f"https://{clean}")

    netloc = parsed.netloc.lower()
    if netloc in {"fbo.gov", "www.fbo.gov"}:
        parsed = parsed._replace(scheme="https", netloc="fbohome.sam.gov")

    normalized = urlunparse(parsed)
    return normalized


class HttpClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 30.0,
        user_agent: str = "GovProcure-Ingestion/1.0",
    ) -> None:
        self._timeout = httpx.Timeout(timeout_seconds)
        self._headers = {"User-Agent": user_agent}
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> "HttpClient":
        self._client = httpx.AsyncClient(timeout=self._timeout, headers=self._headers, follow_redirects=True)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        if self._client:
            await self._client.aclose()
            self._client = None

    async def get_json(self, url: str, *, params: Optional[Dict[str, Any]] = None, max_attempts: int = 3) -> Dict[str, Any]:
        async def _run() -> Dict[str, Any]:
            if not self._client:
                raise RuntimeError("HttpClient is not started")
            resp = await self._client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object response")
            return data

        return await with_retries(_run, max_attempts=max_attempts)

    async def get_text(self, url: str, *, params: Optional[Dict[str, Any]] = None, max_attempts: int = 3) -> str:
        async def _run() -> str:
            if not self._client:
                raise RuntimeError("HttpClient is not started")
            resp = await self._client.get(url, params=params)
            resp.raise_for_status()
            return resp.text

        return await with_retries(_run, max_attempts=max_attempts)

    async def _request_with_redirect_limit(
        self,
        method: str,
        url: str,
        *,
        max_redirects: int,
        timeout_seconds: float,
        stream: bool = False,
    ) -> tuple[httpx.Response, str]:
        if not self._client:
            raise RuntimeError("HttpClient is not started")

        current = _normalize_download_url(url)
        redirects = 0

        while True:
            timeout = httpx.Timeout(timeout_seconds)
            if stream:
                request = self._client.build_request(method, current)
                response = await self._client.send(request, follow_redirects=False, stream=True, timeout=timeout)
            else:
                response = await self._client.request(method, current, follow_redirects=False, timeout=timeout)

            if 300 <= response.status_code < 400:
                location = response.headers.get("location")
                if not location or redirects >= max_redirects:
                    if stream:
                        await response.aclose()
                    raise ValueError(f"Redirect limit exceeded for {current} status={response.status_code}")
                next_url = urljoin(current, location)
                if stream:
                    await response.aclose()
                current = _normalize_download_url(next_url)
                redirects += 1
                continue

            return response, current

    async def validate_download_candidate(
        self,
        url: str,
        *,
        max_redirects: int = 1,
        timeout_seconds: float = 8.0,
    ) -> tuple[bool, str]:
        normalized = _normalize_download_url(url)
        if not normalized:
            return False, ""

        # Step 1: HEAD-based validation.
        try:
            head_resp, final_url = await self._request_with_redirect_limit(
                "HEAD",
                normalized,
                max_redirects=max_redirects,
                timeout_seconds=timeout_seconds,
            )
            if head_resp.status_code >= 400:
                return False, ""
            content_type = str(head_resp.headers.get("content-type", "") or "").lower()
            if any(marker in content_type for marker in DOWNLOADABLE_CONTENT_MARKERS):
                return True, final_url
            if "text/html" not in content_type:
                disposition = str(head_resp.headers.get("content-disposition", "") or "").lower()
                if "attachment" in disposition or "filename=" in disposition:
                    return True, final_url
        except Exception:
            pass

        # Step 2: fallback streamed GET header inspection.
        try:
            get_resp, final_url = await self._request_with_redirect_limit(
                "GET",
                normalized,
                max_redirects=max_redirects,
                timeout_seconds=timeout_seconds,
                stream=True,
            )
            try:
                if get_resp.status_code >= 400:
                    return False, ""
                content_type = str(get_resp.headers.get("content-type", "") or "").lower()
                disposition = str(get_resp.headers.get("content-disposition", "") or "").lower()
                if any(marker in content_type for marker in DOWNLOADABLE_CONTENT_MARKERS):
                    return True, final_url
                if "attachment" in disposition or "filename=" in disposition:
                    return True, final_url
                return False, ""
            finally:
                await get_resp.aclose()
        except Exception:
            return False, ""

    async def probe_file_headers(self, url: str, *, max_attempts: int = 2) -> Dict[str, str]:
        async def _run() -> Dict[str, str]:
            if not self._client:
                raise RuntimeError("HttpClient is not started")
            normalized_url = _normalize_download_url(url)
            resp = await self._client.head(normalized_url, follow_redirects=False)
            if 300 <= resp.status_code < 400:
                raise ValueError(f"Redirect response skipped for {normalized_url} status={resp.status_code}")
            if resp.status_code >= 400:
                resp.raise_for_status()
            return {
                "content_type": str(resp.headers.get("content-type", "") or "").lower(),
                "content_disposition": str(resp.headers.get("content-disposition", "") or "").lower(),
            }

        return await with_retries(_run, max_attempts=max_attempts)

    async def download_bytes(self, url: str, *, max_attempts: int = 3) -> bytes:
        async def _run() -> bytes:
            if not self._client:
                raise RuntimeError("HttpClient is not started")
            normalized_url = _normalize_download_url(url)
            resp, final_url = await self._request_with_redirect_limit(
                "GET",
                normalized_url,
                max_redirects=1,
                timeout_seconds=10.0,
            )
            if resp.status_code >= 400:
                resp.raise_for_status()
            if not resp.content:
                raise ValueError(f"Empty response body for {final_url}")
            return bytes(resp.content)

        return await with_retries(_run, max_attempts=max_attempts)
