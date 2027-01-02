import pytest

from domain.agent.mcp_headers import capture, resolve


@pytest.mark.parametrize(
    "name",
    [
        "Authorization",
        "Cookie",
        "X-App-Passport",
        "X_Csrf_Token",
        "x-inner-other",
        "X-App-Code",
        "X-API-Key",
        "X-Dify-SSO-Token",
        "Invalid:Name",
    ],
)
def test_reserved_and_malformed_headers_are_never_substituted(name: str) -> None:
    template = "{{request.headers." + name + "}}"
    assert capture({"X-Out": template}, {name: "private"}) == {}
    assert resolve(template, {name.upper().replace("-", "_"): "private"}) == ""


def test_only_referenced_values_are_captured_and_resolved_once() -> None:
    template = "Bearer {{ request.header.X-Custom-Auth }} {{request.headers.X-Region}}"
    values = capture(
        {"Authorization": template}, {"x_custom_AUTH": "example", "X-Region": "north", "X-Other": "unused"}
    )
    assert values is not None
    assert values == {"X_CUSTOM_AUTH": "example", "X_REGION": "north"}
    assert resolve(template, values) == "Bearer example north"
