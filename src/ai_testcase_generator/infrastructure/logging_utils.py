"""Logging configuration with secret redaction."""

from __future__ import annotations

import logging
import re

_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE),
    re.compile(r"(sk-[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(api[_-]?key\s*[:=]\s*['\"]?)([^'\"\s,}]+)", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    """Mask API keys and bearer tokens before emitting logs."""
    result = text
    result = _SECRET_PATTERNS[0].sub(r"\1***REDACTED***", result)
    result = _SECRET_PATTERNS[1].sub("***REDACTED***", result)
    result = _SECRET_PATTERNS[2].sub(r"\1***REDACTED***", result)
    return result


class SecretRedactingFilter(logging.Filter):
    """Logging filter that strips potential credentials from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(arg) if isinstance(arg, str) else arg for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def configure_logging(level: int = logging.INFO) -> None:
    """Configure root logger with redaction filter."""
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SecretRedactingFilter())
        root.addHandler(handler)
    else:
        for existing_handler in root.handlers:
            if not any(isinstance(f, SecretRedactingFilter) for f in existing_handler.filters):
                existing_handler.addFilter(SecretRedactingFilter())
    root.setLevel(level)
