#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import mimetypes
import random
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = Path.home() / "Desktop" / "RFP_DATA"
MASTER_CSV_PATH = OUTPUT_ROOT / "rfp_master.csv"
MASTER_JSON_PATH = OUTPUT_ROOT / "rfp_master.json"
EXTRACTION_LOG_PATH = ROOT / "logs" / "extraction.log"

REQUEST_TIMEOUT = 30
MAX_RETRIES = 3

PORTAL_HOST_HINTS = {
    "dibbs.bsm.dla.mil",
    "fedconnect.net",
}
DIRECT_EXTENSIONS = {".pdf", ".doc", ".docx", ".zip", ".xls", ".xlsx", ".csv", ".txt"}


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


def _log(message: str) -> None:
    line = f"[{datetime.now(timezone.utc).isoformat()}] {message}"
    print(message, flush=True)
    EXTRACTION_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with EXTRACTION_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}


def _sanitize_filename(name: str) -> str:
    out = []
    for ch in (name or "attachment").strip():
        if ch.isalnum() or ch in "._-":
            out.append(ch)
        else:
            out.append("_")
    cleaned = "".join(out).strip("._")
    return cleaned or "attachment"


def _extract_attachments_from_payload(payload: dict[str, Any]) -> list[dict[str, str]]:
    attachments: list[dict[str, str]] = []
    embedded = payload.get("_embedded")
    if isinstance(embedded, dict):
        rows = embedded.get("opportunityAttachmentList")
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                nested = row.get("attachments")
                if not isinstance(nested, list):
                    continue
                for att in nested:
                    if not isinstance(att, dict):
                        continue
                    url = str(att.get("uri") or att.get("url") or att.get("href") or "").strip()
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

    dedup: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in attachments:
        url = str(row.get("url") or "").strip()
        if not url or url in seen:
            continue
        dedup.append({"name": str(row.get("name") or "attachment").strip(), "url": url})
        seen.add(url)
    return dedup


def _is_binary_response(content_type: str, disposition: str, final_url: str) -> bool:
    ctype = (content_type or "").lower()
    disp = (disposition or "").lower()
    if disp:
        return True
    if any(x in ctype for x in ["application/pdf", "application/octet-stream", "application/msword"]):
        return True
    if "application/vnd" in ctype or "application/zip" in ctype:
        return True
    suffix = Path(urlparse(final_url).path).suffix.lower()
    return suffix in DIRECT_EXTENSIONS


def _classify_response(source_url: str, final_url: str, content_type: str, disposition: str) -> str:
    host = (urlparse(final_url).hostname or "").lower()
    if _is_binary_response(content_type, disposition, final_url):
        return "redirect_file" if final_url != source_url else "direct_file"
    if any(h in host for h in PORTAL_HOST_HINTS):
        return "external_portal"
    if final_url != source_url:
        return "redirect_link"
    if "text/html" in (content_type or "").lower():
        return "html_page"
    return "url_only"


def _derive_extension(content_type: str, final_url: str) -> str:
    suffix = Path(urlparse(final_url).path).suffix.lower()
    if suffix in DIRECT_EXTENSIONS:
        return suffix
    guessed = mimetypes.guess_extension((content_type or "").split(";")[0].strip().lower())
    if guessed:
        return guessed
    return ""


def _extract_html_document_links(base_url: str, html: str) -> list[str]:
    hrefs = re.findall(r"href\s*=\s*['\"]([^'\"]+)['\"]", html or "", flags=re.IGNORECASE)
    srcs = re.findall(r"src\s*=\s*['\"]([^'\"]+)['\"]", html or "", flags=re.IGNORECASE)
    candidates = hrefs + srcs

    out: list[str] = []
    seen: set[str] = set()
    for raw in candidates:
        absolute = urljoin(base_url, raw.strip())
        lower = absolute.lower()
        if not absolute.startswith("http"):
            continue
        if any(ext in lower for ext in [".pdf", ".doc", ".docx", ".zip", ".xls", ".xlsx"]):
            if absolute not in seen:
                out.append(absolute)
                seen.add(absolute)
            continue

        # Heuristic for HTML pages that hide doc links behind route/query URLs.
        if any(token in lower for token in ["download", "manual", "instruction", "solicitation", "pdf"]):
            if absolute not in seen:
                out.append(absolute)
                seen.add(absolute)
    return out


