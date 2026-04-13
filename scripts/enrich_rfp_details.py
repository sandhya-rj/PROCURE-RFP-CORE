#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import random
import re
import time
from pathlib import Path
from typing import Any

import httpx


DETAIL_URL_TEMPLATE = "https://sam.gov/api/prod/opps/v2/opportunities/{notice_id}"
PLACEHOLDER_VALUES = {"", "n/a", "na", "none", "not available", "description unavailable"}


def clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def norm(value: str) -> str:
    return clean_text(value).lower()


def meaningful(text: str, min_chars: int, min_words: int) -> bool:
    t = clean_text(text)
    if not t:
        return False
    if norm(t) in PLACEHOLDER_VALUES:
        return False
    if len(t) < min_chars:
        return False
    if len(re.findall(r"[A-Za-z0-9]+", t)) < min_words:
        return False
    return True


def extract_type_value(row: dict[str, Any]) -> str:
    typ = row.get("type")
    if isinstance(typ, dict):
        return str(typ.get("value") or typ.get("code") or "").strip()
    if isinstance(typ, str):
        return typ.strip()
    return ""


def classify_bucket(type_value: str, title: str) -> str:
    tv = norm(type_value)
    tt = norm(title)
    combined = f"{tv} {tt}"
    if "source sought" in combined or "sources sought" in combined:
        return "Sources Sought"
    if "presolicitation" in combined or "pre-solicitation" in combined:
        return "Presolicitation"
    if "combined synopsis" in combined:
        return "Combined Synopsis"
    if "award notice" in combined or re.search(r"\baward\b", tv):
        return "Award Notice"
    if "solicitation" in combined or re.search(r"\brfp\b|\brfq\b|\brfi\b", tt):
        return "Solicitation"
    return "Other"


def collect_requirements(text: str, max_items: int = 25) -> str:
    chunks = re.split(r"(?<=[.;])\s+|\n+", text)
    patterns = [
        r"\bshall\b",
        r"\bmust\b",
        r"\brequired\b",
        r"\brequirement[s]?\b",
        r"\bdeliverable[s]?\b",
        r"\bperformance\b",
        r"\bcompliance\b",
        r"\bminimum\b",
    ]
    compiled = re.compile("|".join(patterns), flags=re.IGNORECASE)
    selected: list[str] = []
    for c in chunks:
        s = clean_text(c)
        if not s:
            continue
        if compiled.search(s):
            selected.append(s)
        if len(selected) >= max_items:
            break
    return "\n".join(selected)


