"""
Document downloader — safely downloads attached PDFs and documents.
Handles retries, size limits, and deduplication.
"""

import asyncio
import hashlib
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from backend.core.config import settings
from backend.core.exceptions import CrawlerError

logger = logging.getLogger(__name__)

MAX_FILE_SIZE_MB = 50
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/html",
    "text/plain",
}


class DocumentDownloader:
    """Downloads RFP-attached documents with retry logic and deduplication."""

    def __init__(self, download_dir: Optional[str] = None):
        self.download_dir = Path(download_dir or settings.DOWNLOAD_DIR)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.DOWNLOAD_TIMEOUT),
            follow_redirects=True,
            headers={"User-Agent": settings.USER_AGENT},
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.client.aclose()

    def _get_dest_path(self, opportunity_id: str, url: str, content_type: str) -> Path:
        """Compute local destination path for a document."""
        url_hash = hashlib.md5(url.encode()).hexdigest()[:8]
        parsed = urlparse(url)
        filename = os.path.basename(parsed.path) or f"document_{url_hash}"

        # Clean filename
        filename = "".join(c for c in filename if c.isalnum() or c in "._-")
        if not filename:
            filename = f"document_{url_hash}"

        # Ensure proper extension
        if "pdf" in content_type and not filename.endswith(".pdf"):
            filename += ".pdf"
        elif "word" in content_type and not filename.endswith(".docx"):
            filename += ".docx"

        # Create per-opportunity directory
        opp_dir = self.download_dir / str(opportunity_id)
        opp_dir.mkdir(parents=True, exist_ok=True)
        return opp_dir / filename

    async def download_document(
        self,
        url: str,
        opportunity_id: str,
        retries: int = 3,
    ) -> Optional[Dict]:
        """
        Download a single document.
        Returns metadata dict or None on failure.
        """
        if not url or not url.startswith(("http://", "https://")):
            logger.warning("Invalid document URL: %s", url)
            return None

        for attempt in range(1, retries + 1):
            try:
                async with self.client.stream("GET", url) as response:
                    if response.status_code not in (200, 206):
                        logger.warning(
                            "HTTP %d for %s (attempt %d/%d)",
                            response.status_code, url, attempt, retries
                        )
                        continue

                    content_type = response.headers.get("content-type", "").split(";")[0].strip()
                    content_length = int(response.headers.get("content-length", 0))

                    if content_length > MAX_FILE_SIZE_BYTES:
                        logger.warning("File too large (%d bytes): %s", content_length, url)
                        return None

                    dest_path = self._get_dest_path(opportunity_id, url, content_type)

                    # Skip if already downloaded
                    if dest_path.exists() and dest_path.stat().st_size > 0:
                        logger.debug("Already downloaded: %s", dest_path)
                        return {
                            "filename": dest_path.name,
                            "local_path": str(dest_path),
                            "original_url": url,
                            "mime_type": content_type,
                            "file_size_bytes": dest_path.stat().st_size,
                            "downloaded": True,
                        }

                    # Stream download
                    total_bytes = 0
                    with open(dest_path, "wb") as f:
                        async for chunk in response.aiter_bytes(chunk_size=8192):
                            total_bytes += len(chunk)
                            if total_bytes > MAX_FILE_SIZE_BYTES:
                                logger.warning("File exceeded size limit: %s", url)
                                dest_path.unlink(missing_ok=True)
                                return None
                            f.write(chunk)

                    if total_bytes == 0:
                        dest_path.unlink(missing_ok=True)
                        logger.warning("Empty file downloaded: %s", url)
                        return None

                    logger.info(
                        "Downloaded %s → %s (%d bytes)",
                        url, dest_path.name, total_bytes
                    )
                    return {
                        "filename": dest_path.name,
                        "local_path": str(dest_path),
                        "original_url": url,
                        "mime_type": content_type,
                        "file_size_bytes": total_bytes,
                        "downloaded": True,
                    }

            except httpx.TimeoutException:
                logger.warning("Timeout downloading %s (attempt %d/%d)", url, attempt, retries)
                if attempt < retries:
                    await asyncio.sleep(2 ** attempt)
            except Exception as e:
                logger.error("Download error for %s: %s (attempt %d/%d)", url, e, attempt, retries)
                if attempt < retries:
                    await asyncio.sleep(2 ** attempt)

        return None

    async def download_batch(
        self,
        urls: List[str],
        opportunity_id: str,
        max_concurrent: int = 3,
    ) -> List[Dict]:
        """Download multiple documents concurrently."""
        semaphore = asyncio.Semaphore(max_concurrent)

        async def bounded_download(url: str):
            async with semaphore:
                return await self.download_document(url, opportunity_id)

        tasks = [bounded_download(url) for url in urls if url]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        downloaded = []
        for result in results:
            if isinstance(result, dict):
                downloaded.append(result)
            elif isinstance(result, Exception):
                logger.warning("Download task failed: %s", result)

        return downloaded
