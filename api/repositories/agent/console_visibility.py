"""Resolve the target of an authorized Agent operation without losing its quota state."""

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from domain.app_quota import ResourceKind
from models.agent import Agent, AgentScope, AgentStatus
from repositories.app.availability import agent_quota_disabled
from services.app.console_service import ConsoleResourceQuotaDisabledError


def find_console_agent(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    scope: AgentScope | None = None,
    include_archived: bool = False,
    for_update: bool = False,
) -> Agent | None:
    """Resolve a tenant-owned Agent without changing the operation's lifecycle or locking rules."""
    statement = select(Agent)
    if scope is not None:
        statement = statement.where(Agent.scope == scope)
    if for_update:
        statement = statement.with_for_update()
    return read_console_agent_projection(
        session, statement, tenant_id=tenant_id, agent_id=agent_id, include_archived=include_archived
    )


def read_console_agent_pair[T](session: Session, statement: Select[tuple[Agent, T]]) -> tuple[Agent, T] | None:
    """Read a tenant-scoped, non-archived Agent and its target, rejecting quota locks in the same query.

    A missing Agent returns None. Check the owner even when an inline runtime App has yet to be created.
    """
    row = session.execute(statement.add_columns(agent_quota_disabled())).one_or_none()
    if row is None:
        return None
    agent, target, disabled = row
    if disabled:
        raise ConsoleResourceQuotaDisabledError(ResourceKind.ROSTER_AGENT)
    return agent, target


def read_console_agent_projection[T](
    session: Session,
    projection: Select[tuple[T]],
    *,
    tenant_id: str,
    agent_id: str,
    include_archived: bool = False,
    include_disabled: bool = False,
) -> T | None:
    """Scope a single-value projection that selects from or joins Agent before reporting disablement."""
    visible = projection.where(Agent.tenant_id == tenant_id, Agent.id == agent_id)
    if not include_archived:
        visible = visible.where(Agent.status != AgentStatus.ARCHIVED)
    if include_disabled:
        return session.scalar(visible)
    row = session.execute(visible.add_columns(agent_quota_disabled())).first()
    if row is None:
        return None
    target, disabled = row
    if disabled:
        raise ConsoleResourceQuotaDisabledError(ResourceKind.ROSTER_AGENT)
    return target
