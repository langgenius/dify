"""Resolve the target of an authorized Agent operation without losing its quota state."""

from sqlalchemy import Select
from sqlalchemy.orm import Session

from domain.app_quota import ResourceKind
from repositories.app.availability import agent_quota_disabled
from services.app.console_service import ConsoleResourceQuotaDisabledError


def resolve_console_agent[T](session: Session, scoped_target: Select[tuple[T]]) -> T | None:
    """Use the operation's tenant, scope and lifecycle filters before reporting disablement."""
    row = session.execute(scoped_target.add_columns(agent_quota_disabled())).first()
    if row is None:
        return None
    target, disabled = row
    if disabled:
        raise ConsoleResourceQuotaDisabledError(ResourceKind.ROSTER_AGENT)
    return target
