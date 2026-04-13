"""Database writer for raw opportunities ingestion with strict upsert semantics."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List

from sqlalchemy import text

from backend.database.session import get_engine
from backend.ingestion.parser import parse_deadline_to_iso, valid_structured_opportunity


logger = logging.getLogger(__name__)


CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS opportunities (
    id UUID PRIMARY KEY,
    opportunity_id TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    agency TEXT,
    description TEXT,
    notice_type TEXT,
    posted_date TIMESTAMPTZ,
    response_deadline TIMESTAMPTZ,
    source TEXT NOT NULL CHECK (source = 'sam.gov'),
    source_url TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


ALTER_TABLE_STATEMENTS = [
    "ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS notice_type TEXT;",
    "ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS posted_date TIMESTAMPTZ;",
    "ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS response_deadline TIMESTAMPTZ;",
]


UPSERT_SQL = """
INSERT INTO opportunities (
    id,
    opportunity_id,
    title,
    agency,
    description,
    notice_type,
    posted_date,
    response_deadline,
    source,
    source_url
)
VALUES (
    :id,
    :opportunity_id,
    :title,
    :agency,
    :description,
    :notice_type,
    :posted_date,
    :response_deadline,
    :source,
    :source_url
)
ON CONFLICT (opportunity_id)
DO UPDATE SET
    title = EXCLUDED.title,
    agency = EXCLUDED.agency,
    description = EXCLUDED.description,
    notice_type = EXCLUDED.notice_type,
    posted_date = COALESCE(EXCLUDED.posted_date, opportunities.posted_date),
    response_deadline = COALESCE(EXCLUDED.response_deadline, opportunities.response_deadline),
    source_url = EXCLUDED.source_url
RETURNING (xmax = 0) AS inserted;
"""


class OpportunityDBWriter:
    """Writes structured SAM opportunities into Postgres."""

    async def ensure_table(self) -> None:
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.execute(text(CREATE_TABLE_SQL))
            for stmt in ALTER_TABLE_STATEMENTS:
                await conn.execute(text(stmt))

    async def insert_opportunities(self, opportunities: List[Dict[str, Any]]) -> Dict[str, int]:
        if not opportunities:
            return {"inserted": 0, "skipped": 0, "invalid": 0, "duplicates": 0}

        engine = get_engine()
        inserted = 0
        invalid = 0
        duplicates = 0
        async with engine.begin() as conn:
            for item in opportunities:
                payload = {
                    "id": str(uuid.uuid4()),
                    "opportunity_id": str(item.get("opportunity_id") or "").strip(),
                    "title": str(item.get("title") or "").strip(),
                    "agency": str(item.get("agency") or "").strip(),
                    "description": str(item.get("description") or "").strip(),
                    "notice_type": str(item.get("notice_type") or "").strip(),
                    "posted_date": parse_deadline_to_iso(str(item.get("posted_date") or "")),
                    "response_deadline": parse_deadline_to_iso(str(item.get("response_deadline") or "")),
                    "source": str(item.get("source") or "").strip(),
                    "source_url": str(item.get("source_url") or "").strip(),
                }
                if not valid_structured_opportunity(payload):
                    logger.info(
                        "db_writer.skip reason=invalid_payload opportunity_id=%s title_present=%s source_url_present=%s",
                        payload["opportunity_id"],
                        bool(payload["title"]),
                        bool(payload["source_url"]),
                    )
                    invalid += 1
                    continue

                result = await conn.execute(text(UPSERT_SQL), payload)
                inserted_flag = result.scalar_one_or_none()
                if bool(inserted_flag):
                    inserted += 1
                else:
                    duplicates += 1

        skipped = invalid + duplicates
        if invalid or duplicates:
            logger.info(
                "db_writer.summary inserted=%s skipped=%s invalid=%s duplicates=%s",
                inserted,
                skipped,
                invalid,
                duplicates,
            )

        return {
            "inserted": inserted,
            "skipped": skipped,
            "invalid": invalid,
            "duplicates": duplicates,
        }

    async def fetch_sample_rows(self, limit: int = 5) -> List[Dict[str, Any]]:
        engine = get_engine()
        query = text(
            """
            SELECT opportunity_id, title, agency, notice_type, posted_date, response_deadline, source, source_url
            FROM opportunities
            ORDER BY created_at DESC
            LIMIT :limit;
            """
        )
        async with engine.begin() as conn:
            result = await conn.execute(query, {"limit": limit})
            rows = result.mappings().all()

        return [dict(row) for row in rows]
