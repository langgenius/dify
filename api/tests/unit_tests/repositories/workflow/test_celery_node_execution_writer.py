"""
Unit tests for CeleryWorkflowNodeExecutionRepository.

These tests verify the Celery-based asynchronous storage functionality
for workflow node execution data.
"""

from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.workflow_writers import build_workflow_offload_uploader
from graphon.entities.workflow_node_execution import (
    WorkflowNodeExecution,
    WorkflowNodeExecutionStatus,
)
from graphon.enums import BuiltinNodeTypes
from libs.datetime_utils import naive_utc_now
from models import Account, EndUser, Tenant
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionTriggeredFrom
from repositories.workflow.celery_node_execution_writer import CeleryWorkflowNodeExecutionRepository
from services.file_adapters import build_file_service
from services.workflow.persistence import OrderConfig, OrderDirection

RESOURCE_TENANT_ID = "resource-tenant-id"


@pytest.fixture
def account() -> Account:
    """Create an Account user."""
    account = Account(name="Test Account", email="test@example.com")
    account.id = str(uuid4())
    account._current_tenant = Tenant(name="Test Tenant")
    account._current_tenant.id = str(uuid4())
    return account


@pytest.fixture
def end_user() -> EndUser:
    """Create an EndUser."""
    user = EndUser(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
    )
    return user


@pytest.fixture
def sample_workflow_node_execution() -> WorkflowNodeExecution:
    """Sample WorkflowNodeExecution for testing."""
    return WorkflowNodeExecution(
        id=str(uuid4()),
        node_execution_id=str(uuid4()),
        workflow_id=str(uuid4()),
        workflow_execution_id=str(uuid4()),
        index=1,
        node_id="test_node",
        node_type=BuiltinNodeTypes.START,
        title="Test Node",
        inputs={"input1": "value1"},
        status=WorkflowNodeExecutionStatus.RUNNING,
        created_at=naive_utc_now(),
    )


