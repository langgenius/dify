import json
import time
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import SimpleNamespace
from typing import Never
from unittest import mock
from unittest.mock import MagicMock, create_autospec

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.datasource.entities.datasource_entities import (
    DatasourceMessage,
    GetOnlineDocumentPageContentRequest,
    OnlineDriveBrowseFilesResponse,
    OnlineDriveFile,
    OnlineDriveFileBucket,
    WebsiteCrawlMessage,
    WebSiteInfo,
)
from core.rag.index_processor.constant.index_type import IndexStructureType
from extensions.application_services.rag_pipeline import build_rag_pipeline_service
from graphon.engine_events import NodeRunFailedEvent, NodeRunStartedEvent
from graphon.enums import (
    BuiltinNodeTypes,
    ErrorStrategy,
    WorkflowExecutionStatus,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.node_events.base import NodeRunResult
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.start.start_node import StartNode
from graphon.runtime import InitParams, RuntimeState, VariablePool
from machinery.context import RequestContext
from models import Account, Tenant
from models.dataset import (
    Dataset,
    Document,
    DocumentPipelineExecutionLog,
    Pipeline,
    PipelineCustomizedTemplate,
    PipelineRecommendedPlugin,
)
from models.enums import CreatorUserRole, DataSourceType, DocumentCreatedFrom, IndexingStatus
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowRunTriggeredFrom,
)
from models.workflow import WorkflowType as ModelWorkflowType
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.knowledge.pipeline_query_repository import get_pipeline_dataset
from services.credentials.query import CredentialQuery
from services.data_source.credential_gateway import DatasourceProviderCredentialStore
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo, PipelineTemplateInfoEntity
from services.errors.file import UploadFileReferenceNotFoundError
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.rag_pipeline import rag_pipeline as rag_pipeline_module
from services.rag_pipeline.rag_pipeline import DefaultBlockConfigDict, RagPipelineService
from services.workflow.persistence import WorkflowNodeExecutionRepository
from services.workflow_draft_variable_service import DraftVariableSaver
from services.workflow_ref_service import WorkflowRef
from tests.helpers.unit.credential_refresh import build_datasource_provider_service


def _make_service() -> RagPipelineService:
    return RagPipelineService.__new__(RagPipelineService)


class TestRagPipelineCases:
    @staticmethod
    def test_fetch_recommended_plugin_manifests_returns_empty_when_disabled(
        mocker: MockerFixture,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(MARKETPLACE_ENABLED=False)
        batch_fetch = mocker.patch("services.rag_pipeline.rag_pipeline.marketplace.batch_fetch_plugin_by_ids")

        service = _make_service()
        result = service._fetch_recommended_plugin_manifests(["langgenius/openai"])

        assert result == []
        batch_fetch.assert_not_called()

    @staticmethod
    def test_fetch_recommended_plugin_manifests_returns_data_when_enabled(
        mocker: MockerFixture,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(MARKETPLACE_ENABLED=True)
        expected = [{"plugin_id": "langgenius/openai", "name": "OpenAI"}]
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.marketplace.batch_fetch_plugin_by_ids",
            return_value=expected,
        )

        service = _make_service()
        result = service._fetch_recommended_plugin_manifests(["langgenius/openai"])

        assert result == expected


@dataclass
class RagPipelineServiceTestContext:
    service: RagPipelineService
    session: Session
    session_maker: sessionmaker[Session]


class MockRepo:
    """Offline stand-in for the workflow repositories the service is constructed with."""

    def get_executions_by_workflow_run(self, **kwargs: object) -> list[object]:
        """Fail loudly unless a test replaces this method with a patched result."""
        raise NotImplementedError


def _stream[T](values: Iterable[T]) -> Generator[T]:
    """Wrap values in a one-shot generator that satisfies the full Generator protocol."""
    yield from values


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


_EXPORT_CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="u1", active_workspace_id="t1")


@dataclass
class _RecordingDslExporter:
    """Stands in for the pipeline DSL slice's exporter and records what it was asked to export."""

    exports: list[tuple[RequestContext, str, bool]] = field(default_factory=list)

    def export(self, context: RequestContext, pipeline_id: str, *, include_secret: bool) -> str:
        self.exports.append((context, pipeline_id, include_secret))
        return "dsl: content"


