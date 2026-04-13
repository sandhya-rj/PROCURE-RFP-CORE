from __future__ import annotations

import re
from typing import Any, Dict, List
from urllib.parse import urljoin

from backend.ingestion.models.rfp_raw import RfpRaw
from backend.ingestion.utils.http_client import HttpClient
from backend.ingestion.utils.parser import extract_document_links, parse_datetime, parse_deadline_from_text


DETAIL_ENDPOINTS = (
    "https://sam.gov/api/prod/opps/v2/opportunities/{id}",
    "https://sam.gov/api/prod/sgs/v1/search?index=opp&mode=search&q=noticeId:{id}",
    "https://sam.gov/api/prod/sgs/v1/search?index=opp&mode=search&q=_id:{id}",
)

URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
HREF_ANY_RE = re.compile(r"href=[\"']([^\"']+)[\"']", re.IGNORECASE)
INTERESTING_KEYS = ("link", "url", "attachment", "document", "resource", "file")


def _merge_links(existing: List[str], discovered: List[str]) -> List[str]:
    merged: List[str] = []
    seen = set()
    for link in list(existing) + list(discovered):
        clean = (link or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        merged.append(clean)
    return merged


def _extract_description(payload: Dict[str, Any]) -> str:
    for key in ("description", "fullDescription", "content", "summary", "details"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    descriptions = payload.get("descriptions")
    if isinstance(descriptions, list):
        for row in descriptions:
            if isinstance(row, dict):
                text = row.get("content")
                if isinstance(text, str) and text.strip():
                    return text.strip()

    description_rows = payload.get("description")
    if isinstance(description_rows, list):
        for row in description_rows:
            if isinstance(row, dict):
                body = row.get("body")
                if isinstance(body, str) and body.strip():
                    return body.strip()
    return ""


def _extract_deadline(payload: Dict[str, Any], description_text: str) -> Any:
    for key in (
        "responseDeadLine",
        "responseDeadline",
        "responseDate",
        "dueDate",
        "closingDate",
        "archiveDate",
    ):
        parsed = parse_datetime(payload.get(key))
        if parsed is not None:
            return parsed

    nested_candidates = (
        payload.get("data2", {}),
        payload.get("additionalInfo", {}),
    )
    for nested in nested_candidates:
        if isinstance(nested, dict):
            solicitation = nested.get("solicitation")
            if isinstance(solicitation, dict):
                deadlines = solicitation.get("deadlines")
                if isinstance(deadlines, dict):
                    for key in ("response", "dueDate", "closingDate"):
                        parsed = parse_datetime(deadlines.get(key))
                        if parsed is not None:
                            return parsed

    parsed_text = parse_deadline_from_text(description_text)
    if parsed_text is not None:
        return parsed_text
    return None


def _extract_urls_from_text(text: str, base_url: str) -> List[str]:
    found: List[str] = []
    if not text:
        return found
    found.extend(URL_RE.findall(text))
    found.extend(HREF_ANY_RE.findall(text))
    normalized: List[str] = []
    for value in found:
        candidate = (value or "").strip()
        if not candidate:
            continue
        if candidate.startswith("//"):
            candidate = f"https:{candidate}"
        elif candidate.startswith("/"):
            candidate = urljoin(base_url or "https://sam.gov", candidate)
        normalized.append(candidate)
    return normalized


def _deep_collect_urls(value: Any, base_url: str, out: List[str]) -> None:
    if isinstance(value, str):
        out.extend(_extract_urls_from_text(value, base_url))
        return
    if isinstance(value, list):
        for row in value:
            _deep_collect_urls(row, base_url, out)
        return
    if isinstance(value, dict):
        for key, nested in value.items():
            key_lower = str(key).lower()
            if any(marker in key_lower for marker in INTERESTING_KEYS):
                if isinstance(nested, str):
                    out.append(nested)
                else:
                    _deep_collect_urls(nested, base_url, out)
            _deep_collect_urls(nested, base_url, out)


def _strip_html(html: str) -> str:
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<style\b[^>]*>.*?</style>", " ", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


async def enrich_from_detail_sources(http_client: HttpClient, rfp: RfpRaw) -> RfpRaw:
    discovered_links: List[str] = []
    descriptions: List[str] = []
    discovered_deadline = None
    detail_payloads: Dict[str, Any] = {}

    # 1) JSON detail endpoints
    for template in DETAIL_ENDPOINTS:
        url = template.format(id=rfp.opportunity_id)
        try:
            payload = await http_client.get_json(url, max_attempts=2)
        except Exception:
            continue

        detail_payloads[url] = payload

        deep_links: List[str] = []
        _deep_collect_urls(payload, rfp.source_url, deep_links)
        discovered_links.extend(deep_links)
        discovered_links.extend(extract_document_links(payload, base_url=rfp.source_url))
        desc = _extract_description(payload)
        if desc:
            descriptions.append(desc)
            discovered_links.extend(_extract_urls_from_text(desc, rfp.source_url))
        if discovered_deadline is None:
            discovered_deadline = _extract_deadline(payload, desc)

    # 2) Opportunity detail page HTML
    html_text = ""
    try:
        html_text = await http_client.get_text(rfp.source_url, max_attempts=2)
    except Exception:
        html_text = ""

    if html_text:
        discovered_links.extend(extract_document_links({"html": html_text}, base_url=rfp.source_url))
        discovered_links.extend(_extract_urls_from_text(html_text, rfp.source_url))
        descriptions.append(_strip_html(html_text))
        if discovered_deadline is None:
            discovered_deadline = parse_deadline_from_text(_strip_html(html_text))

    rfp.document_links = _merge_links(rfp.document_links, discovered_links)

    if descriptions:
        best = max((d.strip() for d in descriptions if d and d.strip()), key=len, default="")
        if best and len(best) > len((rfp.description or "").strip()):
            rfp.description = best

    if rfp.response_deadline is None and discovered_deadline is not None:
        rfp.response_deadline = discovered_deadline

    if isinstance(rfp.raw_payload, dict):
        rfp.raw_payload.setdefault("phase4_detail_payloads", {}).update(detail_payloads)

    return rfp
