import pandas as pd
import streamlit as st

from dispatcher.recipients import RecipientFileError, parse_text, parse_upload, search, update_recipient
from ui import state
from ui.components import next_step, page_header


def _accept(result) -> None:
    state.recipients().extend(result.recipients)
    st.session_state.invalid.extend(result.invalid)
    st.session_state.duplicates.extend(result.duplicates)
    parts = [f"{len(result.recipients)} added"]
    if result.duplicates:
        parts.append(f"{len(result.duplicates)} duplicate")
    if result.invalid:
        parts.append(f"{len(result.invalid)} invalid")
    ok = bool(result.recipients)
    state.flash(", ".join(parts), ":material/check_circle:" if ok else ":material/info:")


def _add_section() -> None:
    left, right = st.columns(2)
    with left, st.form("manual", clear_on_submit=True):
        text = st.text_area(
            "Type Recipients Manually", height=150,
            placeholder="Abdullah <abdullah@example.com>\nSara sara@example.com\njane@example.com",
        )
        if st.form_submit_button("Add recipients", icon=":material/person_add:", type="primary"):
            if not text.strip():
                st.error("Enter at least one address.")
            else:
                try:
                    _accept(parse_text(text, state.recipients()))
                    st.rerun()
                except RecipientFileError as exc:
                    st.error(str(exc))
    with right, st.form("upload", clear_on_submit=True):
        files = st.file_uploader("Upload Mailing List", type=["txt", "csv"], accept_multiple_files=True,
                                 max_upload_size=2)
        st.caption(
            "TXT: one per line, or separated by commas. CSV: an Email column, plus Name and any extra "
            "columns such as Company, which you can use as [Recipient Company]."
        )
        if st.form_submit_button("Import file", icon=":material/upload_file:", type="primary"):
            if not files:
                st.error("Choose a file first.")
            else:
                problems = []
                for file in files:
                    try:
                        _accept(parse_upload(file.name, file.getvalue(), state.recipients()))
                    except RecipientFileError as exc:
                        problems.append(f"{file.name}: {exc}")
                if problems:
                    st.error("\n\n".join(problems))
                else:
                    st.rerun()


def _apply_edits(shown, edited: pd.DataFrame) -> None:
    people, errors, removed = state.recipients(), [], set()
    for recipient, (_, row) in zip(shown, edited.iterrows(), strict=True):
        if row["Remove"]:
            removed.add(recipient.id)
            continue
        name, email = str(row["Name"] or ""), str(row["Email"] or "")
        if (name, email) != (recipient.name, recipient.email):
            try:
                update_recipient(people, recipient.id, name, email)
            except ValueError as exc:
                errors.append(f"{recipient.email}: {exc}")
    st.session_state.recipients = [r for r in people if r.id not in removed]
    if errors:
        st.session_state.edit_errors = errors
    else:
        state.flash("Recipient list updated")
    st.rerun()


def _list_section() -> None:
    people = state.recipients()
    if not people:
        st.info("No recipients yet. Add them above.")
        return
    query = st.text_input("Search", placeholder="Name, email or any extra column", key="recipient_search")
    shown = search(people, query)
    suppressed = state.store().suppressed_keys()
    st.caption(f"Showing {len(shown)} of {len(people)}")
    for error in st.session_state.pop("edit_errors", []):
        st.error(error)
    if shown:
        extra = sorted({key for r in shown for key in r.fields})
        table = pd.DataFrame([
            {"Name": r.name, "Email": r.email, "Status": "Suppressed" if r.key in suppressed else "Ready",
             **{key.title(): r.fields.get(key, "") for key in extra}, "Remove": False}
            for r in shown
        ])
        # The key follows the rows on screen, so pending edits never land on another person.
        table_key = f"table_{hash(tuple((r.id, r.name, r.email) for r in shown))}"
        with st.form("edit_recipients", border=False):
            edited = st.data_editor(
                table, key=table_key, hide_index=True, width="stretch",
                disabled=["Status", *(key.title() for key in extra)],
                column_config={"Remove": st.column_config.CheckboxColumn("Remove", width="small")},
            )
            if st.form_submit_button("Apply changes", icon=":material/save:"):
                _apply_edits(shown, edited)
    if st.button("Remove all recipients", icon=":material/delete:"):
        st.session_state.recipients = []
        st.session_state.invalid = []
        st.session_state.duplicates = []
        st.rerun()


def _issues_section() -> None:
    invalid, duplicates = st.session_state.invalid, st.session_state.duplicates
    if not invalid and not duplicates:
        st.info("Every imported entry was usable.")
        return
    st.dataframe(
        pd.DataFrame(
            [{"Entry": e.raw, "Problem": kind, "Reason": e.reason, "Source": e.source}
             for kind, entries in (("Invalid", invalid), ("Duplicate", duplicates)) for e in entries]
        ),
        hide_index=True, width="stretch",
    )
    if st.button("Clear this list"):
        st.session_state.invalid = []
        st.session_state.duplicates = []
        st.rerun()


def _suppression_section() -> None:
    store = state.store()
    st.caption("People here are never emailed, in any campaign. Add anyone who asks you to stop.")
    with st.form("suppress", clear_on_submit=True):
        text = st.text_area("Addresses to suppress", height=90, placeholder="one@example.com")
        file = st.file_uploader("Or upload a list", type=["txt", "csv"], max_upload_size=2)
        reason = st.text_input("Reason (optional)", placeholder="Asked to unsubscribe", max_chars=200)
        if st.form_submit_button("Add to suppression list", icon=":material/block:"):
            try:
                results = [parse_text(text)] if text.strip() else []
                if file:
                    results.append(parse_upload(file.name, file.getvalue()))
            except RecipientFileError as exc:
                st.error(str(exc))
                return
            added = sum(store.suppress(r.email, reason) for result in results for r in result.recipients)
            bad = [entry.raw for result in results for entry in result.invalid]
            if bad:
                st.error("Not added because the address is not valid: " + ", ".join(bad[:10]))
            if added:
                state.flash(f"{added} suppressed")
                if not bad:
                    st.rerun()
    entries = store.suppressed()
    if entries:
        st.dataframe(
            pd.DataFrame([{"Email": e["email"], "Reason": e["reason"]} for e in entries]),
            hide_index=True, width="stretch",
        )
        left, right = st.columns([3, 1], vertical_alignment="bottom")
        chosen = left.selectbox("Take someone off the list", [e["email"] for e in entries], index=None)
        if right.button("Remove", disabled=not chosen, width="stretch"):
            store.unsuppress(chosen)
            state.flash("Removed from the suppression list")
            st.rerun()


def render() -> None:
    page_header("Recipients", "Add the people who agreed to hear from you.")
    people = state.recipients()
    suppressed = state.store().suppressed_keys()
    cards = st.columns(4)
    cards[0].metric("In the list", len(people), border=True)
    cards[1].metric("Ready to email", sum(r.key not in suppressed for r in people), border=True)
    cards[2].metric("Invalid", len(st.session_state.invalid), border=True)
    cards[3].metric("Duplicates removed", len(st.session_state.duplicates), border=True)

    _add_section()
    issues = len(st.session_state.invalid) + len(st.session_state.duplicates)
    listing, problems, suppression = st.tabs(
        [f"List ({len(people)})", f"Import issues ({issues})", f"Suppression list ({len(suppressed)})"]
    )
    with listing:
        _list_section()
    with problems:
        _issues_section()
    with suppression:
        _suppression_section()
    next_step("email content", "content")
