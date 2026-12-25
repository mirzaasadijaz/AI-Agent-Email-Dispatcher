import streamlit as st

from dispatcher.campaign import Plan
from dispatcher.recipients import Recipient
from dispatcher.signature import DEMO_SIGNATURE, Signature, prepare_photo, validate_signature
from dispatcher.templates import BUILTIN_TEMPLATES, decode_template, validate_template
from ui import state
from ui.components import bullet_list, email_preview, next_step, page_header

SAMPLE_BODY = (
    "Hi [Recipient Name],\n\nThis is sample text, shown until you write your email.\n\n"
    "- First point\n- Second point\n\nBest regards,"
)


def _save_template() -> None:
    with st.form("save_template", clear_on_submit=True, border=False):
        left, right = st.columns([3, 1], vertical_alignment="bottom")
        name = left.text_input("Save this template as", max_chars=80)
        if right.form_submit_button("Save", icon=":material/save:", width="stretch"):
            check = validate_template(state.template_source())
            if not check.ok:
                st.error(check.errors[0])
                return
            try:
                saved = state.store().save_item("template", name, state.template_source())
            except ValueError as exc:
                st.error(str(exc))
                return
            state.put("template_choice", state.SAVED_PREFIX + saved)
            state.flash("Template saved")
            st.rerun()


def _template_tab() -> None:
    choice = state.bind(st.selectbox, "Email template", "template_choice", options=state.template_choices())
    if choice == state.CUSTOM_CHOICE:
        st.caption(
            "Put `{{content}}` where the message should appear. Optional: `{{signature}}`, `{{subject}}`, "
            "`{{company}}`, `{{year}}`."
        )
        with st.expander("Load HTML from a file or a built-in template"):
            with st.form("upload_theme", clear_on_submit=True, border=False):
                file = st.file_uploader("Upload .html file", type=["html", "htm"], max_upload_size=1)
                if st.form_submit_button("Use this file") and file:
                    try:
                        state.put("custom_html", decode_template(file.getvalue()))
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
            base = st.selectbox("Built-in template", list(BUILTIN_TEMPLATES))
            if st.button("Copy into the editor"):
                state.put("custom_html", BUILTIN_TEMPLATES[base])
                st.rerun()
        state.bind(st.text_area, "Custom HTML Code", "custom_html", height=340)
        _save_template()
    elif choice.startswith(state.SAVED_PREFIX):
        left, right = st.columns(2)
        if left.button("Edit a copy", icon=":material/edit:", width="stretch"):
            state.put("custom_html", state.template_source())
            state.put("template_choice", state.CUSTOM_CHOICE)
            st.rerun()
        if right.button("Delete template", icon=":material/delete:", width="stretch"):
            state.store().delete_item("template", choice[len(state.SAVED_PREFIX):])
            state.put("template_choice", next(iter(BUILTIN_TEMPLATES)))
            st.rerun()
    check = validate_template(state.template_source())
    if check.errors:
        st.error(bullet_list(check.errors))
    if check.warnings:
        st.warning(bullet_list(check.warnings))
    if check.ok and choice == state.CUSTOM_CHOICE:
        st.success("The template is valid.")


def _signature_tab() -> None:
    state.bind(st.toggle, "Add a signature block to every email", "sig_enabled")
    saved = state.store().items("signature")
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    chosen = left.selectbox("Saved signatures", list(saved), index=None, placeholder="Choose a signature")
    if right.button("Load", disabled=not chosen, width="stretch"):
        state.load_signature(Signature.from_dict(saved[chosen]))
        st.rerun()
    left, right = st.columns(2)
    if left.button("Use the demo signature", width="stretch", help="Asad Ijaz's public profile links"):
        state.load_signature(DEMO_SIGNATURE)
        st.rerun()
    if right.button("Delete selected", disabled=not chosen, width="stretch"):
        state.store().delete_item("signature", chosen)
        st.rerun()

    left, right = st.columns(2)
    with left:
        state.bind(st.text_input, "Full name", "sender_name", max_chars=120)
        state.bind(st.text_input, "Company", "sender_company", max_chars=120)
        state.bind(st.text_input, "LinkedIn URL", "sig_linkedin", max_chars=300)
        state.bind(st.text_input, "Email address", "sig_email", max_chars=254)
    with right:
        state.bind(st.text_input, "Professional title", "sender_title", max_chars=120)
        state.bind(st.text_input, "Portfolio URL", "sig_portfolio", max_chars=300)
        state.bind(st.text_input, "GitHub URL", "sig_github", max_chars=300)
    st.caption("Name, title and company are the same ones used in Configuration.")

    if state.get("sig_photo"):
        photo, action = st.columns([1, 3], vertical_alignment="center")
        photo.image(state.signature().photo, width=64)
        if action.button("Remove profile image"):
            state.put("sig_photo", "")
            st.rerun()
    else:
        with st.form("photo", clear_on_submit=True, border=False):
            file = st.file_uploader("Profile image (optional)", type=["png", "jpg", "jpeg", "webp"],
                                    max_upload_size=5)
            if st.form_submit_button("Add image") and file:
                try:
                    state.put("sig_photo", prepare_photo(file.getvalue()))
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

    problems = validate_signature(state.signature())
    if problems:
        st.error("These are left out until fixed:\n" + bullet_list(problems))
    with st.form("save_signature", clear_on_submit=True, border=False):
        left, right = st.columns([3, 1], vertical_alignment="bottom")
        name = left.text_input("Save this signature as", max_chars=80)
        if right.form_submit_button("Save", icon=":material/save:", width="stretch"):
            if problems:
                st.error("Fix the problems above first.")
            else:
                try:
                    state.store().save_item("signature", name, state.signature().to_dict())
                    state.flash("Signature saved")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))


def render() -> None:
    page_header("Theme and styling", "Choose a layout and signature. The preview updates as you go.")
    controls, preview = st.columns([5, 6], gap="large")
    with controls:
        template, signature = st.tabs(["Template", "Signature"])
        with template:
            _template_tab()
        with signature:
            _signature_tab()
    with preview:
        draft = state.draft()
        draft.subject = draft.subject.strip() or "Your subject line"
        draft.body = draft.body.strip() or SAMPLE_BODY
        plan = Plan(draft)
        if validate_template(draft.template).ok:
            sample = plan.recipients[0] if plan.recipients else Recipient(email="", name="")
            email_preview(plan, plan.render(sample), key="theme_view", height=600)
        else:
            st.info("The preview appears once the template is valid.")
    next_step("attachments", "attachments")
