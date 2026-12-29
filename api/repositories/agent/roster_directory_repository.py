"""Read-only queries for the directory of standalone Agents."""

from collections.abc import Collection
from typing import override

from sqlalchemy import Select, func, or_, select
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session, sessionmaker

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from libs.helper import escape_like_pattern
from libs.pagination import PaginatedResult
from machinery.context import RequestContext
from machinery.scope import UNRESTRICTED
from models.agent import Agent, AgentScope, AgentStatus
from models.model import App
from repositories.agent.agent_app_queries import roster_agent_apps_statement
from services.agent.roster_directory import RosterAgentQuery, RosterAgentStore, RosterAgentSummary


def _summaries(tenant_id: str) -> Select[tuple[Agent, App, bool]]:
    return roster_agent_apps_statement(tenant_id=tenant_id).add_columns(workflow_callable_active_snapshot_filter())


def _summary(row: Row[tuple[Agent, App, bool]]) -> RosterAgentSummary:
    agent, app, published = row
    return RosterAgentSummary(
        agent_id=agent.id,
        app_id=app.id,
        name=app.name,
        description=app.description,
        role=agent.role,
        published=bool(published),
        draft_is_live=bool(published) and agent.active_config_is_published,
        updated_at=app.updated_at,
        service_api_enabled=app.enable_api,
    )


class RosterDirectoryRepository(RosterAgentStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def list_roster_agents(
        self, context: RequestContext, query: RosterAgentQuery, *, accessible_agent_ids: set[str] | None
    ) -> PaginatedResult[RosterAgentSummary]:
        statement = _summaries(context.active_workspace_id)
        if accessible_agent_ids is not None:
            statement = statement.where(
                or_(App.maintainer == context.account_id, Agent.id.in_(sorted(accessible_agent_ids)))
            )
        if context.personal_app_ids is not UNRESTRICTED:
            statement = statement.where(App.id.in_(sorted(context.personal_app_ids)))
        if query.name:
            statement = statement.where(App.name.ilike(f"%{escape_like_pattern(query.name)}%", escape="\\"))
        if query.published is not None:
            published = workflow_callable_active_snapshot_filter()
            statement = statement.where(published if query.published else ~published)
        if query.app_ids is not None:
            statement = statement.where(App.id.in_(sorted(query.app_ids)))
        if query.agent_ids is not None:
            statement = statement.where(Agent.id.in_(sorted(query.agent_ids)))
        page = (
            statement.order_by(App.created_at.desc(), App.id).limit(query.limit).offset((query.page - 1) * query.limit)
        )
        with self._session_factory() as session:
            total = session.scalar(select(func.count()).select_from(statement.with_only_columns(App.id).subquery()))
            rows = session.execute(page).all()
            return PaginatedResult(
                items=[_summary(row) for row in rows], total=total or 0, page=query.page, per_page=query.limit
            )

    @override
    def find_roster_agent(self, *, tenant_id: str, app_id: str) -> RosterAgentSummary | None:
        with self._session_factory() as session:
            row = session.execute(_summaries(tenant_id).where(App.id == app_id).limit(1)).one_or_none()
            return _summary(row) if row is not None else None

    @override
    def callable_agent_ids(self, *, tenant_id: str, agent_ids: Collection[str]) -> set[str]:
        statement = select(Agent.id).where(
            Agent.tenant_id == tenant_id,
            Agent.id.in_(sorted(agent_ids)),
            Agent.scope == AgentScope.ROSTER,
            Agent.status == AgentStatus.ACTIVE,
            workflow_callable_active_snapshot_filter(),
        )
        with self._session_factory() as session:
            return set(session.scalars(statement))
