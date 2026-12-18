"""Classify an administrator's email change.

Invariant: a letter-case correction keeps the account's identity (its sign-in bindings stay),
while any other spelling is a new address whose third-party sign-in bindings must be dropped.
Letter case follows the same lowercase rule as email normalization.
"""

from enum import StrEnum


class EmailChangeKind(StrEnum):
    UNCHANGED = "unchanged"
    LETTER_CASE = "letter_case"
    ADDRESS = "address"


def classify_email_change(current_email: str, new_email: str) -> EmailChangeKind:
    """Compare the stored address with the requested one.

    Postconditions: ``UNCHANGED`` when the strings are identical, ``LETTER_CASE`` when they differ
    only in letter case, otherwise ``ADDRESS``.
    """
    if current_email == new_email:
        return EmailChangeKind.UNCHANGED
    if current_email.lower() == new_email.lower():
        return EmailChangeKind.LETTER_CASE
    return EmailChangeKind.ADDRESS
