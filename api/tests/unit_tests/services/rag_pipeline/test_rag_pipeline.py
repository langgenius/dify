import json
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Never, Self
from unittest import mock
from unittest.mock import create_autospec

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.datasource.entities.datasource_entities import (
    OnlineDriveBrowseFilesResponse,
    OnlineDriveFileBucket,
    WebsiteCrawlMessage,
    WebSiteInfo,
    WebSiteInfoDetail,
)
from core.rag.index_processor.constant.index_type import IndexStructureType
from extensions.application_services.rag_pipeline import build_pipeline_node_engine, build_rag_pipeline_service
from models import Account, Tenant
from models.dataset import (
    Dataset,
    Document,
    DocumentPipelineExecutionLog,
    Pipeline,
)
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus
from models.workflow import Workflow
from models.workflow import WorkflowType as ModelWorkflowType
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from services.file_service import FileService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.rag_pipeline.adapters.node_engine import PipelineNodeEngine
from services.rag_pipeline.rag_pipeline import RagPipelineService, stream_datasource_node


@dataclass
class RagPipelineServiceTestContext:
    service: RagPipelineService
    session: Session


@dataclass
class NodeEngineContext:
    service: PipelineNodeEngine
    session: Session


@pytest.fixture
def node_engine(sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]) -> NodeEngineContext:
    node = build_pipeline_node_engine(
        sqlite_session_factory,
        create_autospec(FileService, instance=True),
        create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True),
        create_autospec(KnowledgeRetriever, instance=True),
        sqlite_session,
    )
    return NodeEngineContext(node, sqlite_session)


def _make_account(account_id: str = "u1", tenant_id: str = "t1") -> Account:
    account = Account(name="Test User", email=f"{account_id}@example.com")
    account.id = account_id
    tenant = Tenant(name="Test Tenant")
    tenant.id = tenant_id
    account._current_tenant = tenant
    return account


def _make_pipeline(
    *,
    pipeline_id: str = "p1",
    tenant_id: str = "t1",
    workflow_id: str | None = None,
    is_published: bool = False,
) -> Pipeline:
    pipeline = Pipeline(
        tenant_id=tenant_id,
        name="Test Pipeline",
        description="test",
        workflow_id=workflow_id,
        is_published=is_published,
    )
    pipeline.id = pipeline_id
    return pipeline


def _make_workflow(
    *,
    workflow_id: str = "wf-1",
    tenant_id: str = "t1",
    app_id: str = "p1",
    graph: dict[str, object] | None = None,
    features: dict[str, object] | None = None,
    rag_pipeline_variables: list[dict[str, object]] | None = None,
    created_by: str = "u1",
    version: str = Workflow.VERSION_DRAFT,
) -> Workflow:
    workflow = Workflow(
        id=workflow_id,
        tenant_id=tenant_id,
        app_id=app_id,
        type=ModelWorkflowType.WORKFLOW,
        version=version,
        marked_name="",
        marked_comment="",
        graph=json.dumps(graph or {"nodes": []}),
        _features=json.dumps(features or {}),
        created_by=created_by,
        updated_by=None,
        _environment_variables=[],
        _conversation_variables=[],
        _rag_pipeline_variables=rag_pipeline_variables or [],
    )
    workflow.updated_at = datetime(2024, 1, 1)
    workflow.created_at = datetime(2024, 1, 1)
    return workflow


def _make_dataset(*, dataset_id: str = "d1", pipeline_id: str = "p1", tenant_id: str = "t1") -> Dataset:
    dataset = Dataset(
        id=dataset_id,
        tenant_id=tenant_id,
        name="Test Dataset",
        created_by="u1",
        pipeline_id=pipeline_id,
    )
    return dataset


def _make_document(*, document_id: str = "doc-1", dataset_id: str = "d1", tenant_id: str = "t1") -> Document:
    return Document(
        id=document_id,
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        position=1,
        data_source_type=DataSourceType.LOCAL_FILE,
        batch="batch",
        name="Document",
        created_from=DocumentCreatedFrom.API,
        created_by="u1",
        indexing_status=IndexingStatus.WAITING,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
    )


