"""Print strict DB verification counts for opportunities table."""

from __future__ import annotations

import asyncio
import json

from sqlalchemy import text

from backend.database.session import get_engine


CHECK_SQL = {
    "total_rows": "SELECT COUNT(*) FROM opportunities;",
    "sam_source_rows": "SELECT COUNT(*) FROM opportunities WHERE source = 'sam.gov';",
    "null_source_url_rows": "SELECT COUNT(*) FROM opportunities WHERE source_url IS NULL OR source_url = '';",
    "null_opportunity_id_rows": "SELECT COUNT(*) FROM opportunities WHERE opportunity_id IS NULL OR opportunity_id = '';",
    "forbidden_token_rows": (
        "SELECT COUNT(*) FROM opportunities "
        "WHERE opportunity_id ~* '(demo|mock|test|synthetic)' "
        "OR title ~* '(demo|mock|test|synthetic)' "
        "OR COALESCE(agency, '') ~* '(demo|mock|test|synthetic)';"
    ),
}


async def run_checks() -> dict[str, int]:
    engine = get_engine()
    async with engine.begin() as conn:
        out: dict[str, int] = {}
        for key, sql in CHECK_SQL.items():
            out[key] = int((await conn.execute(text(sql))).scalar_one())
        return out


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run_checks()), indent=2))
