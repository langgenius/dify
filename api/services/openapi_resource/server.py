"""The openapi MCP server as the Console shows it to an account: whether it is on, where, and who is signed in."""

from __future__ import annotations

from dataclasses import dataclass

from services.authorization_server.contracts import (
    MAX_SIGN_INS_PER_SERVER,
    AuthorizationUrlSettings,
    Connection,
    ConnectionDirectory,
    ResourcePolicy,
)
from services.openapi_resource.profile import OPENAPI_RESOURCE


@dataclass(frozen=True, slots=True)
class OpenApiMcpServer:
    mcp_enabled: bool
    mcp_url: str


@dataclass(frozen=True, slots=True)
class OpenApiMcpConnections:
    connections: tuple[Connection, ...]
    limit: int


class OpenApiMcpDirectory:
    """Answers from the same policy the authorization server holds, so the two never disagree on ``mcp_enabled``."""

    def __init__(
        self, *, policy: ResourcePolicy, urls: AuthorizationUrlSettings, connections: ConnectionDirectory
    ) -> None:
        self._policy = policy
        self._urls = urls
        self._connections = connections

    def describe(self, request_root: str) -> OpenApiMcpServer:
        """``request_root`` stands in for the API base when none is configured."""
        return OpenApiMcpServer(
            mcp_enabled=self._policy.enabled(),
            mcp_url=self._urls.for_request(request_root).resource_url(OPENAPI_RESOURCE.path),
        )

    def connections(self, *, account_id: str) -> OpenApiMcpConnections:
        """The account's live sign-ins on this server, newest first, with how many it may hold."""
        return OpenApiMcpConnections(
            connections=self._connections.list_connections(account_id=account_id, resource_path=OPENAPI_RESOURCE.path),
            limit=MAX_SIGN_INS_PER_SERVER,
        )

    def disconnect(self, *, account_id: str, grant_id: str) -> None:
        """End one of the account's sign-ins on this server; ``ConnectionNotFoundError`` for any other grant."""
        self._connections.revoke_connection(
            account_id=account_id, grant_id=grant_id, resource_path=OPENAPI_RESOURCE.path
        )
