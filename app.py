"""Entry point: streamlit run app.py"""
import hmac

import streamlit as st
from dotenv import load_dotenv

from ui import state
from ui.components import CSS
from ui.pages import attachments, configuration, content, dashboard, preview, recipients, report, theme

load_dotenv()

STEPS = [
    ("configuration", "Configuration", configuration.render, ":material/settings:"),
    ("recipients", "Recipients", recipients.render, ":material/group:"),
    ("content", "Email content", content.render, ":material/edit_note:"),
    ("theme", "Theme and styling", theme.render, ":material/palette:"),
    ("attachments", "Attachments", attachments.render, ":material/attach_file:"),
    ("preview", "Preview and approval", preview.render, ":material/verified:"),
    ("report", "Sending report", report.render, ":material/monitoring:"),
]


def access_granted() -> bool:
    """Optional shared password for deployments that other people can reach."""
    expected = state.env().access_password
    if not expected or st.session_state.get("signed_in"):
        return True
    st.title("Email Dispatcher")
    with st.form("sign_in"):
        typed = st.text_input("Access password", type="password")
        if st.form_submit_button("Sign in", type="primary"):
            if hmac.compare_digest(typed.encode(), expected.encode()):
                st.session_state.signed_in = True
                st.rerun()
            st.error("That password is not correct.")
    return False


def sidebar_status() -> None:
    with st.sidebar:
        if state.is_dry_run():
            st.badge("Dry run: nothing is sent", icon=":material/shield:", color="green")
        else:
            st.badge("Live sending is on", icon=":material/warning:", color="orange")
        st.caption(f"{len(state.recipients())} recipient(s) in this session")


def main() -> None:
    st.set_page_config(page_title="AI Email Dispatcher", page_icon=":material/outgoing_mail:", layout="wide")
    st.html(CSS)
    st.logo("assets/logo.svg", size="large")
    if not access_granted():
        return
    state.init()
    state.sync()
    state.drop_stale_approval()
    state.show_flashes()

    home = st.Page(dashboard.render, title="Dashboard", icon=":material/dashboard:", url_path="dashboard", default=True)
    pages = {key: st.Page(run, title=title, icon=icon, url_path=key) for key, title, run, icon in STEPS}
    st.session_state.pages = pages
    current = st.navigation({"": [home], "Campaign": list(pages.values())}, expanded=True)
    sidebar_status()
    current.run()


main()
