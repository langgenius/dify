"""The OAuth sign-in of this deployment's MCP servers: one authorization server over every one of them.

``build_resource_registry`` is where an MCP server is registered.

Public URLs and the ``Host`` header
-----------------------------------
The issuer, the MCP servers and the token endpoints live on ``SERVICE_API_URL``; the consent page
lives on ``CONSOLE_WEB_URL``. A deployment that sets neither still works: the URLs are then built
from the request's own host, which is whatever the caller put in the ``Host`` header. That value
is good enough to answer the caller, but it is never trusted for a security decision: a discovery
document that contains a Host-derived URL is answered ``Cache-Control: no-store``, so a shared
cache cannot hand one caller's ``Host`` to the next. Only a document built entirely from
configured URLs is publicly cacheable.

Production deployments should set both variables.
"""

from __future__ import annotations

from datetime import timedelta
from functools import cache

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.db.session_factory import session_factory
from core.helper import ssrf_proxy
from extensions.ext_redis import redis_client
from repositories.oauth_token_repository import SQLAlchemyOAuthTokenLookup
from services.authorization_server.authorization import AuthorizationServer
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES, ClientRegistry
from services.authorization_server.connections import Connections, PersonalTokenIssuer
from services.authorization_server.contracts import (
    AuthorizationServerSettings,
    AuthorizationUrls,
    BearerVerifier,
    ConnectionDirectory,
    GrantIssuer,
    utcnow,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry
from services.authorization_server.tokens import GrantStore
from services.authorization_server.verify import TokenVerifier
from services.knowledge_agent import KnowledgeAgentAccessService, knowledge_agent_policy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE, KnowledgeAgentResourcePolicy
from services.openapi_resource.profile import OPENAPI_RESOURCE, OpenApiResourcePolicy

# Prefix of the client ids that dynamic registration issues.
DCR_CLIENT_ID_PREFIX = "dfokc_"


def fetch_client_metadata(url: str) -> tuple[int, bytes]:
    """Client metadata documents come from arbitrary HTTPS URLs: go through the SSRF proxy.

    The body is streamed and reading stops at the size cap, so an oversized (or endless) document
    is refused without being loaded: ``ResponseLimitError`` for the registry to report.
    """
    response = ssrf_proxy.make_request(
        "GET",
        url,
        max_retries=0,
        stream_response=True,
        timeout=5.0,
        follow_redirects=False,
        # The cap is on decoded bytes, which only an identity response lets the reader enforce.
        headers={"Accept": "application/json", "Accept-Encoding": "identity"},
    )
    buffered = ssrf_proxy.buffer_response(response, max_response_bytes=CLIENT_METADATA_MAX_BYTES)
    return buffered.status_code, buffered.content


def authorization_server_settings() -> AuthorizationServerSettings:
    """The authorization server's settings from this deployment's configuration."""
    return AuthorizationServerSettings(
        refresh_token_ttl=timedelta(days=dify_config.OAUTH_REFRESH_TOKEN_IDLE_DAYS),
        client_registration_enabled=dify_config.OAUTH_DYNAMIC_CLIENT_REGISTRATION_ENABLED,
        client_metadata_hosts=dify_config.OAUTH_CLIENT_METADATA_ALLOWED_HOSTS,
        client_registrations_per_ip_per_hour=dify_config.OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_IP_PER_HOUR,
        client_registrations_per_hour=dify_config.OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_HOUR,
    )


def openapi_mcp_enabled() -> bool:
    """Whether the openapi MCP server answers: the openapi surface, bearer sign-in and the server itself are on."""
    return bool(dify_config.OPENAPI_ENABLED and dify_config.ENABLE_OAUTH_BEARER and dify_config.OPENAPI_MCP_ENABLED)


def knowledge_server(
    session_maker: sessionmaker[Session], *, settings: AuthorizationServerSettings
) -> ProtectedResource:
    """The knowledge MCP server as the authorization server sees it."""
    return ProtectedResource(
        spec=KNOWLEDGE_RESOURCE,
        policy=KnowledgeAgentResourcePolicy(policy=knowledge_agent_policy(session_maker), session_maker=session_maker),
        tokens=GrantStore(spec=KNOWLEDGE_RESOURCE, settings=settings, redis_client=redis_client, clock=utcnow),
    )


def build_resource_registry(
    session_maker: sessionmaker[Session], *, settings: AuthorizationServerSettings
) -> ResourceRegistry:
    """Every MCP server that offers OAuth sign-in; this is where one is registered."""
    knowledge = knowledge_server(session_maker, settings=settings)
    openapi = ProtectedResource(
        spec=OPENAPI_RESOURCE,
        policy=OpenApiResourcePolicy(enabled=openapi_mcp_enabled),
        tokens=GrantStore(spec=OPENAPI_RESOURCE, settings=settings, redis_client=redis_client, clock=utcnow),
    )
    return ResourceRegistry([knowledge, openapi], default=knowledge)


def build_authorization_server(session_maker: sessionmaker[Session]) -> AuthorizationServer:
    """The authorization server over every registered MCP server."""
    settings = authorization_server_settings()
    return AuthorizationServer(
        settings=settings,
        resources=build_resource_registry(session_maker, settings=settings),
        session_maker=session_maker,
        redis_client=redis_client,
        clients=ClientRegistry(
            settings=settings,
            session_maker=session_maker,
            redis_client=redis_client,
            fetch_client_metadata=fetch_client_metadata,
            client_id_prefix=DCR_CLIENT_ID_PREFIX,
            clock=utcnow,
        ),
        clock=utcnow,
    )


def mcp_authorization_server() -> AuthorizationServer:
    """The authorization server over this process's database sessions."""
    return build_authorization_server(session_factory.get_session_maker())


@cache
def bearer_verifier() -> BearerVerifier:
    """The bearer check of every MCP server and openapi, built once per process.

    A token with no grant works only on openapi.
    """
    session_maker = session_factory.get_session_maker()
    return TokenVerifier(
        lookup=SQLAlchemyOAuthTokenLookup(session_maker=session_maker, redis_client=redis_client),
        resources=build_resource_registry(session_maker, settings=authorization_server_settings()),
        ungranted_path=OPENAPI_RESOURCE.path,
    )


def knowledge_agent_access_service() -> KnowledgeAgentAccessService:
    """The knowledge MCP server's access checks over this process's database sessions."""
    session_maker = session_factory.get_session_maker()
    return KnowledgeAgentAccessService(
        session_maker=session_maker, verifier=bearer_verifier(), policy=knowledge_agent_policy(session_maker)
    )


def build_connections(session_maker: sessionmaker[Session]) -> ConnectionDirectory:
    """Every account's connections across the registered MCP servers."""
    return Connections(
        resources=build_resource_registry(session_maker, settings=authorization_server_settings()),
        session_maker=session_maker,
    )


def connections() -> ConnectionDirectory:
    """The connection directory over this process's database sessions."""
    return build_connections(session_factory.get_session_maker())


def knowledge_token_issuer(session_maker: sessionmaker[Session]) -> GrantIssuer:
    """Mints the knowledge server's personal tokens."""
    return PersonalTokenIssuer(
        resource=knowledge_server(session_maker, settings=authorization_server_settings()),
        session_maker=session_maker,
    )


def authorization_urls_configured() -> bool:
    """Whether every public URL comes from configuration, none from the request's ``Host`` header."""
    return bool(dify_config.SERVICE_API_URL and dify_config.CONSOLE_WEB_URL)


def authorization_urls(request_root: str) -> AuthorizationUrls:
    """Public URLs: the token endpoints on the API host, consent in the web app.

    ``request_root`` (the request's own host) stands in for a URL that is not configured; see the
    module docstring for what such a URL may and may not be used for.
    """
    api_base = (dify_config.SERVICE_API_URL or request_root).rstrip("/")
    web_base = (dify_config.CONSOLE_WEB_URL or request_root).rstrip("/")
    return AuthorizationUrls(
        issuer=api_base,
        authorize=f"{web_base}/account/knowledge-agent/authorize",
        token=f"{api_base}/mcp/knowledge/oauth/token",
        register=f"{api_base}/mcp/knowledge/oauth/register",
        revocation=f"{api_base}/mcp/knowledge/oauth/revoke",
    )
