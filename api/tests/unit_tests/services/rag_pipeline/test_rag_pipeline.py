import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from unittest import mock
from unittest.mock import create_autospec

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.rag.index_processor.constant.index_type import IndexStructureType
from extensions.application_services.rag_pipeline import build_pipeline_node_engine, build_rag_pipeline_service
from graphon.engine_events import NodeRunFailedEvent
from graphon.enums import (
    BuiltinNodeTypes,
    ErrorStrategy,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.node_events.base import NodeRunResult
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.start.start_node import StartNode
from graphon.runtime import InitParams, RuntimeState, VariablePool
from models import Account, Tenant
from models.dataset import (
    Dataset,
    Document,
    DocumentPipelineExecutionLog,
    Pipeline,
    PipelineCustomizedTemplate,
)
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus
from models.workflow import Workflow, WorkflowNodeExecutionModel
from models.workflow import WorkflowType as ModelWorkflowType
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.knowledge.pipeline_query_repository import get_pipeline_dataset
from services.credentials.query import CredentialQuery
from services.data_source.credential_gateway import DatasourceProviderCredentialStore
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo, PipelineTemplateInfoEntity
from services.errors.file import UploadFileReferenceNotFoundError
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.file_service import FileService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.rag_pipeline import rag_pipeline as rag_pipeline_module
from services.rag_pipeline.adapters.node_engine import PipelineNodeEngine
from services.rag_pipeline.rag_pipeline import RagPipelineService
from services.workflow.persistence import WorkflowNodeExecutionRepository
from services.workflow_draft_variable_service import DraftVariableSaver
from tests.helpers.unit.credential_refresh import build_datasource_provider_service


@dataclass
class RagPipelineServiceTestContext:
    service: RagPipelineService
    session: Session
    session_maker: sessionmaker[Session]


@dataclass
class NodeEngineContext:
    service: PipelineNodeEngine
    session: Session
    session_maker: sessionmaker[Session]


@pytest.fixture
def node_engine(sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]) -> NodeEngineContext:
    node = build_pipeline_node_engine(
        sqlite_session_factory,
        create_autospec(FileService, instance=True),
        create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True),
        create_autospec(KnowledgeRetriever, instance=True),
        sqlite_session,
    )
    return NodeEngineContext(node, sqlite_session, sqlite_session_factory)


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


def _make_template_args(name: str = "New Template") -> dict[str, object]:
    return {"name": name, "description": "Desc", "icon_info": {"icon": "star"}}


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


def _make_start_node(data: StartNodeData | None = None, variable_pool: VariablePool | None = None) -> StartNode:
    return StartNode(
        node_id="node-1",
        data=data if data is not None else StartNodeData(title="Start"),
        init_params=InitParams(workflow_id="wf-1", graph_config={}, run_context={}, call_depth=0),
        runtime_state=RuntimeState(
            workflow_id="wf-1",
            variable_pool=variable_pool if variable_pool is not None else VariablePool(),
            start_at=time.perf_counter(),
        ),
    )


def _make_failed_published_node_run() -> tuple[StartNode, NodeRunFailedEvent]:
    variable_pool = VariablePool()
    for name, value in {
        "invoke_from": InvokeFrom.PUBLISHED_PIPELINE,
        "app_id": "pipeline-1",
        "dataset_id": "dataset-1",
        "document_id": "doc-1",
    }.items():
        variable_pool.add(["sys", name], value)
    node_instance = _make_start_node(variable_pool=variable_pool)
    run_result = NodeRunResult(
        status=WorkflowNodeExecutionStatus.FAILED,
        error="boom",
        error_type="runtime",
        inputs={},
        outputs={},
    )
    event = NodeRunFailedEvent(
        id="evt-1",
        start_at=time.time(),
        node_id="node-1",
        node_type="start",
        node_run_result=run_result,
        error="boom",
        route_node_id=None,
    )
    return node_instance, event


def _make_customized_template() -> PipelineCustomizedTemplate:
    return PipelineCustomizedTemplate(
        tenant_id="t1",
        name="old",
        description="old",
        chunk_structure="paragraph",
        icon={},
        position=1,
        yaml_content="",
        install_count=0,
        language="en-US",
        created_by="u1",
    )


