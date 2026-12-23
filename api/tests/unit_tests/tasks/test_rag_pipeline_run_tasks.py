from __future__ import annotations

import contextvars
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass

import pytest
from flask import Flask, g
from sqlalchemy import Engine, event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity, UserFrom
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from enums.account import TenantAccountRole
from models.account import Account, Tenant, TenantAccountJoin
from models.dataset import Pipeline
from models.model import AppMode
from models.workflow import Workflow, WorkflowType
from services.file_adapters import build_file_service
from services.file_service import UploadFileCreator
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository
from tasks.rag_pipeline import priority_rag_pipeline_run_task, rag_pipeline_run_task
from tests.helpers.unit.model_factories import make_account, make_tenant, make_workflow


@dataclass
class _PoolEventCounts:
    checkouts: int = 0
    checkins: int = 0


@contextmanager
def _track_pool_events(engine: Engine) -> Generator[_PoolEventCounts]:
    counts = _PoolEventCounts()

    def on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        counts.checkouts += 1

    def on_checkin(
        _dbapi_connection: DBAPIConnection | None,
        _connection_record: ConnectionPoolEntry,
    ) -> None:
        counts.checkins += 1

    event.listen(engine.pool, "checkout", on_checkout)
    event.listen(engine.pool, "checkin", on_checkin)
    try:
        yield counts
    finally:
        event.remove(engine.pool, "checkout", on_checkout)
        event.remove(engine.pool, "checkin", on_checkin)


@dataclass(frozen=True)
class _GenerateCall:
    pipeline_id: str
    workflow_id: str
    user_id: str
    current_tenant_id: str | None
    login_user_id: str | None
    invoke_from: InvokeFrom
    streaming: bool
    workflow_thread_pool_id: str | None
    session_is_active: bool


class _RecordingPipelineGenerator:
    def __init__(self) -> None:
        self.calls: list[_GenerateCall] = []

    def _generate(
        self,
        *,
        session: Session,
        flask_app: Flask,
        context: contextvars.Context,
        pipeline: Pipeline,
        workflow_id: str,
        user: Account,
        application_generate_entity: RagPipelineGenerateEntity,
        invoke_from: InvokeFrom,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        streaming: bool = True,
        workflow_thread_pool_id: str | None = None,
    ) -> None:
        _ = (
            flask_app,
            context,
            application_generate_entity,
            workflow_execution_repository,
            workflow_node_execution_repository,
        )
        login_user = g.get("_login_user")
        login_user_id = login_user.id if isinstance(login_user, Account) else None
        self.calls.append(
            _GenerateCall(
                pipeline_id=pipeline.id,
                workflow_id=workflow_id,
                user_id=user.id,
                current_tenant_id=user.current_tenant_id,
                login_user_id=login_user_id,
                invoke_from=invoke_from,
                streaming=streaming,
                workflow_thread_pool_id=workflow_thread_pool_id,
                session_is_active=session.is_active,
            )
        )


@dataclass(frozen=True)
class _PersistedRagPipelineFixture:
    account: Account
    tenant: Tenant
    workflow: Workflow
    pipeline: Pipeline


def _persist_rag_pipeline_models(session_maker: sessionmaker[Session]) -> _PersistedRagPipelineFixture:
    tenant_id = str(uuid.uuid4())
    account_id = str(uuid.uuid4())
    app_id = str(uuid.uuid4())
    workflow_id = str(uuid.uuid4())
    pipeline_id = str(uuid.uuid4())

    tenant = make_tenant(tenant_id=tenant_id)
    account = make_account(account_id=account_id, email=f"{account_id}@example.com")
    join = TenantAccountJoin(
        tenant_id=tenant_id,
        account_id=account_id,
        role=TenantAccountRole.OWNER,
        current=True,
    )
    workflow = make_workflow(
        workflow_id=workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_type=WorkflowType.RAG_PIPELINE,
        created_by=account_id,
    )
    pipeline = Pipeline(
        tenant_id=tenant_id,
        name="Test Pipeline",
        description="Unit test pipeline",
        workflow_id=workflow_id,
        created_by=account_id,
    )
    pipeline.id = pipeline_id

    with session_maker.begin() as session:
        session.add_all([tenant, account, join, workflow, pipeline])

    return _PersistedRagPipelineFixture(
        account=account,
        tenant=tenant,
        workflow=workflow,
        pipeline=pipeline,
    )


