"""Compose the knowledge MCP server for personal agents and its console connections."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.application_services.authorization_server import AuthorizationServerServices
from services.authorization_server.connections import PersonalTokenIssuer
from services.authorization_server.contracts import utcnow
from services.knowledge_agent.access_service import KnowledgeAgentAccessService
from services.knowledge_agent.grants import KnowledgeAgentGrantConsole
from services.knowledge_agent.mcp_server import KnowledgeAgentMcpServer
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from services.knowledge_agent.spaces import SQLKnowledgeAgentSpacePort
from services.knowledge_fs.agent_access.adapters import KnowledgeAgentConnections
from services.knowledge_fs.agent_access.contracts import AgentConnections
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from services.knowledge_fs.tidy.application import TidyService


@dataclass(frozen=True, slots=True)
class KnowledgeAgentServices:
    policy: KnowledgeAgentAccessPolicy
    access: KnowledgeAgentAccessService
    connections: AgentConnections
    # Takes the request's own host, the console URL's stand-in when none is configured.
    create_mcp_server: Callable[[str], KnowledgeAgentMcpServer]


def build_knowledge_agent_policy(*, database_client: sessionmaker[Session]) -> KnowledgeAgentAccessPolicy:
    """The access rules over this deployment's switches and the workspace's knowledge bases.

    Agent access is offered while its own switch and Agent Knowledge Base itself are on.
    """
    return KnowledgeAgentAccessPolicy(
        session_maker=database_client,
        spaces=SQLKnowledgeAgentSpacePort(database_client),
        enabled=lambda: bool(dify_config.KNOWLEDGE_AGENT_ACCESS_ENABLED) and get_knowledge_fs_features().enabled,
    )


def build_knowledge_agent_services(
    *,
    database_client: sessionmaker[Session],
    policy: KnowledgeAgentAccessPolicy,
    authorization_server: AuthorizationServerServices,
    document_detail: DocumentDetailService,
    documents: DocumentsService,
    tidy: TidyService,
) -> KnowledgeAgentServices:
    """The KnowledgeFS runtime is resolved per request, so a deployment without it starts normally."""
    access = KnowledgeAgentAccessService(
        session_maker=database_client, verifier=authorization_server.verifier, policy=policy
    )

    def create_mcp_server(request_root: str) -> KnowledgeAgentMcpServer:
        runtime = get_knowledge_fs_runtime(database_client)
        return KnowledgeAgentMcpServer(
            facade=runtime.facade,
            document_detail=document_detail,
            documents=documents,
            tidy=tidy,
            spaces=access,
            names=runtime.product,
            console_url=authorization_server.urls.console_web_url or request_root,
        )

    return KnowledgeAgentServices(
        policy=policy,
        access=access,
        connections=KnowledgeAgentConnections(
            grants=KnowledgeAgentGrantConsole(
                session_maker=database_client,
                issuer=PersonalTokenIssuer(
                    resource=authorization_server.resources.served(KNOWLEDGE_RESOURCE.path),
                    session_maker=database_client,
                ),
                connections=authorization_server.connections,
                policy=policy,
                clock=utcnow,
            )
        ),
        create_mcp_server=create_mcp_server,
    )
