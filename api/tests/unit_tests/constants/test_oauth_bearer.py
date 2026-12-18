import pytest

from constants.oauth_bearer import Scope, SubjectType, TokenType


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("dfok_x", TokenType.OAUTH_ACCOUNT),
        ("dfor_x", None),
        ("dfokr_x", None),
    ],
)
def test_a_prefix_names_one_class_and_refresh_tokens_are_never_bearers(token: str, expected: TokenType | None) -> None:
    assert TokenType.for_token(token) is expected


def test_scope_sets_are_pinned_exactly() -> None:
    """`dfoa_` relies on the `Scope.FULL` umbrella; the explicit scopes are reserved for `dfoe_`."""
    assert SubjectType.ACCOUNT.scopes == frozenset({Scope.FULL})
    assert SubjectType.EXTERNAL_SSO.scopes == frozenset(
        {Scope.APPS_RUN, Scope.APPS_READ_PERMITTED_EXTERNAL, Scope.APPS_READ}
    )
