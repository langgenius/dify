"""A grant-bound bearer on openapi: its grant bounds read and write and the workspaces it reaches."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http import HTTPStatus
from typing import Final, override
from unittest.mock import patch

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from app_factory import create_flask_app_with_configs
from constants.oauth_bearer import GRANT_BOUND_SCOPES, Scope, TokenType
from controllers.openapi import bp as openapi_bp
from controllers.openapi._catalog import CATALOG_HEADER, catalog_for, iter_handlers
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.router import subject_router
from controllers.openapi.auth.spec import CatalogMeta, Effect, EndpointSpec, Kind, spec_of
from extensions.ext_application_services import ApplicationServices
from machinery.context import AccountRequestContext
from machinery.scope import UNRESTRICTED
from models.account import TenantAccountJoin, TenantAccountRole
from models.model import App, AppMode, AppModelConfig
from services.authorization_server.contracts import BearerVerifier, InvalidToken, VerifiedBearer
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
    call_op,
    call_route,
    grant_auth,
    make_account,
    make_app,
    make_auth,
    make_membership,
    make_tenant,
    mount_probe,
    persist,
    seen_workspace_scope,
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
    server = openapi_server(redis, switch=openapi)
    with knowledge_agent_world(sqlite_session_factory, redis, other_resources=[server]) as built:
        yield built


@pytest.fixture
def tokens(world: World) -> dict[str, str]:
    return issue_tokens(world)


@pytest.fixture
def app(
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
    built = create_flask_app_with_configs()
    built.config["TESTING"] = True
    built.register_blueprint(openapi_bp)
    mount_probe(built)
    return built


@pytest.mark.parametrize(
    ("scopes", "method", "status"),
    [
        ({"openapi:read"}, "GET", 200),
        ({"openapi:read"}, "POST", 403),
        ({"openapi:read"}, "DELETE", 403),
        ({"openapi:read", "openapi:write"}, "DELETE", 200),
        ({"openapi:write"}, "GET", 200),
    ],
)
def test_a_grant_runs_the_ops_its_scopes_allow(app: Flask, scopes: set[str], method: str, status: int) -> None:
    response = call_op(app, auth=grant_auth(scopes=scopes, tenant_ids=None), method=method)
    assert response.status_code == status
    if status == 403:
        assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]
        assert 'scope="openapi:write"' in response.headers["WWW-Authenticate"]


def test_a_read_only_grant_is_admitted_on_a_head_request(app: Flask) -> None:
    response = call_op(app, auth=grant_auth(scopes={"openapi:read"}, tenant_ids=None), method="HEAD")
    assert response.status_code == 200


def test_a_workspace_grant_is_refused_another_workspace_and_sees_only_its_own(app: Flask) -> None:
    auth = grant_auth(scopes={"openapi:read"}, tenant_ids={TENANT_ID})
    assert call_op(app, auth=auth, method="GET", workspace_id=OTHER_TENANT_ID).status_code == 403
    assert call_op(app, auth=auth, method="GET", workspace_id=TENANT_ID).status_code == 200
    assert seen_workspace_scope(app, auth=auth) == frozenset({TENANT_ID})


def test_a_grant_never_reaches_a_full_only_route_and_a_device_token_does(app: Flask) -> None:
    path = f"/openapi/v1/account/sessions/{SESSION_ID}"
    granted = call_route(
        app, auth=grant_auth(scopes={"openapi:read", "openapi:write"}, tenant_ids=None), method="DELETE", path=path
    )
    assert granted.status_code == 403
    assert "WWW-Authenticate" not in granted.headers  # CheckScope(FULL), not CheckGrant
    assert call_route(app, auth=make_auth(TokenType.OAUTH_ACCOUNT), method="DELETE", path=path).status_code == 404


def test_a_device_token_is_not_narrowed(app: Flask) -> None:
    assert seen_workspace_scope(app, auth=make_auth(TokenType.OAUTH_ACCOUNT)) is UNRESTRICTED


def test_a_grant_that_reaches_every_workspace_reaches_only_the_accounts_own(
    app: Flask, sqlite_session: Session
) -> None:
    """Reaching every workspace means every membership of the account, never a workspace it is not in."""
    persist(sqlite_session, make_membership())
    auth = grant_auth(scopes={"openapi:read"}, tenant_ids=None)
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
        (grant_auth(scopes={"openapi:read"}, tenant_ids={TENANT_ID}), {APP_IN_FIRST}),
        (grant_auth(scopes={"openapi:read"}, tenant_ids=None), {APP_IN_FIRST, APP_IN_SECOND}),
        (make_auth(TokenType.OAUTH_ACCOUNT), {APP_IN_FIRST, APP_IN_SECOND}),
    ],
    ids=["workspace_grant", "reach_all_grant", "device_token"],
)
def test_the_workspace_less_app_list_walks_only_the_workspaces_a_grant_reaches(
    member_of_two: Flask, auth: AuthContext, listed: set[str]
) -> None:
    response = call_route(member_of_two, auth=auth, method="GET", path="/openapi/v1/apps")
    assert response.status_code == 200
    body = response.get_json()
    assert {row["id"] for row in body["data"]} == listed
    assert body["total"] == len(listed)


# Read ops that can return a secret in usable form, so a grant needs write access to run them. Run details
# carry node inputs, process data and outputs, which can hold secret values; an MCP provider's masked URL
# keeps its credentials. A DSL export needs write access whether or not it asks for secrets: one permission per op.
SECRET_REVEALING_OPS: Final = frozenset(
    {
        "get.app_api_key",
        "export.console_app.dsl",
        "describe.run",
        "get.run.node",
        "get.run.event",
        "describe.run.form",
        "wait.job",
        "describe.mcp_provider",
    }
)
WORKFLOW_APP: Final = "00000000-0000-0000-0000-0000000000a2"
_RUN: Final = f"/openapi/v1/apps/{WORKFLOW_APP}/runs/00000000-0000-0000-0000-0000000000c1"


@dataclass(frozen=True)
class SecretRoute:
    path: str
    # What an admitted caller gets here: the handler's own answer, the same for every token kind.
    answered: HTTPStatus


SECRET_ROUTES: Final = {
    "api_keys": SecretRoute(f"/openapi/v1/apps/{APP_IN_FIRST}/api-keys", HTTPStatus.OK),
    "dsl": SecretRoute(f"/openapi/v1/apps/{APP_IN_FIRST}/dsl", HTTPStatus.OK),
    "dsl_with_secrets": SecretRoute(f"/openapi/v1/apps/{APP_IN_FIRST}/dsl?include_secret=true", HTTPStatus.OK),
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


def test_only_the_secret_revealing_read_ops_ask_a_grant_for_write_access() -> None:
    bare = Flask(__name__)
    bare.register_blueprint(openapi_bp)
    specs = {spec.catalog.op: spec for _rule, _verb, handler in iter_handlers(bare) if (spec := spec_of(handler))}
    raised = {op for op, spec in specs.items() if spec.grant_scope is not None}
    assert raised == SECRET_REVEALING_OPS
    assert {specs[op].catalog.effect_for("GET") for op in raised} == {Effect.READ}
    assert {specs[op].grant_scopes_for("GET") for op in raised} == {
        frozenset({Scope.OPENAPI_READ, Scope.OPENAPI_WRITE})
    }


LOWERED: Final = "/lowered"


def _lowered(*, ctx: Context) -> dict[str, bool]:
    return {"reached": ctx.grant_scopes is not None}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_a_declared_grant_scope_never_lowers_what_the_effect_needs(method: str) -> None:
    spec = EndpointSpec(
        requirements=(),
        catalog=CatalogMeta(op="test.lowered", kind=Kind.OBJECT, summary="lowered"),
        grant_scope=Scope.OPENAPI_READ,
    )
    assert Scope.OPENAPI_WRITE in spec.grant_scopes_for(method)


def test_a_read_only_grant_is_refused_a_write_op_that_declares_read(app: Flask) -> None:
    spec = EndpointSpec(
        requirements=(),
        catalog=CatalogMeta(op="test.lowered", kind=Kind.OBJECT, summary="lowered"),
        grant_scope=Scope.OPENAPI_READ,
    )
    app.add_url_rule(LOWERED, "lowered", subject_router.guard(spec)(_lowered), methods=["DELETE"])
    response = call_route(app, auth=grant_auth(scopes={"openapi:read"}, tenant_ids=None), method="DELETE", path=LOWERED)
    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]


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
    for module in ("app_api_keys", "app_dsl", "app_workflow", "jobs"):
        monkeypatch.setattr(f"controllers.openapi.{module}.application_services", lambda: account_application_services)
    return member_of_two


@pytest.mark.parametrize("route", sorted(SECRET_ROUTES))
def test_a_read_only_grant_is_asked_to_step_up_before_a_secret_is_revealed(secret_ops: Flask, route: str) -> None:
    auth = grant_auth(scopes={"openapi:read"}, tenant_ids=None)
    response = call_route(secret_ops, auth=auth, method="GET", path=SECRET_ROUTES[route].path)
    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]
    assert 'scope="openapi:write"' in response.headers["WWW-Authenticate"]


@pytest.mark.parametrize("route", sorted(SECRET_ROUTES))
def test_a_read_write_grant_is_admitted(secret_ops: Flask, route: str) -> None:
    auth = grant_auth(scopes={"openapi:read", "openapi:write"}, tenant_ids=None)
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


@pytest.mark.parametrize("route", sorted(SECRET_ROUTES))
def test_a_personal_access_token_reaches_secret_ops_as_before(
    secret_ops: Flask, personal_token: str, route: str
) -> None:
    response = secret_ops.test_client().get(SECRET_ROUTES[route].path, headers=bearer(personal_token))
    assert response.status_code == SECRET_ROUTES[route].answered


MCP_PATH: Final = "/openapi/v1/mcp"
LIST_TOOLS: Final = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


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


def test_a_signed_in_token_is_admitted_only_through_its_grant(app: Flask, tokens: dict[str, str]) -> None:
    headers = {**bearer(tokens["openapi_dfoa"]), CATALOG_HEADER: catalog_for(app)[1]}
    assert app.test_client().get(PROBE, headers=headers).status_code == 200
    assert app.test_client().delete(PROBE, headers=headers).status_code == 403


@pytest.mark.parametrize(("chosen", "status"), [(["openapi:read", "openapi:write"], 200), (["openapi:read"], 403)])
def test_consenting_to_write_is_what_lets_a_signed_in_token_write(
    app: Flask, world: World, chosen: list[str], status: int
) -> None:
    flow = authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL, scopes=chosen)
    token = exchange(world, flow)["access_token"]
    response = app.test_client().delete(PROBE, headers=bearer(token))
    assert response.status_code == status
    if status == 403:
        assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]


def test_a_signed_in_token_reaches_only_the_workspace_it_was_granted(app: Flask, world: World) -> None:
    token = exchange(world, authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL))["access_token"]
    assert app.test_client().get(f"{PROBE}/{world.tenant}", headers=bearer(token)).status_code == 200
    assert app.test_client().get(f"{PROBE}/{TENANT_ID}", headers=bearer(token)).status_code == 403


def test_a_signed_in_token_stops_on_every_route_while_its_server_is_off_and_a_device_token_does_not(
    app: Flask, tokens: dict[str, str], openapi: DeploymentSwitch
) -> None:
    headers = {CATALOG_HEADER: catalog_for(app)[1]}
    openapi.on = False
    assert app.test_client().get(PROBE, headers={**headers, **bearer(tokens["openapi_dfoa"])}).status_code == 401
    assert app.test_client().get(PROBE, headers={**headers, **bearer(tokens["device_dfoa"])}).status_code == 200


@pytest.mark.parametrize("token_of", ["knowledge_dfoa", "knowledge_dfok", "refresh_dfor"])
def test_a_knowledge_token_is_401_on_every_openapi_route(app: Flask, tokens: dict[str, str], token_of: str) -> None:
    assert app.test_client().get(PROBE, headers=bearer(tokens[token_of])).status_code == 401


@pytest.mark.parametrize("body", [INITIALIZE, CALL_READ_OP])
def test_the_mcp_endpoint_challenges_with_its_own_metadata(
    app: Flask, tokens: dict[str, str], body: dict[str, object]
) -> None:
    response = app.test_client().post("/openapi/v1/mcp", json=body, headers=bearer(tokens["knowledge_dfoa"]))
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith(
        'Bearer resource_metadata="https://dify.test/.well-known/oauth-protected-resource/openapi/v1/mcp", '
        'scope="openapi:read"'
    )


def test_grant_bound_scopes_are_every_route_scope_and_never_the_umbrella_or_a_grant_scope() -> None:
    assert Scope.FULL not in GRANT_BOUND_SCOPES
    assert GRANT_BOUND_SCOPES.isdisjoint({Scope.OPENAPI_READ, Scope.OPENAPI_WRITE, Scope.KNOWLEDGE_READ})
    assert grant_auth(scopes={"openapi:read", "openapi:write"}, tenant_ids=None).scopes == GRANT_BOUND_SCOPES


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
        "controllers.openapi.auth.grant_access.enforce_bearer_rate_limit", lambda _hash: seen.append("limit")
    )
    with patch(GRANT_ACCESS_SERVICES, return_value=verifying_with(_RecordingVerifier(seen))):
        assert app.test_client().get(PROBE, headers=bearer(token)).status_code == 401
    assert seen == steps
