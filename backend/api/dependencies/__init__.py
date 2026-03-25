"""
FastAPI dependency injection providers.
"""

from backend.api.dependencies.db import get_db
from backend.api.dependencies.pagination import PaginationParams

__all__ = ["get_db", "PaginationParams"]
