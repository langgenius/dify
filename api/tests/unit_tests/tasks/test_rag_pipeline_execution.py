from contextlib import contextmanager
from datetime import datetime

import pytest

from core.app.apps.pipeline.pipeline_config_manager import PipelineConfig
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity, UserFrom
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from models.dataset import Document, DocumentPipelineExecutionLog, Pipeline, PipelineDelivery
from models.enums import IndexingStatus
from models.model import AppMode
from models.workflow import WorkflowType
from repositories.knowledge.pipeline_query_repository import queued_pipeline_version
from services.errors.rag_pipeline import PipelineNotFoundError
from services.knowledge.indexing.locks import KnowledgeIndexingLeaseLostError, KnowledgeIndexingLockBusyError
from tasks.rag_pipeline import execution
from tasks.rag_pipeline.execution import run_single_rag_pipeline_task
from tests.helpers.unit.model_factories import make_account, make_dataset, make_document, make_tenant, make_workflow


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("version-deleted", IndexingStatus.ERROR),
        ("membership-revoked", IndexingStatus.ERROR),
        ("draft", IndexingStatus.ERROR),
        ("newer-attempt", IndexingStatus.WAITING),
        ("superseded-before-start", IndexingStatus.WAITING),
        ("foreign-queue", IndexingStatus.WAITING),
        ("already-completed", IndexingStatus.COMPLETED),
        ("old-envelope", IndexingStatus.ERROR),
        ("ambiguous-old-envelope", IndexingStatus.ERROR),
    ],
)
def test_worker_rejection_resolves_only_the_owned_attempt(case, expected, app, sqlite_session_factory):
    config = PipelineConfig(app_id="pipe", workflow_id="queued", tenant_id="tenant-1", app_mode=AppMode.RAG_PIPELINE)
    entity = RagPipelineGenerateEntity(
        user_from=UserFrom.ACCOUNT,
        user_id="account-1",
        use_account_credentials=case == "membership-revoked",
        task_id="task",
        workflow_execution_id="run",
        stream=False,
        app_config=config,
        pipeline_config=config,
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        inputs={},
        files=[],
        datasource_type="local_file",
        datasource_info={},
        dataset_id="dataset-1",
        document_id="document-1",
        batch="batch-1",
    )

    def execution_log():
        return DocumentPipelineExecutionLog(
            document_id="document-1",
            pipeline_id="pipe",
            datasource_type="local_file",
            datasource_info="{}",
            datasource_node_id="node",
            input_data={},
            created_by="account-1",
        )

    with sqlite_session_factory.begin() as session:
        pipeline = Pipeline(tenant_id="tenant-1", name="pipeline", is_published=True, workflow_id="current")
        pipeline.id = "pipe"
        doc = make_document()
        doc.indexing_status = IndexingStatus.COMPLETED if case == "already-completed" else IndexingStatus.WAITING
        log = execution_log()
        session.add_all([pipeline, doc, log, make_tenant(), make_account(), make_dataset(pipeline_id="pipe")])
        if case in {"membership-revoked", "draft", "superseded-before-start"}:
            session.add(
                make_workflow(
                    app_id="pipe",
                    workflow_id="queued",
                    workflow_type=WorkflowType.RAG_PIPELINE,
                    version="draft" if case == "draft" else "previous",
                )
            )
        if "old-envelope" not in case:
            doc.pipeline_execution_log_id = log.id
        if case in {"newer-attempt", "ambiguous-old-envelope", "superseded-before-start"}:
            newer = execution_log()
            # Multiple writes may share a database timestamp, and UUIDv7 random bits need not sort by insertion.
            if case in {"newer-attempt", "superseded-before-start"}:
                doc.pipeline_execution_log_id = newer.id
            session.add(newer)

    job = RagPipelineInvokeEntity(
        application_generate_entity=entity.model_dump(),
        tenant_id=config.tenant_id,
        pipeline_id=config.app_id,
        workflow_id=config.workflow_id,
        user_id=entity.user_id,
        streaming=False,
        execution_log_id=None if "old-envelope" in case else log.id,
    )
    error = ValueError if case in {"membership-revoked", "foreign-queue"} else PipelineNotFoundError
    if case in {"superseded-before-start", "newer-attempt", "already-completed", "ambiguous-old-envelope"}:
        run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
    else:
        with pytest.raises(error):
            run_single_rag_pipeline_task(
                job.model_dump(), app, "other" if case == "foreign-queue" else config.tenant_id
            )
    with sqlite_session_factory() as session:
        document = session.get_one(Document, "document-1")
        assert document.indexing_status == expected
        if expected == IndexingStatus.ERROR:
            assert document.error
            assert document.stopped_at
        if case == "membership-revoked":
            _, queued = queued_pipeline_version(session, config.tenant_id, "pipe", "queued")
            assert queued.id == "queued"


