import contextlib
import contextvars
import json
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, create_autospec
from uuid import uuid4

import pytest
from flask import Flask
from pydantic import JsonValue
from pytest_mock import MockerFixture
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import core.app.apps.pipeline.pipeline_generator as module
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfig
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity, UserFrom
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from core.datasource.__base.datasource_runtime import DatasourceRuntime
from core.datasource.entities.datasource_entities import (
    DatasourceProviderType,
    OnlineDriveBrowseFilesRequest,
    OnlineDriveBrowseFilesResponse,
    OnlineDriveFile,
    OnlineDriveFileBucket,
)
from core.datasource.online_drive.online_drive_plugin import OnlineDriveDatasourcePlugin
from core.rag.index_processor.constant.built_in_field import BuiltInField
from core.rag.index_processor.constant.index_type import IndexStructureType
from core.workflow.graph_topology import parse_workflow_graph
from core.workflow.nodes.knowledge_index.protocols import SummaryIndexServiceProtocol
from enums.knowledge import DocumentCreatedFrom
from models.dataset import Dataset, Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import DataSourceType, EndUserType
from models.model import AppMode, EndUser
from models.workflow import Workflow, WorkflowContentDict, WorkflowType
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from services.data_source.credential_gateway import (
    ActorAwareDatasourceCredentialGateway,
    DatasourceCredentialNotFoundError,
)
from services.errors.file import UploadFileReferenceNotFoundError
from services.file_service import FileService
from services.knowledge.documents.contracts import (
    DocumentCreationEnvironment,
    DocumentCreationLimits,
    DocumentVectorSpaceLimitExceededError,
    DocumentVectorSpaceUnavailableError,
)
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.rag_pipeline.drive import get_files_in_folder
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository
from services.workflow_run_agg import WorkflowRunAgg
from tests.helpers.unit.core.datasource.factories import datasource_entity
from tests.helpers.unit.model_factories import make_upload_file

TENANT_ID = "00000000-0000-0000-0000-000000000001"
PIPELINE_ID = "00000000-0000-0000-0000-000000000002"
DATASET_ID = "00000000-0000-0000-0000-000000000003"
WORKFLOW_ID = "00000000-0000-0000-0000-000000000004"
USER_ID = "00000000-0000-0000-0000-000000000005"


def _build_rag_pipeline_generate_entity(
    *,
    task_id: str = "t",
    tenant_id: str = TENANT_ID,
    app_id: str = PIPELINE_ID,
    workflow_id: str = WORKFLOW_ID,
    user_id: str = USER_ID,
    dataset_id: str = DATASET_ID,
    invoke_from: InvokeFrom = InvokeFrom.WEB_APP,
    document_id: str | None = None,
) -> RagPipelineGenerateEntity:
    pipeline_config = PipelineConfig(
        tenant_id=tenant_id,
        app_id=app_id,
        app_mode=AppMode.RAG_PIPELINE,
        workflow_id=workflow_id,
    )
    return RagPipelineGenerateEntity(
        user_from=UserFrom.END_USER,
        task_id=task_id,
        app_config=pipeline_config,
        pipeline_config=pipeline_config,
        datasource_type=DatasourceProviderType.WEBSITE_CRAWL.value,
        datasource_info={},
        dataset_id=dataset_id,
        batch="test",
        document_id=document_id,
        inputs={},
        files=[],
        user_id=user_id,
        stream=False,
        invoke_from=invoke_from,
        workflow_execution_id=str(uuid4()),
    )


class _FileAdmission:
    """Admits every file unless a test sets ``rejection``; records what it was asked."""

    def __init__(self) -> None:
        self.rejection: str | None = None
        self.calls: list[dict[str, str]] = []

    def __call__(self, *, tenant_id: str, dataset_id: str, upload_file_id: str) -> str | None:
        self.calls.append({"tenant_id": tenant_id, "dataset_id": dataset_id, "upload_file_id": upload_file_id})
        return self.rejection


@pytest.fixture
def queued_batches() -> list[Sequence[RagPipelineInvokeEntity]]:
    return []


@pytest.fixture
def converted_website_reads() -> list[DocumentRef]:
    return []


@pytest.fixture
def generator(
    mocker: MockerFixture,
    sqlite_engine: Engine,
    queued_batches: list[Sequence[RagPipelineInvokeEntity]],
    converted_website_reads: list[DocumentRef],
) -> module.PipelineGenerator:
    def read_converted_website(ref: DocumentRef) -> str:
        converted_website_reads.append(ref)
        return "retrieved page"

    gen = module.PipelineGenerator(
        dispatch=queued_batches.append,
        read_converted_website=read_converted_website,
        run_writer=lambda *_: create_autospec(WorkflowExecutionRepository, instance=True),
        node_writer=lambda *_: create_autospec(WorkflowNodeExecutionRepository, instance=True),
        execution_driver=WorkflowRunAgg.run,
        documents=SQLAlchemyDocumentRepository(session_factory=sessionmaker(bind=sqlite_engine)),
        credentials=create_autospec(ActorAwareDatasourceCredentialGateway, instance=True, spec_set=True),
        knowledge_retrieval=create_autospec(KnowledgeRetriever, instance=True, spec_set=True),
        summary_index_service=create_autospec(SummaryIndexServiceProtocol, instance=True, spec_set=True),
        files=create_autospec(FileService, instance=True, spec_set=True),
        file_admission=_FileAdmission(),
    )

    _patch_sqlite_engine(mocker, sqlite_engine)
    mocker.patch.object(module.contexts, "plugin_tool_providers", SimpleNamespace(set=MagicMock()))
    mocker.patch.object(module.contexts, "plugin_tool_providers_lock", SimpleNamespace(set=MagicMock()))

    return gen


def _build_pipeline_dataset() -> Dataset:
    return Dataset(
        id=DATASET_ID,
        tenant_id=TENANT_ID,
        name="dataset",
        description="desc",
        created_by=USER_ID,
        pipeline_id=PIPELINE_ID,
        chunk_structure="text_model",
        built_in_field_enabled=True,
    )


def _build_pipeline() -> Pipeline:
    pipeline = Pipeline(tenant_id=TENANT_ID, name="Pipeline", description="desc")
    pipeline.id = PIPELINE_ID
    pipeline.workflow_id = WORKFLOW_ID
    return pipeline


