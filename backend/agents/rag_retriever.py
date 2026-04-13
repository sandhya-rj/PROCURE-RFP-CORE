from __future__ import annotations

import pickle
import sys
from pathlib import Path
from typing import Any, List

import faiss
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import VECTOR_DB_PATH


class LocalRAGRetriever:
    """Lightweight FAISS retriever for local RFP knowledge base."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self.model = SentenceTransformer(self.model_name)
        self._index = None
        self._metadata: list[dict[str, Any]] = []
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return

        vector_dir = ROOT / VECTOR_DB_PATH
        index_path = vector_dir / "index.faiss"
        metadata_path = vector_dir / "metadata.pkl"

        if not index_path.exists() or not metadata_path.exists():
            self._loaded = True
            return

        self._index = faiss.read_index(str(index_path))
        with metadata_path.open("rb") as f:
            loaded = pickle.load(f)
            if isinstance(loaded, list):
                self._metadata = loaded

        self._loaded = True

    def retrieve(self, query: str, top_k: int = 5) -> List[dict[str, Any]]:
        self._load()
        if not query.strip() or self._index is None or not self._metadata:
            return []

        query_embedding = self.model.encode([query], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
        _, indices = self._index.search(query_embedding, max(1, int(top_k)))

        results: list[dict[str, Any]] = []
        for idx in indices[0]:
            if idx < 0 or idx >= len(self._metadata):
                continue
            results.append(self._metadata[idx])
        return results

    @staticmethod
    def format_context(rows: List[dict[str, Any]], max_items: int = 5) -> str:
        if not rows:
            return ""
        lines: list[str] = []
        for row in rows[: max(1, max_items)]:
            lines.append(
                "\n".join(
                    [
                        f"notice_id: {row.get('notice_id', '')}",
                        f"source: {row.get('source', '')}",
                        f"file_name: {row.get('file_name', '')}",
                        f"text: {row.get('text', '')}",
                    ]
                )
            )
        return "\n\n---\n\n".join(lines)
