"""Verify archived Agent purge locking on PostgreSQL."""

from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from models.agent import Agent, AgentScope, AgentSource, AgentStatus
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository


def test_purge_locks_agent_before_deleting_dependencies(db_session_with_containers: Session) -> None:
    """A second transaction cannot lock the Agent until purge commits, and replay is a no-op."""
    sessions = sessionmaker(bind=db_session_with_containers.get_bind())
    tenant_id = str(uuid4())
    with sessions.begin() as session:
        agent = Agent(
            tenant_id=tenant_id,
            name="Archived Agent",
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            status=AgentStatus.ARCHIVED,
        )
        session.add(agent)
        session.flush()
        agent_id = agent.id

    checked_lock = False
    competing_lock = select(Agent.id).where(Agent.id == agent_id).with_for_update(nowait=True)

    def verify_lock_before_delete(state: ORMExecuteState) -> None:
        """Probe the Agent lock from an independent transaction before the first DELETE."""
        nonlocal checked_lock
        if state.is_delete and not checked_lock:
            with (
                sessions() as peer,
                pytest.raises(OperationalError, match="could not obtain lock|could not be acquired immediately"),
            ):
                peer.scalar(competing_lock)
            checked_lock = True

    repo = AgentResourceCollectionRepository(session_factory=sessions)
    event.listen(sessions, "do_orm_execute", verify_lock_before_delete)
    try:
        repo.purge_archived_agents(tenant_id=tenant_id, agent_ids=[agent_id])
    finally:
        event.remove(sessions, "do_orm_execute", verify_lock_before_delete)

    assert checked_lock
    repo.purge_archived_agents(tenant_id=tenant_id, agent_ids=[agent_id])
    with sessions() as session:
        assert session.get(Agent, agent_id) is None