def _build_workflow(*, graph: Mapping[str, JsonValue] | None = None) -> Workflow:
    """Build a draft workflow using the production workflow-content shape.

    Preconditions: a supplied graph is a mapping of persisted JSON values.
    Postconditions: the shared graph parser normalizes the graph; the returned
    workflow keeps its other database content fields empty, without persistence.
    """
    workflow_graph = parse_workflow_graph(graph if graph is not None else {})
    workflow_content: WorkflowContentDict = {
        "graph": workflow_graph,
        "features": {},
        "environment_variables": [],
        "conversation_variables": [],
        "rag_pipeline_variables": [],
    }
    workflow = Workflow.new(
        tenant_id=TENANT_ID,
        app_id=PIPELINE_ID,
        type=WorkflowType.RAG_PIPELINE.value,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps(workflow_content["graph"]),
        features="{}",
        created_by=USER_ID,
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
    workflow.id = WORKFLOW_ID
    return workflow


def _build_user() -> EndUser:
    return EndUser(
        id=USER_ID,
        tenant_id=TENANT_ID,
        app_id=PIPELINE_ID,
        type=EndUserType.BROWSER,
        name="User",
        session_id="session",
    )


def _build_args() -> dict[str, object]:
    return {
        "inputs": {"k": "v"},
        "start_node_id": "start",
        "datasource_type": DatasourceProviderType.LOCAL_FILE.value,
        "datasource_info_list": [{"name": "file"}],
    }


def _patch_sqlite_engine(mocker: MockerFixture, sqlite_engine: Engine) -> None:
    mocker.patch.object(type(module.db), "engine", new_callable=PropertyMock, return_value=sqlite_engine)


def _persist_pipeline_scope(
    session: Session,
    *,
    pipeline: Pipeline | None = None,
    dataset: Dataset | None = None,
    workflow: Workflow | None = None,
) -> tuple[Pipeline, Dataset, Workflow]:
    pipeline = pipeline or _build_pipeline()
    dataset = dataset or _build_pipeline_dataset()
    workflow = workflow or _build_workflow()
    session.add_all([pipeline, dataset, workflow])
    session.commit()
    return pipeline, dataset, workflow


def _persist_worker_records(session: Session) -> None:
    workflow = Workflow(
        id=WORKFLOW_ID,
        tenant_id=TENANT_ID,
        app_id=PIPELINE_ID,
        type=WorkflowType.RAG_PIPELINE,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by=USER_ID,
    )
    end_user = EndUser(
        id=USER_ID,
        tenant_id=TENANT_ID,
        app_id=PIPELINE_ID,
        type=EndUserType.BROWSER,
        session_id="session",
        name="User",
        _is_anonymous=True,
    )
    session.add_all([workflow, end_user])
    session.commit()


def _dummy_preserve[**P](*args: P.args, **kwargs: P.kwargs) -> contextlib.AbstractContextManager[None]:
    return contextlib.nullcontext()


def test_generate_debugger_calls_generate(
    generator: module.PipelineGenerator, mocker: MockerFixture, sqlite_session: Session
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)

    mocker.patch.object(
        generator,
        "_format_datasource_info_list",
        return_value=[{"name": "file"}],
    )
    mocker.patch.object(generator, "_prepare_user_inputs", return_value={"k": "v"})

    mocker.patch.object(generator, "_generate", return_value={"result": "ok"})

    result = generator.generate(
        dataset=dataset,
        session=sqlite_session,
        pipeline=pipeline,
        workflow=workflow,
        user=_build_user(),
        args=_build_args(),
        invoke_from=InvokeFrom.DEBUGGER,
        streaming=True,
        call_depth=0,
        workflow_thread_pool_id=None,
    )

    assert result == {"result": "ok"}


def test_generate_published_pipeline_creates_documents_and_delay(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    queued_batches: list[Sequence[RagPipelineInvokeEntity]],
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)
    sources = [{"name": name, "real_file_id": name} for name in ("file1", "file2")]
    sqlite_session.add_all(make_upload_file(file_id=item["name"], tenant_id=TENANT_ID) for item in sources)

    datasource_info_list = sources

    mocker.patch.object(
        generator,
        "_format_datasource_info_list",
        return_value=datasource_info_list,
    )
    mocker.patch.object(module, "RagPipelineGenerateEntity", RagPipelineGenerateEntity)
    mocker.patch.object(generator, "_prepare_user_inputs", return_value={"k": "v"})

    mocker.patch.object(generator._documents, "next_document_position", return_value=1)
    limits = DocumentCreationLimits(
        enabled=False,
        sandbox=False,
        batch_upload_limit=10,
        upload_quota_limit=0,
        upload_quota_size=0,
    )
    load_environment = mocker.patch.object(
        module,
        "load_document_creation_environment",
        return_value=DocumentCreationEnvironment(
            limits=limits,
            priority_indexing=True,
            initial_permission="only_me",
        ),
    )
    check_limits = mocker.patch.object(module, "check_document_creation_limits")

    result = generator.generate(
        dataset=dataset,
        session=sqlite_session,
        pipeline=pipeline,
        workflow=workflow,
        user=_build_user(),
        args=_build_args(),
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        streaming=False,
        call_depth=0,
        workflow_thread_pool_id=None,
    )

    assert result["batch"]
    assert len(result["documents"]) == 2
    check_limits.assert_called_once_with(len(datasource_info_list), limits)
    persisted_documents = sqlite_session.scalars(
        select(Document).where(Document.dataset_id == DATASET_ID).order_by(Document.position)
    ).all()
    assert [document.name for document in persisted_documents] == ["file1", "file2"]
    persisted_logs = sqlite_session.scalars(
        select(DocumentPipelineExecutionLog).where(DocumentPipelineExecutionLog.pipeline_id == PIPELINE_ID)
    ).all()
    assert {log.document_id for log in persisted_logs} == {document.id for document in persisted_documents}
    assert len(queued_batches) == 1
    load_environment.assert_called_once_with(TENANT_ID, include_vector_space=True)


def test_generate_published_pipeline_rejects_when_document_creation_limits_exceeded(
    generator: module.PipelineGenerator, mocker: MockerFixture, sqlite_session: Session
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)

    datasource_info_list = [{"name": "file1"}, {"name": "file2"}]
    mocker.patch.object(
        generator,
        "_format_datasource_info_list",
        return_value=datasource_info_list,
    )
    mocker.patch.object(
        module.PipelineConfigManager,
        "get_pipeline_config",
        return_value=PipelineConfig(
            tenant_id=pipeline.tenant_id,
            app_id=pipeline.id,
            app_mode=AppMode.RAG_PIPELINE,
            workflow_id=workflow.id,
            rag_pipeline_variables=[],
        ),
    )

    limits = DocumentCreationLimits(
        enabled=False,
        sandbox=False,
        batch_upload_limit=10,
        upload_quota_limit=0,
        upload_quota_size=0,
    )
    mocker.patch.object(
        module,
        "load_document_creation_environment",
        return_value=DocumentCreationEnvironment(
            limits=limits,
            priority_indexing=True,
            initial_permission="only_me",
        ),
    )
    check_limits = mocker.patch.object(
        module,
        "check_document_creation_limits",
        side_effect=ValueError("document limit exceeded"),
    )

    with pytest.raises(ValueError, match="document limit exceeded"):
        generator.generate(
            dataset=dataset,
            session=sqlite_session,
            pipeline=pipeline,
            workflow=workflow,
            user=_build_user(),
            args=_build_args(),
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
            call_depth=0,
            workflow_thread_pool_id=None,
        )

    check_limits.assert_called_once_with(len(datasource_info_list), limits)
    assert sqlite_session.scalars(select(Document)).all() == []


def test_generate_published_pipeline_revalidates_local_file_before_persisting_document(
    generator: module.PipelineGenerator, mocker: MockerFixture, sqlite_session: Session
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)
    datasource_info_list = [
        {
            "name": "removed.txt",
            "transfer_method": "local_file",
            "real_file_id": "removed-upload",
        }
    ]
    mocker.patch.object(generator, "_format_datasource_info_list", return_value=datasource_info_list)
    mocker.patch.object(
        module.PipelineConfigManager,
        "get_pipeline_config",
        return_value=PipelineConfig(
            tenant_id=pipeline.tenant_id,
            app_id=pipeline.id,
            app_mode=AppMode.RAG_PIPELINE,
            workflow_id=workflow.id,
            rag_pipeline_variables=[],
        ),
    )
    mocker.patch.object(
        module,
        "load_document_creation_environment",
        return_value=DocumentCreationEnvironment(
            limits=DocumentCreationLimits(
                enabled=False,
                sandbox=False,
                batch_upload_limit=10,
                upload_quota_limit=0,
                upload_quota_size=0,
            ),
            priority_indexing=True,
            initial_permission="only_me",
        ),
    )
    mocker.patch.object(module, "check_document_creation_limits")

    with pytest.raises(UploadFileReferenceNotFoundError):
        generator.generate(
            dataset=dataset,
            session=sqlite_session,
            pipeline=pipeline,
            workflow=workflow,
            user=_build_user(),
            args=_build_args(),
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
            call_depth=0,
            workflow_thread_pool_id=None,
        )
    sqlite_session.rollback()

    assert sqlite_session.scalars(select(Document)).all() == []


def test_generate_retry_preserves_original_document_for_index_replacement(
    generator: module.PipelineGenerator, mocker: MockerFixture, sqlite_session: Session
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)

    mocker.patch.object(
        generator,
        "_format_datasource_info_list",
        return_value=[{"name": "file"}],
    )
    mocker.patch.object(
        module.PipelineConfigManager,
        "get_pipeline_config",
        return_value=PipelineConfig(
            tenant_id=pipeline.tenant_id,
            app_id=pipeline.id,
            app_mode=AppMode.RAG_PIPELINE,
            workflow_id=workflow.id,
            rag_pipeline_variables=[],
        ),
    )
    mocker.patch.object(generator, "_prepare_user_inputs", return_value={"k": "v"})

    generate = mocker.patch.object(generator, "_generate", return_value={"result": "ok"})

    args = _build_args()
    args["original_document_id"] = "document-1"

    result = generator.generate(
        dataset=dataset,
        session=sqlite_session,
        pipeline=pipeline,
        workflow=workflow,
        user=_build_user(),
        args=args,
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        streaming=True,
        is_retry=True,
        call_depth=0,
        workflow_thread_pool_id=None,
    )

    assert result == {"result": "ok"}
    application_generate_entity = generate.call_args.kwargs["application_generate_entity"]
    assert application_generate_entity.document_id == "document-1"
    assert application_generate_entity.original_document_id == "document-1"


@pytest.mark.parametrize("preview", [False, True], ids=["retry", "preview"])
def test_generate_resolves_deferred_crawl_from_scoped_document(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    converted_website_reads: list[DocumentRef],
    preview: bool,
) -> None:
    workflow = _build_workflow(
        graph={"nodes": [{"id": "web", "data": {"type": "datasource", "provider_type": "website_crawl"}}]}
    )
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session, workflow=workflow)
    execute = mocker.patch.object(generator, "execute", return_value={})
    selection = {"source_document_id": "document-1", "source_url": "https://example.com", "content": ""}
    args: dict[str, object] = {
        "inputs": {},
        "start_node_id": "web",
        "datasource_type": "website_crawl",
        "datasource_info_list": [selection],
    }
    if not preview:
        args["original_document_id"] = "document-1"
    generator.generate(
        session=sqlite_session,
        dataset=dataset,
        pipeline=pipeline,
        workflow=workflow,
        user=_build_user(),
        args=args,
        invoke_from=InvokeFrom.DEBUGGER if preview else InvokeFrom.PUBLISHED_PIPELINE,
        is_retry=not preview,
        streaming=False,
        call_depth=0,
        workflow_thread_pool_id=None,
    )
    assert converted_website_reads == [DatasetRef(TENANT_ID, DATASET_ID).document("document-1")]
    info = execute.call_args.kwargs["application_generate_entity"].datasource_info
    assert info == {"source_url": "https://example.com", "content": "retrieved page"}
    assert selection["content"] == ""