@pytest.mark.parametrize(
    "failure", [ConnectionError, KnowledgeIndexingLockBusyError, KnowledgeIndexingLeaseLostError, None]
)
def test_historical_replacement_is_durable_before_redis(app, sqlite_session_factory, monkeypatch, failure):
    config = PipelineConfig(app_id="pipe", workflow_id="queued", tenant_id="tenant-1", app_mode=AppMode.RAG_PIPELINE)
    entity = RagPipelineGenerateEntity(
        user_from=UserFrom.ACCOUNT,
        user_id="account-1",
        task_id="task",
        workflow_execution_id="run",
        stream=False,
        app_config=config,
        pipeline_config=config,
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        inputs={},
        files=[],
        datasource_type="website_crawl",
        datasource_info={"url": "new"},
        start_node_id="node",
        dataset_id="dataset-1",
        document_id="document-1",
        original_document_id="document-1",
        batch="replacement",
    )
    job = RagPipelineInvokeEntity(
        application_generate_entity=entity.model_dump(),
        tenant_id=config.tenant_id,
        pipeline_id=config.app_id,
        workflow_id=config.workflow_id,
        user_id=entity.user_id,
        streaming=False,
    )
    with sqlite_session_factory.begin() as session:
        pipeline = Pipeline(tenant_id=config.tenant_id, name="pipeline")
        pipeline.id = config.app_id
        doc = make_document()
        doc.indexing_status = IndexingStatus.COMPLETED
        doc.completed_at = datetime(2020, 1, 1)
        log = DocumentPipelineExecutionLog(
            document_id=doc.id,
            pipeline_id=pipeline.id,
            datasource_type="website_crawl",
            datasource_info='{"url": "new"}',
            datasource_node_id="node",
            input_data={},
            created_by=entity.user_id,
        )
        session.add_all(
            [
                pipeline,
                doc,
                log,
                make_account(),
                make_dataset(pipeline_id=pipeline.id),
                make_tenant(),
                make_workflow(
                    app_id=pipeline.id,
                    workflow_id="queued",
                    workflow_type=WorkflowType.RAG_PIPELINE,
                    version="published",
                ),
            ]
        )
        if failure is None:
            # Both old envelopes carry the same inputs and source, but pin different versions.
            session.add(
                make_workflow(
                    app_id=pipeline.id,
                    workflow_id="v2",
                    workflow_type=WorkflowType.RAG_PIPELINE,
                    version="published-v2",
                )
            )
            session.add(
                DocumentPipelineExecutionLog(
                    pipeline_id=log.pipeline_id,
                    document_id=log.document_id,
                    created_by=log.created_by,
                    datasource_type=log.datasource_type,
                    datasource_info=log.datasource_info,
                    datasource_node_id=log.datasource_node_id,
                    input_data=log.input_data,
                )
            )
        marker = log.id

    class Lease:
        def assert_owned(self):
            raise failure

    class Deliveries:
        @contextmanager
        def hold(self, document_id):
            assert document_id == "document-1"
            if failure is KnowledgeIndexingLeaseLostError:
                yield Lease()
            else:
                raise failure

    class Knowledge:
        pipeline_deliveries = Deliveries()

    class Services:
        knowledge = Knowledge()

    monkeypatch.setattr(execution, "application_services", Services)
    if failure is None:
        run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
        with sqlite_session_factory() as session:
            assert session.get_one(Document, "document-1").indexing_status == IndexingStatus.ERROR
            assert session.get(PipelineDelivery, marker) is None
        return
    if failure is KnowledgeIndexingLockBusyError:
        run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
    else:
        with pytest.raises(failure):
            run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
    with sqlite_session_factory() as session:
        doc = session.get_one(Document, "document-1")
        assert doc.indexing_status == IndexingStatus.WAITING
        assert doc.pipeline_execution_log_id == marker
        assert doc.data_source_info_dict == {"url": "new"}
        assert session.get_one(PipelineDelivery, marker).payload["execution_log_id"] == marker
