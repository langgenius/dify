"""The knowledge-agent components shared by both entry points: policy, tokens, clients, authorization server.

The MCP/OAuth facade (``KnowledgeAgentAccessService``) and the console's agent access use cases each
build these from one ``build_knowledge_agent_components`` call, then add only their own adapters.
"""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from services.knowledge_agent.authorization import KnowledgeAgentAuthorizationServer
from services.knowledge_agent.clients import KnowledgeAgentClientRegistry
from services.knowledge_agent.contracts import (
    ClientMetadataFetcher,
    Clock,
    KnowledgeAgentRedis,
    KnowledgeAgentSpacePort,
)
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.tokens import KnowledgeAgentTokenStore


@dataclass(frozen=True, slots=True)
class KnowledgeAgentComponents:
    policy: KnowledgeAgentAccessPolicy
    tokens: KnowledgeAgentTokenStore
    clients: KnowledgeAgentClientRegistry
    authorization: KnowledgeAgentAuthorizationServer


def build_knowledge_agent_components(
    *,
    session_maker: sessionmaker[Session],
    redis_client: KnowledgeAgentRedis,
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
    tokens = KnowledgeAgentTokenStore(redis_client=redis_client, clock=clock)
    clients = KnowledgeAgentClientRegistry(
        session_maker=session_maker,
        redis_client=redis_client,
        fetch_client_metadata=fetch_client_metadata,
        clock=clock,
    )
    return KnowledgeAgentComponents(
        policy=policy,
        tokens=tokens,
        clients=clients,
        authorization=KnowledgeAgentAuthorizationServer(
            session_maker=session_maker,
            redis_client=redis_client,
            clients=clients,
            tokens=tokens,
            policy=policy,
            clock=clock,
        ),
    )
