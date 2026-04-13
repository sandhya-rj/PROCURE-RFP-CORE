#!/usr/bin/env python3
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

try:
    from tqdm import tqdm
except Exception:
    tqdm = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import RFP_DATA_PATH

SEARCH_API = "https://api.sam.gov/prod/opportunities/v2/search"
DETAIL_API_TEMPLATE = os.getenv("SAM_DETAIL_API", "https://sam.gov/api/prod/opps/v2/opportunities/{notice_id}")
DOWNLOAD_API_TEMPLATE = os.getenv(
    "SAM_DOWNLOAD_API",
    "https://sam.gov/api/prod/opps/v3/opportunities/{notice_id}/resources/download/zip",
)

SAM_API_KEY = os.getenv("SAM_GOV_API_KEY", "").strip()
OUTPUT_ROOT = Path(RFP_DATA_PATH)
PROGRESS_FILE = OUTPUT_ROOT / "progress.json"

REQUEST_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT", "30"))
RATE_LIMIT_SLEEP = float(os.getenv("RATE_LIMIT_SLEEP", "0.3"))
SEARCH_LIMIT = 100
DOWNLOAD_RETRIES = int(os.getenv("DOWNLOAD_RETRIES", "3"))
DETAIL_RETRIES = int(os.getenv("DETAIL_RETRIES", "3"))

REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
}

LOG_LOCK = threading.Lock()


@dataclass
class NoticePrep:
    notice_id: str
    notice_dir: Path
    summary_path: Path


class Metrics:
    def __init__(self) -> None:
        self.total_notices = 0
        self.total_years_processed = 0
        self.attachments_downloaded = 0
        self.skipped_duplicates = 0
        self.failures = 0


def _log(msg: str) -> None:
    with LOG_LOCK:
        print(msg, flush=True)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def _clean_html_to_text(value: str) -> str:
    if not value:
        return ""
    text = html.unescape(value)
    text = re.sub(r"<script[\\s\\S]*?</script>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<style[\\s\\S]*?</style>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\\s+", " ", text).strip()
    return text


def _extract_notice_id(record: dict[str, Any]) -> str:
    return str(
        record.get("noticeId")
        or record.get("notice_id")
        or record.get("opportunityId")
        or record.get("opportunity_id")
        or ""
    ).strip()


def _extract_summary(record: dict[str, Any], has_attachment: bool) -> dict[str, Any]:
    status_val = str(record.get("active") or record.get("isActive") or "").strip().lower()
    if status_val in {"true", "1", "active", "yes"}:
        active_status = "active"
    elif status_val in {"false", "0", "inactive", "no"}:
        active_status = "inactive"
    else:
        active_status = str(record.get("status") or "").strip() or "unknown"

    return {
        "notice_id": _extract_notice_id(record),
        "title": str(record.get("title") or record.get("solicitationTitle") or "").strip(),
        "agency": str(
            record.get("fullParentPathName")
            or record.get("department")
            or record.get("organizationName")
            or ""
        ).strip(),
        "posted_date": str(record.get("postedDate") or record.get("publishDate") or "").strip(),
        "response_deadline": str(record.get("responseDeadLine") or record.get("archiveDate") or "").strip(),
        "NAICS": str(record.get("naicsCode") or record.get("naics") or "").strip(),
        "classification": str(record.get("classificationCode") or record.get("classification_code") or "").strip(),
        "type": str(record.get("type") or record.get("noticeType") or "").strip(),
        "status": active_status,
        "has_attachment": has_attachment,
    }


