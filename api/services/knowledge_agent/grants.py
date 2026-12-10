"""Connection management for the Console: a member's connections and the workspace admin view."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account
from models.knowledge_agent import KnowledgeAgentGrantSpace, KnowledgeAgentWorkspaceSetting
from models.oauth import OAuthGrant
from services.authorization_server.contracts import (
    AccessError,
    AuthorizationUrls,
    Clock,
    Connection,
    ConnectionDirectory,
    ConsentSection,
    GrantIssuer,
    aware,
)
from services.knowledge_agent.contracts import is_workspace_admin
from services.knowledge_agent.oauth import PERSONAL_TOKEN_DEFAULT_DAYS, PERSONAL_TOKEN_MAX_DAYS
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE, add_grant_spaces


class KnowledgeAgentGrantConsole:
    """Lists, creates, changes and disconnects connections on behalf of a signed-in Console member."""

    def __init__(
        self,
        *,
        session_maker: sessionmaker[Session],
        issuer: GrantIssuer,
        connections: ConnectionDirectory,
        policy: KnowledgeAgentAccessPolicy,
        clock: Clock,
    ) -> None:
        self._sessions = session_maker
        self._issuer = issuer
        self._connections = connections
        self._policy = policy
        self._now = clock

    def list_mine(self, *, account_id: str, tenant_id: str, urls: AuthorizationUrls) -> dict[str, Any]:
        """The member's live connections in this workspace, the MCP URL and the switches that apply."""
        grants = self._views(self._mine(account_id=account_id, tenant_id=tenant_id))
        return {
            "available": self._policy.deployment_enabled(),
            "agent_access_enabled": self._policy.workspace_enabled(tenant_id),
            "blocked_knowledge_base_ids": self._policy.blocked_knowledge_bases(
                tenant_id=tenant_id, account_id=account_id
            ),
            "mcp_url": urls.resource_url(KNOWLEDGE_RESOURCE.path),
            "grants": grants,
        }

    def create_personal_token(self, *, account_id: str, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Mint a personal token for chosen knowledge bases; the token itself is returned only here."""
        self._policy.require_enabled()
        self._policy.require_workspace_enabled(tenant_id)
        name = body.get("name").strip() if isinstance(body.get("name"), str) else ""
        if not name or len(name) > 100:
            raise AccessError(422, "invalid_name", "Give the token a name of at most 100 characters")
        # An explicit null asks for a token that never expires; leaving the field out takes the default.
        days = body.get("expires_in_days", PERSONAL_TOKEN_DEFAULT_DAYS)
        if days is not None and (
            not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= PERSONAL_TOKEN_MAX_DAYS
        ):
            raise AccessError(
                422, "invalid_expiry", f"expires_in_days must be null or between 1 and {PERSONAL_TOKEN_MAX_DAYS}"
            )
        space_ids = self._policy.check_knowledge_bases(
            account_id=account_id, tenant_id=tenant_id, raw=body.get("knowledge_base_ids")
        )
        issued = self._issuer.issue_personal_token(
            account_id=account_id,
            tenant_id=tenant_id,
            name=name,
            scopes=[KNOWLEDGE_RESOURCE.default_scope],
            expires_at=None if days is None else self._now() + timedelta(days=days),
            limits={ConsentSection.KNOWLEDGE_BASES: space_ids},
        )
        return {
            "grant": self._live_view(account_id=account_id, tenant_id=tenant_id, grant_id=issued.grant_id),
            "token": issued.token,
        }

    def update_grant(self, *, account_id: str, tenant_id: str, grant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Replace the knowledge bases of the member's own live connection.

        The connection is checked twice: first so a caller who may not change it is told so
        before the chosen bases are looked at, then again, under a row lock, in the transaction
        that writes. A connection revoked, expired or disconnected in between is not written to.
        """
        with self._sessions() as session:
            self._owned_live_grant(session, account_id=account_id, tenant_id=tenant_id, grant_id=grant_id, lock=False)
        space_ids = self._policy.check_knowledge_bases(
            account_id=account_id, tenant_id=tenant_id, raw=body.get("knowledge_base_ids")
        )
        with self._sessions.begin() as session:
            grant = self._owned_live_grant(
                session, account_id=account_id, tenant_id=tenant_id, grant_id=grant_id, lock=True
            )
            session.execute(
                sa.delete(KnowledgeAgentGrantSpace)
                .where(KnowledgeAgentGrantSpace.grant_id == grant_id)
                .execution_options(synchronize_session=False)
            )
            add_grant_spaces(session, grant_id=grant.id, tenant_id=tenant_id, space_ids=space_ids)
        return self._live_view(account_id=account_id, tenant_id=tenant_id, grant_id=grant_id)

    def revoke_grant(self, *, account_id: str, tenant_id: str, role: str | None, grant_id: str) -> None:
        """Disconnect a connection: the owner's own, or any member's for a workspace admin."""
        with self._sessions() as session:
            owner_id = self._find_grant(session, tenant_id=tenant_id, grant_id=grant_id).account_id
        if owner_id != account_id and not is_workspace_admin(role):
            raise AccessError(403, "permission_denied", "Only the owner or a workspace admin can disconnect this")
        self._connections.revoke_connection(account_id=owner_id, grant_id=grant_id)

    def workspace_settings(self, *, tenant_id: str, role: str | None) -> dict[str, Any]:
        """The workspace switch and every member's live connections (workspace admins only)."""
        if not is_workspace_admin(role):
            raise AccessError(403, "permission_denied", "Only workspace admins can do this")
        connections = self._connections.list_workspace_connections(
            tenant_id=tenant_id, resource_path=KNOWLEDGE_RESOURCE.path
        )
        return {
            "agent_access_enabled": self._policy.workspace_enabled(tenant_id),
            "grants": self._with_accounts(connections, self._views(connections)),
        }

    def update_workspace_settings(
        self, *, account_id: str, tenant_id: str, role: str | None, body: dict[str, Any]
    ) -> dict[str, Any]:
        """Turn personal agents on or off for the workspace and return the admin view."""
        if not is_workspace_admin(role):
            raise AccessError(403, "permission_denied", "Only workspace admins can do this")
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise AccessError(422, "invalid_agent_access", "enabled must be a boolean")
        with self._sessions.begin() as session:
            setting = session.get(KnowledgeAgentWorkspaceSetting, tenant_id)
            if setting is None:
                setting = KnowledgeAgentWorkspaceSetting(tenant_id=tenant_id)
                session.add(setting)
            setting.enabled = enabled
            setting.updated_by_account_id = account_id
        return self.workspace_settings(tenant_id=tenant_id, role=role)

    def _owned_live_grant(
        self, session: Session, *, account_id: str, tenant_id: str, grant_id: str, lock: bool
    ) -> OAuthGrant:
        """The member's own connection, if it is live; ``lock`` holds its row until the transaction ends."""
        grant = self._find_grant(session, tenant_id=tenant_id, grant_id=grant_id, lock=lock)
        if grant.account_id != account_id:
            raise AccessError(403, "permission_denied", "Only the owner of a connection can change it")
        if grant.expires_at is not None and aware(grant.expires_at) <= self._now():
            # An expired connection is no longer listed and cannot come back: it is gone.
            raise _grant_not_found()
        return grant

    @staticmethod
    def _find_grant(session: Session, *, tenant_id: str, grant_id: str, lock: bool = False) -> OAuthGrant:
        statement = sa.select(OAuthGrant).where(
            OAuthGrant.id == grant_id,
            OAuthGrant.resource.in_(KNOWLEDGE_RESOURCE.paths),
            OAuthGrant.tenant_id == tenant_id,
            OAuthGrant.revoked_at.is_(None),
        )
        if lock:
            # A row lock, and a fresh read even if the session has seen the row before.
            statement = statement.with_for_update().execution_options(populate_existing=True)
        grant = session.scalar(statement)
        if grant is None:
            raise _grant_not_found()
        return grant

    def _mine(self, *, account_id: str, tenant_id: str) -> tuple[Connection, ...]:
        """The member's live knowledge connections in this workspace, newest first."""
        return tuple(
            connection
            for connection in self._connections.list_connections(account_id=account_id)
            if connection.resource_path in KNOWLEDGE_RESOURCE.paths and connection.tenant_id == tenant_id
        )

    def _live_view(self, *, account_id: str, tenant_id: str, grant_id: str) -> dict[str, Any]:
        """The view of one connection, or not-found if it was revoked or expired in the meantime."""
        found = tuple(c for c in self._mine(account_id=account_id, tenant_id=tenant_id) if c.grant_id == grant_id)
        if not found:
            raise _grant_not_found()
        return self._views(found)[0]

    def _views(self, connections: tuple[Connection, ...]) -> list[dict[str, Any]]:
        """Each connection as the Console shows it, with the knowledge bases chosen for it."""
        spaces: dict[str, list[str]] = {}
        with self._sessions() as session:
            for grant_id, space_id in session.execute(
                sa.select(KnowledgeAgentGrantSpace.grant_id, KnowledgeAgentGrantSpace.control_space_id).where(
                    KnowledgeAgentGrantSpace.grant_id.in_([connection.grant_id for connection in connections])
                )
            ):
                spaces.setdefault(grant_id, []).append(space_id)
        return [
            {
                "id": connection.grant_id,
                "kind": connection.kind,
                "name": connection.name,
                "client_name": connection.client_name,
                "scopes": list(connection.scopes),
                "knowledge_base_ids": spaces.get(connection.grant_id, []),
                "created_at": connection.created_at,
                "expires_at": connection.expires_at,
                "token_hint": connection.token_hint,
                "last_used_at": connection.last_used_at,
            }
            for connection in connections
        ]

    def _with_accounts(self, connections: tuple[Connection, ...], views: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The admin view: each connection also names the member it belongs to."""
        with self._sessions() as session:
            accounts = {
                row.id: (row.name, row.email)
                for row in session.execute(
                    sa.select(Account.id, Account.name, Account.email).where(
                        Account.id.in_({connection.account_id for connection in connections})
                    )
                )
            }
        for connection, view in zip(connections, views, strict=True):
            name, email = accounts.get(connection.account_id, ("", ""))
            view["account"] = {"id": connection.account_id, "name": name, "email": email}
        return views


def _grant_not_found() -> AccessError:
    return AccessError(404, "agent_grant_not_found", "Connection not found")
