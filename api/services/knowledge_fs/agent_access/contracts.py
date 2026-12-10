"""Personal agent connections as the console manages them: the member's own and the workspace switch.

A connection (grant) lets one member's agent read chosen knowledge bases in one workspace, through an
OAuth client the member approved on the consent page or through a personal token.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from enums.account import TenantAccountRole
from services.authorization_server.contracts import AuthorizationUrls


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
    expires_in_days: int | None


class AgentConnections(Protocol):
    """The connections of a workspace; refusals carry the status and code the console answers with."""

    def list_mine(self, *, workspace_id: str, account_id: str, urls: AuthorizationUrls) -> MyConnections: ...

    def create_personal_token(
        self, *, workspace_id: str, account_id: str, request: PersonalTokenRequest
    ) -> PersonalToken: ...

    def update_grant(
        self, *, workspace_id: str, account_id: str, grant_id: str, knowledge_base_ids: tuple[str, ...]
    ) -> Grant: ...

    def revoke_grant(
        self, *, workspace_id: str, account_id: str, role: TenantAccountRole | None, grant_id: str
    ) -> None: ...

    def workspace_settings(self, *, workspace_id: str, role: TenantAccountRole | None) -> WorkspaceConnections: ...

    def update_workspace_settings(
        self, *, workspace_id: str, account_id: str, role: TenantAccountRole | None, enabled: bool
    ) -> WorkspaceConnections: ...
