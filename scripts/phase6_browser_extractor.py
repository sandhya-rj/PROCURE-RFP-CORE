#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import httpx
from playwright.async_api import BrowserContext, Page, Request, Response, async_playwright
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import RFP_DATA_PATH

SEARCH_PAGE_URL = "https://sam.gov/search/?index=opp&keywords=a"
DEFAULT_PROFILE_DIR = ROOT / "browser_data" / "sam_session"
OUTPUT_ROOT = Path(RFP_DATA_PATH)
PROGRESS_PATH = OUTPUT_ROOT / "progress.json"
TEMPLATE_PATH = ROOT / "data" / "sam_request_template.json"
EXTRACTION_LOG_PATH = ROOT / "logs" / "extraction.log"
NETWORK_DUMP_PATH = ROOT / "logs" / "network_dump.log"
MASTER_CSV_PATH = OUTPUT_ROOT / "rfp_master.csv"
MASTER_JSON_PATH = OUTPUT_ROOT / "rfp_master.json"
SAM_API_KEY = "O4kzViWGVYNumPqhAzUhYGiZZZwW3RKUEYJOI6ii"

REQUEST_TIMEOUT_MS = 45000
DETAIL_SEMAPHORE = 5
MAX_RETRIES = 3
REFRESH_EVERY_REQUESTS = 200
NO_GROWTH_SECONDS = 300
FOLDER_CHECK_INTERVAL_SECONDS = 60
DEBUG_ALL_REQUESTS = os.getenv("SAM_DEBUG_ALL_REQUESTS", "0").strip().lower() in {"1", "true", "yes"}
NETWORK_DUMP_LIMIT = 200

_EXTRACTION_LOG_FH: Any | None = None
_NETWORK_DUMP_FH: Any | None = None
_NETWORK_EVENT_COUNT = 0


@dataclass
class SearchTemplate:
    method: str
    url: str
    headers: dict[str, str]
    query: dict[str, str]
    body_json: dict[str, Any] | None
    body_form: dict[str, Any] | None
    raw_post_data: str | None = None


class Metrics:
    def __init__(self) -> None:
        self.total_collected = 0
        self.attachments_downloaded = 0
        self.attachments_found = 0
        self.attachment_failures = 0
        self.skipped_duplicates = 0
        self.failures = 0
        self.request_count = 0
        self.pages_crawled = 0
        self.detail_pages_visited = 0
        self.detail_failures = 0


MASTER_COLUMNS = [
    "noticeId",
    "title",
    "agency",
    "NAICS",
    "setAside",
    "responseDeadline",
    "description",
    "attachment_count",
    "detail_url",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_fh_line(fh: Any | None, line: str) -> None:
    if fh is None:
        return
    fh.write(line + "\n")
    fh.flush()


def _init_logging() -> None:
    global _EXTRACTION_LOG_FH
    global _NETWORK_DUMP_FH

    # Required hard guarantee for runtime observability.
    os.makedirs("logs", exist_ok=True)
    os.makedirs(str(ROOT / "logs"), exist_ok=True)

    EXTRACTION_LOG_PATH.touch(exist_ok=True)
    NETWORK_DUMP_PATH.touch(exist_ok=True)

    if _EXTRACTION_LOG_FH is None:
        _EXTRACTION_LOG_FH = EXTRACTION_LOG_PATH.open("a", encoding="utf-8")
    if _NETWORK_DUMP_FH is None:
        _NETWORK_DUMP_FH = NETWORK_DUMP_PATH.open("a", encoding="utf-8")

    _write_fh_line(_EXTRACTION_LOG_FH, f"[{_utc_now()}] LOGGING INITIALIZED")


def _log(message: str) -> None:
    print(message, flush=True)
    _write_fh_line(_EXTRACTION_LOG_FH, f"[{_utc_now()}] {message}")


def _write_network_event(method: str, status: str, url: str) -> None:
    global _NETWORK_EVENT_COUNT
    if _NETWORK_EVENT_COUNT >= NETWORK_DUMP_LIMIT:
        return
    _NETWORK_EVENT_COUNT += 1
    _write_fh_line(_NETWORK_DUMP_FH, f"{_utc_now()} | {method} | {status} | {url}")


def _safe_json_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")
    tmp.replace(path)


def _safe_text_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}


def _clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_notice_id(item: dict[str, Any]) -> str:
    return str(
        item.get("noticeId")
        or item.get("notice_id")
        or item.get("opportunityId")
        or item.get("opportunity_id")
        or item.get("_id")
        or item.get("id")
        or item.get("solicitationNumber")
        or ""
    ).strip()


def _extract_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    payload = _normalize_search_payload(payload)
    for key in ("opportunitiesData", "data", "results", "content", "items"):
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
    return []


def _extract_total_records(payload: dict[str, Any], fallback: int) -> int:
    payload = _normalize_search_payload(payload)
    for key in ("totalRecords", "totalrecords", "total", "totalElements", "count"):
        value = payload.get(key)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    page_meta = payload.get("page")
    if isinstance(page_meta, dict):
        total_elements = page_meta.get("totalElements")
        if isinstance(total_elements, int):
            return total_elements
        if isinstance(total_elements, str) and total_elements.isdigit():
            return int(total_elements)
    return fallback


def _normalize_search_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}

    normalized = dict(payload)
    if isinstance(normalized.get("opportunitiesData"), list):
        return normalized

    candidates: list[Any] = [
        normalized.get("results"),
        normalized.get("items"),
        normalized.get("content"),
    ]

    embedded = normalized.get("_embedded")
    if isinstance(embedded, dict):
        candidates.append(embedded.get("results"))
        candidates.append(embedded.get("items"))
        candidates.append(embedded.get("content"))

    extracted: list[dict[str, Any]] = []
    for candidate in candidates:
        if isinstance(candidate, list):
            extracted = [row for row in candidate if isinstance(row, dict)]
            if extracted:
                break
        if isinstance(candidate, dict):
            for sub_key in ("results", "items", "content"):
                sub_value = candidate.get(sub_key)
                if isinstance(sub_value, list):
                    extracted = [row for row in sub_value if isinstance(row, dict)]
                    if extracted:
                        break
            if extracted:
                break

    if extracted:
        normalized["opportunitiesData"] = extracted

    if "totalRecords" not in normalized:
        page_meta = normalized.get("page")
        if isinstance(page_meta, dict):
            total = page_meta.get("totalElements")
            if isinstance(total, int):
                normalized["totalRecords"] = total
            elif isinstance(total, str) and total.isdigit():
                normalized["totalRecords"] = int(total)

    return normalized


