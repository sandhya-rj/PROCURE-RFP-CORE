"""
Document chunker — splits document text into semantic chunks for vector storage.
"""

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Default chunk sizes
DEFAULT_CHUNK_SIZE = 1000    # characters
DEFAULT_CHUNK_OVERLAP = 200  # characters


def chunk_document(
    text: str,
    sections: Optional[List[Dict]] = None,
    opportunity_id: Optional[str] = None,
    document_id: Optional[str] = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> List[Dict[str, Any]]:
    """
    Split a document into semantic chunks suitable for vector embedding.

    If sections are provided, chunks respect section boundaries and
    include section_type metadata.
    """
    if not text or not text.strip():
        return []

    chunks = []

    if sections:
        for section in sections:
            section_chunks = _chunk_text(
                text=section["content"],
                section_type=section.get("section_type", "general"),
                section_title=section.get("title", ""),
                opportunity_id=opportunity_id,
                document_id=document_id,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
            chunks.extend(section_chunks)
    else:
        # No sections — chunk entire document
        chunks = _chunk_text(
            text=text,
            section_type="general",
            section_title="Full Document",
            opportunity_id=opportunity_id,
            document_id=document_id,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

    # Re-number chunks globally
    for i, chunk in enumerate(chunks):
        chunk["chunk_index"] = i

    logger.debug(
        "Chunked document — opportunity=%s chunks=%d",
        opportunity_id, len(chunks)
    )
    return chunks


def _chunk_text(
    text: str,
    section_type: str,
    section_title: str,
    opportunity_id: Optional[str],
    document_id: Optional[str],
    chunk_size: int,
    chunk_overlap: int,
) -> List[Dict[str, Any]]:
    """Split a text section into overlapping chunks."""
    text = text.strip()
    if not text:
        return []

    # Split into sentences first to avoid cutting mid-sentence
    sentences = _split_sentences(text)

    chunks = []
    current_chunk = []
    current_length = 0

    for sentence in sentences:
        sentence_len = len(sentence)

        if current_length + sentence_len > chunk_size and current_chunk:
            # Flush current chunk
            chunk_text = " ".join(current_chunk).strip()
            if len(chunk_text) > 50:  # Skip trivially small chunks
                chunks.append(_make_chunk(
                    content=chunk_text,
                    section_type=section_type,
                    section_title=section_title,
                    opportunity_id=opportunity_id,
                    document_id=document_id,
                ))

            # Carry overlap sentences forward
            overlap_text = 0
            overlap_sentences = []
            for s in reversed(current_chunk):
                if overlap_text + len(s) <= chunk_overlap:
                    overlap_sentences.insert(0, s)
                    overlap_text += len(s)
                else:
                    break

            current_chunk = overlap_sentences
            current_length = sum(len(s) for s in current_chunk)

        current_chunk.append(sentence)
        current_length += sentence_len

    # Flush remaining
    if current_chunk:
        chunk_text = " ".join(current_chunk).strip()
        if len(chunk_text) > 50:
            chunks.append(_make_chunk(
                content=chunk_text,
                section_type=section_type,
                section_title=section_title,
                opportunity_id=opportunity_id,
                document_id=document_id,
            ))

    return chunks


def _make_chunk(
    content: str,
    section_type: str,
    section_title: str,
    opportunity_id: Optional[str],
    document_id: Optional[str],
) -> Dict[str, Any]:
    """Build a chunk dict with all required metadata."""
    return {
        "content": content,
        "section_type": section_type,
        "section_title": section_title,
        "char_count": len(content),
        "token_estimate": len(content) // 4,
        "metadata": {
            "opportunity_id": opportunity_id or "",
            "document_id": document_id or "",
            "section_type": section_type,
            "section_title": section_title,
        },
    }


def _split_sentences(text: str) -> List[str]:
    """
    Split text into sentences using regex.
    Falls back to splitting by newlines for structured documents.
    """
    # Try sentence splitting on non-bulleted text
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)

    # If we got very few sentences (likely a list/table), split by newlines
    if len(sentences) <= 2 and "\n" in text:
        sentences = [line.strip() for line in text.split("\n") if line.strip()]

    return [s.strip() for s in sentences if s.strip()]