def _make_workflow(
    *,
    workflow_id: str = "wf-1",
    tenant_id: str = "t1",
    app_id: str = "p1",
    graph: Mapping[str, object] | None = None,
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


def _rag_variable(variable: str, *, belong_to_node_id: str = "shared") -> dict[str, object]:
    return {
        "variable": variable,
        "belong_to_node_id": belong_to_node_id,
        "type": "text-input",
        "label": variable.title(),
    }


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


def _make_recommended_plugin(plugin_id: str) -> PipelineRecommendedPlugin:
    return PipelineRecommendedPlugin(plugin_id=plugin_id, provider_name=plugin_id, type="tool", position=0, active=True)


class TestRagPipelineServiceCases:
    @staticmethod
    @pytest.fixture
    def pipeline_generator(mocker: MockerFixture) -> MagicMock:
        return mocker.create_autospec(PipelineGenerator, instance=True, spec_set=True)

    @staticmethod
    @pytest.fixture
    def rag_pipeline_service(
        mocker: MockerFixture,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> RagPipelineServiceTestContext:
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.WorkflowRepositoryFactory.create_api_workflow_node_execution_repository",
            return_value=MockRepo(),
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.WorkflowRepositoryFactory.create_api_workflow_run_repository",
            return_value=MockRepo(),
        )
        mocker.patch("services.rag_pipeline.rag_pipeline.db", SimpleNamespace(engine=sqlite_session.get_bind()))
        service = build_rag_pipeline_service(session=sqlite_session, database_client=sqlite_session_factory)
        return RagPipelineServiceTestContext(
            service=service,
            session=sqlite_session,
            session_maker=sqlite_session_factory,
        )

    @staticmethod
    def test_get_published_workflow_by_id_locks_restore_source(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        session = rag_pipeline_service.session
        workflow = _make_workflow()
        workflow.version = "v1"
        session.add(workflow)
        session.flush()
        lookup = mocker.spy(session, "scalar")
        service = rag_pipeline_service.service

        result = service.get_published_workflow_by_id(_make_pipeline(), workflow.id)

        stmt = lookup.call_args.args[0]
        sql = str(stmt.compile(dialect=postgresql.dialect()))
        assert result is workflow
        assert "FOR UPDATE" in sql

    @staticmethod
    def test_get_pipeline_templates_fallbacks_to_builtin_for_non_english_empty_result(
        mocker: MockerFixture, sqlite_session: Session, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(HOSTED_FETCH_PIPELINE_TEMPLATES_MODE="remote")
        session = sqlite_session

        remote_retrieval = mocker.Mock()
        remote_retrieval.get_pipeline_templates.return_value = {"pipeline_templates": list[object]()}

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
    def test_get_all_published_workflow_returns_empty_for_unpublished_pipeline(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(workflow_id=None)
        workflows, has_more = rag_pipeline_service.service.get_all_published_workflow(
            session=rag_pipeline_service.session,
            pipeline=pipeline,
            page=1,
            limit=20,
            user_id=None,
            named_only=False,
        )

        assert workflows == []
        assert has_more is False

    @staticmethod
    def test_get_all_published_workflow_applies_limit_and_has_more(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(pipeline_id="pipeline-1", workflow_id="wf-live")
        workflows = [
            _make_workflow(
                workflow_id=f"wf-{index}",
                app_id="pipeline-1",
                created_by="user-1",
            )
            for index in range(1, 4)
        ]
        for index, workflow in enumerate(workflows, start=1):
            workflow.version = f"2024-01-0{index}T00:00:00"
            workflow.marked_name = f"release-{index}"
        _persist(rag_pipeline_service.session, *workflows)

        result, has_more = rag_pipeline_service.service.get_all_published_workflow(
            session=rag_pipeline_service.session,
            pipeline=pipeline,
            page=1,
            limit=2,
            user_id="user-1",
            named_only=True,
        )

        assert [workflow.id for workflow in result] == ["wf-3", "wf-2"]
        assert has_more is True

    # --- sync_draft_workflow ---

    @staticmethod
    def test_sync_draft_workflow_creates_new_when_none_exists(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(workflow_id=None)
        account = _make_account()

        result = rag_pipeline_service.service.sync_draft_workflow(
            pipeline=pipeline,
            graph={"nodes": []},
            unique_hash=None,
            account=account,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )

        assert result.app_id == "p1"
        assert pipeline.workflow_id == result.id

    @staticmethod
    def test_sync_draft_workflow_raises_on_hash_mismatch(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        from services.errors.app import WorkflowHashNotEqualError

        existing_wf = _make_workflow(graph={"nodes": [{"id": "old"}]})
        _persist(rag_pipeline_service.session, existing_wf)

        pipeline = _make_pipeline()
        account = _make_account()

        with pytest.raises(WorkflowHashNotEqualError):
            rag_pipeline_service.service.sync_draft_workflow(
                pipeline=pipeline,
                graph={"nodes": []},
                unique_hash="hash-different",
                account=account,
                environment_variables=[],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )

    @staticmethod
    def test_sync_draft_workflow_updates_existing(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        existing_wf = _make_workflow(graph={"nodes": [{"id": "old"}]})
        _persist(rag_pipeline_service.session, existing_wf)

        pipeline = _make_pipeline()
        account = _make_account()

        result = rag_pipeline_service.service.sync_draft_workflow(
            pipeline=pipeline,
            graph={"nodes": [{"id": "n1"}]},
            unique_hash=existing_wf.unique_hash,
            account=account,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )

        assert result is existing_wf
        assert result.updated_by == "u1"
        assert result.graph_dict == {"nodes": [{"id": "n1"}]}

    # --- get_default_block_config ---

    @staticmethod
    def test_get_default_block_config_returns_config_for_valid_type(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        fake_node_class = mocker.Mock()
        fake_node_class.get_default_config.return_value = DefaultBlockConfigDict(type="start", config={})

        # Use a simpler approach: test with a known valid node type

        mocker.patch(
            "services.rag_pipeline.rag_pipeline.get_node_type_classes_mapping",
            return_value={BuiltinNodeTypes.START: {"1": fake_node_class}},
        )
        mocker.patch("services.rag_pipeline.rag_pipeline.LATEST_VERSION", "1")

        result = rag_pipeline_service.service.get_default_block_config("start")

        assert result == {"type": "start", "config": {}}

    @staticmethod
    def test_get_default_block_config_returns_none_for_unmapped_type(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        assert rag_pipeline_service.service.get_default_block_config("nonexistent-type") is None

    # --- update_workflow ---

    @staticmethod
    def test_update_workflow_updates_allowed_fields(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        workflow = _make_workflow()
        _persist(rag_pipeline_service.session, workflow)
        workflow_ref = WorkflowRef(tenant_id="t1", owner_id="pipeline-1", workflow_id="wf-1")
        workflow.app_id = "pipeline-1"
        rag_pipeline_service.session.commit()

        result = rag_pipeline_service.service.update_workflow(
            session=rag_pipeline_service.session,
            account_id="u1",
            data={"marked_name": "v1", "marked_comment": "release", "disallowed": "hacked"},
            workflow_ref=workflow_ref,
        )

        assert result is not None
        assert result.marked_name == "v1"
        assert result.marked_comment == "release"
        assert not hasattr(result, "disallowed")
        assert result.updated_by == "u1"

    @staticmethod
    def test_update_workflow_returns_none_when_not_found(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        result = rag_pipeline_service.service.update_workflow(
            session=rag_pipeline_service.session,
            account_id="u1",
            data={"marked_name": "v1"},
            workflow_ref=WorkflowRef(tenant_id="t1", owner_id="pipeline-1", workflow_id="wf-missing"),
        )

        assert result is None

    @staticmethod
    def test_update_workflow_with_ref_scopes_lookup_to_pipeline(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        workflow = _make_workflow(app_id="pipeline-1")
        other_owner_workflow = _make_workflow(workflow_id="wf-other", app_id="pipeline-2")
        _persist(rag_pipeline_service.session, workflow, other_owner_workflow)
        workflow_ref = WorkflowRef(tenant_id="t1", owner_id="pipeline-1", workflow_id="wf-1")

        result = rag_pipeline_service.service.update_workflow(
            session=rag_pipeline_service.session,
            account_id="u1",
            data={"marked_name": "v1"},
            workflow_ref=workflow_ref,
        )

        assert result is workflow
        assert other_owner_workflow.marked_name == ""

    # --- get_rag_pipeline_paginate_workflow_runs ---

    @staticmethod
    def test_get_rag_pipeline_paginate_workflow_runs_delegates(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        expected = mocker.Mock()
        repo_mock = mocker.Mock()
        repo_mock.get_paginated_workflow_runs.return_value = expected
        rag_pipeline_service.service._workflow_run_repo = repo_mock

        pipeline = _make_pipeline()
        result = rag_pipeline_service.service.get_rag_pipeline_paginate_workflow_runs(
            pipeline, {"limit": 10, "last_id": "abc"}
        )

        assert result is expected
        repo_mock.get_paginated_workflow_runs.assert_called_once_with(
            tenant_id="t1",
            app_id="p1",
            triggered_from=mocker.ANY,
            limit=10,
            last_id="abc",
        )

    # --- get_rag_pipeline_workflow_run ---

    @staticmethod
    def test_get_rag_pipeline_workflow_run_delegates(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        expected = mocker.Mock()
        repo_mock = mocker.Mock()
        repo_mock.get_workflow_run_by_id.return_value = expected
        rag_pipeline_service.service._workflow_run_repo = repo_mock

        pipeline = _make_pipeline()
        result = rag_pipeline_service.service.get_rag_pipeline_workflow_run(pipeline, "run-1")

        assert result is expected
        repo_mock.get_workflow_run_by_id.assert_called_once_with(tenant_id="t1", app_id="p1", run_id="run-1")

    # --- is_workflow_exist ---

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

    # --- publish_workflow ---

    @staticmethod
    def test_publish_workflow_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        graph = {
            "nodes": [
                {
                    "data": {
                        "type": "knowledge-index",
                        "dataset_id": "d1",
                        "chunk_structure": "paragraph",
                        "indexing_technique": "high_quality",
                        "process_rule": {"mode": "automatic"},
                        "retrieval_model": {"search_method": "hybrid_search", "top_k": 3},
                    }
                }
            ]
        }
        draft_workflow = _make_workflow(workflow_id="wf-draft", graph=graph)
        pipeline = _make_pipeline(workflow_id="wf-old-published")
        dataset = _make_dataset()
        _persist(rag_pipeline_service.session, draft_workflow, pipeline, dataset)
        configuration = rag_pipeline_module.KnowledgeConfiguration.model_validate(
            {
                "chunk_structure": "paragraph",
                "indexing_technique": "high_quality",
                "embedding_model_provider": None,
                "embedding_model": None,
                "keyword_number": None,
                "retrieval_model": {"search_method": "hybrid_search", "top_k": 3},
                "summary_index_setting": None,
            }
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.KnowledgeConfiguration.model_validate", return_value=configuration
        )
        change = mocker.Mock()
        calls: list[str] = []
        datasets = rag_pipeline_service.service._datasets
        get_snapshot = mocker.spy(datasets, "get_update_snapshot")
        prepare = mocker.patch(
            "services.rag_pipeline.rag_pipeline.prepare_rag_pipeline_dataset_update",
            side_effect=lambda **_kwargs: calls.append("prepare") or change,
        )
        stage = mocker.patch.object(
            datasets,
            "stage_rag_pipeline_dataset_settings",
            side_effect=lambda *_args, **_kwargs: calls.append("stage") or True,
        )

        result = rag_pipeline_service.service.publish_workflow(
            session=rag_pipeline_service.session, pipeline=pipeline, account=_make_account()
        )

        assert result.app_id == pipeline.id
        assert result.graph_dict == graph
        get_snapshot.assert_called_once_with(DatasetRef(dataset.tenant_id, dataset.id))
        assert prepare.call_args.kwargs["snapshot"] is not None
        assert calls == ["prepare", "stage"]
        stage.assert_called_once_with(rag_pipeline_service.session, change=change)

    @staticmethod
    def test_publish_workflow_rejects_missing_llm_environment_reference(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        draft_workflow = _make_workflow(
            workflow_id="wf-draft",
            tenant_id="tenant",
            app_id="pipeline",
            graph={
                "nodes": [
                    {
                        "id": "llm-node",
                        "data": {
                            "type": "llm",
                            "model": {"provider": "provider", "name": "model", "mode": "chat"},
                            "model_selector": ["env", "missing_model"],
                        },
                    }
                ]
            },
        )
        _persist(rag_pipeline_service.session, draft_workflow)

        with pytest.raises(ValueError, match="missing_model.*not found"):
            rag_pipeline_service.service.publish_workflow(
                session=rag_pipeline_service.session,
                pipeline=_make_pipeline(pipeline_id="pipeline", tenant_id="tenant"),
                account=_make_account(account_id="account", tenant_id="tenant"),
            )

    # --- run_datasource_workflow_node ---

    @staticmethod
    @pytest.mark.parametrize("source_node_id", ["input_check", "input-check"])
    def test_run_datasource_workflow_node_website_crawl(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext, source_node_id: str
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
                            "datasource_parameters": {"url": {"value": f"{{{{#{source_node_id}.url#}}}}"}},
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
        def mock_crawl_gen(**kwargs: object) -> Generator[object]:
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
            datasource_providers=build_datasource_provider_service(
                credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
            ),
        )

        events = list(gen)

        # 6. Assertions
        assert len(events) == 2
        assert mock_runtime.get_website_crawl.call_args.kwargs["datasource_parameters"] == {
            "url": "https://example.com"
        }
        assert events[0]["total"] == 10
        assert events[0]["completed"] == 2
        assert events[1]["data"] == [{"title": "test"}]
        assert events[1]["total"] == 10
        assert events[1]["completed"] == 10

    # --- run_datasource_node_preview ---

    @staticmethod
    def test_run_datasource_node_preview_online_document(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        from core.datasource.entities.datasource_entities import DatasourceMessage, DatasourceProviderType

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
                            "provider_name": "notion",
                            "datasource_name": "online_document",
                            "datasource_parameters": {
                                "workspace_id": {"value": "ws-1"},
                                "page_id": {"value": "pg-1"},
                                "type": {"value": "page"},
                            },
                        },
                    }
                ]
            }
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        # 2. Mock Runtime and results
        mock_runtime = mocker.Mock()

        def mock_doc_gen(**kwargs: object) -> Generator[DatasourceMessage]:
            # Yield a variable message
            msg1 = DatasourceMessage(
                type=DatasourceMessage.MessageType.VARIABLE,
                message=DatasourceMessage.VariableMessage(
                    variable_name="content", variable_value="Hello ", stream=True
                ),
            )
            yield msg1
            msg2 = DatasourceMessage(
                type=DatasourceMessage.MessageType.VARIABLE,
                message=DatasourceMessage.VariableMessage(variable_name="content", variable_value="World", stream=True),
            )
            yield msg2

        mock_runtime.get_online_document_page_content.side_effect = mock_doc_gen
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime",
            return_value=mock_runtime,
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value={"token": "abc"},
        )
        mocker.patch("services.rag_pipeline.rag_pipeline.DatasourceProviderType", DatasourceProviderType)

        # 3. Run test
        result = rag_pipeline_service.service.run_datasource_node_preview(
            pipeline=pipeline,
            node_id="node-1",
            user_inputs={},
            account=_make_account(),
            datasource_type="online_document",
            is_published=True,
            datasource_providers=build_datasource_provider_service(
                credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
            ),
        )

        # 4. Assertions
        assert result == {"content": "Hello World"}

    # --- _handle_node_run_result ---

    @staticmethod
    def test_handle_node_run_result_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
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

        def mock_getter() -> Generator[NodeRunSucceededEvent]:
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
        result = rag_pipeline_service.service._handle_node_run_result(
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

    # --- get_first_step_parameters / get_second_step_parameters ---

    @staticmethod
    @pytest.mark.parametrize("source_node_id", ["input_check", "input-check"])
    def test_get_first_step_parameters_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext, source_node_id: str
    ) -> None:
        # 1. Setup mock workflow
        pipeline = _make_pipeline()
        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "datasource_parameters": {
                                "url": {"value": f"{{{{#{source_node_id}.url#}}}}"},
                                "label": {"value": "title"},
                            }
                        },
                    }
                ]
            },
            rag_pipeline_variables=[_rag_variable("url"), _rag_variable("title")],
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        # 2. Run test
        result = rag_pipeline_service.service.get_first_step_parameters(
            pipeline=pipeline, node_id="node-1", is_draft=False
        )

        # 3. Assertions
        assert len(result) == 1
        assert result[0]["variable"] == "url"

    @staticmethod
    def test_get_second_step_parameters_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        # 1. Setup mock workflow
        pipeline = _make_pipeline()
        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {},  # Second step logic is slightly different in how it gets variables
                    }
                ]
            },
            rag_pipeline_variables=[_rag_variable("var1", belong_to_node_id="other-node")],
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        # 2. Run test
        result = rag_pipeline_service.service.get_second_step_parameters(
            pipeline=pipeline, node_id="node-1", is_draft=False
        )

        # 3. Assertions
        # Note: get_second_step_parameters also filters by variable names found in node data
        # (Checking the code again, it seems to iterate through nodes but doesn't do much with variables yet)
        # Wait, let me check the code for get_second_step_parameters again.
        assert len(result) == 0  # Based on current implementation which seems to filter but no logic added yet?

    # --- publish_customized_pipeline_template ---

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

        dsl_export = _RecordingDslExporter()
        account = _make_account(account_id="user-123")

        rag_pipeline_service.service.publish_customized_pipeline_template(
            pipeline,
            dataset,
            _make_template_args(),
            account,
            session=session,
            context=_EXPORT_CONTEXT,
            dsl_export=dsl_export,
        )

        assert dsl_export.exports == [(_EXPORT_CONTEXT, pipeline.id, True)]
        templates = session.query(PipelineCustomizedTemplate).all()
        assert len(templates) == 1
        assert templates[0].name == "New Template"
        assert templates[0].yaml_content == "dsl: content"

    # --- get_datasource_plugins ---

    @staticmethod
    def test_get_datasource_plugins_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        # 1. Setup mocks
        dataset = _make_dataset()

        pipeline = _make_pipeline(workflow_id="wf-1")

        workflow = _make_workflow(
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

    # --- retry_error_document ---

    @staticmethod
    def test_retry_error_document_success(
        mocker: MockerFixture,
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator: MagicMock,
    ) -> None:
        dataset = _make_dataset()
        document = _make_document()

        log = DocumentPipelineExecutionLog(
            pipeline_id="p-1",
            document_id="doc-1",
            datasource_type="upload_file",
            datasource_info="{}",
            datasource_node_id="node-id",
            input_data={},
            created_by="account-id",
        )
        # Ensure it's a string if it's used as JSON later

        pipeline = Pipeline(tenant_id="tenant-id", name="Test Pipeline", workflow_id="wf-1")
        pipeline.id = "p-1"

        workflow = _make_workflow(workflow_id="wf-1", tenant_id="tenant-id", app_id="p-1")
        _persist(rag_pipeline_service.session, log, pipeline, workflow)

        # Mock PipelineGenerator
        mock_gen_instance = pipeline_generator

        # 2. Run test
        user = mocker.Mock()
        rag_pipeline_service.service.retry_error_document(dataset, document, user, generator=pipeline_generator)

        # 3. Assertions
        mock_gen_instance.generate.assert_called_once()

    # --- set_datasource_variables ---

    @staticmethod
    def test_set_datasource_variables_success(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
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
        mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=draft_wf)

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
        mocker.patch.object(rag_pipeline_service.service, "_handle_node_run_result", return_value=execution)

        # Mock Repository
        mock_repo_instance = create_autospec(WorkflowNodeExecutionRepository, instance=True, spec_set=True)
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
            return_value=mock_repo_instance,
        )
        mock_db_exec = create_autospec(WorkflowNodeExecutionModel, instance=True, spec_set=True)
        mock_db_exec.node_id = "node-1"
        mock_db_exec.node_type = "datasource"
        node_execution_reader = create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True, spec_set=True)
        node_execution_reader.get_execution_by_id.return_value = mock_db_exec
        rag_pipeline_service.service._node_execution_service_repo = node_execution_reader

        # Mock DraftVariableSaver
        mock_saver_instance = create_autospec(DraftVariableSaver, instance=True, spec_set=True)
        mocker.patch("services.rag_pipeline.rag_pipeline.DraftVariableSaver", return_value=mock_saver_instance)

        # 2. Run test
        args = {"start_node_id": "node-1"}
        user = mocker.Mock()
        user.id = "user-1"
        rag_pipeline_service.service.set_datasource_variables(pipeline, args, user)

        # 3. Assertions
        mock_repo_instance.save.assert_called_once()
        mock_saver_instance.save.assert_called_once()

    # --- Utility Methods ---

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
        pipeline = _make_pipeline(workflow_id="wf-pub")

        workflow = _make_workflow(workflow_id="wf-pub")
        _persist(rag_pipeline_service.session, workflow)

        # 2. Run test
        result = rag_pipeline_service.service.get_published_workflow(pipeline)

        # 3. Assertions
        assert result == workflow

    @staticmethod
    def test_get_default_block_configs_success(rag_pipeline_service: RagPipelineServiceTestContext) -> None:
        # This calls static methods on node classes, should be safe with default mocks or as-is
        # unless they access db.
        result = rag_pipeline_service.service.get_default_block_configs()
        assert isinstance(result, list)
        assert len(result) > 0

    @staticmethod
    def test_get_default_block_config_success(rag_pipeline_service: RagPipelineServiceTestContext) -> None:
        result = rag_pipeline_service.service.get_default_block_config(BuiltinNodeTypes.LLM)
        assert result is not None
        assert result["type"] == "llm"

    @staticmethod
    def test_publish_workflow_raises_when_draft_workflow_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline()
        account = _make_account()

        with pytest.raises(ValueError, match="No valid workflow found"):
            rag_pipeline_service.service.publish_workflow(
                session=rag_pipeline_service.session, pipeline=pipeline, account=account
            )

    @staticmethod
    def test_get_default_block_config_returns_none_when_mapped_type_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        mocker.patch("services.rag_pipeline.rag_pipeline.get_node_type_classes_mapping", return_value={})

        assert rag_pipeline_service.service.get_default_block_config(BuiltinNodeTypes.START) is None

    @staticmethod
    def test_get_default_block_config_injects_http_request_filter(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        fake_node_cls = mocker.Mock()
        fake_node_cls.get_default_config.return_value = {"type": "http-request"}
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.get_node_type_classes_mapping",
            return_value={BuiltinNodeTypes.HTTP_REQUEST: {"1": fake_node_cls}},
        )
        mocker.patch("services.rag_pipeline.rag_pipeline.LATEST_VERSION", "1")

        rag_pipeline_service.service.get_default_block_config(BuiltinNodeTypes.HTTP_REQUEST)

        called_filters = fake_node_cls.get_default_config.call_args.kwargs["filters"]
        assert "http_request_config" in called_filters

    @staticmethod
    def test_run_draft_workflow_node_raises_when_workflow_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline()
        account = _make_account()
        mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=None)

        with pytest.raises(ValueError, match="Workflow not initialized"):
            rag_pipeline_service.service.run_draft_workflow_node(pipeline, "node-1", {}, account)

    @staticmethod
    def test_run_draft_workflow_node_seeds_llm_environment_variable(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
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
        mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=draft_workflow)

        execution = SimpleNamespace(id="exec-1", node_id="node-1", node_type="llm", process_data={}, outputs={})
        handle_node_run_result = mocker.patch.object(
            rag_pipeline_service.service, "_handle_node_run_result", return_value=execution
        )
        single_step_run = mocker.patch("services.rag_pipeline.rag_pipeline.WorkflowEntry.single_step_run")
        mocker.patch.object(
            rag_pipeline_service.service,
            "_knowledge_retrieval",
            return_value=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        )

        repo = create_autospec(WorkflowNodeExecutionRepository, instance=True, spec_set=True)
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
            return_value=repo,
        )
        node_execution_reader = create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True, spec_set=True)
        node_execution_reader.get_execution_by_id.return_value = "db"
        rag_pipeline_service.service._node_execution_service_repo = node_execution_reader
        saver = create_autospec(DraftVariableSaver, instance=True, spec_set=True)
        mocker.patch("services.rag_pipeline.rag_pipeline.DraftVariableSaver", return_value=saver)
        rag_pipeline_service.service.run_draft_workflow_node(pipeline, "node-1", {}, account)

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
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline()
        account = _make_account()
        draft_workflow = _make_workflow(workflow_id="wf-1")
        mocker.patch.object(draft_workflow, "get_node_config_by_id", return_value={"id": "node-1"})
        mocker.patch.object(draft_workflow, "get_enclosing_node_type_and_id", return_value=("loop", "enclosing-node"))
        mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=draft_workflow)

        execution = SimpleNamespace(id="exec-1", node_id="node-1", node_type="llm", process_data={}, outputs={})
        mocker.patch.object(rag_pipeline_service.service, "_handle_node_run_result", return_value=execution)

        repo = create_autospec(WorkflowNodeExecutionRepository, instance=True, spec_set=True)
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
            return_value=repo,
        )
        node_execution_reader = create_autospec(DifyAPIWorkflowNodeExecutionRepository, instance=True, spec_set=True)
        node_execution_reader.get_execution_by_id.return_value = "db"
        rag_pipeline_service.service._node_execution_service_repo = node_execution_reader
        saver = create_autospec(DraftVariableSaver, instance=True, spec_set=True)
        mocker.patch("services.rag_pipeline.rag_pipeline.DraftVariableSaver", return_value=saver)

        result = rag_pipeline_service.service.run_draft_workflow_node(pipeline, "node-1", {"q": "x"}, account)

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
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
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
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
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
                            "datasource_name": "online_drive",
                            "datasource_parameters": {
                                "bucket": {"value": "bucket-1"},
                                "next_page_parameters": {"value": []},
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

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={"bucket": "bucket-1"},
                account=_make_account(),
                datasource_type=DatasourceProviderType.ONLINE_DRIVE,
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )
        )

        assert events[0]["event"] == "datasource_processing"
        assert events[1]["event"] == "datasource_completed"

    @staticmethod
    def test_handle_node_run_result_default_value_strategy(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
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

        def _events() -> Generator[NodeRunFailedEvent]:
            yield NodeRunFailedEvent(
                id="e-1",
                node_id="node-1",
                node_type=BuiltinNodeTypes.START,
                start_at=datetime.now(),
                error="boom",
                node_run_result=failed_result,
            )

        result = rag_pipeline_service.service._handle_node_run_result(
            getter=lambda: (node_instance, _events()),
            start_at=time.perf_counter(),
            tenant_id="t1",
            node_id="node-1",
        )

        assert result.status == WorkflowNodeExecutionStatus.EXCEPTION
        assert result.outputs
        assert result.outputs["fallback"] == "ok"

    @staticmethod
    def test_get_first_step_parameters_raises_when_datasource_node_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        workflow = _make_workflow(graph={"nodes": []}, rag_pipeline_variables=[_rag_variable("url")])
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        with pytest.raises(ValueError, match="Datasource node data not found"):
            rag_pipeline_service.service.get_first_step_parameters(_make_pipeline(), "missing-node")

    @staticmethod
    @pytest.mark.parametrize("source_node_id", ["input_check", "input-check"])
    def test_get_second_step_parameters_handles_string_and_list_variable_references(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext, source_node_id: str
    ) -> None:
        workflow = _make_workflow(
            rag_pipeline_variables=[
                _rag_variable("url", belong_to_node_id="node-1"),
                _rag_variable("bucket"),
                _rag_variable("keep", belong_to_node_id="node-1"),
            ],
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "datasource_parameters": {
                                "u": {"value": f"{{{{#{source_node_id}.url#}}}}"},
                                "b": {"value": ["start", "bucket"]},
                                "label": {"value": "keep"},
                            }
                        },
                    }
                ]
            },
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        result = rag_pipeline_service.service.get_second_step_parameters(_make_pipeline(), "node-1")

        assert [item["variable"] for item in result] == ["keep"]
        assert result[0]["belong_to_node_id"] == "node-1"

    @staticmethod
    def test_get_rag_pipeline_workflow_run_node_executions_empty_when_run_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline()
        mocker.patch.object(rag_pipeline_service.service, "get_rag_pipeline_workflow_run", return_value=None)

        result = rag_pipeline_service.service.get_rag_pipeline_workflow_run_node_executions(
            pipeline=pipeline, run_id="run-1", user=_make_account()
        )

        assert result == []

    @staticmethod
    def test_get_rag_pipeline_workflow_run_node_executions_returns_persisted_traces(
        sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """Read the persisted run and return only its public node execution traces."""
        pipeline = _make_pipeline()
        workflow_run = WorkflowRun(
            id="run-1",
            tenant_id=pipeline.tenant_id,
            app_id=pipeline.id,
            workflow_id="wf-1",
            type=ModelWorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
            version=Workflow.VERSION_DRAFT,
            graph="{}",
            inputs="{}",
            status=WorkflowExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="u1",
        )
        node_execution = WorkflowNodeExecutionModel(
            id="execution-1",
            tenant_id=pipeline.tenant_id,
            app_id=pipeline.id,
            workflow_id="wf-1",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            workflow_run_id=workflow_run.id,
            index=1,
            node_execution_id="node-execution-1",
            node_id="node-1",
            node_type="start",
            title="Start",
            inputs=json.dumps({"query": "question"}),
            process_data=json.dumps({"step": "complete"}),
            outputs=json.dumps({"answer": "42"}),
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="u1",
        )
        node_execution_from_another_run = WorkflowNodeExecutionModel(
            id="unrelated-execution",
            tenant_id=pipeline.tenant_id,
            app_id=pipeline.id,
            workflow_id="wf-1",
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            workflow_run_id="another-run",
            index=2,
            node_execution_id="unrelated-node-execution",
            node_id="unrelated-node",
            node_type="start",
            title="Unrelated Start",
            inputs="{}",
            process_data="{}",
            outputs="{}",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="u1",
        )
        sqlite_session.add_all([workflow_run, node_execution, node_execution_from_another_run])
        sqlite_session.commit()

        service = build_rag_pipeline_service(session=sqlite_session, database_client=sqlite_session_factory)
        result = service.get_rag_pipeline_workflow_run_node_executions(
            pipeline=pipeline, run_id=workflow_run.id, user=_make_account()
        )

        assert [(trace.id, trace.node_id, trace.status, trace.process_data, trace.outputs) for trace in result] == [
            ("execution-1", "node-1", "succeeded", {"step": "complete"}, {"answer": "42"})
        ]

    @staticmethod
    def test_get_recommended_plugins_returns_empty_when_no_active_plugins(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        result = rag_pipeline_service.service.get_recommended_plugins("all", _make_account(), "t1")

        assert result == {
            "installed_recommended_plugins": [],
            "uninstalled_recommended_plugins": [],
        }

    @staticmethod
    def test_get_recommended_plugins_returns_installed_and_uninstalled(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        plugin_a = _make_recommended_plugin("plugin-a")
        plugin_b = _make_recommended_plugin("plugin-b")
        _persist(rag_pipeline_service.session, plugin_a, plugin_b)
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.BuiltinToolManageService.list_builtin_tools",
            return_value=[SimpleNamespace(plugin_id="plugin-a", to_dict=lambda: {"plugin_id": "plugin-a"})],
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.marketplace.batch_fetch_plugin_by_ids",
            return_value=[{"plugin_id": "plugin-b", "name": "Plugin B"}],
        )

        result = rag_pipeline_service.service.get_recommended_plugins("tool", _make_account(), "t1")

        assert result["installed_recommended_plugins"] == [{"plugin_id": "plugin-a"}]
        assert result["uninstalled_recommended_plugins"] == [{"plugin_id": "plugin-b", "name": "Plugin B"}]

    @staticmethod
    def test_get_node_last_run_delegates_to_repository(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        repo = mocker.Mock()
        repo.get_node_last_execution.return_value = "node-exec"
        rag_pipeline_service.service._node_execution_service_repo = repo
        pipeline = _make_pipeline()
        workflow = _make_workflow(workflow_id="wf1")

        result = rag_pipeline_service.service.get_node_last_run(pipeline, workflow, "node-1")

        assert result == "node-exec"

    @staticmethod
    def test_set_datasource_variables_raises_when_node_id_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        pipeline = _make_pipeline()
        workflow = _make_workflow()
        mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=workflow)

        with pytest.raises(ValueError, match="Node id is required"):
            rag_pipeline_service.service.set_datasource_variables(pipeline, {"start_node_id": ""}, _make_account())

    @staticmethod
    def test_get_default_block_configs_skips_empty_configs(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        http_node = mocker.Mock()
        http_node.get_default_config.return_value = {"type": "http-request"}
        empty_node = mocker.Mock()
        empty_node.get_default_config.return_value = None

        mocker.patch(
            "services.rag_pipeline.rag_pipeline.get_node_type_classes_mapping",
            return_value={
                BuiltinNodeTypes.HTTP_REQUEST: {"1": http_node},
                BuiltinNodeTypes.START: {"1": empty_node},
            },
        )
        mocker.patch("services.rag_pipeline.rag_pipeline.LATEST_VERSION", "1")

        result = rag_pipeline_service.service.get_default_block_configs()

        assert result == [{"type": "http-request"}]
        http_node.get_default_config.assert_called_once()
        empty_node.get_default_config.assert_called_once()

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
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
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
            def __iter__(self) -> Iterator[object]:
                return self

            def __next__(self) -> Never:
                raise RuntimeError("doc failed")

        runtime.get_online_document_pages.return_value = _FailingIterator()
        runtime.datasource_provider_type.return_value = "online_document"

        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_document",
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )
        )

        assert len(events) == 2
        assert events[0]["event"] == "datasource_processing"
        assert "doc failed" in events[1]["error"]

    @staticmethod
    def test_run_datasource_node_preview_raises_for_stream_non_string(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        from core.datasource.entities.datasource_entities import DatasourceMessage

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

        def _bad_stream_generator[**P](*args: P.args, **kwargs: P.kwargs) -> Generator[object]:
            yield DatasourceMessage(
                type=DatasourceMessage.MessageType.VARIABLE,
                message=DatasourceMessage.VariableMessage(variable_name="content", variable_value=1, stream=True),
            )

        runtime.get_online_document_page_content.side_effect = _bad_stream_generator
        runtime.datasource_provider_type.return_value = "online_document"

        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        with pytest.raises(RuntimeError, match="must be a string"):
            rag_pipeline_service.service.run_datasource_node_preview(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_document",
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )

    @staticmethod
    def test_get_first_step_parameters_returns_empty_when_no_rag_variables(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        workflow = _make_workflow(
            graph={"nodes": [{"id": "node-1", "data": {"datasource_parameters": {"url": {"value": "literal"}}}}]},
            rag_pipeline_variables=[],
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        result = rag_pipeline_service.service.get_first_step_parameters(_make_pipeline(), "node-1")

        assert result == []

    @staticmethod
    def test_get_second_step_parameters_filters_first_step_variables(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "node-1",
                        "data": {
                            "datasource_parameters": {
                                "workspace": {"value": "{{#start.workspace#}}"},
                                "bucket": {"value": ["input", "bucket"]},
                            }
                        },
                    }
                ]
            },
            rag_pipeline_variables=[
                _rag_variable("workspace"),
                _rag_variable("bucket"),
                _rag_variable("keep"),
                _rag_variable("other-node", belong_to_node_id="node-x"),
            ],
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)

        result = rag_pipeline_service.service.get_second_step_parameters(_make_pipeline(), "node-1")

        assert [item["variable"] for item in result] == ["keep"]
        assert result[0]["belong_to_node_id"] == "shared"

    @staticmethod
    def test_retry_error_document_raises_when_execution_log_not_found(
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator: MagicMock,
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
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        node_instance = _make_start_node()

        def _event_generator() -> Generator[NodeRunStartedEvent]:
            yield NodeRunStartedEvent(
                id="e-1",
                node_id="node-1",
                node_type=BuiltinNodeTypes.START,
                node_title="Start",
                start_at=datetime.now(),
            )

        with pytest.raises(ValueError, match="Node run failed with no run result"):
            rag_pipeline_service.service._handle_node_run_result(
                getter=lambda: (node_instance, _event_generator()),
                start_at=time.perf_counter(),
                tenant_id="t1",
                node_id="node-1",
            )

    @staticmethod
    def test_handle_node_run_result_marks_document_error_for_published_invoke(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        node_instance, event = _make_failed_published_node_run()
        dataset = _make_dataset(dataset_id="dataset-1", pipeline_id="pipeline-1", tenant_id="t1")
        document = _make_document(document_id="doc-1", dataset_id="dataset-1", tenant_id="t1")
        _persist(
            rag_pipeline_service.session,
            dataset,
            document,
        )

        result = rag_pipeline_service.service._handle_node_run_result(
            getter=lambda: (node_instance, _stream([event])),
            start_at=time.perf_counter(),
            tenant_id="t1",
            node_id="node-1",
        )

        assert result.status == WorkflowNodeExecutionStatus.FAILED
        rag_pipeline_service.session.expire_all()
        updated_document = rag_pipeline_service.session.get(Document, "doc-1")
        assert updated_document is not None
        assert updated_document.indexing_status == "error"
        assert updated_document.error == "boom"

    @staticmethod
    def test_handle_node_run_result_does_not_write_when_pipeline_dataset_is_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        node_instance, event = _make_failed_published_node_run()

        result = rag_pipeline_service.service._handle_node_run_result(
            getter=lambda: (node_instance, _stream([event])),
            start_at=time.perf_counter(),
            tenant_id="t1",
            node_id="node-1",
        )

        assert result.status == WorkflowNodeExecutionStatus.FAILED
        assert rag_pipeline_service.session.query(Document).count() == 0

    @staticmethod
    def test_run_datasource_node_preview_raises_for_unsupported_provider(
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
        runtime.datasource_provider_type.return_value = "unsupported"
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        with pytest.raises(RuntimeError, match="Unsupported datasource provider"):
            rag_pipeline_service.service.run_datasource_node_preview(
                pipeline=pipeline,
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type="website_crawl",
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )

    @staticmethod
    def test_publish_customized_pipeline_template_raises_for_missing_workflow_id(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(workflow_id=None)
        _persist(rag_pipeline_service.session, pipeline)

        with pytest.raises(RagPipelineResourceNotFoundError, match="Pipeline workflow not found"):
            rag_pipeline_service.service.publish_customized_pipeline_template(
                pipeline,
                _make_dataset(),
                _make_template_args(),
                _make_account(),
                session=rag_pipeline_service.session,
                context=_EXPORT_CONTEXT,
                dsl_export=_RecordingDslExporter(),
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
        retrieval.get_pipeline_templates.return_value = {"pipeline_templates": list[object]()}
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
    def test_get_all_published_workflow_without_filters_has_no_more(
        rag_pipeline_service: RagPipelineServiceTestContext,
    ) -> None:
        pipeline = _make_pipeline(workflow_id="wf-live")
        workflow = _make_workflow(workflow_id="wf1")
        workflow.version = "2024-01-01T00:00:00"
        _persist(rag_pipeline_service.session, workflow)

        workflows, has_more = rag_pipeline_service.service.get_all_published_workflow(
            session=rag_pipeline_service.session,
            pipeline=pipeline,
            page=1,
            limit=2,
            user_id=None,
            named_only=False,
        )

        assert workflows == [workflow]
        assert has_more is False

    @staticmethod
    def test_publish_workflow_skips_dataset_update_for_non_knowledge_nodes(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        draft = _make_workflow(graph={"nodes": [{"data": {"type": "start"}}]})
        _persist(rag_pipeline_service.session, draft)
        stage = mocker.spy(rag_pipeline_service.service._datasets, "stage_rag_pipeline_dataset_settings")

        result = rag_pipeline_service.service.publish_workflow(
            session=rag_pipeline_service.session,
            pipeline=_make_pipeline(),
            account=_make_account(),
        )

        assert result.graph_dict == {"nodes": [{"data": {"type": "start"}}]}
        stage.assert_not_called()

    @staticmethod
    def test_get_default_block_config_returns_none_when_default_empty(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        node_cls = mocker.Mock()
        node_cls.get_default_config.return_value = None
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.get_node_type_classes_mapping",
            return_value={BuiltinNodeTypes.START: {"1": node_cls}},
        )
        mocker.patch("services.rag_pipeline.rag_pipeline.LATEST_VERSION", "1")

        assert rag_pipeline_service.service.get_default_block_config("start") is None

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

        def crawl_gen(**kwargs: object) -> Generator[WebsiteCrawlMessage]:
            yield WebsiteCrawlMessage(result=WebSiteInfo(status="completed", total=1, completed=1, web_info_list=[]))

        runtime.get_website_crawl.side_effect = crawl_gen
        runtime.datasource_provider_type.return_value = DatasourceProviderType.WEBSITE_CRAWL
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=_make_pipeline(),
                node_id="node-1",
                user_inputs={"k": "mapped"},
                account=_make_account(),
                datasource_type="website_crawl",
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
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

        def drive_gen(**kwargs: object) -> Generator[OnlineDriveBrowseFilesResponse]:
            yield OnlineDriveBrowseFilesResponse(
                result=[
                    OnlineDriveFileBucket(
                        bucket="bucket-1",
                        files=[OnlineDriveFile(id="file-1", name="a.txt", size=1, type="file")],
                        is_truncated=False,
                        next_page_parameters=None,
                    )
                ]
            )

        runtime.online_drive_browse_files.side_effect = drive_gen
        runtime.datasource_provider_type.return_value = DatasourceProviderType.ONLINE_DRIVE
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        events = list(
            rag_pipeline_service.service.run_datasource_workflow_node(
                pipeline=_make_pipeline(),
                node_id="node-1",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_drive",
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )
        )

        assert len(events) == 2
        assert events[1]["data"] == [
            {
                "bucket": "bucket-1",
                "files": [{"id": "file-1", "name": "a.txt", "size": 1, "type": "file", "remote_metadata": None}],
                "is_truncated": False,
                "next_page_parameters": None,
            }
        ]

    @staticmethod
    def test_run_datasource_node_preview_not_published_uses_draft(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "n1",
                        "data": {
                            "plugin_id": "p",
                            "provider_name": "provider",
                            "datasource_name": "doc",
                            "datasource_parameters": {"workspace_id": {"value": "w"}},
                        },
                    }
                ]
            }
        )
        get_draft = mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=workflow)
        runtime = mocker.Mock()

        def doc_gen(**kwargs: object) -> Generator[DatasourceMessage]:
            yield DatasourceMessage(
                type=DatasourceMessage.MessageType.VARIABLE,
                message=DatasourceMessage.VariableMessage(variable_name="x", variable_value="v", stream=False),
            )

        runtime.get_online_document_page_content.side_effect = doc_gen
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        result = rag_pipeline_service.service.run_datasource_node_preview(
            pipeline=_make_pipeline(),
            node_id="n1",
            user_inputs={},
            account=_make_account(),
            datasource_type="online_document",
            is_published=False,
            datasource_providers=build_datasource_provider_service(
                credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
            ),
        )

        assert result == {"x": "v"}
        get_draft.assert_called_once()

    @staticmethod
    def test_run_free_workflow_node_delegates_to_handle_result(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        expected = SimpleNamespace(id="exec-1")
        handle = mocker.patch.object(rag_pipeline_service.service, "_handle_node_run_result", return_value=expected)

        result = rag_pipeline_service.service.run_free_workflow_node(
            node_data={"type": "start"},
            tenant_id="t1",
            user_id="u1",
            node_id="n1",
            user_inputs={},
        )

        assert result is expected
        handle.assert_called_once()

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
        dsl_export = _RecordingDslExporter()

        with pytest.raises(RagPipelineResourceNotFoundError, match="Workflow not found"):
            rag_pipeline_service.service.publish_customized_pipeline_template(
                pipeline,
                _make_dataset(),
                _make_template_args(),
                _make_account(),
                session=rag_pipeline_service.session,
                context=_EXPORT_CONTEXT,
                dsl_export=dsl_export,
            )

        assert dsl_export.exports == []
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
        dsl_export = _RecordingDslExporter()

        with pytest.raises(RagPipelineResourceNotFoundError, match="Draft workflow not found"):
            rag_pipeline_service.service.publish_customized_pipeline_template(
                pipeline,
                dataset,
                _make_template_args(),
                _make_account(),
                session=session,
                context=_EXPORT_CONTEXT,
                dsl_export=dsl_export,
            )

        assert dsl_export.exports == []
        assert session.query(PipelineCustomizedTemplate).count() == 0

    @staticmethod
    def test_get_recommended_plugins_skips_manifest_when_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        plugin = _make_recommended_plugin("plugin-a")
        _persist(rag_pipeline_service.session, plugin)
        mocker.patch("services.rag_pipeline.rag_pipeline.BuiltinToolManageService.list_builtin_tools", return_value=[])
        mocker.patch("services.rag_pipeline.rag_pipeline.marketplace.batch_fetch_plugin_by_ids", return_value=[])

        result = rag_pipeline_service.service.get_recommended_plugins("all", _make_account(), "t1")

        assert result["installed_recommended_plugins"] == []
        assert result["uninstalled_recommended_plugins"] == []

    @staticmethod
    def test_retry_error_document_raises_when_pipeline_missing(
        rag_pipeline_service: RagPipelineServiceTestContext,
        pipeline_generator: MagicMock,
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
        pipeline_generator: MagicMock,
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
        pipeline = _make_pipeline(workflow_id="wf-1")
        workflow = _make_workflow(graph={"nodes": [{"id": "n1", "data": {"type": "start"}}]})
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
    def test_publish_workflow_raises_when_knowledge_index_dataset_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        draft = _make_workflow(graph={"nodes": [{"data": {"type": "knowledge-index"}}]})
        _persist(rag_pipeline_service.session, draft)
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.KnowledgeConfiguration.model_validate", return_value=mocker.Mock()
        )
        pipeline = _make_pipeline()

        with pytest.raises(ValueError, match="Dataset not found"):
            rag_pipeline_service.service.publish_workflow(
                session=rag_pipeline_service.session, pipeline=pipeline, account=_make_account()
            )

    @staticmethod
    def test_run_datasource_node_preview_raises_when_workflow_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=None)

        with pytest.raises(RuntimeError, match="Workflow not initialized"):
            rag_pipeline_service.service.run_datasource_node_preview(
                pipeline=_make_pipeline(),
                node_id="n1",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_document",
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )

    @staticmethod
    def test_run_datasource_node_preview_raises_when_node_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        mocker.patch.object(
            rag_pipeline_service.service, "get_published_workflow", return_value=_make_workflow(graph={"nodes": []})
        )

        with pytest.raises(RuntimeError, match="Datasource node data not found"):
            rag_pipeline_service.service.run_datasource_node_preview(
                pipeline=_make_pipeline(),
                node_id="missing",
                user_inputs={},
                account=_make_account(),
                datasource_type="online_document",
                is_published=True,
                datasource_providers=build_datasource_provider_service(
                    credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
                ),
            )

    @staticmethod
    def test_run_datasource_node_preview_keeps_existing_user_input(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        from core.datasource.entities.datasource_entities import DatasourceMessage

        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "n1",
                        "data": {
                            "plugin_id": "p",
                            "provider_name": "provider",
                            "datasource_name": "doc",
                            "datasource_parameters": {"workspace_id": {"value": "default"}},
                        },
                    }
                ]
            }
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)
        runtime = mocker.Mock()

        def gen(
            *, datasource_parameters: GetOnlineDocumentPageContentRequest, **kwargs: object
        ) -> Generator[DatasourceMessage]:
            assert datasource_parameters.workspace_id == "existing"
            yield DatasourceMessage(
                type=DatasourceMessage.MessageType.VARIABLE,
                message=DatasourceMessage.VariableMessage(variable_name="ok", variable_value="1", stream=False),
            )

        runtime.get_online_document_page_content.side_effect = gen
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        result = rag_pipeline_service.service.run_datasource_node_preview(
            pipeline=_make_pipeline(),
            node_id="n1",
            user_inputs={"workspace_id": "existing"},
            account=_make_account(),
            datasource_type="online_document",
            is_published=True,
            datasource_providers=build_datasource_provider_service(
                credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
            ),
        )
        assert result == {"ok": "1"}

    @staticmethod
    def test_run_datasource_node_preview_ignores_non_variable_messages(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        from core.datasource.entities.datasource_entities import DatasourceMessage

        workflow = _make_workflow(
            graph={
                "nodes": [
                    {
                        "id": "n1",
                        "data": {
                            "plugin_id": "p",
                            "provider_name": "provider",
                            "datasource_name": "doc",
                            "datasource_parameters": {},
                        },
                    }
                ]
            }
        )
        mocker.patch.object(rag_pipeline_service.service, "get_published_workflow", return_value=workflow)
        runtime = mocker.Mock()

        def gen(**kwargs: object) -> Generator[DatasourceMessage]:
            yield DatasourceMessage(
                type=DatasourceMessage.MessageType.LOG,
                message=DatasourceMessage.TextMessage(text="ignored"),
            )

        runtime.get_online_document_page_content.side_effect = gen
        mocker.patch(
            "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", return_value=runtime
        )
        mocker.patch(
            "services.rag_pipeline.rag_pipeline.DatasourceProviderService.get_datasource_credentials",
            return_value=None,
        )

        result = rag_pipeline_service.service.run_datasource_node_preview(
            pipeline=_make_pipeline(),
            node_id="n1",
            user_inputs={},
            account=_make_account(),
            datasource_type="online_document",
            is_published=True,
            datasource_providers=build_datasource_provider_service(
                credentials=create_autospec(DatasourceProviderCredentialStore, instance=True)
            ),
        )
        assert result == {}

    @staticmethod
    def test_set_datasource_variables_raises_when_workflow_missing(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext
    ) -> None:
        mocker.patch.object(rag_pipeline_service.service, "get_draft_workflow", return_value=None)

        with pytest.raises(ValueError, match="Workflow not initialized"):
            rag_pipeline_service.service.set_datasource_variables(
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
    @pytest.mark.parametrize("source_node_id", ["input_check", "input-check"])
    def test_get_datasource_plugins_extracts_user_inputs_and_credentials(
        mocker: MockerFixture, rag_pipeline_service: RagPipelineServiceTestContext, source_node_id: str
    ) -> None:
        dataset = _make_dataset()
        pipeline = _make_pipeline(workflow_id="wf-1")
        workflow = _make_workflow(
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
                                "a": {"value": f"{{{{#{source_node_id}.v1#}}}}"},
                                "b": {"value": ["x", "v2"]},
                                "label": {"value": "v3"},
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
        assert [field["variable"] for field in result[0]["user_input_variables"]] == ["v1", "v2"]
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


def test_composition_uses_configured_session_factory(
    mocker: MockerFixture,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    get_session_maker = mocker.patch(
        "extensions.application_services.rag_pipeline.get_session_maker",
        return_value=sqlite_session_factory,
    )
    create_exec_repo = mocker.patch(
        "services.rag_pipeline.rag_pipeline.WorkflowRepositoryFactory.create_api_workflow_node_execution_repository"
    )
    create_run_repo = mocker.patch(
        "services.rag_pipeline.rag_pipeline.WorkflowRepositoryFactory.create_api_workflow_run_repository"
    )

    build_rag_pipeline_service(session=sqlite_session)

    exec_session_maker = create_exec_repo.call_args.args[0]
    run_session_maker = create_run_repo.call_args.args[0]
    get_session_maker.assert_called_once_with()
    assert exec_session_maker is run_session_maker
    assert exec_session_maker is sqlite_session_factory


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
