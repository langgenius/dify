import json
import logging
from collections.abc import Iterator
from datetime import datetime
from queue import Empty
from unittest.mock import MagicMock, Mock, call, patch
from uuid import uuid4

import pytest
from celery import Celery
from kombu.simple import SimpleQueue
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session

from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from core.rag.pipeline.queue import TenantIsolatedTaskQueue
from enums import CloudPlan, DeploymentEdition
from extensions.ext_redis import RedisClientWrapper
from extensions.storage.storage_type import StorageType
from models.enums import CreatorUserRole
from models.model import UploadFile
from services.rag_pipeline.rag_pipeline_task_proxy import RagPipelineTaskPayload, RagPipelineTaskProxy
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.redis_commands import RedisCommandEmulator

_PIPELINE_QUEUES = ("pipeline", "priority_pipeline")


def _parse_payload(raw_kwargs: object) -> RagPipelineTaskPayload:
    """Validate and narrow a published Celery task kwargs mapping into ``RagPipelineTaskPayload``."""
    assert isinstance(raw_kwargs, dict)
    file_id = raw_kwargs.get("rag_pipeline_invoke_entities_file_id")
    tenant_id = raw_kwargs.get("tenant_id")
    assert isinstance(file_id, str)
    assert isinstance(tenant_id, str)
    payload: RagPipelineTaskPayload = {
        "rag_pipeline_invoke_entities_file_id": file_id,
        "tenant_id": tenant_id,
    }
    assert raw_kwargs == payload
    return payload


def _drain(queue_name: str, celery_app: Celery) -> list[tuple[str, RagPipelineTaskPayload]]:
    """Drain ``queue_name`` into the (task name, task kwargs) pairs published so far."""
    published: list[tuple[str, RagPipelineTaskPayload]] = []
    with celery_app.connection_for_read() as connection, SimpleQueue(connection, queue_name) as messages:
        while True:
            try:
                message = messages.get(block=False)
            except Empty:
                return published
            published.append((message.headers["task"], _parse_payload(message.payload[1])))
            message.ack()


def _clear(celery_app: Celery) -> None:
    """Drop every message left in the pipeline queues by a previous test."""
    for queue_name in _PIPELINE_QUEUES:
        _drain(queue_name, celery_app)


@pytest.fixture
def celery_app() -> Iterator[Celery]:
    """Expose a real celery application whose in-memory broker records publications."""
    celery_app = Celery(f"rag-pipeline-{uuid4()}", broker="memory://", set_as_current=False)
    celery_app.conf.update(task_default_queue="priority_pipeline", task_ignore_result=True, task_publish_retry=False)
    _clear(celery_app)
    try:
        yield celery_app
    finally:
        _clear(celery_app)
        celery_app.close()


@pytest.fixture
def tenant_queue(redis_transport: tuple[RedisClientWrapper, MagicMock]) -> TenantIsolatedTaskQueue:
    """Expose the real tenant queue whose Redis list is served from memory."""
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()
    return TenantIsolatedTaskQueue("tenant-1", "pipeline", redis_client=redis)


