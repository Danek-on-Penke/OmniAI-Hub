"""Structured JSONL logging with mandatory SecretRedactor scrubbing."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.core.security import SecretRedactor


class RedactingJsonlFormatter(logging.Formatter):
    """Formats log records as single-line JSONL after redacting secrets."""

    def __init__(self, redactor: SecretRedactor) -> None:
        super().__init__()
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        message = record.getMessage()
        payload: dict[str, Any] = {
            "ts": ts,
            "level": record.levelname,
            "logger": record.name,
            "trace_id": getattr(record, "trace_id", None),
            "conversation_id": getattr(record, "conversation_id", None),
            "provider_id": getattr(record, "provider_id", None),
            "event": getattr(record, "event", "log"),
            "duration_ms": getattr(record, "duration_ms", None),
            "msg": self._redactor.redact(message),
        }
        if record.exc_info:
            exc_text = self.formatException(record.exc_info)
            payload["exception"] = self._redactor.redact(exc_text)
        extra_details = getattr(record, "details", None)
        if extra_details is not None:
            payload["details"] = self._redactor.redact_obj(extra_details)
        return json.dumps(payload, ensure_ascii=False)


class RedactingStreamFormatter(logging.Formatter):
    """Human-readable console formatter that scrubs all secrets."""

    def __init__(self, redactor: SecretRedactor) -> None:
        super().__init__("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return self._redactor.redact(formatted)


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs secrets from record.msg and tuple/dict record.args."""

    def __init__(self, redactor: SecretRedactor) -> None:
        super().__init__()
        self._redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redactor.redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                self._redactor.redact(a) if isinstance(a, str) else a for a in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                k: (self._redactor.redact(v) if isinstance(v, str) else v)
                for k, v in record.args.items()
            }
        return True


def configure_logging(
    logs_dir: Path,
    redactor: SecretRedactor,
    level: int = logging.INFO,
) -> logging.Logger:
    """Configure root 'omniai' logger and attach redacting filter to uvicorn loggers."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    log_file = logs_dir / f"hub-{date_tag}.jsonl"

    logger = logging.getLogger("omniai")
    logger.setLevel(level)
    logger.propagate = False

    # Close any prior handlers cleanly (important on Windows before removing temp logs).
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    file_handler = RotatingFileHandler(
        filename=str(log_file),
        maxBytes=20 * 1024 * 1024,
        backupCount=14,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(RedactingJsonlFormatter(redactor))

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(level)
    stream_handler.setFormatter(RedactingStreamFormatter(redactor))

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)

    redacting_filter = SecretRedactingFilter(redactor)
    for uvicorn_logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(uvicorn_logger_name)
        uv_logger.filters = [
            f for f in uv_logger.filters if not isinstance(f, SecretRedactingFilter)
        ]
        uv_logger.addFilter(redacting_filter)

    return logger


def shutdown_logging() -> None:
    """Flush and close all 'omniai' handlers to avoid Windows file locks."""
    logger = logging.getLogger("omniai")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.flush()
        handler.close()
