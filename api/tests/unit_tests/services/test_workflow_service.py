import json
import os
import time
import uuid
from collections.abc import Callable, Generator, Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import ANY, MagicMock, patch, sentinel
from uuid import uuid4

import pytest
from flask import Flask
from pytest_mock import MockerFixture
from sqlalchemy import Engine as _workflow_agent_preview_identity_Engine
from sqlalchemy import event, func, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Engine as _workflow_service_Engine
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from sqlalchemy.sql.elements import ClauseElement
from typing_extensions import TypedDict

from core.repositories.celery_workflow_node_execution_repository import CeleryWorkflowNodeExecutionRepository
from core.repositories.sqlalchemy_workflow_node_execution_repository import SQLAlchemyWorkflowNodeExecutionRepository
from core.workflow.human_input_adapter import (
    EmailDeliveryConfig,
    EmailDeliveryMethod,
    EmailRecipients,
    ExternalRecipient,
    MemberRecipient,
)
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.nodes.agent_v2 import DifyAgentNode
from core.workflow.nodes.agent_v2.session_store import WorkflowAgentWorkspaceStore
from core.workflow.nodes.human_input.entities import HumanInputNodeData
from core.workflow.system_variables import SystemVariableKey, get_system_text
from enums import CloudPlan, DeploymentEdition
from extensions.application_services.agent_retirement import retire_unowned_workflow_agents
from extensions.ext_database import db
from extensions.ext_redis import RedisClientWrapper
from extensions.logstore.repositories.logstore_workflow_node_execution_repository import (
    LogstoreWorkflowNodeExecutionRepository,
)
from graphon.engine_events import (
    NodeEvent,
    NodeRunFailedEvent,
    NodeRunPauseRequestedEvent,
    NodeRunStartedEvent,
    NodeRunSucceededEvent,
)
from graphon.entities import WorkflowNodeExecution
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import (
    BuiltinNodeTypes,
    ErrorStrategy,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.errors import WorkflowNodeRunFailedError
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.node_events import NodeRunResult
from graphon.nodes.http_request import HTTP_REQUEST_CONFIG_FILTER_KEY, HttpRequestNode, HttpRequestNodeConfig
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.start.start_node import StartNode
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables import ObjectSegment, SecretSegment, StringVariable
from graphon.variables.input_entities import VariableEntityType
from libs.datetime_utils import naive_utc_now
from models import Account as _workflow_human_input_delivery_Account
from models.account import Account as _workflow_service_Account
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus
from models.human_input import HumanInputFormRecipient, RecipientType
from models.model import App, AppMode
from models.tools import BuiltinToolProvider, WorkflowToolProvider
from models.workflow import (
    Workflow,
    WorkflowDraftVariable,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowType,
)
from repositories.workflow.factory import WorkflowRepositoryFactory
from services import workflow_service as workflow_service_module
from services.billing_client import billing
from services.errors.app import IsDraftWorkflowError, TriggerNodeLimitExceededError, WorkflowHashNotEqualError
from services.errors.workflow_service import (
    DraftWorkflowDeletionError,
    WorkflowDraftInitializationBusyError,
    WorkflowInUseError,
)
from services.feature_service import WorkflowPublishEntitlement
from services.file_adapters import build_file_service
from services.workflow import draft_creation_lock
from services.workflow.reference import WorkflowRef
from services.workflow_service import (
    WorkflowService,
    _rebuild_file_for_user_inputs_in_start_node,
    _rebuild_single_file,
    _setup_variable_pool,
)
from tests.helpers import billing_builders as builders
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_account, make_app, make_workflow
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.workflow_test_utils import build_test_graph_init_params

"""
Unit tests for WorkflowService.

This test suite covers:
- Workflow creation from template
- Workflow validation (graph and features structure)
- Draft/publish transitions
- Version management
- Execution triggering
"""


class _SessionPolicyGraph(TypedDict):
    nodes: list[dict[str, object]]
    edges: list[dict[str, object]]


def test_publish_locks_and_refreshes_the_latest_draft_graph(
    sqlite_session: Session, sqlite_engine: _workflow_service_Engine, config_overrides: Callable[..., None]
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    service = WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))
    app = make_app(mode=AppMode.ADVANCED_CHAT)
    account = make_account()
    old_graph: _SessionPolicyGraph = {
        "nodes": [{"id": "start", "data": {"type": "start", "title": "Before policy save"}}],
        "edges": [],
    }
    new_graph: _SessionPolicyGraph = {
        "nodes": [{"id": "start", "data": {"type": "start", "title": "After policy save"}}],
        "edges": [],
    }
    draft = make_workflow(workflow_id="draft-locked", graph=old_graph)
    sqlite_session.add_all([app, account, draft])
    sqlite_session.commit()
    assert draft.graph_dict == old_graph
    sqlite_session.execute(
        update(Workflow)
        .where(Workflow.id == draft.id)
        .values(graph=json.dumps(new_graph))
        .execution_options(synchronize_session=False)
    )
    assert draft.graph_dict == old_graph
    locking_reads: list[str] = []

    def record_workflow_lock(state: ORMExecuteState) -> None:
        if state.is_select and isinstance(state.statement, ClauseElement):
            statement = str(state.statement.compile(dialect=postgresql.dialect()))
            if "FROM workflows" in statement and "FOR UPDATE" in statement:
                locking_reads.append(statement)

    event.listen(sqlite_session, "do_orm_execute", record_workflow_lock)
    try:
        # This test owns the publication transaction, not process-global signal
        # subscribers that other suites may import with their own Flask bindings.
        with workflow_service_module.app_published_workflow_was_updated.muted():
            published = service.publish_workflow(session=sqlite_session, app_model=app, account=account)
    finally:
        event.remove(sqlite_session, "do_orm_execute", record_workflow_lock)
    assert published.graph_dict == new_graph
    assert draft.graph_dict == new_graph
    assert len(locking_reads) == 1


@pytest.mark.parametrize(("limit", "allowed"), [(2, False), (3, True)])
def test_cloud_publication_uses_the_apps_tenant_depth(
    sqlite_session: Session,
    sqlite_engine: _workflow_service_Engine,
    config_overrides: Callable[..., None],
    limit: int,
    allowed: bool,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    app = make_app(mode=AppMode.WORKFLOW)
    account = make_account()
    draft = make_workflow(
        graph={
            "nodes": [{"id": n, "data": {"type": n}} for n in ("start", "code", "end")],
            "edges": [{"source": "start", "target": "code"}, {"source": "code", "target": "end"}],
        }
    )
    sqlite_session.add_all([app, account, draft])
    sqlite_session.commit()
    service = WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))
    with (
        patch.object(
            billing,
            "subscription_get_subscription_info",
            return_value=builders.subscription_info(workflow_max_tree_depth=limit),
        ) as read_subscription,
        workflow_service_module.app_published_workflow_was_updated.muted(),
    ):
        if allowed:
            published = service.publish_workflow(session=sqlite_session, app_model=app, account=account)
            assert published.graph_dict == draft.graph_dict
        else:
            with pytest.raises(ValueError, match=f"{limit} nodes per workflow branch"):
                service.publish_workflow(session=sqlite_session, app_model=app, account=account)
            assert list(sqlite_session.scalars(select(Workflow))) == [draft]
    read_subscription.assert_called_once_with(tenant_id=app.tenant_id, exclude_vector_space=True)


def test_restore_locks_both_the_source_and_destination_draft(
    sqlite_session: Session, sqlite_engine: _workflow_service_Engine
) -> None:
    service = WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))
    app = make_app(mode=AppMode.ADVANCED_CHAT)
    account = make_account()
    source = make_workflow(workflow_id="restore-source", version="published", graph={"nodes": [], "edges": []})
    draft = make_workflow(workflow_id="restore-draft")
    sqlite_session.add_all([app, account, source, draft])
    sqlite_session.commit()
    locking_reads: list[str] = []

    def record_workflow_lock(state: ORMExecuteState) -> None:
        if state.is_select and isinstance(state.statement, ClauseElement):
            statement = str(state.statement.compile(dialect=postgresql.dialect()))
            if "FROM workflows" in statement and "FOR UPDATE" in statement:
                locking_reads.append(statement)

    event.listen(sqlite_session, "do_orm_execute", record_workflow_lock)
    try:
        with workflow_service_module.app_draft_workflow_was_synced.muted():
            restored = service.restore_published_workflow_to_draft(
                app_model=app, workflow_id=source.id, account=account, session=sqlite_session
            )
    finally:
        event.remove(sqlite_session, "do_orm_execute", record_workflow_lock)
    assert restored.id == draft.id
    assert restored.graph_dict == source.graph_dict
    assert len(locking_reads) == 2


