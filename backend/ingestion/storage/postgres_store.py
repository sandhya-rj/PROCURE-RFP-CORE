from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import bindparam, text

from backend.database.session import get_engine
from backend.ingestion.models.rfp_raw import RfpRaw
from backend.ingestion.utils.hash import opportunity_hash

logger = logging.getLogger(__name__)


CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS rfp_raw (
    id TEXT PRIMARY KEY,
    opportunity_id TEXT UNIQUE NOT NULL,
    dedup_hash TEXT,
    title TEXT NOT NULL,
    agency TEXT NOT NULL,
    notice_type TEXT,
    query_tag TEXT,
    ingested_at TIMESTAMPTZ,
    posted_date TIMESTAMPTZ NULL,
    deadline TIMESTAMPTZ NULL,
    source_url TEXT NOT NULL,
    file_path TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

UPSERT_SQL = """
INSERT INTO rfp_raw (
    id,
    opportunity_id,
    dedup_hash,
    title,
    agency,
    notice_type,
    query_tag,
    ingested_at,
    posted_date,
    deadline,
    source_url,
    file_path
)
VALUES (
    :id,
    :opportunity_id,
    :dedup_hash,
    :title,
    :agency,
    :notice_type,
    :query_tag,
    :ingested_at,
    :posted_date,
    :deadline,
    :source_url,
    :file_path
)
ON CONFLICT (opportunity_id) DO UPDATE
SET
    dedup_hash = EXCLUDED.dedup_hash,
    title = EXCLUDED.title,
    agency = EXCLUDED.agency,
    notice_type = EXCLUDED.notice_type,
    query_tag = EXCLUDED.query_tag,
    ingested_at = EXCLUDED.ingested_at,
    posted_date = EXCLUDED.posted_date,
    deadline = EXCLUDED.deadline,
    source_url = EXCLUDED.source_url,
    file_path = EXCLUDED.file_path
RETURNING (xmax = 0) AS inserted;
"""

SECONDARY_DEDUP_SQL = """
SELECT opportunity_id
FROM rfp_raw
WHERE dedup_hash = :dedup_hash
LIMIT 1;
"""

ALTER_TABLE_SQL = """
ALTER TABLE rfp_raw
    ADD COLUMN IF NOT EXISTS dedup_hash TEXT,
    ADD COLUMN IF NOT EXISTS notice_type TEXT,
    ADD COLUMN IF NOT EXISTS query_tag TEXT,
    ADD COLUMN IF NOT EXISTS ingested_at TIMESTAMPTZ;
"""

EXISTING_OPPORTUNITY_IDS_SQL = text(
    "SELECT opportunity_id FROM rfp_raw WHERE opportunity_id IN :opportunity_ids"
).bindparams(bindparam("opportunity_ids", expanding=True))


@dataclass(slots=True)
class UpsertResult:
    inserted: bool


class PostgresStore:
    EXISTING_LOOKUP_CHUNK_SIZE = 500

    async def ensure_table(self) -> None:
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.execute(text(CREATE_TABLE_SQL))
            await conn.execute(text(ALTER_TABLE_SQL))

    async def upsert(self, rfp: RfpRaw, file_path: str) -> UpsertResult:
        dedup_hash = opportunity_hash(
            f"{rfp.title.strip().lower()}|{rfp.agency.strip().lower()}|{rfp.posted_date.isoformat() if rfp.posted_date else ''}"
        )
        payload = {
            "id": opportunity_hash(rfp.opportunity_id),
            "opportunity_id": rfp.opportunity_id,
            "dedup_hash": dedup_hash,
            "title": rfp.title,
            "agency": rfp.agency,
            "notice_type": rfp.notice_type,
            "query_tag": rfp.query_tag,
            "ingested_at": rfp.ingested_at,
            "posted_date": rfp.posted_date,
            "deadline": rfp.response_deadline,
            "source_url": rfp.source_url,
            "file_path": file_path,
        }

        engine = get_engine()
        async with engine.begin() as conn:
            duplicate = await conn.execute(text(SECONDARY_DEDUP_SQL), {"dedup_hash": dedup_hash})
            existing_id: Optional[str] = duplicate.scalar_one_or_none()
            if existing_id and existing_id != rfp.opportunity_id:
                logger.info(
                    "postgres_store.secondary_duplicate opportunity_id=%s existing_opportunity_id=%s",
                    rfp.opportunity_id,
                    existing_id,
                )
                return UpsertResult(inserted=False)

            result = await conn.execute(text(UPSERT_SQL), payload)
            inserted = bool(result.scalar_one())

        return UpsertResult(inserted=inserted)

    async def existing_opportunity_ids(self, opportunity_ids: list[str]) -> set[str]:
        if not opportunity_ids:
            return set()

        unique_ids = list({opportunity_id for opportunity_id in opportunity_ids if opportunity_id})
        if not unique_ids:
            return set()

        engine = get_engine()
        existing: set[str] = set()
        async with engine.begin() as conn:
            for start in range(0, len(unique_ids), self.EXISTING_LOOKUP_CHUNK_SIZE):
                chunk = unique_ids[start : start + self.EXISTING_LOOKUP_CHUNK_SIZE]
                result = await conn.execute(EXISTING_OPPORTUNITY_IDS_SQL, {"opportunity_ids": chunk})
                existing.update(str(row) for row in result.scalars().all() if row)
        return existing
