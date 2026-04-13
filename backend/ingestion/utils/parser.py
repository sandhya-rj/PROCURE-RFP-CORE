from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urljoin, urlparse

from backend.ingestion.models.rfp_raw import RfpRaw

URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
HREF_RE = re.compile(r"href=[\"'](https?://[^\"']+)[\"']", re.IGNORECASE)
HREF_ANY_RE = re.compile(r"href=[\"']([^\"']+)[\"']", re.IGNORECASE)
SRC_ANY_RE = re.compile(r"src=[\"']([^\"']+)[\"']", re.IGNORECASE)
WWW_RE = re.compile(r"\b(?:www\.)[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s\"'<>)]*)?", re.IGNORECASE)
SAM_BARE_RE = re.compile(r"\b(?:beta\.)?sam\.gov(?:/[^\s\"'<>)]*)?", re.IGNORECASE)
RELATIVE_FILE_RE = re.compile(r"/(?:[a-z0-9_\-./]+\.(?:pdf|docx?|xlsx?|zip|txt|rtf))(?:\?[^\s\"'<>)]*)?", re.IGNORECASE)
DATE_FALLBACK_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{4}\b|\b[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4}\b")
DEADLINE_TEXT_RE = re.compile(
    r"(?:response\s*(?:deadline|due\s*date)|proposal\s*due\s*date|closing\s*date|due\s*date|offers?\s*due)"
    r"[^\n\r:.]{0,40}(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})",
    re.IGNORECASE,
)


def _first_text(item: Dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _first_nested_text(item: Dict[str, Any], paths: tuple[tuple[str, ...], ...]) -> str:
    for path in paths:
        cursor: Any = item
        valid = True
        for key in path:
            if not isinstance(cursor, dict) or key not in cursor:
                valid = False
                break
            cursor = cursor[key]
        if valid and isinstance(cursor, str) and cursor.strip():
            return cursor.strip()
    return ""


def parse_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)

    text = str(value).strip()
    if not text:
        return None

    for fmt in (
        "%Y-%m-%d",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
        "%m/%d/%Y",
        "%b %d, %Y",
        "%B %d, %Y",
    ):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue

    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    # Fallback for values that include extra text or timezone abbreviations.
    match = DATE_FALLBACK_RE.search(text)
    if match:
        return parse_datetime(match.group(0))

    return None


def _collect_links(value: Any, links: List[str]) -> None:
    if isinstance(value, str):
        links.extend(HREF_RE.findall(value))
        links.extend(HREF_ANY_RE.findall(value))
        links.extend(SRC_ANY_RE.findall(value))
        links.extend(URL_RE.findall(value))
        links.extend(WWW_RE.findall(value))
        links.extend(SAM_BARE_RE.findall(value))
        links.extend(RELATIVE_FILE_RE.findall(value))
        return
    if isinstance(value, list):
        for row in value:
            _collect_links(row, links)
        return
    if isinstance(value, dict):
        for key, nested in value.items():
            key_lower = str(key).lower()
            if key_lower in {
                "url",
                "href",
                "link",
                "downloadurl",
                "download_url",
                "documenturl",
                "document_url",
                "attachmenturl",
                "attachment_url",
                "uilink",
            }:
                if isinstance(nested, str):
                    links.append(nested)
                else:
                    _collect_links(nested, links)
            elif key_lower in {
                "resources",
                "resourcelinks",
                "links",
                "attachments",
                "documents",
                "documentlinks",
                "document_urls",
                "additionalinfourl",
                "additionalinfolink",
            }:
                _collect_links(nested, links)
            else:
                _collect_links(nested, links)


def _normalize_link(link: str, *, base_url: str) -> str:
    clean = (link or "").strip().strip("'\"()[]{}.,;")
    if not clean:
        return ""

    lower = clean.lower()
    if lower.startswith("javascript:") or lower.startswith("mailto:") or lower.startswith("tel:"):
        return ""

    if clean.startswith("//"):
        clean = f"https:{clean}"
    elif clean.startswith("www."):
        clean = f"https://{clean}"
    elif lower.startswith("sam.gov") or lower.startswith("beta.sam.gov"):
        clean = f"https://{clean}"
    elif clean.startswith("/"):
        clean = urljoin(base_url or "https://sam.gov", clean)
    elif not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", clean):
        clean = urljoin(base_url or "https://sam.gov", clean)

    parsed = urlparse(clean)
    if not parsed.scheme or not parsed.netloc:
        return ""

    return clean


