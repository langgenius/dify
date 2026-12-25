"""Guard tests for DIFY-EXT-08: backend app-invocation entry points proxied by SaaS.

Any failure here means a backend route, OpenAPI MCP execution operation, credential/passport
contract, attribution schema column, or App MCP body-completion invariant changed and MUST be
reviewed and coordinated with the corresponding SaaS proxy component(s) before rollout.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final
from uuid import uuid4

import jwt
import pytest
from flask import Flask
from flask_restx import Api
from sqlalchemy import Table
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.selectable import FromClause

from configs import dify_config
from constants import HEADER_NAME_APP_CODE, HEADER_NAME_PASSPORT
from constants.oauth_bearer import TokenType
from constants.resource_access_token import TOKEN_PREFIX as RESOURCE_ACCESS_TOKEN_PREFIX
from constants.resource_access_token import ResourceAccessTokenManagedBy, ResourceAccessTokenResourceType
from controllers.console import bp as console_bp
from controllers.inner_api import bp as inner_api_bp
from controllers.mcp import bp as mcp_bp
from controllers.mcp import mcp as mcp_module
from controllers.openapi import bp as openapi_bp
from controllers.openapi._catalog import op_registry
from controllers.openapi._mcp_tools import CallTool
from controllers.openapi.mcp import MCP_MAX_BODY_BYTES
from controllers.service_api import bp as service_api_bp
from controllers.service_api import wraps as service_api_wraps
from controllers.web import bp as web_bp
from libs.passport import PassportService
from models.account import Account, Tenant
from models.agent import Agent
from models.model import ApiToken, App, AppMCPServer, AppMode, IconType, InstalledApp
from models.oauth import OAuthAccessToken
from models.personal_access_token import PersonalAccessToken
from models.resource_access_token import ResourceAccessToken, ResourceAccessTokenRelation
from services.app.mcp_server_service import AppMCPServerStatus
from services.auth.resource_access_token_contracts import (
    BoundResource,
    ResourceAccessTokenAccess,
    ResourceAccessTokenCreateResult,
    ResourceAccessTokenResource,
    ResourceAccessTokenRow,
)
from services.personal_access_token_service import PersonalAccessTokenService
from services.resource_access_token_service import ResourceAccessTokenService

# Canonical backend app-invocation routes proxied for App Runs and RPM (DIFY-EXT-08).
PROXIED_APP_INVOCATION_ROUTES: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        # Service API
        ("POST", "/v1/completion-messages"),
        ("POST", "/v1/chat-messages"),
        ("POST", "/v1/workflows/run"),
        ("POST", "/v1/workflows/<string:workflow_id>/run"),
        # WebApp
        ("POST", "/api/completion-messages"),
        ("POST", "/api/chat-messages"),
        ("POST", "/api/workflows/run"),
        ("GET", "/api/messages/<uuid:message_id>/more-like-this"),
        # Console
        ("POST", "/console/api/apps/<uuid:app_id>/completion-messages"),
        ("POST", "/console/api/apps/<uuid:app_id>/chat-messages"),
        ("POST", "/console/api/apps/<uuid:app_id>/workflows/draft/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/advanced-chat/workflows/draft/run"),
        # Installed App
        ("POST", "/console/api/installed-apps/<uuid:installed_app_id>/completion-messages"),
        ("POST", "/console/api/installed-apps/<uuid:installed_app_id>/chat-messages"),
        ("POST", "/console/api/installed-apps/<uuid:installed_app_id>/workflows/run"),
        ("GET", "/console/api/installed-apps/<uuid:installed_app_id>/messages/<uuid:message_id>/more-like-this"),
        # Agent Console
        ("POST", "/console/api/agent/<uuid:agent_id>/chat-messages"),
        ("POST", "/console/api/agent/<uuid:agent_id>/build-chat/finalize"),
        # OpenAPI
        ("POST", "/openapi/v1/apps/<string:app_id>/workflow:run"),
        ("POST", "/openapi/v1/apps/<string:app_id>/chat:run"),
        ("POST", "/openapi/v1/apps/<string:app_id>/advanced-chat:run"),
        ("POST", "/openapi/v1/apps/<string:app_id>/completion:run"),
        ("POST", "/openapi/v1/apps/<string:app_id>/draft/workflow:run"),
        ("POST", "/openapi/v1/apps/<string:app_id>/draft/advanced-chat:run"),
        # OpenAPI MCP bridge
        ("POST", "/openapi/v1/mcp"),
        # App MCP server
        ("POST", "/mcp/server/<string:server_code>/mcp"),
        # Plugin inner API
        ("POST", "/inner/api/invoke/app"),
    }
)

# Routes on the same blueprints that match invocation-like URL shapes but are intentionally
# outside App Runs and RPM proxy interception (node-only debug, pipelines, evaluations,
# snippets, trial apps, and tool-provider MCP management).
KNOWN_UNPROXIED_INVOCATION_LIKE_ROUTES: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        # Node-only debugging, human-input form preview, and trigger-debug routes
        (
            "POST",
            "/console/api/apps/<uuid:app_id>/advanced-chat/workflows/draft/human-input/nodes/<string:node_id>/form/run",
        ),
        ("POST", "/console/api/apps/<uuid:app_id>/advanced-chat/workflows/draft/iteration/nodes/<string:node_id>/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/advanced-chat/workflows/draft/loop/nodes/<string:node_id>/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/workflows/draft/human-input/nodes/<string:node_id>/form/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/workflows/draft/iteration/nodes/<string:node_id>/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/workflows/draft/loop/nodes/<string:node_id>/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/trigger/run"),
        ("POST", "/console/api/apps/<uuid:app_id>/workflows/draft/trigger/run"),
        ("POST", "/openapi/v1/apps/<string:app_id>/draft/advanced-chat/nodes/<string:node_id>:run"),
        ("POST", "/openapi/v1/apps/<string:app_id>/draft/workflow/nodes/<string:node_id>:run"),
        # Trial apps, snippets, RAG/dataset pipelines, evaluations, and MCP provider management
        ("POST", "/console/api/trial-apps/<uuid:app_id>/chat-messages"),
        ("POST", "/console/api/trial-apps/<uuid:app_id>/completion-messages"),
        ("POST", "/console/api/trial-apps/<uuid:app_id>/workflows/run"),
        ("POST", "/console/api/snippets/<uuid:snippet_id>/workflows/draft/iteration/nodes/<string:node_id>/run"),
        ("POST", "/console/api/snippets/<uuid:snippet_id>/workflows/draft/loop/nodes/<string:node_id>/run"),
        ("POST", "/console/api/snippets/<uuid:snippet_id>/workflows/draft/nodes/<string:node_id>/run"),
        ("POST", "/console/api/snippets/<uuid:snippet_id>/workflows/draft/run"),
        ("POST", "/console/api/rag/pipelines/<uuid:pipeline_id>/workflows/draft/datasource/nodes/<string:node_id>/run"),
        ("POST", "/console/api/rag/pipelines/<uuid:pipeline_id>/workflows/draft/iteration/nodes/<string:node_id>/run"),
        ("POST", "/console/api/rag/pipelines/<uuid:pipeline_id>/workflows/draft/loop/nodes/<string:node_id>/run"),
        ("POST", "/console/api/rag/pipelines/<uuid:pipeline_id>/workflows/draft/nodes/<string:node_id>/run"),
        ("POST", "/console/api/rag/pipelines/<uuid:pipeline_id>/workflows/draft/run"),
        (
            "POST",
            "/console/api/rag/pipelines/<uuid:pipeline_id>/workflows/published/datasource/nodes/<string:node_id>/run",
        ),
        ("POST", "/console/api/rag/pipelines/<uuid:pipeline_id>/workflows/published/run"),
        ("POST", "/v1/datasets/<uuid:dataset_id>/pipeline/datasource/nodes/<string:node_id>/run"),
        ("POST", "/v1/datasets/<uuid:dataset_id>/pipeline/run"),
        ("POST", "/console/api/datasets/<uuid:dataset_id>/evaluation/run"),
        ("POST", "/console/api/<string:evaluate_target_type>/<uuid:evaluate_target_id>/evaluation/run"),
        ("POST", "/console/api/workspaces/current/tool-provider/mcp"),
    }
)

_POST_INVOCATION_SUFFIXES: Final[tuple[str, ...]] = (
    "/completion-messages",
    "/chat-messages",
    "/run",
    "/build-chat/finalize",
    ":run",
    "/invoke/app",
    "/mcp",
)

_GET_INVOCATION_SUFFIXES: Final[tuple[str, ...]] = ("/more-like-this",)

# Expected OpenAPI app-execution operations and whether they are exposed over /openapi/v1/mcp.
EXPECTED_OPENAPI_EXECUTION_OPS: Final[Mapping[str, bool]] = {
    "run.console_app.workflow": True,
    "run.console_app.advanced_chat": True,
    "run.console_app.chat": False,
    "run.console_app.completion": False,
    "test.console_app.workflow": True,
    "test.console_app.advanced_chat": True,
}

# Tables and columns read by the SaaS proxy to resolve target-app / workspace ownership.
EXPECTED_ATTRIBUTION_SCHEMA: Final[tuple[tuple[FromClause, str, frozenset[str]], ...]] = (
    (App.__table__, "apps", frozenset({"id", "tenant_id", "status", "enable_api", "mode", "created_by"})),
    (Tenant.__table__, "tenants", frozenset({"id", "status"})),
    (Account.__table__, "accounts", frozenset({"id", "status", "email"})),
    (ApiToken.__table__, "api_tokens", frozenset({"id", "token", "type", "app_id", "tenant_id"})),
    (ResourceAccessToken.__table__, "resource_access_tokens", frozenset({"id", "token", "tenant_id"})),
    (
        ResourceAccessTokenRelation.__table__,
        "resource_access_tokens_relation",
        frozenset({"token_id", "resource_type", "app_id"}),
    ),
    (
        PersonalAccessToken.__table__,
        "personal_access_tokens",
        frozenset({"id", "account_id", "secret_digest", "revoked_at", "expires_at"}),
    ),
    (
        OAuthAccessToken.__table__,
        "oauth_access_tokens",
        frozenset({"token_hash", "prefix", "revoked_at", "expires_at"}),
    ),
    (InstalledApp.__table__, "installed_apps", frozenset({"id", "app_id"})),
    (Agent.__table__, "agents", frozenset({"id", "backing_app_id", "app_id"})),
    (AppMCPServer.__table__, "app_mcp_servers", frozenset({"server_code", "app_id", "tenant_id"})),
)


class _InMemoryResourceAccessTokenStore:
    """Minimal typed store backing ResourceAccessTokenService for Service API header guard tests."""

    def __init__(self, access_by_token: Mapping[str, ResourceAccessTokenAccess]) -> None:
        self._access_by_token = access_by_token
        self.recorded_usage: list[tuple[str, str]] = []

    def create_for_enterprise(
        self,
        tenant_id: str,
        created_by: str | None,
        name: str,
        resources: tuple[ResourceAccessTokenResource, ...],
        managed_by: ResourceAccessTokenManagedBy,
    ) -> ResourceAccessTokenCreateResult:
        raise NotImplementedError

    def delete_appdeploy(self, tenant_id: str, token_id: str) -> None:
        raise NotImplementedError

    def appdeploy_access(self, token: str) -> ResourceAccessTokenAccess:
        raise NotImplementedError

    def create(
        self, tenant_id: str, created_by: str, name: str, resources: tuple[ResourceAccessTokenResource, ...]
    ) -> ResourceAccessTokenCreateResult:
        raise NotImplementedError

    def list_rows(
        self, tenant_id: str, page: int, limit: int, keyword: str | None = None
    ) -> tuple[ResourceAccessTokenRow, ...]:
        raise NotImplementedError

    def count_tokens(self, tenant_id: str, keyword: str | None = None) -> int:
        raise NotImplementedError

    def update(
        self, tenant_id: str, token_id: str, name: str, resources: tuple[ResourceAccessTokenResource, ...] | None
    ) -> tuple[ResourceAccessTokenRow, ...]:
        raise NotImplementedError

    def delete(self, tenant_id: str, token_id: str, relation_id: str) -> None:
        raise NotImplementedError

    def access_by_secret(self, token: str) -> ResourceAccessTokenAccess:
        return self._access_by_token[token]

    def access_by_id(self, token_id: str) -> ResourceAccessTokenAccess:
        raise NotImplementedError

    def record_usage(self, tenant_id: str, token_id: str) -> None:
        self.recorded_usage.append((tenant_id, token_id))


@dataclass(frozen=True, slots=True)
class _FakeServicesContainer:
    """Typed holder exposing only the resource_access_tokens service used by resolve_service_api_app_token."""

    resource_access_tokens: ResourceAccessTokenService


_ROUTE_APP: Flask | None = None


def _build_route_app() -> Flask:
    """Register all API blueprints carrying proxied surfaces on an isolated Flask app."""
    global _ROUTE_APP
    if _ROUTE_APP is None:
        flask_app = Flask(__name__)
        for blueprint in (service_api_bp, web_bp, console_bp, openapi_bp, mcp_bp, inner_api_bp):
            flask_app.register_blueprint(blueprint)
        _ROUTE_APP = flask_app
    return _ROUTE_APP


def _iter_registered_routes(flask_app: Flask) -> frozenset[tuple[str, str]]:
    """Return every (METHOD, rule) pair registered on ``flask_app``, excluding HEAD/OPTIONS."""
    return frozenset(
        (method, rule.rule)
        for rule in flask_app.url_map.iter_rules()
        for method in (rule.methods or ())
        if method not in {"HEAD", "OPTIONS"}
    )


def _is_invocation_like(method: str, path: str) -> bool:
    """Return True when (method, path) matches the URL shape of an app-invocation route."""
    if method == "POST":
        return path.endswith(_POST_INVOCATION_SUFFIXES)
    if method == "GET":
        return path.endswith(_GET_INVOCATION_SUFFIXES)
    return False


def _format_routes(routes: Iterable[tuple[str, str]]) -> str:
    return ", ".join(f"{method} {path}" for method, path in sorted(routes))


def test_all_proxied_app_invocation_routes_are_registered() -> None:
    """Every DIFY-EXT-08 proxied invocation entry point exists with its expected method and path."""
    registered = _iter_registered_routes(_build_route_app())
    missing = PROXIED_APP_INVOCATION_ROUTES - registered
    assert not missing, (
        "Proxied app-invocation route(s) changed or removed; coordinate with the SaaS proxy (DIFY-EXT-08): "
        f"{_format_routes(missing)}"
    )


def test_no_unreviewed_app_invocation_route_is_added_on_proxied_surfaces() -> None:
    """Any new invocation-like route fails until reviewed against DIFY-EXT-08 and synced with SaaS."""
    registered = _iter_registered_routes(_build_route_app())
    discovered = frozenset((method, path) for method, path in registered if _is_invocation_like(method, path))
    known = PROXIED_APP_INVOCATION_ROUTES | KNOWN_UNPROXIED_INVOCATION_LIKE_ROUTES

    unexpected = discovered - known
    stale_unproxied = KNOWN_UNPROXIED_INVOCATION_LIKE_ROUTES - discovered

    assert not unexpected, (
        "New invocation-like route(s) detected; review against DIFY-EXT-08 and update the SaaS proxy "
        f"(or explicitly classify as non-invocation): {_format_routes(unexpected)}"
    )
    assert not stale_unproxied, (
        f"Known unproxied route inventory is stale; remove deleted route(s): {_format_routes(stale_unproxied)}"
    )


def test_openapi_mcp_app_execution_operations_and_envelope_stay_pinned() -> None:
    """OpenAPI app-execution ops, MCP exposure flags, write tool name, and body cap stay synced (DIFY-EXT-08)."""
    flask_app = Flask(__name__)
    flask_app.register_blueprint(openapi_bp)

    with flask_app.app_context():
        ops = op_registry()

    execution_ops = {
        op_id: registered
        for op_id, registered in ops.items()
        if op_id.startswith(("run.console_app.", "test.console_app."))
    }
    actual_mcp_exposure = {op_id: registered.spec.mcp for op_id, registered in execution_ops.items()}

    assert actual_mcp_exposure == dict(EXPECTED_OPENAPI_EXECUTION_OPS), (
        "OpenAPI app-execution operations or their MCP exposure changed; coordinate with the SaaS proxy (DIFY-EXT-08)."
    )
    for op_id, registered in execution_ops.items():
        assert "app_id" in registered.entry["input"]["required"], (
            f"OpenAPI execution op {op_id!r} must keep 'app_id' as a required input field (DIFY-EXT-08)."
        )
        assert registered.entry["effect"] == "write", (
            f"OpenAPI execution op {op_id!r} must route under the MCP write tool (DIFY-EXT-08)."
        )

    assert CallTool.WRITE.value == "dify_write"
    assert MCP_MAX_BODY_BYTES == 11 * 1024 * 1024


def test_credential_prefixes_and_attribution_contracts_stay_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    """AT, PAT, OAuth prefixes, WebApp passport JWT claims, and attribution headers stay synced (DIFY-EXT-08)."""
    actual_prefixes = {token_type: token_type.prefix for token_type in TokenType}
    assert actual_prefixes == {
        TokenType.RESOURCE_ACCESS: "sk-",
        TokenType.PERSONAL_ACCESS: "dpat_",
        TokenType.OAUTH_ACCOUNT: "dfoa_",
        TokenType.OAUTH_EXTERNAL_SSO: "dfoe_",
    }
    assert RESOURCE_ACCESS_TOKEN_PREFIX == "sk-"
    assert ResourceAccessTokenResourceType.APP.value == "app"
    assert HEADER_NAME_APP_CODE == "X-App-Code"
    assert HEADER_NAME_PASSPORT == "X-App-Passport"

    secret_key = "test-secret-key-for-dify-ext-08-contract"
    monkeypatch.setattr(dify_config, "SECRET_KEY", secret_key)

    # PAT digest contract: HMAC-SHA256(SECRET_KEY, ["dify.pat.v1", token_id, account_id, token]).
    token_id = str(uuid4())
    account_id = str(uuid4())
    token = f"dpat_{token_id.replace('-', '')}_{'A' * 43}"
    expected_message = json.dumps(["dify.pat.v1", token_id, account_id, token], separators=(",", ":")).encode()
    expected_digest = hmac.new(secret_key.encode(), expected_message, hashlib.sha256).hexdigest()
    assert PersonalAccessTokenService._secret_digest(token, token_id=token_id, account_id=account_id) == expected_digest

    # WebApp passport contract: HS256 JWT signed with SECRET_KEY carrying sub="Web API Passport" and app_id.
    app_id = str(uuid4())
    issued = PassportService().issue({"sub": "Web API Passport", "app_id": app_id, "app_code": "demo-code"})
    decoded = jwt.decode(issued, secret_key, algorithms=["HS256"])
    assert decoded["sub"] == "Web API Passport"
    assert decoded["app_id"] == app_id


def test_service_api_resource_token_uses_x_dify_app_id_selector_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Service API resolves multi-app Resource Access Tokens (sk-) via X-Dify-App-ID (DIFY-EXT-08)."""
    tenant_id = str(uuid4())
    token_id = str(uuid4())
    first_app_id = str(uuid4())
    second_app_id = str(uuid4())
    secret = f"sk-{'b' * 32}"

    store = _InMemoryResourceAccessTokenStore(
        {
            secret: ResourceAccessTokenAccess(
                token_id=token_id,
                tenant_id=tenant_id,
                workspace_active=True,
                resources=(
                    BoundResource(type=ResourceAccessTokenResourceType.APP, id=first_app_id, exists=True, enabled=True),
                    BoundResource(
                        type=ResourceAccessTokenResourceType.APP, id=second_app_id, exists=True, enabled=True
                    ),
                ),
            )
        }
    )
    container = _FakeServicesContainer(ResourceAccessTokenService(tokens=store))
    monkeypatch.setattr(service_api_wraps, "application_services", lambda: container)

    flask_app = Flask(__name__)
    with flask_app.test_request_context(
        "/v1/workflows/run",
        method="POST",
        headers={"Authorization": f"Bearer {secret}", "X-Dify-App-ID": second_app_id},
    ):
        resolved_tenant_id, resolved_app_id, credential = service_api_wraps.resolve_service_api_app_token()

    assert resolved_tenant_id == tenant_id
    assert resolved_app_id == second_app_id
    assert credential.token_id == token_id
    assert credential.is_resource_token is True


