"""Atomic workspace Apps capacity transitions on the primary database."""

from itertools import batched

import sqlalchemy as sa
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from models.agent import Agent, AgentStatus
from models.app_quota import AppQuotaTransition
from models.enums import AppStatus
from models.model import App
from repositories.app_quota_repository import lock_tenant_app_quota, ordinary_app_scope, roster_scope
from services.app.quota_transition import (
    CapacityChange,
    CapacityResult,
    ChangeConflictError,
    ChangeOutcome,
    WorkspaceNotFoundError,
)
from services.app.run_recency import ResourceKind


def _excess_resources(session: Session, tenant_id: str, limit: int) -> tuple[list[str], list[str]]:
    """Read one ranked snapshot under the tenant lock. A backing App is never a second slot."""
    pool = sa.union_all(
        sa.select(
            sa.literal(ResourceKind.APP.value).label("kind"), App.id, App.last_run_at, App.updated_at, App.created_at
        ).where(ordinary_app_scope(tenant_id), App.status == AppStatus.NORMAL),
        sa.select(
            sa.literal(ResourceKind.ROSTER_AGENT.value), Agent.id, Agent.last_run_at, Agent.updated_at, Agent.created_at
        ).where(roster_scope(tenant_id), Agent.status == AgentStatus.ACTIVE),
    ).subquery()
    c = pool.c
    # The null discriminator is portable to MySQL. Kind only breaks an exact cross-table ID tie.
    ranked = (
        sa.select(c.kind, c.id)
        .order_by(c.last_run_at.is_(None), c.last_run_at.desc(), c.updated_at.desc(), c.created_at.desc(), c.id, c.kind)
        .offset(limit)
    )
    apps: list[str] = []
    agents: list[str] = []
    for kind, resource_id in session.execute(ranked):
        (apps if kind == ResourceKind.APP else agents).append(resource_id)
    return apps, agents


def _disable(session: Session, tenant_id: str, model: type[App] | type[Agent], ids: list[str]) -> int:
    """Conditionally disable the ranked rows; an archive or deletion is never reversed. Count actual writes."""
    stmt = (
        sa.update(App)
        .where(ordinary_app_scope(tenant_id), App.status == AppStatus.NORMAL)
        .values(status=AppStatus.DISABLED, updated_at=App.updated_at)
        if model is App
        else sa.update(Agent)
        .where(roster_scope(tenant_id), Agent.status == AgentStatus.ACTIVE)
        .values(status=AgentStatus.DISABLED, updated_at=Agent.updated_at)
    )
    changed = 0
    for chunk in batched(ids, 500, strict=False):
        result = session.execute(stmt.where(model.id.in_(chunk)).execution_options(synchronize_session=False))
        if not isinstance(result, CursorResult) or result.rowcount < 0:
            raise RuntimeError("Quota transition row count unavailable")
        changed += result.rowcount
    return changed


class AppQuotaTransitionRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def reconcile(self, change: CapacityChange, *, preview: bool) -> CapacityResult:
        """Commit status changes and their receipt together under the same lock used by admissions."""
        with self._sessions.begin() as session:
            if not lock_tenant_app_quota(session, tenant_id=change.tenant_id):
                raise WorkspaceNotFoundError
            prior = session.get(AppQuotaTransition, (change.tenant_id, change.transition_id))
            if prior is not None:
                if (prior.revision, prior.effective_at, prior.target_limit, prior.disable_excess) != (
                    change.revision,
                    change.effective_at,
                    change.target_limit,
                    change.disable_excess,
                ):
                    raise ChangeConflictError
                return CapacityResult(
                    ChangeOutcome.APPLIED, prior.disabled_apps, prior.disabled_agents, prior.effective_at
                )
            latest = session.scalar(
                sa.select(sa.func.max(AppQuotaTransition.revision)).where(
                    AppQuotaTransition.tenant_id == change.tenant_id
                )
            )
            if latest == change.revision:
                raise ChangeConflictError
            if latest is not None and latest > change.revision:
                return CapacityResult(ChangeOutcome.SUPERSEDED, 0, 0, change.effective_at)
            apps, agents = (
                _excess_resources(session, change.tenant_id, change.target_limit)
                if change.disable_excess and change.target_limit is not None
                else ([], [])
            )
            if preview:
                return CapacityResult(ChangeOutcome.PREVIEW, len(apps), len(agents), change.effective_at)
            result = CapacityResult(
                ChangeOutcome.APPLIED,
                _disable(session, change.tenant_id, App, apps),
                _disable(session, change.tenant_id, Agent, agents),
                change.effective_at,
            )
            session.add(
                AppQuotaTransition(
                    tenant_id=change.tenant_id,
                    transition_id=change.transition_id,
                    revision=change.revision,
                    effective_at=change.effective_at,
                    target_limit=change.target_limit,
                    disable_excess=change.disable_excess,
                    disabled_apps=result.disabled_apps,
                    disabled_agents=result.disabled_agents,
                )
            )
            return result
