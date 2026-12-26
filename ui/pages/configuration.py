import streamlit as st

from dispatcher.config import SECURITY_MODES
from dispatcher.mailer import SendError, test_connection
from ui import state
from ui.components import next_step, page_header


def _secret(label: str, key: str, from_env: bool, **options) -> None:
    placeholder = "Using the value from the environment" if from_env else "Not set"
    state.bind(st.text_input, label, key, type="password", placeholder=placeholder, **options)


def render() -> None:
    page_header("Configuration", "Connect the accounts used to write and send. Keys typed here stay in this session.")
    env = state.env()

    with st.container(border=True):
        st.subheader("Sending mode")
        if env.force_dry_run:
            st.info("Dry run is locked on by the server configuration.", icon=":material/lock:")
        else:
            state.bind(st.toggle, "Dry run: build every email but send nothing", "dry_run")
        if not state.is_dry_run():
            st.warning("Live mode is on. Approved campaigns send real emails.", icon=":material/warning:")

    with st.container(border=True):
        st.subheader("Sender details")
        left, right = st.columns(2)
        with left:
            state.bind(st.text_input, "Your Name", "sender_name", placeholder="e.g. Asad Ijaz", max_chars=120)
            state.bind(st.text_input, "Company", "sender_company", max_chars=120)
        with right:
            state.bind(st.text_input, "Your Title", "sender_title", placeholder="e.g. Data Scientist", max_chars=120)
            state.bind(
                st.text_input, "Unsubscribe contact (optional)", "unsubscribe_email", max_chars=254,
                help="Adds an opt-out line and a List-Unsubscribe header. Recommended for newsletters.",
            )
        if not state.get("sender_name").strip():
            st.caption("Without a name, emails are signed as 'The Team'.")

    with st.container(border=True):
        st.subheader("SMTP account")
        left, right = st.columns(2)
        with left:
            state.bind(st.text_input, "Sender Email", "smtp_email", max_chars=254)
            state.bind(st.text_input, "SMTP Server", "smtp_server", max_chars=253)
            state.bind(st.selectbox, "Security", "smtp_security", options=list(SECURITY_MODES),
                       help="Port 587 uses STARTTLS and port 465 uses SSL/TLS. Unencrypted sending is not available.")
        with right:
            typed = state.get("smtp_password")
            _secret("App Password", "smtp_password", bool(not typed and state.smtp_config().password),
                    help="Gmail needs an App Password, not your normal password.")
            state.bind(st.number_input, "SMTP Port", "smtp_port", min_value=1, max_value=65535, step=1)
            state.bind(st.number_input, "Timeout (seconds)", "smtp_timeout", min_value=5, max_value=300, step=5)
        if st.button("Test connection", icon=":material/lan:", help="Signs in and hangs up. No email is sent."):
            try:
                with st.spinner("Connecting..."):
                    test_connection(state.smtp_config())
                st.success("Connected and signed in over a verified TLS connection.")
            except SendError as exc:
                st.error(exc.reason)

    with st.container(border=True):
        st.subheader("Sending limits")
        left, right = st.columns(2)
        with left:
            state.bind(st.number_input, "Emails per run", "max_per_run", min_value=1, max_value=10000, step=10)
            state.bind(st.number_input, "Pause between emails (seconds)", "delay_seconds",
                       min_value=0.0, max_value=300.0, step=0.5)
        with right:
            state.bind(st.number_input, "Emails per 24 hours", "max_per_day", min_value=1, max_value=10000, step=10)
            state.bind(st.number_input, "Retries after a temporary refusal", "max_retries",
                       min_value=0, max_value=5, step=1)
        st.caption("Your provider has its own limits. If it reports that one was reached, the run stops.")
        state.bind(st.checkbox, "Allow sending the same email to someone who already received it", "allow_resend")

    with st.container(border=True):
        st.subheader("Google Gemini")
        _secret("Google API Key (Text & Image)", "gemini_key", bool(env.google_api_key),
                help="Only needed for AI writing and AI images.")
        st.caption(f"Text model: `{env.text_model}` · Image model: `{env.image_model}`")

    next_step("recipients", "recipients")
