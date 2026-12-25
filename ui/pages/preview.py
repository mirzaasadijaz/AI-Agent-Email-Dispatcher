import streamlit as st

from dispatcher.campaign import ApprovalError, approve
from dispatcher.recipients import normalize_email
from dispatcher.runner import ACCEPTED, SIMULATED, CampaignRun, send_test
from ui import state
from ui.components import bullet_list, email_preview, page_header, size_label
from ui.pages.content import editor


def _message(plan) -> None:
    by_id = {r.id: r for r in plan.recipients}
    chosen = st.selectbox(
        f"Recipient ({len(by_id)} will be emailed)", list(by_id), format_func=lambda i: by_id[i].label,
        key="preview_recipient",
    )
    sample = by_id[chosen]
    email = plan.render(sample)
    with st.container(border=True):
        st.markdown(f"### {email.subject.replace('[', chr(92) + '[')}")
        st.text(f"To: {sample.label}\nFrom: {state.get('sender_name') or 'The Team'} <{plan.sender_email}>")
        files = plan.attachments
        if files:
            st.caption("Attachments: " + ", ".join(
                f"{a.name} ({size_label(len(a.data))}{', inside the email' if a.inline else ''})" for a in files
            ))
        else:
            st.caption("No attachments")
    for warning in plan.size_warnings(email):
        st.warning(warning)
    email_preview(plan, email, key="final_view")
    images = [a for a in files if a.is_image and not a.inline]
    if images:
        with st.expander(f"Attached images ({len(images)})"):
            for item in images:
                st.image(item.data, caption=item.name, width=320)
    _test_email(plan, sample)


def _test_email(plan, sample) -> None:
    with st.container(border=True):
        st.subheader("Send Test Email")
        st.caption(f"One copy, filled in for {sample.name or sample.email}, with [Test] in the subject.")
        address = st.text_input("Send the test to", value=state.get("smtp_email"), key="test_address")
        confirmed = plan.policy.dry_run or st.checkbox(
            "Yes, send one real email to this address", key=f"test_ok_{plan.fingerprint}_{address}"
        )
        if st.button("Send Test Email", icon=":material/outgoing_mail:", disabled=not confirmed or bool(plan.errors)):
            try:
                target = normalize_email(address)
            except ValueError as exc:
                st.error(str(exc))
                return
            with st.spinner("Sending the test..."):
                record = send_test(plan, sample, target, state.store(), state.make_transport)
            if record.status == ACCEPTED:
                st.success(f"The SMTP server accepted the test for {target}. Check that inbox.")
            elif record.status == SIMULATED:
                st.info("Dry run: the test email was built correctly and nothing was sent.")
            else:
                st.error(f"{record.status}: {record.reason}")


def _launch(plan) -> None:
    approval = st.session_state.approval
    st.session_state.approval = None  # single use, whatever happens next
    try:
        run = CampaignRun(plan, approval, state.store(), state.make_transport)
    except ApprovalError as exc:
        st.error(str(exc))
        return
    st.session_state.run = run
    st.session_state.run_duplicates = list(st.session_state.duplicates)
    run.start()
    st.switch_page(st.session_state.pages["report"])


def _approval(plan) -> None:
    dry = plan.policy.dry_run
    count = len(plan.recipients)
    server, port, security = plan.smtp_target
    with st.container(border=True):
        st.subheader("Approval")
        st.markdown(
            f"**{count}** recipient(s), **{'dry run' if dry else 'live sending'}**"
            + ("" if dry else f" through `{server}:{port}` ({security})")
        )
        if plan.suppressed:
            st.caption(f"{len(plan.suppressed)} suppressed recipient(s) will be skipped.")
        if not dry and count > plan.policy.max_per_run:
            st.caption(f"This run stops after {plan.policy.max_per_run}. The rest stay pending.")
        if not dry and not state.smtp_config().password:
            st.error("Add the app password in Configuration before sending.")
            return
        if state.running():
            st.info("A campaign is still running. Wait for it to finish or stop it in Sending report.")
            return
        if st.session_state.approval is None:
            if st.session_state.pop("approval_dropped", False):
                st.warning("Something changed after you approved, so the approval was withdrawn. Review it again.")
            confirmed = st.checkbox(
                "I reviewed the final subject, body, recipients and attachments, and these people agreed "
                "to be contacted",
                key=f"confirm_{plan.fingerprint}",
            )
            if st.button("Approve this email", icon=":material/verified:", type="primary", disabled=not confirmed):
                try:
                    st.session_state.approval = approve(plan, confirmed)
                    st.rerun()
                except ApprovalError as exc:
                    st.error(str(exc))
            return
        st.success("Approved. Any change will withdraw this approval.")
        left, right = st.columns(2)
        label = f"Run dry run for {count}" if dry else f"Send {count} email(s) now"
        if left.button(label, icon=":material/send:", type="primary", width="stretch", key="send"):
            _launch(plan)
        if right.button("Withdraw approval", width="stretch"):
            st.session_state.approval = None
            st.rerun()


def render() -> None:
    page_header("Preview and approval", "Exactly what each person will receive. Nothing is sent until you approve.")
    with st.expander("Edit subject and body", icon=":material/edit:"):
        editor()
    plan = state.plan()
    if st.session_state.approval is not None and not st.session_state.approval.matches(plan):
        st.session_state.approval = None
        st.session_state.approval_dropped = True
    if plan.errors:
        st.error("Fix these before approving:\n" + bullet_list(plan.errors))
    if plan.warnings:
        st.warning(bullet_list(plan.warnings))
    if plan.recipients and not any("{{content}}" in e for e in plan.errors):
        _message(plan)
    if not plan.errors:
        _approval(plan)
