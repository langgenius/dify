"""The account page's connection details for the openapi MCP server."""

import inspect

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.workspace import account
from controllers.console.workspace.account import AccountMcpServerApi
from machinery.context import RequestContext
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.knowledge_agent import deployment_application_services

_get = inspect.unwrap(AccountMcpServerApi.get)
_MCP_URL = "https://api.dify.test/openapi/v1/mcp"


def _details() -> dict[str, object]:
    context = RequestContext(request_id="request", trace_id=None, account_id="account", active_workspace_id="")
    with Flask(__name__).test_request_context("/console/api/account/mcp-server", base_url="https://console.dify.test"):
        return _get(AccountMcpServerApi(), context)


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


def test_answers_whether_the_server_is_offered_and_its_url() -> None:
    """When it is offered is pinned by the composition test of the openapi server."""
    assert _details() == {"available": True, "mcp_url": _MCP_URL}