def _extract_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "notice_id": _extract_notice_id(item),
        "title": str(item.get("title") or item.get("solicitationTitle") or "").strip(),
        "department": str(
            item.get("fullParentPathName")
            or item.get("department")
            or item.get("organizationName")
            or ""
        ).strip(),
        "postedDate": str(item.get("postedDate") or item.get("publishDate") or "").strip(),
        "responseDeadLine": str(item.get("responseDeadLine") or item.get("archiveDate") or "").strip(),
    }


def _extract_list_view_fields(item: dict[str, Any]) -> dict[str, Any]:
    notice_id = _extract_notice_id(item)
    return {
        "noticeId": notice_id,
        "title": str(item.get("title") or item.get("solicitationTitle") or "").strip(),
        "solicitationNumber": str(item.get("solicitationNumber") or item.get("solNbr") or "").strip(),
        "agency": str(
            item.get("fullParentPathName")
            or item.get("department")
            or item.get("organizationName")
            or ""
        ).strip(),
        "publishedDate": str(item.get("postedDate") or item.get("publishDate") or "").strip(),
        "responseDeadLine": str(item.get("responseDeadLine") or item.get("archiveDate") or "").strip(),
        "opportunityType": str(item.get("type") or item.get("noticeType") or item.get("opportunityType") or "").strip(),
        "awardAmount": item.get("awardAmount") if item.get("awardAmount") is not None else "",
        "detail_url": f"https://sam.gov/opp/{notice_id}/view" if notice_id else "",
    }


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip())
    cleaned = cleaned.strip("._")
    return cleaned or "attachment"


def _ensure_master_csv() -> None:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    if MASTER_CSV_PATH.exists():
        return
    with MASTER_CSV_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MASTER_COLUMNS)
        writer.writeheader()


def _append_master_row(row: dict[str, Any]) -> None:
    with MASTER_CSV_PATH.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MASTER_COLUMNS)
        writer.writerow({k: row.get(k, "") for k in MASTER_COLUMNS})


def _read_master_rows() -> list[dict[str, Any]]:
    if not MASTER_CSV_PATH.exists():
        return []
    with MASTER_CSV_PATH.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _write_master_json_snapshot(extra: dict[str, Any] | None = None) -> None:
    rows = _read_master_rows()
    payload: dict[str, Any] = {
        "generated_at": _utc_now(),
        "record_count": len(rows),
        "records": rows,
    }
    if extra:
        payload.update(extra)
    _safe_json_write(MASTER_JSON_PATH, payload)


def _load_progress() -> dict[str, int]:
    if not PROGRESS_PATH.exists():
        return {"current_page": 1, "total_collected": 0}

    payload = _read_json(PROGRESS_PATH)
    page = int(payload.get("current_page") or 1)
    total = int(payload.get("total_collected") or 0)
    if page < 1:
        page = 1
    if total < 0:
        total = 0
    return {"current_page": page, "total_collected": total}


def _save_progress(current_page: int, total_collected: int) -> None:
    _safe_json_write(
        PROGRESS_PATH,
        {
            "current_page": current_page,
            "total_collected": total_collected,
            "updated_at": _utc_now(),
        },
    )


def _build_existing_notice_ids() -> set[str]:
    if not OUTPUT_ROOT.exists():
        return set()
    return {p.name for p in OUTPUT_ROOT.iterdir() if p.is_dir()}


def _is_notice_complete(notice_dir: Path) -> bool:
    metadata_ok = (notice_dir / "metadata.json").exists()
    description_ok = (notice_dir / "description.txt").exists()
    attachments_ok = (notice_dir / "attachments").exists()
    return metadata_ok and description_ok and attachments_ok


def _filter_replay_headers(headers: dict[str, str]) -> dict[str, str]:
    allowed = {
        "accept",
        "accept-language",
        "content-type",
        "origin",
        "referer",
        "user-agent",
        "x-requested-with",
    }
    out: dict[str, str] = {}
    for k, v in (headers or {}).items():
        lk = k.lower().strip()
        if lk in allowed and v:
            out[k] = v
    return out


def _capture_template_from_request(request: Request) -> SearchTemplate:
    parsed = urlparse(request.url)
    query = {k: vals[-1] for k, vals in parse_qs(parsed.query, keep_blank_values=True).items()}

    body_json: dict[str, Any] | None = None
    body_form: dict[str, Any] | None = None
    try:
        body_json = request.post_data_json
    except Exception:
        body_json = None

    if body_json is None:
        raw = request.post_data or ""
        if raw:
            body_form = {k: vals[-1] for k, vals in parse_qs(raw, keep_blank_values=True).items()}

    return SearchTemplate(
        method=request.method.upper(),
        url=request.url,
        headers=_filter_replay_headers(request.headers),
        query=query,
        body_json=body_json if isinstance(body_json, dict) else None,
        body_form=body_form,
        raw_post_data=request.post_data,
    )


def _template_to_payload(template: SearchTemplate) -> dict[str, Any]:
    return {
        "method": template.method,
        "url": template.url,
        "headers": template.headers,
        "query": template.query,
        "body_json": template.body_json,
        "body_form": template.body_form,
        "post_data": template.raw_post_data,
        "saved_at": _utc_now(),
    }