def test_draft_sync_rejects_a_hash_when_the_draft_is_missing(sqlite_session_factory: sessionmaker[Session]) -> None:
    """An update request cannot recreate a missing draft from its old snapshot."""
    service = WorkflowService(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        app = make_app(mode=AppMode.WORKFLOW)
        session.add(app)
        session.flush()
        with pytest.raises(WorkflowHashNotEqualError):
            service.sync_draft_workflow(
                app_model=app,
                graph={"nodes": [], "edges": []},
                features={},
                unique_hash="old-hash",
                account=make_account(),
                environment_variables=[],
                conversation_variables=[],
                session=session,
                serialize_creation=True,
                commit=False,
                sync_agent_bindings=False,
            )
        assert service.get_draft_workflow(app, session=session) is None


def test_first_draft_save_aborts_when_redis_lock_times_out(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    """An expired wait returns a retryable failure and leaves the draft absent."""
    service = WorkflowService(sqlite_session_factory)
    redis, commands = redis_transport
    monkeypatch.setattr(draft_creation_lock, "redis_client", redis)
    monkeypatch.setattr(draft_creation_lock, "_DRAFT_CREATION_WAIT_SECONDS", 0)
    with sqlite_session_factory.begin() as session:
        app = make_app(mode=AppMode.WORKFLOW)
        session.add(app)
        session.flush()
        with pytest.raises(WorkflowDraftInitializationBusyError):
            service.sync_draft_workflow(
                app_model=app,
                graph={"nodes": [], "edges": []},
                features={},
                unique_hash=None,
                account=make_account(),
                environment_variables=[],
                conversation_variables=[],
                session=session,
                serialize_creation=True,
            )
        assert service.get_draft_workflow(app, session=session) is None
        commands.assert_called_once()
        command, key, *_token_and_options = commands.call_args.args
        assert command == "SET"
        assert key == f"workflow:draft-create:{app.tenant_id}:{app.id}"
        assert "NX" in _token_and_options
        assert 60_000 in _token_and_options


def test_draft_sync_checks_the_hash_against_the_refreshed_draft(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A cached workflow from before another writer committed cannot authorize an update."""
    app = make_app(mode=AppMode.WORKFLOW)
    draft = make_workflow()
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add_all([app, draft])

    service = WorkflowService(sqlite_session_factory)
    latest_graph = {"nodes": [{"id": "latest", "data": {"type": "start"}}], "edges": []}
    with sqlite_session_factory() as stale_session:
        cached_draft = stale_session.get(Workflow, draft.id)
        assert cached_draft is not None
        stale_hash = cached_draft.unique_hash

        with sqlite_session_factory.begin() as other_writer:
            other_writer.execute(update(Workflow).where(Workflow.id == draft.id).values(graph=json.dumps(latest_graph)))

        with pytest.raises(WorkflowHashNotEqualError):
            service.sync_draft_workflow(
                app_model=app,
                graph={"nodes": [], "edges": []},
                features={},
                unique_hash=stale_hash,
                account=make_account(),
                environment_variables=[],
                conversation_variables=[],
                session=stale_session,
                serialize_creation=True,
                commit=False,
                sync_agent_bindings=False,
            )
        assert cached_draft.graph_dict == latest_graph
        assert not stale_session.is_modified(cached_draft)


def test_first_draft_save_rechecks_after_taking_the_redis_lock(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    """A draft committed while this request was waiting wins the first save."""
    service = WorkflowService(sqlite_session_factory)
    app = make_app(mode=AppMode.WORKFLOW)
    winner = make_workflow(workflow_id="winner", app_id=app.id, tenant_id=app.tenant_id)
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add(app)

    redis, commands = redis_transport
    monkeypatch.setattr(draft_creation_lock, "redis_client", redis)

    def dispatch_redis(command: str, *_args: object, **_kwargs: object) -> int:
        if command == "SET":
            with sqlite_session_factory.begin() as other_writer:
                other_writer.add(winner)
        return 1

    commands.side_effect = dispatch_redis
    with sqlite_session_factory() as session, pytest.raises(WorkflowHashNotEqualError):
        service.sync_draft_workflow(
            app_model=app,
            graph={"nodes": [], "edges": []},
            features={},
            unique_hash=None,
            account=make_account(),
            environment_variables=[],
            conversation_variables=[],
            session=session,
            serialize_creation=True,
        )
    with sqlite_session_factory() as reader:
        assert list(reader.scalars(select(Workflow.id))) == [winner.id]
    assert [call.args[0] for call in commands.call_args_list] == ["SET", "EVALSHA"]


class TestWorkflowAssociatedDataFactory:
    """
    Factory class for creating ORM models and workflow graph data for service tests.

    This factory provides reusable methods to create:
    - App models with configurable attributes
    - Workflow models with graph and feature configurations
    - Account models for user authentication
    - Valid workflow graph structures for testing
    """

    @staticmethod
    def create_app(
        app_id: str = "app-123",
        tenant_id: str = "tenant-456",
        mode: str = AppMode.WORKFLOW,
        workflow_id: str | None = None,
        **kwargs: Any,
    ) -> App:
        """Create an App model with specified attributes.

        Args:
            app_id: Unique identifier for the app
            tenant_id: Workspace/tenant identifier
            mode: App mode (workflow, chat, completion, etc.)
            workflow_id: Optional ID of the published workflow
            **kwargs: Additional attributes to set on the model

        Returns:
            App model configured for service tests
        """
        app = App(
            id=app_id,
            tenant_id=tenant_id,
            name="Test App",
            description="",
            mode=AppMode(mode),
            workflow_id=workflow_id,
            enable_site=True,
            enable_api=True,
            max_active_requests=0,
        )
        for key, value in kwargs.items():
            setattr(app, key, value)
        return app

    @staticmethod
    def create_workflow(
        workflow_id: str = "workflow-789",
        tenant_id: str = "tenant-456",
        app_id: str = "app-123",
        version: str = Workflow.VERSION_DRAFT,
        workflow_type: WorkflowType = WorkflowType.WORKFLOW,
        graph: dict[str, Any] | None = None,
        features: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Workflow:
        """Create a persistent Workflow model for SQLite-backed service tests."""
        workflow = Workflow(
            id=workflow_id,
            tenant_id=tenant_id,
            app_id=app_id,
            type=workflow_type,
            version=version,
            graph=json.dumps(graph or {"nodes": [], "edges": []}),
            _features=json.dumps(features or {}),
            created_by="user-123",
            _environment_variables=[],
            _conversation_variables=[],
            _rag_pipeline_variables=[],
        )
        for key, value in kwargs.items():
            setattr(workflow, key, value)
        return workflow

    @staticmethod
    def create_account(account_id: str = "user-123", **kwargs: Any) -> _workflow_service_Account:
        """Create an Account model with specified attributes."""
        account = _workflow_service_Account(name="Test User", email=f"{account_id}@example.com")
        account.id = account_id
        for key, value in kwargs.items():
            setattr(account, key, value)
        return account

    @staticmethod
    def create_valid_workflow_graph(include_start: bool = True, include_trigger: bool = False) -> dict:
        """
        Create a valid workflow graph structure for testing.

        Args:
            include_start: Whether to include a START node (for regular workflows)
            include_trigger: Whether to include trigger nodes (webhook, schedule, etc.)

        Returns:
            Dictionary containing nodes and edges arrays representing workflow graph

        Note:
            Start nodes and trigger nodes cannot coexist in the same workflow.
            This is validated by the workflow service.
        """
        nodes = []
        edges = []

        # Add START node for regular workflows (user-initiated)
        if include_start:
            nodes.append(
                {
                    "id": "start",
                    "data": {
                        "type": BuiltinNodeTypes.START,
                        "title": "START",
                        "variables": [],
                    },
                }
            )

        # Add trigger node for event-driven workflows (webhook, schedule, etc.)
        if include_trigger:
            nodes.append(
                {
                    "id": "trigger-1",
                    "data": {
                        "type": "http-request",
                        "title": "HTTP Request Trigger",
                    },
                }
            )

        # Add an LLM node as a sample processing node
        # This represents an AI model interaction in the workflow
        nodes.append(
            {
                "id": "llm-1",
                "data": {
                    "type": BuiltinNodeTypes.LLM,
                    "title": "LLM",
                    "model": {
                        "provider": "openai",
                        "name": "gpt-4",
                    },
                },
            }
        )

        return {"nodes": nodes, "edges": edges}


def _env(variable_id: str, name: str) -> StringVariable:
    return StringVariable(id=variable_id, name=name, value="v", selector=["env", name])


class TestWorkflowServiceCases:
    @pytest.mark.usefixtures("sqlite_session")
    class TestWorkflowService:
        @pytest.fixture(autouse=True)
        def _community_edition(self, config_overrides: Callable[..., None]) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

        """
        Comprehensive unit tests for WorkflowService methods.

        This test suite covers:
        - Workflow creation from template
        - Workflow validation (graph and features)
        - Draft/publish transitions
        - Version management
        - Workflow deletion and error handling
        """

        @pytest.fixture
        def workflow_service(self, sqlite_engine: _workflow_service_Engine) -> WorkflowService:
            """Create a WorkflowService whose repositories use the test SQLite engine."""
            return WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))

        def test_get_tenant_app_maintainers_scopes_requested_apps(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            sqlite_session.add_all(
                [
                    TestWorkflowAssociatedDataFactory.create_app(
                        app_id="app-1", tenant_id="tenant-1", maintainer="owner-1"
                    ),
                    TestWorkflowAssociatedDataFactory.create_app(app_id="app-2", tenant_id="tenant-1"),
                    TestWorkflowAssociatedDataFactory.create_app(
                        app_id="app-3", tenant_id="tenant-2", maintainer="owner-2"
                    ),
                ]
            )
            sqlite_session.commit()

            assert workflow_service.get_tenant_app_maintainers(
                ["app-1", "app-2", "app-3", "missing"], "tenant-1", session=sqlite_session
            ) == {"app-1": "owner-1", "app-2": None}

        # ==================== Workflow Existence Tests ====================
        # These tests verify the service can check if a draft workflow exists

        def test_is_workflow_exist_returns_true(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test is_workflow_exist returns True when draft workflow exists.

            Verifies that the service correctly identifies when an app has a draft workflow.
            This is used to determine whether to create or update a workflow.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            sqlite_session.add(TestWorkflowAssociatedDataFactory.create_workflow())
            sqlite_session.commit()

            result = workflow_service.is_workflow_exist(app, session=sqlite_session)

            assert result is True

        def test_is_workflow_exist_returns_false(self, workflow_service: WorkflowService, sqlite_session: Session):
            """Test is_workflow_exist returns False when no draft workflow exists."""
            app = TestWorkflowAssociatedDataFactory.create_app()

            result = workflow_service.is_workflow_exist(app, session=sqlite_session)

            assert result is False

        # ==================== Get Draft Workflow Tests ====================
        # These tests verify retrieval of draft workflows (version="draft")

        def test_get_draft_workflow_success(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test get_draft_workflow returns draft workflow successfully.

            Draft workflows are the working copy that users edit before publishing.
            Each app can have only one draft workflow at a time.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            sqlite_session.add(workflow)
            sqlite_session.commit()

            result = workflow_service.get_draft_workflow(app, session=sqlite_session)

            assert result is workflow

        def test_get_draft_workflow_uses_provided_session(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """Test get_draft_workflow can reuse an injected SQLAlchemy session."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            sqlite_session.add(workflow)
            sqlite_session.commit()

            result = workflow_service.get_draft_workflow(app, session=sqlite_session)

            assert result is workflow

        def test_get_draft_workflow_returns_none(self, workflow_service: WorkflowService, sqlite_session: Session):
            """Test get_draft_workflow returns None when no draft exists."""
            app = TestWorkflowAssociatedDataFactory.create_app()

            result = workflow_service.get_draft_workflow(app, session=sqlite_session)

            assert result is None

        # ==================== Get Published Workflow Tests ====================
        # These tests verify retrieval of published workflows (versioned snapshots)

        def test_get_published_workflow_by_id_reuses_provided_session(self, sqlite_session: Session):
            """Published lookup sees uncommitted rows through the caller's session."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow_id = "workflow-123"
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id=workflow_id, version="v1")
            sqlite_session.add(workflow)
            sqlite_session.flush()

            result = WorkflowService.get_published_workflow_by_id(app, workflow_id, session=sqlite_session)

            assert result is workflow

        def test_get_published_workflow_by_id_success(self, workflow_service: WorkflowService, sqlite_session: Session):
            """Test get_published_workflow_by_id returns published workflow."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow_id = "workflow-123"
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id=workflow_id, version="v1")
            sqlite_session.add(workflow)
            sqlite_session.commit()

            result = workflow_service.get_published_workflow_by_id(app, workflow_id, session=sqlite_session)

            assert result is workflow

        def test_get_published_workflow_by_id_can_lock_restore_source(
            self, workflow_service: WorkflowService, sqlite_session: Session, mocker: MockerFixture
        ):
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(version="v1")
            session = sqlite_session
            session.add(workflow)
            session.commit()
            lookup = mocker.spy(session, "scalar")

            result = workflow_service.get_published_workflow_by_id(
                app,
                workflow.id,
                session=session,
                for_update=True,
            )

            stmt = lookup.call_args.args[0]
            sql = str(stmt.compile(dialect=postgresql.dialect()))
            assert result is workflow
            assert "FOR UPDATE" in sql

        def test_get_published_workflow_by_id_raises_error_for_draft(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test get_published_workflow_by_id raises error when workflow is draft.

            This prevents using draft workflows in production contexts where only
            published, stable versions should be used (e.g., API execution).
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow_id = "workflow-123"
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id, version=Workflow.VERSION_DRAFT
            )
            sqlite_session.add(workflow)
            sqlite_session.commit()

            with pytest.raises(IsDraftWorkflowError):
                workflow_service.get_published_workflow_by_id(app, workflow_id, session=sqlite_session)

        def test_get_published_workflow_by_id_returns_none(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """Test get_published_workflow_by_id returns None when workflow not found."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow_id = "nonexistent-workflow"

            result = workflow_service.get_published_workflow_by_id(app, workflow_id, session=sqlite_session)

            assert result is None

        @pytest.mark.parametrize(
            ("tenant_id", "app_id"),
            [("other-tenant", "app-123"), ("tenant-456", "other-app")],
        )
        def test_get_published_workflow_by_id_rejects_foreign_workflow(
            self,
            tenant_id: str,
            app_id: str,
            workflow_service: WorkflowService,
            sqlite_session: Session,
        ):
            app = TestWorkflowAssociatedDataFactory.create_app()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="workflow-123",
                tenant_id=tenant_id,
                app_id=app_id,
                version="v1",
            )
            sqlite_session.add(workflow)
            sqlite_session.commit()

            result = workflow_service.get_published_workflow_by_id(app, workflow.id, session=sqlite_session)

            assert result is None

        def test_get_published_workflow_success(self, workflow_service: WorkflowService, sqlite_session: Session):
            """Test get_published_workflow returns published workflow."""
            workflow_id = "workflow-123"
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id=workflow_id)
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id=workflow_id, version="v1")
            sqlite_session.add(workflow)
            sqlite_session.commit()

            result = workflow_service.get_published_workflow(app, session=sqlite_session)

            assert result is workflow

        def test_get_published_workflow_returns_none_when_no_workflow_id(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """Test get_published_workflow returns None when app has no workflow_id."""
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id=None)

            result = workflow_service.get_published_workflow(app, session=sqlite_session)

            assert result is None

        # ==================== Sync Draft Workflow Tests ====================
        # These tests verify creating and updating draft workflows with validation

        def test_sync_draft_workflow_creates_new_draft(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test sync_draft_workflow creates new draft workflow when none exists.

            When a user first creates a workflow app, this creates the initial draft.
            The draft is validated before creation to ensure graph and features are valid.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            features = {"file_upload": {"enabled": False}}

            with (
                patch("services.workflow_service.app_draft_workflow_was_synced"),
                patch(
                    "services.agent.workflow_publish_service.WorkflowAgentPublishService.sync_agent_bindings_for_draft",
                    return_value={"retired-agent"},
                ),
                patch("services.workflow_service.retire_unowned_workflow_agents") as retire_unowned,
            ):
                result = workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=graph,
                    features=features,
                    unique_hash=None,
                    account=account,
                    environment_variables=[],
                    conversation_variables=[],
                    session=sqlite_session,
                )

            persisted_workflow = sqlite_session.scalar(select(Workflow).where(Workflow.id == result.id))
            assert persisted_workflow is result
            assert result.graph_dict == graph
            assert result.features_dict == features
            retire_unowned.assert_called_once_with(
                tenant_id=app.tenant_id,
                agent_ids={"retired-agent"},
                account_id=account.id,
            )

        def test_sync_draft_workflow_updates_existing_draft(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test sync_draft_workflow updates existing draft workflow.

            When users edit their workflow, this updates the existing draft.
            The unique_hash is used for optimistic locking to prevent conflicts.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            features = {"file_upload": {"enabled": False}}
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            sqlite_session.add(workflow)
            sqlite_session.commit()
            unique_hash = workflow.unique_hash

            with patch("services.workflow_service.app_draft_workflow_was_synced"):
                result = workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=graph,
                    features=features,
                    unique_hash=unique_hash,
                    account=account,
                    environment_variables=[],
                    conversation_variables=[],
                    session=sqlite_session,
                )

            sqlite_session.refresh(workflow)
            assert result is workflow
            assert workflow.graph_dict == graph
            assert workflow.features_dict == features
            assert workflow.updated_by == account.id

        def test_sync_draft_workflow_collaborative_save_preserves_environment_variables_and_locks_row(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            """A collaborative graph-only save locks the draft and keeps server environment values."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            remote_variable = StringVariable(
                id="env-shared",
                name="shared",
                value="remote-value",
                selector=["env", "shared"],
            )
            stale_variable = remote_variable.model_copy(update={"value": "stale-client-value"})
            workflow.environment_variables = [remote_variable]
            sqlite_session.add(workflow)
            sqlite_session.commit()
            unique_hash = workflow.unique_hash
            statements = []
            commits = []

            @event.listens_for(sqlite_session, "do_orm_execute")
            def capture_statement(execute_state):
                statements.append(execute_state.statement)

            @event.listens_for(sqlite_session, "before_commit")
            def capture_commit(_session):
                commits.append(True)

            result = workflow_service.sync_draft_workflow(
                app_model=app,
                graph=TestWorkflowAssociatedDataFactory.create_valid_workflow_graph(),
                features={},
                unique_hash=unique_hash,
                account=account,
                environment_variables=[stale_variable],
                conversation_variables=[],
                session=sqlite_session,
                preserve_environment_variables=True,
                commit=False,
                sync_agent_bindings=False,
            )

            assert "FOR UPDATE" in str(statements[0].compile(dialect=postgresql.dialect()))
            assert result.environment_variables == [remote_variable]
            assert commits == []

        def test_sync_draft_workflow_merges_environment_patch_with_graph_update(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Graph changes and a per-ID environment patch commit without replacing untouched aliases."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            remote_variable = StringVariable(id="env-a", name="a", value="remote-a", selector=["env", "a"])
            replaced_variable = StringVariable(id="env-b", name="b", value="old-b", selector=["env", "b"])
            workflow.environment_variables = [remote_variable, replaced_variable]
            sqlite_session.add(workflow)
            sqlite_session.commit()
            unique_hash = workflow.unique_hash
            next_graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            next_graph["viewport"] = {"x": 10, "y": 20, "zoom": 1}

            with patch("services.workflow_service.app_draft_workflow_was_synced"):
                result = workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=next_graph,
                    features={},
                    unique_hash=unique_hash,
                    account=account,
                    environment_variables=[
                        remote_variable.model_copy(update={"value": "stale-a"}),
                        replaced_variable,
                    ],
                    conversation_variables=[],
                    session=sqlite_session,
                    environment_variable_upserts=[replaced_variable.model_copy(update={"value": "new-b"})],
                    deleted_environment_variable_ids=[],
                    preserve_environment_variables=True,
                )

            assert result.graph_dict == next_graph
            assert [(variable.id, variable.value) for variable in result.environment_variables] == [
                ("env-a", "remote-a"),
                ("env-b", "new-b"),
            ]

        def test_sync_draft_workflow_noncollaborative_save_replaces_environment_variables(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Legacy full-draft saves retain their full environment replacement contract."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            workflow.environment_variables = [
                StringVariable(id="env-old", name="old", value="old", selector=["env", "old"])
            ]
            sqlite_session.add(workflow)
            sqlite_session.commit()
            replacement = StringVariable(id="env-new", name="new", value="new", selector=["env", "new"])

            with patch("services.workflow_service.app_draft_workflow_was_synced"):
                result = workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=TestWorkflowAssociatedDataFactory.create_valid_workflow_graph(),
                    features={},
                    unique_hash=workflow.unique_hash,
                    account=account,
                    environment_variables=[replacement],
                    conversation_variables=[],
                    session=sqlite_session,
                )

            assert result.environment_variables == [replacement]

        def test_sync_draft_workflow_graph_only_preserves_independently_updated_draft_fields(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            existing_features = {"file_upload": {"enabled": True}}
            existing_environment_variables = [
                StringVariable(id="env-new", name="region", value="new", selector=["env", "region"])
            ]
            existing_conversation_variables = [
                StringVariable(
                    id="conversation-new",
                    name="topic",
                    value="new",
                    selector=["conversation", "topic"],
                )
            ]
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                features=existing_features,
                environment_variables=existing_environment_variables,
                conversation_variables=existing_conversation_variables,
            )
            sqlite_session.add(workflow)
            sqlite_session.commit()
            unique_hash = workflow.unique_hash
            updated_graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            updated_graph["nodes"][0]["data"]["title"] = "Updated graph"

            with patch("services.workflow_service.app_draft_workflow_was_synced"):
                result = workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=updated_graph,
                    features={"file_upload": {"enabled": False}},
                    unique_hash=unique_hash,
                    account=account,
                    environment_variables=[
                        StringVariable(id="env-old", name="region", value="old", selector=["env", "region"])
                    ],
                    conversation_variables=[
                        StringVariable(
                            id="conversation-old",
                            name="topic",
                            value="old",
                            selector=["conversation", "topic"],
                        )
                    ],
                    session=sqlite_session,
                    graph_only=True,
                )

            sqlite_session.refresh(workflow)
            assert result is workflow
            assert workflow.graph_dict == updated_graph
            assert workflow.features_dict == existing_features
            assert workflow.environment_variables == existing_environment_variables
            assert workflow.conversation_variables == existing_conversation_variables

        def test_sync_draft_workflow_graph_only_creates_complete_initial_draft(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            features = {"file_upload": {"enabled": True}}
            environment_variables = [
                StringVariable(id="env-id", name="region", value="new", selector=["env", "region"])
            ]
            conversation_variables = [
                StringVariable(
                    id="conversation-id",
                    name="topic",
                    value="new",
                    selector=["conversation", "topic"],
                )
            ]

            with patch("services.workflow_service.app_draft_workflow_was_synced"):
                workflow = workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=graph,
                    features=features,
                    unique_hash=None,
                    account=account,
                    environment_variables=environment_variables,
                    conversation_variables=conversation_variables,
                    session=sqlite_session,
                    graph_only=True,
                )

            assert workflow.graph_dict == graph
            assert workflow.features_dict == features
            assert workflow.environment_variables == environment_variables
            assert workflow.conversation_variables == conversation_variables

        def test_sync_draft_workflow_raises_hash_not_equal_error(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test sync_draft_workflow raises error when hash doesn't match.

            This implements optimistic locking: if the workflow was modified by another
            user/session since it was loaded, the hash won't match and the update fails.
            This prevents overwriting concurrent changes.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            features = {}

            sqlite_session.add(TestWorkflowAssociatedDataFactory.create_workflow())
            sqlite_session.commit()

            with pytest.raises(WorkflowHashNotEqualError):
                workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=graph,
                    features=features,
                    unique_hash="new-hash",
                    account=account,
                    environment_variables=[],
                    conversation_variables=[],
                    session=sqlite_session,
                )

        def test_restore_published_workflow_to_draft_keeps_source_features_unmodified(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            legacy_features = {
                "file_upload": {
                    "image": {
                        "enabled": True,
                        "number_limits": 6,
                        "transfer_methods": ["remote_url", "local_file"],
                    }
                },
                "opening_statement": "",
                "retriever_resource": {"enabled": True},
                "sensitive_word_avoidance": {"enabled": False},
                "speech_to_text": {"enabled": False},
                "suggested_questions": [],
                "suggested_questions_after_answer": {"enabled": False},
                "text_to_speech": {"enabled": False, "language": "", "voice": ""},
            }
            source_workflow = Workflow(
                id="published-workflow-id",
                tenant_id=app.tenant_id,
                app_id=app.id,
                type=WorkflowType.WORKFLOW,
                version="2026-03-19T00:00:00",
                graph=json.dumps(TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()),
                _features=json.dumps(legacy_features),
                created_by=account.id,
                _environment_variables=[],
                _conversation_variables=[],
                _rag_pipeline_variables=[],
            )
            draft_workflow = Workflow(
                id="draft-workflow-id",
                tenant_id=app.tenant_id,
                app_id=app.id,
                type=WorkflowType.WORKFLOW,
                version=Workflow.VERSION_DRAFT,
                graph=json.dumps({"nodes": [], "edges": []}),
                _features=json.dumps({}),
                created_by=account.id,
                _environment_variables=[],
                _conversation_variables=[],
                _rag_pipeline_variables=[],
            )
            sqlite_session.add_all([source_workflow, draft_workflow])
            sqlite_session.commit()

            with (
                patch("services.workflow_service.app_draft_workflow_was_synced"),
                patch.object(
                    workflow_service,
                    "get_published_workflow_by_id",
                    wraps=workflow_service.get_published_workflow_by_id,
                ) as get_published_workflow_by_id,
                patch(
                    "services.agent.workflow_publish_service.WorkflowAgentPublishService.restore_agent_node_bindings_to_draft",
                    return_value={"retired-agent"},
                ),
                patch("services.workflow_service.retire_unowned_workflow_agents") as retire_unowned,
            ):
                result = workflow_service.restore_published_workflow_to_draft(
                    app_model=app,
                    workflow_id=source_workflow.id,
                    account=account,
                    session=sqlite_session,
                )

            assert result is draft_workflow
            assert source_workflow.serialized_features == json.dumps(legacy_features)
            assert draft_workflow.serialized_features == json.dumps(legacy_features)
            sqlite_session.refresh(draft_workflow)
            assert draft_workflow.serialized_features == json.dumps(legacy_features)
            get_published_workflow_by_id.assert_called_once_with(
                app_model=app,
                workflow_id=source_workflow.id,
                session=sqlite_session,
                for_update=True,
            )
            retire_unowned.assert_called_once_with(
                tenant_id=app.tenant_id,
                agent_ids={"retired-agent"},
                account_id=account.id,
            )

        def test_restore_historical_inline_agent_after_current_pointer_moves_uses_real_clone(
            self,
            workflow_service: WorkflowService,
            sqlite_session: Session,
        ) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id=None)
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = {
                "nodes": [
                    {
                        "id": "agent-node",
                        "data": {
                            "type": "agent",
                            "version": "2",
                            "agent_node_kind": "dify_agent",
                        },
                    }
                ],
                "edges": [],
            }
            historical = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="historical-workflow",
                version="historical-version",
                graph=graph,
            )
            current = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="current-workflow",
                version="current-version",
                graph=graph,
            )
            draft = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="draft-workflow",
                version=Workflow.VERSION_DRAFT,
            )
            source_agent = Agent(
                id="historical-agent",
                tenant_id=app.tenant_id,
                name="Historical inline Agent",
                description="",
                role="",
                agent_kind=AgentKind.DIFY_AGENT,
                scope=AgentScope.WORKFLOW_ONLY,
                source=AgentSource.WORKFLOW,
                app_id=app.id,
                workflow_id=historical.id,
                workflow_node_id="agent-node",
                active_config_snapshot_id="historical-snapshot",
                active_config_has_model=False,
                active_config_is_published=True,
                status=AgentStatus.ACTIVE,
                created_by=account.id,
                updated_by=account.id,
            )
            source_snapshot = AgentConfigSnapshot(
                id="historical-snapshot",
                tenant_id=app.tenant_id,
                agent_id=source_agent.id,
                version=1,
                config_snapshot=AgentSoulConfig(config_note="historical soul"),
                created_by=account.id,
            )
            historical_binding = WorkflowAgentNodeBinding(
                id="historical-binding",
                tenant_id=app.tenant_id,
                app_id=app.id,
                workflow_id=historical.id,
                workflow_version=historical.version,
                node_id="agent-node",
                binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                agent_id=source_agent.id,
                current_snapshot_id=source_snapshot.id,
                node_job_config={},
                created_by=account.id,
            )
            sqlite_session.add_all([app, historical, current, draft, source_agent, source_snapshot, historical_binding])
            app.workflow_id = historical.id
            sqlite_session.commit()

            app.workflow_id = current.id
            sqlite_session.commit()

            retire_unowned_workflow_agents(
                tenant_id=app.tenant_id,
                agent_ids=[source_agent.id],
                account_id=account.id,
            )
            sqlite_session.expire_all()
            retained_agent = sqlite_session.get(Agent, source_agent.id)
            assert retained_agent is not None
            assert retained_agent.status is AgentStatus.ACTIVE

            with patch("services.workflow_service.app_draft_workflow_was_synced"):
                restored_draft = workflow_service.restore_published_workflow_to_draft(
                    app_model=app,
                    workflow_id=historical.id,
                    account=account,
                    session=sqlite_session,
                )

            restored_binding = sqlite_session.scalar(
                select(WorkflowAgentNodeBinding).where(
                    WorkflowAgentNodeBinding.workflow_id == draft.id,
                    WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
                    WorkflowAgentNodeBinding.node_id == "agent-node",
                )
            )
            assert restored_draft is draft
            assert app.workflow_id == current.id
            assert sqlite_session.get(Workflow, historical.id) is historical
            assert sqlite_session.get(WorkflowAgentNodeBinding, historical_binding.id) is historical_binding
            assert restored_binding is not None
            assert restored_binding.agent_id not in (None, source_agent.id)
            assert restored_binding.current_snapshot_id not in (None, source_snapshot.id)
            restored_agent = sqlite_session.get(Agent, restored_binding.agent_id)
            restored_snapshot = sqlite_session.get(AgentConfigSnapshot, restored_binding.current_snapshot_id)
            assert restored_agent is not None
            assert restored_agent.workflow_id == draft.id
            assert restored_agent.workflow_node_id == "agent-node"
            assert restored_snapshot is not None
            assert restored_snapshot.config_snapshot_dict == source_snapshot.config_snapshot_dict

        # ==================== Workflow Validation Tests ====================
        # These tests verify graph structure and feature configuration validation

        def test_validate_graph_structure_empty_graph(self, workflow_service: WorkflowService):
            """Test validate_graph_structure accepts empty graph."""
            graph = {"nodes": []}

            # Should not raise any exception
            workflow_service.validate_graph_structure(graph)

        def test_validate_graph_structure_valid_graph(self, workflow_service: WorkflowService):
            """Test validate_graph_structure accepts valid graph."""
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()

            # Should not raise any exception
            workflow_service.validate_graph_structure(graph)

        def test_validate_graph_structure_start_and_trigger_coexist_raises_error(
            self, workflow_service: WorkflowService
        ):
            """
            Test validate_graph_structure raises error when start and trigger nodes coexist.

            Workflows can be either:
            - User-initiated (with START node): User provides input to start execution
            - Event-driven (with trigger nodes): External events trigger execution

            These two patterns cannot be mixed in a single workflow.
            """
            # Create a graph with both start and trigger nodes
            # Use actual trigger node types: trigger-webhook, trigger-schedule, trigger-plugin
            graph = {
                "nodes": [
                    {
                        "id": "start",
                        "data": {
                            "type": "start",
                            "title": "START",
                        },
                    },
                    {
                        "id": "trigger-1",
                        "data": {
                            "type": "trigger-webhook",
                            "title": "Webhook Trigger",
                        },
                    },
                ],
                "edges": [],
            }

            with pytest.raises(ValueError, match="Start node and trigger nodes cannot coexist"):
                workflow_service.validate_graph_structure(graph)

        def test_validate_features_structure_workflow_mode(self, workflow_service: WorkflowService):
            """
            Test validate_features_structure for workflow mode.

            Different app modes have different feature configurations.
            This ensures the features match the expected schema for workflow apps.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.WORKFLOW)
            features = {"file_upload": {"enabled": False}}

            with patch("services.workflow_service.WorkflowAppConfigManager.config_validate") as mock_validate:
                workflow_service.validate_features_structure(app, features)
                mock_validate.assert_called_once_with(
                    tenant_id=app.tenant_id, config=features, only_structure_validate=True
                )

        def test_validate_features_structure_advanced_chat_mode(self, workflow_service: WorkflowService):
            """Test validate_features_structure for advanced chat mode."""
            app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.ADVANCED_CHAT)
            features = {"opening_statement": "Hello"}

            with patch("services.workflow_service.AdvancedChatAppConfigManager.config_validate") as mock_validate:
                workflow_service.validate_features_structure(app, features)
                mock_validate.assert_called_once_with(
                    tenant_id=app.tenant_id, config=features, only_structure_validate=True
                )

        def test_validate_features_structure_invalid_mode_raises_error(self, workflow_service: WorkflowService):
            """Test validate_features_structure raises error for invalid mode."""
            app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.COMPLETION)
            features = {}

            with pytest.raises(ValueError, match="Invalid app mode"):
                workflow_service.validate_features_structure(app, features)

        # ==================== Draft Workflow Variable Update Tests ====================
        # These tests verify updating draft workflow environment/conversation variables

        def test_patch_draft_workflow_environment_variables_merges_by_id(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            """A patch preserves untouched variables while applying ordered upserts and deletions."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            workflow.environment_variables = [
                StringVariable(id="env-a", name="a", value="remote-a", selector=["env", "a"]),
                StringVariable(id="env-b", name="b", value="old-b", selector=["env", "b"]),
                StringVariable(id="env-c", name="c", value="remote-c", selector=["env", "c"]),
            ]
            sqlite_session.add(workflow)
            sqlite_session.commit()

            workflow_service.patch_draft_workflow_environment_variables(
                app_model=app,
                environment_variables=[
                    StringVariable(id="env-b", name="b", value="new-b", selector=["env", "b"]),
                    StringVariable(id="env-d", name="d", value="new-d", selector=["env", "d"]),
                ],
                deleted_environment_variable_ids=["env-a"],
                account=account,
                session=sqlite_session,
            )

            sqlite_session.expire_all()
            persisted_workflow = sqlite_session.get(Workflow, workflow.id)
            assert persisted_workflow is not None
            assert [(variable.id, variable.value) for variable in persisted_workflow.environment_variables] == [
                ("env-b", "new-b"),
                ("env-c", "remote-c"),
                ("env-d", "new-d"),
            ]
            assert persisted_workflow.updated_by == account.id

        def test_patch_draft_workflow_environment_variables_locks_draft_row(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            """The merge reads the draft with a row lock before applying a partial update."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            sqlite_session.add(workflow)
            sqlite_session.commit()
            statements = []

            @event.listens_for(sqlite_session, "do_orm_execute")
            def capture_statement(execute_state):
                statements.append(execute_state.statement)

            workflow_service.patch_draft_workflow_environment_variables(
                app_model=app,
                environment_variables=[],
                deleted_environment_variable_ids=[],
                account=account,
                session=sqlite_session,
            )

            compiled_statement = str(statements[0].compile(dialect=postgresql.dialect()))
            assert "FOR UPDATE" in compiled_statement
            assert sqlite_session.get(Workflow, workflow.id) is workflow

        def test_patch_draft_workflow_environment_variables_rejects_conflicting_ids(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            """A patch cannot both upsert and delete the same variable ID."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            variable = StringVariable(id="env-a", name="a", value="a", selector=["env", "a"])
            sqlite_session.add(TestWorkflowAssociatedDataFactory.create_workflow())
            sqlite_session.commit()

            with pytest.raises(ValueError, match="cannot be upserted and deleted"):
                workflow_service.patch_draft_workflow_environment_variables(
                    app_model=app,
                    environment_variables=[variable],
                    deleted_environment_variable_ids=["env-a"],
                    account=account,
                    session=sqlite_session,
                )

        def test_patch_draft_workflow_environment_variables_raises_when_missing(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            """A patch fails when the app has no draft workflow to lock."""
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()

            with pytest.raises(ValueError, match="No draft workflow found."):
                workflow_service.patch_draft_workflow_environment_variables(
                    app_model=app,
                    environment_variables=[],
                    deleted_environment_variable_ids=[],
                    account=account,
                    session=sqlite_session,
                )

        def test_publish_rejects_incomplete_end_user_auth_before_creating_version(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            graph["nodes"].append({"id": "personal", "data": {"type": "tool", "credential_source": "end_user"}})
            draft = TestWorkflowAssociatedDataFactory.create_workflow(version=Workflow.VERSION_DRAFT, graph=graph)
            sqlite_session.add(draft)
            sqlite_session.commit()

            with patch("services.workflow_service.app_published_workflow_was_updated") as published:
                with pytest.raises(ValueError, match="Node personal"):
                    workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)

            published.send.assert_not_called()
            assert sqlite_session.scalar(select(func.count()).select_from(Workflow)) == 1

        def test_publish_rejects_unsupported_end_user_authentication(self, workflow_service: WorkflowService) -> None:
            workflow = MagicMock()
            workflow.tenant_id = "tenant"
            workflow.graph_dict = {
                "nodes": [
                    {
                        "id": "personal",
                        "data": {
                            "type": "tool",
                            "provider_id": "provider",
                            "provider_type": "builtin",
                            "tool_name": "send",
                            "credential_source": "end_user",
                            "end_user_auth": {
                                "allowed_credential_types": ["oauth2"],
                                "oauth_client_type": "default",
                                "purpose": "Send",
                            },
                        },
                    }
                ]
            }
            provider = MagicMock()
            provider.get_supported_credential_types.return_value = []
            with patch(
                "services.end_user_connection_adapters.PluginApiKeyCredentialGateway.provider", return_value=provider
            ):
                with pytest.raises(ValueError, match="Node personal: The provider or tool"):
                    workflow_service._validate_publish_tool_credentials(workflow)

        def test_publish_credential_check_stops_at_first_static_issue(self, workflow_service: WorkflowService) -> None:
            workflow = MagicMock()
            workflow.graph_dict = {
                "nodes": [
                    {"id": "first", "data": {"type": "tool", "credential_source": "invalid"}},
                    {"id": "second", "data": {"type": "tool", "credential_source": "end_user"}},
                ]
            }
            with patch("services.end_user_connection_adapters.PluginApiKeyCredentialGateway.provider") as provider:
                with pytest.raises(ValueError, match="Node first") as exc:
                    workflow_service._validate_publish_tool_credentials(workflow)
            assert "second" not in str(exc.value)
            provider.assert_not_called()

        def test_publish_credential_check_propagates_provider_outage(self, workflow_service: WorkflowService) -> None:
            from services.end_user_connections.errors import ConnectionCheckUnavailableError

            workflow = MagicMock()
            workflow.graph_dict = {
                "nodes": [
                    {
                        "id": "personal",
                        "data": {
                            "type": "tool",
                            "provider_id": "provider",
                            "provider_type": "builtin",
                            "tool_name": "send",
                            "credential_source": "end_user",
                            "end_user_auth": {
                                "allowed_credential_types": ["api-key"],
                                "purpose": "Send",
                            },
                        },
                    }
                ]
            }
            with patch(
                "services.end_user_connection_adapters.PluginApiKeyCredentialGateway.provider",
                side_effect=ConnectionCheckUnavailableError(),
            ):
                with pytest.raises(ConnectionCheckUnavailableError):
                    workflow_service._validate_publish_tool_credentials(workflow)

        @pytest.mark.parametrize("trigger", ["trigger-schedule", "trigger-webhook", "trigger-plugin"])
        def test_publish_rejects_end_user_auth_in_trigger_workflow(
            self, workflow_service: WorkflowService, trigger: str
        ) -> None:
            workflow = MagicMock()
            workflow.graph_dict = {
                "nodes": [
                    {"id": "trigger", "data": {"type": trigger}},
                    {
                        "id": "personal",
                        "data": {
                            "type": "tool",
                            "provider_id": "provider",
                            "provider_type": "builtin",
                            "tool_name": "send",
                            "credential_source": "end_user",
                            "end_user_auth": {
                                "allowed_credential_types": ["api-key"],
                                "purpose": "Send",
                            },
                        },
                    },
                ]
            }
            with patch("services.end_user_connection_adapters.PluginApiKeyCredentialGateway.provider") as provider:
                with pytest.raises(ValueError, match="Node personal: EndUser credentials.*trigger workflows"):
                    workflow_service._validate_publish_tool_credentials(workflow)
            provider.assert_not_called()

        def test_publish_allows_trigger_with_workspace_credentials(self, workflow_service: WorkflowService) -> None:
            workflow = MagicMock()
            workflow.graph_dict = {
                "nodes": [
                    {"id": "trigger", "data": {"type": "trigger-schedule"}},
                    {"id": "workspace", "data": {"type": "tool", "credential_source": "workspace"}},
                ]
            }
            workflow_service._validate_publish_tool_credentials(workflow)

        def test_publish_workflow_success(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test publish_workflow creates new published version.

            Publishing creates a timestamped snapshot of the draft workflow.
            This allows users to:
            - Roll back to previous versions
            - Use stable versions in production
            - Continue editing draft without affecting published version
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()

            draft = TestWorkflowAssociatedDataFactory.create_workflow(version=Workflow.VERSION_DRAFT, graph=graph)
            sqlite_session.add(draft)
            sqlite_session.commit()

            with patch("services.workflow_service.app_published_workflow_was_updated"):
                result = workflow_service.publish_workflow(
                    session=sqlite_session,
                    app_model=app,
                    account=account,
                    marked_name="Version 1",
                    marked_comment="Initial release",
                )

            sqlite_session.flush()
            assert result in sqlite_session
            assert result.version != Workflow.VERSION_DRAFT
            assert result.marked_name == "Version 1"
            assert result.marked_comment == "Initial release"

        def test_publish_workflow_numbers_versions_from_one(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test publish_workflow assigns an app-scoped version number starting at #1.

            The number is what users see when a version carries no name, so it has to be
            stable and monotonic per app rather than derived from list position.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()

            draft = TestWorkflowAssociatedDataFactory.create_workflow(version=Workflow.VERSION_DRAFT, graph=graph)
            sqlite_session.add(draft)
            sqlite_session.commit()

            with (
                patch("services.workflow_service.app_published_workflow_was_updated"),
            ):
                first = workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)
                second = workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)

            assert first.version_number == 1
            assert second.version_number == 2

        def test_publish_workflow_does_not_reuse_a_deleted_version_number(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test version numbers are never handed out twice, even after a version is deleted.

            Deployment records and audit logs refer to versions by number, so reusing one
            would make two different workflows share an identity.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()

            draft = TestWorkflowAssociatedDataFactory.create_workflow(version=Workflow.VERSION_DRAFT, graph=graph)
            sqlite_session.add(draft)
            sqlite_session.commit()

            with (
                patch("services.workflow_service.app_published_workflow_was_updated"),
            ):
                published = workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)
                sqlite_session.flush()
                sqlite_session.delete(published)
                sqlite_session.flush()

                republished = workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)

            assert republished.version_number == 2

        def test_publish_workflow_numbers_each_app_independently(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test the counter is scoped per app rather than global.

            Every app starts its own sequence at #1; a busy neighbour must not advance it.
            """
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()

            published: list[Workflow] = []
            for app_id in ("app-first", "app-second"):
                app = TestWorkflowAssociatedDataFactory.create_app(app_id=app_id)
                draft = TestWorkflowAssociatedDataFactory.create_workflow(
                    workflow_id=f"draft-{app_id}",
                    app_id=app_id,
                    version=Workflow.VERSION_DRAFT,
                    graph=graph,
                )
                sqlite_session.add(draft)
                sqlite_session.commit()

                with (
                    patch("services.workflow_service.app_published_workflow_was_updated"),
                ):
                    workflow = workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)
                published.append(workflow)

            assert [workflow.version_number for workflow in published] == [1, 1]

        def test_publish_workflow_no_draft_raises_error(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test publish_workflow raises error when no draft exists.

            Cannot publish if there's no draft to publish from.
            Users must create and save a draft before publishing.
            """
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()

            with pytest.raises(ValueError, match="No valid workflow found"):
                workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)

        @pytest.mark.parametrize(
            ("environment_variables", "error"),
            [
                ([], "was not found or is not an LLM variable"),
                (
                    [
                        LLMEnvironmentVariable(
                            name="shared_model",
                            value={"provider": "provider", "name": "model", "mode": "completion"},
                        )
                    ],
                    "uses mode 'completion'.*uses mode 'chat'",
                ),
            ],
        )
        def test_publish_workflow_rejects_invalid_llm_environment_reference_without_credential_validation(
            self,
            workflow_service: WorkflowService,
            sqlite_session: Session,
            environment_variables: list[LLMEnvironmentVariable],
            error: str,
        ) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = TestWorkflowAssociatedDataFactory.create_valid_workflow_graph()
            llm_node = next(node for node in graph["nodes"] if node["data"]["type"] == BuiltinNodeTypes.LLM)
            llm_node["data"]["model"] = {
                "provider": "provider",
                "name": "model",
                "mode": "chat",
                "completion_params": {},
            }
            llm_node["data"]["model_selector"] = ["env", "shared_model"]
            draft = TestWorkflowAssociatedDataFactory.create_workflow(graph=graph)
            draft.environment_variables = environment_variables
            sqlite_session.add(draft)
            sqlite_session.commit()

            with (
                patch(
                    "services.system_feature_service.SystemFeatureService.is_plugin_manager_enabled",
                    return_value=False,
                ),
                pytest.raises(ValueError, match=error),
            ):
                workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)

        @pytest.mark.parametrize(
            ("trigger_types", "exceeds_limit"),
            [
                (["trigger-webhook", "trigger-schedule"], False),
                (["trigger-webhook", "trigger-schedule", "trigger-plugin"], True),
            ],
        )
        def test_publish_workflow_enforces_sandbox_trigger_limit(
            self,
            workflow_service: WorkflowService,
            sqlite_session: Session,
            config_overrides: Callable[..., None],
            trigger_types: list[str],
            exceeds_limit: bool,
        ):
            """Cloud Sandbox may publish up to two trigger nodes; a third one is rejected."""
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = {
                "nodes": [
                    {"id": f"trigger-{index}", "data": {"type": trigger_type}}
                    for index, trigger_type in enumerate(trigger_types)
                ],
                "edges": [],
            }
            draft = TestWorkflowAssociatedDataFactory.create_workflow(version=Workflow.VERSION_DRAFT, graph=graph)
            sqlite_session.add(draft)
            sqlite_session.commit()

            with (
                patch(
                    "services.workflow_service.FeatureService.get_workflow_publish_entitlement",
                    return_value=WorkflowPublishEntitlement(plan=CloudPlan.SANDBOX, workflow_max_tree_depth=30),
                ),
                patch("services.workflow_service.app_published_workflow_was_updated"),
            ):
                if exceeds_limit:
                    with pytest.raises(TriggerNodeLimitExceededError) as exc_info:
                        workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)
                    assert (exc_info.value.count, exc_info.value.limit) == (3, 2)
                else:
                    workflow = workflow_service.publish_workflow(session=sqlite_session, app_model=app, account=account)
                    assert workflow.version != Workflow.VERSION_DRAFT

        # ==================== Version Management Tests ====================
        # These tests verify listing and managing published workflow versions

        def test_get_all_published_workflow_with_pagination(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test get_all_published_workflow returns paginated results.

            Apps can have many published versions over time.
            Pagination prevents loading all versions at once, improving performance.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id="workflow-123")

            sqlite_session.add_all(
                [
                    TestWorkflowAssociatedDataFactory.create_workflow(workflow_id=f"workflow-{i}", version=f"v{i}")
                    for i in range(5)
                ]
            )
            sqlite_session.commit()

            workflows, has_more = workflow_service.get_all_published_workflow(
                session=sqlite_session, app_model=app, page=1, limit=10, user_id=None
            )

            assert len(workflows) == 5
            assert has_more is False

        def test_get_all_published_workflow_lists_the_draft_first(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test the draft heads the version list no matter how old it is.

            A draft is created together with its app and its `created_at` is never refreshed,
            so ordering purely by publish time would put it last — off the first page entirely
            once the app has accumulated enough published versions.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id="workflow-3")
            app_created_at = datetime(2026, 1, 1)

            sqlite_session.add(
                TestWorkflowAssociatedDataFactory.create_workflow(
                    workflow_id="workflow-draft",
                    version=Workflow.VERSION_DRAFT,
                    created_at=app_created_at,
                )
            )
            sqlite_session.add_all(
                [
                    TestWorkflowAssociatedDataFactory.create_workflow(
                        workflow_id=f"workflow-{i}",
                        version=f"2026-02-0{i} 00:00:00",
                        created_at=app_created_at + timedelta(days=i),
                    )
                    for i in range(1, 4)
                ]
            )
            sqlite_session.commit()

            workflows, _ = workflow_service.get_all_published_workflow(
                session=sqlite_session, app_model=app, page=1, limit=2, user_id=None
            )

            assert [workflow.id for workflow in workflows] == ["workflow-draft", "workflow-3"]

        def test_get_all_published_workflow_excludes_draft_when_requested(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """`include_draft=False` filters the draft out at query level so callers that
            only understand published versions (e.g. the openapi version-list op, where the
            draft breaks restore and ordering) get an exact page.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id="workflow-3")
            app_created_at = datetime(2026, 1, 1)

            sqlite_session.add(
                TestWorkflowAssociatedDataFactory.create_workflow(
                    workflow_id="workflow-draft",
                    version=Workflow.VERSION_DRAFT,
                    created_at=app_created_at,
                )
            )
            sqlite_session.add(
                TestWorkflowAssociatedDataFactory.create_workflow(
                    workflow_id="workflow-3",
                    version="2026-02-01 00:00:00",
                    created_at=app_created_at + timedelta(days=1),
                )
            )
            sqlite_session.commit()

            workflows, has_more = workflow_service.get_all_published_workflow(
                session=sqlite_session, app_model=app, page=1, limit=10, user_id=None, include_draft=False
            )

            assert [workflow.id for workflow in workflows] == ["workflow-3"]
            assert has_more is False

        def test_get_all_published_workflow_has_more(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test get_all_published_workflow indicates has_more when results exceed limit.

            The has_more flag tells the UI whether to show a "Load More" button.
            This is determined by fetching limit+1 records and checking if we got that many.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id="workflow-123")

            sqlite_session.add_all(
                [
                    TestWorkflowAssociatedDataFactory.create_workflow(workflow_id=f"workflow-{i}", version=f"v{i}")
                    for i in range(11)
                ]
            )
            sqlite_session.commit()

            workflows, has_more = workflow_service.get_all_published_workflow(
                session=sqlite_session, app_model=app, page=1, limit=10, user_id=None
            )

            assert len(workflows) == 10
            assert has_more is True

        def test_get_all_published_workflow_no_workflow_id(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """Test get_all_published_workflow returns empty when app has no workflow_id."""
            app = TestWorkflowAssociatedDataFactory.create_app(workflow_id=None)

            workflows, has_more = workflow_service.get_all_published_workflow(
                session=sqlite_session, app_model=app, page=1, limit=10, user_id=None
            )

            assert workflows == []
            assert has_more is False

        # ==================== Update Workflow Tests ====================
        # These tests verify updating workflow metadata (name, comments, etc.)

        def test_update_workflow_success(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test update_workflow updates workflow attributes.

            Allows updating metadata like marked_name and marked_comment
            without creating a new version. Only specific fields are allowed
            to prevent accidental modification of workflow logic.
            """
            workflow_id = "workflow-123"
            tenant_id = "tenant-456"
            app_id = "app-789"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id=app_id, workflow_id=workflow_id)
            account_id = "user-123"
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id, tenant_id=tenant_id, app_id=app_id
            )
            sqlite_session.add(workflow)
            sqlite_session.commit()

            result = workflow_service.update_workflow(
                session=sqlite_session,
                account_id=account_id,
                data={"marked_name": "Updated Name", "marked_comment": "Updated Comment"},
                workflow_ref=workflow_ref,
            )

            sqlite_session.flush()
            assert result is workflow
            assert workflow.marked_name == "Updated Name"
            assert workflow.marked_comment == "Updated Comment"
            assert workflow.updated_by == account_id

        def test_update_workflow_not_found(self, workflow_service: WorkflowService, sqlite_session: Session):
            """Test update_workflow returns None when workflow not found."""
            result = workflow_service.update_workflow(
                session=sqlite_session,
                account_id="user-123",
                data={"marked_name": "Test"},
                workflow_ref=WorkflowRef(tenant_id="tenant-456", owner_id="app-789", workflow_id="nonexistent"),
            )

            assert result is None

        def test_update_workflow_with_ref_scopes_lookup_to_app(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """Test update_workflow includes the trusted app owner in the lookup."""
            workflow_id = "workflow-123"
            tenant_id = "tenant-456"
            app_id = "app-789"
            account_id = "user-123"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id="other-app", workflow_id=workflow_id)
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id, tenant_id=tenant_id, app_id=app_id
            )
            sqlite_session.add(workflow)
            sqlite_session.commit()

            result = workflow_service.update_workflow(
                session=sqlite_session,
                account_id=account_id,
                data={"marked_name": "Updated Name"},
                workflow_ref=workflow_ref,
            )

            assert result is None
            assert workflow.marked_name == ""

        # ==================== Delete Workflow Tests ====================
        # These tests verify workflow deletion with safety checks

        def test_delete_workflow_success(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test delete_workflow successfully deletes a published workflow.

            Users can delete old published versions they no longer need.
            This helps manage storage and keeps the version list clean.
            """
            workflow_id = "workflow-123"
            tenant_id = "tenant-456"
            app_id = "app-789"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id=app_id, workflow_id=workflow_id)
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id, tenant_id=tenant_id, app_id=app_id, version="v1"
            )
            inline_binding = WorkflowAgentNodeBinding(
                id="inline-binding",
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_id=workflow_id,
                workflow_version="v1",
                node_id="inline-node",
                binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                agent_id="inline-agent",
                current_snapshot_id="snapshot-1",
                node_job_config={},
            )
            roster_binding = WorkflowAgentNodeBinding(
                id="roster-binding",
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_id=workflow_id,
                workflow_version="v1",
                node_id="roster-node",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                agent_id="roster-agent",
                current_snapshot_id="snapshot-2",
                node_job_config={},
            )
            non_target_bindings = [
                WorkflowAgentNodeBinding(
                    id=f"non-target-{key}",
                    tenant_id="other-tenant" if key == "tenant" else tenant_id,
                    app_id="other-app" if key == "app" else app_id,
                    workflow_id="other-workflow" if key == "workflow" else workflow_id,
                    workflow_version="other-version" if key == "version" else workflow.version,
                    node_id=f"{key}-node",
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                    agent_id=f"{key}-inline-agent",
                    current_snapshot_id=f"{key}-snapshot",
                    node_job_config={},
                )
                for key in ("tenant", "app", "workflow", "version")
            ]
            sqlite_session.add_all([workflow, inline_binding, roster_binding, *non_target_bindings])
            sqlite_session.commit()

            result = workflow_service.delete_workflow(session=sqlite_session, workflow_ref=workflow_ref)
            sqlite_session.flush()

            assert result == ["inline-agent"]
            assert sqlite_session.get(Workflow, workflow_id) is None
            assert sqlite_session.get(WorkflowAgentNodeBinding, inline_binding.id) is None
            assert sqlite_session.get(WorkflowAgentNodeBinding, roster_binding.id) is None
            for binding in non_target_bindings:
                assert sqlite_session.get(WorkflowAgentNodeBinding, binding.id) is binding

        def test_delete_workflow_locks_source_until_caller_commits(
            self, workflow_service: WorkflowService, sqlite_session: Session, mocker: MockerFixture
        ):
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(version="v1")
            workflow_ref = WorkflowRef(
                tenant_id=workflow.tenant_id,
                owner_id=workflow.app_id,
                workflow_id=workflow.id,
            )
            session = sqlite_session
            session.add(workflow)
            session.commit()
            lookup = mocker.spy(session, "scalar")

            result = workflow_service.delete_workflow(session=session, workflow_ref=workflow_ref)

            stmt = lookup.call_args_list[0].args[0]
            sql = str(stmt.compile(dialect=postgresql.dialect()))
            assert result == []
            assert "FOR UPDATE" in sql
            assert session.in_transaction()
            assert workflow in session.deleted
            session.commit()
            assert session.get(Workflow, workflow.id) is None

        def test_delete_workflow_with_ref_scopes_lookup_to_app(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """Test delete_workflow includes the trusted app owner in the lookup."""
            workflow_id = "workflow-123"
            tenant_id = "tenant-456"
            app_id = "app-789"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id="other-app", workflow_id=workflow_id)
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id, tenant_id=tenant_id, app_id=app_id, version="v1"
            )
            sqlite_session.add(workflow)
            sqlite_session.commit()

            with pytest.raises(ValueError, match="not found"):
                workflow_service.delete_workflow(session=sqlite_session, workflow_ref=workflow_ref)

            assert sqlite_session.get(Workflow, workflow_id) is workflow

        def test_delete_workflow_draft_raises_error(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test delete_workflow raises error when trying to delete draft.

            Draft workflows cannot be deleted - they're the working copy.
            Users can only delete published versions to clean up old snapshots.
            """
            workflow_id = "workflow-123"
            tenant_id = "tenant-456"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id="app-789", workflow_id=workflow_id)
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id,
                tenant_id=tenant_id,
                app_id=workflow_ref.owner_id,
                version=Workflow.VERSION_DRAFT,
            )
            sqlite_session.add(workflow)
            sqlite_session.commit()

            with pytest.raises(DraftWorkflowDeletionError, match="Cannot delete draft workflow"):
                workflow_service.delete_workflow(session=sqlite_session, workflow_ref=workflow_ref)

        def test_delete_workflow_in_use_by_app_raises_error(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test delete_workflow raises error when workflow is in use by app.

            Cannot delete a workflow version that's currently published/active.
            This would break the app for users. Must publish a different version first.
            """
            workflow_id = "workflow-123"
            tenant_id = "tenant-456"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id="app-789", workflow_id=workflow_id)
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id, tenant_id=tenant_id, app_id=workflow_ref.owner_id, version="v1"
            )
            app = App(
                id="active-app",
                tenant_id=tenant_id,
                name="Active App",
                description="",
                mode=AppMode.WORKFLOW,
                workflow_id=workflow_id,
                enable_site=True,
                enable_api=True,
                max_active_requests=0,
            )
            sqlite_session.add_all([workflow, app])
            sqlite_session.commit()

            with pytest.raises(WorkflowInUseError, match="currently in use by app"):
                workflow_service.delete_workflow(session=sqlite_session, workflow_ref=workflow_ref)

        def test_delete_workflow_published_as_tool_raises_error(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test delete_workflow raises error when workflow is published as tool.

            Workflows can be published as reusable tools for other workflows.
            Cannot delete a version that's being used as a tool, as this would
            break other workflows that depend on it.
            """
            workflow_id = "workflow-123"
            tenant_id = "tenant-456"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id="app-789", workflow_id=workflow_id)
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id=workflow_id, tenant_id=tenant_id, app_id=workflow_ref.owner_id, version="v1"
            )
            tool_provider = WorkflowToolProvider(
                name="workflow-tool",
                label="Workflow Tool",
                icon="icon.svg",
                app_id=workflow.app_id,
                version=workflow.version,
                user_id="user-123",
                tenant_id=workflow.tenant_id,
                description="Test provider",
                parameter_configuration="[]",
            )
            sqlite_session.add_all([workflow, tool_provider])
            sqlite_session.commit()

            with pytest.raises(WorkflowInUseError, match="published as a tool"):
                workflow_service.delete_workflow(session=sqlite_session, workflow_ref=workflow_ref)

        def test_delete_workflow_not_found_raises_error(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """Test delete_workflow raises error when workflow not found."""
            workflow_id = "nonexistent"
            tenant_id = "tenant-456"
            workflow_ref = WorkflowRef(tenant_id=tenant_id, owner_id="app-789", workflow_id=workflow_id)

            with pytest.raises(ValueError, match="not found"):
                workflow_service.delete_workflow(session=sqlite_session, workflow_ref=workflow_ref)

        # ==================== Get Default Block Config Tests ====================
        # These tests verify retrieval of default node configurations

        def test_get_default_block_configs(self, workflow_service: WorkflowService):
            """
            Test get_default_block_configs returns list of default configs.

            Returns default configurations for all available node types.
            Used by the UI to populate the node palette and provide sensible defaults
            when users add new nodes to their workflow.
            """
            with patch("services.workflow_service.get_node_type_classes_mapping") as mock_mapping:
                # Mock node class with default config
                mock_node_class = MagicMock()
                mock_node_class.get_default_config.return_value = {"type": "llm", "config": {}}

                mock_mapping.return_value = {BuiltinNodeTypes.LLM: {"latest": mock_node_class}}

                with patch("services.workflow_service.LATEST_VERSION", "latest"):
                    result = workflow_service.get_default_block_configs()

                    assert len(result) > 0

        def test_get_default_block_configs_http_request_injects_default_config(self, workflow_service: WorkflowService):
            injected_config = HttpRequestNodeConfig(
                max_connect_timeout=15,
                max_read_timeout=25,
                max_write_timeout=35,
                max_binary_size=4096,
                max_text_size=2048,
                ssl_verify=True,
                ssrf_default_max_retries=6,
            )

            with (
                patch("services.workflow_service.get_node_type_classes_mapping") as mock_mapping,
                patch("services.workflow_service.LATEST_VERSION", "latest"),
                patch(
                    "services.workflow_service.build_http_request_config",
                    return_value=injected_config,
                ) as mock_build_config,
            ):
                mock_http_node_class = MagicMock()
                mock_http_node_class.get_default_config.return_value = {"type": "http-request", "config": {}}
                mock_llm_node_class = MagicMock()
                mock_llm_node_class.get_default_config.return_value = {"type": "llm", "config": {}}
                mock_mapping.return_value = {
                    BuiltinNodeTypes.HTTP_REQUEST: {"latest": mock_http_node_class},
                    BuiltinNodeTypes.LLM: {"latest": mock_llm_node_class},
                }

                result = workflow_service.get_default_block_configs()

                assert result == [
                    {"type": "http-request", "config": {}},
                    {"type": "llm", "config": {}},
                ]
                mock_build_config.assert_called_once()
                passed_http_filters = mock_http_node_class.get_default_config.call_args.kwargs["filters"]
                assert passed_http_filters[HTTP_REQUEST_CONFIG_FILTER_KEY] is injected_config
                mock_llm_node_class.get_default_config.assert_called_once_with(filters=None)

        def test_get_default_block_config_for_node_type(self, workflow_service: WorkflowService):
            """
            Test get_default_block_config returns config for specific node type.

            Returns the default configuration for a specific node type (e.g., LLM, HTTP).
            This includes default values for all required and optional parameters.
            """
            with (
                patch("services.workflow_service.get_node_type_classes_mapping") as mock_mapping,
                patch("services.workflow_service.LATEST_VERSION", "latest"),
            ):
                # Mock node class with default config
                mock_node_class = MagicMock()
                mock_config = {"type": "llm", "config": {"provider": "openai"}}
                mock_node_class.get_default_config.return_value = mock_config

                # Create a mock mapping that includes BuiltinNodeTypes.LLM
                mock_mapping.return_value = {BuiltinNodeTypes.LLM: {"latest": mock_node_class}}

                result = workflow_service.get_default_block_config(BuiltinNodeTypes.LLM)

                assert result == mock_config
                mock_node_class.get_default_config.assert_called_once()

        def test_get_default_block_config_invalid_node_type(self, workflow_service: WorkflowService):
            """Test get_default_block_config returns empty dict for invalid node type."""
            with patch("services.workflow_service.get_node_type_classes_mapping") as mock_mapping:
                mock_mapping.return_value = {}

                # Use a valid NodeType but one that's not in the mapping
                result = workflow_service.get_default_block_config(BuiltinNodeTypes.LLM)

                assert result == {}

        def test_get_default_block_config_http_request_injects_default_config(self, workflow_service: WorkflowService):
            injected_config = HttpRequestNodeConfig(
                max_connect_timeout=11,
                max_read_timeout=22,
                max_write_timeout=33,
                max_binary_size=4096,
                max_text_size=2048,
                ssl_verify=False,
                ssrf_default_max_retries=7,
            )

            with (
                patch("services.workflow_service.get_node_type_classes_mapping") as mock_mapping,
                patch("services.workflow_service.LATEST_VERSION", "latest"),
                patch(
                    "services.workflow_service.build_http_request_config",
                    return_value=injected_config,
                ) as mock_build_config,
            ):
                mock_node_class = MagicMock()
                expected = {"type": "http-request", "config": {}}
                mock_node_class.get_default_config.return_value = expected
                mock_mapping.return_value = {BuiltinNodeTypes.HTTP_REQUEST: {"latest": mock_node_class}}

                result = workflow_service.get_default_block_config(BuiltinNodeTypes.HTTP_REQUEST)

                assert result == expected
                mock_build_config.assert_called_once()
                passed_filters = mock_node_class.get_default_config.call_args.kwargs["filters"]
                assert passed_filters[HTTP_REQUEST_CONFIG_FILTER_KEY] is injected_config

        def test_get_default_block_config_http_request_uses_passed_config(self, workflow_service: WorkflowService):
            provided_config = HttpRequestNodeConfig(
                max_connect_timeout=13,
                max_read_timeout=23,
                max_write_timeout=34,
                max_binary_size=8192,
                max_text_size=4096,
                ssl_verify=True,
                ssrf_default_max_retries=2,
            )

            with (
                patch("services.workflow_service.get_node_type_classes_mapping") as mock_mapping,
                patch("services.workflow_service.LATEST_VERSION", "latest"),
                patch("services.workflow_service.build_http_request_config") as mock_build_config,
            ):
                mock_node_class = MagicMock()
                expected = {"type": "http-request", "config": {}}
                mock_node_class.get_default_config.return_value = expected
                mock_mapping.return_value = {BuiltinNodeTypes.HTTP_REQUEST: {"latest": mock_node_class}}

                result = workflow_service.get_default_block_config(
                    BuiltinNodeTypes.HTTP_REQUEST,
                    filters={HTTP_REQUEST_CONFIG_FILTER_KEY: provided_config},
                )

                assert result == expected
                mock_build_config.assert_not_called()
                passed_filters = mock_node_class.get_default_config.call_args.kwargs["filters"]
                assert passed_filters[HTTP_REQUEST_CONFIG_FILTER_KEY] is provided_config

        def test_get_default_block_config_http_request_malformed_config_raises_type_error(
            self, workflow_service: WorkflowService
        ):
            with (
                patch(
                    "services.workflow_service.get_node_type_classes_mapping",
                    return_value={BuiltinNodeTypes.HTTP_REQUEST: {"latest": HttpRequestNode}},
                ),
                patch("services.workflow_service.LATEST_VERSION", "latest"),
            ):
                with pytest.raises(TypeError, match="http_request_config must be an HttpRequestNodeConfig instance"):
                    workflow_service.get_default_block_config(
                        BuiltinNodeTypes.HTTP_REQUEST,
                        filters={HTTP_REQUEST_CONFIG_FILTER_KEY: "invalid"},
                    )

        # ==================== Workflow Conversion Tests ====================
        # These tests verify converting basic apps to workflow apps

        def test_convert_to_workflow_from_chat_app(self, workflow_service: WorkflowService, sqlite_session: Session):
            """
            Test convert_to_workflow converts chat app to workflow.

            Allows users to migrate from simple chat apps to advanced workflow apps.
            The conversion creates equivalent workflow nodes from the chat configuration,
            giving users more control and customization options.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.CHAT)
            account = TestWorkflowAssociatedDataFactory.create_account()
            args = {
                "name": "Converted Workflow",
                "icon_type": "emoji",
                "icon": "🤖",
                "icon_background": "#FFEAD5",
            }

            with patch("services.workflow_service.WorkflowConverter") as mock_converter_type:
                mock_converter = mock_converter_type.return_value
                mock_new_app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.WORKFLOW)
                mock_converter.convert_to_workflow.return_value = mock_new_app

                result = workflow_service.convert_to_workflow(app, account, args, session=sqlite_session)

                assert result == mock_new_app
                mock_converter.convert_to_workflow.assert_called_once()

        def test_convert_to_workflow_from_completion_app(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test convert_to_workflow converts completion app to workflow.

            Similar to chat conversion, but for completion-style apps.
            Completion apps are simpler (single prompt-response), so the
            conversion creates a basic workflow with fewer nodes.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.COMPLETION)
            account = TestWorkflowAssociatedDataFactory.create_account()
            args = {"name": "Converted Workflow"}

            with patch("services.workflow_service.WorkflowConverter") as mock_converter_type:
                mock_converter = mock_converter_type.return_value
                mock_new_app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.WORKFLOW)
                mock_converter.convert_to_workflow.return_value = mock_new_app

                result = workflow_service.convert_to_workflow(app, account, args, session=sqlite_session)

                assert result == mock_new_app

        def test_convert_to_workflow_invalid_mode_raises_error(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ):
            """
            Test convert_to_workflow raises error for invalid app mode.

            Only chat and completion apps can be converted to workflows.
            Apps that are already workflows or have other modes cannot be converted.
            """
            app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.WORKFLOW)
            account = TestWorkflowAssociatedDataFactory.create_account()
            args = {}

            with pytest.raises(ValueError, match="not supported convert to workflow"):
                workflow_service.convert_to_workflow(app, account, args, session=sqlite_session)

        @pytest.mark.parametrize("collaborative", [False, True])
        @pytest.mark.parametrize(
            "credential_settings",
            [
                {"credential_source": "end_user", "end_user_auth": {}},
                {
                    "credential_source": "end_user",
                    "end_user_auth": {"allowed_credential_types": ["oauth2", "api-key"], "purpose": "Read mail."},
                    "test_credential_id": "workspace-test-credential",
                },
                {"credential_source": "reuse_node"},
                {"credential_source": "reuse_node", "reuse_node_id": "workspace"},
            ],
        )
        def test_sync_draft_preserves_tool_credentials_and_unfinished_configuration(
            self,
            workflow_service: WorkflowService,
            sqlite_session: Session,
            collaborative: bool,
            credential_settings: dict[str, object],
        ) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            graph = {
                "nodes": [
                    {
                        "id": "personal",
                        "data": {
                            "type": "tool",
                            "provider_type": "builtin",
                            "provider_id": "langgenius/mail/mail",
                            **credential_settings,
                        },
                    },
                    {"id": "workspace", "data": {"type": "tool", "credential_id": "shared"}},
                ],
                "edges": [],
            }
            with patch("services.workflow_service.app_draft_workflow_was_synced"):
                saved = workflow_service.sync_draft_workflow(
                    app_model=app,
                    graph=graph,
                    features={},
                    unique_hash=None,
                    account=account,
                    environment_variables=[],
                    conversation_variables=[],
                    session=sqlite_session,
                    graph_only=collaborative,
                )

            sqlite_session.expire(saved)
            loaded = workflow_service.get_draft_workflow(app, session=sqlite_session)
            assert loaded is not None
            assert loaded.graph_dict == graph

        def test_malformed_tool_credentials_do_not_replace_the_saved_graph(
            self, workflow_service: WorkflowService, sqlite_session: Session
        ) -> None:
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            sqlite_session.add(workflow)
            sqlite_session.commit()
            original = workflow.graph_dict
            invalid = {"nodes": [{"id": "personal", "data": {"type": "tool", "credential_source": "invalid"}}]}

            with pytest.raises(ValueError, match="personal.*credential_source"):
                workflow_service.sync_draft_workflow(
                    app_model=TestWorkflowAssociatedDataFactory.create_app(),
                    graph=invalid,
                    features={},
                    unique_hash=workflow.unique_hash,
                    account=TestWorkflowAssociatedDataFactory.create_account(),
                    environment_variables=[],
                    conversation_variables=[],
                    session=sqlite_session,
                )

            assert workflow.graph_dict == original

    # ===========================================================================
    # TestWorkflowServiceCredentialValidation
    # Tests for _validate_workflow_credentials and related private helpers
    # ===========================================================================

    @pytest.mark.usefixtures("sqlite_session")
    class TestWorkflowServiceCredentialValidation:
        """
        Tests for the private credential-validation helpers on WorkflowService.

        These helpers gate `publish_workflow` when `PluginManager` is enabled.
        Each test focuses on a distinct branch inside `_validate_workflow_credentials`,
        `_validate_llm_model_config`, `_check_default_tool_credential`, and the
        load-balancing path.
        """

        @pytest.fixture
        def service(self, sqlite_engine: _workflow_service_Engine) -> WorkflowService:
            return WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))

        @staticmethod
        def _make_workflow(nodes: list[dict]) -> Workflow:
            return TestWorkflowAssociatedDataFactory.create_workflow(
                tenant_id="tenant-1",
                app_id="app-1",
                graph={"nodes": nodes, "edges": []},
            )

        # --- _validate_workflow_credentials: tool node (with credential_id) ---

        def test_validate_workflow_credentials_should_check_tool_credential_when_credential_id_present(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            # Arrange
            nodes = [
                {
                    "id": "tool-node",
                    "data": {
                        "type": "tool",
                        "provider_id": "my-provider",
                        "credential_id": "cred-123",
                    },
                }
            ]
            workflow = self._make_workflow(nodes)

            # Act + Assert
            with patch("core.helper.credential_utils.check_credential_policy_compliance") as mock_check:
                # Should not raise; mock allows the call
                service._validate_workflow_credentials(workflow, session=sqlite_session)
                mock_check.assert_called_once()

        def test_validate_workflow_credentials_should_check_default_credential_when_no_credential_id(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            # Arrange
            nodes = [
                {
                    "id": "tool-node",
                    "data": {
                        "type": "tool",
                        "provider_id": "my-provider",
                        # No credential_id — should fall back to default
                    },
                }
            ]
            workflow = self._make_workflow(nodes)

            # Act
            with patch.object(service, "_check_default_tool_credential") as mock_default:
                service._validate_workflow_credentials(workflow, session=sqlite_session)

            # Assert
            mock_default.assert_called_once_with("tenant-1", "my-provider", session=sqlite_session)

        def test_validate_workflow_credentials_should_skip_tool_node_without_provider(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Tool nodes without a provider_id should be silently skipped."""
            # Arrange
            nodes = [{"id": "tool-node", "data": {"type": "tool"}}]
            workflow = self._make_workflow(nodes)

            # Act + Assert (no error raised)
            with patch.object(service, "_check_default_tool_credential") as mock_default:
                service._validate_workflow_credentials(workflow, session=sqlite_session)
                mock_default.assert_not_called()

        def test_validate_workflow_credentials_should_validate_llm_node_with_model_config(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            # Arrange
            nodes = [
                {
                    "id": "llm-node",
                    "data": {
                        "type": "llm",
                        "model": {"provider": "openai", "name": "gpt-4"},
                    },
                }
            ]
            workflow = self._make_workflow(nodes)

            # Act
            with (
                patch.object(service, "_validate_llm_model_config") as mock_llm,
                patch.object(service, "_validate_load_balancing_credentials"),
            ):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

            # Assert
            mock_llm.assert_called_once_with("tenant-1", "openai", "gpt-4")

        def test_validate_workflow_credentials_should_use_llm_environment_variable_model(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            workflow = self._make_workflow(
                [
                    {
                        "id": "llm-node",
                        "data": {
                            "type": "llm",
                            "model": {
                                "provider": "old-provider",
                                "name": "old-model",
                                "mode": "chat",
                                "completion_params": {"temperature": 0.2},
                            },
                            "model_selector": ["env", "shared_model"],
                        },
                    }
                ]
            )
            workflow.environment_variables = [
                LLMEnvironmentVariable(
                    name="shared_model",
                    value={
                        "provider": "new-provider",
                        "name": "new-model",
                        "mode": "chat",
                        "completion_params": {"temperature": 0.8},
                    },
                )
            ]

            with (
                patch.object(service, "_validate_llm_model_config") as validate_model,
                patch.object(service, "_validate_load_balancing_credentials") as validate_load_balancing,
            ):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

            validate_model.assert_called_once_with("tenant-1", "new-provider", "new-model")
            validated_node_data = validate_load_balancing.call_args.args[1]
            assert validated_node_data["model"] == {
                "provider": "new-provider",
                "name": "new-model",
                "mode": "chat",
                "completion_params": {"temperature": 0.8},
            }

        def test_validate_workflow_credentials_should_reject_llm_environment_variable_mode_mismatch(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            workflow = self._make_workflow(
                [
                    {
                        "id": "llm-node",
                        "data": {
                            "type": "llm",
                            "model": {"provider": "provider", "name": "model", "mode": "chat"},
                            "model_selector": ["env", "shared_model"],
                        },
                    }
                ]
            )
            workflow.environment_variables = [
                LLMEnvironmentVariable(
                    name="shared_model",
                    value={"provider": "provider", "name": "model", "mode": "completion"},
                )
            ]

            with pytest.raises(ValueError, match="uses mode 'completion'.*uses mode 'chat'"):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

        def test_validate_workflow_credentials_should_raise_for_llm_node_missing_model(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            """LLM nodes without provider AND name should raise ValueError."""
            # Arrange
            nodes = [
                {
                    "id": "llm-node",
                    "data": {"type": "llm", "model": {"provider": "openai"}},  # name missing
                }
            ]
            workflow = self._make_workflow(nodes)

            # Act + Assert
            with pytest.raises(ValueError, match="Missing provider or model configuration"):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

        def test_validate_workflow_credentials_should_wrap_unexpected_exception_in_value_error(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Non-ValueError exceptions from validation must be re-raised as ValueError."""
            # Arrange
            nodes = [
                {
                    "id": "llm-node",
                    "data": {
                        "type": "llm",
                        "model": {"provider": "openai", "name": "gpt-4"},
                    },
                }
            ]
            workflow = self._make_workflow(nodes)

            # Act + Assert
            with patch.object(service, "_validate_llm_model_config", side_effect=RuntimeError("boom")):
                with pytest.raises(ValueError, match="boom"):
                    service._validate_workflow_credentials(workflow, session=sqlite_session)

        def test_validate_workflow_credentials_should_validate_agent_node_model(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            # Arrange
            nodes = [
                {
                    "id": "agent-node",
                    "data": {
                        "type": "agent",
                        "agent_parameters": {
                            "model": {"value": {"provider": "openai", "model": "gpt-4"}},
                            "tools": {"value": []},
                        },
                    },
                }
            ]
            workflow = self._make_workflow(nodes)

            # Act
            with (
                patch.object(service, "_validate_llm_model_config") as mock_llm,
                patch.object(service, "_validate_load_balancing_credentials"),
            ):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

            # Assert
            mock_llm.assert_called_once_with("tenant-1", "openai", "gpt-4")

        def test_validate_workflow_credentials_should_validate_agent_tools(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Each agent tool with a provider should be checked for credential compliance."""
            # Arrange
            nodes = [
                {
                    "id": "agent-node",
                    "data": {
                        "type": "agent",
                        "agent_parameters": {
                            "model": {"value": {}},  # no model config
                            "tools": {
                                "value": [
                                    {"provider_name": "provider-a", "credential_id": "cred-a"},
                                    {"provider_name": "provider-b"},  # uses default
                                ]
                            },
                        },
                    },
                }
            ]
            workflow = self._make_workflow(nodes)

            # Act
            with (
                patch("core.helper.credential_utils.check_credential_policy_compliance") as mock_check,
                patch.object(service, "_check_default_tool_credential") as mock_default,
            ):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

            # Assert
            mock_check.assert_called_once()  # provider-a has credential_id
            mock_default.assert_called_once_with("tenant-1", "provider-b", session=sqlite_session)

        # --- _validate_llm_model_config ---

        def test_validate_llm_model_config_should_raise_value_error_on_failure(self, service: WorkflowService) -> None:
            """If ModelManager raises any exception it must be wrapped into ValueError."""
            # Arrange
            assembly = MagicMock()
            assembly.model_manager.get_model_instance.side_effect = RuntimeError("no key")

            with patch("services.workflow_service.create_plugin_model_assembly", return_value=assembly):
                # Act + Assert
                with pytest.raises(ValueError, match="Failed to validate LLM model configuration"):
                    service._validate_llm_model_config("tenant-1", "openai", "gpt-4")

        def test_validate_llm_model_config_success(self, service: WorkflowService) -> None:
            """Test success path with ProviderManager and Model entities."""
            mock_model = MagicMock()
            mock_model.model = "gpt-4"
            mock_model.provider.provider = "openai"

            mock_configs = MagicMock()
            mock_configs.get_models.return_value = [mock_model]
            assembly = MagicMock()
            assembly.provider_manager.get_configurations.return_value = mock_configs

            with patch("services.workflow_service.create_plugin_model_assembly", return_value=assembly):
                # Act
                service._validate_llm_model_config("tenant-1", "openai", "gpt-4")

                # Assert
                mock_model.raise_for_status.assert_called_once()
                assembly.model_manager.get_model_instance.assert_called_once_with(
                    tenant_id="tenant-1",
                    provider="openai",
                    model_type=ModelType.LLM,
                    model="gpt-4",
                )

        def test_validate_llm_model_config_model_not_found(self, service: WorkflowService) -> None:
            """Test ValueError when model is not found in provider configurations."""
            mock_configs = MagicMock()
            mock_configs.get_models.return_value = []  # No models
            assembly = MagicMock()
            assembly.provider_manager.get_configurations.return_value = mock_configs

            with patch("services.workflow_service.create_plugin_model_assembly", return_value=assembly):
                # Act + Assert
                with pytest.raises(ValueError, match="Model gpt-4 not found for provider openai"):
                    service._validate_llm_model_config("tenant-1", "openai", "gpt-4")

        # --- _check_default_tool_credential ---

        def test_check_default_tool_credential_should_silently_pass_when_no_provider_found(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Missing BuiltinToolProvider → plugin requires no credentials → no error."""
            service._check_default_tool_credential("tenant-1", "some-provider", session=sqlite_session)

        def test_check_default_tool_credential_should_raise_when_compliance_fails(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            provider = BuiltinToolProvider(
                name="API key",
                tenant_id="tenant-1",
                user_id="user-1",
                provider="some-provider",
            )
            sqlite_session.add(provider)
            sqlite_session.commit()

            with patch(
                "core.helper.credential_utils.check_credential_policy_compliance", side_effect=Exception("denied")
            ):
                with pytest.raises(ValueError, match="Failed to validate default credential"):
                    service._check_default_tool_credential("tenant-1", "some-provider", session=sqlite_session)

        # --- _is_load_balancing_enabled ---

        def test_is_load_balancing_enabled_should_return_false_when_provider_not_found(
            self, service: WorkflowService
        ) -> None:
            with patch("core.provider_manager.ProviderManager.get_configurations") as mock_get_configs:
                mock_configs = MagicMock()
                mock_configs.get.return_value = None  # provider not found
                mock_get_configs.return_value = mock_configs

                # Act
                result = service._is_load_balancing_enabled("tenant-1", "openai", "gpt-4")

            # Assert
            assert result is False

        def test_is_load_balancing_enabled_should_return_true_when_setting_enabled(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            with patch("core.provider_manager.ProviderManager.get_configurations") as mock_get_configs:
                mock_provider_config = MagicMock()
                mock_provider_model_setting = MagicMock()
                mock_provider_model_setting.load_balancing_enabled = True
                mock_provider_config.get_provider_model_setting.return_value = mock_provider_model_setting

                mock_configs = MagicMock()
                mock_configs.get.return_value = mock_provider_config
                mock_get_configs.return_value = mock_configs

                # Act
                result = service._is_load_balancing_enabled("tenant-1", "openai", "gpt-4")

            # Assert
            assert result is True

        def test_is_load_balancing_enabled_should_return_false_on_exception(self, service: WorkflowService) -> None:
            """Any exception should be swallowed and return False."""
            # Arrange
            with patch("core.provider_manager.ProviderManager.get_configurations", side_effect=RuntimeError("db down")):
                # Act
                result = service._is_load_balancing_enabled("tenant-1", "openai", "gpt-4")

            # Assert
            assert result is False

        # --- _get_load_balancing_configs ---

        def test_get_load_balancing_configs_should_return_empty_list_on_exception(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Any exception during LB config retrieval should return an empty list."""
            # Arrange
            with patch(
                "services.model_load_balancing_service.ModelLoadBalancingService.get_load_balancing_configs",
                side_effect=RuntimeError("fail"),
            ):
                # Act
                result = service._get_load_balancing_configs("tenant-1", "openai", "gpt-4", session=sqlite_session)

            # Assert
            assert result == []

        def test_get_load_balancing_configs_should_merge_predefined_and_custom(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            # Arrange
            predefined = [{"credential_id": "cred-a"}, {"credential_id": None}]
            custom = [{"credential_id": "cred-b"}]
            with patch(
                "services.model_load_balancing_service.ModelLoadBalancingService.get_load_balancing_configs",
                side_effect=[
                    (None, predefined),  # first call: predefined-model
                    (None, custom),  # second call: custom-model
                ],
            ):
                # Act
                result = service._get_load_balancing_configs("tenant-1", "openai", "gpt-4", session=sqlite_session)

            # Assert — only entries with a credential_id should be returned
            assert len(result) == 2
            assert all(c["credential_id"] for c in result)

        # --- _validate_load_balancing_credentials ---

        def test_validate_load_balancing_credentials_should_skip_when_no_model_config(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            """Missing provider or model in node_data should be a no-op."""
            # Arrange
            node_data: dict[str, Any] = {}  # no model key

            # Act + Assert (no error expected)
            service._validate_load_balancing_credentials("tenant-1", node_data, "node-1", session=sqlite_session)

        def test_validate_load_balancing_credentials_should_skip_when_lb_not_enabled(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            # Arrange
            node_data = {"model": {"provider": "openai", "name": "gpt-4"}}

            # Act + Assert (no error expected)
            with patch.object(service, "_is_load_balancing_enabled", return_value=False):
                service._validate_load_balancing_credentials("tenant-1", node_data, "node-1", session=sqlite_session)

        def test_validate_load_balancing_credentials_should_raise_when_compliance_fails(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            # Arrange
            node_data = {"model": {"provider": "openai", "name": "gpt-4"}}
            lb_configs = [{"credential_id": "cred-lb-1"}]

            # Act + Assert
            with (
                patch.object(service, "_is_load_balancing_enabled", return_value=True),
                patch.object(service, "_get_load_balancing_configs", return_value=lb_configs),
                patch(
                    "core.helper.credential_utils.check_credential_policy_compliance",
                    side_effect=Exception("policy violation"),
                ),
            ):
                with pytest.raises(ValueError, match="Invalid load balancing credentials"):
                    service._validate_load_balancing_credentials(
                        "tenant-1", node_data, "node-1", session=sqlite_session
                    )

        @pytest.mark.parametrize("credential_id", [None, "old-workspace-credential"])
        @pytest.mark.parametrize("source", ["end_user", "reuse_node"])
        def test_indirect_credentials_do_not_check_workspace_or_test_credentials(
            self, service: WorkflowService, sqlite_session: Session, credential_id: str | None, source: str
        ) -> None:
            workflow = self._make_workflow(
                [
                    {
                        "id": "personal",
                        "data": {
                            "type": "tool",
                            "provider_id": "langgenius/mail/mail",
                            "credential_source": source,
                            "credential_id": credential_id,
                            "test_credential_id": "deleted-test-credential",
                        },
                    }
                ]
            )

            with (
                patch.object(service, "_check_default_tool_credential") as check_default,
                patch("core.helper.credential_utils.check_credential_policy_compliance") as check_policy,
            ):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

            check_default.assert_not_called()
            check_policy.assert_not_called()

        def test_reused_workspace_credential_is_checked_on_the_target_node(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            workflow = self._make_workflow(
                [
                    {"id": "target", "data": {"type": "tool", "provider_id": "provider", "credential_id": "shared"}},
                    {
                        "id": "reuse",
                        "data": {
                            "type": "tool",
                            "provider_id": "provider",
                            "credential_source": "reuse_node",
                            "reuse_node_id": "target",
                        },
                    },
                ]
            )
            with (
                patch.object(service, "_check_default_tool_credential") as check_default,
                patch("core.helper.credential_utils.check_credential_policy_compliance") as check_policy,
            ):
                service._validate_workflow_credentials(workflow, session=sqlite_session)

            check_default.assert_not_called()
            check_policy.assert_called_once()
            assert check_policy.call_args.kwargs["credential_id"] == "shared"

    # ===========================================================================
    # TestWorkflowServiceExecutionHelpers
    # Tests for _apply_error_strategy, _populate_execution_result, _execute_node_safely
    # ===========================================================================

    class TestWorkflowServiceExecutionHelpers:
        """
        Tests for the private execution-result handling methods:
        _apply_error_strategy, _populate_execution_result, _execute_node_safely.
        """

        @pytest.fixture
        def service(self, sqlite_engine: _workflow_service_Engine) -> WorkflowService:
            return WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))

        # --- _apply_error_strategy ---

        def test_apply_error_strategy_should_return_exception_status_noderunresult(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node = MagicMock()
            node.error_strategy = ErrorStrategy.FAIL_BRANCH
            node.default_value_dict = {}
            original = NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                error="something went wrong",
                error_type="SomeError",
                inputs={"x": 1},
                outputs={},
            )

            # Act
            result = service._apply_error_strategy(node, original)

            # Assert
            assert result.status == WorkflowNodeExecutionStatus.EXCEPTION
            assert result.error == "something went wrong"
            assert result.metadata[WorkflowNodeExecutionMetadataKey.ERROR_STRATEGY] == ErrorStrategy.FAIL_BRANCH

        def test_apply_error_strategy_should_include_default_values_for_default_value_strategy(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node = MagicMock()
            node.error_strategy = ErrorStrategy.DEFAULT_VALUE
            node.default_value_dict = {"output_key": "fallback"}
            original = NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                error="err",
            )

            # Act
            result = service._apply_error_strategy(node, original)

            # Assert
            assert result.outputs.get("output_key") == "fallback"
            assert result.status == WorkflowNodeExecutionStatus.EXCEPTION

        # --- _populate_execution_result ---

        def test_populate_execution_result_should_set_succeeded_fields_when_run_succeeded(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node_execution = MagicMock(error=None)
            node_run_result = NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                inputs={"q": "hello"},
                process_data={"steps": 3},
                outputs={"answer": "hi"},
                metadata={WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: 10},
            )

            # Act
            with patch("services.workflow_service.WorkflowEntry.handle_special_values", side_effect=lambda x: x):
                service._populate_execution_result(node_execution, node_run_result, True, None)

            # Assert
            assert node_execution.status == WorkflowNodeExecutionStatus.SUCCEEDED
            assert node_execution.outputs == {"answer": "hi"}
            assert node_execution.error is None  # SUCCEEDED status doesn't set error

        def test_populate_execution_result_should_set_failed_status_and_error_when_not_succeeded(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node_execution = MagicMock(error=None)

            # Act
            service._populate_execution_result(node_execution, None, False, "catastrophic failure")

            # Assert
            assert node_execution.status == WorkflowNodeExecutionStatus.FAILED
            assert node_execution.error == "catastrophic failure"

        def test_failed_agent_preview_keeps_input_and_truncation_diagnostics(self, service: WorkflowService) -> None:
            note = {"selector": ["start", "text"], "original_characters": 4001, "limit": 4000, "sent_characters": 4000}
            result = NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs={"agent_backend_request": {"prompt": "accepted request"}},
                error="Agent failed after accepting the request",
                metadata={WorkflowNodeExecutionMetadataKey.AGENT_LOG: {"input_text_truncations": [note]}},
            )
            execution = WorkflowNodeExecution(
                id="execution",
                workflow_id="workflow",
                index=1,
                node_id="agent",
                node_type=BuiltinNodeTypes.AGENT,
                title="Agent",
                created_at=naive_utc_now(),
            )

            service._populate_execution_result(execution, result, False, result.error)

            assert execution.status == WorkflowNodeExecutionStatus.FAILED
            assert execution.error == result.error
            assert execution.inputs == result.inputs
            assert execution.metadata == result.metadata

        def test_populate_execution_result_should_set_error_field_for_exception_status(
            self, service: WorkflowService
        ) -> None:
            """A succeeded=True result with EXCEPTION status should still populate the error field."""
            # Arrange
            node_execution = MagicMock()
            node_run_result = NodeRunResult(
                status=WorkflowNodeExecutionStatus.EXCEPTION,
                error="constraint violated",
            )

            # Act
            with patch("services.workflow_service.WorkflowEntry.handle_special_values", side_effect=lambda x: x):
                service._populate_execution_result(node_execution, node_run_result, True, None)

            # Assert
            assert node_execution.status == WorkflowNodeExecutionStatus.EXCEPTION
            assert node_execution.error == "constraint violated"

        # --- _execute_node_safely ---

        def test_execute_node_safely_should_return_succeeded_result_on_happy_path(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node = MagicMock()
            node.error_strategy = None
            node_run_result = NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED)
            succeeded_event = NodeRunSucceededEvent(
                id=str(uuid.uuid4()),
                node_id="node-1",
                node_type=BuiltinNodeTypes.LLM,
                node_run_result=node_run_result,
                start_at=naive_utc_now(),
            )

            def invoke_fn():
                def _gen():
                    yield succeeded_event

                return node, _gen()

            # Act
            out_node, out_result, run_succeeded, error = service._execute_node_safely(invoke_fn)

            # Assert
            assert out_node is node
            assert run_succeeded is True
            assert error is None

        def test_execute_node_safely_should_return_failed_result_on_failed_event(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node = MagicMock()
            node.error_strategy = None
            node_run_result = NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                error="node exploded",
            )
            failed_event = NodeRunFailedEvent(
                id=str(uuid.uuid4()),
                node_id="node-1",
                node_type=BuiltinNodeTypes.LLM,
                node_run_result=node_run_result,
                start_at=naive_utc_now(),
                error="node exploded",
            )

            def invoke_fn():
                def _gen():
                    yield failed_event

                return node, _gen()

            # Act
            _, _, run_succeeded, error = service._execute_node_safely(invoke_fn)

            # Assert
            assert run_succeeded is False
            assert error == "node exploded"

        def test_execute_node_safely_should_handle_workflow_node_run_failed_error(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node = MagicMock()
            exc = WorkflowNodeRunFailedError(node, "runtime failure")

            def invoke_fn():
                raise exc

            # Act
            out_node, out_result, run_succeeded, error = service._execute_node_safely(invoke_fn)

            # Assert
            assert out_node is node
            assert out_result is None
            assert run_succeeded is False
            assert error == "runtime failure"

        def test_execute_node_safely_should_raise_when_no_result_event(self, service: WorkflowService) -> None:
            """If the generator produces no NodeRunSucceededEvent/NodeRunFailedEvent, ValueError is expected."""
            # Arrange
            node = MagicMock()
            node.error_strategy = None

            def invoke_fn():
                def _gen():
                    yield from []

                return node, _gen()

            # Act + Assert
            with pytest.raises(ValueError, match="no result returned"):
                service._execute_node_safely(invoke_fn)

        def test_execute_node_safely_ignores_other_external_wait_types(self, service: WorkflowService) -> None:
            state = RuntimeState(workflow_id="workflow", variable_pool=VariablePool(), start_at=0)
            node = StartNode(
                "start",
                StartNodeData(title="Start", variables=[]),
                init_params=build_test_graph_init_params(),
                runtime_state=state,
            )
            reason = ExternalWait(
                wait_type="other.approval",
                wait_id="approval",
                node_id=node.id,
                node_title=node.title,
                node_execution_id="execution",
                frame_id="root",
            )

            def events() -> Generator[NodeEvent]:
                yield NodeRunPauseRequestedEvent(
                    id=reason.node_execution_id,
                    node_id=node.id,
                    node_type=node.node_type,
                    reason=reason,
                )

            with pytest.raises(ValueError, match="no result returned"):
                service._execute_node_safely(lambda: (node, events()))

        # --- _apply_error_strategy with FAIL_BRANCH strategy ---

        def test_execute_node_safely_should_apply_error_strategy_on_failed_status(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            node = MagicMock()
            node.error_strategy = ErrorStrategy.FAIL_BRANCH
            node.default_value_dict = {}

            original_result = NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                error="oops",
                error_type="ValueError",
                inputs={},
            )
            failed_event = NodeRunFailedEvent(
                id=str(uuid.uuid4()),
                node_id="node-1",
                node_type=BuiltinNodeTypes.LLM,
                node_run_result=original_result,
                start_at=naive_utc_now(),
                error="oops",
            )

            def invoke_fn():
                def _gen():
                    yield failed_event

                return node, _gen()

            # Act
            _, result, run_succeeded, _ = service._execute_node_safely(invoke_fn)

            # Assert — after applying error strategy status becomes EXCEPTION
            assert result is not None
            assert result.status == WorkflowNodeExecutionStatus.EXCEPTION
            # run_succeeded should be True because EXCEPTION is in the succeeded set
            assert run_succeeded is True

    # ===========================================================================
    # TestWorkflowServiceGetNodeLastRun
    # Tests for get_node_last_run delegation to repository
    # ===========================================================================

    class TestWorkflowServiceGetNodeLastRun:
        @pytest.fixture
        def service(self, sqlite_engine: _workflow_service_Engine) -> WorkflowService:
            return WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))

        def test_get_node_last_run_should_delegate_to_repository(self, service: WorkflowService) -> None:
            # Arrange
            app = TestWorkflowAssociatedDataFactory.create_app(app_id="app-1", tenant_id="tenant-1")
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id="wf-1")
            expected = MagicMock()

            service._node_execution_service_repo = MagicMock()
            service._node_execution_service_repo.get_node_last_execution.return_value = expected

            # Act
            result = service.get_node_last_run(app, workflow, "node-42")

            # Assert
            assert result is expected
            service._node_execution_service_repo.get_node_last_execution.assert_called_once_with(
                tenant_id="tenant-1",
                app_id="app-1",
                workflow_id="wf-1",
                node_id="node-42",
            )

        def test_get_node_last_run_should_return_none_when_repository_returns_none(
            self, service: WorkflowService
        ) -> None:
            # Arrange
            app = TestWorkflowAssociatedDataFactory.create_app(app_id="a", tenant_id="t")
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id="w")
            service._node_execution_service_repo = MagicMock()
            service._node_execution_service_repo.get_node_last_execution.return_value = None

            # Act
            result = service.get_node_last_run(app, workflow, "node-x")

            # Assert
            assert result is None

    # ===========================================================================
    # TestWorkflowServiceModuleLevelHelpers
    # Tests for module-level helper functions exported from workflow_service
    # ===========================================================================

    class TestSetupVariablePool:
        """
        Tests for the module-level `_setup_variable_pool` function.
        This helper initialises the VariablePool used for single-step workflow execution.
        """

        def _make_workflow(self, workflow_type: str = WorkflowType.WORKFLOW) -> Workflow:
            return TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="wf-1",
                app_id="app-1",
                workflow_type=WorkflowType(workflow_type),
            )

        def test_setup_variable_pool_should_use_full_system_variables_for_start_node(
            self,
        ) -> None:
            # Arrange
            workflow = self._make_workflow()

            # Act
            with (
                patch("services.workflow_service.VariablePool") as mock_pool,
                patch("services.workflow_service.build_system_variables") as mock_build_system_variables,
                patch("services.workflow_service.build_bootstrap_variables") as mock_build_bootstrap_variables,
                patch("services.workflow_service.add_variables_to_pool") as mock_add_variables_to_pool,
                patch("services.workflow_service.add_node_inputs_to_pool") as mock_add_node_inputs_to_pool,
            ):
                _setup_variable_pool(
                    query="hello",
                    files=[],
                    user_id="u-1",
                    user_inputs={"k": "v"},
                    workflow=workflow,
                    node_id="start-node",
                    node_type=BuiltinNodeTypes.START,
                    conversation_id="conv-1",
                    conversation_variables=[],
                )

            # Assert — start nodes should build bootstrap variables and attach node inputs.
            mock_pool.assert_called_once_with()
            mock_build_system_variables.assert_called_once()
            mock_add_variables_to_pool.assert_called_once_with(
                mock_pool.return_value,
                mock_build_bootstrap_variables.return_value,
            )
            mock_add_node_inputs_to_pool.assert_called_once_with(
                mock_pool.return_value,
                node_id="start-node",
                inputs={"k": "v"},
            )

        def test_setup_variable_pool_should_read_the_timestamp_from_the_epoch(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            """sys.timestamp is a Unix timestamp, so it must not follow the host timezone."""
            if not hasattr(time, "tzset"):
                pytest.skip("tzset is only available on POSIX platforms")

            recorded_at = datetime(2024, 5, 1, tzinfo=UTC)
            previous_tz = os.environ.get("TZ")
            monkeypatch.setenv("TZ", "Asia/Shanghai")
            time.tzset()
            try:
                workflow = self._make_workflow()
                monkeypatch.setattr("services.workflow_service.naive_utc_now", lambda: recorded_at.replace(tzinfo=None))

                with (
                    patch("services.workflow_service.VariablePool"),
                    patch("services.workflow_service.build_system_variables") as mock_build_system_variables,
                    patch("services.workflow_service.build_bootstrap_variables"),
                    patch("services.workflow_service.add_variables_to_pool"),
                    patch("services.workflow_service.add_node_inputs_to_pool"),
                ):
                    _setup_variable_pool(
                        query="hello",
                        files=[],
                        user_id="u-1",
                        user_inputs={},
                        workflow=workflow,
                        node_id="start-node",
                        node_type=BuiltinNodeTypes.START,
                        conversation_id="conv-1",
                        conversation_variables=[],
                    )
            finally:
                if previous_tz is None:
                    monkeypatch.delenv("TZ", raising=False)
                else:
                    monkeypatch.setenv("TZ", previous_tz)
                time.tzset()

            values = mock_build_system_variables.call_args.args[0]
            assert values["timestamp"] == int(recorded_at.timestamp())

        def test_setup_variable_pool_should_use_default_system_variables_for_non_start_node(
            self,
        ) -> None:
            # Arrange
            workflow = self._make_workflow()

            # Act
            with (
                patch("services.workflow_service.VariablePool") as mock_pool,
                patch("services.workflow_service.default_system_variables") as mock_default_system_variables,
                patch("services.workflow_service.build_bootstrap_variables") as mock_build_bootstrap_variables,
                patch("services.workflow_service.add_variables_to_pool") as mock_add_variables_to_pool,
                patch("services.workflow_service.add_node_inputs_to_pool") as mock_add_node_inputs_to_pool,
            ):
                _setup_variable_pool(
                    query="",
                    files=[],
                    user_id="u-1",
                    user_inputs={},
                    workflow=workflow,
                    node_id="llm-node",
                    node_type=BuiltinNodeTypes.LLM,  # not a start/trigger node
                    conversation_id="conv-1",
                    conversation_variables=[],
                )

            # Assert — default system variables should be used and node inputs should not be added.
            mock_default_system_variables.assert_called_once()
            mock_pool.assert_called_once_with()
            mock_add_variables_to_pool.assert_called_once_with(
                mock_pool.return_value,
                mock_build_bootstrap_variables.return_value,
            )
            mock_add_node_inputs_to_pool.assert_not_called()

        def test_setup_variable_pool_should_set_chatflow_specifics_for_non_workflow_type(
            self,
        ) -> None:
            """For ADVANCED_CHAT workflows on a START node, query/conversation_id/dialogue_count should be set."""
            from models.workflow import WorkflowType

            # Arrange
            workflow = self._make_workflow(workflow_type=WorkflowType.CHAT)

            # Act
            with (
                patch("services.workflow_service.VariablePool") as mock_pool,
                patch("services.workflow_service.build_system_variables") as mock_build_system_variables,
                patch("services.workflow_service.build_bootstrap_variables"),
                patch("services.workflow_service.add_variables_to_pool"),
                patch("services.workflow_service.add_node_inputs_to_pool"),
            ):
                _setup_variable_pool(
                    query="what is AI?",
                    files=[],
                    user_id="u-1",
                    user_inputs={},
                    workflow=workflow,
                    node_id="start-node",
                    node_type=BuiltinNodeTypes.START,
                    conversation_id="conv-abc",
                    conversation_variables=[],
                )

            # Assert — chatflow system variables should include query, conversation_id and dialogue_count.
            mock_pool.assert_called_once_with()
            system_variable_values = mock_build_system_variables.call_args.args[0]
            assert system_variable_values["query"] == "what is AI?"
            assert system_variable_values["conversation_id"] == "conv-abc"
            assert system_variable_values["dialogue_count"] == 1

    class TestRebuildSingleFile:
        """
        Tests for the module-level `_rebuild_single_file` function.
        Ensures correct delegation to `build_from_mapping` / `build_from_mappings`.
        """

        def test_rebuild_single_file_should_call_build_from_mapping_for_file_type(
            self,
        ) -> None:
            # Arrange
            tenant_id = "tenant-1"
            value = {"url": "https://example.com/file.pdf", "type": "document"}
            mock_file = MagicMock()

            # Act
            with patch("services.workflow_service.build_from_mapping", return_value=mock_file) as mock_build:
                result = _rebuild_single_file(tenant_id, value, VariableEntityType.FILE)

            # Assert
            assert result is mock_file
            mock_build.assert_called_once_with(mapping=value, tenant_id=tenant_id, access_controller=ANY)

        def test_rebuild_single_file_should_raise_when_file_value_not_dict(
            self,
        ) -> None:
            # Arrange + Act + Assert
            with pytest.raises(ValueError, match="expected dict for file object"):
                _rebuild_single_file("tenant-1", "not-a-dict", VariableEntityType.FILE)

        def test_rebuild_single_file_should_call_build_from_mappings_for_file_list(
            self,
        ) -> None:
            # Arrange
            tenant_id = "tenant-1"
            value = [{"url": "https://example.com/a.pdf"}, {"url": "https://example.com/b.pdf"}]
            mock_files = [MagicMock(), MagicMock()]

            # Act
            with patch("services.workflow_service.build_from_mappings", return_value=mock_files) as mock_build:
                result = _rebuild_single_file(tenant_id, value, VariableEntityType.FILE_LIST)

            # Assert
            assert result is mock_files
            mock_build.assert_called_once_with(mappings=value, tenant_id=tenant_id, access_controller=ANY)

        def test_rebuild_single_file_should_raise_when_file_list_value_not_list(
            self,
        ) -> None:
            # Arrange + Act + Assert
            with pytest.raises(ValueError, match="expected list for file list object"):
                _rebuild_single_file("tenant-1", "not-a-list", VariableEntityType.FILE_LIST)

        def test_rebuild_single_file_should_return_empty_list_for_empty_file_list(
            self,
        ) -> None:
            # Arrange + Act
            result = _rebuild_single_file("tenant-1", [], VariableEntityType.FILE_LIST)

            # Assert
            assert result == []

        def test_rebuild_single_file_should_raise_when_first_element_not_dict(
            self,
        ) -> None:
            # Arrange + Act + Assert
            with pytest.raises(ValueError, match="expected dict for first element"):
                _rebuild_single_file("tenant-1", ["not-a-dict"], VariableEntityType.FILE_LIST)

    class TestRebuildFileForUserInputsInStartNode:
        """
        Tests for the module-level `_rebuild_file_for_user_inputs_in_start_node` function.
        """

        def _make_start_node_data(self, variables: list) -> MagicMock:
            start_data = MagicMock()
            start_data.variables = variables
            return start_data

        def _make_variable(self, name: str, var_type: VariableEntityType) -> MagicMock:
            var = MagicMock()
            var.variable = name
            var.type = var_type
            return var

        def test_rebuild_should_pass_through_non_file_variables(
            self,
        ) -> None:
            # Arrange
            text_var = self._make_variable("query", VariableEntityType.TEXT_INPUT)
            start_data = self._make_start_node_data([text_var])
            user_inputs = {"query": "hello world"}

            # Act
            result = _rebuild_file_for_user_inputs_in_start_node(
                tenant_id="tenant-1",
                start_node_data=start_data,
                user_inputs=user_inputs,
            )

            # Assert — non-file inputs are untouched
            assert result["query"] == "hello world"

        def test_rebuild_should_rebuild_file_variable(
            self,
        ) -> None:
            # Arrange
            file_var = self._make_variable("attachment", VariableEntityType.FILE)
            start_data = self._make_start_node_data([file_var])
            file_value = {"url": "https://example.com/file.pdf"}
            user_inputs = {"attachment": file_value}
            mock_file = MagicMock()

            # Act
            with patch("services.workflow_service.build_from_mapping", return_value=mock_file):
                result = _rebuild_file_for_user_inputs_in_start_node(
                    tenant_id="tenant-1",
                    start_node_data=start_data,
                    user_inputs=user_inputs,
                )

            # Assert — the dict value should be replaced by the rebuilt File object
            assert result["attachment"] is mock_file

        def test_rebuild_should_skip_variable_not_in_inputs(
            self,
        ) -> None:
            # Arrange
            file_var = self._make_variable("attachment", VariableEntityType.FILE)
            start_data = self._make_start_node_data([file_var])
            user_inputs: dict[str, Any] = {}  # attachment not provided

            # Act
            result = _rebuild_file_for_user_inputs_in_start_node(
                tenant_id="tenant-1",
                start_node_data=start_data,
                user_inputs=user_inputs,
            )

            # Assert — no key should be added for missing inputs
            assert "attachment" not in result

    class TestWorkflowServiceResolveDeliveryMethod:
        """
        Tests for the static helper `_resolve_human_input_delivery_method`.
        """

        def _make_method(self, method_id) -> MagicMock:
            m = MagicMock()
            m.id = method_id
            return m

        def test_resolve_delivery_method_should_return_method_when_id_matches(self) -> None:
            # Arrange
            method_a = self._make_method("method-1")
            method_b = self._make_method("method-2")

            # Act
            with patch(
                "services.workflow_service.parse_human_input_delivery_methods", return_value=[method_a, method_b]
            ):
                result = WorkflowService._resolve_human_input_delivery_method(
                    node_data=MagicMock(), delivery_method_id="method-2"
                )

            # Assert
            assert result is method_b

        def test_resolve_delivery_method_should_return_none_when_no_match(self) -> None:
            # Arrange
            method_a = self._make_method("method-1")

            # Act
            with patch("services.workflow_service.parse_human_input_delivery_methods", return_value=[method_a]):
                result = WorkflowService._resolve_human_input_delivery_method(
                    node_data=MagicMock(), delivery_method_id="does-not-exist"
                )

            # Assert
            assert result is None

        def test_resolve_delivery_method_should_return_none_for_empty_methods(self) -> None:
            # Act
            with patch("services.workflow_service.parse_human_input_delivery_methods", return_value=[]):
                result = WorkflowService._resolve_human_input_delivery_method(
                    node_data=MagicMock(), delivery_method_id="method-1"
                )

            # Assert
            assert result is None

    # ===========================================================================
    # TestWorkflowServiceDraftExecution
    # Tests for run_draft_workflow_node
    # ===========================================================================

    class TestWorkflowServiceDraftExecution:
        @pytest.fixture
        def service(self, sqlite_engine: _workflow_service_Engine) -> WorkflowService:
            return WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))

        def test_run_draft_workflow_node_should_execute_start_node_successfully(
            self, service: WorkflowService, sqlite_engine: _workflow_service_Engine
        ) -> None:
            # Arrange
            app = TestWorkflowAssociatedDataFactory.create_app(app_id="app-1", tenant_id="tenant-1")
            account = TestWorkflowAssociatedDataFactory.create_account(account_id="user-1")
            node_id = "start-node"
            draft_workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="wf-1",
                tenant_id="tenant-1",
                app_id="app-1",
                graph={
                    "nodes": [
                        {
                            "id": node_id,
                            "data": {"type": BuiltinNodeTypes.START, "title": "Start", "variables": []},
                        }
                    ],
                    "edges": [],
                },
            )

            # Mocking complex dependencies
            with (
                patch("services.workflow_service.db", SimpleNamespace(engine=sqlite_engine)),
                patch("services.workflow_service.WorkflowDraftVariableService"),
                patch("services.workflow_service.StartNodeData"),
                patch(
                    "services.workflow_service._rebuild_file_for_user_inputs_in_start_node",
                    side_effect=lambda **kwargs: kwargs["user_inputs"],
                ),
                patch("services.workflow_service._setup_variable_pool"),
                patch("services.workflow_service.DraftVarLoader"),
                patch("services.workflow_service.WorkflowEntry.single_step_run") as mock_run,
                patch.object(
                    WorkflowRepositoryFactory,
                    "create_workflow_node_execution_repository",
                ) as create_node_repository,
                patch("services.workflow_service.DraftVariableSaver") as mock_saver_cls,
                patch("services.workflow_service.storage"),
            ):
                mock_node = MagicMock()
                mock_node.node_type = BuiltinNodeTypes.START
                mock_node.title = "Start Node"
                mock_run_result = NodeRunResult(
                    status=WorkflowNodeExecutionStatus.SUCCEEDED, inputs={}, outputs={"result": "ok"}
                )
                mock_event = NodeRunSucceededEvent(
                    id=str(uuid.uuid4()),
                    node_id="start-node",
                    node_type=BuiltinNodeTypes.START,
                    node_run_result=mock_run_result,
                    start_at=naive_utc_now(),
                )
                mock_run.return_value = (mock_node, [mock_event])

                mock_repo = MagicMock()
                create_node_repository.return_value = mock_repo

                service._node_execution_service_repo = MagicMock()
                mock_execution_record = MagicMock()
                mock_execution_record.node_type = "start"
                mock_execution_record.node_id = "start-node"
                mock_execution_record.load_full_outputs.return_value = {}
                service._node_execution_service_repo.get_execution_by_id.return_value = mock_execution_record

                # Act
                result = service.run_draft_workflow_node(
                    app_model=app,
                    draft_workflow=draft_workflow,
                    account=account,
                    node_id=node_id,
                    user_inputs={"key": "val"},
                    query="hi",
                    files=[],
                    knowledge_retrieval=make_knowledge_retriever(),
                )

                # Assert
                assert result is not None
                mock_run.assert_called_once()
                mock_repo.save_synchronously.assert_called_once()
                mock_saver_cls.return_value.save.assert_called_once()

        def test_run_draft_workflow_node_should_execute_non_start_node_successfully(
            self, service: WorkflowService, sqlite_engine: _workflow_service_Engine
        ) -> None:
            # Arrange
            app = TestWorkflowAssociatedDataFactory.create_app(app_id="app-1", tenant_id="tenant-1")
            account = TestWorkflowAssociatedDataFactory.create_account(account_id="user-1")
            node_id = "llm-node"
            draft_workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="wf-1",
                tenant_id="tenant-1",
                app_id="app-1",
                graph={
                    "nodes": [
                        {
                            "id": node_id,
                            "data": {
                                "type": BuiltinNodeTypes.LLM,
                                "title": "LLM",
                                "model": {"provider": "openai", "name": "gpt-4"},
                            },
                        }
                    ],
                    "edges": [],
                },
            )

            with (
                patch("services.workflow_service.db", SimpleNamespace(engine=sqlite_engine)),
                patch("services.workflow_service.WorkflowDraftVariableService"),
                patch("services.workflow_service.VariablePool") as mock_pool_cls,
                patch("services.workflow_service.build_system_variables") as mock_build_system_variables,
                patch("services.workflow_service.build_bootstrap_variables") as mock_build_bootstrap_variables,
                patch("services.workflow_service.add_variables_to_pool") as mock_add_variables_to_pool,
                patch("services.workflow_service.DraftVarLoader"),
                patch("services.workflow_service.WorkflowEntry.single_step_run") as mock_run,
                patch.object(WorkflowRepositoryFactory, "create_workflow_node_execution_repository"),
                patch("services.workflow_service.DraftVariableSaver"),
                patch("services.workflow_service.storage"),
            ):
                mock_node = MagicMock()
                mock_node.node_type = BuiltinNodeTypes.LLM
                mock_node.title = "LLM Node"
                mock_run_result = NodeRunResult(
                    status=WorkflowNodeExecutionStatus.SUCCEEDED, inputs={}, outputs={"result": "ok"}
                )
                mock_event = NodeRunSucceededEvent(
                    id=str(uuid.uuid4()),
                    node_id="llm-node",
                    node_type=BuiltinNodeTypes.LLM,
                    node_run_result=mock_run_result,
                    start_at=naive_utc_now(),
                )
                mock_run.return_value = (mock_node, [mock_event])

                service._node_execution_service_repo = MagicMock()
                mock_execution_record = MagicMock()
                mock_execution_record.node_type = "llm"
                mock_execution_record.node_id = "llm-node"
                mock_execution_record.load_full_outputs.return_value = {"answer": "hello"}
                service._node_execution_service_repo.get_execution_by_id.return_value = mock_execution_record

                # Act
                service.run_draft_workflow_node(
                    app_model=app,
                    draft_workflow=draft_workflow,
                    account=account,
                    node_id=node_id,
                    user_inputs={},
                    query="",
                    files=None,
                    knowledge_retrieval=make_knowledge_retriever(),
                )

                # Assert
                # For non-start nodes, bootstrap variables should be loaded into an empty pool.
                mock_pool_cls.assert_called_once_with()
                mock_build_system_variables.assert_called_once_with(query=None)
                mock_build_bootstrap_variables.assert_called_once_with(
                    system_variables=mock_build_system_variables.return_value,
                    environment_variables=draft_workflow.environment_variables,
                )
                mock_add_variables_to_pool.assert_called_once_with(
                    mock_pool_cls.return_value, mock_build_bootstrap_variables.return_value
                )

        def test_run_draft_workflow_node_gives_the_query_to_a_non_start_node_as_sys_query(
            self,
            service: WorkflowService,
            sqlite_engine: _workflow_service_Engine,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app(app_id="app-1", tenant_id="tenant-1")
            account = TestWorkflowAssociatedDataFactory.create_account(account_id="user-1")
            # A question classifier reads sys.query under its own "query" key, not "#sys.query#".
            draft_workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="wf-1",
                tenant_id="tenant-1",
                app_id="app-1",
                graph={
                    "nodes": [
                        {
                            "id": "classifier",
                            "data": {
                                "type": BuiltinNodeTypes.QUESTION_CLASSIFIER,
                                "title": "Classifier",
                                "query_variable_selector": ["sys", "query"],
                            },
                        }
                    ],
                    "edges": [],
                },
            )

            monkeypatch.setattr(type(db), "engine", property(lambda _: sqlite_engine))
            with (
                patch("services.workflow_service.WorkflowDraftVariableService"),
                patch("services.workflow_service.DraftVarLoader"),
                patch(
                    "services.workflow_service.WorkflowEntry.single_step_run", side_effect=RuntimeError("stop")
                ) as run,
                pytest.raises(RuntimeError, match="stop"),
            ):
                service.run_draft_workflow_node(
                    app_model=app,
                    draft_workflow=draft_workflow,
                    account=account,
                    node_id="classifier",
                    user_inputs={},
                    query="Which plan?",
                    files=None,
                    knowledge_retrieval=make_knowledge_retriever(),
                    reject_unread_inputs=True,
                )

            query = run.call_args.kwargs["variable_pool"].get(["sys", "query"])
            assert query is not None
            assert query.value == "Which plan?"
            assert run.call_args.kwargs["user_inputs"] == {}

        @pytest.mark.parametrize("grouped", [False, True], ids=["secret-output", "secret-inside-object"])
        def test_single_step_rerun_preserves_secret_type_for_top_level_outputs(
            self,
            service: WorkflowService,
            sqlite_engine: _workflow_service_Engine,
            sqlite_session: Session,
            grouped: bool,
        ) -> None:
            app = make_app(mode=AppMode.WORKFLOW)
            account = make_account()
            selectors = [["loop", "credential"]]
            aggregate = {
                "type": BuiltinNodeTypes.VARIABLE_AGGREGATOR,
                "title": "Credential",
                "output_type": "string",
                "variables": selectors,
                "advanced_settings": {
                    "group_enabled": grouped,
                    "groups": [{"group_name": "output", "output_type": "string", "variables": selectors}],
                },
            }
            workflow = make_workflow(graph={"nodes": [{"id": "aggregate", "data": aggregate}], "edges": []})
            credential = SecretSegment(value="example-credential-123456")
            source = WorkflowDraftVariable.new_node_variable(
                app_id=app.id,
                user_id=account.id,
                node_id="loop",
                name="credential",
                value=credential,
                node_execution_id=str(uuid4()),
            )
            edited = WorkflowDraftVariable.new_node_variable(
                app_id=app.id,
                user_id=account.id,
                node_id="aggregate",
                name="output",
                value=SecretSegment(value="temporary-debug-value"),
                node_execution_id=str(uuid4()),
            )
            edited.last_edited_at = naive_utc_now()
            sqlite_session.add_all([source, edited])
            sqlite_session.commit()

            flask_app = Flask(__name__)
            flask_app.config["SQLALCHEMY_DATABASE_URI"] = sqlite_engine.url
            db.init_app(flask_app)
            with (
                flask_app.app_context(),
                patch("services.workflow_service.enqueue_draft_node_execution_trace") as trace,
            ):
                execution = service.run_draft_workflow_node(
                    app_model=app,
                    draft_workflow=workflow,
                    node_id="aggregate",
                    user_inputs={},
                    account=account,
                    knowledge_retrieval=make_knowledge_retriever(),
                )

            sqlite_session.expunge_all()
            saved = sqlite_session.get(WorkflowDraftVariable, edited.id)
            assert saved is not None
            masked_group = {"output": credential.log}
            expected_draft = ObjectSegment(value=masked_group) if grouped else credential
            assert saved.get_value(session=sqlite_session) == expected_draft
            assert saved.node_execution_id == execution.id
            assert not saved.edited
            assert execution.outputs_dict == {"output": masked_group if grouped else credential.log}
            assert credential.value not in json.dumps(execution.outputs_dict)
            assert trace.call_args.kwargs["outputs"] == execution.outputs_dict

        @pytest.mark.parametrize(
            "repository_type",
            [
                SQLAlchemyWorkflowNodeExecutionRepository,
                CeleryWorkflowNodeExecutionRepository,
                LogstoreWorkflowNodeExecutionRepository,
            ],
        )
        @pytest.mark.parametrize("status", [WorkflowNodeExecutionStatus.SUCCEEDED, WorkflowNodeExecutionStatus.FAILED])
        def test_single_step_persists_caller_before_body_and_keeps_workspace_on_completion(
            self,
            service: WorkflowService,
            sqlite_engine: _workflow_service_Engine,
            config_overrides: Callable[..., None],
            repository_type: type[SQLAlchemyWorkflowNodeExecutionRepository]
            | type[CeleryWorkflowNodeExecutionRepository]
            | type[LogstoreWorkflowNodeExecutionRepository],
            status: WorkflowNodeExecutionStatus,
        ) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app()
            account = TestWorkflowAssociatedDataFactory.create_account()
            node_id = "agent-node"
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                graph={
                    "nodes": [{"id": node_id, "data": {"type": "agent", "version": "2", "title": "Agent"}}],
                    "edges": [],
                }
            )
            execution_id = str(uuid.uuid4())
            workspace_binding_id = str(uuid.uuid4())
            workflow_binding_id = str(uuid.uuid4())
            started_at = naive_utc_now()
            config_overrides(AGENT_BACKEND_USE_FAKE=True)
            node = DifyNodeFactory(
                init_params=build_test_graph_init_params(
                    workflow_id=workflow.id,
                    graph_config=workflow.graph_dict,
                    tenant_id=app.tenant_id,
                    app_id=app.id,
                    user_id=account.id,
                ),
                runtime_state=RuntimeState(workflow_id=workflow.id, variable_pool=VariablePool(), start_at=0),
                knowledge_retrieval=make_knowledge_retriever(),
                knowledge_index_files=build_file_service(
                    session_factory=sessionmaker(bind=sqlite_engine, expire_on_commit=False)
                ),
            ).create_node(
                {
                    "id": node_id,
                    "data": {"type": "agent", "version": "2", "title": "Agent", "agent_node_kind": "dify_agent"},
                }
            )
            config_overrides(LOGSTORE_DUAL_WRITE_ENABLED=False)
            logstore_records: list[dict[str, str]] = []
            logstore = MagicMock()
            logstore.put_log.side_effect = lambda _name, record: logstore_records.append(dict(record))
            logstore.execute_sql.side_effect = lambda **_kwargs: logstore_records[-1:]
            with (
                patch(
                    "extensions.logstore.repositories.logstore_workflow_node_execution_repository.AliyunLogStore",
                    return_value=logstore,
                ),
                patch(
                    "extensions.logstore.repositories.logstore_api_workflow_node_execution_repository.AliyunLogStore",
                    return_value=logstore,
                ),
            ):
                repository = repository_type(
                    session_factory=sqlite_engine,
                    tenant_id=app.tenant_id,
                    user=account,
                    app_id=app.id,
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
                    files=build_file_service(session_factory=sessionmaker(bind=sqlite_engine, expire_on_commit=False)),
                )
                if repository_type is LogstoreWorkflowNodeExecutionRepository:
                    config_overrides(
                        API_WORKFLOW_NODE_EXECUTION_REPOSITORY=(
                            "extensions.logstore.repositories.logstore_api_workflow_node_execution_repository."
                            "LogstoreAPIWorkflowNodeExecutionRepository"
                        )
                    )
                    service._node_execution_service_repo = (
                        WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(
                            session_maker=sessionmaker(sqlite_engine)
                        )
                    )

            def node_events(variable_pool: VariablePool) -> Generator[NodeEvent]:
                yield NodeRunStartedEvent(
                    id=execution_id,
                    node_id=node_id,
                    node_type=BuiltinNodeTypes.AGENT,
                    node_version="2",
                    node_title="Agent",
                    start_at=started_at,
                )
                with Session(sqlite_engine) as session:
                    execution = WorkflowAgentWorkspaceStore._load_execution_by_identity(
                        session=session,
                        tenant_id=app.tenant_id,
                        app_id=app.id,
                        workflow_id=workflow.id,
                        workflow_run_id=get_system_text(variable_pool, SystemVariableKey.WORKFLOW_EXECUTION_ID),
                        node_id=node_id,
                        node_execution_id=execution_id,
                    )
                    assert execution.status == WorkflowNodeExecutionStatus.RUNNING
                    assert execution.node_execution_id == execution_id
                    assert execution.triggered_from == WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP
                    assert execution.finished_at is None
                    execution.agent_workspace_binding_id = workspace_binding_id
                    execution.process_data = json.dumps({"workflow_agent_binding_id": workflow_binding_id})
                    session.commit()

                result = NodeRunResult(
                    status=status,
                    outputs={"text": "done"} if status == WorkflowNodeExecutionStatus.SUCCEEDED else {},
                    process_data={"step": "completed"},
                    error="runtime failure" if status == WorkflowNodeExecutionStatus.FAILED else "",
                )
                event_kwargs = {
                    "id": execution_id,
                    "node_id": node_id,
                    "node_type": BuiltinNodeTypes.AGENT,
                    "node_run_result": result,
                    "start_at": started_at,
                }
                if status == WorkflowNodeExecutionStatus.FAILED:
                    yield NodeRunFailedEvent(**event_kwargs, error="runtime failure")
                else:
                    yield NodeRunSucceededEvent(**event_kwargs)

            with (
                patch("services.workflow_service.db", SimpleNamespace(engine=sqlite_engine)),
                patch("services.workflow_service.WorkflowDraftVariableService"),
                patch("services.workflow_service.DraftVarLoader"),
                patch(
                    "services.workflow_service.WorkflowEntry.single_step_run",
                    side_effect=lambda **kwargs: (node, node_events(kwargs["variable_pool"])),
                ),
                patch.object(
                    WorkflowRepositoryFactory,
                    "create_workflow_node_execution_repository",
                    return_value=repository,
                ),
                patch("services.workflow_service.DraftVariableSaver"),
                patch("services.workflow_service.enqueue_draft_node_execution_trace"),
                patch(
                    "core.repositories.celery_workflow_node_execution_repository.save_workflow_node_execution_task.delay"
                ) as async_save,
            ):
                result = service.run_draft_workflow_node(
                    app_model=app,
                    draft_workflow=workflow,
                    node_id=node_id,
                    user_inputs={},
                    account=account,
                    knowledge_retrieval=make_knowledge_retriever(),
                )

            assert result.id == execution_id
            assert result.node_execution_id == execution_id
            assert result.status == status
            assert result.created_at == started_at
            assert result.finished_at is not None
            if status == WorkflowNodeExecutionStatus.SUCCEEDED:
                assert result.outputs_dict == {"text": "done"}
                assert result.process_data_dict is not None
                assert result.process_data_dict["step"] == "completed"
            else:
                assert result.error == "runtime failure"
            with Session(sqlite_engine) as session:
                assert list(session.scalars(select(WorkflowNodeExecutionModel.id))) == [execution_id]
                persisted = session.get(WorkflowNodeExecutionModel, execution_id)
                assert persisted is not None
                assert persisted.status == status
                assert persisted.agent_workspace_binding_id == workspace_binding_id
                assert persisted.process_data_dict is not None
                assert persisted.process_data_dict["workflow_agent_binding_id"] == workflow_binding_id
            if repository_type is CeleryWorkflowNodeExecutionRepository:
                async_save.assert_called_once()
                assert async_save.call_args.kwargs["execution_data"]["status"] == status
            else:
                async_save.assert_not_called()
            if repository_type is LogstoreWorkflowNodeExecutionRepository:
                assert len(logstore_records) == 1
                assert logstore_records[0]["status"] == status

    # ===========================================================================
    # TestWorkflowServiceHumanInputOperations
    # Tests for Human Input related methods
    # ===========================================================================

    class TestWorkflowServiceHumanInputOperations:
        @pytest.fixture
        def service(self, sqlite_engine: _workflow_service_Engine) -> WorkflowService:
            return WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))

        @staticmethod
        def _create_human_input_workflow() -> Workflow:
            return TestWorkflowAssociatedDataFactory.create_workflow(
                workflow_id="wf-1",
                tenant_id="tenant-1",
                app_id="app-1",
                graph={
                    "nodes": [
                        {
                            "id": "node-1",
                            "data": {"type": BuiltinNodeTypes.HUMAN_INPUT, "title": "Human Input"},
                        }
                    ],
                    "edges": [],
                },
            )

        def test_get_human_input_form_preview_should_raise_if_workflow_not_init(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            service.get_draft_workflow = MagicMock(return_value=None)
            with pytest.raises(ValueError, match="Workflow not initialized"):
                service.get_human_input_form_preview(
                    app_model=TestWorkflowAssociatedDataFactory.create_app(),
                    account=TestWorkflowAssociatedDataFactory.create_account(),
                    node_id="node-1",
                    session=sqlite_session,
                )

        def test_get_human_input_form_preview_should_raise_if_wrong_node_type(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            draft = TestWorkflowAssociatedDataFactory.create_workflow(
                graph={"nodes": [{"id": "node-1", "data": {"type": "llm", "title": "LLM"}}], "edges": []}
            )
            service.get_draft_workflow = MagicMock(return_value=draft)
            with pytest.raises(ValueError, match="Node type must be human-input"):
                service.get_human_input_form_preview(
                    app_model=TestWorkflowAssociatedDataFactory.create_app(),
                    account=TestWorkflowAssociatedDataFactory.create_account(),
                    node_id="node-1",
                    session=sqlite_session,
                )

        def test_get_human_input_form_preview_success(self, service: WorkflowService, sqlite_session: Session) -> None:
            app_model = TestWorkflowAssociatedDataFactory.create_app(app_id="app-1", tenant_id="tenant-1")
            account = TestWorkflowAssociatedDataFactory.create_account(account_id="user-1")
            draft = self._create_human_input_workflow()
            service.get_draft_workflow = MagicMock(return_value=draft)

            mock_node = MagicMock()
            mock_node.render_form_content_before_submission.return_value = "rendered"
            mock_node.resolve_default_values.return_value = {"def": 1}
            mock_node.title = "Form Title"
            mock_node.node_data = MagicMock()

            with (
                patch.object(service, "_build_human_input_variable_pool"),
                patch("services.workflow_service.HumanInputNode", return_value=mock_node),
                patch("services.workflow_service.HumanInputRequired") as mock_required_cls,
            ):
                service.get_human_input_form_preview(
                    app_model=app_model, account=account, node_id="node-1", session=sqlite_session
                )
                mock_node.render_form_content_before_submission.assert_called_once()
                mock_required_cls.return_value.model_dump.assert_called_once()

        def test_submit_human_input_form_preview_success(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            app_model = TestWorkflowAssociatedDataFactory.create_app(app_id="app-1", tenant_id="tenant-1")
            account = TestWorkflowAssociatedDataFactory.create_account(account_id="user-1")
            draft = self._create_human_input_workflow()
            service.get_draft_workflow = MagicMock(return_value=draft)

            mock_node = MagicMock()
            mock_node.node_data = MagicMock()
            mock_node.node_data.user_actions = [
                SimpleNamespace(id="submit", title="card_visa_enterprise_001"),
            ]
            mock_node.node_data.outputs_field_names.return_value = ["field1"]
            mock_node.node_data.inputs = []
            mock_node.render_form_content_before_submission.return_value = "Ticket: {{#$output.field1#}}"
            mock_node.render_form_content_with_outputs.return_value = "Ticket: val1"

            with (
                patch("services.workflow_service.db"),
                patch.object(service, "_build_human_input_variable_pool"),
                patch("services.workflow_service.HumanInputNode", return_value=mock_node),
                patch(
                    "services.workflow_service.HumanInputService.validate_and_normalize_submission",
                    return_value={"field1": "val1"},
                ) as mock_validate,
                patch("services.workflow_service.DraftVariableSaver") as mock_saver_cls,
            ):
                result = service.submit_human_input_form_preview(
                    app_model=app_model,
                    account=account,
                    node_id="node-1",
                    form_inputs={"field1": "val1"},
                    action="submit",
                    session=sqlite_session,
                )
                assert result["__action_id"] == "submit"
                mock_validate.assert_called_once()
                assert result["__action_value"] == "card_visa_enterprise_001"
                assert result["__rendered_content"] == "Ticket: val1"
                mock_saver_cls.return_value.save.assert_called_once()

        def test_test_human_input_delivery_success(self, service: WorkflowService, sqlite_session: Session) -> None:
            draft = self._create_human_input_workflow()
            service.get_draft_workflow = MagicMock(return_value=draft)

            with (
                patch("services.workflow_service.HumanInputNodeData.model_validate"),
                patch.object(service, "_resolve_human_input_delivery_method") as mock_resolve,
                patch("services.workflow_service.apply_dify_debug_email_recipient"),
                patch.object(service, "_build_human_input_variable_pool"),
                patch.object(service, "_build_human_input_node_for_debugging"),
                patch.object(service, "_create_human_input_delivery_test_form", return_value=("form-1", [])),
                patch("services.workflow_service.HumanInputDeliveryTestService") as mock_test_srv,
            ):
                mock_resolve.return_value = MagicMock()
                service.test_human_input_delivery(
                    app_model=TestWorkflowAssociatedDataFactory.create_app(),
                    account=TestWorkflowAssociatedDataFactory.create_account(),
                    node_id="node-1",
                    delivery_method_id="method-1",
                    session=sqlite_session,
                )
                mock_test_srv.return_value.send_test.assert_called_once()

        def test_test_human_input_delivery_failure_cases(
            self, service: WorkflowService, sqlite_session: Session
        ) -> None:
            draft = self._create_human_input_workflow()
            service.get_draft_workflow = MagicMock(return_value=draft)

            with (
                patch("services.workflow_service.HumanInputNodeData.model_validate"),
                patch.object(service, "_resolve_human_input_delivery_method", return_value=None),
            ):
                with pytest.raises(ValueError, match="Delivery method not found"):
                    service.test_human_input_delivery(
                        app_model=TestWorkflowAssociatedDataFactory.create_app(),
                        account=TestWorkflowAssociatedDataFactory.create_account(),
                        node_id="node-1",
                        delivery_method_id="none",
                        session=sqlite_session,
                    )

        def test_load_email_recipients_parsing_failure(self, service: WorkflowService, sqlite_session: Session) -> None:
            """Malformed persisted recipient payloads are skipped instead of aborting delivery tests."""
            recipient = HumanInputFormRecipient(
                form_id="form-1",
                delivery_id="delivery-1",
                recipient_payload="invalid json",
                recipient_type=RecipientType.EMAIL_MEMBER,
                access_token="recipient-token",
            )
            sqlite_session.add(recipient)
            sqlite_session.commit()

            with patch("services.workflow_service.db") as mock_db:
                mock_db.engine = sqlite_session.get_bind()
                result = WorkflowService._load_email_recipients("form-1")

            assert result == []

        def test_form_preview_resolves_nested_inputs_without_loading_email_dependencies(
            self,
            service: WorkflowService,
            sqlite_engine: _workflow_service_Engine,
            sqlite_session: Session,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            workflow = TestWorkflowAssociatedDataFactory.create_workflow(
                graph={
                    "nodes": [
                        {
                            "id": "human",
                            "data": {
                                "type": "human-input",
                                "title": "Human",
                                "form_content": "Hello {{#source.object.name#}}",
                                "inputs": [
                                    {
                                        "type": "paragraph",
                                        "output_variable_name": "comment",
                                        "default": {"type": "variable", "selector": ["source", "object", "default"]},
                                    }
                                ],
                                "delivery_methods": [
                                    {
                                        "type": "email",
                                        "enabled": True,
                                        "config": {
                                            "recipients": {"items": []},
                                            "subject": "Review",
                                            "body": "{{#email.missing#}} {{#url#}}",
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "edges": [],
                }
            )
            monkeypatch.setattr(service, "get_draft_workflow", lambda **_: workflow)
            monkeypatch.setattr(type(db), "engine", property(lambda _: sqlite_engine))
            result = service.get_human_input_form_preview(
                app_model=TestWorkflowAssociatedDataFactory.create_app(),
                account=TestWorkflowAssociatedDataFactory.create_account(),
                node_id="human",
                inputs={"#source.object.name#": "Alice", "#source.object.default#": "Approved"},
                session=sqlite_session,
            )

            assert result["form_content"] == "Hello Alice"
            assert result["resolved_default_values"] == {"comment": "Approved"}

    # ===========================================================================
    # TestWorkflowServiceFreeNodeExecution
    # Tests for run_free_workflow_node and handle_single_step_result
    # ===========================================================================

    class TestWorkflowServiceFreeNodeExecution:
        @pytest.fixture
        def service(self, sqlite_engine: _workflow_service_Engine) -> WorkflowService:
            return WorkflowService(sessionmaker(bind=sqlite_engine, expire_on_commit=False))

        def test_run_free_workflow_node_success(self, service: WorkflowService) -> None:
            node_execution = MagicMock()
            with (
                patch.object(service, "_handle_single_step_result", return_value=node_execution),
                patch("services.workflow_service.WorkflowEntry.run_free_node"),
            ):
                result = service.run_free_workflow_node(
                    {},
                    "tenant-1",
                    "user-1",
                    "node-1",
                    {},
                    knowledge_retrieval=make_knowledge_retriever(),
                )
                assert result == node_execution

        def test_validate_graph_structure_coexist_error(self, service: WorkflowService) -> None:
            graph = {
                "nodes": [
                    {"data": {"type": "start"}},
                    {"data": {"type": "trigger-webhook"}},  # is_trigger_node=True
                ]
            }
            with pytest.raises(ValueError, match="Start node and trigger nodes cannot coexist"):
                service.validate_graph_structure(graph)

        def test_validate_features_structure_success(self, service: WorkflowService) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app(mode=AppMode.WORKFLOW)
            features = {}
            with patch("services.workflow_service.WorkflowAppConfigManager.config_validate") as mock_val:
                service.validate_features_structure(app, features)
                mock_val.assert_called_once()

        def test_validate_features_structure_invalid_mode(self, service: WorkflowService) -> None:
            app = TestWorkflowAssociatedDataFactory.create_app()
            app.mode = "invalid"
            with pytest.raises(ValueError, match="Invalid app mode"):
                service.validate_features_structure(app, {})

        def test_validate_human_input_node_data_error(self, service: WorkflowService) -> None:
            with patch("services.workflow_service.HumanInputNodeData.model_validate", side_effect=Exception("error")):
                with pytest.raises(ValueError, match="Invalid HumanInput node data"):
                    service._validate_human_input_node_data({})

        def test_rebuild_single_file_unreachable(self) -> None:
            # Test line 1523 (unreachable)
            with pytest.raises(Exception, match="unreachable"):
                _rebuild_single_file("tenant-1", {}, cast(Any, "invalid_type"))

        def test_build_human_input_node_for_debugging(self, service: WorkflowService) -> None:
            """Cover _build_human_input_node_for_debugging."""
            workflow = TestWorkflowAssociatedDataFactory.create_workflow()
            account = TestWorkflowAssociatedDataFactory.create_account()
            node_config = {"id": "n-1", "data": {"type": BuiltinNodeTypes.HUMAN_INPUT, "title": "Human Input"}}
            variable_pool = MagicMock()
            node_data = MagicMock()
            node_data.title = "Human Input"

            with (
                patch(
                    "services.workflow_service.adapt_human_input_node_data_for_graph",
                    return_value=sentinel.adapted_node_data,
                ) as mock_adapt_node_data,
                patch("services.workflow_service.HumanInputNodeData.model_validate", return_value=node_data),
            ):
                node = service._build_human_input_node_for_debugging(
                    workflow=workflow, account=account, node_config=node_config, variable_pool=variable_pool
                )
                mock_adapt_node_data.assert_called_once_with(node_config["data"])
                assert node.node_id == "n-1"
                assert node.title == "Human Input"
                assert node.node_data is node_data
                assert node.variable_pool is variable_pool


"""Tests for human-input delivery with a persisted draft workflow."""


TENANT_ID = "11111111-1111-1111-1111-111111111111"
APP_ID = "22222222-2222-2222-2222-222222222222"
ACCOUNT_ID = "33333333-3333-3333-3333-333333333333"


def _make_service(sqlite_session: Session) -> WorkflowService:
    return WorkflowService(
        session_maker=sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
    )


def _app() -> App:
    return make_app(
        app_id=APP_ID,
        tenant_id=TENANT_ID,
        mode=AppMode.WORKFLOW,
        icon_type=None,
        enable_site=False,
        enable_api=False,
    )


def _account() -> _workflow_human_input_delivery_Account:
    return make_account(account_id=ACCOUNT_ID, name="Test User", email="test@example.com")


def _build_node_config(delivery_methods: list[EmailDeliveryMethod]) -> dict[str, object]:
    return {
        "id": "node-1",
        "data": HumanInputNodeData(
            title="Human Input",
            type=BuiltinNodeTypes.HUMAN_INPUT,
            delivery_methods=delivery_methods,
            form_content="Test content",
            inputs=[],
            user_actions=[],
        ),
    }


def _persist_workflow(sqlite_session: Session, delivery_methods: list[EmailDeliveryMethod]) -> None:
    node_config = _build_node_config(delivery_methods)
    node_data = node_config["data"]
    assert isinstance(node_data, HumanInputNodeData)
    workflow = Workflow.new(
        tenant_id=TENANT_ID,
        app_id=APP_ID,
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps(
            {
                "nodes": [
                    {
                        "id": node_config["id"],
                        "data": node_data.model_dump(mode="json"),
                    }
                ],
                "edges": [],
            }
        ),
        features="{}",
        created_by=ACCOUNT_ID,
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
    sqlite_session.add(workflow)
    sqlite_session.commit()
    sqlite_session.expunge_all()


def _make_email_method(enabled: bool = True, debug_mode: bool = False) -> EmailDeliveryMethod:
    return EmailDeliveryMethod(
        id=uuid.uuid4(),
        enabled=enabled,
        config=EmailDeliveryConfig(
            recipients=EmailRecipients(
                include_bound_group=False,
                items=[ExternalRecipient(email="tester@example.com")],
            ),
            subject="Test subject",
            body="Test body",
            debug_mode=debug_mode,
        ),
    )


class TestWorkflowHumanInputDeliveryCases:
    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(Workflow,)], indirect=True)
    def test_human_input_delivery_requires_draft_workflow(sqlite_session: Session):
        service = _make_service(sqlite_session)
        app_model = _app()
        account = _account()

        with pytest.raises(ValueError, match="Workflow not initialized"):
            service.test_human_input_delivery(
                app_model=app_model,
                account=account,
                node_id="node-1",
                delivery_method_id="delivery-1",
                session=sqlite_session,
            )
        assert sqlite_session.in_transaction()

    @staticmethod
    @pytest.mark.parametrize(
        ("enabled", "debug_mode", "manual_inputs"),
        [
            pytest.param(False, False, {}, id="disabled-method"),
            pytest.param(True, False, {"#node-1.output#": "value"}, id="manual-inputs"),
            pytest.param(True, True, {}, id="debug-recipient"),
        ],
    )
    def test_human_input_delivery_dispatches_with_expected_methods_and_inputs(
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_engine: _workflow_service_Engine,
        enabled: bool,
        debug_mode: bool,
        manual_inputs: dict[str, str],
    ) -> None:
        service = _make_service(sqlite_session)
        delivery_method = _make_email_method(enabled=enabled, debug_mode=debug_mode)
        _persist_workflow(sqlite_session, [delivery_method])
        monkeypatch.setattr(type(db), "engine", property(lambda _: sqlite_engine))
        account = _account()

        with (
            patch.object(service, "_build_human_input_variable_pool", return_value=VariablePool()) as build_pool,
            patch.object(service, "_create_human_input_delivery_test_form", return_value=("form-1", [])),
            patch.object(workflow_service_module.HumanInputDeliveryTestService, "send_test") as send,
        ):
            service.test_human_input_delivery(
                app_model=_app(),
                account=account,
                node_id="node-1",
                delivery_method_id=str(delivery_method.id),
                inputs=manual_inputs,
                session=sqlite_session,
            )

        assert build_pool.call_args.kwargs["manual_inputs"] == manual_inputs
        send.assert_called_once()
        sent_method = send.call_args.kwargs["method"]
        assert isinstance(sent_method, EmailDeliveryMethod)
        assert sent_method.enabled is enabled
        assert sent_method.config.debug_mode is debug_mode
        if debug_mode:
            assert not sent_method.config.recipients.include_bound_group
            (recipient,) = sent_method.config.recipients.items
            assert isinstance(recipient, MemberRecipient)
            assert recipient.reference_id == account.id
        assert sqlite_session.in_transaction()


"""Agent preview callers are committed before execution and retain their identity."""


Factory = TestWorkflowAssociatedDataFactory


class PreviewCancelled(BaseException):
    """Cancellation can bypass Exception handlers, like a stopped greenlet."""


class TestWorkflowAgentPreviewIdentityCases:
    @staticmethod
    @pytest.fixture
    def preview_flask_app(
        sqlite_engine: _workflow_agent_preview_identity_Engine, monkeypatch: pytest.MonkeyPatch
    ) -> Iterator[Flask]:
        apply_config_overrides(monkeypatch, AGENT_BACKEND_BASE_URL="https://agent.test")
        app = Flask(__name__)
        app.config["SQLALCHEMY_DATABASE_URI"] = sqlite_engine.url.render_as_string(hide_password=False)
        db.init_app(app)
        with app.app_context():
            yield app

    @staticmethod
    @pytest.mark.parametrize("outcome", ["success", "failure", "exception", "cancel"])
    @pytest.mark.usefixtures("preview_flask_app")
    def test_agent_preview_commits_runtime_identity_and_updates_same_row(
        sqlite_engine: _workflow_agent_preview_identity_Engine, outcome: str
    ) -> None:
        tenant_id, app_id, workflow_id, account_id = (str(uuid4()) for _ in range(4))
        node_id = "agent-preview"
        app = Factory.create_app(app_id=app_id, tenant_id=tenant_id)
        account = Factory.create_account(account_id=account_id)
        workflow = Factory.create_workflow(
            workflow_id=workflow_id,
            tenant_id=tenant_id,
            app_id=app_id,
            graph={
                "nodes": [
                    {
                        "id": node_id,
                        "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Agent"},
                    }
                ],
                "edges": [],
            },
        )
        agent = Agent(
            id=str(uuid4()),
            tenant_id=tenant_id,
            name="Preview Agent",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id=app_id,
            workflow_id=workflow_id,
            workflow_node_id=node_id,
        )
        snapshot = AgentConfigSnapshot(
            id=str(uuid4()),
            tenant_id=tenant_id,
            agent_id=agent.id,
            version=1,
            config_snapshot=AgentSoulConfig(),
        )
        binding = WorkflowAgentNodeBinding(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=workflow_id,
            workflow_version=workflow.version,
            node_id=node_id,
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id=agent.id,
            current_snapshot_id=snapshot.id,
            node_job_config={},
        )
        sessions = sessionmaker(sqlite_engine, expire_on_commit=False)
        with sessions.begin() as session:
            session.add_all([app, account, workflow, agent, snapshot, binding])
        repository = SQLAlchemyWorkflowNodeExecutionRepository(
            sessions,
            tenant_id,
            account,
            app_id,
            WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
            files=build_file_service(session_factory=sessions),
        )
        observed_created_at = []
        execution_ids: list[str] = []
        other_workspace_id = str(uuid4())

        def _sandbox(workspace_id: str, owner_id: str) -> tuple[AgentWorkspace, AgentWorkspaceBinding]:
            workspace = AgentWorkspace(
                id=workspace_id,
                tenant_id=tenant_id,
                app_id=app_id,
                owner_type=AgentWorkspaceOwnerType.WORKFLOW_RUN,
                owner_id=owner_id,
                owner_scope_key=f"{node_id}:workflow-binding",
                backend_workspace_ref=f"backend-{workspace_id}",
                status=AgentWorkingResourceStatus.ACTIVE,
                active_guard=1,
            )
            binding = AgentWorkspaceBinding(
                id=str(uuid4()),
                tenant_id=tenant_id,
                app_id=app_id,
                workspace_id=workspace_id,
                agent_id=agent.id,
                agent_config_version_id=snapshot.id,
                agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
                backend_binding_ref=f"binding-{workspace_id}",
                status=AgentWorkingResourceStatus.ACTIVE,
            )
            return workspace, binding

        with sessions.begin() as session:
            # Another preview's sandbox must outlive this one.
            session.add_all(_sandbox(other_workspace_id, str(uuid4())))
        preview_workspace_ids: list[str] = []

        def events(node: DifyAgentNode) -> Generator[NodeRunStartedEvent | NodeRunSucceededEvent | NodeRunFailedEvent]:
            execution_id = node.execution_id
            execution_ids.append(execution_id)
            started_at = naive_utc_now()
            # Node.run now emits its typed start before entering the node body. The
            # service observer must commit that event before resuming this generator.
            yield NodeRunStartedEvent(
                id=execution_id,
                node_id=node_id,
                node_type="agent",
                node_version="2",
                node_title="Agent",
                start_at=started_at,
            )
            # A separate transaction must see the committed caller before any
            # Agent workspace or tracing request can be dispatched.
            variable_pool = node.runtime_state.variable_pool
            workflow_run_id = get_system_text(variable_pool, SystemVariableKey.WORKFLOW_EXECUTION_ID)
            assert workflow_run_id is None
            with sessions.begin() as session:
                caller = WorkflowAgentWorkspaceStore._load_execution_by_identity(
                    session=session,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id=workflow_id,
                    workflow_run_id=workflow_run_id,
                    node_id=node_id,
                    node_execution_id=execution_id,
                )
                assert caller.id == caller.node_execution_id == execution_id
                assert caller.status == WorkflowNodeExecutionStatus.RUNNING
                assert caller.finished_at is None
                observed_created_at.append(caller.created_at)
                # Session materialization writes these independently; final persistence
                # must not discard either piece of caller ownership.
                caller.agent_workspace_binding_id = "workspace-binding"
                caller.process_data = json.dumps({"workflow_agent_binding_id": "workflow-binding"})
                # A run-less preview owns its sandbox by node execution id.
                preview_workspace, preview_binding = _sandbox(str(uuid4()), execution_id)
                session.add_all([preview_workspace, preview_binding])
                preview_workspace_ids.append(preview_workspace.id)
            if outcome == "exception":
                raise RuntimeError("private runtime error details")
            if outcome == "cancel":
                raise PreviewCancelled()
            status = (
                WorkflowNodeExecutionStatus.SUCCEEDED if outcome == "success" else WorkflowNodeExecutionStatus.FAILED
            )
            result = NodeRunResult(
                status=status, outputs={"answer": "done"}, error="" if outcome == "success" else "failed"
            )
            if outcome == "success":
                yield NodeRunSucceededEvent(
                    id=execution_id, node_id=node_id, node_type="agent", node_run_result=result, start_at=started_at
                )
            else:
                yield NodeRunFailedEvent(
                    id=execution_id,
                    node_id=node_id,
                    node_type="agent",
                    node_run_result=result,
                    start_at=started_at,
                    error="failed",
                )

        service = WorkflowService(sessions)
        with (
            patch(
                "services.workflow_service.WorkflowDraftVariableService.prefill_conversation_variable_default_values"
            ),
            patch.object(DifyAgentNode, "run", events),
            patch.object(
                WorkflowRepositoryFactory,
                "create_workflow_node_execution_repository",
                return_value=repository,
            ),
            patch("services.workflow_service.DraftVariableSaver.save"),
            patch("services.workflow_service.enqueue_draft_node_execution_trace"),
            patch(
                "core.workflow.nodes.agent_v2.workspace_retirement_layer.enqueue_agent_resource_collection"
            ) as enqueue_collection,
        ):
            if outcome in {"exception", "cancel"}:
                with pytest.raises(RuntimeError if outcome == "exception" else PreviewCancelled):
                    service.run_draft_workflow_node(
                        app,
                        workflow,
                        node_id,
                        {},
                        account,
                        knowledge_retrieval=make_knowledge_retriever(),
                    )
            else:
                response = service.run_draft_workflow_node(
                    app,
                    workflow,
                    node_id,
                    {},
                    account,
                    knowledge_retrieval=make_knowledge_retriever(),
                )
                assert response.id == response.node_execution_id == execution_ids[0]

        assert len(execution_ids) == 1
        execution_id = execution_ids[0]
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(WorkflowNodeExecutionModel)) == 1
            row = session.get(WorkflowNodeExecutionModel, execution_id)
            assert row is not None
            assert row.id == row.node_execution_id == execution_id
            assert row.workflow_run_id is None
            assert row.workflow_id == workflow_id
            assert row.tenant_id == tenant_id
            assert row.app_id == app_id
            assert row.created_at == observed_created_at[0]
            assert row.finished_at is not None
            assert row.elapsed_time >= 0
            assert row.agent_workspace_binding_id == "workspace-binding"
            assert row.process_data_dict is not None
            assert row.process_data_dict["workflow_agent_binding_id"] == "workflow-binding"
            assert row.status == (
                WorkflowNodeExecutionStatus.SUCCEEDED if outcome == "success" else WorkflowNodeExecutionStatus.FAILED
            )
            if outcome in {"exception", "cancel"}:
                assert row.error == "Agent preview execution interrupted"
            preview_workspace = session.get_one(AgentWorkspace, preview_workspace_ids[0])
            assert preview_workspace.status == AgentWorkingResourceStatus.RETIRED
            preview_bindings = session.scalars(
                select(AgentWorkspaceBinding).where(AgentWorkspaceBinding.workspace_id == preview_workspace.id)
            ).all()
            assert [binding.status for binding in preview_bindings] == [AgentWorkingResourceStatus.RETIRED]
            other_workspace = session.get_one(AgentWorkspace, other_workspace_id)
            assert other_workspace.status == AgentWorkingResourceStatus.ACTIVE
        enqueue_collection.assert_called_once_with(tenant_id=tenant_id, workspace_ids=preview_workspace_ids)

    @staticmethod
    @pytest.mark.usefixtures("preview_flask_app")
    def test_agent_preview_rejects_mismatched_workflow_before_creating_caller(
        sqlite_engine: _workflow_agent_preview_identity_Engine,
    ) -> None:
        app = Factory.create_app(app_id="app", tenant_id="tenant")
        account = Factory.create_account()
        workflow = Factory.create_workflow(
            app_id="another-app",
            tenant_id="another-tenant",
            graph={
                "nodes": [{"id": "agent", "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}}],
                "edges": [],
            },
        )
        sessions = sessionmaker(sqlite_engine, expire_on_commit=False)
        with (
            patch(
                "services.workflow_service.WorkflowDraftVariableService.prefill_conversation_variable_default_values"
            ) as prefill,
            pytest.raises(ValueError, match="does not belong"),
        ):
            WorkflowService(sessions).run_draft_workflow_node(
                app,
                workflow,
                "agent",
                {},
                account,
                knowledge_retrieval=make_knowledge_retriever(),
            )
        prefill.assert_not_called()
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(WorkflowNodeExecutionModel)) == 0


@pytest.mark.parametrize("source_mode", [AppMode.CHAT, AppMode.COMPLETION])
@pytest.mark.parametrize(
    ("access_mode", "outcome"),
    [
        ("public", "success"),
        ("private", "success"),
        ("private_all", "success"),
        ("sso_verified", "success"),
        ("public", "read_timeout"),
        ("private", "write_error"),
        ("private", "disabled"),
        ("private", "conversion_error"),
    ],
)
def test_convert_to_workflow_inherits_webapp_access(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    source_mode: AppMode,
    access_mode: str,
    outcome: str,
) -> None:
    import httpx
    from blinker import Signal

    from events.event_handlers.create_installed_app_when_app_created import handle as create_installation
    from events.event_handlers.create_site_record_when_app_created import handle as create_site
    from models.model import AppModelConfig, InstalledApp, Site
    from services.app.initial_access import InitialAccessNotSavedError
    from services.enterprise.enterprise_service import EnterpriseRequest
    from services.errors.enterprise import EnterpriseServiceError
    from services.workflow import workflow_converter as converter_module

    apply_config_overrides(
        monkeypatch,
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY if outcome == "disabled" else DeploymentEdition.ENTERPRISE,
    )
    created_signal = Signal()
    created_signal.connect(create_site)
    created_signal.connect(create_installation)
    monkeypatch.setattr(converter_module, "app_was_created", created_signal)
    source_id = str(uuid4())
    calls: list[str] = []
    written: dict[str, str] = {}
    write_error = EnterpriseServiceError("write failed")

    def build_graph(
        _converter: converter_module.WorkflowConverter,
        *,
        app_model: App,
        app_model_config: AppModelConfig,
        account_id: str,
        session: Session,
    ) -> Workflow:
        assert app_model_config.app_id == app_model.id
        if outcome == "conversion_error":
            raise ValueError("conversion failed")
        workflow = Workflow(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            type=WorkflowType.CHAT if source_mode == AppMode.CHAT else WorkflowType.WORKFLOW,
            version=Workflow.VERSION_DRAFT,
            graph='{"nodes": [], "edges": []}',
            _features="{}",
            created_by=account_id,
            _environment_variables=[],
            _conversation_variables=[],
        )
        session.add(workflow)
        session.commit()
        return workflow

    monkeypatch.setattr(converter_module.WorkflowConverter, "convert_app_model_config_to_workflow", build_graph)
    with sqlite_session_factory(expire_on_commit=True) as session:
        account = make_account(account_id=str(uuid4()), interface_language="en-US")
        source = make_app(app_id=source_id, mode=source_mode, tenant_id=str(uuid4()))
        config = AppModelConfig(app_id=source_id)
        source.app_model_config_id = config.id
        session.add_all([account, source, config])
        session.commit()

        def request(method: str, endpoint: str, **kwargs: Any) -> dict[str, Any]:
            assert not session.in_transaction(), "Enterprise I/O must run after conversion commits"
            calls.append(method)
            if method == "GET":
                assert endpoint == "/webapp/access-mode/id"
                assert kwargs["params"] == {"appId": source_id}
                if outcome == "read_timeout":
                    raise httpx.ReadTimeout("source unavailable")
                return {"accessMode": access_mode}
            assert method == "POST"
            assert endpoint == "/webapp/access-mode"
            target_id = kwargs["json"]["appId"]
            assert target_id != source_id
            assert kwargs["json"]["accessMode"] == ("private" if outcome == "read_timeout" else access_mode)
            if outcome == "write_error":
                raise write_error
            written[target_id] = kwargs["json"]["accessMode"]
            return {"message": "success"}

        monkeypatch.setattr(EnterpriseRequest, "send_request", request)
        service = WorkflowService(session_maker=sqlite_session_factory)
        if outcome == "conversion_error":
            with pytest.raises(ValueError, match="conversion failed"):
                service.convert_to_workflow(source, account, {"name": "Converted"}, session=session)
            assert calls == []
            return
        if outcome == "write_error":
            with pytest.raises(InitialAccessNotSavedError) as raised:
                service.convert_to_workflow(source, account, {"name": "Converted"}, session=session)
            assert raised.value.__cause__ is write_error
            assert calls == ["GET", "POST"]
        else:
            target = service.convert_to_workflow(source, account, {"name": "Converted"}, session=session)
            assert target.id != source_id
            assert target.mode == (AppMode.ADVANCED_CHAT if source_mode == AppMode.CHAT else AppMode.WORKFLOW)
            assert target.workflow_id is None
            assert calls == ([] if outcome == "disabled" else ["GET", "POST"])
            if outcome != "disabled":
                assert written == {target.id: "private" if outcome == "read_timeout" else access_mode}

    with sqlite_session_factory() as verification:
        target = verification.scalar(select(App).where(App.name == "Converted"))
        assert target is not None
        assert verification.get(App, source_id) is not None
        workflow = verification.scalar(select(Workflow).where(Workflow.app_id == target.id))
        assert workflow is not None
        assert workflow.version == Workflow.VERSION_DRAFT
        assert verification.scalar(select(Site).where(Site.app_id == target.id)) is not None
        assert verification.scalar(select(InstalledApp).where(InstalledApp.app_id == target.id)) is not None


def test_sync_draft_workflow_preserves_existing_disabled_workflow_tool_and_blocks_new_one(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    app = TestWorkflowAssociatedDataFactory.create_app()
    account = TestWorkflowAssociatedDataFactory.create_account()
    existing_disabled_app = make_app(
        app_id="disabled-wf-existing",
        tenant_id=app.tenant_id,
        mode=AppMode.WORKFLOW,
        status=AppStatus.DISABLED,
    )
    new_disabled_app = make_app(
        app_id="disabled-wf-new",
        tenant_id=app.tenant_id,
        mode=AppMode.WORKFLOW,
        status=AppStatus.DISABLED,
    )
    active_app = make_app(
        app_id="active-wf-tool",
        tenant_id=app.tenant_id,
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
    )
    existing_provider = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=existing_disabled_app.id,
        user_id=account.id,
        name="existing_disabled",
        label="Existing Disabled",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    existing_provider.id = "provider-disabled-existing"
    new_provider = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=new_disabled_app.id,
        user_id=account.id,
        name="new_disabled",
        label="New Disabled",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    new_provider.id = "provider-disabled-new"
    active_provider = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=active_app.id,
        user_id=account.id,
        name="active_tool",
        label="Active Tool",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    active_provider.id = "provider-active"
    initial_graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "START", "variables": []}},
            {
                "id": "tool-existing",
                "data": {
                    "type": "tool",
                    "title": "Existing Disabled Tool",
                    "provider_type": "workflow",
                    "provider_id": existing_provider.id,
                },
            },
        ],
        "edges": [],
    }
    draft = TestWorkflowAssociatedDataFactory.create_workflow(graph=initial_graph)
    sqlite_session.add_all(
        [
            existing_disabled_app,
            new_disabled_app,
            active_app,
            existing_provider,
            new_provider,
            active_provider,
            draft,
        ]
    )
    sqlite_session.commit()

    service = WorkflowService(session_maker=sqlite_session_factory)
    # Saving edits while preserving the existing disabled Workflow Tool node and adding an active one succeeds.
    updated_graph = {
        "nodes": [
            *initial_graph["nodes"],
            {
                "id": "tool-active",
                "data": {
                    "type": "tool",
                    "title": "Active Tool",
                    "provider_type": "workflow",
                    "provider_id": active_provider.id,
                },
            },
        ],
        "edges": [],
    }
    with patch("services.workflow_service.app_draft_workflow_was_synced"):
        saved = service.sync_draft_workflow(
            app_model=app,
            graph=updated_graph,
            features={},
            unique_hash=draft.unique_hash,
            account=account,
            environment_variables=[],
            conversation_variables=[],
            session=sqlite_session,
            sync_agent_bindings=False,
        )
    assert len(saved.graph_dict["nodes"]) == 3

    # Adding a NEW disabled Workflow Tool node is rejected without modifying the persisted draft.
    blocked_graph = {
        "nodes": [
            *updated_graph["nodes"],
            {
                "id": "tool-new-disabled",
                "data": {
                    "type": "tool",
                    "title": "New Disabled Tool",
                    "provider_type": "workflow",
                    "provider_id": new_provider.id,
                },
            },
        ],
        "edges": [],
    }
    with pytest.raises(ValueError, match="Cannot add a disabled workflow tool"):
        service.sync_draft_workflow(
            app_model=app,
            graph=blocked_graph,
            features={},
            unique_hash=saved.unique_hash,
            account=account,
            environment_variables=[],
            conversation_variables=[],
            session=sqlite_session,
            sync_agent_bindings=False,
        )
    sqlite_session.refresh(draft)
    assert len(draft.graph_dict["nodes"]) == 3


def test_get_draft_workflow_dependencies_reports_live_availability_for_tools_and_roster_agents(
    sqlite_session: Session,
) -> None:
    app = TestWorkflowAssociatedDataFactory.create_app()
    account = TestWorkflowAssociatedDataFactory.create_account()

    available_wf_app = make_app(
        app_id="wf-tool-available-app",
        tenant_id=app.tenant_id,
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
    )
    disabled_wf_app = make_app(
        app_id="wf-tool-disabled-app",
        tenant_id=app.tenant_id,
        mode=AppMode.WORKFLOW,
        status=AppStatus.DISABLED,
    )
    foreign_wf_app = make_app(
        app_id="wf-tool-foreign-app",
        tenant_id="other-tenant",
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
    )
    available_provider = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=available_wf_app.id,
        user_id=account.id,
        name="wf_available",
        label="Available WF Tool",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    available_provider.id = "provider-avail"
    disabled_provider = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=disabled_wf_app.id,
        user_id=account.id,
        name="wf_disabled",
        label="Disabled WF Tool",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    disabled_provider.id = "provider-disabled"
    foreign_provider = WorkflowToolProvider(
        tenant_id="other-tenant",
        app_id=foreign_wf_app.id,
        user_id=account.id,
        name="wf_foreign",
        label="Foreign WF Tool",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    foreign_provider.id = "provider-foreign"

    backing_app = make_app(
        app_id="roster-backing-normal",
        tenant_id=app.tenant_id,
        mode=AppMode.AGENT,
        status=AppStatus.NORMAL,
    )
    available_roster = Agent(
        id="agent-roster-avail",
        tenant_id=app.tenant_id,
        name="Available Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="snap-avail",
        active_config_is_published=True,
    )
    disabled_roster = Agent(
        id="agent-roster-disabled",
        tenant_id=app.tenant_id,
        name="Disabled Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        app_id=backing_app.id,
        backing_app_id=backing_app.id,
        status=AgentStatus.DISABLED,
        active_config_snapshot_id="snap-disabled",
        active_config_is_published=True,
    )
    external_a2a = Agent(
        id="agent-roster-a2a",
        tenant_id=app.tenant_id,
        name="External A2A",
        agent_kind=AgentKind.EXTERNAL_A2A,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.DISABLED,
        active_config_snapshot_id="snap-a2a",
        active_config_is_published=True,
    )
    archived_roster = Agent(
        id="agent-roster-archived",
        tenant_id=app.tenant_id,
        name="Archived Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ARCHIVED,
        active_config_snapshot_id="snap-archived",
        active_config_is_published=True,
    )
    inline_agent = Agent(
        id="agent-inline",
        tenant_id=app.tenant_id,
        name="Inline Agent",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        app_id=app.id,
        workflow_id="workflow-deps",
        workflow_node_id="node-inline",
        active_config_snapshot_id="snap-inline",
    )

    graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "START", "variables": []}},
            {
                "id": "node-tool-1",
                "data": {"type": "tool", "provider_type": "workflow", "provider_id": available_provider.id},
            },
            {
                "id": "node-tool-2",
                "data": {"type": "tool", "provider_type": "workflow", "provider_id": disabled_provider.id},
            },
            {
                "id": "node-tool-3",
                "data": {"type": "tool", "provider_type": "workflow", "provider_id": foreign_provider.id},
            },
            {
                "id": "node-agent-avail",
                "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"},
            },
            {
                "id": "node-agent-disabled",
                "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"},
            },
            {
                "id": "node-agent-a2a",
                "data": {
                    "type": "agent",
                    "version": "2",
                    "agent_node_kind": "dify_agent",
                    "agent_binding": {"binding_type": "roster_agent", "agent_id": external_a2a.id},
                },
            },
            {
                "id": "node-agent-archived",
                "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"},
            },
            {
                "id": "node-inline",
                "data": {
                    "type": "agent",
                    "version": "2",
                    "agent_node_kind": "dify_agent",
                    "agent_binding": {"binding_type": "roster_agent", "agent_id": disabled_roster.id},
                },
            },
        ],
        "edges": [],
    }
    draft = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id="workflow-deps", graph=graph)

    def _binding(
        binding_id: str,
        node_id: str,
        agent_id: str,
        binding_type: WorkflowAgentBindingType = WorkflowAgentBindingType.ROSTER_AGENT,
    ) -> WorkflowAgentNodeBinding:
        return WorkflowAgentNodeBinding(
            id=binding_id,
            tenant_id=app.tenant_id,
            app_id=app.id,
            workflow_id=draft.id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id=node_id,
            binding_type=binding_type,
            agent_id=agent_id,
            current_snapshot_id="snap-1",
            node_job_config={},
        )

    sqlite_session.add_all(
        [
            available_wf_app,
            disabled_wf_app,
            foreign_wf_app,
            available_provider,
            disabled_provider,
            foreign_provider,
            backing_app,
            available_roster,
            disabled_roster,
            external_a2a,
            archived_roster,
            inline_agent,
            draft,
            _binding("b-avail", "node-agent-avail", available_roster.id),
            _binding("b-disabled", "node-agent-disabled", disabled_roster.id),
            _binding("b-archived", "node-agent-archived", archived_roster.id),
            # Authoritative DB inline binding overrides stale graph JSON.
            _binding("b-inline", "node-inline", inline_agent.id, WorkflowAgentBindingType.INLINE_AGENT),
            # Stale DB binding for a removed node must be ignored.
            _binding("b-removed", "node-removed", disabled_roster.id),
        ]
    )
    sqlite_session.commit()

    dependencies = WorkflowService.get_draft_workflow_dependencies(workflow=draft, session=sqlite_session)
    assert dependencies == [
        {
            "node_id": "node-agent-a2a",
            "dependency_type": "roster_agent",
            "dependency_id": external_a2a.id,
            "app_id": None,
            "name": "External A2A",
            "status": "available",
        },
        {
            "node_id": "node-agent-archived",
            "dependency_type": "roster_agent",
            "dependency_id": archived_roster.id,
            "app_id": None,
            "name": "Archived Roster",
            "status": "missing",
        },
        {
            "node_id": "node-agent-avail",
            "dependency_type": "roster_agent",
            "dependency_id": available_roster.id,
            "app_id": None,
            "name": "Available Roster",
            "status": "available",
        },
        {
            "node_id": "node-agent-disabled",
            "dependency_type": "roster_agent",
            "dependency_id": disabled_roster.id,
            "app_id": backing_app.id,
            "name": "Disabled Roster",
            "status": "disabled",
        },
        {
            "node_id": "node-tool-1",
            "dependency_type": "workflow_tool",
            "dependency_id": available_provider.id,
            "app_id": available_wf_app.id,
            "name": "Available WF Tool",
            "status": "available",
        },
        {
            "node_id": "node-tool-2",
            "dependency_type": "workflow_tool",
            "dependency_id": disabled_provider.id,
            "app_id": disabled_wf_app.id,
            "name": "Disabled WF Tool",
            "status": "disabled",
        },
        {
            "node_id": "node-tool-3",
            "dependency_type": "workflow_tool",
            "dependency_id": foreign_provider.id,
            "app_id": None,
            "name": None,
            "status": "missing",
        },
    ]


