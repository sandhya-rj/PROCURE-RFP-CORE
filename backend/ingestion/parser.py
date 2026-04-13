"""Parsing helpers for SAM.gov opportunity extraction."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlparse


NOTICE_ID_RE = re.compile(r"/opp/([^/]+)/view", re.IGNORECASE)
EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b")
DEADLINE_LABEL_RE = re.compile(
    r"(?:(?:response|offer|proposal|quote)\s*(?:deadline|due\s*date|date)|(?:date\s*offers\s*due))\s*[:\-]?\s*(.{0,80})",
    re.IGNORECASE,
)
DATE_VALUE_RE = re.compile(
    r"(?:\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},\s+\d{4}(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM)?)?)|"
    r"(?:\b\d{1,2}/\d{1,2}/\d{2,4}(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM)?)?)",
    re.IGNORECASE,
)
NOTICE_TYPE_RE = re.compile(r"notice\s*type\s*[:\-]?\s*(.+)$", re.IGNORECASE)
PUBLISHED_DATE_RE = re.compile(r"(?:published|posted)\s*date\s*[:\-]?\s*(.+)$", re.IGNORECASE)
CURRENT_RESPONSE_DATE_RE = re.compile(r"current\s*response\s*date\s*[:\-]?\s*(.+)$", re.IGNORECASE)
FORBIDDEN_VALUE_RE = re.compile(r"\b(demo|mock|test)\b", re.IGNORECASE)


def normalize_url(raw_url: str) -> str:
    if not raw_url:
        return ""
    return urljoin("https://sam.gov", raw_url.strip())


def extract_notice_id(source_url: str) -> Optional[str]:
    if not source_url:
        return None
    match = NOTICE_ID_RE.search(source_url)
    if match:
        return match.group(1).strip()
    return None


def parse_agency(card_text: str) -> str:
    lines = [line.strip() for line in card_text.splitlines() if line and line.strip()]
    agency_keywords = ("department", "agency", "administration", "office", "bureau", "command")
    for line in lines:
        lowered = line.lower()
        if any(keyword in lowered for keyword in agency_keywords):
            if len(line) > 2 and len(line) < 180:
                return line
    return ""


def parse_title_from_block(card_text: str) -> str:
    lines = [line.strip() for line in card_text.splitlines() if line and line.strip()]
    if not lines:
        return ""

    for idx, line in enumerate(lines):
        low = line.lower()
        if low.startswith("notice id"):
            if idx > 0:
                candidate = lines[idx - 1]
                if len(candidate) > 3 and len(candidate) < 240:
                    return candidate

    skip_prefixes = (
        "department/ind.agency",
        "subtier",
        "office",
        "current response date",
        "notice type",
        "updated date",
        "published date",
        "contract opportunities",
    )
    for line in lines:
        lowered = line.lower()
        if any(lowered.startswith(prefix) for prefix in skip_prefixes):
            continue
        if "notice id" in lowered:
            continue
        if len(line) < 4:
            continue
        return line[:240]

    return ""


def extract_description(detail_text: str) -> str:
    if not detail_text:
        return ""

    lines = [line.strip() for line in detail_text.splitlines() if line and line.strip()]
    skip_markers = (
        "home",
        "search",
        "saved",
        "watchlist",
        "entity",
        "assistance listings",
        "help",
        "opportunity details",
    )

    for line in lines:
        lowered = line.lower()
        if len(line) < 80:
            continue
        if any(marker == lowered or lowered.startswith(marker + " ") for marker in skip_markers):
            continue
        return line[:4000]

    joined = " ".join(lines)
    return joined[:4000]


def extract_deadline(detail_text: str) -> str:
    if not detail_text:
        return ""

    label_match = DEADLINE_LABEL_RE.search(detail_text)
    if label_match:
        value_match = DATE_VALUE_RE.search(label_match.group(1))
        if value_match:
            return value_match.group(0).strip()

    line_window = []
    for line in detail_text.splitlines():
        line = line.strip()
        if not line:
            continue
        line_window.append(line)

    for idx, line in enumerate(line_window):
        lower = line.lower()
        if "deadline" in lower or "due" in lower or "offers due" in lower:
            inline = DATE_VALUE_RE.search(line)
            if inline:
                return inline.group(0).strip()
            if idx + 1 < len(line_window):
                next_match = DATE_VALUE_RE.search(line_window[idx + 1])
                if next_match:
                    return next_match.group(0).strip()

    return ""


def extract_contact(detail_text: str) -> Dict[str, str]:
    if not detail_text:
        return {"name": "", "email": "", "phone": ""}

    email_match = EMAIL_RE.search(detail_text)
    phone_match = PHONE_RE.search(detail_text)

    name = ""
    for line in detail_text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        lower = clean.lower()
        if "contracting officer" in lower or "point of contact" in lower or "primary poc" in lower:
            parts = re.split(r":|-", clean, maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                name = parts[1].strip()[:120]
                break

    return {
        "name": name,
        "email": email_match.group(0).strip() if email_match else "",
        "phone": phone_match.group(0).strip() if phone_match else "",
    }


def valid_structured_opportunity(item: Dict[str, Any]) -> bool:
    opportunity_id = str(item.get("opportunity_id") or "").strip()
    title = str(item.get("title") or "").strip()
    agency = str(item.get("agency") or "").strip()
    source_url = str(item.get("source_url") or "").strip()

    if not opportunity_id or not title or not agency or not source_url:
        return False
    if item.get("source") != "sam.gov":
        return False
    if not is_valid_url(source_url):
        return False
    if (
        FORBIDDEN_VALUE_RE.search(opportunity_id)
        or FORBIDDEN_VALUE_RE.search(title)
        or FORBIDDEN_VALUE_RE.search(agency)
        or FORBIDDEN_VALUE_RE.search(source_url)
    ):
        return False
    return True


def parse_deadline_to_iso(deadline_text: str) -> Optional[datetime]:
    if not deadline_text:
        return None

    raw = deadline_text.strip()
    formats = (
        "%b %d, %Y",
        "%B %d, %Y",
        "%m/%d/%Y",
        "%m/%d/%y",
        "%b %d, %Y %I:%M %p",
        "%B %d, %Y %I:%M %p",
        "%m/%d/%Y %I:%M %p",
    )

    for fmt in formats:
        try:
            parsed = datetime.strptime(raw, fmt)
            return parsed
        except ValueError:
            continue
    return None


def parse_published_date_to_iso(value: str) -> Optional[datetime]:
    return parse_deadline_to_iso(value)


def parse_notice_type(card_text: str) -> str:
    if not card_text:
        return ""
    for line in card_text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        match = NOTICE_TYPE_RE.search(clean)
        if match:
            return match.group(1).strip()[:120]
    return ""


def parse_posted_date(card_text: str) -> str:
    if not card_text:
        return ""
    lines = [line.strip() for line in card_text.splitlines() if line and line.strip()]
    for idx, line in enumerate(lines):
        match = PUBLISHED_DATE_RE.search(line)
        if match:
            return match.group(1).strip()
        if line.lower().startswith(("published date", "posted date")) and idx + 1 < len(lines):
            return lines[idx + 1].strip()
    return ""


def parse_response_deadline(card_text: str) -> str:
    if not card_text:
        return ""
    lines = [line.strip() for line in card_text.splitlines() if line and line.strip()]
    for idx, line in enumerate(lines):
        match = CURRENT_RESPONSE_DATE_RE.search(line)
        if match:
            return match.group(1).strip()
        if line.lower().startswith("current response date") and idx + 1 < len(lines):
            return lines[idx + 1].strip()
    return ""


def is_valid_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return bool(parsed.scheme in {"http", "https"} and parsed.netloc)


def contains_forbidden_tokens(value: str) -> bool:
    return bool(FORBIDDEN_VALUE_RE.search(value or ""))
