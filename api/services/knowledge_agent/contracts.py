"""Types, errors and ports shared by the knowledge-agent modules.

Nothing here touches the database or Redis, so every other module of the package (and the MCP
tool surface) can import it without pulling the services in.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from enums.account import TenantAccountRole

AUDIT_GRANT_CREATED = "knowledge_agent.grant_created"
AUDIT_GRANT_REVOKED = "knowledge_agent.grant_revoked"


@dataclass(frozen=True, slots=True)
class KnowledgeAgentPrincipal:
    """An authenticated connection: the member it acts as and the knowledge bases chosen for it."""

    account_id: str
    tenant_id: str
    grant_id: str
    token_id: str
    kind: str
    client_name: str
    control_space_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class KnowledgeAgentAuthFailure:
    """Why a bearer was refused, as the HTTP status and error code the MCP endpoint answers with."""

    status: int
    error: str


class KnowledgeAgentSpacePort(Protocol):
    """The member's current view of the workspace's knowledge bases."""

    def readable(self, *, tenant_id: str, account_id: str, control_space_ids: Iterable[str]) -> set[str]:
        """Active knowledge bases among the ids the member may read now."""
        ...

    def blocked(self, *, tenant_id: str, control_space_ids: Iterable[str] | None = None) -> set[str]:
        """Knowledge bases whose managers turned personal agents off."""
        ...


def is_workspace_admin(role: str | None) -> bool:
    """Whether a workspace role (as the Console passes it) may manage other members' connections."""
    return role is not None and TenantAccountRole.is_privileged_role(TenantAccountRole(role))
