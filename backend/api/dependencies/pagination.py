"""
Pagination dependency for FastAPI endpoints.
"""

from dataclasses import dataclass

from fastapi import Query

from backend.core.config import settings


@dataclass
class PaginationParams:
    """Reusable pagination parameters extracted from query string."""

    page: int = Query(default=1, ge=1, description="Page number (1-indexed)")
    size: int = Query(
        default=settings.DEFAULT_PAGE_SIZE,
        ge=1,
        le=settings.MAX_PAGE_SIZE,
        description="Items per page",
    )

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size

    def pages(self, total: int) -> int:
        if total == 0 or self.size == 0:
            return 0
        import math
        return math.ceil(total / self.size)
