from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from dispatcher.report import COLUMNS, rows, summarize, to_csv
from dispatcher.runner import PENDING
from ui import state
from ui.components import page_header


def _progress(snapshot, run) -> None:
    done = len(snapshot.records) - snapshot.count(PENDING)
    total = max(1, len(snapshot.records))
    verb = "Simulating" if snapshot.dry_run else "Sending"
    st.progress(done / total, text=f"{verb if snapshot.running else 'Finished'}: {done} of {len(snapshot.records)}")
    if snapshot.running and st.button("Stop after the current email", icon=":material/stop_circle:"):
        run.stop()


def _body(run) -> None:
    snapshot = run.snapshot()
    duplicates = st.session_state.run_duplicates
    st.markdown(f"**{snapshot.subject}**")
    _progress(snapshot, run)
    if snapshot.note:
        st.warning(snapshot.note)
    summary = list(summarize(snapshot, len(duplicates)).items())
    for start in (0, 4):
        for column, (label, value) in zip(st.columns(4), summary[start:start + 4], strict=False):
            column.metric(label, value, border=True)
    if snapshot.dry_run:
        st.info("This was a dry run. No email was sent.")
    else:
        st.caption(
            "Accepted means your SMTP server took the email. It does not prove that the email reached the inbox "
            "or was opened."
        )
    table = pd.DataFrame(rows(snapshot, duplicates), columns=COLUMNS)
    statuses = sorted(table["Status"].unique())
    chosen = st.multiselect("Filter by status", statuses, placeholder="All statuses", key="report_filter")
    if chosen:
        table = table[table["Status"].isin(chosen)]
    st.dataframe(table, hide_index=True, width="stretch")
    if not snapshot.running:
        stamp = datetime.fromtimestamp(snapshot.started_at, timezone.utc).strftime("%Y%m%d-%H%M%S")
        st.download_button(
            "Download CSV report", to_csv(snapshot, duplicates), f"campaign-report-{stamp}.csv", "text/csv",
            icon=":material/download:",
        )


@st.fragment(run_every=1)
def _live(run) -> None:
    _body(run)
    if not run.snapshot().running:
        st.rerun()


def render() -> None:
    page_header("Sending report", "What happened to each email in the latest run.")
    run = st.session_state.run
    if run is None:
        st.info("Nothing has been sent yet. Approve an email in Preview and approval first.")
        return
    if state.running():
        _live(run)
    else:
        _body(run)
