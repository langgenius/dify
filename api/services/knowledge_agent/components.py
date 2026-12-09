"""The knowledge-agent components shared by both entry points: policy, tokens, clients, authorization server.

The MCP/OAuth facade (``KnowledgeAgentAccessService``) and the console's agent access use cases each
build these from one ``build_knowledge_agent_components`` call, then add only their own adapters.
"""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from services.authorization_server.authorization import AuthorizationServer
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import (
    AuthorizationRedis,
    AuthorizationServerSettings,
    ClientMetadataFetcher,
    Clock,
)
from services.authorization_server.tokens import GrantStore
from services.knowledge_agent.contracts import KnowledgeAgentSpacePort
from services.knowledge_agent.oauth import DCR_CLIENT_ID_PREFIX
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE, KnowledgeAgentResourcePolicy


@dataclass(frozen=True, slots=True)
class KnowledgeAgentComponents:
    policy: KnowledgeAgentAccessPolicy
    tokens: GrantStore
    clients: ClientRegistry
    authorization: AuthorizationServer


def build_knowledge_agent_components(
    *,
    settings: AuthorizationServerSettings,
    session_maker: sessionmaker[Session],
    redis_client: AuthorizationRedis,
    spaces: KnowledgeAgentSpacePort,
    fetch_client_metadata: ClientMetadataFetcher | None,
    enabled: Callable[[], bool],
    clock: Clock,
) -> KnowledgeAgentComponents:
    """Build the shared components over one policy and one token store.

    Postcondition: the authorization server uses the returned registry, token store and policy, so a
    connection revoked through one entry point is revoked for the other. Builds no connections.
    """
    policy = KnowledgeAgentAccessPolicy(session_maker=session_maker, spaces=spaces, enabled=enabled)
    tokens = GrantStore(spec=KNOWLEDGE_RESOURCE, settings=settings, redis_client=redis_client, clock=clock)
    clients = ClientRegistry(
        settings=settings,
        session_maker=session_maker,
        redis_client=redis_client,
        fetch_client_metadata=fetch_client_metadata,
        client_id_prefix=DCR_CLIENT_ID_PREFIX,
        clock=clock,
    )
    return KnowledgeAgentComponents(
        policy=policy,
        tokens=tokens,
        clients=clients,
        authorization=AuthorizationServer(
            spec=KNOWLEDGE_RESOURCE,
            policy=KnowledgeAgentResourcePolicy(policy),
            session_maker=session_maker,
            redis_client=redis_client,
            clients=clients,
            tokens=tokens,
            clock=clock,
        ),
    )
