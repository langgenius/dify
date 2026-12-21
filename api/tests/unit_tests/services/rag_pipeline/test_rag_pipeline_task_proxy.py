from collections.abc import Iterator
from datetime import datetime
from queue import Empty
from unittest.mock import MagicMock, Mock, create_autospec
from uuid import uuid4

import pytest
from celery import Celery
from celery.canvas import Signature
from kombu.message import Message
from kombu.simple import SimpleQueue
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from enums import CloudPlan, DeploymentEdition
from enums.creator import CreatorUserRole
from extensions.ext_redis import RedisClientWrapper
from models.model import UploadFile
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.file_adapters import build_file_service
from services.file_service import FileService
from services.rag_pipeline.adapters.queue import TenantIsolatedTaskQueue
from services.rag_pipeline.rag_pipeline_task_proxy import RagPipelineTaskPayload, RagPipelineTaskProxy
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.redis_commands import RedisCommandEmulator

_PIPELINE_QUEUES = ("pipeline", "priority_pipeline")


def _parse_payload(message: Message) -> RagPipelineTaskPayload:
    """Validate and narrow a published Celery task kwargs mapping into ``RagPipelineTaskPayload``."""
    raw_kwargs = message.payload[1]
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
            published.append((message.headers["task"], _parse_payload(message)))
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


@pytest.fixture
def file_service() -> MagicMock:
    return create_autospec(FileService, instance=True, spec_set=True)


@pytest.fixture
def proxy(mocker: MockerFixture, file_service: MagicMock) -> RagPipelineTaskProxy:
    """Create a proxy with its file and queue adapters supplied explicitly."""
    mocker.patch("services.rag_pipeline.rag_pipeline_task_proxy.TenantIsolatedTaskQueue")
    entity = Mock()
    entity.model_dump.return_value = {"doc": "data"}
    return RagPipelineTaskProxy(
        dataset_tenant_id="tenant-1",
        user_id="user-1",
        rag_pipeline_invoke_entities=[entity],
        files=file_service,
    )


def test_delay_with_empty_entities_logs_warning_and_returns(
    mocker: MockerFixture,
    file_service: MagicMock,
) -> None:
    mocker.patch("services.rag_pipeline.rag_pipeline_task_proxy.TenantIsolatedTaskQueue")
    proxy = RagPipelineTaskProxy(
        dataset_tenant_id="tenant-1",
        user_id="user-1",
        rag_pipeline_invoke_entities=[],
        files=file_service,
    )
    dispatch_mock = mocker.patch.object(proxy, "_dispatch")

    proxy.delay()

    dispatch_mock.assert_not_called()


def test_delay_with_entities_calls_dispatch(mocker: MockerFixture, proxy: RagPipelineTaskProxy) -> None:
    dispatch_mock = mocker.patch.object(proxy, "_dispatch")

    proxy.delay()

    dispatch_mock.assert_called_once()