class TestRagPipelineTaskProxyCases:
    @staticmethod
    @pytest.fixture
    def proxy(tenant_queue: TenantIsolatedTaskQueue) -> RagPipelineTaskProxy:
        """Create a RagPipelineTaskProxy over the in-memory tenant queue."""
        entity = Mock()
        entity.model_dump.return_value = {"doc": "data"}
        return RagPipelineTaskProxy(
            dataset_tenant_id="tenant-1",
            user_id="user-1",
            rag_pipeline_invoke_entities=[entity],
            task_queue=tenant_queue,
        )

    # --- delay ---

    @staticmethod
    def test_delay_with_empty_entities_logs_warning_and_returns(
        mocker: MockerFixture, tenant_queue: TenantIsolatedTaskQueue
    ) -> None:
        proxy = RagPipelineTaskProxy(
            dataset_tenant_id="tenant-1",
            user_id="user-1",
            rag_pipeline_invoke_entities=[],
            task_queue=tenant_queue,
        )
        dispatch_mock = mocker.patch.object(proxy, "_dispatch")

        proxy.delay()

        dispatch_mock.assert_not_called()

    @staticmethod
    def test_delay_with_entities_calls_dispatch(mocker: MockerFixture, proxy: RagPipelineTaskProxy) -> None:
        dispatch_mock = mocker.patch.object(proxy, "_dispatch")

        proxy.delay()

        dispatch_mock.assert_called_once()

    # --- _dispatch ---

    @staticmethod
    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    def test_dispatch_billing_sandbox_uses_default_tenant_queue(
        mocker: MockerFixture, proxy: RagPipelineTaskProxy
    ) -> None:
        upload_mock = mocker.patch.object(proxy, "_upload_invoke_entities", return_value="file-1")
        send_mock = mocker.patch.object(proxy, "_send_to_default_tenant_queue")

        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan",
            return_value=CloudPlan.SANDBOX,
        )

        proxy._dispatch()

        upload_mock.assert_called_once()
        send_mock.assert_called_once_with("file-1")

    @staticmethod
    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    def test_dispatch_billing_non_sandbox_uses_priority_tenant_queue(
        mocker: MockerFixture, proxy: RagPipelineTaskProxy
    ) -> None:
        upload_mock = mocker.patch.object(proxy, "_upload_invoke_entities", return_value="file-1")
        send_mock = mocker.patch.object(proxy, "_send_to_priority_tenant_queue")

        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan",
            return_value=CloudPlan.PROFESSIONAL,
        )

        proxy._dispatch()

        upload_mock.assert_called_once()
        send_mock.assert_called_once_with("file-1")

    @staticmethod
    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    def test_dispatch_no_billing_uses_priority_direct_queue(mocker: MockerFixture, proxy: RagPipelineTaskProxy) -> None:
        upload_mock = mocker.patch.object(proxy, "_upload_invoke_entities", return_value="file-1")
        send_mock = mocker.patch.object(proxy, "_send_to_priority_direct_queue")

        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan", return_value=None
        )

        proxy._dispatch()

        upload_mock.assert_called_once()
        send_mock.assert_called_once_with("file-1")

    @staticmethod
    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    def test_dispatch_raises_on_empty_upload_file_id(mocker: MockerFixture, proxy: RagPipelineTaskProxy) -> None:
        mocker.patch.object(proxy, "_upload_invoke_entities", return_value="")

        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan", return_value=None
        )

        with pytest.raises(ValueError, match="upload_file_id is empty"):
            proxy._dispatch()

    # --- _send_to_direct_queue ---

    @staticmethod
    def test_send_to_direct_queue_publishes_task(proxy: RagPipelineTaskProxy, celery_app: Celery) -> None:
        task_func = celery_app.signature(
            "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task",
            queue="priority_pipeline",
        )

        proxy._send_to_direct_queue("file-1", task_func)

        assert _drain("priority_pipeline", celery_app) == [
            (
                "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task",
                {"rag_pipeline_invoke_entities_file_id": "file-1", "tenant_id": "tenant-1"},
            )
        ]

    # --- _send_to_tenant_queue ---

    @staticmethod
    def test_send_to_tenant_queue_defers_file_when_task_key_exists(
        proxy: RagPipelineTaskProxy, tenant_queue: TenantIsolatedTaskQueue, celery_app: Celery
    ) -> None:
        tenant_queue.set_task_waiting_time()
        task_func = celery_app.signature(
            "tasks.rag_pipeline.rag_pipeline_run_task.rag_pipeline_run_task", queue="pipeline"
        )

        proxy._send_to_tenant_queue("file-1", task_func)

        assert list(tenant_queue.pull_tasks()) == ["file-1"]
        assert _drain("pipeline", celery_app) == []

    @staticmethod
    def test_send_to_tenant_queue_starts_task_when_no_task_key(
        proxy: RagPipelineTaskProxy, tenant_queue: TenantIsolatedTaskQueue, celery_app: Celery
    ) -> None:
        task_func = celery_app.signature(
            "tasks.rag_pipeline.rag_pipeline_run_task.rag_pipeline_run_task", queue="pipeline"
        )

        proxy._send_to_tenant_queue("file-1", task_func)

        assert tenant_queue.get_task_key()
        assert list(tenant_queue.pull_tasks()) == []
        assert _drain("pipeline", celery_app) == [
            (
                "tasks.rag_pipeline.rag_pipeline_run_task.rag_pipeline_run_task",
                {"rag_pipeline_invoke_entities_file_id": "file-1", "tenant_id": "tenant-1"},
            )
        ]

    # --- delay (public dispatch) ---

    @staticmethod
    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    def test_delay_publishes_default_tenant_task_created_by_proxy(
        mocker: MockerFixture, tenant_queue: TenantIsolatedTaskQueue, celery_app: Celery
    ) -> None:
        proxy = RagPipelineTaskProxy(
            dataset_tenant_id="tenant-1",
            user_id="user-1",
            rag_pipeline_invoke_entities=[
                RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(
                    user_id="user-1", tenant_id="tenant-1"
                )
            ],
            celery_app=celery_app,
            task_queue=tenant_queue,
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan",
            return_value=CloudPlan.SANDBOX,
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FileService.upload_text",
            return_value=RagPipelineTaskProxyTestDataFactory.create_upload_file("file-1"),
        )

        proxy.delay()

        assert _drain("pipeline", celery_app) == [
            (
                "tasks.rag_pipeline.rag_pipeline_run_task.rag_pipeline_run_task",
                {"rag_pipeline_invoke_entities_file_id": "file-1", "tenant_id": "tenant-1"},
            )
        ]
        assert _drain("priority_pipeline", celery_app) == []
        assert tenant_queue.get_task_key()

    @staticmethod
    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    def test_delay_publishes_priority_direct_task_created_by_proxy(
        mocker: MockerFixture, tenant_queue: TenantIsolatedTaskQueue, celery_app: Celery
    ) -> None:
        proxy = RagPipelineTaskProxy(
            dataset_tenant_id="tenant-1",
            user_id="user-1",
            rag_pipeline_invoke_entities=[
                RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(
                    user_id="user-1", tenant_id="tenant-1"
                )
            ],
            celery_app=celery_app,
            task_queue=tenant_queue,
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FileService.upload_text",
            return_value=RagPipelineTaskProxyTestDataFactory.create_upload_file("file-1"),
        )

        proxy.delay()

        assert _drain("priority_pipeline", celery_app) == [
            (
                "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task",
                {"rag_pipeline_invoke_entities_file_id": "file-1", "tenant_id": "tenant-1"},
            )
        ]
        assert _drain("pipeline", celery_app) == []
        assert list(tenant_queue.pull_tasks()) == []

    # --- _upload_invoke_entities ---

    @staticmethod
    def test_upload_invoke_entities_returns_file_id(
        mocker: MockerFixture, proxy: RagPipelineTaskProxy, sqlite_session: Session
    ) -> None:
        storage = mocker.patch("services.file_service.storage")
        result = proxy._upload_invoke_entities()

        upload_file = sqlite_session.get(UploadFile, result)
        assert upload_file is not None
        assert upload_file.tenant_id == "tenant-1"
        assert upload_file.created_by == "user-1"
        assert upload_file.name == "rag_pipeline_invoke_entities.json"
        assert upload_file.used is True
        storage.save.assert_called_once_with(upload_file.key, b'[{"doc": "data"}]')


