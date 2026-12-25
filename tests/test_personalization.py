from dispatcher.personalization import (
    fill_recipient,
    fill_sender,
    missing_fields,
    strip_stray_brackets,
    unknown_placeholders,
)
from dispatcher.recipients import Recipient

ADA = Recipient("ada@example.com", "Ada Lovelace", {"company": "Engines Ltd"})


def test_documented_placeholders():
    text = "[Recipient Name] / [Your Name] / [Your Title/Company]"
    filled = fill_recipient(fill_sender(text, "Asad", "Data Scientist", "Aura"), ADA)
    assert filled == "Ada Lovelace / Asad / Data Scientist | Aura"


def test_original_ai_variations_still_work():
    assert fill_recipient("[Client Name] [customer name]", ADA) == "Ada Lovelace Ada Lovelace"
    assert fill_sender("[Sender's Full Name], [Your Company Name]", "Asad", "", "Aura") == "Asad, Aura"


def test_fallbacks():
    nobody = Recipient("x@example.com")
    assert fill_recipient("Hi [Recipient Name]", nobody) == "Hi there"
    assert fill_sender("[Your Name]", "") == "The Team"


def test_optional_recipient_fields():
    text = "[Recipient First Name] at [Recipient Company], [Recipient Email]"
    assert fill_recipient(text, ADA) == "Ada at Engines Ltd, ada@example.com"
    assert missing_fields("[Recipient City] [Recipient Company]", ADA) == ["[Recipient City]"]


def test_values_are_not_expanded_again():
    tricky = Recipient("x@example.com", "[Recipient Email]")
    assert fill_recipient("[Recipient Name]", tricky) == "[Recipient Email]"


def test_backslashes_in_sender_values_are_literal():
    assert fill_sender("[Your Name]", r"A\1 \g<0>") == r"A\1 \g<0>"


def test_stray_brackets_keep_links_and_recipient_fields():
    text = "[Link: Shop now] [site](https://example.com) [Recipient Name] [Recipient City]"
    assert strip_stray_brackets(text) == "Link: Shop now [site](https://example.com) [Recipient Name] [Recipient City]"
    assert unknown_placeholders(text) == ["[Link: Shop now]"]


def test_links_named_like_placeholders_survive():
    text = "[Company profile](https://example.com)"
    assert fill_sender(text, "Asad", "Title") == text