def test_upload_invoke_entities_commits_file_before_dispatch(
    mocker: MockerFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """An invocation upload must be visible from a fresh worker session."""
    mocker.patch("services.rag_pipeline.rag_pipeline_task_proxy.TenantIsolatedTaskQueue")
    save = mocker.patch("services.file_adapters.storage.save", autospec=True)
    entity = Mock()
    entity.model_dump.return_value = {"doc": "data"}
    proxy = RagPipelineTaskProxy(
        dataset_tenant_id="tenant-1",
        user_id="user-1",
        rag_pipeline_invoke_entities=[entity],
        files=build_file_service(session_factory=sqlite_session_factory),
    )

    file_id = proxy._upload_invoke_entities()

    with sqlite_session_factory() as session:
        upload = session.get(UploadFile, file_id)
        assert upload is not None
        assert upload.tenant_id == "tenant-1"
        assert upload.created_by == "user-1"
        assert upload.name == "rag_pipeline_invoke_entities.json"
        assert upload.used is True
        save.assert_called_once_with(upload.key, b'[{"doc": "data"}]')


@config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
def test_dispatch_billing_sandbox_uses_default_tenant_queue(mocker: MockerFixture, proxy: RagPipelineTaskProxy) -> None:
    upload_mock = mocker.patch.object(proxy, "_upload_invoke_entities", return_value="file-1")
    send_mock = mocker.patch.object(proxy, "_send_to_default_tenant_queue")
    mocker.patch(
        "services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan",
        return_value=CloudPlan.SANDBOX,
    )

    proxy._dispatch()

    upload_mock.assert_called_once()
    send_mock.assert_called_once_with("file-1")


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


@config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
def test_dispatch_no_billing_uses_priority_direct_queue(mocker: MockerFixture, proxy: RagPipelineTaskProxy) -> None:
    upload_mock = mocker.patch.object(proxy, "_upload_invoke_entities", return_value="file-1")
    send_mock = mocker.patch.object(proxy, "_send_to_priority_direct_queue")
    mocker.patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan", return_value=None)

    proxy._dispatch()

    upload_mock.assert_called_once()
    send_mock.assert_called_once_with("file-1")


@config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
def test_dispatch_raises_on_empty_upload_file_id(mocker: MockerFixture, proxy: RagPipelineTaskProxy) -> None:
    mocker.patch.object(proxy, "_upload_invoke_entities", return_value="")
    mocker.patch("services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan", return_value=None)

    with pytest.raises(ValueError, match="upload_file_id is empty"):
        proxy._dispatch()


def test_send_to_direct_queue_calls_task_func_delay(proxy: RagPipelineTaskProxy) -> None:
    task_func = create_autospec(Signature, instance=True, spec_set=True)

    proxy._send_to_direct_queue("file-1", task_func)

    task_func.delay.assert_called_once_with(
        rag_pipeline_invoke_entities_file_id="file-1",
        tenant_id="tenant-1",
    )


def test_send_to_tenant_queue_pushes_when_task_key_exists(proxy: RagPipelineTaskProxy) -> None:
    queue = proxy._tenant_isolated_task_queue
    assert isinstance(queue, MagicMock)
    queue.get_task_key.return_value = "existing-key"
    task_func = create_autospec(Signature, instance=True, spec_set=True)

    proxy._send_to_tenant_queue("file-1", task_func)

    queue.push_tasks.assert_called_once_with(["file-1"])
    task_func.delay.assert_not_called()


def test_send_to_tenant_queue_sets_waiting_time_and_calls_delay(proxy: RagPipelineTaskProxy) -> None:
    queue = proxy._tenant_isolated_task_queue
    assert isinstance(queue, MagicMock)
    queue.get_task_key.return_value = None
    task_func = create_autospec(Signature, instance=True, spec_set=True)

    proxy._send_to_tenant_queue("file-1", task_func)

    queue.set_task_waiting_time.assert_called_once()
    task_func.delay.assert_called_once_with(
        rag_pipeline_invoke_entities_file_id="file-1",
        tenant_id="tenant-1",
    )


def test_upload_invoke_entities_returns_file_id(
    proxy: RagPipelineTaskProxy,
    file_service: MagicMock,
) -> None:
    file_service.upload_text.return_value = UploadFileRecord(
        id="uploaded-file-1",
        tenant_id="tenant-1",
        storage_type="local",
        key="rag_pipeline_invoke_entities.json",
        name="rag_pipeline_invoke_entities.json",
        size=17,
        extension="json",
        mime_type="application/json",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user-1",
        created_at=datetime(2026, 1, 1),
        hash=None,
        source_url="",
        used=True,
        used_by="user-1",
    )

    result = proxy._upload_invoke_entities()

    assert result == "uploaded-file-1"
    file_service.upload_text.assert_called_once_with(
        actor=FileUploadActor(id="user-1", creator_role=CreatorUserRole.ACCOUNT),
        tenant_id="tenant-1",
        text='[{"doc": "data"}]',
        text_name="rag_pipeline_invoke_entities.json",
    )


class RagPipelineTaskProxyTestDataFactory:
    """Factory helpers for the dependency-injected publish-level tests."""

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
    def create_upload_file_record(file_id: str = "file-1") -> UploadFileRecord:
        """Create the upload record returned by an injected file service."""
        return UploadFileRecord(
            id=file_id,
            tenant_id="tenant-1",
            storage_type="local",
            key="rag_pipeline_invoke_entities.json",
            name="rag_pipeline_invoke_entities.json",
            size=17,
            extension="json",
            mime_type="application/json",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="user-1",
            created_at=datetime(2026, 1, 1),
            hash=None,
            source_url="",
            used=True,
            used_by="user-1",
        )


class TestRagPipelineTaskProxyCases:
    """Publish-level tests over the injected celery app and the real tenant queue.

    These keep the PR dependency-injection coverage: a real Celery in-memory broker
    records publications and the tenant queue is backed by the Redis command emulator,
    complementing the mock-level module tests above.
    """

    @pytest.fixture
    @staticmethod
    def proxy(tenant_queue: TenantIsolatedTaskQueue, file_service: MagicMock) -> RagPipelineTaskProxy:
        """Create a RagPipelineTaskProxy over the in-memory tenant queue."""
        entity = RagPipelineTaskProxyTestDataFactory.create_rag_pipeline_invoke_entity(
            user_id="user-1", tenant_id="tenant-1"
        )
        return RagPipelineTaskProxy(
            dataset_tenant_id="tenant-1",
            user_id="user-1",
            rag_pipeline_invoke_entities=[entity],
            task_queue=tenant_queue,
            files=file_service,
        )

    # --- publish-level celery/redis behaviour ---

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
        mocker: MockerFixture, tenant_queue: TenantIsolatedTaskQueue, celery_app: Celery, file_service: MagicMock
    ) -> None:
        file_service.upload_text.return_value = RagPipelineTaskProxyTestDataFactory.create_upload_file_record("file-1")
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
            files=file_service,
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline_task_proxy.FeatureService.get_workspace_plan",
            return_value=CloudPlan.SANDBOX,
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
        mocker: MockerFixture, tenant_queue: TenantIsolatedTaskQueue, celery_app: Celery, file_service: MagicMock
    ) -> None:
        file_service.upload_text.return_value = RagPipelineTaskProxyTestDataFactory.create_upload_file_record("file-1")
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
            files=file_service,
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
