import streamlit as st

from dispatcher.attachments import (
    ALLOWED_EXTENSIONS,
    MAX_FILE_BYTES,
    MAX_TOTAL_BYTES,
    AttachmentError,
    check_total,
    image_from_bytes,
    validate_attachment,
)
from graph import build_graph
from ui import state
from ui.components import next_step, page_header, size_label

UPLOAD = "Upload files"
AUTO = "Auto-Generate Image (Agent analyzes email content)"
MANUAL = "Generate Image (Manual Prompt)"


def _add(attachment) -> bool:
    current = st.session_state.attachments
    if any(a.digest == attachment.digest for a in current):
        st.info(f"{attachment.name} is already attached.")
        return False
    problems = check_total([*current, attachment])
    if problems:
        st.error(problems[0])
        return False
    current.append(attachment)
    return True


def _upload() -> None:
    with st.form("attach", clear_on_submit=True):
        files = st.file_uploader("Select files", type=ALLOWED_EXTENSIONS, accept_multiple_files=True,
                                 max_upload_size=10)
        st.caption(f"Up to {MAX_FILE_BYTES // 1048576} MB per file and {MAX_TOTAL_BYTES // 1048576} MB in total.")
        if st.form_submit_button("Add files", icon=":material/attach_file:", type="primary"):
            clean = bool(files)
            if not files:
                st.error("Choose a file first.")
            for file in files:
                try:
                    clean = _add(validate_attachment(file.name, file.getvalue())) and clean
                except AttachmentError as exc:
                    st.error(f"{file.name}: {exc}")
                    clean = False
            if clean:
                state.flash("Files added")
                st.rerun()


def _generate(prompt: str) -> None:
    if not state.gemini_key():
        st.error("Add your Google API Key in Configuration to create images.")
        return
    if not prompt and not state.get("body").strip():
        st.error("Write the email first, so the image can match it.")
        return
    with st.spinner("Gemini is creating the image..."):
        result = build_graph().invoke({
            "content": state.get("body"), "subject": state.get("subject"), "image_prompt": prompt or None,
            "auto_generate_image_prompt": not prompt, "gemini_api_key": state.gemini_key(),
            "text_model": state.env().text_model, "image_model": state.env().image_model,
        })
    problem = result.get("errors", {}).get("image")
    if problem:
        st.error(problem)
        return
    try:
        if _add(image_from_bytes(result["attachment_data"])):
            st.session_state.last_image_prompt = result.get("image_prompt")
            state.flash("Image created")
            st.rerun()
    except AttachmentError as exc:
        st.error(str(exc))


def _listing() -> None:
    items = st.session_state.attachments
    if not items:
        st.info("Nothing attached. Most business emails do not need an attachment.")
        return
    st.subheader(f"Attached ({len(items)}, {size_label(sum(len(a.data) for a in items))})")
    for item in list(items):
        with st.container(border=True):
            preview, details, action = st.columns([1, 3, 1], vertical_alignment="center")
            if item.is_image:
                preview.image(item.data, width="stretch")
            else:
                preview.markdown(":material/description:")
            details.markdown(f"**{item.name}**")
            details.caption(f"{item.mime_type} · {size_label(len(item.data))}")
            if item.is_image:
                item.inline = details.checkbox(
                    "Show inside the email", value=item.inline, key=f"inline_{item.id}",
                    help="Otherwise it is a normal attachment.",
                )
            if action.button("Remove", key=f"remove_{item.id}", icon=":material/delete:", width="stretch"):
                st.session_state.attachments = [a for a in items if a.id != item.id]
                st.rerun()


def render() -> None:
    page_header("Attachments", "Optional files and images. The same files go to every recipient.")
    mode = st.radio("Add an attachment", [UPLOAD, AUTO, MANUAL], key="attach_mode")
    if mode == UPLOAD:
        _upload()
    elif mode == AUTO:
        st.caption("Gemini reads your email and creates one matching image.")
        if st.button("Create image", icon=":material/auto_awesome:", type="primary"):
            _generate("")
    else:
        prompt = st.text_input("AI Image Prompt", placeholder="e.g. A bright modern office, soft morning light")
        if st.button("Create image", icon=":material/auto_awesome:", type="primary"):
            if prompt.strip():
                _generate(prompt.strip())
            else:
                st.error("Describe the image first.")
    if st.session_state.get("last_image_prompt"):
        st.caption(f"Last image prompt: {st.session_state.last_image_prompt}")
    _listing()
    next_step("preview and approval", "preview")