def _request_json_with_retry(url: str, params: dict[str, Any] | None, max_attempts: int) -> tuple[int, dict[str, Any] | None, str]:
    for attempt in range(1, max_attempts + 1):
        try:
            response = httpx.get(
                url,
                params=params,
                headers=REQUEST_HEADERS,
                timeout=REQUEST_TIMEOUT,
                follow_redirects=True,
            )
        except Exception as exc:
            if attempt == max_attempts:
                return 0, None, f"network_error:{type(exc).__name__}"
            time.sleep(min(2.0, RATE_LIMIT_SLEEP * attempt))
            continue

        if response.status_code in {429, 500, 502, 503, 504}:
            if attempt == max_attempts:
                return response.status_code, None, f"retryable_status_{response.status_code}"
            time.sleep(min(5.0, RATE_LIMIT_SLEEP * (attempt + 1)))
            continue

        if response.status_code == 404:
            return 404, None, "not_found"

        if response.status_code != 200:
            return response.status_code, None, f"status_{response.status_code}"

        try:
            payload = response.json()
            if isinstance(payload, dict):
                return 200, payload, ""
            return 200, {"data": payload}, ""
        except Exception:
            return 200, None, "non_json_response"

    return 0, None, "unknown_error"


def _load_progress(start_year: int, end_year: int) -> dict[str, int]:
    if not PROGRESS_FILE.exists():
        return {"current_year": start_year, "last_offset": 0}

    try:
        payload = json.loads(PROGRESS_FILE.read_text(encoding="utf-8", errors="ignore"))
        year = int(payload.get("current_year", start_year))
        offset = int(payload.get("last_offset", 0))
        if year < start_year:
            year = start_year
        if year > end_year:
            year = end_year
        if offset < 0:
            offset = 0
        return {"current_year": year, "last_offset": offset}
    except Exception:
        return {"current_year": start_year, "last_offset": 0}


def _save_progress(current_year: int, last_offset: int) -> None:
    _safe_json_write(
        PROGRESS_FILE,
        {
            "current_year": current_year,
            "last_offset": last_offset,
            "updated_at": _utc_now(),
        },
    )


def _fetch_detail_if_possible(notice_id: str) -> dict[str, Any] | None:
    detail_url = DETAIL_API_TEMPLATE.format(notice_id=notice_id)
    code, payload, _ = _request_json_with_retry(
        detail_url,
        params={"api_key": SAM_API_KEY},
        max_attempts=DETAIL_RETRIES,
    )
    if code == 200 and isinstance(payload, dict):
        return payload
    return None


def _prepare_notice_record(record: dict[str, Any], seen_ids: set[str]) -> NoticePrep | None:
    notice_id = _extract_notice_id(record)
    if not notice_id:
        return None

    # Skip duplicates already present locally or encountered in this run.
    notice_dir = OUTPUT_ROOT / notice_id
    if notice_id in seen_ids or notice_dir.exists():
        return None

    seen_ids.add(notice_id)
    notice_dir.mkdir(parents=True, exist_ok=True)

    detail_payload = _fetch_detail_if_possible(notice_id)
    merged = record.copy()
    if detail_payload:
        merged.update(detail_payload)

    metadata_payload: dict[str, Any] = {
        "notice_id": notice_id,
        "search_record": record,
        "detail_record": detail_payload,
        "merged": merged,
    }

    description = _clean_html_to_text(
        str(
            merged.get("description")
            or merged.get("synopsis")
            or record.get("description")
            or record.get("synopsis")
            or ""
        )
    )

    summary = _extract_summary(merged, has_attachment=False)
    _safe_json_write(notice_dir / "metadata.json", metadata_payload)
    _safe_json_write(notice_dir / "summary.json", summary)
    _safe_text_write(notice_dir / "description.txt", description)

    return NoticePrep(notice_id=notice_id, notice_dir=notice_dir, summary_path=notice_dir / "summary.json")


def _fetch_download_location(notice_id: str) -> str:
    download_url = DOWNLOAD_API_TEMPLATE.format(notice_id=notice_id)
    code, payload, _ = _request_json_with_retry(
        download_url,
        params={"api_key": SAM_API_KEY},
        max_attempts=2,
    )
    if code != 200 or not payload:
        return ""
    return str(payload.get("location") or "").strip()


