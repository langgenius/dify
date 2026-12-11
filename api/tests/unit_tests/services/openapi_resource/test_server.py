"""The openapi MCP server as the Console shows it: on while its policy is on, at the public API base."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session, sessionmaker

from repositories.oauth.grant_repository import SQLAlchemyGrantRepository
from services.authorization_server.connections import Connections
from services.authorization_server.contracts import AuthorizationUrlSettings
from services.authorization_server.registry import ProtectedResource, ResourceRegistry
from services.openapi_resource.profile import OPENAPI_RESOURCE, OpenApiResourcePolicy
from services.openapi_resource.server import OpenApiMcpDirectory, OpenApiMcpServer
from tests.helpers.unit.knowledge_agent import DeploymentSwitch, FakeRedis


@pytest.fixture
def connections(sqlite_session_factory: sessionmaker[Session]) -> Connections:
    server = ProtectedResource(spec=OPENAPI_RESOURCE, policy=OpenApiResourcePolicy(enabled=lambda: True))
    return Connections(
        resources=ResourceRegistry((server,), default=server),
        grants=SQLAlchemyGrantRepository(session_factory=sqlite_session_factory, redis_client=FakeRedis()),
    )


@pytest.mark.parametrize("on", [True, False])
def test_the_server_is_enabled_exactly_while_its_policy_is_on(on: bool, connections: Connections) -> None:
    switch = DeploymentSwitch()
    directory = OpenApiMcpDirectory(
        policy=OpenApiResourcePolicy(enabled=lambda: switch.on),
        urls=AuthorizationUrlSettings(service_api_url="https://api.dify.test", console_web_url=""),
        connections=connections,
    )
    switch.on = on
    assert directory.describe("http://localhost:5001/") == OpenApiMcpServer(
        mcp_enabled=on, mcp_url="https://api.dify.test/openapi/v1/mcp"
    )


def test_without_a_configured_api_base_the_url_is_on_the_requests_host(connections: Connections) -> None:
    directory = OpenApiMcpDirectory(
        policy=OpenApiResourcePolicy(enabled=lambda: True),
        urls=AuthorizationUrlSettings(service_api_url="", console_web_url=""),
        connections=connections,
    )
    assert directory.describe("http://localhost:5001/").mcp_url == "http://localhost:5001/openapi/v1/mcp"
