import logging

from dispatcher.config import SECURITY_SSL, load_env_settings, resolve_smtp_password
from dispatcher.redaction import get_logger, mask_email, redact_secrets

ENV = {"SMTP_EMAIL": "me@example.com", "SMTP_PASSWORD": "abcd efgh ijkl", "SMTP_SERVER": "smtp.example.com"}


def test_safe_defaults():
    settings = load_env_settings({})
    assert settings.dry_run and settings.smtp_port == 587 and settings.max_per_run == 50


def test_bad_values_fall_back_and_are_clamped():
    settings = load_env_settings({"SMTP_PORT": "abc", "DRY_RUN": "maybe", "MAX_RETRIES": "99", "SMTP_TIMEOUT": "0"})
    assert (settings.smtp_port, settings.dry_run, settings.max_retries, settings.smtp_timeout) == (587, True, 5, 5)


def test_port_465_means_implicit_tls():
    assert load_env_settings({"SMTP_PORT": "465"}).smtp_security == SECURITY_SSL


def test_forced_dry_run_wins():
    assert load_env_settings({"DRY_RUN": "false", "FORCE_DRY_RUN": "true"}).dry_run


def test_secrets_are_not_in_repr():
    assert "abcd" not in repr(load_env_settings(ENV))


def test_environment_password_goes_only_to_its_own_server_and_account():
    env = load_env_settings(ENV)
    assert resolve_smtp_password("", "smtp.example.com", 587, "me@example.com", env) == "abcd efgh ijkl"
    assert resolve_smtp_password("", "attacker.example", 587, "me@example.com", env) == ""
    assert resolve_smtp_password("", "smtp.example.com", 2525, "me@example.com", env) == ""
    assert resolve_smtp_password("", "smtp.example.com", 587, "other@example.com", env) == ""
    assert resolve_smtp_password("typed", "other.example", 25, "x@example.com", env) == "typed"


def test_redaction():
    text = redact_secrets("login abcdefghijkl failed, key=AIzaSyFakeKeyForTests_1234567890", ["abcd efgh ijkl"])
    assert "abcdefghijkl" not in text and "AIza" not in text
    assert mask_email("to asad.ijaz@example.com") == "to a***@example.com"


def test_log_records_are_redacted(caplog):
    logger = get_logger("dispatcher.test")
    with caplog.at_level(logging.WARNING, logger="dispatcher.test"):
        try:
            raise ValueError("password=hunter22 for asad@example.com")
        except ValueError:
            logger.exception("Failed for %s", "asad@example.com")
    assert "hunter22" not in caplog.text and "asad@example.com" not in caplog.text
    assert "a***@example.com" in caplog.text
