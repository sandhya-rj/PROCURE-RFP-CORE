#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import pickle
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import faiss
from sentence_transformers import SentenceTransformer

try:
    from tqdm import tqdm
except Exception:
    tqdm = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import RFP_DATA_PATH, VECTOR_DB_PATH

EMBED_MODEL_NAME = "all-MiniLM-L6-v2"
TEST_QUERIES = [
    "construction contract requirements",
    "IT services procurement",
    "security clearance requirements",
]


class Color:
    GREEN = "\033[92m"
    RED = "\033[91m"
    YELLOW = "\033[93m"
    RESET = "\033[0m"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _to_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _log(msg: str, verbose: bool = True, color: str | None = None) -> None:
    if not verbose:
        return
    if color:
        print(f"{color}{msg}{Color.RESET}", flush=True)
    else:
        print(msg, flush=True)


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def _validate_notice_dir(notice_dir: Path) -> dict[str, Any]:
    metadata_path = notice_dir / "metadata.json"
    summary_path = notice_dir / "summary.json"
    description_path = notice_dir / "description.txt"
    attachments_dir = notice_dir / "attachments"

    metadata = _load_json(metadata_path)
    summary = _load_json(summary_path)
    description = ""
    if description_path.exists():
        try:
            description = _clean(description_path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            description = ""

    has_metadata = metadata is not None
    has_summary = summary is not None
    has_description = description_path.exists()
    description_ok = len(description) > 100

    # metadata quality checks
    notice_id_val = str(
        (metadata or {}).get("notice_id")
        or (metadata or {}).get("noticeId")
        or (metadata or {}).get("opportunity_id")
        or (metadata or {}).get("opportunityId")
        or ""
    ).strip()
    title_val = str((metadata or {}).get("title") or (metadata or {}).get("solicitationTitle") or "").strip()
    agency_val = str(
        (metadata or {}).get("agency")
        or (metadata or {}).get("organizationName")
        or (metadata or {}).get("fullParentPathName")
        or ""
    ).strip()

    metadata_quality_ok = bool(notice_id_val and title_val and agency_val)

    has_attachment = bool((summary or {}).get("has_attachment") is True)

    original_zip_exists = (attachments_dir / "original.zip").exists()
    extracted_files_count = 0
    if attachments_dir.exists():
        for p in attachments_dir.rglob("*"):
            if not p.is_file():
                continue
            if p.name == "original.zip" or p.name.endswith(".part"):
                continue
            extracted_files_count += 1

    attachment_downloaded = original_zip_exists
    extraction_ok = extracted_files_count > 0

    return {
        "notice_id": notice_dir.name,
        "has_metadata": has_metadata,
        "has_summary": has_summary,
        "has_description": has_description,
        "description_len": len(description),
        "description_ok": description_ok,
        "metadata_quality_ok": metadata_quality_ok,
        "has_attachment": has_attachment,
        "attachment_downloaded": attachment_downloaded,
        "extraction_ok": extraction_ok,
    }


def _scan_dataset(data_root: Path, sample_size: int, verbose: bool) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    details: list[dict[str, Any]] = []

    if not data_root.exists():
        warnings.append(f"Data path not found: {data_root}")
        stats = {
            "total_notices": 0,
            "valid_notices": 0,
            "missing_metadata": 0,
            "missing_description": 0,
            "attachments_expected": 0,
            "attachments_downloaded": 0,
            "attachment_failures": 0,
            "avg_description_length": 0,
        }
        return stats, details, warnings

    notice_dirs = [p for p in data_root.iterdir() if p.is_dir()]
    notice_dirs.sort(key=lambda p: p.name)
    if sample_size > 0:
        notice_dirs = notice_dirs[:sample_size]

    iterator = notice_dirs
    if tqdm is not None:
        iterator = tqdm(notice_dirs, desc="Validating notices", unit="notice")

    for notice_dir in iterator:
        item = _validate_notice_dir(notice_dir)
        details.append(item)

    total_notices = len(details)
    missing_metadata = sum(1 for d in details if not d["has_metadata"])
    missing_description = sum(1 for d in details if not d["has_description"] or not d["description_ok"])
    attachments_expected = sum(1 for d in details if d["has_attachment"])
    attachments_downloaded = sum(1 for d in details if d["has_attachment"] and d["attachment_downloaded"])
    attachment_failures = sum(
        1
        for d in details
        if d["has_attachment"] and (not d["attachment_downloaded"] or not d["extraction_ok"])
    )

    valid_notices = sum(
        1
        for d in details
        if d["has_metadata"] and d["has_summary"] and d["has_description"] and d["description_ok"] and d["metadata_quality_ok"]
    )

    avg_description_length = 0
    if total_notices:
        avg_description_length = round(sum(d["description_len"] for d in details) / total_notices, 2)

    stats = {
        "total_notices": total_notices,
        "valid_notices": valid_notices,
        "missing_metadata": missing_metadata,
        "missing_description": missing_description,
        "attachments_expected": attachments_expected,
        "attachments_downloaded": attachments_downloaded,
        "attachment_failures": attachment_failures,
        "avg_description_length": avg_description_length,
    }

    _log(f"Dataset validation complete: {stats}", verbose=verbose, color=Color.GREEN)
    return stats, details, warnings


def _validate_vector_store(vector_dir: Path, verbose: bool) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    index_path = vector_dir / "index.faiss"
    metadata_path = vector_dir / "metadata.pkl"

    if not index_path.exists() or not metadata_path.exists():
        warnings.append("Vector store files are missing (index.faiss / metadata.pkl)")
        return {
            "total_vectors": 0,
            "unique_notice_ids": 0,
            "avg_chunks_per_notice": 0,
            "retrieval_tests": {},
        }, warnings

    try:
        index = faiss.read_index(str(index_path))
        with metadata_path.open("rb") as f:
            meta = pickle.load(f)
        metadata = meta if isinstance(meta, list) else []
    except Exception as exc:
        warnings.append(f"Vector store load failed: {type(exc).__name__}")
        return {
            "total_vectors": 0,
            "unique_notice_ids": 0,
            "avg_chunks_per_notice": 0,
            "retrieval_tests": {},
        }, warnings

    total_vectors = int(index.ntotal)
    notice_ids = [str(row.get("notice_id") or "") for row in metadata if isinstance(row, dict)]
    notice_ids = [n for n in notice_ids if n]
    unique_notice_ids = len(set(notice_ids))

    avg_chunks = 0
    if unique_notice_ids:
        avg_chunks = round(total_vectors / unique_notice_ids, 2)

    retrieval_tests: dict[str, list[dict[str, Any]]] = {}
    if total_vectors > 0 and metadata:
        model = SentenceTransformer(EMBED_MODEL_NAME)
        for query in TEST_QUERIES:
            q = model.encode([query], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
            _, idxs = index.search(q, min(3, total_vectors))
            rows: list[dict[str, Any]] = []
            for idx in idxs[0].tolist():
                if idx < 0 or idx >= len(metadata):
                    continue
                row = metadata[idx]
                rows.append(
                    {
                        "notice_id": row.get("notice_id"),
                        "source": row.get("source"),
                        "file_name": row.get("file_name"),
                        "text_preview": _clean(str(row.get("text") or ""))[:180],
                    }
                )
            retrieval_tests[query] = rows

    stats = {
        "total_vectors": total_vectors,
        "unique_notice_ids": unique_notice_ids,
        "avg_chunks_per_notice": avg_chunks,
        "retrieval_tests": retrieval_tests,
    }

    _log(
        f"Vector validation complete: vectors={total_vectors}, unique_notice_ids={unique_notice_ids}, avg_chunks={avg_chunks}",
        verbose=verbose,
        color=Color.GREEN,
    )
    return stats, warnings


def _build_coverage_report(dataset_stats: dict[str, Any], vector_stats: dict[str, Any], details: list[dict[str, Any]]) -> dict[str, Any]:
    total_notices = int(dataset_stats.get("total_notices") or 0)
    vectorized_notices = int(vector_stats.get("unique_notice_ids") or 0)

    coverage_percentage = round((vectorized_notices / total_notices) * 100.0, 2) if total_notices else 0.0

    attachments_expected = int(dataset_stats.get("attachments_expected") or 0)
    attachments_downloaded = int(dataset_stats.get("attachments_downloaded") or 0)
    attachment_coverage = round((attachments_downloaded / attachments_expected) * 100.0, 2) if attachments_expected else 0.0

    text_only_notices = sum(1 for d in details if not d.get("has_attachment") and d.get("description_ok"))
    text_only_coverage = round((text_only_notices / total_notices) * 100.0, 2) if total_notices else 0.0

    return {
        "total_notices_ingested": total_notices,
        "vectorized_notices": vectorized_notices,
        "coverage_percentage": coverage_percentage,
        "attachment_coverage": attachment_coverage,
        "text_only_coverage": text_only_coverage,
    }


def _collect_fail_warnings(dataset_stats: dict[str, Any], coverage: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    total_notices = int(dataset_stats.get("total_notices") or 0)
    attachments_expected = int(dataset_stats.get("attachments_expected") or 0)

    coverage_percentage = float(coverage.get("coverage_percentage") or 0.0)
    if coverage_percentage < 70.0:
        warnings.append("coverage < 70%")

    missing_description = int(dataset_stats.get("missing_description") or 0)
    missing_desc_rate = (missing_description / total_notices) if total_notices else 0.0
    if missing_desc_rate > 0.20:
        warnings.append("missing descriptions > 20%")

    attachment_failures = int(dataset_stats.get("attachment_failures") or 0)
    attachment_failure_rate = (attachment_failures / attachments_expected) if attachments_expected else 0.0
    if attachment_failure_rate > 0.30:
        warnings.append("attachment failure rate > 30%")

    return warnings


def _write_report(report_path: Path, payload: dict[str, Any]) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate RFP dataset and vector store quality")
    parser.add_argument("--sample-size", type=int, default=0, help="Limit notices scanned (0 means all)")
    parser.add_argument("--verbose", default="true", help="true/false")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    verbose = _to_bool(args.verbose)

    data_root = Path(RFP_DATA_PATH)
    vector_root = ROOT / VECTOR_DB_PATH

    dataset_stats, details, dataset_warnings = _scan_dataset(data_root, int(args.sample_size), verbose)
    vector_stats, vector_warnings = _validate_vector_store(vector_root, verbose)
    coverage = _build_coverage_report(dataset_stats, vector_stats, details)

    fail_warnings = _collect_fail_warnings(dataset_stats, coverage)

    full_report = {
        "generated_at": _utc_now(),
        "dataset_stats": dataset_stats,
        "vector_stats": {
            "total_vectors": vector_stats.get("total_vectors"),
            "unique_notice_ids": vector_stats.get("unique_notice_ids"),
            "avg_chunks_per_notice": vector_stats.get("avg_chunks_per_notice"),
        },
        "retrieval_tests": vector_stats.get("retrieval_tests") or {},
        "coverage_report": coverage,
        "warnings": dataset_warnings + vector_warnings + fail_warnings,
    }

    report_path = ROOT / "reports" / "rfp_coverage_report.json"
    _write_report(report_path, full_report)

    # Print retrieval sample output for demo visibility.
    if verbose:
        for query, rows in (vector_stats.get("retrieval_tests") or {}).items():
            _log(f"\nRetrieval test: {query}", verbose=True)
            for i, row in enumerate(rows, start=1):
                _log(f"  {i}. notice_id={row.get('notice_id')} source={row.get('source')} file={row.get('file_name')}")

    if full_report["warnings"]:
        for w in full_report["warnings"]:
            _log(f"WARNING: {w}", verbose=True, color=Color.YELLOW)
    else:
        _log("No fail-condition warnings detected.", verbose=True, color=Color.GREEN)

    _log(f"Coverage report written to: {report_path}", verbose=True, color=Color.GREEN)
    print(json.dumps(full_report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
