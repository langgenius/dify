"""An account's MCP connections to each server: listing them and ending one."""

from __future__ import annotations

import pytest

from services.authorization_server.contracts import Reach
from services.authorization_server.errors import AuthorizationServerError, ConnectionNotFoundError
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from services.openapi_resource.profile import OPENAPI_RESOURCE
from tests.helpers.unit.knowledge_agent import OPENAPI_URL, World, authorize, exchange, register


def test_connections_list_every_server_and_only_the_owner_revokes(world: World) -> None:
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach=Reach.ALL))
    (knowledge,) = world.connections.list_connections(account_id=world.member, resource_path=KNOWLEDGE_RESOURCE.path)
    (openapi,) = world.connections.list_connections(account_id=world.member, resource_path=OPENAPI_RESOURCE.path)
    assert (knowledge.resource_name, knowledge.tenant_id) == ("Dify Knowledge", world.tenant)
    assert (openapi.resource_name, openapi.tenant_id) == ("Dify", None)
    with pytest.raises(AuthorizationServerError) as refused:
        world.connections.revoke_connection(
            account_id=world.admin, grant_id=knowledge.grant_id, resource_path=KNOWLEDGE_RESOURCE.path
        )
    assert type(refused.value) is ConnectionNotFoundError
    with pytest.raises(ConnectionNotFoundError):
        world.connections.revoke_connection(
            account_id=world.member, grant_id=knowledge.grant_id, resource_path=OPENAPI_RESOURCE.path
        )
    world.connections.revoke_connection(
        account_id=world.member, grant_id=knowledge.grant_id, resource_path=KNOWLEDGE_RESOURCE.path
    )
    assert world.connections.list_connections(account_id=world.member, resource_path=KNOWLEDGE_RESOURCE.path) == ()


def test_newer_sign_ins_on_another_server_never_hide_an_openapi_one(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each server's listing is capped on its own grants, so other servers' newer grants cannot push it out."""
    monkeypatch.setattr("repositories.oauth.grant_repository._LISTED_AT_MOST", 1)
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))

    (signed_in,) = world.connections.list_connections(account_id=world.member, resource_path=OPENAPI_RESOURCE.path)
    assert signed_in.resource_path == OPENAPI_RESOURCE.path
