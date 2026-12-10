"""One authorization server for several MCP servers: the ``resource`` parameter keeps them apart."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TypedDict, override
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.oauth import OAuthGrant
from services.authorization_server.contracts import AccessError, utcnow
from services.authorization_server.oauth import OAuthError
from services.authorization_server.profile import ResourcePolicy, ResourceSpec
from services.authorization_server.registry import ProtectedResource
from services.authorization_server.tokens import GrantStore
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    MCP_URL,
    SETTINGS,
    URLS,
    DeploymentSwitch,
    FakeRedis,
    World,
    authorize,
    code_form,
    exchange,
    knowledge_agent_world,
    pkce,
    register,
)

NOTES = ResourceSpec(
    path="/mcp/notes",
    name="Notes",
    scopes=("notes:read", "notes:write"),
    default_scope="notes:read",
    access_token_prefix="dfon_",
    refresh_token_prefix="dfonr_",
    token_row_client_id="notes",
    audit_grant_created="notes.created",
    audit_grant_revoked="notes.revoked",
)
NOTES_URL = URLS.resource_url(NOTES.path)


class NotesPolicy(ResourcePolicy):
    def __init__(self) -> None:
        self.switch = DeploymentSwitch()

    @override
    def enabled(self) -> bool:
        return self.switch.on

    @override
    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[str, object]:
        return {}

    @override
    def check_consent(self, *, account_id: str, tenant_id: str, body: Mapping[str, object]) -> JsonValue:
        return None

    @override
    def on_grant_created(self, session: Session, grant: OAuthGrant, limits: JsonValue) -> None:
        return None


@pytest.fixture
def notes() -> NotesPolicy:
    return NotesPolicy()


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session], notes: NotesPolicy) -> Iterator[World]:
    redis = FakeRedis()
    entry = ProtectedResource(
        spec=NOTES,
        policy=notes,
        tokens=GrantStore(spec=NOTES, settings=SETTINGS, redis_client=redis, clock=utcnow),
    )
    with knowledge_agent_world(sqlite_session_factory, redis, other_resources=[entry]) as built:
        yield built


def _request(client_id: str, resource: str | None) -> tuple[dict[str, object], str]:
    verifier, challenge = pkce()
    params: dict[str, object] = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": resource,
    }
    return params, verifier


class ConsentView(TypedDict):
    resource: dict[str, str]
    scopes: list[str]


def _describe(world: World, client_id: str, resource: str | None) -> ConsentView:
    params, _ = _request(client_id, resource)
    described = world.authorization.describe(account_id=world.member, tenant_id=world.tenant, params=params, urls=URLS)
    return {"resource": described["resource"], "scopes": described["scopes"]}


def _notes_code(world: World, client_id: str) -> dict[str, str]:
    params, verifier = _request(client_id, NOTES_URL)
    decided = world.authorization.decide(
        account_id=world.member, tenant_id=world.tenant, body={**params, "approve": True}, urls=URLS
    )
    code = parse_qs(urlsplit(decided["redirect_to"]).query)["code"][0]
    return {**code_form({"code": code, "verifier": verifier, "client_id": client_id}), "resource": NOTES_URL}


def test_the_resource_parameter_picks_the_server_and_is_required_when_there_are_several(world: World) -> None:
    client_id = register(world)
    knowledge = _describe(world, client_id, MCP_URL)
    assert (knowledge["resource"]["path"], knowledge["scopes"]) == ("/mcp/knowledge", ["knowledge:read"])
    described = _describe(world, client_id, NOTES_URL)
    assert (described["resource"], described["scopes"]) == ({"path": "/mcp/notes", "name": "Notes"}, ["notes:read"])
    for resource in (None, "", URLS.resource_url("/mcp/other")):
        with pytest.raises(AccessError) as refused:
            _describe(world, client_id, resource)
        assert (refused.value.status, refused.value.code) == (422, "invalid_target")


def test_a_code_or_refresh_token_never_yields_a_token_of_another_resource(world: World) -> None:
    client_id = register(world)
    stolen = {**code_form(authorize(world, client_id=client_id, spaces=["kb-handbook"])), "resource": NOTES_URL}
    with pytest.raises(OAuthError) as refused:
        world.authorization.exchange_token(stolen, URLS)
    assert refused.value.error == "invalid_target"

    knowledge = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    form = _notes_code(world, client_id)
    # Without a resource parameter the code alone decides.
    del form["resource"]
    issued = world.authorization.exchange_token(form, URLS)
    assert issued["access_token"].startswith("dfon_")
    assert issued["scope"] == "notes:read"
    # The same client now holds one connection to each server; neither replaced the other.
    with world.sessions() as session:
        live = session.scalars(select(OAuthGrant.resource).where(OAuthGrant.revoked_at.is_(None))).all()
    assert sorted(live) == ["/mcp/knowledge", "/mcp/notes"]

    refresh = {"grant_type": "refresh_token", "refresh_token": knowledge["refresh_token"], "client_id": client_id}
    with pytest.raises(OAuthError) as crossed:
        world.authorization.exchange_token({**refresh, "resource": NOTES_URL}, URLS)
    assert crossed.value.error == "invalid_target"
    assert world.authorization.exchange_token(refresh, URLS)["access_token"].startswith("dfok_")


def test_the_server_document_covers_the_resources_that_are_on(world: World, notes: NotesPolicy) -> None:
    server = world.authorization.server_metadata(URLS)
    assert server is not None
    assert server["scopes_supported"] == ["knowledge:read", "notes:read", "notes:write"]
    assert server["token_endpoint"] == "https://dify.test/mcp/knowledge/oauth/token"
    assert server["registration_endpoint"] == "https://dify.test/mcp/knowledge/oauth/register"
    assert server["revocation_endpoint"] == "https://dify.test/mcp/knowledge/oauth/revoke"

    client_id = register(world)
    code = _notes_code(world, client_id)
    notes.switch.on = False
    remaining = world.authorization.server_metadata(URLS)
    assert remaining is not None
    assert remaining["scopes_supported"] == ["knowledge:read"]
    assert world.authorization.resource_metadata(NOTES.path, URLS) is None
    with pytest.raises(OAuthError):
        world.authorization.exchange_token(code, URLS)
    assert exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))["access_token"]

    world.deployment.on = False
    assert world.authorization.server_metadata(URLS) is None