def test_generate_worker_handles_errors(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    sqlite_engine: Engine,
) -> None:
    flask_app = MagicMock()
    flask_app.app_context.return_value = contextlib.nullcontext()
    mocker.patch.object(module, "preserve_flask_contexts", _dummy_preserve)
    _persist_worker_records(sqlite_session)
    _patch_sqlite_engine(mocker, sqlite_engine)

    application_generate_entity = _build_rag_pipeline_generate_entity(
        invoke_from=InvokeFrom.WEB_APP,
        user_id=USER_ID,
        dataset_id=DATASET_ID,
        document_id="doc-1",
    )

    runner_instance = MagicMock()
    runner_instance.prepare.side_effect = ValueError("bad")
    mocker.patch.object(module, "PipelineRunner", return_value=runner_instance)

    queue_manager = MagicMock()
    generator._generate_worker(
        flask_app=flask_app,
        application_generate_entity=application_generate_entity,
        queue_manager=queue_manager,
        context=contextvars.copy_context(),
        variable_loader=MagicMock(),
        workflow_execution_repository=MagicMock(),
        workflow_node_execution_repository=MagicMock(),
    )

    queue_manager.publish_error.assert_called_once()


def test_generate_worker_sets_system_user_id_for_external_call(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    sqlite_engine: Engine,
) -> None:
    flask_app = MagicMock()
    flask_app.app_context.return_value = contextlib.nullcontext()
    mocker.patch.object(module, "preserve_flask_contexts", _dummy_preserve)
    _persist_worker_records(sqlite_session)
    _patch_sqlite_engine(mocker, sqlite_engine)

    application_generate_entity = _build_rag_pipeline_generate_entity(
        invoke_from=InvokeFrom.WEB_APP,
        user_id=USER_ID,
        dataset_id=DATASET_ID,
        document_id="doc-1",
    )

    runner_instance = MagicMock()
    execution_driver = mocker.patch.object(generator, "_execution_driver")
    workflow_execution_repository = MagicMock()
    workflow_node_execution_repository = MagicMock()
    runner = mocker.patch.object(module, "PipelineRunner", return_value=runner_instance)

    generator._generate_worker(
        flask_app=flask_app,
        application_generate_entity=application_generate_entity,
        queue_manager=MagicMock(),
        context=contextvars.copy_context(),
        variable_loader=MagicMock(),
        workflow_execution_repository=workflow_execution_repository,
        workflow_node_execution_repository=workflow_node_execution_repository,
    )

    runner_kwargs = runner.call_args.kwargs
    assert runner_kwargs["system_user_id"] == "session"
    assert runner_kwargs["execution_driver"] is execution_driver
    assert runner_kwargs["documents"] is generator._documents
    assert "workflow_execution_repository" not in runner_kwargs
    assert "workflow_node_execution_repository" not in runner_kwargs
    execution_driver.assert_called_once_with(
        runner_instance, None, workflow_execution_repository, workflow_node_execution_repository
    )