class RagPipelineTaskProxyTestDataFactory:
    """Factory class for creating test data and mock objects for RagPipelineTaskProxy tests."""

    @staticmethod
    def create_mock_features(plan: CloudPlan | str | None = CloudPlan.SANDBOX) -> Mock:
        """Create mock features with billing configuration."""
        features = Mock()
        features.billing = Mock()
        features.billing.subscription = Mock()
        features.billing.subscription.plan = plan
        return features

    @staticmethod
    def create_rag_pipeline_invoke_entity(
        pipeline_id: str = "pipeline-123",
        user_id: str = "user-456",
        tenant_id: str = "tenant-789",
        workflow_id: str = "workflow-101",
        streaming: bool = True,
        workflow_execution_id: str | None = None,
        workflow_thread_pool_id: str | None = None,
    ) -> RagPipelineInvokeEntity:
        """Create RagPipelineInvokeEntity instance for testing."""
        return RagPipelineInvokeEntity(
            pipeline_id=pipeline_id,
            application_generate_entity={"key": "value"},
            user_id=user_id,
            tenant_id=tenant_id,
            workflow_id=workflow_id,
            streaming=streaming,
            workflow_execution_id=workflow_execution_id,
            workflow_thread_pool_id=workflow_thread_pool_id,
        )

    @staticmethod
    def create_rag_pipeline_task_proxy(
        dataset_tenant_id: str = "tenant-123",
        user_id: str = "user-456",
        rag_pipeline_invoke_entities: list[RagPipelineInvokeEntity] | None = None,
        celery_app: Celery | None = None,
    ) -> RagPipelineTaskProxy:
        """Create RagPipelineTaskProxy instance for testing."""
        if rag_pipeline_invoke_entities is None:
            rag_pipeline_invoke_entities = [RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity()]
        return RagPipelineTaskProxy(dataset_tenant_id, user_id, rag_pipeline_invoke_entities, celery_app=celery_app)

    @staticmethod
    def create_upload_file(file_id: str = "file-123") -> UploadFile:
        """Create a transient upload file returned by the mocked storage service."""
        upload_file = UploadFile(
            tenant_id="tenant-123",
            storage_type=StorageType.LOCAL,
            key="rag-pipeline.json",
            name="rag-pipeline.json",
            size=1,
            extension="json",
            mime_type="application/json",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="user-456",
            created_at=datetime(2025, 1, 1),
            used=True,
        )
        upload_file.id = file_id
        return upload_file


