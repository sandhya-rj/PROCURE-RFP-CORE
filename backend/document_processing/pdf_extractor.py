"""
PDF and document text extraction using PyMuPDF, pdfplumber, and unstructured.
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger(__name__)


def extract_text_from_file(file_path: str) -> Dict[str, Any]:
    """
    Extract text from a document file.
    Supports PDF, DOCX, TXT, and HTML.
    Uses PyMuPDF as primary, pdfplumber as fallback, unstructured as last resort.
    """
    path = Path(file_path)
    ext = path.suffix.lower()

    if not path.exists():
        return {"text": "", "page_count": 0, "method": "not_found", "error": "File not found"}

    file_size = path.stat().st_size
    if file_size == 0:
        return {"text": "", "page_count": 0, "method": "empty_file"}

    logger.debug("Extracting text from %s (%d bytes)", path.name, file_size)

    if ext == ".pdf":
        return _extract_pdf(str(path))
    elif ext in (".docx", ".doc"):
        return _extract_docx(str(path))
    elif ext == ".txt":
        return _extract_txt(str(path))
    elif ext in (".html", ".htm"):
        return _extract_html(str(path))
    else:
        # Try unstructured as fallback for unknown formats
        return _extract_unstructured(str(path))


def _extract_pdf(file_path: str) -> Dict[str, Any]:
    """Extract text from PDF using PyMuPDF with pdfplumber fallback."""
    # Try PyMuPDF first (fastest and most reliable)
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(file_path)
        pages_text = []
        for page_num in range(doc.page_count):
            page = doc[page_num]
            text = page.get_text("text")
            if text.strip():
                pages_text.append(text)
        doc.close()

        full_text = "\n\n".join(pages_text)
        if full_text.strip():
            logger.debug("PyMuPDF extracted %d chars from %d pages", len(full_text), len(pages_text))
            return {
                "text": full_text,
                "page_count": len(pages_text),
                "method": "pymupdf",
            }
    except ImportError:
        logger.debug("PyMuPDF not available")
    except Exception as e:
        logger.warning("PyMuPDF extraction failed: %s", e)

    # Fallback: pdfplumber
    try:
        import pdfplumber
        pages_text = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    pages_text.append(text)
        full_text = "\n\n".join(pages_text)
        if full_text.strip():
            logger.debug("pdfplumber extracted %d chars from %d pages", len(full_text), len(pages_text))
            return {
                "text": full_text,
                "page_count": len(pages_text),
                "method": "pdfplumber",
            }
    except ImportError:
        logger.debug("pdfplumber not available")
    except Exception as e:
        logger.warning("pdfplumber extraction failed: %s", e)

    # Last resort: unstructured
    return _extract_unstructured(file_path)


def _extract_docx(file_path: str) -> Dict[str, Any]:
    """Extract text from DOCX using python-docx."""
    try:
        from docx import Document
        doc = Document(file_path)
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        # Also extract tables
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    paragraphs.append(row_text)
        full_text = "\n\n".join(paragraphs)
        return {
            "text": full_text,
            "page_count": max(1, len(full_text) // 3000),
            "method": "python-docx",
        }
    except ImportError:
        logger.debug("python-docx not available, using unstructured")
    except Exception as e:
        logger.warning("DOCX extraction failed: %s", e)

    return _extract_unstructured(file_path)


def _extract_txt(file_path: str) -> Dict[str, Any]:
    """Extract text from plain text files."""
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        return {
            "text": text,
            "page_count": max(1, len(text) // 3000),
            "method": "text",
        }
    except Exception as e:
        return {"text": "", "page_count": 0, "method": "text_error", "error": str(e)}


def _extract_html(file_path: str) -> Dict[str, Any]:
    """Extract text from HTML files."""
    try:
        from bs4 import BeautifulSoup
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            soup = BeautifulSoup(f.read(), "html.parser")
        # Remove script and style elements
        for tag in soup(["script", "style", "nav", "footer"]):
            tag.decompose()
        text = soup.get_text(separator="\n", strip=True)
        return {
            "text": text,
            "page_count": max(1, len(text) // 3000),
            "method": "beautifulsoup",
        }
    except ImportError:
        pass
    except Exception as e:
        logger.warning("HTML extraction failed: %s", e)

    return _extract_unstructured(file_path)


def _extract_unstructured(file_path: str) -> Dict[str, Any]:
    """Extract text using the unstructured library as last resort."""
    try:
        from unstructured.partition.auto import partition
        elements = partition(filename=file_path)
        text = "\n\n".join(str(e) for e in elements if str(e).strip())
        return {
            "text": text,
            "page_count": max(1, len(text) // 3000),
            "method": "unstructured",
        }
    except ImportError:
        logger.warning("unstructured library not installed")
    except Exception as e:
        logger.error("unstructured extraction failed for %s: %s", file_path, e)

    return {"text": "", "page_count": 0, "method": "failed", "error": "All extraction methods failed"}
