from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Dict, Optional
from urllib.parse import urlparse, urlunparse

from backend.ingestion.models.rfp_raw import RfpRaw
from backend.ingestion.storage.file_store import FileStore, StoredDocument
from backend.ingestion.storage.postgres_store import PostgresStore
from backend.ingestion.utils.detail_enrichment import enrich_from_detail_sources
from backend.ingestion.utils.http_client import HttpClient

logger = logging.getLogger(__name__)

MAX_CANDIDATE_LINKS_PER_OPPORTUNITY = 5

REJECT_SUBSTRINGS = (
    "javascript:",
    "#",
    ".css",
    ".js",
    ".woff",
    ".ttf",
    ".svg",
    "mailto:",
)

GLOBAL_SEEN_DOWNLOAD_URLS: set[str] = set()


def _normalize_download_url(url: str) -> str:
    candidate = (url or "").strip().strip("\"'")
    if not candidate:
        return ""
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        return ""
    if not parsed.netloc:
        return ""
    # Drop fragment to improve dedupe and avoid anchor-only variants.
    normalized = parsed._replace(fragment="")
    return urlunparse(normalized)


def _prepare_download_candidates(links: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in links:
        normalized = _normalize_download_url(raw)
        if not normalized:
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        low = normalized.lower()
        if any(marker in low for marker in REJECT_SUBSTRINGS):
            continue
        deduped.append(normalized)
        if len(deduped) >= MAX_CANDIDATE_LINKS_PER_OPPORTUNITY:
            break
    return deduped


@dataclass(slots=True)
class WorkerMetrics:
    fetched: int = 0
    stored: int = 0
    duplicates: int = 0
    failures: int = 0
    records_with_document_links: int = 0
    records_with_attachments: int = 0
    attachments_attempted: int = 0
    attachments_downloaded: int = 0
    attachment_failures: int = 0
    per_pass: Dict[str, Dict[str, int]] = None

    def __post_init__(self) -> None:
        if self.per_pass is None:
            self.per_pass = {}

    def _pass_bucket(self, query_tag: str) -> Dict[str, int]:
        tag = query_tag or "unlabeled"
        if tag not in self.per_pass:
            self.per_pass[tag] = {
                "fetched": 0,
                "stored": 0,
                "duplicates": 0,
                "failures": 0,
                "records_with_document_links": 0,
                "records_with_attachments": 0,
                "attachments_attempted": 0,
                "attachments_downloaded": 0,
                "attachment_failures": 0,
            }
        return self.per_pass[tag]


class IngestionWorker:
    def __init__(self, *, name: str, file_store: FileStore, postgres_store: PostgresStore, http_client: HttpClient) -> None:
        self.name = name
        self.file_store = file_store
        self.postgres_store = postgres_store
        self.http_client = http_client
        self._failed_domains: set[str] = set()

    async def run(self, queue: "asyncio.Queue[RfpRaw]", metrics: WorkerMetrics) -> None:
        while True:
            item = await queue.get()
            try:
                if item.opportunity_id == "__STOP__":
                    return
                await self._process(item, metrics)
            finally:
                queue.task_done()

    async def _process(self, rfp: RfpRaw, metrics: WorkerMetrics) -> None:
        metrics.fetched += 1
        pass_bucket = metrics._pass_bucket(rfp.query_tag)
        pass_bucket["fetched"] += 1
        try:
            if not rfp.document_links or rfp.response_deadline is None:
                rfp = await enrich_from_detail_sources(self.http_client, rfp)

            candidate_links = _prepare_download_candidates(rfp.document_links)
            filtered_links: list[str] = []
            for link in candidate_links:
                domain = urlparse(link).netloc.lower()
                if domain in self._failed_domains:
                    continue
                if link in GLOBAL_SEEN_DOWNLOAD_URLS:
                    continue
                try:
                    accepted, validated_url = await self.http_client.validate_download_candidate(
                        link,
                        max_redirects=1,
                        timeout_seconds=8.0,
                    )
                    if not accepted:
                        self._failed_domains.add(domain)
                        continue
                    final_url = validated_url or link
                    if final_url in GLOBAL_SEEN_DOWNLOAD_URLS:
                        continue
                    GLOBAL_SEEN_DOWNLOAD_URLS.add(final_url)
                    filtered_links.append(final_url)
                except Exception:
                    self._failed_domains.add(domain)
                    continue
            rfp.document_links = filtered_links

            if filtered_links:
                metrics.records_with_document_links += 1
                pass_bucket["records_with_document_links"] += 1

            docs: list[StoredDocument] = []
            for link in filtered_links:
                domain = urlparse(link).netloc.lower()
                if domain in self._failed_domains:
                    continue
                metrics.attachments_attempted += 1
                pass_bucket["attachments_attempted"] += 1
                try:
                    content = await self.http_client.download_bytes(link, max_attempts=3)
                    stored_doc = self.file_store.store_document(rfp.opportunity_id, link, content)
                    if stored_doc:
                        docs.append(stored_doc)
                        metrics.attachments_downloaded += 1
                        pass_bucket["attachments_downloaded"] += 1
                    else:
                        metrics.attachment_failures += 1
                        pass_bucket["attachment_failures"] += 1
                except Exception as exc:  # noqa: BLE001
                    self._failed_domains.add(domain)
                    metrics.attachment_failures += 1
                    pass_bucket["attachment_failures"] += 1
                    logger.warning(
                        "worker.attachment_download_failed name=%s opportunity_id=%s url=%s error=%s",
                        self.name,
                        rfp.opportunity_id,
                        link,
                        str(exc),
                    )

            if docs:
                metrics.records_with_attachments += 1
                pass_bucket["records_with_attachments"] += 1

            metadata_path = self.file_store.write_metadata(rfp, docs)
            upsert_result = await self.postgres_store.upsert(rfp, metadata_path)
            if upsert_result.inserted:
                metrics.stored += 1
                pass_bucket["stored"] += 1
            else:
                metrics.duplicates += 1
                pass_bucket["duplicates"] += 1

        except Exception as exc:  # noqa: BLE001
            metrics.failures += 1
            pass_bucket["failures"] += 1
            logger.error("worker.failed name=%s opportunity_id=%s error=%s", self.name, rfp.opportunity_id, str(exc))
