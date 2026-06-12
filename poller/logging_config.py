"""Structlog logging — console (default) o JSON (LOG_FORMAT=json)."""
import logging
import os
import sys

import structlog

_SILENCE = [
    "httpx",
    "httpcore",
    "anthropic",
    "langsmith",
    "googleapiclient",
    "googleapiclient.discovery_cache",
    "googleapiclient.discovery",
    "google.auth",
    "google_auth_httplib2",
    "urllib3",
    "uvicorn.access",
]

_SHARED_PRE = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
]


def configure_logging(level: str = "INFO") -> None:
    fmt = os.getenv("LOG_FORMAT", "console").lower()

    if fmt == "json":
        processors = [
            *_SHARED_PRE,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.ExceptionRenderer(),
            structlog.processors.JSONRenderer(),
        ]
    else:
        processors = [
            *_SHARED_PRE,
            structlog.processors.TimeStamper(fmt="%H:%M:%S"),
            structlog.processors.StackInfoRenderer(),
            structlog.dev.ConsoleRenderer(
                colors=True,
                exception_formatter=structlog.dev.plain_traceback,
            ),
        ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
    )
    for name in _SILENCE:
        logging.getLogger(name).setLevel(logging.WARNING)