def _persist(session: Session, *entities: object) -> None:
    session.add_all(entities)
    session.commit()


class TestRagPipelineServiceCases:
    @pytest.fixture
    @staticmethod
    def pipeline_generator(mocker: MockerFixture) -> PipelineGenerator:
        return mocker.create_autospec(PipelineGenerator, instance=True, spec_set=True)

    @pytest.fixture
    @staticmethod
    def rag_pipeline_service(sqlite_session: Session) -> RagPipelineServiceTestContext:
        return RagPipelineServiceTestContext(build_rag_pipeline_service(session=sqlite_session), sqlite_session)

    @staticmethod
    def test_get_published_workflow_returns_none_when_pipeline_has_no_workflow_id(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(workflow_id=None)

        result = rag_pipeline_service.service.get_published_workflow(pipeline)

        assert result is None

    @staticmethod
    def test_is_workflow_exist_returns_true_when_draft_exists(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        _persist(rag_pipeline_service.session, _make_workflow())

        pipeline = _make_pipeline()
        assert rag_pipeline_service.service.is_workflow_exist(pipeline) is True

    @staticmethod
    def test_is_workflow_exist_returns_false_when_no_draft(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline()
        assert rag_pipeline_service.service.is_workflow_exist(pipeline) is False

    @staticmethod
    @pytest.mark.parametrize("source_node_id", ["input_check", "input-check"])
    def test_stream_datasource_node_website_crawl(mocker: MockerFixture, source_node_id: str) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        # 1. Setup workflow and node

        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "type": "datasource",
                            "plugin_id": "p-1",
                            "provider_name": "firecrawl",
                            "datasource_name": "website_crawl",
                            "datasource_parameters": {"url": {"value": f"{{{{#{source_node_id}.url#}}}}"}},
                        },
                    }
                ]
            }
        )

        # 2. Mock DatasourceManager and Runtime
        mock_runtime = mocker.Mock()
        mock_runtime.datasource_provider_type.return_value = DatasourceProviderType.WEBSITE_CRAWL

        page = WebSiteInfoDetail(title="test", source_url="https://example.com", content="article", description="")
        mock_runtime.get_website_crawl.return_value = [
            WebsiteCrawlMessage(result=WebSiteInfo(status="processing", total=10, completed=2)),
            WebsiteCrawlMessage(result=WebSiteInfo(status="completed", total=10, completed=10, web_info_list=[page])),
        ]

        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime",
            return_value=mock_runtime,
        )

        # 4. Mock Enums to avoid import issues or for consistency
        mocker.patch("services.rag_pipeline.rag_pipeline.DatasourceProviderType", DatasourceProviderType)

        # 5. Run test
        gen = stream_datasource_node(
            workflow=workflow,
            tenant_id="t1",
            node_id="node-1",
            user_inputs={"url": "https://example.com"},
            actor_id="account-1",
            datasource_type="website_crawl",
            credentials=lambda *_: {},
        )

        events = list(gen)

        # 6. Assertions
        assert len(events) == 2
        assert mock_runtime.get_website_crawl.call_args.kwargs["datasource_parameters"] == {
            "url": "https://example.com"
        }
        assert events[0]["total"] == 10
        assert events[0]["completed"] == 2
        assert events[1]["data"] == [page.model_dump()]
        assert events[1]["total"] == 10
        assert events[1]["completed"] == 10

    @staticmethod
    def test_retry_error_document_success(
        rag_pipeline_service: RagPipelineServiceTestContext, pipeline_generator: PipelineGenerator
    ) -> None:
        dataset = _make_dataset(pipeline_id="p-1", tenant_id="tenant-id")
        document = _make_document(tenant_id="tenant-id")

        document.created_from = DocumentCreatedFrom.WEB
        log = DocumentPipelineExecutionLog(
            pipeline_id="p-1",
            document_id="doc-1",
            datasource_type="online_document",
            datasource_info='{"credential_id": "notion-private"}',
            datasource_node_id="node-id",
            input_data={},
            created_by="account-id",
        )
        # Ensure it's a string if it's used as JSON later

        pipeline = Pipeline(tenant_id="tenant-id", name="Test Pipeline", workflow_id="wf-1", is_published=True)
        pipeline.id = "p-1"

        workflow = _make_workflow(version="published", workflow_id="wf-1", tenant_id="tenant-id", app_id="p-1")
        _persist(rag_pipeline_service.session, log, pipeline, workflow)

        user = _make_account(account_id="account-id", tenant_id=dataset.tenant_id)
        rag_pipeline_service.service.retry_error_document(dataset, document, user, generator=pipeline_generator)
        generate = pipeline_generator.generate
        assert isinstance(generate, mock.Mock)
        call = generate.call_args.kwargs
        assert call["credential_actor_id"] == user.id
        assert call["args"]["datasource_info_list"] == [{"credential_id": "notion-private"}]

    @staticmethod
    def test_get_draft_workflow_success(rag_pipeline_service: RagPipelineServiceTestContext) -> None:
        # 1. Setup mocks
        pipeline = _make_pipeline()

        workflow = _make_workflow()
        _persist(rag_pipeline_service.session, workflow)

        # 2. Run test
        result = rag_pipeline_service.service.get_draft_workflow(pipeline)

        # 3. Assertions
        assert result == workflow

    @staticmethod
    def test_get_published_workflow_success(rag_pipeline_service: RagPipelineServiceTestContext) -> None:
        # 1. Setup mocks
        pipeline = _make_pipeline(workflow_id="wf-pub", is_published=True)

        workflow = _make_workflow(workflow_id="wf-pub", version="published")
        _persist(rag_pipeline_service.session, workflow)

        # 2. Run test
        result = rag_pipeline_service.service.get_published_workflow(pipeline)

        # 3. Assertions
        assert result == workflow

    @staticmethod
    def test_run_draft_workflow_node_raises_when_workflow_missing(
        mocker: MockerFixture, node_engine: NodeEngineContext
    ) -> None:
        pipeline = _make_pipeline()
        account = _make_account()
        mocker.patch.object(node_engine.service, "get_draft_workflow", return_value=None)

        with pytest.raises(ValueError, match="Workflow not initialized"):
            node_engine.service.run_draft_workflow_node(pipeline, "node-1", {}, account)

    @staticmethod
    def test_stream_datasource_node_returns_error_when_workflow_missing() -> None:

        events = list(
            stream_datasource_node(
                workflow=None,
                tenant_id="t1",
                node_id="node-1",
                user_inputs={},
                actor_id="account-1",
                datasource_type="online_document",
                credentials=lambda *_: {},
            )
        )

        assert events[0]["event"] == "datasource_error"

    @staticmethod
    def test_stream_datasource_node_online_document_success(mocker: MockerFixture) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "type": "datasource",
                            "plugin_id": "pid",
                            "provider_name": "notion",
                            "datasource_name": "online_document",
                            "datasource_parameters": {"workspace_id": {"value": None}, "page_id": {"value": "fixed"}},
                        },
                    }
                ]
            }
        )

        runtime = mocker.Mock()
        runtime.runtime = SimpleNamespace(credentials=None)
        runtime.datasource_provider_type.return_value = DatasourceProviderType.ONLINE_DOCUMENT
        runtime.get_online_document_pages.return_value = [SimpleNamespace(result=[{"id": "pg-1"}])]
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )

        events = list(
            stream_datasource_node(
                workflow=workflow,
                tenant_id="t1",
                node_id="node-1",
                user_inputs={},
                actor_id="account-1",
                datasource_type=DatasourceProviderType.ONLINE_DOCUMENT,
                credentials=lambda *_: {},
            )
        )

        assert events[0]["event"] == "datasource_processing"
        assert events[1]["event"] == "datasource_completed"

    @staticmethod
    def test_stream_datasource_node_online_drive_success(mocker: MockerFixture) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "type": "datasource",
                            "plugin_id": "pid",
                            "provider_name": "drive",
                            "credential_id": "saved-choice",
                            "datasource_name": "online_drive",
                            "datasource_parameters": {
                                "bucket": {"type": "variable", "value": ["rag", "shared", "selected_bucket"]},
                                "next_page_parameters": {"value": []},
                                "prefix": {"value": "root"},
                            },
                        },
                    }
                ]
            }
        )

        runtime = mocker.Mock()
        runtime.runtime = SimpleNamespace(credentials=None)
        runtime.datasource_provider_type.return_value = DatasourceProviderType.ONLINE_DRIVE
        runtime.online_drive_browse_files.return_value = [SimpleNamespace(result=[{"name": "f1"}])]
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )

        def credentials(provider: str, plugin: str, saved: str | None) -> dict[str, str]:
            assert (provider, plugin, saved) == ("drive", "pid", "saved-choice")
            return {"key": "bound"}

        events = list(
            stream_datasource_node(
                workflow=workflow,
                tenant_id="t1",
                node_id="node-1",
                user_inputs={
                    "selected_bucket": "bucket-1",
                    "prefix": "root/folder",
                    "next_page_parameters": {"cursor": "next"},
                },
                actor_id="account-1",
                datasource_type=DatasourceProviderType.ONLINE_DRIVE,
                credentials=credentials,
            )
        )

        request = runtime.online_drive_browse_files.call_args.kwargs["request"]
        assert runtime.runtime.credentials == {"key": "bound"}
        assert request.bucket == "bucket-1"
        assert request.prefix == "root/folder"
        assert request.next_page_parameters == {"cursor": "next"}
        assert events[0]["event"] == "datasource_processing"
        assert events[1]["event"] == "datasource_completed"

    @staticmethod
    def test_set_datasource_variables_raises_when_node_id_missing(
        mocker: MockerFixture, node_engine: NodeEngineContext
    ) -> None:
        pipeline = _make_pipeline()
        workflow = _make_workflow()
        mocker.patch.object(node_engine.service, "get_draft_workflow", return_value=workflow)

        with pytest.raises(ValueError, match="Node id is required"):
            node_engine.service.set_datasource_variables(pipeline, {"start_node_id": ""}, _make_account())

    @staticmethod
    def test_stream_datasource_node_returns_error_when_node_missing() -> None:
        workflow = _make_workflow(graph={"nodes": []})

        events = list(
            stream_datasource_node(
                workflow=workflow,
                tenant_id="t1",
                node_id="missing-node",
                user_inputs={},
                actor_id="account-1",
                datasource_type="online_document",
                credentials=lambda *_: {},
            )
        )

        assert len(events) == 1
        assert "Datasource node data not found" in events[0]["error"]

    @staticmethod
    def test_stream_datasource_node_online_document_exception(mocker: MockerFixture) -> None:
        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "plugin_id": "plugin-1",
                            "provider_name": "provider-1",
                            "datasource_name": "doc",
                            "datasource_parameters": {},
                        },
                    }
                ]
            }
        )

        runtime = mocker.Mock()

        class _FailingIterator:
            def __iter__(self) -> Self:
                return self

            def __next__(self) -> Never:
                raise RuntimeError("doc failed")

        runtime.get_online_document_pages.return_value = _FailingIterator()
        runtime.datasource_provider_type.return_value = "online_document"

        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )

        events = list(
            stream_datasource_node(
                workflow=workflow,
                tenant_id="t1",
                node_id="node-1",
                user_inputs={},
                actor_id="account-1",
                datasource_type="online_document",
                credentials=lambda *_: {},
            )
        )

        assert len(events) == 2
        assert events[0]["event"] == "datasource_processing"
        assert "doc failed" in events[1]["error"]

    @staticmethod
    def test_retry_error_document_raises_when_execution_log_not_found(
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator: PipelineGenerator,
    ) -> None:
        with pytest.raises(ValueError, match="Document pipeline execution log not found"):
            rag_pipeline_service.service.retry_error_document(
                _make_dataset(), _make_document(), _make_account(), generator=pipeline_generator
            )

    @staticmethod
    def test_stream_datasource_node_handles_variable_parameter_types(mocker: MockerFixture) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "plugin_id": "p",
                            "provider_name": "provider",
                            "datasource_name": "crawl",
                            "datasource_parameters": {
                                "a": {"value": None},
                                "b": {"value": "literal"},
                                "c": {"value": ["input", "k"]},
                            },
                        },
                    }
                ]
            }
        )
        runtime = mocker.Mock()

        runtime.get_website_crawl.return_value = [
            WebsiteCrawlMessage(result=WebSiteInfo(status="completed", total=1, completed=1, web_info_list=[]))
        ]
        runtime.datasource_provider_type.return_value = DatasourceProviderType.WEBSITE_CRAWL
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )

        events = list(
            stream_datasource_node(
                workflow=workflow,
                tenant_id="t1",
                node_id="node-1",
                user_inputs={"k": "mapped"},
                actor_id="account-1",
                datasource_type="website_crawl",
                credentials=lambda *_: {},
            )
        )

        assert events
        assert events[0]["data"] == []

    @staticmethod
    def test_stream_datasource_node_online_drive_branch(mocker: MockerFixture) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "plugin_id": "p",
                            "provider_name": "provider",
                            "datasource_name": "drive",
                            "datasource_parameters": {},
                        },
                    }
                ]
            }
        )
        runtime = mocker.Mock()

        bucket = OnlineDriveFileBucket(bucket="docs", files=[])
        runtime.online_drive_browse_files.return_value = [OnlineDriveBrowseFilesResponse(result=[bucket])]
        runtime.datasource_provider_type.return_value = DatasourceProviderType.ONLINE_DRIVE
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )

        events = list(
            stream_datasource_node(
                workflow=workflow,
                tenant_id="t1",
                node_id="node-1",
                user_inputs={},
                actor_id="account-1",
                datasource_type="online_drive",
                credentials=lambda *_: {},
            )
        )

        assert len(events) == 2
        assert events[1]["data"] == [bucket.model_dump()]

    @staticmethod
    def test_retry_error_document_raises_when_pipeline_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator: PipelineGenerator,
    ) -> None:
        exec_log = DocumentPipelineExecutionLog(
            pipeline_id="p1",
            document_id="doc-1",
            datasource_type="local_file",
            datasource_info="{}",
            datasource_node_id="node-1",
            input_data={},
            created_by="u1",
        )
        _persist(rag_pipeline_service.session, exec_log)

        with pytest.raises(ValueError, match="Pipeline not found"):
            rag_pipeline_service.service.retry_error_document(
                _make_dataset(), _make_document(), _make_account(), generator=pipeline_generator
            )

    @staticmethod
    def test_retry_error_document_raises_when_workflow_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator: PipelineGenerator,
    ) -> None:
        exec_log = DocumentPipelineExecutionLog(
            pipeline_id="p1",
            document_id="doc-1",
            datasource_type="local_file",
            datasource_info="{}",
            datasource_node_id="node-1",
            input_data={},
            created_by="u1",
        )
        pipeline = _make_pipeline(workflow_id="wf-1")
        _persist(rag_pipeline_service.session, exec_log, pipeline)

        with pytest.raises(ValueError, match="Workflow not found"):
            rag_pipeline_service.service.retry_error_document(
                _make_dataset(), _make_document(), _make_account(), generator=pipeline_generator
            )

    @staticmethod
    def test_set_datasource_variables_raises_when_workflow_missing(
        mocker: MockerFixture, node_engine: NodeEngineContext
    ) -> None:
        mocker.patch.object(node_engine.service, "get_draft_workflow", return_value=None)

        with pytest.raises(ValueError, match="Workflow not initialized"):
            node_engine.service.set_datasource_variables(
                _make_pipeline(),
                {"start_node_id": "n1"},
                _make_account(),
            )

    @staticmethod
    def test_get_pipeline_by_id_uses_provided_session(sqlite_session: Session) -> None:
        pipeline = _make_pipeline()
        sqlite_session.add(pipeline)
        sqlite_session.flush()

        result = RagPipelineService.get_pipeline_by_id("p1", "t1", session=sqlite_session)

        assert result is pipeline
        assert RagPipelineService.get_pipeline_by_id("p1", "other-tenant", session=sqlite_session) is None
