"""A grant-bound bearer on openapi: its grant bounds read and write and the workspaces it reaches."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http import HTTPStatus
from typing import Final, override
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from app_factory import create_flask_app_with_configs
from constants.oauth_bearer import Scope, TokenType
from controllers.openapi import bp as openapi_bp
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.requirements import CheckKnowledgeRateLimit, Requirement
from controllers.openapi.auth.router import subject_router
from controllers.openapi.auth.spec import CatalogMeta, EndpointSpec, Kind
from controllers.openapi.auth.subjects import Subject
from extensions.ext_application_services import ApplicationServices
from machinery.context import AccountRequestContext
from models.account import TenantAccountJoin, TenantAccountRole
from models.model import App, AppMode, AppModelConfig
from services.authorization_server.contracts import BearerVerifier, InvalidToken, VerifiedBearer
from services.feature_service import FeatureService
from services.personal_access_token_service import PersonalAccessTokenScopes
from tests.helpers.unit.controllers.openapi.auth._world import (
    ACCOUNT_ID,
    CALL_READ_OP,
    GRANT_ACCESS_SERVICES,
    MOUNT,
    OTHER_TENANT_ID,
    PROBE,
    SESSION_ID,
    TENANT_ID,
    call_route,
    grant_auth,
    make_account,
    make_app,
    make_auth,
    make_membership,
    make_tenant,
    mount_probe,
    persist,
    unlimited_bearers,
    verifying_with,
)
from tests.helpers.unit.knowledge_agent import (
    INITIALIZE,
    OPENAPI_URL,
    URLS,
    DeploymentSwitch,
    FakeRedis,
    World,
    authorize,
    bearer,
    exchange,
    issue_tokens,
    knowledge_agent_world,
    openapi_server,
    register,
)


@pytest.fixture
def openapi() -> DeploymentSwitch:
    return DeploymentSwitch()


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session], openapi: DeploymentSwitch) -> Iterator[World]:
    redis = FakeRedis()
    server = openapi_server(switch=openapi)
    with knowledge_agent_world(sqlite_session_factory, redis, other_resources=[server]) as built:
        yield built


@pytest.fixture
def tokens(world: World) -> dict[str, str]:
    return issue_tokens(world)


@pytest.fixture(scope="module")
def _grant_access_app() -> Flask:
    built = create_flask_app_with_configs()
    built.config["TESTING"] = True
    built.register_blueprint(openapi_bp)
    mount_probe(built)
    return built


@pytest.fixture
def app(
    _grant_access_app: Flask,
    world: World,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    account_application_services: ApplicationServices,
) -> Flask:
    """The openapi blueprint and the probe, admitting bearers against the world's database and Redis."""
    config_overrides(SERVICE_API_URL=URLS.issuer, RBAC_ENABLED=False)
    persist(sqlite_session, make_account(), make_tenant(), make_tenant(tenant_id=OTHER_TENANT_ID))
    unlimited_bearers(monkeypatch)
    monkeypatch.setattr(GRANT_ACCESS_SERVICES, lambda: verifying_with(world.verifier))
    monkeypatch.setattr(MOUNT, lambda _user: None)
    monkeypatch.setattr("controllers.openapi.account.application_services", lambda: account_application_services)
    return _grant_access_app


@pytest.fixture
def fresh_app(
    app: Flask,
) -> Flask:
    """A fresh Flask app for tests that register extra dynamic URL rules."""
    del app
    built = create_flask_app_with_configs()
    built.config["TESTING"] = True
    built.register_blueprint(openapi_bp)
    mount_probe(built)
    return built


def test_a_read_only_grant_is_admitted_on_a_head_request(app: Flask) -> None:
    response = call_route(app, auth=grant_auth(scopes={"openapi:read"}, tenant_id=None), method="HEAD", path=PROBE)
    assert response.status_code == 200


