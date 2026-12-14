from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from enums.agent import WorkflowAgentBindingType
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from machinery.context import RequestContext
from models.agent import Agent, AgentConfigSnapshot, AgentScope, AgentSource, AgentStatus, WorkflowAgentNodeBinding
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.model import AppMode
from models.workflow import Workflow, WorkflowDebugReservation, WorkflowRun
from repositories.workflow.debug_reservation_repository import WorkflowDebugReservationRepository
from repositories.workflow.execution_write_repository import WorkflowExecutionWriteRepository
from services.errors.app import WorkflowNotFoundError
from services.errors.workflow_service import (
    WorkflowDebugReservationAlreadyClaimedError,
    WorkflowDebugReservationExpiredError,
)
from tests.helpers.unit.model_factories import make_app, make_workflow
from tests.unit_tests.workflow_execution import set_debug_deadline


def test_trigger_reservation_owns_frozen_bindings_until_worker_cleanup(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sessions = sqlite_session_factory
    repo = WorkflowDebugReservationRepository(sessions)
    ctx = RequestContext(request_id="request", trace_id=None, account_id="editor", active_workspace_id="tenant")
    with sessions.begin() as session:
        session.add(make_app(app_id="app", tenant_id="tenant", mode=AppMode.WORKFLOW))
    with pytest.raises(WorkflowNotFoundError):
        repo.reserve_trigger_debug(ctx, "app")
    with sessions.begin() as session:
        session.add(make_workflow(workflow_id="workflow", tenant_id="tenant", app_id="app"))
    _, empty = repo.reserve_trigger_debug(ctx, "app")
    assert empty.execution_id is None
    with sessions.begin() as session:
        session.add_all(
            [
                Agent(
                    id="agent",
                    tenant_id="tenant",
                    name="Inline",
                    scope=AgentScope.WORKFLOW_ONLY,
                    source=AgentSource.WORKFLOW,
                    status=AgentStatus.ACTIVE,
                ),
                AgentConfigSnapshot(
                    id="snapshot", tenant_id="tenant", agent_id="agent", version=1, config_snapshot=AgentSoulConfig()
                ),
                WorkflowAgentNodeBinding(
                    id="binding",
                    tenant_id="tenant",
                    app_id="app",
                    workflow_id="workflow",
                    workflow_version=Workflow.VERSION_DRAFT,
                    node_id="agent-node",
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                    agent_id="agent",
                    current_snapshot_id="snapshot",
                    node_job_config=WorkflowNodeJobConfig(workflow_prompt="Look up the answer"),
                ),
            ]
        )
    _, snapshot = repo.reserve_trigger_debug(ctx, "app")
    run_id = snapshot.execution_id
    assert run_id is not None
    assert snapshot.graph_dict["_agent_bindings"]["bindings"]["agent-node"]["current_snapshot_id"] == "snapshot"
    owner = {"tenant_id": "tenant", "app_id": "app", "workflow_id": "workflow", "execution_id": run_id}
    now = naive_utc_now()
    assert not repo.renew(**owner, now=now)
    assert repo.expire(run_id, now) is None
    with sessions.begin() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        assert repo.claim(session, run, now)
        with pytest.raises(WorkflowDebugReservationAlreadyClaimedError):
            repo.claim(session, run, now)
    assert repo.renew(**owner, now=now)
    writer = WorkflowExecutionWriteRepository(sessions)
    assert writer.finish(**owner, cancel=True) is None
    assert writer.finish(tenant_id="foreign", app_id="app", workflow_id="workflow", execution_id=run_id) is None
    with sessions.begin() as session:
        set_debug_deadline(session, run_id, now - timedelta(seconds=1))
    assert not repo.renew(**owner, now=now)
    expired = repo.expire(run_id, now)
    assert expired is not None
    assert expired.execution_id == run_id
    with sessions() as session:
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        assert run.status == WorkflowExecutionStatus.FAILED
        assert not repo.claim(session, run, now)
    repo.complete_cleanup(**owner, delete_unstarted=False)
    with sessions() as session:
        assert session.get(WorkflowRun, run_id) is not None
        assert session.get(WorkflowDebugReservation, run_id) is None
        assert (
            session.scalar(select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.workflow_id == run_id))
            is None
        )
        assert session.get(WorkflowAgentNodeBinding, "binding") is not None
    assert repo.expire(run_id, now) is None

    _, abandoned = repo.reserve_trigger_debug(ctx, "app")
    assert abandoned.execution_id is not None
    abandoned_id = abandoned.execution_id
    with sessions.begin() as session:
        set_debug_deadline(session, abandoned_id, now - timedelta(seconds=1))
        run = session.get(WorkflowRun, abandoned_id)
        assert run is not None
        with pytest.raises(WorkflowDebugReservationExpiredError):
            repo.claim(session, run, now)

    abandoned_owner = {**owner, "execution_id": abandoned_id}
    assert writer.finish(**abandoned_owner, cancel=True) == WorkflowExecutionStatus.STOPPED
    assert not repo.renew(**abandoned_owner, now=now)
    repo.complete_cleanup(**abandoned_owner, delete_unstarted=True)
    with sessions() as session:
        assert session.get(WorkflowRun, abandoned_id) is None
    assert repo.expire(abandoned_id, now) is None
