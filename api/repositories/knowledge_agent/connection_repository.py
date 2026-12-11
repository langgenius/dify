"""Knowledge-agent connections: grants on the knowledge resource, their knowledge bases and the workspace switch."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import override

import sqlalchemy as sa
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import ensure_aware_utc
from models.account import Account, AccountStatus, TenantAccountJoin
from models.knowledge_agent import KnowledgeAgentGrantSpace, KnowledgeAgentWorkspaceSetting
from models.oauth import OAuthAccessToken, OAuthClient, OAuthGrant
from repositories.oauth.grant_repository import live_grant
from services.authorization_server.contracts import ResourceSpec
from services.knowledge_agent.contracts import (
    BearerConnection,
    GrantOwnership,
    KnowledgeConnections,
    WorkspaceSwitch,
)


def _switch_on(enabled: bool | None) -> bool:
    """A workspace without a settings row allows agents."""
    return True if enabled is None else bool(enabled)


class SQLAlchemyKnowledgeAgentConnectionRepository(KnowledgeConnections, WorkspaceSwitch):
    """Grants stored under one of ``resource``'s paths; other resources' grants are never read here."""

    def __init__(self, *, session_factory: sessionmaker[Session], resource: ResourceSpec) -> None:
        self._sessions = session_factory
        self._paths = resource.paths

    @override
    def enabled(self, tenant_id: str) -> bool:
        with self._sessions() as session:
            return _switch_on(
                session.scalar(
                    sa.select(KnowledgeAgentWorkspaceSetting.enabled).where(
                        KnowledgeAgentWorkspaceSetting.tenant_id == tenant_id
                    )
                )
            )

    @override
    def set(self, *, tenant_id: str, enabled: bool, account_id: str) -> None:
        with self._sessions.begin() as session:
            setting = session.get(KnowledgeAgentWorkspaceSetting, tenant_id)
            if setting is None:
                setting = KnowledgeAgentWorkspaceSetting(tenant_id=tenant_id)
                session.add(setting)
            setting.enabled = enabled
            setting.updated_by_account_id = account_id

    @override
    def bearer(self, token_id: str, *, now: datetime) -> BearerConnection | None:
        with self._sessions() as session:
            found = session.execute(
                sa.select(
                    OAuthAccessToken.token_hash,
                    OAuthGrant,
                    live_grant(now).label("grant_live"),
                    Account.status,
                    TenantAccountJoin.id,
                    KnowledgeAgentWorkspaceSetting.enabled,
                    OAuthClient.name,
                )
                .join(OAuthGrant, OAuthGrant.id == OAuthAccessToken.grant_id)
                .outerjoin(Account, Account.id == OAuthGrant.account_id)
                .outerjoin(
                    TenantAccountJoin,
                    sa.and_(
                        TenantAccountJoin.tenant_id == OAuthGrant.tenant_id,
                        TenantAccountJoin.account_id == OAuthGrant.account_id,
                    ),
                )
                .outerjoin(
                    KnowledgeAgentWorkspaceSetting,
                    KnowledgeAgentWorkspaceSetting.tenant_id == OAuthGrant.tenant_id,
                )
                .outerjoin(OAuthClient, OAuthClient.id == OAuthGrant.client_ref)
                .where(OAuthAccessToken.id == token_id)
                .limit(1)
            ).first()
            if found is None:
                return None
            (
                token_hash,
                grant,
                grant_live,
                account_status,
                membership_id,
                workspace_enabled,
                client_name,
            ) = found._tuple()
            return BearerConnection(
                token_hash=token_hash,
                grant_id=grant.id,
                kind=grant.kind,
                account_id=grant.account_id,
                tenant_id=grant.tenant_id,
                grant_live=bool(grant_live),
                account_active=account_status == AccountStatus.ACTIVE,
                member=membership_id is not None,
                workspace_enabled=_switch_on(workspace_enabled),
                client_name=client_name or grant.name,
                last_used_at=ensure_aware_utc(grant.last_used_at),
                control_space_ids=tuple(
                    session.scalars(
                        sa.select(KnowledgeAgentGrantSpace.control_space_id).where(
                            KnowledgeAgentGrantSpace.grant_id == grant.id
                        )
                    ).all()
                ),
            )

    @override
    def touch(self, *, grant_id: str, token_id: str, now: datetime, stale_before: datetime) -> None:
        with self._sessions.begin() as session:
            touched = session.execute(
                sa.update(OAuthGrant)
                .where(
                    OAuthGrant.id == grant_id,
                    sa.or_(OAuthGrant.last_used_at.is_(None), OAuthGrant.last_used_at < stale_before),
                )
                .values(last_used_at=now)
                .execution_options(synchronize_session=False)
            )
            if isinstance(touched, CursorResult) and touched.rowcount == 1:
                session.execute(
                    sa.update(OAuthAccessToken)
                    .where(OAuthAccessToken.id == token_id)
                    .values(last_used_at=now)
                    .execution_options(synchronize_session=False)
                )

    @override
    def ownership(self, *, tenant_id: str, grant_id: str, now: datetime) -> GrantOwnership | None:
        with self._sessions() as session:
            return self._ownership(session, tenant_id=tenant_id, grant_id=grant_id, now=now, lock=False)

    @override
    def replace_spaces(
        self, *, tenant_id: str, grant_id: str, account_id: str, space_ids: Sequence[str], now: datetime
    ) -> GrantOwnership | None:
        with self._sessions.begin() as session:
            ownership = self._ownership(session, tenant_id=tenant_id, grant_id=grant_id, now=now, lock=True)
            if ownership is None or ownership.account_id != account_id or not ownership.live:
                return ownership
            session.execute(
                sa.delete(KnowledgeAgentGrantSpace)
                .where(KnowledgeAgentGrantSpace.grant_id == grant_id)
                .execution_options(synchronize_session=False)
            )
            _add_spaces(session, grant_id=grant_id, tenant_id=tenant_id, space_ids=space_ids)
            return ownership

    @override
    def add_spaces(self, *, grant_id: str, tenant_id: str, space_ids: Sequence[str]) -> None:
        with self._sessions.begin() as session:
            _add_spaces(session, grant_id=grant_id, tenant_id=tenant_id, space_ids=space_ids)

    @override
    def spaces_by_grant(self, grant_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        spaces: dict[str, list[str]] = {}
        with self._sessions() as session:
            for grant_id, space_id in session.execute(
                sa.select(KnowledgeAgentGrantSpace.grant_id, KnowledgeAgentGrantSpace.control_space_id).where(
                    KnowledgeAgentGrantSpace.grant_id.in_(grant_ids)
                )
            ).tuples():
                spaces.setdefault(grant_id, []).append(space_id)
        return {grant_id: tuple(ids) for grant_id, ids in spaces.items()}

    def _ownership(
        self, session: Session, *, tenant_id: str, grant_id: str, now: datetime, lock: bool
    ) -> GrantOwnership | None:
        statement = sa.select(OAuthGrant.account_id, live_grant(now).label("live")).where(
            OAuthGrant.id == grant_id,
            OAuthGrant.resource.in_(self._paths),
            OAuthGrant.tenant_id == tenant_id,
            OAuthGrant.revoked_at.is_(None),
        )
        if lock:
            statement = statement.with_for_update()
        found = session.execute(statement).first()
        return None if found is None else GrantOwnership(account_id=found.account_id, live=bool(found.live))


def _add_spaces(session: Session, *, grant_id: str, tenant_id: str, space_ids: Sequence[str]) -> None:
    session.add_all(
        KnowledgeAgentGrantSpace(grant_id=grant_id, control_space_id=space_id, tenant_id=tenant_id)
        for space_id in space_ids
    )