# spec: openapi-auth/operation-that-needs-the-full-scope
# spec: openapi-auth/full-scope-satisfies-a-route-scope
@pytest.mark.parametrize("scopes", [{"openapi:read"}, {"openapi:read", "openapi:write"}], ids=["read", "write"])
def test_a_grant_never_reaches_a_full_only_route_and_a_device_token_does(app: Flask, scopes: set[str]) -> None:
    """Signing in again with write access would not help, so no grant is asked to."""
    path = f"/openapi/v1/account/sessions/{SESSION_ID}"
    granted = call_route(app, auth=grant_auth(scopes=scopes, tenant_id=None), method="DELETE", path=path)
    assert granted.status_code == 403
    assert "WWW-Authenticate" not in granted.headers
    assert call_route(app, auth=make_auth(TokenType.OAUTH_ACCOUNT), method="DELETE", path=path).status_code == 404


# spec: openapi-auth/sign-in-for-every-workspace
def test_a_grant_that_reaches_every_workspace_reaches_only_the_accounts_own(
    app: Flask, sqlite_session: Session
) -> None:
    """Reaching every workspace means every membership of the account, never a workspace it is not in."""
    persist(sqlite_session, make_membership())
    auth = grant_auth(scopes={"openapi:read"}, tenant_id=None)
    listed = call_route(app, auth=auth, method="GET", path="/openapi/v1/workspaces")
    assert [row["id"] for row in listed.get_json()["data"]] == [TENANT_ID]
    foreign = f"/openapi/v1/workspaces/{OTHER_TENANT_ID}/members"
    assert call_route(app, auth=auth, method="GET", path=foreign).status_code == 404


APP_IN_FIRST = "00000000-0000-0000-0000-0000000000a1"
APP_IN_SECOND = "00000000-0000-0000-0000-0000000000b1"
PAT_SIGNING_KEY: Final = "test-only-pat-signing-key-of-32-bytes"


@pytest.fixture
def member_of_two(
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    account_application_services: ApplicationServices,
) -> Flask:
    """The account owns both workspaces, and each holds one app."""
    persist(
        sqlite_session,
        TenantAccountJoin(tenant_id=TENANT_ID, account_id=ACCOUNT_ID, current=True, role=TenantAccountRole.OWNER),
        TenantAccountJoin(tenant_id=OTHER_TENANT_ID, account_id=ACCOUNT_ID, role=TenantAccountRole.OWNER),
        make_app(app_id=APP_IN_FIRST, tenant_id=TENANT_ID),
        make_app(app_id=APP_IN_SECOND, tenant_id=OTHER_TENANT_ID),
    )
    monkeypatch.setattr("controllers.openapi.apps.application_services", lambda: account_application_services)
    return app


@pytest.mark.parametrize(
    ("auth", "listed"),
    [
        (grant_auth(scopes={"openapi:read"}, tenant_id=TENANT_ID), {APP_IN_FIRST}),
        (grant_auth(scopes={"openapi:read"}, tenant_id=None), {APP_IN_FIRST, APP_IN_SECOND}),
        (make_auth(TokenType.OAUTH_ACCOUNT), {APP_IN_FIRST, APP_IN_SECOND}),
    ],
    ids=["workspace_grant", "reach_all_grant", "device_token"],
)
# spec: openapi-auth/sign-in-for-one-workspace
def test_the_workspace_less_app_list_walks_only_the_workspaces_a_grant_reaches(
    member_of_two: Flask, auth: AuthContext, listed: set[str]
) -> None:
    response = call_route(member_of_two, auth=auth, method="GET", path="/openapi/v1/apps")
    assert response.status_code == 200
    body = response.get_json()
    assert {row["id"] for row in body["data"]} == listed
    assert body["total"] == len(listed)


WORKFLOW_APP: Final = "00000000-0000-0000-0000-0000000000a2"
_RUN: Final = f"/openapi/v1/apps/{WORKFLOW_APP}/runs/00000000-0000-0000-0000-0000000000c1"


