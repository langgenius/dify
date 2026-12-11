"""SQL visibility predicate shared by Console app persistence adapters."""

from sqlalchemy import ColumnElement, Select, exists, or_, select
from sqlalchemy.orm import Session, scoped_session

from models.agent import APP_BACKED_AGENT_SOURCES, Agent, AgentScope, AgentStatus
from models.enums import AppStatus
from models.model import App, AppMode
from repositories.app.availability import app_quota_disabled
from services.app.console_service import ConsoleResourceQuotaDisabledError


def console_visible_condition() -> ColumnElement[bool]:
    """Exclude workflow-only Agents' runtime backing Apps, including archived Agents.

    Console must address these Apps through their owning workflow.
    """
    backs_workflow_only_agent = exists().where(
        Agent.tenant_id == App.tenant_id,
        Agent.backing_app_id == App.id,
        Agent.scope == AgentScope.WORKFLOW_ONLY,
    )
    return or_(App.mode != AppMode.AGENT, ~backs_workflow_only_agent)


def resolve_console_app[T](
    session: Session | scoped_session,
    projection: Select[tuple[T]],
    *,
    workspace_id: str,
    app_id: str,
    include_disabled: bool = False,
) -> T | None:
    """Classify availability only for Apps visible to this operation, in the resource read itself."""
    archived_owner = exists().where(
        Agent.tenant_id == App.tenant_id,
        Agent.app_id == App.id,
        Agent.scope == AgentScope.ROSTER,
        Agent.source.in_(APP_BACKED_AGENT_SOURCES),
        Agent.status == AgentStatus.ARCHIVED,
    )
    visible = projection.where(
        App.id == app_id,
        App.tenant_id == workspace_id,
        App.status.in_((AppStatus.NORMAL, AppStatus.DISABLED)),
        console_visible_condition(),
        or_(App.mode != AppMode.AGENT, ~archived_owner),
    )
    if include_disabled:
        return session.scalar(visible)
    row = session.execute(visible.add_columns(app_quota_disabled())).first()
    if row is None:
        return None
    item, disabled = row
    if disabled:
        raise ConsoleResourceQuotaDisabledError("app")
    return item


def console_app_is_usable(session: Session, *, workspace_id: str, app_id: str) -> bool:
    """A parent-resource precheck for operations whose projection cannot return the App."""
    return resolve_console_app(session, select(App.id), workspace_id=workspace_id, app_id=app_id) is not None
