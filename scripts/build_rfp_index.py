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
import fitz
from docx import Document
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import RFP_DATA_PATH, VECTOR_DB_PATH

EMBED_MODEL = "all-MiniLM-L6-v2"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _read_text_file(path: Path) -> str:
    try:
        return _clean(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return ""


def _read_pdf(path: Path) -> str:
    try:
        doc = fitz.open(path)
        chunks = [page.get_text("text") for page in doc]
        doc.close()
        return _clean("\n".join(chunks))
    except Exception:
        return ""


def _read_docx(path: Path) -> str:
    try:
        document = Document(path)
        return _clean("\n".join(p.text for p in document.paragraphs))
    except Exception:
        return ""


def _read_attachment_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".csv", ".log"}:
        return _read_text_file(path)
    if suffix == ".json":
        try:
            payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            return _clean(json.dumps(payload, ensure_ascii=True))
        except Exception:
            return _read_text_file(path)
    if suffix == ".pdf":
        return _read_pdf(path)
    if suffix == ".docx":
        return _read_docx(path)
    return ""


def _chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    tokens = (text or "").split()
    if not tokens:
        return []

    size = max(1, chunk_size)
    step = max(1, size - max(0, overlap))
    chunks: list[str] = []

    start = 0
    while start < len(tokens):
        end = min(len(tokens), start + size)
        part = " ".join(tokens[start:end]).strip()
        if part:
            chunks.append(part)
        if end >= len(tokens):
            break
        start += step

    return chunks


def _collect_chunks(data_root: Path, chunk_size: int, overlap: int, max_notices: int | None) -> list[dict[str, Any]]:
    notices = [p for p in data_root.iterdir() if p.is_dir()]
    notices.sort(key=lambda p: p.name)
    if max_notices and max_notices > 0:
        notices = notices[:max_notices]

    rows: list[dict[str, Any]] = []

    for idx, notice_dir in enumerate(notices, start=1):
        notice_id = notice_dir.name
        print(f"[{idx}/{len(notices)}] Indexing {notice_id}", flush=True)

        # Metadata source
        description_path = notice_dir / "description.txt"
        meta_text = _read_text_file(description_path)
        for chunk in _chunk_text(meta_text, chunk_size=chunk_size, overlap=overlap):
            rows.append(
                {
                    "text": chunk,
                    "notice_id": notice_id,
                    "source": "metadata",
                    "file_name": "description.txt",
                }
            )

        # Attachment sources
        attachments_dir = notice_dir / "attachments"
        if attachments_dir.exists():
            for path in attachments_dir.rglob("*"):
                if not path.is_file() or path.name == "original.zip":
                    continue
                file_text = _read_attachment_text(path)
                if not file_text:
                    continue
                for chunk in _chunk_text(file_text, chunk_size=chunk_size, overlap=overlap):
                    rows.append(
                        {
                            "text": chunk,
                            "notice_id": notice_id,
                            "source": "attachment",
                            "file_name": str(path.relative_to(notice_dir)),
                        }
                    )

    return rows


def _build_faiss(chunks: list[dict[str, Any]], out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)

    if not chunks:
        raise RuntimeError("No chunks found. Ensure RFP_DATA_FULL contains descriptions/attachments.")

    model = SentenceTransformer(EMBED_MODEL)
    texts = [row["text"] for row in chunks]
    embeddings = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True).astype("float32")

    index = faiss.IndexFlatIP(embeddings.shape[1])
    index.add(embeddings)

    index_path = out_dir / "index.faiss"
    metadata_path = out_dir / "metadata.pkl"

    faiss.write_index(index, str(index_path))
    with metadata_path.open("wb") as f:
        pickle.dump(chunks, f)

    return {
        "chunks_indexed": len(chunks),
        "index_path": str(index_path),
        "metadata_path": str(metadata_path),
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build local RFP vector index")
    parser.add_argument("--chunk-size", type=int, default=800, help="Chunk size in approximate tokens")
    parser.add_argument("--overlap", type=int, default=100, help="Chunk overlap in approximate tokens")
    parser.add_argument("--max-notices", type=int, default=0, help="0 means all notices")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()

    data_root = Path(RFP_DATA_PATH)
    vector_root = ROOT / VECTOR_DB_PATH

    if not data_root.exists():
        raise FileNotFoundError(f"RFP data path not found: {data_root}")

    rows = _collect_chunks(
        data_root=data_root,
        chunk_size=max(500, min(1000, int(args.chunk_size))),
        overlap=max(0, min(200, int(args.overlap))),
        max_notices=(args.max_notices if args.max_notices > 0 else None),
    )

    metrics = _build_faiss(rows, vector_root)
    metrics["generated_at"] = datetime.now(timezone.utc).isoformat()
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