@dataclass(frozen=True)
class SecretRoute:
    path: str
    # What an admitted caller gets here: the handler's own answer, the same for every token kind.
    answered: HTTPStatus


# Read ops that can return a secret in usable form, so a grant needs write access to run them. Run details
# carry node inputs, process data and outputs, which can hold secret values; an MCP provider's masked URL
# keeps its credentials. A DSL export needs write access whether or not it asks for secrets: one permission per op.
SECRET_ROUTES: Final = {
    "api_keys": SecretRoute(f"/openapi/v1/apps/{APP_IN_FIRST}/api-keys", HTTPStatus.OK),
    "dsl": SecretRoute(f"/openapi/v1/apps/{APP_IN_FIRST}/dsl", HTTPStatus.OK),
    "dsl_with_secrets": SecretRoute(f"/openapi/v1/apps/{APP_IN_FIRST}/dsl?include_secret=true", HTTPStatus.OK),
    "folder": SecretRoute(f"/openapi/v1/apps/{WORKFLOW_APP}/package", HTTPStatus.NOT_FOUND),
    "run": SecretRoute(_RUN, HTTPStatus.NOT_FOUND),
    "run_nodes": SecretRoute(f"{_RUN}/nodes", HTTPStatus.NOT_FOUND),
    "run_events": SecretRoute(f"{_RUN}/events", HTTPStatus.NOT_FOUND),
    "run_form": SecretRoute(f"/openapi/v1/apps/{WORKFLOW_APP}/human-input-forms/form-token", HTTPStatus.NOT_FOUND),
    "job_wait": SecretRoute(
        f"/openapi/v1/apps/{WORKFLOW_APP}/jobs/00000000-0000-0000-0000-0000000000c2:wait", HTTPStatus.NOT_FOUND
    ),
    "mcp_provider": SecretRoute(
        f"/openapi/v1/workspaces/{TENANT_ID}/mcp-providers/00000000-0000-0000-0000-0000000000c3", HTTPStatus.NOT_FOUND
    ),
}


LOWERED: Final = "/lowered"


def _lowered(*, ctx: Context) -> dict[str, bool]:
    return {"reached": Scope.OPENAPI_WRITE in ctx.grant_scopes}


def test_a_read_only_grant_is_refused_a_write_op_that_declares_read(fresh_app: Flask) -> None:
    spec = EndpointSpec(
        requirements=(),
        catalog=CatalogMeta(op="test.lowered", kind=Kind.OBJECT, summary="lowered"),
        grant_scope=Scope.OPENAPI_READ,
    )
    fresh_app.add_url_rule(LOWERED, "lowered", subject_router.guard(spec)(_lowered), methods=["DELETE"])
    response = call_route(
        fresh_app, auth=grant_auth(scopes={"openapi:read"}, tenant_id=None), method="DELETE", path=LOWERED
    )
    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]


FENCED: Final = "/fenced"
_ROUTE_REFUSAL: Final = "refused by the route"


class _RouteRefuses(Requirement):
    """Stands for a route's own refusal, such as a role or RBAC check."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        raise Forbidden(_ROUTE_REFUSAL)


def _fenced(*, ctx: Context, workspace_id: str) -> dict[str, str]:
    return {"workspace_id": workspace_id, "request_id": ctx.request_id}


def _mount(app: Flask, *requirements: Requirement) -> None:
    spec = EndpointSpec(
        requirements=requirements, catalog=CatalogMeta(op="test.fenced", kind=Kind.OBJECT, summary="fenced")
    )
    app.add_url_rule(f"{FENCED}/<workspace_id>", "fenced", subject_router.guard(spec)(_fenced), methods=["DELETE"])


@pytest.mark.parametrize("scopes", [{"openapi:read"}, {"openapi:read", "openapi:write"}], ids=["read", "write"])
# spec: openapi-auth/sign-in-for-one-workspace
def test_a_workspace_the_grant_does_not_reach_is_refused_before_the_routes_own_checks(
    fresh_app: Flask, scopes: set[str]
) -> None:
    """Neither the route's refusal nor a prompt for write access hides that the grant does not reach it."""
    _mount(fresh_app, _RouteRefuses())
    auth = grant_auth(scopes=scopes, tenant_id=TENANT_ID)
    response = call_route(fresh_app, auth=auth, method="DELETE", path=f"{FENCED}/{OTHER_TENANT_ID}")
    assert response.status_code == 403
    assert "workspace_not_granted" in response.get_data(as_text=True)
    assert "WWW-Authenticate" not in response.headers


