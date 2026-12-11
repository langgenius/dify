"""The openapi MCP server as the Console shows it to an account: whether it is on, and where."""

from __future__ import annotations

from dataclasses import dataclass

from services.authorization_server.contracts import AuthorizationUrlSettings, ResourcePolicy
from services.openapi_resource.profile import OPENAPI_RESOURCE


@dataclass(frozen=True, slots=True)
class OpenApiMcpServer:
    mcp_enabled: bool
    mcp_url: str


class OpenApiMcpDirectory:
    """Answers from the same policy the authorization server holds, so the two never disagree on ``mcp_enabled``."""

    def __init__(self, *, policy: ResourcePolicy, urls: AuthorizationUrlSettings) -> None:
        self._policy = policy
        self._urls = urls

    def describe(self, request_root: str) -> OpenApiMcpServer:
        """``request_root`` stands in for the API base when none is configured."""
        return OpenApiMcpServer(
            mcp_enabled=self._policy.enabled(),
            mcp_url=self._urls.for_request(request_root).resource_url(OPENAPI_RESOURCE.path),
        )
