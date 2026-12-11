"""An account's MCP connections across every server: listing them and ending one."""

from __future__ import annotations

import pytest

from services.authorization_server.errors import AuthorizationServerError
from tests.helpers.unit.knowledge_agent import OPENAPI_URL, World, authorize, exchange, http_status, register


def test_connections_list_every_server_and_only_the_owner_revokes(world: World) -> None:
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach="all"))
    listed = world.connections.list_connections(account_id=world.member)
    assert {(c.resource_name, c.tenant_id) for c in listed} == {("Dify Knowledge", world.tenant), ("Dify", None)}
    with pytest.raises(AuthorizationServerError) as refused:
        world.connections.revoke_connection(account_id=world.admin, grant_id=listed[0].grant_id)
    assert http_status(refused.value) == 404
    world.connections.revoke_connection(account_id=world.member, grant_id=listed[0].grant_id)
    assert len(world.connections.list_connections(account_id=world.member)) == 1