# spec: openapi-auth/read-only-sign-in-calls-a-write-operation
def test_a_write_refused_for_its_grant_spends_no_knowledge_rate_limit(
    fresh_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    spent: list[str] = []
    monkeypatch.setattr(FeatureService, "has_knowledge_subscription_limits", staticmethod(lambda: True))
    monkeypatch.setattr("controllers.openapi.auth.requirements.enforce_knowledge_rate_limit", spent.append)
    _mount(fresh_app, CheckKnowledgeRateLimit())
    auth = grant_auth(scopes={"openapi:read"}, tenant_id=TENANT_ID)

    response = call_route(fresh_app, auth=auth, method="DELETE", path=f"{FENCED}/{TENANT_ID}")

    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]
    assert spent == []


@pytest.fixture
def secret_ops(
    member_of_two: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    account_application_services: ApplicationServices,
) -> Flask:
    """A chat app and a workflow app in the first workspace; the ops answer from the real services."""
    config = AppModelConfig(app_id=APP_IN_FIRST, model="{}")
    persist(sqlite_session, config, make_app(app_id=WORKFLOW_APP, tenant_id=TENANT_ID, mode=AppMode.WORKFLOW))
    exported = sqlite_session.get(App, APP_IN_FIRST)
    assert exported is not None
    exported.app_model_config_id = config.id
    sqlite_session.commit()
    for module in ("app_api_keys", "app_dsl", "app_package", "app_workflow", "jobs"):
        monkeypatch.setattr(f"controllers.openapi.{module}.application_services", lambda: account_application_services)
    return member_of_two


@pytest.mark.parametrize("route", sorted(SECRET_ROUTES))
# spec: openapi-auth/read-only-sign-in-calls-a-write-operation
def test_a_read_only_grant_is_asked_to_step_up_before_a_secret_is_revealed(secret_ops: Flask, route: str) -> None:
    auth = grant_auth(scopes={"openapi:read"}, tenant_id=None)
    response = call_route(secret_ops, auth=auth, method="GET", path=SECRET_ROUTES[route].path)
    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]
    assert 'scope="openapi:write"' in response.headers["WWW-Authenticate"]


@pytest.mark.parametrize("route", sorted(SECRET_ROUTES))
# spec: openapi-auth/sign-in-with-write-access
def test_a_read_write_grant_is_admitted(secret_ops: Flask, route: str) -> None:
    auth = grant_auth(scopes={"openapi:read", "openapi:write"}, tenant_id=None)
    response = call_route(secret_ops, auth=auth, method="GET", path=SECRET_ROUTES[route].path)
    assert response.status_code == SECRET_ROUTES[route].answered
    assert "WWW-Authenticate" not in response.headers


@pytest.mark.parametrize("route", sorted(SECRET_ROUTES))
def test_a_device_token_reaches_secret_ops_as_before(secret_ops: Flask, route: str) -> None:
    auth = make_auth(TokenType.OAUTH_ACCOUNT)
    response = call_route(secret_ops, auth=auth, method="GET", path=SECRET_ROUTES[route].path)
    assert response.status_code == SECRET_ROUTES[route].answered


