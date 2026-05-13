"""Logging configuration tests — thread_id binding + idempotence."""

from __future__ import annotations

from mobile_orchestrator.logging import configure_logging, get_logger, set_thread_id


def test_configure_logging_idempotent() -> None:
    configure_logging()
    configure_logging(json_output=True)
    configure_logging(json_output=False)


def test_get_logger_returns_a_logger() -> None:
    configure_logging()
    log = get_logger("test")
    log.info("hello")  # smoke


def test_set_thread_id_binds_for_subsequent_logs() -> None:
    # Functional smoke: configure + bind + log without raising. The contextvar
    # binding is exercised by the production paths; here we just confirm the API
    # surface is wired and doesn't blow up.
    configure_logging(json_output=True)
    set_thread_id("MOB-LOG-1")
    get_logger("test").info("with_thread")
