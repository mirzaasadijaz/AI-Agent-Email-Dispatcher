import streamlit as st

from dispatcher.attachments import AttachmentError, image_from_bytes
from dispatcher.campaign import Plan
from dispatcher.recipients import Recipient
from graph import build_graph
from nodes import TONES, GenerationError
from ui import state
from ui.components import next_step, page_header


def shared_fields() -> list:
    """Extra columns that every recipient has a value for."""
    people = state.recipients()
    if not people:
        return []
    common = set(people[0].fields)
    for person in people[1:]:
        common &= set(person.fields)
    return sorted(f"[Recipient {key.title()}]" for key in common)


def _generate() -> None:
    if not state.gemini_key():
        st.error("Add your Google API Key in Configuration to use AI writing.")
        return
    if not state.get("prompt").strip():
        st.error("Describe the email you want first.")
        return
    try:
        with st.spinner("Gemini is writing your email..."):
            result = build_graph().invoke({
                "prompt": state.get("prompt"), "subject": state.get("subject"),
                "generate_subject": state.get("generate_subject"), "tone": state.get("tone"),
                "extra_placeholders": shared_fields(), "sender_name": state.get("sender_name"),
                "sender_title": state.get("sender_title"), "sender_company": state.get("sender_company"),
                "signature_block": state.get("sig_enabled"),
                "auto_generate_image_prompt": state.get("with_image"),
                "gemini_api_key": state.gemini_key(), "text_model": state.env().text_model,
                "image_model": state.env().image_model,
            })
    except GenerationError as exc:
        st.error(str(exc))
        return
    if state.get("body").strip():
        st.session_state.previous_draft = (state.get("subject"), state.get("body"))
    state.put("subject", result.get("subject", ""))
    state.put("body", result["content"])
    state.flash("Draft ready. Check it before you approve.")
    if state.get("with_image"):
        problem = result.get("errors", {}).get("image")
        if result.get("attachment_data"):
            try:
                st.session_state.attachments.append(image_from_bytes(result["attachment_data"]))
            except AttachmentError as exc:
                problem = str(exc)
        if problem:
            state.flash(f"The email is ready, but the image failed: {problem}", ":material/warning:")
    st.rerun()


def editor() -> None:
    """The subject and body editor. Also used on the preview page."""
    state.bind(st.text_input, "Email Subject", "subject", max_chars=250,
               placeholder="You can use [Recipient Name] here too")
    state.bind(
        st.text_area, "Email Body", "body", height=320,
        placeholder="Hi [Recipient Name],\n\nWrite in plain text or Markdown.\n\nBest regards,\n[Your Name]",
    )


def render() -> None:
    page_header("Email content", "Generate a draft with AI or write it yourself. You can edit either one below.")
    mode = state.bind(
        st.radio, "How would you like to create the email body?", "input_mode",
        options=[state.MODE_PROMPT, state.MODE_EXACT], horizontal=True,
    )
    if mode == state.MODE_PROMPT:
        with st.container(border=True):
            state.bind(
                st.text_area, "AI Prompt", "prompt", height=130,
                placeholder="e.g. A follow-up thanking them for the meeting and proposing a call next week",
            )
            left, right = st.columns(2)
            with left:
                state.bind(st.selectbox, "Tone", "tone", options=list(TONES))
            with right:
                state.bind(st.checkbox, "Write the subject too", "generate_subject")
                state.bind(st.checkbox, "Create a matching image", "with_image")
            has_draft = bool(state.get("body").strip())
            left, right = st.columns(2)
            if left.button("Regenerate" if has_draft else "Generate", icon=":material/auto_awesome:",
                           type="primary", width="stretch", key="generate"):
                _generate()
            if right.button("Restore previous draft", icon=":material/undo:", width="stretch",
                            disabled=st.session_state.previous_draft is None):
                current = (state.get("subject"), state.get("body"))
                subject, body = st.session_state.previous_draft
                state.put("subject", subject)
                state.put("body", body)
                st.session_state.previous_draft = current
                st.rerun()

    write, read = st.columns([3, 2])
    with write:
        editor()
        tokens = ["[Recipient Name]", "[Recipient First Name]", "[Recipient Email]", *shared_fields(),
                  "[Your Name]", "[Your Title/Company]"]
        st.caption("Placeholders: " + ", ".join(f"`{token}`" for token in tokens))
    with read:
        st.markdown("**Reading view**")
        plan = Plan(state.draft())
        with st.container(border=True):
            if state.get("body").strip():
                sample = plan.recipients[0] if plan.recipients else Recipient(email="", name="")
                email = plan.render(sample)
                st.markdown(f"**{email.subject or 'No subject yet'}**")
                st.text(email.text)
            else:
                st.caption("Your draft appears here, filled in for the first recipient.")
        for warning in plan.warnings:
            st.warning(warning)
    next_step("theme and styling", "theme")
