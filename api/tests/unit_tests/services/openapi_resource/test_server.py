"""The openapi MCP server as the Console shows it: on while its policy is on, at the public API base."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from services.authorization_server.contracts import AuthorizationUrlSettings, ConnectionDirectory
from services.openapi_resource.profile import OpenApiResourcePolicy
from services.openapi_resource.server import OpenApiMcpDirectory, OpenApiMcpServer
from tests.helpers.unit.knowledge_agent import DeploymentSwitch

NO_CONNECTIONS = MagicMock(spec=ConnectionDirectory)


@pytest.mark.parametrize("on", [True, False])
def test_the_server_is_enabled_exactly_while_its_policy_is_on(on: bool) -> None:
    switch = DeploymentSwitch()
    directory = OpenApiMcpDirectory(
        policy=OpenApiResourcePolicy(enabled=lambda: switch.on),
        urls=AuthorizationUrlSettings(service_api_url="https://api.dify.test", console_web_url=""),
        connections=NO_CONNECTIONS,
    )
    switch.on = on
    assert directory.describe("http://localhost:5001/") == OpenApiMcpServer(
        mcp_enabled=on, mcp_url="https://api.dify.test/openapi/v1/mcp"
    )


def test_without_a_configured_api_base_the_url_is_on_the_requests_host() -> None:
    directory = OpenApiMcpDirectory(
        policy=OpenApiResourcePolicy(enabled=lambda: True),
        urls=AuthorizationUrlSettings(service_api_url="", console_web_url=""),
        connections=NO_CONNECTIONS,
    )
    assert directory.describe("http://localhost:5001/").mcp_url == "http://localhost:5001/openapi/v1/mcp"
