"""The bearer catalog: which subject each token type serves and what it may do."""

from __future__ import annotations

import pytest

from constants.oauth_bearer import Scope, SubjectType, TokenType


def test_scope_sets_are_pinned_exactly() -> None:
    """`dfoa_` relies on the `Scope.FULL` umbrella; the explicit scopes are reserved for `dfoe_`."""
    assert SubjectType.ACCOUNT.scopes == frozenset({Scope.FULL})
    assert SubjectType.EXTERNAL_SSO.scopes == frozenset(
        {Scope.APPS_RUN, Scope.APPS_READ_PERMITTED_EXTERNAL, Scope.APPS_READ}
    )


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("dfoa_abc", TokenType.OAUTH_ACCOUNT),
        ("dfoe_abc", TokenType.OAUTH_EXTERNAL_SSO),
        ("dfp_abc", None),
        ("", None),
    ],
)
def test_for_token_classifies_by_prefix_and_refuses_the_rest(token: str, expected: TokenType | None) -> None:
    assert TokenType.for_token(token) is expected


def test_only_oauth_tokens_are_stored_as_oauth_access_tokens() -> None:
    assert {token_type for token_type in TokenType if token_type.oauth_stored} == {
        TokenType.OAUTH_ACCOUNT,
        TokenType.OAUTH_EXTERNAL_SSO,
    }
