#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path
from typing import Any


TYPE_BUCKETS = [
    "Solicitation",
    "Sources Sought",
    "Presolicitation",
    "Combined Synopsis",
    "Award Notice",
    "Other",
]

NOISE_BUCKETS = {"Sources Sought", "Presolicitation", "Award Notice", "Other", "Combined Synopsis"}

PLACEHOLDER_DESCRIPTIONS = {
    "n/a",
    "na",
    "none",
    "not available",
    "no description",
    "description unavailable",
}


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def strip_html(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value or "")


def classify_notice_type(type_value: str, title: str) -> str:
    t = normalize(type_value)
    ttl = normalize(title)
    combined = f"{t} {ttl}"

    if "source sought" in combined or "sources sought" in combined:
        return "Sources Sought"
    if "presolicitation" in combined or "pre-solicitation" in combined:
        return "Presolicitation"
    if "award notice" in combined or re.search(r"\baward\b", t):
        return "Award Notice"
    if "combined synopsis" in combined:
        return "Combined Synopsis"
    if "solicitation" in combined or re.search(r"\brfp\b|\brfq\b|\brfi\b", ttl):
        return "Solicitation"
    return "Other"


def meaningful_description(desc: str, min_chars: int, min_words: int) -> bool:
    cleaned = normalize(strip_html(desc))
    if not cleaned:
        return False
    if cleaned in PLACEHOLDER_DESCRIPTIONS:
        return False
    if len(cleaned) < min_chars:
        return False
    words = re.findall(r"[a-zA-Z0-9]+", cleaned)
    if len(words) < min_words:
        return False
    return True


def extract_type_map(raw_pages_dir: Path) -> dict[str, str]:
    type_map: dict[str, str] = {}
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

            typ = row.get("type")
            type_value = ""
            if isinstance(typ, dict):
                type_value = str(typ.get("value") or typ.get("code") or "").strip()
            elif isinstance(typ, str):
                type_value = typ.strip()

            if type_value:
                type_map[notice_id] = type_value
    return type_map


def bucket_percentages(records: list[dict[str, Any]]) -> dict[str, float]:
    total = len(records)
    if total == 0:
        return {k: 0.0 for k in TYPE_BUCKETS}

    counts = {k: 0 for k in TYPE_BUCKETS}
    for rec in records:
        bucket = rec.get("notice_type_bucket", "Other")
        if bucket not in counts:
            bucket = "Other"
        counts[bucket] += 1

    return {k: round((counts[k] * 100.0) / total, 2) for k in TYPE_BUCKETS}


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze and filter RFP data quality")
    parser.add_argument(
        "--kb-root",
        type=str,
        default=str(Path.home() / "Desktop" / "RFP_KNOWLEDGE_BASE"),
    )
    parser.add_argument("--sample-size", type=int, default=100)
    parser.add_argument("--sample-seed", type=int, default=42)
    parser.add_argument("--min-desc-chars", type=int, default=120)
    parser.add_argument("--min-desc-words", type=int, default=20)
    parser.add_argument("--input-file", type=str, default="rfp_index_enriched.json")
    parser.add_argument("--output-file", type=str, default="rfp_index_clean_v2.json")
    args = parser.parse_args()

    kb_root = Path(args.kb_root).expanduser()
    raw_pages_dir = kb_root / "raw_pages"
    index_path = kb_root / args.input_file
    if not index_path.exists():
        index_path = kb_root / "rfp_index.json"
    clean_path = kb_root / args.output_file
    report_path = kb_root / "data_quality_report.json"

    records = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("rfp_index.json is not a list")

    type_map = extract_type_map(raw_pages_dir)

    enriched: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        notice_id = str(rec.get("notice_id") or "").strip()
        title = str(rec.get("title") or "")
        desc = str(rec.get("description") or "")
        full_desc = str(rec.get("full_description") or "")
        merged_desc = " ".join(part for part in [full_desc, desc] if part).strip()

        notice_type_value = str(rec.get("notice_type_value") or type_map.get(notice_id, ""))
        bucket = str(rec.get("notice_type_bucket") or classify_notice_type(notice_type_value, title))

        row = dict(rec)
        row["notice_type_value"] = notice_type_value
        row["notice_type_bucket"] = bucket
        is_meaningful_from_enrichment = rec.get("has_meaningful_content")
        if isinstance(is_meaningful_from_enrichment, bool):
            row["is_meaningful_description"] = is_meaningful_from_enrichment
        else:
            row["is_meaningful_description"] = meaningful_description(
                merged_desc,
                min_chars=args.min_desc_chars,
                min_words=args.min_desc_words,
            )
        enriched.append(row)

    random.seed(args.sample_seed)
    sample_size = min(args.sample_size, len(enriched))
    sample_records = random.sample(enriched, sample_size) if sample_size > 0 else []

    sample_counts = {k: 0 for k in TYPE_BUCKETS}
    for rec in sample_records:
        bucket = rec.get("notice_type_bucket", "Other")
        sample_counts[bucket if bucket in sample_counts else "Other"] += 1

    clean_records = [
        rec
        for rec in enriched
        if rec.get("notice_type_bucket") == "Solicitation"
        and rec.get("is_meaningful_description") is True
    ]

    clean_path.write_text(json.dumps(clean_records, indent=2, ensure_ascii=True), encoding="utf-8")

    total = len(enriched)
    kept = len(clean_records)
    reduction_pct = round(((total - kept) * 100.0) / total, 2) if total else 0.0
    ten_clean = clean_records[:10]

    report = {
        "input_records": total,
        "clean_records": kept,
        "reduction_pct": reduction_pct,
        "sample_size": sample_size,
        "sample_type_counts": sample_counts,
        "sample_type_percentages": {
            k: round((sample_counts[k] * 100.0) / sample_size, 2) if sample_size else 0.0
            for k in TYPE_BUCKETS
        },
        "full_dataset_type_percentages": bucket_percentages(enriched),
        "clean_sample_10": [
            {
                "notice_id": rec.get("notice_id"),
                "title": rec.get("title"),
                "notice_type_value": rec.get("notice_type_value"),
                "notice_type_bucket": rec.get("notice_type_bucket"),
            }
            for rec in ten_clean
        ],
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()