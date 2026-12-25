"""Compose the OAuth authorization server shared by this deployment's MCP servers.

This is where an MCP server is registered: the registry below lists every one that offers OAuth
sign-in, and the server, the bearer check and the connection directory all share it.
"""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.ext_redis import RedisClientWrapper
from libs.datetime_utils import utc_now
from repositories.knowledge_agent.connection_repository import SQLAlchemyKnowledgeAgentConnectionRepository
from repositories.oauth.access_token_repository import SQLAlchemyOAuthAccessTokenRepository
from repositories.oauth.client_repository import SQLAlchemyOAuthClientRepository
from repositories.oauth.grant_repository import SQLAlchemyGrantRepository
from repositories.oauth.inner_token_repository import SQLAlchemyInnerOAuthTokenRepository
from services.authorization_server.adapters import (
    RedisAuthorizationCodeStore,
    RedisRegistrationRateLimit,
    fetch_client_metadata,
)
from services.authorization_server.authorization import AuthorizationServer
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.connections import Connections, PersonalTokenIssuer
from services.authorization_server.contracts import (
    AuthorizationServerSettings,
    AuthorizationUrlSettings,
    BearerVerifier,
    ConnectionDirectory,
    GrantIssuer,
)
from services.authorization_server.inner_token_service import InnerOAuthTokenService
from services.authorization_server.ports import WorkspaceNames
from services.authorization_server.registry import ProtectedResource, ResourceRegistry
from services.authorization_server.verify import TokenVerifier
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_ORIGINAL_PATH, KNOWLEDGE_RESOURCE, KnowledgeAgentResourcePolicy
from services.openapi_resource.profile import OPENAPI_RESOURCE, OpenApiResourcePolicy


@dataclass(frozen=True, slots=True)
class AuthorizationServerServices:
    server: AuthorizationServer
    verifier: BearerVerifier
    connections: ConnectionDirectory
    # Mints the Console's personal tokens for the knowledge server.
    knowledge_tokens: GrantIssuer
    urls: AuthorizationUrlSettings
    openapi: ProtectedResource
    inner_tokens: InnerOAuthTokenService


def authorization_server_settings() -> AuthorizationServerSettings:
    return AuthorizationServerSettings(
        refresh_token_ttl=timedelta(days=dify_config.OAUTH_REFRESH_TOKEN_IDLE_DAYS),
        client_registration_enabled=dify_config.OAUTH_DYNAMIC_CLIENT_REGISTRATION_ENABLED,
        client_metadata_hosts=dify_config.OAUTH_CLIENT_METADATA_ALLOWED_HOSTS,
        client_registrations_per_ip_per_hour=dify_config.OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_IP_PER_HOUR,
        client_registrations_per_hour=dify_config.OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_HOUR,
    )


def authorization_url_settings() -> AuthorizationUrlSettings:
    return AuthorizationUrlSettings(
        service_api_url=dify_config.SERVICE_API_URL, console_web_url=dify_config.CONSOLE_WEB_URL
    )


def build_authorization_server_services(
    *,
    database_client: sessionmaker[Session],
    redis: RedisClientWrapper,
    knowledge_policy: KnowledgeAgentAccessPolicy,
    workspaces: WorkspaceNames,
) -> AuthorizationServerServices:
    settings = authorization_server_settings()
    knowledge = ProtectedResource(
        spec=KNOWLEDGE_RESOURCE,
        policy=KnowledgeAgentResourcePolicy(
            policy=knowledge_policy,
            connections=SQLAlchemyKnowledgeAgentConnectionRepository(session_factory=database_client),
        ),
    )
    openapi = ProtectedResource(
        spec=OPENAPI_RESOURCE,
        policy=OpenApiResourcePolicy(
            enabled=lambda: bool(
                dify_config.OPENAPI_ENABLED and dify_config.ENABLE_OAUTH_BEARER and dify_config.OPENAPI_MCP_ENABLED
            )
        ),
    )
    resources = ResourceRegistry([knowledge, openapi], default=knowledge, root_path=KNOWLEDGE_ORIGINAL_PATH)
    urls = authorization_url_settings()
    grants = SQLAlchemyGrantRepository(session_factory=database_client, redis_client=redis, clock=utc_now)
    connections = Connections(resources=resources, grants=grants, clock=utc_now)
    return AuthorizationServerServices(
        server=AuthorizationServer(
            settings=settings,
            resources=resources,
            grants=grants,
            codes=RedisAuthorizationCodeStore(redis),
            clients=ClientRegistry(
                settings=settings,
                clients=SQLAlchemyOAuthClientRepository(session_factory=database_client),
                rate_limit=RedisRegistrationRateLimit(redis),
                fetch_client_metadata=fetch_client_metadata,
                clock=utc_now,
            ),
            workspaces=workspaces,
            clock=utc_now,
        ),
        # A token with no grant works only on openapi.
        verifier=TokenVerifier(
            lookup=SQLAlchemyOAuthAccessTokenRepository(session_factory=database_client, redis_client=redis),
            resources=resources,
            ungranted_path=OPENAPI_RESOURCE.path,
        ),
        connections=connections,
        knowledge_tokens=PersonalTokenIssuer(resource=knowledge, grants=grants),
        urls=urls,
        openapi=openapi,
        inner_tokens=InnerOAuthTokenService(
            repository=SQLAlchemyInnerOAuthTokenRepository(session_factory=database_client, clock=utc_now),
        ),
    )