@pytest.fixture
def personal_token(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    account_application_services: ApplicationServices,
) -> str:
    """A real personal access token of the account, signed and admitted as the deployment does it."""
    config_overrides(SECRET_KEY=PAT_SIGNING_KEY)
    monkeypatch.setattr(
        "controllers.openapi.auth.personal_access.application_services", lambda: account_application_services
    )
    context = AccountRequestContext(request_id="req", trace_id=None, account_id=ACCOUNT_ID)
    created = account_application_services.personal_access_tokens.create(
        context, name="test", expiration_days=None, scopes=PersonalAccessTokenScopes()
    )
    assert created.secret is not None
    return created.secret


MCP_PATH: Final = "/openapi/v1/mcp"
LIST_TOOLS: Final = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def _tool_call(tool: str, op: str, op_input: dict[str, str]) -> dict[str, object]:
    params = {"name": tool, "arguments": {"op": op, "input": op_input}}
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}


# spec: openapi-auth/other-credentials-on-the-mcp-endpoint
def test_a_personal_access_token_is_admitted_on_the_mcp_endpoint_as_before(
    member_of_two: Flask,
    personal_token: str,
    monkeypatch: pytest.MonkeyPatch,
    account_application_services: ApplicationServices,
) -> None:
    monkeypatch.setattr("controllers.openapi.workspaces.application_services", lambda: account_application_services)
    client = member_of_two.test_client()

    listed = client.post(MCP_PATH, json=LIST_TOOLS, headers=bearer(personal_token))
    assert listed.status_code == 200
    assert listed.get_json()["result"]["tools"]

    called = client.post(MCP_PATH, json=CALL_READ_OP, headers=bearer(personal_token))
    assert called.status_code == 200
    result = called.get_json()["result"]
    assert result["isError"] is False
    assert {row["id"] for row in json.loads(result["content"][0]["text"])["data"]} == {TENANT_ID, OTHER_TENANT_ID}


@pytest.mark.parametrize(("chosen", "status"), [(["openapi:read", "openapi:write"], 200), (["openapi:read"], 403)])
# spec: openapi-auth/read-only-sign-in-calls-a-write-operation
# spec: openapi-auth/sign-in-with-write-access
def test_consenting_to_write_is_what_lets_a_signed_in_token_write(
    app: Flask, world: World, chosen: list[str], status: int
) -> None:
    flow = authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL, scopes=chosen)
    token = exchange(world, flow).access_token
    response = app.test_client().delete(PROBE, headers=bearer(token))
    assert response.status_code == status
    if status == 403:
        assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]


def _set_member_role(session: Session, world: World, role: TenantAccountRole) -> None:
    session.execute(
        sa.update(TenantAccountJoin)
        .where(TenantAccountJoin.tenant_id == world.tenant, TenantAccountJoin.account_id == world.member)
        .values(role=role)
    )
    session.commit()


# spec: openapi-auth/read-only-sign-in-calls-a-write-operation-over-mcp
def test_a_read_only_sign_in_is_asked_to_sign_in_for_write_over_mcp(
    app: Flask, world: World, sqlite_session: Session
) -> None:
    persist(sqlite_session, make_app(app_id=APP_IN_FIRST, tenant_id=world.tenant))
    _set_member_role(sqlite_session, world, TenantAccountRole.EDITOR)
    flow = authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL, scopes=["openapi:read"])
    headers = bearer(exchange(world, flow).access_token)
    call = _tool_call("dify_read", "get.app_api_key", {"app_id": APP_IN_FIRST})

    response = app.test_client().post(MCP_PATH, json=call, headers=headers)
    direct = app.test_client().get(f"/openapi/v1/apps/{APP_IN_FIRST}/api-keys", headers=headers)

    assert response.status_code == 403
    assert response.get_json()["message"] == "insufficient_scope"
    challenge = response.headers["WWW-Authenticate"]
    assert 'error="insufficient_scope"' in challenge
    assert 'scope="openapi:write"' in challenge
    assert challenge == direct.headers["WWW-Authenticate"]