def _download_attachment_zip(notice_id: str, zip_path: Path) -> tuple[bool, str]:
    for attempt in range(1, DOWNLOAD_RETRIES + 1):
        location = _fetch_download_location(notice_id)
        if not location:
            if attempt == DOWNLOAD_RETRIES:
                return False, "missing_location"
            time.sleep(min(3.0, RATE_LIMIT_SLEEP * (attempt + 1)))
            continue

        try:
            with httpx.stream("GET", location, timeout=REQUEST_TIMEOUT, follow_redirects=True) as response:
                # Signed URLs can expire quickly; refresh and retry on auth failures.
                if response.status_code in {401, 403}:
                    if attempt == DOWNLOAD_RETRIES:
                        return False, f"download_status_{response.status_code}"
                    time.sleep(min(3.0, RATE_LIMIT_SLEEP * (attempt + 1)))
                    continue

                if response.status_code == 404:
                    return False, "download_status_404"

                if response.status_code >= 500:
                    if attempt == DOWNLOAD_RETRIES:
                        return False, f"download_status_{response.status_code}"
                    time.sleep(min(3.0, RATE_LIMIT_SLEEP * (attempt + 1)))
                    continue

                if response.status_code != 200:
                    return False, f"download_status_{response.status_code}"

                zip_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = zip_path.with_suffix(zip_path.suffix + ".part")
                if tmp.exists():
                    tmp.unlink()
                with tmp.open("wb") as out:
                    for chunk in response.iter_bytes(chunk_size=8192):
                        if chunk:
                            out.write(chunk)
                tmp.replace(zip_path)
                return True, ""
        except Exception as exc:
            if attempt == DOWNLOAD_RETRIES:
                return False, f"download_error:{type(exc).__name__}"
            time.sleep(min(3.0, RATE_LIMIT_SLEEP * (attempt + 1)))

    return False, "download_failed"


def _extract_zip(zip_path: Path, extracted_dir: Path) -> tuple[bool, str]:
    extracted_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extracted_dir)
        return True, ""
    except Exception as exc:
        return False, f"extract_error:{type(exc).__name__}"


