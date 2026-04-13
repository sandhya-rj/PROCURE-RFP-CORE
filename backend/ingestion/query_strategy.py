from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List


MIN_CURSOR_MOVES_BY_PARTITION: Dict[str, int] = {
    "last_7_days": 5,
    "days_7_30": 10,
    "days_30_90": 20,
    "days_90_180": 40,
    "days_180_365": 80,
    "years_1_2": 150,
    "years_2_5": 250,
    "years_5_10": 400,
    "years_10_20": 600,
}


@dataclass(slots=True)
class QueryPassConfig:
    tag: str
    query: str = "*"
    active_only: bool = False
    notice_type: str | None = None
    posted_from: str | None = None
    posted_to: str | None = None
    cursor_field: str = "postedDate"
    sort: str = "-postedDate"


def _iso_day(dt: datetime) -> str:
    return dt.date().isoformat()


def _window_bounds(now: datetime, min_days_ago: int, max_days_ago: int) -> tuple[str, str]:
    newer = now - timedelta(days=min_days_ago)
    older = now - timedelta(days=max_days_ago)
    return _iso_day(older), _iso_day(newer)


def build_query_params(config: QueryPassConfig, page_size: int) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "index": "opp",
        "mode": "search",
        "sort": config.sort,
        "q": config.query,
        "size": page_size,
    }

    if config.active_only:
        params["active"] = "true"

    if config.notice_type:
        params["noticeType"] = config.notice_type

    if config.posted_from:
        params["postedFrom"] = config.posted_from
    if config.posted_to:
        params["postedTo"] = config.posted_to

    return params


def cursor_seed_iso(config: QueryPassConfig) -> str:
    if config.posted_to:
        return config.posted_to
    return datetime.now(timezone.utc).date().isoformat()


def build_cursor_query(config: QueryPassConfig, cursor_iso: str) -> str:
    field = config.cursor_field or "postedDate"
    lower_bound = config.posted_from or "*"
    return f"{field}:[{lower_bound} TO {cursor_iso}]"


def build_date_partitions(*, active_only: bool = False, notice_type: str | None = None) -> List[QueryPassConfig]:
    now = datetime.now(timezone.utc)
    windows: list[tuple[str, int, int]] = [
        ("last_7_days", 0, 7),
        ("days_7_30", 8, 30),
        ("days_30_90", 31, 90),
        ("days_90_180", 91, 180),
        ("days_180_365", 181, 365),
        ("years_1_2", 366, 730),
        ("years_2_5", 731, 1825),
        ("years_5_10", 1826, 3650),
        ("years_10_20", 3651, 7300),
    ]

    partitions: List[QueryPassConfig] = []
    for tag, min_days_ago, max_days_ago in windows:
        posted_from, posted_to = _window_bounds(now, min_days_ago, max_days_ago)
        partitions.append(
            QueryPassConfig(
                tag=tag,
                query=f"postedDate:[{posted_from} TO {posted_to}]",
                active_only=active_only,
                notice_type=notice_type,
                posted_from=posted_from,
                posted_to=posted_to,
            )
        )

    return partitions


def min_cursor_moves_for_partition(tag: str) -> int:
    return MIN_CURSOR_MOVES_BY_PARTITION.get(tag, 20)
