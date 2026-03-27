"""
Database session management and SQLAlchemy async engine setup.
"""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from backend.core.config import settings

logger = logging.getLogger(__name__)

# ─── Base ─────────────────────────────────────────────────────────────────────


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for all ORM models."""
    pass


# ─── Engine ───────────────────────────────────────────────────────────────────

_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.database_url,
            echo=settings.DEBUG,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
            pool_recycle=3600,
        )
        logger.info("Database engine created: %s", settings.POSTGRES_HOST)
    return _engine


# ─── Session Factory ─────────────────────────────────────────────────────────

AsyncSessionFactory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=None,    # bound lazily
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

# Alias used by some modules
AsyncSessionLocal = AsyncSessionFactory


def _configure_session_factory() -> None:
    AsyncSessionFactory.configure(bind=get_engine())


# ─── Dependency ──────────────────────────────────────────────────────────────


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: yields a database session per request."""
    _configure_session_factory()
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ─── Lifecycle ───────────────────────────────────────────────────────────────


async def init_db() -> None:
    """Create all database tables from SQLAlchemy models."""
    # Import all models to register them
    from backend.models import rfp, analysis, proposal, company  # noqa: F401

    engine = get_engine()
    _configure_session_factory()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    logger.info("Database tables created/verified")


async def close_db() -> None:
    """Dispose the database engine on shutdown."""
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        logger.info("Database engine disposed")



# ─── Dependency ──────────────────────────────────────────────────────────────


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: yields a database session per request."""
    _configure_session_factory()
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ─── Lifecycle ───────────────────────────────────────────────────────────────


async def init_db() -> None:
    """Create all database tables from SQLAlchemy models."""
    # Import all models to register them
    from backend.models import rfp, analysis, proposal, company  # noqa: F401

    engine = get_engine()
    _configure_session_factory()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    logger.info("Database tables created/verified")


async def close_db() -> None:
    """Dispose the database engine on shutdown."""
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        logger.info("Database engine disposed")