def test_attribution_schema_tables_and_columns_exist() -> None:
    """Tables and columns queried by the SaaS proxy for app/workspace attribution stay intact (DIFY-EXT-08)."""
    for table, expected_table, required_columns in EXPECTED_ATTRIBUTION_SCHEMA:
        assert isinstance(table, Table)
        assert table.name == expected_table
        missing_columns = required_columns - frozenset(table.columns.keys())
        assert not missing_columns, (
            f"Attribution schema drift on {expected_table!r}: missing columns {sorted(missing_columns)}; "
            "coordinate with the SaaS proxy (DIFY-EXT-08)."
        )


def test_app_mcp_server_rejects_truncated_body_before_dispatch(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """App MCP handler must parse the complete HTTP JSON body before dispatching any tool execution (DIFY-EXT-08)."""
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    server_code = "guard-mcp-server"

    with sqlite_session_factory.begin() as session:
        app_row = App(
            id=app_id,
            tenant_id=tenant_id,
            name="Guard App",
            description="",
            mode=AppMode.WORKFLOW,
            icon_type=IconType.EMOJI,
            icon="robot",
            icon_background="#ffffff",
            enable_site=False,
            enable_api=True,
            is_demo=False,
            is_public=False,
            is_universal=False,
        )
        server_row = AppMCPServer(
            tenant_id=tenant_id,
            app_id=app_id,
            name="Guard MCP",
            description="",
            server_code=server_code,
            status=AppMCPServerStatus.ACTIVE,
            parameters="{}",
        )
        session.add_all([app_row, server_row])

    dispatched: list[object] = []

    def _recording_handler(*args: object, **kwargs: object) -> dict[str, object]:
        dispatched.append((args, kwargs))
        result: dict[str, object] = {}
        return result

    flask_app = Flask(__name__)
    flask_app.config["TESTING"] = True
    api = Api(flask_app)
    api.add_resource(
        mcp_module.MCPAppApi,
        "/mcp/server/<string:server_code>/mcp",
        resource_class_kwargs={
            "request_namespace": api,
            "request_handler": _recording_handler,
            "session_maker": sqlite_session_factory,
        },
    )

    truncated_json = b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"run","arguments":{"x":"'
    response = flask_app.test_client().post(
        f"/mcp/server/{server_code}/mcp",
        data=truncated_json,
        content_type="application/json",
    )

    assert response.status_code == 400
    assert dispatched == [], "MCP handler must not dispatch execution on an incomplete HTTP request body (DIFY-EXT-08)."
