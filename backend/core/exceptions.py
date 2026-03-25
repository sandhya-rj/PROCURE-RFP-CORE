"""
Core exceptions for the procurement platform.
"""

from typing import Any, Dict, Optional
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class ProcurementBaseError(Exception):
    """Base exception for all platform errors."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class RFPNotFoundException(ProcurementBaseError):
    pass


class AIAnalysisError(ProcurementBaseError):
    pass


class ProposalGenerationError(ProcurementBaseError):
    pass


class ScoringError(ProcurementBaseError):
    pass


class SearchIndexError(ProcurementBaseError):
    pass


class DocumentProcessingError(ProcurementBaseError):
    pass


class CrawlerError(ProcurementBaseError):
    pass


def register_exception_handlers(app: FastAPI) -> None:
    """Register all custom exception handlers on the FastAPI app."""

    @app.exception_handler(RFPNotFoundException)
    async def rfp_not_found_handler(request: Request, exc: RFPNotFoundException):
        return JSONResponse(
            status_code=404,
            content={"error": "RFP not found", "message": exc.message, "details": exc.details},
        )

    @app.exception_handler(AIAnalysisError)
    async def ai_analysis_error_handler(request: Request, exc: AIAnalysisError):
        return JSONResponse(
            status_code=502,
            content={"error": "AI analysis failed", "message": exc.message, "details": exc.details},
        )

    @app.exception_handler(ProposalGenerationError)
    async def proposal_error_handler(request: Request, exc: ProposalGenerationError):
        return JSONResponse(
            status_code=422,
            content={"error": "Proposal generation failed", "message": exc.message, "details": exc.details},
        )

    @app.exception_handler(SearchIndexError)
    async def search_error_handler(request: Request, exc: SearchIndexError):
        return JSONResponse(
            status_code=503,
            content={"error": "Search service error", "message": exc.message},
        )

    @app.exception_handler(DocumentProcessingError)
    async def doc_processing_handler(request: Request, exc: DocumentProcessingError):
        return JSONResponse(
            status_code=422,
            content={"error": "Document processing failed", "message": exc.message},
        )

    @app.exception_handler(CrawlerError)
    async def crawler_error_handler(request: Request, exc: CrawlerError):
        return JSONResponse(
            status_code=502,
            content={"error": "Crawler error", "message": exc.message},
        )

    @app.exception_handler(ProcurementBaseError)
    async def base_error_handler(request: Request, exc: ProcurementBaseError):
        return JSONResponse(
            status_code=500,
            content={"error": "Internal error", "message": exc.message, "details": exc.details},
        )
