from functools import lru_cache

from langgraph.graph import END, START, StateGraph

from nodes import create_image_prompt, generate_email_content, generate_or_fetch_image
from state import EmailState


@lru_cache(maxsize=1)
def build_graph():
    """Drafting workflow: content, then an optional image.

    Sending is not a node. The graph stops at a draft, a person approves it, and only
    dispatcher.runner can send it.
    """
    workflow = StateGraph(EmailState)

    workflow.add_node("generate_content", generate_email_content)
    workflow.add_node("create_image_prompt", create_image_prompt)
    workflow.add_node("generate_image", generate_or_fetch_image)

    workflow.add_edge(START, "generate_content")
    workflow.add_edge("generate_content", "create_image_prompt")
    workflow.add_edge("create_image_prompt", "generate_image")
    workflow.add_edge("generate_image", END)

    return workflow.compile()
