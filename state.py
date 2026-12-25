from typing import Dict, List, Optional, TypedDict


class EmailState(TypedDict, total=False):
    """State shared by the drafting workflow. SMTP details are deliberately not part of it."""

    # Content
    subject: str
    generate_subject: bool
    prompt: Optional[str]
    content: Optional[str]
    tone: str
    extra_placeholders: List[str]

    # Personalization
    sender_name: str
    sender_title: str
    sender_company: str
    signature_block: bool

    # Image generation
    auto_generate_image_prompt: bool
    image_prompt: Optional[str]
    attachment_name: Optional[str]
    attachment_data: Optional[bytes]

    # Gemini
    gemini_api_key: str
    text_model: str
    image_model: str

    errors: Dict[str, str]
