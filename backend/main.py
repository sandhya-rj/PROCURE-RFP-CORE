"""
FastAPI main application entry point.
Registers routers, middleware, lifespan events, and exception handlers.
"""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from backend.core.config import settings
from backend.core.exceptions import register_exception_handlers
from backend.core.logging_config import setup_logging
from backend.database.session import close_db, init_db

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    """Application startup and shutdown lifecycle manager."""
    # ── Startup ──
    setup_logging()
    logger.info("Starting %s v%s", settings.APP_NAME, settings.APP_VERSION)

    # Initialize database tables
    try:
        await init_db()
        logger.info("Database initialized")
    except Exception as e:
        logger.error("Database initialization failed: %s", e)

    # Ensure Elasticsearch index exists
    try:
        from backend.search.elasticsearch_service import ElasticsearchService
        es = ElasticsearchService()
        await es.ensure_index()
        logger.info("Elasticsearch index ready")
    except Exception as e:
        logger.warning("Elasticsearch not available at startup: %s", e)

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
    from backend.api.routes import agent_routes, rfp_routes, search_routes, proposal_routes, system_routes, task_routes

    app.include_router(system_routes.router,   prefix="/api",      tags=["System"])
    app.include_router(agent_routes.router,    prefix="/api/agent", tags=["Agent"])
    app.include_router(rfp_routes.router,      prefix="/api/rfps", tags=["RFPs"])
    app.include_router(search_routes.router,   prefix="/api/rfps", tags=["Search"])
    app.include_router(proposal_routes.router, prefix="/api",      tags=["Proposals"])
    app.include_router(task_routes.router,     prefix="/api/tasks",tags=["Tasks"])

    @app.get("/docs", include_in_schema=False)
    async def docs_redirect():
        return RedirectResponse(url="/api/docs")

    @app.get("/redoc", include_in_schema=False)
    async def redoc_redirect():
        return RedirectResponse(url="/api/redoc")

    return app


app = create_app()
