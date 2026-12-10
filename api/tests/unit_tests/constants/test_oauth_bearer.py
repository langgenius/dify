import pytest

from constants.oauth_bearer import TokenType


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("dfom_x", TokenType.OAUTH_MCP),
        ("dfok_x", TokenType.OAUTH_MCP),
        ("dfoa_x", TokenType.OAUTH_ACCOUNT),
        ("dfoe_x", TokenType.OAUTH_EXTERNAL_SSO),
        ("dpat_x", TokenType.PERSONAL_ACCESS),
        ("dfor_x", None),
        ("dfokr_x", None),
        ("dfoz_x", None),
        ("", None),
    ],
)
def test_a_prefix_names_one_class_and_refresh_tokens_are_never_bearers(token: str, expected: TokenType | None) -> None:
    assert TokenType.for_token(token) is expected


def test_the_go_server_never_sees_an_mcp_prefix_it_accepts() -> None:
    assert set(TokenType.OAUTH_MCP.prefixes).isdisjoint({"dfoa_", "dfoe_"})
