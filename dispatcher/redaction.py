"""Keep secrets and full email addresses out of logs and on-screen errors."""
from __future__ import annotations

import base64
import logging
import re
from typing import Iterable

_EMAIL = re.compile(r"([A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]*@([A-Za-z0-9.\-]+\.[A-Za-z0-9\-]{2,})")
_GOOGLE_KEY = re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}")
_KEY_VALUE = re.compile(
    r"(?i)\b(api[_-]?key|key|password|passwd|token|authorization|secret)\b(\s*[=:]\s*)(['\"]?)[^\s'\"&,]+"
)


def redact_secrets(text: object, secrets: Iterable[str] = ()) -> str:
    result = str(text)
    for secret in secrets:
        if not secret or len(secret) < 4:
            continue
        variants = {secret, secret.replace(" ", ""), base64.b64encode(secret.encode()).decode()}
        for variant in variants:
            result = result.replace(variant, "[redacted]")
    result = _GOOGLE_KEY.sub("[redacted]", result)
    return _KEY_VALUE.sub(r"\1\2[redacted]", result)


def mask_email(text: object) -> str:
    return _EMAIL.sub(r"\1***@\2", str(text))


class RedactingFilter(logging.Filter):
    """Masks secrets and addresses, including anything inside a traceback."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
            record.exc_text = None
        record.msg = mask_email(redact_secrets(message))
        record.args = ()
        return True


def get_logger(name: str = "dispatcher") -> logging.Logger:
    logger = logging.getLogger(name)
    if not any(isinstance(f, RedactingFilter) for f in logger.filters):
        logger.addFilter(RedactingFilter())
    return logger
