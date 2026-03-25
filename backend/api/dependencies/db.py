"""
Database session dependency for FastAPI routes.

Re-exports the session generator from database.session so routes can
import from a single `dependencies` package.
"""

from backend.database.session import get_db_session as get_db  # noqa: F401

__all__ = ["get_db"]
