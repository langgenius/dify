"""Compose the knowledge MCP server for personal agents and its console connections."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.application_services.authorization_server import AuthorizationServerServices
from libs.datetime_utils import utc_now
from repositories.knowledge_agent.connection_repository import SQLAlchemyKnowledgeAgentConnectionRepository
from repositories.knowledge_agent.space_access_repository import SQLAlchemyKnowledgeAgentSpaceAccess
from services.authorization_server.connections import PersonalTokenIssuer
from services.knowledge_agent.authentication import KnowledgeAgentBearerAuthentication
from services.knowledge_agent.connections import KnowledgeAgentConnectionService
from services.knowledge_agent.contracts import AccountNames, MemberRoles
from services.knowledge_agent.mcp_server import KnowledgeAgentMcpServer
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from services.knowledge_fs.tidy.application import TidyService


@dataclass(frozen=True, slots=True)
class KnowledgeAgentServices:
    policy: KnowledgeAgentAccessPolicy
    authentication: KnowledgeAgentBearerAuthentication
    connections: KnowledgeAgentConnectionService
    # Takes the request's own host, the console URL's stand-in when none is configured.
    create_mcp_server: Callable[[str], KnowledgeAgentMcpServer]


def build_knowledge_agent_connections(
    *, database_client: sessionmaker[Session]
) -> SQLAlchemyKnowledgeAgentConnectionRepository:
    """Knowledge connections and the workspace switch, shared by the policy, the resource and the services."""
    return SQLAlchemyKnowledgeAgentConnectionRepository(session_factory=database_client, resource=KNOWLEDGE_RESOURCE)


def build_knowledge_agent_policy(
    *, database_client: sessionmaker[Session], connections: SQLAlchemyKnowledgeAgentConnectionRepository
) -> KnowledgeAgentAccessPolicy:
    """The access rules over this deployment's switches and the workspace's knowledge bases.

    Agent access is offered while its own switch and Agent Knowledge Base itself are on.
    """
    return KnowledgeAgentAccessPolicy(
        spaces=SQLAlchemyKnowledgeAgentSpaceAccess(
            session_factory=database_client, rbac=DifyKnowledgeFSProductRBACPort()
        ),
        switch=connections,
        enabled=lambda: bool(dify_config.KNOWLEDGE_AGENT_ACCESS_ENABLED) and get_knowledge_fs_features().enabled,
    )


def build_knowledge_agent_services(
    *,
    database_client: sessionmaker[Session],
    policy: KnowledgeAgentAccessPolicy,
    connections: SQLAlchemyKnowledgeAgentConnectionRepository,
    accounts: AccountNames,
    roles: MemberRoles,
    authorization_server: AuthorizationServerServices,
    document_detail: DocumentDetailService,
    documents: DocumentsService,
    tidy: TidyService,
) -> KnowledgeAgentServices:
    """The KnowledgeFS runtime is resolved per request, so a deployment without it starts normally."""

    def create_mcp_server(request_root: str) -> KnowledgeAgentMcpServer:
        runtime = get_knowledge_fs_runtime(database_client)
        return KnowledgeAgentMcpServer(
            facade=runtime.facade,
            document_detail=document_detail,
            documents=documents,
            tidy=tidy,
            spaces=policy,
            names=runtime.product,
            console_url=authorization_server.urls.console_web_url or request_root,
        )

    return KnowledgeAgentServices(
        policy=policy,
        authentication=KnowledgeAgentBearerAuthentication(
            verifier=authorization_server.verifier, connections=connections, clock=utc_now
        ),
        connections=KnowledgeAgentConnectionService(
            issuer=PersonalTokenIssuer(
                resource=authorization_server.resources.served(KNOWLEDGE_RESOURCE.path),
                grants=authorization_server.grants,
            ),
            directory=authorization_server.connections,
            connections=connections,
            switch=connections,
            accounts=accounts,
            roles=roles,
            policy=policy,
            clock=utc_now,
        ),
        create_mcp_server=create_mcp_server,
    )
