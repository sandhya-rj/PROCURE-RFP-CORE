#!/usr/bin/env python3
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
PARSED_ROOT = ROOT / "data" / "rfp_parsed"
VECTOR_ROOT = ROOT / "vector_db"
FAISS_PATH = VECTOR_ROOT / "index.faiss"
METADATA_PATH = VECTOR_ROOT / "metadata.json"

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MAX_CHUNKS = 2000
BATCH_SIZE = 64
PARALLEL_WORKERS = 4
TEST_QUERY = "cybersecurity services federal contract"


@dataclass
class ChunkRecord:
    chunk_id: str
    notice_id: str
    file_name: str
    token_count: int
    text: str
    metadata: dict[str, Any]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_chunk_file(chunks_path: Path) -> list[ChunkRecord]:
    notice_id = chunks_path.parent.name
    try:
        rows = json.loads(chunks_path.read_text(encoding="utf-8"))
    except Exception:
        return []

    loaded: list[ChunkRecord] = []
    for idx, row in enumerate(rows):
        text = str(row.get("text") or "").strip()
        if not text:
            continue

        chunk_id = str(row.get("chunk_id") or f"{notice_id}:chunk:{idx}")
        file_name = str(row.get("file_name") or "")
        token_count = int(row.get("token_count") or 0)

        metadata = {
            "notice_id": notice_id,
            "chunk_id": chunk_id,
            "file_name": file_name,
            "token_count": token_count,
        }
        loaded.append(
            ChunkRecord(
                chunk_id=chunk_id,
                notice_id=notice_id,
                file_name=file_name,
                token_count=token_count,
                text=text,
                metadata=metadata,
            )
        )
    return loaded


def _load_chunks(max_chunks: int) -> list[ChunkRecord]:
    chunk_files = sorted(PARSED_ROOT.rglob("chunks.json"))

    records: list[ChunkRecord] = []
    with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as executor:
        futures = [executor.submit(_load_chunk_file, path) for path in chunk_files]
        for future in as_completed(futures):
            records.extend(future.result())
            if len(records) >= max_chunks:
                break

    records.sort(key=lambda row: (row.notice_id, row.chunk_id))
    return records[:max_chunks]


def _batches[T](values: list[T], batch_size: int) -> list[list[T]]:
    return [values[i : i + batch_size] for i in range(0, len(values), batch_size)]


def _folder_size_bytes(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except Exception:
                continue
    return total


def build_index() -> dict[str, Any]:
    VECTOR_ROOT.mkdir(parents=True, exist_ok=True)

    chunks = _load_chunks(MAX_CHUNKS)
    if not chunks:
        return {
            "total_chunks_indexed": 0,
            "avg_embedding_time": 0.0,
            "db_size": 0,
            "query_latency": 0.0,
            "sample_query_results": [],
            "error": "no_chunks_found",
        }

    model = SentenceTransformer(MODEL_NAME)

    indexed_entries: list[dict[str, Any]] = []
    total_embed_time = 0.0
    all_vectors: list[np.ndarray] = []

    for batch in _batches(chunks, BATCH_SIZE):
        texts = [row.text for row in batch]
        ids = [row.chunk_id for row in batch]
        metadatas = [row.metadata for row in batch]

        started = time.perf_counter()
        vectors = model.encode(
            texts,
            batch_size=BATCH_SIZE,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        batch_seconds = time.perf_counter() - started
        total_embed_time += batch_seconds

        vector_list = vectors.tolist()
        all_vectors.append(vectors.astype("float32"))

        for row, embedding in zip(batch, vector_list):
            indexed_entries.append(
                {
                    "embedding": embedding,
                    "text": row.text,
                    "notice_id": row.notice_id,
                    "chunk_id": row.chunk_id,
                    "metadata": row.metadata,
                }
            )

    vector_matrix = np.vstack(all_vectors).astype("float32") if all_vectors else np.zeros((0, 384), dtype="float32")
    dimension = int(vector_matrix.shape[1]) if vector_matrix.size else 384
    index = faiss.IndexFlatIP(dimension)
    if vector_matrix.size:
        index.add(vector_matrix)
    faiss.write_index(index, str(FAISS_PATH))

    METADATA_PATH.write_text(json.dumps(indexed_entries, indent=2), encoding="utf-8")

    search_started = time.perf_counter()
    query_vector = model.encode([TEST_QUERY], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
    scores, indices = index.search(query_vector, 5)
    query_latency = time.perf_counter() - search_started

    sample_results: list[dict[str, Any]] = []
    for score, idx in zip(scores[0].tolist(), indices[0].tolist()):
        if idx < 0 or idx >= len(indexed_entries):
            continue
        entry = indexed_entries[idx]
        sample_results.append(
            {
                "text": str(entry.get("text") or "")[:400],
                "metadata": entry.get("metadata") or {},
                "distance": float(1.0 - score),
                "similarity": float(score),
            }
        )

    total_chunks = len(chunks)
    avg_embedding_time = total_embed_time / total_chunks if total_chunks else 0.0
    db_size = _folder_size_bytes(VECTOR_ROOT)

    return {
        "total_chunks_indexed": total_chunks,
        "avg_embedding_time": round(avg_embedding_time, 6),
        "db_size": db_size,
        "query_latency": round(query_latency, 6),
        "sample_query_results": sample_results,
        "index_path": str(FAISS_PATH),
        "embedding_model": MODEL_NAME,
        "batch_size": BATCH_SIZE,
        "parallel_workers": PARALLEL_WORKERS,
        "generated_at": _utc_now(),
    }


def search(query: str, top_k: int = 5) -> list[dict[str, Any]]:
    if not FAISS_PATH.exists() or not METADATA_PATH.exists():
        return []

    model = SentenceTransformer(MODEL_NAME)
    index = faiss.read_index(str(FAISS_PATH))
    metadata_rows = json.loads(METADATA_PATH.read_text(encoding="utf-8"))

    query_vector = model.encode([query], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
    scores, indices = index.search(query_vector, top_k)

    output: list[dict[str, Any]] = []
    for score, idx in zip(scores[0].tolist(), indices[0].tolist()):
        if idx < 0 or idx >= len(metadata_rows):
            continue
        row = metadata_rows[idx]
        output.append(
            {
                "text": row.get("text") or "",
                "metadata": row.get("metadata") or {},
                "distance": float(1.0 - score),
                "similarity": float(score),
            }
        )
    return output


def main() -> None:
    metrics = build_index()
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