def _is_probable_document_link(url: str) -> bool:
    low = url.lower()

    # Reject obvious static assets and scripts.
    blocked_suffixes = (
        ".css",
        ".js",
        ".mjs",
        ".map",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".otf",
        ".mp4",
        ".webm",
    )
    if any(low.endswith(ext) for ext in blocked_suffixes):
        return False

    # Prefer direct document/file extensions and file-oriented signals.
    preferred_suffixes = (
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".csv",
        ".zip",
        ".rtf",
        ".txt",
        ".xml",
    )
    if any(ext in low for ext in preferred_suffixes):
        return True

    file_signals = (
        "attachment",
        "attachments",
        "download",
        "document",
        "documents",
        "resource",
        "solicitation",
        "notice",
        "api/prod/sgs",
        "api/prod/opps",
        "file=",
        "filename=",
    )
    if any(signal in low for signal in file_signals):
        return True

    return False


def extract_document_links(item: Dict[str, Any], *, base_url: str = "") -> List[str]:
    links: List[str] = []
    _collect_links(item, links)

    # Keep HTTP(S) links and dedupe while preserving order.
    deduped: List[str] = []
    seen = set()
    for link in links:
        clean = _normalize_link(link, base_url=base_url)
        if not clean:
            continue
        low = clean.lower()
        if not low.startswith("http"):
            continue
        if not _is_probable_document_link(clean):
            continue
        if clean in seen:
            continue
        seen.add(clean)
        deduped.append(clean)
    return deduped


def _deadline_from_description(text: str) -> Optional[datetime]:
    if not text:
        return None
    match = DEADLINE_TEXT_RE.search(text)
    if not match:
        return None
    return parse_datetime(match.group(1))


def parse_deadline_from_text(text: str) -> Optional[datetime]:
    return _deadline_from_description(text)


def parse_sam_item(item: Dict[str, Any]) -> Optional[RfpRaw]:
    opportunity_id = str(
        item.get("noticeId")
        or item.get("opportunityId")
        or item.get("solicitationNumber")
        or ""
    ).strip()
    title = str(item.get("title") or item.get("opportunityTitle") or "").strip()
    agency = str(
        item.get("fullParentPathName")
        or item.get("organizationName")
        or item.get("department")
        or ""
    ).strip()
    source_url = str(item.get("uiLink") or item.get("sourceUrl") or item.get("url") or "").strip()

    if not opportunity_id or not title or not agency or not source_url:
        return None

    raw = RfpRaw(
        opportunity_id=opportunity_id,
        title=title,
        agency=agency,
        posted_date=parse_datetime(item.get("postedDate") or item.get("publishDate")),
        response_deadline=parse_datetime(item.get("responseDeadLine") or item.get("archiveDate")),
        source_url=source_url,
        document_links=extract_document_links(item),
        raw_payload=item,
    )

    try:
        raw.validate()
        return raw
    except ValueError:
        return None


def parse_sam_page(payload: Dict[str, Any]) -> List[RfpRaw]:
    candidates: Iterable[Any] = (
        payload.get("opportunitiesData")
        or payload.get("data")
        or payload.get("results")
        or []
    )

    rows: List[RfpRaw] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        parsed = parse_sam_item(item)
        if parsed is not None:
            rows.append(parsed)
    return rows


