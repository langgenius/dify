"""Availability predicates for a resource that has already been identified.

These checks do not grant access, determine publication or change settings. A
Roster Agent owns its quota state even when its runtime App is still normal.
"""

from collections.abc import Callable, Sequence
from typing import Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased, scoped_session
from sqlalchemy.sql.elements import ColumnElement

from core.db.session_factory import session_factory
from models.agent import Agent, AgentKind, AgentScope, AgentStatus
from models.enums import AppStatus
from models.model import App, AppMode
from models.tools import WorkflowToolProvider


def agent_quota_disabled() -> ColumnElement[bool]:
    """For an Agent query, match a disabled Roster Agent or a disabled inline owner."""
    parent = aliased(App)
    parent_disabled = (
        select(parent.id)
        .where(parent.tenant_id == Agent.tenant_id, parent.id == Agent.app_id, parent.status == AppStatus.DISABLED)
        .correlate(Agent)
        .exists()
    )
    return or_(
        and_(
            Agent.scope == AgentScope.ROSTER,
            Agent.agent_kind != AgentKind.EXTERNAL_A2A,
            Agent.status == AgentStatus.DISABLED,
        ),
        and_(Agent.scope == AgentScope.WORKFLOW_ONLY, parent_disabled),
    )


def available_agent_binding() -> ColumnElement[bool]:
    """For an App query, exclude runtime Apps whose owning resource is quota-disabled."""
    blocked = (
        select(Agent.id)
        .where(
            Agent.tenant_id == App.tenant_id,
            or_(Agent.app_id == App.id, Agent.backing_app_id == App.id),
            agent_quota_disabled(),
        )
        .correlate(App)
        .exists()
    )
    return or_(App.mode != AppMode.AGENT, ~blocked)


def available_app() -> ColumnElement[bool]:
    """For an App query, admit only a normal App with an available quota owner."""
    return and_(App.status == AppStatus.NORMAL, available_agent_binding())


def app_quota_disabled() -> ColumnElement[bool]:
    """For an App query, match explicit quota locking without classifying other invisible Apps."""
    return or_(App.status == AppStatus.DISABLED, ~available_agent_binding())


def app_availability_status(
    tenant_id: str, app_id: str, *, sessions: Callable[[], Session] = session_factory.create_session
) -> Literal["available", "disabled", "missing"]:
    """Classify a persisted execution target's availability without leaking internal details."""
    with sessions() as session:
        row = session.execute(
            select(available_app(), app_quota_disabled()).where(App.tenant_id == tenant_id, App.id == app_id)
        ).one_or_none()
        if row is None:
            return "missing"
        is_available, is_disabled = row
        if is_available:
            return "available"
        if is_disabled:
            return "disabled"
        return "missing"


def is_app_available(
    tenant_id: str, app_id: str, *, sessions: Callable[[], Session] = session_factory.create_session
) -> bool:
    """Recheck a persisted execution target in a short read, even if the caller holds an old ORM row."""
    return app_availability_status(tenant_id, app_id, sessions=sessions) == "available"


def app_allows_use(session: Session | scoped_session, app: App) -> bool:
    """For a freshly loaded App, check its current quota owner without mutating either row."""
    if app.status != AppStatus.NORMAL:
        return False
    if app.mode != AppMode.AGENT:
        return True
    return (
        session.scalar(select(App.id).where(App.id == app.id, App.tenant_id == app.tenant_id, available_app()))
        is not None
    )


def find_disabled_workflow_tool_provider_ids(
    session: Session,
    *,
    tenant_id: str,
    provider_ids: Sequence[str],
) -> set[str]:
    """Return workflow tool provider IDs in the tenant whose owning App is quota-disabled."""
    ids = tuple(sorted({provider_id for provider_id in provider_ids if provider_id}))
    if not ids:
        return set()
    return set(
        session.scalars(
            select(WorkflowToolProvider.id)
            .join(App, App.id == WorkflowToolProvider.app_id)
            .where(
                WorkflowToolProvider.tenant_id == tenant_id,
                WorkflowToolProvider.id.in_(ids),
                App.tenant_id == tenant_id,
                app_quota_disabled(),
            )
        ).all()
    )
