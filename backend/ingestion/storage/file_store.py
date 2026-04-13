from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from backend.ingestion.models.rfp_raw import RfpRaw
from backend.ingestion.utils.hash import sha256_bytes

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class StoredDocument:
    url: str
    path: str
    sha256: str
    size_bytes: int


class FileStore:
    def __init__(self, base_dir: str = "data/rfp_raw") -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _opportunity_dir(self, opportunity_id: str, posted_date: datetime | None = None) -> Path:
        safe_id = "".join(ch for ch in opportunity_id if ch.isalnum() or ch in ("-", "_"))
        if not safe_id:
            raise ValueError("Invalid opportunity id for path")
        partition_date = posted_date or datetime.now(timezone.utc)
        directory = self.base_dir / f"{partition_date.year:04d}" / f"{partition_date.month:02d}" / safe_id
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def write_metadata(self, rfp: RfpRaw, documents: List[StoredDocument]) -> str:
        target_dir = self._opportunity_dir(rfp.opportunity_id, rfp.posted_date)
        metadata_path = target_dir / "metadata.json"
        content_path = target_dir / "content.txt"
        source_path = target_dir / "source.json"
        raw_path = target_dir / "raw.json"

        payload: Dict[str, Any] = {
            **rfp.to_metadata(),
            "documents": [asdict(doc) for doc in documents],
        }
        metadata_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

        content_text = (rfp.description or "").strip()
        if not content_text:
            content_text = rfp.title
        content_path.write_text(content_text, encoding="utf-8")

        source_payload: Dict[str, Any] = {
            "source": "sam.gov",
            "source_url": rfp.source_url,
            "query_tag": rfp.query_tag,
            "document_links": list(rfp.document_links),
        }
        source_path.write_text(json.dumps(source_payload, indent=2, sort_keys=True), encoding="utf-8")

        raw_payload: Dict[str, Any] = rfp.raw_payload if isinstance(rfp.raw_payload, dict) else {}
        raw_path.write_text(json.dumps(raw_payload, indent=2, sort_keys=True), encoding="utf-8")

        return str(metadata_path)

    def store_document(self, opportunity_id: str, source_url: str, content: bytes) -> Optional[StoredDocument]:
        if not content:
            logger.warning("file_store.skip_empty opportunity_id=%s url=%s", opportunity_id, source_url)
            return None

        digest = sha256_bytes(content)
        size_bytes = len(content)
        if size_bytes < 64:
            logger.warning("file_store.skip_corrupt_small_file opportunity_id=%s url=%s", opportunity_id, source_url)
            return None

        target_dir = self._opportunity_dir(opportunity_id)
        extension = self._guess_extension(source_url)
        file_path = target_dir / f"document_{digest[:12]}{extension}"
        file_path.write_bytes(content)

        # Basic integrity validation: verify persisted bytes hash.
        saved = file_path.read_bytes()
        if sha256_bytes(saved) != digest:
            file_path.unlink(missing_ok=True)
            logger.warning("file_store.skip_integrity_failure opportunity_id=%s path=%s", opportunity_id, str(file_path))
            return None

        return StoredDocument(
            url=source_url,
            path=str(file_path),
            sha256=digest,
            size_bytes=size_bytes,
        )

    def _guess_extension(self, url: str) -> str:
        path = urlparse(url).path.lower()
        if path.endswith(".pdf"):
            return ".pdf"
        if path.endswith(".html") or path.endswith(".htm"):
            return ".html"
        return ".bin"
