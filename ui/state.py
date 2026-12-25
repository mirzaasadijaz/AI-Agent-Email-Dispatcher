"""Session state. Values live in one plain dict, because Streamlit forgets a widget's
value as soon as its page is not on screen."""
from __future__ import annotations

import os
from typing import Any, Callable, List, Optional

import streamlit as st

from dispatcher.campaign import Draft, Plan, SendPolicy
from dispatcher.config import EnvSettings, load_env_settings, resolve_smtp_password
from dispatcher.mailer import SmtpConfig, SmtpTransport
from dispatcher.recipients import Recipient
from dispatcher.signature import Signature
from dispatcher.storage import Store
from dispatcher.templates import BUILTIN_TEMPLATES, CUSTOM_STARTER, SIMPLE_NAME

CUSTOM_CHOICE = "Custom HTML Theme"
SAVED_PREFIX = "Saved: "
MODE_PROMPT = "Generate from Prompt"
MODE_EXACT = "Provide Exact Content"


@st.cache_resource
def _open_store(directory: str) -> Store:
    return Store(directory)


def env() -> EnvSettings:
    return load_env_settings()


def store() -> Store:
    return _open_store(os.path.abspath(env().data_dir))


def init() -> None:
    if "values" in st.session_state:
        return
    e = env()
    st.session_state.values = {
        "gemini_key": "", "smtp_password": "",
        "smtp_server": e.smtp_server, "smtp_port": e.smtp_port, "smtp_security": e.smtp_security,
        "smtp_email": e.smtp_email, "smtp_timeout": e.smtp_timeout,
        "dry_run": e.dry_run, "max_per_run": e.max_per_run, "max_per_day": e.max_per_day,
        "delay_seconds": e.delay_seconds, "max_retries": e.max_retries, "allow_resend": False,
        "sender_name": "", "sender_title": "", "sender_company": "", "unsubscribe_email": "",
        "input_mode": MODE_PROMPT, "prompt": "", "tone": "Business", "generate_subject": True,
        "with_image": False, "subject": "", "body": "",
        "template_choice": SIMPLE_NAME, "custom_html": CUSTOM_STARTER,
        "sig_enabled": False, "sig_portfolio": "", "sig_linkedin": "", "sig_github": "", "sig_email": "",
        "sig_photo": "",
    }
    st.session_state.recipients = []
    st.session_state.invalid = []
    st.session_state.duplicates = []
    st.session_state.attachments = []
    st.session_state.approval = None
    st.session_state.run = None
    st.session_state.run_duplicates = []
    st.session_state.previous_draft = None
    st.session_state.connection_ok = None


def sync() -> None:
    """Copy edits made in the browser before anything reads them.

    Without this, code that runs above a widget would still see the value from before the edit.
    """
    values = st.session_state["values"]
    for key in values:
        if f"w_{key}" in st.session_state:
            values[key] = st.session_state[f"w_{key}"]


def get(key: str) -> Any:
    return st.session_state["values"][key]


def put(key: str, value: Any) -> None:
    """Change a value from code. The widget picks it up on the next run."""
    st.session_state["values"][key] = value
    st.session_state.pop(f"w_{key}", None)


def bind(widget: Callable, label: str, key: str, **options: Any) -> Any:
    """Draw a widget whose value survives page changes."""
    widget_key = f"w_{key}"
    if widget_key not in st.session_state:
        value = get(key)
        choices = options.get("options")
        if choices is not None and value not in choices:
            value = choices[0]
        st.session_state[widget_key] = value
    result = widget(label, key=widget_key, **options)
    st.session_state["values"][key] = result
    return result


def flash(message: str, icon: str = ":material/check_circle:") -> None:
    """Show a toast after the next rerun."""
    st.session_state.setdefault("flashes", []).append((message, icon))


def show_flashes() -> None:
    for message, icon in st.session_state.pop("flashes", []):
        st.toast(message, icon=icon)


def recipients() -> List[Recipient]:
    return st.session_state.recipients


def gemini_key() -> str:
    return get("gemini_key").strip() or env().google_api_key


def smtp_config() -> SmtpConfig:
    password = resolve_smtp_password(
        get("smtp_password"), get("smtp_server"), get("smtp_port"), get("smtp_email"), env()
    )
    return SmtpConfig(
        server=get("smtp_server").strip(), port=int(get("smtp_port")), email=get("smtp_email").strip(),
        password=password, security=get("smtp_security"), timeout=int(get("smtp_timeout")),
    )


def make_transport() -> SmtpTransport:
    return SmtpTransport(smtp_config())


def is_dry_run() -> bool:
    return env().force_dry_run or bool(get("dry_run"))


def signature() -> Signature:
    return Signature(
        full_name=get("sender_name"), title=get("sender_title"), company=get("sender_company"),
        portfolio_url=get("sig_portfolio"), linkedin_url=get("sig_linkedin"), github_url=get("sig_github"),
        email=get("sig_email"), photo_b64=get("sig_photo"),
    )


def load_signature(value: Signature) -> None:
    for key, attribute in {
        "sender_name": "full_name", "sender_title": "title", "sender_company": "company",
        "sig_portfolio": "portfolio_url", "sig_linkedin": "linkedin_url", "sig_github": "github_url",
        "sig_email": "email", "sig_photo": "photo_b64",
    }.items():
        put(key, getattr(value, attribute))
    put("sig_enabled", True)


def template_choices() -> List[str]:
    return [*BUILTIN_TEMPLATES, *(SAVED_PREFIX + name for name in store().items("template")), CUSTOM_CHOICE]


def template_source() -> str:
    choice = get("template_choice")
    if choice == CUSTOM_CHOICE:
        return get("custom_html")
    if choice.startswith(SAVED_PREFIX):
        return str(store().items("template").get(choice[len(SAVED_PREFIX):], ""))
    return BUILTIN_TEMPLATES[choice]


def draft(for_recipients: Optional[List[Recipient]] = None) -> Draft:
    return Draft(
        subject=get("subject"), body=get("body"),
        recipients=recipients() if for_recipients is None else for_recipients,
        sender_email=get("smtp_email").strip(), sender_name=get("sender_name"), sender_title=get("sender_title"),
        sender_company=get("sender_company"), template=template_source(),
        signature=signature() if get("sig_enabled") else None,
        attachments=st.session_state.attachments, unsubscribe_email=get("unsubscribe_email").strip(),
        smtp_server=get("smtp_server").strip(), smtp_port=int(get("smtp_port")), smtp_security=get("smtp_security"),
        policy=SendPolicy(
            dry_run=is_dry_run(), max_per_run=int(get("max_per_run")), max_per_day=int(get("max_per_day")),
            delay_seconds=float(get("delay_seconds")), max_retries=int(get("max_retries")),
            allow_resend=bool(get("allow_resend")),
        ),
    )


def plan() -> Plan:
    return Plan(draft(), store().suppressed_keys())


def drop_stale_approval() -> None:
    """Runs on every rerun, so undoing an edit does not bring an old approval back."""
    approval = st.session_state.approval
    if approval is not None and not approval.matches(plan()):
        st.session_state.approval = None
        st.session_state.approval_dropped = True


def running() -> bool:
    run = st.session_state.run
    return run is not None and run.snapshot().running
