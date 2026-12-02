import pytest

from core.app.apps.pipeline.pipeline_config_manager import PipelineConfig
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity, UserFrom
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from models.dataset import Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import IndexingStatus
from models.model import AppMode
from models.workflow import WorkflowType
from repositories.knowledge.pipeline_query_repository import queued_pipeline_version
from services.errors.rag_pipeline import PipelineNotFoundError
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
        ("ambiguous-old-envelope", IndexingStatus.WAITING),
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
    if case == "superseded-before-start":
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
