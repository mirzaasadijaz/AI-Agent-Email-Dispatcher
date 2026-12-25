"""LangGraph nodes: write the email with Gemini and, only if asked, create an image."""
import base64
import json

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from dispatcher.config import DEFAULT_IMAGE_MODEL, DEFAULT_TEXT_MODEL
from dispatcher.personalization import FALLBACK_SENDER, fill_sender, strip_stray_brackets
from dispatcher.recipients import clean_text
from dispatcher.redaction import get_logger, redact_secrets
from state import EmailState

REQUEST_TIMEOUT_SECONDS = 90
log = get_logger("dispatcher.ai")

TONES = {
    "Business": "Professional and business-oriented: clear value, confident, no hype.",
    "Formal": "Formal and courteous, with complete sentences and no contractions.",
    "Friendly": "Warm and friendly while staying professional.",
    "Concise": "Very concise: at most about 90 words, one idea per sentence.",
}


class GenerationError(RuntimeError):
    """A Gemini problem described in words that are safe to show."""


def _client(state: EmailState) -> genai.Client:
    return genai.Client(
        api_key=state["gemini_api_key"],
        http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_SECONDS * 1000),
    )


def _explain(exc: Exception, state: EmailState) -> GenerationError:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 429:
        message = "The Gemini quota or rate limit was reached. Wait a little or check your plan."
    elif code in (401, 403):
        message = "Gemini refused the API key. Check it in Configuration."
    elif code == 404:
        message = "The Gemini model was not found. Check GEMINI_TEXT_MODEL and GEMINI_IMAGE_MODEL."
    elif isinstance(exc, genai_errors.APIError) or code:
        message = f"Gemini returned an error ({code}): {getattr(exc, 'message', '') or exc}"
    else:
        message = f"Gemini could not be reached ({type(exc).__name__})."
    return GenerationError(redact_secrets(message, [state.get("gemini_api_key", "")])[:400])


def _generate_text(state: EmailState, contents: str, instruction: str, **options) -> str:
    try:
        client = _client(state)  # keep a reference: the SDK closes a client that is garbage collected
        response = client.models.generate_content(
            model=state.get("text_model") or DEFAULT_TEXT_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(system_instruction=instruction, **options),
        )
        text = response.text
    except Exception as exc:
        log.warning("Text generation failed: %s", type(exc).__name__)
        raise _explain(exc, state) from None
    if not text or not text.strip():
        raise GenerationError("Gemini returned an empty answer. Rephrase the prompt and try again.")
    return text


def _instruction(state: EmailState) -> str:
    name = (state.get("sender_name") or "").strip() or FALLBACK_SENDER
    title = " | ".join(p for p in (state.get("sender_title"), state.get("sender_company")) if p and p.strip())
    if state.get("signature_block"):
        closing = "End with a short closing line such as 'Best regards,' and nothing after it."
    else:
        signature = f"{name}\n{title}" if title else name
        closing = f"End the email exactly with this signature:\n\nBest regards,\n{signature}"
    allowed = ["[Recipient Name]", *state.get("extra_placeholders", [])]
    return (
        "You are an experienced business email copywriter. Write an email from the prompt.\n\n"
        "STRICT RULES:\n"
        "1. Use Markdown for the body (**bold**, bullet points) and keep it easy to scan.\n"
        "2. Never use placeholder brackets for the sender.\n"
        f"3. The only bracketed placeholders you may use are: {', '.join(allowed)}. "
        "Greet the reader with [Recipient Name] exactly as written.\n"
        "4. Do not invent any other bracket such as [Link] or [CTA]. Write calls to action as plain text.\n"
        "5. Do not invent facts, prices, dates, names, results or links that are not in the prompt.\n"
        f"6. Tone: {TONES.get(state.get('tone', ''), TONES['Business'])}\n"
        "7. The subject is one plain line under 70 characters, without Markdown.\n"
        f"8. {closing}"
    )


def _parse_draft(text: str) -> dict:
    try:
        data = json.loads(text)
        body = data["body"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return {"subject": "", "body": text}
    return {"subject": str(data.get("subject") or ""), "body": str(body)}


def generate_email_content(state: EmailState) -> dict:
    sender = (state.get("sender_name") or "", state.get("sender_title") or "", state.get("sender_company") or "")
    exact = state.get("content")
    if exact:
        # Exact content is the user's own text, so only the documented placeholders change.
        return {"content": fill_sender(exact, *sender).strip()}

    if not (state.get("prompt") or "").strip():
        return {}  # image-only run

    subject = (state.get("subject") or "").strip()
    wants_subject = state.get("generate_subject") or not subject
    contents = f"Write an email about: {state['prompt']}"
    if not wants_subject:
        contents += f"\n\nThe subject line is already decided: {subject}"
    raw = _generate_text(
        state, contents, _instruction(state),
        response_mime_type="application/json",
        response_schema=types.Schema(
            type=types.Type.OBJECT,
            properties={"subject": types.Schema(type=types.Type.STRING), "body": types.Schema(type=types.Type.STRING)},
            required=["subject", "body"],
        ),
    )
    draft = _parse_draft(raw)
    body = strip_stray_brackets(fill_sender(draft["body"], *sender)).strip()

    # Models sometimes sign twice. Collapse the repeated name.
    name = sender[0].strip() or FALLBACK_SENDER
    title = " | ".join(part.strip() for part in sender[1:] if part.strip())
    signed = f"{name}\n{title}" if title else name
    body = body.replace(f"{signed}\n{name}", signed)

    result = {"content": body}
    if wants_subject and draft["subject"]:
        result["subject"] = clean_text(strip_stray_brackets(fill_sender(draft["subject"], *sender)), 200)
    return result


def create_image_prompt(state: EmailState) -> dict:
    if not state.get("auto_generate_image_prompt") or state.get("image_prompt") or state.get("attachment_data"):
        return {}
    try:
        text = _generate_text(
            state,
            f"Create an image prompt for this email:\nSubject: {state.get('subject')}\nBody: {state.get('content')}",
            "You write prompts for an AI image generator. Based on the email, describe one professional, "
            "visually clear image with no text in it. Output only the prompt.",
        )
    except GenerationError as exc:
        return {"errors": {**state.get("errors", {}), "image": str(exc)}}
    return {"image_prompt": text.strip()}


def generate_or_fetch_image(state: EmailState) -> dict:
    if state.get("attachment_data") or not state.get("image_prompt") or not state.get("gemini_api_key"):
        return {}
    try:
        client = _client(state)
        interaction = client.interactions.create(
            model=state.get("image_model") or DEFAULT_IMAGE_MODEL,
            input=state["image_prompt"],
            response_format={"type": "image", "mime_type": "image/jpeg", "aspect_ratio": "4:3"},
            store=False,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        image = interaction.output_image
        data = base64.b64decode(image.data) if image and image.data else b""
    except Exception as exc:
        log.warning("Image generation failed: %s", type(exc).__name__)
        return {"errors": {**state.get("errors", {}), "image": str(_explain(exc, state))}}
    if not data:
        return {"errors": {**state.get("errors", {}), "image": "Gemini did not return an image. Try another prompt."}}
    return {"attachment_data": data, "attachment_name": "ai_generated_image.jpg"}