def detect_scope(text: str) -> str:
    m = re.search(
        r"(scope of work|statement of work|objective|background|purpose)\s*[:\-]?\s*(.{80,1200})",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return ""
    return clean_text(m.group(2))


def extract_raw_row_content(row: dict[str, Any]) -> str:
    pieces: list[str] = []
    descs = row.get("descriptions")
    if isinstance(descs, list):
        for d in descs:
            if not isinstance(d, dict):
                continue
            for key in ("content", "body", "description"):
                val = str(d.get(key) or "").strip()
                if val:
                    pieces.append(val)

    solicitation = row.get("solicitation")
    if isinstance(solicitation, dict):
        for key in ("description", "summary", "title"):
            val = str(solicitation.get(key) or "").strip()
            if val:
                pieces.append(val)

    for key in ("description", "synopsis"):
        val = str(row.get(key) or "").strip()
        if val:
            pieces.append(val)

    return clean_text("\n".join(pieces))


def build_raw_lookup(raw_pages_dir: Path) -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    for page_file in sorted(raw_pages_dir.glob("*.json")):
        try:
            payload = json.loads(page_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        rows = payload.get("_embedded", {}).get("results", [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            notice_id = str(
                row.get("noticeId")
                or row.get("opportunityId")
                or row.get("_id")
                or row.get("id")
                or ""
            ).strip()
            if not notice_id:
                continue
            lookup[notice_id] = {
                "raw_content": extract_raw_row_content(row),
                "notice_type_value": extract_type_value(row),
            }
    return lookup


def fetch_detail_json(client: httpx.Client, notice_id: str) -> dict[str, Any] | None:
    params = {
        "api_key": "null",
        "random": str(int(time.time() * 1000) + random.randint(0, 9999)),
    }
    headers = {
        "accept": "application/hal+json, application/json, text/plain, */*",
        "user-agent": "Mozilla/5.0",
    }
    try:
        resp = client.get(DETAIL_URL_TEMPLATE.format(notice_id=notice_id), params=params, headers=headers)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if isinstance(data, dict):
            return data
        return None
    except Exception:
        return None


def extract_detail_content(payload: dict[str, Any]) -> str:
    pieces: list[str] = []
    for key in ("description", "synopsis", "title"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            pieces.append(val)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    for k in ("content", "body", "description"):
                        s = str(item.get(k) or "").strip()
                        if s:
                            pieces.append(s)

    additional = payload.get("additionalInfo")
    if isinstance(additional, dict):
        for key in ("description", "details", "synopsis"):
            val = str(additional.get(key) or "").strip()
            if val:
                pieces.append(val)

    return clean_text("\n".join(pieces))


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich RFP index with detailed content")
    parser.add_argument("--kb-root", type=str, default=str(Path.home() / "Desktop" / "RFP_KNOWLEDGE_BASE"))
    parser.add_argument("--min-meaningful-chars", type=int, default=200)
    parser.add_argument("--min-meaningful-words", type=int, default=50)
    parser.add_argument("--probe-count", type=int, default=3)
    parser.add_argument("--sample-output-count", type=int, default=5)
    args = parser.parse_args()

    kb_root = Path(args.kb_root).expanduser()
    index_path = kb_root / "rfp_index.json"
    raw_pages_dir = kb_root / "raw_pages"
    enriched_path = kb_root / "rfp_index_enriched.json"
    report_path = kb_root / "enrichment_report.json"
    probe_path = kb_root / "detail_probe_samples.json"

    records = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("rfp_index.json must contain a list")

    raw_lookup = build_raw_lookup(raw_pages_dir)

    client = httpx.Client(timeout=45, follow_redirects=True)
    detail_fetch_attempted = 0
    detail_fetch_succeeded = 0

    enriched_records: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        notice_id = str(rec.get("notice_id") or "").strip()
        title = str(rec.get("title") or "").strip()
        from_raw = raw_lookup.get(notice_id, {})
        notice_type_value = str(from_raw.get("notice_type_value") or "")
        notice_type_bucket = classify_bucket(notice_type_value, title)

        base_text = clean_text(from_raw.get("raw_content") or "")
        if not base_text:
            base_text = clean_text(str(rec.get("full_description") or "") + " " + str(rec.get("description") or ""))

        detail_payload = None
        if (
            notice_type_bucket == "Solicitation"
            and not meaningful(base_text, args.min_meaningful_chars, args.min_meaningful_words)
        ):
            detail_fetch_attempted += 1
            detail_payload = fetch_detail_json(client, notice_id)
            if detail_payload:
                detail_fetch_succeeded += 1
                detail_text = extract_detail_content(detail_payload)
                if len(detail_text) > len(base_text):
                    base_text = detail_text

        requirements_text = collect_requirements(base_text)
        scope_text = detect_scope(base_text)
        content_length = len(base_text)
        word_count = len(re.findall(r"[A-Za-z0-9]+", base_text))
        has_meaningful_content = meaningful(base_text, args.min_meaningful_chars, args.min_meaningful_words)

        out = dict(rec)
        out["notice_type_value"] = notice_type_value
        out["notice_type_bucket"] = notice_type_bucket
        out["full_description"] = base_text
        out["requirements_text"] = requirements_text
        out["scope_text"] = scope_text
        out["content_length"] = content_length
        out["word_count"] = word_count
        out["has_meaningful_content"] = has_meaningful_content
        enriched_records.append(out)

    client.close()

    enriched_path.write_text(json.dumps(enriched_records, indent=2, ensure_ascii=True), encoding="utf-8")

    meaningful_count = sum(1 for r in enriched_records if r.get("has_meaningful_content") is True)
    over_200 = sum(1 for r in enriched_records if int(r.get("content_length") or 0) > 200)
    over_50_words = sum(1 for r in enriched_records if int(r.get("word_count") or 0) > 50)

    sample_enriched = [
        {
            "notice_id": r.get("notice_id"),
            "title": r.get("title"),
            "notice_type_bucket": r.get("notice_type_bucket"),
            "content_length": r.get("content_length"),
            "word_count": r.get("word_count"),
            "full_description": (str(r.get("full_description") or "")[:1000]),
        }
        for r in enriched_records
        if r.get("has_meaningful_content") is True
    ][: args.sample_output_count]

    random.seed(42)
    probe_candidates = [r for r in enriched_records if str(r.get("notice_id") or "")]
    probe_records = random.sample(probe_candidates, min(args.probe_count, len(probe_candidates))) if probe_candidates else []

    probe_results: list[dict[str, Any]] = []
    probe_client = httpx.Client(timeout=45, follow_redirects=True)
    for p in probe_records:
        notice_id = str(p.get("notice_id"))
        payload = fetch_detail_json(probe_client, notice_id)
        extracted = extract_detail_content(payload or {}) if payload else ""
        probe_results.append(
            {
                "notice_id": notice_id,
                "detail_url": DETAIL_URL_TEMPLATE.format(notice_id=notice_id),
                "status": "ok" if payload else "missing",
                "detail_json": payload,
                "extracted_text_preview": extracted[:1200],
                "extracted_text_length": len(extracted),
            }
        )
    probe_client.close()
    probe_path.write_text(json.dumps(probe_results, indent=2, ensure_ascii=True), encoding="utf-8")

    report = {
        "input_records": len(records),
        "enriched_records": len(enriched_records),
        "raw_lookup_records": len(raw_lookup),
        "detail_fetch_attempted": detail_fetch_attempted,
        "detail_fetch_succeeded": detail_fetch_succeeded,
        "meaningful_content_records": meaningful_count,
        "content_length_gt_200": over_200,
        "word_count_gt_50": over_50_words,
        "sample_enriched_descriptions": sample_enriched,
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