def _download_and_update_summary(prep: NoticePrep) -> tuple[bool, bool, str]:
    attachments_root = prep.notice_dir / "attachments"
    zip_path = attachments_root / "original.zip"
    extracted_dir = attachments_root / "extracted"

    downloaded, failure = _download_attachment_zip(prep.notice_id, zip_path)

    summary = {
        "notice_id": prep.notice_id,
        "title": "",
        "agency": "",
        "posted_date": "",
        "response_deadline": "",
        "NAICS": "",
        "classification": "",
        "type": "",
        "status": "unknown",
        "has_attachment": False,
    }
    if prep.summary_path.exists():
        try:
            loaded = json.loads(prep.summary_path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(loaded, dict):
                summary.update(loaded)
        except Exception:
            pass

    if not downloaded:
        summary["has_attachment"] = False
        _safe_json_write(prep.summary_path, summary)
        return False, False, failure

    extracted_ok, extract_failure = _extract_zip(zip_path, extracted_dir)
    summary["has_attachment"] = True
    _safe_json_write(prep.summary_path, summary)

    if not extracted_ok:
        return True, False, extract_failure

    return True, True, ""


def _fetch_page(year: int, offset: int, limit: int) -> tuple[list[dict[str, Any]], str]:
    params = {
        "api_key": SAM_API_KEY,
        "limit": limit,
        "offset": offset,
        "active": "",
        "ptype": "",
        "q": "",
        "postedFrom": f"{year}-01-01",
        "postedTo": f"{year}-12-31",
    }

    code, payload, failure = _request_json_with_retry(SEARCH_API, params=params, max_attempts=4)
    if code != 200 or not payload:
        return [], failure or f"status_{code}"

    rows = payload.get("opportunitiesData") or payload.get("data") or []
    if not isinstance(rows, list):
        return [], "invalid_payload"
    return rows, ""


def _build_existing_notice_set() -> set[str]:
    if not OUTPUT_ROOT.exists():
        return set()
    return {p.name for p in OUTPUT_ROOT.iterdir() if p.is_dir() and p.name != "attachments"}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Production-grade full SAM.gov ingestion pipeline")
    parser.add_argument("--max-records", type=int, default=0, help="Optional hard cap for testing. 0 means no cap")
    parser.add_argument("--workers", type=int, default=15, help="Workers for both metadata and attachment pools")
    parser.add_argument("--start-year", type=int, default=2000, help="Start year for posted date window")
    parser.add_argument("--end-year", type=int, default=datetime.now().year, help="End year for posted date window")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    if not SAM_API_KEY:
        raise RuntimeError("SAM_GOV_API_KEY is required")

    workers = max(1, int(args.workers))
    max_records = max(0, int(args.max_records))
    start_year = int(args.start_year)
    end_year = int(args.end_year)

    if end_year < start_year:
        raise ValueError("end-year must be >= start-year")

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    progress = _load_progress(start_year, end_year)
    current_year = max(start_year, progress["current_year"])
    current_offset = max(0, progress["last_offset"])

    seen_notice_ids = _build_existing_notice_set()
    metrics = Metrics()

    _log(
        f"Starting ingestion at year={current_year}, offset={current_offset}, workers={workers}, output={OUTPUT_ROOT}"
    )

    with ThreadPoolExecutor(max_workers=workers) as metadata_pool, ThreadPoolExecutor(max_workers=workers) as attachment_pool:
        for year in range(current_year, end_year + 1):
            year_offset = current_offset if year == current_year else 0
            metrics.total_years_processed += 1

            while True:
                if max_records and metrics.total_notices >= max_records:
                    break

                rows, failure = _fetch_page(year=year, offset=year_offset, limit=SEARCH_LIMIT)
                if failure and not rows:
                    metrics.failures += 1
                    _log(f"[{year}] [{year_offset}] fetch failure: {failure}")
                    time.sleep(RATE_LIMIT_SLEEP)
                    continue

                if not rows:
                    _log(f"[{year}] exhausted at offset={year_offset}")
                    _save_progress(min(year + 1, end_year), 0)
                    break

                _log(f"[{year}] [{year_offset}] fetched={len(rows)}")

                prep_futures = [metadata_pool.submit(_prepare_notice_record, row, seen_notice_ids) for row in rows]
                preps: list[NoticePrep] = []

                prep_iter = as_completed(prep_futures)
                if tqdm is not None:
                    prep_iter = tqdm(prep_iter, total=len(prep_futures), desc=f"metadata {year}:{year_offset}", leave=False)

                for fut in prep_iter:
                    try:
                        prep = fut.result()
                    except Exception as exc:
                        metrics.failures += 1
                        _log(f"metadata failure: {type(exc).__name__}")
                        continue

                    if prep is None:
                        metrics.skipped_duplicates += 1
                        continue
                    preps.append(prep)

                download_futures = [attachment_pool.submit(_download_and_update_summary, prep) for prep in preps]
                dl_iter = as_completed(download_futures)
                if tqdm is not None:
                    dl_iter = tqdm(dl_iter, total=len(download_futures), desc=f"attachments {year}:{year_offset}", leave=False)

                for fut in dl_iter:
                    try:
                        downloaded, _extracted_ok, failure_reason = fut.result()
                        if downloaded:
                            metrics.attachments_downloaded += 1
                        elif failure_reason and failure_reason != "missing_location":
                            metrics.failures += 1
                    except Exception as exc:
                        metrics.failures += 1
                        _log(f"attachment failure: {type(exc).__name__}")

                metrics.total_notices += len(preps)
                _log(
                    f"[{year}] [{year_offset}] processed={len(preps)} total_saved={metrics.total_notices} "
                    f"attachments_downloaded={metrics.attachments_downloaded} failures={metrics.failures} "
                    f"skipped_duplicates={metrics.skipped_duplicates}"
                )

                year_offset += SEARCH_LIMIT
                _save_progress(year, year_offset)
                time.sleep(RATE_LIMIT_SLEEP)

            if max_records and metrics.total_notices >= max_records:
                _log("Max records limit reached. Stopping run.")
                break

    final = {
        "total_notices": metrics.total_notices,
        "total_years_processed": metrics.total_years_processed,
        "attachments_downloaded": metrics.attachments_downloaded,
        "skipped_duplicates": metrics.skipped_duplicates,
        "failures": metrics.failures,
        "output_root": str(OUTPUT_ROOT),
        "progress_file": str(PROGRESS_FILE),
        "generated_at": _utc_now(),
    }

    _log("Run complete")
    print(json.dumps(final, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