def _build_invoke_entity(
    *,
    account_id: str,
    tenant_id: str,
    pipeline_id: str,
    workflow_id: str,
    app_id: str,
) -> RagPipelineInvokeEntity:
    app_config = WorkflowUIBasedAppConfig(
        tenant_id=tenant_id,
        app_id=app_id,
        app_mode=AppMode.WORKFLOW,
        workflow_id=workflow_id,
    )
    generate_entity = RagPipelineGenerateEntity(
        task_id=str(uuid.uuid4()),
        app_config=app_config,
        pipeline_config=app_config,
        inputs={"query": "hello"},
        files=[],
        user_id=account_id,
        user_from=UserFrom.ACCOUNT,
        stream=False,
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        workflow_execution_id=str(uuid.uuid4()),
        datasource_type="upload_file",
        datasource_info={},
        dataset_id=str(uuid.uuid4()),
        batch="batch-1",
    )
    return RagPipelineInvokeEntity(
        pipeline_id=pipeline_id,
        application_generate_entity=generate_entity.model_dump(mode="json"),
        user_id=account_id,
        tenant_id=tenant_id,
        workflow_id=workflow_id,
        streaming=False,
        workflow_execution_id=generate_entity.workflow_execution_id,
        workflow_thread_pool_id="pool-1",
    )


type _ExecuteSingleFn = Callable[..., None]


@pytest.mark.parametrize(
    "execute_fn",
    [
        pytest.param(priority_rag_pipeline_run_task._execute_single_rag_pipeline, id="priority"),
        pytest.param(rag_pipeline_run_task._execute_single_rag_pipeline, id="regular"),
    ],
)
def test_execute_single_rag_pipeline_uses_injected_session_maker_and_returns_connections(
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    unbound_session_factory: sessionmaker[Session],
    execute_fn: _ExecuteSingleFn,
) -> None:
    assert unbound_session_factory is not sqlite_session_factory
    persisted = _persist_rag_pipeline_models(sqlite_session_factory)
    invoke_entity = _build_invoke_entity(
        account_id=persisted.account.id,
        tenant_id=persisted.tenant.id,
        pipeline_id=persisted.pipeline.id,
        workflow_id=persisted.workflow.id,
        app_id=persisted.workflow.app_id,
    )
    generator = _RecordingPipelineGenerator()
    file_service: UploadFileCreator = build_file_service(session_factory=sqlite_session_factory)

    with app.app_context(), _track_pool_events(sqlite_engine) as pool_counts:
        execute_fn(
            invoke_entity,
            app,
            session_maker=sqlite_session_factory,
            pipeline_generator=generator,
            files=file_service,
        )

    assert generator.calls == [
        _GenerateCall(
            pipeline_id=persisted.pipeline.id,
            workflow_id=persisted.workflow.id,
            user_id=persisted.account.id,
            current_tenant_id=persisted.tenant.id,
            login_user_id=persisted.account.id,
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
            workflow_thread_pool_id="pool-1",
            session_is_active=True,
        )
    ]
    assert pool_counts.checkouts >= 1
    assert pool_counts.checkouts == pool_counts.checkins


@pytest.mark.parametrize(
    "execute_fn",
    [
        pytest.param(priority_rag_pipeline_run_task._execute_single_rag_pipeline, id="priority"),
        pytest.param(rag_pipeline_run_task._execute_single_rag_pipeline, id="regular"),
    ],
)
@pytest.mark.parametrize(
    ("missing_target", "expected_message"),
    [
        ("account", "Account missing-account not found"),
        ("tenant", "Tenant missing-tenant not found"),
        ("pipeline", "Pipeline missing-pipeline not found"),
        ("workflow", "Workflow missing-workflow not found"),
    ],
)
def test_execute_single_rag_pipeline_raises_and_returns_connections_when_entity_missing(
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    execute_fn: _ExecuteSingleFn,
    missing_target: str,
    expected_message: str,
) -> None:
    persisted = _persist_rag_pipeline_models(sqlite_session_factory)
    account_id = "missing-account" if missing_target == "account" else persisted.account.id
    tenant_id = "missing-tenant" if missing_target == "tenant" else persisted.tenant.id
    pipeline_id = "missing-pipeline" if missing_target == "pipeline" else persisted.pipeline.id
    workflow_id = persisted.workflow.id

    if missing_target == "workflow":
        with sqlite_session_factory.begin() as session:
            stored_pipeline = session.get(Pipeline, persisted.pipeline.id)
            assert stored_pipeline is not None
            stored_pipeline.workflow_id = "missing-workflow"

    invoke_entity = _build_invoke_entity(
        account_id=account_id,
        tenant_id=tenant_id,
        pipeline_id=pipeline_id,
        workflow_id=workflow_id,
        app_id=persisted.workflow.app_id,
    )
    generator = _RecordingPipelineGenerator()
    file_service: UploadFileCreator = build_file_service(session_factory=sqlite_session_factory)

    with app.app_context(), _track_pool_events(sqlite_engine) as pool_counts:
        with pytest.raises(ValueError, match=expected_message):
            execute_fn(
                invoke_entity,
                app,
                session_maker=sqlite_session_factory,
                pipeline_generator=generator,
                files=file_service,
            )

    assert generator.calls == []
    assert pool_counts.checkouts >= 1
    assert pool_counts.checkouts == pool_counts.checkins
