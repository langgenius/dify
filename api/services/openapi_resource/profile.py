"""The openapi MCP server as a protected resource: two scopes, one workspace or all, no consent fields of its own."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import override

from constants.oauth_bearer import Scope
from services.authorization_server.contracts import ConsentForm, ConsentSection, Reach, ResourcePolicy, ResourceSpec

OPENAPI_RESOURCE = ResourceSpec(
    path="/openapi/v1/mcp",
    aliases=(),
    name="Dify",
    scopes=(Scope.OPENAPI_READ.value, Scope.OPENAPI_WRITE.value),
    default_scope=Scope.OPENAPI_READ.value,
    consent=ConsentForm(reaches=(Reach.WORKSPACE, Reach.ALL)),
    token_row_client_id="dify-mcp",
    audit_grant_created="openapi_mcp.grant_created",
    audit_grant_revoked="openapi_mcp.grant_revoked",
)


class OpenApiResourcePolicy(ResourcePolicy):
    """The openapi server's say in a connection: only whether it is offered; it adds no consent fields."""

    def __init__(self, *, enabled: Callable[[], bool]) -> None:
        self._enabled = enabled

    @override
    def enabled(self) -> bool:
        return self._enabled()

    @override
    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[ConsentSection, Mapping[str, object]]:
        return {}

    @override
    def check_consent(self, *, account_id: str, tenant_id: str, section: ConsentSection, answer: object) -> object:
        return None

    @override
    def on_grant_created(self, *, grant_id: str, tenant_id: str | None, limits: object) -> None:
        return None