def _payload_to_template(payload: dict[str, Any]) -> SearchTemplate | None:
    try:
        method = str(payload.get("method") or "GET").upper()
        url = str(payload.get("url") or "").strip()
        if not url:
            return None
        headers = payload.get("headers") if isinstance(payload.get("headers"), dict) else {}
        query = payload.get("query") if isinstance(payload.get("query"), dict) else {}
        body_json = payload.get("body_json") if isinstance(payload.get("body_json"), dict) else None
        body_form = payload.get("body_form") if isinstance(payload.get("body_form"), dict) else None
        raw_post_data = payload.get("post_data") if isinstance(payload.get("post_data"), str) else None
        return SearchTemplate(
            method=method,
            url=url,
            headers={str(k): str(v) for k, v in headers.items()},
            query={str(k): str(v) for k, v in query.items()},
            body_json=body_json,
            body_form=body_form,
            raw_post_data=raw_post_data,
        )
    except Exception:
        return None


def _save_template(template: SearchTemplate) -> None:
    _safe_json_write(TEMPLATE_PATH, _template_to_payload(template))


def _load_template() -> SearchTemplate | None:
    if not TEMPLATE_PATH.exists():
        return None
    payload = _read_json(TEMPLATE_PATH)
    return _payload_to_template(payload)


def _count_notice_folders() -> int:
    if not OUTPUT_ROOT.exists():
        return 0
    return sum(1 for p in OUTPUT_ROOT.iterdir() if p.is_dir())


def _set_pagination_query(query: dict[str, str], page: int, size: int) -> dict[str, str]:
    q = dict(query)
    if "page" in q:
        q["page"] = str(page)
    elif "offset" in q:
        q["offset"] = str((page - 1) * size)
    elif "index" in q and q.get("index", "").isdigit():
        q["index"] = str(page)
    else:
        q["page"] = str(page)

    if "pageSize" in q:
        q["pageSize"] = str(size)
    elif "size" in q:
        q["size"] = str(size)
    elif "limit" in q:
        q["limit"] = str(size)
    else:
        q["pageSize"] = str(size)
    return q


def _set_pagination_body(body: dict[str, Any], page: int, size: int) -> dict[str, Any]:
    b = dict(body)
    if "page" in b:
        b["page"] = page
    elif "offset" in b:
        b["offset"] = (page - 1) * size
    elif "index" in b and isinstance(b.get("index"), int):
        b["index"] = page
    else:
        b["page"] = page

    if "size" in b:
        b["size"] = size
    elif "limit" in b:
        b["limit"] = size
    else:
        b["size"] = size
    return b


def _merge_url_query(url: str, query: dict[str, str]) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(query=urlencode(query, doseq=False)))


def _clear_profile_lock_files(profile_dir: Path) -> None:
    for name in ("SingletonCookie", "SingletonLock", "SingletonSocket"):
        p = profile_dir / name
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass


async def _random_delay(min_s: float = 1.0, max_s: float = 3.0) -> None:
    await asyncio.sleep(random.uniform(min_s, max_s))


