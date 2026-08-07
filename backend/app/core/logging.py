"""Structured logging setup (structlog) with daily-rotating file output.

Call `configure_logging()` once at application startup. Every module should
then obtain a logger via `structlog.get_logger(__name__)` — no bare `print()`
in application code (CLAUDE.md §4).
"""

import logging
import logging.handlers
import sys
from pathlib import Path

import structlog

from app.core.config import Settings


def configure_logging(settings: Settings) -> None:
    log_dir = Path(settings.LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    file_handler = logging.handlers.TimedRotatingFileHandler(
        filename=log_dir / f"{settings.APP_NAME}.log",
        when="midnight",
        backupCount=14,
        utc=True,
    )
    handlers.append(file_handler)

    error_handler = logging.handlers.TimedRotatingFileHandler(
        filename=log_dir / f"{settings.APP_NAME}.error.log",
        when="midnight",
        backupCount=30,
        utc=True,
    )
    error_handler.setLevel(logging.ERROR)
    handlers.append(error_handler)

    logging.basicConfig(level=level, handlers=handlers, format="%(message)s")

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if settings.LOG_JSON
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )
    for handler in handlers:
        handler.setFormatter(formatter)
