import pytest

from dispatcher.recipients import (
    MAX_LIST_BYTES,
    RecipientFileError,
    normalize_email,
    parse_entry,
    parse_text,
    parse_upload,
    search,
    update_recipient,
)


@pytest.mark.parametrize("raw, name, email", [
    ("Asad <asad@example.com>", "Asad", "asad@example.com"),
    ("Asad<asad@example.com>", "Asad", "asad@example.com"),
    ("Asad asad@example.com", "Asad", "asad@example.com"),
    ("Asad Ijaz\tasad@example.com", "Asad Ijaz", "asad@example.com"),
    ('"Ijaz, Asad" <asad@example.com>', "Ijaz, Asad", "asad@example.com"),
    ("jane@example.com", "", "jane@example.com"),
    ("<jane@example.com>", "", "jane@example.com"),
])
def test_supported_formats(raw, name, email):
    recipient = parse_entry(raw)
    assert (recipient.name, recipient.email) == (name, email)


def test_a_missing_name_is_never_invented():
    assert parse_text("asad.ijaz@example.com").recipients[0].name == ""


@pytest.mark.parametrize("bad", [
    "plain", "a@", "@example.com", "a@b", "a b@@example.com", "a@exa mple.com", "a..b@example.com",
])
def test_invalid_addresses_are_reported(bad):
    result = parse_text(bad)
    assert not result.recipients
    assert result.invalid[0].raw == bad and result.invalid[0].reason


@pytest.mark.parametrize("bad", ["a@example.com\nBcc: x@example.com", "a@example.com\r\n", "a\x00@example.com"])
def test_normalize_rejects_or_strips_control_characters(bad):
    try:
        assert normalize_email(bad) == "a@example.com"
    except ValueError:
        pass


def test_mixed_separators_and_quoted_commas():
    result = parse_text('A <a@example.com>, b@example.com; C c@example.com\n"D, E" <d@example.com>')
    assert [r.name for r in result.recipients] == ["A", "", "C", "D, E"]


def test_duplicates_ignore_case_and_existing_entries():
    first = parse_text("a@example.com")
    result = parse_text("A@Example.com\nb@example.com\nB@example.com", existing=first.recipients)
    assert [r.email for r in result.recipients] == ["b@example.com"]
    assert len(result.duplicates) == 2


def test_txt_upload_with_windows_line_endings_and_bom():
    data = "\ufeffZoë <zoe@example.com>\r\nbroken\r\n".encode()
    result = parse_upload("list.TXT", data)
    assert result.recipients[0].name == "Zoë"
    assert [i.raw for i in result.invalid] == ["broken"]


def test_csv_with_headers_and_extra_columns():
    data = b"Full Name,E-mail,Company,City\nAda Lovelace,ada@example.com,Engines Ltd,London\nNo Mail,,X,Y\n"
    result = parse_upload("people.csv", data)
    ada = result.recipients[0]
    assert (ada.name, ada.email) == ("Ada Lovelace", "ada@example.com")
    assert ada.fields == {"company": "Engines Ltd", "city": "London"}
    assert result.invalid[0].reason == "The email column is empty."


def test_csv_first_and_last_name_with_semicolons():
    result = parse_upload("p.csv", b"First Name;Last Name;Email\nAda;Lovelace;ada@example.com\n")
    assert result.recipients[0].name == "Ada Lovelace"


def test_csv_without_header_and_with_quoted_newline():
    result = parse_upload("p.csv", b'"Ada\nLovelace",ada@example.com\nBob,bob@example.com\n')
    assert [r.name for r in result.recipients] == ["Ada Lovelace", "Bob"]


def test_csv_without_email_column():
    with pytest.raises(RecipientFileError, match="No email column"):
        parse_upload("p.csv", b"Name,Phone\nAda,123\n")


@pytest.mark.parametrize("name, data", [
    ("list.pdf", b"a@example.com"),
    ("list.txt", b"\x00\x01\x02"),
    ("list.txt", b"a" * (MAX_LIST_BYTES + 1)),
    ("list.csv", b""),
])
def test_bad_files_are_refused(name, data):
    with pytest.raises(RecipientFileError):
        parse_upload(name, data)


def test_search_and_edit():
    people = parse_text("Ada <ada@example.com>\nBob <bob@example.com>").recipients
    assert [r.name for r in search(people, "ADA")] == ["Ada"]
    update_recipient(people, people[0].id, "Ada L", "ada.l@example.com")
    assert people[0].label == "Ada L <ada.l@example.com>"
    with pytest.raises(ValueError, match="already"):
        update_recipient(people, people[0].id, "Ada", "BOB@example.com")
    with pytest.raises(ValueError):
        update_recipient(people, people[0].id, "Ada", "nope")