def _fetch_resources(client: httpx.Client, notice_id: str) -> list[dict[str, str]]:
    url = f"https://sam.gov/api/prod/opps/v3/opportunities/{notice_id}/resources"
    params = {
        "api_key": "null",
        "random": str(int(time.time() * 1000) + random.randint(0, 9999)),
        "excludeDeleted": "false",
        "withScanResult": "false",
    }
    headers = {"accept": "application/hal+json, application/json, text/plain, */*"}

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = client.get(url, params=params, headers=headers)
            if resp.status_code != 200:
                if attempt == MAX_RETRIES:
                    return []
                time.sleep(attempt)
                continue
            payload = resp.json()
            if not isinstance(payload, dict):
                return []
            return _extract_attachments_from_payload(payload)
        except Exception:
            if attempt == MAX_RETRIES:
                return []
            time.sleep(attempt)
    return []


def _download_attachment(client: httpx.Client, notice_id: str, attachment: dict[str, str], out_dir: Path) -> tuple[str, str]:
    url = str(attachment.get("url") or "").strip()
    if not url:
        return ("invalid", "")

    name = _sanitize_filename(str(attachment.get("name") or "attachment"))
    suffix = Path(urlparse(url).path).suffix
    if suffix and not name.lower().endswith(suffix.lower()):
        name = f"{name}{suffix}"

    url_fallback = out_dir / f"{notice_id}__{name}.url"

    last_error = ""

    def _save_binary_response(resp: httpx.Response, source_for_classification: str, class_hint: str | None = None) -> tuple[str, str]:
        final_url = str(resp.url)
        content_type = str(resp.headers.get("content-type") or "")
        disposition = str(resp.headers.get("content-disposition") or "")
        cls = class_hint or _classify_response(source_for_classification, final_url, content_type, disposition)
        final_ext = _derive_extension(content_type, final_url)
        binary_name = name
        if final_ext and Path(binary_name).suffix.lower() not in DIRECT_EXTENSIONS:
            binary_name = f"{_sanitize_filename(Path(binary_name).stem)}{final_ext}"
        target = out_dir / f"{notice_id}__{binary_name}"
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        tmp.write_bytes(resp.content)
        if tmp.stat().st_size <= 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("empty_binary")
        tmp.replace(target)
        _log(
            f"ATTACHMENT DOWNLOADED: notice={notice_id} class={cls} status={resp.status_code} "
            f"ctype={content_type} final={final_url} file={target.name}"
        )
        return ("redirect" if cls == "redirect_file" else "binary", final_url)

    def _fetch_with_ssl_fallback(candidate_url: str) -> httpx.Response:
        try:
            return client.get(candidate_url, follow_redirects=True)
        except httpx.ConnectError as exc:
            message = str(exc).lower()
            if "certificate_verify_failed" in message or "ssl" in message:
                with httpx.Client(
                    timeout=REQUEST_TIMEOUT,
                    follow_redirects=True,
                    verify=False,
                    headers={"User-Agent": "Mozilla/5.0"},
                ) as insecure_client:
                    return insecure_client.get(candidate_url)
            raise

    def _handle_response(resp: httpx.Response) -> tuple[str, str] | None:
        final_url = str(resp.url)
        content_type = str(resp.headers.get("content-type") or "")
        disposition = str(resp.headers.get("content-disposition") or "")
        cls = _classify_response(url, final_url, content_type, disposition)

        if resp.status_code == 200 and cls in {"direct_file", "redirect_file"} and resp.content:
            return _save_binary_response(resp, source_for_classification=url)

        if resp.status_code == 200 and cls in {"html_page", "redirect_link", "external_portal"}:
            if cls == "external_portal":
                _log(
                    f"ATTACHMENT PORTAL DETECTED: notice={notice_id} status={resp.status_code} "
                    f"ctype={content_type} final={final_url}"
                )

            if "text/html" in content_type.lower() and cls != "external_portal":
                links = _extract_html_document_links(final_url, resp.text)
                for candidate in links[:10]:
                    try:
                        cand_resp = _fetch_with_ssl_fallback(candidate)
                        cand_ctype = str(cand_resp.headers.get("content-type") or "")
                        cand_disp = str(cand_resp.headers.get("content-disposition") or "")
                        cand_cls = _classify_response(candidate, str(cand_resp.url), cand_ctype, cand_disp)
                        if cand_resp.status_code == 200 and cand_cls in {"direct_file", "redirect_file"} and cand_resp.content:
                            _log(
                                f"ATTACHMENT PARSED FROM HTML: notice={notice_id} page={final_url} candidate={candidate}"
                            )
                            return _save_binary_response(cand_resp, source_for_classification=candidate, class_hint="html_extracted")
                    except Exception:
                        continue

        if resp.status_code == 200:
            _safe_text_write(url_fallback, final_url + "\n")
            meta = {
                "notice_id": notice_id,
                "source_url": url,
                "final_url": final_url,
                "status_code": resp.status_code,
                "content_type": content_type,
                "content_disposition": disposition,
                "classification": cls,
                "requires_manual_access": cls in {"external_portal", "redirect_link", "url_only", "html_page"},
            }
            _safe_json_write(url_fallback.with_suffix(".meta.json"), meta)
            _log(
                f"ATTACHMENT URL-ONLY: notice={notice_id} class={cls} status={resp.status_code} "
                f"ctype={content_type} final={final_url}"
            )
            return ("url_only", final_url)
        return None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = _fetch_with_ssl_fallback(url)
            handled = _handle_response(resp)
            if handled is not None:
                return handled
            last_error = f"status_{resp.status_code}"
            if attempt < MAX_RETRIES:
                time.sleep(attempt)
        except Exception as exc:
            last_error = f"{type(exc).__name__}:{exc}"
            if attempt < MAX_RETRIES:
                time.sleep(attempt)

    _safe_text_write(url_fallback, url + "\n")
    _safe_json_write(
        url_fallback.with_suffix(".meta.json"),
        {
            "notice_id": notice_id,
            "source_url": url,
            "classification": "invalid",
            "error": last_error,
            "requires_manual_access": True,
        },
    )
    _log(f"ATTACHMENT DOWNLOAD FAILED: notice={notice_id} url={url} error={last_error}")
    return ("failed", "")


