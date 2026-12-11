"""One authorization server for several MCP servers: the ``resource`` parameter keeps them apart."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from models.oauth import OAuthGrant
from services.authorization_server.errors import AuthorizationServerError, InvalidAuthorizationRequestError, OAuthError
from tests.helpers.unit.knowledge_agent import (
    MCP_URL,
    URLS,
    DeploymentSwitch,
    World,
    authorize,
    code_form,
    console,
    decide,
    exchange,
    register,
    sign_in_request,
)
from tests.unit_tests.services.authorization_server.conftest import NOTES, NOTES_URL, NotesPolicy


def _describe(world: World, client_id: str, resource: str | None) -> tuple[str, tuple[str, ...]]:
    """The path of the server the consent page is for, and the scopes it shows."""
    page = world.authorization.describe(console(world), sign_in_request(client_id, resource=resource), urls=URLS)
    return page.resource.path, page.scopes


def _notes_code(world: World, client_id: str) -> dict[str, str]:
    flow = decide(world, client_id=client_id, resource=NOTES_URL)
    return {**code_form(flow), "resource": NOTES_URL}


def test_the_resource_parameter_picks_the_server_and_without_one_it_is_knowledge(world: World) -> None:
    client_id = register(world)
    knowledge = _describe(world, client_id, MCP_URL)
    assert knowledge == ("/openapi/v1/mcp/knowledge", ("knowledge:read",))
    assert _describe(world, client_id, NOTES_URL) == ("/mcp/notes", ("notes:read",))
    for absent in (None, ""):
        assert _describe(world, client_id, absent) == knowledge
    with pytest.raises(AuthorizationServerError) as refused:
        _describe(world, client_id, URLS.resource_url("/mcp/other"))
    assert (type(refused.value), refused.value.code) == (InvalidAuthorizationRequestError, "invalid_target")


def test_a_code_or_refresh_token_never_yields_a_token_of_another_resource(world: World) -> None:
    client_id = register(world)
    stolen = {**code_form(authorize(world, client_id=client_id, spaces=["kb-handbook"])), "resource": NOTES_URL}
    with pytest.raises(OAuthError) as refused:
        world.authorization.exchange_token(stolen, URLS)
    assert refused.value.code == "invalid_target"

    knowledge = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    form = _notes_code(world, client_id)
    # Without a resource parameter the code alone decides.
    del form["resource"]
    issued = world.authorization.exchange_token(form, URLS)
    assert issued.scope == "notes:read"
    # The same client now holds one connection to each server; neither replaced the other.
    with world.sessions() as session:
        live = session.scalars(select(OAuthGrant.resource).where(OAuthGrant.revoked_at.is_(None))).all()
    assert sorted(live) == ["/mcp/notes", "/openapi/v1/mcp/knowledge"]

    refresh = {"grant_type": "refresh_token", "refresh_token": knowledge.refresh_token, "client_id": client_id}
    with pytest.raises(OAuthError) as crossed:
        world.authorization.exchange_token({**refresh, "resource": NOTES_URL}, URLS)
    assert crossed.value.code == "invalid_target"
    assert world.authorization.exchange_token(refresh, URLS).access_token.startswith("dfoa_")


def test_the_server_document_covers_the_resources_that_are_on(
    world: World, notes: NotesPolicy, openapi: DeploymentSwitch
) -> None:
    server = world.authorization.server_metadata(URLS)
    assert server is not None
    assert server.scopes == ("knowledge:read", "openapi:read", "openapi:write", "notes:read", "notes:write")
    assert server.urls == URLS
    assert server.registration_enabled is True

    client_id = register(world)
    code = _notes_code(world, client_id)
    notes.switch.on = False
    openapi.on = False
    remaining = world.authorization.server_metadata(URLS)
    assert remaining is not None
    assert remaining.scopes == ("knowledge:read",)
    assert world.authorization.resource_metadata(NOTES.path, URLS) is None
    with pytest.raises(OAuthError):
        world.authorization.exchange_token(code, URLS)
    assert exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"])).access_token

    world.deployment.on = False
    assert world.authorization.server_metadata(URLS) is None
