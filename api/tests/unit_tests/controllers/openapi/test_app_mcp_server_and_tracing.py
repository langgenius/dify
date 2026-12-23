"""An app's own MCP server and its tracing: what is kept, what is refused, and what is never shown."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

import pytest
from werkzeug.exceptions import Conflict

from controllers.openapi import app_mcp_server, app_tracing
from controllers.openapi._errors import TracingNotSetUp
from controllers.openapi._models import AppMcpServerPatch, AppMcpServerResponse, AppTracing, AppTracingPatch
from controllers.openapi.app_mcp_server import AppMcpServerApi
from controllers.openapi.app_tracing import AgentTracingApi, AppTracingApi
from machinery.context import RequestContext
from services.app.mcp_server_service import (
    AppMCPServerDraft,
    AppMCPServerRecord,
    AppMCPServerService,
    AppMCPServerUpdate,
    PublishedApp,
)
from services.app_tracing_config_service import (
    AppTraceSettings,
    AppTracingConfigConflictError,
    AppTracingConfigNotFoundError,
)
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_AT = datetime(2026, 12, 22)
_CODE = "the-address-code"


@dataclass
class _ServerStore:
    saved: AppMCPServerRecord | None = None

    def find_app(self, *, workspace_id: str, app_id: str) -> PublishedApp:
        assert (workspace_id, app_id) == ("workspace-1", "app-1")
        return PublishedApp(name="Travel desk", description="The app's own words")

    def find_server(self, *, workspace_id: str, app_id: str) -> AppMCPServerRecord | None:
        assert (workspace_id, app_id) == ("workspace-1", "app-1")
        return self.saved

    def insert_server(self, *, workspace_id: str, app_id: str, draft: AppMCPServerDraft) -> AppMCPServerRecord:
        assert (workspace_id, app_id) == ("workspace-1", "app-1")
        self.saved = AppMCPServerRecord(
            id="server-1",
            name=draft.name,
            server_code=_CODE,
            description=draft.description,
            status=draft.status,
            parameters=json.dumps(draft.parameters),
            created_at=_AT,
            updated_at=_AT,
        )
        return self.saved

    def update_server(
        self, *, workspace_id: str, app_id: str, server_id: str, update: AppMCPServerUpdate
    ) -> AppMCPServerRecord:
        assert (workspace_id, app_id, server_id) == ("workspace-1", "app-1", "server-1")
        assert self.saved is not None
        self.saved = replace(
            self.saved,
            description=update.description,
            parameters=json.dumps(update.parameters),
            status=update.status or self.saved.status,
        )
        return self.saved

    def rotate_server_code(self, *, workspace_id: str, app_id: str) -> AppMCPServerRecord:
        raise AssertionError(f"no operation asks for a new address, here of {app_id} in {workspace_id}")


@dataclass
class _Console:
    settings: AppTraceSettings = field(default_factory=AppTraceSettings)
    error: Exception | None = None

    def get_trace(self, context: RequestContext, app_id: str) -> AppTraceSettings:
        assert (context, app_id) == (_CONTEXT, "app-1")
        return self.settings

    def set_trace(self, context: RequestContext, app_id: str, settings: AppTraceSettings) -> None:
        assert (context, app_id) == (_CONTEXT, "app-1")
        if self.error is not None:
            raise self.error
        self.settings = settings


@dataclass
class _Apps:
    console: _Console = field(default_factory=_Console)


@dataclass
class _Services:
    app_mcp_servers: AppMCPServerService = field(default_factory=lambda: AppMCPServerService(servers=_ServerStore()))
    apps: _Apps = field(default_factory=_Apps)


@pytest.fixture(autouse=True)
def services(monkeypatch: pytest.MonkeyPatch) -> _Services:
    services = _Services()
    monkeypatch.setattr(app_mcp_server, "application_services", lambda: services)
    monkeypatch.setattr(app_tracing, "application_services", lambda: services)
    return services


def _call(view: Callable[..., object], api: object, **kwargs: object) -> object:
    return openapi_handler(view)(api, _CONTEXT, app_id="app-1", **kwargs)


def _set_server(body: AppMcpServerPatch) -> AppMcpServerResponse:
    response = _call(AppMcpServerApi.patch, AppMcpServerApi(), body=body)
    assert isinstance(response, AppMcpServerResponse)
    return response


def test_an_app_that_never_was_a_server_is_off() -> None:
    assert _call(AppMcpServerApi.get, AppMcpServerApi()) == AppMcpServerResponse(enabled=False)


def test_turning_a_server_off_keeps_how_it_describes_itself() -> None:
    on = _set_server(AppMcpServerPatch(enabled=True, description="Travel rules", parameters={"city": "Where to"}))
    assert on == AppMcpServerResponse(enabled=True, description="Travel rules", parameters={"city": "Where to"})

    off = _set_server(AppMcpServerPatch(enabled=False))

    assert off == AppMcpServerResponse(enabled=False, description="Travel rules", parameters={"city": "Where to"})
    assert _call(AppMcpServerApi.get, AppMcpServerApi()) == off


def test_a_server_without_a_description_uses_the_apps() -> None:
    assert _set_server(AppMcpServerPatch(enabled=True)).description == "The app's own words"


def test_no_answer_holds_the_address() -> None:
    assert _CODE not in _set_server(AppMcpServerPatch(enabled=True)).model_dump_json()


_VIEWS = pytest.mark.parametrize("api", [AppTracingApi(), AgentTracingApi()], ids=["app", "agent"])


@_VIEWS
def test_tracing_changes_only_what_is_sent(services: _Services, api: AppTracingApi | AgentTracingApi) -> None:
    services.apps.console.settings = AppTraceSettings(
        enabled=True, tracing_provider="langfuse", capture_content=True, capture_agent=False
    )

    changed = _call(type(api).patch, api, body=AppTracingPatch(enabled=False))

    assert changed == AppTracing(enabled=False, tracing_provider="langfuse", capture_content=True, capture_agent=False)
    assert _call(type(api).get, api) == changed


@_VIEWS
@pytest.mark.parametrize(
    ("raised", "answered"),
    [(AppTracingConfigNotFoundError(), TracingNotSetUp), (AppTracingConfigConflictError(), Conflict)],
)
def test_tracing_that_cannot_be_turned_on_says_why(
    services: _Services, api: AppTracingApi | AgentTracingApi, raised: Exception, answered: type[Exception]
) -> None:
    services.apps.console.error = raised

    with pytest.raises(answered):
        _call(type(api).patch, api, body=AppTracingPatch(enabled=True, tracing_provider="langfuse"))
