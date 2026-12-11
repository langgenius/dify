"""Exercise the dedicated task runtime in a fresh interpreter and isolated DB."""

import os
import subprocess
import sys
from pathlib import Path


def test_external_agent_worker_bootstrap_and_real_empty_drain(tmp_path: Path) -> None:
    """The broker parent stays lean; child reconstruction binds the actual task services.

    The subprocess uses an empty SQLite schema and local storage, not production
    credentials or broker connections. The real task wrapper and scanner run,
    and workflow wake publication keeps the existing task name and queue.
    """
    api_root = Path(__file__).resolve().parents[2]
    probe = """
import os
import sys
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from flask import has_app_context
from kombu.simple import SimpleQueue
from sqlalchemy import select
from external_agent_celery_entrypoint import app, celery, process_local_celery

celery.loader.import_default_modules()
assert celery.conf.imports == ("tasks.external_agent_task",)
assert not celery.conf.beat_schedule
assert set(app.extensions) == {"external_agent_worker", "celery"}
assert not app.blueprints
assert "extensions.ext_application_services" not in sys.modules
assert "core.workflow.node_factory" not in sys.modules
assert "extensions.ext_storage" not in sys.modules

# Reproduce child reconstruction with a real local database; no remote I/O.
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {}
assert process_local_celery(os.getpid()) is celery
assert "external_agent_task_services" not in app.extensions
assert process_local_celery(-1) is celery
assert os.environ["FORKED_BY_MULTIPROCESSING"] == "1"
assert "extensions.ext_application_services" not in sys.modules
assert "core.workflow.node_factory" not in sys.modules
assert "adapters.external_agents.workflow_node" not in sys.modules
assert "tasks.app_generate" not in sys.modules
assert not app.blueprints
assert all(name.startswith(("celery.", "tasks.external_agent_task.")) for name in celery.tasks)

from extensions.ext_database import db
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.agent import Agent, AgentScope, AgentSource, AgentKind
from models.base import TypeBase
from models.model import App, EndUser
from models.external_agent import (
    ExternalAgentInvocation, ExternalAgentCommand, ExternalAgentHead, ExternalAgentConnectionRevision,
    ExternalAgentContextSlot, ExternalAgentFileLease, ExternalWorkflowBudget,
)
from models.external_agent_trace import ExternalAgentDataTombstone
from core.db.session_factory import get_session_maker
from services.external_agents.contracts import ExternalOrigin
from services.external_agents.runtime_contracts import RuntimeScope, InvocationDraft, ExecutionIdentity, WaitPolicy
from external_agent_worker_app import external_agent_task_services
from extensions.application_services.external_agents import _resume_from_worker

with app.app_context():
    tables = (
        Account, Tenant, TenantAccountJoin, App, EndUser, Agent, ExternalAgentHead, ExternalAgentConnectionRevision,
        ExternalAgentInvocation, ExternalAgentCommand, ExternalAgentContextSlot, ExternalAgentFileLease,
        ExternalWorkflowBudget, ExternalAgentDataTombstone,
    )
    TypeBase.metadata.create_all(db.engine, tables=[model.__table__ for model in tables])
    services = external_agent_task_services()
    assert process_local_celery(-1) is celery
    assert external_agent_task_services() is services

drain = celery.tasks["tasks.external_agent_task.drain_external_commands"]
assert drain.soft_time_limit == 100 and drain.time_limit == 110
assert celery.tasks["tasks.external_agent_task.maintain_external_agents"].time_limit == 110
assert drain.apply(throw=True).successful()
assert not has_app_context()

# Real expired deadline, using the normal persisted owner and command lease.
# The dedicated worker must resolve the same services without a remote Send.
now = datetime.now(UTC) - timedelta(minutes=5)
sessions = get_session_maker()
with sessions.begin() as session:
    tenant = Tenant(name="external-worker-test")
    account = Account(name="owner", email="external-worker-test@example.invalid")
    session.add_all((tenant, account))
    session.flush()
    scope = RuntimeScope(tenant_id=tenant.id, initiator_id=account.id, app_id=None, origin=ExternalOrigin.OVERVIEW_TEST)
    session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER))
    agent = Agent(tenant_id=tenant.id, name="External", scope=AgentScope.ROSTER, source=AgentSource.ROSTER,
                  agent_kind=AgentKind.EXTERNAL_A2A)
    session.add(agent)
    session.flush()
    agent_id = agent.id
    revision = ExternalAgentConnectionRevision(
        id=str(uuid4()), tenant_id=tenant.id, agent_id=agent_id, endpoint="https://example.invalid/a2a",
        interface_url="https://example.invalid/a2a", auth_type="none", credential_ciphertext=None,
        agent_card={"defaultInputModes": ["text/plain"]}, capabilities={}, fingerprint="a" * 64,
        auth_check="not_exercised", created_by=account.id, verified_at=now.replace(tzinfo=None),
    )
    session.add(revision)
    session.add(ExternalAgentHead(agent_id=agent_id, tenant_id=tenant.id, active_connection_revision_id=revision.id))
value = services.repository.create(scope, InvocationDraft(
    invocation_id=str(uuid4()), agent_id=agent_id, message_id=str(uuid4()),
    identity=ExecutionIdentity(execution_id=str(uuid4()), node_id="test", frame_id="root"),
    parts=({"text": "Task"},), test_generation=1, job={"page_session_id": "test", "input_lease_ids": []},
    policy=WaitPolicy(wait_seconds=60), logical_deadline=now + timedelta(seconds=60),
), now=now)
with sessions() as session:
    command_id = session.scalars(select(ExternalAgentCommand.id).where(
        ExternalAgentCommand.invocation_id == value.id,
        ExternalAgentCommand.kind == "deadline",
    )).one()
execute = celery.tasks["tasks.external_agent_task.execute_external_command"]
assert execute.apply(args=(asdict(scope), command_id), throw=True).successful()
result = services.repository.get(scope, value.id)
assert result.local_state in {"failed", "ended", "stopped"}
assert result.dispatched_at is None and result.remote_task_id is None

_resume_from_worker("test-run")
with celery.connection_for_write() as connection, SimpleQueue(connection, "workflow_based_app_execution") as inbox:
    message = inbox.get(block=False)
    assert message.headers["task"] == "resume_app_execution"
    assert message.payload[1] == {"payload": {"workflow_run_id": "test-run"}}
    message.ack()
assert "tasks.app_generate" not in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=api_root,
        env={
            **os.environ,
            "SECRET_KEY": "external-worker-test",
            "STORAGE_TYPE": "local",
            "STORAGE_LOCAL_PATH": str(tmp_path),
            "CELERY_BROKER_URL": "memory://",
            "CELERY_BACKEND": "disabled",
            "DISABLE_TELEMETRY": "true",
            "ENABLE_OTEL": "false",
            "SENTRY_DSN": "",
            "REDIS_USE_SENTINEL": "false",
            "REDIS_USE_CLUSTERS": "false",
            "CELERY_USE_SENTINEL": "false",
            "KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED": "false",
            "LOG_FILE": "",
        },
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