class TestRagPipelineServiceCases:
    @staticmethod
    @pytest.fixture
    def pipeline_generator(mocker: MockerFixture):
        return mocker.create_autospec(PipelineGenerator, instance=True, spec_set=True)

    @staticmethod
    @pytest.fixture
    def rag_pipeline_service(
        mocker: MockerFixture,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> RagPipelineServiceTestContext:
        service = build_rag_pipeline_service(session=sqlite_session)
        return RagPipelineServiceTestContext(
            service=service,
            session=sqlite_session,
            session_maker=sqlite_session_factory,
        )

    @staticmethod
    def test_get_pipeline_templates_fallbacks_to_builtin_for_non_english_empty_result(
        mocker: MockerFixture, sqlite_session: Session, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(HOSTED_FETCH_PIPELINE_TEMPLATES_MODE="remote")
        session = sqlite_session

        remote_retrieval = mocker.Mock()
        remote_retrieval.get_pipeline_templates.return_value = {"pipeline_templates": []}

        factory_mock = mocker.patch("services.rag_pipeline.rag_pipeline.PipelineTemplateRetrievalFactory")
        factory_mock.get_pipeline_template_factory.return_value.return_value = remote_retrieval

        builtin_retrieval = mocker.Mock()
        builtin_retrieval.fetch_pipeline_templates_from_builtin.return_value = {
            "pipeline_templates": [{"id": "builtin-1"}]
        }
        factory_mock.get_built_in_pipeline_template_retrieval.return_value = builtin_retrieval

        result = RagPipelineService.get_pipeline_templates(type="built-in", language="ja-JP", session=session)

        assert result == {"pipeline_templates": [{"id": "builtin-1"}]}
        remote_retrieval.get_pipeline_templates.assert_called_once_with("ja-JP", None, session=session)
        builtin_retrieval.fetch_pipeline_templates_from_builtin.assert_called_once_with("en-US")

    @staticmethod
    def test_get_pipeline_templates_customized_mode_uses_customized_factory(
        mocker: MockerFixture, sqlite_session: Session
    ) -> None:
        session = sqlite_session
        retrieval = mocker.Mock()
        retrieval.get_pipeline_templates.return_value = {"pipeline_templates": [{"id": "custom-1"}]}

        factory_mock = mocker.patch("services.rag_pipeline.rag_pipeline.PipelineTemplateRetrievalFactory")
        factory_mock.get_pipeline_template_factory.return_value.return_value = retrieval

        result = RagPipelineService.get_pipeline_templates(type="customized", language="en-US", session=session)

        assert result == {"pipeline_templates": [{"id": "custom-1"}]}
        factory_mock.get_pipeline_template_factory.assert_called_with("customized")
        retrieval.get_pipeline_templates.assert_called_once_with("en-US", None, session=session)

    @staticmethod
    @pytest.mark.parametrize("template_type", ["built-in", "customized"])
    def test_get_pipeline_template_detail_uses_expected_mode(
        mocker: MockerFixture,
        template_type: str,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(HOSTED_FETCH_PIPELINE_TEMPLATES_MODE="remote")
        session = sqlite_session
        retrieval = mocker.Mock()
        retrieval.get_pipeline_template_detail.return_value = {"id": "tpl-1"}

        factory_mock = mocker.patch("services.rag_pipeline.rag_pipeline.PipelineTemplateRetrievalFactory")
        factory_mock.get_pipeline_template_factory.return_value.return_value = retrieval

        result = RagPipelineService.get_pipeline_template_detail(
            "tpl-1", "tenant-1", type=template_type, session=session
        )

        assert result == {"id": "tpl-1"}
        expected_mode = "remote" if template_type == "built-in" else "customized"
        factory_mock.get_pipeline_template_factory.assert_called_with(expected_mode)
        retrieval.get_pipeline_template_detail.assert_called_once_with("tpl-1", "tenant-1", session=session)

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
    def test_run_datasource_workflow_node_website_crawl(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        # 1. Setup workflow and node
        pipeline = _make_pipeline()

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
                            "datasource_parameters": {"url": {"value": "{{#start.url#}}"}},
                        },
                    }
                ]
            }
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        # 2. Mock DatasourceManager and Runtime
        mock_runtime = mocker.Mock()
        mock_runtime.datasource_provider_type.return_value = DatasourceProviderType.WEBSITE_CRAWL

        # Mock the generator result for website crawl
        def mock_crawl_gen(**kwargs):
            yield mocker.Mock(result=mocker.Mock(status="processing", total=10, completed=2))
            yield mocker.Mock(
                result=mocker.Mock(status="completed", total=10, completed=10, web_info_list=[{"title": "test"}])
            )

        mock_runtime.get_website_crawl.side_effect = mock_crawl_gen

        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime",
            return_value=mock_runtime,
        )

        # 3. Mock DatasourceProviderService
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value={"api_key": "sk-123"},
        )

        # 4. Mock Enums to avoid import issues or for consistency
        mocker.patch("services.rag_pipeline.rag_pipeline.DatasourceProviderType", DatasourceProviderType)

        # 5. Run test
        gen = rag_pipeline_service.service.run_datasource_workflow_node(
            pipeline=pipeline,
            node_id="node-1",
            user_inputs={"url": "https://example.com"},
            account=_make_account(),
            datasource_type="website_crawl",
            is_published=True,
            resolve_credentials=lambda *_: {},
        )

        events = list(gen)

        # 6. Assertions
        assert len(events) == 2
        assert events[0]["total"] == 10
        assert events[0]["completed"] == 2
        assert events[1]["data"] == [{"title": "test"}]
        assert events[1]["total"] == 10
        assert events[1]["completed"] == 10

    @staticmethod
    def test_handle_node_run_result_success(mocker: MockerFixture, node_engine: NodeEngineContext) -> None:
        from graphon.engine_events import NodeRunSucceededEvent
        from graphon.node_events.base import NodeRunResult

        # 1. Setup mock node and result
        node_instance = mocker.Mock()
        node_instance.workflow_id = "wf-1"
        node_instance.node_type = "start"
        node_instance.title = "Start"

        node_run_result = NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs={"q": "hi"},
            outputs={"ans": "hello"},
            metadata={WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: 10},
        )

        def mock_getter():
            event = NodeRunSucceededEvent(
                id="event-1",
                start_at=time.time(),
                node_id="node-1",
                node_type="start",
                node_run_result=node_run_result,
                route_node_id=None,
            )
            yield event

        # 2. Run test
        result = node_engine.service._handle_node_run_result(
            getter=lambda: (node_instance, mock_getter()),
            start_at=time.perf_counter(),
            tenant_id="t1",
            node_id="node-1",
        )

        # 3. Assertions
        assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
        assert result.inputs == {"q": "hi"}
        assert result.outputs == {"ans": "hello"}
        assert result.metadata == {WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: 10}

    @staticmethod
    def test_publish_customized_pipeline_template_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline(workflow_id="wf-1", is_published=True)
        workflow = _make_workflow(workflow_id="wf-1")
        session = rag_pipeline_service.session
        dataset = _make_dataset()
        dataset.chunk_structure = "paragraph"
        _persist(session, pipeline, workflow, dataset)

        # Mock RagPipelineDslService
        mock_dsl_service = mocker.Mock()
        mock_dsl_service.export_rag_pipeline_dsl.return_value = "dsl: content"
        mocker.patch.object(rag_pipeline_module, "RagPipelineDslService", return_value=mock_dsl_service)

        account = _make_account(account_id="user-123")

        rag_pipeline_service.service.publish_customized_pipeline_template(
            pipeline, dataset, _make_template_args(), account, session=session
        )

        mock_dsl_service.export_rag_pipeline_dsl.assert_called_once_with(pipeline=pipeline, include_secret=True)
        templates = session.query(PipelineCustomizedTemplate).all()
        assert len(templates) == 1
        assert templates[0].name == "New Template"

    @staticmethod
    def test_get_datasource_plugins_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        # 1. Setup mocks
        dataset = _make_dataset()

        pipeline = _make_pipeline(workflow_id="wf-1", is_published=True)

        workflow = _make_workflow(
            version="published",
            workflow_id="wf-1",
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "type": "datasource",
                            "plugin_id": "p-1",
                            "provider_name": "notion",
                            "provider_type": "online_document",
                            "title": "Notion",
                        },
                    }
                ]
            },
        )
        _persist(rag_pipeline_service.session, dataset, pipeline, workflow)

        # Mock DatasourceProviderService
        mock_provider_service = mocker.Mock()
        mock_provider_service.list_datasource_credentials.return_value = [
            {"id": "c1", "name": "Cred 1", "type": "token", "is_default": True}
        ]
        mocker.patch("services.rag_pipeline.rag_pipeline.DatasourceProviderService", return_value=mock_provider_service)

        # 2. Run test
        result = rag_pipeline_service.service.get_datasource_plugins(
            "t1",
            "d1",
            True,
            credential_query=mock.create_autospec(CredentialQuery, instance=True),
            datasource_providers=mock_provider_service,
        )

        # 3. Assertions
        assert len(result) == 1
        assert result[0]["node_id"] == "node-1"
        assert result[0]["credentials"][0]["id"] == "c1"

    @staticmethod
    def test_retry_error_document_success(
        rag_pipeline_service: RagPipelineServiceTestContext, pipeline_generator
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
        call = pipeline_generator.generate.call_args.kwargs
        assert call["credential_actor_id"] == user.id
        assert call["args"]["datasource_info_list"] == [{"credential_id": "notion-private"}]

    @staticmethod
    def test_set_datasource_variables_success(mocker: MockerFixture, node_engine: NodeEngineContext) -> None:
        from graphon.entities.workflow_node_execution import WorkflowNodeExecution
        from models.dataset import Pipeline

        # 1. Setup mocks
        pipeline = Pipeline(
            tenant_id="t1",
            name="Test Pipeline",
        )
        pipeline.id = "p-1"

        draft_wf = mocker.Mock()
        draft_wf.id = "wf-1"
        draft_wf.get_enclosing_node_type_and_id.return_value = None  # Avoid unpacking error
        mocker.patch.object(node_engine.service, "get_draft_workflow", return_value=draft_wf)

        execution = WorkflowNodeExecution(
            id="exec-1",
            node_execution_id="node-exec-1",
            workflow_id="wf-1",
            workflow_execution_id="run-1",
            index=1,
            predecessor_node_id=None,
            node_id="node-1",
            node_type=BuiltinNodeTypes.DATASOURCE,
            title="Datasource",
            process_data={},
            inputs={},
            outputs={},
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            error=None,
            elapsed_time=0,
            metadata={},
            created_at=datetime(2026, 1, 1),
            finished_at=None,
        )
        mocker.patch.object(node_engine.service, "_handle_node_run_result", return_value=execution)

        # Mock Repository
        mock_repo_instance = create_autospec(WorkflowNodeExecutionRepository, instance=True, spec_set=True)
        mocker.patch(
            "extensions.application_services.rag_pipeline.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
            return_value=mock_repo_instance,
        )
        mock_db_exec = create_autospec(WorkflowNodeExecutionModel, instance=True, spec_set=True)
        mock_db_exec.node_id = "node-1"
        mock_db_exec.node_type = "datasource"
        node_execution_reader = create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True, spec_set=True)
        node_execution_reader.get_execution_by_id.return_value = mock_db_exec
        node_engine.service._node_execution_service_repo = node_execution_reader

        # Mock DraftVariableSaver
        mock_saver_instance = create_autospec(DraftVariableSaver, instance=True, spec_set=True)
        mocker.patch("services.rag_pipeline.adapters.node_engine.DraftVariableSaver", return_value=mock_saver_instance)

        # 2. Run test
        args = {"start_node_id": "node-1"}
        user = mocker.Mock()
        user.id = "user-1"
        node_engine.service.set_datasource_variables(pipeline, args, user)

        # 3. Assertions
        mock_repo_instance.save.assert_called_once()
        mock_saver_instance.save.assert_called_once()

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
    def test_run_draft_workflow_node_seeds_llm_environment_variable(
        mocker: MockerFixture, node_engine: NodeEngineContext
    ) -> None:
        from factories import variable_factory

        pipeline = _make_pipeline()
        account = _make_account()
        llm_environment_variable = variable_factory.build_environment_variable_from_mapping(
            {
                "id": "env-1",
                "name": "for_summarize",
                "value_type": "llm",
                "value": {
                    "provider": "langgenius/openai/openai",
                    "name": "gpt-4o",
                    "mode": "chat",
                },
                "description": "Shared summarization model",
            }
        )
        draft_workflow = _make_workflow(workflow_id="wf-1")
        draft_workflow.environment_variables = [llm_environment_variable]
        mocker.patch.object(draft_workflow, "get_node_config_by_id", return_value={"id": "node-1"})
        mocker.patch.object(draft_workflow, "get_enclosing_node_type_and_id", return_value=None)
        mocker.patch.object(node_engine.service, "get_draft_workflow", return_value=draft_workflow)

        execution = SimpleNamespace(id="exec-1", node_id="node-1", node_type="llm", process_data={}, outputs={})
        handle_node_run_result = mocker.patch.object(
            node_engine.service, "_handle_node_run_result", return_value=execution
        )
        single_step_run = mocker.patch("services.rag_pipeline.adapters.node_engine.WorkflowEntry.single_step_run")

        repo = create_autospec(WorkflowNodeExecutionRepository, instance=True, spec_set=True)
        mocker.patch(
            "extensions.application_services.rag_pipeline.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
            return_value=repo,
        )
        node_execution_reader = create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True, spec_set=True)
        node_execution_reader.get_execution_by_id.return_value = "db"
        node_engine.service._node_execution_service_repo = node_execution_reader
        saver = create_autospec(DraftVariableSaver, instance=True, spec_set=True)
        mocker.patch("services.rag_pipeline.adapters.node_engine.DraftVariableSaver", return_value=saver)
        node_engine.service.run_draft_workflow_node(pipeline, "node-1", {}, account)

        getter = handle_node_run_result.call_args.kwargs["getter"]
        getter()
        variable_pool = single_step_run.call_args.kwargs["variable_pool"]
        llm_model = variable_pool.get(["env", "for_summarize"])
        assert llm_model is not None
        assert llm_model.value == {
            "provider": "langgenius/openai/openai",
            "name": "gpt-4o",
            "mode": "chat",
        }

    @staticmethod
    def test_run_draft_workflow_node_saves_execution_and_variables(
        mocker: MockerFixture, node_engine: NodeEngineContext
    ) -> None:
        pipeline = _make_pipeline()
        account = _make_account()
        draft_workflow = _make_workflow(workflow_id="wf-1")
        mocker.patch.object(draft_workflow, "get_node_config_by_id", return_value={"id": "node-1"})
        mocker.patch.object(draft_workflow, "get_enclosing_node_type_and_id", return_value=("loop", "enclosing-node"))
        mocker.patch.object(node_engine.service, "get_draft_workflow", return_value=draft_workflow)

        execution = SimpleNamespace(id="exec-1", node_id="node-1", node_type="llm", process_data={}, outputs={})
        mocker.patch.object(node_engine.service, "_handle_node_run_result", return_value=execution)

        repo = create_autospec(WorkflowNodeExecutionRepository, instance=True, spec_set=True)
        mocker.patch(
            "extensions.application_services.rag_pipeline.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
            return_value=repo,
        )
        node_execution_reader = create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True, spec_set=True)
        node_execution_reader.get_execution_by_id.return_value = "db"
        node_engine.service._node_execution_service_repo = node_execution_reader
        saver = create_autospec(DraftVariableSaver, instance=True, spec_set=True)
        mocker.patch("services.rag_pipeline.adapters.node_engine.DraftVariableSaver", return_value=saver)

        result = node_engine.service.run_draft_workflow_node(pipeline, "node-1", {"q": "x"}, account)

        assert result == "db"
        assert execution.workflow_id == "wf-1"
        repo.save.assert_called_once_with(execution)
        saver.save.assert_called_once()

    @staticmethod
    def test_run_datasource_workflow_node_returns_error_when_workflow_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline()
        mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=None)

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_document",
                is_published=False,
                resolve_credentials=lambda *_: {},
            )
        )

        assert events[0]["event"] == "datasource_error"

    @staticmethod
    def test_run_datasource_workflow_node_online_document_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        pipeline = _make_pipeline()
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
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        runtime = mocker.Mock()
        runtime.runtime = SimpleNamespace(credentials=None)
        runtime.datasource_provider_type.return_value = DatasourceProviderType.ONLINE_DOCUMENT
        runtime.get_online_document_pages.return_value = [SimpleNamespace(result=[{"id": "pg-1"}])]
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value={"token": "x"},
        )

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type=DatasourceProviderType.ONLINE_DOCUMENT,
                is_published=True,
                resolve_credentials=lambda *_: {},
            )
        )

        assert events[0]["event"] == "datasource_processing"
        assert events[1]["event"] == "datasource_completed"

    @staticmethod
    def test_run_datasource_workflow_node_online_drive_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        from core.datasource.entities.datasource_entities import DatasourceProviderType

        pipeline = _make_pipeline()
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
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        runtime = mocker.Mock()
        runtime.runtime = SimpleNamespace(credentials=None)
        runtime.datasource_provider_type.return_value = DatasourceProviderType.ONLINE_DRIVE
        runtime.online_drive_browse_files.return_value = [SimpleNamespace(result=[{"name": "f1"}])]
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value={},
        )

        def credentials(tenant: str, provider: str, plugin: str, saved: str | None) -> dict[str, str]:
            assert (tenant, provider, plugin, saved) == (pipeline.tenant_id, "drive", "pid", "saved-choice")
            return {"key": "bound"}

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={
                    "selected_bucket": "bucket-1",
                    "prefix": "root/folder",
                    "next_page_parameters": {"cursor": "next"},
                },
                account=_make_account(),
                datasource_type=DatasourceProviderType.ONLINE_DRIVE,
                is_published=True,
                resolve_credentials=credentials,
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
    def test_handle_node_run_result_default_value_strategy(
        mocker: MockerFixture, node_engine: NodeEngineContext
    ) -> None:
        from datetime import datetime

        from graphon.engine_events import NodeRunFailedEvent
        from graphon.node_events.base import NodeRunResult

        node_instance = _make_start_node(
            StartNodeData(
                title="Start",
                error_strategy=ErrorStrategy.DEFAULT_VALUE,
                default_value=[{"key": "fallback", "value": "ok", "type": "string"}],
            )
        )

        failed_result = NodeRunResult(
            status=WorkflowNodeExecutionStatus.FAILED,
            error="boom",
            error_type="runtime_error",
            inputs={"x": 1},
        )

        def _events():
            yield NodeRunFailedEvent(
                id="e-1",
                node_id="node-1",
                node_type=BuiltinNodeTypes.START,
                start_at=datetime.now(),
                error="boom",
                node_run_result=failed_result,
            )

        result = node_engine.service._handle_node_run_result(
            getter=lambda: (node_instance, _events()),
            start_at=time.perf_counter(),
            tenant_id="t1",
            node_id="node-1",
        )

        assert result.status == WorkflowNodeExecutionStatus.EXCEPTION
        assert result.outputs
        assert result.outputs["fallback"] == "ok"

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
    def test_run_datasource_workflow_node_returns_error_when_node_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline()
        workflow = _make_workflow(graph={"nodes": []})
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=pipeline,
                node_id="missing-node",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_document",
                is_published=True,
                resolve_credentials=lambda *_: {},
            )
        )

        assert len(events) == 1
        assert "Datasource node data not found" in events[0]["error"]

    @staticmethod
    def test_run_datasource_workflow_node_online_document_exception(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline()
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
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        runtime = mocker.Mock()

        class _FailingIterator:
            def __iter__(self):
                return self

            def __next__(self):
                raise RuntimeError("doc failed")

        runtime.get_online_document_pages.return_value = _FailingIterator()
        runtime.datasource_provider_type.return_value = "online_document"

        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value={},
        )

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_document",
                is_published=True,
                resolve_credentials=lambda *_: {},
            )
        )

        assert len(events) == 2
        assert events[0]["event"] == "datasource_processing"
        assert "doc failed" in events[1]["error"]

    @staticmethod
    def test_retry_error_document_raises_when_execution_log_not_found(
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator,
    ) -> None:
        with pytest.raises(ValueError, match="Document pipeline execution log not found"):
            rag_pipeline_service.service.retry_error_document(
                _make_dataset(), _make_document(), _make_account(), generator=pipeline_generator
            )

    @staticmethod
    def test_get_datasource_plugins_raises_when_workflow_not_found(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        dataset = _make_dataset()
        pipeline = _make_pipeline(workflow_id="wf-1")
        _persist(rag_pipeline_service.session, dataset, pipeline)

        with pytest.raises(ValueError, match="Pipeline or workflow not found"):
            rag_pipeline_service.service.get_datasource_plugins(
                "t1",
                "d1",
                True,
                credential_query=mock.create_autospec(CredentialQuery, instance=True),
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )

    @staticmethod
    def test_handle_node_run_result_raises_when_no_terminal_event(
        mocker: MockerFixture, node_engine: NodeEngineContext
    ) -> None:
        node_instance = _make_start_node()

        def _event_generator():
            yield object()

        with pytest.raises(ValueError, match="Node run failed with no run result"):
            node_engine.service._handle_node_run_result(
                getter=lambda: (node_instance, _event_generator()),
                start_at=time.perf_counter(),
                tenant_id="t1",
                node_id="node-1",
            )

    @staticmethod
    def test_handle_node_run_result_marks_document_error_for_published_invoke(
        node_engine: NodeEngineContext,
    ) -> None:
        node_instance, event = _make_failed_published_node_run()
        dataset = _make_dataset(dataset_id="dataset-1", pipeline_id="pipeline-1", tenant_id="t1")
        document = _make_document(document_id="doc-1", dataset_id="dataset-1", tenant_id="t1")
        _persist(
            node_engine.session,
            dataset,
            document,
        )

        result = node_engine.service._handle_node_run_result(
            getter=lambda: (node_instance, iter([event])),
            start_at=time.perf_counter(),
            tenant_id="t1",
            node_id="node-1",
        )

        assert result.status == WorkflowNodeExecutionStatus.FAILED
        node_engine.session.expire_all()
        updated_document = node_engine.session.get(Document, "doc-1")
        assert updated_document is not None
        assert updated_document.indexing_status == "error"
        assert updated_document.error == "boom"

    @staticmethod
    def test_handle_node_run_result_does_not_write_when_pipeline_dataset_is_missing(
        node_engine: NodeEngineContext,
    ) -> None:
        node_instance, event = _make_failed_published_node_run()

        result = node_engine.service._handle_node_run_result(
            getter=lambda: (node_instance, iter([event])),
            start_at=time.perf_counter(),
            tenant_id="t1",
            node_id="node-1",
        )

        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert node_engine.session.query(Document).count() == 0

    @staticmethod
    def test_publish_customized_pipeline_template_raises_for_missing_workflow_id(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(workflow_id=None)
        _persist(rag_pipeline_service.session, pipeline)

        with pytest.raises(RagPipelineResourceNotFoundError, match="Pipeline workflow not found"):
            rag_pipeline_service.service.publish_customized_pipeline_template(
                pipeline, _make_dataset(), _make_template_args(), _make_account(), session=rag_pipeline_service.session
            )

    @staticmethod
    def test_get_pipeline_raises_when_dataset_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        with pytest.raises(ValueError, match="Dataset not found"):
            rag_pipeline_service.service.get_pipeline("t1", "d1")

    @staticmethod
    def test_get_pipeline_raises_when_pipeline_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        _persist(rag_pipeline_service.session, _make_dataset())

        with pytest.raises(ValueError, match="Pipeline not found"):
            rag_pipeline_service.service.get_pipeline("t1", "d1")

    @staticmethod
    def test_get_pipeline_templates_builtin_en_us_no_fallback(
        mocker: MockerFixture, sqlite_session: Session, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(HOSTED_FETCH_PIPELINE_TEMPLATES_MODE="remote")
        session = sqlite_session
        retrieval = mocker.Mock()
        retrieval.get_pipeline_templates.return_value = {"pipeline_templates": []}
        factory = mocker.patch("services.rag_pipeline.rag_pipeline.PipelineTemplateRetrievalFactory")
        factory.get_pipeline_template_factory.return_value.return_value = retrieval
        builtin = factory.get_built_in_pipeline_template_retrieval.return_value
        result = RagPipelineService.get_pipeline_templates(type="built-in", language="en-US", session=session)

        assert result == {"pipeline_templates": []}
        retrieval.get_pipeline_templates.assert_called_once_with("en-US", None, session=session)
        builtin.fetch_pipeline_templates_from_builtin.assert_not_called()

    @staticmethod
    def test_update_customized_pipeline_template_commits_when_name_empty(sqlite_session: Session) -> None:
        template = _make_customized_template()
        template.id = "tpl-1"
        _persist(sqlite_session, template)

        info = PipelineTemplateInfoEntity(name="", description="updated", icon_info=IconInfo(icon="i"))
        result = RagPipelineService.update_customized_pipeline_template(
            "tpl-1", info, _make_account(), "t1", session=sqlite_session
        )

        assert result.description == "updated"
        sqlite_session.expire_all()
        updated_template = sqlite_session.get(PipelineCustomizedTemplate, "tpl-1")
        assert updated_template is not None
        assert updated_template.description == "updated"

    @staticmethod
    def test_run_datasource_workflow_node_handles_variable_parameter_types(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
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
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)
        runtime = mocker.Mock()

        def crawl_gen(**kwargs):
            yield SimpleNamespace(result=SimpleNamespace(status="completed", total=1, completed=1, web_info_list=[]))

        runtime.get_website_crawl.side_effect = crawl_gen
        runtime.datasource_provider_type.return_value = DatasourceProviderType.WEBSITE_CRAWL
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value={},
        )

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=_make_pipeline(),
                node_id="node-1",
                user_inputs={"k": "mapped"},
                account=_make_account(),
                datasource_type="website_crawl",
                is_published=True,
                resolve_credentials=lambda *_: {},
            )
        )

        assert events
        assert events[0]["data"] == []

    @staticmethod
    def test_run_datasource_workflow_node_online_drive_branch(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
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
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)
        runtime = mocker.Mock()

        def drive_gen(**kwargs):
            yield SimpleNamespace(result={"items": [1]})

        runtime.online_drive_browse_files.side_effect = drive_gen
        runtime.datasource_provider_type.return_value = DatasourceProviderType.ONLINE_DRIVE
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value={},
        )

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=_make_pipeline(),
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_drive",
                is_published=True,
                resolve_credentials=lambda *_: {},
            )
        )

        assert len(events) == 2
        assert events[1]["data"] == {"items": [1]}

    @staticmethod
    @pytest.mark.parametrize(("workflow_tenant_id", "workflow_app_id"), [("t2", "p1"), ("t1", "p2")])
    def test_publish_customized_pipeline_template_rejects_unowned_workflow_before_export(
        mocker: MockerFixture,
        rag_pipeline_service: RagPipelineServiceTestContext,
        workflow_tenant_id: str,
        workflow_app_id: str,
    ) -> None:
        pipeline = _make_pipeline(workflow_id="wf-1")
        workflow = _make_workflow(workflow_id="wf-1", tenant_id=workflow_tenant_id, app_id=workflow_app_id)
        _persist(rag_pipeline_service.session, pipeline, workflow)
        dsl_service = mocker.patch.object(rag_pipeline_module, "RagPipelineDslService")

        with pytest.raises(RagPipelineResourceNotFoundError, match="Workflow not found"):
            rag_pipeline_service.service.publish_customized_pipeline_template(
                pipeline,
                _make_dataset(),
                _make_template_args(),
                _make_account(),
                session=rag_pipeline_service.session,
            )

        dsl_service.assert_not_called()
        assert rag_pipeline_service.session.query(PipelineCustomizedTemplate).count() == 0

    @staticmethod
    def test_pipeline_retrieve_dataset_rejects_unowned_dataset(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(workflow_id="wf-1")
        other_tenant_dataset = _make_dataset(tenant_id="t2")
        _persist(rag_pipeline_service.session, pipeline, other_tenant_dataset)

        assert get_pipeline_dataset(pipeline, session=rag_pipeline_service.session) is None

    @staticmethod
    @pytest.mark.parametrize(
        ("draft_tenant_id", "draft_app_id"),
        [(None, None), ("t2", "p1"), ("t1", "p2")],
    )
    def test_publish_customized_pipeline_template_rejects_missing_or_unowned_draft_before_side_effects(
        mocker: MockerFixture,
        rag_pipeline_service: RagPipelineServiceTestContext,
        draft_tenant_id: str | None,
        draft_app_id: str | None,
    ) -> None:
        session = rag_pipeline_service.session
        pipeline = _make_pipeline(workflow_id="wf-published")
        published_workflow = _make_workflow(workflow_id="wf-published", version="published")
        dataset = _make_dataset()
        resources = [pipeline, published_workflow, dataset]
        if draft_tenant_id and draft_app_id:
            resources.append(_make_workflow(workflow_id="wf-draft", tenant_id=draft_tenant_id, app_id=draft_app_id))
        _persist(session, *resources)
        dsl_service = mocker.patch.object(rag_pipeline_module, "RagPipelineDslService")

        with pytest.raises(RagPipelineResourceNotFoundError, match="Draft workflow not found"):
            rag_pipeline_service.service.publish_customized_pipeline_template(
                pipeline, dataset, _make_template_args(), _make_account(), session=session
            )

        dsl_service.assert_not_called()
        assert session.query(PipelineCustomizedTemplate).count() == 0

    @staticmethod
    def test_retry_error_document_raises_when_pipeline_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator,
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
        pipeline_generator,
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
    def test_get_datasource_plugins_returns_empty_for_non_datasource_nodes(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        dataset = _make_dataset()
        pipeline = _make_pipeline(workflow_id="wf-1", is_published=True)
        workflow = _make_workflow(version="published", graph={"nodes": [{"id": "n1", "data": {"type": "start"}}]})
        _persist(rag_pipeline_service.session, dataset, pipeline, workflow)

        assert (
            rag_pipeline_service.service.get_datasource_plugins(
                "t1",
                "d1",
                True,
                credential_query=mock.create_autospec(CredentialQuery, instance=True),
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )
            == []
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
    def test_get_datasource_plugins_handles_empty_datasource_data_and_non_published(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        dataset = _make_dataset()
        pipeline = _make_pipeline()
        workflow = _make_workflow(
            graph={"nodes": [{"id": "n1", "data": {"type": "datasource", "datasource_parameters": {}}}]},
        )
        workflow.rag_pipeline_variables = [
            {"variable": "v1", "belong_to_node_id": "shared", "type": "text-input", "label": "V1"}
        ]
        _persist(rag_pipeline_service.session, dataset, pipeline, workflow)
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.list_datasource_credentials",
            return_value=[],
        )

        result = rag_pipeline_service.service.get_datasource_plugins(
            "t1",
            "d1",
            False,
            credential_query=mock.create_autospec(CredentialQuery, instance=True),
            datasource_providers=build_datasource_provider_service(
                credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
            ),
        )

        assert len(result) == 1

    @staticmethod
    def test_get_datasource_plugins_extracts_user_inputs_and_credentials(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        dataset = _make_dataset()
        pipeline = _make_pipeline(workflow_id="wf-1", is_published=True)
        workflow = _make_workflow(
            version="published",
            graph={
                "nodes": [
                    {
                        "id": "n1",
                        "data": {
                            "type": "datasource",
                            "plugin_id": "plugin-1",
                            "provider_name": "provider",
                            "provider_type": "online_document",
                            "title": "Datasource",
                            "datasource_parameters": {
                                "a": {"value": "{{#start.v1#}}"},
                                "b": {"value": ["x", "v2"]},
                            },
                        },
                    }
                ]
            },
        )
        workflow.rag_pipeline_variables = [
            {"variable": "v1", "belong_to_node_id": "shared", "type": "text-input", "label": "V1"},
            {"variable": "v2", "belong_to_node_id": "shared", "type": "text-input", "label": "V2"},
            {"variable": "v3", "belong_to_node_id": "shared", "type": "text-input", "label": "V3"},
        ]
        _persist(rag_pipeline_service.session, dataset, pipeline, workflow)
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.list_datasource_credentials",
            return_value=[{"id": "c1", "name": "Cred", "type": "api", "is_default": True}],
        )

        result = rag_pipeline_service.service.get_datasource_plugins(
            "t1",
            "d1",
            True,
            credential_query=mock.create_autospec(CredentialQuery, instance=True),
            datasource_providers=build_datasource_provider_service(
                credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
            ),
        )

        assert len(result) == 1
        assert len(result[0]["user_input_variables"]) == 2
        assert result[0]["credentials"][0]["id"] == "c1"

    @staticmethod
    def test_get_pipeline_returns_pipeline_when_found(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        dataset = _make_dataset()
        pipeline = _make_pipeline()
        _persist(rag_pipeline_service.session, dataset, pipeline)

        result = rag_pipeline_service.service.get_pipeline("t1", "d1")

        assert result is pipeline

    @staticmethod
    def test_get_pipeline_by_id_uses_provided_session(sqlite_session: Session) -> None:
        pipeline = _make_pipeline()
        sqlite_session.add(pipeline)
        sqlite_session.flush()

        result = RagPipelineService.get_pipeline_by_id("p1", "t1", session=sqlite_session)

        assert result is pipeline
        assert RagPipelineService.get_pipeline_by_id("p1", "other-tenant", session=sqlite_session) is None


def test_update_customized_pipeline_template_revalidates_image_icon_upload(sqlite_session: Session) -> None:
    template = _make_customized_template()
    template.id = "tpl-1"
    _persist(sqlite_session, template)
    info = PipelineTemplateInfoEntity(
        name="updated",
        description="updated",
        icon_info=IconInfo(icon="removed-upload", icon_type="image"),
    )

    with pytest.raises(UploadFileReferenceNotFoundError):
        RagPipelineService.update_customized_pipeline_template(
            "tpl-1", info, _make_account(), "t1", session=sqlite_session
        )
    sqlite_session.rollback()

    template = sqlite_session.get_one(PipelineCustomizedTemplate, "tpl-1")
    assert template.name == "old"
    assert template.icon == {}


def test_get_pipeline_by_id_uses_provided_session(sqlite_session: Session) -> None:
    pipeline = _make_pipeline()
    sqlite_session.add(pipeline)
    sqlite_session.flush()

    result = RagPipelineService.get_pipeline_by_id("p1", "t1", session=sqlite_session)

    assert result is pipeline
    assert RagPipelineService.get_pipeline_by_id("p1", "other-tenant", session=sqlite_session) is None
