"""
FastAPI main application entry point.
Registers routers, middleware, lifespan events, and exception handlers.
"""

import logging
import asyncio
from contextlib import asynccontextmanager
import os
import sys
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from backend.core.config import settings
from backend.core.exceptions import register_exception_handlers
from backend.core.logging_config import setup_logging
from backend.database.session import AsyncSessionFactory, close_db, init_db
from backend.services.discovery_service import DiscoveryService

logger = logging.getLogger(__name__)


def _enforce_python_runtime() -> None:
    if os.getenv("ALLOW_UNSUPPORTED_PYTHON", "false").strip().lower() in {"1", "true", "yes"}:
        logger.warning("Skipping strict Python runtime check due to ALLOW_UNSUPPORTED_PYTHON override")
        return

    required_major = 3
    required_minor = 11
    if (sys.version_info.major, sys.version_info.minor) != (required_major, required_minor):
        raise RuntimeError(
            f"Unsupported Python runtime {sys.version_info.major}.{sys.version_info.minor}. "
            f"Use Python {required_major}.{required_minor}.x for backend execution."
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    """Application startup and shutdown lifecycle manager."""
    # ── Startup ──
    setup_logging()
    _enforce_python_runtime()
    logger.info("Starting %s v%s", settings.APP_NAME, settings.APP_VERSION)

    # Initialize database tables
    try:
        await init_db()
        logger.info("Database initialized")
    except Exception as e:
        logger.error("Database initialization failed: %s", e)

    # Precompute vector index at startup to avoid request-path cold starts.
    try:
        discovery_service = DiscoveryService()
        async with AsyncSessionFactory() as session:
            await asyncio.wait_for(discovery_service.warmup_vector_index(session), timeout=60)
        logger.info("Vector index warmup completed")
    except Exception as e:
        logger.error("Vector index warmup failed: %s", e)

    yield

    # ── Shutdown ──
    logger.info("Shutting down %s", settings.APP_NAME)
    await close_db()


# ─── App Factory ─────────────────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Autonomous Government Procurement Intelligence Platform — "
            "AI-powered discovery, analysis, and proposal generation for government contracts."
        ),
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # ── Middleware ────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.BACKEND_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # Custom middleware (request id + timing)
    try:
        from backend.api.middleware.request_id import RequestIdMiddleware
        from backend.api.middleware.timing import TimingMiddleware
        app.add_middleware(RequestIdMiddleware)
        app.add_middleware(TimingMiddleware)
    except ImportError:
        pass

    # ── Exception Handlers ────────────────────────────────────────────────────
    register_exception_handlers(app)

    # ── Routers ───────────────────────────────────────────────────────────────
    from backend.api.routes import (
        actions_routes,
        agent_routes,
        autonomy_routes,
        auth_routes,
        decisions_routes,
        emails_routes,
        learning_routes,
        opportunities_routes,
        phase9_routes,
        pipeline_control_routes,
        pipeline_routes,
        proposal_routes,
        query_routes,
        rfp_routes,
        search_routes,
        system_routes,
        task_routes,
        trajectory2_routes,
    )

    app.include_router(system_routes.router,   prefix="/api",      tags=["System"])
    app.include_router(auth_routes.router,     prefix="/api/auth", tags=["Auth"])
    app.include_router(query_routes.router,    prefix="/api/query", tags=["Query"])
    app.include_router(opportunities_routes.router, prefix="/api/opportunities", tags=["Opportunities"])
    app.include_router(pipeline_routes.router, prefix="/api/pipeline", tags=["Pipeline"])
    app.include_router(actions_routes.router,  prefix="/api/actions", tags=["Actions"])
    app.include_router(decisions_routes.router,prefix="/api/decisions", tags=["Decisions"])
    app.include_router(emails_routes.router,   prefix="/api/emails", tags=["Emails"])
    app.include_router(learning_routes.router, prefix="/api/learning", tags=["Learning"])
    app.include_router(agent_routes.router,    prefix="/api/agent", tags=["Agent"])
    app.include_router(autonomy_routes.router, prefix="/api/autonomy", tags=["Autonomy"])
    app.include_router(phase9_routes.router,   prefix="/api/deal-closing", tags=["DealClosing"])
    app.include_router(rfp_routes.router,      prefix="/api/rfps", tags=["RFPs"])
    app.include_router(search_routes.router,   prefix="/api/rfps", tags=["Search"])
    app.include_router(pipeline_control_routes.router, prefix="/api", tags=["PipelineControl"])
    app.include_router(proposal_routes.router, prefix="/api",      tags=["Proposals"])
    app.include_router(task_routes.router,     prefix="/api/tasks",tags=["Tasks"])
    app.include_router(trajectory2_routes.router, prefix="/api/trajectory2", tags=["Trajectory2"])

    @app.get("/docs", include_in_schema=False)
    async def docs_redirect():
        return RedirectResponse(url="/api/docs")

    @app.get("/redoc", include_in_schema=False)
    async def redoc_redirect():
        return RedirectResponse(url="/api/redoc")

    return app


app = create_app()