def test_generate_raises_when_workflow_not_found(
    generator: module.PipelineGenerator, mocker: MockerFixture, sqlite_session: Session
) -> None:
    flask_app = MagicMock()
    mocker.patch.object(module, "preserve_flask_contexts", _dummy_preserve)

    session = sqlite_session

    with pytest.raises(ValueError, match="Workflow not found: wf"):
        generator._generate(
            session=session,
            flask_app=flask_app,
            context=contextvars.copy_context(),
            pipeline=_build_pipeline(),
            workflow_id="wf",
            user=_build_user(),
            application_generate_entity=_build_rag_pipeline_generate_entity(
                task_id="t",
                app_id="pipe",
                workflow_id="wf",
                user_id="user",
                invoke_from=InvokeFrom.DEBUGGER,
            ),
            invoke_from=InvokeFrom.DEBUGGER,
            workflow_execution_repository=MagicMock(),
            workflow_node_execution_repository=MagicMock(),
            streaming=True,
        )


@pytest.mark.parametrize("version", [Workflow.VERSION_DRAFT, "published"])
@pytest.mark.parametrize("document_run", [False, True])
def test_generate_uses_draft_variables_only_for_a_draft_workflow(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    version: str,
    document_run: bool,
) -> None:
    invocation = InvokeFrom.PUBLISHED_PIPELINE if document_run else InvokeFrom.DEBUGGER
    flask_app = MagicMock()
    mocker.patch.object(module, "preserve_flask_contexts", _dummy_preserve)

    workflow = Workflow(
        id="00000000-0000-0000-0000-000000000001",
        tenant_id="00000000-0000-0000-0000-000000000002",
        app_id="00000000-0000-0000-0000-000000000003",
        type=WorkflowType.RAG_PIPELINE,
        version=version,
        graph="{}",
        _features="{}",
        created_by="00000000-0000-0000-0000-000000000004",
    )
    sqlite_session.add(workflow)
    sqlite_session.commit()
    session = sqlite_session

    queue_manager = MagicMock()
    mocker.patch.object(module, "PipelineQueueManager", return_value=queue_manager)

    worker_thread = MagicMock()
    worker_thread.is_alive.return_value = False
    mocker.patch.object(module.threading, "Thread", return_value=worker_thread)

    saver = mocker.patch.object(generator, "_get_draft_var_saver_factory", return_value=MagicMock())
    mocker.patch.object(generator, "_handle_response", return_value="response")
    mocker.patch.object(module.WorkflowAppGenerateResponseConverter, "convert", return_value="converted")

    result = generator._generate(
        session=session,
        flask_app=flask_app,
        context=contextvars.copy_context(),
        pipeline=_build_pipeline(),
        workflow_id=workflow.id,
        user=_build_user(),
        application_generate_entity=_build_rag_pipeline_generate_entity(
            task_id="t",
            app_id="pipe",
            workflow_id=workflow.id,
            user_id="user",
            invoke_from=invocation,
            document_id="doc" if document_run else None,
        ),
        invoke_from=invocation,
        workflow_execution_repository=MagicMock(),
        workflow_node_execution_repository=MagicMock(),
        streaming=not document_run,
    )

    assert saver.call_args.kwargs["write_draft_variables"] == (version == Workflow.VERSION_DRAFT)
    assert result == "converted"
    worker_thread.join.assert_called_once_with(timeout=300)