# spec: openapi-auth/read-only-sign-in-calls-a-write-operation
def test_a_read_only_sign_in_the_route_refuses_anyway_is_not_asked_to_sign_in_again(
    app: Flask, world: World, sqlite_session: Session
) -> None:
    """A normal member may not read API keys, so write access would not help."""
    persist(sqlite_session, make_app(app_id=APP_IN_FIRST, tenant_id=world.tenant))
    flow = authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL, scopes=["openapi:read"])

    direct = app.test_client().get(
        f"/openapi/v1/apps/{APP_IN_FIRST}/api-keys", headers=bearer(exchange(world, flow).access_token)
    )

    assert direct.status_code == 403
    assert "WWW-Authenticate" not in direct.headers


# spec: openapi-auth/sign-in-for-one-workspace
def test_a_workspace_the_sign_in_does_not_reach_stays_a_tool_error_over_mcp(app: Flask, world: World) -> None:
    flow = authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL, scopes=["openapi:read"])
    call = _tool_call("dify_read", "describe.workspace", {"workspace_id": OTHER_TENANT_ID})

    response = app.test_client().post(MCP_PATH, json=call, headers=bearer(exchange(world, flow).access_token))

    assert response.status_code == 200
    assert response.get_json()["result"]["isError"] is True
    assert "workspace_not_granted" in response.get_json()["result"]["content"][0]["text"]


# spec: openapi-auth/sign-in-for-one-workspace
def test_a_signed_in_token_reaches_only_the_workspace_it_was_granted(app: Flask, world: World) -> None:
    token = exchange(world, authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL)).access_token
    assert app.test_client().get(f"{PROBE}/{world.tenant}", headers=bearer(token)).status_code == 200
    assert app.test_client().get(f"{PROBE}/{TENANT_ID}", headers=bearer(token)).status_code == 403


@pytest.mark.parametrize("token_of", ["knowledge_dfoa", "knowledge_dfok", "refresh_dfor"])
# spec: openapi-auth/credential-issued-for-another-mcp-server
def test_a_knowledge_token_is_401_on_every_openapi_route(app: Flask, tokens: dict[str, str], token_of: str) -> None:
    assert app.test_client().get(PROBE, headers=bearer(tokens[token_of])).status_code == 401


@pytest.mark.parametrize("body", [INITIALIZE, CALL_READ_OP])
# spec: openapi-auth/mcp-endpoint-sends-the-client-to-sign-in
def test_the_mcp_endpoint_challenges_with_its_own_metadata(
    app: Flask, tokens: dict[str, str], body: dict[str, object]
) -> None:
    response = app.test_client().post("/openapi/v1/mcp", json=body, headers=bearer(tokens["knowledge_dfoa"]))
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith(
        'Bearer resource_metadata="https://dify.test/.well-known/oauth-protected-resource/openapi/v1/mcp", '
        'scope="openapi:read"'
    )


class _RecordingVerifier(BearerVerifier):
    def __init__(self, steps: list[str]) -> None:
        self._steps = steps

    @override
    def verify(self, token: str, *, resource: str) -> VerifiedBearer:
        self._steps.append("verify")
        raise InvalidToken


@pytest.mark.parametrize(
    ("token", "steps"), [("dfoa_revoked", ["limit", "verify"]), ("zzz_unknown", [])], ids=["known", "unknown"]
)
def test_a_known_bearer_is_counted_against_its_limit_before_it_is_verified(
    app: Flask, monkeypatch: pytest.MonkeyPatch, token: str, steps: list[str]
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        "controllers.openapi.auth.router.enforce_bearer_rate_limit", lambda _token: seen.append("limit")
    )
    with patch(GRANT_ACCESS_SERVICES, lambda: verifying_with(_RecordingVerifier(seen))):
        assert app.test_client().get(PROBE, headers=bearer(token)).status_code == 401
    assert seen == steps
