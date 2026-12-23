"""Check external IDs at the last boundary before native UUID binds."""

from typing import Never
from uuid import uuid4

from sqlalchemy import Select, event
from sqlalchemy.orm import ORMExecuteState, Session

from models.agent import AgentStatus
from models.enums import AppStatus
from models.model import AppMode
from models.tools import WorkflowToolProvider
from repositories.app.availability import (
    AppAvailabilityStatus,
    app_availability_status,
    app_availability_status_in_session,
    classify_app_row_availability_in_session,
    find_disabled_workflow_tool_provider_ids,
    load_roster_agent_availability,
    load_workflow_tool_availability,
)
from tests.helpers.unit.agent_model_factories import make_test_agent
from tests.helpers.unit.model_factories import make_app


def _unexpected_session() -> Never:
    raise AssertionError("An invalid App ID must not open a session")


def test_invalid_references_never_execute_sql() -> None:
    invalid = ["absent", "not-a-uuid", "", " "]
    # An unbound session cannot run any SELECT, even on SQLite.
    with Session() as session:
        assert find_disabled_workflow_tool_provider_ids(session, tenant_id="tenant", provider_ids=invalid) == set()
        assert load_workflow_tool_availability(session, tenant_id="tenant", provider_ids=invalid) == {}
        assert load_roster_agent_availability(session, tenant_id="tenant", agent_ids=invalid) == {}
        for ref in invalid:
            assert app_availability_status("tenant", ref, sessions=_unexpected_session) == AppAvailabilityStatus.MISSING
            assert (
                app_availability_status_in_session(session, tenant_id="tenant", app_id=ref)
                == AppAvailabilityStatus.MISSING
            )
            assert (
                classify_app_row_availability_in_session(
                    session, tenant_id="tenant", app_id=ref, status=AppStatus.NORMAL, mode=AppMode.AGENT
                )
                == AppAvailabilityStatus.MISSING
            )


def test_mixed_references_bind_only_canonical_ids(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    app = make_app(app_id=str(uuid4()), tenant_id=tenant_id, mode=AppMode.WORKFLOW, status=AppStatus.DISABLED)
    tool = WorkflowToolProvider(
        tenant_id=tenant_id,
        app_id=app.id,
        user_id=str(uuid4()),
        name="search",
        label="Search",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    agent = make_test_agent(agent_id=str(uuid4()), tenant_id=tenant_id)
    agent.created_by = agent.updated_by = str(uuid4())
    agent.status = AgentStatus.DISABLED
    sqlite_session.add_all([app, tool, agent])
    sqlite_session.flush()
    batches: list[list[str]] = []

    def capture(state: ORMExecuteState) -> None:
        statement = state.statement
        assert isinstance(statement, Select)
        for key, value in statement.compile().params.items():
            if key.startswith("id_") and isinstance(value, list):
                batches.append(value)

    event.listen(sqlite_session, "do_orm_execute", capture)
    try:
        references = ["absent", tool.id.upper(), tool.id, " "]
        assert find_disabled_workflow_tool_provider_ids(
            sqlite_session,
            tenant_id=tenant_id,
            provider_ids=references,
        ) == {tool.id}
        tools = load_workflow_tool_availability(sqlite_session, tenant_id=tenant_id, provider_ids=references)
        agents = load_roster_agent_availability(
            sqlite_session,
            tenant_id=tenant_id,
            agent_ids=["absent", agent.id.replace("-", ""), "bad"],
        )
        assert tools[tool.id].status == AppAvailabilityStatus.DISABLED
        assert agents[agent.id].status == AppAvailabilityStatus.DISABLED
        assert (
            app_availability_status_in_session(sqlite_session, tenant_id=tenant_id, app_id=app.id.upper())
            == AppAvailabilityStatus.DISABLED
        )
        assert batches == [[tool.id], [tool.id], [agent.id]]
    finally:
        event.remove(sqlite_session, "do_orm_execute", capture)
