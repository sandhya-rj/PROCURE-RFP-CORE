#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
VECTOR_DB_PATH = ROOT / "vector_db" / "index.faiss"
VECTOR_METADATA_PATH = ROOT / "vector_db" / "metadata.json"
RAW_ROOT = ROOT / "data" / "rfp_raw"

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
TOP_K_CHUNKS = 20
TOP_K_RFPS = 5

TEST_QUERIES = [
    "cybersecurity services federal",
    "AI healthcare solution government",
    "infrastructure construction contract",
]


@dataclass
class RankedNotice:
    notice_id: str
    score: float
    top_chunks: list[str]
    files: list[str]
    reason: str
    avg_similarity: float
    max_similarity: float
    chunk_count: int


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_posted_date(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


def _find_notice_posted_date(notice_id: str) -> datetime | None:
    # Check most recent pipeline metadata first.
    parsed_metadata_candidates = [
        RAW_ROOT / notice_id / "metadata_v1.json",
        RAW_ROOT / notice_id / "metadata.json",
    ]
    for path in parsed_metadata_candidates:
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        date = _parse_posted_date(str(payload.get("posted_date") or payload.get("postedDate") or ""))
        if date:
            return date

    # Fallback to historical tree.
    for path in RAW_ROOT.rglob(f"{notice_id}/metadata.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        date = _parse_posted_date(str(payload.get("posted_date") or payload.get("postedDate") or ""))
        if date:
            return date
    return None


def _recency_boost(posted_date: datetime | None) -> float:
    if not posted_date:
        return 0.0
    age_days = (_utc_now() - posted_date).days
    if age_days <= 7:
        return 0.10
    if age_days <= 30:
        return 0.05
    return 0.0


def _load_vector_assets() -> tuple[faiss.Index, list[dict[str, Any]], SentenceTransformer]:
    if not VECTOR_DB_PATH.exists():
        raise FileNotFoundError(f"Missing FAISS index: {VECTOR_DB_PATH}")
    if not VECTOR_METADATA_PATH.exists():
        raise FileNotFoundError(f"Missing vector metadata: {VECTOR_METADATA_PATH}")

    index = faiss.read_index(str(VECTOR_DB_PATH))
    metadata_rows = json.loads(VECTOR_METADATA_PATH.read_text(encoding="utf-8"))
    model = SentenceTransformer(MODEL_NAME)
    return index, metadata_rows, model


def _retrieve_top_chunks(
    query: str,
    index: faiss.Index,
    metadata_rows: list[dict[str, Any]],
    model: SentenceTransformer,
    top_k: int,
) -> list[dict[str, Any]]:
    query_embedding = model.encode([query], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
    scores, indices = index.search(query_embedding, top_k)

    rows: list[dict[str, Any]] = []
    for score, idx in zip(scores[0].tolist(), indices[0].tolist()):
        if idx < 0 or idx >= len(metadata_rows):
            continue
        row = metadata_rows[idx]
        row_meta = row.get("metadata") or {}
        rows.append(
            {
                "notice_id": str(row_meta.get("notice_id") or row.get("notice_id") or "").strip(),
                "chunk_id": str(row_meta.get("chunk_id") or row.get("chunk_id") or "").strip(),
                "file_name": str(row_meta.get("file_name") or "").strip(),
                "token_count": int(row_meta.get("token_count") or 0),
                "text": str(row.get("text") or ""),
                "similarity": float(score),
            }
        )
    return rows


def _rank_notices(query: str, rows: list[dict[str, Any]]) -> list[RankedNotice]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        notice_id = row.get("notice_id")
        if notice_id:
            grouped[notice_id].append(row)

    ranked: list[RankedNotice] = []
    for notice_id, items in grouped.items():
        similarities = [float(item.get("similarity") or 0.0) for item in items]
        avg_similarity = sum(similarities) / len(similarities)
        max_similarity = max(similarities)
        chunk_count = len(items)

        base_score = (
            (0.5 * max_similarity)
            + (0.3 * avg_similarity)
            + (0.2 * math.log(chunk_count + 1))
        )

        posted_date = _find_notice_posted_date(notice_id)
        score = base_score + _recency_boost(posted_date)

        sorted_items = sorted(items, key=lambda row: row["similarity"], reverse=True)
        top_chunks = [re.sub(r"\s+", " ", entry["text"]).strip()[:220] for entry in sorted_items[:2]]
        files = sorted({entry["file_name"] for entry in sorted_items if entry.get("file_name")})

        reason = (
            f"High semantic match for '{query}' with max={max_similarity:.3f}, "
            f"avg={avg_similarity:.3f}, signals={chunk_count}"
        )

        ranked.append(
            RankedNotice(
                notice_id=notice_id,
                score=round(score, 6),
                top_chunks=top_chunks,
                files=files,
                reason=reason,
                avg_similarity=avg_similarity,
                max_similarity=max_similarity,
                chunk_count=chunk_count,
            )
        )

    ranked.sort(key=lambda row: row.score, reverse=True)
    deduped = []
    seen: set[str] = set()
    for row in ranked:
        if row.notice_id in seen:
            continue
        seen.add(row.notice_id)
        deduped.append(row)
        if len(deduped) >= TOP_K_RFPS:
            break
    return deduped


def _ranking_consistency(result_sets: list[list[RankedNotice]]) -> float:
    if len(result_sets) < 2:
        return 1.0
    similarities: list[float] = []
    for a, b in combinations(result_sets, 2):
        sa = {row.notice_id for row in a}
        sb = {row.notice_id for row in b}
        union = sa | sb
        if not union:
            similarities.append(1.0)
            continue
        similarities.append(len(sa & sb) / len(union))
    return round(sum(similarities) / len(similarities), 6) if similarities else 1.0


def _diversity_of_results(result_sets: list[list[RankedNotice]]) -> float:
    all_notice_ids: list[str] = []
    for rows in result_sets:
        all_notice_ids.extend(row.notice_id for row in rows)
    if not all_notice_ids:
        return 0.0
    unique_count = len(set(all_notice_ids))
    return round(unique_count / len(all_notice_ids), 6)


def run_ranked_queries() -> dict[str, Any]:
    index, metadata_rows, model = _load_vector_assets()

    query_times: list[float] = []
    all_ranked: list[list[RankedNotice]] = []
    output_by_query: dict[str, list[dict[str, Any]]] = {}
    all_top_scores: list[float] = []

    for query in TEST_QUERIES:
        started = time.perf_counter()
        top_chunks = _retrieve_top_chunks(
            query=query,
            index=index,
            metadata_rows=metadata_rows,
            model=model,
            top_k=TOP_K_CHUNKS,
        )
        ranked = _rank_notices(query, top_chunks)
        elapsed = time.perf_counter() - started

        query_times.append(elapsed)
        all_ranked.append(ranked)
        all_top_scores.extend(row.score for row in ranked)

        output_by_query[query] = [
            {
                "notice_id": row.notice_id,
                "score": row.score,
                "top_chunks": row.top_chunks,
                "files": row.files,
                "reason": row.reason,
            }
            for row in ranked
        ]

    top_scores_distribution = {
        "min": round(min(all_top_scores), 6) if all_top_scores else 0.0,
        "max": round(max(all_top_scores), 6) if all_top_scores else 0.0,
        "avg": round(sum(all_top_scores) / len(all_top_scores), 6) if all_top_scores else 0.0,
    }

    metrics = {
        "avg_query_time": round(sum(query_times) / len(query_times), 6) if query_times else 0.0,
        "ranking_consistency": _ranking_consistency(all_ranked),
        "top_scores_distribution": top_scores_distribution,
        "diversity_of_results": _diversity_of_results(all_ranked),
    }

    return {
        "queries": output_by_query,
        "metrics": metrics,
        "retrieval_top_k_chunks": TOP_K_CHUNKS,
        "ranking_top_k_notices": TOP_K_RFPS,
        "generated_at": _utc_now().isoformat(),
    }


def main() -> None:
    output = run_ranked_queries()
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