def _read_attachments_json(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    data = _read_json(path)
    value = data.get("attachments") if isinstance(data, dict) else []
    return value if isinstance(value, list) else []


def _backfill_once(max_notices: int = 0, report_limit: int = 0) -> dict[str, Any]:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    notice_dirs = [p for p in OUTPUT_ROOT.iterdir() if p.is_dir()]
    if max_notices > 0:
        notice_dirs = notice_dirs[:max_notices]
    changed = 0
    binary_downloads = 0
    redirect_downloads = 0
    html_extracted = 0
    portal_only = 0
    url_only = 0
    failed = 0
    total_attachments = 0
    with_resources = 0
    notice_reports: list[dict[str, Any]] = []

    with httpx.Client(timeout=REQUEST_TIMEOUT, follow_redirects=True) as client:
        for notice_dir in notice_dirs:
            notice_id = notice_dir.name
            attachments_json = notice_dir / "attachments.json"
            attachments_dir = notice_dir / "attachments"
            attachments_dir.mkdir(parents=True, exist_ok=True)

            current = _read_attachments_json(attachments_json)
            current_urls = {
                str(x.get("url") or "").strip()
                for x in current
                if isinstance(x, dict) and str(x.get("url") or "").strip()
            }

            fetched = _fetch_resources(client, notice_id)
            if fetched:
                with_resources += 1

            merged = list(current)
            for row in fetched:
                url = str(row.get("url") or "").strip()
                if not url or url in current_urls:
                    continue
                merged.append(row)
                current_urls.add(url)

            if merged != current:
                _safe_json_write(attachments_json, {"attachments": merged})
                summary_path = notice_dir / "summary.json"
                summary = _read_json(summary_path)
                summary["attachment_count"] = len(merged)
                _safe_json_write(summary_path, summary)
                changed += 1

            for row in merged:
                total_attachments += 1
                result, _ = _download_attachment(client, notice_id, row, attachments_dir)
                if result == "binary":
                    binary_downloads += 1
                elif result == "redirect":
                    redirect_downloads += 1
                elif result == "html_extracted":
                    html_extracted += 1
                elif result == "url_only":
                    url_only += 1
                    portal_only += 1
                else:
                    failed += 1

            if report_limit > 0 and len(notice_reports) < report_limit:
                binary_files = list(attachments_dir.glob("*.pdf")) + list(attachments_dir.glob("*.doc")) + list(attachments_dir.glob("*.docx")) + list(attachments_dir.glob("*.zip")) + list(attachments_dir.glob("*.xls")) + list(attachments_dir.glob("*.xlsx"))
                url_files = list(attachments_dir.glob("*.url"))
                notice_reports.append(
                    {
                        "notice_id": notice_id,
                        "attachment_count": len(merged),
                        "binary_files": len(binary_files),
                        "url_only_files": len(url_files),
                    }
                )

    # Keep master JSON present and up to date from CSV while extractor is running.
    rows: list[dict[str, Any]] = []
    if MASTER_CSV_PATH.exists():
        with MASTER_CSV_PATH.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    _safe_json_write(
        MASTER_JSON_PATH,
        {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "record_count": len(rows),
            "records": rows,
            "source": "live_backfill",
        },
    )

    return {
        "notice_dirs": len(notice_dirs),
        "notices_with_resources": with_resources,
        "attachments_json_updated": changed,
        "total_attachments": total_attachments,
        "binary_downloads": binary_downloads,
        "redirect_downloads": redirect_downloads,
        "html_extracted": html_extracted,
        "portal_only": portal_only,
        "url_only": url_only,
        "failed": failed,
        "master_json_records": len(rows),
        "notice_reports": notice_reports,
    }


def _extractor_running() -> bool:
    try:
        proc = subprocess.run(
            ["pgrep", "-f", "scripts/phase6_browser_extractor.py"],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode == 0 and bool(proc.stdout.strip())
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Live backfill for SAM attachments and master JSON")
    parser.add_argument("--watch", action="store_true", help="Repeat while extractor process is active")
    parser.add_argument("--interval", type=int, default=30, help="Seconds between backfill cycles in watch mode")
    parser.add_argument("--max-notices", type=int, default=0, help="Optional cap on notices processed in this run")
    parser.add_argument("--report-limit", type=int, default=0, help="Optional number of per-notice report rows")
    args = parser.parse_args()

    if not args.watch:
        result = _backfill_once(max_notices=max(0, int(args.max_notices)), report_limit=max(0, int(args.report_limit)))
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return

    while True:
        result = _backfill_once(max_notices=max(0, int(args.max_notices)), report_limit=max(0, int(args.report_limit)))
        print(json.dumps(result, ensure_ascii=True), flush=True)
        if not _extractor_running():
            break
        time.sleep(max(5, args.interval))


if __name__ == "__main__":
    main()