def parse_sgs_item(item: Dict[str, Any]) -> Optional[RfpRaw]:
    opportunity_id = _first_text(
        item,
        (
            "opportunity_id",
            "opportunityId",
            "noticeId",
            "id",
            "_id",
            "solicitationNumber",
        ),
    ) or _first_nested_text(
        item,
        (
            ("opportunity", "id"),
            ("entity", "id"),
            ("_source", "noticeId"),
            ("_source", "opportunityId"),
        ),
    )

    title = _first_text(
        item,
        (
            "title",
            "opportunityTitle",
            "solicitationTitle",
            "name",
        ),
    ) or _first_nested_text(
        item,
        (
            ("opportunity", "title"),
            ("entity", "title"),
            ("_source", "title"),
        ),
    )

    agency = _first_text(
        item,
        (
            "agency",
            "department",
            "organizationName",
            "fullParentPathName",
            "office",
        ),
    ) or _first_nested_text(
        item,
        (
            ("organization", "name"),
            ("agency", "name"),
            ("_source", "department"),
            ("_source", "fullParentPathName"),
        ),
    )
    if not agency:
        hierarchy = item.get("organizationHierarchy")
        if isinstance(hierarchy, list):
            names = [str(row.get("name", "")).strip() for row in hierarchy if isinstance(row, dict)]
            names = [name for name in names if name]
            if names:
                agency = " / ".join(names)

    detail_url = _first_text(
        item,
        (
            "detail_url",
            "detailUrl",
            "uiLink",
            "url",
            "sourceUrl",
        ),
    ) or _first_nested_text(
        item,
        (
            ("_source", "uiLink"),
            ("_source", "url"),
            ("links", "detail"),
        ),
    )

    source_url = urljoin("https://sam.gov", detail_url) if detail_url else ""
    if not source_url and opportunity_id:
        source_url = f"https://sam.gov/opp/{opportunity_id}/view"

    if not opportunity_id or not title or not agency or not source_url:
        return None

    description = _first_text(item, ("description", "summary", "snippet")) or _first_nested_text(
        item,
        (
            ("_source", "description"),
            ("opportunity", "description"),
            ("entity", "description"),
        ),
    )
    if not description:
        descriptions = item.get("descriptions")
        if isinstance(descriptions, list):
            for row in descriptions:
                if isinstance(row, dict):
                    content = row.get("content")
                    if isinstance(content, str) and content.strip():
                        description = content.strip()
                        break

    row = RfpRaw(
        opportunity_id=opportunity_id,
        title=title,
        agency=agency,
        posted_date=parse_datetime(
            _first_text(item, ("posted_date", "postedDate", "publishDate", "publishedDate", "modifiedDate"))
            or _first_nested_text(item, (("_source", "postedDate"), ("_source", "modifiedDate")))
        ),
        response_deadline=parse_datetime(
            _first_text(
                item,
                (
                    "response_deadline",
                    "responseDeadLine",
                    "responseDeadline",
                    "responseDate",
                    "offerDueDate",
                    "proposalDueDate",
                    "archiveDate",
                    "dueDate",
                ),
            )
            or _first_nested_text(
                item,
                (
                    ("_source", "responseDeadLine"),
                    ("_source", "responseDeadline"),
                    ("_source", "responseDate"),
                    ("_source", "offerDueDate"),
                    ("_source", "proposalDueDate"),
                    ("_source", "archiveDate"),
                    ("dates", "responseDeadline"),
                    ("dates", "dueDate"),
                ),
            )
        )
        or _deadline_from_description(description),
        source_url=source_url,
        description=description,
        notice_type=_first_text(item, ("type", "noticeType", "notice_type", "solicitationType"))
        or _first_nested_text(item, (("_source", "noticeType"), ("classification", "type"))),
        document_links=extract_document_links(item, base_url=source_url),
        raw_payload=item,
    )

    try:
        row.validate()
        return row
    except ValueError:
        return None


def parse_sgs_page(payload: Dict[str, Any]) -> List[RfpRaw]:
    embedded = payload.get("_embedded")
    candidates: Iterable[Any] = (
        (embedded.get("results") if isinstance(embedded, dict) else None)
        or payload.get("results")
        or payload.get("data")
        or payload.get("items")
        or payload.get("opportunities")
        or []
    )

    rows: List[RfpRaw] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        parsed = parse_sgs_item(item)
        if parsed is not None:
            rows.append(parsed)
    return rows
