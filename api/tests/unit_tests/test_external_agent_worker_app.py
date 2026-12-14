"""Exercise the dedicated task runtime in a fresh interpreter and isolated DB."""

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
import redis
from celery import Celery
from celery.contrib.testing.app import TestApp, setup_default_app
from kombu.simple import SimpleQueue

from adapters.external_agents.secret_codec import WorkspaceExternalSecretCodec
from configs import dify_config
from context import execution_context
from core.db import session_factory
from dify_app import DifyApp
from extensions import (
    ext_celery,
    ext_database,
    ext_key_provider,
    ext_logging,
    ext_logstore,
    ext_otel,
    ext_redis,
    ext_timezone,
    ext_warnings,
)
from extensions.application_services.external_agents import _resume_from_worker, _TaskObservationAccess
from extensions.ext_database import db
from extensions.ext_storage import storage
from extensions.otel import runtime as otel_runtime
from external_agent_worker_app import (
    create_external_agent_worker_app,
    external_agent_task_services,
    initialize_external_agent_task_runtime,
)
from libs import rsa
from machinery.context import RequestContext
from models.account import Tenant
from models.base import TypeBase
from services.external_agents.observability import InvocationObservationOwner, ObservationAccessDeniedError
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.redis_commands import RedisCommandEmulator
from tests.helpers.unit.worker_bootstrap import preserve_worker_bootstrap_state


def test_ordinary_app_cannot_initialize_dedicated_runtime() -> None:
    app = DifyApp("ordinary")
    with pytest.raises(RuntimeError, match="requires the dedicated worker app"):
        initialize_external_agent_task_runtime(app)
    assert not app.extensions


def test_worker_bootstrap_state_preserves_existing_handler_on_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Even failed startup must not close or replace the caller's log capture."""
    apply_config_overrides(monkeypatch, LOG_FILE="")
    root = logging.root
    handler = logging.FileHandler(tmp_path / "original.log")
    root.addHandler(handler)
    original_stream = handler.stream
    assert original_stream is not None

    def interrupted_startup() -> None:
        with preserve_worker_bootstrap_state():
            app = DifyApp("interrupted-worker")
            ext_timezone.init_app(app)
            ext_logging.init_app(app)
            ext_warnings.init_app(app)
            assert handler not in root.handlers
            assert handler.stream is original_stream
            raise RuntimeError("startup interrupted")

    try:
        with pytest.raises(RuntimeError, match="startup interrupted"):
            interrupted_startup()

        assert handler in root.handlers
        assert handler.stream is original_stream
        assert not original_stream.closed
    finally:
        root.removeHandler(handler)
        handler.close()


