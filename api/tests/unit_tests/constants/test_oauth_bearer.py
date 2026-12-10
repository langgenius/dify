import pytest

from constants.oauth_bearer import TokenType


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("dfoa_x", TokenType.OAUTH_ACCOUNT),
        ("dfok_x", TokenType.OAUTH_ACCOUNT),
        ("dfoe_x", TokenType.OAUTH_EXTERNAL_SSO),
        ("dpat_x", TokenType.PERSONAL_ACCESS),
        ("dfom_x", None),
        ("dfor_x", None),
        ("dfokr_x", None),
        ("dfoz_x", None),
        ("", None),
    ],
)
def test_a_prefix_names_one_class_and_refresh_tokens_are_never_bearers(token: str, expected: TokenType | None) -> None:
    assert TokenType.for_token(token) is expected