def test_sync_draft_workflow_blocks_new_disabled_workflow_tool_in_legacy_agent_v1_node(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    app = TestWorkflowAssociatedDataFactory.create_app()
    account = TestWorkflowAssociatedDataFactory.create_account()
    disabled_app_1 = make_app(
        app_id="wf-v1-disabled-1", tenant_id=app.tenant_id, mode=AppMode.WORKFLOW, status=AppStatus.DISABLED
    )
    disabled_app_2 = make_app(
        app_id="wf-v1-disabled-2", tenant_id=app.tenant_id, mode=AppMode.WORKFLOW, status=AppStatus.DISABLED
    )
    provider_1 = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=disabled_app_1.id,
        user_id=account.id,
        name="wf_v1_1",
        label="WF v1 Tool 1",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    provider_1.id = "provider-v1-disabled-1"
    provider_2 = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=disabled_app_2.id,
        user_id=account.id,
        name="wf_v1_2",
        label="WF v1 Tool 2",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    provider_2.id = "provider-v1-disabled-2"

    existing_graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "START", "variables": []}},
            {
                "id": "legacy-agent-1",
                "data": {
                    "type": "agent",
                    "agent_parameters": {
                        "tools": {
                            "value": [
                                {"type": "workflow", "provider_name": provider_1.id, "tool_name": "run"},
                            ]
                        }
                    },
                },
            },
        ],
        "edges": [],
    }
    draft = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id="wf-v1-draft", graph=existing_graph)
    sqlite_session.add_all([disabled_app_1, disabled_app_2, provider_1, provider_2, draft])
    sqlite_session.commit()

    service = WorkflowService(sqlite_session_factory)
    # Retaining the already-bound disabled workflow tool on a legacy Agent v1 node succeeds.
    with patch("services.workflow_service.app_draft_workflow_was_synced"):
        saved = service.sync_draft_workflow(
            app_model=app,
            graph=existing_graph,
            features={},
            unique_hash=draft.unique_hash,
            account=account,
            environment_variables=[],
            conversation_variables=[],
            session=sqlite_session,
            sync_agent_bindings=False,
        )

    # Adding a new disabled workflow tool inside the legacy Agent v1 node is rejected.
    blocked_graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "START", "variables": []}},
            {
                "id": "legacy-agent-1",
                "data": {
                    "type": "agent",
                    "agent_parameters": {
                        "tools": {
                            "value": [
                                {"type": "workflow", "provider_name": provider_1.id, "tool_name": "run"},
                                {"type": "workflow", "provider_name": provider_2.id, "tool_name": "run"},
                            ]
                        }
                    },
                },
            },
        ],
        "edges": [],
    }
    with pytest.raises(ValueError, match="disabled workflow tool"):
        service.sync_draft_workflow(
            app_model=app,
            graph=blocked_graph,
            features={},
            unique_hash=saved.unique_hash,
            account=account,
            environment_variables=[],
            conversation_variables=[],
            session=sqlite_session,
            sync_agent_bindings=False,
        )


