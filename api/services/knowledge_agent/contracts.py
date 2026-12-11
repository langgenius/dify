"""Records and ports of the knowledge-agent modules.

Nothing here touches the database or Redis, so every other module of the package (and the MCP
tool surface) can import it without pulling the services in.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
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


# No docstring: the console response models publish it, and pydantic would publish a docstring as the
# schema description.
class KnowledgeAgentGrantKind(StrEnum):
    OAUTH = "oauth"
    PERSONAL = "personal"


@dataclass(frozen=True, slots=True)
class GrantAccount:
    id: str
    name: str
    email: str


@dataclass(frozen=True, slots=True)
class Grant:
    """A connection as the Console shows it; ``account`` names its member in the workspace admin view only."""

    id: str
    kind: KnowledgeAgentGrantKind
    name: str
    scopes: tuple[str, ...]
    knowledge_base_ids: tuple[str, ...]
    created_at: datetime
    client_name: str | None = None
    expires_at: datetime | None = None
    token_hint: str | None = None
    last_used_at: datetime | None = None
    account: GrantAccount | None = None


@dataclass(frozen=True, slots=True)
class MyConnections:
    available: bool
    agent_access_enabled: bool
    blocked_knowledge_base_ids: tuple[str, ...]
    mcp_url: str
    grants: tuple[Grant, ...]


@dataclass(frozen=True, slots=True)
class WorkspaceConnections:
    agent_access_enabled: bool
    grants: tuple[Grant, ...]


@dataclass(frozen=True, slots=True)
class PersonalToken:
    grant: Grant
    token: str


@dataclass(frozen=True, slots=True)
class PersonalTokenRequest:
    name: str
    knowledge_base_ids: tuple[str, ...]
    # None asks for a token that never expires.
    expires_in_days: int | None


def is_workspace_admin(role: TenantAccountRole | None) -> bool:
    """Whether a workspace role may manage other members' connections."""
    return role is not None and TenantAccountRole.is_privileged_role(role)


class KnowledgeAgentSpacePort(Protocol):
    """The member's current view of the workspace's knowledge bases."""

    def readable(self, *, tenant_id: str, account_id: str, control_space_ids: Iterable[str]) -> set[str]:
        """Active knowledge bases among the ids the member may read now."""
        ...

    def blocked(self, *, tenant_id: str, control_space_ids: Iterable[str] | None = None) -> set[str]:
        """Knowledge bases whose managers turned personal agents off."""
        ...


class WorkspaceSwitch(Protocol):
    """The workspace setting that turns personal agents on or off; a workspace without one allows them."""

    def enabled(self, tenant_id: str) -> bool: ...

    def set(self, *, tenant_id: str, enabled: bool, account_id: str) -> None:
        """Store the setting and who changed it last."""
        ...


@dataclass(frozen=True, slots=True)
class BearerConnection:
    """What decides a knowledge request, read in one statement from the bearer row and its connection."""

    # The digest the row holds now; None once the row was revoked.
    token_hash: str | None
    grant_id: str
    kind: str
    account_id: str
    # None for a grant that reaches every workspace, which the knowledge server never issues.
    tenant_id: str | None
    grant_live: bool
    account_active: bool
    # Whether the account is a member of the grant's workspace.
    member: bool
    workspace_enabled: bool
    # The registered client's name, else the connection's own.
    client_name: str
    # None means never used.
    last_used_at: datetime | None
    control_space_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GrantOwnership:
    """An unrevoked knowledge connection of a workspace: whose it is and whether it is still live."""

    account_id: str
    live: bool


class KnowledgeConnections(Protocol):
    """Knowledge connections (grants on the knowledge resource) and the knowledge bases chosen for each.

    Each operation is one transaction of its own; ``tenant_id`` scopes every grant lookup.

    Concurrency: ``replace_spaces`` locks the grant row and re-reads it, so a connection revoked
    or expired since the caller checked it is not written to. ``touch`` is a conditional write:
    of concurrent requests that find the connection's last use stale, one records it.
    """

    def bearer(self, token_id: str, *, now: datetime) -> BearerConnection | None:
        """The bearer row with its connection, member and workspace facts; None when it has no connection."""
        ...

    def touch(self, *, grant_id: str, token_id: str, now: datetime, stale_before: datetime) -> None:
        """Record a use of the connection and its bearer, unless one was recorded since ``stale_before``."""
        ...

    def ownership(self, *, tenant_id: str, grant_id: str, now: datetime) -> GrantOwnership | None:
        """The connection's owner and liveness; None when it does not exist or was revoked."""
        ...

    def replace_spaces(
        self, *, tenant_id: str, grant_id: str, account_id: str, space_ids: Sequence[str], now: datetime
    ) -> GrantOwnership | None:
        """Replace the knowledge bases of the account's live connection, under the grant's row lock.

        Returns what it read under the lock; it wrote only when the connection is the account's and live.
        """
        ...

    def add_spaces(self, *, grant_id: str, tenant_id: str, space_ids: Sequence[str]) -> None:
        """Add the knowledge bases chosen for a new connection."""
        ...

    def spaces_by_grant(self, grant_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        """The knowledge bases of each connection that has any."""
        ...


class AccountNames(Protocol):
    def names_and_emails(self, account_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        """The name and email of each account that exists, by id."""
        ...
