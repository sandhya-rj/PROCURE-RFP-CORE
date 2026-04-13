#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import shutil
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
INPUT_ROOT = ROOT / "data" / "rfp_api"
OUTPUT_ROOT = ROOT / "data" / "rfp_parsed"

MAX_WORKERS = 5
SAMPLE_SIZE = 50
CHUNK_TARGET_TOKENS = 800
CHUNK_MIN_TOKENS = 500
CHUNK_MAX_TOKENS = 1000
CHUNK_OVERLAP_TOKENS = 100


@dataclass
class ParseResult:
    notice_id: str
    files_extracted: int
    chunks_created: int
    failures: list[str]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_notice_ids(limit: int) -> list[str]:
    notice_ids: list[str] = []
    for record_dir in sorted(INPUT_ROOT.iterdir()):
        if not record_dir.is_dir():
            continue
        if (record_dir / "attachment.zip").exists():
            notice_ids.append(record_dir.name)
        if len(notice_ids) >= limit:
            break
    return notice_ids


def _safe_extract_zip(zip_path: Path, destination: Path) -> int:
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)

    extracted = 0
    with zipfile.ZipFile(zip_path, "r") as archive:
        for member in archive.infolist():
            member_name = member.filename
            if member.is_dir():
                continue

            normalized_target = (destination / member_name).resolve()
            if not str(normalized_target).startswith(str(destination.resolve())):
                continue

            normalized_target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as src, normalized_target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1
    return extracted


def _tokenize(text: str) -> list[str]:
    return re.findall(r"\S+", text or "")


def _clean_text(text: str) -> str:
    if not text:
        return ""

    lines = [line.strip() for line in text.splitlines()]
    non_empty = [line for line in lines if line]
    line_counts = Counter(non_empty)

    # Remove repeated header/footer lines and page-number lines.
    cleaned_lines: list[str] = []
    for line in lines:
        if not line:
            cleaned_lines.append("")
            continue
        if line_counts[line] >= 3 and len(line) <= 120:
            continue
        if re.fullmatch(r"(?:page\s+)?\d+(?:\s+of\s+\d+)?", line.lower()):
            continue
        cleaned_lines.append(line)

    text = "\n".join(cleaned_lines)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf_text(file_path: Path) -> str:
    page_texts: list[str] = []

    try:
        import pdfplumber

        with pdfplumber.open(str(file_path)) as pdf:
            for page in pdf.pages:
                txt = page.extract_text() or ""
                if txt.strip():
                    page_texts.append(txt)
    except Exception:
        page_texts = []

    if page_texts:
        return "\n\n".join(page_texts)

    try:
        import fitz

        with fitz.open(str(file_path)) as doc:
            for page in doc:
                txt = page.get_text("text") or ""
                if txt.strip():
                    page_texts.append(txt)
    except Exception:
        return ""

    return "\n\n".join(page_texts)


