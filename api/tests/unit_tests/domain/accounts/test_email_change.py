import pytest

from domain.accounts.email_change import EmailChangeKind, classify_email_change


@pytest.mark.parametrize(
    ("current", "new", "expected"),
    [
        ("Ada@Example.com", "Ada@Example.com", EmailChangeKind.UNCHANGED),
        ("Ada@Example.com", "ada@example.com", EmailChangeKind.LETTER_CASE),
        ("ÉLODIE@example.com", "élodie@example.com", EmailChangeKind.LETTER_CASE),
        ("ada@example.com", "ada+work@example.com", EmailChangeKind.ADDRESS),
        ("john.doe@gmail.com", "johndoe@gmail.com", EmailChangeKind.ADDRESS),
        ("ada@example.com", "grace@example.com", EmailChangeKind.ADDRESS),
    ],
)
def test_only_a_letter_case_change_keeps_the_address(current: str, new: str, expected: EmailChangeKind) -> None:
    assert classify_email_change(current, new) == expected
