"""Settings read from the environment, and the rules for using environment secrets."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping, Optional

DEFAULT_TEXT_MODEL = "gemini-flash-latest"
DEFAULT_IMAGE_MODEL = "gemini-nano-banana-3"

SECURITY_STARTTLS = "STARTTLS"
SECURITY_SSL = "SSL/TLS"
SECURITY_MODES = (SECURITY_STARTTLS, SECURITY_SSL)


def _int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(str(env.get(name) or default).strip())
    except ValueError:
        value = default
    return max(low, min(high, value))


def _float(env: Mapping[str, str], name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(str(env.get(name) or default).strip())
    except ValueError:
        value = default
    return max(low, min(high, value))


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = (env.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class EnvSettings:
    """Defaults taken from the environment. Secrets are kept out of repr()."""

    google_api_key: str = field(default="", repr=False)
    text_model: str = DEFAULT_TEXT_MODEL
    image_model: str = DEFAULT_IMAGE_MODEL
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_security: str = SECURITY_STARTTLS
    smtp_email: str = ""
    smtp_password: str = field(default="", repr=False)
    smtp_timeout: int = 30
    dry_run: bool = True
    force_dry_run: bool = False
    max_per_run: int = 50
    max_per_day: int = 200
    delay_seconds: float = 2.0
    max_retries: int = 2
    data_dir: str = "data"
    access_password: str = field(default="", repr=False)


def load_env_settings(env: Optional[Mapping[str, str]] = None) -> EnvSettings:
    env = os.environ if env is None else env
    port = _int(env, "SMTP_PORT", 587, 1, 65535)
    security = (env.get("SMTP_SECURITY") or "").strip().lower()
    if security in {"ssl", "ssl/tls", "smtps"}:
        mode = SECURITY_SSL
    elif security == "starttls":
        mode = SECURITY_STARTTLS
    else:
        mode = SECURITY_SSL if port == 465 else SECURITY_STARTTLS
    force = _bool(env, "FORCE_DRY_RUN", False)
    return EnvSettings(
        google_api_key=(env.get("GOOGLE_API_KEY") or "").strip(),
        text_model=(env.get("GEMINI_TEXT_MODEL") or DEFAULT_TEXT_MODEL).strip(),
        image_model=(env.get("GEMINI_IMAGE_MODEL") or DEFAULT_IMAGE_MODEL).strip(),
        smtp_server=(env.get("SMTP_SERVER") or "smtp.gmail.com").strip(),
        smtp_port=port,
        smtp_security=mode,
        smtp_email=(env.get("SMTP_EMAIL") or "").strip(),
        smtp_password=env.get("SMTP_PASSWORD") or "",
        smtp_timeout=_int(env, "SMTP_TIMEOUT", 30, 5, 300),
        dry_run=True if force else _bool(env, "DRY_RUN", True),
        force_dry_run=force,
        max_per_run=_int(env, "MAX_EMAILS_PER_RUN", 50, 1, 10000),
        max_per_day=_int(env, "MAX_EMAILS_PER_DAY", 200, 1, 10000),
        delay_seconds=_float(env, "SEND_DELAY_SECONDS", 2.0, 0.0, 300.0),
        max_retries=_int(env, "MAX_RETRIES", 2, 0, 5),
        data_dir=(env.get("DISPATCHER_DATA_DIR") or "data").strip(),
        access_password=env.get("APP_ACCESS_PASSWORD") or "",
    )


def resolve_smtp_password(typed: str, server: str, port: int, email: str, env: EnvSettings) -> str:
    """Pick the SMTP password for a connection.

    The environment password is released only to the exact server and account it was
    configured for. Otherwise anyone who can open the app could point it at their own
    server and collect the password.
    """
    if typed:
        return typed
    same_target = (
        server.strip().lower() == env.smtp_server.lower()
        and int(port) == env.smtp_port
        and email.strip().lower() == env.smtp_email.lower()
    )
    return env.smtp_password if same_target else ""
