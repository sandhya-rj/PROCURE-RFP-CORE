"""
ChromaDB vector store service — stores and retrieves semantic text chunks.
"""

import logging
import uuid
from typing import Any, Dict, List, Optional

import chromadb
from chromadb.config import Settings as ChromaSettings

from backend.core.config import settings

logger = logging.getLogger(__name__)


class VectorStoreService:
    """
    Manages ChromaDB collections for semantic search over RFP document chunks.
    """

    def __init__(self):
        self._client: Optional[chromadb.HttpClient] = None
        self._collection = None
        self.collection_name = settings.CHROMA_COLLECTION_RFP

    @property
    def client(self) -> chromadb.HttpClient:
        if self._client is None:
            self._client = chromadb.HttpClient(
                host=settings.CHROMA_HOST,
                port=settings.CHROMA_PORT,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            logger.info(
                "ChromaDB client initialized — %s:%s",
                settings.CHROMA_HOST,
                settings.CHROMA_PORT,
            )
        return self._client

    @property
    def collection(self):
        if self._collection is None:
            self._collection = self.client.get_or_create_collection(
                name=self.collection_name,
                metadata={
                    "hnsw:space": "cosine",
                    "description": "RFP document semantic chunks",
                },
            )
            logger.info("ChromaDB collection ready: %s", self.collection_name)
        return self._collection

    def add_chunks(self, chunks: List[Dict[str, Any]]) -> int:
        """
        Add document chunks to the collection.

        Each chunk dict must have:
            - chunk_id: str
            - content: str
            - metadata: dict
        """
        if not chunks:
            return 0

        ids = []
        documents = []
        metadatas = []

        for chunk in chunks:
            chunk_id = chunk.get("chunk_id") or str(uuid.uuid4())
            content = chunk.get("content", "").strip()
            if not content:
                continue
            ids.append(chunk_id)
            documents.append(content)
            metadatas.append(chunk.get("metadata", {}))

        if not ids:
            return 0

        try:
            # Use upsert to handle re-indexing
            self.collection.upsert(
                ids=ids,
                documents=documents,
                metadatas=metadatas,
            )
            logger.debug("Upserted %d chunks into ChromaDB", len(ids))
            return len(ids)
        except Exception as e:
            logger.error("ChromaDB upsert failed: %s", e)
            return 0

    def similarity_search(
        self,
        query: str,
        n_results: int = 5,
        opportunity_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Query the collection for semantically similar chunks.
        Optionally filter by opportunity_id.
        """
        if not query.strip():
            return []

        where_filter = None
        if opportunity_id:
            where_filter = {"opportunity_id": {"$eq": opportunity_id}}

        try:
            kwargs: Dict[str, Any] = {
                "query_texts": [query],
                "n_results": n_results,
                "include": ["documents", "metadatas", "distances"],
            }
            if where_filter:
                kwargs["where"] = where_filter

            results = self.collection.query(**kwargs)

            output = []
            docs = results.get("documents", [[]])[0]
            metas = results.get("metadatas", [[]])[0]
            distances = results.get("distances", [[]])[0]

            for doc, meta, dist in zip(docs, metas, distances):
                output.append({
                    "content": doc,
                    "metadata": meta or {},
                    "distance": dist,
                    "similarity": 1 - dist,  # cosine distance → similarity
                })

            return output

        except Exception as e:
            logger.warning("ChromaDB query failed: %s", e)
            return []

    def delete_opportunity_chunks(self, opportunity_id: str) -> int:
        """Delete all chunks for a given opportunity."""
        try:
            results = self.collection.get(
                where={"opportunity_id": {"$eq": opportunity_id}},
                include=["documents"],
            )
            ids = results.get("ids", [])
            if ids:
                self.collection.delete(ids=ids)
                logger.info("Deleted %d chunks for opportunity %s", len(ids), opportunity_id)
            return len(ids)
        except Exception as e:
            logger.error("Failed to delete chunks for %s: %s", opportunity_id, e)
            return 0

    def count_chunks(self, opportunity_id: Optional[str] = None) -> int:
        """Count total chunks (optionally filtered by opportunity)."""
        try:
            if opportunity_id:
                results = self.collection.get(
                    where={"opportunity_id": {"$eq": opportunity_id}},
                    include=["documents"],
                )
                return len(results.get("ids", []))
            return self.collection.count()
        except Exception as e:
            logger.error("ChromaDB count failed: %s", e)
            return 0

    def health_check(self) -> Dict[str, Any]:
        """Check ChromaDB connectivity and collection status."""
        try:
            self.client.heartbeat()
            count = self.collection.count()
            return {
                "status": "healthy",
                "collection": self.collection_name,
                "total_chunks": count,
                "host": f"{settings.CHROMA_HOST}:{settings.CHROMA_PORT}",
            }
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}