@pytest.mark.parametrize(
    ("node_id", "inputs", "message"), [("", {}, "node_id is required"), ("node", None, "inputs is required")]
)
def test_generate_container_validates_inputs(
    generator: module.PipelineGenerator,
    sqlite_session: Session,
    node_id: str,
    inputs: dict[str, object] | None,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        generator.generate_container(
            dataset_id=DATASET_ID,
            pipeline=_build_pipeline(),
            workflow=_build_workflow(),
            node_id=node_id,
            user=_build_user(),
            args={"inputs": inputs},
            session=sqlite_session,
            loop=False,
        )


@pytest.mark.parametrize("loop", [False, True], ids=["iteration", "loop"])
def test_container_run_uses_selected_dataset_when_pipeline_has_two(
    generator: module.PipelineGenerator, mocker: MockerFixture, sqlite_session: Session, loop: bool
) -> None:
    pipeline, _, workflow = _persist_pipeline_scope(sqlite_session)
    selected = _build_pipeline_dataset()
    selected.id = str(uuid4())
    sqlite_session.add(selected)
    sqlite_session.flush()
    mocker.patch.object(module, "RagPipelineGenerateEntity", RagPipelineGenerateEntity)
    execute = mocker.patch.object(generator, "execute", return_value={"ok": True})
    result = generator.generate_container(
        session=sqlite_session,
        dataset_id=selected.id,
        pipeline=pipeline,
        workflow=workflow,
        node_id="node",
        user=_build_user(),
        args={"inputs": {"a": 1}},
        loop=loop,
        streaming=False,
    )
    entity = execute.call_args.kwargs["application_generate_entity"]
    assert result == {"ok": True}
    assert entity.dataset_id == selected.id
    active, inactive = (
        (entity.single_loop_run, entity.single_iteration_run)
        if loop
        else (entity.single_iteration_run, entity.single_loop_run)
    )
    assert active.node_id == "node"
    assert active.inputs == {"a": 1}
    assert inactive is None
    assert entity.extras == ({"auto_generate_conversation_name": False} if loop else {})


def test_handle_response_value_error_triggers_generate_task_stopped(
    generator: module.PipelineGenerator, mocker: MockerFixture
) -> None:
    _build_pipeline()
    workflow = _build_workflow()
    app_entity = _build_rag_pipeline_generate_entity(task_id="t")

    task_pipeline = MagicMock()
    task_pipeline.process.side_effect = ValueError("I/O operation on closed file.")
    mocker.patch.object(module, "WorkflowAppGenerateTaskPipeline", return_value=task_pipeline)

    with pytest.raises(GenerateTaskStoppedError):
        generator._handle_response(
            application_generate_entity=app_entity,
            workflow=workflow,
            queue_manager=MagicMock(),
            user=_build_user(),
            draft_var_saver_factory=MagicMock(),
            stream=False,
        )


def test_build_document_sets_metadata_for_builtin_fields(
    generator: module.PipelineGenerator, monkeypatch: pytest.MonkeyPatch
) -> None:
    created_at = datetime(2026, 10, 16, 8, 0, 0)
    monkeypatch.setattr(module, "naive_utc_now", lambda: created_at)

    document = generator._build_document(
        tenant_id="tenant",
        dataset_id="ds",
        built_in_field_enabled=True,
        datasource_type=DatasourceProviderType.LOCAL_FILE,
        datasource_info={"name": "file", "_pending_upload_cleanup_ids": ["external"]},
        created_from=DocumentCreatedFrom.RAG_PIPELINE,
        position=1,
        account=_build_user(),
        batch="batch",
        document_form=IndexStructureType.PARAGRAPH_INDEX,
    )

    assert document.data_source_info_dict == {"name": "file"}
    assert document.name == "file"
    assert document.doc_metadata == {
        BuiltInField.document_name: "file",
        BuiltInField.uploader: "User",
        BuiltInField.upload_date: 1792137600,
        BuiltInField.last_update_date: 1792137600,
        BuiltInField.source: "file_upload",
    }


def test_build_document_supports_online_drive_datasource_type(generator: module.PipelineGenerator) -> None:
    document = generator._build_document(
        tenant_id="tenant",
        dataset_id="ds",
        built_in_field_enabled=True,
        datasource_type=DatasourceProviderType.ONLINE_DRIVE,
        datasource_info={"id": "file-1", "bucket": "bucket-1", "name": "drive.pdf", "type": "file"},
        created_from=DocumentCreatedFrom.RAG_PIPELINE,
        position=1,
        account=_build_user(),
        batch="batch",
        document_form=IndexStructureType.PARAGRAPH_INDEX,
    )

    assert DataSourceType(document.data_source_type) == DataSourceType.ONLINE_DRIVE
    assert document.name == "drive.pdf"


def _build_document_for(
    generator: module.PipelineGenerator, datasource_type: DatasourceProviderType, datasource_info: dict[str, object]
) -> Document:
    return generator._build_document(
        tenant_id="tenant",
        dataset_id="ds",
        built_in_field_enabled=True,
        datasource_type=datasource_type,
        datasource_info=datasource_info,
        created_from=DocumentCreatedFrom.RAG_PIPELINE,
        position=1,
        account=_build_user(),
        batch="batch",
        document_form=IndexStructureType.PARAGRAPH_INDEX,
    )


def test_build_document_truncates_overlong_website_title(generator: module.PipelineGenerator) -> None:
    # A crawler can return the whole page body as the title, which overflows documents.name.
    title = "# Docs " + "x" * 5000

    document = _build_document_for(
        generator,
        DatasourceProviderType.WEBSITE_CRAWL,
        {"title": title, "source_url": "https://example.com/llms.txt"},
    )

    assert len(document.name) == module.DOCUMENT_NAME_MAX_LENGTH
    assert document.name.startswith("# Docs x")
    assert document.doc_metadata is not None
    assert document.doc_metadata[BuiltInField.document_name] == document.name


@pytest.mark.parametrize(
    ("datasource_type", "datasource_info", "expected"),
    [
        (
            DatasourceProviderType.WEBSITE_CRAWL,
            {"title": "", "source_url": "https://example.com/a"},
            "https://example.com/a",
        ),
        (DatasourceProviderType.WEBSITE_CRAWL, {"title": None}, "untitled"),
        (DatasourceProviderType.WEBSITE_CRAWL, {"title": "  Page  title \n"}, "Page  title"),
        (DatasourceProviderType.LOCAL_FILE, {}, "untitled"),
        (DatasourceProviderType.LOCAL_FILE, {"name": "   "}, "untitled"),
        (DatasourceProviderType.ONLINE_DOCUMENT, {"page": None}, "untitled"),
        (DatasourceProviderType.ONLINE_DOCUMENT, {"page": {"page_name": "p" * 300}}, "p" * 255),
        (DatasourceProviderType.ONLINE_DRIVE, {"name": 123}, "untitled"),
    ],
)
def test_build_document_normalizes_name(
    generator: module.PipelineGenerator,
    datasource_type: DatasourceProviderType,
    datasource_info: dict[str, object],
    expected: str,
) -> None:
    assert _build_document_for(generator, datasource_type, datasource_info).name == expected


def test_format_datasource_info_list_non_online_drive(generator: module.PipelineGenerator) -> None:
    result = generator._format_datasource_info_list(
        DatasourceProviderType.LOCAL_FILE,
        [{"name": "file"}],
        _build_pipeline(),
        _build_workflow(
            graph={"nodes": [{"id": "start", "data": {"type": "datasource", "provider_type": "local_file"}}]}
        ),
        "start",
        _build_user(),
    )

    assert result == [{"name": "file"}]


@pytest.mark.parametrize("node_credential", ["node-grant", None])
def test_online_document_batch_checks_each_effective_credential_once_per_request(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    node_credential: str | None,
) -> None:
    workflow = _build_workflow(
        graph={
            "nodes": [
                {
                    "id": "source",
                    "data": {
                        "type": "datasource",
                        "provider_type": "online_document",
                        "plugin_id": "plugin",
                        "provider_name": "docs",
                        "credential_id": node_credential,
                    },
                }
            ]
        }
    )
    requested: list[str | None] = []

    def select_credential(
        *, credential_id: str | None, workspace_id: str, actor_id: str | None, provider: str, plugin_id: str
    ) -> str | None:
        assert (workspace_id, actor_id, provider, plugin_id) == (TENANT_ID, USER_ID, "docs", "plugin")
        requested.append(credential_id)
        if credential_id == "denied":
            raise DatasourceCredentialNotFoundError()
        return credential_id or "workspace-default"

    mocker.patch.object(generator._credentials, "select_id", side_effect=select_credential)
    pages = [{"id": str(i)} for i in range(100)]

    def format_pages(items: list[Mapping[str, object]]) -> list[Mapping[str, object]]:
        return generator._format_datasource_info_list(
            DatasourceProviderType.ONLINE_DOCUMENT,
            items,
            _build_pipeline(),
            workflow,
            "source",
            _build_user(),
            credential_actor_id=USER_ID,
        )

    result = format_pages(
        [*pages, {"id": "explicit", "credential_id": node_credential}, {"id": "other", "credential_id": "another"}]
    )
    assert requested == [node_credential, "another"]
    assert [item["credential_id"] for item in result] == [node_credential or "workspace-default"] * 101 + ["another"]
    with pytest.raises(DatasourceCredentialNotFoundError):
        format_pages([*pages, {"id": "rejected", "credential_id": "denied"}])
    assert requested == [node_credential, "another", node_credential, "denied"]


def test_format_datasource_info_list_missing_node_data(generator: module.PipelineGenerator) -> None:
    workflow = _build_workflow()

    with pytest.raises(ValueError, match="Datasource node data not found"):
        generator._format_datasource_info_list(
            DatasourceProviderType.ONLINE_DRIVE,
            [],
            _build_pipeline(),
            workflow,
            "start",
            _build_user(),
        )


def test_format_datasource_info_list_online_drive_folder(
    generator: module.PipelineGenerator, mocker: MockerFixture
) -> None:
    workflow = _build_workflow(
        graph={
            "nodes": [
                {
                    "id": "start",
                    "data": {
                        "type": "datasource",
                        "provider_type": "online_drive",
                        "plugin_id": "p",
                        "provider_name": "provider",
                        "datasource_name": "drive",
                    },
                }
            ]
        },
    )

    def make_runtime(**_options: object) -> OnlineDriveDatasourcePlugin:
        return OnlineDriveDatasourcePlugin(
            datasource_entity("drive"), DatasourceRuntime(tenant_id=TENANT_ID), TENANT_ID, "icon", "plugin"
        )

    def browse(
        runtime: OnlineDriveDatasourcePlugin, user_id: str, request: OnlineDriveBrowseFilesRequest, provider_type: str
    ) -> Iterator[OnlineDriveBrowseFilesResponse]:
        assert (user_id, provider_type) == (USER_ID, DatasourceProviderType.ONLINE_DRIVE)
        yield OnlineDriveBrowseFilesResponse.model_validate(
            {
                "result": [
                    {
                        "files": [
                            {
                                "id": request.prefix,
                                "name": runtime.runtime.credentials["token"],
                                "size": 1,
                                "type": "file",
                            }
                        ]
                    }
                ]
            }
        )

    load_runtime = mocker.patch(
        "core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime", side_effect=make_runtime
    )
    mocker.patch.object(OnlineDriveDatasourcePlugin, "online_drive_browse_files", browse)
    # Omitted and explicit IDs can resolve to the same credential.
    mocker.patch.object(
        generator._credentials,
        "select_id",
        side_effect=lambda **kwargs: kwargs["credential_id"] or "cred",
    )
    resolve_credential = mocker.patch.object(
        generator._credentials,
        "resolve",
        side_effect=lambda **kwargs: {"token": "token-" + kwargs["credential_id"]},
    )
    items: list[Mapping[str, JsonValue]] = [
        {"id": str(i), "type": "folder", "bucket": "b", "credential_id": requested}
        for i, requested in enumerate([None, "cred", None, "other", "cred", None])
    ]
    expected_ids = [item["credential_id"] or "cred" for item in items]
    for batch in (1, 2):
        files = generator._format_datasource_info_list(
            DatasourceProviderType.ONLINE_DRIVE,
            items,
            _build_pipeline(),
            workflow,
            "start",
            _build_user(),
        )
        assert [file["id"] for file in files] == [item["id"] for item in items]
        assert [file["credential_id"] for file in files] == expected_ids
        assert [file["name"] for file in files] == [f"token-{credential}" for credential in expected_ids]
        assert [call.kwargs["credential_id"] for call in resolve_credential.call_args_list] == [
            "cred",
            "other",
        ] * batch
        assert load_runtime.call_count == 2 * batch


def test_format_datasource_info_list_online_drive_file_preserves_credential_id(
    generator: module.PipelineGenerator, mocker: MockerFixture
) -> None:
    workflow = _build_workflow(
        graph={
            "nodes": [
                {
                    "id": "start",
                    "data": {
                        "type": "datasource",
                        "provider_type": "online_drive",
                        "plugin_id": "p",
                        "provider_name": "provider",
                        "datasource_name": "drive",
                        "credential_id": "cred",
                    },
                }
            ]
        },
    )

    load_runtime = mocker.patch("core.datasource.datasource_manager.DatasourceManager.get_datasource_runtime")
    generator._credentials.select_id.side_effect = lambda **kwargs: kwargs["credential_id"]  # pyrefly: ignore[missing-attribute] - mock attribute.

    result = generator._format_datasource_info_list(
        DatasourceProviderType.ONLINE_DRIVE,
        [
            {"id": "file-1", "name": "report.txt", "bucket": "b", "credential_id": "cred-1"},
            {"id": "file-2", "name": "notes.txt", "bucket": "b"},
        ],
        _build_pipeline(),
        workflow,
        "start",
        _build_user(),
    )

    assert result[0]["credential_id"] == "cred-1"
    assert result[1]["credential_id"] == "cred"
    load_runtime.assert_not_called()
    generator._credentials.resolve.assert_not_called()  # pyrefly: ignore[missing-attribute] - mock attribute.


@pytest.fixture
def drive_runtime() -> OnlineDriveDatasourcePlugin:
    return OnlineDriveDatasourcePlugin(
        datasource_entity("drive"), DatasourceRuntime(tenant_id=TENANT_ID), TENANT_ID, "icon", "plugin"
    )


def _drive_page(
    *files: tuple[str, str, str], truncated: bool = False, cursor: dict[str, int] | None = None
) -> Iterator[OnlineDriveBrowseFilesResponse]:
    bucket = OnlineDriveFileBucket(
        files=[OnlineDriveFile(id=identifier, name=name, type=kind, size=1) for identifier, name, kind in files],
        is_truncated=truncated,
        next_page_parameters=cursor,
    )
    yield OnlineDriveBrowseFilesResponse(result=[bucket])


def test_get_files_in_folder_propagates_credential_id(
    drive_runtime: OnlineDriveDatasourcePlugin, mocker: MockerFixture
) -> None:
    mocker.patch.object(drive_runtime, "online_drive_browse_files", return_value=_drive_page(("f1", "file1", "file")))
    all_files: list[dict[str, object]] = []
    get_files_in_folder(drive_runtime, "root", "b", "user", all_files, {"credential_id": "cred-1"})
    assert all_files == [{"id": "f1", "name": "file1", "bucket": "b", "credential_id": "cred-1"}]


def test_get_files_in_folder_recurses_and_collects(
    drive_runtime: OnlineDriveDatasourcePlugin, mocker: MockerFixture
) -> None:
    browse = mocker.patch.object(
        drive_runtime,
        "online_drive_browse_files",
        side_effect=[
            _drive_page(("f1", "file", "file"), ("fd", "folder", "folder"), truncated=True, cursor={"page": 2}),
            _drive_page(("f2", "file2", "file")),
            _drive_page(("f3", "file3", "file")),
        ],
    )
    all_files: list[dict[str, object]] = []
    get_files_in_folder(drive_runtime, "root", "b", "user", all_files, {})
    assert [f["id"] for f in all_files] == ["f1", "f2", "f3"]
    requests = [call.kwargs["request"] for call in browse.call_args_list]
    assert [(request.prefix, request.next_page_parameters) for request in requests] == [
        ("root", None),
        ("fd", None),
        ("root", {"page": 2}),
    ]


@pytest.mark.parametrize("truncated", [False, True], ids=["empty", "empty-but-truncated"])
def test_get_files_in_folder_handles_empty_folder(
    drive_runtime: OnlineDriveDatasourcePlugin, mocker: MockerFixture, truncated: bool
) -> None:
    browse = mocker.patch.object(
        drive_runtime,
        "online_drive_browse_files",
        return_value=_drive_page(truncated=truncated, cursor={"page": 2} if truncated else None),
    )
    all_files: list[dict[str, object]] = []
    get_files_in_folder(drive_runtime, "empty", "b", "user", all_files, {})
    assert all_files == []
    browse.assert_called_once()


def test_get_files_in_folder_handles_self_referencing_folder(
    drive_runtime: OnlineDriveDatasourcePlugin, mocker: MockerFixture
) -> None:
    browse = mocker.patch.object(
        drive_runtime, "online_drive_browse_files", return_value=_drive_page(("self-ref", "myfolder", "folder"))
    )
    all_files: list[dict[str, object]] = []
    get_files_in_folder(drive_runtime, "self-ref", "b", "user", all_files, {})
    assert all_files == []
    browse.assert_called_once()


UPLOAD_FILE_ID = "00000000-0000-0000-0000-000000000009"
DOCUMENT_ID = "00000000-0000-0000-0000-00000000000a"
OTHER_DOCUMENT_ID = "00000000-0000-0000-0000-00000000000b"


class _ScanEntity:
    """The fields of a pipeline run entity that the file admission check reads."""

    def __init__(
        self,
        *,
        datasource_type: str = DatasourceProviderType.LOCAL_FILE.value,
        datasource_info: dict[str, str] | None = None,
    ) -> None:
        self.datasource_type = datasource_type
        self.datasource_info = datasource_info or {"related_id": UPLOAD_FILE_ID, "name": "report.docx"}
        self.dataset_id = DATASET_ID
        self.single_iteration_run = self.single_loop_run = None
        self.document_id = DOCUMENT_ID
        self.invoke_from = InvokeFrom.PUBLISHED_PIPELINE


@pytest.mark.parametrize(
    "source",
    [
        {"related_id": UPLOAD_FILE_ID},
        {"real_file_id": UPLOAD_FILE_ID},
        {"real_file_id": UPLOAD_FILE_ID, "related_id": OTHER_DOCUMENT_ID},
    ],
)
def test_scan_local_file_fails_only_its_own_document_when_the_file_is_rejected(
    generator: module.PipelineGenerator, sqlite_session: Session, source: dict[str, object], app: Flask
) -> None:
    _persist_pipeline_scope(sqlite_session)
    for document_id in (DOCUMENT_ID, OTHER_DOCUMENT_ID):
        document = generator._build_document(
            tenant_id=TENANT_ID,
            dataset_id=DATASET_ID,
            built_in_field_enabled=False,
            datasource_type=DatasourceProviderType.LOCAL_FILE,
            datasource_info={"related_id": UPLOAD_FILE_ID, "name": "report.docx"},
            created_from=DocumentCreatedFrom.RAG_PIPELINE,
            position=1,
            account=_build_user(),
            batch="batch",
            document_form=IndexStructureType.PARAGRAPH_INDEX,
        )
        document.id = document_id
        sqlite_session.add(document)
    sqlite_session.commit()
    rejection = '"report.docx" was blocked by the malware scan: Evil.A detected. The original file was deleted.'
    generator._file_admission.rejection = rejection  # pyrefly: ignore[missing-attribute] - recording test double.

    with pytest.raises(module.PipelineFileRejectedError, match="Evil.A"):
        generator.execute(
            session=sqlite_session,
            flask_app=app,
            context=module.contextvars.copy_context(),
            pipeline=_build_pipeline(),
            workflow_id=WORKFLOW_ID,
            user=_build_user(),
            application_generate_entity=_ScanEntity(datasource_info=source),  # pyrefly: ignore[bad-argument-type] - stand-in for the fields the check reads.
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
        )

    assert generator._file_admission.calls == [  # pyrefly: ignore[missing-attribute] - recording test double.
        {"tenant_id": TENANT_ID, "dataset_id": DATASET_ID, "upload_file_id": UPLOAD_FILE_ID}
    ]
    sqlite_session.expire_all()
    rejected = sqlite_session.get_one(Document, DOCUMENT_ID)
    untouched = sqlite_session.get_one(Document, OTHER_DOCUMENT_ID)
    assert rejected.indexing_status == "error"
    assert rejected.error == rejection
    assert untouched.indexing_status != "error"
    assert untouched.error is None


def test_scan_local_file_lets_allowed_files_and_other_datasources_through(generator: module.PipelineGenerator) -> None:
    pipeline = _build_pipeline()

    generator._scan_local_file(pipeline=pipeline, application_generate_entity=_ScanEntity())  # pyrefly: ignore[bad-argument-type] - stand-in for the fields the check reads.
    assert len(generator._file_admission.calls) == 1  # pyrefly: ignore[missing-attribute] - recording test double.

    generator._scan_local_file(
        pipeline=pipeline,
        application_generate_entity=_ScanEntity(datasource_type=DatasourceProviderType.WEBSITE_CRAWL.value),  # pyrefly: ignore[bad-argument-type] - stand-in for the fields the check reads.
    )
    generator._scan_local_file(
        pipeline=pipeline,
        application_generate_entity=_ScanEntity(datasource_info={"name": "no reference"}),  # pyrefly: ignore[bad-argument-type] - stand-in for the fields the check reads.
    )
    assert len(generator._file_admission.calls) == 1


def test_generate_published_pipeline_validates_inputs_before_creating_documents(
    generator: module.PipelineGenerator, mocker: MockerFixture, sqlite_session: Session
) -> None:
    """Given a persisted pipeline, rejected inputs leave no pending document rows."""
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)

    mocker.patch.object(generator, "_format_datasource_info_list", return_value=[{"name": "file1"}])
    mocker.patch.object(
        generator,
        "_prepare_user_inputs",
        side_effect=ValueError("source_files is required in input form"),
    )
    get_features = mocker.patch("services.feature_service.FeatureService.get_features")
    build_document = mocker.patch.object(generator, "_build_document")

    with pytest.raises(ValueError, match="source_files is required in input form"):
        generator.generate(
            dataset=dataset,
            session=sqlite_session,
            pipeline=pipeline,
            workflow=workflow,
            user=_build_user(),
            args=_build_args(),
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
            call_depth=0,
            workflow_thread_pool_id=None,
        )

    get_features.assert_not_called()
    build_document.assert_not_called()
    assert not sqlite_session.new


