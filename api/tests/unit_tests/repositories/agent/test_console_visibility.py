"""Agent lookups must use the same visibility rules for identity and ORM reads."""

import pytest
from sqlalchemy.orm import Session

from models.agent import AgentScope, AgentStatus
from repositories.agent.console_visibility import console_agent_exists, find_console_agent
from services.app.console_service import ConsoleResourceQuotaDisabledError
from tests.helpers.unit.agent_model_factories import make_test_agent


def test_archived_agent_requires_explicit_historical_lookup(sqlite_session: Session) -> None:
    agent = make_test_agent()
    agent.status = AgentStatus.ARCHIVED
    sqlite_session.add(agent)
    sqlite_session.commit()
    sqlite_session.expunge_all()

    assert not console_agent_exists(sqlite_session, tenant_id=agent.tenant_id, agent_id=agent.id)
    assert find_console_agent(sqlite_session, tenant_id=agent.tenant_id, agent_id=agent.id) is None
    assert console_agent_exists(sqlite_session, tenant_id=agent.tenant_id, agent_id=agent.id, include_archived=True)
    assert not sqlite_session.identity_map
    loaded = find_console_agent(sqlite_session, tenant_id=agent.tenant_id, agent_id=agent.id, include_archived=True)
    assert loaded is not None
    assert loaded.status == AgentStatus.ARCHIVED


def test_quota_is_checked_only_for_the_requested_tenant_and_scope(sqlite_session: Session) -> None:
    agent = make_test_agent()
    agent.status = AgentStatus.DISABLED
    sqlite_session.add(agent)
    sqlite_session.commit()

    assert not console_agent_exists(sqlite_session, tenant_id="other", agent_id=agent.id)
    assert (
        find_console_agent(sqlite_session, tenant_id=agent.tenant_id, agent_id=agent.id, scope=AgentScope.WORKFLOW_ONLY)
        is None
    )
    with pytest.raises(ConsoleResourceQuotaDisabledError):
        console_agent_exists(sqlite_session, tenant_id=agent.tenant_id, agent_id=agent.id, include_archived=True)
    with pytest.raises(ConsoleResourceQuotaDisabledError):
        find_console_agent(sqlite_session, tenant_id=agent.tenant_id, agent_id=agent.id, for_update=True)
