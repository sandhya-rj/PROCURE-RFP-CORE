"""
Section detector — identifies semantic sections in RFP/RFQ/RFI documents.
"""

import re
import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# Section header patterns → section_type mapping
SECTION_PATTERNS = [
    # Project Overview / Background
    (r"(?:section\s+[a-z\d]+\s*[-–:]\s*)?(?:background|project\s+overview|statement\s+of\s+work|scope\s+of\s+work|introduction|purpose|overview)", "project_overview"),
    # Technical Requirements
    (r"(?:technical\s+requirements?|technical\s+specifications?|system\s+requirements?|functional\s+requirements?|mandatory\s+requirements?)", "technical_requirements"),
    # Compliance / Security
    (r"(?:compliance|security\s+requirements?|regulatory|fedramp|cmmc|nist|certification|accreditation)", "compliance_requirements"),
    # Submission Instructions
    (r"(?:submission\s+instructions?|proposal\s+instructions?|instructions\s+to\s+offerors?|how\s+to\s+submit|response\s+format|proposal\s+format)", "submission_instructions"),
    # Evaluation Criteria
    (r"(?:evaluation\s+(?:criteria|factors?)|basis\s+of\s+award|source\s+selection|award\s+criteria|scoring)", "evaluation_criteria"),
    # Deliverables
    (r"(?:deliverables?|milestones?|contract\s+deliverables?|work\s+products?)", "deliverables"),
    # Period of Performance
    (r"(?:period\s+of\s+performance|performance\s+period|contract\s+period|duration|timeline|schedule)", "period_of_performance"),
    # Contract Terms
    (r"(?:contract\s+terms?|terms?\s+and\s+conditions?|clauses?|provisions?|far\s+clauses?)", "contract_terms"),
    # Pricing / Cost
    (r"(?:pricing|cost|budget|financial|price\s+proposal|cost\s+proposal|payment)", "pricing"),
    # Past Performance
    (r"(?:past\s+performance|relevant\s+experience|qualifications?|experience)", "past_performance"),
]

# Minimum characters to keep a section
MIN_SECTION_CHARS = 100


def detect_sections(text: str) -> List[Dict[str, str]]:
    """
    Split document text into labelled semantic sections.

    Returns list of dicts:
        {section_type: str, title: str, content: str, start_pos: int}
    """
    if not text or not text.strip():
        return [{"section_type": "general", "title": "Full Document", "content": text, "start_pos": 0}]

    lines = text.split("\n")
    sections = []
    current_section = {"section_type": "general", "title": "Preamble", "content_lines": []}

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            current_section["content_lines"].append("")
            continue

        # Check if this line looks like a section header
        section_type = _classify_header(stripped)
        if section_type and _is_header_line(stripped, i, lines):
            # Save current section
            content = "\n".join(current_section["content_lines"]).strip()
            if len(content) >= MIN_SECTION_CHARS:
                sections.append({
                    "section_type": current_section["section_type"],
                    "title": current_section["title"],
                    "content": content,
                    "start_pos": i,
                })
            # Start new section
            current_section = {
                "section_type": section_type,
                "title": stripped,
                "content_lines": [],
            }
        else:
            current_section["content_lines"].append(line)

    # Flush final section
    content = "\n".join(current_section["content_lines"]).strip()
    if len(content) >= MIN_SECTION_CHARS:
        sections.append({
            "section_type": current_section["section_type"],
            "title": current_section["title"],
            "content": content,
            "start_pos": len(lines),
        })

    # If no sections detected, treat entire document as general
    if not sections:
        sections = [{"section_type": "general", "title": "Full Document", "content": text.strip(), "start_pos": 0}]

    logger.debug("Detected %d sections: %s", len(sections), [s["section_type"] for s in sections])
    return sections


def _classify_header(line: str) -> Optional[str]:
    """Return section_type if line matches a known section header pattern."""
    line_lower = line.lower().strip()
    # Remove leading section numbers (e.g. "1.", "2.1", "C.1")
    line_clean = re.sub(r"^[\da-z]+[\.\s]+", "", line_lower).strip()

    for pattern, section_type in SECTION_PATTERNS:
        if re.search(pattern, line_clean, re.IGNORECASE):
            return section_type
    return None


def _is_header_line(line: str, line_idx: int, all_lines: List[str]) -> bool:
    """
    Heuristic: a line is likely a section header if it is:
    - Short (<= 120 chars)
    - Followed by blank line OR next line is longer
    - Contains capital letters or all uppercase
    """
    if len(line) > 120:
        return False

    # All caps suggests a header
    words = line.split()
    if not words:
        return False

    uppercase_ratio = sum(1 for w in words if w.isupper()) / len(words)
    if uppercase_ratio > 0.5:
        return True

    # Title case check
    title_case_ratio = sum(1 for w in words if w[0].isupper()) / len(words) if words else 0
    if title_case_ratio > 0.6 and len(words) <= 10:
        return True

    return False
