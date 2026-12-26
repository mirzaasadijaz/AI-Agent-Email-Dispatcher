"""Small shared pieces of the interface."""
from __future__ import annotations

from typing import Iterable, Optional

import streamlit as st

from dispatcher.campaign import Plan, RenderedEmail
from dispatcher.html_safety import sandboxed_preview

CSS = """
<style>
.block-container {max-width: 1120px; padding-top: 3.2rem; padding-bottom: 4rem;}
h1 {font-size: 1.85rem !important; letter-spacing: -0.01em; padding-bottom: 0.2rem !important;}
h2 {font-size: 1.3rem !important;}
h3 {font-size: 1.08rem !important;}
[data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}
@media (max-width: 640px) {
  .block-container {padding-left: 1rem; padding-right: 1rem;}
  [data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) > [data-testid="stColumn"] {
    min-width: calc(50% - 1rem); flex: 1 1 calc(50% - 1rem);
  }
}
</style>
"""

DESKTOP, MOBILE, PLAIN = "Desktop", "Mobile", "Plain text"


def page_header(title: str, description: str) -> None:
    st.title(title)
    st.caption(description)


def next_step(label: str, page: str) -> None:
    st.divider()
    if st.button(f"Continue to {label}", icon=":material/arrow_forward:", type="primary", key=f"next_{page}"):
        st.switch_page(st.session_state.pages[page])


def bullet_list(items: Iterable[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def size_label(count: int) -> str:
    return f"{count / 1048576:.1f} MB" if count >= 1048576 else f"{max(1, round(count / 1024))} KB"


def email_preview(plan: Plan, email: RenderedEmail, key: str, height: int = 640) -> None:
    view: Optional[str] = st.segmented_control(
        "Preview size", [DESKTOP, MOBILE, PLAIN], default=DESKTOP, key=key, label_visibility="collapsed"
    )
    if view == PLAIN:
        with st.container(border=True):
            st.text(email.text)
        return
    width = "375px" if view == MOBILE else "100%"
    # The email is sanitised and sits in a sandboxed inner frame that cannot run scripts.
    st.iframe(sandboxed_preview(plan.preview_html(email), width=width, height=height), height=height + 8)
