"""The account page's connection details for the openapi MCP server."""

import inspect
from unittest.mock import patch

import pytest
from flask import Flask, Response
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.workspace import account
from controllers.console.workspace.account import AccountMcpServerApi
from dify_app import DifyApp
from extensions import ext_login
from machinery.context import RequestContext
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.controllers.knowledge_fs_controller_fakes import narrowed
from tests.helpers.unit.knowledge_agent import deployment_application_services

_get = inspect.unwrap(AccountMcpServerApi.get)
_MCP_URL = "https://api.dify.test/openapi/v1/mcp"
_SWITCHES = ("OPENAPI_ENABLED", "ENABLE_OAUTH_BEARER", "OPENAPI_MCP_ENABLED")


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
        **dict.fromkeys(_SWITCHES, True),
    )


def test_offered_when_openapi_mcp_is_on() -> None:
    assert _details() == {"available": True, "mcp_url": _MCP_URL}


@pytest.mark.parametrize("switch", _SWITCHES)
def test_not_offered_when_any_switch_is_off(monkeypatch: pytest.MonkeyPatch, switch: str) -> None:
    apply_config_overrides(monkeypatch, **{switch: False})

    assert _details() == {"available": False, "mcp_url": _MCP_URL}


def test_refuses_a_caller_who_is_not_signed_in() -> None:
    app = DifyApp(__name__)
    app.config["TESTING"] = True
    ext_login.init_app(app)

    with (
        app.test_request_context("/console/api/account/mcp-server"),
        patch("controllers.console.wraps._is_setup_completed", return_value=True),
        patch("libs.login._resolve_current_user", return_value=None),
    ):
        response = narrowed(AccountMcpServerApi().get(), Response)

    assert response.status_code == 401