async def _capture_search_template(page: Page) -> tuple[SearchTemplate, dict[str, Any]]:
    hit: dict[str, Any] = {"template": None, "payload": None}
    counters = {"req": 0, "res": 0}

    async def on_request(request: Request) -> None:
        counters["req"] += 1
        _log(f"REQ: {request.method} {request.url}")
        _write_network_event(request.method, "-", request.url)

    async def on_response(response: Response) -> None:
        counters["res"] += 1
        _log(f"RES: {response.status} {response.url}")
        _write_network_event("RES", str(response.status), response.url)

        if hit["template"] is not None:
            return
        try:
            lower_url = response.url.lower()
            search_candidate = (
                "/api/prod/sgs/v1/search" in lower_url
                or "/api/prod/opportunities/search" in lower_url
            )
            content_type = str(response.headers.get("content-type", ""))
            if search_candidate:
                _log(f"SEARCH RESPONSE CONTENT-TYPE: {content_type} | url={response.url}")

            payload: Any
            if "application/json" in content_type.lower():
                payload = await response.json()
            elif search_candidate:
                text_payload = await response.text()
                try:
                    payload = json.loads(text_payload)
                except Exception:
                    sample = text_payload[:200].replace("\n", " ")
                    _log(f"SEARCH RESPONSE NON-JSON BODY SAMPLE: {sample}")
                    return
            else:
                return

            if not isinstance(payload, dict):
                if search_candidate:
                    _log(f"SEARCH RESPONSE NON-DICT TYPE: {type(payload).__name__} | url={response.url}")
                return

            payload = _normalize_search_payload(payload)

            # SAM search often returns HAL JSON with rows under _embedded.results.
            if "opportunitiesData" not in payload:
                embedded = payload.get("_embedded")
                if search_candidate:
                    _log(
                        "SEARCH RESPONSE EMBEDDED TYPE: "
                        f"{type(embedded).__name__} results_type="
                        f"{type(embedded.get('results')).__name__ if isinstance(embedded, dict) else 'NA'}"
                    )
                if isinstance(embedded, dict) and isinstance(embedded.get("results"), list):
                    payload = _normalize_search_payload(payload)
                    _log("NORMALIZED HAL RESULTS TO opportunitiesData")

            if "opportunitiesData" not in payload:
                if search_candidate:
                    key_preview = ",".join(list(payload.keys())[:12])
                    _log(f"SEARCH RESPONSE KEYS: {key_preview}")
                    embedded = payload.get("_embedded")
                    if isinstance(embedded, dict):
                        embedded_keys = ",".join(list(embedded.keys())[:12])
                        _log(f"SEARCH RESPONSE EMBEDDED KEYS: {embedded_keys}")
                    links = payload.get("_links")
                    if isinstance(links, dict):
                        link_keys = ",".join(list(links.keys())[:12])
                        _log(f"SEARCH RESPONSE LINK KEYS: {link_keys}")
                _log(f"JSON RESPONSE WITHOUT opportunitiesData: {response.url}")
                return

            hit["template"] = _capture_template_from_request(response.request)
            hit["payload"] = payload
            _save_template(hit["template"])
            _log(">>> SEARCH API DETECTED <<<")
            _log(f"URL: {response.url}")
            _log(f"TOTAL: {payload.get('totalRecords')}")
            _log(f"SEARCH API DETECTED: {response.url}")
            total_records = int(payload.get("totalRecords") or 0)
            _log(f"TOTAL RECORDS: {total_records}")
            _log("API CAPTURED")
        except Exception as e:
            _log(f"RESPONSE PARSE ERROR: {e}")

    async def is_captured() -> bool:
        return hit["template"] is not None and hit["payload"] is not None

    async def wait_for_capture(timeout_ms: int) -> bool:
        slices = max(1, int(timeout_ms / 250))
        for _ in range(slices):
            if await is_captured():
                return True
            await asyncio.sleep(0.25)
        return await is_captured()

    _log("NETWORK LISTENERS SETUP")
    page.on("request", on_request)
    page.on("response", on_response)

    _log("NAVIGATE START")
    try:
        await page.goto(SEARCH_PAGE_URL, wait_until="domcontentloaded", timeout=REQUEST_TIMEOUT_MS)
        _log("NAVIGATE DONE domcontentloaded")
    except PlaywrightTimeoutError:
        await page.goto(SEARCH_PAGE_URL, wait_until="domcontentloaded", timeout=REQUEST_TIMEOUT_MS)
        _log("NAVIGATE RETRY DONE domcontentloaded")

    await page.wait_for_timeout(5000)

    await page.evaluate(
        """
async () => {
    const apiKey = "O4kzViWGVYNumPqhAzUhYGiZZZwW3RKUEYJOI6ii";
    const endpoints = [
        "/api/prod/opportunities/search",
        "/api/prod/sgs/v1/search",
        "/api/prod/sgs/v2/search",
        "/api/prod/opps/v2/search",
        "/api/prod/opps/v3/search",
    ];

    const payloads = [
        { keywords: "a", page: 1, size: 20, sort: "modifiedDate" },
        { searchText: "a", page: 1, size: 20, sort: "modifiedDate" },
        { q: "a", page: 1, size: 20 },
    ];

    for (const url of endpoints) {
        for (const payload of payloads) {
            try {
                await fetch(url, {
                    method: "POST",
                    credentials: "include",
                    headers: {
                        "Accept": "application/json, text/plain, */*",
                        "Content-Type": "application/json",
                        "X-Requested-With": "XMLHttpRequest",
                        "x-api-key": apiKey,
                    },
                    body: JSON.stringify(payload),
                });
            } catch (e) {
                console.log("Manual fetch trigger failed", url, e);
            }
        }
    }

    try {
        await fetch(
            "/api/prod/sgs/v1/search?index=opp&page=1&pageSize=25&sort=-modifiedDate&sfm%5BsimpleSearch%5D%5BkeywordRadio%5D=ALL&sfm%5Bstatus%5D%5Bis_active%5D=true&keywords=a",
            {
                method: "GET",
                credentials: "include",
                headers: {
                    "Accept": "application/json, text/plain, */*",
                    "X-Requested-With": "XMLHttpRequest",
                    "x-api-key": apiKey,
                },
            }
        );
    } catch (e) {
        console.log("Manual fetch GET trigger failed (indexed)", e);
    }

    try {
        await fetch("/api/prod/opps/v2/search?keywords=a&page=1&pageSize=25&sort=-modifiedDate", {
            method: "GET",
            credentials: "include",
            headers: {
                "Accept": "application/json, text/plain, */*",
                "X-Requested-With": "XMLHttpRequest",
                "x-api-key": apiKey,
            },
        });
    } catch (e) {
        console.log("Manual fetch GET trigger failed (opps v2)", e);
    }

    try {
        await fetch("/api/prod/opps/v3/search?keywords=a&page=1&pageSize=25&sort=-modifiedDate", {
            method: "GET",
            credentials: "include",
            headers: {
                "Accept": "application/json, text/plain, */*",
                "X-Requested-With": "XMLHttpRequest",
                "x-api-key": apiKey,
            },
        });
    } catch (e) {
        console.log("Manual fetch GET trigger failed (opps v3)", e);
    }
}
"""
    )

    _log("WAITING FOR INITIAL SEARCH API")
    await page.wait_for_timeout(10000)

    captured = await wait_for_capture(15000)
    if not captured:
        if counters["req"] == 0:
            raise RuntimeError("NETWORK CAPTURE FAILED — NO REQUESTS OBSERVED")

        _log("NO SEARCH API DETECTED IN 15s, RELOADING ONCE")
        await page.reload(wait_until="domcontentloaded", timeout=REQUEST_TIMEOUT_MS)
        _log("WAITING FOR INITIAL SEARCH API")
        captured = await wait_for_capture(15000)

    if not captured:
        raise RuntimeError("SEARCH API NOT DETECTED AFTER SINGLE RELOAD")

    page.remove_listener("response", on_response)
    page.remove_listener("request", on_request)

    return hit["template"], hit["payload"]


