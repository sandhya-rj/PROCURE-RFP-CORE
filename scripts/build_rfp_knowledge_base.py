#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = Path.home() / "Desktop" / "RFP_KNOWLEDGE_BASE"

SEARCH_URL = "https://sam.gov/api/prod/sgs/v1/search"
REQUEST_TIMEOUT = 45
MAX_RETRIES = 3
MAX_400_RECOVERY_VARIANTS = 3

CSV_COLUMNS = [
    "notice_id",
    "title",
    "agency",
    "posted_date",
    "response_deadline",
    "description",
    "full_description",
    "detail_url",
    "source_url",
    "naics",
    "set_aside",
    "classification_codes",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_json_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")
    tmp.replace(path)


def clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


class IngestionError(Exception):
    pass


class KnowledgeBaseBuilder:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.output_root = Path(args.output_root).expanduser()
        self.raw_pages_dir = self.output_root / "raw_pages"
        self.logs_dir = self.output_root / "logs"
        self.sample_checks_dir = self.output_root / "sample_checks"

        self.index_json_path = self.output_root / "rfp_index.json"
        self.index_csv_path = self.output_root / "rfp_index.csv"
        self.stats_path = self.output_root / "stats.json"
        self.log_path = self.logs_dir / "ingestion.log"

        self.records: list[dict[str, Any]] = []
        self.seen_ids: set[str] = set()
        self.page_signatures: set[str] = set()
        self.keyword_pool = [k.strip() for k in str(args.keyword_seeds).split(",") if k.strip()]
        if not self.keyword_pool:
            self.keyword_pool = [args.keywords]
        self.sort_pool = [s.strip() for s in str(args.sort_seeds).split(",") if s.strip()]
        if not self.sort_pool:
            self.sort_pool = ["-modifiedDate"]

        self.total_pages_fetched = 0
        self.total_api_records_seen = 0
        self.total_duplicates = 0
        self.total_missing_fields = 0

        self.client = httpx.Client(timeout=REQUEST_TIMEOUT, follow_redirects=True)

        self._init_layout()

    def _init_layout(self) -> None:
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.raw_pages_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.sample_checks_dir.mkdir(parents=True, exist_ok=True)

        if not self.index_csv_path.exists():
            with self.index_csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
                writer.writeheader()

        if not self.index_json_path.exists():
            safe_json_write(self.index_json_path, [])

        self.log("INITIALIZED OUTPUT LAYOUT")

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass

    def log(self, message: str) -> None:
        line = f"[{utc_now()}] {message}"
        print(message, flush=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _request_search_page(self, page: int, keyword: str, sort_value: str) -> dict[str, Any]:
        base_params = {
            "index": "opp",
            "page": str(page),
            "pageSize": str(self.args.page_size),
            "size": str(self.args.page_size),
            "sort": sort_value,
            "sfm[simpleSearch][keywordRadio]": "ALL",
            "sfm[status][is_active]": "true",
            "keywords": keyword,
        }
        headers = {
            "accept": "application/json, text/plain, */*",
            "x-requested-with": "XMLHttpRequest",
            "user-agent": "Mozilla/5.0",
        }

        last_error = ""
        request_variants: list[dict[str, str]] = []
        request_variants.append(dict(base_params))

        no_size = dict(base_params)
        no_size.pop("size", None)
        request_variants.append(no_size)

        smaller_size = dict(base_params)
        smaller_size["size"] = "50"
        smaller_size["pageSize"] = "50"
        request_variants.append(smaller_size)

        for variant_index, variant_params in enumerate(request_variants[:MAX_400_RECOVERY_VARIANTS], start=1):
            for attempt in range(1, MAX_RETRIES + 1):
                try:
                    params = dict(variant_params)
                    params["random"] = str(int(time.time() * 1000) + random.randint(0, 9999))
                    response = self.client.get(SEARCH_URL, params=params, headers=headers)
                    if response.status_code == 400:
                        last_error = "status_400"
                        self.log(
                            f"SEARCH_RETRY_400: sort={sort_value} keyword={keyword} page={page} variant={variant_index} "
                            f"attempt={attempt} size={params.get('size', 'none')}"
                        )
                        if attempt < MAX_RETRIES:
                            time.sleep(attempt + random.uniform(0.15, 0.65))
                            continue
                        break

                    if response.status_code >= 500:
                        last_error = f"status_{response.status_code}"
                        self.log(
                            f"SEARCH_RETRY_5XX: sort={sort_value} keyword={keyword} page={page} variant={variant_index} "
                            f"attempt={attempt} status={response.status_code}"
                        )
                        if attempt < MAX_RETRIES:
                            time.sleep(attempt + random.uniform(0.15, 0.65))
                            continue
                        break

                    if response.status_code != 200:
                        raise IngestionError(f"status_{response.status_code}")

                    payload = response.json()
                    if not isinstance(payload, dict):
                        raise IngestionError("non_dict_payload")

                    if variant_index > 1:
                        self.log(
                            f"SEARCH_VARIANT_RECOVERED: sort={sort_value} keyword={keyword} page={page} variant={variant_index} "
                            f"size={params.get('size', 'none')}"
                        )
                    return payload
                except Exception as exc:
                    last_error = f"{type(exc).__name__}:{exc}"
                    if attempt < MAX_RETRIES:
                        self.log(
                            f"SEARCH_RETRY_EXCEPTION: sort={sort_value} keyword={keyword} page={page} variant={variant_index} "
                            f"attempt={attempt} error={last_error}"
                        )
                        time.sleep(attempt + random.uniform(0.15, 0.65))
                        continue
                    break

        raise IngestionError(last_error or "unknown_error")

    def _extract_rows(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        embedded = payload.get("_embedded")
        if isinstance(embedded, dict):
            rows = embedded.get("results")
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
        for key in ("opportunitiesData", "results", "items"):
            rows = payload.get(key)
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
        return []

    def _extract_total_records(self, payload: dict[str, Any]) -> int:
        page_meta = payload.get("page")
        if isinstance(page_meta, dict):
            total = page_meta.get("totalElements")
            if isinstance(total, int):
                return total
            if isinstance(total, str) and total.isdigit():
                return int(total)

        value = payload.get("totalRecords")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
        return 0

    def _extract_notice_id(self, row: dict[str, Any]) -> str:
        return str(
            row.get("noticeId")
            or row.get("opportunityId")
            or row.get("_id")
            or row.get("id")
            or row.get("solicitationNumber")
            or ""
        ).strip()

    def _extract_agency(self, row: dict[str, Any]) -> str:
        direct = str(
            row.get("fullParentPathName")
            or row.get("department")
            or row.get("organizationName")
            or ""
        ).strip()
        if direct:
            return direct

        hierarchy = row.get("organizationHierarchy")
        if isinstance(hierarchy, list) and hierarchy:
            names: list[str] = []
            for node in hierarchy:
                if isinstance(node, dict):
                    name = str(node.get("name") or "").strip()
                    if name:
                        names.append(name)
            if names:
                return " > ".join(names)

        return "UNKNOWN_AGENCY"

    def _extract_short_description(self, row: dict[str, Any]) -> str:
        descriptions = row.get("descriptions")
        if isinstance(descriptions, list):
            parts = []
            for item in descriptions:
                if isinstance(item, dict):
                    body = str(item.get("body") or item.get("description") or "").strip()
                    if body:
                        parts.append(body)
            if parts:
                return clean_text(" ".join(parts))

        solicitation = row.get("solicitation")
        if isinstance(solicitation, dict):
            for key in ("description", "summary", "title"):
                val = str(solicitation.get(key) or "").strip()
                if val:
                    return clean_text(val)

        value = str(row.get("description") or row.get("synopsis") or "").strip()
        return clean_text(value)

    def _extract_naics(self, row: dict[str, Any]) -> str:
        value = row.get("naics")
        if isinstance(value, list):
            codes: list[str] = []
            for item in value:
                if isinstance(item, dict):
                    code = str(item.get("code") or item.get("value") or "").strip()
                    if code:
                        codes.append(code)
            return ", ".join(codes)
        return str(value or "").strip()

    def _extract_set_aside(self, row: dict[str, Any]) -> str:
        solicitation = row.get("solicitation")
        if isinstance(solicitation, dict):
            return str(solicitation.get("setAside") or solicitation.get("setAsideType") or "").strip()
        return str(row.get("setAside") or row.get("setAsideType") or "").strip()

    def _extract_classification_codes(self, row: dict[str, Any]) -> str:
        psc = str(row.get("psc") or "").strip()
        typ = str(row.get("type") or "").strip()
        parts = [p for p in [psc, typ] if p]
        return ", ".join(parts)

    def _fetch_full_description_if_weak(self, notice_id: str, short_description: str) -> str:
        # For large-scale ingestion, avoid heavy detail crawling unless description is weak.
        if len(short_description) >= self.args.weak_description_threshold:
            return short_description

        detail_url = f"https://sam.gov/api/prod/opps/v2/opportunities/{notice_id}"
        params = {
            "api_key": "null",
            "random": str(int(time.time() * 1000) + random.randint(0, 9999)),
        }
        headers = {
            "accept": "application/hal+json, application/json, text/plain, */*",
            "user-agent": "Mozilla/5.0",
        }

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = self.client.get(detail_url, params=params, headers=headers)
                if response.status_code != 200:
                    if attempt < MAX_RETRIES:
                        time.sleep(attempt)
                        continue
                    return short_description
                payload = response.json()
                if not isinstance(payload, dict):
                    return short_description

                value = payload.get("description")
                if isinstance(value, str) and value.strip():
                    return clean_text(value)
                if isinstance(value, list):
                    parts = []
                    for item in value:
                        if isinstance(item, dict):
                            body = str(item.get("body") or item.get("description") or "").strip()
                            if body:
                                parts.append(body)
                    if parts:
                        return clean_text(" ".join(parts))

                additional = payload.get("additionalInfo")
                if isinstance(additional, dict):
                    for key in ("description", "details", "synopsis"):
                        val = str(additional.get(key) or "").strip()
                        if val:
                            return clean_text(val)
                return short_description
            except Exception:
                if attempt < MAX_RETRIES:
                    time.sleep(attempt)
                    continue
                return short_description

        return short_description

    def _map_row(self, row: dict[str, Any], page_source_url: str) -> dict[str, Any] | None:
        notice_id = self._extract_notice_id(row)
        if not notice_id:
            return None

        title = str(row.get("title") or row.get("solicitationNumber") or "UNTITLED").strip()
        agency = self._extract_agency(row)
        posted_date = str(row.get("publishDate") or row.get("postedDate") or row.get("modifiedDate") or "").strip()
        deadline = str(row.get("responseDate") or row.get("archiveDate") or row.get("responseDeadLine") or "").strip()

        description = self._extract_short_description(row)
        if not description:
            description = "N/A"

        full_description = self._fetch_full_description_if_weak(notice_id, description)
        if not full_description:
            full_description = description

        detail_url = f"https://sam.gov/opp/{notice_id}/view"

        return {
            "notice_id": notice_id,
            "title": title,
            "agency": agency,
            "posted_date": posted_date,
            "response_deadline": deadline,
            "description": description,
            "full_description": full_description,
            "detail_url": detail_url,
            "source_url": page_source_url,
            "naics": self._extract_naics(row),
            "set_aside": self._extract_set_aside(row),
            "classification_codes": self._extract_classification_codes(row),
        }

    def _append_csv_rows(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        with self.index_csv_path.open("a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            for row in rows:
                writer.writerow({k: row.get(k, "") for k in CSV_COLUMNS})

    def _validate_checkpoint(self) -> None:
        total = len(self.records)
        if total == 0:
            return

        unique_ids = len({r["notice_id"] for r in self.records})
        if unique_ids != total:
            raise IngestionError("validation_failed_duplicate_notice_id")

        missing_title = sum(1 for r in self.records if not str(r.get("title") or "").strip())
        missing_agency = sum(1 for r in self.records if not str(r.get("agency") or "").strip())
        missing_desc = sum(1 for r in self.records if not str(r.get("description") or "").strip())

        if missing_title > 0 or missing_agency > 0 or missing_desc > 0:
            raise IngestionError(
                f"validation_failed_missing_fields:title={missing_title}:agency={missing_agency}:desc={missing_desc}"
            )

        sample = self.records[:5]
        safe_json_write(self.sample_checks_dir / f"sample_{total}.json", sample)
        self.log(
            f"VALIDATION OK @ {total}: unique_ids={unique_ids} missing_title={missing_title} "
            f"missing_agency={missing_agency} missing_desc={missing_desc}"
        )

    def _persist_master_files(self) -> None:
        safe_json_write(self.index_json_path, self.records)

        stats = {
            "updated_at": utc_now(),
            "total_pages_fetched": self.total_pages_fetched,
            "total_api_records_seen": self.total_api_records_seen,
            "total_records_stored": len(self.records),
            "duplicate_records": self.total_duplicates,
            "missing_fields": self.total_missing_fields,
            "stop_reason": self.stop_reason,
            "output_root": str(self.output_root),
        }
        safe_json_write(self.stats_path, stats)

    def run(self) -> dict[str, Any]:
        self.stop_reason = ""
        total_records_hint = 0

        for sort_value in self.sort_pool:
            self.log(f"SORT_START: {sort_value}")
            for keyword in self.keyword_pool:
                self.log(f"KEYWORD_START: sort={sort_value} keyword={keyword}")
                page = 1
                combo_signatures: set[str] = set()
                stagnant_pages = 0

                while True:
                    if self.args.max_pages > 0 and self.total_pages_fetched >= self.args.max_pages:
                        self.stop_reason = f"max_pages_reached:{self.args.max_pages}"
                        break
                    if self.args.max_records > 0 and len(self.records) >= self.args.max_records:
                        self.stop_reason = f"max_records_reached:{self.args.max_records}"
                        break
                    if self.args.max_pages_per_keyword > 0 and page > self.args.max_pages_per_keyword:
                        self.log(
                            f"KEYWORD_STOP_PAGE_LIMIT: sort={sort_value} keyword={keyword} page={page}"
                        )
                        break

                    payload = self._request_search_page(page, keyword=keyword, sort_value=sort_value)
                    rows = self._extract_rows(payload)
                    total_records_hint = max(total_records_hint, self._extract_total_records(payload))
                    self.total_pages_fetched += 1
                    self.total_api_records_seen += len(rows)

                    keyword_slug = re.sub(r"[^a-zA-Z0-9]+", "_", keyword)[:24] or "kw"
                    sort_slug = re.sub(r"[^a-zA-Z0-9_\-]+", "_", sort_value)[:24] or "sort"
                    page_file = self.raw_pages_dir / (
                        f"{sort_slug}_{keyword_slug}_page_{page:06d}_seq_{self.total_pages_fetched:06d}.json"
                    )
                    safe_json_write(page_file, payload)

                    self.log(f"PAGE_FETCHED: sort={sort_value} keyword={keyword} page={page}")
                    self.log(f"RECORDS_FOUND: {len(rows)}")
                    self.log(f"TOTAL_RECORDS_HINT: {total_records_hint}")

                    ids = [self._extract_notice_id(r) for r in rows if self._extract_notice_id(r)]
                    signature = "|".join(ids)
                    if signature and signature in combo_signatures:
                        self.log(
                            f"KEYWORD_STOP_REPEATED_PAGE: sort={sort_value} keyword={keyword} page={page}"
                        )
                        break
                    if signature:
                        combo_signatures.add(signature)
                        self.page_signatures.add(f"{sort_value}:{keyword}:{signature}")

                    if not rows:
                        self.log(f"KEYWORD_STOP_EMPTY_RESULTS: sort={sort_value} keyword={keyword} page={page}")
                        break

                    records_before = len(self.records)
                    new_rows: list[dict[str, Any]] = []
                    source_url = str(payload.get("_links", {}).get("self", {}).get("href") or SEARCH_URL)
                    for row in rows:
                        mapped = self._map_row(row, page_source_url=source_url)
                        if mapped is None:
                            self.total_missing_fields += 1
                            continue
                        notice_id = mapped["notice_id"]
                        if notice_id in self.seen_ids:
                            self.total_duplicates += 1
                            continue
                        self.seen_ids.add(notice_id)
                        self.records.append(mapped)
                        new_rows.append(mapped)

                        if self.args.max_records > 0 and len(self.records) >= self.args.max_records:
                            break

                    self._append_csv_rows(new_rows)

                    records_added = len(self.records) - records_before
                    if records_added == 0:
                        stagnant_pages += 1
                    else:
                        stagnant_pages = 0

                    if stagnant_pages >= self.args.max_stagnant_pages:
                        self.log(
                            f"KEYWORD_STOP_STAGNANT: sort={sort_value} keyword={keyword} page={page} "
                            f"stagnant_pages={stagnant_pages}"
                        )
                        break

                    if len(self.records) > 0 and len(self.records) % self.args.validate_every == 0:
                        self._validate_checkpoint()
                        self._persist_master_files()

                    if self.args.max_records > 0 and len(self.records) >= self.args.max_records:
                        self.stop_reason = f"max_records_reached:{self.args.max_records}"
                        break

                    page += 1
                    time.sleep(self.args.page_delay_seconds)

                self.log(f"KEYWORD_COMPLETE: sort={sort_value} keyword={keyword} records_total={len(self.records)}")

                if self.stop_reason:
                    break

            self.log(f"SORT_COMPLETE: {sort_value} records_total={len(self.records)}")
            if self.stop_reason:
                break

        if not self.stop_reason:
            self.stop_reason = "keyword_pool_exhausted"

        # Final validation + persistence
        self._validate_checkpoint()
        self._persist_master_files()

        result = {
            "total_pages": self.total_pages_fetched,
            "total_records": len(self.records),
            "duplicate_records": self.total_duplicates,
            "missing_fields": self.total_missing_fields,
            "total_records_hint": total_records_hint,
            "stop_reason": self.stop_reason,
            "output_root": str(self.output_root),
        }
        self.log(f"RUN_COMPLETE: {json.dumps(result, ensure_ascii=True)}")
        return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build local SAM.gov RFP knowledge base")
    parser.add_argument("--output-root", type=str, default=str(DEFAULT_OUTPUT_ROOT))
    parser.add_argument("--keywords", type=str, default="a")
    parser.add_argument(
        "--keyword-seeds",
        type=str,
        default="a,b,c,d,e,f,g,h,i,j,k,l,m,n,o,p,q,r,s,t,u,v,w,x,y,z,0,1,2,3,4,5,6,7,8,9",
    )
    parser.add_argument(
        "--sort-seeds",
        type=str,
        default="-modifiedDate,modifiedDate,-publishDate,publishDate,-responseDate,responseDate,title,-title",
    )
    parser.add_argument("--page-size", type=int, default=25)
    parser.add_argument("--max-pages", type=int, default=0)
    parser.add_argument("--max-pages-per-keyword", type=int, default=999)
    parser.add_argument("--max-records", type=int, default=48000)
    parser.add_argument("--max-stagnant-pages", type=int, default=40)
    parser.add_argument("--validate-every", type=int, default=100)
    parser.add_argument("--weak-description-threshold", type=int, default=40)
    parser.add_argument("--page-delay-seconds", type=float, default=0.25)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    builder = KnowledgeBaseBuilder(args)
    try:
        result = builder.run()
        print(json.dumps(result, indent=2, ensure_ascii=True))
    except Exception as exc:
        builder.log(f"RUN_FAILED: {type(exc).__name__}: {exc}")
        raise
    finally:
        builder.close()


if __name__ == "__main__":
    main()
