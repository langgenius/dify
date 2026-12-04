"""SQL visibility predicate shared by Console app persistence adapters."""

from sqlalchemy import ColumnElement, and_, exists, or_

from models.agent import Agent, AgentScope
from models.model import App, AppMode


def console_visible_condition() -> ColumnElement[bool]:
    """Exclude internal runtime backing Apps, including those of archived Agents.

    A Roster Agent with a public App still owns that App through `app_id`.
    A backing-only Agent App is infrastructure for execution and logs.
    """
    backs_hidden_agent = exists().where(
        Agent.tenant_id == App.tenant_id,
        Agent.backing_app_id == App.id,
        or_(
            Agent.scope == AgentScope.WORKFLOW_ONLY,
            and_(Agent.scope == AgentScope.ROSTER, or_(Agent.app_id.is_(None), Agent.app_id != App.id)),
        ),
    )
    return or_(App.mode != AppMode.AGENT, ~backs_hidden_agent)