async def _request_with_retries(
    browser_page: Page,
    template: SearchTemplate,
    page_number: int,
    size: int,
) -> dict[str, Any]:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            query = _set_pagination_query(template.query, page=page_number, size=size)
            url = _merge_url_query(template.url, query)

            headers = dict(template.headers or {})
            if "x-api-key" not in {k.lower(): v for k, v in headers.items()}:
                headers["x-api-key"] = SAM_API_KEY

            # Browser-side fetch cannot set several restricted request headers.
            browser_headers: dict[str, str] = {}
            for k, v in headers.items():
                lk = k.lower().strip()
                if lk in {"user-agent", "host", "cookie", "content-length", "connection", "accept-encoding"}:
                    continue
                browser_headers[k] = str(v)
            kwargs: dict[str, Any] = {"url": url, "headers": headers, "timeout": REQUEST_TIMEOUT_MS}
            if template.method == "POST":
                if template.body_json is not None:
                    kwargs["data"] = _set_pagination_body(template.body_json, page=page_number, size=size)
                elif template.body_form is not None:
                    kwargs["data"] = urlencode(
                        {
                            k: str(v)
                            for k, v in _set_pagination_body(template.body_form, page=page_number, size=size).items()
                        }
                    )
                    lower_keys = {k.lower(): k for k in headers.keys()}
                    if "content-type" not in lower_keys:
                        headers["Content-Type"] = "application/x-www-form-urlencoded"

            fetch_result = await browser_page.evaluate(
                """
                async ({ url, method, headers, bodyJson, bodyText }) => {
                    const init = { method, credentials: "include", headers: headers || {} };
                    if (method === "POST") {
                        if (bodyJson !== null) {
                            init.body = JSON.stringify(bodyJson);
                            if (!Object.keys(init.headers).some((k) => k.toLowerCase() === "content-type")) {
                                init.headers["Content-Type"] = "application/json";
                            }
                        } else if (bodyText) {
                            init.body = bodyText;
                        }
                    }

                    const resp = await fetch(url, init);
                    const text = await resp.text();
                    const responseHeaders = {};
                    resp.headers.forEach((v, k) => {
                        responseHeaders[k] = v;
                    });

                    return {
                        status: resp.status,
                        headers: responseHeaders,
                        text,
                    };
                }
                """,
                {
                    "url": kwargs["url"],
                    "method": template.method,
                    "headers": browser_headers,
                    "bodyJson": kwargs.get("data") if isinstance(kwargs.get("data"), dict) else None,
                    "bodyText": kwargs.get("data") if isinstance(kwargs.get("data"), str) else "",
                },
            )

            status = int(fetch_result.get("status", 0))
            if status in {429, 500, 502, 503, 504}:
                if attempt == MAX_RETRIES:
                    raise RuntimeError(f"retryable_status_{status}")
                await asyncio.sleep(min(6.0, 1.2 * attempt))
                continue

            if status != 200:
                raise RuntimeError(f"status_{status}")

            raw_text = str(fetch_result.get("text") or "")
            response_headers = fetch_result.get("headers") if isinstance(fetch_result.get("headers"), dict) else {}
            content_type = str(response_headers.get("content-type") or "")

            try:
                payload = json.loads(raw_text)
            except Exception as decode_error:
                sample = raw_text[:220].replace("\n", " ")
                raise RuntimeError(
                    f"non_json_payload:ctype={content_type}:sample={sample}:decode={type(decode_error).__name__}"
                )

            if not isinstance(payload, dict):
                raise RuntimeError("non_json_payload")
            return _normalize_search_payload(payload)
        except Exception as exc:
            if attempt == MAX_RETRIES:
                raise RuntimeError(f"request_replay_failed:{type(exc).__name__}:{exc}")
            await asyncio.sleep(min(6.0, 1.2 * attempt))
    return {}


async def _download_url(url: str, destination: Path) -> bool:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=60) as client:
                async with client.stream("GET", url) as response:
                    if response.status_code in {401, 403}:
                        if attempt == MAX_RETRIES:
                            return False
                        await asyncio.sleep(attempt)
                        continue
                    if response.status_code != 200:
                        if attempt == MAX_RETRIES:
                            return False
                        await asyncio.sleep(attempt)
                        continue

                    destination.parent.mkdir(parents=True, exist_ok=True)
                    tmp = destination.with_suffix(destination.suffix + ".part")
                    if tmp.exists():
                        tmp.unlink()
                    with tmp.open("wb") as f:
                        async for chunk in response.aiter_bytes(65536):
                            if chunk:
                                f.write(chunk)
                    if tmp.stat().st_size <= 0:
                        tmp.unlink(missing_ok=True)
                        if attempt == MAX_RETRIES:
                            return False
                        await asyncio.sleep(attempt)
                        continue
                    tmp.replace(destination)
                    return True
        except Exception:
            if attempt == MAX_RETRIES:
                return False
            await asyncio.sleep(attempt)
    return False


def _extract_attachments_from_payload(payload: dict[str, Any]) -> list[dict[str, str]]:
    attachments: list[dict[str, str]] = []

    # SAM detail resources endpoint shape:
    # _embedded.opportunityAttachmentList[].attachments[].uri
    embedded = payload.get("_embedded")
    if isinstance(embedded, dict):
        opportunity_rows = embedded.get("opportunityAttachmentList")
        if isinstance(opportunity_rows, list):
            for row in opportunity_rows:
                if not isinstance(row, dict):
                    continue
                nested = row.get("attachments")
                if not isinstance(nested, list):
                    continue
                for att in nested:
                    if not isinstance(att, dict):
                        continue
                    url = str(
                        att.get("uri")
                        or att.get("url")
                        or att.get("href")
                        or att.get("link")
                        or ""
                    ).strip()
                    if not url:
                        continue
                    name = str(
                        att.get("fileName")
                        or att.get("name")
                        or att.get("title")
                        or att.get("description")
                        or "attachment"
                    ).strip()
                    attachments.append({"name": name, "url": url})

    candidate_keys = ["attachments", "resourceLinks", "additionalInfoLinks", "links", "documents"]
    for key in candidate_keys:
        value = payload.get(key)
        if not isinstance(value, list):
            continue
        for row in value:
            if not isinstance(row, dict):
                continue
            url = str(
                row.get("url")
                or row.get("href")
                or row.get("link")
                or row.get("fileUrl")
                or row.get("uri")
                or ""
            ).strip()
            if not url:
                continue
            name = str(
                row.get("fileName")
                or row.get("name")
                or row.get("title")
                or row.get("description")
                or "attachment"
            ).strip()
            attachments.append({"name": name, "url": url})
    return attachments


