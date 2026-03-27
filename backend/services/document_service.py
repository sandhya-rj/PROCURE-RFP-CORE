"""
Document processing service — extracts text, detects sections, and chunks documents.
Orchestrates pdf_extractor, section_detector, and chunker modules.
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict, List
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from backend.core.config import settings
from backend.core.exceptions import DocumentProcessingError
from backend.database.session import AsyncSessionFactory
from backend.models.analysis import AnalysisChunk
from backend.models.rfp import RFPDocument, RFPOpportunity

logger = logging.getLogger(__name__)


class DocumentProcessingService:
    """
    Orchestrates the full document processing pipeline:
    1. Extract text from PDF/DOCX
    2. Detect semantic sections
    3. Chunk into vector-store-ready pieces
    4. Persist chunks to PostgreSQL
    """

    def __init__(self):
        self.download_dir = Path(settings.DOWNLOAD_DIR)
        self.download_dir.mkdir(parents=True, exist_ok=True)

    async def process_opportunity_documents(self, opportunity_id: UUID) -> Dict[str, Any]:
        """Process all downloaded documents for an opportunity."""
        async with AsyncSessionFactory() as db:
            stmt = (
                select(RFPDocument)
                .where(
                    RFPDocument.opportunity_id == opportunity_id,
                    RFPDocument.downloaded == True,
                    RFPDocument.text_extracted == False,
                )
            )
            result = await db.execute(stmt)
            documents = result.scalars().all()

            if not documents:
                logger.info("No unprocessed documents for opportunity %s", opportunity_id)
                return {"chunks": 0, "documents_processed": 0}

            total_chunks = 0
            processed_count = 0

            for doc in documents:
                try:
                    chunks = await self._process_single_document(doc, db)
                    total_chunks += len(chunks)
                    processed_count += 1

                    doc.text_extracted = True
                    doc.chunked = True
                    doc.chunk_count = len(chunks)
                except Exception as e:
                    logger.error("Failed to process document %s: %s", doc.filename, e)

            # Mark opportunity as document-processed
            opp_stmt = select(RFPOpportunity).where(RFPOpportunity.id == opportunity_id)
            opp_result = await db.execute(opp_stmt)
            opp = opp_result.scalar_one_or_none()
            if opp:
                opp.document_processed = True

            await db.commit()

            logger.info(
                "Document processing complete — opportunity=%s docs=%d chunks=%d",
                opportunity_id, processed_count, total_chunks
            )
            return {"chunks": total_chunks, "documents_processed": processed_count}

    async def _process_single_document(
        self, doc: RFPDocument, db
    ) -> List[Dict[str, Any]]:
        """Process a single RFP document file."""
        from backend.document_processing.pdf_extractor import extract_text_from_file
        from backend.document_processing.section_detector import detect_sections
        from backend.document_processing.chunker import chunk_document

        file_path = doc.local_path
        if not file_path or not os.path.exists(file_path):
            raise DocumentProcessingError(
                f"Document file not found: {file_path}",
                {"document_id": str(doc.id)},
            )

        # Step 1: Extract text
        extraction_result = extract_text_from_file(file_path)
        raw_text = extraction_result.get("text", "")
        page_count = extraction_result.get("page_count", 0)

        if not raw_text.strip():
            logger.warning("No text extracted from %s; using metadata fallback", doc.filename)
            fallback_text = self._build_document_fallback_text(doc)
            doc.raw_text = fallback_text[:65535]
            doc.page_count = 1

            import uuid
            fallback_chunk = AnalysisChunk(
                opportunity_id=doc.opportunity_id,
                document_id=doc.id,
                content=fallback_text,
                section_type="metadata_fallback",
                chunk_index=0,
                char_count=len(fallback_text),
                token_estimate=max(1, len(fallback_text) // 4),
                chroma_id=str(uuid.uuid4()),
                embedding_model=settings.OLLAMA_EMBED_MODEL,
            )
            db.add(fallback_chunk)
            return [fallback_chunk]

        doc.raw_text = raw_text[:65535]  # DB text field limit guard
        doc.page_count = page_count

        # Step 2: Detect sections
        sections = detect_sections(raw_text)
        doc.extracted_sections = {
            s["section_type"]: s["content"][:1000] for s in sections[:10]
        }

        # Step 3: Chunk document
        chunks = chunk_document(
            text=raw_text,
            sections=sections,
            opportunity_id=str(doc.opportunity_id),
            document_id=str(doc.id),
        )

        # Step 4: Persist chunks
        chunk_objects = []
        for i, chunk in enumerate(chunks):
            import uuid
            chunk_id = str(uuid.uuid4())
            analysis_chunk = AnalysisChunk(
                opportunity_id=doc.opportunity_id,
                document_id=doc.id,
                content=chunk["content"],
                section_type=chunk.get("section_type", "general"),
                chunk_index=i,
                char_count=len(chunk["content"]),
                token_estimate=len(chunk["content"]) // 4,
                chroma_id=chunk_id,
                embedding_model=settings.OLLAMA_EMBED_MODEL,
            )
            chunk_objects.append(analysis_chunk)

        for chunk_obj in chunk_objects:
            db.add(chunk_obj)

        logger.info(
            "Processed document %s — pages=%d chunks=%d",
            doc.filename, page_count, len(chunk_objects)
        )
        return chunk_objects

    @staticmethod
    def _build_document_fallback_text(doc: RFPDocument) -> str:
        lines = [
            "Document extraction fallback summary",
            f"Filename: {doc.filename}",
            f"Source URL: {doc.original_url or 'unknown'}",
            "Extraction pipeline did not recover raw text; this fallback preserves document traceability.",
        ]
        if doc.mime_type:
            lines.append(f"MIME Type: {doc.mime_type}")
        return "\n".join(lines)
