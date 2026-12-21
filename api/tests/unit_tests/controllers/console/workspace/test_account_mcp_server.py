"""The account page's connection details for the openapi MCP server."""

import inspect

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.workspace import account
from controllers.console.workspace.account import AccountMcpConnectionApi, AccountMcpConnectionsApi, AccountMcpServerApi
from libs.exception import RelayedHTTPError
from machinery.context import RequestContext
from services.authorization_server.contracts import MAX_SIGN_INS_PER_SERVER
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.knowledge_agent import (
    OPENAPI_URL,
    DeploymentSwitch,
    FakeKnowledgeFacade,
    authorize,
    deployment_application_services,
    exchange,
    knowledge_agent_world,
    openapi_server,
    register,
    world_application_services,
)

_get = inspect.unwrap(AccountMcpServerApi.get)
_list = inspect.unwrap(AccountMcpConnectionsApi.get)
_disconnect = inspect.unwrap(AccountMcpConnectionApi.delete)
_CONTEXT = RequestContext(request_id="request", trace_id=None, account_id="account", active_workspace_id="")
_MCP_URL = "https://api.dify.test/openapi/v1/mcp"


def _details() -> dict[str, object]:
    with Flask(__name__).test_request_context("/console/api/account/mcp-server", base_url="https://console.dify.test"):
        return _get(AccountMcpServerApi(), _CONTEXT)


@pytest.fixture(autouse=True)
def _deployment(monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]) -> None:
    """The deployment's own composition, rebuilt per request so a test can reconfigure it."""
    monkeypatch.setattr(
        account, "application_services", lambda: deployment_application_services(sqlite_session_factory)
    )
    apply_config_overrides(
        monkeypatch,
        SERVICE_API_URL="https://api.dify.test",
        CONSOLE_WEB_URL="https://console.dify.test",
        OPENAPI_ENABLED=True,
        ENABLE_OAUTH_BEARER=True,
        OPENAPI_MCP_ENABLED=True,
    )


def test_answers_whether_the_server_is_on_and_its_url() -> None:
    """When it is on is pinned by the composition test of the openapi server."""
    assert _details() == {"mcp_enabled": True, "mcp_url": _MCP_URL}


def test_without_a_configured_api_base_the_url_is_on_the_requests_host(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, SERVICE_API_URL="")
    assert _details()["mcp_url"] == "https://console.dify.test/openapi/v1/mcp"


def test_lists_no_sign_ins_with_the_limit() -> None:
    assert _list(AccountMcpConnectionsApi(), _CONTEXT) == {"data": [], "limit": MAX_SIGN_INS_PER_SERVER}


def test_disconnecting_a_sign_in_the_account_does_not_have_is_not_found() -> None:
    with pytest.raises(RelayedHTTPError) as refused:
        _disconnect(AccountMcpConnectionApi(), _CONTEXT, "missing")
    assert (refused.value.code, refused.value.error_code) == (404, "connection_not_found")


def test_lists_and_disconnects_only_the_accounts_openapi_sign_ins(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with knowledge_agent_world(
        sqlite_session_factory, other_resources=[openapi_server(switch=DeploymentSwitch())]
    ) as world:
        services = world_application_services(world, FakeKnowledgeFacade())
        monkeypatch.setattr(account, "application_services", lambda: services)
        client_id = register(world)
        exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
        exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
        context = RequestContext(
            request_id="request", trace_id=None, account_id=world.member, active_workspace_id=world.tenant
        )

        listed = _list(AccountMcpConnectionsApi(), context)
        (signed_in,) = listed["data"]
        assert listed["limit"] == MAX_SIGN_INS_PER_SERVER
        _disconnect(AccountMcpConnectionApi(), context, signed_in["id"])
        assert _list(AccountMcpConnectionsApi(), context)["data"] == []
        knowledge = world.connections.list_connections(account_id=world.member, resource_path=KNOWLEDGE_RESOURCE.path)
        assert len(knowledge) == 1