def _extract_detail_fields(payload: dict[str, Any]) -> dict[str, str]:
    place = payload.get("placeOfPerformance")
    if isinstance(place, dict):
        place_text = str(place.get("city") or "").strip()
        state = str(place.get("state") or "").strip()
        country = str(place.get("country") or "").strip()
        place_of_performance = ", ".join([p for p in [place_text, state, country] if p])
    else:
        place_of_performance = str(payload.get("placeOfPerformance") or "").strip()

    contact = payload.get("pointOfContact")
    if isinstance(contact, dict):
        contact_info = " ".join(
            [
                str(contact.get("fullName") or "").strip(),
                str(contact.get("email") or "").strip(),
                str(contact.get("phone") or "").strip(),
            ]
        ).strip()
    else:
        contact_info = str(payload.get("primaryContact") or "").strip()

    naics = payload.get("naicsCode")
    if not naics:
        naics = payload.get("naics")
    if isinstance(naics, list):
        naics_text = ", ".join(str(n) for n in naics if n)
    else:
        naics_text = str(naics or "").strip()

    return {
        "description": _clean_text(
            str(
                payload.get("description")
                or payload.get("synopsis")
                or payload.get("opportunityDescription")
                or ""
            )
        ),
        "setAside": str(payload.get("setAsideType") or payload.get("setAside") or "").strip(),
        "NAICS": naics_text,
        "contractType": str(
            payload.get("contractType")
            or payload.get("typeOfContractPricing")
            or payload.get("contractVehicle")
            or ""
        ).strip(),
        "placeOfPerformance": place_of_performance,
        "contactInfo": contact_info,
    }


async def _collect_notice_details_and_attachments(context: BrowserContext, notice_id: str) -> dict[str, Any]:
    detail_page = await context.new_page()
    payload_descriptions: list[str] = []
    attachment_rows: list[dict[str, str]] = []
    detail_fields: dict[str, str] = {
        "description": "",
        "setAside": "",
        "NAICS": "",
        "contractType": "",
        "placeOfPerformance": "",
        "contactInfo": "",
    }

    api_candidates = [
        f"/api/prod/opps/v2/opportunities/{notice_id}",
        f"/api/prod/opps/v3/opportunities/{notice_id}",
        f"/api/prod/opps/v4/opportunities/{notice_id}",
        f"/api/prod/opps/v3/opportunities/{notice_id}/resources?excludeDeleted=false&withScanResult=false",
    ]

    for endpoint in api_candidates:
        try:
            resp = await context.request.get(
                f"https://sam.gov{endpoint}",
                headers={"Accept": "application/json, text/plain, */*"},
                timeout=REQUEST_TIMEOUT_MS,
            )
            if resp.status != 200:
                continue
            payload = await resp.json()
            if not isinstance(payload, dict):
                continue
            extracted = _extract_detail_fields(payload)
            for key, value in extracted.items():
                if value and not detail_fields.get(key):
                    detail_fields[key] = value
            attachment_rows.extend(_extract_attachments_from_payload(payload))
        except Exception:
            continue

    async def on_response(response: Response) -> None:
        try:
            url = response.url.lower()
            if response.status >= 400:
                return

            if "/api/prod/opps" in url and "search" not in url:
                ctype = (response.headers.get("content-type") or "").lower()
                if "application/json" in ctype:
                    payload = await response.json()
                    if isinstance(payload, dict):
                        extracted = _extract_detail_fields(payload)
                        for key, value in extracted.items():
                            if value and not detail_fields.get(key):
                                detail_fields[key] = value
                        desc = extracted.get("description") or ""
                        if desc.strip():
                            payload_descriptions.append(desc)
                        attachment_rows.extend(_extract_attachments_from_payload(payload))

            if "download" in url and "resources" in url and "application/json" in (response.headers.get("content-type") or ""):
                payload = await response.json()
                if isinstance(payload, dict):
                    location = str(payload.get("location") or "").strip()
                    if location:
                        name = str(payload.get("fileName") or payload.get("name") or "attachment").strip()
                        attachment_rows.append({"name": name, "url": location})
        except Exception:
            return

    detail_page.on("response", on_response)

    try:
        await detail_page.goto(f"https://sam.gov/opp/{notice_id}/view", wait_until="domcontentloaded", timeout=REQUEST_TIMEOUT_MS)
        await detail_page.wait_for_timeout(1500)
        # Try to trigger attachments network calls if a related tab/link is available.
        for selector in [
            "text=/Attachments/i",
            "text=/Documents/i",
            "button:has-text('Attachments')",
            "a:has-text('Attachments')",
        ]:
            loc = detail_page.locator(selector)
            if await loc.count() > 0:
                try:
                    await loc.first.click(timeout=1500)
                    await detail_page.wait_for_timeout(1200)
                except Exception:
                    pass
    except Exception:
        pass
    finally:
        detail_page.remove_listener("response", on_response)
        await detail_page.close()

    description = _clean_text(payload_descriptions[-1] if payload_descriptions else "")
    if description and not detail_fields.get("description"):
        detail_fields["description"] = description

    dedup_attachments: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in attachment_rows:
        url = str(row.get("url") or "").strip()
        if url not in seen:
            dedup_attachments.append({"name": str(row.get("name") or "attachment").strip(), "url": url})
            seen.add(url)

    return {
        "description": detail_fields.get("description") or description,
        "setAside": detail_fields.get("setAside") or "",
        "NAICS": detail_fields.get("NAICS") or "",
        "contractType": detail_fields.get("contractType") or "",
        "placeOfPerformance": detail_fields.get("placeOfPerformance") or "",
        "contactInfo": detail_fields.get("contactInfo") or "",
        "attachments": dedup_attachments,
    }