def test_generate_published_pipeline_prepares_inputs_once(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    queued_batches: list[Sequence[RagPipelineInvokeEntity]],
) -> None:
    """Given two datasource items, prepare inputs once and pass the result to both runs."""
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)
    sources = [{"name": name, "real_file_id": name} for name in ("file1", "file2")]
    sqlite_session.add_all(make_upload_file(file_id=item["name"], tenant_id=TENANT_ID) for item in sources)

    mocker.patch.object(generator, "_format_datasource_info_list", return_value=sources)
    prepare_inputs = mocker.patch.object(generator, "_prepare_user_inputs", return_value={"k": "v"})
    mocker.patch.object(
        module,
        "load_document_creation_environment",
        return_value=DocumentCreationEnvironment(
            limits=DocumentCreationLimits(
                enabled=False, sandbox=False, batch_upload_limit=10, upload_quota_limit=0, upload_quota_size=0
            ),
            priority_indexing=True,
            initial_permission="only_me",
        ),
    )
    mocker.patch.object(module, "check_document_creation_limits")
    mocker.patch.object(module, "RagPipelineGenerateEntity", RagPipelineGenerateEntity)

    generator.generate(
        dataset=dataset,
        session=sqlite_session,
        pipeline=pipeline,
        workflow=workflow,
        user=_build_user(),
        args=_build_args(),
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        streaming=False,
        call_depth=0,
        workflow_thread_pool_id=None,
    )

    prepare_inputs.assert_called_once()
    (invoke_entities,) = queued_batches
    assert [entity.application_generate_entity["inputs"] for entity in invoke_entities] == [{"k": "v"}, {"k": "v"}]


