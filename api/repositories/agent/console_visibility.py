"""Resolve the target of an authorized Agent operation without losing its quota state."""

from enum import StrEnum

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from domain.app_quota import ResourceKind
from models.agent import Agent, AgentScope, AgentStatus
from models.model import App
from repositories.app.availability import agent_quota_disabled
from services.app.console_service import ConsoleDisabledResourceIdentity, ConsoleResourceQuotaDisabledError


def _icon_type_value(value: str | StrEnum | None) -> str | None:
    if isinstance(value, StrEnum):
        return value.value
    return value


def _agent_identity(agent: Agent, fallback_app: object = None) -> ConsoleDisabledResourceIdentity:
    icon_type = _icon_type_value(agent.icon_type)
    icon = agent.icon
    icon_background = agent.icon_background
    if isinstance(fallback_app, App):
        if icon_type is None and icon is None:
            icon_type = _icon_type_value(fallback_app.icon_type)
            icon = fallback_app.icon
        if icon_background is None:
            icon_background = fallback_app.icon_background
    return ConsoleDisabledResourceIdentity(
        id=agent.id,
        name=agent.name,
        icon_type=icon_type,
        icon=icon,
        icon_background=icon_background,
    )


def _disabled_agent_error(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    loaded: object,
) -> ConsoleResourceQuotaDisabledError:
    if isinstance(loaded, Agent):
        return ConsoleResourceQuotaDisabledError(ResourceKind.ROSTER_AGENT, resource=_agent_identity(loaded))
    meta = session.execute(
        select(Agent.id, Agent.name, Agent.icon_type, Agent.icon, Agent.icon_background).where(
            Agent.tenant_id == tenant_id,
            Agent.id == agent_id,
        )
    ).first()
    if meta is None:
        return ConsoleResourceQuotaDisabledError(ResourceKind.ROSTER_AGENT)
    return ConsoleResourceQuotaDisabledError(
        ResourceKind.ROSTER_AGENT,
        resource=ConsoleDisabledResourceIdentity(
            id=meta.id,
            name=meta.name,
            icon_type=_icon_type_value(meta.icon_type),
            icon=meta.icon,
            icon_background=meta.icon_background,
        ),
    )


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
        raise ConsoleResourceQuotaDisabledError(ResourceKind.ROSTER_AGENT, resource=_agent_identity(agent, target))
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
        raise _disabled_agent_error(session, tenant_id=tenant_id, agent_id=agent_id, loaded=target)
    return target
