import streamlit as st

from dispatcher.report import summarize
from ui import state
from ui.components import page_header


def _steps(plan) -> list:
    run = st.session_state.run
    config = state.smtp_config()
    configured = bool(config.server and config.email and (config.password or state.is_dry_run()))
    has_content = bool(state.get("subject").strip() and state.get("body").strip())
    files = len(plan.attachments)
    return [
        ("configuration", "Configuration", configured, "Ready" if configured else "Add the sender account"),
        ("recipients", "Recipients", bool(plan.recipients), f"{len(plan.recipients)} ready to email"),
        ("content", "Email content", has_content, "Written" if has_content else "Subject and body needed"),
        ("theme", "Theme and styling", True, state.get("template_choice")),
        ("attachments", "Attachments", True, f"{files} added" if files else "Optional, none added"),
        ("preview", "Preview and approval", st.session_state.approval is not None,
         "Approved" if st.session_state.approval else "Waiting for your approval"),
        ("report", "Sending report", run is not None, "Available" if run else "Nothing sent yet"),
    ]


def render() -> None:
    page_header("Dashboard", "Where this campaign stands and what is left to do.")
    plan = state.plan()
    sent = state.store().sent_last_24h(state.get("smtp_email"))
    cards = st.columns(4)
    cards[0].metric("Recipients", len(state.recipients()), border=True)
    cards[1].metric("Suppressed", len(state.store().suppressed()), border=True,
                    help="Addresses that will never be emailed.")
    cards[2].metric("Sent in 24 hours", f"{sent} / {state.get('max_per_day')}", border=True,
                    help="Live sends from this app and account that count toward your daily limit.")
    cards[3].metric("Mode", "Dry run" if state.is_dry_run() else "Live", border=True)

    st.subheader("Campaign steps")
    with st.container(border=True):
        for key, title, done, detail in _steps(plan):
            name, status, action = st.columns([3, 4, 1.2], vertical_alignment="center")
            icon = ":green[:material/check_circle:]" if done else ":gray[:material/radio_button_unchecked:]"
            name.markdown(f"{icon} &nbsp; **{title}**")
            status.caption(detail)
            if action.button("Open", key=f"open_{key}", width="stretch"):
                st.switch_page(st.session_state.pages[key])

    run = st.session_state.run
    if run is not None:
        snapshot = run.snapshot()
        st.subheader("Latest run")
        with st.container(border=True):
            st.markdown(f"**{snapshot.subject}**")
            summary = summarize(snapshot, len(st.session_state.run_duplicates))
            st.caption(" · ".join(f"{label}: {value}" for label, value in summary.items() if value))
