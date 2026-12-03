"""Primary database projection and monotonic persistence for logical quota resources.

Invariants:
- Eligible Apps are non-universal rows with ``mode != agent``.
- Eligible Roster Agents are non-archived ``dify_agent`` rows with ``scope == roster``.
  External A2A Agents and workflow-only Agents are always excluded.
- Persisting ``last_run_at`` is strictly monotonic and never changes ``updated_at``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind, RunStart
from models.agent import Agent, AgentKind, AgentScope, AgentStatus
from models.model import App, AppMode


def _eligible(model: type[Agent] | type[App]) -> sa.ColumnElement[bool]:
    if model is App:
        return sa.and_(App.is_universal.is_(False), App.mode != AppMode.AGENT)
    return sa.and_(
        Agent.agent_kind == AgentKind.DIFY_AGENT,
        Agent.scope == AgentScope.ROSTER,
        Agent.status != AgentStatus.ARCHIVED,
    )


def _collapse_latest(batch: Sequence[RunStart], kind: ResourceKind) -> list[dict[str, object]]:
    """Collapse duplicate keys in one batch to their newest start, sorted to prevent lock inversion."""
    latest: dict[tuple[str, str], RunStart] = {}
    for item in batch:
        if item.resource.kind == kind:
            key = (item.tenant_id, item.resource.id)
            previous = latest.get(key)
            if previous is None or item.started_at > previous.started_at:
                latest[key] = item
    return [
        {"owner": latest[key].tenant_id, "resource_id": latest[key].resource.id, "started": latest[key].started_at}
        for key in sorted(latest)
    ]


class AppRunRecencyRepository:
    """SQLAlchemy adapter implementing ``RunRecencyStore`` against the primary database."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def candidates(self, tenant_id: str) -> list[QuotaCandidate]:
        """Read one unbounded UNION snapshot of eligible resources in a fresh transaction.

        Precondition: Called after reading the tenant's pending buffer snapshot.
        Postcondition: Returns all eligible Apps and native Roster Agents for
        ``tenant_id`` (including disabled resources, excluding External Agents,
        Universal Apps, workflow-only Agents, and ``mode=agent`` runtime rows).
        """

        def projection(model: type[Agent] | type[App], kind: ResourceKind):
            return sa.select(
                sa.literal(kind.value),
                model.id,
                sa.type_coerce(model.status, sa.String),
                model.last_run_at,
                model.updated_at,
                model.created_at,
            ).where(model.tenant_id == tenant_id, _eligible(model))

        statement = projection(App, ResourceKind.APP).union_all(projection(Agent, ResourceKind.ROSTER_AGENT))
        with self._sessions.begin() as session:
            return [
                QuotaCandidate(ResourceKey(ResourceKind(kind), id_), str(status), last, updated, created)
                for kind, id_, status, last, updated, created in session.execute(statement)
            ]

    def persist(self, batch: Sequence[RunStart]) -> None:
        """Commit monotonic, tenant-scoped ``last_run_at`` updates in one short transaction.

        Precondition: ``batch`` entries contain naive UTC ``started_at`` values.
        Postcondition: For every eligible existing row whose ``last_run_at`` is
        NULL or older than ``started_at``, ``last_run_at`` advances while
        ``updated_at`` remains unchanged. Deleted, archived, foreign, or
        ineligible resources are silently skipped without inserting rows.
        """
        if not batch:
            return
        with self._sessions.begin() as session:
            for kind, model in ((ResourceKind.APP, App), (ResourceKind.ROSTER_AGENT, Agent)):
                params = _collapse_latest(batch, kind)
                if params:
                    started = sa.bindparam("started", type_=model.last_run_at.type)
                    statement = (
                        sa.update(model)
                        .where(
                            model.tenant_id == sa.bindparam("owner"),
                            model.id == sa.bindparam("resource_id"),
                            _eligible(model),
                            sa.or_(model.last_run_at.is_(None), model.last_run_at < started),
                        )
                        .values(last_run_at=started, updated_at=model.updated_at)
                    )
                    # Core executemany: avoids ORM bulk-by-PK mode, and explicit self-assignment
                    # suppresses SQLAlchemy's onupdate=current_timestamp().
                    session.connection().execute(statement, params)