class TestCeleryWorkflowNodeExecutionRepository:
    """Test cases for CeleryWorkflowNodeExecutionRepository."""

    def test_execution_data_is_persisted_before_async_metadata(
        self,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        repository = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="app-1",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )
        repository.save_execution_data(sample_workflow_node_execution)

        with sqlite_session_factory() as session:
            stored = session.get(WorkflowNodeExecutionModel, sample_workflow_node_execution.id)
            assert stored is not None
            assert stored.inputs_dict == {"input1": "value1"}
            assert stored.tenant_id == RESOURCE_TENANT_ID

    def test_init_with_sessionmaker(self, sqlite_session_factory: sessionmaker[Session], account: Account) -> None:
        """Test repository initialization with sessionmaker."""
        app_id = "test-app-id"
        triggered_from = WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN

        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id=app_id,
            triggered_from=triggered_from,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        assert repo._tenant_id == RESOURCE_TENANT_ID
        assert repo._app_id == app_id
        assert repo._triggered_from == triggered_from
        assert repo._creator_user_id == account.id
        assert repo._creator_user_role is not None

    def test_init_with_cache_initialized(self, sqlite_session_factory: sessionmaker[Session], account: Account) -> None:
        """Test repository initialization with cache properly initialized."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        assert repo._execution_cache == {}
        assert repo._workflow_execution_mapping == {}

    def test_init_with_end_user(self, sqlite_session_factory: sessionmaker[Session], end_user: EndUser) -> None:
        """Test repository initialization with EndUser."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=end_user,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=end_user,
            ),
        )

        assert repo._tenant_id == RESOURCE_TENANT_ID

    def test_init_without_tenant_id_raises_error(self, sqlite_session_factory: sessionmaker[Session]) -> None:
        """Test that initialization fails without tenant_id."""
        # Create an Account with no tenant_id.
        user = Account(name="Test Account", email="test@example.com")
        user.id = str(uuid4())

        with pytest.raises(ValueError, match="tenant_id is required"):
            CeleryWorkflowNodeExecutionRepository(
                session_factory=sqlite_session_factory,
                tenant_id="",
                user=user,
                app_id="test-app",
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                upload_file=build_workflow_offload_uploader(
                    files=build_file_service(session_factory=sqlite_session_factory), tenant_id="", user=user
                ),
            )

    def test_init_uses_resource_tenant_when_account_has_no_current_tenant(
        self, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        user = Account(name="Test Account", email="test@example.com")
        user.id = str(uuid4())

        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=user,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=user,
            ),
        )

        assert repo._tenant_id == RESOURCE_TENANT_ID
        assert repo._creator_user_id == user.id

    @patch("repositories.workflow.celery_node_execution_writer.save_workflow_node_execution_task")
    def test_save_caches_and_queues_celery_task(
        self,
        mock_task: Mock,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        """Test that save operation caches execution and queues a Celery task."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        repo.save(sample_workflow_node_execution)

        # Verify Celery task was queued with correct parameters
        mock_task.delay.assert_called_once()
        call_args = mock_task.delay.call_args[1]

        assert call_args["execution_data"] == sample_workflow_node_execution.model_dump()
        assert call_args["tenant_id"] == RESOURCE_TENANT_ID
        assert call_args["app_id"] == "test-app"
        assert call_args["triggered_from"] == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
        assert call_args["creator_user_id"] == account.id

        # Verify execution is cached
        assert sample_workflow_node_execution.id in repo._execution_cache
        assert repo._execution_cache[sample_workflow_node_execution.id] == sample_workflow_node_execution

        # Verify workflow execution mapping is updated
        assert sample_workflow_node_execution.workflow_execution_id in repo._workflow_execution_mapping
        assert (
            sample_workflow_node_execution.id
            in repo._workflow_execution_mapping[sample_workflow_node_execution.workflow_execution_id]
        )

    def test_save_synchronously_uses_sql_repository_without_queueing(
        self,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )
        repo.save_synchronously(sample_workflow_node_execution)

        with sqlite_session_factory() as session:
            assert session.get(WorkflowNodeExecutionModel, sample_workflow_node_execution.id) is not None
        assert repo._execution_cache[sample_workflow_node_execution.id] is sample_workflow_node_execution

    @patch("repositories.workflow.celery_node_execution_writer.save_workflow_node_execution_task")
    def test_save_handles_celery_failure(
        self,
        mock_task: Mock,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        """Test that save operation handles Celery task failures."""
        mock_task.delay.side_effect = Exception("Celery is down")

        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        with pytest.raises(Exception, match="Celery is down"):
            repo.save(sample_workflow_node_execution)

    @patch("repositories.workflow.celery_node_execution_writer.save_workflow_node_execution_task")
    def test_get_by_workflow_execution_from_cache(
        self,
        mock_task: Mock,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        """Test that get_by_workflow_execution retrieves executions from cache."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        # Save execution to cache first
        repo.save(sample_workflow_node_execution)

        workflow_execution_id = sample_workflow_node_execution.workflow_execution_id
        assert workflow_execution_id is not None
        order_config = OrderConfig(order_by=["index"], order_direction=OrderDirection.ASC)

        result = repo.get_by_workflow_execution(workflow_execution_id, order_config)

        # Verify results were retrieved from cache
        assert len(result) == 1
        assert result[0].id == sample_workflow_node_execution.id
        assert result[0] is sample_workflow_node_execution

    def test_get_by_workflow_execution_without_order_config(
        self, sqlite_session_factory: sessionmaker[Session], account: Account
    ) -> None:
        """Test get_by_workflow_execution without order configuration."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        result = repo.get_by_workflow_execution("workflow-run-id")

        # Should return empty list since nothing in cache
        assert len(result) == 0

    def test_get_by_workflow_execution_loads_persisted_executions_on_cache_miss(
        self,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )
        repo._sql_repository.save(sample_workflow_node_execution)

        assert sample_workflow_node_execution.workflow_execution_id is not None
        result = repo.get_by_workflow_execution(sample_workflow_node_execution.workflow_execution_id)

        assert [execution.id for execution in result] == [sample_workflow_node_execution.id]
        assert repo._execution_cache[sample_workflow_node_execution.id] is result[0]
        assert repo._workflow_execution_mapping[sample_workflow_node_execution.workflow_execution_id] == [
            sample_workflow_node_execution.id
        ]

    @patch("repositories.workflow.celery_node_execution_writer.save_workflow_node_execution_task")
    def test_get_by_workflow_execution_merges_database_and_newer_cache(
        self,
        mock_task: Mock,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )
        persisted_current = sample_workflow_node_execution.model_copy(deep=True)
        historical = sample_workflow_node_execution.model_copy(
            update={
                "id": str(uuid4()),
                "node_execution_id": str(uuid4()),
                "index": 0,
                "node_id": "start",
            }
        )
        sample_workflow_node_execution.status = WorkflowNodeExecutionStatus.SUCCEEDED
        repo.save(sample_workflow_node_execution)
        repo._sql_repository.save_many([persisted_current, historical])

        assert sample_workflow_node_execution.workflow_execution_id is not None
        result = repo.get_by_workflow_execution(
            sample_workflow_node_execution.workflow_execution_id,
            OrderConfig(order_by=["index"], order_direction=OrderDirection.ASC),
        )

        assert [execution.id for execution in result] == [historical.id, sample_workflow_node_execution.id]
        assert result[1] is sample_workflow_node_execution

    @patch("repositories.workflow.celery_node_execution_writer.save_workflow_node_execution_task")
    def test_cache_operations(
        self,
        mock_task: Mock,
        sqlite_session_factory: sessionmaker[Session],
        account: Account,
        sample_workflow_node_execution: WorkflowNodeExecution,
    ) -> None:
        """Test cache operations work correctly."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        # Test saving to cache
        repo.save(sample_workflow_node_execution)

        # Verify cache contains the execution
        assert sample_workflow_node_execution.id in repo._execution_cache

        # Test retrieving from cache
        assert sample_workflow_node_execution.workflow_execution_id is not None
        result = repo.get_by_workflow_execution(sample_workflow_node_execution.workflow_execution_id)
        assert len(result) == 1
        assert result[0].id == sample_workflow_node_execution.id

    @patch("repositories.workflow.celery_node_execution_writer.save_workflow_node_execution_task")
    def test_multiple_executions_same_workflow(
        self, mock_task: Mock, sqlite_session_factory: sessionmaker[Session], account: Account
    ) -> None:
        """Test multiple executions for the same workflow."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        # Create multiple executions for the same workflow
        workflow_execution_id = str(uuid4())
        exec1 = WorkflowNodeExecution(
            id=str(uuid4()),
            node_execution_id=str(uuid4()),
            workflow_id=str(uuid4()),
            workflow_execution_id=workflow_execution_id,
            index=1,
            node_id="node1",
            node_type=BuiltinNodeTypes.START,
            title="Node 1",
            inputs={"input1": "value1"},
            status=WorkflowNodeExecutionStatus.RUNNING,
            created_at=naive_utc_now(),
        )
        exec2 = WorkflowNodeExecution(
            id=str(uuid4()),
            node_execution_id=str(uuid4()),
            workflow_id=str(uuid4()),
            workflow_execution_id=workflow_execution_id,
            index=2,
            node_id="node2",
            node_type=BuiltinNodeTypes.LLM,
            title="Node 2",
            inputs={"input2": "value2"},
            status=WorkflowNodeExecutionStatus.RUNNING,
            created_at=naive_utc_now(),
        )

        # Save both executions
        repo.save(exec1)
        repo.save(exec2)

        # Verify both are cached and mapped
        assert len(repo._execution_cache) == 2
        assert len(repo._workflow_execution_mapping[workflow_execution_id]) == 2

        # Test retrieval
        result = repo.get_by_workflow_execution(workflow_execution_id)
        assert len(result) == 2

    @patch("repositories.workflow.celery_node_execution_writer.save_workflow_node_execution_task")
    def test_ordering_functionality(
        self, mock_task: Mock, sqlite_session_factory: sessionmaker[Session], account: Account
    ) -> None:
        """Test ordering functionality works correctly."""
        repo = CeleryWorkflowNodeExecutionRepository(
            session_factory=sqlite_session_factory,
            tenant_id=RESOURCE_TENANT_ID,
            user=account,
            app_id="test-app",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            upload_file=build_workflow_offload_uploader(
                files=build_file_service(session_factory=sqlite_session_factory),
                tenant_id=RESOURCE_TENANT_ID,
                user=account,
            ),
        )

        # Create executions with different indices
        workflow_execution_id = str(uuid4())
        exec1 = WorkflowNodeExecution(
            id=str(uuid4()),
            node_execution_id=str(uuid4()),
            workflow_id=str(uuid4()),
            workflow_execution_id=workflow_execution_id,
            index=2,
            node_id="node2",
            node_type=BuiltinNodeTypes.START,
            title="Node 2",
            inputs={},
            status=WorkflowNodeExecutionStatus.RUNNING,
            created_at=naive_utc_now(),
        )
        exec2 = WorkflowNodeExecution(
            id=str(uuid4()),
            node_execution_id=str(uuid4()),
            workflow_id=str(uuid4()),
            workflow_execution_id=workflow_execution_id,
            index=1,
            node_id="node1",
            node_type=BuiltinNodeTypes.LLM,
            title="Node 1",
            inputs={},
            status=WorkflowNodeExecutionStatus.RUNNING,
            created_at=naive_utc_now(),
        )

        # Save in random order
        repo.save(exec1)
        repo.save(exec2)

        # Test ascending order
        order_config = OrderConfig(order_by=["index"], order_direction=OrderDirection.ASC)
        result = repo.get_by_workflow_execution(workflow_execution_id, order_config)
        assert len(result) == 2
        assert result[0].index == 1
        assert result[1].index == 2

        # Test descending order
        order_config = OrderConfig(order_by=["index"], order_direction=OrderDirection.DESC)
        result = repo.get_by_workflow_execution(workflow_execution_id, order_config)
        assert len(result) == 2
        assert result[0].index == 2
        assert result[1].index == 1