async def _process_notice(
    context: BrowserContext,
    notice: dict[str, Any],
    metrics: Metrics,
    seen_ids: set[str],
    csv_lock: asyncio.Lock,
) -> None:
    notice_id = _extract_notice_id(notice)
    if not notice_id:
        metrics.failures += 1
        return

    notice_dir = OUTPUT_ROOT / notice_id
    if notice_id in seen_ids:
        metrics.skipped_duplicates += 1
        return
    if notice_dir.exists() and _is_notice_complete(notice_dir):
        metrics.skipped_duplicates += 1
        return
    seen_ids.add(notice_id)
    (notice_dir / "attachments").mkdir(parents=True, exist_ok=True)

    summary = _extract_summary(notice)
    list_fields = _extract_list_view_fields(notice)

    metrics.detail_pages_visited += 1
    _log(f"DETAIL VISIT: {notice_id} | {list_fields.get('detail_url', '')}")
    detail: dict[str, Any] = {}
    try:
        detail = await _collect_notice_details_and_attachments(context, notice_id)
    except Exception:
        metrics.detail_failures += 1
        detail = {}

    description = _clean_text(
        str(detail.get("description") or notice.get("description") or notice.get("synopsis") or "")
    )
    attachments = detail.get("attachments") if isinstance(detail.get("attachments"), list) else []
    metrics.attachments_found += len(attachments)

    _safe_json_write(notice_dir / "metadata.json", notice)
    _safe_text_write(notice_dir / "description.txt", description)
    enriched_summary = {
        **summary,
        **list_fields,
        "setAside": str(detail.get("setAside") or "").strip(),
        "NAICS": str(detail.get("NAICS") or "").strip(),
        "contractType": str(detail.get("contractType") or "").strip(),
        "placeOfPerformance": str(detail.get("placeOfPerformance") or "").strip(),
        "contactInfo": str(detail.get("contactInfo") or "").strip(),
        "attachment_count": len(attachments),
    }
    _safe_json_write(notice_dir / "summary.json", enriched_summary)
    _safe_json_write(notice_dir / "attachments.json", {"attachments": attachments})
    _log(f"NOTICE SAVED: {notice_id}")

    attachments_dir = notice_dir / "attachments"
    for idx, attachment in enumerate(attachments, start=1):
        signed_url = str(attachment.get("url") or "").strip()
        if not signed_url:
            continue
        original_name = _sanitize_filename(str(attachment.get("name") or "attachment"))
        if "." not in original_name:
            suffix = Path(urlparse(signed_url).path).suffix
            if suffix:
                original_name = f"{original_name}{suffix}"
        target = attachments_dir / f"{notice_id}__{original_name}"
        if target.exists():
            target = attachments_dir / f"{notice_id}__{idx:03d}__{original_name}"
        _log(f"ATTACHMENT DOWNLOAD START: {notice_id} | {signed_url}")
        downloaded = await _download_url(signed_url, target)
        if downloaded:
            metrics.attachments_downloaded += 1
            _log(f"ATTACHMENT DOWNLOADED: {target.name}")
        else:
            metrics.attachment_failures += 1
            _log(f"ATTACHMENT DOWNLOAD FAILED: {notice_id} | {signed_url}")

    async with csv_lock:
        _append_master_row(
            {
                "noticeId": notice_id,
                "title": list_fields.get("title", ""),
                "agency": list_fields.get("agency", ""),
                "NAICS": detail.get("NAICS", ""),
                "setAside": detail.get("setAside", ""),
                "responseDeadline": list_fields.get("responseDeadLine", ""),
                "description": description,
                "attachment_count": len(attachments),
                "detail_url": list_fields.get("detail_url", ""),
            }
        )
        if (metrics.total_collected + 1) % 10 == 0:
            _write_master_json_snapshot()

    metrics.total_collected += 1


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    profile_dir = Path(args.profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    _ensure_master_csv()
    _write_master_json_snapshot()
    csv_lock = asyncio.Lock()

    progress = _load_progress()
    current_page = max(1, int(progress.get("current_page", 1)))
    metrics = Metrics()
    metrics.total_collected = int(progress.get("total_collected", 0))
    seen_ids = _build_existing_notice_ids()
    seen_page_signatures: set[str] = set()

    async with async_playwright() as p:
        async def init_runtime(force_capture: bool = False) -> tuple[BrowserContext, Page, SearchTemplate, dict[str, Any]]:
            candidates = [
                profile_dir,
                profile_dir.parent / f"{profile_dir.name}_recovery",
            ]
            last_error: Exception | None = None

            for candidate in candidates:
                candidate.mkdir(parents=True, exist_ok=True)
                _clear_profile_lock_files(candidate)
                try:
                    _log(f"BROWSER STARTING profile={candidate}")
                    ctx = await p.chromium.launch_persistent_context(
                        user_data_dir=str(candidate),
                        headless=args.headless,
                        accept_downloads=False,
                    )
                    _log("BROWSER STARTED")
                    pg = await ctx.new_page()
                    cached = None if force_capture else _load_template()
                    if cached is not None:
                        return ctx, pg, cached, {}

                    tpl, first = await _capture_search_template(pg)
                    return ctx, pg, tpl, first
                except Exception as exc:
                    last_error = exc
                    continue

            if last_error is not None:
                raise last_error
            raise RuntimeError("Unable to initialize Playwright runtime")

        complete = False
        force_capture = True
        while not complete:
            context: BrowserContext | None = None
            try:
                context, browser_page, template, first_payload = await init_runtime(force_capture=force_capture)
                force_capture = False

                rows = _extract_items(first_payload)
                discovered_total = _extract_total_records(first_payload, len(rows))
                consecutive_fetch_failures = 0
                consecutive_empty_pages = 0
                consecutive_skipped_empty_pages = 0
                last_folder_count = _count_notice_folders()
                last_folder_check = time.time()
                last_growth = time.time()

                if args.keywords.strip():
                    template.query["keywords"] = args.keywords.strip()

                if rows and current_page <= 1:
                    for row in rows:
                        await _process_notice(context, row, metrics, seen_ids, csv_lock)
                    _save_progress(2, metrics.total_collected)
                    current_page = 2

                while True:
                    now = time.time()
                    if now - last_folder_check >= FOLDER_CHECK_INTERVAL_SECONDS:
                        folder_count = _count_notice_folders()
                        if folder_count > last_folder_count:
                            last_folder_count = folder_count
                            last_growth = now
                        last_folder_check = now
                        if now - last_growth >= NO_GROWTH_SECONDS:
                            raise RuntimeError("NO_NEW_NOTICES_5M")

                    try:
                        payload = await _request_with_retries(
                            browser_page,
                            template,
                            page_number=current_page,
                            size=args.page_size,
                        )
                        metrics.request_count += 1
                        consecutive_fetch_failures = 0
                    except Exception as exc:
                        metrics.failures += 1
                        _log(f"[page={current_page}] fetch failure: {type(exc).__name__}: {exc}")
                        consecutive_fetch_failures += 1
                        error_text = str(exc)
                        if (
                            consecutive_fetch_failures >= 3
                            or "status_401" in error_text
                            or "status_403" in error_text
                        ):
                            raise RuntimeError("SESSION_RECOVERY_REQUIRED")
                        await _random_delay(1.0, 3.0)
                        continue

                    items = _extract_items(payload)
                    discovered_total = _extract_total_records(payload, discovered_total)
                    _log(f"TOTAL RECORDS: {discovered_total}")

                    page_ids = [_extract_notice_id(i) for i in items if _extract_notice_id(i)]
                    page_signature = "|".join(page_ids)
                    if page_signature and page_signature in seen_page_signatures:
                        _log(f"DUPLICATE PAGE DETECTED: {current_page}, stopping")
                        complete = True
                        break
                    if page_signature:
                        seen_page_signatures.add(page_signature)

                    if not items:
                        if discovered_total > 0 and metrics.total_collected < discovered_total:
                            # Empty page failsafe: retry up to 3, then skip page.
                            consecutive_empty_pages += 1
                            if consecutive_empty_pages <= 3:
                                await asyncio.sleep(1.0)
                                continue
                            _log(f"[page={current_page}] empty-retry-exhausted, skipping page")
                            current_page += 1
                            _save_progress(current_page, metrics.total_collected)
                            consecutive_empty_pages = 0
                            consecutive_skipped_empty_pages += 1
                            if consecutive_skipped_empty_pages >= 3:
                                raise RuntimeError("REPEATED_EMPTY_PAGES")
                            continue

                        _log(f"[page={current_page}] empty result set, stopping")
                        complete = True
                        break

                    consecutive_empty_pages = 0
                    consecutive_skipped_empty_pages = 0
                    metrics.pages_crawled += 1
                    _log(f"PAGE {current_page} FETCHED | RECORDS: {len(items)}")
                    _log(
                        f"PAGE FETCHED: {current_page} | rows={len(items)} total_collected={metrics.total_collected} "
                        f"duplicates={metrics.skipped_duplicates} failures={metrics.failures}"
                    )

                    sem = asyncio.Semaphore(max(1, int(args.detail_concurrency)))

                    async def guarded_process(item: dict[str, Any]) -> None:
                        async with sem:
                            await _process_notice(context, item, metrics, seen_ids, csv_lock)
                            await _random_delay(1.0, 3.0)

                    tasks = [asyncio.create_task(guarded_process(item)) for item in items]
                    for task in asyncio.as_completed(tasks):
                        try:
                            await task
                        except Exception:
                            metrics.failures += 1

                    current_page += 1
                    _save_progress(current_page, metrics.total_collected)

                    if discovered_total > 0 and metrics.total_collected >= discovered_total:
                        _log("totalRecords exhausted, stopping")
                        complete = True
                        break

                    if args.max_pages > 0 and metrics.pages_crawled >= args.max_pages:
                        _log(f"MAX_PAGES_REACHED: {args.max_pages}")
                        complete = True
                        break

                    if metrics.request_count > 0 and metrics.request_count % REFRESH_EVERY_REQUESTS == 0:
                        raise RuntimeError("PERIODIC_SESSION_REFRESH")

                    await _random_delay(1.0, 3.0)

            except Exception as exc:
                metrics.failures += 1
                _log(f"RESTARTING SESSION: {type(exc).__name__}: {exc}")
                await asyncio.sleep(5)
                force_capture = True
                continue
            finally:
                if context is not None:
                    try:
                        _log("BROWSER CLOSING")
                        await context.close()
                    except Exception:
                        pass

    result = {
        "total_notices": metrics.total_collected,
        "pages_crawled": metrics.pages_crawled,
        "detail_pages_visited": metrics.detail_pages_visited,
        "attachments_found": metrics.attachments_found,
        "attachments_downloaded": metrics.attachments_downloaded,
        "detail_failures": metrics.detail_failures,
        "attachment_failures": metrics.attachment_failures,
        "skipped_duplicates": metrics.skipped_duplicates,
        "failures": metrics.failures,
        "current_page": current_page,
        "generated_at": _utc_now(),
        "output_root": str(OUTPUT_ROOT),
        "progress_file": str(PROGRESS_PATH),
        "master_csv": str(MASTER_CSV_PATH),
        "master_json": str(MASTER_JSON_PATH),
    }

    _write_master_json_snapshot(extra={"summary": result})
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Playwright SAM.gov full opportunities extractor")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode (default false)")
    parser.add_argument("--page-size", type=int, default=100, help="Page size override applied to captured template")
    parser.add_argument("--detail-concurrency", type=int, default=DETAIL_SEMAPHORE, help="Async notice detail workers")
    parser.add_argument("--profile-dir", type=str, default=str(DEFAULT_PROFILE_DIR), help="Persistent Chromium profile directory")
    parser.add_argument("--keywords", type=str, default="a", help="Keywords query override")
    parser.add_argument("--max-pages", type=int, default=0, help="Optional safety cap for pages; 0 means no cap")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    _init_logging()
    result = asyncio.run(_run(args))
    _log(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
