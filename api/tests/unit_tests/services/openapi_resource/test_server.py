"""The openapi MCP server as the Console shows it: offered while its policy is on, at the public API base."""

from __future__ import annotations

import pytest

from services.authorization_server.contracts import AuthorizationUrlSettings
from services.openapi_resource.profile import OpenApiResourcePolicy
from services.openapi_resource.server import OpenApiMcpDirectory, OpenApiMcpServer
from tests.helpers.unit.knowledge_agent import DeploymentSwitch


@pytest.mark.parametrize("on", [True, False])
def test_the_server_is_available_exactly_while_its_policy_is_on(on: bool) -> None:
    switch = DeploymentSwitch()
    directory = OpenApiMcpDirectory(
        policy=OpenApiResourcePolicy(enabled=lambda: switch.on),
        urls=AuthorizationUrlSettings(service_api_url="https://api.dify.test", console_web_url=""),
    )
    switch.on = on
    assert directory.describe("http://localhost:5001/") == OpenApiMcpServer(
        available=on, mcp_url="https://api.dify.test/openapi/v1/mcp"
    )


def test_without_a_configured_api_base_the_url_is_on_the_requests_host() -> None:
    directory = OpenApiMcpDirectory(
        policy=OpenApiResourcePolicy(enabled=lambda: True),
        urls=AuthorizationUrlSettings(service_api_url="", console_web_url=""),
    )
    assert directory.describe("http://localhost:5001/").mcp_url == "http://localhost:5001/openapi/v1/mcp"
