from __future__ import annotations

from sqlalchemy import select

from models.oauth import OAuthGrant
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from tests.helpers.unit.knowledge_agent import URLS, World, authorize, exchange, register


def test_a_grant_saved_under_the_old_path_is_the_knowledge_server(world: World) -> None:
    client_id = register(world)
    issued = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    with world.sessions.begin() as session:
        session.scalars(select(OAuthGrant)).one().resource = "/mcp/knowledge"
    assert isinstance(world.service.authenticate(issued["access_token"]), KnowledgeAgentPrincipal)
    listed = world.grants.list_mine(account_id=world.member, tenant_id=world.tenant, urls=URLS)
    assert len(listed["grants"]) == 1
    rotated = world.authorization.exchange_token(
        {"grant_type": "refresh_token", "refresh_token": issued["refresh_token"], "client_id": client_id}, URLS
    )
    assert rotated["refresh_token"].startswith("dfor_")
