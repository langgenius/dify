from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy import select

from models.oauth import OAuthGrant
from services.authorization_server.errors import AuthorizationServerError, InvalidAuthorizationRequestError, OAuthError
from services.authorization_server.registry import ResourceRegistry
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from tests.helpers.unit.knowledge_agent import (
    LEGACY_MCP_URL,
    MCP_URL,
    URLS,
    World,
    authorize,
    code_form,
    console,
    exchange,
    register,
)
from tests.unit_tests.services.authorization_server.conftest import NOTES, NOTES_URL


def test_a_grant_saved_under_the_old_path_is_the_knowledge_server(world: World) -> None:
    client_id = register(world)
    issued = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    with world.sessions.begin() as session:
        session.scalars(select(OAuthGrant)).one().resource = "/mcp/knowledge"
    assert isinstance(world.authentication.authenticate(issued.access_token), KnowledgeAgentPrincipal)
    listed = world.agent_connections.list_mine(console(world), urls=URLS)
    assert len(listed.grants) == 1
    rotated = world.authorization.exchange_token(
        {"grant_type": "refresh_token", "refresh_token": issued.refresh_token, "client_id": client_id}, URLS
    )
    assert rotated.refresh_token.startswith("dfor_")


@pytest.mark.parametrize(
    ("resource", "scope", "expected_path"),
    [
        (NOTES_URL, None, "/mcp/notes"),
        (LEGACY_MCP_URL, None, "/openapi/v1/mcp/knowledge"),
        (MCP_URL, "notes:read", "/openapi/v1/mcp/knowledge"),
        (None, "notes:write", "/mcp/notes"),
        (None, None, "/openapi/v1/mcp/knowledge"),
        (None, "offline_access", "/openapi/v1/mcp/knowledge"),
    ],
)
def test_the_server_is_found_by_resource_then_scope_then_knowledge(
    world: World, resource: str | None, scope: str | None, expected_path: str
) -> None:
    assert world.registry.requested(resource=resource, scope=scope, urls=URLS).spec.path == expected_path


@pytest.mark.parametrize(
    ("resource", "scope", "code"),
    [("https://dify.test/mcp/nothing", None, "invalid_target"), (None, "knowledge:read notes:read", "invalid_scope")],
)
def test_a_request_for_no_server_or_two_servers_is_refused(
    world: World, resource: str | None, scope: str | None, code: str
) -> None:
    with pytest.raises(AuthorizationServerError) as refused:
        world.registry.requested(resource=resource, scope=scope, urls=URLS)
    assert (type(refused.value), refused.value.code) == (InvalidAuthorizationRequestError, code)


def test_a_client_that_signed_in_with_the_alias_url_redeems_and_refreshes_with_it(world: World) -> None:
    client_id = register(world)
    flow = authorize(world, client_id=client_id, spaces=["kb-handbook"], resource=LEGACY_MCP_URL)
    issued = world.authorization.exchange_token(code_form(flow), URLS)
    refreshed = world.authorization.exchange_token(
        {
            "grant_type": "refresh_token",
            "refresh_token": issued.refresh_token,
            "client_id": client_id,
            "resource": LEGACY_MCP_URL,
        },
        URLS,
    )
    assert refreshed.access_token.startswith("dfoa_")
    with pytest.raises(OAuthError) as crossed:
        world.authorization.exchange_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refreshed.refresh_token,
                "client_id": client_id,
                "resource": NOTES_URL,
            },
            URLS,
        )
    assert crossed.value.code == "invalid_target"


def test_two_servers_may_not_claim_the_same_path(world: World) -> None:
    knowledge = world.registry.requested(resource=MCP_URL, scope=None, urls=URLS)
    squatter = replace(knowledge, spec=replace(NOTES, aliases=knowledge.spec.aliases))
    with pytest.raises(ValueError, match=knowledge.spec.aliases[0]):
        ResourceRegistry([knowledge, squatter], default=knowledge)