def test_generate_published_pipeline_allows_new_documents_when_vector_space_under_limit(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    queued_batches: list[Sequence[RagPipelineInvokeEntity]],
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)
    sources = [{"name": name, "real_file_id": name} for name in ("file1", "file2")]
    sqlite_session.add_all(make_upload_file(file_id=item["name"], tenant_id=TENANT_ID) for item in sources)

    mocker.patch.object(generator, "_format_datasource_info_list", return_value=sources)
    mocker.patch.object(generator, "_prepare_user_inputs", return_value={"k": "v"})
    mocker.patch.object(module, "RagPipelineGenerateEntity", RagPipelineGenerateEntity)
    load_environment = mocker.patch.object(
        module,
        "load_document_creation_environment",
        return_value=DocumentCreationEnvironment(
            limits=DocumentCreationLimits(
                enabled=True,
                sandbox=False,
                batch_upload_limit=10,
                upload_quota_limit=50,
                upload_quota_size=10,
                vector_space_limit=50,
                vector_space_size=49,
            ),
            priority_indexing=True,
            initial_permission="only_me",
        ),
    )

    result = generator.generate(
        dataset=dataset,
        session=sqlite_session,
        pipeline=pipeline,
        workflow=workflow,
        user=_build_user(),
        args=_build_args(),
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        streaming=False,
        call_depth=0,
        workflow_thread_pool_id=None,
    )

    load_environment.assert_called_once_with(TENANT_ID, include_vector_space=True)
    assert len(result["documents"]) == 2
    assert len(sqlite_session.scalars(select(Document).where(Document.dataset_id == DATASET_ID)).all()) == 2
    assert len(sqlite_session.scalars(select(DocumentPipelineExecutionLog)).all()) == 2
    assert len(queued_batches) == 1


