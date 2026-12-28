"""Unit tests for ``libs.collection_utils.convert_to_lower_and_upper_set``.

The helper builds case-insensitive lookup sets and has a few non-obvious
behaviours worth pinning: empty collections short-circuit and empty strings are
skipped by the ``if s`` guard.
"""

from libs.collection_utils import convert_to_lower_and_upper_set


def test_empty_list_returns_empty_set() -> None:
    assert convert_to_lower_and_upper_set([]) == set()


def test_single_string_yields_both_cases() -> None:
    assert convert_to_lower_and_upper_set(["Hello"]) == {"hello", "HELLO"}


def test_empty_strings_are_skipped() -> None:
    result = convert_to_lower_and_upper_set(["abc", "", "XYZ"])
    assert result == {"abc", "ABC", "xyz", "XYZ"}
