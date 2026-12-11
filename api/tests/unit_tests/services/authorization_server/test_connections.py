"""An account's MCP connections across every server: listing them and ending one."""

from __future__ import annotations

import pytest

from services.authorization_server.contracts import AuthorizationUrlSettings, Reach
from services.authorization_server.errors import AuthorizationServerError, ConnectionNotFoundError
from services.authorization_server.oauth import MAX_SIGN_INS_PER_SERVER
from services.openapi_resource.profile import OPENAPI_RESOURCE
from services.openapi_resource.server import OpenApiMcpDirectory
from tests.helpers.unit.knowledge_agent import OPENAPI_URL, World, authorize, exchange, register


def test_connections_list_every_server_and_only_the_owner_revokes(world: World) -> None:
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach=Reach.ALL))
    listed = world.connections.list_connections(account_id=world.member)
    assert {(c.resource_name, c.tenant_id) for c in listed} == {("Dify Knowledge", world.tenant), ("Dify", None)}
    with pytest.raises(AuthorizationServerError) as refused:
        world.connections.revoke_connection(account_id=world.admin, grant_id=listed[0].grant_id)
    assert type(refused.value) is ConnectionNotFoundError
    world.connections.revoke_connection(account_id=world.member, grant_id=listed[0].grant_id)
    assert len(world.connections.list_connections(account_id=world.member)) == 1


def _openapi_directory(world: World) -> OpenApiMcpDirectory:
    server = world.registry.by_path(OPENAPI_RESOURCE.path)
    assert server is not None
    return OpenApiMcpDirectory(
        policy=server.policy,
        urls=AuthorizationUrlSettings(service_api_url="https://api.dify.test", console_web_url=""),
        connections=world.connections,
    )


def test_the_openapi_directory_lists_and_disconnects_only_its_own_sign_ins(world: World) -> None:
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    directory = _openapi_directory(world)
    knowledge = next(
        c for c in world.connections.list_connections(account_id=world.member) if c.resource_name == "Dify Knowledge"
    )

    found = directory.connections(account_id=world.member)
    assert [c.resource_path for c in found.connections] == [OPENAPI_RESOURCE.path]
    assert found.limit == MAX_SIGN_INS_PER_SERVER
    with pytest.raises(ConnectionNotFoundError):
        directory.disconnect(account_id=world.member, grant_id=knowledge.grant_id)
    with pytest.raises(ConnectionNotFoundError):
        directory.disconnect(account_id=world.admin, grant_id=found.connections[0].grant_id)

    directory.disconnect(account_id=world.member, grant_id=found.connections[0].grant_id)
    assert directory.connections(account_id=world.member).connections == ()
    assert len(world.connections.list_connections(account_id=world.member)) == 1