@pytest.mark.parametrize("vector_space_size", [50, 75])
def test_generate_published_pipeline_rejects_batch_when_vector_space_at_or_over_limit(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    queued_batches: list[Sequence[RagPipelineInvokeEntity]],
    vector_space_size: int,
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)
    sources = [{"name": name, "real_file_id": name} for name in ("file1", "file2")]
    sqlite_session.add_all(make_upload_file(file_id=item["name"], tenant_id=TENANT_ID) for item in sources)

    mocker.patch.object(generator, "_format_datasource_info_list", return_value=sources)
    mocker.patch.object(generator, "_prepare_user_inputs", return_value={"k": "v"})
    mocker.patch.object(
        module,
        "load_document_creation_environment",
        return_value=DocumentCreationEnvironment(
            limits=DocumentCreationLimits(
                enabled=True,
                sandbox=False,
                batch_upload_limit=10,
                upload_quota_limit=50,
                upload_quota_size=0,
                vector_space_limit=50,
                vector_space_size=vector_space_size,
            ),
            priority_indexing=True,
            initial_permission="only_me",
        ),
    )

    with pytest.raises(DocumentVectorSpaceLimitExceededError):
        generator.generate(
            dataset=dataset,
            session=sqlite_session,
            pipeline=pipeline,
            workflow=workflow,
            user=_build_user(),
            args=_build_args(),
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
            call_depth=0,
            workflow_thread_pool_id=None,
        )

    assert sqlite_session.scalars(select(Document)).all() == []
    assert sqlite_session.scalars(select(DocumentPipelineExecutionLog)).all() == []
    assert queued_batches == []


def test_generate_published_pipeline_rejects_sandbox_when_vector_space_usage_unknown(
    generator: module.PipelineGenerator,
    mocker: MockerFixture,
    sqlite_session: Session,
    queued_batches: list[Sequence[RagPipelineInvokeEntity]],
) -> None:
    pipeline, dataset, workflow = _persist_pipeline_scope(sqlite_session)
    sources = [{"name": "file1", "real_file_id": "file1"}]
    sqlite_session.add(make_upload_file(file_id="file1", tenant_id=TENANT_ID))

    mocker.patch.object(generator, "_format_datasource_info_list", return_value=sources)
    mocker.patch.object(generator, "_prepare_user_inputs", return_value={"k": "v"})
    mocker.patch.object(
        module,
        "load_document_creation_environment",
        return_value=DocumentCreationEnvironment(
            limits=DocumentCreationLimits(
                enabled=True,
                sandbox=True,
                batch_upload_limit=10,
                upload_quota_limit=50,
                upload_quota_size=0,
                vector_space_limit=50,
                vector_space_size=0,
                vector_space_usage_unknown=True,
            ),
            priority_indexing=False,
            initial_permission="only_me",
        ),
    )

    with pytest.raises(DocumentVectorSpaceUnavailableError):
        generator.generate(
            dataset=dataset,
            session=sqlite_session,
            pipeline=pipeline,
            workflow=workflow,
            user=_build_user(),
            args=_build_args(),
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
            call_depth=0,
            workflow_thread_pool_id=None,
        )

    assert sqlite_session.scalars(select(Document)).all() == []
    assert sqlite_session.scalars(select(DocumentPipelineExecutionLog)).all() == []
    assert queued_batches == []
