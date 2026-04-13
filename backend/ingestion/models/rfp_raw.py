from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass(slots=True)
class RfpRaw:
    opportunity_id: str
    title: str
    agency: str
    posted_date: Optional[datetime]
    response_deadline: Optional[datetime]
    source_url: str
    description: str = ""
    notice_type: str = ""
    query_tag: str = ""
    ingested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    document_links: List[str] = field(default_factory=list)
    raw_payload: Dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.opportunity_id.strip():
            raise ValueError("Missing opportunity_id")
        if not self.title.strip():
            raise ValueError("Missing title")
        if not self.agency.strip():
            raise ValueError("Missing agency")
        if not self.source_url.strip():
            raise ValueError("Missing source_url")

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "opportunity_id": self.opportunity_id,
            "title": self.title,
            "agency": self.agency,
            "posted_date": self.posted_date.isoformat() if self.posted_date else None,
            "response_deadline": self.response_deadline.isoformat() if self.response_deadline else None,
            "source_url": self.source_url,
            "description": self.description,
            "notice_type": self.notice_type,
            "query_tag": self.query_tag,
            "ingested_at": self.ingested_at.isoformat(),
            "document_links": list(self.document_links),
        }