def _extract_docx_text(file_path: Path) -> str:
    try:
        from docx import Document

        doc = Document(str(file_path))
        blocks: list[str] = []
        for paragraph in doc.paragraphs:
            if paragraph.text.strip():
                blocks.append(paragraph.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    blocks.append(row_text)
        return "\n\n".join(blocks)
    except Exception:
        return ""


def _extract_txt_text(file_path: Path) -> str:
    try:
        return file_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def _extract_text_by_type(file_path: Path) -> tuple[str, str]:
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        return _extract_pdf_text(file_path), "pdf"
    if ext == ".docx":
        return _extract_docx_text(file_path), "docx"
    if ext == ".txt":
        return _extract_txt_text(file_path), "txt"
    return "", "ignored"


def _chunk_tokens(tokens: list[str]) -> list[list[str]]:
    if not tokens:
        return []

    chunks: list[list[str]] = []
    start = 0
    total = len(tokens)

    while start < total:
        end = min(start + CHUNK_TARGET_TOKENS, total)
        chunk = tokens[start:end]

        if len(chunk) < CHUNK_MIN_TOKENS and chunks:
            # Append trailing short content without violating max chunk size.
            combined = chunks[-1] + chunk
            if len(combined) <= CHUNK_MAX_TOKENS:
                chunks[-1] = combined
            else:
                head = combined[:CHUNK_MAX_TOKENS]
                tail = combined[CHUNK_MAX_TOKENS:]
                chunks[-1] = head
                if tail:
                    chunks.append(tail)
            break

        if len(chunk) > CHUNK_MAX_TOKENS:
            chunk = chunk[:CHUNK_MAX_TOKENS]
            end = start + CHUNK_MAX_TOKENS

        chunks.append(chunk)

        if end >= total:
            break
        start = max(end - CHUNK_OVERLAP_TOKENS, start + 1)

    return chunks


def _detect_metadata(full_text: str) -> dict[str, Any]:
    lines = [line.strip() for line in full_text.splitlines() if line.strip()]
    text_lower = full_text.lower()

    title = lines[0][:250] if lines else ""

    deadline = ""
    deadline_match = re.search(
        r"(?:deadline|due\s+date|proposal\s+due|offers?\s+due)\s*[:\-]?\s*([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4})",
        full_text,
        flags=re.IGNORECASE,
    )
    if deadline_match:
        deadline = deadline_match.group(1).strip()

    agency = ""
    agency_match = re.search(r"(?:agency|department)\s*[:\-]\s*([^\n]{3,160})", full_text, flags=re.IGNORECASE)
    if agency_match:
        agency = agency_match.group(1).strip()

    requirement_snippets = re.findall(
        r"([^\n]{0,80}(?:shall|must|required|requirement|mandatory)[^\n]{0,220})",
        full_text,
        flags=re.IGNORECASE,
    )
    requirements = [snippet.strip() for snippet in requirement_snippets[:20] if len(snippet.strip()) > 20]

    eligibility_snippets = re.findall(
        r"([^\n]{0,80}(?:eligible|eligibility|small\s+business|set-aside|socioeconomic)[^\n]{0,220})",
        full_text,
        flags=re.IGNORECASE,
    )
    eligibility = [snippet.strip() for snippet in eligibility_snippets[:20] if len(snippet.strip()) > 20]

    return {
        "title": title,
        "deadline": deadline,
        "agency": agency,
        "requirements": requirements,
        "eligibility": eligibility,
        "source_length_chars": len(full_text),
        "source_length_tokens_est": len(_tokenize(text_lower)),
    }


def _process_notice(notice_id: str) -> ParseResult:
    failures: list[str] = []
    zip_path = INPUT_ROOT / notice_id / "attachment.zip"
    record_out = OUTPUT_ROOT / notice_id
    raw_out = record_out / "raw_files"

    if not zip_path.exists():
        return ParseResult(notice_id, 0, 0, ["missing_zip"])

    try:
        files_extracted = _safe_extract_zip(zip_path, raw_out)
    except Exception as exc:
        return ParseResult(notice_id, 0, 0, [f"zip_extract_failed:{type(exc).__name__}"])

    files_payload: list[dict[str, Any]] = []
    all_chunks: list[dict[str, Any]] = []
    merged_text_parts: list[str] = []

    for file_path in sorted(raw_out.rglob("*")):
        if not file_path.is_file():
            continue

        text, parser_type = _extract_text_by_type(file_path)
        if parser_type == "ignored":
            continue

        cleaned = _clean_text(text)
        if not cleaned:
            failures.append(f"parse_failed:{file_path.name}")
            continue

        tokens = _tokenize(cleaned)
        token_chunks = _chunk_tokens(tokens)

        file_chunks: list[dict[str, Any]] = []
        for idx, chunk_tokens in enumerate(token_chunks):
            chunk_text = " ".join(chunk_tokens)
            file_chunks.append(
                {
                    "chunk_id": f"{notice_id}:{file_path.name}:{idx}",
                    "file_name": file_path.name,
                    "chunk_index": idx,
                    "token_count": len(chunk_tokens),
                    "text": chunk_text,
                }
            )

        all_chunks.extend(file_chunks)
        merged_text_parts.append(cleaned)
        files_payload.append(
            {
                "file_name": file_path.name,
                "file_path": str(file_path),
                "parser": parser_type,
                "token_count": len(tokens),
                "chunk_count": len(file_chunks),
            }
        )

    merged_text = "\n\n".join(merged_text_parts)
    metadata = _detect_metadata(merged_text)

    record_out.mkdir(parents=True, exist_ok=True)
    chunks_path = record_out / "chunks.json"
    chunks_path.write_text(json.dumps(all_chunks, indent=2), encoding="utf-8")

    output_payload = {
        "notice_id": notice_id,
        "files": files_payload,
        "chunks": all_chunks,
        "metadata": metadata,
        "generated_at": _utc_now(),
    }
    (record_out / "parsed_output.json").write_text(json.dumps(output_payload, indent=2), encoding="utf-8")

    return ParseResult(
        notice_id=notice_id,
        files_extracted=files_extracted,
        chunks_created=len(all_chunks),
        failures=failures,
    )


def _build_metrics(results: list[ParseResult]) -> dict[str, Any]:
    records_processed = len(results)
    files_extracted = sum(row.files_extracted for row in results)
    chunks_created = sum(row.chunks_created for row in results)
    avg_chunks = round(chunks_created / records_processed, 2) if records_processed else 0.0

    failure_counts: dict[str, int] = {}
    for row in results:
        for failure in row.failures:
            failure_counts[failure] = failure_counts.get(failure, 0) + 1

    return {
        "records_processed": records_processed,
        "files_extracted": files_extracted,
        "chunks_created": chunks_created,
        "avg_chunks_per_record": avg_chunks,
        "parsing_failures": failure_counts,
        "workers": MAX_WORKERS,
        "sample_size": SAMPLE_SIZE,
        "generated_at": _utc_now(),
    }


def main() -> None:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    notice_ids = _load_notice_ids(SAMPLE_SIZE)

    results: list[ParseResult] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(_process_notice, notice_id) for notice_id in notice_ids]
        for future in as_completed(futures):
            results.append(future.result())

    metrics = _build_metrics(results)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
