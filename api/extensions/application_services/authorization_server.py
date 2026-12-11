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
from repositories.oauth_token_repository import SQLAlchemyOAuthTokenLookup
from services.authorization_server.adapters import fetch_client_metadata
from services.authorization_server.authorization import AuthorizationServer
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.connections import Connections
from services.authorization_server.contracts import (
    AuthorizationServerSettings,
    AuthorizationUrlSettings,
    BearerVerifier,
    ConnectionDirectory,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry
from services.authorization_server.tokens import GrantStore
from services.authorization_server.verify import TokenVerifier
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE, KnowledgeAgentResourcePolicy
from services.openapi_resource.profile import OPENAPI_RESOURCE, OpenApiResourcePolicy


@dataclass(frozen=True, slots=True)
class AuthorizationServerServices:
    server: AuthorizationServer
    verifier: BearerVerifier
    connections: ConnectionDirectory
    resources: ResourceRegistry
    urls: AuthorizationUrlSettings


def authorization_server_settings() -> AuthorizationServerSettings:
    """The authorization server's settings from this deployment's configuration."""
    return AuthorizationServerSettings(
        refresh_token_ttl=timedelta(days=dify_config.OAUTH_REFRESH_TOKEN_IDLE_DAYS),
        client_registration_enabled=dify_config.OAUTH_DYNAMIC_CLIENT_REGISTRATION_ENABLED,
        client_metadata_hosts=dify_config.OAUTH_CLIENT_METADATA_ALLOWED_HOSTS,
        client_registrations_per_ip_per_hour=dify_config.OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_IP_PER_HOUR,
        client_registrations_per_hour=dify_config.OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_HOUR,
    )


def authorization_url_settings() -> AuthorizationUrlSettings:
    """The deployment's configured public bases."""
    return AuthorizationUrlSettings(
        service_api_url=dify_config.SERVICE_API_URL, console_web_url=dify_config.CONSOLE_WEB_URL
    )


def build_authorization_server_services(
    *,
    database_client: sessionmaker[Session],
    redis: RedisClientWrapper,
    knowledge_policy: KnowledgeAgentAccessPolicy,
) -> AuthorizationServerServices:
    settings = authorization_server_settings()
    knowledge = ProtectedResource(
        spec=KNOWLEDGE_RESOURCE,
        policy=KnowledgeAgentResourcePolicy(policy=knowledge_policy, session_maker=database_client),
        tokens=GrantStore(spec=KNOWLEDGE_RESOURCE, settings=settings, redis_client=redis, clock=utc_now),
    )
    openapi = ProtectedResource(
        spec=OPENAPI_RESOURCE,
        policy=OpenApiResourcePolicy(
            enabled=lambda: bool(
                dify_config.OPENAPI_ENABLED and dify_config.ENABLE_OAUTH_BEARER and dify_config.OPENAPI_MCP_ENABLED
            )
        ),
        tokens=GrantStore(spec=OPENAPI_RESOURCE, settings=settings, redis_client=redis, clock=utc_now),
    )
    resources = ResourceRegistry([knowledge, openapi], default=knowledge)
    return AuthorizationServerServices(
        server=AuthorizationServer(
            settings=settings,
            resources=resources,
            session_maker=database_client,
            redis_client=redis,
            clients=ClientRegistry(
                settings=settings,
                session_maker=database_client,
                redis_client=redis,
                fetch_client_metadata=fetch_client_metadata,
                clock=utc_now,
            ),
            clock=utc_now,
        ),
        # A token with no grant works only on openapi.
        verifier=TokenVerifier(
            lookup=SQLAlchemyOAuthTokenLookup(session_maker=database_client, redis_client=redis),
            resources=resources,
            ungranted_path=OPENAPI_RESOURCE.path,
        ),
        connections=Connections(resources=resources, session_maker=database_client),
        resources=resources,
        urls=authorization_url_settings(),
    )