class TestRagPipelineTaskProxyCasesServices:
    class TestRagPipelineTaskProxy:
        """Test cases for RagPipelineTaskProxy class."""

        def test_initialization(self) -> None:
            """Test RagPipelineTaskProxy initialization."""
            # Arrange
            dataset_tenant_id = "tenant-123"
            user_id = "user-456"
            rag_pipeline_invoke_entities = [RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity()]

            # Act
            proxy = RagPipelineTaskProxy(dataset_tenant_id, user_id, rag_pipeline_invoke_entities)

            # Assert
            assert proxy._dataset_tenant_id == dataset_tenant_id
            assert proxy._user_id == user_id
            assert proxy._rag_pipeline_invoke_entities == rag_pipeline_invoke_entities
            assert isinstance(proxy._tenant_isolated_task_queue, TenantIsolatedTaskQueue)
            assert proxy._tenant_isolated_task_queue._tenant_id == dataset_tenant_id
            assert proxy._tenant_isolated_task_queue._unique_key == "pipeline"

        def test_initialization_with_empty_entities(self) -> None:
            """Test initialization with empty rag_pipeline_invoke_entities."""
            # Arrange
            dataset_tenant_id = "tenant-123"
            user_id = "user-456"
            rag_pipeline_invoke_entities = []

            # Act
            proxy = RagPipelineTaskProxy(dataset_tenant_id, user_id, rag_pipeline_invoke_entities)

            # Assert
            assert proxy._dataset_tenant_id == dataset_tenant_id
            assert proxy._user_id == user_id
            assert proxy._rag_pipeline_invoke_entities == []

        def test_initialization_with_multiple_entities(self) -> None:
            """Test initialization with multiple rag_pipeline_invoke_entities."""
            # Arrange
            dataset_tenant_id = "tenant-123"
            user_id = "user-456"
            rag_pipeline_invoke_entities = [
                RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(pipeline_id="pipeline-1"),
                RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(pipeline_id="pipeline-2"),
                RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(pipeline_id="pipeline-3"),
            ]

            # Act
            proxy = RagPipelineTaskProxy(dataset_tenant_id, user_id, rag_pipeline_invoke_entities)

            # Assert
            assert len(proxy._rag_pipeline_invoke_entities) == 3
            assert proxy._rag_pipeline_invoke_entities[0].pipeline_id == "pipeline-1"
            assert proxy._rag_pipeline_invoke_entities[1].pipeline_id == "pipeline-2"
            assert proxy._rag_pipeline_invoke_entities[2].pipeline_id == "pipeline-3"

        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService")
        def test_features_property(self, mock_feature_service: MagicMock) -> None:
            """Test cached_property features."""
            mock_features = RagPipelineTaskProxyTestDataFactory.create_mock_features()
            mock_feature_service.get_features.return_value = mock_features
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            features1 = proxy.features
            features2 = proxy.features  # Second call should use cached property
            assert features1 == mock_features
            assert features2 == mock_features
            assert features1 is features2  # Should be the same instance due to caching
            mock_feature_service.get_features.assert_called_once_with("tenant-123", exclude_vector_space=True)

        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_upload_invoke_entities(self, mock_db: MagicMock, mock_file_service_class: MagicMock) -> None:
            """Test _upload_invoke_entities method."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-123")
            mock_file_service.upload_text.return_value = upload_file

            # Act
            result = proxy._upload_invoke_entities()

            # Assert
            assert result == "file-123"
            mock_file_service_class.assert_called_once_with(mock_db.return_value)

            # Verify upload_text was called with correct parameters
            mock_file_service.upload_text.assert_called_once()
            call_args = mock_file_service.upload_text.call_args
            json_text, name, user_id, tenant_id = call_args[0]

            assert name == "rag_pipeline_invoke_entities.json"
            assert user_id == "user-456"
            assert tenant_id == "tenant-123"

            # Verify JSON content
            parsed_json = json.loads(json_text)
            assert len(parsed_json) == 1
            assert parsed_json[0]["pipeline_id"] == "pipeline-123"

        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_upload_invoke_entities_with_multiple_entities(
            self, mock_db: MagicMock, mock_file_service_class: MagicMock
        ) -> None:
            """Test _upload_invoke_entities method with multiple entities."""
            # Arrange
            entities = [
                RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(pipeline_id="pipeline-1"),
                RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(pipeline_id="pipeline-2"),
            ]
            proxy = RagPipelineTaskProxy("tenant-123", "user-456", entities)
            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-456")
            mock_file_service.upload_text.return_value = upload_file

            # Act
            result = proxy._upload_invoke_entities()

            # Assert
            assert result == "file-456"

            # Verify JSON content contains both entities
            call_args = mock_file_service.upload_text.call_args
            json_text = call_args[0][0]
            parsed_json = json.loads(json_text)
            assert len(parsed_json) == 2
            assert parsed_json[0]["pipeline_id"] == "pipeline-1"
            assert parsed_json[1]["pipeline_id"] == "pipeline-2"

        def test_send_to_direct_queue(self, tenant_queue_commands: MagicMock) -> None:
            """Test _send_to_direct_queue method."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            upload_file_id = "file-123"
            mock_task = Mock()

            # Act
            proxy._send_to_direct_queue(upload_file_id, mock_task)

            # If sent to direct queue, tenant_isolated_task_queue should not be called
            assert all(entry.args[0] != "LPUSH" for entry in tenant_queue_commands.call_args_list)

            # Celery should be called directly
            mock_task.delay.assert_called_once_with(
                rag_pipeline_invoke_entities_file_id=upload_file_id, tenant_id="tenant-123"
            )

        def test_send_to_tenant_queue_with_existing_task_key(self, tenant_queue_commands: MagicMock) -> None:
            """Test _send_to_tenant_queue when task key exists."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            tenant_queue_commands.return_value = "task_key"
            upload_file_id = "file-123"
            mock_task = Mock()

            # Act
            proxy._send_to_tenant_queue(upload_file_id, mock_task)

            # If task key exists, should push tasks to the queue
            tenant_queue_commands.assert_any_call("LPUSH", "tenant_self_pipeline_task_queue:tenant-123", upload_file_id)
            # Celery should not be called directly
            mock_task.delay.assert_not_called()

        def test_send_to_tenant_queue_without_task_key(self, tenant_queue_commands: MagicMock) -> None:
            """Test _send_to_tenant_queue when no task key exists."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            tenant_queue_commands.return_value = None
            upload_file_id = "file-123"
            mock_task = Mock()

            # Act
            proxy._send_to_tenant_queue(upload_file_id, mock_task)

            # If no task key, should set task waiting time key first
            tenant_queue_commands.assert_has_calls(
                [
                    call("GET", "tenant_pipeline_task:tenant-123", keys=["tenant_pipeline_task:tenant-123"]),
                    call("SETEX", "tenant_pipeline_task:tenant-123", 3600, 1),
                ]
            )
            mock_task.delay.assert_called_once_with(
                rag_pipeline_invoke_entities_file_id=upload_file_id, tenant_id="tenant-123"
            )

            # The first task should be sent to celery directly, so push tasks should not be called
            assert all(entry.args[0] != "LPUSH" for entry in tenant_queue_commands.call_args_list)

        def test_send_to_default_tenant_queue(self, tenant_queue_commands: MagicMock) -> None:
            """Test _send_to_default_tenant_queue method."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            tenant_queue_commands.return_value = "task_key"
            upload_file_id = "file-123"

            # Act
            sent = proxy._send_to_default_tenant_queue(upload_file_id)

            # Assert: the returned signature and the entry persisted in the tenant queue
            assert sent.task == "tasks.rag_pipeline.rag_pipeline_run_task.rag_pipeline_run_task"
            assert sent.options["queue"] == "pipeline"
            tenant_queue_commands.assert_any_call("LPUSH", "tenant_self_pipeline_task_queue:tenant-123", upload_file_id)

        def test_send_to_priority_tenant_queue(self, tenant_queue_commands: MagicMock) -> None:
            """Test _send_to_priority_tenant_queue method."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            tenant_queue_commands.return_value = "task_key"
            upload_file_id = "file-123"

            # Act
            sent = proxy._send_to_priority_tenant_queue(upload_file_id)

            # Assert: the returned signature and the entry persisted in the tenant queue
            assert sent.task == "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task"
            assert sent.options["queue"] == "priority_pipeline"
            tenant_queue_commands.assert_any_call("LPUSH", "tenant_self_pipeline_task_queue:tenant-123", upload_file_id)

        def test_send_to_priority_direct_queue(self, celery_app: Celery) -> None:
            """Test _send_to_priority_direct_queue method."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy(celery_app=celery_app)
            upload_file_id = "file-123"

            # Act
            sent = proxy._send_to_priority_direct_queue(upload_file_id)

            # Assert
            assert sent.task == "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task"
            assert sent.options["queue"] == "priority_pipeline"
            assert _drain("priority_pipeline", celery_app) == [
                (
                    "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task",
                    {"rag_pipeline_invoke_entities_file_id": upload_file_id, "tenant_id": "tenant-123"},
                )
            ]

        @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_dispatch_with_cloud_sandbox_plan(
            self,
            mock_db: MagicMock,
            mock_file_service_class: MagicMock,
            mock_feature_service: MagicMock,
            tenant_queue_commands: MagicMock,
        ) -> None:
            """Test _dispatch method in Cloud with Sandbox plan."""
            # Arrange
            mock_feature_service.get_workspace_plan.return_value = CloudPlan.SANDBOX
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            tenant_queue_commands.return_value = "task_key"

            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            mock_upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-123")
            mock_file_service.upload_text.return_value = mock_upload_file

            # Act
            proxy._dispatch()

            # The uploaded file is persisted into the tenant-isolated queue; the
            # plan -> signature mapping itself is covered by the wrapper tests above.
            tenant_queue_commands.assert_any_call("LPUSH", "tenant_self_pipeline_task_queue:tenant-123", "file-123")

        @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_dispatch_with_cloud_paid_plan(
            self,
            mock_db: MagicMock,
            mock_file_service_class: MagicMock,
            mock_feature_service: MagicMock,
            tenant_queue_commands: MagicMock,
        ) -> None:
            """Test _dispatch method in Cloud with a paid plan."""
            # Arrange
            mock_feature_service.get_workspace_plan.return_value = CloudPlan.TEAM
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()
            tenant_queue_commands.return_value = "task_key"

            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            mock_upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-123")
            mock_file_service.upload_text.return_value = mock_upload_file

            # Act
            proxy._dispatch()

            # The uploaded file is persisted into the tenant-isolated queue; the
            # plan -> signature mapping itself is covered by the wrapper tests above.
            tenant_queue_commands.assert_any_call("LPUSH", "tenant_self_pipeline_task_queue:tenant-123", "file-123")

        @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_dispatch_outside_cloud(
            self,
            mock_db: MagicMock,
            mock_file_service_class: MagicMock,
            mock_feature_service: MagicMock,
            celery_app: Celery,
        ) -> None:
            """Test _dispatch method outside Cloud."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy(celery_app=celery_app)

            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            mock_upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-123")
            mock_file_service.upload_text.return_value = mock_upload_file

            # Act
            proxy._dispatch()

            # If billing is disabled, for example: self-hosted or enterprise, should send to priority direct queue
            assert _drain("priority_pipeline", celery_app) == [
                (
                    "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task",
                    {"rag_pipeline_invoke_entities_file_id": "file-123", "tenant_id": "tenant-123"},
                )
            ]

        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_dispatch_with_empty_upload_file_id(
            self, mock_db: MagicMock, mock_file_service_class: MagicMock
        ) -> None:
            """Test _dispatch method when upload_file_id is empty."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy()

            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("")
            mock_file_service.upload_text.return_value = upload_file

            # Act & Assert
            with pytest.raises(ValueError, match="upload_file_id is empty"):
                proxy._dispatch()

        @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_dispatch_edge_case_empty_plan(
            self,
            mock_db: MagicMock,
            mock_file_service_class: MagicMock,
            mock_feature_service: MagicMock,
            celery_app: Celery,
            tenant_queue_commands: MagicMock,
        ) -> None:
            """Test _dispatch method with empty plan string."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy(celery_app=celery_app)
            mock_feature_service.get_workspace_plan.return_value = ""
            tenant_queue_commands.return_value = None

            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            mock_upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-123")
            mock_file_service.upload_text.return_value = mock_upload_file

            # Act
            proxy._dispatch()

            # Assert
            tenant_queue_commands.assert_any_call("SETEX", "tenant_pipeline_task:tenant-123", 3600, 1)
            assert _drain("priority_pipeline", celery_app) == [
                (
                    "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task",
                    {"rag_pipeline_invoke_entities_file_id": "file-123", "tenant_id": "tenant-123"},
                )
            ]

        @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_dispatch_edge_case_none_plan(
            self,
            mock_db: MagicMock,
            mock_file_service_class: MagicMock,
            mock_feature_service: MagicMock,
            celery_app: Celery,
            tenant_queue_commands: MagicMock,
        ) -> None:
            """Test _dispatch method with None plan."""
            # Arrange
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy(celery_app=celery_app)
            tenant_queue_commands.return_value = None
            mock_feature_service.get_workspace_plan.return_value = None

            mock_file_service = Mock()
            mock_file_service_class.return_value = mock_file_service
            mock_upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-123")
            mock_file_service.upload_text.return_value = mock_upload_file

            # Act
            proxy._dispatch()

            # Assert
            tenant_queue_commands.assert_any_call("SETEX", "tenant_pipeline_task:tenant-123", 3600, 1)
            assert _drain("priority_pipeline", celery_app) == [
                (
                    "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task",
                    {"rag_pipeline_invoke_entities_file_id": "file-123", "tenant_id": "tenant-123"},
                )
            ]

        @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.FileService")
        @patch("services.rag_pipeline.rag_pipeline_task_proxy.session_factory.get_session_maker")
        def test_delay_publishes_uploaded_file_to_cloud_sandbox_queue(
            self,
            mock_db: MagicMock,
            mock_file_service_class: MagicMock,
            mock_feature_service: MagicMock,
            celery_app: Celery,
            tenant_queue_commands: MagicMock,
        ) -> None:
            mock_feature_service.get_workspace_plan.return_value = CloudPlan.SANDBOX
            tenant_queue_commands.return_value = None
            proxy = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_task_proxy(celery_app=celery_app)
            upload_file = RagPipelineTaskProxyTestDataFactory.create_upload_file("file-123")
            mock_file_service_class.return_value.upload_text.return_value = upload_file

            proxy.delay()

            assert _drain("pipeline", celery_app) == [
                (
                    "tasks.rag_pipeline.rag_pipeline_run_task.rag_pipeline_run_task",
                    {"rag_pipeline_invoke_entities_file_id": upload_file.id, "tenant_id": "tenant-123"},
                )
            ]
            assert _drain("priority_pipeline", celery_app) == []

        def test_delay_method_with_empty_entities(self, caplog: pytest.LogCaptureFixture) -> None:
            """Test delay method with empty rag_pipeline_invoke_entities."""
            # Arrange
            proxy = RagPipelineTaskProxy("tenant-123", "user-456", [])

            # Act
            with caplog.at_level(logging.WARNING, logger="services.rag_pipeline.rag_pipeline_task_proxy"):
                proxy.delay()

            # Assert
            assert "Received empty rag pipeline invoke entities, no tasks delivered: tenant-123 user-456" in caplog.text
