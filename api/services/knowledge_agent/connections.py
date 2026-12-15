"""Connection management for the Console: a member's connections and the workspace admin view."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta

from enums.account import TenantAccountRole
from machinery.context import RequestContext
from services.authorization_server.contracts import (
    AuthorizationUrls,
    Clock,
    Connection,
    ConnectionDirectory,
    ConsentSection,
    GrantIssuer,
)
from services.knowledge_agent.contracts import (
    AccountNames,
    Grant,
    GrantAccount,
    GrantOwnership,
    KnowledgeAgentGrantKind,
    KnowledgeConnections,
    MemberRoles,
    MyConnections,
    PersonalToken,
    PersonalTokenRequest,
    WorkspaceConnections,
    WorkspaceSwitch,
)
from services.knowledge_agent.errors import (
    ConnectionPermissionDeniedError,
    GrantNotFoundError,
    InvalidTokenExpiryError,
    InvalidTokenNameError,
)
from services.knowledge_agent.oauth import GRANT_NAME_MAX_LENGTH, PERSONAL_TOKEN_MAX_DAYS
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE


class KnowledgeAgentConnectionService:
    """Lists, creates, changes and disconnects connections on behalf of a signed-in Console member."""

    def __init__(
        self,
        *,
        issuer: GrantIssuer,
        directory: ConnectionDirectory,
        connections: KnowledgeConnections,
        switch: WorkspaceSwitch,
        accounts: AccountNames,
        roles: MemberRoles,
        policy: KnowledgeAgentAccessPolicy,
        clock: Clock,
    ) -> None:
        self._issuer = issuer
        self._directory = directory
        self._connections = connections
        self._switch = switch
        self._accounts = accounts
        self._roles = roles
        self._policy = policy
        self._now = clock

    def list_mine(self, context: RequestContext, *, urls: AuthorizationUrls) -> MyConnections:
        """The member's live connections in this workspace, the MCP URL and the switches that apply."""
        tenant_id = context.active_workspace_id
        grants = self._grants(self._mine(context))
        return MyConnections(
            available=self._policy.deployment_enabled(),
            agent_access_enabled=self._policy.workspace_enabled(tenant_id),
            blocked_knowledge_base_ids=tuple(
                self._policy.blocked_knowledge_bases(tenant_id=tenant_id, account_id=context.account_id)
            ),
            mcp_url=urls.resource_url(KNOWLEDGE_RESOURCE.path),
            grants=grants,
        )

    def create_personal_token(self, context: RequestContext, request: PersonalTokenRequest) -> PersonalToken:
        """Mint a personal token for chosen knowledge bases; the token itself is returned only here."""
        tenant_id = context.active_workspace_id
        self._policy.require_enabled()
        self._policy.require_workspace_enabled(tenant_id)
        name = request.name.strip()
        if not name or len(name) > GRANT_NAME_MAX_LENGTH:
            raise InvalidTokenNameError(f"Give the token a name of at most {GRANT_NAME_MAX_LENGTH} characters")
        days = request.expires_in_days
        if days is not None and not 1 <= days <= PERSONAL_TOKEN_MAX_DAYS:
            raise InvalidTokenExpiryError(f"expires_in_days must be null or between 1 and {PERSONAL_TOKEN_MAX_DAYS}")
        space_ids = self._policy.check_knowledge_bases(
            account_id=context.account_id, tenant_id=tenant_id, raw=list(request.knowledge_base_ids)
        )
        issued = self._issuer.issue_personal_token(
            account_id=context.account_id,
            tenant_id=tenant_id,
            name=name,
            scopes=[KNOWLEDGE_RESOURCE.default_scope],
            expires_at=None if days is None else self._now() + timedelta(days=days),
            limits={ConsentSection.KNOWLEDGE_BASES: space_ids},
        )
        return PersonalToken(grant=self._live_grant(context, issued.grant_id), token=issued.token)

    def update_grant(self, context: RequestContext, grant_id: str, *, knowledge_base_ids: tuple[str, ...]) -> Grant:
        """Replace the knowledge bases of the member's own live connection.

        The connection is checked twice: first so a caller who may not change it is told so
        before the chosen bases are looked at, then again, under a row lock, in the transaction
        that writes. A connection revoked, expired or disconnected in between is not written to.
        """
        tenant_id = context.active_workspace_id
        _require_owned_live(
            self._connections.ownership(tenant_id=tenant_id, grant_id=grant_id, now=self._now()), context.account_id
        )
        space_ids = self._policy.check_knowledge_bases(
            account_id=context.account_id, tenant_id=tenant_id, raw=list(knowledge_base_ids)
        )
        _require_owned_live(
            self._connections.replace_spaces(
                tenant_id=tenant_id,
                grant_id=grant_id,
                account_id=context.account_id,
                space_ids=space_ids,
                now=self._now(),
            ),
            context.account_id,
        )
        return self._live_grant(context, grant_id)

    def revoke_grant(self, context: RequestContext, grant_id: str) -> None:
        """Disconnect a connection: the owner's own, or any member's for a workspace admin."""
        ownership = self._connections.ownership(
            tenant_id=context.active_workspace_id, grant_id=grant_id, now=self._now()
        )
        if ownership is None:
            raise GrantNotFoundError()
        if ownership.account_id != context.account_id and not self._is_admin(context):
            raise ConnectionPermissionDeniedError("Only the owner or a workspace admin can disconnect this")
        self._directory.revoke_connection(
            account_id=ownership.account_id, grant_id=grant_id, resource_path=KNOWLEDGE_RESOURCE.path
        )

    def workspace_settings(self, context: RequestContext) -> WorkspaceConnections:
        """The workspace switch and every member's live connections (workspace admins only)."""
        self._require_admin(context)
        return self._admin_view(context.active_workspace_id)

    def update_workspace_settings(self, context: RequestContext, *, enabled: bool) -> WorkspaceConnections:
        """Turn personal agents on or off for the workspace and return the admin view."""
        self._require_admin(context)
        self._switch.set(tenant_id=context.active_workspace_id, enabled=enabled, account_id=context.account_id)
        return self._admin_view(context.active_workspace_id)

    def _is_admin(self, context: RequestContext) -> bool:
        """Whether the caller may manage other members' connections in the active workspace."""
        return TenantAccountRole.is_privileged_role(
            self._roles.member_role(context.active_workspace_id, context.account_id)
        )

    def _require_admin(self, context: RequestContext) -> None:
        if not self._is_admin(context):
            raise ConnectionPermissionDeniedError("Only workspace admins can do this")

    def _admin_view(self, tenant_id: str) -> WorkspaceConnections:
        connections = self._directory.list_workspace_connections(
            tenant_id=tenant_id, resource_path=KNOWLEDGE_RESOURCE.path
        )
        accounts = self._accounts.names_and_emails(list({connection.account_id for connection in connections}))
        return WorkspaceConnections(
            agent_access_enabled=self._policy.workspace_enabled(tenant_id),
            grants=self._grants(connections, accounts=accounts),
        )

    def _mine(self, context: RequestContext) -> tuple[Connection, ...]:
        """The member's live knowledge connections in this workspace, newest first."""
        return tuple(
            connection
            for connection in self._directory.list_connections(
                account_id=context.account_id, resource_path=KNOWLEDGE_RESOURCE.path
            )
            if connection.tenant_id == context.active_workspace_id
        )

    def _live_grant(self, context: RequestContext, grant_id: str) -> Grant:
        """The view of one connection, or not-found if it was revoked or expired in the meantime."""
        found = tuple(connection for connection in self._mine(context) if connection.grant_id == grant_id)
        if not found:
            raise GrantNotFoundError()
        return self._grants(found)[0]

    def _grants(
        self,
        connections: tuple[Connection, ...],
        *,
        accounts: Mapping[str, tuple[str, str]] | None = None,
    ) -> tuple[Grant, ...]:
        """Each connection as the Console shows it, with its knowledge bases and, given ``accounts``, its member."""
        spaces = self._connections.spaces_by_grant([connection.grant_id for connection in connections])
        return tuple(
            Grant(
                id=connection.grant_id,
                kind=KnowledgeAgentGrantKind(connection.kind),
                name=connection.name,
                client_name=connection.client_name,
                scopes=connection.scopes,
                knowledge_base_ids=spaces.get(connection.grant_id, ()),
                created_at=connection.created_at,
                expires_at=connection.expires_at,
                token_hint=connection.token_hint,
                last_used_at=connection.last_used_at,
                account=None if accounts is None else _account(connection.account_id, accounts),
            )
            for connection in connections
        )


def _account(account_id: str, accounts: Mapping[str, tuple[str, str]]) -> GrantAccount:
    name, email = accounts.get(account_id, ("", ""))
    return GrantAccount(id=account_id, name=name, email=email)


def _require_owned_live(ownership: GrantOwnership | None, account_id: str) -> None:
    """Refuse a change to a connection that is gone or someone else's; an expired one is gone."""
    if ownership is None:
        raise GrantNotFoundError()
    if ownership.account_id != account_id:
        raise ConnectionPermissionDeniedError("Only the owner of a connection can change it")
    if not ownership.live:
        raise GrantNotFoundError()
