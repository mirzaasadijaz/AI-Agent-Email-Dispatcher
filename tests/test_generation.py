"""Gemini workflow with the SDK client mocked."""
import base64
import json
from types import SimpleNamespace

import pytest

import nodes
from graph import build_graph
from tests.conftest import image_bytes

KEY = "AIzaSyFakeKeyForTests_1234567890"


class FakeGemini:
    def __init__(self, texts=(), image=None, error=None):
        self.texts, self.image, self.error, self.calls = list(texts), image, error, []
        self.models = SimpleNamespace(generate_content=self._text)
        self.interactions = SimpleNamespace(create=self._image)

    def _text(self, **kwargs):
        self.calls.append(("text", kwargs))
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.texts.pop(0))

    def _image(self, **kwargs):
        self.calls.append(("image", kwargs))
        if self.error:
            raise self.error
        data = base64.b64encode(self.image).decode() if self.image else None
        return SimpleNamespace(output_image=SimpleNamespace(data=data) if data else None)


@pytest.fixture
def gemini(monkeypatch):
    def install(**kwargs):
        fake = FakeGemini(**kwargs)
        monkeypatch.setattr(nodes.genai, "Client", lambda **_: fake)
        return fake
    return install


def draft(**fields):
    return json.dumps({"subject": "Subject", "body": "Hi [Recipient Name]", **fields})


def invoke(**state):
    return build_graph().invoke({"gemini_api_key": KEY, "subject": "", "sender_name": "Asad", **state})


def test_prompt_mode_writes_subject_and_body(gemini):
    fake = gemini(texts=[draft(body="Hi [Recipient Name],\n\n[CTA] [Your Company Name]\n\nBest,\nAsad\nAura\nAsad")])
    result = invoke(prompt="Introduce us", sender_company="Aura", tone="Formal")
    assert result["subject"] == "Subject"
    assert result["content"] == "Hi [Recipient Name],\n\nCTA Aura\n\nBest,\nAsad\nAura"
    assert "no contractions" in fake.calls[0][1]["config"].system_instruction


def test_a_subject_the_user_wrote_is_kept(gemini):
    gemini(texts=[draft()])
    assert invoke(prompt="x", subject="Mine")["subject"] == "Mine"
    gemini(texts=[draft()])
    assert invoke(prompt="x", subject="Mine", generate_subject=True)["subject"] == "Subject"


def test_exact_mode_does_not_call_gemini(gemini):
    fake = gemini()
    result = invoke(content="Hi [Recipient Name] [1]\n[Your Name]", subject="S", gemini_api_key="")
    assert result["content"] == "Hi [Recipient Name] [1]\nAsad"
    assert fake.calls == []


def test_plain_text_answer_is_still_usable(gemini):
    gemini(texts=["Just a body"])
    assert invoke(prompt="x")["content"] == "Just a body"


def test_automatic_image(gemini):
    fake = gemini(texts=[draft(), "an office"], image=image_bytes("JPEG"))
    result = invoke(prompt="x", auto_generate_image_prompt=True)
    assert result["image_prompt"] == "an office" and result["attachment_data"]
    assert [kind for kind, _ in fake.calls] == ["text", "text", "image"]


def test_no_image_unless_requested(gemini):
    fake = gemini(texts=[draft()])
    assert "attachment_data" not in invoke(prompt="x")
    assert len(fake.calls) == 1


def test_image_failure_keeps_the_email(gemini):
    gemini(image=None)
    result = invoke(content="Body", subject="S", image_prompt="a cat")
    assert result["content"] == "Body" and "did not return an image" in result["errors"]["image"]


@pytest.mark.parametrize("code, expected", [(429, "quota"), (403, "refused the API key"), (404, "model"), (500, "500")])
def test_errors_are_readable_and_hide_the_key(gemini, code, expected):
    problem = RuntimeError(f"failure for key={KEY}")
    problem.code = code
    gemini(error=problem)
    with pytest.raises(nodes.GenerationError) as caught:
        invoke(prompt="x")
    assert expected in str(caught.value) and KEY not in str(caught.value)
