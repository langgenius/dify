"""Personal agent connections as the console manages them: the member's own, the workspace switch, consent.

A connection (grant) lets one member's agent read chosen knowledge bases in one workspace, through an
OAuth client the member approved on the consent page or through a personal token.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from enums.account import TenantAccountRole


# No docstrings on these two: the console response models publish them, and pydantic would publish a
# docstring as the schema description.
class KnowledgeAgentGrantKind(StrEnum):
    OAUTH = "oauth"
    PERSONAL = "personal"


class KnowledgeAgentClientKind(StrEnum):
    CIMD = "cimd"
    DCR = "dcr"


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


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    """The OAuth authorization request an agent opened the consent page with, as the agent sent it."""

    response_type: str | None
    client_id: str | None
    redirect_uri: str | None
    code_challenge: str | None
    code_challenge_method: str | None
    state: str | None
    scope: str | None
    resource: str | None


@dataclass(frozen=True, slots=True)
class AuthorizationAnswer:
    request: AuthorizationRequest
    approve: bool
    knowledge_base_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AuthorizationClient:
    kind: KnowledgeAgentClientKind
    name: str
    redirect_host: str


@dataclass(frozen=True, slots=True)
class AuthorizationWorkspace:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class ConsentRequest:
    """What the consent page shows for a valid authorization request."""

    agent_access_enabled: bool
    blocked_knowledge_base_ids: tuple[str, ...]
    client: AuthorizationClient
    scopes: tuple[str, ...]
    workspace: AuthorizationWorkspace


@dataclass(frozen=True, slots=True)
class ConsentDecision:
    redirect_to: str


@dataclass(frozen=True, slots=True)
class AgentUrls:
    """Public URLs of the knowledge-agent endpoints, as the request reaches this deployment."""

    issuer: str
    resource: str
    authorize: str
    token: str
    register: str
    revocation: str


class AgentConnections(Protocol):
    """The connections of a workspace; refusals carry the status and code the console answers with."""

    def list_mine(self, *, workspace_id: str, account_id: str, urls: AgentUrls) -> MyConnections: ...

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


class AgentConsent(Protocol):
    """The authorization server's consent step."""

    def describe(
        self, *, workspace_id: str, account_id: str, request: AuthorizationRequest, urls: AgentUrls
    ) -> ConsentRequest: ...

    def decide(
        self, *, workspace_id: str, account_id: str, answer: AuthorizationAnswer, urls: AgentUrls
    ) -> ConsentDecision: ...
