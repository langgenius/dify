"""Redis throttle gate and SQLAlchemy persistence for App and Roster Agent recency.

Invariants:
- Eligible Apps are non-universal rows with ``mode != agent``.
- Eligible Roster Agents are non-archived ``dify_agent`` rows with ``scope == roster``.
  External A2A Agents and workflow-only Agents are always excluded.
- Updating ``last_run_at`` is strictly monotonic and never changes ``updated_at``.
"""

from collections.abc import Callable
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind
from extensions.ext_redis import RedisClientWrapper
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


class RedisRunRecencyThrottle:
    """Short-TTL ``SET NX EX`` gate limiting SQL writes and CDC invalidations per resource."""

    def __init__(self, redis: RedisClientWrapper, *, ttl_seconds: Callable[[], int] | int = 300) -> None:
        self._redis = redis
        self._ttl_seconds = ttl_seconds

    def acquire(self, tenant_id: str, resource: ResourceKey) -> bool:
        ttl = self._ttl_seconds() if callable(self._ttl_seconds) else self._ttl_seconds
        if ttl <= 0:
            return True
        key = f"app_run_recency:{tenant_id}:{resource.kind.value}:{resource.id}"
        return bool(self._redis.set(key, "1", ex=ttl, nx=True))


class AppRunRecencyRepository:
    """SQLAlchemy adapter implementing ``RunRecencyStore`` against the primary database."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def candidates(self, tenant_id: str) -> list[QuotaCandidate]:
        """Read one unbounded UNION snapshot of eligible resources in a fresh transaction.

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

    def touch(self, tenant_id: str, resource: ResourceKey, started_at: datetime) -> None:
        """Advance ``last_run_at`` monotonically for one eligible row without changing ``updated_at``.

        Precondition: ``started_at`` is a naive UTC datetime.
        Postcondition: If the eligible row exists and its ``last_run_at`` is NULL
        or older than ``started_at``, ``last_run_at`` advances while ``updated_at``
        remains unchanged. Deleted, archived, foreign, or ineligible rows are
        silently ignored.
        """
        model: type[Agent] | type[App] = App if resource.kind == ResourceKind.APP else Agent
        statement = (
            sa.update(model)
            .where(
                model.tenant_id == tenant_id,
                model.id == resource.id,
                _eligible(model),
                sa.or_(model.last_run_at.is_(None), model.last_run_at < started_at),
            )
            # Explicit self-assignment suppresses SQLAlchemy's onupdate=current_timestamp().
            .values(last_run_at=started_at, updated_at=model.updated_at)
        )
        with self._sessions.begin() as session:
            session.execute(statement)