@pytest.mark.parametrize("secret_key", ["external-worker-test", ""], ids=["configured", "persisted-fallback"])
def test_external_agent_worker_in_process_initialization(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, secret_key: str
) -> None:
    """Run the real narrow composition against local storage and an isolated SQLite engine."""
    apply_config_overrides(
        monkeypatch,
        SECRET_KEY=secret_key,
        STORAGE_TYPE="local",
        STORAGE_LOCAL_PATH=str(tmp_path),
        KEY_PROVIDER_TYPE="local",
        CELERY_BROKER_URL="memory://",
        CELERY_BACKEND="disabled",
        DISABLE_TELEMETRY=True,
        ENABLE_OTEL=not secret_key,
        SENTRY_DSN="",
        REDIS_USE_SENTINEL=False,
        REDIS_USE_CLUSTERS=False,
        PUBSUB_REDIS_URL="",
        PUBSUB_REDIS_USE_CLUSTERS=False,
        CELERY_USE_SENTINEL=False,
        KNOWLEDGE_FS_BACKGROUND_WORKER_ENABLED=False,
        LOG_FILE="",
    )
    # Restore process-wide adapter state after exercising the supports-spawn runtime.
    monkeypatch.setattr(ext_celery, "_celery_application_factory", Celery)
    monkeypatch.setattr(ext_celery, "_celery_application_created", False)
    monkeypatch.setattr(storage, "storage_runner", None, raising=False)
    redis_wrapper = ext_redis.RedisClientWrapper()
    monkeypatch.setattr(ext_redis, "redis_client", redis_wrapper)
    monkeypatch.setattr(rsa, "redis_client", redis_wrapper)
    monkeypatch.setattr(ext_redis, "_pubsub_redis_client", None)
    monkeypatch.setattr(ext_key_provider.key_provider_manager, "_provider", None)
    monkeypatch.setattr(session_factory, "_session_maker", None)
    monkeypatch.setattr(execution_context, "_capturer", None)
    # The fresh subprocess test exercises actual process-wide gevent listener
    # installation. Keep the shared pytest process from registering an
    # unrelated Pool.reset hook while still running the real database init.
    monkeypatch.setattr(ext_database, "_gevent_compatibility_setup", True)

    # The real SQL/file/key/service graph still initializes. Intercept only the
    # external telemetry boot hooks to verify their order without installing
    # process-global instrumentation or connecting to a remote LogStore.
    telemetry: list[str] = []

    def init_logstore(app: DifyApp) -> None:
        assert "sqlalchemy" in app.extensions
        telemetry.append("logstore")

    def init_otel(app: DifyApp) -> None:
        assert "external_agent_task_services" not in app.extensions
        telemetry.append("otel")

    def init_celery_otel() -> None:
        telemetry.append("celery")

    monkeypatch.setattr(ext_logstore, "is_enabled", lambda: not secret_key)
    monkeypatch.setattr(ext_logstore, "init_app", init_logstore)
    monkeypatch.setattr(ext_otel, "init_app", init_otel)
    monkeypatch.setattr(otel_runtime, "init_celery_worker", init_celery_otel)

    with preserve_worker_bootstrap_state(), setup_default_app(TestApp()):
        app, celery = create_external_agent_worker_app()
        try:
            assert "sqlalchemy" not in app.extensions
            assert "redis" not in app.extensions
            assert ("workflow_file_runtime" in app.extensions) is (not secret_key)
            if not secret_key:
                assert app.secret_key == (tmp_path / ".dify_secret_key").read_text().strip()
                assert app.secret_key == dify_config.SECRET_KEY
            with app.app_context(), pytest.raises(RuntimeError, match="not initialized"):
                external_agent_task_services()

            app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
            engine_options: dict[str, object] = {}
            app.config["SQLALCHEMY_ENGINE_OPTIONS"] = engine_options
            initialize_external_agent_task_runtime(app)
            with app.app_context():
                services = external_agent_task_services()
                native_storage = storage.storage_runner
                initialize_external_agent_task_runtime(app)
                assert external_agent_task_services() is services
                assert storage.storage_runner is native_storage
                assert app.extensions["redis"] is ext_redis.redis_client
                assert "workflow_file_runtime" in app.extensions
                assert telemetry == (["logstore", "otel", "celery"] if not secret_key else [])

                # Round-trip through the production tenant RSA codec. Only the
                # Redis wire commands are emulated, not encryption or storage.
                TypeBase.metadata.create_all(db.engine, tables=[TypeBase.metadata.tables[Tenant.__tablename__]])
                tenant = Tenant(name="test-workspace")
                db.session.add(tenant)
                db.session.flush()
                tenant.encrypt_public_key = ext_key_provider.key_provider_manager.provider.generate_key_pair(tenant.id)
                db.session.commit()
                client = redis_wrapper._client
                assert isinstance(client, redis.Redis)
                monkeypatch.setattr(client, "execute_command", RedisCommandEmulator())
                codec = WorkspaceExternalSecretCodec()
                encrypted = codec.encrypt(tenant.id, "synthetic-test-token")
                assert codec.decrypt(tenant.id, encrypted) == "synthetic-test-token"
                assert codec.matches(tenant.id, encrypted, "synthetic-test-token")
                assert not codec.matches(tenant.id, encrypted, "different-token")

            with (
                celery.connection_for_write() as connection,
                SimpleQueue(connection, "workflow_based_app_execution") as inbox,
            ):
                _resume_from_worker("local-run")
                message = inbox.get(block=False)
                assert message.headers["task"] == "resume_app_execution"
                assert message.payload[1] == {"payload": {"workflow_run_id": "local-run"}}
                message.ack()
        finally:
            if "sqlalchemy" in app.extensions:
                with app.app_context():
                    db.engine.dispose()
            if redis_wrapper._client is not None:
                redis_wrapper._client.close()
            if ext_redis._pubsub_redis_client is not None:
                ext_redis._pubsub_redis_client.close()
            celery.close()


def test_task_observation_access_rejects_every_public_operation() -> None:
    access = _TaskObservationAccess()
    context = RequestContext("test", None, "account", "tenant")
    owner = InvocationObservationOwner(
        tenant_id="tenant",
        id="invocation",
        agent_id="agent",
        app_id=None,
        workflow_run_id=None,
        node_execution_id=None,
        message_id=None,
        origin="overview_test",
        initiator_id="account",
        connection_revision_id="revision",
        tracing_enabled=False,
        started_at=None,
        dispatched_at=None,
        ended_at=None,
        local_wait_ended_at=None,
        retention_expires_at=None,
        test_expires_at=None,
        deleted_at=None,
        local_state="failed",
        remote_state=None,
    )
    with pytest.raises(ObservationAccessDeniedError, match="Console admission"):
        access.trace_read(context, owner)
    with pytest.raises(ObservationAccessDeniedError, match="Console admission"):
        access.monitor(context, owner.agent_id)
    with pytest.raises(ObservationAccessDeniedError, match="Console admission"):
        access.manage(context, owner.agent_id)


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
assert "extensions.workflow_warm_shutdown" not in sys.modules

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
assert "extensions.workflow_warm_shutdown" not in sys.modules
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
