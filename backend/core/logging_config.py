"""
Structured logging configuration using Python logging with JSON output support.
"""

import logging
import logging.config
import sys
from typing import Optional

from backend.core.config import settings


def setup_logging(log_level: Optional[str] = None) -> None:
    """
    Configure application-wide logging.
    Uses structured formatting for production, simple for debug.
    """
    level = log_level or settings.LOG_LEVEL
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    # Suppress noisy third-party loggers
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("elasticsearch").setLevel(logging.WARNING)
    logging.getLogger("chromadb").setLevel(logging.WARNING)
    logging.getLogger("scrapy").setLevel(logging.WARNING)
    logging.getLogger("celery").setLevel(logging.INFO)
    logging.getLogger("sqlalchemy.engine").setLevel(
        logging.DEBUG if settings.DEBUG else logging.WARNING
    )

    config = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "standard": {
                "format": (
                    "%(asctime)s | %(levelname)-8s | %(name)s:%(lineno)d | %(message)s"
                ),
                "datefmt": "%Y-%m-%d %H:%M:%S",
            },
            "detailed": {
                "format": (
                    "%(asctime)s | %(levelname)-8s | [%(process)d-%(thread)d] "
                    "%(name)s:%(funcName)s:%(lineno)d | %(message)s"
                ),
                "datefmt": "%Y-%m-%dT%H:%M:%S",
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "stream": sys.stdout,
                "formatter": "standard",
                "level": numeric_level,
            },
            "file": {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": "/app/logs/govprocure.log",
                "maxBytes": 10_485_760,  # 10 MB
                "backupCount": 5,
                "formatter": "detailed",
                "level": numeric_level,
                "encoding": "utf-8",
            },
        },
        "root": {
            "level": numeric_level,
            "handlers": ["console"],
        },
        "loggers": {
            "backend": {
                "level": numeric_level,
                "handlers": ["console"],
                "propagate": False,
            },
            "uvicorn": {
                "level": "INFO",
                "handlers": ["console"],
                "propagate": False,
            },
            "uvicorn.error": {
                "level": "INFO",
                "handlers": ["console"],
                "propagate": False,
            },
            "uvicorn.access": {
                "level": "WARNING",
                "handlers": ["console"],
                "propagate": False,
            },
            "gunicorn.error": {
                "level": "INFO",
                "handlers": ["console"],
                "propagate": False,
            },
        },
    }

    # Add file handler in production
    if not settings.DEBUG:
        import os
        os.makedirs("/app/logs", exist_ok=True)
        config["root"]["handlers"].append("file")
        config["loggers"]["backend"]["handlers"].append("file")

    logging.config.dictConfig(config)
    logging.getLogger(__name__).info(
        "Logging configured — level=%s debug=%s", level, settings.DEBUG
    )
