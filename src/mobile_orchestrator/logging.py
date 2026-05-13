"""Structlog configuration with a thread_id contextvar bound at every node entry.

Every log line carries the JIRA key (thread_id). Output is pretty in TTY contexts,
JSON otherwise (CI, prod).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import MutableMapping
from contextvars import ContextVar
from typing import Any

import structlog

_thread_id: ContextVar[str | None] = ContextVar("thread_id", default=None)


def _bind_thread_id(
    _logger: Any,
    _method: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    tid = _thread_id.get()
    if tid is not None:
        event_dict.setdefault("thread_id", tid)
    return event_dict


def configure_logging(*, json_output: bool | None = None) -> None:
    """Idempotent. Call once at process start. ``json_output`` defaults to TTY-aware."""
    if json_output is None:
        json_output = not sys.stderr.isatty()

    renderer: Any = (
        structlog.processors.JSONRenderer() if json_output else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _bind_thread_id,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        cache_logger_on_first_use=True,
    )


def set_thread_id(thread_id: str) -> None:
    """Bind the JIRA key to the contextvar so every log line picks it up automatically."""
    _thread_id.set(thread_id)


def get_logger(name: str | None = None) -> Any:
    """Get a structlog logger. Use module ``__name__`` for the namespace."""
    return structlog.get_logger(name)