def test_get_draft_workflow_dependencies_scans_legacy_agent_v1_and_inline_agent_v2_workflow_tools(
    sqlite_session: Session,
) -> None:
    from models.agent import AgentConfigDraft, AgentConfigDraftType, AgentConfigSnapshot
    from models.agent_config_entities import AgentSoulConfig

    app = TestWorkflowAssociatedDataFactory.create_app()
    account = TestWorkflowAssociatedDataFactory.create_account()
    available_wf_app = make_app(
        app_id="wf-nested-avail-app", tenant_id=app.tenant_id, mode=AppMode.WORKFLOW, status=AppStatus.NORMAL
    )
    disabled_wf_app = make_app(
        app_id="wf-nested-disabled-app", tenant_id=app.tenant_id, mode=AppMode.WORKFLOW, status=AppStatus.DISABLED
    )
    avail_provider = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=available_wf_app.id,
        user_id=account.id,
        name="nested_avail",
        label="Nested Avail Tool",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    avail_provider.id = "provider-nested-avail"
    disabled_provider = WorkflowToolProvider(
        tenant_id=app.tenant_id,
        app_id=disabled_wf_app.id,
        user_id=account.id,
        name="nested_disabled",
        label="Nested Disabled Tool",
        icon="{}",
        description="",
        parameter_configuration="[]",
        version="1",
    )
    disabled_provider.id = "provider-nested-disabled"

    inline_snap_agent = Agent(
        id="agent-inline-snap",
        tenant_id=app.tenant_id,
        name="Inline Snap Agent",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        app_id=app.id,
        workflow_id="workflow-nested-deps",
        workflow_node_id="node-inline-snap",
        active_config_snapshot_id="snap-inline-1",
    )
    inline_draft_agent = Agent(
        id="agent-inline-draft",
        tenant_id=app.tenant_id,
        name="Inline Draft Agent",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        app_id=app.id,
        workflow_id="workflow-nested-deps",
        workflow_node_id="node-inline-draft",
        active_config_snapshot_id="snap-inline-2",
    )

    snap_1 = AgentConfigSnapshot(
        id="snap-inline-1",
        tenant_id=app.tenant_id,
        agent_id=inline_snap_agent.id,
        version=1,
        config_snapshot=AgentSoulConfig.model_validate(
            {
                "tools": {
                    "dify_tools": [
                        {
                            "provider_type": "workflow",
                            "provider_id": disabled_provider.id,
                            "provider": disabled_provider.id,
                            "tool_name": "run",
                        }
                    ]
                }
            }
        ),
    )
    snap_2 = AgentConfigSnapshot(
        id="snap-inline-2",
        tenant_id=app.tenant_id,
        agent_id=inline_draft_agent.id,
        version=1,
        config_snapshot=AgentSoulConfig(),
    )
    draft_2 = AgentConfigDraft(
        id="draft-inline-2",
        tenant_id=app.tenant_id,
        agent_id=inline_draft_agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        account_id=None,
        draft_owner_key="shared",
        base_snapshot_id=snap_2.id,
        config_snapshot=AgentSoulConfig.model_validate(
            {
                "tools": {
                    "dify_tools": [
                        {
                            "provider_type": "workflow",
                            "provider_id": avail_provider.id,
                            "provider": avail_provider.id,
                            "tool_name": "run",
                        },
                        {
                            "provider_type": "workflow",
                            "provider_id": disabled_provider.id,
                            "provider": disabled_provider.id,
                            "tool_name": "run",
                        },
                    ]
                }
            }
        ),
    )

    graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "START", "variables": []}},
            {
                "id": "node-legacy-v1",
                "data": {
                    "type": "agent",
                    "agent_parameters": {
                        "tools": {
                            "value": [
                                {"type": "workflow", "provider_name": avail_provider.id, "tool_name": "run"},
                                {"type": "workflow", "provider_name": disabled_provider.id, "tool_name": "run"},
                                {"type": "builtin", "provider_name": "google", "tool_name": "search"},
                            ]
                        }
                    },
                },
            },
            {"id": "node-inline-snap", "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}},
            {"id": "node-inline-draft", "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}},
        ],
        "edges": [],
    }
    draft = TestWorkflowAssociatedDataFactory.create_workflow(workflow_id="workflow-nested-deps", graph=graph)
    sqlite_session.add_all(
        [
            available_wf_app,
            disabled_wf_app,
            avail_provider,
            disabled_provider,
            inline_snap_agent,
            inline_draft_agent,
            snap_1,
            snap_2,
            draft_2,
            draft,
            WorkflowAgentNodeBinding(
                id="b-inline-snap",
                tenant_id=app.tenant_id,
                app_id=app.id,
                workflow_id=draft.id,
                workflow_version=Workflow.VERSION_DRAFT,
                node_id="node-inline-snap",
                binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                agent_id=inline_snap_agent.id,
                current_snapshot_id=snap_1.id,
                node_job_config={},
            ),
            WorkflowAgentNodeBinding(
                id="b-inline-draft",
                tenant_id=app.tenant_id,
                app_id=app.id,
                workflow_id=draft.id,
                workflow_version=Workflow.VERSION_DRAFT,
                node_id="node-inline-draft",
                binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                agent_id=inline_draft_agent.id,
                current_snapshot_id=snap_2.id,
                node_job_config={},
            ),
        ]
    )
    sqlite_session.commit()

    dependencies = WorkflowService.get_draft_workflow_dependencies(workflow=draft, session=sqlite_session)
    assert dependencies == [
        {
            "node_id": "node-inline-draft",
            "dependency_type": "workflow_tool",
            "dependency_id": avail_provider.id,
            "app_id": available_wf_app.id,
            "name": "Nested Avail Tool",
            "status": "available",
        },
        {
            "node_id": "node-inline-draft",
            "dependency_type": "workflow_tool",
            "dependency_id": disabled_provider.id,
            "app_id": disabled_wf_app.id,
            "name": "Nested Disabled Tool",
            "status": "disabled",
        },
        {
            "node_id": "node-inline-snap",
            "dependency_type": "workflow_tool",
            "dependency_id": disabled_provider.id,
            "app_id": disabled_wf_app.id,
            "name": "Nested Disabled Tool",
            "status": "disabled",
        },
        {
            "node_id": "node-legacy-v1",
            "dependency_type": "workflow_tool",
            "dependency_id": avail_provider.id,
            "app_id": available_wf_app.id,
            "name": "Nested Avail Tool",
            "status": "available",
        },
        {
            "node_id": "node-legacy-v1",
            "dependency_type": "workflow_tool",
            "dependency_id": disabled_provider.id,
            "app_id": disabled_wf_app.id,
            "name": "Nested Disabled Tool",
            "status": "disabled",
        },
    ]
